#!/usr/bin/env python3
"""INIX-035: build examples/watchos-lab on Linux for watchOS (device arm64_32 and arm64, simulator arm64 only, 10.INIX-942: no x86_64 simulator) and its iOS companion,
assemble standalone and companion bundles with scripts/bundle/assemble.py, assert Mach-O and bundle shape, run the 028 gate, and write the evidence record.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 3000 nice -n19 \
    python3 -I scripts/watchos-lab/build.py --data DATA --work WORK --repo REPO [--rt DARWIN_COMPILER_RT_INSTALL] [--out docs/research/evidence/inix-035-evidence.json] [--part K/2]

13.INIX-905: CI runs one cell per --part. A part record covers its own targets only (the device slices, or the simulator slices), so committed evidence comes from a run without --part.
--out refuses a dirty tree, so the record names a committed HEAD. Nothing is executed on Apple hardware; SDKs are read in place.
"""
import argparse, concurrent.futures, glob, hashlib, json, os, platform, plistlib, re, shutil, struct, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__)); REPO0 = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO0, "scripts/bundle")); sys.path.insert(0, os.path.join(REPO0, "scripts/lib"))
from objc_stubs import objc_stub_flags
from lld_path import ld64_lld
from specs import FAMILIES, IOS_ID, bundle_specs
from common import macho
from assemble import assemble, make_ipa
from check import check, check_ipa

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
# id -> (SDK, triple suffix, arch, plist platform, LC_BUILD_VERSION platform id, family, Mach-O (magic, cputype, cpusubtype), deployment target)
TARGETS = {
    "watch-dev-arm64_32": ("WatchOS", "", "arm64_32", "watchos", 4, "device", (0xFEEDFACE, 0x0200000C, 1), "10.0"),
    "watch-dev-arm64": ("WatchOS", "", "arm64", "watchos", 4, "device", (0xFEEDFACF, 0x0100000C, 0), "26.0"),  # the compiler clamps arm64 watchOS to 26.0
    "watch-sim-arm64": ("WatchSimulator", "-simulator", "arm64", "watchsimulator", 9, "sim", (0xFEEDFACF, 0x0100000C, 0), "10.0"),
    "ios-dev-arm64": ("iPhoneOS", "", "arm64", "iphoneos", 2, "device", (0xFEEDFACF, 0x0100000C, 0), "17.0"),
    "ios-sim-arm64": ("iPhoneSimulator", "-simulator", "arm64", "iphonesimulator", 7, "sim", (0xFEEDFACF, 0x0100000C, 0), "17.0"),
}
# 13.INIX-905: --part K/N builds the targets of PARTS[K-1] and everything that needs only them (Mach-O assertions, gates, bundles, negatives, known gaps), so CI runs one cell per part and no cell is long.
# The parts hold every target once. The simulator part builds the arm64 watch and iOS simulators. Each bundle needs a watch
# app and an iOS companion of the same family, so each part holds both. The device part runs every check that reads a device slice or the device bundles (gate, embedding and pairing negatives, known gaps).
# scripts/ci/selftest_heavy_split.py proves the split.
PARTS = (("watch-dev-arm64_32", "watch-dev-arm64", "ios-dev-arm64"), ("watch-sim-arm64", "ios-sim-arm64"))
WATCH_DEPS = ["SwiftUI", "WatchKit", "HealthKit", "UserNotifications", "WatchConnectivity", "libswiftCore"]
FRAMEWORKS = ["SwiftUI", "Foundation", "HealthKit", "UserNotifications", "WatchConnectivity"]
CORE_SRC = "examples/shared-core/Sources/ShareCore"
PRODUCT_FILES = {"standalone": "watch-only", "companion": "companion", "companion-independent": "companion-independent"}


def select_targets(part, targets):
    """The ids of the targets that a --part K/N run builds: `targets` (the --targets list, every target by default) when `part` is None."""
    if part is None:
        return list(targets)
    m = re.fullmatch(r"(\d+)/(\d+)", part)
    if not m or int(m[2]) != len(PARTS) or not 1 <= int(m[1]) <= len(PARTS):
        sys.exit(f"--part {part!r}: expected K/{len(PARTS)} with 1 <= K <= {len(PARTS)}")
    return list(PARTS[int(m[1]) - 1])


def main():
    ap = argparse.ArgumentParser()
    for n in ("data", "work", "repo"): ap.add_argument("--" + n, required=True)
    ap.add_argument("--out"); ap.add_argument("--rt"); ap.add_argument("--macro-server", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer")); ap.add_argument("--targets", default=",".join(TARGETS)); ap.add_argument("--part", help=f"K/{len(PARTS)}: build only the targets of part K (13.INIX-905); default every target"); a = ap.parse_args()
    D, W, REPO = (os.path.abspath(x) for x in (a.data, a.work, a.repo)); DL = f"{D}/downloads"
    if a.out:
        dirty = subprocess.run(["git", "-C", REPO, "status", "--porcelain", "--", ".", f":!{a.out}"], capture_output=True, text=True).stdout.strip()
        if dirty: sys.exit("working tree is dirty; commit first:\n" + dirty)
    LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"
    sys.path.insert(0, f"{REPO}/scripts/lib"); import downloads; downloads.ensure(DL, ["swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr", "llvm-23.1.3/LLVM-23.1.3-Linux-X64", "xcode-27-cirrus/sdks"])  # 10.INIX-946: fetch any missing entry from INIX_DOWNLOADS_HOST
    SDKS = f"{DL}/xcode-27-cirrus/sdks"; sdk = lambda n: f"{SDKS}/{n}.platform/Developer/SDKs/{n}.sdk"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    lab, srcs = f"{REPO}/examples/watchos-lab", f"{REPO}/scripts/watchos-lab/src"
    shutil.rmtree(f"{W}/logs", ignore_errors=True); shutil.rmtree(f"{W}/out", ignore_errors=True); shutil.rmtree(f"{W}/bundles", ignore_errors=True)
    for d in glob.glob(f"{W}/neg-*"): shutil.rmtree(d)
    for d in ("logs", "out", "bundles"): os.makedirs(f"{W}/{d}")
    scrub = lambda s: s.replace(W, "$WORK").replace(D, "$DATA").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg, res = [], [], [], {}
    # 10.INIX-893: target builds run in parallel. Each worker records into its own lists, merged in target order, so the evidence order stays as before.
    sink = threading.local()
    def run(cid, argv, cwd=None):
        t = now(); p = subprocess.run(argv, capture_output=True, text=True, env=env, cwd=cwd, timeout=2400)
        log = scrub(p.stdout + p.stderr); open(f"{W}/logs/{cid}.log", "w").write(log)
        getattr(sink, "cmds", cmds).append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
        print(f"{cid}: exit {p.returncode}", flush=True); return p, log
    def output(oid, path): getattr(sink, "outs", outs).append({"id": oid, "path": os.path.relpath(path, W), "sha256": sha(path) if os.path.isfile(path) else tree_sha(path)}); return oid
    def tree_sha(root):
        h = hashlib.sha256()
        for dp, dn, fn in sorted(os.walk(root)):
            dn.sort()
            for x in sorted(fn): p = os.path.join(dp, x); h.update(os.path.relpath(p, root).encode() + (b"->" + os.readlink(p).encode() if os.path.islink(p) else sha(p).encode()))
        return h.hexdigest()
    def negative(nid, stage, desc, cid, expected, ok): neg.append({"id": nid, "stage": stage, "description": desc, "command_id": cid, "expected_failure": expected, "result": "pass" if ok else "fail"})
    # Minimal Swift resource dir (INIX-008): Linux lib/swift minus modules that shadow the SDK headers, plus the SwiftShims modulemap.
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES, exist_ok=True)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode") and not os.path.lexists(f"{RES}/{e}"): os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    triple = lambda t: f"{TARGETS[t][2]}-apple-{'watchos' if TARGETS[t][3].startswith('watch') else 'ios'}{TARGETS[t][7]}{TARGETS[t][1]}"
    # SwiftUI's @State is a macro: the macro implementation comes from the Linux OpenAppleMacrosServer of the global Swift SDK bundle (INIX-016), read only, via empty marker libraries.
    PLUG = f"{W}/plugins"; os.makedirs(PLUG, exist_ok=True)
    for m in ("SwiftUIMacros", "PreviewsMacros"): open(f"{PLUG}/lib{m}.so", "w").close()
    mc = lambda t: f"{W}/mc-{TARGETS[t][0]}-{TARGETS[t][2]}"  # module caches are per SDK and architecture
    def swiftc(t, extra=()):
        return [f"{SW}/bin/swiftc", "-target", triple(t), "-sdk", sdk(TARGETS[t][0]), "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                "-external-plugin-path", f"{PLUG}#{a.macro_server}", "-module-cache-path", mc(t), "-Xcc", f"-fmodules-cache-path={mc(t)}-c", "-parse-as-library", "-wmo", *extra]
    # clang0 is the raw driver; clang adds the arm64_32 no-selector-stub flags (INIX-140) so no per-build hand flag is needed. Only the INIX-140 negative uses clang0.
    clang0 = lambda t, *x: [f"{LLVM}/clang", "-target", triple(t), "-isysroot", sdk(TARGETS[t][0]), "-fobjc-arc", *x]
    clang = lambda t, *x: clang0(t, *objc_stub_flags(TARGETS[t][2]), *x)
    # INIX-116: with --rt the links use the built libclang_rt.<platform>.a (arm64_32 included) instead of the INIX-028 shim.
    RTDIR = f"{a.rt}/usr/lib/clang/21/lib/darwin" if a.rt and os.path.isdir(a.rt) else None
    RTNAME = {"watchos": "watchos", "watchsimulator": "watchossim", "iphoneos": "ios", "iphonesimulator": "iossim"}
    def link(t, objs, exe, appex=False, rt=None):
        rt = rt or RTDIR
        s = sdk(TARGETS[t][0]); rp = ["@executable_path/../../Frameworks"] if appex else ["@executable_path/Frameworks"]
        return [f"{LLVM}/clang", "-target", triple(t), "-isysroot", s, f"--ld-path={ld64_lld(LLVM, triple(t))}", "-mlinker-version=1000", *objs, f"-L{s}/usr/lib/swift",
                *[x for f in FRAMEWORKS + (["WidgetKit"] if appex else []) for x in ("-framework", f)], *[f"-Wl,-rpath,{r}" for r in rp], *(["-Wl,-e,_NSExtensionMain"] if appex else []),
                *([f"-L{rt}", "-lclang_rt." + RTNAME[TARGETS[t][3]]] if rt else []), "-o", exe]
    # Cache of every compiled input so negatives reuse the objects.
    def build_target(t):
        o = f"{W}/out/{t}"; os.makedirs(o); sdkn, _, arch, plat, pid, fam, hdr, dep = TARGETS[t]; watch = plat.startswith("watch"); ok = {}
        core = run(f"{t}-core", swiftc(t, ["-module-name", "ShareCore", "-emit-module", "-emit-module-path", f"{o}/ShareCore.swiftmodule", "-c", *sorted(glob.glob(f"{REPO}/{CORE_SRC}/*.swift")), "-o", f"{o}/ShareCore.o"]))[0]
        if core.returncode: return ok
        output(f"{t}-ShareCore.o", f"{o}/ShareCore.o")
        objc = watch
        if not RTDIR: run(f"{t}-shim", clang(t, "-c", f"{REPO}/examples/api-canaries/src/compiler_rt_shim.c", "-o", f"{o}/shim.o"))
        if objc: run(f"{t}-canary-objc", clang(t, "-Dmain=inix_canary_unused_main", "-c", f"{REPO}/examples/api-canaries/src/canaries.m", "-o", f"{o}/canary-objc.o"))
        shim = [] if RTDIR else [f"{o}/shim.o"]; extra = shim + ([f"{o}/canary-objc.o"] if objc else [])
        if watch:
            c = run(f"{t}-app-compile", swiftc(t, ["-module-name", "WatchLab", "-I", o, "-c", *sorted(glob.glob(lab + "/Sources/WatchLab/*.swift")), f"{REPO}/examples/api-canaries/src/canaries.swift", "-o", f"{o}/app.o"]))[0]
            if c.returncode == 0:
                lk = run(f"{t}-app-link", link(t, [f"{o}/app.o", f"{o}/ShareCore.o", *extra], f"{o}/WatchLab"))[0]; ok["app"] = lk.returncode == 0 and output(f"{t}-WatchLab", f"{o}/WatchLab")
            c = run(f"{t}-appex-compile", swiftc(t, ["-module-name", "Complication", "-application-extension", "-I", o, "-c", *glob.glob(lab + "/Sources/WatchLabComplication/*.swift"), "-o", f"{o}/appex.o"]))[0]
            if c.returncode == 0:
                lk = run(f"{t}-appex-link", link(t, [f"{o}/appex.o", f"{o}/ShareCore.o", *shim], f"{o}/Complication", appex=True))[0]; ok["appex"] = lk.returncode == 0 and output(f"{t}-Complication", f"{o}/Complication")
        else:
            c = run(f"{t}-companion-compile", swiftc(t, ["-module-name", "WatchLabCompanion", "-I", o, "-c", *glob.glob(lab + "/Sources/WatchLabCompanion/*.swift"), "-o", f"{o}/companion.o"]))[0]
            if c.returncode == 0:
                lk = run(f"{t}-companion-link", link(t, [f"{o}/companion.o", f"{o}/ShareCore.o", *shim], f"{o}/WatchLabCompanion"))[0]; ok["app"] = lk.returncode == 0 and output(f"{t}-WatchLabCompanion", f"{o}/WatchLabCompanion")
        return ok

    def cpus():
        n = len(os.sched_getaffinity(0))
        try:
            q, per = open("/sys/fs/cgroup/cpu.max").read().split()[:2]
            if q != "max": n = min(n, int(q) // int(per))
        except (OSError, ValueError): pass
        return max(1, n)
    def build_recorded(t):
        sink.cmds, sink.outs = [], []
        try: return build_target(t), sink.cmds, sink.outs
        finally: del sink.cmds, sink.outs
    if a.part and a.targets != ",".join(TARGETS): sys.exit("--part and --targets are two ways to pick the targets: give one")
    names = select_targets(a.part, a.targets.split(","))
    # Module caches are per SDK and architecture and no two targets share both, so concurrent builds do not share a cache. Each build keeps its own out dir.
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(len(names), cpus()))) as pool: done = list(pool.map(build_recorded, names))
    built = {}
    for t, (ok, c, o) in zip(names, done): built[t] = ok; cmds.extend(c); outs.extend(o)
    # 1. Mach-O assertions.
    def assert_macho(t, path, deps):
        sdkn, _, arch, plat, pid, fam, (magic, cpu, sub), dep = TARGETS[t]; h = open(path, "rb").read(12); m = macho(path)
        got = struct.unpack("<3I", h)
        errs = [] if got == (magic, cpu, sub) else [f"header {tuple(map(hex, got))} != {(hex(magic), hex(cpu), sub)}"]
        if not m: return errs + ["not a Mach-O"]
        errs += [f"platform {m['platform']} != {pid}"] if m["platform"] != pid else []
        errs += [f"minos {m['minos']} != {dep}"] if m["minos"] != dep else []
        want = json.load(open(f"{sdk(sdkn)}/SDKSettings.json"))["Version"]  # 5.INIX-518: per platform (stable pin: iPhoneOS 27.1, WatchOS 27.0)
        errs += [f"sdk {m['sdk']} != {want}"] if m["sdk"] != want else []
        errs += [f"missing dependency {d}" for d in deps if not any(d in x for x in m["deps"])]
        return errs
    for t, ok in built.items():
        for kind, deps in (("app", WATCH_DEPS if t.startswith("watch") else ["SwiftUI", "WatchConnectivity", "libswiftCore"]), ("appex", ["WidgetKit", "SwiftUI", "libswiftCore"])):
            if ok.get(kind):
                name = {"app": "WatchLab" if t.startswith("watch") else "WatchLabCompanion", "appex": "Complication"}[kind]; errs = assert_macho(t, f"{W}/out/{t}/{name}", deps)
                res[f"macho-{t}-{kind}"] = not errs; print(f"macho {t} {kind}: {'ok' if not errs else errs}")
    # 2. Latest-SDK gate (028) on the 64-bit device slice; it parses thin 64-bit Mach-O only and knows device platform ids only.
    gate = f"{REPO}/scripts/api-canaries/gate.py"
    avail = {}
    d = f"{sdk('WatchOS')}/usr/lib/swift/System.swiftmodule"; ifs = sorted(f for f in os.listdir(d) if f.endswith(".swiftinterface")); lines = open(f"{d}/{ifs[0]}", encoding="utf-8").read().splitlines()
    n = next(i for i, l in enumerate(lines) if "struct Stat" in l and not l.startswith("//")); avail["system-stat"] = avail["swift64-any-apple-os"] = lines[n - 1]
    avail["swift64-module-selector"] = next(l for l in lines if l.startswith("// swift-compiler-version:"))
    avail["nstextblock-edge-width"] = next(l.strip() for l in open(f"{sdk('WatchOS')}/System/Library/Frameworks/UIKit.framework/Headers/NSTextTable.h", encoding="utf-8") if "setWidth:(CGFloat)width type:" in l and "rectEdge" in l)
    json.dump({k: {"availability": v} for k, v in avail.items()}, open(f"{W}/results.json", "w"))
    gate_args = lambda exe, floor: ["python3", "-I", gate, "check", "--binary", exe, "--platform", "watchos", "--floor", floor, "--results", f"{W}/results.json"]
    for t in ("watch-dev-arm64", "watch-dev-arm64_32"):
        if not built.get(t, {}).get("app"): continue
        g = run(f"gate-{t}-27.0", gate_args(f"{W}/out/{t}/WatchLab", "27.0")); res[f"gate-{t}"] = g[0].returncode == 0
        g1, log1 = run(f"gate-{t}-27.1", gate_args(f"{W}/out/{t}/WatchLab", "27.1"))
        negative(f"neg-gate-floor-{t}", "link", f"gate at floor 27.1 on the 27.0 {t} build must fail", f"gate-{t}-27.1", "SDK 27.0 is below the watchOS floor 27.1", g1.returncode != 0 and "below the watchOS floor 27.1" in log1)
    # 3. Bundles.
    sdks = {}
    for plat, n in (("watchos", "WatchOS"), ("watchsimulator", "WatchSimulator"), ("iphoneos", "iPhoneOS"), ("iphonesimulator", "iPhoneSimulator")):
        s = json.load(open(f"{sdk(n)}/SDKSettings.json")); sdks[plat] = {"canonical": s["CanonicalName"], "version": s["Version"]}
    bpath = {}
    SA = f"{REPO}/scripts/swiftbuild/standins/actool.py"; assets_cache = {}
    def watch_assets(plat, mdt):
        """Assets.car and partial Info.plist for the lab catalogue from the INIX-078 actool stand-in (INIX-141): single-size icon and four complication families."""
        if (plat, mdt) not in assets_cache:
            od = f"{W}/assets/{plat}-{mdt}"; os.makedirs(od, exist_ok=True); cid = f"actool-{plat}-{mdt}"
            p, _ = run(cid, ["python3", "-I", SA, f"{lab}/Assets.xcassets", "--compile", od, "--platform", plat, "--minimum-deployment-target", mdt, "--target-device", "watch",
                             "--app-icon", "AppIcon", "--complication", "Complication", "--output-partial-info-plist", f"{od}/partial.plist"])
            res[f"assets-{plat}-{mdt}"] = p.returncode == 0 and os.path.isfile(f"{od}/Assets.car")
            if res[f"assets-{plat}-{mdt}"]: output(f"assets-car-{plat}-{mdt}", f"{od}/Assets.car")
            assets_cache[(plat, mdt)] = {"car": f"{od}/Assets.car", "plist": f"{od}/partial.plist"} if res[f"assets-{plat}-{mdt}"] else None
        return assets_cache[(plat, mdt)]
    def assemble_check(cid, spec, ipa=False):
        try: root = assemble(spec, f"{W}/bundles/{cid}", base=W)
        except Exception as e: res[f"bundle-{cid}"] = False; print(cid, "assemble failed:", e); return None
        r = check(root); bad = [k for k, v in r.items() if not v]; res[f"bundle-{cid}"] = not bad; bpath[cid] = root
        open(f"{W}/logs/check-{cid}.log", "w").write("\n".join(f"{'ok  ' if v else 'FAIL'} {k}" for k, v in r.items())); output(f"bundle-{cid}", root)
        print(f"bundle {cid}: {sum(r.values())}/{len(r)} checks", bad[:3])
        if ipa:
            p = make_ipa(root, f"{W}/bundles/{cid}.ipa"); r = check_ipa(p); bad = [k for k, v in r.items() if not v]; res[f"ipa-{cid}"] = not bad; output(f"ipa-{cid}", p); print(f"ipa {cid}: {sum(r.values())}/{len(r)}", bad[:3])
        return root
    for fam, (ip, wp) in FAMILIES.items():
        wt, it = f"watch-{'dev' if fam == 'device' else 'sim'}-arm64", f"ios-{'dev' if fam == 'device' else 'sim'}-arm64"
        if not (built.get(wt, {}).get("app") and built.get(wt, {}).get("appex") and built.get(it, {}).get("app")): continue
        specs = bundle_specs(fam, f"{W}/out/{it}/WatchLabCompanion", f"{W}/out/{wt}/WatchLab", f"{W}/out/{wt}/Complication", sdks, TARGETS[wt][7], watch_assets(wp, TARGETS[wt][7]))
        for variant, s in specs.items(): assemble_check(f"{fam}-{variant}", s, ipa=variant != "standalone")
    # Standalone bundles for every other watch slice that linked .
    for t, ok in built.items():
        if t.startswith("watch") and t not in ("watch-dev-arm64", "watch-sim-arm64") and ok.get("app") and ok.get("appex"):
            ip, wp = FAMILIES[TARGETS[t][5]]; s = bundle_specs(TARGETS[t][5], "x", f"{W}/out/{t}/WatchLab", f"{W}/out/{t}/Complication", sdks, TARGETS[t][7], watch_assets(wp, TARGETS[t][7]))["standalone"]
            assemble_check(f"standalone-{TARGETS[t][2]}-{TARGETS[t][3]}", s)
    # 4. Negatives: iOS-only API on watchOS; wrong embedding locations.
    if "watch-dev-arm64" in built:
        t = "watch-dev-arm64"; o = f"{W}/out/{t}"
        for nid, src, expected in (("module", "bad_ios_only.swift", "no such module 'CoreTelephony'"), ("symbol", "bad_ios_only_symbol.swift", "unavailable")):
            p, log = run(f"neg-ios-only-{nid}-watchos", swiftc(t, ["-module-name", "Bad", "-c", f"{srcs}/{src}", "-o", f"{o}/bad.o"]))
            negative(f"neg-ios-only-{nid}-watchos", "compile", f"iOS-only API ({src}) must fail to compile for watchOS", f"neg-ios-only-{nid}-watchos", expected, p.returncode != 0 and expected in log)
            ctl, _ = run(f"ctl-ios-only-{nid}-ios", swiftc("ios-dev-arm64", ["-module-name", "Bad", "-c", f"{srcs}/{src}", "-o", f"{o}/bad-ios.o"]))
            res[f"control-ios-only-{nid}"] = ctl.returncode == 0
    ctrl = bpath.get("device-companion")
    if ctrl:
        def mutate(label, fn, expected):
            d = f"{W}/neg-{label}"; shutil.copytree(ctrl, d + "/WatchLabCompanion.app", symlinks=True); fn(d + "/WatchLabCompanion.app")
            cid = f"neg-embed-{label}"; r = check(d + "/WatchLabCompanion.app"); bad = [k for k, v in r.items() if not v]
            open(f"{W}/logs/{cid}.log", "w").write("\n".join(bad)); cmds.append({"id": cid, "argv": ["python3", "-I", "scripts/bundle/check.py", f"$WORK/neg-{label}/WatchLabCompanion.app"], "exit_code": 1 if bad else 0, "started_utc": now(), "log_sha256": hashlib.sha256("\n".join(bad).encode()).hexdigest(), "log_sanitised": True})
            negative(cid, "packaging", f"checker rejects: {label.replace('-', ' ')}", cid, expected, any(expected in b for b in bad))
        def move(src, dst):
            def f(app): os.makedirs(os.path.dirname(f"{app}/{dst}"), exist_ok=True); shutil.move(f"{app}/{src}", f"{app}/{dst}")
            return f
        def rename_icon(app):  # the watch app's Info.plist names an app icon that Assets.car does not hold
            f = f"{app}/Watch/WatchLab.app/Info.plist"; i = plistlib.load(open(f, "rb")); i["CFBundleIcons"]["CFBundlePrimaryIcon"]["CFBundleIconName"] = "NoSuchIcon"; plistlib.dump(i, open(f, "wb"), fmt=plistlib.FMT_BINARY)
        mutate("icon-name-not-in-assets-car", rename_icon, "is an app icon in Assets.car")
        mutate("watch-app-in-plugins", move("Watch/WatchLab.app", "PlugIns/WatchLab.app"), "sits in")
        mutate("watch-app-in-frameworks", move("Watch/WatchLab.app", "Frameworks/WatchLab.app"), "sits in")
        mutate("watch-app-at-root", move("Watch/WatchLab.app", "WatchLab.app"), "sits in")
        mutate("complication-in-ios-plugins", move("Watch/WatchLab.app/PlugIns/Complication.appex", "PlugIns/Complication.appex"), "Mach-O platform id 2")
        mutate("complication-beside-watch-app", move("Watch/WatchLab.app/PlugIns/Complication.appex", "Watch/Complication.appex"), "sits in")
        # The assembler itself refuses a simulator watch app in a device iPhone app.
        bad = bundle_specs("device", f"{W}/out/ios-dev-arm64/WatchLabCompanion", f"{W}/out/watch-dev-arm64/WatchLab", f"{W}/out/watch-dev-arm64/Complication", sdks, "26.0")["companion"]
        bad["watch"][0]["platform"] = "watchsimulator"
        try: assemble(bad, f"{W}/bundles/neg-pairing", base=W); refused = ""
        except ValueError as e: refused = str(e)
        negative("neg-embed-pairing", "packaging", "assembler refuses a watchsimulator app inside a device iPhone app", "neg-embed-pairing", "cannot hold app/watchsimulator", "cannot hold app/watchsimulator" in refused)
        cmds.append({"id": "neg-embed-pairing", "argv": ["python3", "-I", "scripts/bundle/assemble.py", "(spec: watchsimulator app in an iphoneos app)"], "exit_code": 1 if refused else 0, "started_utc": now(), "log_sha256": hashlib.sha256(refused.encode()).hexdigest(), "log_sanitised": True})
    # 5. Known gaps, reproduced as failing links (expected_failure names the exact diagnostic).
    if "watch-dev-arm64_32" in built:
        t = "watch-dev-arm64_32"; o = f"{W}/out/{t}"
        # Default clang output with a modern -mlinker-version calls objc_msgSend$<selector>, which ld64.lld must synthesise; it cannot for arm64_32.
        hello = f"{REPO}/scripts/watch-vision/src/hello_foundation.m"
        for tt, flag, cid in (("watch-dev-arm64_32", clang0, "stubs"), ("watch-dev-arm64_32", clang, "nostubs"), ("watch-dev-arm64", clang, "arm64-stubs")):
            oo = f"{W}/out/{tt}"; run(f"gap-objc-{cid}-compile", flag(tt, "-mlinker-version=1000", "-c", hello, "-o", f"{oo}/hello-{cid}.o"))
            p, log = run(f"gap-objc-{cid}-link", link(tt, [f"{oo}/hello-{cid}.o"], f"{oo}/hello-{cid}"))
            if cid == "stubs": negative("gap-arm64_32-objc-selector-stubs", "link", "KNOWN GAP (row INIX-140): ld64.lld 23.1.3 cannot link Objective-C objects that use objc_msgSend$ selector stubs for arm64_32", f"gap-objc-{cid}-link", "ld64.lld: error: TODO: implement this", p.returncode != 0 and "TODO: implement this" in log)
            else: res[f"control-objc-{cid}"] = p.returncode == 0
        if RTDIR:
            # INIX-116: the same C probe links for arm64 and arm64_32 against the built libclang_rt.watchos.a and fails for arm64_32 without it.
            for tt in ("watch-dev-arm64", "watch-dev-arm64_32"):
                if tt not in built: continue
                oo = f"{W}/out/{tt}"; run(f"rt-{tt}-compile", clang(tt, "-c", f"{srcs}/probe_available.c", "-o", f"{oo}/probe.o"))
                base = [f"{LLVM}/clang", "-target", triple(tt), "-isysroot", sdk("WatchOS"), f"--ld-path={ld64_lld(LLVM, triple(tt))}", "-mlinker-version=1000", f"{oo}/probe.o"]
                p, log = run(f"rt-{tt}-link", [*base, f"-L{RTDIR}", "-lclang_rt.watchos", "-o", f"{oo}/probe"]); res[f"control-compiler-rt-{tt}"] = p.returncode == 0
                if tt != "watch-dev-arm64_32": continue  # arm64 is clamped to watchOS 26.0, so the probe needs no runtime check there
                p, log = run(f"neg-rt-{tt}-link", [*base, "-o", f"{oo}/probe-nort"])
                negative(f"neg-compiler-rt-{tt}", "link", f"__builtin_available on {tt} without libclang_rt.watchos.a must fail", f"neg-rt-{tt}-link", "undefined symbol: __isPlatformVersionAtLeast", p.returncode != 0 and "__isPlatformVersionAtLeast" in log)
    # 6. Summary and evidence.
    products_ok = True
    for t, products in built.items():
        required = ("app", "appex") if t.startswith("watch") else ("app",)
        missing = [product for product in required if not products.get(product)]
        if missing:
            print(f"{t}: missing build products: {', '.join(missing)}")
            products_ok = False
    allok = products_ok and bool(res) and all(res.values()) and all(n["result"] == "pass" for n in neg)
    print(json.dumps(res, indent=1)); print([(n["id"], n["result"]) for n in neg]); json.dump({"results": res, "negatives": neg}, open(f"{W}/summary.json", "w"), indent=1)
    if a.out: write_evidence(a, D, W, REPO, DL, LLVM, SW, env, cmds, outs, neg, res, built, allok, sdks)
    sys.exit(0 if allok else 1)


def write_evidence(a, D, W, REPO, DL, LLVM, SW, env, cmds, outs, neg, res, built, allok, sdks):
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    insp = {e["sdk"].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    prov = lambda n: {"origin": f"Xcode 27.1 (27A9275) {n} SDK extracted from the THIRD-PARTY public Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27.1 (docs/research/inix-006-sdk-extraction.md section 7); sha256 is the SDK tree hash from inspect.json; no Apple signature checked", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64", "provenance": prov(n)} for n in ("WatchOS", "WatchSimulator", "iPhoneOS", "iPhoneSimulator")]
    h = hashlib.sha256()
    for root, _, fs in sorted(os.walk(f"{REPO}/examples/watchos-lab")):
        for f in sorted(fs): h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "watchos-lab-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64", "provenance": {"origin": "examples/watchos-lab in this repository (concatenated file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    inputs.append({"id": "open-apple-macros-server", "kind": "toolchain", "sha256": sha(a.macro_server), "produced_on": "upstream-download", "provenance": {"origin": "OpenAppleMacrosServer from the global darwin.artifactbundle (xtool open reimplementation of the SwiftUI macros, docs/research/inix-016-macros-plugins.md section 4); read only; sha256 of the file", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
    if a.rt and os.path.isdir(a.rt):
        rtl = f"{a.rt}/usr/lib/clang/21/lib/darwin/libclang_rt.watchos.a"
        inputs.append({"id": "darwin-compiler-rt-watchos", "kind": "dependency", "sha256": sha(rtl), "produced_on": "linux-x86_64", "provenance": {"origin": "libclang_rt.watchos.a built by INIX-090 (scripts/compilerrt/build_compiler_rt.sh); sha256 of the file; linked into every target in place of the INIX-028 shim, and probed with and without", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
    def tool(name, argv, path): p = subprocess.run(argv, capture_output=True, text=True, env=env); return {"name": name, "version": (p.stdout or p.stderr).splitlines()[0].strip(), "sha256": sha(path)}
    cid = lambda *p: [c["id"] for c in cmds if c["id"].startswith(p) and not c["id"].startswith(("neg", "gap", "gate-"))]
    S = lambda ok, ids, oids, why: {"status": "pass", "command_ids": ids, "output_ids": oids} if ok else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why}
    ns = lambda st, why: {"status": st, "command_ids": [], "output_ids": [], "reason": why}
    exes = [o["id"] for o in outs if not o["id"].startswith(("bundle", "ipa")) and not o["id"].endswith(".o")]; bundles = [o["id"] for o in outs if o["id"].startswith(("bundle", "ipa"))]
    links = [t for t, ok in built.items() if ok.get("app")]
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-035", "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False},
          "tools": [tool("clang", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"), tool("ld64.lld", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"), tool("swiftc", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc"), tool("python3", ["python3", "--version"], shutil.which("python3"))],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": ns("not_applicable", "the lab is new code; its API choices are checked by compiling against the 27.0 SDKs"),
                     "compile": S(allok and all(built.values()), [c["id"] for c in cmds if c["id"].endswith(("-core", "-shim", "-canary-objc", "-app-compile", "-appex-compile", "-companion-compile"))], [o["id"] for o in outs if o["id"].endswith(".o")], "at least one target failed to compile"),
                     "link": S(allok, [c["id"] for c in cmds if c["id"].endswith(("-app-link", "-appex-link", "-companion-link")) or c["id"].startswith("gate-") and c["id"].endswith("-27.0")], exes, "at least one link or Mach-O assertion failed"),
                     "resource_processing": S(allok, [c["id"] for c in cmds if c["id"].startswith("actool-")], [o["id"] for o in outs if o["id"].startswith("assets-car")], "the actool stand-in did not produce Assets.car"),
                     "packaging": S(allok, [c["id"] for c in cmds if c["id"].startswith("neg-embed")], bundles, "a bundle or IPA check failed"),
                     "signing": ns("not_run", "bundles are unsigned; HealthKit and push entitlements need signing (epic 8)"),
                     "runtime": ns("unverified", "no Apple hardware or simulator; nothing was executed"), "distribution": ns("unverified", "no archive or upload")},
          "negative_tests": neg,
          "coverage": [{"csv_id": c, "platform": "watchOS", "assertion": x, "result": "pass" if allok else "fail"} for c in ("watchkit", "digital-crown", "healthkit", "watchos-arm64_32") for x in ("compile", "link", "package")],
          "conclusion": {"result": "partial" if allok else "fail", "statement": (f"Part {a.part} only (targets {', '.join(built)}). " if a.part else "") + f"examples/watchos-lab (SwiftUI, Digital Crown, HealthKit workout, UserNotifications, WatchConnectivity, WidgetKit complication, linking ShareCore) and its iOS companion linked for {', '.join(links)} against the stable (Xcode 27.1 image) SDKs; for arm64_32, Objective-C objects link only with -fno-objc-msgsend-selector-stubs because ld64.lld cannot synthesise selector stubs for it (row INIX-140). Standalone, companion and independent-companion bundles and companion IPAs assemble and pass the INIX-022 checker; the 028 gate passes on watchOS arm64 and arm64_32. Each watch app carries an Assets.car with the single-size app icon and four complication families (circular, modular, utilitarian, graphic-circular) written by the INIX-078 actool stand-in through the INIX-141 writer, and the checker verifies the icon and complication names against it. Not shown: execution, signing, loading of the car by CoreUI, Xcode-built reference bundles (row INIX-123), WidgetKit timeline behaviour."}}
    json.dump(ev, open(a.out, "w"), indent=1, ensure_ascii=False); open(a.out, "a").write("\n")
    try:  # the CI pod has no jsonschema (as scripts/tvos/run.py)
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
    except ImportError: print("jsonschema not installed; evidence not validated")


if __name__ == "__main__":
    main()
