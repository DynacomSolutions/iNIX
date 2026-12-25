#!/usr/bin/env python3
"""14.INIX-821 Slice 2 verifier and offline self-test for ws821_linux.sh.

Checks winprobe output, wshost window and activation tracking, and the CPU
window snapshot PNG written by winprobe.m. Status-item mode checks the
AppKit life cycle and the WindowServer connection.

Usage:
  python3 -I scripts/darwinuser/ws752/ws821_check.py RUN_LOG SNAP_PNG
  python3 -I scripts/darwinuser/ws752/ws821_check.py --status-item RUN_LOG
  python3 -I scripts/darwinuser/ws752/ws821_check.py --self-test
"""
import os
import re
import struct
import sys
import tempfile
import zlib

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_COLOUR_FORMATS = {
    0: (1, (1, 2, 4, 8, 16)),
    2: (3, (8, 16)),
    3: (1, (1, 2, 4, 8)),
    4: (2, (8, 16)),
    6: (4, (8, 16)),
}
# Adam7 passes in stream order: start column, start row, column step, row step.
ADAM7_PASSES = (
    (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
    (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2),
)


def scanline_layout(width: int, height: int, bits_per_pixel: int, interlace: int):
    """Yield the row count and filtered row size for each non-empty pass."""
    passes = ADAM7_PASSES if interlace else ((0, 0, 1, 1),)
    for x, y, dx, dy in passes:
        if width > x and height > y:
            columns = (width - x + dx - 1) // dx
            rows = (height - y + dy - 1) // dy
            yield rows, 1 + (columns * bits_per_pixel + 7) // 8


def snapshot_size(data: bytes, max_decoded: int):
    """Read PNG dimensions after validating the chunks and filtered scanlines."""
    if not data.startswith(PNG_SIG):
        return None
    pos = len(PNG_SIG)
    size = None
    idat = bytearray()
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, pos)
        end = pos + 12 + length
        if end > len(data):
            return None
        crc, = struct.unpack_from(">I", data, end - 4)
        if zlib.crc32(data[pos + 4:end - 4]) != crc:
            return None
        if pos == len(PNG_SIG):
            if kind != b"IHDR" or length != 13:
                return None
            width, height, depth, colour, compression, filter_method, interlace = struct.unpack_from(
                ">IIBBBBB", data, pos + 8
            )
            size = (width, height)
            if not (0 < width < 2**31 and 0 < height < 2**31):
                return None
            if colour not in PNG_COLOUR_FORMATS or compression or filter_method or interlace not in (0, 1):
                return None
            channels, depths = PNG_COLOUR_FORMATS[colour]
            if depth not in depths:
                return None
            layout = list(scanline_layout(width, height, depth * channels, interlace))
            expected_bytes = sum(rows * row_size for rows, row_size in layout)
            if expected_bytes > max_decoded:
                return None
        elif kind == b"IHDR":
            return None
        if kind == b"IDAT":
            idat.extend(data[pos + 8:end - 4])
        if kind == b"IEND":
            if length != 0 or end != len(data) or not idat:
                return None
            decoder = zlib.decompressobj()
            try:
                scanlines = decoder.decompress(idat, expected_bytes + 1)
            except zlib.error:
                return None
            if len(scanlines) != expected_bytes or not decoder.eof or decoder.unused_data:
                return None
            offset = 0
            for rows, row_size in layout:
                end_of_pass = offset + rows * row_size
                if any(scanlines[i] > 4 for i in range(offset, end_of_pass, row_size)):
                    return None
                offset = end_of_pass
            return size
        pos = end
    return None


def check_windowserver(lines: list[str]) -> list[str]:
    errors = []

    if not any(l == 'wshost: look-up "com.apple.windowserver.active"' for l in lines):
        errors.append("wshost did not serve com.apple.windowserver.active")
    if any(l == 'lshost: unknown "com.apple.windowserver.active"' for l in lines):
        errors.append("lshost refused com.apple.windowserver.active")
    return errors


def check_run(log_text: str, png_bytes: bytes | None, expect_w: int = 320, expect_h: int = 200):
    lines = log_text.splitlines()
    errors = check_windowserver(lines)

    for req in ("start", "app created", "policy set 0", "launched", "activated", "app active 1", "finish"):
        if f"winprobe: {req}" not in lines:
            errors.append(f"missing 'winprobe: {req}'")

    wn = None
    for l in lines:
        m = re.match(r"^winprobe: window created number (\d+)$", l)
        if m:
            wn = int(m.group(1))
            break
    if wn is None or wn <= 0:
        errors.append(f"window created number missing or not positive ({wn})")
    else:
        if f"winprobe: window visible 1 key 1 number {wn}" not in lines:
            errors.append(f"missing 'winprobe: window visible 1 key 1 number {wn}'")
        if f"wshost: window {wn} created" not in lines:
            errors.append(f"wshost did not log 'window {wn} created'")
        if not any(re.match(rf"^wshost: window {wn} bounds \d+,\d+ \d+x\d+$", l) for l in lines):
            errors.append(f"wshost did not track bounds for window {wn}")
        if f"wshost: window {wn} ordered front" not in lines:
            errors.append(f"wshost did not track order-front for window {wn}")

    if not any(re.match(r"^wshost: app activated \(cid 0x[0-9a-f]+ asn 0x[0-9a-f]+ pid \d+\)$", l) for l in lines):
        errors.append("wshost did not log app activation")

    snap_match = None
    for l in lines:
        m = re.match(
            r"^winprobe: snapshot (\d+)x(\d+) opaque (\d+) nonbg (\d+) fnv ([0-9a-f]{16})$",
            l,
        )
        if m:
            snap_match = m
            break
    if not snap_match:
        errors.append("missing CPU window snapshot line")
    else:
        sw, sh, opaque, nonbg = (int(snap_match.group(i)) for i in (1, 2, 3, 4))
        if (sw, sh) != (expect_w, expect_h):
            errors.append(f"snapshot size {sw}x{sh}, want {expect_w}x{expect_h}")
        if opaque <= 0:
            errors.append("snapshot has 0 opaque pixels")
        if nonbg <= 0:
            errors.append("snapshot has 0 non-background pixels")

    png_line = None
    for l in lines:
        m = re.match(r"^winprobe: snapshot png (\d+) bytes (\d+)$", l)
        if m:
            png_line = (int(m.group(1)), int(m.group(2)))
            break
    if png_line is None or png_line[0] != 1 or png_line[1] <= 0:
        errors.append(f"snapshot PNG write failed ({png_line})")

    if png_bytes is None:
        errors.append("snapshot PNG file is missing")
    else:
        if png_line and png_line[1] != len(png_bytes):
            errors.append(f"snapshot PNG size {len(png_bytes)} bytes, log reports {png_line[1]}")
        # PNG permits at most 8 bytes per pixel and 7 filter bytes per row across interlace passes.
        ihdr = snapshot_size(png_bytes, (8 * expect_w + 7) * expect_h)
        if ihdr is None:
            errors.append("snapshot file is not a valid PNG")
        elif ihdr != (expect_w, expect_h):
            errors.append(f"snapshot PNG IHDR {ihdr[0]}x{ihdr[1]}, want {expect_w}x{expect_h}")

    if not errors:
        lifecycle = (
            "start", "app created", "policy set 0", f"window created number {wn}",
            "launched", "activated", f"window visible 1 key 1 number {wn}", "app active 1",
            snap_match.group()[len("winprobe: "):], f"snapshot png 1 bytes {png_line[1]}", "finish",
        )
        probe_lines = iter(line for line in lines if line.startswith("winprobe: "))
        for event in lifecycle:
            if f"winprobe: {event}" not in probe_lines:
                errors.append(f"window lifecycle is out of order at 'winprobe: {event}'")
                break
    return errors, wn


STATUS_ITEM_STEPS = (
    "start",
    "configured",
    "hidden",
    "shown",
    "removed",
)


def check_status_item(log_text: str) -> list[str]:
    lines = log_text.splitlines()
    errors = check_windowserver(lines)
    prefix = "winprobe: status item "
    steps = tuple(line.removeprefix(prefix) for line in lines if line.startswith(prefix))
    if steps != STATUS_ITEM_STEPS:
        errors.append(f"status item steps {steps!r}, expected {STATUS_ITEM_STEPS!r}")
    return errors


def _make_png(w: int, h: int, *, scanlines: bytes | None = None, corrupt_idat: bool = False) -> bytes:
    ihdr_data = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    if scanlines is None:
        scanlines = bytes(h * (1 + w * 4))
    idat = zlib.compress(scanlines)
    if corrupt_idat:
        # Damage the zlib checksum before computing the PNG chunk CRCs.
        idat = idat[:-1] + bytes([idat[-1] ^ 1])
    split = len(idat) // 2
    return (PNG_SIG + chunk(b"IHDR", ihdr_data) + chunk(b"IDAT", idat[:split])
            + chunk(b"IDAT", idat[split:]) + chunk(b"IEND", b""))


GOOD_LOG = "\n".join([
    'wshost: look-up "com.apple.windowserver.active"',
    "winprobe: start",
    "winprobe: app created",
    "winprobe: policy set 0",
    "wshost: window 56 created",
    "winprobe: window created number 56",
    "wshost: window 56 bounds 100,868 320x232",
    "winprobe: launched",
    "wshost: window 56 ordered front",
    "wshost: app activated (cid 0x21817 asn 0x1001 pid 1669)",
    "winprobe: activated",
    "winprobe: window visible 1 key 1 number 56",
    "winprobe: app active 1",
    "winprobe: snapshot 320x200 opaque 6715 nonbg 6400 fnv fd3f537a06e28494",
    f"winprobe: snapshot png 1 bytes {len(_make_png(320, 200))}",
    "winprobe: finish",
])


def self_test() -> int:
    good_png = _make_png(320, 200)
    truncated_png = _make_png(320, 200, scanlines=b"\x00")
    row_size = 1 + 320 * 4
    invalid_filter_png = _make_png(320, 200, scanlines=bytes(199 * row_size) + b"\x05" + bytes(row_size - 1))
    cases = [
        ("good slice 2 log and PNG pass", GOOD_LOG, good_png, True),
        ("refused windowserver.active fails", GOOD_LOG + '\nlshost: unknown "com.apple.windowserver.active"', good_png, False),
        ("window number 0 fails", GOOD_LOG.replace("window created number 56", "window created number 0"), good_png, False),
        ("window visible 0 fails", GOOD_LOG.replace("visible 1 key 1", "visible 0 key 1"), good_png, False),
        ("window key 0 fails", GOOD_LOG.replace("visible 1 key 1", "visible 1 key 0"), good_png, False),
        ("app active 0 fails", GOOD_LOG.replace("app active 1", "app active 0"), good_png, False),
        ("missing wshost bounds fails", "\n".join(l for l in GOOD_LOG.splitlines() if "bounds" not in l), good_png, False),
        ("missing wshost order-front fails", "\n".join(l for l in GOOD_LOG.splitlines() if "ordered front" not in l), good_png, False),
        ("missing wshost activation fails", "\n".join(l for l in GOOD_LOG.splitlines() if "app activated" not in l), good_png, False),
        ("zero opaque pixels fails", GOOD_LOG.replace("opaque 6715", "opaque 0"), good_png, False),
        ("zero nonbg pixels fails", GOOD_LOG.replace("nonbg 6400", "nonbg 0"), good_png, False),
        ("wrong snapshot dimensions fail", GOOD_LOG.replace("320x200", "160x100"), good_png, False),
        ("missing PNG file fails", GOOD_LOG, None, False),
        ("corrupt PNG header fails", GOOD_LOG, b"not a png", False),
        ("PNG without IEND fails", GOOD_LOG.replace(f"bytes {len(good_png)}", f"bytes {len(good_png) - 12}"), good_png[:-12], False),
        ("PNG with damaged chunk CRC fails", GOOD_LOG, good_png[:-1] + bytes([good_png[-1] ^ 1]), False),
        ("PNG with valid chunk CRCs and corrupt IDAT fails", GOOD_LOG, _make_png(320, 200, corrupt_idat=True), False),
        ("PNG with valid CRCs and one decoded byte fails", GOOD_LOG.replace(f"bytes {len(good_png)}", f"bytes {len(truncated_png)}"), truncated_png, False),
        ("PNG with an invalid scanline filter fails", GOOD_LOG.replace(f"bytes {len(good_png)}", f"bytes {len(invalid_filter_png)}"), invalid_filter_png, False),
        ("wrong PNG IHDR size fails", GOOD_LOG, _make_png(100, 100), False),
        ("wrong PNG byte count fails", GOOD_LOG.replace(f"bytes {len(good_png)}", "bytes 1"), good_png, False),
        ("activation before launch fails", GOOD_LOG.replace("winprobe: launched", "winprobe: activated", 1)
         .replace("winprobe: activated\nwinprobe: window visible", "winprobe: launched\nwinprobe: window visible"), good_png, False),
    ]
    failed = 0
    for name, log, png, want_ok in cases:
        errs, _ = check_run(log, png)
        got_ok = len(errs) == 0
        if got_ok == want_ok:
            print(f"ok   {name}")
        else:
            print(f"FAIL {name}: got_ok={got_ok} want_ok={want_ok} errs={errs}")
            failed += 1

    status_start = "winprobe: status item start"
    configured = "winprobe: status item configured"
    hidden = "winprobe: status item hidden"
    shown = "winprobe: status item shown"
    removed = "winprobe: status item removed"
    lookup = 'wshost: look-up "com.apple.windowserver.active"'
    status_log = "\n".join((status_start, lookup, configured, hidden, shown, removed))
    status_cases = [
        ("status item life cycle passes", status_log, True),
        ("status item requires WindowServer", status_log.replace(lookup, ""), False),
        ("status item rejects a refused lookup",
         status_log + '\nlshost: unknown "com.apple.windowserver.active"', False),
        ("status item requires removal", status_log.replace(removed, ""), False),
        ("status item detects failed creation", status_log.replace(configured, "winprobe: status item or button missing"), False),
        ("status item requires hide before show", status_log.replace(hidden + "\n" + shown, shown + "\n" + hidden), False),
        ("status item rejects duplicate steps", status_log + "\n" + removed, False),
    ]
    for name, log, want_ok in status_cases:
        errors = check_status_item(log)
        if (not errors) == want_ok:
            print(f"ok   {name}")
        else:
            print(f"FAIL {name}: want_ok={want_ok} errors={errors}")
            failed += 1

    # Also test CLI file loading path
    with tempfile.TemporaryDirectory() as td:
        lp = os.path.join(td, "run.log")
        pp = os.path.join(td, "snap.png")
        with open(lp, "w", encoding="utf-8") as f:
            f.write(GOOD_LOG)
        with open(pp, "wb") as f:
            f.write(good_png)
        errs, wn = check_run(open(lp, encoding="utf-8").read(), open(pp, "rb").read())
        if not errs and wn == 56:
            print("ok   file round-trip check")
        else:
            print(f"FAIL file round-trip check: errs={errs} wn={wn}")
            failed += 1

    if failed:
        print(f"self-test: FAILED ({failed})")
        return 1
    print("self-test: ok")
    return 0


def main() -> int:
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        return self_test()
    if len(sys.argv) == 3 and sys.argv[1] == "--status-item":
        with open(sys.argv[2], "r", encoding="utf-8", errors="replace") as f:
            errors = check_status_item(f.read())
        if errors:
            for error in errors:
                print(f"ws821: FAIL {error}")
            return 1
        print("ws821: ok AppKit status item creation, configuration, hide, show and removal")
        return 0
    if len(sys.argv) != 3:
        print("usage: ws821_check.py RUN_LOG SNAP_PNG | --status-item RUN_LOG | --self-test", file=sys.stderr)
        return 2
    log_path, png_path = sys.argv[1], sys.argv[2]
    with open(log_path, "r", encoding="utf-8", errors="replace") as f:
        log_text = f.read()
    png_bytes = None
    if os.path.isfile(png_path):
        with open(png_path, "rb") as f:
            png_bytes = f.read()
    errs, wn = check_run(log_text, png_bytes)
    if errs:
        for e in errs:
            print(f"ws821: FAIL {e}")
        return 1
    print(f"ws821: ok an AppKit window is created under the WindowServer stand-in (window number {wn})")
    print("ws821: ok Slice 2 window lifecycle, activation, and CPU snapshot verified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
