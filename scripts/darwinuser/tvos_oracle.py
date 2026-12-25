#!/usr/bin/env python3
"""10.INIX-673: run the tvOS XCTest bundles in the tvOS 27.0 simulator runtime under dxrun and compare with the Mac evidence.

  python3 -I scripts/darwinuser/tvos_oracle.py WORK FIXTURES

WORK is a path without spaces (simrun.sh word-splits SIM_EXTRA_ENV); examples/xctest-oracle/bundles-tvwatch.tar.gz is unpacked into it.
FIXTURES holds the tvOS-simulator builds of fixtures/toolhost.m (ToolHost), fixtures/xcconfig.m (xcconfig) and fixtures/Control.m
(Control.xctest), made by scripts/darwinuser/tvos673.sh. SIMROOT must be the tvOS 27.0 RuntimeRoot, also without spaces.
The Mac evidence is docs/research/artifacts/inix-524-run.txt (run 40821726359: Xcode 27.0 27A266a, tvOS 27.0 24J360 runtime), whose
sections "--- tvos HOSTLESS" and "--- tvos HOSTED" are xcodebuild test-without-building of the same UnitTests.xctest and SwiftTests.xctest.
  HOSTLESS UnitTests   the Xcode 27 AppleTVSimulator `Agents/xctest` runs the bundle, as xcodebuild does for a hostless xctestrun;
                       compared line by line with the first XCTest block of the HOSTLESS section.
  HOSTED B             the bundle in ToolHost.app/PlugIns, loaded by libXCTestBundleInject with an XCTestConfiguration written by xcconfig
                       (the path of 10.INIX-662), compared with the HOSTED section: UnitTests line by line, SwiftTests (XCTest block and
                       Swift Testing lines) as sorted lines, because Swift Testing runs its tests in parallel and their order differs
                       between the HOSTLESS and HOSTED runs on the Mac too.
  Control              the negative control: one test fails on purpose, so the run must exit 1 with "Executed 3 tests, with 1 failure",
                       and UIDevice must say tvOS.
Dates, durations and the zero-width spaces Swift Testing puts before lines printed from another thread are masked; nothing else is."""
import os, re, subprocess, sys, tarfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
LOG = REPO + "/docs/research/artifacts/inix-524-run.txt"
TAR = REPO + "/examples/xctest-oracle/bundles-tvwatch.tar.gz"
TVP = "/Applications/Xcode_27.app/Contents/Developer/Platforms/AppleTVSimulator.platform/Developer"
FW = f"DYLD_FRAMEWORK_PATH={TVP}/Library/Frameworks:{TVP}/Library/PrivateFrameworks DYLD_LIBRARY_PATH={TVP}/usr/lib"
TEST = re.compile(r"^\u200b*(Test (Suite|Case) |\t Executed |[◇✔✘↷↳] )")
TV = {"SIM_VERSION": "27.0", "SIM_BUILD": "24J360", "SIM_PRODUCT_CLASS": "", "SIM_DEVICE_NAME": "Apple TV 4K (3rd generation)", "SIM_MODEL": ""}


def mask(s):
    s = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", "DATE", s)
    s = re.sub(r"in \d+\.\d+ \(\d+\.\d+\) seconds", "in T (T) seconds", s)
    s = re.sub(r"\(\d+\.\d+ seconds\)", "(T seconds)", s)
    s = re.sub(r"after \d+\.\d+ seconds", "after T seconds", s)
    return s.replace("\u200b", "")


def mac(section):
    """The test-result lines of one tvOS section of the first run in inix-524-run.txt."""
    t = open(LOG).read().split("=== INIX-524 watchos\n")[0]
    t = t.split(f"--- tvos {section}\n")[1].split("\n--- ")[0]
    return [x for x in t.split("\n") if TEST.match(x)]


def blocks(lines):
    """Split test-result lines into XCTest runs ("Test Suite 'All tests' started" opens one) and the Swift Testing lines."""
    xc, st = [], []
    for x in lines:
        if x.startswith("Test Suite 'All tests' started"): xc.append([])
        if TEST.match(x) and re.match(r"^\u200b*[◇✔✘↷↳] ", x): st.append(x)
        elif xc: xc[-1].append(x)
    return xc, st


def sim(extra, *argv, secs=200, broker=False):
    env = dict(os.environ, SIM_EXTRA_ENV=f"{FW} {extra}".strip(), **TV)
    cmd = ["sh", HERE + "/simrun.sh", str(secs), *argv]
    if broker: cmd = ["sh", HERE + "/broker.sh"] + cmd
    p = subprocess.run(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, [x for x in p.stdout.rstrip("\n").split("\n") if x]


def hosted(work, fx, b):
    cfg = f"{work}/{b}.xctestconfiguration"
    rc, out = sim("", f"{fx}/xcconfig", "make", cfg, f"{work}/ToolHost.app/PlugIns/{b}.xctest", b, broker=True)
    if rc: return rc, ["xcconfig make: rc=%d" % rc] + out
    inj = f"DYLD_INSERT_LIBRARIES={TVP}/usr/lib/libXCTestBundleInject.dylib XCInjectBundleInto=unused XCTestConfigurationFilePath={cfg} NSUnbufferedIO=YES"
    return sim(inj, f"{work}/ToolHost.app/ToolHost", broker=True)


def report(name, rc, mine, want, rc_want=0):
    eq = rc == rc_want and mine == want
    print(f"{name}: rc={rc} lines={len(mine)} oracle={len(want)} {'EQ' if eq else 'DIFF'}")
    if not eq: print("\n".join(f"  ours {x!r}\n  mac  {y!r}" for x, y in zip(mine + [""] * len(want), want + [""] * len(mine)) if x != y))
    return not eq


def main(a):
    if len(a) != 2 or " " in a[0] or " " in os.environ.get("SIMROOT", " "): sys.exit(__doc__)
    work, fx = os.path.abspath(a[0]), os.path.abspath(a[1]); os.makedirs(work, exist_ok=True)
    with tarfile.open(TAR) as t: t.extractall(work, filter="data")
    pl = f"{work}/tvsimulator/UIProbe.app/PlugIns"
    os.makedirs(f"{work}/ToolHost.app/PlugIns", exist_ok=True)
    subprocess.run(["cp", f"{fx}/ToolHost", f"{fx}/Info.plist", f"{work}/ToolHost.app/"], check=True)
    for b in ("UnitTests", "SwiftTests"): subprocess.run(["cp", "-R", f"{pl}/{b}.xctest", f"{work}/ToolHost.app/PlugIns/"], check=True)
    if not os.environ.get("MACHBROKER"):
        subprocess.run(["go", "build", "-o", f"{work}/machbroker", "./scripts/darwinuser/machbroker"], cwd=REPO, check=True)
        os.environ["MACHBROKER"] = f"{work}/machbroker"
    bad = 0
    hl_xc, _ = blocks(mac("HOSTLESS")); h_xc, h_st = blocks(mac("HOSTED"))
    print("--- HOSTLESS UnitTests (Agents/xctest)")
    rc, out = sim("", f"{TVP}/Library/Xcode/Agents/xctest", f"{pl}/UnitTests.xctest")
    bad += report("HOSTLESS UnitTests vs xcodebuild", rc, [mask(x) for x in out if TEST.match(x)], [mask(x) for x in hl_xc[0]])
    print("\n".join("  | " + x for x in out))
    for i, b in enumerate(("UnitTests", "SwiftTests")):
        print(f"--- HOSTED {b} (ToolHost, libXCTestBundleInject)")
        rc, out = hosted(work, fx, b)
        mine = [mask(x) for x in out if TEST.match(x)]
        if b == "UnitTests": want = [mask(x) for x in h_xc[0]]
        else: want = sorted(mask(x) for x in h_xc[1] + h_st); mine = sorted(mine)
        bad += report(f"HOSTED {b} vs xcodebuild", rc, mine, want)
        print("\n".join("  | " + x for x in out))
    print("--- Control (negative control)")
    rc, out = sim("", f"{TVP}/Library/Xcode/Agents/xctest", f"{fx}/Control.xctest")
    fails = [x for x in out if "error:" in x and "negative control" in x]
    ok = rc == 1 and len(fails) == 1 and any("Executed 3 tests, with 1 failure" in x for x in out) and any("probe: UIDevice tvOS 27.0" in x for x in out)
    bad += not ok
    print(f"Control rc={rc} {'FAILS AS IT SHOULD' if ok else 'WRONG'}")
    print("\n".join("  | " + x for x in out))
    print("ok" if not bad else f"{bad} differ"); sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
