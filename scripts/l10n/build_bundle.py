#!/usr/bin/env python3
"""INIX-020: build the iOS hello app with the INIX-007 harness (xtool, Xcode 27.0 SDK read-only), add l10n and privacy resources compiled by
l10n.py, assert the bundle and emit an evidence-v1 record.

  systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M \
    python3 -I scripts/l10n/build_bundle.py --downloads DIR --work DIR --repo REPO --compiler-rt-ios libclang_rt.ios.a --out docs/research/evidence/inix-020-evidence.json
--compiler-rt-ios is the iOS compiler-rt builtins archive built by scripts/compilerrt (INIX-090); the installed SDK does not ship it.
The Darwin SDK must already be installed for xtool (INIX-007); this script never installs or writes to it.
"""
import argparse, glob, hashlib, json, os, platform, plistlib, shutil, subprocess, sys, time, datetime, re

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sdk")); sys.path.insert(0, HERE)
from sdkextract import tree_hash  # noqa: E402
import l10n  # noqa: E402

utc = lambda t=None: datetime.datetime.fromtimestamp(t or time.time(), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

a = argparse.ArgumentParser()
for n in ("downloads", "work", "repo", "out", "compiler-rt-ios"): a.add_argument("--" + n, required=True)
a = a.parse_args()
DL, W, REPO = (os.path.abspath(x) for x in (a.downloads, a.work, a.repo))
XTOOL = f"{DL}/xtool-1.22.2/squashfs-root/usr/bin/xtool"; SWIFT = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04"
OBJDUMP = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin/llvm-objdump"
SDK = f"{DL}/xcode-27-cirrus/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk"
FX = f"{REPO}/examples/l10n-privacy"; LANGS = ["en", "fr", "ar", "ja"]
ENV = dict(os.environ, PATH=f"{SWIFT}/usr/bin:{os.environ['PATH']}"); ENV.pop("LD_LIBRARY_PATH", None)
shutil.rmtree(W, ignore_errors=True); os.makedirs(f"{W}/logs")
cmds, timings = [], {}
scrub = lambda s: s.replace(W, "$WORK").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")

def run(cid, argv, cwd=None, expect=0, timeout=3600, quiet=False):
    t0 = time.time(); started = utc(t0)
    p = subprocess.run(argv, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace", timeout=timeout)
    lines = [scrub(l) for l in (p.stdout + p.stderr).replace("\r", "\n").splitlines() if not re.match(r"^\[(Downloading|Installing|\d+ / \d+)", l)]
    log = f"{W}/logs/{cid}.log"; open(log, "w").write("\n".join(lines) + "\n")
    cmds.append({"id": cid, "argv": [scrub(x) for x in argv], "exit_code": p.returncode, "started_utc": started, "log_sha256": sha(log), "log_sanitised": True})
    timings[cid] = round(time.time() - t0, 1)
    ok = (p.returncode == 0) if expect == 0 else (p.returncode != 0)
    print(f"{cid}: exit {p.returncode} in {timings[cid]}s {'ok' if ok else 'UNEXPECTED'}", flush=True)
    if not ok: sys.exit(f"{cid} failed; see {log}")
    return p
T = lambda *x: ["python3", "-I", f"{HERE}/l10n.py", *x]

# 1 Build the app with the INIX-007 harness inputs.
APP_SRC = f"{HERE}/../ios-xtool/app"; P = f"{W}/proj"
shutil.copytree(APP_SRC, P)
shutil.copy(f"{FX}/src/Permissions.swift", f"{P}/Sources/Hello/Permissions.swift")
# The installed Swift SDK ships its own clang resource headers, so no host headers are borrowed (they redefine _Builtin_* modules).
# It ships no libclang_rt.ios.a, so link the INIX-090 builtins for __isPlatformVersionAtLeast.
rt = os.path.abspath(a.compiler_rt_ios); assert os.path.isfile(rt), rt
pkg = open(f"{P}/Package.swift").read(); old = '            name: "Hello"\n'; assert old in pkg
open(f"{P}/Package.swift", "w").write(pkg.replace(old, f'            name: "Hello",\n            linkerSettings: [.unsafeFlags({json.dumps(["-Xlinker", rt])})]\n'))
run("build-device", [XTOOL, "dev", "build", "--triple", "arm64-apple-ios"], cwd=P)
APP = f"{P}/xtool/Hello.app"; shutil.copytree(APP, f"{W}/Hello.app", symlinks=True); APP = f"{W}/Hello.app"

# 2 Compile and place resources.
for l in LANGS:
    os.makedirs(f"{APP}/{l}.lproj", exist_ok=True)
    for t in ("Localizable.strings", "InfoPlist.strings"):
        run(f"strings-{l}-{t.split('.')[0]}", T("strings", f"{FX}/legacy/{l}.lproj/{t}", f"{APP}/{l}.lproj/{t}", "--encoding", "binary"))
    run(f"stringsdict-{l}", T("stringsdict", f"{FX}/legacy/{l}.lproj/Localizable.stringsdict", "--locale", l, "--out", f"{APP}/{l}.lproj/Localizable.stringsdict"))
run("xcstrings-compile", T("xcstrings", f"{FX}/catalog/Localizable.xcstrings", APP, "--table", "Catalog"))
for l in LANGS:
    run(f"stringsdict-catalog-{l}", T("stringsdict", f"{APP}/{l}.lproj/Catalog.stringsdict", "--locale", l))
shutil.copy(f"{FX}/privacy/app.xcprivacy", f"{APP}/PrivacyInfo.xcprivacy")
os.makedirs(f"{APP}/Dep.bundle"); shutil.copy(f"{FX}/privacy/dep.xcprivacy", f"{APP}/Dep.bundle/PrivacyInfo.xcprivacy")
REPORT = f"{W}/privacy-report.plist"
run("privacy-aggregate", T("privacy", REPORT, f"{APP}/PrivacyInfo.xcprivacy", f"{APP}/Dep.bundle/PrivacyInfo.xcprivacy"))
ip = f"{APP}/Info.plist"; info = plistlib.load(open(ip, "rb")); fmt = plistlib.FMT_BINARY if open(ip, "rb").read(6) == b"bplist" else plistlib.FMT_XML
en_use = l10n.load_strings(f"{FX}/legacy/en.lproj/InfoPlist.strings")
info.update(CFBundleDevelopmentRegion="en", CFBundleLocalizations=LANGS, **en_use)
plistlib.dump(info, open(ip, "wb"), fmt=fmt)
run("usage-check", T("usage", ip, f"{FX}/src"))

# 3 Assertions on the real bundle, then negatives on copies.
AB = ["python3", "-I", f"{HERE}/assert_bundle.py"]; SRC = ["--src", f"{FX}/src"]
run("assert-bundle", AB + [APP, *SRC, "--report", REPORT])
run("verify-macho", ["python3", "-I", f"{HERE}/../ios-xtool/verify_app.py", APP, "--objdump", OBJDUMP, "--platform", "ios", "--minos", "17.0",
                     "--bundle-id", "uk.co.dynacom.inix.hello", "--supported-platform", "iPhoneOS"])
def mutant(name, fn):
    d = f"{W}/neg/{name}"; shutil.rmtree(d, ignore_errors=True); shutil.copytree(APP, d, symlinks=True); fn(d); return d
def edit_plist(p, fn):
    d = plistlib.load(open(p, "rb")); fn(d); plistlib.dump(d, open(p, "wb"))
neg = {}
d = f"{W}/neg/in"; os.makedirs(d)
sd = plistlib.load(open(f"{FX}/legacy/en.lproj/Localizable.stringsdict", "rb")); sd["file_count"]["files"]["several"] = "x"; plistlib.dump(sd, open(f"{d}/bad.stringsdict", "wb"))
cat = json.load(open(f"{FX}/catalog/Localizable.xcstrings")); cat["strings"]["items_count"]["localizations"]["en"]["variations"]["plural"]["several"] = {"stringUnit": {"state": "translated", "value": "x"}}
json.dump(cat, open(f"{d}/bad.xcstrings", "w"))
open(f"{d}/bad.xcprivacy", "wb").write(open(f"{FX}/privacy/app.xcprivacy", "rb").read()[:200])
open(f"{d}/bad.strings", "w").write('"a" = "b"\n')
pi = plistlib.load(open(f"{FX}/privacy/app.xcprivacy", "rb")); pi["NSPrivacyAccessedAPITypes"][0]["NSPrivacyAccessedAPITypeReasons"] = ["ZZZZ.9"]; plistlib.dump(pi, open(f"{d}/badreason.xcprivacy", "wb"))
nolocinfo = dict(info); del nolocinfo["NSLocationWhenInUseUsageDescription"]; plistlib.dump(nolocinfo, open(f"{d}/Info.plist", "wb"))
run("neg-stringsdict-bad-plural-key", T("stringsdict", f"{d}/bad.stringsdict", "--locale", "en"), expect=1)
run("neg-xcstrings-bad-plural-key", T("xcstrings", f"{d}/bad.xcstrings", f"{d}/out"), expect=1)
run("neg-strings-syntax", T("strings", f"{d}/bad.strings", f"{d}/out.strings"), expect=1)
run("neg-privacy-malformed", T("privacy", f"{d}/r.plist", f"{d}/bad.xcprivacy"), expect=1)
run("neg-privacy-bad-reason", T("privacy", f"{d}/r.plist", f"{d}/badreason.xcprivacy"), expect=1)
run("neg-usage-missing-description", T("usage", f"{d}/Info.plist", f"{FX}/src"), expect=1)
run("neg-bundle-missing-lproj", AB + [mutant("lproj", lambda m: shutil.rmtree(f"{m}/ar.lproj")), *SRC], expect=1)
run("neg-bundle-no-root-xcprivacy", AB + [mutant("root", lambda m: os.remove(f"{m}/PrivacyInfo.xcprivacy")), *SRC], expect=1)
run("neg-bundle-wrong-dev-region", AB + [mutant("region", lambda m: edit_plist(f"{m}/Info.plist", lambda i: i.update(CFBundleDevelopmentRegion="fr"))), *SRC], expect=1)
run("neg-bundle-text-strings-when-binary", AB + [mutant("text", lambda m: open(f"{m}/fr.lproj/Localizable.strings", "wb").write(l10n.dump_strings(l10n.load_strings(f"{m}/fr.lproj/Localizable.strings"), "UTF-8"))), *SRC], expect=1)
run("neg-bundle-missing-usage-key", AB + [mutant("usage", lambda m: edit_plist(f"{m}/Info.plist", lambda i: i.pop("NSCameraUsageDescription"))), *SRC], expect=1)
run("neg-bundle-dropped-plural-form", AB + [mutant("plural", lambda m: edit_plist(f"{m}/ar.lproj/Catalog.stringsdict", lambda s: s["items_count"]["value"].pop("few"))), *SRC], expect=1)

# 4 Evidence.
rel = lambda p: os.path.relpath(p, W)
files = sorted(p for p in glob.glob(f"{APP}/**", recursive=True) if os.path.isfile(p) and (".lproj/" in p or "PrivacyInfo" in p or p.endswith("Info.plist")))
outputs = [{"id": "app-exe", "path": rel(f"{APP}/Hello"), "sha256": sha(f"{APP}/Hello")}] + [{"id": "res-" + rel(p).replace("/", "-"), "path": rel(p), "sha256": sha(p)} for p in files]
outputs.append({"id": "privacy-report", "path": rel(REPORT), "sha256": sha(REPORT)})
res = [o["id"] for o in outputs if o["id"].startswith("res-")]
cids = lambda *pre: [c["id"] for c in cmds if c["id"].startswith(pre)]
inputs = [{"id": "iphoneos-sdk-27.0-settings", "kind": "sdk", "sha256": sha(f"{SDK}/SDKSettings.json"), "produced_on": "linux-x86_64",
           "provenance": {"origin": "SDKSettings.json of the Xcode 27.0 iPhoneOS SDK extracted from the third-party Cirrus Labs tart image (docs/research/inix-006-sdk-extraction.md); only this file is hashed here, the SDK was used read-only through the installed xtool Swift SDK", "retrieved_utc": utc(os.path.getmtime(f"{SDK}/SDKSettings.json")), "authenticated": False}},
          {"id": "l10n-privacy-fixtures", "kind": "fixture", "sha256": tree_hash(FX)[0], "produced_on": "linux-x86_64",
           "provenance": {"origin": "examples/l10n-privacy in this repository", "retrieved_utc": utc(), "authenticated": False}},
          {"id": "l10n-tools", "kind": "source", "sha256": tree_hash(HERE)[0], "produced_on": "linux-x86_64",
           "provenance": {"origin": "scripts/l10n in this repository", "retrieved_utc": utc(), "authenticated": False}}]
first = lambda argv: (subprocess.run(argv, capture_output=True, text=True, env=ENV).stdout or "?").splitlines()[0].strip()
tools = [{"name": n, "version": v, "sha256": sha(os.path.realpath(p))} for n, v, p in (
    ("xtool", first([XTOOL, "--version"]), XTOOL), ("swiftc", first([f"{SWIFT}/usr/bin/swiftc", "--version"]), f"{SWIFT}/usr/bin/swiftc"),
    ("llvm-objdump", first([OBJDUMP, "--version"]), OBJDUMP), ("python3", first(["python3", "--version"]), shutil.which("python3")))]
git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
stage = lambda s, c, o, r=None: dict({"status": s, "command_ids": c, "output_ids": o}, **({"reason": r} if r else {}))
negs = [("neg-stringsdict-bad-plural-key", "resource_processing", "A stringsdict plural dictionary with the key 'several' must be rejected", "invalid plural key"),
        ("neg-xcstrings-bad-plural-key", "resource_processing", "A catalogue plural variation with the key 'several' must be rejected", "invalid plural key"),
        ("neg-strings-syntax", "resource_processing", "A .strings entry without the closing semicolon must be rejected", "parse error"),
        ("neg-privacy-malformed", "resource_processing", "A truncated xcprivacy file must be rejected", "not a property list"),
        ("neg-privacy-bad-reason", "resource_processing", "A required-reason code that does not belong to the API category must be rejected", "reason not valid for category"),
        ("neg-usage-missing-description", "resource_processing", "Info.plist without NSLocationWhenInUseUsageDescription while CLLocationManager is used must be rejected", "usage description missing"),
        ("neg-bundle-missing-lproj", "packaging", "A bundle whose ar.lproj is missing but still listed in CFBundleLocalizations must be rejected", "CFBundleLocalizations mismatch"),
        ("neg-bundle-no-root-xcprivacy", "packaging", "A bundle without PrivacyInfo.xcprivacy at its root must be rejected", "root manifest missing"),
        ("neg-bundle-wrong-dev-region", "packaging", "A wrong CFBundleDevelopmentRegion must be rejected", "development region mismatch"),
        ("neg-bundle-text-strings-when-binary", "packaging", "A text-encoded .strings file where STRINGS_FILE_OUTPUT_ENCODING is binary must be rejected", "not bplist00"),
        ("neg-bundle-missing-usage-key", "packaging", "A bundle Info.plist missing NSCameraUsageDescription must be rejected", "usage description missing"),
        ("neg-bundle-dropped-plural-form", "packaging", "An Arabic plural dictionary missing the 'few' form must be rejected", "CLDR category without a form")]
res_cmds = cids("strings-", "stringsdict-", "xcstrings-", "privacy-aggregate", "usage-check")
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-020", "created_utc": utc(),
      "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain"))},
      "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {"source_inspection": stage("not_run", [], [], "see docs/research/inix-020-l10n-privacy.md for the cited documentation; no source reading was automated"),
                 "compile": stage("pass", ["build-device"], ["app-exe"]),
                 "link": stage("pass", ["build-device", "verify-macho"], ["app-exe"]),
                 "resource_processing": stage("pass", res_cmds, res, "Output of scripts/l10n/l10n.py, a Linux re-implementation; not compared with real xcstringstool, copystrings or Xcode output (none available), so byte equality with Xcode is unverified"),
                 "packaging": stage("pass", ["assert-bundle", "verify-macho"], res + ["app-exe"], "layout and plist assertions on an unsigned bundle"),
                 "signing": stage("not_run", [], [], "unsigned bundle"),
                 "runtime": stage("unverified", [], [], "no device or simulator; whether iOS resolves the plural, device and RTL strings from this bundle is not tested"),
                 "distribution": stage("unverified", [], [], "no distribution identity; App Store Connect privacy-manifest validation not run")},
      "negative_tests": [{"id": c, "stage": s, "description": d, "command_id": c, "expected_failure": e, "result": "pass"} for c, s, d, e in negs],
      "coverage": [{"csv_id": c, "platform": "iOS", "assertion": "package", "result": "pass"} for c in ("l10n-xcstrings", "l10n-stringsdict", "privacy-manifest")]
                  + [{"csv_id": c, "platform": "iOS", "assertion": "runtime", "result": "unverified"} for c in ("l10n-xcstrings", "l10n-stringsdict", "privacy-manifest")],
      "conclusion": {"result": "partial", "statement": "On x86-64 Linux, scripts/l10n compiled a string catalogue (plural and device variations in en, fr, ar, ja) to per-locale binary .strings and .stringsdict, converted and validated hand-written .strings, .stringsdict and InfoPlist.strings, aggregated two PrivacyInfo.xcprivacy files and placed everything in an unsigned iOS hello app built by xtool against the Xcode 27.0 SDK; bundle assertions and 12 negative tests behave as expected. Not shown: equality with real Xcode output (xcstringstool/copystrings shapes marked GUESS in the research note), runtime string resolution, App Store privacy validation."}}
json.dump(ev, open(a.out, "w"), indent=1); open(a.out, "a").write("\n")
json.dump(timings, open(f"{W}/timings.json", "w"), indent=1)
import jsonschema
jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("evidence valid against evidence-v1")
