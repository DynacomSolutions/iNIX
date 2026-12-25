"""Guard for Apple's TextureConverter.exe (4.INIX-232). Standard library only; the stand-in (standin.py) and the pipeline (pipeline.py) call `guard` before the tool runs.

The Windows tool crashes with a page fault (exit 5, no message) when the compressor cannot write the format or the format name is unknown, and it exits 3 with no
message for a float source into BC7. The tables below were measured on all 6 compressors by 42 formats under Wine (docs/research/inix-232-wine-texture-metal-coverage.md,
section `matrix` of docs/research/artifacts/inix-232/manifest.json); `guard` refuses those pairs with a message before the tool starts. Exit 0 is not enough either: `ok_output` also needs
the output file and no `Error:` line (a float-to-EXR convert prints `Error: EXR File format does not support ...` and exits 0 with no file).
"""
import os, pathlib

ASTC = ["ASTC%dx%d" % s for s in ((4, 4), (5, 4), (5, 5), (6, 5), (6, 6), (8, 5), (8, 6), (8, 8), (10, 5), (10, 6), (10, 8), (10, 10), (12, 10), (12, 12))]
BY_COMPRESSOR = {
    "ARM": ASTC + [a + "_HDR" for a in ASTC],
    "ETC2COMP": ["EAC_R11", "EAC_RG11", "EAC_RGBA8", "ETC2_RGB8", "ETC2_RGB8A1"],
    "ISPC": ASTC[:8] + ["BC1", "BC3", "BC4", "BC5", "BC6U", "BC7", "ETC2_RGB8"],
    "NVTT": ["BC1", "BC2", "BC3", "BC4", "BC5", "BC6S", "BC6U", "BC7", "EAC_R11", "EAC_RGBA8", "ETC2_RGB8"],
    "STB": ["BC1", "BC3", "BC4", "BC5"],
}
UNCOMPRESSED = ["BGRA8", "R16", "R32", "R8", "RG16", "RG32", "RG8", "RGB16", "RGB32", "RGB8", "RGBA16", "RGBA32", "RGBA8"]
COMPRESSED = sorted({f for fs in BY_COMPRESSOR.values() for f in fs})
FLOAT_SOURCES = (".exr", ".hdr")
HDR_FORMATS = ("BC6S", "BC6U") + tuple(a + "_HDR" for a in ASTC)
OUTPUT_EXT = (".ktx2", ".ktx", ".dds", ".h", ".exr", ".png", ".tga", ".bmp")


class TextureError(Exception):
    pass


def options(argv):
    """(option dict, positional arguments) of a TextureConverter command line; `--flag` is True."""
    o, pos = {}, []
    for a in argv:
        if a.startswith("--"):
            k, _, v = a[2:].partition("="); o[k] = v if _ else True
        else: pos.append(a)
    return o, pos


def _vk(path):
    """vkFormat of a KTX2 file, or None when it is not one or cannot be read."""
    try:
        with open(path, "rb") as f: h = f.read(16)
        return int.from_bytes(h[12:16], "little") if h[:12] == b"\xabKTX 20\xbb\r\n\x1a\n" else None
    except OSError: return None


def guard(argv):
    """Return the list of reasons the command line must not be run; empty when it is safe. No file is read."""
    o, pos = options(argv)
    mode, fmt, comp, bad = str(o.get("mode", "Compress")).capitalize(), o.get("compression_format"), o.get("compressor", "Auto"), []
    if mode not in ("Compare", "Compress", "Convert", "Decompress", "Examine"): return [f"unknown --mode={mode}"]
    if not pos: return ["no input file"]
    if mode == "Decompress":  # the default decompressor is the GPU one, which has no device under Wine; NVTT crashes on ASTC input
        dc, vk = o.get("decompressor", "Auto"), _vk(pos[0])
        if dc == "GPU": bad.append("--decompressor=GPU needs a GPU; use ARM (ASTC) or NVTT (BC)")
        if dc == "NVTT" and vk is not None and (157 <= vk <= 183 or 1000066000 <= vk <= 1000066013): bad.append("--decompressor=NVTT crashes on ASTC input (exit 5); use ARM")
        return bad
    if mode in ("Examine", "Compare"): return bad
    exts = [pathlib.PurePath(p).suffix.lower() for p in pos]
    if fmt is None or fmt is True: bad.append("--compression_format is required")
    elif mode == "Convert" and fmt not in UNCOMPRESSED + COMPRESSED: bad.append(f"unknown --compression_format={fmt} (the tool crashes on it)")
    elif mode == "Compress" and fmt not in COMPRESSED: bad.append(f"--compression_format={fmt} is not a compressed format ({'uncompressed: use --mode=convert' if fmt in UNCOMPRESSED else 'the tool crashes on an unknown name'})")
    if comp != "Auto" and comp not in BY_COMPRESSOR: bad.append(f"unknown --compressor={comp}")
    elif comp != "Auto" and mode == "Compress" and fmt in COMPRESSED and fmt not in BY_COMPRESSOR[comp]:
        bad.append(f"compressor {comp} cannot write {fmt} (the tool crashes, exit 5); use " + ", ".join(c for c, fs in BY_COMPRESSOR.items() if fmt in fs))
    if mode == "Compress" and fmt == "BC7" and any(e in FLOAT_SOURCES for e in exts) and not o.get("rgbm_encoding"):
        bad.append("BC7 from a float source (.exr, .hdr) fails with exit 3 and no message; use BC6U or ASTC HDR, or --rgbm_encoding")
    if len(pos) > 1 and not any(o.get(b) for b in ("build_array", "build_cubemap", "build_volume", "build_mips")): bad.append("several inputs need --build_array, --build_cubemap, --build_volume or --build_mips")
    if ".ktx" in exts and mode == "Compress": bad.append("a KTX 1 input cannot be recompressed (the tool fails); convert from PNG, KTX2 or DDS")
    out = pathlib.PurePath(str(o.get("output", ""))).suffix.lower()
    if out == ".exr" and not (mode == "Convert" and fmt == "RGBA16" and str(o.get("max_mipmaps")) == "1"):
        bad.append("EXR output works only as --mode=convert --compression_format=RGBA16 --max_mipmaps=1 (else the tool prints an error and writes nothing)")
    if o.get("mipmap_filter") not in (None, "Box", "Kaiser", "Triangle"): bad.append(f"--mipmap_filter={o['mipmap_filter']}: only Box, Kaiser, Triangle")
    return bad


def ok_output(rc, log, output):
    """None when a run produced its texture; else why not (exit code, an Error: line with exit 0, or a missing or empty file)."""
    if rc != 0: return f"exit code {rc}" + (" (page fault in the tool)" if rc == 5 else "")
    err = next((l.strip() for l in log.splitlines() if l.lstrip().startswith("Error")), "")
    if err: return err[:200]
    if output and not (os.path.isfile(output) and os.path.getsize(output) > 0): return f"{output} was not written"
    return None


def set_premultiplied_flag(path, premultiplied):
    """4.INIX-428: write the alpha-premultiplied bit (bit 0 of the flags byte, offset 15 of the data format descriptor) of a KTX2 file to PREMULTIPLIED. Returns True when the file was changed.
    The Windows build of TextureConverter leaves that bit uninitialised unless --alpha_mode=Premultiply: it came out 0 or 1 depending on the length of the output path (0 up to 10 characters, 1 beyond, for
    swatch.png to ASTC4x4), while the macOS build wrote 1 only for Premultiply in all 70 cases of examples/texture-fixtures (docs/research/inix-428-texture-oracle.md). Other files are left alone."""
    try:
        with open(path, "r+b") as f:
            h = f.read(52)
            if len(h) < 52 or h[:12] != b"\xabKTX 20\xbb\r\n\x1a\n": return False
            f.seek(48); off, ln = int.from_bytes(f.read(4), "little"), int.from_bytes(f.read(4), "little")
            if ln < 16 or off < 80: return False
            f.seek(off + 15); b = f.read(1)[0]; n = (b | 1) if premultiplied else (b & ~1)
            if n == b: return False
            f.seek(off + 15); f.write(bytes([n])); return True
    except OSError: return False
