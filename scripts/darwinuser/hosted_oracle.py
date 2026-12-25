#!/usr/bin/env python3
"""10.INIX-662: run hosted XCTest bundles in the iOS 27.0 simulator runtime under dxrun and machbroker and compare with the Mac oracle.

  python3 -I scripts/darwinuser/hosted_oracle.py WORK

examples/xctest-oracle/toolhost.tar.gz is unpacked into WORK (a path without spaces; simrun.sh word-splits SIM_EXTRA_ENV). For UnitTests and
SwiftTests, xcconfig writes an XCTestConfiguration for WORK/ToolHost.app/PlugIns/B.xctest, and ToolHost runs through broker.sh and simrun.sh
with libXCTestBundleInject in DYLD_INSERT_LIBRARIES and XCTestConfigurationFilePath naming it, as `simctl spawn` runs it on the Mac.
Its output (stdout and stderr) is compared line by line with two sections of docs/research/artifacts/inix-662/oracle-run2.txt:
  TOOLHOST SPAWN B             the same host, bundle and configuration on a Mac (whole output);
  XCODEBUILD UIProbe B         Apple's chain: xcodebuild, the UIKit host and testmanagerd (the test-result lines, from the result bundle's
                               stdout and stderr; the UIKit host's own log lines are not test output and are left out).
Dates and durations are masked, and the zero-width spaces Swift Testing puts before a line it prints from another thread are dropped;
nothing else is. Under xcodebuild Swift Testing runs its tests in parallel, so for SwiftTests that comparison is of the sorted lines.
The negative control runs UnitTests with TOOLHOST_NO_LAUNCH_NOTE=1: no test may run, as on the Mac (TOOLHOST SPAWN UnitTests NO LAUNCH NOTE)."""
import os, re, subprocess, sys, tarfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
LOG = REPO + "/docs/research/artifacts/inix-662/oracle-run2.txt"
TAR = REPO + "/examples/xctest-oracle/toolhost.tar.gz"
SIMP = "/Applications/Xcode_27.app/Contents/Developer/Platforms/iPhoneSimulator.platform/Developer"
FW = f"DYLD_FRAMEWORK_PATH={SIMP}/Library/Frameworks:{SIMP}/Library/PrivateFrameworks DYLD_LIBRARY_PATH={SIMP}/usr/lib"
TEST = re.compile(r"^\u200b*(Test (Suite|Case) |\t Executed |[◇✔✘↷↳] )")


def mask(s):
    s = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", "DATE", s)
    s = re.sub(r"in \d+\.\d+ \(\d+\.\d+\) seconds", "in T (T) seconds", s)
    s = re.sub(r"\(\d+\.\d+ seconds\)", "(T seconds)", s)
    s = re.sub(r"after \d+\.\d+ seconds", "after T seconds", s)
    return s.replace("\u200b", "")


def section(name):
    t = open(LOG).read()
    i = t.index(f"=== INIX-662 {name}\n") + len(name) + 14
    return t[i:t.index("\n=== INIX-662 ", i)].split("\n")


def mac_spawn(b):
    s = section(f"TOOLHOST SPAWN {b}"); return s[:max(i for i, x in enumerate(s) if x.startswith("exit "))]


def mac_xcodebuild(b):
    s = section(f"XCODEBUILD UIProbe {b}"); i = next(i for i, x in enumerate(s) if x.startswith("--- stdout+stderr"))
    return [x for x in s[i + 1:] if TEST.match(x)]


def sim(work, extra, *argv, secs=200):
    env = dict(os.environ, SIM_EXTRA_ENV=f"{FW} {extra}".strip())
    p = subprocess.run(["sh", HERE + "/broker.sh", "sh", HERE + "/simrun.sh", str(secs), *argv], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, [x for x in p.stdout.rstrip("\n").split("\n") if x]


def hosted(work, b, extra=""):
    cfg = f"{work}/{b}.xctestconfiguration"
    rc, out = sim(work, "", f"{work}/xcconfig", "make", cfg, f"{work}/ToolHost.app/PlugIns/{b}.xctest", b)
    if rc: sys.exit(f"xcconfig make {b}: rc={rc}\n" + "\n".join(out))
    inj = f"DYLD_INSERT_LIBRARIES={SIMP}/usr/lib/libXCTestBundleInject.dylib XCInjectBundleInto=unused XCTestConfigurationFilePath={cfg} NSUnbufferedIO=YES {extra}"
    return sim(work, inj, f"{work}/ToolHost.app/ToolHost", secs=60 if extra else 200)


def main(a):
    if len(a) != 1 or " " in a[0]: sys.exit(__doc__)
    work = os.path.abspath(a[0]); os.makedirs(work, exist_ok=True)
    with tarfile.open(TAR) as t: t.extractall(work, filter="data")
    if not os.environ.get("MACHBROKER"):
        subprocess.run(["go", "build", "-o", f"{work}/machbroker", "./scripts/darwinuser/machbroker"], cwd=REPO, check=True)
        os.environ["MACHBROKER"] = f"{work}/machbroker"
    bad = 0
    for b in ("UnitTests", "SwiftTests"):
        rc, out = hosted(work, b); got = [mask(x) for x in out]
        for what, want in (("simctl spawn ToolHost", mac_spawn(b)), ("xcodebuild UIProbe", mac_xcodebuild(b))):
            want = [mask(x) for x in want]; mine = got if what.startswith("simctl") else [x for x in got if TEST.match(x)]
            if not what.startswith("simctl") and b == "SwiftTests": mine, want = sorted(mine), sorted(want)
            eq = rc == 0 and mine == want; bad += not eq
            print(f"{b} vs {what}: rc={rc} lines={len(mine)} oracle={len(want)} {'EQ' if eq else 'DIFF'}")
            if not eq: print("\n".join(f"  ours {x!r}\n  mac  {y!r}" for x, y in zip(mine + [""] * len(want), want + [""] * len(mine)) if x != y))
        print("  " + next((x for x in reversed(out) if "Executed" in x or "Test run with" in x), "no summary").strip())
    rc, out = hosted(work, "UnitTests", "TOOLHOST_NO_LAUNCH_NOTE=1")
    ran = [x for x in out if TEST.match(x)]; ok = not ran and not any(TEST.match(x) for x in mac_section_note())
    bad += not ok
    print(f"Control (no launch notification) rc={rc} {'NO TESTS RUN, AS ON THE MAC' if ok else 'WRONG'}")
    print("ok" if not bad else f"{bad} differ"); sys.exit(1 if bad else 0)


def mac_section_note():
    return section("TOOLHOST SPAWN UnitTests NO LAUNCH NOTE")


if __name__ == "__main__":
    main(sys.argv[1:])
