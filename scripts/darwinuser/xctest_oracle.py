#!/usr/bin/env python3
"""4.INIX-597: run XCTest logic bundles in the iOS 27.0 simulator runtime under dxrun and compare with the Mac xctest evidence.

  python3 -I scripts/darwinuser/xctest_oracle.py WORK BUNDLES_DIR [CONTROL.xctest]

BUNDLES_DIR is examples/xctest-oracle/bundles.tar.gz unpacked. Each of UnitTests, SwiftTests and UITests runs through the Xcode 27 `Agents/xctest`, with the DYLD_FRAMEWORK_PATH and
DYLD_LIBRARY_PATH of scripts/xctest/oracle_run.sh. Its output is compared line by line with the `simctl spawn xctest` section of docs/research/artifacts/inix-386-oracle27-run1.txt
(Xcode 27.0, iOS 27.0 runtime, on a Mac). Dates, durations and the build's source path are masked; nothing else is.
CONTROL (scripts/darwinuser/fixtures/Control.m, built as a bundle) is the negative control: it has one test that fails on purpose and must exit 1."""
import os, re, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
LOG = REPO + "/docs/research/artifacts/inix-386-oracle27-run1.txt"
SIMP = "/Applications/Xcode_27.app/Contents/Developer/Platforms/iPhoneSimulator.platform/Developer"


def mask(s):
    s = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", "DATE", s)
    s = re.sub(r"in \d+\.\d+ \(\d+\.\d+\) seconds", "in T (T) seconds", s)
    s = re.sub(r"\(\d+\.\d+ seconds\)", "(T seconds)", s)
    return re.sub(r"^\S*/examples/xctest-probe/", "$REPO/examples/xctest-probe/", s)


def oracle(name):
    t = open(LOG).read().split(f"--- {name}: simctl spawn xctest\n")[1]
    return t[:t.index("\nexit ")].split("\n")


def run(path):
    env = dict(os.environ, SIM_EXTRA_ENV=f"DYLD_FRAMEWORK_PATH={SIMP}/Library/Frameworks:{SIMP}/Library/PrivateFrameworks DYLD_LIBRARY_PATH={SIMP}/usr/lib")
    p = subprocess.run(["sh", HERE + "/simrun.sh", "240", SIMP + "/Library/Xcode/Agents/xctest", path], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout.rstrip("\n").split("\n")


def main(a):
    if len(a) not in (2, 3): sys.exit(__doc__)
    bad = 0
    for b in ("UnitTests", "SwiftTests", "UITests"):
        rc, out = run(f"{a[1]}/iossimulator/UIProbe.app/PlugIns/{b}.xctest")
        want = [mask(x) for x in oracle(b)]; got = [mask(x) for x in out]
        eq = rc == 0 and want == got; bad += not eq
        print(f"{b} rc={rc} lines={len(got)} oracle={len(want)} {'EQ' if eq else 'DIFF'}")
        print("  " + next((x for x in reversed(out) if "Executed" in x), "no summary").strip())
        if not eq: print("\n".join(f"  ours {x}\n  mac  {y}" for x, y in zip(got, want) if x != y))
    if len(a) == 3:
        rc, out = run(a[2])
        fails = [x for x in out if "error:" in x and "negative control" in x]; ok = rc == 1 and len(fails) == 1 and any("Executed 3 tests, with 1 failure" in x for x in out)
        bad += not ok
        print(f"Control rc={rc} {'FAILS AS IT SHOULD' if ok else 'WRONG'}")
        for x in out:
            if x.startswith("probe:") or "Executed" in x and "All" in x: print("  " + x.strip())
    print("ok" if not bad else f"{bad} differ"); sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
