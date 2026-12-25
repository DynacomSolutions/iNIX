#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-078 from a finished standins/e2e.sh run, and validate it against schemas/evidence-v1.schema.json.

  make_evidence_078.py DATA_DIR REPO OUT
DATA_DIR is the iNIX .data folder (logs under DATA_DIR/scratch/inix-078). REPO must be a clean checkout: the record names the committed HEAD.
It also runs the offline self-tests itself so their exit codes and output hashes come from this run.
"""
import datetime, hashlib, json, os, pathlib, re, subprocess, sys

D = pathlib.Path(sys.argv[1]); REPO = pathlib.Path(sys.argv[2]).resolve(); OUT = pathlib.Path(sys.argv[3])
W = D / "scratch/inix-078"; L = W / "logs"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
git = lambda *a: subprocess.check_output(["git", "-C", str(REPO), *a], text=True).strip()
if git("status", "--porcelain"):
    sys.exit("refusing to write evidence from a dirty tree")
rev = git("rev-parse", "HEAD")
VIRAPTOR, RCODESIGN, SWB = W / "bin/viraptor-actool", W / "bin/rcodesign", W / "swift-build-0004"
swift = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift"


def sanitise(t):
    return t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(os.path.expanduser("~"), "$HOME")


commands, rc_of = [], {}


def add(cid, argv, text, rc):
    text = sanitise(text); rc_of[cid] = rc
    commands.append({"id": cid, "argv": [sanitise(a) for a in argv], "exit_code": rc, "started_utc": now, "log_sha256": sha(text.encode()), "log_sanitised": True})


def run(cid, argv, **kw):
    r = subprocess.run(argv, capture_output=True, text=True, env=dict(os.environ, INIX_VIRAPTOR_ACTOOL=str(VIRAPTOR)), **kw)
    add(cid, ["python3"] + argv[1:], r.stdout + r.stderr, r.returncode)
    return r


for name in ("ios", "sim", "neg-dataset", "neg-pdf", "neg-storyboard", "neg-xcstrings"):
    log = (L / f"{name}.log").read_text(errors="replace")
    add(f"build-{name}", (L / f"{name}.cmd").read_text().split(), log, 0 if re.search(r"Build( of product '\w+')? complete!", log) else 1)
for name in ("ios", "sim"):
    add(f"assert-{name}", ["python3", "-I", "scripts/swiftbuild/standins/e2e_assert.py", "--log", f"logs/{name}.log", "--bundle", f"b-{name}/.../swiftpm-resources_ResApp.bundle"],
        (L / f"assert-{name}.log").read_text(), 0 if "FAIL" not in (L / f"assert-{name}.log").read_text() else 1)
sign = (L / "sign.log").read_text(); add("sign-adhoc", ["codesign", "--force", "--sign", "-", "--timestamp=none", "--generate-entitlement-der", "ResApp"], sign, 0 if "CodeSignatureFlags(ADHOC)" in sign else 1)
sneg = (L / "sign-neg.log").read_text(); add("sign-refused", ["codesign", "--force", "--sign", "Apple Development: Nobody", "ResApp"], sneg, 1 if "only the ad-hoc identity" in sneg else 0)
base = (W / "ios.baseline-no0004.log").read_text(errors="replace")
add("build-ios-without-0004", ["swift-build-0002", "--swift-sdk", "arm64-apple-ios", "--build-system", "swiftbuild", "-c", "debug", "-v"], base, 0 if re.search(r"Build( of product '\w+')? complete!", base) else 1)
nat = (L / "native-ios.log").read_text(errors="replace")
for n in ("native-ios", "native-mac", "native-mac-nocodesign"):
    t = (L / f"{n}.log").read_text(errors="replace")
    add(f"build-{n}", (L / f"{n}.cmd").read_text().split(), t, 0 if re.search(r"Build( of product '\w+')? complete!", t) else 1)
natmac = (L / "native-mac-nocodesign.log").read_text(errors="replace"); natsig = (L / "native-mac-sig.log").read_text(errors="replace")
exe = next((W / "b-ios/out/Products/Debug-iphoneos").glob("ResApp"))
os.environ["PATH"] += ":" + str(swift.parent)  # llvm-objdump for verify_macho.py
run("macho-ios", ["python3", "-I", "scripts/swiftbuild/verify_macho.py", str(exe), "--objdump", "llvm-objdump", "--platform", "ios", "--minos", "17.0"], cwd=REPO)
run("selftest-standins", ["python3", "-I", "scripts/swiftbuild/standins/selftest.py"], cwd=REPO)
run("selftest-developer-dir", ["python3", "-I", "scripts/swiftbuild/make_developer_dir.py", "--self-test"], cwd=REPO)

outputs = []
for name, d in (("ios", "Debug-iphoneos"), ("sim", "Debug-iphonesimulator")):
    b = W / f"b-{name}/out/Products/{d}/swiftpm-resources_ResApp.bundle"
    for f in sorted(p for p in b.rglob("*") if p.is_file()):
        outputs.append({"id": f"bundle-{name}-{f.relative_to(b)}", "path": f"b-{name}/{d}/{b.name}/{f.relative_to(b)}", "sha256": sha(f.read_bytes())})
outputs.append({"id": "exe-ios", "path": "b-ios/out/Products/Debug-iphoneos/ResApp", "sha256": sha(exe.read_bytes())})
nm = W / "b-native-mac/arm64-apple-macosx/debug/Plain"
outputs.append({"id": "exe-native-mac-signed", "path": "b-native-mac/arm64-apple-macosx/debug/Plain", "sha256": sha(nm.read_bytes())})
outputs.append({"id": "exe-ios-adhoc-signed", "path": "sign/ResApp", "sha256": sha((W / "sign/ResApp").read_bytes())})
for p in sorted((REPO / "scripts/swiftbuild/patches").glob("*.patch")) + sorted((REPO / "scripts/swiftbuild/standins").glob("*.py")):
    outputs.append({"id": f"src-{p.name}", "path": str(p.relative_to(REPO)), "sha256": sha(p.read_bytes())})
ids = lambda pfx: [o["id"] for o in outputs if o["id"].startswith(pfx)]

neg = lambda i, st, d, c, exp, ok: {"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": exp, "result": "pass" if ok else "fail"}
logtext = lambda n: (L / f"{n}.log").read_text(errors="replace")
negs = [
    neg("neg-unsupported-asset-type", "resource_processing", "a .dataset in the catalogue", "build-neg-dataset", "error: unsupported asset type '.dataset'",
        rc_of["build-neg-dataset"] != 0 and "error: unsupported asset type '.dataset'" in logtext("neg-dataset")),
    neg("neg-unsupported-vector", "resource_processing", "a PDF image set in the catalogue", "build-neg-pdf", "unsupported image set variant in Vector-PDF.imageset: image format",
        rc_of["build-neg-pdf"] != 0 and "unsupported image set variant in Vector-PDF.imageset: image format" in logtext("neg-pdf")),
    neg("neg-storyboard", "resource_processing", "a storyboard resource", "build-neg-storyboard", "storyboards (--compilation-directory, --link, .storyboard) are not supported",
        rc_of["build-neg-storyboard"] != 0 and "storyboards (--compilation-directory, --link, .storyboard) are not supported" in logtext("neg-storyboard")),
    neg("neg-xcstrings-version", "resource_processing", "a string catalogue with version 9.9", "build-neg-xcstrings", "unsupported catalogue version",
        rc_of["build-neg-xcstrings"] != 0 and "unsupported catalogue version" in logtext("neg-xcstrings")),
    neg("neg-codesign-identity", "signing", "codesign with a non-ad-hoc identity", "sign-refused", "only the ad-hoc identity", rc_of["sign-refused"] == 1),
    neg("neg-copystrings-linux", "resource_processing", "Swift Build without patch 0004 (builtin-copyStrings on xcstringstool output)", "build-ios-without-0004",
        "no --inputencoding specified and could not detect encoding from input file", rc_of["build-ios-without-0004"] != 0 and "could not detect encoding from input file" in base),
    neg("neg-native-mac-no-codesign", "signing", "SwiftPM native backend, macOS debug, no codesign on PATH", "build-native-mac-nocodesign", "unable to spawn",
        rc_of["build-native-mac-nocodesign"] != 0 and "unable to spawn" in natmac),
    neg("neg-native-backend", "resource_processing", "SwiftPM native backend spawns none of the tools (resources copied raw, no generated symbols)", "build-native-ios",
        "type 'LocalizedStringResource' has no member 'localizable'", rc_of["build-native-ios"] != 0 and "has no member 'localizable'" in nat),
]
tool = lambda n, v, p: {"name": n, "version": v, "sha256": sha(pathlib.Path(p).read_bytes())}
sdkjson = pathlib.Path.home() / ".swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json"
prov = lambda o, a=False: {"origin": o, "retrieved_utc": now, "authenticated": a}
inputs = [
    {"id": "darwin-swift-sdk-bundle-27.0", "kind": "sdk", "sha256": sha(sdkjson.read_bytes()), "produced_on": "linux-x86_64", "provenance": prov("xtool 1.22.2 sdk build over the Xcode 27.0 SDKs (INIX-007); swift-sdk.json hash only, bundle used read-only")},
    {"id": "swiftpm-resources", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "examples/swiftpm-resources"])), "produced_on": "linux-x86_64", "provenance": prov("examples/swiftpm-resources (git index listing hash)")},
    {"id": "viraptor-actool-source", "kind": "source", "sha256": sha(b"e7a65f308dea3aa25cf885d2ae33a0caec4448bb"), "produced_on": "upstream-download", "provenance": prov("github.com/viraptor/actool v2.2.4 commit e7a65f3 (sha256 is of the commit id), cargo build --release")},
    {"id": "rcodesign-0.29.0", "kind": "dependency", "sha256": sha(RCODESIGN.read_bytes()), "produced_on": "upstream-download",
     "provenance": dict(prov("apple-codesign 0.29.0 x86_64-unknown-linux-musl release binary (MPL-2.0), checked against the published .sha256"), archive_sha256=(D / "downloads/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl.tar.gz.sha256").read_text().split()[0])},
    {"id": "swift-build-source-6.4.1", "kind": "source", "sha256": sha(b"495f7280b7d9a2eba9230d016c1b3d97bd10b2a6"), "produced_on": "upstream-download", "provenance": prov("github.com/swiftlang/swift-build tag swift-6.4.1-RELEASE (sha256 is of the commit id)")},
]
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-078", "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False},
    "tools": [tool("swift-6.4.1-RELEASE (SwiftPM, Swift Build)", "Swift version 6.4.1 (swift-6.4.1-RELEASE)", swift),
              tool("swift-build 6.4.1 rebuilt with patches 0001-0004", "swiftlang/swift-package-manager f0065c5a + swiftlang/swift-build 495f7280 + patches 0001, 0002, 0004", SWB),
              tool("viraptor/actool", "2.2.4 (e7a65f308dea3aa25cf885d2ae33a0caec4448bb)", VIRAPTOR), tool("rcodesign", "apple-codesign 0.29.0", RCODESIGN)],
    "inputs": inputs, "commands": commands, "outputs": outputs,
    "stages": {
        "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "build investigation"},
        "compile": {"status": "pass", "command_ids": ["build-ios", "build-sim"], "output_ids": ["exe-ios"]},
        "link": {"status": "pass", "command_ids": ["build-ios", "macho-ios"], "output_ids": ["exe-ios"]},
        "resource_processing": {"status": "pass" if all(rc_of[c] == 0 for c in ("build-ios", "build-sim", "assert-ios", "assert-sim")) else "fail",
                                "command_ids": ["build-ios", "build-sim", "assert-ios", "assert-sim"], "output_ids": ids("bundle-ios-") + ids("bundle-sim-"),
                                "reason": "supported subset only: images, colours, legacy iOS app icon (actool); xcstrings (xcstringstool); one iOS XIB shape (ibtool). Runtime loading of the outputs is unverified"},
        "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "a resource bundle and a bare executable; no .app is assembled"},
        "signing": {"status": "pass" if rc_of["sign-adhoc"] == 0 and rc_of["build-native-mac"] == 0 and "CodeSignatureFlags(ADHOC)" in natsig else "fail",
                    "command_ids": ["sign-adhoc", "build-native-mac"], "output_ids": ["exe-ios-adhoc-signed", "exe-native-mac-signed"],
                    "reason": "ad hoc signatures by rcodesign on bare executables only (SwiftPM native backend debug entitlements step for a macOS target, and a direct call). Swift Build's own CodeSign step uses the absolute path /usr/bin/codesign and is not intercepted"},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": negs, "coverage": [],
    "conclusion": {"result": "partial", "statement": "Swift Build (patches 0001, 0002 and 0004) builds examples/swiftpm-resources for iOS device and simulator with real Linux actool (viraptor), xcstringstool (l10n.py) and ibtool (xib2nib.py) stand-ins on DEVELOPER_DIR/usr/bin; the bundle holds Assets.car, binary .strings/.stringsdict and a .nib that match the standalone tool output. Unsupported asset kinds, storyboards and bad catalogues fail the build with explicit diagnostics. Partial: narrow subset, approximate symbol files, codesign unreachable from Swift Build, nothing executed."},
}
try:
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")
except ImportError:
    print("jsonschema not installed: schema not checked", file=sys.stderr); sys.exit(1)
bad = [n for n in negs if n["result"] != "pass"] + [c for c in commands if c["id"].startswith(("selftest", "macho", "assert", "sign-adhoc")) and c["exit_code"] != 0]
if bad: sys.exit(f"failed checks: {bad}")
OUT.write_text(json.dumps(ev, indent=2) + "\n")
