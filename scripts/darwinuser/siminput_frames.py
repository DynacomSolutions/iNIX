#!/usr/bin/env python3
"""Compare a region of SimFramebuffer pixels before and after a gesture."""
import argparse
import hashlib
import os
from pathlib import Path
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from simlaunch import newest_frame


def read_frame(directory, region):
    path = newest_frame(directory)
    if path is None:
        return None
    with open(path, "rb") as stream:
        raw = stream.read()
    if len(raw) < 20:
        raise ValueError("short frame header")
    magic, width, height, stride, pixel_format = struct.unpack_from("<5I", raw)
    end = 20 + height * stride
    if magic != 0x46424653 or not width or not height or stride < width * 4 or len(raw) != end + 8:
        raise ValueError("invalid SimFramebuffer frame")
    submitted, = struct.unpack_from("<Q", raw, end)
    if not submitted:
        raise ValueError("missing frame submit time")
    # TouchProbe uses the 402x874 point window of the iPhone 17 Pro.
    left, top, right, bottom = region
    x0, x1 = left * width // 402, right * width // 402
    y0, y1 = top * height // 874, bottom * height // 874
    if x0 >= x1 or y0 >= y1:
        raise ValueError("empty frame region")
    digest = hashlib.sha256(struct.pack("<3I", x1 - x0, y1 - y0, pixel_format))
    for y in range(y0, y1):
        start = 20 + y * stride
        digest.update(raw[start + x0 * 4:start + x1 * 4])
    return submitted, digest.hexdigest()


def self_test():
    from contextlib import redirect_stdout
    from io import StringIO
    from tempfile import TemporaryDirectory

    with TemporaryDirectory() as directory:
        path = Path(directory) / "sfbframe-42-last.raw"
        region = (0, 437, 402, 874)
        header = struct.pack("<5I", 0x46424653, 1, 2, 8, int.from_bytes(b"BGRA", "big"))

        def write_frame(pixels, submitted):
            path.write_bytes(header + pixels + struct.pack("<Q", submitted))

        assert read_frame(directory, region) is None
        write_frame(b"abcdPAD1efghPAD2", 100)
        _, before_hash = read_frame(directory, region)
        args = [directory, "--region", *map(str, region), "--after", "200", before_hash, "--timeout", "0"]
        # The next swap can save a frame after input, even if its submit was before input.
        write_frame(b"abcdPAD3ijklPAD4", 199)
        os.utime(path, ns=(2_000_000_000, 2_000_000_000))
        assert path.stat().st_mtime_ns > 200
        assert main(args) == 1, "accepted a pre-input submit with changed pixels"
        write_frame(b"abcdPAD3ijklPAD4", 200)
        assert main(args) == 1, "accepted a submit at the input boundary"
        write_frame(b"xxxxPAD3efghPAD4", 201)
        assert main(args) == 1, "accepted a change outside the target pixels"
        write_frame(b"abcdPAD3ijklPAD4", 201)
        with redirect_stdout(StringIO()) as output:
            assert main(args) == 0
        assert output.getvalue().split()[0] == "201"
        path.write_bytes(header)
        try:
            read_frame(directory, region)
        except ValueError:
            pass
        else:
            raise AssertionError("accepted a truncated frame")
    print("siminput frame self-test: ok")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("directory", nargs="?")
    parser.add_argument("--region", nargs=4, type=int, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    parser.add_argument("--after", nargs=2, metavar=("INPUT_MONOTONIC_NS", "SHA256"))
    parser.add_argument("--timeout", type=float, default=30)
    args = parser.parse_args(argv)
    if args.self_test:
        self_test()
        return 0
    if args.directory is None or args.region is None:
        parser.error("a frame directory and region are required")
    left, top, right, bottom = args.region
    if not (0 <= left < right <= 402 and 0 <= top < bottom <= 874):
        parser.error("the region must fit within 402x874 points")
    cutoff, before_hash = (int(args.after[0]), args.after[1]) if args.after else (0, None)
    if args.after and cutoff <= 0:
        parser.error("a positive gesture timestamp is required")
    deadline = time.monotonic() + args.timeout
    while True:
        try:
            frame = read_frame(args.directory, args.region)
        except (OSError, ValueError):
            frame = None
        if frame is not None and frame[0] > cutoff and frame[1] != before_hash:
            print(*frame)
            return 0
        if time.monotonic() >= deadline:
            return 1
        time.sleep(0.25)


if __name__ == "__main__":
    sys.exit(main())
