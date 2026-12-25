#!/usr/bin/env python3
"""Generate docs/research/evidence/inix-099-evidence.json (INIX-082 corpus plus SDK-version binding) (evidence-v1). Needs the built macro-oracle binary.
usage: make_evidence.py <oracle-binary> <swift-build-checkout> <swift-bin-dir> <out.json>"""
import datetime, hashlib, json, os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
ORACLE, SB, SWIFT, OUT = sys.argv[1:5]
now = lambda: datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
fsha = lambda p: sha(open(p, "rb").read())
def sanitise(t): return t.replace(REPO, "$REPO").replace(SB, "$SWIFT_BUILD").replace(SWIFT, "$SWIFT_BIN").replace(os.path.dirname(ORACLE), "$ORACLE_DIR").replace(os.path.expanduser("~"), "$HOME")
def git(*a, cwd=REPO): return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()

def sb_head():  # a scratch copy may have no .git; then SB_HEAD names the checkout commit
    try: return git("rev-parse", "HEAD", cwd=SB)
    except subprocess.CalledProcessError: return os.environ.get("SB_HEAD", "unknown")

commands, results = [], {}
def run(cid, argv, shown=None):
    t = now(); r = subprocess.run(argv, capture_output=True, text=True, cwd=REPO)
    log = sanitise(r.stdout + r.stderr)
    commands.append({"id": cid, "argv": [sanitise(a) for a in (shown or argv)], "exit_code": r.returncode, "started_utc": t,
                     "log_sha256": sha(log.encode()), "log_sanitised": True})
    results[cid] = (r.returncode, log); return r

py = [sys.executable, "-I"]
D = os.path.join(HERE, "oracle_diff.py")
run("oracle-diff", py + [D, "--oracle", ORACLE, "--record"])
run("selftest", py + [os.path.join(HERE, "selftest.py")])
# mutant: reversing layer order must be caught by the corpus, proving the comparison has teeth
run("mutant-layer-order", py + ["-c", "import sys; sys.path.insert(0, %r); import ingest, oracle_diff as o; f = ingest.resolve_layers; "
    "ingest.resolve_layers = lambda l, c: f(l[::-1], c); n, d = o.run(); print(n, len(d)); sys.exit(0 if d else 1)" % HERE])
# INIX-099 mutant: dropping the per-setting SDK binding must be caught by the sdk_forms scenarios
run("mutant-sdk-binding", py + ["-c", "import sys; sys.path.insert(0, %r); import ingest, oracle_diff as o; "
    "ingest.bind_sdk = lambda l, v: l; n, d = o.run(); print(n, len(d)); sys.exit(0 if d else 1)" % HERE])
# versioned name first, then the bare name: the oracle picks `ios`, where a base-name-only match gives `exact-sim`
probe = json.dumps({"layers": [{"xcconfig": os.path.join(REPO, "examples/xcodeproj-fixtures/oracle/cond-keys.xcconfig")}],
                    "sdk": ["iphonesimulator26.0", "iphonesimulator"], "config": "Debug", "target": "App", "arch": None, "query": ["M"]})
t = now(); r = subprocess.run([ORACLE], input=probe, capture_output=True, text=True); log = sanitise(r.stdout + r.stderr)
commands.append({"id": "oracle-sdk-version-probe", "argv": [sanitise(ORACLE), "<", "scenario: cond-keys, sdk=[iphonesimulator26.0, iphonesimulator]"],
                 "exit_code": r.returncode, "started_utc": t, "log_sha256": sha(log.encode()), "log_sanitised": True})
results["oracle-sdk-version-probe"] = (r.returncode, log)

ok = lambda *ids: all(results[i][0] == 0 for i in ids)
dirty = bool([l for l in git("status", "--porcelain").splitlines() if "inix-099-evidence.json" not in l])
srcs = sorted(os.path.join(dp, f) for dp, _, fs in os.walk(os.path.join(SB, "Sources/SWBMacro")) for f in fs)
inputs = [
    {"id": "swift-build-swbmacro", "kind": "source", "sha256": sha(b"".join(fsha(p).encode() for p in srcs)), "produced_on": "upstream-download",
     "provenance": {"origin": "github.com/swiftlang/swift-build Sources/SWBMacro at base 495f7280b7d9a2eba9230d016c1b3d97bd10b2a6 (checkout HEAD %s, SWBCore-only patches)" % sb_head(),
                    "retrieved_utc": "2026-10-17T07:00:00Z", "authenticated": False}},
    {"id": "oracle-fixtures", "kind": "fixture", "sha256": sha(b"".join(fsha(os.path.join(dp, f)).encode() for dp, _, fs in sorted(os.walk(os.path.join(REPO, "examples/xcodeproj-fixtures"))) for f in sorted(fs))),
     "produced_on": "linux-x86_64", "provenance": {"origin": "examples/xcodeproj-fixtures (incl. oracle/), hand-written", "retrieved_utc": now(), "authenticated": False}},
]
outputs = [{"id": "expected-json", "path": "examples/xcodeproj-fixtures/oracle/expected.json", "sha256": fsha(os.path.join(REPO, "examples/xcodeproj-fixtures/oracle/expected.json"))},
           {"id": "plan", "path": "docs/research/artifacts/inix-014-plan.json", "sha256": fsha(os.path.join(REPO, "docs/research/artifacts/inix-014-plan.json"))},
           {"id": "oracle-binary", "path": "macro-oracle (scratch build, not committed)", "sha256": fsha(ORACLE)}]
na = lambda why: {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": why}
summary = results["oracle-diff"][1].strip().splitlines()[-1]
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-099", "created_utc": now(),
    "host": {"os": "Linux", "arch": "x86_64", "kernel": os.uname().release, "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": dirty},
    "tools": [{"name": "python3", "version": sys.version.split()[0], "sha256": fsha(os.path.realpath(sys.executable))},
              {"name": "swift", "version": "6.4.1", "sha256": fsha(os.path.join(SWIFT, "swift-frontend"))},
              {"name": "macro-oracle", "version": "swift-build 495f728 + main.swift", "sha256": fsha(ORACLE)}],
    "inputs": inputs, "commands": commands, "outputs": outputs,
    "stages": {"source_inspection": {"status": "pass" if ok("oracle-diff", "selftest", "mutant-layer-order", "mutant-sdk-binding") else "fail",
                                     "command_ids": ["oracle-diff", "selftest", "mutant-layer-order", "mutant-sdk-binding", "oracle-sdk-version-probe"], "output_ids": ["expected-json", "plan"]},
               "compile": na("settings-resolution investigation; nothing compiled"), "link": na("not a build"), "resource_processing": na("not a build"),
               "packaging": na("not a build"), "signing": na("not a build"),
               "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
               "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"}},
    "negative_tests": [
        {"id": "neg-mutant-layer-order", "stage": "source_inspection", "description": "ingest.py with reversed layer order disagrees with the oracle corpus",
         "command_id": "mutant-layer-order", "expected_failure": "differences reported by oracle_diff.run()", "result": "pass" if ok("mutant-layer-order") else "fail"},
        {"id": "neg-mutant-sdk-binding", "stage": "source_inspection", "description": "ingest.py without per-setting SDK binding disagrees with the oracle on the sdk_forms scenarios",
         "command_id": "mutant-sdk-binding", "expected_failure": "differences reported by oracle_diff.run()", "result": "pass" if ok("mutant-sdk-binding") else "fail"}],
    "coverage": [],
    "conclusion": {"result": "partial", "statement": "ingest.py setting resolution agrees with swift-build's SWBMacro on the corpus (%s), now including SDK-version [sdk=] binding (versioned name first, one condition value per setting per layer, SDKSettings.json fallback names). Oracle is swift-build's resolver, not xcodebuild; no real xcodebuild -showBuildSettings output was compared. Not modelled: platform default settings and ARCHS defaults." % summary}}
schema = json.load(open(os.path.join(REPO, "schemas/evidence-v1.schema.json")))
try:
    import jsonschema; jsonschema.validate(ev, schema)
except ImportError:
    print("jsonschema not installed; schema validation skipped", file=sys.stderr)
open(OUT, "w").write(json.dumps(ev, indent=1) + "\n")
print("wrote", OUT, summary)
sys.exit(0 if ev["stages"]["source_inspection"]["status"] == "pass" else 1)
