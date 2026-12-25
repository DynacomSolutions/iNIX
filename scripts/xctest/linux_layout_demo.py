#!/usr/bin/env python3 -I
"""10.INIX-495: assemble the UI-test runner layout for tvOS, watchOS and macOS and sign all of it with rcodesign, entirely on Linux, no Mac and no Xcode.

  python3 -I scripts/xctest/linux_layout_demo.py --downloads DIR --rcodesign BIN --work DIR

The real Xcode 27 test frameworks come from DOWNLOADS/xcode-27-cirrus/platform-dev (Apple files, never committed). That extraction has no Agents/XCTRunner.app, so the runner template is a
stand-in built from the host executable with the template's placeholders: the layout, thinning, Info.plist filling, .xctestrun and ad hoc signing are real, the runner's own code is not.
Prints, per target, the parts signed and whether every signed part carries a CodeDirectory. The real template is exercised on the Apple VM by runner_oracle27.sh.
"""
import argparse, os, plistlib, shutil, subprocess, sys, tarfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import uitest_layout as U, linux_sign as L


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "rcodesign", "work"):
        ap.add_argument("--" + n, required=True)
    a = ap.parse_args()
    X = os.path.join(a.downloads, "xcode-27-cirrus/platform-dev")
    bad = 0
    for tgt in ("tvos", "watchos", "macos"):
        D = os.path.join(a.work, tgt); shutil.rmtree(D, ignore_errors=True); os.makedirs(D)
        tarfile.open(os.path.join(HERE, "..", "..", "examples/xctest-runner", f"inputs-{tgt}.tar.gz")).extractall(D)
        mac, pf = tgt == "macos", U.TARGETS[tgt][0]
        real = os.path.join(X, "Platforms", pf, "Developer")
        ov = os.path.join(D, "xcode"); dev = os.path.join(ov, "Platforms", pf, "Developer"); T = os.path.join(dev, "Library/Xcode/Agents/XCTRunner.app")
        os.makedirs(os.path.join(dev, "Library"))
        for sub in ("Library/Frameworks", "Library/PrivateFrameworks", "usr"):
            os.symlink(os.path.join(real, sub), os.path.join(dev, sub))
        host = os.path.join(D, "UIProbe.app")
        tb = os.path.join(T, "Contents") if mac else T
        os.makedirs(os.path.join(tb, "MacOS") if mac else tb)
        shutil.copy(os.path.join(host, "Contents/MacOS/UIProbe") if mac else os.path.join(host, "UIProbe"), os.path.join(tb, "MacOS/XCTRunner") if mac else os.path.join(T, "XCTRunner"))
        plistlib.dump({"CFBundleName": "$(WRAPPEDPRODUCTNAME)", "CFBundleExecutable": "$(WRAPPEDPRODUCTNAME)", "CFBundleIdentifier": "$(WRAPPEDPRODUCTBUNDLEIDENTIFIER)"}, open(os.path.join(tb, "Info.plist"), "wb"))
        xt = os.path.join(host, "Contents/PlugIns" if mac else "PlugIns", "LaunchUITests.xctest")
        U.assemble_products(os.path.join(D, {"tvos": "TVLab", "watchos": "WatchLab", "macos": "MacLab"}[tgt] + ".app"), xt, ov, os.path.join(D, "p"), target=tgt, keep_signatures=True)
        n = L.sign_products(a.rcodesign, os.path.join(D, "p"))
        parts = [os.path.join(r, f) for r, _, fs in os.walk(os.path.join(D, "p")) for f in fs if f == "CodeResources"]
        runner = [r for r, _, _ in os.walk(os.path.join(D, "p")) if r.endswith("-Runner.app")][0]
        info = subprocess.run([a.rcodesign, "print-signature-info", runner], capture_output=True, text=True).stdout
        ok = "CodeDirectory" in info and "adhoc" in info.lower()
        bad += not ok
        print(f"{tgt}: {n} parts signed, {len(parts)} CodeResources seals, runner CodeDirectory ad hoc: {ok}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
