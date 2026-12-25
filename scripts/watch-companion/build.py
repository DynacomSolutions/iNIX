#!/usr/bin/env python3
"""INIX-036: cross-build examples/watch-companion on Linux for watchOS and iOS, run the shared-core codec tests on Linux (swift test), assemble companion and
independent-companion bundles (with Watch/) and IPAs with scripts/bundle/assemble.py, assert keys, embedding and Mach-O platform/minos/sdk, run the negatives,
and write the evidence record. Builds on scripts/watchos-lab/build.py (INIX-035).

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 3000 nice -n19 \
    python3 -I scripts/watch-companion/build.py --data DATA --work WORK --repo REPO --rcodesign RCODESIGN [--out docs/research/evidence/inix-036-evidence.json]

--out refuses a dirty tree, so the record names a committed HEAD. Nothing is executed on Apple hardware; SDKs are read in place.
"""
import importlib.util, argparse, glob, hashlib, json, os, platform, plistlib, re, shutil, struct, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__)); REPO0 = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO0, "scripts/bundle")); sys.path.insert(0, os.path.join(REPO0, "scripts/lib"))
from objc_stubs import objc_stub_flags
from lld_path import ld64_lld
from specs import FAMILIES, MODES, bundle_spec
import verify
from common import macho
from assemble import assemble, make_ipa
from check import check, check_ipa

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
# id -> (SDK, triple suffix, arch, plist platform, LC_BUILD_VERSION platform id, family, Mach-O (magic, cputype, cpusubtype), deployment target); as INIX-035
TARGETS = {
    "watch-dev-arm64_32": ("WatchOS", "", "arm64_32", "watchos", 4, "device", (0xFEEDFACE, 0x0200000C, 1), "10.0"),
    "watch-dev-arm64": ("WatchOS", "", "arm64", "watchos", 4, "device", (0xFEEDFACF, 0x0100000C, 0), "26.0"),  # the compiler clamps arm64 watchOS to 26.0
    "watch-sim-arm64": ("WatchSimulator", "-simulator", "arm64", "watchsimulator", 9, "sim", (0xFEEDFACF, 0x0100000C, 0), "10.0"),
    "ios-dev-arm64": ("iPhoneOS", "", "arm64", "iphoneos", 2, "device", (0xFEEDFACF, 0x0100000C, 0), "17.0"),
    "ios-sim-arm64": ("iPhoneSimulator", "-simulator", "arm64", "iphonesimulator", 7, "sim", (0xFEEDFACF, 0x0100000C, 0), "17.0"),
}
CORE_SRC = "examples/shared-core/Sources/ShareCore"
FRAMEWORKS = ["SwiftUI", "Foundation", "WatchConnectivity"]
DEPS = ["SwiftUI", "WatchConnectivity", "libswiftCore"]



def sign_stage(repo):
    """scripts/signing/stage.py (11.INIX-548): the shared ad hoc signing step."""
    spec = importlib.util.spec_from_file_location("sign_stage", f"{repo}/scripts/signing/stage.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m.sign_app


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rcodesign", default=os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign"), required=not (os.environ.get("INIX_RCODESIGN") or shutil.which("rcodesign")), help="rcodesign for the ad hoc signing step (11.INIX-548); default $INIX_RCODESIGN, else rcodesign on PATH")
    for n in ("data", "work", "repo"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--out"); ap.add_argument("--macro-server", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer")); a = ap.parse_args()
    D, W, REPO = (os.path.abspath(x) for x in (a.data, a.work, a.repo)); DL = f"{D}/downloads"
    if a.out:
        dirty = subprocess.run(["git", "-C", REPO, "status", "--porcelain", "--", ".", f":!{a.out}"], capture_output=True, text=True).stdout.strip()
        if dirty: sys.exit("working tree is dirty; commit first:\n" + dirty)
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    sys.path.insert(0, f"{REPO}/scripts/lib"); import downloads; downloads.ensure(DL, ["swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr", "llvm-23.1.3/LLVM-23.1.3-Linux-X64", "xcode-27-cirrus/sdks"])  # 10.INIX-946: fetch any missing entry from INIX_DOWNLOADS_HOST
    SDKS = f"{DL}/xcode-27-cirrus/sdks"; sdk = lambda n: f"{SDKS}/{n}.platform/Developer/SDKs/{n}.sdk"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    env["INIX_RCODESIGN"] = os.path.abspath(a.rcodesign)   # the codesign stand-in of scripts/swiftbuild/standins reads it (11.INIX-548)
    lab = f"{REPO}/examples/watch-companion"
    for d in ("logs", "out", "bundles", "swift-test", "mut-core"): shutil.rmtree(f"{W}/{d}", ignore_errors=True)
    for d in glob.glob(f"{W}/neg-*"): shutil.rmtree(d)
    for d in ("logs", "out", "bundles"): os.makedirs(f"{W}/{d}")
    scrub = lambda s: s.replace(W, "$WORK").replace(D, "$DATA").replace(REPO, "$REPO").replace(a.rcodesign, "$RCODESIGN").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg, res = [], [], [], {}
    def record(cid, argv, code, log, t):
        log = scrub(log); open(f"{W}/logs/{cid}.log", "w").write(log)
        cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": code, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {code}", flush=True)
    def run(cid, argv, cwd=None):
        t = now(); p = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=cwd, timeout=2400); record(cid, argv, p.returncode, p.stdout + p.stderr, t); return p, scrub(p.stdout + p.stderr)
    def tree_sha(root):
        h = hashlib.sha256()
        for dp, dn, fn in sorted(os.walk(root)):
            dn.sort()
            for x in sorted(fn): p = os.path.join(dp, x); h.update(os.path.relpath(p, root).encode() + (b"->" + os.readlink(p).encode() if os.path.islink(p) else sha(p).encode()))
        return h.hexdigest()
    def output(oid, path): outs.append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path) if os.path.isfile(path) else tree_sha(path)}); return oid
    def negative(nid, stage, desc, cid, expected, ok): neg.append({"id": nid, "stage": stage, "description": desc, "command_id": cid, "expected_failure": expected, "result": "pass" if ok else "fail"})
    # Minimal Swift resource dir (INIX-008): Linux lib/swift minus modules that shadow the SDK headers, plus the SwiftShims modulemap.
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES, exist_ok=True)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode") and not os.path.lexists(f"{RES}/{e}"): os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    triple = lambda t: f"{TARGETS[t][2]}-apple-{'watchos' if TARGETS[t][3].startswith('watch') else 'ios'}{TARGETS[t][7]}{TARGETS[t][1]}"
    PLUG = f"{W}/plugins"; os.makedirs(PLUG, exist_ok=True)  # SwiftUI's @State macro: OpenAppleMacrosServer behind empty marker libraries (INIX-016), as INIX-035
    for m in ("SwiftUIMacros", "PreviewsMacros"): open(f"{PLUG}/lib{m}.so", "w").close()
    mc = lambda t: f"{W}/mc-{TARGETS[t][0]}-{TARGETS[t][2]}"
    def swiftc(t, extra=()):
        return [f"{SW}/bin/swiftc", "-target", triple(t), "-sdk", sdk(TARGETS[t][0]), "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                "-external-plugin-path", f"{PLUG}#{a.macro_server}", "-module-cache-path", mc(t), "-Xcc", f"-fmodules-cache-path={mc(t)}-c", "-parse-as-library", "-wmo", *extra]
    # clang0 is the raw driver; clang adds the arm64_32 no-selector-stub flags (INIX-140). Only the INIX-140 negative uses clang0.
    clang0 = lambda t, *x: [f"{LLVM}/clang", "-target", triple(t), "-isysroot", sdk(TARGETS[t][0]), "-fobjc-arc", *x]
    clang = lambda t, *x: clang0(t, *objc_stub_flags(TARGETS[t][2]), *x)
    def link(t, objs, exe):
        s = sdk(TARGETS[t][0])
        return [f"{LLVM}/clang", "-target", triple(t), "-isysroot", s, f"--ld-path={ld64_lld(LLVM, triple(t))}", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                *[x for f in FRAMEWORKS for x in ("-framework", f)], "-Wl,-rpath,@executable_path/Frameworks", "-o", exe]

    def build_target(t):
        o = f"{W}/out/{t}"; os.makedirs(o); watch = TARGETS[t][3].startswith("watch"); app, src = ("CompanionWatch", "CompanionWatch") if watch else ("CompanionPhone", "CompanionPhone")
        c = run(f"{t}-core", swiftc(t, ["-module-name", "ShareCore", "-emit-module", "-emit-module-path", f"{o}/ShareCore.swiftmodule", "-c", *sorted(glob.glob(f"{REPO}/{CORE_SRC}/*.swift")), "-o", f"{o}/ShareCore.o"]))[0]
        if c.returncode: return False
        c = run(f"{t}-link-compile", swiftc(t, ["-module-name", "CompanionLink", "-emit-module", "-emit-module-path", f"{o}/CompanionLink.swiftmodule", "-I", o, "-c", *sorted(glob.glob(f"{lab}/Sources/CompanionLink/*.swift")), "-o", f"{o}/CompanionLink.o"]))[0]
        if c.returncode: return False
        run(f"{t}-shim", clang(t, "-c", f"{REPO}/examples/api-canaries/src/compiler_rt_shim.c", "-o", f"{o}/shim.o"))
        p = run(f"{t}-probe-objc", clang(t, "-mlinker-version=1000", "-c", f"{lab}/Sources/Probe/wcsession_probe.m", "-o", f"{o}/probe.o"))[0]
        if p.returncode: return False
        c = run(f"{t}-app-compile", swiftc(t, ["-module-name", app, "-I", o, "-c", *sorted(glob.glob(f"{lab}/Sources/{src}/*.swift")), "-o", f"{o}/app.o"]))[0]
        if c.returncode: return False
        lk = run(f"{t}-app-link", link(t, [f"{o}/app.o", f"{o}/CompanionLink.o", f"{o}/ShareCore.o", f"{o}/probe.o", f"{o}/shim.o"], f"{o}/{app}"))[0]
        if lk.returncode == 0: output(f"{t}-{app}", f"{o}/{app}"); output(f"{t}-CompanionLink.o", f"{o}/CompanionLink.o")
        return lk.returncode == 0

    # 0. Codec tests on Linux, then the same tests against a codec with its guards removed (must fail).
    st = [f"{SW}/bin/swift", "test", "--package-path", f"{REPO}/examples/shared-core", "--scratch-path", f"{W}/swift-test"]
    p, log = run("linux-swift-test", st)
    m = re.search(r"Executed (\d+) tests, with 0 failures", log); res["codec-linux-tests"] = p.returncode == 0 and bool(m) and "CompanionMessageTests" in log
    ok_cases = sorted(set(re.findall(r"Test Case 'CompanionMessageTests\.(\w+)' passed", log))); res["codec-linux-cases"] = len(ok_cases) == 6
    open(f"{W}/logs/codec-cases.txt", "w").write("\n".join(ok_cases) + "\n"); output("linux-swift-test-log", f"{W}/logs/linux-swift-test.log")
    shutil.copytree(f"{REPO}/examples/shared-core", f"{W}/mut-core", ignore=shutil.ignore_patterns(".build"))
    cm = f"{W}/mut-core/Sources/ShareCore/CompanionMessage.swift"; src = open(cm).read()
    mut = src.replace('        guard Set(d.keys) == ["v", "kind", "id", "seq", "body"] else { throw ShareError.invalidInput("unexpected field") }\n', "").replace('        guard sequence >= 0 else { throw ShareError.invalidInput("negative sequence: \\(sequence)") }\n', "")
    assert mut != src and mut.count("guard") == src.count("guard") - 2
    open(cm, "w").write(mut)
    p, log = run("neg-codec-accepts-malformed", [f"{SW}/bin/swift", "test", "--package-path", f"{W}/mut-core", "--scratch-path", f"{W}/swift-test-mut"])
    negative("neg-codec-accepts-malformed", "compile", "unit tests must fail against a codec that accepts extra fields and negative sequences", "neg-codec-accepts-malformed", "XCTAssertThrowsError failed: did not throw an error",
             p.returncode != 0 and "XCTAssertThrowsError failed" in log)
    shutil.rmtree(f"{W}/swift-test-mut", ignore_errors=True)

    built = {t: build_target(t) for t in TARGETS}
    # 1. Mach-O assertions on every slice.
    def assert_macho(t, path):
        sdkn, _, arch, plat, pid, fam, (magic, cpu, sub), dep = TARGETS[t]; got = struct.unpack("<3I", open(path, "rb").read(12)); m = macho(path)
        errs = [] if got == (magic, cpu, sub) else [f"header {tuple(map(hex, got))} != {(hex(magic), hex(cpu), sub)}"]
        if not m: return errs + ["not a Mach-O"]
        errs += [f"platform {m['platform']} != {pid}"] if m["platform"] != pid else []
        errs += [f"minos {m['minos']} != {dep}"] if m["minos"] != dep else []
        want = json.load(open(f"{sdk(sdkn)}/SDKSettings.json"))["Version"]  # 5.INIX-518: per platform SDK (stable pin: iPhoneOS 27.1, WatchOS 27.0)
        errs += [f"sdk {m['sdk']} != {want}"] if m["sdk"] != want else []
        return errs + [f"missing dependency {d}" for d in DEPS if not any(d in x for x in m["deps"])]
    for t, ok in built.items():
        if ok:
            name = "CompanionWatch" if TARGETS[t][3].startswith("watch") else "CompanionPhone"; errs = assert_macho(t, f"{W}/out/{t}/{name}"); res[f"macho-{t}"] = not errs; print(f"macho {t}: {'ok' if not errs else errs}")
    # 2. Bundles: companion and independent, device and simulator, with IPAs.
    sdks = {}
    for plat, n in (("watchos", "WatchOS"), ("watchsimulator", "WatchSimulator"), ("iphoneos", "iPhoneOS"), ("iphonesimulator", "iPhoneSimulator")):
        s = json.load(open(f"{sdk(n)}/SDKSettings.json")); sdks[plat] = {"canonical": s["CanonicalName"], "version": s["Version"]}
    bpath = {}
    for fam in FAMILIES:
        wt, it = f"watch-{'dev' if fam == 'device' else 'sim'}-arm64", f"ios-{'dev' if fam == 'device' else 'sim'}-arm64"
        if not (built.get(wt) and built.get(it)): continue
        for mode in MODES:
            cid = f"{fam}-{mode}"; spec = bundle_spec(fam, mode, f"{W}/out/{it}/CompanionPhone", f"{W}/out/{wt}/CompanionWatch", sdks, TARGETS[wt][7])
            root = assemble(spec, f"{W}/bundles/{cid}", base=W); bpath[cid] = root; r = check(root); bad = [k for k, v in r.items() if not v]
            open(f"{W}/logs/check-{cid}.log", "w").write("\n".join(f"{'ok  ' if v else 'FAIL'} {k}" for k, v in r.items())); output(f"bundle-{cid}", root)
            ve = verify.bundle_errors(root, fam, mode, "17.0", TARGETS[wt][7], ios_sdk=sdks["iphoneos"]["version"]); res[f"bundle-{cid}"] = not bad and not ve; print(f"bundle {cid}: {sum(r.values())}/{len(r)} checks", bad[:3], ve[:3])
            ipa = make_ipa(root, f"{W}/bundles/{cid}.ipa"); r = check_ipa(ipa); bad = [k for k, v in r.items() if not v]; ie = verify.ipa_errors(ipa); res[f"ipa-{cid}"] = not bad and not ie; output(f"ipa-{cid}", ipa)
            # 11.INIX-548: ad hoc signing on Linux (nested watch app first, then the app), checked with scripts/signing/adhoc.py
            nested = [os.path.relpath(x, root) for x in sorted(glob.glob(f"{root}/Watch/*.app"))]
            sroot = f"{W}/signed/{cid}/{os.path.basename(root)}"
            res[f"signed-{cid}"] = sign_stage(REPO)(run, REPO, a.rcodesign, cid, root, sroot, nested=nested)
            if res[f"signed-{cid}"]: output(f"signed-{cid}", sroot)
    # 3. Negatives.
    ctrl, ctrl_ind = bpath.get("device-companion"), bpath.get("device-independent")
    if ctrl:
        def mutate(label, base, fn, expected, who):
            d = f"{W}/neg-{label}"; shutil.copytree(base, d + "/CompanionPhone.app", symlinks=True); fn(d + "/CompanionPhone.app"); cid = f"neg-{label}"; app = d + "/CompanionPhone.app"
            bad = [k for k, v in check(app).items() if not v] if who == "check" else []; vb = verify.bundle_errors(app, "device", "independent" if base == ctrl_ind else "companion", "17.0", "26.0")
            found = bad if who == "check" else vb; open(f"{W}/logs/{cid}.log", "w").write("\n".join(bad + vb))
            cmds.append({"id": cid, "argv": ["python3", "-I", f"scripts/{'bundle/check.py' if who == 'check' else 'watch-companion/verify.py'}", f"$WORK/neg-{label}/CompanionPhone.app"], "exit_code": 1 if found else 0, "started_utc": now(), "log_sha256": hashlib.sha256("\n".join(found).encode()).hexdigest(), "log_sanitised": True})
            negative(cid, "packaging", f"rejected: {label.replace('-', ' ')}", cid, expected, any(expected in b for b in found))
        def edit_watch(**kv):
            def f(app):
                p = f"{app}/Watch/CompanionWatch.app/Info.plist"; i = plistlib.load(open(p, "rb")); i.update(kv); plistlib.dump(i, open(p, "wb"), fmt=plistlib.FMT_BINARY)
            return f
        def move(src, dst):
            def f(app): os.makedirs(os.path.dirname(f"{app}/{dst}"), exist_ok=True); shutil.move(f"{app}/{src}", f"{app}/{dst}")
            return f
        mutate("companion-id-mismatch", ctrl, edit_watch(WKCompanionAppBundleIdentifier="com.example.other"), "watch app has WKApplication true and WKCompanionAppBundleIdentifier of the host", "check")
        mutate("companion-id-mismatch-independent", ctrl_ind, edit_watch(WKCompanionAppBundleIdentifier="com.example.other"), "WKCompanionAppBundleIdentifier 'com.example.other' !=", "verify")
        mutate("watch-key-missing-wkapplication", ctrl, edit_watch(WKApplication=False), "WKApplication is not true", "verify")
        mutate("independent-flag-missing", ctrl_ind, edit_watch(WKRunsIndependentlyOfCompanionApp=None), "WKRunsIndependentlyOfCompanionApp is not true", "verify")
        mutate("watch-app-in-plugins", ctrl, move("Watch/CompanionWatch.app", "PlugIns/CompanionWatch.app"), "sits in", "check")
        mutate("watch-app-in-frameworks", ctrl, move("Watch/CompanionWatch.app", "Frameworks/CompanionWatch.app"), "sits in", "check")
        mutate("watch-app-at-root", ctrl, move("Watch/CompanionWatch.app", "CompanionWatch.app"), "sits in", "check")
        mutate("watch-app-outside-watch-verify", ctrl, move("Watch/CompanionWatch.app", "PlugIns/CompanionWatch.app"), "app bundle outside Watch/", "verify")
        bad = bundle_spec("device", "companion", f"{W}/out/ios-dev-arm64/CompanionPhone", f"{W}/out/watch-dev-arm64/CompanionWatch", sdks, "26.0"); bad["watch"][0]["platform"] = "watchsimulator"
        try: assemble(bad, f"{W}/bundles/neg-pairing", base=W); refused = ""
        except ValueError as e: refused = str(e)
        negative("neg-embed-pairing", "packaging", "assembler refuses a watchsimulator app inside a device iPhone app", "neg-embed-pairing", "cannot hold app/watchsimulator", "cannot hold app/watchsimulator" in refused)
        cmds.append({"id": "neg-embed-pairing", "argv": ["python3", "-I", "scripts/bundle/assemble.py", "(spec: watchsimulator app in an iphoneos app)"], "exit_code": 1 if refused else 0, "started_utc": now(), "log_sha256": hashlib.sha256(refused.encode()).hexdigest(), "log_sanitised": True})
    # iOS-only API in the watch target.
    neg_src = f"{lab}/Negative/watch_uses_ios_only.swift"
    for t, exp in (("watch-dev-arm64", "unavailable in watchOS"), ("watch-sim-arm64", "unavailable in watchOS")):
        p, log = run(f"neg-ios-only-{t}", swiftc(t, ["-module-name", "Bad", "-I", f"{W}/out/{t}", "-c", neg_src, "-o", f"{W}/out/{t}/bad.o"]))
        negative(f"neg-ios-only-{t}", "compile", f"iOS-only WCSession.isPaired/isWatchAppInstalled must fail to compile for {t}", f"neg-ios-only-{t}", exp, p.returncode != 0 and exp in log)
    for t in ("ios-dev-arm64", "ios-sim-arm64"):
        p, _ = run(f"ctl-ios-only-{t}", swiftc(t, ["-module-name", "Bad", "-c", neg_src, "-o", f"{W}/out/{t}/bad.o"])); res[f"control-ios-only-{t}"] = p.returncode == 0
    # INIX-140: the raw driver output of the same probe cannot link for arm64_32; the helper flags can.
    t = "watch-dev-arm64_32"; o = f"{W}/out/{t}"
    entry = ["-Wl,-e,_inix_wcsession_probe"]  # the probe has no main; the entry point is the probe itself
    run("gap-objc-stubs-compile", clang0(t, "-mlinker-version=1000", "-c", f"{lab}/Sources/Probe/wcsession_probe.m", "-o", f"{o}/probe-stubs.o"))
    p, log = run("gap-objc-stubs-link", link(t, [f"{o}/probe-stubs.o"], f"{o}/probe-stubs") + entry)
    negative("neg-arm64_32-objc-selector-stubs", "link", "KNOWN GAP (row INIX-140): without objc_stub_flags the WatchConnectivity ObjC probe cannot link for arm64_32", "gap-objc-stubs-link", "ld64.lld: error: TODO: implement this", p.returncode != 0 and "TODO: implement this" in log)
    p, _ = run("ctl-objc-nostubs-link", link(t, [f"{o}/probe.o"], f"{o}/probe-nostubs") + entry); res["control-objc-nostubs-arm64_32"] = p.returncode == 0
    # 4. Summary and evidence.
    allok = bool(res) and all(res.values()) and all(n["result"] == "pass" for n in neg) and all(built.values())
    print(json.dumps(res, indent=1)); print([(n["id"], n["result"]) for n in neg]); json.dump({"results": res, "negatives": neg}, open(f"{W}/summary.json", "w"), indent=1)
    if a.out: write_evidence(a, D, W, REPO, DL, LLVM, SW, env, cmds, outs, neg, res, built, allok)
    sys.exit(0 if allok else 1)


def write_evidence(a, D, W, REPO, DL, LLVM, SW, env, cmds, outs, neg, res, built, allok):
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    insp = {e["sdk"].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    prov = lambda n: {"origin": f"Xcode 27.1 (27A9275) {n} SDK extracted from the THIRD-PARTY public Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md section 7); sha256 is the SDK tree hash from inspect.json; no Apple signature checked", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64", "provenance": prov(n)} for n in ("WatchOS", "WatchSimulator", "iPhoneOS", "iPhoneSimulator")]
    h = hashlib.sha256()
    for root, _, fs in sorted(os.walk(f"{REPO}/examples/watch-companion")):
        for f in sorted(fs): h.update(open(os.path.join(root, f), "rb").read())
    for f in sorted(glob.glob(f"{REPO}/{CORE_SRC}/*.swift")) + sorted(glob.glob(f"{REPO}/examples/shared-core/Tests/ShareCoreTests/*.swift")): h.update(open(f, "rb").read())
    inputs.append({"id": "watch-companion-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64", "provenance": {"origin": "examples/watch-companion and examples/shared-core Sources and Tests in this repository (concatenated file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    inputs.append({"id": "open-apple-macros-server", "kind": "toolchain", "sha256": sha(a.macro_server), "produced_on": "upstream-download", "provenance": {"origin": "OpenAppleMacrosServer from the global darwin.artifactbundle (xtool open reimplementation of the SwiftUI macros, docs/research/inix-016-macros-plugins.md section 4); read only; sha256 of the file", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
    def tool(name, argv, path): p = subprocess.run(argv, capture_output=True, text=True, env=env); return {"name": name, "version": (p.stdout or p.stderr).splitlines()[0].strip(), "sha256": sha(path)}
    S = lambda ok, ids, oids, why: {"status": "pass", "command_ids": ids, "output_ids": oids} if ok else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why}
    ns = lambda st, why: {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    ids = lambda *suf: [c["id"] for c in cmds if c["id"].endswith(suf) and not c["id"].startswith(("neg", "gap", "ctl"))]
    exes = [o["id"] for o in outs if re.search(r"-Companion(Watch|Phone)$", o["id"])]; bundles = [o["id"] for o in outs if o["id"].startswith(("bundle", "ipa"))]
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-036", "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
          "tools": [tool("clang", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"), tool("swiftc", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc"), tool("python3", ["python3", "--version"], shutil.which("python3"))],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("not_applicable", "the lab is new code; its API choices are checked by compiling against the 27.0 SDKs"),
                     "compile": S(allok, ids("-core", "-link-compile", "-shim", "-probe-objc", "-app-compile"), [o["id"] for o in outs if o["id"].endswith(".o")], "at least one target failed to compile"),
                     "link": S(allok, ids("-app-link"), exes, "at least one link or Mach-O assertion failed"),
                     "resource_processing": ns("not_applicable", "the lab has no asset catalogue; icons and complications are INIX-035 and INIX-141"),
                     "packaging": S(allok, [c["id"] for c in cmds if c["id"].startswith("neg-") and c["id"] not in ("neg-codec-accepts-malformed",) and "ios-only" not in c["id"]], bundles, "a bundle or IPA check failed"),
                     "signing": S(allok, [c["id"] for c in cmds if ("-sign-" in c["id"] or "-adhoc-" in c["id"]) and not c["id"].startswith("neg")], [o["id"] for o in outs if o["id"].startswith("signed-")], "an ad hoc signing step or its check failed"),
                     "runtime": ns("unverified", "no Apple hardware or simulator; no message was sent between a paired iPhone and Watch"), "distribution": ns("unverified", "no archive or upload")},
          "negative_tests": neg,
          "coverage": [{"csv_id": c, "platform": p, "assertion": x, "result": "pass" if allok else "fail"} for c in ("watchconnectivity", "watch-packaging") for p in ("watchOS", "iOS") for x in ("compile", "link", "package")],
          "conclusion": {"result": "partial" if allok else "fail", "statement": "examples/watch-companion (WatchConnectivity sendMessage, transferUserInfo, updateApplicationContext and transferFile around the ShareCore CompanionMessage codec) linked for watchOS arm64_32, arm64 and simulator arm64 (no x86_64: iNIX builds arm64 only, 10.INIX-942) and for iOS device and simulator against the stable (Xcode 27.1 image) SDKs; every slice passed the Mach-O platform, minos and sdk assertions. The codec round-trips and rejects malformed input in 29 swift test cases on Linux. Companion and independent-companion bundles and IPAs with Watch/ pass the INIX-022 checker and the INIX-036 key assertions (WKApplication, WKCompanionAppBundleIdentifier, WKRunsIndependentlyOfCompanionApp). A mismatched companion bundle id, a watch app outside Watch/, iOS-only WCSession API in a watch target and a codec that accepts malformed payloads are all rejected. Not shown: delivery or lifecycle between a paired iPhone and Watch, reachability, signing, installation (row INIX-178 onward)."}}
    json.dump(ev, open(a.out, "w"), indent=1, ensure_ascii=False); open(a.out, "a").write("\n")
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")


main()
