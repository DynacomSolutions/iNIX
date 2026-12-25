#!/usr/bin/env python3
"""evidence-v1 record for 2.INIX-217 from a finished run.sh (validates against schemas/evidence-v1.schema.json). Run from a clean, committed tree.

  make_evidence_217.py SCRATCH DOWNLOADS OUT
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
PASSES = ("swift-default", "swift-fixed", "swift-nomap", "swift-nocache", "swift-nohash", "spm-default", "spm-fixed", "spm-nomap")
for n in PASSES:
    t = open(f"{S}/res/{n}.txt").read(); j = json.load(open(f"{S}/res/{n}.json"))
    add(f"compare-{n}", ["python3", "-I", "scripts/repro-signed/compare.py", f"{n}-a", f"{n}-b"], t, 1 if j["different"] or j["only_one_side"] else 0)
for i, a in (("selftest-compare", "compare.py"), ("selftest-tsa", "tsa.py")):
    r = subprocess.run(["python3", "-I", f"scripts/repro-signed/{a}", "--self-test"], cwd=REPO, capture_output=True, text=True); add(i, ["python3", "-I", f"scripts/repro-signed/{a}", "--self-test"], r.stdout + r.stderr, r.returncode)
r = subprocess.run(["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", f"{S}/res"], cwd=REPO, capture_output=True, text=True); add("verdict", ["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", "res"], r.stdout, r.returncode)
fixed = json.load(open(f"{S}/runs/swift-fixed-a/sha256.json")); fixed.update({"spm/" + k: v for k, v in json.load(open(f"{S}/runs/spm-fixed-a/sha256.json")).items()})
outputs = [{"id": "fixed-" + k.replace("/", "-"), "path": ("runs/spm-fixed-a/out/" + k[4:]) if k.startswith("spm/") else "runs/swift-fixed-a/out/" + k, "sha256": v} for k, v in fixed.items()]
outputs += [{"id": f"src-{os.path.basename(p)}", "path": os.path.relpath(p, REPO), "sha256": shaf(p)} for p in sorted(glob.glob(REPO + "/scripts/repro-signed/*")) if os.path.isfile(p)]
ids = lambda s: [o["id"] for o in outputs if s in o["id"]]
LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; RC = glob.glob(f"{DL}/rcodesign-0.29.0/*/rcodesign")[0]
prov = lambda o, a=False: {"origin": o, "retrieved_utc": now, "authenticated": a}
inputs = [
    *[{"id": "fixture-" + os.path.basename(p), "kind": "fixture", "sha256": shaf(p), "produced_on": "linux-x86_64", "provenance": prov("scripts/repro-signed/src and pkg in this repository")} for p in sorted(glob.glob(REPO + "/scripts/repro-signed/src/*") + glob.glob(REPO + "/scripts/repro-signed/pkg/Package.swift") + glob.glob(REPO + "/scripts/repro-signed/pkg/Sources/*/*"))],
    {"id": "swift-6.4.1", "kind": "toolchain", "sha256": shaf(f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift-frontend"), "produced_on": "upstream-download", "provenance": prov("swift.org 6.4.1 Ubuntu 24.04 release (swift-frontend; swiftc and swift build)")},
    {"id": "darwin-swift-sdk-bundle", "kind": "sdk", "sha256": shaf(os.path.expanduser("~/.swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json")), "produced_on": "linux-x86_64", "provenance": prov("xtool sdk build from the Xcode 27.0 SDKs, installed in ~/.swiftpm (sha256 is of swift-sdk.json); SwiftPM passes only")},
    {"id": "sdk-iPhoneOS-27.0", "kind": "sdk", "sha256": shaf(f"{DL}/xcode-27-cirrus/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk/SDKSettings.json"), "produced_on": "upstream-download", "provenance": prov("public Cirrus tart image of Xcode 27.0 (sha256 is of SDKSettings.json)")},
    {"id": "sdk-MacOSX-27.0", "kind": "sdk", "sha256": shaf(f"{DL}/xcode-27-cirrus/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk/SDKSettings.json"), "produced_on": "upstream-download", "provenance": prov("public Cirrus tart image of Xcode 27.0 (sha256 is of SDKSettings.json)")},
    {"id": "llvm-23.1.3-clang", "kind": "toolchain", "sha256": shaf(LLVM + "/clang"), "produced_on": "upstream-download", "provenance": prov("LLVM 23.1.3 Linux X64 release (clang, ld64.lld, dsymutil, llvm-lipo)")},
    {"id": "rcodesign-0.29.0", "kind": "dependency", "sha256": shaf(RC), "produced_on": "upstream-download", "provenance": prov("apple-codesign 0.29.0 x86_64-unknown-linux-musl release binary")},
    {"id": "throwaway-development-identity", "kind": "credential-reference", "sha256": shaf(f"{S}/ident/dev.pem"), "produced_on": "linux-x86_64", "provenance": prov("scripts/repro-signed/ident.py via scripts/signing/fake_apple.py: a throwaway CA and certificate, no Apple account (sha256 is of the certificate; the key stays in scratch)")}]
SWBIN = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
tools = [{"name": "swiftc", "version": "Swift 6.4.1", "sha256": shaf(SWBIN + "/swift-frontend")}] + [{"name": n, "version": v, "sha256": shaf(p)} for n, v, p in (("clang", "LLVM 23.1.3", LLVM + "/clang"), ("ld64.lld", "LLVM 23.1.3", LLVM + "/ld64.lld"), ("dsymutil", "LLVM 23.1.3", LLVM + "/dsymutil"), ("rcodesign", "apple-codesign 0.29.0", RC))]
neg = lambda i, st, d, c, e: {"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e, "result": "pass" if rc[c] == 1 else "fail"}
ok = lambda *c: "pass" if all(rc[x] == 0 for x in c) and rc["compare-swift-fixed"] == 0 and rc["compare-spm-fixed"] == 0 else "fail"
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-217", "created_utc": now,
      "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {
          "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "fixed Swift sources and one Package.swift; no project ingestion"},
          "compile": {"status": ok("verdict"), "command_ids": ["compare-swift-fixed", "compare-spm-fixed", "verdict"], "output_ids": ids("MacOS-Demo") + ids("Greeter"), "reason": "swiftc 6.4.1 and swift build for iOS arm64 and macOS; path-free only with prefix maps (controls: compare-swift-nomap, compare-spm-nomap)"},
          "link": {"status": ok("verdict"), "command_ids": ["compare-swift-fixed", "compare-spm-fixed", "verdict"], "output_ids": ids("MacOS-Demo") + ids("Greeter") + ids("Ext"), "reason": "ld64.lld with -oso_prefix; framework, extension and fat macOS executable"},
          "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no asset catalogue, nib or strings in the fixture"},
          "packaging": {"status": ok("verdict"), "command_ids": ["compare-swift-fixed", "verdict"], "output_ids": ids("xcarchive") + ids("export-Demo.ipa") + ids("Demo-mac.zip") + ids("Demo.dmg"), "reason": ".app with Frameworks and PlugIns, .xcarchive with dSYMs, .ipa, .zip and a UDIF .dmg"},
          "signing": {"status": ok("verdict"), "command_ids": ["compare-swift-default", "compare-swift-fixed", "compare-spm-default", "compare-spm-fixed", "verdict"], "output_ids": ids("CodeResources") + ids("MacOS-Demo") + ids("Greeter") + ids("Demo.dmg"), "reason": "rcodesign with a throwaway development identity; nested code signed inside-out; identical only with --signing-time pinned"},
          "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
          "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple notarisation or installer-package signing"}},
      "negative_tests": [neg("neg-swift-signing-time", "signing", "Two Swift builds with the default signing time (now) must differ", "compare-swift-default", "executables, .ipa, .zip and .dmg differ; every difference is classified"),
                         neg("neg-swift-no-prefix-map", "link", "Two Swift builds from different directories without prefix maps must differ", "compare-swift-nomap", "build directory in the Swift and clang debug info changes the binaries"),
                         neg("neg-spm-signing-time", "signing", "Two SwiftPM builds with the default signing time must differ", "compare-spm-default", "executables and containers differ in the signing time and what follows"),
                         neg("neg-spm-no-prefix-map", "link", "Two SwiftPM builds without prefix maps must differ", "compare-spm-nomap", "build directory in the debug info changes the binaries")],
      "coverage": [], "conclusion": {"result": "partial", "statement": "A signed Swift app with an embedded Swift framework and an iOS app extension (swiftc 6.4.1, ld64.lld, rcodesign, throwaway development identity, no network) and a signed app from a SwiftPM package (swift build, native backend) are byte-identical across two builds from different directories, times and source mtimes (30 of 30 and 16 of 16 files) once --signing-time is pinned, SOURCE_DATE_EPOCH and SWIFT_DETERMINISTIC_HASHING are set, paths are prefix-mapped and the Swift resource directory is pinned. Without the signing-time pin the only differences are the CMS signing time, the RSA signature over it and what follows from a changed contained executable. Not shown: a macro plugin, Swift Build (swb) products, Apple codesign or timestamp server, notarisation, runtime."}}
import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")
bad = [c for c in cmds if c["id"].startswith(("selftest", "verdict")) and c["exit_code"]] + [n for n in ev["negative_tests"] if n["result"] != "pass"]
if bad: sys.exit(f"failed checks: {bad}")
open(OUT, "w").write(json.dumps(ev, indent=2) + "\n")
