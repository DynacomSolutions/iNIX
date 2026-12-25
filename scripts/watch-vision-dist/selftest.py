#!/usr/bin/env python3
"""Offline self-test for the watchOS and visionOS distribution rules (8.INIX-044): packages assembled from synthetic Mach-O files, throwaway fake_apple profiles, a negative per rule.
Signing needs rcodesign and linked binaries, so it lives in run.py; this test needs only python3 and openssl.   python3 -I scripts/watch-vision-dist/selftest.py"""
import datetime, json, os, plistlib, shutil, sys, tempfile, zipfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.dirname(os.path.dirname(HERE))
for d in ("", "../bundle", "../signing", "../watch-companion"): sys.path.insert(0, os.path.join(HERE, d))
import rules, signlib
sys.path.append(os.path.join(HERE, "../lib"))
import board_refs  # rows of TASKS.md by old or new id (scripts/lib/board_refs.py)
from common import make_macho
from assemble import assemble, make_ipa
from check import check
from specs import IOS_ID, WATCH_ID, bundle_spec
from fake_apple import FakeAppleService

T = tempfile.mkdtemp(prefix="inix044-", dir=os.environ.get("INIX_TEST_TMPDIR") or None); fails = []; n = [0]
def expect(c, m):
    print(("ok   " if c else "FAIL ") + m)
    if not c: fails.append(m)
def exe(plat, minos):
    n[0] += 1; f = os.path.join(T, f"bin{n[0]}"); open(f, "wb").write(make_macho(plat, (), ["@executable_path/Frameworks"], minos)); return f
SDK = {p: {"canonical": f"{p}27.0", "version": "27.0"} for p in ("iphoneos", "watchos", "xros")}
def build(variant, tag):
    out = os.path.join(T, tag); os.makedirs(out)
    if variant in ("watch-companion", "phone", "watch-independent"):
        return assemble(bundle_spec("device", "independent" if variant == "watch-independent" else "companion", exe("iphoneos", (17, 0)), exe("watchos", (10, 0)), SDK), out)
    p = "xros" if variant == "vision" else "watchos"
    return assemble(dict(kind="app", platform=p, name="Solo", bundle_id="uk.co.dynacom.inix.solo", min_os="2.0" if p == "xros" else "10.0", sdk=SDK[p], executable=exe(p, (2, 0) if p == "xros" else (10, 0)),
                         independent=p == "watchos"), out)
rd = lambda p: plistlib.load(open(p, "rb"))
def edit(path, **kv):
    i = rd(path); i.update(kv); [i.pop(k) for k, v in kv.items() if v is None]; plistlib.dump(i, open(path, "wb"), fmt=plistlib.FMT_BINARY)

def errs_of(variant, root):
    if variant == "phone": return rules.info_errors("phone", rd(root + "/Info.plist")) + rules.tree_errors(root, "phone")
    if variant in ("watch-companion", "watch-independent"):
        w = next(os.path.join(d, "Info.plist") for d, ns, _ in os.walk(root) if d.endswith("/CompanionWatch.app"))
        return rules.info_errors(variant, rd(w), IOS_ID) + rules.tree_errors(root, "phone") + rules.info_errors("phone", rd(root + "/Info.plist"))
    return rules.info_errors(variant, rd(root + "/Info.plist")) + rules.tree_errors(root, variant)
def mutant(variant, label, fn, want):
    r = build(variant, "m"); fn(r); e = errs_of(variant, r); shutil.rmtree(os.path.dirname(r))
    expect(any(want in x for x in e), f"{variant} negative: {label} -> {want}" + ("" if any(want in x for x in e) else f" (got {e})"))
W = lambda r: r + "/Watch/CompanionWatch.app/Info.plist"
try:
    # 1. Info.plist, layout and IPA rules: each variant passes, then one mutant per rule.
    for v in rules.VARIANTS:
        r = build(v, f"ok-{v}"); expect(errs_of(v, r) == [], f"{v} package fits the rules {errs_of(v, r)}")
        if v in ("phone", "vision", "watch-standalone"):
            ipa = make_ipa(r, os.path.join(T, f"{v}.ipa")); expect(rules.ipa_errors(ipa, v) == [], f"{v} IPA layout fits")
    expect(rd(build("watch-independent", "i") + "/Watch/CompanionWatch.app/Info.plist")["WKRunsIndependentlyOfCompanionApp"] is True, "independent bundle sets WKRunsIndependentlyOfCompanionApp")
    mutant("watch-companion", "wrong companion id", lambda r: edit(W(r), WKCompanionAppBundleIdentifier="com.example.other"), "WKCompanionAppBundleIdentifier")
    mutant("watch-independent", "wrong companion id although independent", lambda r: edit(W(r), WKCompanionAppBundleIdentifier="com.example.other"), "WKCompanionAppBundleIdentifier")
    mutant("watch-independent", "companion id dropped", lambda r: edit(W(r), WKCompanionAppBundleIdentifier=None), "WKCompanionAppBundleIdentifier")
    mutant("watch-companion", "WKApplication false", lambda r: edit(W(r), WKApplication=False), "WKApplication")
    mutant("watch-companion", "WKWatchOnly with a companion", lambda r: edit(W(r), WKWatchOnly=True), "WKWatchOnly")
    mutant("watch-companion", "independent flag on a companion app", lambda r: edit(W(r), WKRunsIndependentlyOfCompanionApp=True), "must be absent")
    mutant("watch-independent", "independent flag dropped", lambda r: edit(W(r), WKRunsIndependentlyOfCompanionApp=None), "WKRunsIndependentlyOfCompanionApp is not true")
    mutant("watch-companion", "watch id outside the phone id", lambda r: edit(W(r), CFBundleIdentifier="com.example.watch"), "is not under")
    mutant("watch-companion", "watch UIDeviceFamily [1]", lambda r: edit(W(r), UIDeviceFamily=[1]), "UIDeviceFamily")
    mutant("watch-companion", "watch platform name", lambda r: edit(W(r), DTPlatformName="iphoneos"), "DTPlatformName")
    mutant("watch-companion", "watch MinimumOSVersion missing", lambda r: edit(W(r), MinimumOSVersion=None), "MinimumOSVersion")
    mutant("watch-companion", "watch app in PlugIns", lambda r: (os.makedirs(r + "/PlugIns"), shutil.move(r + "/Watch/CompanionWatch.app", r + "/PlugIns/CompanionWatch.app")), "outside Watch/")
    mutant("watch-companion", "second watch app", lambda r: shutil.copytree(r + "/Watch/CompanionWatch.app", r + "/Watch/Other.app"), "exactly one")
    mutant("phone", "phone UIDeviceFamily without 1", lambda r: edit(r + "/Info.plist", UIDeviceFamily=[2]), "iPhone")
    mutant("phone", "phone app with WKApplication", lambda r: edit(r + "/Info.plist", WKApplication=True), "phone app carries")
    mutant("watch-standalone", "standalone names a companion", lambda r: edit(r + "/Info.plist", WKCompanionAppBundleIdentifier=IOS_ID), "names a companion")
    mutant("watch-standalone", "standalone neither independent nor watch-only", lambda r: edit(r + "/Info.plist", WKRunsIndependentlyOfCompanionApp=None), "neither")
    mutant("watch-standalone", "standalone WKApplication missing", lambda r: edit(r + "/Info.plist", WKApplication=None), "WKApplication")
    mutant("watch-standalone", "nested app in a standalone watch app", lambda r: shutil.copytree(r, r + "/Watch/X.app"), "nested app")
    mutant("vision", "vision UIDeviceFamily [1, 2]", lambda r: edit(r + "/Info.plist", UIDeviceFamily=[1, 2]), "[7]")
    mutant("vision", "vision platform name", lambda r: edit(r + "/Info.plist", DTPlatformName="iphoneos"), "DTPlatformName")
    mutant("vision", "vision app with WKApplication", lambda r: edit(r + "/Info.plist", WKApplication=True), "vision app carries")
    mutant("vision", "vision capabilities not names", lambda r: edit(r + "/Info.plist", UIRequiredDeviceCapabilities=[1]), "UIRequiredDeviceCapabilities")
    # IPA layout negatives.
    def zipped(tag, fn):
        src = os.path.join(T, tag + ".ipa"); z = zipfile.ZipFile(src, "w"); fn(z); z.close(); return src
    w = "Payload/CompanionPhone.app/Watch/CompanionWatch.app/Info.plist"
    expect(any("exactly one app" in x for x in rules.ipa_errors(zipped("a", lambda z: z.writestr("Payload/CompanionPhone.app/Info.plist", "x")), "phone")), "phone IPA negative: no Watch/ app")
    expect(any("exactly one .app" in x for x in rules.ipa_errors(zipped("b", lambda z: (z.writestr("Payload/A.app/Info.plist", "x"), z.writestr("Payload/B.app/Info.plist", "x"))), "vision")), "IPA negative: two apps in Payload/")
    expect(any("exactly one .app" in x for x in rules.ipa_errors(zipped("c", lambda z: (z.writestr("Payload/CompanionPhone.app/Info.plist", "x"), z.writestr("Payload/Watch/W.app/Info.plist", "x"))), "phone")), "IPA negative: Watch/ beside the phone app in Payload/")
    expect(any("nested app" in x for x in rules.ipa_errors(zipped("d", lambda z: (z.writestr("Payload/S.app/Info.plist", "x"), z.writestr("Payload/S.app/Watch/W.app/Info.plist", "x"))), "watch-standalone")), "standalone IPA negative: nested watch app")
    expect(any("exactly one app" in x for x in rules.ipa_errors(zipped("e", lambda z: (z.writestr("Payload/CompanionPhone.app/Info.plist", "x"), z.writestr("Payload/CompanionPhone.app/PlugIns/W.app/Info.plist", "x"))), "phone")), "phone IPA negative: watch app in PlugIns")

    # 2. Profiles with throwaway material: one profile per signed bundle, per variant.
    api = FakeAppleService(os.path.join(T, "ca")); api.register_device("UDID-PHONE", "phone"); api.register_device("UDID-WATCH", "watch")
    _, dev = api.new_identity("development"); _, dist = api.new_identity("distribution"); root = api.p("root.pem"); now = datetime.datetime.now(datetime.timezone.utc)
    pem = lambda p: open(p, "rb").read(); dec = lambda p: signlib.decode_profile(p, root)
    def prof(bid, kind, cert, **kw): return dec(api.download_profile(bid, kind, cert, ["UDID-PHONE", "UDID-WATCH"] if kind == "development" else None, **kw))
    def items(pp, pw, cert, other=None): return [("phone", IOS_ID, pp, pem(cert), {}), ("watch", WATCH_ID, pw, pem(cert), {})]
    pe = lambda items_, kind, **kw: rules.profile_errors(items_, kind, kw.get("now", now), signlib, kw.get("team"))
    expect(pe(items(prof(IOS_ID, "distribution", dist), prof(WATCH_ID, "distribution", dist), dist), "distribution") == [], "companion submission: one distribution profile per bundle, each covering its own id")
    expect(pe(items(prof(IOS_ID, "development", dev), prof(WATCH_ID, "development", dev), dev), "development") == [], "companion development: both profiles list the devices")
    expect(pe(items(prof("uk.co.dynacom.inix.*", "distribution", dist), prof("uk.co.dynacom.inix.*", "distribution", dist), dist), "distribution") == [], "one wildcard profile covers the phone app and the watch app")
    def neg(label, got, want): expect(any(want in x for x in got), f"profile negative: {label} -> {want}" + ("" if any(want in x for x in got) else f" (got {got})"))
    neg("watch app without a profile covering .watchkitapp", pe(items(prof(IOS_ID, "distribution", dist), prof(IOS_ID, "distribution", dist), dist), "distribution"), "watch: bundle id")
    neg("watch profile for another team", pe(items(prof(IOS_ID, "distribution", dist), prof(WATCH_ID, "distribution", dist, team="OTHERTEAM1"), dist), "distribution"), "watch:")
    neg("development profile submitted", pe(items(prof(IOS_ID, "development", dist), prof(WATCH_ID, "development", dist), dist), "distribution"), "device list")
    neg("distribution profile for a device install", pe(items(prof(IOS_ID, "distribution", dist), prof(WATCH_ID, "distribution", dist), dist), "development"), "lists no device")
    neg("get-task-allow in a distribution profile", pe(items(prof(IOS_ID, "distribution", dist, entitlements={"get-task-allow": True}), prof(WATCH_ID, "distribution", dist), dist), "distribution"), "get-task-allow")
    neg("development certificate for submission", pe(items(prof(IOS_ID, "distribution", dev), prof(WATCH_ID, "distribution", dev), dev), "distribution"), "not a distribution certificate")
    neg("expired watch profile", pe(items(prof(IOS_ID, "distribution", dist), prof(WATCH_ID, "distribution", dist, days=-1), dist), "distribution"), "expired")
    neg("profile for a certificate that did not sign", pe([("phone", IOS_ID, prof(IOS_ID, "distribution", dist), pem(dev), {})], "distribution"), "DeveloperCertificates")
    neg("entitlement the profile does not grant", pe([("phone", IOS_ID, prof(IOS_ID, "distribution", dist), pem(dist), {"com.apple.developer.healthkit": True})], "distribution"), "not granted")
    # Platform values of Apple's profiles (8.INIX-268): ['iOS', 'xrOS', 'visionOS'] fits a watch app and a visionOS app; a tvOS or macOS profile fits neither.
    ap = {"Platform": rules.APPLE_PROFILE_PLATFORM}
    expect(rules.platform_errors("watch", ap, "watch-companion") == [] and rules.platform_errors("watch", ap, "watch-standalone") == [] and rules.platform_errors("vision", ap, "vision") == [], "Apple's Platform list fits the watch app and the visionOS app")
    neg("tvOS profile on a watch app", rules.platform_errors("watch", {"Platform": ["tvOS"]}, "watch-companion"), "lists none of")
    neg("macOS profile on a visionOS app", rules.platform_errors("vision", {"Platform": ["macOS"]}, "vision"), "lists none of")
    neg("iOS-only profile on a visionOS app", rules.platform_errors("vision", {"Platform": ["iOS"]}, "vision"), "lists none of")
    # Teams: the watch profile and certificate come from another team.
    api2 = FakeAppleService(os.path.join(T, "ca2")); api2.TEAM = "OTHERTEAM1"; _, dist2 = api2.new_identity("distribution"); pw2 = signlib.decode_profile(api2.download_profile(WATCH_ID, "distribution", dist2), api2.p("root.pem"))
    neg("bundles signed by different teams", pe([("phone", IOS_ID, prof(IOS_ID, "distribution", dist), pem(dist), {}), ("watch", WATCH_ID, pw2, pem(dist2), {})], "distribution"), "different teams")
    neg("watch profile from another team than the one expected", pe(items(prof(IOS_ID, "distribution", dist), pw2, dist), "distribution", team="TESTTEAM01"), "watch:")
finally:
    shutil.rmtree(T, ignore_errors=True)

# 3. Committed results of run.py: every variant controlled, every case rejected, every gap owned by a TASKS.md row.
import re
r = json.load(open(os.path.join(ROOT, "docs/research/inix-044-results.json"))); rows = board_refs.load_optional(ROOT); v = r["variants"]
expect({"companion", "independent", "watch-standalone", "vision", "profiles"} <= set(v), "results: companion, independent, watch-only, visionOS and profile sections present")
expect(all(e["rules"] == "pass" and e["ipa"] == "pass" and e["cases"] and all(c["result"] == "rejected" for c in e["cases"]) for k, e in v.items() if k != "profiles"), "results: rules and IPA pass, every tamper case rejected")
expect(all(e["control"]["slices"] > 0 for k, e in v.items() if k in ("companion", "independent", "vision")), "results: signed control verified with the suite")
expect({"signing-order", "nested-other-identity", "nested-app-removed"} <= {c["class"] for c in v["companion"]["cases"]}, "results: nesting-order and nested-identity negatives ran for the companion pair")
expect(all(g["status"] == "gap" and board_refs.exists(rows, g["owner"]) for g in r["gaps"]) and {"8.INIX-266", "8.INIX-267"} <= {g["owner"] for g in r["gaps"]}, "results: every gap names an existing TASKS.md row")
expect(not re.search("\u2014|/home/|dynacom\\.dev", json.dumps(r)), "results: no em dash, local path or internal host")
sys.exit(1 if fails else print(f"selftest passed ({len(fails)} failures)") or 0)
