#!/usr/bin/env python3
"""sfbraw2png.py IN.raw OUT.png: a SimFramebuffer stand-in frame dump (INIX_SFB_FRAME_DIR; "SFBF", width, height, bytes per row, pixel format as
five little-endian u32, then the rows) as an 8-bit RGBA PNG. 14.INIX-809, 14.INIX-865. Standard library only (runs on the Mac runner).
Pixel formats: 'BGRA' (B, G, R, A bytes) and 'RGBA'. sfbraw2png.py --self-test runs the checks of this tool."""
import os, re, stat, struct, sys, tempfile, zlib

HEADER = struct.Struct("<5I")
SPAWN = re.compile(rb"^lshost: (?:job \S+: )?spawned (.+) pid (\d+)\b")
BACKBOARD_RESTART = re.compile(rb"^lshost: loaded job com\.apple\.backboardd started: pid (\d+) \(run \d+\)$")


def frame_writer_pid(log, executable):
    """Read the latest backboardd PID from this launch attempt."""
    executable = os.fsencode(executable)
    writer = None
    with open(log, "rb") as f:
        for line in f:
            if not line.endswith(b"\n"):
                break
            spawn = SPAWN.match(line)
            restart = BACKBOARD_RESTART.match(line)
            if spawn and spawn[1] == executable:
                writer = int(spawn[2])
            elif restart:
                writer = int(restart[1])
    return writer


def frame_is_fresh(mtime, min_mtime):
    return min_mtime is None or mtime >= min_mtime


def newest_frame(frame_dir, *, frame_pid=None, min_mtime=None):
    """Find the latest completed swapchain dump for the given writer PID, if set."""
    best = None
    with os.scandir(frame_dir) as entries:
        for entry in entries:
            match = re.fullmatch(r"sfbframe-([0-9]+)-last\.raw", entry.name)
            if not match or (frame_pid is not None and int(match[1]) != frame_pid):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISREG(info.st_mode) and frame_is_fresh(info.st_mtime, min_mtime):
                candidate = info.st_mtime_ns, entry.path
                if best is None or candidate > best:
                    best = candidate
    return best[1] if best else None


def read_frame(src):
    with open(src, "rb") as f:
        raw = f.read()
    if len(raw) < HEADER.size:
        raise ValueError(f"{src}: incomplete frame header")
    magic, w, h, bpr, pf = HEADER.unpack_from(raw)
    if magic != 0x46424653:
        raise ValueError(f"{src}: invalid frame magic {magic:#x}")
    if not w or not h or bpr < w * 4:
        raise ValueError(f"{src}: invalid frame geometry {w}x{h}, stride {bpr}")
    frame_end = HEADER.size + h * bpr
    if len(raw) not in (frame_end, frame_end + 8):
        raise ValueError(f"{src}: frame payload length does not match the header")
    return raw, w, h, bpr, pf


def convert(src, dst, *, size=None):
    """Encode the frame, then replace DST atomically or write to stdout if DST is None."""
    raw, w, h, bpr, pf = read_frame(src)
    if size is not None and (w, h) != tuple(size):
        raise ValueError("%s is %dx%d, the screen is %dx%d" % (os.path.basename(src), w, h, size[0], size[1]))
    fmt = pf.to_bytes(4, 'big').decode('latin1')
    if fmt not in ('BGRA', 'RGBA'):
        raise ValueError(f"{src}: unsupported pixel format {fmt!r}")
    rows = []
    for y in range(h):
        start = HEADER.size + y * bpr
        r = raw[start:start + 4 * w]
        if fmt == 'BGRA':
            a = bytearray(r); a[0::4], a[2::4] = r[2::4], r[0::4]; r = bytes(a)
        rows.append(b'\0' + r)
    def chunk(t, d): return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 6, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(b''.join(rows), 6)) + chunk(b'IEND', b'')
    if dst is None:
        sys.stdout.buffer.write(png)
        sys.stdout.buffer.flush()
    else:
        if os.path.lexists(dst) and (not os.path.isfile(dst) or not os.access(dst, os.W_OK)):
            raise OSError(f"cannot write screenshot to {dst}")
        f = tempfile.NamedTemporaryFile(dir=os.path.dirname(os.path.abspath(dst)), prefix=".screenshot-", delete=False)
        try:
            with f:
                f.write(png)
            os.replace(f.name, dst)
        finally:
            try:
                os.unlink(f.name)
            except FileNotFoundError:
                pass
    return w, h, bpr, fmt

def self_test():
    import shutil, subprocess
    d = tempfile.mkdtemp(prefix="sfbraw2png-selftest.")
    bad = []
    try:
        for mtime, fresh in ((99.0, False), (100.0, False), (100.25, False), (100.5, True), (101.0, True)):
            if frame_is_fresh(mtime, 100.5) != fresh:
                bad.append(f"incorrect timestamp filter for mtime {mtime}")
        # 2x2, 12 bytes per row (4 bytes of padding), BGRA: the pixels' B, G, R, A bytes
        rows = [bytes([1, 2, 3, 255, 4, 5, 6, 128]) + b'\xee' * 4, bytes([7, 8, 9, 255, 10, 11, 12, 0]) + b'\xee' * 4]
        src, dst = os.path.join(d, "f.raw"), os.path.join(d, "f.png")
        open(src, 'wb').write(struct.pack('<5I', 0x46424653, 2, 2, 12, int.from_bytes(b'BGRA', 'big')) + b''.join(rows))
        got = convert(src, dst)
        if got != (2, 2, 12, 'BGRA'): bad.append("size or format %r" % (got,))
        png = open(dst, 'rb').read()
        if png[:8] != b'\x89PNG\r\n\x1a\n': bad.append("not a PNG")
        i = png.index(b'IDAT'); n = struct.unpack('>I', png[i - 4:i])[0]
        data = zlib.decompress(png[i + 4:i + 4 + n])
        want = b'\0' + bytes([3, 2, 1, 255, 6, 5, 4, 128]) + b'\0' + bytes([9, 8, 7, 255, 12, 11, 10, 0])
        if data != want: bad.append("pixels %r, want %r" % (data, want))
        header = struct.pack("<5I", 0x46424653, 2, 2, 12, int.from_bytes(b"BGRA", "big"))
        with open(src, "ab") as f:
            f.write(struct.pack("<Q", 123))
        if convert(src, dst) != got or open(dst, "rb").read() != png:
            bad.append("the submit timestamp changed the PNG")
        for raw in (header[:19], bytes(20), header + rows[0], header + b"".join(rows) + b"x",
                    struct.pack("<5I", 0x46424653, 2, 2, 4, int.from_bytes(b"BGRA", "big")),
                    struct.pack("<5I", 0x46424653, 2, 0, 12, int.from_bytes(b"BGRA", "big"))):
            open(src, "wb").write(raw)
            try:
                convert(src, dst)
                bad.append("invalid frame accepted")
            except ValueError:
                if open(dst, "rb").read() != png:
                    bad.append("invalid frame replaced the PNG")
        with open(src, "wb") as f:
            f.write(struct.pack("<5I", 0x46424653, 2, 2, 12, int.from_bytes(b"ZZZZ", "big")) + b"".join(rows))
        result = subprocess.run([sys.executable, "-I", __file__, src, dst], capture_output=True, timeout=5)
        if result.returncode == 0 or b"unsupported pixel format 'ZZZZ'" not in result.stderr:
            bad.append(f"unexpected CLI result for an unknown format: {result}")
        if open(dst, "rb").read() != png:
            bad.append("unknown format replaced the PNG")
    finally:
        shutil.rmtree(d, ignore_errors=True)
    for b in bad: print("sfbraw2png self-test: FAIL " + b)
    print("sfbraw2png self-test: %s" % ("FAIL" if bad else "ok"))
    return 1 if bad else 0

if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]: sys.exit(self_test())
    if len(sys.argv) != 3: sys.exit("usage: sfbraw2png.py IN.raw OUT.png | --self-test")
    try:
        w, h, bpr, fmt = convert(sys.argv[1], sys.argv[2])
    except (OSError, ValueError) as e:
        sys.exit(f"sfbraw2png: {e}")
    print(f"sfbraw2png: {sys.argv[1]} {w}x{h} bpr {bpr} format {fmt!r} -> {sys.argv[2]}")
