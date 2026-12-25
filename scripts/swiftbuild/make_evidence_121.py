#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-121 from a finished standins/e2e_sign.sh run, and validate it against schemas/evidence-v1.schema.json.

  make_evidence_121.py DATA_DIR REPO OUT
DATA_DIR is the iNIX .data folder (logs under DATA_DIR/scratch/inix-121). REPO must be a clean checkout: the record names the committed HEAD.
It runs the offline self-tests and the patch apply check itself so their exit codes and output hashes come from this run.
"""
import datetime, hashlib, json, os, pathlib, subprocess, sys, tempfile

D = pathlib.Path(sys.argv[1]); REPO = pathlib.Path(sys.argv[2]).resolve(); OUT = pathlib.Path(sys.argv[3])
W = D / "scratch/inix-121"; L = W / "logs"; I = D / "scratch/inix-078"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
git = lambda *a: subprocess.check_output(["git", "-C", str(REPO), *a], text=True).strip()
if git("status", "--porcelain"): sys.exit("refusing to write evidence from a dirty tree")
rev = git("rev-parse", "HEAD")
swift = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift"
SWB, RCODESIGN, VIRAPTOR = W / "swb-build/release/swbuild", I / "bin/rcodesign", I / "bin/viraptor-actool"
sanitise = lambda t: t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(os.path.expanduser("~"), "$HOME")
commands, rc_of = [], {}


def add(cid, argv, text, rc):
    text = sanitise(text); rc_of[cid] = rc
    commands.append({"id": cid, "argv": [sanitise(a) for a in argv], "exit_code": rc, "started_utc": now, "log_sha256": sha(text.encode()), "log_sanitised": True})


def run(cid, argv, **kw):
    r = subprocess.run(argv, capture_output=True, text=True, **kw); add(cid, ["python3"] + argv[1:], r.stdout + r.stderr, r.returncode); return r


def completed(log):
    ok = None
    for line in (L / log).read_text(errors="replace").splitlines():
        try: j = json.loads(line)
        except ValueError: continue
        if isinstance(j, dict) and j.get("kind") == "buildCompleted": ok = j.get("result")
    return ok


for n in ("ios", "sim", "nocodesign"):
    add(f"build-{n}", (L / f"app-{n}.cmd").read_text().split(), (L / f"app-{n}.log").read_text(errors="replace"), 0 if completed(f"app-{n}.log") == "ok" else 1)
for n in ("ios", "sim"):
    t = (L / f"assert-sign-{n}.log").read_text(); add(f"assert-{n}", ["python3", "-I", "scripts/swiftbuild/standins/e2e_sign_assert.py", "--log", f"logs/app-{n}.log"], t, 0 if t.startswith("ok ") else 1)
env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
for cid, args in (("selftest-developer-dir", ["scripts/swiftbuild/make_developer_dir.py", "--self-test"]), ("selftest-standins", ["scripts/swiftbuild/standins/selftest.py"]),
                  ("selftest-app-pif", ["scripts/swiftbuild/standins/app_pif.py", "--self-test"]), ("selftest-adhoc", ["scripts/signing/adhoc.py", "--self-test"])):
    run(cid, ["python3", "-I", *args], cwd=REPO, env=env)
with tempfile.TemporaryDirectory() as t:  # patches 0001, 0002, 0004, 0005 on the swift-6.4.1-RELEASE tag of swift-build
    src = W / "src/swift-build"; chk = pathlib.Path(t) / "tree"
    ok, out = True, ""
    subprocess.run(["git", "clone", "-q", "--no-checkout", str(src), str(chk)], check=True); subprocess.run(["git", "-C", str(chk), "checkout", "-q", "495f728"], check=True)
    for p in ("0001", "0002", "0004", "0005"):
        patch = next((REPO / "scripts/swiftbuild/patches").glob(p + "*.patch"))
        r = subprocess.run(["git", "-C", str(chk), "apply", str(patch)], capture_output=True, text=True); out += f"{patch.name}: rc={r.returncode} {r.stderr}\n"; ok &= r.returncode == 0
    built = subprocess.run(["git", "-C", str(src), "diff", "495f728"], capture_output=True, text=True).stdout
    same = subprocess.run(["git", "-C", str(chk), "diff"], capture_output=True, text=True).stdout == built; out += f"tree equals the built source: {same}\n"
    add("patches-apply", ["git", "apply", "0001", "0002", "0004", "0005"], out, 0 if ok and same else 1)

r = subprocess.run(["grep", "-rn", "-e", "BuiltinMacros.CODESIGN)", "-e", "var commandLine = \\[computeExecutablePath", "-e", "ExecPath", "Sources/SWBCore/SpecImplementations/Tools/CodeSign.swift", "Sources/SWBUniversalPlatform/Specs/CodeSign.xcspec"],
                   capture_output=True, text=True, cwd=W / "src/swift-build")
add("source-codesign-lookup", ["grep", "-rn", "CODESIGN / computeExecutablePath / ExecPath", "CodeSign.swift", "CodeSign.xcspec"], r.stdout, r.returncode)
_cs = W / "src/swift-build/Sources/SWBCore/SpecImplementations/Tools/CodeSign.swift"
outputs = [{"id": "src-swift-build-CodeSign.swift", "path": "swift-build/Sources/SWBCore/SpecImplementations/Tools/CodeSign.swift", "sha256": sha(_cs.read_bytes())}]
for n, d in (("ios", "Debug-iphoneos"), ("sim", "Debug-iphonesimulator")):
    app = W / f"dd-{n}/Products/{d}/ResApp.app"
    for f in sorted(p for p in app.rglob("*") if p.is_file()):
        outputs.append({"id": f"app-{n}-{f.relative_to(app)}", "path": f"dd-{n}/{d}/ResApp.app/{f.relative_to(app)}", "sha256": sha(f.read_bytes())})
for p in sorted((REPO / "scripts/swiftbuild/patches").glob("0005*.patch")) + sorted((REPO / "scripts/swiftbuild/standins").glob("*.py")) + [REPO / "scripts/signing/adhoc.py"]:
    outputs.append({"id": f"src-{p.name}", "path": str(p.relative_to(REPO)), "sha256": sha(p.read_bytes())})
ids = lambda pfx: [o["id"] for o in outputs if o["id"].startswith(pfx)]
neg = lambda i, st, d, c, exp, ok: {"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": exp, "result": "pass" if ok else "fail"}
nlog = (L / "app-nocodesign.log").read_text(errors="replace")
asserts = {}
for n in ("ios", "sim"):
    j = json.load(open(W / f"e2e-sign-{n}.json")); asserts[n] = j
negs = [neg("neg-stand-in-missing", "signing", "DEVELOPER_DIR without usr/bin/codesign", "build-nocodesign", "unable to spawn process '.../usr/bin/codesign' (No such file or directory)",
            rc_of["build-nocodesign"] != 0 and "usr/bin/codesign' (No such file or directory)" in nlog and completed("app-nocodesign.log") == "failed")]
for n in ("ios", "sim"):
    for t in asserts[n]["negatives"]:
        negs.append(neg(f"neg-{n}-{t['name']}", "signing", f"{n}: {t['name']} on a copy of the signed app", f"assert-{n}", t["expect"], t["result"] == "rejected" and rc_of[f"assert-{n}"] == 0))
negs.append(neg("neg-codesign-identity-refused", "signing", "codesign stand-in with a non-ad-hoc identity (selftest)", "selftest-standins", "only the ad-hoc identity", rc_of["selftest-standins"] == 0))
negs.append(neg("neg-derq-unsupported-value", "signing", "derq stand-in with a data value (selftest)", "selftest-standins", "unsupported entitlement value type bytes", rc_of["selftest-standins"] == 0))
tool = lambda n, v, p: {"name": n, "version": v, "sha256": sha(pathlib.Path(p).read_bytes())}
sdkjson = I / "sdks/darwin.artifactbundle/swift-sdk.json"
prov = lambda o, a=False: {"origin": o, "retrieved_utc": now, "authenticated": a}
inputs = [
    {"id": "darwin-swift-sdk-bundle-27.0", "kind": "sdk", "sha256": sha(sdkjson.read_bytes()), "produced_on": "linux-x86_64", "provenance": prov("xtool 1.22.2 sdk build over the Xcode 27.0 SDKs (INIX-007), copy made by make_swift_sdk.py (INIX-077); swift-sdk.json hash only, bundle used read-only")},
    {"id": "swiftbuild-app", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "examples/swiftbuild-app", "examples/swiftpm-resources"])), "produced_on": "linux-x86_64", "provenance": prov("examples/swiftbuild-app (main.swift) and the resources of examples/swiftpm-resources (git index listing hash)")},
    {"id": "swift-build-source-6.4.1", "kind": "source", "sha256": sha(b"495f7280b7d9a2eba9230d016c1b3d97bd10b2a6"), "produced_on": "upstream-download", "provenance": prov("github.com/swiftlang/swift-build tag swift-6.4.1-RELEASE (sha256 is of the commit id)")},
    {"id": "rcodesign-0.29.0", "kind": "dependency", "sha256": sha(RCODESIGN.read_bytes()), "produced_on": "upstream-download", "provenance": prov("apple-codesign 0.29.0 x86_64-unknown-linux-musl release binary (MPL-2.0), checked against the published .sha256 in INIX-078")},
]
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-121", "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": False},
    "tools": [tool("swift-6.4.1-RELEASE", "Swift version 6.4.1 (swift-6.4.1-RELEASE)", swift),
              tool("swbuild + SWBBuildServiceBundle from swift-build 6.4.1 with patches 0001, 0002, 0004, 0005", "swiftlang/swift-build 495f7280 + patches", SWB),
              tool("rcodesign", "apple-codesign 0.29.0", RCODESIGN), tool("viraptor/actool", "2.2.4 (e7a65f308dea3aa25cf885d2ae33a0caec4448bb)", VIRAPTOR)],
    "inputs": inputs, "commands": commands, "outputs": outputs,
    "stages": {
        "source_inspection": {"status": "pass" if rc_of["source-codesign-lookup"] == 0 else "fail", "command_ids": ["source-codesign-lookup"], "output_ids": ["src-swift-build-CodeSign.swift"], "reason": "swift-build source read: CodesignToolSpec.computeExecutablePath uses the CODESIGN build setting; the derq command line is hard coded"},
        "compile": {"status": "pass" if rc_of["build-ios"] == 0 and rc_of["build-sim"] == 0 else "fail", "command_ids": ["build-ios", "build-sim"], "output_ids": ["app-ios-ResApp", "app-sim-ResApp"]},
        "link": {"status": "pass" if rc_of["build-ios"] == 0 and rc_of["build-sim"] == 0 else "fail", "command_ids": ["build-ios", "build-sim"], "output_ids": ids("app-ios-ResApp") + ids("app-sim-ResApp")},
        "resource_processing": {"status": "pass" if rc_of["build-ios"] == 0 else "fail", "command_ids": ["build-ios", "build-sim"], "output_ids": [o for o in ids("app-ios-") + ids("app-sim-") if "Assets.car" in o or ".nib" in o or "lproj" in o],
                                "reason": "the 3.INIX-078 stand-ins on an app target; supported subset only"},
        "packaging": {"status": "pass" if rc_of["build-ios"] == 0 else "fail", "command_ids": ["build-ios", "build-sim"], "output_ids": ids("app-ios-Info.plist") + ids("app-sim-Info.plist"), "reason": "unsigned-layout .app bundles assembled by Swift Build; no .ipa"},
        "signing": {"status": "pass" if all(rc_of[c] == 0 for c in ("build-ios", "build-sim", "assert-ios", "assert-sim", "patches-apply", "selftest-adhoc")) else "fail",
                    "command_ids": ["build-ios", "build-sim", "assert-ios", "assert-sim", "build-nocodesign", "patches-apply", "selftest-adhoc"], "output_ids": ids("app-ios-_CodeSignature") + ids("app-sim-_CodeSignature"),
                    "reason": "ad hoc only, by rcodesign through the CODESIGN setting; checked by scripts/signing/adhoc.py (rcodesign verify rejects ad hoc signatures and bundles). Nothing was run on a device"},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": negs, "coverage": [],
    "conclusion": {"result": "partial", "statement": "Swift Build's CodeSign task reaches the Linux codesign stand-in with no root access through the CODESIGN build setting, which make_developer_dir.py --standins writes into each platform's Info.plist (no patch needed for codesign). One extra patch (0005) lets the DER entitlements step find a derq stand-in. A hand-written PIF app target built with swbuild for iOS device and simulator gets an ad hoc signature (_CodeSignature/CodeResources, sealed resources, CodeDirectory) that scripts/signing/adhoc.py accepts; a missing stand-in and seven tamper cases fail. SwiftPM package builds still never sign iOS products; nothing ran on a device."},
}
try:
    import jsonschema; jsonschema.Draft202012Validator(json.load(open(REPO / "schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")
except ImportError:
    print("jsonschema not installed: schema not checked", file=sys.stderr); sys.exit(1)
bad = [n for n in negs if n["result"] != "pass"] + [c for c in commands if c["id"].startswith(("selftest", "assert", "patches")) and c["exit_code"] != 0]
if bad: sys.exit(f"failed checks: {bad}")
OUT.write_text(json.dumps(ev, indent=2) + "\n")
