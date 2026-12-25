#!/usr/bin/env python3 -I
"""Build the INIX-079 matrix and assert LC_BUILD_VERSION `sdk` for SwiftPM native and Swift Build (heavy; Linux only).

  sdk_floor_run.py --data DATA_DIR --scratch DIR --swift-build-bin PATH --plugin PATH [--cells NAME,..]
Pipeline: the global Darwin bundle (read-only) plus tvOS triples -> make_swift_sdk.py -> make_macro_bundle.py, once with
the INIX-079 toolsets ("fixed") and once with --no-sdk-floor ("nofix", the negative). Every cell builds
scripts/swiftbuild/sdk-floor-fixture (release) with both backends. Fixed cells must record sdk 27.0 and the declared
minos; nofix cells must record sdk == minos. Results go to SCRATCH/results.json; exit 1 on any failed assertion.
"""
import argparse, copy, hashlib, json, os, pathlib, re, shutil, subprocess, sys

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
# name, triple, platform in LC_BUILD_VERSION, minos, objdump arch, swiftbuild products dir
CELLS = [
    ("ios", "arm64-apple-ios", "ios", "17.0", "ARM64", "Release-iphoneos"),
    ("ios-sim", "arm64-apple-ios-simulator", "iossimulator", "17.0", "ARM64", "Release-iphonesimulator"),
    ("macos-arm64", "arm64-apple-macosx", "macos", "14.0", "ARM64", "Release"),
    ("tvos", "arm64-apple-tvos", "tvos", "17.0", "ARM64", "Release-appletvos"),
    ("tvos-sim", "arm64-apple-tvos-simulator", "tvossimulator", "17.0", "ARM64", "Release-appletvsimulator"),
]
TV = {"arm64-apple-tvos": ("iPhoneOS", "AppleTVOS"), "arm64-apple-tvos-simulator": ("iPhoneSimulator", "AppleTVSimulator")}


def run(argv, **kw):
    return subprocess.run(argv, text=True, capture_output=True, **kw)


def tvos_base(src, cirrus, out):
    """Symlink farm of the global bundle plus the cirrus tvOS platforms and two tvOS triples (the global bundle has none)."""
    out.mkdir(parents=True)
    for e in os.listdir(src):
        if e not in ("Developer", "swift-sdk.json"):
            os.symlink(src / e, out / e)
    (out / "Developer/Platforms").mkdir(parents=True)
    os.symlink(src / "Developer/Toolchains", out / "Developer/Toolchains")
    for p in os.listdir(src / "Developer/Platforms"):
        os.symlink(src / "Developer/Platforms" / p, out / "Developer/Platforms" / p)
    for p in ("AppleTVOS", "AppleTVSimulator"):
        pl = out / f"Developer/Platforms/{p}.platform"  # real dirs for the empty macro plugin layout the cirrus image lacks
        (pl / "Developer/usr/lib/swift/host/plugins").mkdir(parents=True); (pl / "Developer/usr/bin").mkdir()
        os.symlink(cirrus / f"{p}.platform/Info.plist", pl / "Info.plist")
        os.symlink(cirrus / f"{p}.platform/Developer/SDKs", pl / "Developer/SDKs")
    m = json.load(open(src / "swift-sdk.json"))
    for t, (old, new) in TV.items():
        base = "arm64-apple-ios" if old == "iPhoneOS" else "arm64-apple-ios-simulator"
        m["targetTriples"][t] = json.loads(json.dumps(m["targetTriples"][base]).replace(old, new))
    json.dump(m, open(out / "swift-sdk.json", "w"))


def build_bundle(base, plugin, root, floor):
    a, b = root / "A", root / "darwin.artifactbundle"
    flag = [] if floor else ["--no-sdk-floor"]
    clang = next((pathlib.Path(os.environ["SWIFT_BIN"]).parent.parent / "lib/clang").iterdir())
    for argv in ([sys.executable, "-I", HERE / "make_swift_sdk.py", "--bundle", base, "--host-clang-resource-dir", clang, "--out", a / "darwin.artifactbundle"] + flag,
                 [sys.executable, "-I", REPO / "scripts/macro-plugin-load/make_macro_bundle.py", "--bundle", a / "darwin.artifactbundle", "--plugin", plugin, "--out", b] + flag):
        r = run([str(x) for x in argv]); assert r.returncode == 0, r.stderr
    return b


def objdump(binary):
    out = run(["llvm-objdump", "--macho", "--private-headers", str(binary)]).stdout
    bv = re.search(r"cmd LC_BUILD_VERSION\s+cmdsize \d+\s+platform (\S+)\s+sdk (\S+)\s+minos (\S+)", out)
    arch = re.search(r"^MH_MAGIC_64\s+(\S+)", out, re.M)
    return (bv.groups() if bv else None), (arch[1] if arch else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True); ap.add_argument("--scratch", required=True)
    ap.add_argument("--swift-build-bin", required=True); ap.add_argument("--plugin", required=True)
    ap.add_argument("--cells"); a = ap.parse_args()
    if "macos-x86_64" in (a.cells or "").split(","):   # 10.INIX-919
        sys.exit("sdk_floor_run: x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (use macos-arm64)")
    data, S = pathlib.Path(a.data), pathlib.Path(a.scratch)
    swift_bin = data / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
    os.environ["SWIFT_BIN"] = str(swift_bin / "swift")
    env = {**os.environ, "PATH": f"{swift_bin}:{os.environ['PATH']}"}
    os.environ["PATH"] = env["PATH"]
    src = pathlib.Path.home() / ".swiftpm/swift-sdks/darwin.artifactbundle"  # read-only input
    cirrus = data / "downloads/xcode-27-cirrus/sdks"
    base = S / "base/darwin.artifactbundle"
    if not base.exists():
        tvos_base(src, cirrus, base)
    cells = [c for c in CELLS if not a.cells or c[0] in a.cells.split(",")]
    results = []
    for mode, floor in (("fixed", True), ("nofix", False)):
        root = S / f"sdks-{mode}"
        bundle = root / "darwin.artifactbundle"
        if not bundle.exists():
            build_bundle(base, a.plugin, root, floor)
        dev = S / f"dev-{mode}"
        if not dev.exists():
            r = run([sys.executable, "-I", str(HERE / "make_developer_dir.py"), "--bundle", str(bundle), "--out", str(dev), "--stubs"]); assert r.returncode == 0, r.stderr
        for backend in ("native", "swiftbuild"):
            for name, triple, plat, minos, arch, pdir in cells:
                sp = S / f"b-{mode}-{backend}-{name}"
                exe = [str(a.swift_build_bin)] if backend == "swiftbuild" else ["swift", "build"]
                cmd = exe + ["--swift-sdks-path", str(root), "--swift-sdk", triple, "--build-system", backend, "--scratch-path", str(sp), "-c", "release", "-j", "4", "-v"]
                (S / "logs").mkdir(exist_ok=True)
                pre = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryHigh=8G", "-p", "MemoryMax=12G", "-p", "MemorySwapMax=512M", "timeout", "900", "nice", "-n19", "env", f"DEVELOPER_DIR={dev}"]
                log = S / f"logs/{mode}-{backend}-{name}.log"
                r = subprocess.run(pre + cmd, cwd=HERE / "sdk-floor-fixture", text=True, capture_output=True, env=env)
                log.write_text(r.stdout + r.stderr)
                prod = sp / (f"{triple}/release/App" if backend == "native" else f"out/Products/{pdir}/App")
                bv, got_arch = objdump(prod) if prod.exists() else (None, None)
                if bv:
                    keep = S / "products" / f"{mode}-{backend}-{name}"; keep.parent.mkdir(exist_ok=True); shutil.copy2(prod, keep)
                want_sdk_ok = bool(bv) and ((bv[1] == "27.0") if floor else (bv[1] == bv[2]))
                # Swift Build runs a hard-coded /usr/bin/codesign for tvOS simulator products (iOS simulator skips it); the link has
                # finished by then, so that one failure is recorded as a known gap and not as a link failure (3.INIX-078 owns signing).
                sign_only = r.returncode != 0 and backend == "swiftbuild" and "error: unable to spawn process '/usr/bin/codesign'" in r.stdout + r.stderr
                ok = (r.returncode == 0 or sign_only) and bool(bv) and bv[0] == plat and bv[2] == minos and got_arch == arch and want_sdk_ok
                results.append({"mode": mode, "backend": backend, "cell": name, "triple": triple, "rc": r.returncode,
                                "platform": bv[0] if bv else None, "sdk": bv[1] if bv else None, "minos": bv[2] if bv else None,
                                "arch": got_arch, "pass": ok, "codesign_gap": sign_only, "command": " ".join(map(str, cmd)),
                                "sha256": hashlib.sha256(prod.read_bytes()).hexdigest() if bv else None})
                print(mode, backend, name, "rc", r.returncode, bv, "PASS" if ok else "FAIL", flush=True)
                shutil.rmtree(sp, ignore_errors=True)
                (S / "results.json").write_text(json.dumps(results, indent=1))
    sys.exit(0 if all(x["pass"] for x in results) else 1)


main()
