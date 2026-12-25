#!/usr/bin/env python3
"""10.INIX-781: offline self-test of scripts/tauri-apple/bin/swift, the stand-in that maps swift-rs's `swift build --sdk` to the Darwin Swift SDK.

Checks: the swift-rs form for device and simulator maps to --swift-sdk ARCH-apple-ios[-simulator] --build-system native with the target triple
kept; no --toolset is given, so SwiftPM uses the bundle's own librarian, which setup names libtool (10.INIX-798); other calls are not rewritten.
"""
import importlib.machinery, importlib.util, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def load():
    p = os.path.join(HERE, "bin", "swift")
    spec = importlib.util.spec_from_loader("inix_swift_standin", importlib.machinery.SourceFileLoader("inix_swift_standin", p))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def main():
    m = load(); fails = []
    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond: fails.append(name)
    with tempfile.TemporaryDirectory() as t:
        os.environ.pop("INIX_SWIFT_SDKS_PATH", None); os.environ.pop("INIX_XCODEPROJ_SDKS", None)
        for plat, name in (("iPhoneOS", "arm64-apple-ios"), ("iPhoneSimulator", "arm64-apple-ios-simulator")):
            bp = os.path.join(t, plat)
            tr = "arm64-apple-ios16.0" + ("-simulator" if plat == "iPhoneSimulator" else "")
            a = ["build", "--sdk", f"/X/{plat}.platform/Developer/SDKs/{plat}27.0.sdk", "-c", "release", "--triple", tr, "--build-path", bp,
                 "-Xcc", f"--target={tr}"]
            r = m.rewrite(a)
            check(f"{plat}: the swift-rs form is rewritten", r is not None)
            if r is None: continue
            argv, rbp, rname, conf = r
            check(f"{plat}: --swift-sdk {name}", argv[argv.index("--swift-sdk") + 1] == name and rname == name)
            check(f"{plat}: native build system", argv[argv.index("--build-system") + 1] == "native")
            check(f"{plat}: target triple kept", ["-Xswiftc", "-target", "-Xswiftc", tr] == argv[argv.index("-target") - 1:argv.index("-target") + 3])
            check(f"{plat}: no --toolset (the bundle's libtool librarian, 10.INIX-798)", "--toolset" not in argv)
            check(f"{plat}: no inix-toolset.json written", not os.path.exists(os.path.join(bp, "inix-toolset.json")))
            check(f"{plat}: configuration and build path kept", conf == "release" and rbp == bp and ["-c", "release"] == argv[argv.index("-c"):argv.index("-c") + 2])
        check("plain `swift build` is not rewritten", m.rewrite(["build", "-c", "release"]) is None)
        check("`swift --version` is not rewritten", m.rewrite(["--version"]) is None)
        try:   # 10.INIX-919: x86_64 macOS is refused, with the arm64 message
            m.rewrite(["build", "--sdk", "/x/MacOSX27.0.sdk", "--triple", "x86_64-apple-macosx12.0", "--build-path", t]); refused = False
        except SystemExit as e: refused = e.code == 2
        check("an x86_64 macOS triple is refused", refused)
        try:   # 10.INIX-942: the x86_64 iOS simulator triple is refused too
            m.rewrite(["build", "--sdk", "/x/iPhoneSimulator27.0.sdk", "--triple", "x86_64-apple-ios17.0-simulator", "--build-path", t]); refused = False
        except SystemExit as e: refused = e.code == 2
        check("an x86_64 iOS simulator triple is refused", refused)
        check("a non-Apple --sdk is not rewritten", m.rewrite(["build", "--sdk", "/opt/linux.sdk", "--triple", "x86_64-unknown-linux-gnu", "--build-path", t]) is None)
        # swift-rs-clang: swift-rs runs SWIFT_RS_CLANG (else /usr/bin/clang) --print-search-dirs and links from "libraries: =" + /lib/darwin
        sc = os.path.join(HERE, "bin", "swift-rs-clang")
        rt = os.path.join(t, "clang", "21", "lib", "darwin"); os.makedirs(rt); open(os.path.join(rt, "libclang_rt.ios.a"), "w").close()
        fake = os.path.join(t, "fakeclang"); open(fake, "w").write("#!/bin/sh\necho \"fake clang $*\"\n"); os.chmod(fake, 0o755)
        env = {"PATH": os.environ.get("PATH", ""), "INIX_CLANG_RT_DARWIN": rt, "INIX_CLANG": fake}
        r = subprocess.run([sc, "--print-search-dirs"], env=env, capture_output=True, text=True) if os.access(sc, os.X_OK) else None
        lib = [l.split("=", 1)[1] for l in (r.stdout.splitlines() if r else []) if "libraries: =" in l]
        check("swift-rs-clang: --print-search-dirs gives the folder over INIX_CLANG_RT_DARWIN",
              r is not None and r.returncode == 0 and lib and os.path.realpath(lib[0] + "/lib/darwin") == os.path.realpath(rt))
        r = subprocess.run([sc, "-c", "x.c"], env=env, capture_output=True, text=True) if os.access(sc, os.X_OK) else None
        check("swift-rs-clang: other calls go to INIX_CLANG", r is not None and r.stdout.strip() == "fake clang -c x.c")
        r = subprocess.run([sc, "--print-search-dirs"], env={"PATH": os.environ.get("PATH", "")}, capture_output=True, text=True) if os.access(sc, os.X_OK) else None
        check("swift-rs-clang: no INIX_CLANG_RT_DARWIN is an error", r is not None and r.returncode != 0 and "INIX_CLANG_RT_DARWIN" in r.stderr)
    print("selftest_swift: " + ("FAIL " + ", ".join(fails) if fails else "ok"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
