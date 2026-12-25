#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-022-evidence.json from the committed HEAD (INIX-022). Refuses a dirty tree.

  python3 -I evidence.py --downloads DIR --scratch DIR --sdks DIR --swift-build DIR --work DIR [--out FILE]
DOWNLOADS is the INIX-086 download folder (Xcode-built public apps), SCRATCH holds earlier rows' compiled products,
SDKS is the extracted Xcode 27.0 SDK folder (INIX-006), SWIFT_BUILD a checkout containing commit 495f7280.
"""
import argparse, datetime, glob, hashlib, json, os, shutil, subprocess, sys

a = argparse.ArgumentParser()
for n in ("downloads", "scratch", "sdks", "swift-build", "work"): a.add_argument("--" + n, required=True)
a.add_argument("--out", default="docs/research/evidence/inix-022-evidence.json"); a = a.parse_args()
REPO = os.getcwd(); HERE = "scripts/bundle"; PY = ["python3", "-I"]; PIN = "495f7280b7d9a2eba9230d016c1b3d97bd10b2a6"
dirty = subprocess.run(["git", "status", "--porcelain", "--", ".", f":!{a.out}"], capture_output=True, text=True).stdout.strip()
if dirty: sys.exit("working tree is dirty; commit first:\n" + dirty)
rev = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(p, "rb").read())
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
W = a.work; shutil.rmtree(W, ignore_errors=True); os.makedirs(W + "/logs"); os.makedirs(W + "/rt"); os.environ["ORACLE_WORK"] = W + "/rt"; cmds = []
def run(cid, argv, expect=0, **kw):
    t = now(); p = subprocess.run(argv, capture_output=True, text=True, cwd=kw.get("cwd", REPO)); log = p.stdout + p.stderr; open(f"{W}/logs/{cid}.log", "w").write(log)
    clean = lambda s: s.replace(a.downloads, "$DOWNLOADS").replace(a.scratch, "$SCRATCH").replace(a.sdks, "$SDKS").replace(a.swift_build, "$SWIFT_BUILD").replace(W, "$WORK").replace(REPO + "/", "")
    cmds.append({"id": cid, "argv": [clean(x) for x in argv], "exit_code": p.returncode, "started_utc": t, "log_sha256": sha(clean(log).encode()), "log_sanitised": True})
    assert p.returncode == expect, (cid, log[-800:])
    return log
# 1. Spec citations used in the research note exist at the pinned commit.
CITES = [("Sources/SWBUniversalPlatform/Specs/PackageTypes.xcspec", 148, "CONTENTS_FOLDER_PATH_SHALLOW_BUNDLE_NO"), ("Sources/SWBUniversalPlatform/Specs/PackageTypes.xcspec", 149, "/MacOS"),
         ("Sources/SWBUniversalPlatform/Specs/PackageTypes.xcspec", 154, "CONTENTS_FOLDER_PATH_SHALLOW_BUNDLE_YES"), ("Sources/SWBUniversalPlatform/Specs/PackageTypes.xcspec", 142, "PlugIns"),
         ("Sources/SWBUniversalPlatform/Specs/PackageTypes.xcspec", 201, "Versions"), ("Sources/SWBUniversalPlatform/Specs/PackageTypes.xcspec", 202, "FRAMEWORK_VERSION"),
         ("Sources/SWBUniversalPlatform/Specs/PackageTypes.xcspec", 160, "ios_macabi"), ("Sources/SWBApplePlatform/Specs/DarwinPackageTypes.xcspec", 24, "GENERATE_PKGINFO_FILE"),
         ("Sources/SWBApplePlatform/Specs/DarwinProductTypes.xcspec", 259, "appex"), ("Sources/SWBApplePlatform/Specs/DarwinProductTypes.xcspec", 206, "../../../../Frameworks"),
         ("Sources/SWBApplePlatform/Specs/watchOSShared.xcspec", 48, "/Watch"), ("Sources/SWBTaskExecution/TaskActions/InfoPlistProcessorTaskAction.swift", 1100, "UIDeviceFamily"),
         ("Sources/SWBTaskExecution/TaskActions/InfoPlistProcessorTaskAction.swift", 1421, "LSMinimumSystemVersion"), ("Sources/SWBTaskExecution/TaskActions/InfoPlistProcessorTaskAction.swift", 1425, "MinimumOSVersion")]
spec_inputs = {}
for f in sorted({c[0] for c in CITES}):
    cid = "cite-" + os.path.basename(f); log = run(cid, ["git", "-C", a.swift_build, "show", f"{PIN}:{f}"]); spec_inputs[f] = sha(log.encode())
    lines = log.splitlines()
    for ff, n, s in CITES:
        if ff == f: assert s in lines[n - 1], (f, n, s, lines[n - 1])
# 2. Self-test, SDK table, real bundles.
selftest = run("selftest", PY + [f"{HERE}/selftest.py"]); run("sdk-table", PY + [f"{HERE}/oracle.py", "sdk-table", a.sdks])
reals = sorted(glob.glob(a.downloads + "/ipa-*/Payload/*.app")) + [a.downloads + "/vd/VisualDiffer.app", a.downloads + "/xse/XCStringsEditor.app"]
for b in reals: run("check-xcode-" + os.path.basename(b)[:-4], PY + [f"{HERE}/check.py", b])
for ipa in sorted(glob.glob(a.downloads + "/ipa-*/*.ipa")): run("check-xcode-ipa-" + os.path.basename(ipa)[:-4], PY + [f"{HERE}/check.py", ipa])
run("roundtrip-xcode", PY + [f"{HERE}/oracle.py", "roundtrip"] + reals)
prod = run("assemble-products", PY + [f"{HERE}/oracle.py", "products", a.scratch, a.sdks, W + "/prod"])
used = [l.split(": ")[1].split(" (")[0] for l in prod.splitlines() if l.startswith("ok") and ": " in l]
# 3. Negative tests on real bundles and on earlier rows' outputs.
neg = []
def mutate(label, src, fn, want):
    d = f"{W}/neg-{label}/{os.path.basename(src)}"; shutil.copytree(src, d, symlinks=True); fn(d); log = run("neg-" + label, PY + [f"{HERE}/check.py", d], expect=1)
    neg.append((label, want, log))
sr = [r for r in reals if r.endswith("SwiftRadio.app")][0]; xs = [r for r in reals if r.endswith("XCStringsEditor.app")][0]; hb = [r for r in reals if r.endswith("Harbour.app")][0]
mutate("framework-at-root", sr, lambda d: shutil.move(d + "/Frameworks/LNPopupUI.framework", d + "/LNPopupUI.framework"), "sits in")
mutate("macos-flat-layout", xs, lambda d: [shutil.move(f"{d}/Contents/{x}", f"{d}/{x}") for x in os.listdir(d + "/Contents")] and None, "Info.plist at Contents/Info.plist")
mutate("missing-bundle-id", hb, lambda d: __import__("plistlib").dump({k: v for k, v in __import__("plistlib").load(open(d + "/Info.plist", "rb")).items() if k != "CFBundleIdentifier"}, open(d + "/Info.plist", "wb")), "required Info.plist keys")
mutate("appex-in-frameworks", hb, lambda d: (os.makedirs(d + "/Frameworks"), shutil.move(d + "/PlugIns/HarbourWidgets.appex", d + "/Frameworks/HarbourWidgets.appex")), "sits in")
for label, rel in (("epic12-ios-probe", "20261016-linux-toolchain-probes/app26-container/iNIXProbe-ios-arm64.app"), ("epic12-macos-probe", "20261016-linux-toolchain-probes/app27-container3/iNIXProbe-macos-arm64.app"), ("inix-007-xtool-hello", "20261017-inix-007-ios27/p-dev2/xtool/Hello.app")):
    log = run("neg-" + label, PY + [f"{HERE}/check.py", f"{a.scratch}/{rel}"], expect=1); neg.append((label, "DTPlatformName", log))
# 4. Evidence record.
inputs = [{"id": "swift-build-" + os.path.basename(f), "kind": "source", "sha256": s, "produced_on": "upstream-download", "provenance": {"origin": f"swiftlang/swift-build {f} at {PIN} (tag swift-6.4.1-RELEASE)", "retrieved_utc": cmds[0]["started_utc"], "authenticated": False}} for f, s in spec_inputs.items()]
for f in sorted(glob.glob(a.sdks + "/*/Developer/SDKs/*27.0.sdk/SDKSettings.json")):
    inputs.append({"id": "sdksettings-" + f.split("/")[-5][:-9].lower(), "kind": "sdk", "sha256": shaf(f), "produced_on": "upstream-download", "provenance": {"origin": "Xcode 27.0 (27A266a) SDKSettings.json from the public Cirrus tart image, INIX-006 section 7", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
for d, n in (("ipa-sk", "SwissKnife.ipa"), ("ipa-mw", "MiniWatts-unsigned.ipa"), ("ipa-tav", "TAVAttendance.ipa"), ("ipa-hb", "Harbour-v4.2.9-63.ipa"), ("ipa-ek", "EKA2L1-iOS-unsigned.ipa"), ("ipa-as", "Asspp.ipa"), ("ipa-sr", "swift-radio-v4.0.0-unsigned.ipa"), ("ipa-ks", "Ksign.ipa"), ("ipa-np", "NOOP-v8.2.0-ios.ipa"), ("xse", "XCStringsEditor_0.9.1.zip"), ("vd", "VisualDiffer-2.2.2-alpha.1.zip")):
    inputs.append({"id": "release-" + n, "kind": "dependency", "sha256": shaf(f"{a.downloads}/{d}/{n}"), "produced_on": "upstream-download", "provenance": {"origin": "GitHub release asset built by upstream with Xcode (see INIX-086); third-party content, not committed", "retrieved_utc": "2026-10-17T06:20:00Z", "authenticated": False}})
for i, f in enumerate(sorted(set(used + ["inix-018/vi/Assets.car", "inix-018/oracle/ios--Colour-Dark.colorset/partial.plist", "inix-020/work/Hello.app/PrivacyInfo.xcprivacy"]))):
    inputs.append({"id": f"product-{i:02d}-{os.path.basename(f)}", "kind": "fixture", "sha256": shaf(f"{a.scratch}/{f}"), "produced_on": "linux-x86_64", "provenance": {"origin": f"built or generated on this Linux host in an earlier row: {f}", "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}})
def tree_sha(root):
    h = hashlib.sha256()
    for dp, dn, fn in sorted(os.walk(root)):
        dn.sort()
        for x in sorted(fn): p = os.path.join(dp, x); h.update(os.path.relpath(p, root).encode() + (b"->" + os.readlink(p).encode() if os.path.islink(p) else shaf(p).encode()))
    return h.hexdigest()
outputs = [{"id": "assembled-" + os.path.basename(d), "path": f"(scratch, not committed) {os.path.basename(d)}/Hello.app", "sha256": tree_sha(d + "/Hello.app")} for d in sorted(glob.glob(W + "/prod/*"))]
cid = lambda *p: [c["id"] for c in cmds if c["id"].startswith(p)]
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-022", "created_utc": now(),
      "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False},
      "tools": [{"name": "python3", "version": subprocess.run(["python3", "-V"], capture_output=True, text=True).stdout.strip(), "sha256": shaf(os.path.realpath("/usr/bin/python3"))},
                {"name": "git", "version": subprocess.run(["git", "--version"], capture_output=True, text=True).stdout.strip(), "sha256": shaf(os.path.realpath(subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip()))}],
      "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {"source_inspection": {"status": "pass", "command_ids": cid("cite-"), "output_ids": [outputs[0]["id"]]},
                 "compile": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no code compiled; compiled products from rows 2.INIX-007, 009, 010 and 8 are inputs"},
                 "link": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no code linked"},
                 "resource_processing": {"status": "pass", "command_ids": ["roundtrip-xcode"], "output_ids": [outputs[0]["id"]]},
                 "packaging": {"status": "pass", "command_ids": cid("selftest", "sdk-table", "check-xcode-", "roundtrip-xcode", "assemble-products"), "output_ids": [o["id"] for o in outputs]},
                 "signing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "bundles are unsigned; the macOS _CodeSignature folder is an empty placeholder; signing is epic 8"},
                 "runtime": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "nothing was run on a device or simulator"},
                 "distribution": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no archive or IPA was produced; out of scope"}},
      "negative_tests": [{"id": "neg-" + l, "stage": "packaging", "description": f"checker rejects: {l.replace('-', ' ')}", "command_id": "neg-" + l, "expected_failure": w, "result": "pass" if f"FAIL " in lg and w in lg else "fail"} for l, w, lg in neg],
      "coverage": [{"csv_id": c, "platform": p, "assertion": "package", "result": r} for c in ("privacy-manifest", "asset-catalog") for p, r in (("iOS", "pass"), ("macOS", "pass"), ("tvOS", "unverified"), ("watchOS", "unverified"), ("visionOS", "unverified"))],
      "conclusion": {"result": "partial", "statement": "The assembler lays out iOS, tvOS, watchOS and visionOS flat bundles and macOS deep bundles (device and simulator, 9 platforms) with frameworks, app extensions, a companion watch app, resources and merged Info.plists from earlier rows' Mach-O products; the checker passes all of them and 11 Xcode-built public apps (9 iOS, 2 macOS) and the 9 Xcode-exported IPAs, and re-assembling those 11 gives identical trees, Info.plists and (iOS) IPA member names. Not shown: any Xcode-built tvOS, watchOS or visionOS bundle (none public in the sample), macOS app extensions, signing, runtime, archives."}}
assert all(n["result"] == "pass" for n in ev["negative_tests"]), [n for n in ev["negative_tests"] if n["result"] != "pass"]
os.makedirs(os.path.dirname(a.out), exist_ok=True); json.dump(ev, open(a.out, "w"), indent=1, ensure_ascii=False); open(a.out, "a").write("\n")
import jsonschema; jsonschema.validate(ev, json.load(open("schemas/evidence-v1.schema.json")))
print("valid", rev, len(cmds), "commands", len(inputs), "inputs", len(outputs), "outputs")
