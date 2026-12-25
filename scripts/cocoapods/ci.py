#!/usr/bin/env python3
"""10.INIX-794: CocoaPods on Linux, end to end, for CI (consumer-setup sample job; components swift dxrun xcodeproj).

  ci.py probe --work DIR [--pod POD] [--out results.json]   `pod install` on a copy of examples/cocoapods-probe (one local :path pod), then
        `inix-xcodebuild -workspace PodProbe.xcworkspace -scheme PodProbe -destination generic/platform=iOS build`; the app must link ProbeKit
  ci.py --self-test                                         offline: the checks of probe() on a fake pod install and a fake build

POD defaults to `pod` on PATH (scripts/ci/cocoapods-inputs.sh pull DEST puts it in DEST/bin). Exit 0 when every check passes.
"""
import argparse, glob, json, os, plistlib, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
SAMPLE = os.path.join(REPO, "examples", "cocoapods-probe")
GREETING = b"Hello from ProbeKit (CocoaPods on Linux, 10.INIX-794)"


def install_checks(proj):
    """What `pod install` must leave in the project folder; [(name, ok, detail)]."""
    ws = os.path.join(proj, "PodProbe.xcworkspace", "contents.xcworkspacedata")
    data = open(ws).read() if os.path.isfile(ws) else ""
    pbx = os.path.join(proj, "PodProbe.xcodeproj", "project.pbxproj")
    p = open(pbx).read() if os.path.isfile(pbx) else ""
    return [("PodProbe.xcworkspace lists PodProbe.xcodeproj and Pods/Pods.xcodeproj", "PodProbe.xcodeproj" in data and "Pods/Pods.xcodeproj" in data, data[:300]),
            ("Pods/Pods.xcodeproj written", os.path.isfile(os.path.join(proj, "Pods", "Pods.xcodeproj", "project.pbxproj")), ""),
            ("Pods/Manifest.lock equals Podfile.lock", os.path.isfile(os.path.join(proj, "Pods", "Manifest.lock")) and
             open(os.path.join(proj, "Pods", "Manifest.lock")).read() == open(os.path.join(proj, "Podfile.lock")).read(), ""),
            ("Podfile.lock equals the committed one", open(os.path.join(proj, "Podfile.lock")).read() == open(os.path.join(SAMPLE, "Podfile.lock")).read(), ""),
            ("PodProbe.xcodeproj integrated (Pods xcconfig and [CP] Check Pods Manifest.lock)", "Pods-PodProbe.debug.xcconfig" in p and "[CP] Check Pods Manifest.lock" in p, "")]


def app_checks(dd):
    """What the build must leave in the derived data folder; [(name, ok, detail)]."""
    apps = [x for x in glob.glob(os.path.join(dd, "**", "PodProbe.app"), recursive=True) if os.path.isdir(x) and "/Index" not in x]
    out = [("one PodProbe.app built", len(apps) == 1, str(apps))]
    if len(apps) == 1:
        app = apps[0]; info = os.path.join(app, "Info.plist")
        pl = plistlib.load(open(info, "rb")) if os.path.isfile(info) else {}
        exe = os.path.join(app, pl.get("CFBundleExecutable", "PodProbe"))
        m = open(exe, "rb").read() if os.path.isfile(exe) else b""
        out += [("Info.plist: dev.inix.pod-probe for iPhoneOS", pl.get("CFBundleIdentifier") == "dev.inix.pod-probe" and pl.get("DTPlatformName") == "iphoneos", str(pl)[:300]),
                ("executable is a Mach-O arm64 file", m[:4] == b"\xcf\xfa\xed\xfe" and m[4:8] == b"\x0c\x00\x00\x01", m[:8].hex()),
                ("executable holds ProbeKit's code (the static pod framework is linked)", GREETING in m, "")]
    return out


def report(checks, out):
    fails = [n for n, ok, _ in checks if not ok]
    for n, ok, d in checks: print(("PASS " if ok else "FAIL ") + n + (f": {d}" if d and not ok else ""), flush=True)
    res = {"checks": {n: bool(ok) for n, ok, _ in checks}, "result": "FAIL" if fails else "PASS"}
    if out:
        with open(out, "w") as f: json.dump(res, f, indent=1, sort_keys=True)
    return 1 if fails else 0


def probe(a):
    work = os.path.abspath(a.work); shutil.rmtree(work, ignore_errors=True); os.makedirs(work)
    proj = os.path.join(work, "PodProbe"); shutil.copytree(SAMPLE, proj, ignore=shutil.ignore_patterns(".work", "Pods", "*.xcworkspace"))
    pod = a.pod or shutil.which("pod")
    if not pod: sys.exit("ci.py probe: no pod on PATH (scripts/ci/cocoapods-inputs.sh pull DEST, then DEST/bin)")
    v = subprocess.run([pod, "--version"], capture_output=True, text=True).stdout.strip(); print("== pod " + v, flush=True)
    r = subprocess.run([pod, "install", "--verbose"], cwd=proj)
    checks = [("pod install exits 0", r.returncode == 0, f"rc={r.returncode}")] + install_checks(proj)
    if r.returncode == 0:
        dd = os.path.join(work, "dd")
        b = subprocess.run(["inix-xcodebuild", "-workspace", "PodProbe.xcworkspace", "-scheme", "PodProbe", "-destination", "generic/platform=iOS",
                            "-derivedDataPath", dd, "build"], cwd=proj)
        checks += [("inix-xcodebuild -workspace builds the scheme", b.returncode == 0, f"rc={b.returncode}")] + app_checks(dd)
    return report(checks, a.out)


def self_test():
    with tempfile.TemporaryDirectory() as t:
        proj = os.path.join(t, "p"); shutil.copytree(SAMPLE, proj, ignore=shutil.ignore_patterns(".work"))
        bad = [n for n, ok, _ in install_checks(proj) if ok and n != "Podfile.lock equals the committed one"]
        assert bad == [], bad   # nothing installed yet
        os.makedirs(os.path.join(proj, "PodProbe.xcworkspace")); os.makedirs(os.path.join(proj, "Pods", "Pods.xcodeproj"))
        open(os.path.join(proj, "PodProbe.xcworkspace", "contents.xcworkspacedata"), "w").write(
            '<Workspace version = "1.0"><FileRef location = "group:PodProbe.xcodeproj"/><FileRef location = "group:Pods/Pods.xcodeproj"/></Workspace>')
        open(os.path.join(proj, "Pods", "Pods.xcodeproj", "project.pbxproj"), "w").write("{}")
        shutil.copy(os.path.join(proj, "Podfile.lock"), os.path.join(proj, "Pods", "Manifest.lock"))
        with open(os.path.join(proj, "PodProbe.xcodeproj", "project.pbxproj"), "a") as f: f.write("\n/* Pods-PodProbe.debug.xcconfig [CP] Check Pods Manifest.lock */\n")
        assert all(ok for _, ok, _ in install_checks(proj)), install_checks(proj)
        dd = os.path.join(t, "dd"); app = os.path.join(dd, "Build", "Products", "Debug-iphoneos", "PodProbe.app"); os.makedirs(app)
        assert not all(ok for _, ok, _ in app_checks(dd))
        plistlib.dump({"CFBundleExecutable": "PodProbe", "CFBundleIdentifier": "dev.inix.pod-probe", "DTPlatformName": "iphoneos"}, open(os.path.join(app, "Info.plist"), "wb"))
        open(os.path.join(app, "PodProbe"), "wb").write(b"\xcf\xfa\xed\xfe\x0c\x00\x00\x01" + b"\0" * 64)
        assert [n for n, ok, _ in app_checks(dd) if not ok] == ["executable holds ProbeKit's code (the static pod framework is linked)"]
        with open(os.path.join(app, "PodProbe"), "ab") as f: f.write(GREETING)
        assert all(ok for _, ok, _ in app_checks(dd)), app_checks(dd)
    print("cocoapods ci.py self-test: ok"); return 0


def main():
    if sys.argv[1:] == ["--self-test"]: return self_test()
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe"); p.add_argument("--work", required=True); p.add_argument("--pod"); p.add_argument("--out")
    a = ap.parse_args(); return probe(a)


if __name__ == "__main__":
    sys.exit(main())
