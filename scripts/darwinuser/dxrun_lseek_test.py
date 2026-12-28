#!/usr/bin/env python3
"""Regression test for Darwin lseek(2) SEEK_HOLE (3) / SEEK_DATA (4) under dxrun (mo-i5mkt6).

Compiles scripts/darwinuser/fixtures/arm64_lseek.S into a minimal freestanding
ARM64 Mach-O binary (no Apple files, SDK, or libc) and runs it under dxrun,
natively on Linux ARM64 or with --qemu PATH on x86-64 Linux.
"""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import runpy
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "fixtures" / "arm64_lseek.S"
CHUNK = 65536
MH_MAGIC_64 = 0xFEEDFACF
EINVAL = 22
ENXIO = 6


def make_dense_dylib(size=CHUNK):
    buf = bytearray(((i * 37 + 13) | 1) & 0xFF for i in range(size))
    struct.pack_into("<8I", buf, 0, MH_MAGIC_64, 0x0100000C, 0, 6, 0, 0, 0, 0)
    return bytes(buf)


def build_probe(work):
    cc = os.environ.get("CC", "clang")
    obj = work / "arm64_lseek.o"
    subprocess.run([cc, "--target=arm64-apple-macos14", "-c", SOURCE, "-o", obj], check=True)
    macho = runpy.run_path(str(HERE / "pac676.py"))
    probe = work / "lseek-probe"
    probe.write_bytes(macho["wrap"](macho["text_of"](obj.read_bytes()), subtype=0))
    probe.chmod(0o755)
    return probe


def run_test(work, args):
    probe = build_probe(work)
    users = work / "Users"
    users.mkdir()
    dense_bytes = make_dense_dylib()
    dense_sha = hashlib.sha256(dense_bytes).hexdigest()
    (users / "dense.dylib").write_bytes(dense_bytes)
    (users / "link.dylib").symlink_to("dense.dylib")

    sparse_path = users / "sparse.bin"
    with open(sparse_path, "wb") as f:
        f.truncate(CHUNK * 3)
        f.seek(CHUNK)
        f.write(b"\x5a" * CHUNK)

    env = {k: v for k, v in os.environ.items() if not k.startswith(("DXRUN", "DXTRAP", "QEMU"))}
    dxrun = os.environ.get("DXRUN")
    if not dxrun:
        dxrun = work / "dxrun"
        subprocess.run(["sh", HERE / "build.sh", dxrun], stdout=subprocess.DEVNULL, check=True)
    env.update(DXRUN=str(dxrun), DXROOT=str(work), DXRUN_NO_SCOPE="1", DXRUN_CACHE="0")
    if args.qemu:
        cpu = os.environ.get("DXRUN_QEMU_CPU", "neoverse-n2,pauth-impdef=on")
        env.update(QEMU=args.qemu, DXRUN_QEMU_CPU=cpu)

    proc = subprocess.run(["sh", args.launcher, "30", "/lseek-probe"], stdout=subprocess.PIPE, env=env, check=True, timeout=60)
    if len(proc.stdout) != 144:
        raise ValueError(f"unexpected reply length {len(proc.stdout)} (expected 144)")
    vals = struct.unpack("<18Q", proc.stdout)
    pairs = [(vals[i], vals[i + 1]) for i in range(0, len(vals), 2)]
    dense_end, dense_hole, dense_data, invalid_w, upper_hole, sp_h0, sp_d0, sp_h1, sp_d2 = pairs

    # (a) Dense file checks.
    assert dense_end == (CHUNK, 0), f"dense SEEK_END: {dense_end}"
    assert dense_hole == (CHUNK, 0), f"dense SEEK_HOLE(3): {dense_hole} (expected ({CHUNK}, 0))"
    assert dense_data == (0, 0), f"dense SEEK_DATA(4): {dense_data} (expected (0, 0))"
    assert upper_hole == (CHUNK, 0), f"dense SEEK_HOLE(3|1<<32): {upper_hole} (expected ({CHUNK}, 0))"

    # (d) Invalid whence -> EINVAL.
    assert invalid_w == (EINVAL, 1), f"invalid whence(5): {invalid_w} (expected ({EINVAL}, 1))"

    # (b) Sparse file checks. Filesystems that support holes return (0, 0), (CHUNK, 0),
    # (2*CHUNK, 0), (ENXIO, 1). Filesystems without sparse-hole support behave as dense.
    if sp_h0 == (0, 0):
        assert sp_d0 == (CHUNK, 0), f"sparse SEEK_DATA(0): {sp_d0} (expected ({CHUNK}, 0))"
        assert sp_h1 == (CHUNK * 2, 0), f"sparse SEEK_HOLE(64K): {sp_h1} (expected ({CHUNK * 2}, 0))"
        assert sp_d2 == (ENXIO, 1), f"sparse SEEK_DATA(128K): {sp_d2} (expected ({ENXIO}, 1))"
        sparse_mode = "hole-aware"
    else:
        assert sp_h0 == (CHUNK * 3, 0), f"dense-fs sparse SEEK_HOLE(0): {sp_h0}"
        assert sp_d0 == (0, 0), f"dense-fs sparse SEEK_DATA(0): {sp_d0}"
        sparse_mode = "dense-fs"

    # (c) libcopyfile-equivalent sparse copy checks (direct file and symlink target).
    for name in ("dense_copy.dylib", "link_copy.dylib"):
        copied = (users / name).read_bytes()
        copied_sha = hashlib.sha256(copied).hexdigest()
        magic = struct.unpack_from("<I", copied, 0)[0] if len(copied) >= 4 else 0
        assert magic == MH_MAGIC_64, f"{name}: bad Mach-O magic {magic:#x} (zero-filled?)"
        assert copied_sha == dense_sha, f"{name}: sha256 {copied_sha} != {dense_sha}"

    print(f"dxrun_lseek_test.py: ok (dense, sparse={sparse_mode}, copyfile sha256={dense_sha[:12]}, invalid whence EINVAL)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launcher", type=Path, default=HERE / "run.sh", help="run.sh or installed darwin-run")
    parser.add_argument("--qemu", help="QEMU binary on x86 Linux")
    args = parser.parse_args()
    native = platform.machine() in ("aarch64", "arm64")
    if platform.system() != "Linux" or native == bool(args.qemu):
        parser.error("requires native Linux ARM64, or Linux x86 with --qemu PATH")
    with tempfile.TemporaryDirectory() as tmp:
        run_test(Path(tmp), args)


if __name__ == "__main__":
    main()
