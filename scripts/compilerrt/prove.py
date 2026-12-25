#!/usr/bin/env python3 -I
"""INIX-090: prove the Darwin compiler-rt and Swift back-deployment libraries link, and record the failures without them.

  prove.py --data DATA --work WORK --repo REPO --out docs/research/evidence/inix-090-evidence.json --schema schemas/evidence-v1.schema.json [--build]
  prove.py --self-test

WORK holds src/ (pinned checkouts), install/ (the built libraries) and prove/ (this run). --build first runs build_compiler_rt.sh and
build_swift_compat.py. Every cell links twice: against a resource directory with the libraries (make_compat_sdk.py overlay) and against
the plain Linux Swift 6.4.1 one, which must fail with the error INIX-011 recorded. Nothing is executed on Apple hardware.
"""
import argparse, concurrent.futures as cf, hashlib, json, os, platform, re, shutil, subprocess, sys, threading, time
HERE = os.path.dirname(os.path.abspath(__file__)); VER = "27.0"
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
SDKN = {"ios": ("iPhoneOS", "iPhoneSimulator"), "macos": ("MacOSX", None), "tvos": ("AppleTVOS", "AppleTVSimulator"), "watchos": ("WatchOS", "WatchSimulator"), "xros": ("XROS", "XRSimulator")}
RTNAME = {("ios", False): "ios", ("ios", True): "iossim", ("macos", False): "osx", ("tvos", False): "tvos", ("tvos", True): "tvossim", ("watchos", False): "watchos", ("watchos", True): "watchossim", ("xros", False): "xros", ("xros", True): "xrossim"}  # compiler-rt platform suffix
PLATDIR = {("ios", False): "iphoneos", ("ios", True): "iphonesimulator", ("macos", False): "macosx", ("tvos", False): "appletvos", ("watchos", False): "watchos"}
# id, os, arch, deployment target, simulator
AVAIL = [("ios15-sim", "ios", "arm64", "15.0", True), ("ios15-dev", "ios", "arm64", "15.0", False), ("macos12-arm64", "macos", "arm64", "12.0", False)]   # 10.INIX-940: no x86_64 macOS cell
BACK = [("ios15-sim", "ios", "arm64", "15.0", True), ("ios15-dev", "ios", "arm64", "15.0", False), ("ios13-dev", "ios", "arm64", "13.0", False), ("ios12.2-dev", "ios", "arm64", "12.2", False),
        ("macos11-arm64", "macos", "arm64", "11.0", False), ("tvos13-dev", "tvos", "arm64", "13.0", False), ("watchos7-arm64_32", "watchos", "arm64_32", "7.0", False)]
NOCONC = {"ios12.2-dev"}  # Swift 5.0 runtimes: no concurrency, so the fixture without actors
SAN = [("ios15-sim", "ios", "arm64", "15.0", True), ("ios15-dev", "ios", "arm64", "15.0", False), ("macos12-arm64", "macos", "arm64", "12.0", False)]
# INIX-116 cell set (--set 116): the tvOS and watchOS cells that INIX-090 could not build. watchOS arm64 is clamped to 26.0 by the compiler (INIX-035).
AVAIL116 = [("tvos15-dev", "tvos", "arm64", "15.0", False), ("tvos15-sim", "tvos", "arm64", "15.0", True), ("watchos7-arm64_32", "watchos", "arm64_32", "7.0", False),
            ("watchos26-arm64", "watchos", "arm64", "26.0", False), ("watchos10-sim", "watchos", "arm64", "10.0", True)]
SAN413 = [("xros1-dev", "xros", "arm64", "1.0", False), ("xros1-sim", "xros", "arm64", "1.0", True), ("xros26-sim", "xros", "arm64", "26.0", True)]
BACK116 = [("tvos13-dev", "tvos", "arm64", "13.0", False), ("watchos7-arm64_32", "watchos", "arm64_32", "7.0", False)]
SAN116 = [("tvos15-dev", "tvos", "arm64", "15.0", False), ("tvos15-sim", "tvos", "arm64", "15.0", True), ("watchos26-arm64", "watchos", "arm64", "26.0", False), ("watchos10-sim", "watchos", "arm64", "10.0", True)]


def triple(os_, arch, dep, sim):
    return f"{arch}-apple-{os_}{dep}" + ("-simulator" if sim else "")


def swift_clone_argv(pins, work):
    # build_swift_compat.py expects WORK/src/swift at SWIFT_COMMIT; shallow clone of the pinned tag (same pins.env as llvm-project).
    return ["git", "clone", "-q", "--depth", "1", "--branch", pins["SWIFT_TAG"], "https://github.com/swiftlang/swift", f"{work}/src/swift"]


def self_test():
    argv = swift_clone_argv({"SWIFT_TAG": "swift-6.4.1-RELEASE"}, "/w")
    assert argv[-1] == "/w/src/swift" and "--depth" in argv and argv[argv.index("--branch") + 1] == "swift-6.4.1-RELEASE" and argv[argv.index("--depth") + 1] == "1"
    assert triple("ios", "arm64", "15.0", True) == "arm64-apple-ios15.0-simulator" and triple("macos", "arm64", "12.0", False) == "arm64-apple-macos12.0"
    print("self-test ok")


def main():
    ap = argparse.ArgumentParser()
    for n in ("data", "work", "repo", "out"): ap.add_argument("--" + n)
    ap.add_argument("--schema"); ap.add_argument("--bundle", default=os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle")); ap.add_argument("--build", action="store_true"); ap.add_argument("--jobs", type=int, default=6); ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--set", choices=("090", "116", "152", "413"), default="090"); a = ap.parse_args()
    INV = "INIX-" + a.set; A, B, S_ = (AVAIL116, BACK116, SAN116) if a.set == "116" else ([], [], []) if a.set == "152" else ([], [], SAN413) if a.set == "413" else (AVAIL, BACK, SAN)
    if a.self_test: return self_test()
    D, REPO, WORK = a.data, os.path.abspath(a.repo), os.path.abspath(a.work); W = f"{WORK}/prove"; INST = f"{WORK}/install"
    DL = f"{D}/downloads"; SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    sys.path.insert(0, f"{REPO}/scripts/lib"); import downloads; downloads.ensure(DL, ["swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr", "swift-6.4.1/usr/lib/x86_64-linux-gnu", "llvm-23.1.3/LLVM-23.1.3-Linux-X64", "xcode-27-cirrus/sdks"])  # 10.INIX-946: fetch any missing entry from INIX_DOWNLOADS_HOST
    import lld_path; ld64 = lambda arch: lld_path.ld64_lld(LLVM, arch)  # INIX-464: arm64_32 links use the patched ld64.lld (INIX_LLD_ARM64E)
    sdkp = lambda n: f"{DL}/xcode-27-cirrus/sdks/{n}.platform/Developer/SDKs/{n}{VER}.sdk"
    pins = dict(l.strip().split("=", 1) for l in open(f"{HERE}/pins.env") if "=" in l and not l.startswith("#"))
    env = dict(os.environ, LD_LIBRARY_PATH=f"{DL}/swift-6.4.1/usr/lib/x86_64-linux-gnu", TMPDIR=f"{W}/tmp")
    shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs"); os.makedirs(f"{W}/tmp")
    scrub = lambda s: s.replace(D, "$DATA").replace(W, "$PROVE").replace(WORK, "$WORK").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    cmds, outs, neg, cells = [], [], [], {}
    lock = threading.Lock()

    def run(cid, argv, timeout=1800, cwd=None):
        t = now(); t0 = time.time()
        try: p = subprocess.run(argv, capture_output=True, text=True, errors="replace", env=env, timeout=timeout, cwd=cwd)
        except subprocess.TimeoutExpired: p = subprocess.CompletedProcess(argv, 124, "", "timeout")
        log = scrub(p.stdout + p.stderr); open(f"{W}/logs/{cid}.log", "w").write(log)
        with lock:
            cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": hashlib.sha256(log.encode()).hexdigest(), "log_sanitised": True})
            print(f"{cid}: exit {p.returncode} ({time.time() - t0:.0f}s)", flush=True)
        return p, log

    if a.build:
        if not os.path.isdir(f"{WORK}/src/swift/.git"): os.makedirs(f"{WORK}/src", exist_ok=True); run("fetch-swift-src", swift_clone_argv(pins, WORK))
        run("build-compiler-rt", ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryHigh=8G", "-p", "MemoryMax=12G", "-p", "MemorySwapMax=512M", "nice", "-n19", f"{HERE}/build_compiler_rt.sh", D, WORK])
        run("build-swift-compat", ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryHigh=8G", "-p", "MemoryMax=12G", "-p", "MemorySwapMax=512M", "nice", "-n19", "python3", "-I", f"{HERE}/build_swift_compat.py", "--data", D, "--work", WORK])
    RT = f"{INST}/usr/lib/clang/{pins['CLANG_MAJOR']}/lib/darwin"
    assert os.path.isdir(RT) and os.path.isdir(f"{INST}/usr/lib/swift"), "run with --build first"

    # Two resource directories: RES with the built libraries overlaid, RES0 the plain Linux Swift 6.4.1 one (INIX-011 minimal layout).
    def mkres(name, overlay):
        R = f"{W}/{name}"; os.makedirs(R)
        for e in os.listdir(f"{SW}/lib/swift"):
            if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"): os.symlink(f"{SW}/lib/swift/{e}", f"{R}/{e}")
        open(f"{R}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
        if overlay: run(f"overlay-{name}", ["python3", "-I", f"{REPO}/scripts/swiftbuild/make_compat_sdk.py", "--compat-root", INST, "--overlay-resource-dir", R, "--clang-version", pins["CLANG_MAJOR"]])
        return R
    RES, RES0 = mkres("res", True), mkres("res0", False)

    def swiftc(res, os_, arch, dep, sim, extra, srcs, out, link=True, none=False):
        sdk = sdkp(SDKN[os_][1] if sim else SDKN[os_][0])
        base = [f"{SW}/bin/swiftc", "-target", triple(os_, arch, dep, sim), "-sdk", sdk, "-resource-dir", res, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include", "-module-cache-path", f"{W}/mc", "-language-mode", "6"]
        if link: base += ["-use-ld=" + f"{ld64(arch)}", "-Xclang-linker", "-mlinker-version=1000", "-Xclang-linker", "-isysroot", "-Xclang-linker", sdk, "-Xclang-linker", "-resource-dir", "-Xclang-linker", f"{res}/clang"]
        else: base += ["-c"]
        return [*base, *(["-runtime-compatibility-version", "none"] if none else []), *extra, *srcs, "-o", out]
    nm = lambda args, f: subprocess.run([f"{LLVM}/llvm-nm", *args, f], capture_output=True, text=True, env=env).stdout
    objd = lambda args, f: subprocess.run([f"{LLVM}/llvm-objdump", *args, f], capture_output=True, text=True, env=env).stdout

    def record(group, cid, checks, ok_extra=None):
        with lock: cells[cid] = {"group": group, "checks": checks, "ok": bool(checks) and all(checks.values())}

    def negative(nid, stage, desc, cid, text, argv):
        p, log = run(cid, argv)
        with lock: neg.append((nid, stage, desc, cid, text, p.returncode != 0 and text in log))

    src = lambda n: f"{HERE}/src/{n}"
    def cell_avail(c, lang):
        cid, os_, arch, dep, sim = c; K = f"{cid}-{lang}"; C = f"{W}/avail-{K}"; os.makedirs(C); chk = {}; sdk = sdkp(SDKN[os_][1] if sim else SDKN[os_][0])
        # Swift emits the runtime availability call only on iOS here (INIX-011, INIX-116); on macOS, tvOS and watchOS the Swift runtime answers #available itself, so those are proven with C.
        expect = lang == "c" or os_ == "ios"; obj, exe, nort = f"{C}/avail.o", f"{C}/avail", f"{C}/avail-nort"
        cc = lambda res, extra, out: [f"{SW}/bin/clang", f"--target={triple(os_, arch, dep, sim)}", "-isysroot", sdk, "-mlinker-version=1000", f"--ld-path={ld64(arch)}", "-resource-dir", f"{res}/clang", *extra, src("avail.c"), "-o", out]
        if lang == "swift":
            p, _ = run(f"avail-{K}-compile", swiftc(RES, os_, arch, dep, sim, [], [src("avail.swift")], obj, link=False)); link, linknort = swiftc(RES, os_, arch, dep, sim, [], [src("avail.swift")], exe), swiftc(RES0, os_, arch, dep, sim, [], [src("avail.swift")], nort)
        else:
            p, _ = run(f"avail-{K}-compile", cc(RES, ["-c"], obj)); link, linknort = cc(RES, [], exe), cc(RES0, [], nort)
        chk[f"{lang} #available code compiles"] = p.returncode == 0
        if expect: chk["object has an undefined reference to ___isPlatformVersionAtLeast"] = "__isPlatformVersionAtLeast" in nm(["-u"], obj)
        else: chk["object has no reference to __isPlatformVersionAtLeast (macOS, tvOS and watchOS Swift: the Swift runtime answers; INIX-011, INIX-116)"] = "__isPlatformVersionAtLeast" not in nm(["-u"], obj)
        p, _ = run(f"avail-{K}-link", link); chk["links against the built compiler-rt"] = p.returncode == 0 and os.path.exists(exe)
        if chk["links against the built compiler-rt"]:
            if expect:
                d = objd(["-d", "--no-show-raw-insn"], exe); chk["linked code calls __isPlatformVersionAtLeast (bl / call to the compiler-rt body)"] = re.search(r"(bl|call|callq)\s+\S+\s+<_+isPlatformVersionAtLeast>", d) is not None
                chk["compiler-rt body defined; it forwards to libSystem _availability_version_check"] = bool(re.search(r" [Tt] _+isPlatformVersionAtLeast", nm([], exe))) and "__availability_version_check" in nm(["-u"], exe)
            hdr = objd(["--macho", "--all-headers"], exe); chk[f"LC_BUILD_VERSION minos {dep}"] = re.search(rf"minos {re.escape(dep)}\b", hdr) is not None
            with lock: outs.append({"id": f"avail-{K}-exe", "path": os.path.relpath(exe, W), "sha256": sha(exe)})
        if expect: negative(f"neg-avail-{K}", "link", f"{K}: the same #available code linked without Darwin compiler-rt must fail", f"avail-{K}-link-nort", "undefined symbol: __isPlatformVersionAtLeast", linknort)
        record("availability", f"avail-{K}", chk)

    def cell_back(c):
        cid, os_, arch, dep, sim = c; C = f"{W}/back-{cid}"; os.makedirs(C); chk = {}; bsrc = "backdeploy50.swift" if cid in NOCONC else "backdeploy.swift"
        p, log = run(f"back-{cid}-link", swiftc(RES, os_, arch, dep, sim, [], [src(bsrc)], f"{C}/app"), cwd=C)
        chk["links without -runtime-compatibility-version none"] = p.returncode == 0 and os.path.exists(f"{C}/app")
        want = subprocess.run([f"{SW}/bin/swiftc", "-target", triple(os_, arch, dep, sim), "-print-target-info"], capture_output=True, text=True, env=env).stdout
        libs = [l["libraryName"] for l in json.loads(want)["target"]["compatibilityLibraries"]]
        if chk["links without -runtime-compatibility-version none"]:
            syms = nm(["-a"], f"{C}/app")
            for l in libs:
                if l == "swiftCompatibilityPacks": continue  # forceLoad false, no FORCE_LOAD symbol
                chk[f"{l} linked in (FORCE_LOAD symbol defined)"] = f"_swift_FORCE_LOAD_$_{l}" in syms and re.search(rf"[Dd] __swift_FORCE_LOAD_\$_{l}$", syms, re.M) is not None
            with lock: outs.append({"id": f"back-{cid}-exe", "path": os.path.relpath(f"{C}/app", W), "sha256": sha(f"{C}/app")})
        negative(f"neg-back-{cid}", "link", f"{cid}: default runtime compatibility without the libswiftCompatibility libraries must fail", f"back-{cid}-link-nolibs", "undefined symbol: _swift_FORCE_LOAD_$_swiftCompatibility", swiftc(RES0, os_, arch, dep, sim, [], [src(bsrc)], f"{C}/app-nolibs")) if libs else None
        if libs:
            if cid in NOCONC:  # dynamic replacement needs the DynamicReplacements library even with the INIX-011 opt-out
                negative(f"neg-back-none-{cid}", "link", f"{cid}: -runtime-compatibility-version none does not help code that uses @_dynamicReplacement", f"back-{cid}-link-none", "undefined symbol: swift_getFunctionReplacement50", swiftc(RES0, os_, arch, dep, sim, [], [src(bsrc)], f"{C}/app-none", none=True))
            else:
                p, _ = run(f"back-{cid}-link-none", swiftc(RES0, os_, arch, dep, sim, [], [src(bsrc)], f"{C}/app-none", none=True)); chk["INIX-011 workaround (-runtime-compatibility-version none, no libs) still links"] = p.returncode == 0
        record("back-deployment", f"back-{cid}", chk); cells[f"back-{cid}"]["libs"] = libs

    def cell_san(c):
        cid, os_, arch, dep, sim = c; C = f"{W}/san-{cid}"; os.makedirs(C); chk = {}; rt = RTNAME[(os_, sim)]; sdk = sdkp(SDKN[os_][1] if sim else SDKN[os_][0])
        for tag, flags in (("asan", ["-sanitize=address"]), ("ubsan", ["-sanitize=undefined"])):
            dy = f"libclang_rt.{'asan' if tag == 'asan' else 'ubsan'}_{rt}_dynamic.dylib"
            p, _ = run(f"san-{cid}-swift-{tag}", swiftc(RES, os_, arch, dep, sim, flags, [src("avail.swift")], f"{C}/swift-{tag}")); ok = p.returncode == 0 and os.path.exists(f"{C}/swift-{tag}")
            chk[f"swiftc {flags[0]} links"] = ok
            if ok:
                hdr = objd(["--macho", "--dylibs-used"], f"{C}/swift-{tag}"); chk[f"swiftc {flags[0]} binary loads @rpath/{dy}"] = f"@rpath/{dy}" in hdr
                with lock: outs.append({"id": f"san-{cid}-swift-{tag}", "path": os.path.relpath(f"{C}/swift-{tag}", W), "sha256": sha(f"{C}/swift-{tag}")})
            negative(f"neg-san-{cid}-swift-{tag}", "link", f"{cid}: swiftc {flags[0]} without the sanitizer runtime must be refused", f"san-{cid}-swift-{tag}-nort", f"unsupported option '{flags[0]}' for target", swiftc(RES0, os_, arch, dep, sim, flags, [src("avail.swift")], f"{C}/swift-{tag}-nort"))
        cc = lambda res, extra, out: [f"{SW}/bin/clang", f"--target={triple(os_, arch, dep, sim)}", "-isysroot", sdk, "-mlinker-version=1000", f"--ld-path={ld64(arch)}", "-resource-dir", f"{res}/clang", *extra, src("main.c"), "-o", out]
        p, _ = run(f"san-{cid}-c-asan", cc(RES, ["-fsanitize=address", "-g"], f"{C}/c-asan")); chk["clang -fsanitize=address links"] = p.returncode == 0 and os.path.exists(f"{C}/c-asan")
        if chk["clang -fsanitize=address links"]:
            chk["C binary references ___asan_init from the dylib"] = "___asan_init" in nm(["-u"], f"{C}/c-asan") or f"@rpath/libclang_rt.asan_{rt}_dynamic.dylib" in objd(["--macho", "--dylibs-used"], f"{C}/c-asan")
        negative(f"neg-san-{cid}-c-asan", "link", f"{cid}: clang -fsanitize=address without the runtime must fail", f"san-{cid}-c-asan-nort", f"libclang_rt.asan_{rt}_dynamic.dylib", cc(RES0, ["-fsanitize=address"], f"{C}/c-asan-nort"))
        p, _ = run(f"san-{cid}-c-ubsan", cc(RES, ["-fsanitize=undefined"], f"{C}/c-ubsan")); chk["clang -fsanitize=undefined links"] = p.returncode == 0
        # profiling and coverage
        p, _ = run(f"san-{cid}-swift-profile", swiftc(RES, os_, arch, dep, sim, ["-profile-generate", "-profile-coverage-mapping"], [src("avail.swift")], f"{C}/swift-prof")); ok = p.returncode == 0 and os.path.exists(f"{C}/swift-prof")
        chk["swiftc -profile-generate -profile-coverage-mapping links"] = ok
        if ok:
            chk["binary defines llvm_profile symbols and a __llvm_covmap section"] = "llvm_profile" in nm([], f"{C}/swift-prof") and "__llvm_covmap" in objd(["--macho", "--section-headers"], f"{C}/swift-prof")
            with lock: outs.append({"id": f"san-{cid}-swift-profile", "path": os.path.relpath(f"{C}/swift-prof", W), "sha256": sha(f"{C}/swift-prof")})
        negative(f"neg-san-{cid}-swift-profile", "link", f"{cid}: swiftc -profile-generate without libclang_rt.profile must fail", f"san-{cid}-swift-profile-nort", f"libclang_rt.profile_{rt}.a", swiftc(RES0, os_, arch, dep, sim, ["-profile-generate", "-profile-coverage-mapping"], [src("avail.swift")], f"{C}/swift-prof-nort"))
        p, _ = run(f"san-{cid}-c-profile", cc(RES, ["-fprofile-instr-generate", "-fcoverage-mapping"], f"{C}/c-prof")); chk["clang -fprofile-instr-generate -fcoverage-mapping links"] = p.returncode == 0
        record("sanitizers-profile", f"san-{cid}", chk)

    def cell_bundle():
        # make_compat_sdk.py on a COPY of the Darwin Swift SDK bundle (INIX-077 generator + overlay); the original is only read. SwiftPM-style use: swiftc -resource-dir <copy>/resources/swift.
        chk = {}; C = f"{W}/bundle"; os.makedirs(C); orig = f"{a.bundle}/swift-sdk.json"; before = sha(orig)
        p, _ = run("bundle-copy", ["python3", "-I", f"{REPO}/scripts/swiftbuild/make_compat_sdk.py", "--compat-root", INST, "--bundle", a.bundle, "--host-clang-resource-dir", f"{SW}/lib/clang/21", "--out", f"{C}/darwin.artifactbundle"])
        R = f"{C}/darwin.artifactbundle/resources/swift"; chk["bundle copy generated"] = p.returncode == 0
        chk["original bundle unchanged (swift-sdk.json hash)"] = sha(orig) == before
        chk["copy's libswiftCompatibility56.a and libclang_rt.ios.a are the built ones"] = p.returncode == 0 and os.path.realpath(f"{R}/iphoneos/libswiftCompatibility56.a") == os.path.realpath(f"{INST}/usr/lib/swift/iphoneos/libswiftCompatibility56.a") and os.path.realpath(f"{R}/clang/lib/darwin/libclang_rt.ios.a") == os.path.realpath(f"{RT}/libclang_rt.ios.a")
        if p.returncode == 0:
            for K, os_, arch, dep, sim in (("ios15-sim", "ios", "arm64", "15.0", True), ("macos12-arm64", "macos", "arm64", "12.0", False)):
                sdk = sdkp(SDKN[os_][1] if sim else SDKN[os_][0]); out = f"{C}/{K}"
                argv = [f"{SW}/bin/swiftc", "-target", triple(os_, arch, dep, sim), "-sdk", sdk, "-resource-dir", R, "-module-cache-path", f"{C}/mc", "-language-mode", "6", "-use-ld=" + f"{ld64(arch)}", "-Xclang-linker", "-mlinker-version=1000",
                        "-Xclang-linker", "-resource-dir", "-Xclang-linker", f"{R}/clang", src("backdeploy.swift"), "-o", out]
                q, _ = run(f"bundle-{K}-link", argv); chk[f"{K}: swiftc against the copy's resources/swift links a concurrency app without -runtime-compatibility-version none"] = q.returncode == 0 and os.path.exists(out)
                if os.path.exists(out):
                    with lock: outs.append({"id": f"bundle-{K}-exe", "path": os.path.relpath(out, W), "sha256": sha(out)})
        record("sdk-bundle-copy", "bundle", chk)

    def cell_152():
        # INIX-152: the watchOS arm64_32 profile runtime, and the Apple-only symbols (___chkstk_darwin, ___llvm_orderfile_*) that no fixture needs.
        os_, dep = "watchos", "7.0"; sdk = sdkp("WatchOS"); rtlib = "libclang_rt.profile_watchos.a"; C = f"{W}/p152"; os.makedirs(C)
        cc = lambda res, arch, extra, s_, out: [f"{SW}/bin/clang", f"--target={triple(os_, arch, dep, False)}", "-isysroot", sdk, "-mlinker-version=1000", f"--ld-path={ld64(arch)}", "-resource-dir", f"{res}/clang", *extra, src(s_), "-o", out]
        thin = mkres("res-arm64-only", True); tl = f"{thin}/clang/lib/darwin/{rtlib}"; os.unlink(tl)  # the INIX-116 library: arm64 slice only
        run("p152-thin", [f"{LLVM}/llvm-lipo", f"{RT}/{rtlib}", "-thin", "arm64", "-output", tl])
        chk = {"libclang_rt.profile_watchos.a has the arm64_32 and arm64 slices": sorted(subprocess.run([f"{LLVM}/llvm-lipo", "-archs", f"{RT}/{rtlib}"], capture_output=True, text=True).stdout.split()) == ["arm64", "arm64_32"]}
        p, _ = run("p152-swift-profile", swiftc(RES, os_, "arm64_32", dep, False, ["-profile-generate", "-profile-coverage-mapping"], [src("avail.swift")], f"{C}/swift-prof")); ok = p.returncode == 0 and os.path.exists(f"{C}/swift-prof")
        chk["swiftc -profile-generate -profile-coverage-mapping links for arm64_32-apple-watchos7.0"] = ok
        if ok:
            chk["binary is an arm64_32 Mach-O"] = "ARM64_32" in objd(["--macho", "--private-headers"], f"{C}/swift-prof").upper()
            chk["binary defines llvm_profile symbols and a __llvm_covmap section"] = "llvm_profile" in nm([], f"{C}/swift-prof") and "__llvm_covmap" in objd(["--macho", "--section-headers"], f"{C}/swift-prof")
            with lock: outs.append({"id": "p152-swift-profile", "path": os.path.relpath(f"{C}/swift-prof", W), "sha256": sha(f"{C}/swift-prof")})
        p, _ = run("p152-c-profile", cc(RES, "arm64_32", ["-fprofile-instr-generate", "-fcoverage-mapping"], "main.c", f"{C}/c-prof")); ok = p.returncode == 0 and os.path.exists(f"{C}/c-prof")
        chk["clang -fprofile-instr-generate -fcoverage-mapping links for arm64_32"] = ok
        if ok:
            chk["C binary defines llvm_profile symbols"] = "llvm_profile" in nm([], f"{C}/c-prof")
            with lock: outs.append({"id": "p152-c-profile", "path": os.path.relpath(f"{C}/c-prof", W), "sha256": sha(f"{C}/c-prof")})
        p, _ = run("p152-arm64-profile", swiftc(RES, os_, "arm64", "26.0", False, ["-profile-generate"], [src("avail.swift")], f"{C}/arm64-prof")); chk["control: the arm64 slice still links"] = p.returncode == 0
        negative("neg-p152-arm64-only-swift", "link", "arm64_32: swiftc -profile-generate against the INIX-116 library (arm64 slice only) must fail as recorded", "p152-swift-profile-arm64-only", "undefined symbol: __llvm_profile_runtime",
                 swiftc(thin, os_, "arm64_32", dep, False, ["-profile-generate"], [src("avail.swift")], f"{C}/swift-prof-thin"))
        negative("neg-p152-nort-swift", "link", "arm64_32: swiftc -profile-generate without libclang_rt.profile must fail", "p152-swift-profile-nort", rtlib, swiftc(RES0, os_, "arm64_32", dep, False, ["-profile-generate"], [src("avail.swift")], f"{C}/swift-prof-nort"))
        # ___chkstk_darwin: libSystem (libcompiler_rt.dylib) exports it for arm64_32; the static libraries need not define it.
        tbd = open(f"{sdk}/usr/lib/libSystem.B.tbd").read()
        doc = next(d for d in tbd.split("\n--- ") if "install-name:    '/usr/lib/system/libcompiler_rt.dylib'" in d)
        ent = [m for m in re.finditer(r"- targets:\s*\[([^\]]*)\][^-]*?symbols:\s*\[([^\]]*)\]", doc, re.S) if re.search(r"[ ,\[]___chkstk_darwin[ ,\]]", m.group(2))]
        chk["WatchOS 27.0 SDK libSystem.B.tbd: libcompiler_rt.dylib exports ___chkstk_darwin for arm64_32-watchos"] = any("arm64_32-watchos" in m.group(1) for m in ent)
        chk["no libclang_rt.*watchos*.a defines ___chkstk_darwin (consistent with the above)"] = not any("___chkstk_darwin" in nm(["--defined-only"], f"{RT}/{f}") for f in os.listdir(RT) if "watchos" in f and f.endswith(".a"))
        for arch in ("arm64_32", "arm64"):
            q, _ = run(f"p152-chkstk-{arch}-asm", cc(RES, arch, ["-S"], "chkstk.c", f"{C}/chkstk-{arch}.s")); q2, _ = run(f"p152-chkstk-{arch}", cc(RES, arch, [], "chkstk.c", f"{C}/chkstk-{arch}"))
            chk[f"{arch}: a 200 kB frame compiles and links; clang emits no ___chkstk_darwin call (nothing for the library to supply)"] = q.returncode == 0 and q2.returncode == 0 and "chkstk" not in open(f"{C}/chkstk-{arch}.s").read()
        # ___llvm_orderfile_*: Apple's additions to the profile runtime; only direct callers or Apple's -forder-file-instrumentation reach them.
        q = subprocess.run([f"{SW}/bin/clang", "-###", "--target=arm64_32-apple-watchos7.0", "-forder-file-instrumentation", "-c", src("main.c")], capture_output=True, text=True, env=env)
        chk["Swift 6.4.1 clang does not know -forder-file-instrumentation (nothing in this toolchain emits order-file calls)"] = q.returncode != 0 and "unknown argument" in q.stderr
        chk["no WatchOS 27.0 SDK .tbd exports an ___llvm_orderfile_* symbol"] = subprocess.run(["grep", "-rlq", "llvm_orderfile", sdk, "--include=*.tbd"], capture_output=True).returncode == 1
        chk["the built profile runtime defines no ___llvm_orderfile_* symbol (recorded gap)"] = "orderfile" not in nm(["--defined-only"], f"{RT}/{rtlib}")
        negative("neg-p152-orderfile", "link", "arm64_32: direct use of __llvm_orderfile_dump fails to link (the Apple-only function is absent; the decision is to leave it out)", "p152-orderfile", "undefined symbol: __llvm_orderfile_dump", cc(RES, "arm64_32", [], "orderfile.c", f"{C}/orderfile"))
        record("watchos-arm64_32-profile", "p152", chk)

    with cf.ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(lambda f: f(), [lambda c=c, l=l: cell_avail(c, l) for c in A for l in ("swift", "c")] + [lambda c=c: cell_back(c) for c in B] + [lambda c=c: cell_san(c) for c in S_] + ([cell_152] if a.set == "152" else []) + ([cell_bundle] if os.path.isfile(f"{a.bundle}/swift-sdk.json") and a.set == "090" else [])))

    # The built libraries themselves: architectures and install names.
    libs_out = []
    for r, _, fs in os.walk(INST):
        for f in sorted(fs):
            p = os.path.join(r, f); rel = os.path.relpath(p, WORK); outs.append({"id": "lib-" + rel.replace("/", "-"), "path": rel, "sha256": sha(p)}); libs_out.append(rel)
    ok_cells = [k for k, c in cells.items() if c["ok"]]; bad = {k: [x for x, v in c["checks"].items() if not v] for k, c in cells.items() if not c["ok"]}
    for k, c in sorted(cells.items()): print(k, "OK" if c["ok"] else f"FAIL {bad[k]}")
    print("negatives:", [(n[0], n[5]) for n in neg if not n[5]] or "all as expected")
    json.dump({"cells": cells, "bad": bad}, open(f"{W}/cells.json", "w"), indent=1)

    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    inspect_json = json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))
    inputs = [{"id": f"{n.lower()}-sdk-{VER}", "kind": "sdk", "sha256": next(e["tree_sha256"] for e in inspect_json if e["sdk"].startswith(n + ".platform")), "produced_on": "linux-x86_64",
               "provenance": {"origin": f"Xcode 27.1 (27A9275) {n}.sdk from the third-party Cirrus Labs tart image (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json; no Apple signature checked", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}}
              for n in sorted({x for v in SDKN.values() for x in v if x})]
    for n, c in (("swiftlang-llvm-project-6.4.1", pins["LLVM_COMMIT"]), ("swiftlang-swift-6.4.1", pins["SWIFT_COMMIT"])):
        inputs.append({"id": n, "kind": "source", "sha256": hashlib.sha256(c.encode()).hexdigest(), "produced_on": "upstream-download",
                       "provenance": {"origin": f"github.com/swiftlang tag {pins['LLVM_TAG']} commit {c} (sha256 is of the commit id; shallow clone, commit verified by the build scripts)", "retrieved_utc": now(), "authenticated": False}})
    inputs.append({"id": "inix-090-fixtures", "kind": "fixture", "sha256": hashlib.sha256("".join(sha(f"{HERE}/src/{x}") for x in sorted(os.listdir(f"{HERE}/src"))).encode()).hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "scripts/compilerrt/src in this repository", "retrieved_utc": now(), "authenticated": False}})
    def tool(name, argv, path):
        q = subprocess.run(argv, capture_output=True, text=True, env=env); return {"name": name, "version": ((q.stdout or q.stderr).strip().splitlines() or ["?"])[0].strip(), "sha256": sha(os.path.realpath(path))}
    tools = [tool("clang-21-swift-6.4.1", [f"{SW}/bin/clang", "--version"], f"{SW}/bin/clang"), tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc"),
             tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld"), *([tool("ld64.lld-arm64_32-patched", [ld64("arm64_32"), "--version"], ld64("arm64_32"))] if os.environ.get("INIX_LLD_ARM64E") else []), tool("llvm-nm-23.1.3", [f"{LLVM}/llvm-nm", "--version"], f"{LLVM}/llvm-nm"),
             tool("llvm-objdump-23.1.3", [f"{LLVM}/llvm-objdump", "--version"], f"{LLVM}/llvm-objdump"), tool("llvm-lipo-23.1.3", [f"{LLVM}/llvm-lipo", "--version"], f"{LLVM}/llvm-lipo"),
             tool("cmake", ["cmake", "--version"], shutil.which("cmake")), tool("ninja", ["ninja", "--version"], shutil.which("ninja"))]
    allok = bool(cells) and not bad; ids = lambda pre: [c["id"] for c in cmds if c["id"].startswith(pre) and c["exit_code"] == 0 and "-nort" not in c["id"] and "-nolibs" not in c["id"]]
    S = lambda ok, c, o, why: {"status": "pass", "command_ids": c, "output_ids": o} if ok else {"status": "fail", "command_ids": [], "output_ids": [], "reason": why}
    nr = lambda why, s="not_run": {"status": s, "command_ids": [], "output_ids": [], "reason": why}
    exe_ids = [o["id"] for o in outs if o["id"].endswith(("-exe",)) or "-swift-" in o["id"]]
    ev = {"schema_version": "evidence-v1", "investigation_id": INV, "created_utc": now(), "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outs,
          "stages": {"source_inspection": nr("this investigation builds; no source-only claim is made"),
                     "compile": S(allok, ids("avail-") + ids("back-") + ids("build-") + ids("p152-") + (ids("san-") if a.set == "413" else []), exe_ids, "a cell failed: " + ", ".join(bad)),
                     "link": S(allok, ids("avail-") + ids("back-") + ids("san-") + ids("p152-"), exe_ids, "a cell failed: " + ", ".join(bad)),
                     "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no resources; command-line fixtures"},
                     "packaging": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "bare executables"},
                     "signing": nr("only the linker's ad-hoc signature appears; nothing is signed with an identity"),
                     "runtime": nr("no Apple device, simulator or hardware host; nothing was executed, so the sanitizer, coverage and back-deployment runtimes are unverified", "unverified"),
                     "distribution": nr("not attempted", "unverified")},
          "negative_tests": [{"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e, "result": "pass" if ok else "fail"} for i, st, d, c, e, ok in sorted(neg)],
          "coverage": [], "conclusion": {"result": "pass" if allok and all(n[5] for n in neg) else "partial", "statement": ""}}
    ev["conclusion"]["statement"] = (f"{len(ok_cells)}/{len(cells)} link cells pass (availability, back-deployment, sanitizers and profiling); failing: {bad or 'none'}. Negative tests as expected: {sum(1 for n in neg if n[5])}/{len(neg)}. "
        "Built from swiftlang tag swift-6.4.1-RELEASE against the stable (Xcode 27.1 image) SDKs. Nothing was executed on Apple hardware: runtime behaviour of the sanitizers, coverage and back-deployment libraries is unverified.")
    json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
    if a.schema:
        import jsonschema; jsonschema.Draft202012Validator(json.load(open(a.schema))).validate(ev); print("schema ok")

if __name__ == "__main__": main()
