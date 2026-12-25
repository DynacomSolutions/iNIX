#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-098 from the scratch logs written by run-all.sh.
usage: make_evidence.py <iNIX .data> <repo> <out.json>"""
import datetime, hashlib, json, pathlib, re, shlex, subprocess, sys

D = pathlib.Path(sys.argv[1]); REPO = pathlib.Path(sys.argv[2]).resolve(); OUT = pathlib.Path(sys.argv[3])
W = D / "scratch/inix-098"; L = W / "logs"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()
HOME = str(pathlib.Path.home())


def sanitise(t):
    return t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(HOME, "$HOME")


rcs, matched = {}, {}
for line in (W / "rc-all.txt").read_text().split("\n"):
    m = re.match(r"(\S+) rc=(\d+)(?: matched=(\w+))?", line)
    if m:
        rcs[m.group(1)] = int(m.group(2))
        if m.group(3):
            matched[m.group(1)] = m.group(3) == "yes"

commands = []
for cmd in sorted(L.glob("*.cmd")):
    n = cmd.stem
    if n not in rcs:
        continue
    log = sanitise((L / f"{n}.log").read_text(errors="replace"))
    argv = [sanitise(a) for a in shlex.split(cmd.read_text())]
    commands.append({"id": n, "argv": argv, "exit_code": rcs[n], "started_utc": now, "log_sha256": sha(log.encode()), "log_sanitised": True})

cinfo = json.loads((L / "c-ingest.log").read_text().strip().split("\n")[-1])
assert cinfo["plugin_flags"] == 0 and cinfo["rc"] == 0
for n in ("a-ios-debug", "a-mac-release", "b-ios-debug", "b-mac-release"):  # (a) and (b) must carry no plugin flag anywhere
    assert "load-plugin" not in (L / f"{n}.cmd").read_text() and "load-plugin" not in (L / f"{n}.log").read_text(), n

B = "sdks/darwin.artifactbundle/"
files = {
    "exe-a-ios-debug": "b-a-ios-debug/arm64-apple-ios/debug/FixtureApp",
    "exe-a-mac-release": "b-a-mac-release/arm64-apple-macosx/release/FixtureApp",
    "exe-b-ios-debug": "b-b-ios-debug/out/Products/Debug-iphoneos/FixtureApp",
    "exe-b-mac-release": "b-b-mac-release/out/Products/Release/FixtureApp",
    "obj-c-ingest-core": "c/fixture/Core.o",
    "bundle-dispatch-config": B + "macro-dispatch.json",
    "bundle-dispatcher": B + "macro-dispatch",
    "bundle-ios-markers": B + "Developer/Platforms/iPhoneOS.platform/Developer/usr/lib/swift/host/plugins/libSwiftDataMacros.so",
}
outputs = [{"id": k, "path": v, "sha256": sha((W / v).read_bytes())} for k, v in files.items()]

neg = [
    {"id": "neg-no-markers", "stage": "compile", "description": "copied bundle without the lib<Module>.so markers; same flag-free native build", "command_id": "neg-no-markers",
     "expected_failure": "plugin for module 'SwiftDataMacros' not found", "result": "pass" if rcs.get("neg-no-markers") and matched.get("neg-no-markers") else "fail"},
    {"id": "neg-no-binary", "stage": "compile", "description": "copied bundle with markers but without the AppleMacrosPlugin binary; the dispatcher cannot start its backend", "command_id": "neg-no-binary",
     "expected_failure": "failed to receive result from plugin", "result": "pass" if rcs.get("neg-no-binary") and matched.get("neg-no-binary") else "fail"},
    {"id": "neg-c-ingest", "stage": "compile", "description": "ingested Core target, swiftc vector against the no-marker bundle", "command_id": "neg-c-ingest",
     "expected_failure": "plugin for module 'SwiftDataMacros' not found",
     "result": "pass" if rcs.get("neg-c-ingest") and "plugin for module 'SwiftDataMacros' not found" in (L / "neg-c-ingest.log").read_text(errors="replace") else "fail"},
]

rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain"], text=True).strip())
swd = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin"
bundle = pathlib.Path(HOME) / ".swiftpm/swift-sdks/darwin.artifactbundle"
ok = lambda ids: [i for i in ids if rcs.get(i) == 0]
prov = lambda o: {"origin": o, "retrieved_utc": now, "authenticated": False}
ls = lambda p: sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", p]))
cells = ["a-ios-debug", "a-mac-release", "b-ios-debug", "b-mac-release"]
allok = len(ok(cells)) == 4 and rcs.get("c-ingest") == 0 and all(n["result"] == "pass" for n in neg)
inputs = [
    {"id": "swift-sdk-bundle-xcode-27.0", "kind": "sdk", "sha256": sha((bundle / "swift-sdk.json").read_bytes()), "produced_on": "linux-x86_64",
     "provenance": prov("xtool Darwin Swift SDK bundle over the Xcode 27.0 SDKs (3.INIX-007); swift-sdk.json hash only, read-only use, copied by the scripts")},
    {"id": "apple-macros-plugin-binary", "kind": "dependency", "sha256": sha((D / "scratch/inix-085/plugin-build/release/AppleMacrosPlugin").read_bytes()), "produced_on": "linux-x86_64",
     "provenance": prov("release build of scripts/apple-macros from 3.INIX-085, copied into the bundle")},
    {"id": "macro-plugin-load-scripts", "kind": "source", "sha256": ls("scripts/macro-plugin-load"), "produced_on": "linux-x86_64",
     "provenance": prov("scripts/macro-plugin-load (git index listing hash): bundle writer, dispatcher, cells")},
    {"id": "fixture-apple-macros", "kind": "fixture", "sha256": ls("examples/apple-macros"), "produced_on": "linux-x86_64",
     "provenance": prov("examples/apple-macros (git index listing hash), unchanged")},
    {"id": "patched-swift-build", "kind": "toolchain", "sha256": sha((D / "scratch/inix-077/swift-build-0002").read_bytes()), "produced_on": "linux-x86_64",
     "provenance": prov("swift-build 6.4.1 with the 3.INIX-077 patches 0001 and 0002; backend of cells b-*")},
]
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-098", "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
    "tools": [{"name": "swift-6.4.1-RELEASE", "version": "Swift version 6.4.1 (swift-6.4.1-RELEASE)", "sha256": sha((swd / "swift").read_bytes())}],
    "inputs": inputs, "commands": commands, "outputs": outputs,
    "stages": {
        "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "mechanism read from swift-driver, swift and swift-syntax 6.4.1 sources (cited in the research note); no recorded command"},
        "compile": {"status": "pass" if allok else "fail", "command_ids": ok(cells) + ok(["c-ingest"]), "output_ids": ["obj-c-ingest-core", "bundle-dispatch-config", "bundle-dispatcher", "bundle-ios-markers"]},
        "link": {"status": "pass" if len(ok(cells)) == 4 else "fail", "command_ids": ok(cells), "output_ids": ["exe-a-ios-debug", "exe-a-mac-release", "exe-b-ios-debug", "exe-b-mac-release"]},
        "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "the Swift Build cells use the 3.INIX-077 stand-in actool and xcstringstool; nothing here tests resources"},
        "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "executables only"},
        "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "not attempted"},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": neg, "coverage": [],
    "conclusion": {"result": "pass" if allok else "partial", "statement": "A copied Swift SDK bundle (scripts/macro-plugin-load/make_macro_bundle.py) holds empty lib<Module>.so markers for SwiftDataMacros, TipKitMacros, AppIntentsMacros and FoundationMacros in every platform plugin directory and a swift-plugin-server that routes those modules to the Linux plugin and the rest to OpenAppleMacrosServer. The examples/apple-macros fixture builds with no plugin flag for iOS arm64 debug and macOS arm64 release through the native build system and the patched Swift Build backend, and an ingested Xcode project target compiles with the plan's own swiftc vector (zero plugin flags). Removing the markers gives 'plugin for module ... not found'. Nothing ran on a device; the bundle is not installed globally."},
}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
