#!/usr/bin/env python3
"""10.INIX-888: examples/consumer-ci/check.sh never reads SwiftPM's default SDK folder (~/.swiftpm/swift-sdks).

SwiftPM finds that folder from the user database, not from $HOME. A stale bundle there (no 10.INIX-798 librarian step) made step 1 fail with
"-static option: must be specified". So every `swift build|test|run` of check.sh passes `--swift-sdks-path "$SDKS"` (INIX_SWIFT_SDKS_PATH).

Two parts, both offline:
1. The real check.sh runs to the end of step 1 with a fake swift that models SwiftPM's folder choice, fake llvm tools and a fake clang
   that stops the run. The default folder holds a stale bundle; the run must still pass, and every swift call must name the good folder.
2. A static scan of check.sh: every swift build, test or run invocation passes `--swift-sdks-path "$SDKS"` (this covers the later steps).
Run: python3 -I scripts/ci/selftest_consumer_sdks888.py"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
CHECK = os.path.join(REPO, "examples", "consumer-ci", "check.sh")

FAKE_SWIFT = r'''#!%(py)s
import json, os, sys
a = sys.argv[1:]
log = os.environ["FAKE_SWIFT_LOG"]
open(log, "a").write("\0".join(a) + "\n")
def opt(n):
    return a[a.index(n) + 1] if n in a else None
sdks = opt("--swift-sdks-path") or os.path.join(os.environ["HOME"], ".swiftpm", "swift-sdks")
if os.path.exists(os.path.join(sdks, "darwin.artifactbundle", "STALE")):
    sys.stderr.write("error: -static option: must be specified\n")
    sys.exit(1)
if not os.path.exists(os.path.join(sdks, "darwin.artifactbundle", "swift-sdk.json")):
    sys.stderr.write("error: no such SDK in " + sdks + "\n")
    sys.exit(1)
out = os.path.join(opt("--scratch-path"), opt("--swift-sdk"), "release")
os.makedirs(out, exist_ok=True)
if opt("--product") == "ConsumerHost":
    open(os.path.join(out, "ConsumerHost"), "w").write("macho")
elif opt("--product") == "StaticKit":
    b = bytearray(b"." * 80)
    b[0:8] = b"!<arch>\n"
    b[8:11] = b"#1/"
    b[68:77] = b"__.SYMDEF"
    open(os.path.join(out, "libStaticKit.a"), "wb").write(bytes(b))
else:
    sys.exit(4)
'''

FAKE_OBJDUMP = r'''#!%(py)s
import re, sys
f = sys.argv[-1]
m = re.search(r"/(arm64-apple-[a-z-]+)/release/", f)
plat = {"arm64-apple-ios-simulator": "iossimulator", "arm64-apple-ios": "ios", "arm64-apple-macosx": "macos"}[m.group(1)]
minos = "13.0" if plat == "macos" else "16.0"
print("Load command 1\n      cmd LC_BUILD_VERSION\n  cmdsize 32\n platform %%s\n    minos %%s\n      sdk 18.0" %% (plat, minos))
'''

FAKE_NM = "#!/bin/sh\necho ' T _static_kit_answer'\n"
FAKE_CLANG = "#!/bin/sh\necho STOP-AFTER-STEP1 > \"$STOP_MARK\"\nexit 3\n"


def put(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


def run_check(base, sdks, extra_env=None):
    """Run check.sh on fakes; return (rc, stdout, stderr, swift calls, stop marker present)."""
    fb = os.path.join(base, "fakebin"); llvm = os.path.join(base, "llvm"); home = os.path.join(base, "home")
    for d in (fb, llvm):
        os.makedirs(d, exist_ok=True)
    stale = os.path.join(home, ".swiftpm", "swift-sdks", "darwin.artifactbundle")
    os.makedirs(stale, exist_ok=True)
    open(os.path.join(stale, "STALE"), "w").write("old bundle without the librarian step\n")
    log = os.path.join(base, "swift.log"); mark = os.path.join(base, "stop.txt")
    for p in (log, mark):
        if os.path.exists(p):
            os.remove(p)
    sub = {"py": sys.executable}
    put(os.path.join(fb, "swift"), FAKE_SWIFT % sub)
    put(os.path.join(llvm, "llvm-objdump"), FAKE_OBJDUMP % sub)
    put(os.path.join(llvm, "llvm-nm"), FAKE_NM)
    put(os.path.join(llvm, "clang"), FAKE_CLANG)
    env = {"PATH": fb + ":/usr/bin:/bin", "HOME": home, "INIX_HOME": os.path.join(base, "inixhome"), "INIX_LLVM_BIN": llvm,
           "INIX_CLANG": os.path.join(llvm, "clang"), "INIX_SDK_MACOSX": os.path.join(base, "nosdk"), "INIX_RCODESIGN": "/bin/false",
           "FAKE_SWIFT_LOG": log, "STOP_MARK": mark}
    if sdks is not None:
        env["INIX_SWIFT_SDKS_PATH"] = sdks
    env.update(extra_env or {})
    r = subprocess.run(["sh", CHECK, os.path.join(base, "scratch")], env=env, cwd=base, capture_output=True, text=True, timeout=120)
    calls = [l.split("\0") for l in open(log).read().splitlines()] if os.path.exists(log) else []
    return r.returncode, r.stdout, r.stderr, calls, os.path.exists(mark)


def scan_check():
    """Every swift build, test or run invocation of check.sh (backslash continuations joined), as a list of lines."""
    text = open(CHECK).read().replace("\\\n", " ")
    out = []
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        for m in re.finditer(r"(?:^|[;&|({])\s*swift\s+(?:build|test|run)\b.*", line):
            out.append(m.group(0))
    return out


def main():
    base = tempfile.mkdtemp(prefix="sdks888.", dir=os.environ.get("TMPDIR") or None)
    try:
        good = os.path.join(base, "good-sdks")
        os.makedirs(os.path.join(good, "darwin.artifactbundle"))
        open(os.path.join(good, "darwin.artifactbundle", "swift-sdk.json"), "w").write("{}\n")
        rc, out, err, calls, stopped = run_check(base, good)
        oks = [l for l in out.splitlines() if l.startswith("ok swift build")]
        assert len(oks) == 6, "want the 6 'ok swift build' lines of step 1, got %d (rc %d)\nstdout:\n%s\nstderr:\n%s" % (len(oks), rc, out, err)
        assert stopped and rc == 3, "the run did not reach the clang stop marker (rc %d)\n%s" % (rc, err)
        assert len(calls) == 6, "want 6 swift calls, got %d" % len(calls)
        for c in calls:
            assert "--swift-sdks-path" in c and c[c.index("--swift-sdks-path") + 1] == good, "swift call without --swift-sdks-path %s: %s" % (good, c)
        # a folder with no bundle: check.sh must stop with a clear message, before any swift call
        empty = os.path.join(base, "empty-sdks"); os.makedirs(empty)
        rc, out, err, calls, stopped = run_check(base, empty)
        assert rc == 1 and not calls and not stopped and "FAIL" in err and "darwin.artifactbundle/swift-sdk.json" in err, (rc, calls, err)
        # no INIX_SWIFT_SDKS_PATH: the default is $INIX_HOME/swift-sdks
        dflt = os.path.join(base, "inixhome", "swift-sdks", "darwin.artifactbundle")
        os.makedirs(dflt)
        open(os.path.join(dflt, "swift-sdk.json"), "w").write("{}\n")
        rc, out, err, calls, stopped = run_check(base, None)
        want = os.path.join(base, "inixhome", "swift-sdks")
        assert stopped and calls and all(c[c.index("--swift-sdks-path") + 1] == want for c in calls), (rc, err, calls[:1])
        # 13.INIX-905: lanes. A lane runs only its steps, builds what it reads, and stops when a variable of its component is missing.
        lane_env = {"DXRUN": "x", "DXROOT": "x", "INIX_XCTEST": "x", "QEMU": "x", "INIX_DARWIN_RUN": "x", "INIX_MACHBROKER": "x", "INIX_LSHOST_MACOS": "x", "INIX_LAUNCHCTL": "x",
                    "SIMROOT": "x", "INIX_SIM_DEVELOPER": "x", "INIX_SIM_TEST_FLAGS": "x", "INIX_IOSURFACE": "x", "INIX_SIM_FRAMEBUFFER": "x",
                    "INIX_LSHOST": "x", "INIX_SIM_LAUNCH": "x", "INIX_XCODEBUILD": "x", "INIX_SIMBRIDGE": "x", "INIX_PROTOBUF_DIR": "x"}
        rc, out, err, calls, stopped = run_check(base, good, {"CONSUMER_CI_LANE": "nonesuch"})
        assert rc == 1 and not calls and "unknown CONSUMER_CI_LANE" in err, (rc, calls, err)
        for lane in ("build", "simrun", "simsvc", "simlaunch", "xcbuild", "springboard", "siminput", "projgen", "appshot", "iosnap"):
            rc, out, err, calls, stopped = run_check(base, good, {"CONSUMER_CI_LANE": lane})
            assert rc == 1 and not calls and ("lane %s: " % lane) in err and "is not set" in err, "lane %s with no component variables: rc %d, %s" % (lane, rc, err)
        rc, out, err, calls, stopped = run_check(base, good, {"CONSUMER_CI_LANE": "build", **lane_env})
        assert stopped and rc == 3 and len(calls) == 6, "lane build: want the 6 swift calls of step 1 and the clang stop, got %d calls, rc %d\n%s" % (len(calls), rc, err)
        rc, out, err, calls, stopped = run_check(base, good, {"CONSUMER_CI_LANE": "simlaunch", **lane_env})
        triples = [c[c.index("--swift-sdk") + 1] for c in calls]
        assert triples == ["arm64-apple-ios-simulator"] * 3, "lane simlaunch: want ConsumerHost, StaticKit and ConsumerApp for the simulator triple only, got %s" % triples
        assert [c[c.index("--product") + 1] for c in calls] == ["ConsumerHost", "StaticKit", "ConsumerApp"], calls
        rc, out, err, calls, stopped = run_check(base, good, {"CONSUMER_CI_LANE": "simsvc", **lane_env})
        assert not calls and not stopped, "lane simsvc must build nothing before steps 10 and 12, got %s" % calls
        rc, out, err, calls, stopped = run_check(base, good, {"CONSUMER_CI_LANE": "xcbuild", **lane_env})
        assert not calls and not stopped, "lane xcbuild must build nothing before step 8, got %s" % calls
        # 10.INIX-840: lane projgen builds nothing with swift and stops at once when the setup put no xcodegen on PATH
        rc, out, err, calls, stopped = run_check(base, good, {"CONSUMER_CI_LANE": "projgen", **lane_env})
        assert rc == 1 and not calls and not stopped and "no xcodegen on PATH" in err, "lane projgen: rc %d, calls %s, %s" % (rc, calls, err)
        # the workflow's lanes of the sample jobs come from consumer-setup-scope.py and match the lanes of check.sh (plus the cargo lanes, which do not run check.sh)
        wf = open(os.path.join(REPO, ".github", "workflows", "consumer-setup.yml")).read()
        sample = wf[wf.index("\n  sample:\n"):wf.index("\n  sample-seed:\n")]
        seed_sample = wf[wf.index("\n  sample-seed:\n"):wf.index("\n  tauri:\n")]
        assert "fromJSON(needs.scope.outputs.sample_lanes)" in sample, "sample job must read its matrix from scope.outputs.sample_lanes"
        assert "fromJSON(needs.scope.outputs.seed_sample_lanes)" in seed_sample, "seed sample job must read its matrix from scope.outputs.seed_sample_lanes"
        scope = subprocess.run(
            [sys.executable, "-I", "scripts/ci/consumer-setup-scope.py", "--plan",
             ".github/workflows/consumer-setup.yml", "--all"],
            cwd=REPO, check=True, capture_output=True, text=True,
        )
        plan = dict(line.split("=", 1) for line in scope.stdout.splitlines())
        lanes = json.loads(plan["sample_lanes"])
        seed_lanes = json.loads(plan["seed_sample_lanes"])
        wf_lanes = {entry["lane"] for entry in lanes + seed_lanes}
        assert len(wf_lanes) == len(lanes) + len(seed_lanes), "sample matrices must be disjoint"
        ck_lanes = set(re.findall(r"^(\w+)\) need ", open(CHECK).read(), re.M))
        direct_lanes = {"cargodarwin", "cargoios", "simaccept466-share", "simaccept466-safari"}  # these run dedicated scripts, not check.sh
        local_groups = {"build", "darwinapps", "simsvc", "simlaunch", "xcbuild", "projgen", "appshot"}
        assert wf_lanes | local_groups == ck_lanes | direct_lanes, (sorted(wf_lanes), sorted(ck_lanes))
        # 13.INIX-905: the cargo lanes together build every triple of ci.py once, and run (must equal the Mac) the two triples that run here
        ci = open(os.path.join(REPO, "scripts", "cargo-apple", "ci.py")).read()
        want = re.search(r"^TRIPLES = \{(.*?)^\}", ci, re.M | re.S).group(1)
        want_all = sorted(re.findall(r'^\s+"([\w-]+)": \(', want, re.M))
        want_run = sorted(re.findall(r'^\s+"([\w-]+)": \("\w+", True\)', want, re.M))
        got_all = sorted(t for m in re.findall(r'echo "triples=([\w,-]+)"', sample) for t in m.split(","))
        got_run = sorted(t for m in re.findall(r'echo "run-triples=([\w,-]+)"', sample) for t in m.split(","))
        assert len(want_all) == 3 and want_run == ["aarch64-apple-darwin", "aarch64-apple-ios-sim"], (want_all, want_run)
        assert got_all == want_all and got_run == want_run, "cargo lanes build %s and run %s, ci.py has %s and runs %s" % (got_all, got_run, want_all, want_run)
        # static scan: the later steps (build-tests, ConsumerApp) are covered too
        inv = scan_check()
        assert len(inv) >= 4, "found only %d swift invocations in check.sh: %s" % (len(inv), inv)
        for i in inv:
            assert '--swift-sdks-path "$SDKS"' in i, "swift invocation without --swift-sdks-path \"$SDKS\": %s" % i[:120]
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("consumer-ci sdks888 selftest: ok")


if __name__ == "__main__":
    main()
