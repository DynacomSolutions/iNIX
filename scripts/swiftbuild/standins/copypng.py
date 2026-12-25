#!/usr/bin/env python3 -I
"""Linux `copypng` stand-in (3.INIX-537): Swift Build's CopyPNGFile task, `copypng [-compress] [-strip-PNG-text] INPUT OUTPUT`, run for every PNG resource of an
iOS, tvOS or watchOS target (Xcode's IPHONE_OPTIMIZE_OPTIONS add nothing else). Without -compress Apple's tool copies the file, dropping the tEXt, zTXt and
iTXt chunks with -strip-PNG-text; this does the same. -compress (Apple's CgBI form, COMPRESS_PNG_FILES=YES) has no Linux implementation and is refused,
so to_pif.py sets COMPRESS_PNG_FILES=NO.
"""
import os, struct, sys

TEXT = {b"tEXt", b"zTXt", b"iTXt"}


def strip_text(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n": raise ValueError("not a PNG file")
    out, i = [data[:8]], 8
    while i < len(data):
        n, kind = struct.unpack(">I4s", data[i:i + 8]); end = i + 12 + n
        if end > len(data): raise ValueError("truncated chunk")
        if kind not in TEXT: out.append(data[i:end])
        i = end
    return b"".join(out)


def main(argv):
    flags = [a for a in argv if a.startswith("-")]; pos = [a for a in argv if not a.startswith("-")]
    if set(flags) - {"-compress", "-strip-PNG-text"} or len(pos) != 2: sys.exit("copypng stand-in: usage copypng [-strip-PNG-text] INPUT OUTPUT")
    if "-compress" in flags: sys.exit(f"{pos[0]}: error: copypng -compress (COMPRESS_PNG_FILES=YES) is not supported by the Linux stand-in")
    data = open(pos[0], "rb").read()
    try: data = strip_text(data) if "-strip-PNG-text" in flags else data
    except (ValueError, struct.error) as e: sys.exit(f"{pos[0]}: error: {e}")
    os.makedirs(os.path.dirname(os.path.abspath(pos[1])), exist_ok=True)
    open(pos[1], "wb").write(data)


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        import tempfile, zlib
        chunk = lambda k, d: struct.pack(">I", len(d)) + k + d + struct.pack(">I", zlib.crc32(k + d))
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", b"\0" * 13) + chunk(b"tEXt", b"a\0b") + chunk(b"IEND", b"")
        with tempfile.TemporaryDirectory() as t:
            open(t + "/a.png", "wb").write(png)
            main(["-strip-PNG-text", t + "/a.png", t + "/o/b.png"]); assert open(t + "/o/b.png", "rb").read() == png.replace(chunk(b"tEXt", b"a\0b"), b"")
            main([t + "/a.png", t + "/c.png"]); assert open(t + "/c.png", "rb").read() == png
            try: main(["-compress", t + "/a.png", t + "/d.png"]); raise AssertionError("expected refusal")
            except SystemExit as e: assert "not supported" in str(e)
        print("self-test ok")
    else: main(sys.argv[1:])
