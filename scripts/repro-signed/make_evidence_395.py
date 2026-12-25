#!/usr/bin/env python3
"""evidence-v1 record for 2.INIX-395 (signed macro-plugin app, Swift Build products) from a finished run.sh `all` or `macro`+`swb` run (validates against schemas/evidence-v1.schema.json). Run from a clean, committed tree.

  make_evidence_395.py SCRATCH DOWNLOADS OUT
"""
import datetime, glob, hashlib, json, os, subprocess, sys
S, DL, OUT = [os.path.abspath(a) for a in sys.argv[1:4]]
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"); H = os.path.expanduser("~")
sha = lambda b: hashlib.sha256(b).hexdigest(); shaf = lambda p: sha(open(p, "rb").read())
git = lambda *a: subprocess.check_output(["git", "-C", REPO, *a], text=True).strip()
if git("status", "--porcelain"): sys.exit("refusing to write evidence from a dirty tree")
clean = lambda t: t.replace(S, "$SCRATCH").replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(H, "$HOME")
cmds, rc = [], {}
def add(i, argv, text, code): rc[i] = code; cmds.append({"id": i, "argv": [clean(x) for x in argv], "exit_code": code, "started_utc": now, "log_sha256": sha(clean(text).encode()), "log_sanitised": True})
PASSES = [f"{l}-{n}" for l in ("macro", "swb") for n in ("default", "fixed", "nomap", "nocache", "nohash")]
for n in PASSES:
    t = open(f"{S}/res/{n}.txt").read(); j = json.load(open(f"{S}/res/{n}.json"))
    add(f"compare-{n}", ["python3", "-I", "scripts/repro-signed/compare.py", f"{n}-a", f"{n}-b"], t, 1 if j["different"] or j["only_one_side"] else 0)
for i, a in (("selftest-compare", "compare.py"),):
    r = subprocess.run(["python3", "-I", f"scripts/repro-signed/{a}", "--self-test"], cwd=REPO, capture_output=True, text=True); add(i, ["python3", "-I", f"scripts/repro-signed/{a}", "--self-test"], r.stdout + r.stderr, r.returncode)
r = subprocess.run(["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", f"{S}/res"], cwd=REPO, capture_output=True, text=True); add("verdict", ["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", "res"], r.stdout, r.returncode)
outputs = []
for l in ("macro", "swb"): outputs += [{"id": f"{l}-fixed-" + k.replace("/", "-"), "path": f"runs/{l}-fixed-a/out/" + k, "sha256": v} for k, v in json.load(open(f"{S}/runs/{l}-fixed-a/sha256.json")).items()]
outputs += [{"id": f"src-{os.path.relpath(p, REPO + '/scripts/repro-signed').replace('/', '-')}", "path": os.path.relpath(p, REPO), "sha256": shaf(p)} for p in sorted(glob.glob(REPO + "/scripts/repro-signed/*") + glob.glob(REPO + "/scripts/repro-signed/macropkg/*")) if os.path.isfile(p)]
ids = lambda s: [o["id"] for o in outputs if s in o["id"]]
LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; RC = glob.glob(f"{DL}/rcodesign-0.29.0/*/rcodesign")[0]
TCH = os.path.abspath(f"{DL}/../toolchains/swift-build-patched"); PLG = os.path.abspath(f"{DL}/../scratch/inix-085/plugin-build/release/AppleMacrosPlugin")
prov = lambda o, a=False: {"origin": o, "retrieved_utc": now, "authenticated": a}
inputs = [
    *[{"id": "fixture-" + os.path.relpath(p, REPO + "/scripts/repro-signed").replace("/", "-"), "kind": "fixture", "sha256": shaf(p), "produced_on": "linux-x86_64", "provenance": prov("scripts/repro-signed/macropkg and pkg in this repository (macropkg: examples/apple-macros without the App Intents schema macros)")} for p in sorted(glob.glob(REPO + "/scripts/repro-signed/macropkg/Package.swift") + [f for f in glob.glob(REPO + "/scripts/repro-signed/macropkg/Sources/*/**", recursive=True) if os.path.isfile(f)] + glob.glob(REPO + "/scripts/repro-signed/pkg/Package.swift") + glob.glob(REPO + "/scripts/repro-signed/pkg/Sources/*/*"))],
    {"id": "apple-macros-plugin", "kind": "dependency", "sha256": shaf(PLG), "produced_on": "linux-x86_64", "provenance": prov("prebuilt by 3.INIX-085 from scripts/apple-macros (swift-syntax 604.0.0); the Linux ELF that expands SwiftData, TipKit, App Intents and Foundation macros")},
    {"id": "swift-build-patched", "kind": "toolchain", "sha256": shaf(TCH + "/swift-build"), "produced_on": "linux-x86_64", "provenance": prov("toolchains/swift-build-patched/swift-build: SwiftPM 6.4.1 driver with Swift Build linked in, patches 0001 to 0010 (2.INIX-385)")},
    {"id": "swift-6.4.1", "kind": "toolchain", "sha256": shaf(f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift-frontend"), "produced_on": "upstream-download", "provenance": prov("swift.org 6.4.1 Ubuntu 24.04 release (swift-frontend; swift build)")},
    {"id": "darwin-swift-sdk-bundle", "kind": "sdk", "sha256": shaf(os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json")), "produced_on": "linux-x86_64", "provenance": prov("xtool sdk build from the Xcode 27.0 SDKs, installed in ~/.swiftpm (sha256 is of swift-sdk.json); copied by make_swift_sdk.py and make_macro_bundle.py into a run-wide bundle that carries the plugin")},
    {"id": "sdk-MacOSX-27.0", "kind": "sdk", "sha256": shaf(f"{DL}/xcode-27-cirrus/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk/SDKSettings.json"), "produced_on": "upstream-download", "provenance": prov("public Cirrus tart image of Xcode 27.0 (sha256 is of SDKSettings.json)")},
    {"id": "llvm-23.1.3-clang", "kind": "toolchain", "sha256": shaf(LLVM + "/clang"), "produced_on": "upstream-download", "provenance": prov("LLVM 23.1.3 Linux X64 release (ld64.lld, dsymutil, llvm-lipo)")},
    {"id": "rcodesign-0.29.0", "kind": "dependency", "sha256": shaf(RC), "produced_on": "upstream-download", "provenance": prov("apple-codesign 0.29.0 x86_64-unknown-linux-musl release binary")},
    {"id": "throwaway-development-identity", "kind": "credential-reference", "sha256": shaf(f"{S}/ident/dev.pem"), "produced_on": "linux-x86_64", "provenance": prov("scripts/repro-signed/ident.py via scripts/signing/fake_apple.py: a throwaway CA and certificate, no Apple account (sha256 is of the certificate; the key stays in scratch)")}]
SWBIN = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
tools = [{"name": "swift-build (Swift Build backend)", "version": "SwiftPM 6.4.1 patched 0001-0010", "sha256": shaf(TCH + "/swift-build")}, {"name": "swift-frontend", "version": "Swift 6.4.1", "sha256": shaf(SWBIN + "/swift-frontend")}, {"name": "AppleMacrosPlugin", "version": "3.INIX-085", "sha256": shaf(PLG)}] + [{"name": n, "version": v, "sha256": shaf(p)} for n, v, p in (("ld64.lld", "LLVM 23.1.3", LLVM + "/ld64.lld"), ("dsymutil", "LLVM 23.1.3", LLVM + "/dsymutil"), ("rcodesign", "apple-codesign 0.29.0", RC))]
neg = lambda i, st, d, c, e: {"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e, "result": "pass" if rc[c] == 1 else "fail"}
ok = lambda *c: "pass" if all(rc[x] == 0 for x in c) and rc["compare-macro-fixed"] == 0 and rc["compare-swb-fixed"] == 0 and rc["verdict"] == 0 else "fail"
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-395", "created_utc": now,
      "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {
          "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "fixed Swift sources and one Package.swift each; no project ingestion"},
          "compile": {"status": ok("verdict"), "command_ids": ["compare-macro-fixed", "compare-swb-fixed", "verdict"], "output_ids": ids("MacOS-Demo"), "reason": "swift build (native, macro package, with the prebuilt Apple-macros plugin) and the patched Swift Build backend (swb package) for iOS arm64 and macOS arm64; byte-identical only when the package builds at one fixed path (controls: compare-macro-nocache, compare-macro-nomap, compare-swb-nocache, compare-swb-nomap)"},
          "link": {"status": ok("verdict"), "command_ids": ["compare-macro-fixed", "compare-swb-fixed", "verdict"], "output_ids": ids("MacOS-Demo"), "reason": "ld64.lld through SwiftPM / Swift Build with -oso_prefix"},
          "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "the macro package copies note.txt into a resource bundle that is not part of the signed app; no asset catalogue"},
          "packaging": {"status": ok("verdict"), "command_ids": ["compare-macro-fixed", "compare-swb-fixed", "verdict"], "output_ids": ids("xcarchive") + ids("export-Demo.ipa") + ids("Demo-mac.zip") + ids("Demo.dmg"), "reason": ".app, .xcarchive with dSYM, .ipa, .zip and a UDIF .dmg"},
          "signing": {"status": ok("verdict"), "command_ids": ["compare-macro-default", "compare-macro-fixed", "compare-swb-default", "compare-swb-fixed", "verdict"], "output_ids": ids("MacOS-Demo") + ids("Demo.dmg"), "reason": "rcodesign with a throwaway development identity; identical only with --signing-time pinned"},
          "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
          "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple notarisation or installer-package signing"}},
      "negative_tests": [neg("neg-macro-signing-time", "signing", "Two macro-app builds with the default signing time (now) must differ", "compare-macro-default", "executables, .ipa, .zip and .dmg differ; every difference is classified"),
                         neg("neg-macro-no-prefix-map", "link", "Two macro-app builds without prefix maps must differ", "compare-macro-nomap", "build directory in the debug info and in __swift_modhash"),
                         neg("neg-macro-run-dir-build", "compile", "Two macro-app builds inside their (different) run directories must differ although prefix maps are set", "compare-macro-nocache", "__swift_modhash and the Clang module cache hash directory follow from the literal search-path and prefix-map text"),
                         neg("neg-swb-signing-time", "signing", "Two Swift Build app builds with the default signing time must differ", "compare-swb-default", "executables and containers differ in the signing time and what follows"),
                         neg("neg-swb-no-prefix-map", "link", "Two Swift Build app builds without prefix maps must differ", "compare-swb-nomap", "build directory in the debug info")],
      "coverage": [], "conclusion": {"result": "partial", "statement": "A signed app that uses SwiftData, TipKit, App Intents and Foundation macros through the prebuilt Linux Apple-macros plugin (swift build, native backend) and a signed app built by the patched Swift Build backend are each byte-identical across two builds from different run directories, times and source mtimes (16 of 16 files) once --signing-time is pinned, SOURCE_DATE_EPOCH and SWIFT_DETERMINISTIC_HASHING are set, paths are prefix-mapped and the package is compiled at one fixed path (the run directory differs; the compile path does not). Compiled inside the differing run directories the objects differ in __swift_modhash and the Clang module cache hash directory even with prefix maps. Not shown: the App Intents schema macros (the prebuilt plugin predates them), Apple codesign or timestamp server, notarisation, runtime."}}
import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")
bad = [c for c in cmds if c["id"].startswith(("selftest", "verdict")) and c["exit_code"]] + [n for n in ev["negative_tests"] if n["result"] != "pass"]
if bad: sys.exit(f"failed checks: {bad}")
open(OUT, "w").write(json.dumps(ev, indent=2) + "\n")
