#!/usr/bin/env python3
"""INIX-086: compile public string catalogues with l10n.py and compare byte for byte with the Xcode-built apps released from the same commits.

  python3 -I compare_ground_truth.py DIR [--json]

DIR is the untrusted download directory (src-* catalogue sources, ipa-*/Payload/*.app and xse/vd macOS apps; layout in
docs/research/inix-086-xcstrings-compare.md). Nothing from DIR is committed. Exit 0 only if every file of every SAMPLES entry is equal.
"""
import glob, hashlib, json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import l10n

# (id, catalogue, built resources directory, table, output encoding, Xcode build recorded in the app's Info.plist, sdk)
SAMPLES = [
    ("xcstringseditor-0.9.1", "xse-src/Localizable.xcstrings", "xse/XCStringsEditor.app/Contents/Resources", "Localizable", "xml16", "15F31d (Xcode 15.4)", "macosx14.5"),
    ("visualdiffer-2.2.2-alpha.1", "vd-src/Localizable.xcstrings", "vd/VisualDiffer.app/Contents/Resources", "Localizable", "xml16", "17C529 (Xcode 26.3)", "macosx26.2"),
    ("swiss-knife-0.3.1", "src-sk/Localizable.xcstrings", "ipa-sk/Payload/SwissKnife.app", "Localizable", "binary", "17C52 (Xcode 26.2)", "iphoneos26.2"),
    ("swiss-knife-0.3.1-infoplist", "src-sk/InfoPlist.xcstrings", "ipa-sk/Payload/SwissKnife.app", "InfoPlist", "binary", "17C52 (Xcode 26.2)", "iphoneos26.2"),
    ("miniwatts-1.5.1", "src-mw/Localizable.xcstrings", "ipa-mw/Payload/MiniWatts.app", "Localizable", "binary", "17F113 (Xcode 26.6)", "iphoneos26.5"),
    ("miniwatts-1.5.1-widget", "src-mw/WidgetLocalizable.xcstrings", "ipa-mw/Payload/MiniWatts.app/PlugIns/WidgetExtension.appex", "Localizable", "binary", "17F113 (Xcode 26.6)", "iphoneos26.5"),
    ("tavattendance-pre-release", "src-tav/Localizable.xcstrings", "ipa-tav/Payload/TAVAttendance.app", "Localizable", "binary", "27A5218g (Xcode 27.0 beta)", "iphoneos27.0"),
    ("harbour-4.2.9", "src-hb/Localizable.xcstrings", "ipa-hb/Payload/Harbour.app", "Localizable", "binary", "17E202 (Xcode 26.4.1)", "iphoneos26.4"),
    ("eka2l1-continous", "src-ek/Localizable.xcstrings", "ipa-ek/Payload/EKA2L1.app", "Localizable", "binary", "17F113 (Xcode 26.6)", "iphoneos26.5"),
    ("asspp-4.2.1", "src-as/Localizable.xcstrings", "ipa-as/Payload/Asspp.app", "Localizable", "binary", "17F42 (Xcode 26.5)", "iphoneos26.5"),
    ("swift-radio-pro-4.0.0", "src-sr/Localizable.xcstrings", "ipa-sr/Payload/SwiftRadio.app", "Localizable", "binary", "17F113 (Xcode 26.6)", "iphoneos26.5"),
    ("ksign-beta", "src-ks/Localizable.xcstrings", "ipa-ks/Payload/Ksign.app", "Localizable", "binary", "17F42 (Xcode 26.5)", "iphoneos26.5"),
]
# Known difference: NOOP 8.2.0 (Xcode 16.4, 16F6) did not emit key = key for manual entries that only have other languages; Xcode 26.5 and 27.0 beta did.
KNOWN_DIFFERENT = [("noop-8.2.0", "src-np/Localizable.xcstrings", "ipa-np/Payload/NOOP.app", "Localizable", "binary", "16F6 (Xcode 16.4)", "iphoneos18.5")]

def compare(root, sample):
    sid, cat, res, table, enc, build, sdk = sample
    with tempfile.TemporaryDirectory() as d:
        mine = {os.path.relpath(w, d): w for w in l10n.write_catalogue(f"{root}/{cat}", d, table, enc)}
        real = {os.path.relpath(p, f"{root}/{res}") for p in glob.glob(f"{root}/{res}/*.lproj/{table}.str*")}
        files = {}
        for f in sorted(set(mine) | real):
            a = open(mine[f], "rb").read() if f in mine else None
            b = open(f"{root}/{res}/{f}", "rb").read() if f in real else None
            files[f] = {"equal": a == b and a is not None, "bytes": len(b or b""), "sha256": hashlib.sha256(b).hexdigest() if b else None}
        return {"id": sid, "xcode_build": build, "sdk": sdk, "catalogue_sha256": hashlib.sha256(open(f"{root}/{cat}", "rb").read()).hexdigest(), "files": files}

if __name__ == "__main__":
    root = sys.argv[1]; out = [compare(root, s) for s in SAMPLES + KNOWN_DIFFERENT]
    if "--json" in sys.argv: print(json.dumps(out, indent=1))
    else:
        for r in out: print(r["id"], r["xcode_build"], *[f"{f}={'equal' if v['equal'] else 'DIFFERENT'}" for f, v in r["files"].items()])
    sys.exit(0 if all(v["equal"] for r in out[:len(SAMPLES)] for v in r["files"].values()) else 1)
