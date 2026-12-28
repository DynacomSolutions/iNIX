#!/usr/bin/env python3
"""mo-v3vqcw: setup.sh install with a local Apple root (offline): each component is installed or refused, and the unpacked roots are private to the job by default."""
import os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); SETUP = os.path.join(REPO, ".github/actions/setup/setup.sh"); fails = []


def check(name, ok, why=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": {why}"))
    if not ok: fails.append(name)


tmp = tempfile.mkdtemp(prefix="local-root-", dir=os.environ.get("INIX_TEST_TMPDIR") or None); n = 0
try:
    root = tmp + "/root"; tools = tmp + "/tools"
    for d in ("xcode-inputs/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk", "dxroot", "simroot/Runtime.simruntime/Contents/Resources/RuntimeRoot"): os.makedirs(f"{root}/{d}")
    os.makedirs(tools + "/swift")
    for f in ("qemu", "dxrun", "dxtrap.so"): open(f"{tools}/{f}", "w").close()
    os.chmod(tools + "/qemu", 0o755)
    # Explicitly select the plugin on every test host. Native setup is
    # covered separately by selftest_dxrun_dispatch.py.
    linux = {"INIX_SWIFT_BIN": tools + "/swift", "QEMU": tools + "/qemu", "DXRUN": tools + "/dxrun",
             "INIX_DXTRAP": tools + "/dxtrap.so", "DXTRAP": tools + "/dxtrap.so"}

    def run(comps, env=linux, **extra):
        global n
        n += 1; home = f"{tmp}/home{n}"
        e = {k: v for k, v in os.environ.items() if not k.startswith(("INIX_", "GITHUB_", "REGISTRY_", "DXR", "SIMROOT", "QEMU"))}
        r = subprocess.run(["sh", SETUP, "install"], env={**e, **env, "INIX_ROOT": root, "INIX_HOME": home, "INIX_COMPONENTS": comps, **extra}, capture_output=True, text=True, timeout=60)
        return r, sorted(os.listdir(home + "/bin")) if os.path.isdir(home + "/bin") else []

    r, b = run("swift"); check("swift", r.returncode == 0 and "INIX_SDK_MACOSX=" in r.stdout, r)
    r, b = run("swift dxrun"); check("dxrun", r.returncode == 0 and b == ["darwin-run", "sim-run", "sim-xctest"] and "INIX_SIM_RUN=" in r.stdout and "INIX_DARWIN_RUN=" in r.stdout, (r, b))
    r, b = run("dxrun", INIX_SIMULATOR="false"); check("dxrun, no simulator", r.returncode == 0 and b == ["darwin-run"], (r, b))
    for c in ("swift bogus xcodeproj", "swift,bogus"): r, b = run(c); check(c, r.returncode == 2 and "unknown component 'bogus'" in r.stderr, r)
    for c in ("rust", "tauri", "xcodeproj", "launchd", "cocoapods"): r, b = run("swift " + c); check("refused " + c, r.returncode == 2 and f"component '{c}' is not available from a local root" in r.stderr, r)
    for v in ("QEMU", "DXRUN"):
        r, b = run("dxrun", {**linux, v: tools + "/missing"})
        check("missing " + v, r.returncode == 2 and v in r.stderr, r)
    r, b = run("dxrun", DXTRAP=tools + "/missing.so")
    check("missing explicit DXTRAP", r.returncode == 2 and "DXTRAP" in r.stderr, r)
    shutil.rmtree(root + "/simroot"); r, b = run("dxrun"); check("missing simroot", r.returncode == 2 and "--components simroot" in r.stderr, r)
    shutil.rmtree(root + "/dxroot"); r, b = run("dxrun"); check("missing dxroot", r.returncode == 2 and "--components dxroot" in r.stderr, r)

    show = f'set -eu; HERE={HERE}; ROOT={tmp}/r; NAME=t; . "$HERE/common.sh"; echo "$INIX_XCODE_CACHE $INIX_DXROOT_CACHE $INIX_SIMROOT_CACHE $INIX_SIMROOT_TRIM_CACHE $INIX_SIMRT_CACHE"'
    def caches(**env): return subprocess.run(["sh", "-c", show], env={"PATH": os.environ["PATH"], **env}, capture_output=True, text=True, timeout=30).stdout.split()
    c = caches(CI_SCRATCH="/s"); check("private caches", len(c) == 5 and all(x.startswith("/s/cache/inix-") for x in c), c)
    c = caches(TMPDIR="/t"); check("private caches below TMPDIR", len(c) == 5 and all(x.startswith("/t/ci/cache/inix-") for x in c), c)
    check("setup.sh exports INIX_HOME", "\nexport INIX_HOME" in open(SETUP).read())
    c = caches(INIX_NODE_CACHE="/n", INIX_DXROOT_CACHE="/d"); check("named caches", c == ["/n/inix-xcode", "/d", "/n/inix-simroot", "/n/inix-simroot-trim", "/n/inix-simrt"], c)
finally: shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fails else 0)
