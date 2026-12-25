#!/usr/bin/env python3
"""10.INIX-794: offline self-test of the `pod` and `xcodebuild` stand-ins of scripts/tauri-apple/bin for a Tauri iOS project with pods.

Checks: `pod` runs the real CocoaPods when one is on PATH after the stand-in (the setup action's cocoapods component), with every argument;
without one, `pod install` stops with a message that names the cocoapods component; `xcodebuild -workspace` of a workspace with one project
builds that project (-project), and of a CocoaPods workspace (the app's project and Pods.xcodeproj) builds the workspace (-workspace), so
inix-xcodebuild sees Pods.xcodeproj too.
"""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); BIN = os.path.join(HERE, "bin")


def workspace(path, projects):
    os.makedirs(path)
    refs = "".join(f'   <FileRef location = "group:{p}"></FileRef>\n' for p in projects)
    open(os.path.join(path, "contents.xcworkspacedata"), "w").write(f'<?xml version="1.0" encoding="UTF-8"?>\n<Workspace version = "1.0">\n{refs}</Workspace>\n')


def main():
    fails = []
    def check(name, cond):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond: fails.append(name)
    with tempfile.TemporaryDirectory() as t:
        base = "/usr/bin:/bin"
        # pod: a real CocoaPods later on PATH
        real = os.path.join(t, "real"); os.makedirs(real)
        open(os.path.join(real, "pod"), "w").write('#!/bin/sh\necho "real pod $*"\n'); os.chmod(os.path.join(real, "pod"), 0o755)
        env = {"PATH": f"{BIN}:{real}:{base}", "HOME": t}
        r = subprocess.run([os.path.join(BIN, "pod"), "install", "--project-directory=gen/apple"], env=env, capture_output=True, text=True)
        check("pod: runs the real CocoaPods on PATH with every argument", r.returncode == 0 and r.stdout.strip() == "real pod install --project-directory=gen/apple")
        r = subprocess.run([os.path.join(BIN, "pod"), "--version"], env=env, capture_output=True, text=True)
        check("pod: --version is the real CocoaPods'", r.stdout.strip() == "real pod --version")
        # pod: none on PATH
        env = {"PATH": f"{BIN}:{base}", "HOME": t}
        r = subprocess.run([os.path.join(BIN, "pod"), "install"], env=env, capture_output=True, text=True)
        check("pod: no CocoaPods on PATH: install stops and names the cocoapods component", r.returncode != 0 and "cocoapods" in r.stderr)
        r = subprocess.run([os.path.join(BIN, "pod"), "--version"], env=env, capture_output=True, text=True)
        check("pod: no CocoaPods on PATH: --version still answers (cargo-mobile2 checks it)", r.returncode == 0 and r.stdout.strip())
        # xcodebuild: the argv that the stand-in gives inix-xcodebuild (a fake INIX_XCODEBUILD_PY that writes it)
        rec = os.path.join(t, "argv.json"); fake = os.path.join(t, "fake_xcodebuild.py")
        open(fake, "w").write(f"import json, sys\njson.dump(sys.argv[1:], open({rec!r}, 'w'))\n")
        app = os.path.join(t, "app"); os.makedirs(app)
        for ws, projects, want in (("One.xcworkspace", ["One.xcodeproj"], ("-project", os.path.join(app, "One.xcodeproj"))),
                                   ("App.xcworkspace", ["App.xcodeproj", "Pods/Pods.xcodeproj"], ("-workspace", os.path.join(app, "App.xcworkspace")))):
            workspace(os.path.join(app, ws), projects)
            if os.path.exists(rec): os.remove(rec)
            env = {"PATH": base, "HOME": t, "INIX_XCODEBUILD_PY": fake}
            r = subprocess.run([sys.executable, "-I", os.path.join(BIN, "xcodebuild"), "-scheme", "App", "-workspace", os.path.join(app, ws), "-sdk", "iphoneos",
                                "-configuration", "Release", "build"], env=env, capture_output=True, text=True)
            argv = json.load(open(rec)) if os.path.exists(rec) else []
            got = (argv[argv.index(want[0]) + 1] if want[0] in argv else None)
            check(f"xcodebuild: {ws} with {len(projects)} project(s) builds {want[0]} {os.path.basename(want[1])}",
                  r.returncode == 0 and got and os.path.realpath(got) == os.path.realpath(want[1]) and ("-project" in argv) != ("-workspace" in argv))
    print("selftest_pods794: " + ("FAIL " + ", ".join(fails) if fails else "ok"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
