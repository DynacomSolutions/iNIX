#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-017-evidence.json from the committed HEAD (INIX-017). Refuses a dirty tree.

  python3 -I evidence.py --sdks DIR --swift-bin DIR --actool FILE --work DIR [--out FILE]
Needs network once (npm registry for `npm ci`, GitHub for the capacitor-swift-pm package and its XCFramework zips); the SwiftPM
cache in WORK/swiftpm-cache is kept between runs, so a second run is offline. Heavy steps run in a memory-limited systemd scope.
"""
import argparse, datetime, glob, hashlib, json, os, shutil, subprocess, sys

ap = argparse.ArgumentParser()
for n in ("sdks", "swift-bin", "actool", "work"): ap.add_argument("--" + n, required=True)
ap.add_argument("--out", default="docs/research/evidence/inix-017-evidence.json"); a = ap.parse_args()
REPO = os.getcwd(); BUILD = REPO + "/scripts/capacitor/build.py"; W = os.path.abspath(a.work); FIX = REPO + "/examples/capacitor-ios"
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(p, "rb").read())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
dirty = subprocess.run(["git", "status", "--porcelain", "--", ".", f":!{a.out}"], capture_output=True, text=True).stdout.strip()
if dirty: sys.exit("working tree is dirty; commit first:\n" + dirty)
free = shutil.disk_usage("/").free
if free < 600 * 10**9: sys.exit(f"stop: / has {free // 10**9} GB free, under 600 GB")
rev = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
keep = os.path.abspath(a.work) + ".swiftpm-cache"  # outside WORK so a rerun is offline
shutil.rmtree(a.work, ignore_errors=True); os.makedirs(a.work + "/logs")
cmds = []; env = dict(os.environ, PATH=a.swift_bin + ":" + os.environ["PATH"], LANG="en_US.UTF-8", CI="1")
SCOPE = ["systemd-run", "--user", "--scope", "-q", "-p", "MemoryHigh=8G", "-p", "MemoryMax=12G", "-p", "MemorySwapMax=512M", "-p", "IOWeight=10"]
def clean(s): return s.replace(a.sdks, "$SDKS").replace(a.swift_bin, "$SWIFT_BIN").replace(a.actool, "$ACTOOL").replace(W, "$WORK").replace(REPO + "/", "").replace(os.path.expanduser("~"), "$HOME")
def run(cid, argv, expect=0, cwd=None, heavy=None):
    t = now(); full = SCOPE + ["timeout", str(heavy), "nice", "-n19"] + argv if heavy else argv
    p = subprocess.run(full, capture_output=True, text=True, cwd=cwd or REPO, env=env); log = p.stdout + p.stderr
    open(f"{W}/logs/{cid}.log", "w").write(clean(log))
    cmds.append({"id": cid, "argv": [clean(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(clean(log).encode()), "log_sanitised": True})
    assert p.returncode == expect, (cid, p.returncode, log[-1500:])
    return log
def project(name):
    d = f"{W}/{name}"; shutil.copytree(FIX, d)
    run(f"{name}-npm-ci", ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=d)
    return d
# 1. SPM template (the working path). `cap add ios --packagemanager SPM` writes the project but then tries pod install and exits 1; sync completes it.
app = project("app")
log = run("cap-add-ios-spm", ["npx", "cap", "add", "ios", "--packagemanager", "SPM"], expect=1, cwd=app)
assert "Podfile" in log, log
log = run("cap-sync-ios", ["npx", "cap", "sync", "ios"], cwd=app); assert "Writing Package.swift" in log
log = run("cap-version", ["npx", "cap", "--version"], cwd=app).strip(); assert log == "7.6.9", log
xcodeproj = app + "/ios/App/App.xcodeproj"
# 2. Build both cells.
BASE = ["python3", "-I", BUILD, "--sdks", a.sdks, "--swift-bin", a.swift_bin, "--cache", keep]
log = run("build-spm", BASE + ["--project", xcodeproj, "--work", W + "/w-main", "--actool", a.actool], cwd=REPO, heavy=5400)
os.makedirs(W + "/w-main", exist_ok=True)
report = json.load(open(W + "/w-main/report.json")); assert set(report) == {"iphoneos", "iphonesimulator"} and not any(r["failed"] for r in report.values())
# 3. Negative tests.
neg = []
def refuse(label, stage, want, argv, expect=1, heavy=None, why=None):
    log = run("neg-" + label, argv, expect=expect, heavy=heavy); neg.append((label, stage, why or label.replace("-", " "), want, "pass" if want in log else "fail"))
# 3a. Missing plugin package: preflight diagnostic and the raw SwiftPM error.
n1 = W + "/neg-plugin"; os.makedirs(n1); shutil.copytree(app + "/ios", n1 + "/ios"); shutil.copytree(app + "/node_modules", n1 + "/node_modules", symlinks=True)
shutil.rmtree(n1 + "/node_modules/@capacitor/preferences")
refuse("missing-plugin-preflight", "source_inspection", "plugin package missing", BASE + ["--project", n1 + "/ios/App/App.xcodeproj", "--work", W + "/w-neg1", "--plan-only"], why="a missing plugin package fails with a clear diagnostic before any build")
refuse("missing-plugin-swiftpm", "compile", "cannot be accessed", ["swift", "package", "--package-path", n1 + "/ios/App/CapApp-SPM", "--cache-path", keep, "resolve"], why="SwiftPM itself refuses the package graph when a plugin is missing")
# 3b. CocoaPods template: default `cap add ios` skips pod install with a warning and exits 0, then the project cannot be ingested.
pods = project("app-pods")
log = run("cap-add-ios-cocoapods", ["npx", "cap", "add", "ios"], cwd=pods); assert "Skipping pod install because CocoaPods is not installed" in log
refuse("cocoapods-template", "source_inspection", "CocoaPods project", BASE + ["--project", pods + "/ios/App/App.xcodeproj", "--work", W + "/w-neg2", "--plan-only"], why="the CocoaPods template is refused with the reason (no pod install on Linux)")
# 3c. A project with a Run Script phase is refused, not skipped (INIX-014 fixture).
refuse("script-phase", "compile", "needs migration", BASE + ["--project", REPO + "/examples/xcodeproj-fixtures/App.xcodeproj", "--work", W + "/w-neg3"], why="a Run Script phase fails the build instead of being skipped")
# 3d. Missing web asset in the synced project: the bundle assertion fails.
n4 = W + "/neg-web"; shutil.copytree(app + "/ios", n4 + "/ios", symlinks=True); shutil.copytree(app + "/node_modules", n4 + "/node_modules", symlinks=True)
os.remove(n4 + "/ios/App/App/public/index.html")
refuse("missing-web-asset", "packaging", "FAIL capacitor: public/index.html is in the bundle", BASE + ["--project", n4 + "/ios/App/App.xcodeproj", "--work", W + "/w-neg4", "--cells", "iphonesimulator", "--actool", a.actool], heavy=1200, why="a bundle without public/index.html fails the Capacitor assertions")
assert all(n[4] == "pass" for n in neg), neg
# 4. Evidence record.
def tree_sha(root):
    h = hashlib.sha256()
    for dp, dn, fn in sorted(os.walk(root)):
        dn.sort()
        for x in sorted(fn): p = os.path.join(dp, x); h.update(os.path.relpath(p, root).encode() + (b"->" + os.readlink(p).encode() if os.path.islink(p) else shaf(p).encode()))
    return h.hexdigest()
outputs = [{"id": f"app-{c}", "path": f"(scratch, not committed) w-main/{c}/out/App.app", "sha256": tree_sha(report[c]["app"])} for c in ("iphoneos", "iphonesimulator")]
outputs += [{"id": "plan", "path": "(scratch, not committed) w-main/plan.json", "sha256": shaf(W + "/w-main/plan.json")}, {"id": "report", "path": "(scratch, not committed) w-main/report.json", "sha256": shaf(W + "/w-main/report.json")}]
outputs += [{"id": f"exe-{c}", "path": f"(scratch, not committed) w-main/{c}/out/App.app/App", "sha256": report[c]["executable_sha256"]} for c in ("iphoneos", "iphonesimulator")]
t0 = cmds[0]["started_utc"]
inputs = [{"id": "fixture-" + os.path.relpath(f, FIX).replace("/", "-"), "kind": "fixture", "sha256": shaf(f), "produced_on": "linux-x86_64",
           "provenance": {"origin": f"committed fixture examples/capacitor-ios/{os.path.relpath(f, FIX)}", "retrieved_utc": t0, "authenticated": False}}
          for f in sorted(glob.glob(FIX + "/*.json") + glob.glob(FIX + "/www/*")) if os.path.isfile(f)]
for z in sorted(glob.glob(keep + "/artifacts/*_zip")):
    inputs.append({"id": "swiftpm-artifact-" + os.path.basename(z).split("7_6_9_")[-1], "kind": "dependency", "sha256": shaf(z), "produced_on": "upstream-download", "provenance": {"origin": "ionic-team/capacitor-swift-pm 7.6.9 release XCFramework zip, checksum verified by SwiftPM", "retrieved_utc": t0, "authenticated": True}})
for c in ("iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk", "iPhoneSimulator.platform/Developer/SDKs/iPhoneSimulator.sdk"):
    inputs.append({"id": "sdksettings-" + c.split("/")[0][:-9].lower(), "kind": "sdk", "sha256": shaf(f"{a.sdks}/{c}/SDKSettings.json"), "produced_on": "upstream-download",
                   "provenance": {"origin": "Xcode 27.0 SDK SettingsJSON from the public Cirrus tart image, INIX-006", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
lock = json.load(open(FIX + "/package-lock.json"))
for k in ("node_modules/@capacitor/ios", "node_modules/@capacitor/app", "node_modules/@capacitor/preferences", "node_modules/@capacitor/cli", "node_modules/@capacitor/core"):
    integ = lock["packages"][k]["integrity"].split("-", 1)[1]
    inputs.append({"id": "npm-" + k.split("/", 1)[1].replace("/", "-"), "kind": "dependency", "sha256": hashlib.sha256(integ.encode()).hexdigest(), "produced_on": "upstream-download",
                   "provenance": {"origin": f"npm registry {k.split('/', 1)[1]}@{lock['packages'][k]['version']}; sha256 here is of the lockfile integrity string (SHA-512 SRI {integ[:12]}...), verified by `npm ci`", "retrieved_utc": t0, "authenticated": True}})
def ver(argv): return subprocess.run(argv, capture_output=True, text=True, env=env).stdout.strip().splitlines()[0]
which = lambda n: os.path.realpath(subprocess.run(["which", n], capture_output=True, text=True, env=env).stdout.strip())
tools = [{"name": n, "version": ver(v), "sha256": shaf(which(n))} for n, v in (("python3", ["python3", "-V"]), ("git", ["git", "--version"]), ("node", ["node", "-v"]), ("swift", ["swift", "--version"]))]
tools.append({"name": "ld64.lld", "version": "from darwin.artifactbundle toolset (LLVM, xtool 1.22.2 SDK bundle)", "sha256": shaf(os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/toolset/bin/ld64.lld"))})
tools.append({"name": "actool (viraptor, INIX-018 stand-in)", "version": "e7a65f308dea3aa25cf885d2ae33a0caec4448bb", "sha256": shaf(a.actool)})
oid = [o["id"] for o in outputs]; ids = lambda *p: [c["id"] for c in cmds if c["id"].startswith(p)]
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-017", "created_utc": now(),
      "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {"source_inspection": {"status": "pass", "command_ids": ids("app-npm-ci", "cap-"), "output_ids": ["plan"]},
                 "compile": {"status": "pass", "command_ids": ["build-spm"], "output_ids": ["exe-iphoneos", "exe-iphonesimulator"]},
                 "link": {"status": "pass", "command_ids": ["build-spm"], "output_ids": ["exe-iphoneos", "exe-iphonesimulator"]},
                 "resource_processing": {"status": "pass", "command_ids": ["build-spm"], "output_ids": ["report"], "reason": "public/, config files, Assets.car (actool stand-in) and both storyboards are done: Main.storyboard and LaunchScreen.storyboard are compiled by the ibtool stand-in (xib2nib, 3.INIX-352) to Main.storyboardc and LaunchScreen.storyboardc, so UIMainStoryboardFile and UILaunchStoryboardName name compiled storyboards in the bundle. Not compared with a real ibtool run of the whole app, and nothing loaded the nibs in UIKit"},
                 "packaging": {"status": "pass", "command_ids": ["build-spm"], "output_ids": ["app-iphoneos", "app-iphonesimulator"]},
                 "signing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "bundles are unsigned; signing is epic 8"},
                 "runtime": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "nothing was run on a device or simulator"},
                 "distribution": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no IPA or archive produced; out of scope"}},
      "negative_tests": [{"id": "neg-" + l, "stage": s, "description": d, "command_id": "neg-" + l, "expected_failure": w, "result": r} for l, s, d, w, r in neg],
      "coverage": [{"csv_id": "uikit", "platform": "iOS", "assertion": x, "result": r} for x, r in (("compile", "pass"), ("link", "pass"), ("package", "pass"), ("runtime", "not_run"))],
      "conclusion": {"result": "partial", "statement": "A Capacitor 7.6.9 SPM-template iOS project with two plugins (App, Preferences) was ingested, its Swift package graph resolved (binary Capacitor and Cordova XCFrameworks, plugin sources), compiled and linked on Linux for iOS device and simulator against the Xcode 27.0 SDKs, and assembled into unsigned .app bundles whose layout, public/ assets, capacitor.config.json, Info.plist and Mach-O platform pass the INIX-022 checker and Capacitor assertions. Storyboards are compiled by the ibtool stand-in, matched against real ibtool output for Main.storyboard only (3.INIX-352). Not shown: runtime (nothing loaded the nibs in UIKit), signing, the CocoaPods template (refused), Capacitor 6 and 8."}}
os.makedirs(os.path.dirname(a.out), exist_ok=True); json.dump(ev, open(a.out, "w"), indent=1, ensure_ascii=False); open(a.out, "a").write("\n")
import jsonschema; jsonschema.validate(ev, json.load(open("schemas/evidence-v1.schema.json")))
print("valid", rev, len(cmds), "commands", len(inputs), "inputs", len(outputs), "outputs")
