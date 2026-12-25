#!/usr/bin/env python3
"""Check both fx719 bicubic impulse kernels through libinixmtl on Lavapipe."""
import ctypes as C
import os
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gate611

CAPTURE = HERE.parents[1] / "docs/research/artifacts/inix-719"
SIDE = 16
GRID = 64
POINTS = ((7, 7), (8, 7), (7, 8), (8, 8))


def float32_to_half_rna(sample):
    """Round a float32 value to binary16 with subnormals preserved and ties away from zero."""
    bits = struct.unpack("<I", struct.pack("<f", sample))[0]
    ab = bits & 0x7FFFFFFF
    sign = (bits >> 16) & 0x8000
    if ab >= 0x47800000:
        v = 0x7E00 if ab > 0x7F800000 else 0x7C00
    elif ab < 0x38800000:
        exp = ab >> 23
        if exp < 102:
            v = 0
        else:
            sig = 0x00800000 | (ab & 0x007FFFFF)
            shift = 126 - exp
            v = (sig + (1 << (shift - 1))) >> shift
    else:
        v = ((ab - 0x38000000) + 0x1000) >> 13
    return struct.unpack("<e", struct.pack("<H", v | sign))[0]


def expected(half):
    # Each nonzero texel contributes to one channel. Use exact integer
    # weights with denominator 8192 for the fixture's 1/32 phase grid.
    def weight(phase, texel):
        cell, f = divmod(phase, 32)
        square = f * f
        cube = round(f * square / 8)
        weights = (
            -cube + 8 * square - 128 * f,
            8192 + 3 * cube - 20 * square,
            -3 * cube + 16 * square + 128 * f,
            cube - 4 * square,
        )
        return weights[texel - cell - 5]

    for y in range(GRID):
        for x in range(GRID):
            for tx, ty in POINTS:
                value = weight(x, tx) * weight(y, ty)
                if half:
                    yield float32_to_half_rna(value / 8192**2)
                else:
                    quantised = (value * 4080 + 8192**2 // 2) // 8192**2
                    yield min(4080, max(0, quantised)) / 4080


def main(library):
    if "INIX_FX719_METALLIB" in os.environ:
        override = os.environ["INIX_FX719_METALLIB"]
        metallib_path = Path(override) if override else None
        if metallib_path is None or not metallib_path.is_file():
            print(f"ERROR: INIX_FX719_METALLIB does not point to a file: {override!r}", file=sys.stderr)
            sys.exit(1)
    else:
        metallib_path = CAPTURE / "libs/fx719a.metallib"
        if not metallib_path.is_file():
            print(
                f"SKIP: precompiled Apple metallib absent at {metallib_path} "
                "(clean OSS tree contains no committed Apple metallibs)"
            )
            return
    runtime = C.CDLL(str(Path(library).resolve()))
    p, size, i, u32, u64 = C.c_void_p, C.c_size_t, C.c_int, C.c_uint32, C.c_uint64
    void = None
    signatures = {
        "device_create": (p, p, size),
        "device_name": (C.c_char_p, p),
        "library_create": (p, p, p, size, p, size),
        "function_create": (p, p, C.c_char_p, p, i, p, size),
        "compute_create": (p, p, p, p, size),
        "texture_create": (p, p, i, i, i, i, p, size),
        "texture_replace": (i, p, i, i, i, i, p, size),
        "texture_index": (u32, p),
        "buffer_create": (p, p, size, p),
        "buffer_address": (u64, p),
        "buffer_contents": (p, p),
        "cmd_create": (p, p),
        "cmd_set_compute": (void, p, p),
        "cmd_set_texture": (void, p, i, i, u32),
        "cmd_set_buffer": (void, p, i, i, u64),
        "cmd_set_safety": (void, p, u64, u64),
        "cmd_dispatch": (i, p, u32, u32, u32, u32, u32, u32, i),
        "cmd_commit": (i, p),
        "cmd_error": (C.c_char_p, p),
        "cmd_release": (void, p),
        "buffer_release": (void, p),
        "texture_release": (void, p),
        "compute_release": (void, p),
        "function_release": (void, p),
        "library_release": (void, p),
    }
    api = {}
    for name, (result, *args) in signatures.items():
        fn = getattr(runtime, "im_" + name)
        fn.restype = result
        fn.argtypes = args
        api[name] = fn

    error = C.create_string_buffer(600)
    err = (error, len(error))
    device = api["device_create"](*err)
    assert device, error.value
    device_name = api["device_name"](device).decode()
    assert "llvmpipe" in device_name.lower(), device_name
    metallib = metallib_path.read_bytes()
    lib = api["library_create"](device, metallib, len(metallib), *err)
    assert lib, error.value
    capture, _, _ = gate611.read(str(CAPTURE / "mac-capture-xcode27.txt"))
    for name, half, fmt, scalar, max_diff in (
        ("fx_bicubic_imp", False, 70, "f", 283),
        ("fx_bicubic_imp_h", True, 115, "e", 1033),
    ):
        tex = api["texture_create"](device, fmt, SIDE, SIDE, 1, *err)
        fn = api["function_create"](lib, name.encode(), None, 0, *err)
        assert tex and fn, error.value
        pipeline = api["compute_create"](device, fn, *err)
        assert pipeline, error.value
        lane_size = 2 if half else 1
        pixels = bytearray(SIDE * SIDE * 4 * lane_size)
        for channel, (x, y) in enumerate(POINTS):
            at = ((y * SIDE + x) * 4 + channel) * lane_size
            pixels[at:at + lane_size] = b"\x00\x3c" if half else b"\xff"
        assert api["texture_replace"](tex, 0, 0, SIDE, SIDE, bytes(pixels), SIDE * 4 * lane_size) == 0
        reference = b"".join(struct.pack("<" + scalar, v) for v in expected(half))
        result = api["buffer_create"](device, len(reference), bytes(len(reference)))
        flags = api["buffer_create"](device, 8, bytes(8))
        cmd = api["cmd_create"](device)
        assert result and flags and cmd
        api["cmd_set_compute"](cmd, pipeline)
        api["cmd_set_texture"](cmd, 2, 0, api["texture_index"](tex))
        api["cmd_set_buffer"](cmd, 2, 0, api["buffer_address"](result))
        api["cmd_set_safety"](cmd, api["buffer_address"](flags), 0)
        assert api["cmd_dispatch"](cmd, GRID * GRID, 1, 1, 64, 1, 1, 1) == 0, api["cmd_error"](cmd)
        assert api["cmd_commit"](cmd) == 0, api["cmd_error"](cmd)
        assert C.string_at(api["buffer_contents"](flags), 8) == bytes(8)
        actual = C.string_at(api["buffer_contents"](result), len(reference))
        values = list(struct.iter_unpack("<" + scalar, actual))
        gold = list(struct.iter_unpack("<" + scalar, reference))
        mac = list(struct.iter_unpack("<" + scalar, capture["fx719@macosx:" + name]["buf0"]))
        different = sum(a != b for a, b in zip(values, gold, strict=True))
        mac_diff = sum(a != b for a, b in zip(values, mac, strict=True))
        assert different == 0, (name, different)
        assert mac_diff <= max_diff, (name, mac_diff)
        print(f"{device_name}: {name} arithmetic exact, {len(values) - mac_diff}/{len(values)} Mac components exact")
        api["cmd_release"](cmd)
        api["buffer_release"](flags)
        api["buffer_release"](result)
        api["texture_release"](tex)
        api["compute_release"](pipeline)
        api["function_release"](fn)
    api["library_release"](lib)


if __name__ == "__main__":
    main(sys.argv[1])
