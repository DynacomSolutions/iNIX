#!/usr/bin/env python3
"""Build the icon API fixture. With --run, execute it in a prepared dxrun root."""

import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from threading import Thread

HERE = Path(__file__).resolve().parent


def run_fifo_fixture(work, fixture, env, mode, handle):
    fifo = work / mode.removeprefix("--")
    fifo.mkdir()
    for name in ("req", "resp"):
        os.mkfifo(fifo / name)
    header = struct.Struct("<IIQ")

    def serve():
        with (fifo / "req").open("rb") as req, (fifo / "resp").open("wb") as resp:
            while raw := req.read(header.size):
                op, _, size = header.unpack(raw)
                reply = handle(op, req.read(size))
                resp.write(header.pack(0, 0, len(reply)) + reply)
                resp.flush()

    peer = Thread(target=serve, daemon=True)
    peer.start()
    env = dict(env, INIX_SOFTMTL_GPU=str(fifo))
    subprocess.run(["sh", HERE / "run.sh", "20", fixture, mode], env=env, check=True, timeout=35)
    peer.join(timeout=5)
    assert not peer.is_alive(), f"{mode} peer did not see EOF"


def check_constant_copies(work, fixture, env):
    """Check Metal's copied constant values at the FIFO boundary."""
    wire_constant = struct.Struct("<iI64s3I")
    requests = []

    def handle(op, payload):
        if op in (3, 13):  # MW_FN and MW_FN_V2 share the request format.
            _, _, count, alias_len = struct.unpack_from("<4I", payload)
            end = 16 + count * wire_constant.size
            requests.append((payload[end:], alias_len, list(wire_constant.iter_unpack(payload[16:end]))))
            return struct.pack("<2i", 3, 0)
        return b""

    run_fifo_fixture(work, fixture, env, "--constant-copies", handle)
    empty_name = bytes(64)
    originals = [(5, 1, empty_name, 2, 3, 4), (6, 5, empty_name, 6, 7, 8),
                 (-1, 19, b"named".ljust(64, b"\0"), 0, 0, 0)]
    expected = [(b"f", 0, originals),
                (b"f", 0, originals + [(9, 42, empty_name, 0, 0, 0)]),
                (b"f", 0, [])]
    assert requests == expected, requests
    print("Function descriptors, copies and reset sent the expected Metal constants")


def check_buffer_texture(work, fixture, env):
    """Return separate GPU buffer and texture writes to the same packed row."""
    uploads = []
    record_header = struct.Struct("<IIQ")

    def handle(op, payload):
        if op in (6, 7):  # MW_NEWBUF, MW_NEWTEX
            return struct.pack("<Q", struct.unpack_from("<I", payload)[0])
        if op == 10:  # MW_RUN returns the buffers followed by the textures.
            records = {}
            offset = 0
            while offset < len(payload):
                kind, _, size = record_header.unpack_from(payload, offset)
                end = offset + record_header.size + size
                if kind in (1, 2):
                    records[kind] = payload[offset:end]
                offset = end
            uploads.append(records)
            buffer = bytearray(records[1])
            texture = bytearray(records[2])
            buffer[24 + 20:24 + 24] = bytes((21, 22, 23, 24))
            texture[24:28] = bytes((255, 0, 0, 255))
            return buffer + texture
        return b""

    run_fifo_fixture(work, fixture, env, "--buffer-texture", handle)
    expected = bytes((*range(1, 13), 17, 18, 19, 20))
    padded = bytes((0x7f,)) * 8
    expected_buffer = padded * 2 + expected[:8] + padded + expected[8:] + padded
    assert uploads == [{
        1: struct.pack("<IIQII", 1, 0, 56, 1, 0) + expected_buffer,
        2: struct.pack("<IIQII", 2, 0, 24, 1, 0) + expected,
    }], uploads
    print("Buffer texture validation and separate buffer and texture writes passed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clang", default=os.environ.get("INIX_CLANG"), required=not os.environ.get("INIX_CLANG"))
    parser.add_argument("--sdk", default=os.environ.get("INIX_SDK_MACOSX"), required=not os.environ.get("INIX_SDK_MACOSX"))
    parser.add_argument("--run", action="store_true", help="use DXRUN, DXROOT and QEMU from the environment")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
        work = Path(tmp)
        softmtl = work / "softmtl.dylib"
        iosurf = work / "iosurf.dylib"
        fixture = work / "icon563_api"
        env = dict(os.environ, INIX_CLANG=args.clang, INIX_SDK_MACOSX=args.sdk, CC=args.clang)
        subprocess.run(["sh", HERE / "iosurf/build.sh", "--mac", iosurf], env=env, check=True, timeout=30)
        subprocess.run(["sh", HERE / "softmtl/build.sh", args.sdk, softmtl], env=env, check=True, timeout=30)
        subprocess.run([
            args.clang, "--target=arm64-apple-macos14.0", "-isysroot", args.sdk, "-fuse-ld=lld",
            "-fobjc-arc", "-Wall", "-Wextra", "-Werror", "-framework", "Foundation",
            "-framework", "IOSurface", "-framework", "Metal", HERE / "fixtures/icon563_api.m", "-o", fixture,
        ], check=True, timeout=30)
        if args.run:
            env.update(DYLD_INSERT_LIBRARIES=f"{iosurf}:{softmtl}", INIX_IOSURFACE_DIR=str(work / "surfaces"))
            env.pop("INIX_SOFTMTL_GPU", None)
            check_buffer_texture(work, fixture, env)
            check_constant_copies(work, fixture, env)
            subprocess.run(["sh", HERE / "run.sh", "20", fixture], env=env, check=True, timeout=35)
        else:
            print("Built both Darwin shims and the icon API fixture")


if __name__ == "__main__":
    main()
