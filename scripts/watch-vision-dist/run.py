#!/usr/bin/env python3
"""Sign and check the watchOS and visionOS distribution variants on Linux (8.INIX-044). Needs rcodesign, openssl and the bundles that 7.INIX-036 and 7.INIX-037 build.

  python3 -I run.py --rcodesign BIN --companion-work DIR --vision-work DIR --work DIR --out RESULTS.json

Per variant (companion, independent companion, watchOS-only, visionOS) with a throwaway distribution identity from fake_apple.py: the rules of rules.py on the bundle and its IPA,
nested signing with scripts/signing/suite.py (watch app first, iPhone app last), the suite's control and tamper cases, a nesting-order negative of its own (the phone app signed over an unsigned watch app), and the profile
set for the companion variants. Nothing is installed, uploaded or run; the gaps are listed in the results and in TASKS.md.
"""
import argparse, datetime, glob, json, os, plistlib, shutil, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
for d in ("", "../bundle", "../signing", "../watch-companion"): sys.path.insert(0, os.path.join(HERE, d))
import rules, signlib, suite
from adhoc import Reject
from assemble import assemble, make_ipa
import importlib.util
_spec = importlib.util.spec_from_file_location("bundle_check", os.path.join(HERE, "../bundle/check.py")); _bc = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_bc)  # suite.py already imported signing/check.py as `check`
check, check_ipa = _bc.check, _bc.check_ipa
from fake_apple import FakeAppleService
from specs import IOS_ID, WATCH_ID

GAPS = [
    {"id": "app-store-connect-validation", "status": "gap", "owner": "8.INIX-266", "what": "8.INIX-266 validated the companion, visionOS and legacy watch-only IPAs with altool; the standalone watchOS-only IPA has no validation path without an upload (altool has no watchOS platform, 8.INIX-424)"},
    {"id": "device-install", "status": "gap", "owner": "8.INIX-267", "what": "installation on a physical Apple Watch, a paired iPhone and an Apple Vision Pro (8.INIX-267 installed and launched on simulators; the visionOS launch hits the VM SurfBoard limit)"},
    {"id": "codesign-verify", "status": "gap", "owner": "8.INIX-253", "what": "Apple's codesign --verify --deep --strict on the nested signatures"},
    {"id": "embedded-profile-seal", "status": "gap", "owner": "8.INIX-255", "what": "embedded.mobileprovision sealed into the signed bundles and the signed entitlements compared with it"},
]
TARGET = {"phone": "ios", "vision": "visionos", "watch-standalone": "watchos"}


def identity(work, kind):
    """A throwaway identity of this kind (development or distribution), built as suite.make_identity builds its own."""
    f = FakeAppleService(os.path.join(work, "ca")); n, cert = f.new_identity(kind); pw = os.path.join(work, "pw"); open(pw, "w").write("throwaway"); p12 = os.path.join(work, "id.p12")
    subprocess.run(["openssl", "pkcs12", "-export", "-inkey", f.p(n + ".key"), "-in", cert, "-out", p12, "-passout", "pass:throwaway", "-certpbe", "PBE-SHA1-3DES", "-keypbe", "PBE-SHA1-3DES", "-macalg", "sha1"], check=True, capture_output=True)
    chain = os.path.join(work, "wwdr.der"); subprocess.run(["openssl", "x509", "-in", f.p("wwdr.pem"), "-outform", "DER", "-out", chain], check=True)
    return {"p12": p12, "pw": pw, "chain": chain, "root": f.p("root.pem"), "api": f, "fake": f, "wwdr": f.p("wwdr.pem"), "cert": cert}  # "fake" and "wwdr": suite.make_profile and suite.check_profile read them


def find(pattern):
    hits = sorted(glob.glob(pattern, recursive=True))
    if not hits: sys.exit(f"missing input {pattern}")
    return hits[0]


def run_variant(a, name, app, variant, ident, res):
    rc = a.rcodesign; w = os.path.join(a.work, name); shutil.rmtree(w, ignore_errors=True); os.makedirs(w); signed = os.path.join(w, "signed", os.path.basename(app)); shutil.copytree(app, signed, symlinks=True)
    info = lambda p: plistlib.load(open(os.path.join(p, "Info.plist"), "rb"))
    wv = "watch-independent" if "independent" in name else "watch-companion"
    errs = rules.info_errors(variant, info(signed)) + rules.tree_errors(signed, variant) + (rules.info_errors(wv, info(os.path.join(signed, "Watch/CompanionWatch.app")), IOS_ID) if variant == "phone" else [])
    bad = [k for k, v in check(signed).items() if not v]
    if errs or bad: sys.exit(f"{name}: unsigned bundle breaks rules {errs} {bad[:3]}")
    suite.sign_tree(rc, TARGET[variant], signed, "identity", ident, w)
    rep = suite.verify_app(rc, TARGET[variant], signed, "identity", ident["root"], w, ident)
    ipa = make_ipa(signed, os.path.join(w, name + ".ipa")); ie = rules.ipa_errors(ipa, variant); ib = [k for k, v in check_ipa(ipa).items() if not v]
    if ie or ib: sys.exit(f"{name}: signed IPA breaks rules {ie} {ib[:3]}")
    ent = {"rules": "pass", "control": rep, "ipa": "pass", "cases": []}
    def tamper(cls, nm, fn, tokens):
        d = os.path.join(w, "t-" + nm); shutil.copytree(signed, d, symlinks=True); fn(d)
        try: suite.verify_app(rc, TARGET[variant], d, "identity", ident["root"], w, ident)
        except Reject as e:
            if not any(t in str(e) for t in tokens): sys.exit(f"{name}/{nm}: rejected for another reason: {e}")
            ent["cases"].append({"class": cls, "name": nm, "result": "rejected", "reason": " ".join(str(e).replace(a.work, "$WORK").split())[:160]}); shutil.rmtree(d); return
        sys.exit(f"{name}/{nm}: tampered bundle accepted")
    for cls, nm, fn, tokens in suite.cases(signed, TARGET[variant], "identity"): tamper(cls, nm, lambda d, fn=fn: fn(d, rc, ident, w), tokens)
    if variant == "phone":  # nesting order: the watch app is signed before the iPhone app seals it
        sign = lambda d, rel: subprocess.run(suite.sign_args(rc, "ios", "identity", ".app", ident, w, name="o") + [os.path.join(d, rel)], check=True, capture_output=True)
        def unsigned_watch(d):  # only the phone app is signed: start again from the unsigned bundle
            shutil.rmtree(d); shutil.copytree(app, d, symlinks=True); suite.embed_profile(d, suite.items(d), suite.make_profile(ident, TARGET[variant])); sign(d, "")
        tamper("signing-order", "watch-app-left-unsigned", unsigned_watch, ["nested", "sealed", "signature", "no code"])
        tamper("signing-order", "watch-app-resigned-after-phone-app", lambda d: (time.sleep(2), sign(d, "Watch/CompanionWatch.app")), ["sealed file changed", "nested"])  # a new CMS signing time changes the sealed executable
    res[name] = ent
    print(f"{name}: control ok ({rep['items']} items, {rep['slices']} slices), rules and IPA pass, {len(ent['cases'])} tamper cases rejected", flush=True)


def profile_section(dist, dev, ids, res, now):
    """Profiles for the bundle ids of the companion variants, one per signed bundle, on both the submission and the device path."""
    pem = lambda p: open(p, "rb").read()
    dev["api"].register_device("UDID-PHONE", "phone"); dev["api"].register_device("UDID-WATCH", "watch")
    def prof(i, bid, kind):
        api = i["api"]; return signlib.decode_profile(api.download_profile(bid, kind, i["cert"], ["UDID-PHONE", "UDID-WATCH"] if kind == "development" else None), api.p("root.pem"))
    out = {}
    for k, kind, i in (("companion-distribution", "distribution", dist), ("companion-development", "development", dev)):
        e = rules.profile_errors([(l, b, prof(i, b, kind), pem(i["cert"]), {}) for l, b in zip(("phone", "watch"), ids)], kind, now, signlib)
        if e: sys.exit(f"profile set {k}: {e}")
        out[k] = {"result": "pass"}
    p0 = prof(dist, ids[0], "distribution")  # exact profile of the phone app only: it cannot cover the .watchkitapp id
    neg = rules.profile_errors([(l, b, p0, pem(dist["cert"]), {}) for l, b in zip(("phone", "watch"), ids)], "distribution", now, signlib)
    if not any(x.startswith("watch:") for x in neg): sys.exit("a watch app covered only by the phone's exact profile was accepted")
    out["negative-watch-not-covered"] = {"result": "rejected", "reason": neg[0][:120]}; res["profiles"] = out; print("profiles: submission and development sets pass, uncovered watch app rejected")


def main():
    ap = argparse.ArgumentParser()
    for n in ("rcodesign", "companion-work", "vision-work", "work", "out"): ap.add_argument("--" + n, required=True)
    a = ap.parse_args(); a.work = os.path.abspath(a.work); os.makedirs(a.work, exist_ok=True)
    dist = identity(os.path.join(a.work, "dist"), "distribution"); dev = identity(os.path.join(a.work, "dev"), "development"); dist["other"] = identity(os.path.join(a.work, "other"), "distribution"); now = datetime.datetime.now(datetime.timezone.utc)
    res = {"rcodesign": subprocess.run([a.rcodesign, "--version"], capture_output=True, text=True).stdout.strip(), "openssl": subprocess.run(["openssl", "version"], capture_output=True, text=True).stdout.strip(), "gaps": GAPS, "variants": {}}
    cw = a.companion_work
    run_variant(a, "companion", find(f"{cw}/bundles/device-companion/CompanionPhone.app"), "phone", dist, res["variants"])
    run_variant(a, "independent", find(f"{cw}/bundles/device-independent/CompanionPhone.app"), "phone", dist, res["variants"])
    solo = assemble(dict(kind="app", platform="watchos", name="Solo", bundle_id="uk.co.dynacom.inix.solo", min_os="26.0", independent=True, sdk={"canonical": "watchos27.0", "version": "27.0"},
                         executable=find(f"{cw}/out/watch-dev-arm64/CompanionWatch")), os.path.join(a.work, "solo-src"))
    run_variant(a, "watch-standalone", solo, "watch-standalone", dist, res["variants"])
    run_variant(a, "vision", find(f"{a.vision_work}/out/device/*.app"), "vision", dist, res["variants"])
    profile_section(dist, dev, (IOS_ID, WATCH_ID), res["variants"], now)
    json.dump(res, open(a.out, "w"), indent=1, sort_keys=True); open(a.out, "a").write("\n")


if __name__ == "__main__": main()
