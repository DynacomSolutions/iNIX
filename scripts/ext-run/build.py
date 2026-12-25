#!/usr/bin/env python3
"""10.INIX-515: build, on x86-64 Linux, the probes and XCTest bundles that run the Linux-built extensions on Apple simulators and macOS.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 nice -n19 python3 -I scripts/ext-run/build.py --downloads DIR --work DIR --out examples/ext-run

Output: ext-run.tar.gz (deterministic) and manifest.json with sha256 of every member.
  tvos/TopShelfProbe        tvOS simulator executable: loads the Top Shelf provider, calls loadTopShelfContent, prints a record
  tvos/TopShelfProvider.bundle   the TopShelf extension source (examples/tvos-lab) linked as MH_BUNDLE, a fallback when the appex (MH_EXECUTE) cannot be dlopen'd
  tvos/TopShelfTests.xctest XCTest for the provider
  macos/MacProbe            macOS executable placed in MacLab.app/Contents/MacOS: XPC call, SMAppService login item, helper
  macos/MacTests.xctest     XCTest for the plug-in and the nested bundles
Run on the Mac side by scripts/ext-run/oracle.sh.
"""
import argparse, gzip, hashlib, json, os, shutil, subprocess, sys, tarfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "scripts/bundle")); sys.path.insert(0, os.path.join(REPO, "scripts/lib"))
from lld_path import ld64_lld
from assemble import assemble

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
TV, MAC = "arm64-apple-tvos17.0-simulator", "arm64-apple-macos14.0"
EX = f"{REPO}/examples/ext-run/Sources"


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "work", "out"):
        ap.add_argument("--" + n, required=True)
    a = ap.parse_args(); DL, W, OUT = (os.path.abspath(x) for x in (a.downloads, a.work, a.out))
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; X = f"{DL}/xcode-27-cirrus"
    env = {k: v for k, v in os.environ.items() if k != "LD_LIBRARY_PATH"}
    shutil.rmtree(W, ignore_errors=True); os.makedirs(W); os.makedirs(OUT, exist_ok=True)
    RES = f"{W}/swift-res/lib/swift"; os.makedirs(RES)
    for e in os.listdir(f"{SW}/lib/swift"):
        if e not in ("CoreFoundation", "Block", "dispatch", "os", "_FoundationCShims", "_foundation_unicode"):
            os.symlink(f"{SW}/lib/swift/{e}", f"{RES}/{e}")
    open(f"{RES}/module.modulemap", "w").write(open(f"{SW}/lib/swift/shims/module.modulemap").read().replace('header "', 'header "shims/'))
    sh = lambda argv: subprocess.run(argv, check=True, env=env)
    members = {}

    for key, triple, pname, akey in (("tvos", TV, "AppleTVSimulator", "appletvsimulator"), ("macos", MAC, "MacOSX", "macosx")):
        s = f"{X}/sdks/{pname}.platform/Developer/SDKs/{pname}.sdk"; d = f"{X}/platform-dev/Platforms/{pname}.platform/Developer"; o = f"{W}/{key}"; os.makedirs(o)
        shim = f"{o}/shim.o"; sh([f"{LLVM}/clang", "-target", triple, "-isysroot", s, "-c", f"{REPO}/examples/api-canaries/src/compiler_rt_shim.c", "-o", shim])
        swiftc = lambda tag, tests=False: [f"{SW}/bin/swiftc", "-target", triple, "-sdk", s, "-resource-dir", RES, "-Xcc", "-isystem", "-Xcc", f"{SW}/lib/swift/clang/include",
                                           "-module-cache-path", f"{W}/mc-{key}", "-Xcc", f"-fmodules-cache-path={W}/cmc-{key}", "-swift-version", "5",
                                           *(["-F", f"{d}/Library/Frameworks", "-I", f"{d}/usr/lib"] if tests else [])]
        link = lambda objs, fws, out, bundle=False, tests=False: [f"{LLVM}/clang", "-target", triple, "-isysroot", s, f"--ld-path={ld64_lld(LLVM, triple)}", "-mlinker-version=1000",
                                                                   *(["-bundle"] if bundle else []), *objs, f"-L{s}/usr/lib/swift", *([f"-F{d}/Library/Frameworks", f"-L{d}/usr/lib"] if tests else []),
                                                                   *[x for f in fws for x in ("-framework", f)], *(["-Wl,-rpath,@loader_path/Frameworks"] if tests else []), "-o", out]
        srcs = lambda n, extra=(): sorted([f"{EX}/{n}/{f}" for f in os.listdir(f"{EX}/{n}")]) + list(extra)

        def exe(name, fws, extra=()):
            obj = f"{o}/{name}.o"
            sh([*swiftc(key), "-module-name", name, "-wmo", "-c", *srcs(name, extra), "-o", obj]); sh(link([obj, shim], fws, f"{o}/{name}")); return f"{o}/{name}"

        def xctest(name, fws, bid):
            obj = f"{o}/{name}.o"
            sh([*swiftc(key, True), "-module-name", name, "-parse-as-library", "-wmo", "-c", *srcs(name), "-o", obj]); sh(link([obj, shim], ["Foundation", *fws], f"{o}/{name}.bin", True, True))
            spec = dict(kind="xctest", platform=akey, name=name, bundle_id=bid, min_os=triple.split("-")[2][4 if key == "tvos" else 5:].replace("-simulator", ""), sdk_settings=f"{s}/SDKSettings.json", executable=f"{o}/{name}.bin")
            return assemble(spec, f"{o}/xc")

        if key == "tvos":
            members["tvos/TopShelfProbe"] = exe("TopShelfProbe", ["Foundation", "TVServices"])
            cobj = f"{o}/provider.o"
            sh([*swiftc(key), "-module-name", "TopShelf", "-application-extension", "-parse-as-library", "-wmo", "-c", f"{REPO}/examples/tvos-lab/Sources/TopShelf/ContentProvider.swift", "-o", cobj])
            sh(link([cobj, shim], ["Foundation", "TVServices"], f"{o}/TopShelfProvider.bundle", True)); members["tvos/TopShelfProvider.bundle"] = f"{o}/TopShelfProvider.bundle"
            members["tvos/TopShelfTests.xctest"] = xctest("TopShelfTests", ["XCTest", "TVServices"], "uk.co.dynacom.inix.ext.topshelftests")
        else:
            members["macos/MacProbe"] = exe("MacProbe", ["Foundation", "ServiceManagement"], [f"{REPO}/examples/macos-lab/Shared/HelperProtocol.swift"])
            members["macos/MacTests.xctest"] = xctest("MacTests", ["XCTest"], "uk.co.dynacom.inix.ext.mactests")

    def files(m, p):
        return [(m, p)] if os.path.isfile(p) else [(f"{m}/{os.path.relpath(os.path.join(r, f), p)}", os.path.join(r, f)) for r, ds, fs in os.walk(p) for f in sorted(fs) if not ds.sort()]
    allf = sorted(x for m, p in members.items() for x in files(m, p))
    tgz = f"{OUT}/ext-run.tar.gz"
    with open(tgz, "wb") as raw, gzip.GzipFile(fileobj=raw, mtime=0, mode="wb") as gz, tarfile.open(fileobj=gz, mode="w") as t:
        for n, p in allf:
            ti = tarfile.TarInfo(n); ti.size = os.path.getsize(p); ti.mode = os.stat(p).st_mode & 0o777; ti.mtime = 1735689600
            t.addfile(ti, open(p, "rb"))
    json.dump({"tar_sha256": sha(tgz), "members": {n: sha(p) for n, p in allf}, "triples": {"tvos": TV, "macos": MAC}}, open(f"{OUT}/manifest.json", "w"), indent=1, sort_keys=True)
    print("ok", len(allf), "files", sha(tgz))


if __name__ == "__main__":
    main()
