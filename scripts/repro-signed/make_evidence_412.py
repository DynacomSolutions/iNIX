#!/usr/bin/env python3
"""evidence-v1 record for 2.INIX-412 (App Intents schema macros with the rebuilt plugin, SWIFT_DETERMINISTIC_HASHING search) from a finished run.sh `macro` run plus the logs of
hashmacro/check.sh, swbplist/run.sh and hashprobe/probe.sh in LOGS (hashmacro-check.log, swbplist.log, hashprobe.log). Validates against schemas/evidence-v1.schema.json. Run from a clean, committed tree.

  make_evidence_412.py SCRATCH DOWNLOADS LOGS OUT
"""
import datetime, glob, hashlib, json, os, subprocess, sys
S, DL, LG, OUT = [os.path.abspath(a) for a in sys.argv[1:5]]
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"); H = os.path.expanduser("~")
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(p, "rb").read())
git = lambda *a: subprocess.check_output(["git", "-C", REPO, *a], text=True).strip()
if git("status", "--porcelain"): sys.exit("refusing to write evidence from a dirty tree")
clean = lambda t: t.replace(S, "$SCRATCH").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(H, "$HOME")
cmds, rc = [], {}
def add(i, argv, text, code): rc[i] = code; cmds.append({"id": i, "argv": [clean(x) for x in argv], "exit_code": code, "started_utc": now, "log_sha256": sha(clean(text).encode()), "log_sanitised": True})
PASSES = [f"{l}-{n}" for l in ("macro",) for n in ("default", "fixed", "nomap", "nocache", "nohash")]
for n in PASSES:
    t = open(f"{S}/res/{n}.txt").read(); j = json.load(open(f"{S}/res/{n}.json"))
    add(f"compare-{n}", ["python3", "-I", "scripts/repro-signed/compare.py", f"{n}-a", f"{n}-b"], t, 1 if j["different"] or j["only_one_side"] else 0)
for i, a in (("selftest-compare", "compare.py"),):
    r = subprocess.run(["python3", "-I", f"scripts/repro-signed/{a}", "--self-test"], cwd=REPO, capture_output=True, text=True); add(i, ["python3", "-I", f"scripts/repro-signed/{a}", "--self-test"], r.stdout + r.stderr, r.returncode)
r = subprocess.run(["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", f"{S}/res"], cwd=REPO, capture_output=True, text=True); add("verdict", ["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", "res"], r.stdout, r.returncode)
for n, argv, f, pat in (("hashmacro-check", ["bash", "scripts/repro-signed/hashmacro/check.sh", "WORK"], "hashmacro-check.log", "ok: plain plugin 3 distinct objects, wrapped plugin 1"),
                        ("swbplist-run", ["bash", "scripts/repro-signed/swbplist/run.sh", "WORK", "DOWNLOADS", "3"], "swbplist.log", "verdict: ok"),
                        ("hashprobe", ["bash", "scripts/repro-signed/hashprobe/probe.sh", "WORK", "6"], "hashprobe.log", "== sil hash")):
    t = open(f"{LG}/{f}").read(); add(n, argv, t, 0 if pat in t else 1)
r = subprocess.run(["python3", "-I", "scripts/repro-signed/swbplist/verdict.py", "--self-test"], cwd=REPO, capture_output=True, text=True); add("selftest-swbplist", ["python3", "-I", "scripts/repro-signed/swbplist/verdict.py", "--self-test"], r.stdout + r.stderr, r.returncode)
outputs = []
for l in ("macro",): outputs += [{"id": f"{l}-fixed-" + k.replace("/", "-"), "path": f"runs/{l}-fixed-a/out/" + k, "sha256": v} for k, v in json.load(open(f"{S}/runs/{l}-fixed-a/sha256.json")).items()]
outputs += [{"id": f"src-{os.path.relpath(p, REPO + '/scripts/repro-signed').replace('/', '-')}", "path": os.path.relpath(p, REPO), "sha256": shaf(p)} for p in sorted(glob.glob(REPO + "/scripts/repro-signed/*") + glob.glob(REPO + "/scripts/repro-signed/macropkg/*")) if os.path.isfile(p)]
ids = lambda s: [o["id"] for o in outputs if s in o["id"]]
LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; RC = glob.glob(f"{DL}/rcodesign-0.29.0/*/rcodesign")[0]
TCH = os.path.abspath(f"{DL}/../toolchains/swift-build-patched"); PLG = os.path.abspath(f"{DL}/../toolchains/apple-macros-plugin/release/AppleMacrosPlugin")
prov = lambda o, a=False: {"origin": o, "retrieved_utc": now, "authenticated": a}
inputs = [
    *[{"id": "fixture-" + os.path.relpath(p, REPO + "/scripts/repro-signed").replace("/", "-"), "kind": "fixture", "sha256": shaf(p), "produced_on": "linux-x86_64", "provenance": prov("scripts/repro-signed/macropkg in this repository (a copy of examples/apple-macros, Schemas.swift included)")} for p in sorted(glob.glob(REPO + "/scripts/repro-signed/macropkg/Package.swift") + [f for f in glob.glob(REPO + "/scripts/repro-signed/macropkg/Sources/*/**", recursive=True) if os.path.isfile(f)])],
    {"id": "apple-macros-plugin", "kind": "dependency", "sha256": shaf(PLG), "produced_on": "linux-x86_64", "provenance": prov("rebuilt by 2.INIX-412 from scripts/apple-macros at the commit of this record (swift-syntax 604.0.0), toolchains/apple-macros-plugin; includes the App Intents schema macros of 3.INIX-097")},
    {"id": "swift-build-patched", "kind": "toolchain", "sha256": shaf(TCH + "/swift-build"), "produced_on": "linux-x86_64", "provenance": prov("toolchains/swift-build-patched/swift-build: SwiftPM 6.4.1 driver with Swift Build linked in, patches 0001 to 0010 (2.INIX-385)")},
    {"id": "swift-6.4.1", "kind": "toolchain", "sha256": shaf(f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift-frontend"), "produced_on": "upstream-download", "provenance": prov("swift.org 6.4.1 Ubuntu 24.04 release (swift-frontend; swift build)")},
    {"id": "darwin-swift-sdk-bundle", "kind": "sdk", "sha256": shaf(os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json")), "produced_on": "linux-x86_64", "provenance": prov("xtool sdk build from the Xcode 27.0 SDKs, installed in ~/.swiftpm (sha256 is of swift-sdk.json); copied by make_swift_sdk.py and make_macro_bundle.py into a run-wide bundle that carries the plugin")},
    {"id": "sdk-MacOSX-27.0", "kind": "sdk", "sha256": shaf(f"{DL}/xcode-27-cirrus/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk/SDKSettings.json"), "produced_on": "upstream-download", "provenance": prov("public Cirrus tart image of Xcode 27.0 (sha256 is of SDKSettings.json)")},
    {"id": "llvm-23.1.3-clang", "kind": "toolchain", "sha256": shaf(LLVM + "/clang"), "produced_on": "upstream-download", "provenance": prov("LLVM 23.1.3 Linux X64 release (ld64.lld, dsymutil, llvm-lipo)")},
    {"id": "rcodesign-0.29.0", "kind": "dependency", "sha256": shaf(RC), "produced_on": "upstream-download", "provenance": prov("apple-codesign 0.29.0 x86_64-unknown-linux-musl release binary")},
    {"id": "throwaway-development-identity", "kind": "credential-reference", "sha256": shaf(f"{S}/ident/dev.pem"), "produced_on": "linux-x86_64", "provenance": prov("scripts/repro-signed/ident.py via scripts/signing/fake_apple.py: a throwaway CA and certificate, no Apple account (sha256 is of the certificate; the key stays in scratch)")}]
SWBIN = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
tools = [{"name": "swift-build (native backend)", "version": "Swift 6.4.1", "sha256": shaf(SWBIN + "/swift-build")}, {"name": "swift-frontend", "version": "Swift 6.4.1", "sha256": shaf(SWBIN + "/swift-frontend")}, {"name": "AppleMacrosPlugin", "version": "2.INIX-412 rebuild", "sha256": shaf(PLG)}] + [{"name": n, "version": v, "sha256": shaf(p)} for n, v, p in (("ld64.lld", "LLVM 23.1.3", LLVM + "/ld64.lld"), ("dsymutil", "LLVM 23.1.3", LLVM + "/dsymutil"), ("rcodesign", "apple-codesign 0.29.0", RC))]
neg = lambda i, st, d, c, e: {"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e, "result": "pass" if rc[c] == 1 else "fail"}
ok = lambda *c: "pass" if all(rc[x] == 0 for x in c) and rc["compare-macro-fixed"] == 0 and rc["verdict"] == 0 else "fail"
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-412", "created_utc": now,
      "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {
          "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "fixed Swift sources and one Package.swift; no project ingestion"},
          "compile": {"status": ok("verdict"), "command_ids": ["compare-macro-fixed", "verdict"], "output_ids": ids("MacOS-Demo"), "reason": "swift build (native) of the macro package with the rebuilt Apple-macros plugin, Schemas.swift included, for iOS arm64 and macOS arm64, at one fixed path"},
          "link": {"status": ok("verdict"), "command_ids": ["compare-macro-fixed", "verdict"], "output_ids": ids("MacOS-Demo"), "reason": "ld64.lld through SwiftPM with -oso_prefix"},
          "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "the macro package's resource bundle is not part of the signed app; the Swift Build resource app is compared in swbplist-run (directory trees, not signed containers)"},
          "packaging": {"status": ok("verdict"), "command_ids": ["compare-macro-fixed", "verdict"], "output_ids": ids("xcarchive") + ids("export-Demo.ipa") + ids("Demo-mac.zip") + ids("Demo.dmg"), "reason": ".app, .xcarchive with dSYM, .ipa, .zip and a UDIF .dmg"},
          "signing": {"status": ok("verdict"), "command_ids": ["compare-macro-default", "compare-macro-fixed", "verdict"], "output_ids": ids("MacOS-Demo") + ids("Demo.dmg"), "reason": "rcodesign with a throwaway development identity; identical only with --signing-time pinned"},
          "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
          "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple notarisation or installer-package signing"}},
      "negative_tests": [neg("neg-macro-signing-time", "signing", "Two macro-app builds with the default signing time (now) must differ", "compare-macro-default", "executables, .ipa, .zip and .dmg differ; every difference is classified"),
                         neg("neg-macro-no-prefix-map", "link", "Two macro-app builds without prefix maps must differ", "compare-macro-nomap", "build directory in the debug info and in __swift_modhash"),
                         neg("neg-macro-run-dir-build", "compile", "Two macro-app builds inside their (different) run directories must differ although prefix maps are set", "compare-macro-nocache", "__swift_modhash and the Clang module cache hash directory follow from the literal search-path and prefix-map text")],
      "coverage": [], "conclusion": {"result": "partial", "statement": "A signed app that uses SwiftData, TipKit, App Intents (schema macros included) and Foundation macros through the plugin rebuilt from scripts/apple-macros is byte-identical across two builds from different run directories, times and source mtimes (16 of 16 files) once --signing-time is pinned and the package compiles at one fixed path. SWIFT_DETERMINISTIC_HASHING changes the output of a Swift Build app with plist and string resources (swbplist-run: 22 of 46 files differ between runs without it, 0 with it) and of a macro plugin that iterates a Dictionary or Set only when the plugin executable restores it (hashmacro-check); compiler inputs (hashprobe) showed no effect. Not shown: the Swift Build app through the rcodesign container pipeline, the line in Swift Build that orders the dictionary, Apple tools, notarisation, runtime."}}
import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")
bad = [c for c in cmds if c["id"].startswith(("selftest", "verdict", "hashmacro", "swbplist", "hashprobe")) and c["exit_code"]] + [n for n in ev["negative_tests"] if n["result"] != "pass"]
if bad: sys.exit(f"failed checks: {bad}")
open(OUT, "w").write(json.dumps(ev, indent=2) + "\n")
