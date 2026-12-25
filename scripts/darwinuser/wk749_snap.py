#!/usr/bin/env python3
"""10.INIX-951: check a WKWebView snapshot PNG from wkpage.m and compare pixels with a Mac oracle.

    wk749_snap.py ACTUAL.png [--width 320] [--height 240]
                  [--oracle EXPECTED.png] [--tolerance 8] [--min-fraction 0.99] [--diff OUT.png]
    wk749_snap.py --self-test

Checks that ACTUAL.png is a valid PNG of the expected size, that the centre pixel is red (#f00 background),
and that the top-left text area contains rendered non-background pixels (the script output "42").
When --oracle is given, compares pixels with scripts/darwinuser/imgcmp.py (99% within 8/255 by default).
"""
import argparse, contextlib, io, os, shutil, sys, tempfile, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import imgcmp


def check_snapshot(actual, width=320, height=240, oracle=None, tolerance=8, min_fraction=0.99, diff=None):
    """Return (ok, summary dict)."""
    w, h, rgba = imgcmp.read_png(actual)
    info = {"actual": actual, "size": [w, h], "expected_size": [width, height]}
    if (w, h) != (width, height):
        info.update(ok=False, reason="size %dx%d differs from expected %dx%d" % (w, h, width, height))
        return False, info
    ci = ((h // 2) * w + (w // 2)) * 4
    centre = tuple(rgba[ci:ci + 4])
    info["centre_rgba"] = list(centre)
    if not (centre[0] >= 240 and centre[1] <= 50 and centre[2] <= 50 and centre[3] == 255):
        info.update(ok=False, reason="centre pixel %s is not red" % (centre,))
        return False, info
    # Count pixels in the top-left text region that differ from the red background by > 8/255.
    nonbg = 0
    rx, ry = min(w, 120), min(h, 60)
    for y in range(ry):
        row = y * w * 4
        for x in range(rx):
            i = row + x * 4
            d = max(abs(rgba[i] - centre[0]), abs(rgba[i + 1] - centre[1]), abs(rgba[i + 2] - centre[2]))
            if d > 8:
                nonbg += 1
    info["text_nonbg"] = nonbg
    if nonbg < 20:
        info.update(ok=False, reason="only %d non-background pixels in top-left text region (want >= 20)" % nonbg)
        return False, info
    if oracle:
        ok, cmp_s = imgcmp.compare(actual, oracle, tolerance=tolerance, min_fraction=min_fraction, diff=diff)
        info["oracle"] = cmp_s
        if not ok:
            reason = cmp_s.get("reason")
            if not reason:
                reason = "oracle pixel mismatch (%.4f%% within %d/255, want >= %.2f%%, max %d/255, over_box=%s)" % (
                    100 * cmp_s["fraction"], tolerance, 100 * min_fraction, cmp_s["max_diff"], cmp_s.get("over_box")
                )
            info.update(ok=False, reason=reason)
            return False, info
    info["ok"] = True
    return True, info


def self_test():
    d = tempfile.mkdtemp(prefix="wk749-snap-selftest.")
    bad = []

    def make_png(name, w, h, fn):
        p = os.path.join(d, name)
        buf = bytearray(w * h * 4)
        for y in range(h):
            for x in range(w):
                i = (y * w + x) * 4
                buf[i:i + 4] = bytes(fn(x, y))
        imgcmp.write_png(p, w, h, bytes(buf))
        return p

    def chk(what, got, want):
        if got != want:
            bad.append("%s: got %r, want %r" % (what, got, want))

    try:
        good = make_png("good.png", 320, 240, lambda x, y: (0, 0, 0, 255) if 4 <= x < 14 and 4 <= y < 14 else (255, 0, 0, 255))
        near = make_png("near.png", 320, 240, lambda x, y: (4, 0, 0, 255) if 4 <= x < 14 and 4 <= y < 14 else (252, 2, 0, 255))
        far = make_png("far.png", 320, 240, lambda x, y: (0, 0, 0, 255) if 4 <= x < 14 and 4 <= y < 14 else (245, 10, 0, 255))
        blank_red = make_png("blank_red.png", 320, 240, lambda x, y: (255, 0, 0, 255))
        white = make_png("white.png", 320, 240, lambda x, y: (255, 255, 255, 255))
        small = make_png("small.png", 160, 120, lambda x, y: (0, 0, 0, 255) if 4 <= x < 14 and 4 <= y < 14 else (255, 0, 0, 255))

        ok, s = check_snapshot(good)
        chk("good snapshot", (ok, s["text_nonbg"]), (True, 100))
        chk("blank red fails", check_snapshot(blank_red)[0], False)
        chk("white page fails", check_snapshot(white)[0], False)
        chk("wrong size fails", check_snapshot(small)[0], False)
        chk("oracle match within tolerance", check_snapshot(near, oracle=good)[0], True)
        diff_png = os.path.join(d, "diff.png")
        ok_far, s_far = check_snapshot(far, oracle=good, diff=diff_png)
        chk("oracle mismatch fails", ok_far, False)
        chk("oracle mismatch detail", "oracle pixel mismatch" in s_far["reason"] and "within 8/255" in s_far["reason"] and "over_box=" in s_far["reason"], True)
        chk("diff png written", imgcmp.read_png(diff_png)[:2], (320, 240))
        ok_sz, s_sz = check_snapshot(good, oracle=small)
        chk("oracle size mismatch fails", (ok_sz, s_sz["reason"]), (False, "size differs"))
        bad_png = os.path.join(d, "bad.png")
        open(bad_png, "wb").write(b"not a png")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            chk("cli pass", main([good, "--oracle", near]), 0)
            chk("cli fail", main([far, "--oracle", good]), 1)
            chk("cli bad png", main([bad_png]), 2)
            chk("cli missing oracle", main([good, "--oracle", os.path.join(d, "missing.png")]), 2)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    for b in bad:
        print("wk749_snap self-test: FAIL " + b)
    print("wk749_snap self-test: %s" % ("FAIL" if bad else "ok"))
    return 1 if bad else 0


def main(argv=None):
    if argv is None and sys.argv[1:] == ["--self-test"]:
        return self_test()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("actual")
    p.add_argument("--width", type=int, default=320)
    p.add_argument("--height", type=int, default=240)
    p.add_argument("--oracle", default=None)
    p.add_argument("--tolerance", type=int, default=8)
    p.add_argument("--min-fraction", type=float, default=0.99)
    p.add_argument("--diff", default=None)
    o = p.parse_args(argv)
    try:
        ok, s = check_snapshot(o.actual, o.width, o.height, o.oracle, o.tolerance, o.min_fraction, o.diff)
    except (OSError, imgcmp.PNGError, ValueError, zlib.error) as e:
        print("wk749_snap: FAIL %s" % e, file=sys.stderr)
        return 2
    if not ok:
        print("wk749_snap: FAIL %s" % s["reason"])
        return 1
    extra = ""
    if "oracle" in s:
        os_ = s["oracle"]
        extra = ", oracle %.4f%% within %d/255 (max %d/255)" % (100 * os_["fraction"], o.tolerance, os_["max_diff"])
    print("wk749_snap: ok %dx%d centre=%s text_nonbg=%d%s" % (
        s["size"][0], s["size"][1], ",".join(map(str, s["centre_rgba"])), s["text_nonbg"], extra))
    return 0


if __name__ == "__main__":
    sys.exit(main())
