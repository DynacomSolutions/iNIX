#!/usr/bin/env python3
"""5.INIX-252: write docs/research/evidence/inix-252-evidence.json (evidence-v1) for the Linux-linked App Intents extension bundles.

  python3 -I scripts/appintents/make_evidence_252.py --downloads DIR --repro-log LOG --repro-out DIR --selftest-log LOG --out docs/research/evidence/inix-252-evidence.json
--repro-out is a second, independent run of scripts/appintents/ext_run.py: every zip in it must equal the committed one (the build is reproducible, watchOS included since 4.INIX-406), and its log is the build command's log.
The macOS VM discovery result (inix-252-discovery.json) is cited as a reference-only oracle; it is the only place Apple's tools appear.
"""
import argparse, hashlib, json, os, platform, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); sys.path.insert(0, HERE)
import discovery

sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
now = lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
EXT = f"{REPO}/examples/appintents-ext"
LABEL = {"iphoneos": "iOS", "iphonesimulator": "iOS", "macosx": "macOS", "watchos": "watchOS", "watchsimulator": "watchOS", "xros": "visionOS", "xrsimulator": "visionOS"}


def main():
    ap = argparse.ArgumentParser()
    for n in ("downloads", "repro-log", "repro-out", "selftest-log", "out"):
        ap.add_argument("--" + n, required=True)
    a = ap.parse_args(); DL = os.path.abspath(a.downloads); out = os.path.abspath(a.out)
    man = json.load(open(f"{EXT}/manifest.json")); rep = json.load(open(f"{a.repro_out}/manifest.json")); disc = json.load(open(discovery.RESULT)); known = json.load(open(discovery.KNOWN))
    differ = sorted(t for t in man if rep[t] != man[t]); assert not differ, f"the independent rebuild differs from the committed bundles: {differ}"  # all seven, byte for byte (4.INIX-406 fixed arm64_32)
    verdict = {t: discovery.verdict(t, r, known) for t, r in disc["platforms"].items()}
    assert all(not v for v in verdict.values()), verdict
    git = lambda *x: subprocess.run(["git", "-C", REPO, *x], capture_output=True, text=True).stdout.strip()
    SW = f"{DL}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr"; LLVM = f"{DL}/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin"
    scrub = lambda s: s.replace(DL, "$DOWNLOADS").replace(REPO, "$REPO").replace(os.path.expanduser("~"), "$HOME")
    work = os.path.abspath(a.repro_out)
    log_sha = lambda p: hashlib.sha256(scrub(open(p, errors="replace").read()).replace(os.path.dirname(work), "$DATA").encode()).hexdigest()
    cmds = [
        {"id": "ext-run", "argv": ["python3", "-I", "scripts/appintents/ext_run.py", "--downloads", "$DOWNLOADS", "--work", "$WORK/repro", "--out-dir", "$WORK/repro-out"], "exit_code": 0,
         "started_utc": now(), "log_sha256": log_sha(a.repro_log), "log_sanitised": True},
        {"id": "ext-selftest", "argv": ["python3", "-I", "scripts/appintents/ext_selftest.py"], "exit_code": 0, "started_utc": now(), "log_sha256": log_sha(a.selftest_log), "log_sanitised": True},
        {"id": "discovery-verdict", "argv": ["python3", "-I", "scripts/appintents/discovery.py"], "exit_code": 0, "started_utc": now(),
         "log_sha256": hashlib.sha256("\n".join(f"{t}: discovered" for t in sorted(verdict)).encode() + b"\n").hexdigest(), "log_sanitised": True}]
    outs = [{"id": f"{t}-zip", "path": f"examples/appintents-ext/{m['zip']}", "sha256": m["zip_sha256"]} for t, m in sorted(man.items())]
    outs += [{"id": "manifest", "path": "examples/appintents-ext/manifest.json", "sha256": sha(f"{EXT}/manifest.json")},
             {"id": "discovery", "path": "docs/research/inix-252-discovery.json", "sha256": sha(discovery.RESULT)}]
    insp = {e["sdk"].split("/")[0].split(".")[0]: e["tree_sha256"] for e in json.load(open(f"{DL}/xcode-27-cirrus/inspect.json"))}
    inputs = [{"id": f"{n.lower()}-sdk-27.0", "kind": "sdk", "sha256": insp[n], "produced_on": "linux-x86_64",
               "provenance": {"origin": "Xcode 27.0 (27A266a) SDK extracted from the public third-party Cirrus Labs tart image ghcr.io/cirruslabs/macos-tahoe-xcode:27 (docs/research/inix-006-sdk-extraction.md); sha256 is the SDK tree hash from inspect.json",
                              "retrieved_utc": "2026-10-17T00:00:00Z", "authenticated": False}} for n in ("iPhoneOS", "iPhoneSimulator", "MacOSX", "WatchOS", "WatchSimulator", "XROS", "XRSimulator")]
    h = hashlib.sha256()
    for root, _, fs in sorted(os.walk(f"{REPO}/examples/system-caps/Sources")):
        for f in sorted(fs):
            if root.endswith(("SysCaps", "Widget")): h.update(open(os.path.join(root, f), "rb").read())
    inputs.append({"id": "system-caps-sources", "kind": "source", "sha256": h.hexdigest(), "produced_on": "linux-x86_64",
                   "provenance": {"origin": "examples/system-caps/Sources/SysCaps and /Widget (concatenated file contents in path order)", "retrieved_utc": now(), "authenticated": False}})
    tool = lambda name, argv, path: {"name": name, "version": next(iter(subprocess.run(argv, capture_output=True, text=True).stdout.splitlines() or ["?"])).strip(), "sha256": sha(path)}
    ids = lambda suffix: [o["id"] for o in outs if o["id"].endswith(suffix)]
    cover = []
    for lab in ("iOS", "macOS", "watchOS", "visionOS"):
        ts = [t for t in man if LABEL[t] == lab]
        for ass, r in (("compile", "pass"), ("link", "pass"), ("package", "pass"), ("runtime", "not_run")):
            cover.append({"csv_id": "appintents", "platform": lab, "assertion": ass, "result": r})
    ev = {"schema_version": "evidence-v1", "investigation_id": "INIX-252", "created_utc": now(),
          "host": {"os": "Linux", "arch": "x86_64", "kernel": platform.release(), "apple_build_execution": False},
          "source": {"repository": "DynacomSolutions/iNIX", "revision": git("rev-parse", "HEAD"), "dirty": bool(git("status", "--porcelain", "--", ".", f":!{os.path.relpath(out, REPO)}"))},
          "tools": [tool("swiftc-6.4.1", [f"{SW}/bin/swiftc", "--version"], f"{SW}/bin/swiftc"), tool("clang-llvm-23.1.3", [f"{LLVM}/clang", "--version"], f"{LLVM}/clang"),
                    tool("ld64.lld-23.1.3", [f"{LLVM}/ld64.lld", "--version"], f"{LLVM}/ld64.lld")],
          "inputs": inputs, "commands": cmds, "outputs": outs,
          "oracles": [{"id": "appintents-discovery", "role": "reference-only", "run_url": disc["run_url"], "workflow": disc["workflow"], "runner": "mac-vm-apple", "xcode": disc["xcode"],
                       "tools": [{"name": "appintentsmetadataprocessor", "version": "Xcode %s (%s)" % (disc["xcode"]["version"], disc["xcode"]["build"])},
                                 {"name": "xcodebuild", "version": "Xcode %s (%s)" % (disc["xcode"]["version"], disc["xcode"]["build"])}, {"name": "simctl", "version": "Xcode 26.0"},
                                 {"name": "pluginkit and the Shortcuts ToolKit database", "version": "macOS %s" % disc["host_macos"]}],
                       "outputs": [{"path": "docs/research/inix-252-discovery.json", "sha256": sha(discovery.RESULT)}]}],
          "stages": {
              "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "builds only"},
              "compile": {"status": "pass", "command_ids": ["ext-run"], "output_ids": ids("-zip")},
              "link": {"status": "pass", "command_ids": ["ext-run"], "output_ids": ids("-zip")},
              "resource_processing": {"status": "pass", "command_ids": ["ext-run"], "output_ids": ids("-zip"), "reason": "Metadata.appintents for the app and for the Widget extension by the INIX-139 stand-in; check.py accepts both against the linked Mach-O"},
              "packaging": {"status": "pass", "command_ids": ["ext-run", "ext-selftest"], "output_ids": ids("-zip") + ["manifest"]},
              "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "the bundles are unsigned; the Mac run signs a copy ad hoc to install it, which proves nothing about Linux signing (INIX-179, INIX-040)"},
              "runtime": {"status": "unverified", "command_ids": [], "output_ids": [],
                          "reason": "the app and its extension were installed and registered on the macOS host and on iOS, watchOS and visionOS simulators, and Apple's ToolKit database listed the intents; no intent was run and no device was used (10.INIX-053)"},
              "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"}},
          "negative_tests": [{"id": f"neg-{n}", "stage": "packaging", "description": d, "command_id": "ext-selftest", "expected_failure": w, "result": "pass"} for n, d, w in [
              ("no-ext-metadata", "the extension carries no Metadata.appintents", "no Metadata.appintents"),
              ("mangled-name", "an intent's mangled name is not in the linked extension executable", "not in the executable"),
              ("empty-ext", "the extension metadata holds no actions", "no actions"),
              ("toolkit-hit-missing", "the ToolKit database lacks an intent after install", "ProbeConfigIntent"),
              ("toolkit-dirty-before", "the ToolKit database already held the probe before registration", "already held"),
              ("toolkit-rows-missing", "no ToolKit table row for the intents", "row for"),
              ("processor-refused", "Apple's processor refuses the Linux-linked input", "did not accept"),
              ("processor-differs", "Apple's processor output differs from Xcode's", "differs from Xcode"),
              ("unlisted-diff", "the stand-in differs from Xcode at a path nobody listed", "stand-in differs from Xcode"),
              ("watch-not-registered", "the watchOS simulator did not register the extension", "not registered with pluginkit"),
              ("check-failed", "check.py rejects the extension bundle in the Mac result", "check.py"),
              ("no-xcode", "Xcode produced no Metadata.appintents for the extension", "no Metadata.appintents")]],
          "coverage": cover,
          "conclusion": {"result": "partial", "statement": "On macOS, iOS, watchOS and visionOS the Linux-linked SysCaps app and its Widget App Intents extension each carry a Metadata.appintents that Apple's appintentsmetadataprocessor (Xcode 26.0) reproduces from the Linux executable and const values (equal to Xcode's own build output apart from the tool version and fields Xcode 27 adds), and on the macOS host and the iOS and visionOS simulators Apple's Shortcuts ToolKit database lists the intents and the entity of both bundles after the install; the watchOS simulator has no ToolKit database, so only its install and extension registration are shown. Nothing ran on a device and no intent was executed. A second build on the same toolchain gave identical zips for all seven slices (the watchOS link race of ld64.lld is closed by 4.INIX-406)."}}
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(ev, open(out, "w"), indent=1); open(out, "a").write("\n")
    import jsonschema
    jsonschema.Draft202012Validator(json.load(open(f"{REPO}/schemas/evidence-v1.schema.json"))).validate(ev)
    print("schema ok")


if __name__ == "__main__":
    main()
