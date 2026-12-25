#!/usr/bin/env python3
"""INIX-007: build a minimal SwiftUI iOS app with xtool on x86-64 Linux against the Xcode 27.0 SDKs and emit an evidence-v1 record.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 3000 \
    python3 -I scripts/ios-xtool/run.py --downloads DIR --work DIR --repo REPO --out docs/research/evidence/inix-007-evidence.json \
    [--sdks-dir DIR] [--replace-installed-sdk]

DOWNLOADS must hold xtool-1.22.2/, swift-6.4.1/, llvm-23.1.3/, xcode-27-cirrus/{sdks,meta} (SDKs extracted from the public Cirrus image,
see docs/research/inix-006-sdk-extraction.md) and xcode-disk-26/sdk-hfstar/Xcode.app (extracted from the registry image pinned in scripts/sdk/xcode_images.py; only its Toolchains/ directory is borrowed:
the Cirrus extraction holds SDKs only, and xtool also copies clang headers and Swift runtime libraries from a toolchain).
Side effects outside --work: `xtool sdk install` writes ~/.swiftpm/swift-sdks/darwin.artifactbundle (needs --replace-installed-sdk if one exists),
(then adds the clang resource headers, 2.INIX-425), and a libncurses.so.6 symlink is added to the Swift toolchain's lib/swift/linux when swiftc cannot start without LD_LIBRARY_PATH.
"""
import argparse, datetime, glob, hashlib, json, os, platform, plistlib, re, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sdk"))
from sdkextract import tree_hash  # noqa: E402
import xcode_images  # noqa: E402

utc = lambda t=None: datetime.datetime.fromtimestamp(t or time.time(), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

a = argparse.ArgumentParser()
for n in ("downloads", "work", "repo", "out"): a.add_argument("--" + n, required=True)
a.add_argument("--sdks-dir", help="directory holding <P>.platform/Developer/SDKs (default DOWNLOADS/xcode-27-cirrus/sdks)")
a.add_argument("--replace-installed-sdk", action="store_true"); a = a.parse_args()
DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
XTOOL = f"{DL}/xtool-1.22.2/squashfs-root/usr/bin/xtool"
SWIFT = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04"
OBJDUMP = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin/llvm-objdump"
SDKS = os.path.abspath(a.sdks_dir or f"{DL}/xcode-27-cirrus/sdks")
TOOLCHAINS = f"{xcode_images.tree('xcode-disk-26', DL)}/Xcode.app/Contents/Developer/Toolchains"
XCODE = f"{W}/xcode27"  # synthetic Xcode.app: Cirrus 27.0 platforms plus borrowed Toolchains
SDKOUT = f"{W}/sdk/darwin27.artifactbundle"; XSDK = f"{SDKOUT}/darwin.xtoolsdk"
BUNDLE_ID = "uk.co.dynacom.inix.hello"
ENV = dict(os.environ, PATH=f"{SWIFT}/usr/bin:{os.environ['PATH']}")
ENV.pop("LD_LIBRARY_PATH", None)  # fail closed: the toolchain must start without it
shutil.rmtree(f"{W}/logs", ignore_errors=True); os.makedirs(f"{W}/logs")
cmds, timings = [], {}

def scrub(s): return s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")

def run(cid, argv, cwd=None, expect=0, timeout=3600):
    t0 = time.time(); started = utc(t0)
    p = subprocess.run(argv, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=timeout)
    lines = (p.stdout + p.stderr).replace("\r", "\n").splitlines()
    lines = [scrub(l) for l in lines if not re.match(r"^\[(Downloading|Installing|\d+ / \d+)", l)]
    log = f"{W}/logs/{cid}.log"; open(log, "w").write("\n".join(lines) + "\n")
    cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": started, "log_sha256": sha(log), "log_sanitised": True})
    timings[cid] = round(time.time() - t0, 1)
    ok = (p.returncode == 0) if expect == 0 else (p.returncode != 0)
    print(f"{cid}: exit {p.returncode} in {timings[cid]}s {'ok' if ok else 'UNEXPECTED'}", flush=True)
    if not ok: sys.exit(f"{cid} failed; see {log}")
    return p

def first_line(argv): p = subprocess.run(argv, capture_output=True, text=True, env=ENV); return (p.stdout or p.stderr).splitlines()[0].strip()

# Host prerequisite: swiftc needs libncurses.so.6, which Arch does not ship (only libncursesw).
if subprocess.run([f"{SWIFT}/usr/bin/swiftc", "--version"], capture_output=True, env=ENV).returncode:
    os.symlink(f"{DL}/swift-6.4.1/usr/lib/x86_64-linux-gnu/libncurses.so.6", f"{SWIFT}/usr/lib/swift/linux/libncurses.so.6")

# 1 SDK: build from a synthetic Xcode.app (copied platforms, linked Toolchains), then install for SwiftPM.
shutil.rmtree(f"{W}/sdk", ignore_errors=True); shutil.rmtree(XCODE, ignore_errors=True)
os.makedirs(f"{XCODE}/Contents/Developer/Platforms")
for p in sorted(os.listdir(SDKS)):
    if p.endswith(".platform"): shutil.copytree(f"{SDKS}/{p}", f"{XCODE}/Contents/Developer/Platforms/{p}", symlinks=True)  # copy: xtool sdk build writes into the tree it reads
shutil.copytree(TOOLCHAINS, f"{XCODE}/Contents/Developer/Toolchains", symlinks=True)  # a copy: xtool sdk build deletes usr/lib/clang/*/include of the tree it reads, which wrecked the shared downloads tree through the old symlink (10.INIX-182)
for d in glob.glob(f"{XCODE}/Contents/Developer/Toolchains/*/usr/lib/clang/[0-9]*/"):
    os.makedirs(d + "include", exist_ok=True)  # xtool 1.22.2 finalises the SDK by removing this directory and fails when it is absent
run("sdk-build", [XTOOL, "sdk", "build", XCODE, SDKOUT, "--arch", "x86_64"])
st = subprocess.run([XTOOL, "sdk", "status"], capture_output=True, text=True, env=ENV).stdout
if "is installed" in st and "not installed" not in st:
    if not a.replace_installed_sdk: sys.exit("a Darwin SDK is already installed; pass --replace-installed-sdk to replace it")
    run("sdk-remove", [XTOOL, "sdk", "remove"])
run("sdk-install", [XTOOL, "sdk", "install", XSDK, "--slim"])
# 2.INIX-425: xtool ships usr/lib/clang/<N> without include/ (INIX-087), so every clang module import in the swbuild sim and mac cells failed with
# found_incompatible_headers__check_search_paths. Add the Swift 6.4.1 resource headers, in place and atomically; the old bundle stays as darwin.pre-clang-headers.
PREV = os.path.expanduser("~/.swiftpm/swift-sdks/darwin.pre-clang-headers")
shutil.rmtree(PREV, ignore_errors=True)  # left by an earlier run of this step
run("sdk-clang-headers", [sys.executable, "-I", f"{REPO}/scripts/swift-sdk/fix_clang_headers.py", "--replace", "--bundle", os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle"), "--swift-toolchain", f"{SWIFT}/usr", "--xcode-toolchain", f"{TOOLCHAINS}/XcodeDefault.xctoolchain/usr"])  # 3.INIX-442: xtool drops usr/lib/swift-5.0, swift-5.5, swift-6.2; copy them back from Xcode

# 2 Builds in clean copies of the app source.
APP = f"{HERE}/app"
SDKVER = "27.0"
INSTALLED = os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/Developer/Platforms")
def project(name, extra=None, sdk=None):
    d = f"{W}/{name}"; shutil.rmtree(d, ignore_errors=True); shutil.copytree(APP, d)
    if sdk:  # swiftc links with clang --sysroot, which ignores SDKSettings.json, so LC_BUILD_VERSION sdk would equal minos; -isysroot fixes it
        pkg = open(f"{d}/Package.swift").read(); old = '            name: "Hello"\n'
        assert old in pkg
        flags = json.dumps(["-Xclang-linker", "-isysroot", "-Xclang-linker", f"{INSTALLED}/{sdk}.platform/Developer/SDKs/{sdk}{SDKVER}.sdk"])
        open(f"{d}/Package.swift", "w").write(pkg.replace(old, f'            name: "Hello",\n            linkerSettings: [.unsafeFlags({flags})]\n'))
    if extra: open(f"{d}/Sources/Hello/Broken.swift", "w").write(extra)
    return d
def objs(d): return sorted(os.path.join(r, f) for r, _, fs in os.walk(f"{d}/.build") for f in fs if f.endswith(".o") and "Objects-normal/arm64" in r and not f.endswith("_lto.o"))
shots = {}
for key, triple in (("device", "arm64-apple-ios"), ("sim", "arm64-apple-ios-simulator")):
    d = project(f"proj-{key}", sdk="iPhoneOS" if key == "device" else "iPhoneSimulator")
    run(f"build-{key}", [XTOOL, "dev", "build", "--triple", triple], cwd=d)
    shots[key] = (d, f"{d}/xtool/Hello.app")
negd = project("proj-neg", "let broken: Int = \"not an int\"\n")
run("neg-build-broken", [XTOOL, "dev", "build"], cwd=negd, expect=1)
assert not os.path.exists(f"{negd}/xtool/Hello.app"), "negative build produced an app"
noflag = project("proj-noflag")  # same app without the -isysroot link flag
run("build-device-noflag", [XTOOL, "dev", "build", "--triple", "arm64-apple-ios"], cwd=noflag)
assert "error:" in open(f"{W}/logs/neg-build-broken.log").read(), "negative build log has no compiler error"

# 3 Assertions.
V = ["python3", "-I", f"{HERE}/verify_app.py"]
def verify(cid, key, plat, supported, bid=BUNDLE_ID, expect=0, sdk=SDKVER, app=None):
    run(cid, V + [app or shots[key][1], "--objdump", OBJDUMP, "--platform", plat, "--minos", "17.0", "--sdk", sdk, "--bundle-id", bid, "--supported-platform", supported], expect=expect)
verify("verify-device", "device", "ios", "iPhoneOS")
verify("verify-sim", "sim", "iossimulator", "iPhoneSimulator")
verify("neg-verify-platform", "device", "iossimulator", "iPhoneOS", expect=1)  # device binary must not pass as simulator
verify("neg-verify-bundle-id", "sim", "iossimulator", "iPhoneSimulator", bid="com.example.wrong", expect=1)
verify("neg-verify-sdk-wrong", "device", "ios", "iPhoneOS", sdk="26.0", expect=1)  # a wrong SDK version must be rejected
verify("neg-verify-sdk-noflag", "device", "ios", "iPhoneOS", expect=1, app=f"{noflag}/xtool/Hello.app")  # without -isysroot the field reads 17.0
for k in shots:
    run(f"headers-{k}", [OBJDUMP, "--macho", "--private-headers", f"{shots[k][1]}/Hello"])

# 4 Evidence.
rel = lambda p: os.path.relpath(p, W)
outputs = []
for k, (d, app) in shots.items():
    outputs += [{"id": f"{k}-exe", "path": rel(f"{app}/Hello"), "sha256": sha(f"{app}/Hello")},
                {"id": f"{k}-plist", "path": rel(f"{app}/Info.plist"), "sha256": sha(f"{app}/Info.plist")}]
    for i, o in enumerate(objs(d)): outputs.append({"id": f"{k}-obj{i}", "path": rel(o), "sha256": sha(o)})
oid = lambda pre: [o["id"] for o in outputs if o["id"].startswith(pre)]
mt = lambda p: utc(os.path.getmtime(p))
sdkdirs = {n: f"{SDKS}/{n}.platform/Developer/SDKs/{n}.sdk" for n in ("iPhoneOS", "iPhoneSimulator")}
inputs = []
manifest = f"{DL}/xcode-27-cirrus/manifest.json"
ver = plistlib.load(open(f"{DL}/xcode-27-cirrus/meta/version.plist", "rb"))
assert ver["ProductBuildVersion"] == "27A266a" and ver["CFBundleShortVersionString"] == "27.0", ver
for n, p in sdkdirs.items():
    assert json.load(open(f"{p}/SDKSettings.json"))["Version"] == SDKVER
    inputs.append({"id": f"{n.lower()}-sdk-{SDKVER}", "kind": "sdk", "sha256": tree_hash(p)[0], "produced_on": "linux-x86_64",
                   "provenance": {"origin": f"Xcode {ver['CFBundleShortVersionString']} build {ver['ProductBuildVersion']} (newest available without an Apple login; Xcode 27.1 is not in this image), SDK tree extracted on Linux from the THIRD-PARTY Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27 (see docs/research/inix-006-sdk-extraction.md section 7); sha256 is the SDK tree hash; trust rests on the image digest, no Apple signature was checked",
                                  "retrieved_utc": mt(manifest), "authenticated": False, "archive_sha256": sha(manifest)}})
inputs.append({"id": "xcode-26-toolchains-borrowed", "kind": "toolchain", "sha256": tree_hash(TOOLCHAINS)[0], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Toolchains/ directory of the Xcode 26.0 stand-in, from the mac-node image " + xcode_images.provenance("xcode-disk-26")["origin_ref"] + " (clang headers, Swift runtime libraries and swift_static copied by xtool sdk build); the Cirrus extraction holds SDKs only, so these are not Xcode 27.0 toolchain files",
                              "retrieved_utc": xcode_images.PINS["xcode-disk-26"]["created_utc"], "authenticated": False, "archive_sha256": xcode_images.provenance("xcode-disk-26")["archive_sha256"]}})
for iid, kind, path, origin in (
        ("xtool-appimage", "toolchain", f"{DL}/xtool-1.22.2/xtool-x86_64.AppImage", "https://github.com/xtool-org/xtool release 1.22.2 AppImage"),
        ("swift-6.4.1-ubuntu24.04", "toolchain", f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz", "https://download.swift.org Swift 6.4.1 release for Ubuntu 24.04 (signature file held alongside)"),
        ("llvm-23.1.3", "toolchain", f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64.tar.zst", "LLVM 23.1.3 Linux-X64 release archive (used for llvm-objdump only)"),
        ("darwin-tools-ld64-lld", "dependency", f"{XSDK}/toolset/bin/orig/ld64.lld", "https://github.com/xtool-org/darwin-tools-linux-llvm release fetched by `xtool sdk build`"),
        ("openapplemacros-server", "dependency", f"{XSDK}/OpenAppleMacrosServer", "https://github.com/xtool-org/OpenAppleMacros release fetched by `xtool sdk build`")):
    inputs.append({"id": iid, "kind": kind, "sha256": sha(path), "produced_on": "upstream-download",
                   "provenance": {"origin": origin, "retrieved_utc": mt(path), "authenticated": False}})
inputs.append({"id": "hello-app-source", "kind": "source", "sha256": tree_hash(APP)[0], "produced_on": "linux-x86_64",
               "provenance": {"origin": "scripts/ios-xtool/app in this repository", "retrieved_utc": utc(), "authenticated": False}})
tools = [{"name": n, "version": first_line(v), "sha256": sha(os.path.realpath(p))} for n, v, p in (
    ("xtool", [XTOOL, "--version"], XTOOL), ("swiftc", [f"{SWIFT}/usr/bin/swiftc", "--version"], f"{SWIFT}/usr/bin/swiftc"),
    ("swift-frontend", [f"{SWIFT}/usr/bin/swift-frontend", "--version"], f"{SWIFT}/usr/bin/swift-frontend"),
    ("ld64.lld", [f"{XSDK}/toolset/bin/orig/ld64.lld", "--version"], f"{XSDK}/toolset/bin/orig/ld64.lld"),
    ("llvm-objdump", [OBJDUMP, "--version"], OBJDUMP), ("python3", ["python3", "--version"], shutil.which("python3")))]
git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
built = [f"build-{k}" for k in shots]
stage = lambda s, c, o, r=None: dict({"status": s, "command_ids": c, "output_ids": o}, **({"reason": r} if r else {}))
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-007", "created_utc": utc(),
      "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
      "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {
          "source_inspection": stage("not_run", [], [], "no source reading performed by this run; see docs/research/inix-007-ios-xtool.md for cited sources"),
          "compile": stage("pass", built, oid("device-obj") + oid("sim-obj")),
          "link": stage("pass", built + ["verify-device", "verify-sim"], ["device-exe", "sim-exe"]),
          "resource_processing": stage("not_applicable", [], [], "no asset catalogue, storyboard or Core Data model in the minimal app; xtool writes Info.plist directly"),
          "packaging": stage("pass", built + ["verify-device", "verify-sim"], ["device-exe", "device-plist", "sim-exe", "sim-plist"]),
          "signing": stage("not_run", [], [], "builds are unsigned (xtool dev build without --sign); signing needs Apple Developer authentication"),
          "runtime": stage("unverified", [], [], "no Apple device or Apple hardware host used; a simulator binary is not execution"),
          "distribution": stage("unverified", [], [], "no distribution identity or service")},
      "negative_tests": [
          {"id": "neg-compile", "stage": "compile", "description": "A Swift source with a type error must fail xtool dev build and produce no .app", "command_id": "neg-build-broken", "expected_failure": "swiftc error, non-zero exit, no Hello.app", "result": "pass"},
          {"id": "neg-link-platform", "stage": "link", "description": "The device binary asserted as iossimulator must be rejected", "command_id": "neg-verify-platform", "expected_failure": "LC_BUILD_VERSION platform assertion fails", "result": "pass"},
          {"id": "neg-package-bundle-id", "stage": "packaging", "description": "The simulator Info.plist asserted with a wrong bundle identifier must be rejected", "command_id": "neg-verify-bundle-id", "expected_failure": "CFBundleIdentifier assertion fails", "result": "pass"},
          {"id": "neg-link-sdk-wrong", "stage": "link", "description": "The device binary asserted with LC_BUILD_VERSION sdk 26.0 must be rejected", "command_id": "neg-verify-sdk-wrong", "expected_failure": "LC_BUILD_VERSION sdk assertion fails", "result": "pass"},
          {"id": "neg-link-sdk-noflag", "stage": "link", "description": "The same app linked without the -isysroot linker flag records sdk equal to minos (17.0), so the 27.0 sdk assertion must reject it", "command_id": "neg-verify-sdk-noflag", "expected_failure": "LC_BUILD_VERSION sdk assertion fails", "result": "pass"}],
      "coverage": [{"csv_id": "swiftui", "platform": "iOS", "assertion": x, "result": r} for x, r in (("compile", "pass"), ("link", "pass"), ("package", "pass"), ("runtime", "not_run"))],
      "conclusion": {"result": "partial", "statement": "A SwiftUI iOS app compiled, linked and was assembled as an unsigned .app for arm64 device and arm64 simulator on x86-64 Linux with xtool 1.22.2 and Swift 6.4.1 against the Xcode 27.0 (27A266a) iPhoneOS and iPhoneSimulator SDKs, which are the newest available via a public third-party image; Xcode 27.1 (the board floor) is not published there. Swift 6.4.1 accepted the SDK Swift interfaces. LC_BUILD_VERSION sdk is 27.0 only with an -isysroot linker flag (swiftc passes --sysroot, which clang ignores for SDKSettings.json); without it the field equals minos. Not demonstrated: the 27.1 SDK, an Xcode 27 toolchain (the Toolchains directory is borrowed from Xcode 26.0), signing, resource compilers, execution on Apple hardware, distribution."}}
os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
json.dump(timings, open(f"{W}/timings.json", "w"), indent=1)
try:
    import jsonschema
    jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
except ImportError: print("jsonschema not installed; evidence not validated")
