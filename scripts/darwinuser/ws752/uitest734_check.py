#!/usr/bin/env python3
"""mo-734w4v: the verdict of uitest734_linux.sh, and its offline self-test.

  python3 -I uitest734_check.py EXIT_STATUS RUN_LOG WINDOW_PNG TEST_SOURCE
  python3 -I uitest734_check.py --control EXIT_STATUS RUN_LOG TEST_SOURCE
  python3 -I uitest734_check.py --self-test      (the rules below with broken runs, and the C test of wstxn.h, the stand-in's queues, with the host compiler)

The run is good when the app exited with 0, XCTest reports each test method of TEST_SOURCE as passed (so a test that did not run or was skipped is a failure), each
mouse press and release reached one window that the stand-in created, and the tests wrote the drawn window as a PNG.
The control run, in an app whose Increase button does nothing, is good when only the counter test failed and each other test passed."""
import os, re, shutil, struct, subprocess, sys, tempfile, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ws821_check import snapshot_size  # noqa: E402

CASE = re.compile(r"^Test Case '-\[DesktopTestUITests\.DesktopTestUITests (\w+)\]' (passed|failed|skipped) \(", re.M)
EVENT = re.compile(r"^wshost: event type (\d+) at \S+: (?:window (\d+)|no window)$", re.M)
PRESS, RELEASE = "1", "2"
MAX_PIXELS = 4096 * 4096
COUNTER_TEST = "testTheButtonsChangeTheCounter"


def test_names(source): return sorted(re.findall(r"^\s*func (test\w+)\(\)", source, re.M))


def wrong_results(log, want):
    results = dict(CASE.findall(log))
    return [f"{name}: {results.get(name, 'did not run')}" for name, result in want.items() if results.get(name) != result]


def check(status, log, png, source):
    """The faults of one run ([] = good) and a line about it."""
    faults = []
    if status != 0: faults.append(f"the app exited with status {status}")
    want = test_names(source)
    if not want: faults.append("the test source has no test method")
    faults += wrong_results(log, dict.fromkeys(want, "passed"))
    if not re.search(rf"^Test Suite 'All tests' passed at .*\n\s+Executed {len(want)} tests, with 0 failures ", log, re.M):
        faults.append(f"XCTest does not report {len(want)} tests with 0 failures")

    events = EVENT.findall(log)
    windows = {w for _, w in events}
    presses, releases = (sum(kind == k for kind, _ in events) for k in (PRESS, RELEASE))
    if not presses or presses != releases: faults.append(f"{presses} presses and {releases} releases reached the stand-in")
    if len(windows) != 1 or f"wshost: window {max(windows, default='')} created" not in log.splitlines():
        faults.append(f"the events did not go to one window of the app: {sorted(windows)}")

    size = snapshot_size(png, 8 * MAX_PIXELS) if png else None
    if not size: faults.append("the tests wrote no valid PNG of the window")
    return faults, f"{len(want)} UI tests passed, {presses} clicks reached window {max(windows, default='?')}, picture {size[0]}x{size[1]}" if not faults else ""


def check_control(log, source):
    """The faults of the control run ([] = good)."""
    want = dict.fromkeys(test_names(source), "passed")
    if COUNTER_TEST not in want: return [f"the test source has no {COUNTER_TEST}"]
    return wrong_results(log, {**want, COUNTER_TEST: "failed"})


def png_of(width, height):
    def chunk(kind, data): return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress((b"\0" + b"\x20\x40\x60" * width) * height)) + chunk(b"IEND", b"")


def self_test():
    source = open(os.path.join(HERE, "../../../examples/test-apps/macOS/UITests/DesktopTestUITests.swift"), encoding="utf-8").read()
    names = test_names(source)
    assert len(names) >= 2, names
    case = "Test Case '-[DesktopTestUITests.DesktopTestUITests {}]' {} (0.5 seconds).\n"
    click = "wshost: event type 1 at 902,510: window 56\nwshost: event type 2 at 902,510: window 56\n"
    log = ("wshost: window 56 created\n" + "".join(click + case.format(n, "passed") for n in names)
           + f"Test Suite 'All tests' passed at 2026-12-25 03:33:51.382.\n\t Executed {len(names)} tests, with 0 failures (0 unexpected) in 7.1 (7.2) seconds\n")
    png = png_of(8, 4)
    faults, text = check(0, log, png, source)
    assert not faults and text == f"{len(names)} UI tests passed, {len(names)} clicks reached window 56, picture 8x4", (faults, text)

    one, last = names[0], case.format(names[-1], "passed")
    broken = {
        "exit status": (1, log, png),
        "a failed test": (0, log.replace(case.format(one, "passed"), case.format(one, "failed")), png),
        "a skipped test": (0, log.replace(case.format(one, "passed"), case.format(one, "skipped")), png),
        "a test that did not run": (0, log.replace(last, ""), png),
        "no summary": (0, log[:log.index("Test Suite")], png),
        "a failure in the summary": (0, log.replace("with 0 failures", "with 1 failure"), png),
        "no event": (0, log.replace(click, ""), png),
        "a lost release": (0, log.replace(click, click.split("\n")[0] + "\n", 1), png),
        "a click beside the window": (0, log.replace("902,510: window 56", "902,510: no window", 1), png),
        "a window of nobody": (0, log.replace("wshost: window 56 created\n", ""), png),
        "no picture": (0, log, b""),
        "a cut picture": (0, log, png[:-20]),
    }
    for what, (status, text, picture) in broken.items():
        assert check(status, text, picture, source)[0], f"{what} must be a fault"
    assert check(0, log, png, "final class Empty {}")[0], "a source without tests must be a fault"

    counter = {result: case.format(COUNTER_TEST, result) for result in ("passed", "failed")}
    control = log.replace(counter["passed"], counter["failed"])
    other = next(n for n in names if n != COUNTER_TEST)
    assert check_control(control, source) == [], "a good control"
    for what, text in {
        "the counter test passed": log,
        "the counter test did not run": control.replace(counter["failed"], ""),
        "another test failed too": control.replace(case.format(other, "passed"), case.format(other, "failed")),
        "another test did not run": control.replace(case.format(other, "passed"), ""),
    }.items():
        assert check_control(text, source), f"control: {what} must be a fault"
    assert check_control(control, "final class Empty {}"), "a control without the counter test must be a fault"

    cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
    assert cc, "the C test needs a host compiler"
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-o", d + "/t", os.path.join(HERE, "wstxn_test.c")], check=True)
        subprocess.run([d + "/t"], check=True)
    print(f"uitest734_check: self-test ok ({len(broken) + 6} broken runs refused, the queue test passed)")
    return 0


def main(argv):
    if argv == ["--self-test"]: return self_test()
    if len(argv) != 4: sys.exit(__doc__)
    is_control = argv[0] == "--control"
    if is_control: argv = argv[1:]
    log = open(argv[1], "rb").read().decode("utf-8", "replace")
    source = open(argv[-1], encoding="utf-8").read()
    if is_control:
        faults, text = check_control(log, source), f"control: only {COUNTER_TEST} failed, and the app exited with status {argv[0]}"
    else:
        png = open(argv[2], "rb").read() if os.path.isfile(argv[2]) else b""
        faults, text = check(int(argv[0]), log, png, source)
    for f in faults: print(f"uitest734: FAIL {f}")
    if not faults: print(f"uitest734: ok {text}")
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
