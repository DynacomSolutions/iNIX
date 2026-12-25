#!/usr/bin/env python3
"""evidence-v1 record for 2.INIX-112 from a finished run.sh (validates against schemas/evidence-v1.schema.json). Run from a clean, committed tree.

  make_evidence.py SCRATCH DOWNLOADS OUT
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
for n in ("default", "fixed", "tsa", "naive", "nomap"):
    t = open(f"{S}/res/{n}.txt").read(); j = json.load(open(f"{S}/res/{n}.json"))
    add(f"compare-{n}", ["python3", "-I", "scripts/repro-signed/compare.py", f"{n}-a", f"{n}-b"], t, 1 if j["different"] or j["only_one_side"] else 0)
for i, a in (("selftest-compare", "compare.py"), ("selftest-tsa", "tsa.py")):
    r = subprocess.run(["python3", "-I", f"scripts/repro-signed/{a}", "--self-test"], cwd=REPO, capture_output=True, text=True); add(i, ["python3", "-I", f"scripts/repro-signed/{a}", "--self-test"], r.stdout + r.stderr, r.returncode)
r = subprocess.run(["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", f"{S}/res"], cwd=REPO, capture_output=True, text=True); add("verdict", ["python3", "-I", "scripts/repro-signed/compare.py", "--verdict", "res"], r.stdout, r.returncode)
fixed = json.load(open(f"{S}/runs/fixed-a/sha256.json"))
outputs = [{"id": "fixed-" + k.replace("/", "-"), "path": "runs/fixed-a/out/" + k, "sha256": v} for k, v in fixed.items()]
outputs += [{"id": f"src-{os.path.basename(p)}", "path": os.path.relpath(p, REPO), "sha256": shaf(p)} for p in sorted(glob.glob(REPO + "/scripts/repro-signed/*")) if os.path.isfile(p)]
ids = lambda s: [o["id"] for o in outputs if s in o["id"]]
LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"; RC = glob.glob(f"{DL}/rcodesign-0.29.0/*/rcodesign")[0]
prov = lambda o, a=False: {"origin": o, "retrieved_utc": now, "authenticated": a}
inputs = [
    {"id": "fixture-hello_foundation.m", "kind": "fixture", "sha256": shaf(f"{REPO}/scripts/macos-cross/src/hello_foundation.m"), "produced_on": "linux-x86_64", "provenance": prov("scripts/macos-cross/src in this repository")},
    {"id": "sdk-iPhoneOS-27.0", "kind": "sdk", "sha256": shaf(f"{DL}/xcode-27-cirrus/sdks/iPhoneOS.platform/Developer/SDKs/iPhoneOS.sdk/SDKSettings.json"), "produced_on": "upstream-download", "provenance": prov("public Cirrus tart image of Xcode 27.0 (sha256 is of SDKSettings.json)")},
    {"id": "sdk-MacOSX-27.0", "kind": "sdk", "sha256": shaf(f"{DL}/xcode-27-cirrus/sdks/MacOSX.platform/Developer/SDKs/MacOSX.sdk/SDKSettings.json"), "produced_on": "upstream-download", "provenance": prov("public Cirrus tart image of Xcode 27.0 (sha256 is of SDKSettings.json)")},
    {"id": "llvm-23.1.3-clang", "kind": "toolchain", "sha256": shaf(LLVM + "/clang"), "produced_on": "upstream-download", "provenance": prov("LLVM 23.1.3 Linux X64 release (clang, ld64.lld, dsymutil, llvm-lipo)")},
    {"id": "rcodesign-0.29.0", "kind": "dependency", "sha256": shaf(RC), "produced_on": "upstream-download", "provenance": prov("apple-codesign 0.29.0 x86_64-unknown-linux-musl release binary")},
    {"id": "throwaway-development-identity", "kind": "credential-reference", "sha256": shaf(f"{S}/ident/dev.pem"), "produced_on": "linux-x86_64", "provenance": prov("scripts/repro-signed/ident.py via scripts/signing/fake_apple.py: a throwaway CA and certificate, no Apple account (sha256 is of the certificate; the key stays in scratch)")}]
tools = [{"name": n, "version": v, "sha256": shaf(p)} for n, v, p in (("clang", "LLVM 23.1.3", LLVM + "/clang"), ("ld64.lld", "LLVM 23.1.3", LLVM + "/ld64.lld"), ("dsymutil", "LLVM 23.1.3", LLVM + "/dsymutil"), ("rcodesign", "apple-codesign 0.29.0", RC))]
neg = lambda i, st, d, c, e: {"id": i, "stage": st, "description": d, "command_id": c, "expected_failure": e, "result": "pass" if rc[c] == 1 else "fail"}
ok = lambda *c: "pass" if all(rc[x] == 0 for x in c) and rc["compare-fixed"] == 0 else "fail"
ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-112", "created_utc": now,
      "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
      "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": False}, "tools": tools, "inputs": inputs, "commands": cmds, "outputs": outputs,
      "stages": {
          "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "one Objective-C fixture; no project ingestion"},
          "compile": {"status": ok("verdict"), "command_ids": ["compare-fixed", "verdict"], "output_ids": ids("MacOS-Demo") + ids("app-Demo"), "reason": "iOS arm64 and macOS arm64+x86_64 objects; the debug info is path-free only with prefix maps (control: compare-nomap)"},
          "link": {"status": ok("verdict"), "command_ids": ["compare-fixed", "verdict"], "output_ids": ids("MacOS-Demo"), "reason": "ld64.lld with -oso_prefix; llvm-lipo for the fat macOS executable"},
          "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no asset catalogue, nib or strings in the fixture; Info.plist ordering is covered under packaging"},
          "packaging": {"status": ok("verdict"), "command_ids": ["compare-fixed", "verdict"], "output_ids": ids("xcarchive") + ids("export-Demo.ipa") + ids("Demo-mac.zip") + ids("Demo.dmg") + ids("Info.plist"), "reason": ".app, .xcarchive with dSYM, .ipa, .zip and a UDIF .dmg"},
          "signing": {"status": ok("verdict"), "command_ids": ["compare-default", "compare-fixed", "compare-tsa", "verdict"], "output_ids": ids("CodeResources") + ids("MacOS-Demo") + ids("Demo.dmg"), "reason": "rcodesign with a throwaway development identity; identical only with --signing-time pinned; the signing time, a time-stamp token and what they feed are the only differences otherwise"},
          "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
          "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple notarisation or installer-package signing"}},
      "negative_tests": [neg("neg-default-signing-time", "signing", "Two builds with the default signing time (now) must differ", "compare-default", "executables, .ipa, .zip and .dmg differ; every difference is classified"),
                         neg("neg-time-stamp-token", "signing", "Two builds with a local RFC 3161 time-stamp server must differ in the token", "compare-tsa", "CMS unsignedAttrs differ"),
                         neg("neg-no-prefix-map", "link", "Two builds from different directories without prefix maps must differ", "compare-nomap", "build directory in the debug info changes the executable"),
                         neg("neg-no-normalisation", "packaging", "Info-ZIP and an unpinned xorriso staging tree must differ", "compare-naive", "zip entry times and .dmg directory records differ")],
      "coverage": [], "conclusion": {"result": "partial", "statement": "Signed iOS .app/.xcarchive/.ipa and macOS .app/.zip/.dmg (rcodesign, throwaway development identity, no network) are byte-identical across two builds from different directories, times and source mtimes once --signing-time is pinned, SOURCE_DATE_EPOCH is set, paths are prefix-mapped and the zip and dmg staging times are fixed. Without the pin the only differences are the CMS signing time, the RSA signature over it, the CodeDirectory digests that follow from a changed contained executable, and an RFC 3161 token. Not shown: Apple codesign or timestamp server, productsign/.pkg signing, notarisation, Swift sources, runtime."}}
import jsonschema; jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev); print("schema ok")
bad = [c for c in cmds if c["id"].startswith(("selftest", "verdict")) and c["exit_code"]] + [n for n in ev["negative_tests"] if n["result"] != "pass"]
if bad: sys.exit(f"failed checks: {bad}")
open(OUT, "w").write(json.dumps(ev, indent=2) + "\n")
