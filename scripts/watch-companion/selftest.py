#!/usr/bin/env python3
"""Offline self-test for examples/watch-companion (INIX-036): sources, bundle layouts and keys, and the committed evidence record. No SDK, Swift or network needed.

  python3 -I scripts/watch-companion/selftest.py
The codec tests themselves need Swift: build.py runs them (`swift test`) and records the result in the evidence file checked here.
Scratch goes under $INIX_TEST_TMPDIR (default: the system temporary directory) and is removed afterwards.
"""
import json, os, plistlib, re, shutil, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "scripts/bundle"))
import verify
from specs import FAMILIES, MODES, IOS_ID, bundle_spec
from common import make_macho
from assemble import assemble, make_ipa
from check import check, check_ipa

LAB = os.path.join(ROOT, "examples/watch-companion"); T = tempfile.mkdtemp(prefix="inix036-", dir=os.environ.get("INIX_TEST_TMPDIR") or None)
fails = []
def expect(cond, msg):
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond: fails.append(msg)
rd = lambda f: open(os.path.join(ROOT, f), encoding="utf-8").read()

# 1. Sources: the four WatchConnectivity paths, the codec, and no iPhone-only API reachable from watch code.
LINK = "examples/watch-companion/Sources/CompanionLink/SessionLink.swift"
FEATURES = {"sendMessage": LINK, "transferUserInfo": LINK, "updateApplicationContext": LINK, "transferFile": LINK, "didReceiveMessage": LINK, "didReceiveUserInfo": LINK,
            "didReceiveApplicationContext": LINK, "didFinish fileTransfer": LINK, "CompanionMessage": "examples/shared-core/Sources/ShareCore/CompanionMessage.swift",
            "WKInterfaceDevice": None}
IOS_ONLY = re.compile(r"\b(isPaired|isWatchAppInstalled|isComplicationEnabled|watchDirectoryURL|sessionDidBecomeInactive|sessionDidDeactivate)\b|import\s+(UIKit|ARKit|WebKit|MessageUI|CoreTelephony)\b|\bUIApplication\b")
def source_errors(read):
    errs = [f"{k} not in {f}" for k, f in FEATURES.items() if f and k not in read(f)]
    watch = [f"examples/watch-companion/Sources/CompanionWatch/{x}" for x in sorted(os.listdir(os.path.join(LAB, "Sources/CompanionWatch")))]
    errs += [f"iOS-only API in {f}" for f in watch if IOS_ONLY.search(read(f))]
    # In the shared link file every iPhone-only member must sit inside `#if os(iOS)`.
    depth, inside = 0, False
    for n, line in enumerate(read(LINK).splitlines(), 1):
        if line.strip() == "#if os(iOS)": inside = True
        elif line.strip() == "#endif": inside = False
        elif IOS_ONLY.search(line) and not inside: errs.append(f"{LINK}:{n}: iPhone-only API outside #if os(iOS)")
    return errs
expect(source_errors(rd) == [], f"sources carry the four paths and no unguarded iPhone-only API {source_errors(rd)}")
expect(any("iOS-only" in e for e in source_errors(lambda f: rd(f) + "\nlet p = WCSession.default.isPaired\n")), "mutant: isPaired in watch code is rejected")
expect(any("outside #if" in e for e in source_errors(lambda f: rd(f).replace("#if os(iOS)", "#if true") if f == LINK else rd(f))), "mutant: unguarded iPhone-only member in the link file is rejected")
expect(any("transferFile" in e for e in source_errors(lambda f: rd(f).replace("transferFile", "x"))), "mutant: missing file transfer path is rejected")
expect(os.path.isfile(os.path.join(ROOT, "examples/watch-companion/Negative/watch_uses_ios_only.swift")), "the iOS-only negative source exists")
tests = rd("examples/shared-core/Tests/ShareCoreTests/CompanionMessageTests.swift")
expect(all(c in tests for c in ("testRejectsMalformedDictionaries", "testRejectsMalformedBytes", "testDataRoundTripIsStable")), "codec tests cover round trip and malformed input")

# 2. Bundles from synthetic Mach-O files (real ones: build.py).
SDK = {p: {"canonical": f"{p}27.0", "version": "27.0"} for p in ("iphoneos", "iphonesimulator", "watchos", "watchsimulator")}
n = [0]
def exe(plat, minos):
    n[0] += 1; f = os.path.join(T, f"bin{n[0]}"); open(f, "wb").write(make_macho(plat, (), ["@executable_path/Frameworks"], minos)); return f
def build(fam, mode, tag):
    ip, wp = FAMILIES[fam]; out = os.path.join(T, tag); os.makedirs(out); return assemble(bundle_spec(fam, mode, exe(ip, (17, 0)), exe(wp, (10, 0)), SDK), out)
bad = lambda p: [k for k, v in check(p).items() if not v]
try:
    for fam in FAMILIES:
        for mode in MODES:
            root = build(fam, mode, f"{fam}-{mode}"); ve = verify.bundle_errors(root, fam, mode)
            expect(not bad(root) and ve == [], f"{fam} {mode} bundle passes the 022 checker and the 036 assertions ({len(check(root))} checks) {bad(root)[:2]} {ve}")
            ipa = make_ipa(root, os.path.join(T, f"{fam}-{mode}.ipa")); expect(not [k for k, v in check_ipa(ipa).items() if not v] and verify.ipa_errors(ipa) == [], f"{fam} {mode} IPA holds Watch/ and passes")
            wi = plistlib.load(open(os.path.join(root, "Watch/CompanionWatch.app/Info.plist"), "rb"))
            expect(wi["WKApplication"] is True and wi["WKCompanionAppBundleIdentifier"] == IOS_ID and (wi.get("WKRunsIndependentlyOfCompanionApp") is True) == (mode == "independent"), f"{fam} {mode}: WKApplication, companion id, independent flag")
        def mut(label, mode, fn, want, who="verify"):
            d = os.path.join(T, f"mut-{fam}-{label}"); shutil.copytree(build(fam, mode, f"src-{fam}-{label}"), d + "/CompanionPhone.app", symlinks=True); fn(d + "/CompanionPhone.app")
            errs = verify.bundle_errors(d + "/CompanionPhone.app", fam, mode) if who == "verify" else bad(d + "/CompanionPhone.app")
            expect(any(want in e for e in errs), f"{fam} mutant: {label} is rejected ({want})")
        def plist(**kv):
            def f(app):
                p = f"{app}/Watch/CompanionWatch.app/Info.plist"; i = plistlib.load(open(p, "rb")); i.update(kv); plistlib.dump(i, open(p, "wb"), fmt=plistlib.FMT_BINARY)
            return f
        def move(src, dst):
            def f(app): os.makedirs(os.path.dirname(f"{app}/{dst}"), exist_ok=True); shutil.move(f"{app}/{src}", f"{app}/{dst}")
            return f
        mut("companion id mismatch", "companion", plist(WKCompanionAppBundleIdentifier="com.example.other"), "WKCompanionAppBundleIdentifier 'com.example.other' !=")
        mut("companion id mismatch (checker)", "companion", plist(WKCompanionAppBundleIdentifier="com.example.other"), "WKCompanionAppBundleIdentifier of the host", "check")
        mut("companion id mismatch, independent", "independent", plist(WKCompanionAppBundleIdentifier="com.example.other"), "WKCompanionAppBundleIdentifier 'com.example.other' !=")
        mut("WKApplication false", "companion", plist(WKApplication=False), "WKApplication is not true")
        mut("independent flag dropped", "independent", plist(WKRunsIndependentlyOfCompanionApp=False), "WKRunsIndependentlyOfCompanionApp is not true")
        mut("independent flag on a companion", "companion", plist(WKRunsIndependentlyOfCompanionApp=True), "must be absent")
        mut("watch-only key", "companion", plist(WKWatchOnly=True), "WKWatchOnly")
        mut("watch bundle id outside the iOS id", "companion", plist(CFBundleIdentifier="com.example.watch"), "is not under")
        mut("watch app in PlugIns", "companion", move("Watch/CompanionWatch.app", "PlugIns/CompanionWatch.app"), "outside Watch/")
        mut("watch app in PlugIns (checker)", "companion", move("Watch/CompanionWatch.app", "PlugIns/CompanionWatch.app"), "sits in", "check")
        mut("watch app at the root", "companion", move("Watch/CompanionWatch.app", "CompanionWatch.app"), "outside Watch/")
        mut("watch app in Frameworks", "companion", move("Watch/CompanionWatch.app", "Frameworks/CompanionWatch.app"), "sits in", "check")
        mut("second watch app", "companion", lambda app: shutil.copytree(f"{app}/Watch/CompanionWatch.app", f"{app}/Watch/Other.app"), "must hold exactly")
    # Mach-O platform, minos and sdk are asserted for both executables.
    ip, wp = FAMILIES["device"]; out = os.path.join(T, "macho"); os.makedirs(out)
    r = assemble(bundle_spec("device", "companion", exe("iphonesimulator", (17, 0)), exe(wp, (10, 0)), SDK), out)
    expect(any("iOS app: Mach-O platform" in e for e in verify.bundle_errors(r, "device", "companion")), "mutant: simulator Mach-O in a device iPhone app is rejected")
    r = assemble(bundle_spec("device", "companion", exe(ip, (17, 0)), exe(wp, (11, 0)), SDK), os.path.join(T, "macho2"))
    expect(any("watch app: Mach-O minos" in e for e in verify.bundle_errors(r, "device", "companion")), "mutant: wrong watch minos is rejected")
    r = assemble(bundle_spec("device", "companion", exe(ip, (17, 0)), exe(wp, (10, 0)), SDK), os.path.join(T, "macho3"))
    expect(verify.bundle_errors(r, "device", "companion") == [], "control: matching Mach-O passes")
finally:
    shutil.rmtree(T, ignore_errors=True)

# 3. Evidence record: committed source, the Linux codec run and every negative reproduced.
ev = json.load(open(os.path.join(ROOT, "docs/research/evidence/inix-036-evidence.json")))
cmds = {c["id"]: c for c in ev["commands"]}
expect(ev["source"]["dirty"] is False and ev["investigation_id"] == "INIX-036" and all(x["result"] == "pass" for x in ev["negative_tests"]), "evidence: committed source, INIX-036, all negative tests as expected")
expect(cmds["linux-swift-test"]["exit_code"] == 0 and len([c for c in ev["commands"] if c["id"].endswith("-app-link") and c["exit_code"] == 0]) in (5, 6), "evidence: Linux swift test passed and five or six slices linked (six before 10.INIX-942)")
NEG = {"neg-companion-id-mismatch", "neg-watch-app-in-plugins", "neg-watch-app-at-root", "neg-ios-only-watch-dev-arm64", "neg-codec-accepts-malformed"}
expect(NEG <= {x["id"] for x in ev["negative_tests"]}, "evidence: records the mismatched id, outside Watch/, iOS-only API and codec negatives")
sys.exit(1 if fails else print("selftest passed") or 0)
