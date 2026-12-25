#!/usr/bin/env python3
"""14.INIX-916: count the frames backboardd submitted during an sb865 run, and gate the count.

backboardd's SimFramebuffer stand-in (simfb/simfb.m) writes sfbcount-<pid>.txt into INIX_SFB_FRAME_DIR at every SwapSubmit, one 64-byte line:
"submits N first S last S" (CLOCK_MONOTONIC seconds). This reads every such file under the given folders, takes the process with the most
submits (backboardd: only it loads the stand-in's swap functions), prints one line and checks the count against a minimum.

On the Mac, backboardd submits about 379 frames in the first minute (14.INIX-809 diagnostics 58e and 58i). On Linux a run submitted
about 26 frames (14.INIX-809 closure plan, step C3). The minimum applies to the first minute when the backboardd start is available.
Without that start, the standalone counter applies the minimum to the full run (SB865_MIN_SUBMITS, or --min).

Report-only (owner decision, PR 1091): a count below the minimum prints a DEVIATION line and exits 0, so main stays green until the fix of
14.INIX-916 lands. SB865_FRAMES_ENFORCE=1 (or --enforce) makes it exit 1 again. The count is also split per window, next to the Mac's.

  sb865_frames.py [--min N] [--enforce] [--t0 MONO --phases FILE --boot S --scene S] DIR...
      exit 0: count >= N, or below N in report-only mode; exit 1: below N with enforce; no count file: exit 1 in both modes (the stand-in is broken)
      --t0: CLOCK_MONOTONIC seconds of the lane start; --boot, --scene: the phase marks (seconds since the start: app spawned, scene connected)
      --phases: phase file with job starts by PID (and optional frontboard mark); the selected process must have a start marker for the first-minute gate
      --backboard: explicit job start for standalone use, in fractional seconds since the lane start
      --frontboard: explicit FrontBoard check-in time for standalone use, in seconds since the lane start
  sb865_frames.py --self-test
"""
import math
import os
import re
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

DEFAULT_MIN = 100
# The Mac reference per window. SOURCE: R3 diagnostic 58e, the frametap (fixtures/frametap809.c) in backboardd on the Mac VM runner, CI run log of
# 2026-11-17. The tap counts mk_timer_arm_leeway calls of CA::Render::Server::server_thread (one per render timer arm), not SwapSubmit: the Mac
# tap has no submit count per window. Seconds are since backboardd's start. Idle on the Mac and on Linux: 2 to 3 arms per 5 s (0 submits when idle
# in R3 58b sfb-mac2). Note: R3 58a/58b/58e restarted backboardd on an already-booted simulator (First boot: NO, 24 fps spinning wheel: 264 submits
# in 0-10 s, then 105 submits during ScreenProbe launch in 20-35 s). A fresh Linux boot starts with First boot: YES (static Apple logo, 0 fps) until
# SpringBoard checks in FrontBoard.
MAC_WINDOWS = (
    ("boot", "0-10 s", 452, "119 + 333 arms in the windows to 5 s and 10 s"),
    ("launch", "25-35 s", 325, "187 + 138 arms in the windows to 30 s and 35 s"),
)
LINE = re.compile(rb"^submits (\d+) first (\d+(?:\.\d+)?) last (\d+(?:\.\d+)?) *$")


def read_counts(dirs):
    """[(path, submits, first, last)] for every sfbcount-*.txt under dirs that holds a well-formed line."""
    found = []
    for top in dirs:
        for root, _d, names in os.walk(top):
            for n in names:
                if not (n.startswith("sfbcount-") and n.endswith(".txt")):
                    continue
                p = os.path.join(root, n)
                try:
                    with open(p, "rb") as f:
                        m = LINE.match(f.read(256).strip())
                except OSError:
                    continue
                if m:
                    n, first, last = int(m.group(1)), float(m.group(2)), float(m.group(3))
                    if n > 0 and first <= last and math.isfinite(last):
                        found.append((p, n, first, last))
    return found


def read_times(count_path, count):
    """Read the complete timeline paired with the selected process's counter."""
    root, name = os.path.split(count_path)
    path = os.path.join(root, name.replace("sfbcount-", "sfbtimes-", 1))
    try:
        with open(path, "rb") as f:
            times = [float(line) for line in f]
    except (OSError, ValueError):
        return None
    if len(times) != count or not all(math.isfinite(t) for t in times):
        return None
    if any(b < a for a, b in zip(times, times[1:])):
        return None
    return times


def windows(times, t0, boot, scene):
    """[(name, start, end, submits)]: boot = launch start to the app spawn, launch = app spawn to the scene connect; without both marks 0-30 s and 30-60 s."""
    if boot is not None and scene is not None and 0 <= boot < scene:
        spans = (("boot", 0.0, float(boot)), ("launch", float(boot), float(scene)))
    else:
        spans = (("boot", 0.0, 30.0), ("launch", 30.0, 60.0))
    return [(nm, a, b, sum(1 for x in times if t0 + a <= x < t0 + b)) for nm, a, b in spans]


def first_minute(times, t0, backboard):
    start = t0 + backboard
    return [t for t in times if start <= t < start + 60]


def peak_burst(times):
    """Return (max_in_1s, shortest_positive_gap) for a sorted submit timeline, or None if fewer than 2 submits."""
    if len(times) < 2:
        return None
    best = 1
    left = 0
    for right, t in enumerate(times):
        while t - times[left] >= 1.0:
            left += 1
        if right - left + 1 > best:
            best = right - left + 1
    gaps = [b - a for a, b in zip(times, times[1:]) if b > a]
    return best, (min(gaps) if gaps else 0.0)


def window_lines(times, t0, boot, scene, backboard=None, frontboard=None):
    if t0 is None:
        return []
    if times is None:
        return ["sb865: submit timeline unavailable for the selected process"]
    if frontboard is not None and not math.isfinite(frontboard):
        frontboard = None
    out = ["sb865: window %s (%.0f-%.0f s): %d submits" % (nm, a, b, n) for nm, a, b, n in windows(times, t0, boot, scene)]
    if frontboard is not None and scene is not None and 0 <= frontboard < scene:
        active = sum(1 for x in times if t0 + frontboard <= x < t0 + scene)
        out.append(f"sb865: window active ({frontboard:.0f}-{scene:.0f} s): {active} submits")
    if backboard is not None:
        minute = first_minute(times, t0, backboard)
        out.append(f"sb865: window first 60 s from backboardd job start: {len(minute)} submits")
        if len(minute) >= 2:
            gap = max(b - a for a, b in zip(minute, minute[1:]))
            out.append(f"sb865: longest gap between submits in first 60 s: {gap:.3f} s")
        if frontboard is not None and frontboard >= backboard + 60.0:
            out.append(
                f"sb865: window note: frontboard checked in at {frontboard:.0f} s "
                f"(after first 60 s at {backboard + 60.0:.0f} s); first-boot Apple logo is static"
            )
    burst = peak_burst(times)
    if burst is not None:
        max_1s, min_gap = burst
        out.append(f"sb865: window peak burst: {max_1s} submits/s (shortest gap {min_gap * 1000.0:.1f} ms)")
    out += ["sb865: Mac window %s (%s, R3 58e tap): %d timer arms (%s)" % (nm, sp, n, why) for nm, sp, n, why in MAC_WINDOWS]
    return out


def self_test():
    with tempfile.TemporaryDirectory() as t:
        def put(sub, name, text):
            d = os.path.join(t, sub)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, name), "wb") as f:
                f.write(text)
        put("a", "sfbcount-11.txt", b"submits 26 first 100.000 last 600.000".ljust(63) + b"\n")
        put("b", "sfbcount-12.txt", b"submits 3 first 100.000 last 101.000".ljust(63) + b"\n")
        put("b", "sfbcount-13.txt", b"submits 7777 first 1..0 last 2.000\n")
        put("b", "sfbcount-17.txt", b"submits 8888 first 2.000 last 1.000\n")
        put("b", "other.txt", b"submits 9999 first 1.000 last 2.000\n")
        assert len(read_counts([t])) == 2
        # Extra times from another process cannot contribute to the selected counter.
        put("a", "sfbtimes-11.txt", b"100.000\n" * 26)
        put("b", "sfbtimes-12.txt", b"102.000\n" * 30)
        report = StringIO()
        with redirect_stdout(report):
            assert run([t], 100, False, 99.0, 5, 30, backboard=1) == 0
        assert "frame submissions 26 (0.05 frames/s over 500 s)" in report.getvalue()
        assert "first 60 s from backboardd job start: 26 submits" in report.getvalue()
        put("c", "sfbcount-14.txt", b"submits 379 first 5.000 last 65.000".ljust(63) + b"\n")
        report = StringIO()
        with redirect_stdout(report):
            assert run([t], 100, True, 3.0, None, None) == 0
        assert "frame submissions 379 (6.32 frames/s over 60 s)" in report.getvalue()
        assert "submit timeline unavailable" in report.getvalue()
        put("d", "sfbcount-15.txt", b"submits 1 first 7.000 last 7.000".ljust(63) + b"\n")
        with redirect_stdout(report):
            assert run([os.path.join(t, "d")], 1, True, None, None, None) == 0
        assert "no time span" in report.getvalue()
        # per window
        d = os.path.join(t, "w"); os.makedirs(d)
        put("w", "sfbcount-1.txt", b"submits 7 first 100.500 last 130.000\n")
        with open(os.path.join(d, "sfbtimes-1.txt"), "w") as f:
            f.write("\n".join("%.3f" % x for x in [100.5, 101.0, 104.9, 105.0, 120.0, 129.9, 130.0]) + "\n")
        count_path = os.path.join(d, "sfbcount-1.txt")
        times = read_times(count_path, 7)
        assert read_times(count_path, 8) is None
        w = windows(times, 100.0, 5, 30)
        assert w == [("boot", 0.0, 5.0, 3), ("launch", 5.0, 30.0, 3)], w
        w = windows(times, 100.0, None, None)
        assert [x[3] for x in w] == [6, 1], w
        assert window_lines(times, None, None, None) == []
        wl = window_lines(times, 100.0, 5, 30)
        assert len(wl) == 5 and "window boot (0-5 s): 3 submits" in wl[0] and "window peak burst: 2 submits/s (shortest gap 100.0 ms)" in wl[2] and "Mac window boot" in wl[3] and "452" in wl[3], wl
        first_minute_lines = window_lines([100.374, 100.375, 159.999, 160.001, 160.374, 160.375], 100.0, 5, 30, backboard=0.375)
        assert "first 60 s from backboardd job start: 4 submits" in first_minute_lines[2], first_minute_lines
        assert first_minute_lines[3].endswith("59.624 s"), first_minute_lines
        # Active window and static-logo note when FrontBoard checks in after backboardd's first 60 s.
        late_fb = window_lines([115.0, 115.1, 235.0, 235.075, 235.175, 235.269], 100.0, 135, 157, backboard=5.0, frontboard=128.0)
        assert any("window active (128-157 s): 4 submits" in line for line in late_fb), late_fb
        assert any("window note: frontboard checked in at 128 s (after first 60 s at 65 s)" in line for line in late_fb), late_fb
        assert any("window peak burst: 4 submits/s (shortest gap 75.0 ms)" in line for line in late_fb), late_fb
        early_fb = window_lines([115.0, 115.1], 100.0, 25, 35, backboard=5.0, frontboard=20.0)
        assert not any("window note:" in line for line in early_fb), early_fb
        assert peak_burst([]) is None
        assert peak_burst([100.0]) is None
        assert peak_burst([100.0, 100.0]) == (2, 0.0)
        assert peak_burst([100.0, 101.0]) == (1, 1.0)
        assert peak_burst([0.1, 1.1]) == (1, 1.0)
        # Active window bounds: half-open upper bound, empty/inverted/negative/missing scene, non-finite frontboard.
        half_open = window_lines([110.0, 119.999, 120.0], 100.0, 5, 20, frontboard=10.0)
        assert any("window active (10-20 s): 2 submits" in line for line in half_open), half_open
        for fb_val, sc_val in ((20.0, 20), (25.0, 20), (-1.0, 20), (10.0, None)):
            no_active = window_lines([110.0, 115.0], 100.0, 5, sc_val, frontboard=fb_val)
            assert not any("window active" in line for line in no_active), (fb_val, sc_val, no_active)
        for bad_fb in (float("inf"), float("-inf"), float("nan")):
            nf = window_lines([115.0, 115.1], 100.0, 25, 35, backboard=5.0, frontboard=bad_fb)
            assert not any("window active" in line or "window note:" in line for line in nf), (bad_fb, nf)
        # Phases file supplies both backboard-<pid> and frontboard markers.
        ph_path = os.path.join(t, "phases-fb.txt")
        with open(ph_path, "w") as f:
            f.write("backboard-1 5.000000000\nfrontboard 128\n")
        fb_report = StringIO()
        with redirect_stdout(fb_report):
            assert run([d], 100, False, 100.0, 20, 150, phases=ph_path) == 0
        assert "window note: frontboard checked in at 128 s" in fb_report.getvalue(), fb_report.getvalue()
        # Phases edge cases: missing frontboard, non-numeric/negative frontboard, frontboard before backboard, duplicate backboard.
        ph_missing = os.path.join(t, "phases-missing-fb.txt")
        with open(ph_missing, "w") as f:
            f.write("backboard-1 5.000000000\n")
        out_buf = StringIO()
        with redirect_stdout(out_buf):
            assert run([d], 100, False, 100.0, 5, 30, phases=ph_missing) == 0
        assert "window active" not in out_buf.getvalue() and "window note:" not in out_buf.getvalue(), out_buf.getvalue()
        ph_bad_fb = os.path.join(t, "phases-bad-fb.txt")
        with open(ph_bad_fb, "w") as f:
            f.write("backboard-1 5.000000000\nfrontboard abc\nfrontboard -5\n")
        out_buf = StringIO()
        with redirect_stdout(out_buf):
            assert run([d], 100, False, 100.0, 5, 30, phases=ph_bad_fb) == 0
        assert "window active" not in out_buf.getvalue() and "window note:" not in out_buf.getvalue(), out_buf.getvalue()
        ph_order = os.path.join(t, "phases-order.txt")
        with open(ph_order, "w") as f:
            f.write("frontboard 128\nbackboard-1 5.000000000\n")
        out_buf = StringIO()
        with redirect_stdout(out_buf):
            assert run([d], 100, False, 100.0, 20, 150, phases=ph_order) == 0
        assert "window note: frontboard checked in at 128 s" in out_buf.getvalue(), out_buf.getvalue()
        ph_dup = os.path.join(t, "phases-dup-bb.txt")
        with open(ph_dup, "w") as f:
            f.write("backboard-1 5.000000000\nbackboard-1 20.000000000\n")
        out_buf = StringIO()
        with redirect_stdout(out_buf):
            assert run([d], 100, False, 100.0, 5, 30, phases=ph_dup) == 0
        assert "first 60 s from backboardd job start: 4 submits" in out_buf.getvalue(), out_buf.getvalue()
        # CLI --frontboard parsing: standalone, overriding --phases, and rejecting non-finite values.
        cli_out = StringIO()
        with redirect_stdout(cli_out):
            assert main(["sb865_frames.py", "--min", "1", "--t0", "100.0", "--boot", "5", "--scene", "30",
                         "--backboard", "5", "--frontboard", "10", d]) == 0
        assert "window active (10-30 s): 2 submits" in cli_out.getvalue(), cli_out.getvalue()
        cli_override = StringIO()
        with redirect_stdout(cli_override):
            assert main(["sb865_frames.py", "--min", "1", "--t0", "100.0", "--boot", "20", "--scene", "150",
                         "--phases", ph_path, "--frontboard", "90", d]) == 0
        assert "window note: frontboard checked in at 90 s" in cli_override.getvalue(), cli_override.getvalue()
        assert "window active (90-150 s):" in cli_override.getvalue(), cli_override.getvalue()
        for bad_arg in ("inf", "-inf", "nan"):
            err_buf = StringIO()
            with redirect_stderr(err_buf):
                assert main(["sb865_frames.py", "--frontboard", bad_arg, d]) == 2
            assert "finite" in err_buf.getvalue(), (bad_arg, err_buf.getvalue())
        with redirect_stdout(report):
            assert run([d], 7, True, 100.0, None, None) == 0
            assert run([d], 7, True, 100.0, None, None, backboard=20) == 1
            assert run([d], 3, True, 100.0, None, None, backboard=20) == 0
        put("w", "sfbtimes-1.txt", b"2\n1\n" + b"2\n" * 5)
        assert read_times(count_path, 7) is None
        with redirect_stdout(report):
            assert run([d], 7, True, 100.0, None, None, backboard=0) == 1
        # report-only versus enforce
        f26 = os.path.join(t, "a")
        assert run([f26], 100, False, None, None, None) == 0
        assert run([f26], 100, True, None, None, None) == 1
        assert run([f26], 26, True, None, None, None) == 0
        assert run([os.path.join(t, "none")], 100, False, None, None, None) == 1
    print("sb865_frames: self-test ok")


def run(dirs, minimum, enforce, t0, boot, scene, backboard=None, phases=None, frontboard=None):
    """Print the report and return the gate status."""
    found = read_counts(dirs)
    if not found:
        print("sb865_frames: no sfbcount-*.txt file under %s: backboardd's stand-in wrote no frame count" % " ".join(dirs))
        return 1
    path, count, first, last = min(found, key=lambda record: (-record[1], record[0]))
    span = last - first
    rate = "%.2f frames/s over %.0f s" % (count / span, span) if span else "no time span"
    print(f"sb865_frames: frame submissions {count} ({rate}), first to last submit; the gate is {minimum} "
          "(the Mac submits about 379 in its first minute)")
    print(f"sb865: frames submitted {count} (Mac reference: about 379 in the first minute)")
    if phases is not None:
        pid = os.path.basename(path).removeprefix("sfbcount-").removesuffix(".txt")
        marker = f"backboard-{pid}"
        with open(phases) as f:
            for line in f:
                fields = line.split()
                if backboard is None and len(fields) == 2 and fields[0] == marker and re.fullmatch(r"\d+\.\d{9}", fields[1]):
                    backboard = float(fields[1])
                elif frontboard is None and len(fields) == 2 and fields[0] == "frontboard" and re.fullmatch(r"\d+(?:\.\d+)?", fields[1]):
                    frontboard = float(fields[1])
    times = read_times(path, count)
    for line in window_lines(times, t0, boot, scene, backboard, frontboard):
        print(line)
    if phases is not None and backboard is None:
        print("sb865: DEVIATION first minute requires a job start for the selected process")
        return 1 if enforce else 0
    if t0 is not None and backboard is not None:
        if times is None:
            print("sb865: DEVIATION first minute requires a complete submit timeline")
            return 1 if enforce else 0
        count = len(first_minute(times, t0, backboard))
        window = "first 60 s"
    else:
        window = "full run"
    if count >= minimum:
        return 0
    print("sb865: DEVIATION frames submitted %s in %s (minimum %d); %s" % (
        count, window, minimum, "enforced: the lane fails" if enforce else "report only: set SB865_FRAMES_ENFORCE=1 to fail"))
    return 1 if enforce else 0


def main(argv):
    if argv[1:] == ["--self-test"]:
        self_test()
        return 0
    args = argv[1:]
    minimum = int(os.environ.get("SB865_MIN_SUBMITS") or DEFAULT_MIN)
    enforce = os.environ.get("SB865_FRAMES_ENFORCE") == "1"
    t0 = boot = scene = backboard = phases = frontboard = None
    while args and args[0].startswith("--") and len(args) >= 1:
        o = args.pop(0)
        if o == "--enforce":
            enforce = True
        elif o in ("--min", "--t0", "--boot", "--scene", "--backboard", "--phases", "--frontboard") and args:
            v = args.pop(0)
            if o == "--min": minimum = int(v)
            elif o == "--t0": t0 = float(v)
            elif o == "--boot": boot = float(v)
            elif o == "--scene": scene = float(v)
            elif o == "--phases": phases = v
            elif o == "--frontboard":
                frontboard = float(v)
                if not math.isfinite(frontboard):
                    print("--frontboard must be a finite number", file=sys.stderr)
                    return 2
            else: backboard = float(v)
        else:
            print(__doc__, file=sys.stderr)
            return 2
    if not args:
        print(__doc__, file=sys.stderr)
        return 2
    if phases is not None and (t0 is None or backboard is not None):
        print("--phases requires --t0 and cannot be used with --backboard", file=sys.stderr)
        return 2
    return run(args, minimum, enforce, t0, boot, scene, backboard, phases, frontboard)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
