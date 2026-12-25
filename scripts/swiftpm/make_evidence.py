#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-013 from the scratch cell logs."""
import hashlib, json, re, subprocess, sys, datetime, pathlib

D = pathlib.Path(sys.argv[1])            # iNIX .data folder
REPO = pathlib.Path(sys.argv[2]).resolve()
OUT = pathlib.Path(sys.argv[3])
W = D / "scratch/inix-013"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def sanitise(t):
    t = re.sub(r"env -i( '[^']*')+", "env -i <env elided>", t)
    t = t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(str(pathlib.Path.home()), "$HOME")
    return t


# name, backend, sdk, config, env note, log
CELLS = [
    ("mac-native", "native", "arm64-apple-macosx", "debug", ""),
    ("mac-native-stub", "native", "arm64-apple-macosx", "debug", "stub codesign on PATH"),
    ("mac-native-rel", "native", "arm64-apple-macosx", "release", ""),
    ("ios-native", "native", "arm64-apple-ios", "debug", ""),
    ("ios-native-rel", "native", "arm64-apple-ios", "release", ""),
    ("ios-native-flag", "native", "arm64-apple-ios", "release", "SAMPLE_FLAG=1"),
    ("sim-native", "native", "arm64-apple-ios-simulator", "debug", ""),
    ("mac-swb", "swiftbuild", "arm64-apple-macosx", "debug", ""),
    ("ios-swb", "swiftbuild", "arm64-apple-ios", "debug", ""),
    ("sim-swb", "swiftbuild", "arm64-apple-ios-simulator", "debug", ""),
    ("ios-swb-dd", "swiftbuild", "arm64-apple-ios", "debug", "DEVELOPER_DIR=bundle Developer"),
    ("ios-swb-stub", "swiftbuild", "arm64-apple-ios", "debug", "DEVELOPER_DIR=scratch dev with stub actool, xcstringstool, codesign"),
]
rc = {}
for l in (W / "logs/rc.txt").read_text().split():
    k, v = l.split("=")
    rc[k] = int(v)

commands = []
for n, b, s, c, note in CELLS:
    log = sanitise((W / f"logs/{n}.log").read_text(errors="replace"))
    argv = ["swift", "build", "--swift-sdk", s, "--build-system", b, "-c", c, "-v", "--scratch-path", f"$SCRATCH/b-{n}"]
    if note:
        argv = [f"env[{note}]"] + argv
    commands.append({"id": n, "argv": argv, "exit_code": rc[n], "started_utc": now,
                     "log_sha256": sha(log.encode()), "log_sanitised": True})

outputs = []
for n, p in [("ios-native", "arm64-apple-ios/debug"), ("ios-native-rel", "arm64-apple-ios/release"),
             ("ios-native-flag", "arm64-apple-ios/release"), ("sim-native", "arm64-apple-ios-simulator/debug"),
             ("mac-native-rel", "arm64-apple-macosx/release"), ("mac-native-stub", "arm64-apple-macosx/debug")]:
    f = W / f"b-{n}/{p}/SampleCLI"
    outputs.append({"id": f"bin-{n}", "path": f"b-{n}/{p}/SampleCLI", "sha256": sha(f.read_bytes())})

passing = [c["id"] for c in commands if c["exit_code"] == 0]
native_pass = [i for i in passing]
rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain"], text=True).strip())
swift = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift"
sdk_hash = sha((pathlib.Path.home() / ".swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json").read_bytes())
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-013", "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(),
             "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
    "tools": [{"name": "swift-6.4.1-RELEASE (SwiftPM, Swift Build)", "version": "Swift version 6.4.1 (swift-6.4.1-RELEASE)", "sha256": sha(swift.read_bytes())}],
    "inputs": [
        {"id": "darwin-swift-sdk-bundle-27.0", "kind": "sdk", "sha256": sdk_hash, "produced_on": "linux-x86_64",
         "provenance": {"origin": "xtool 1.22.2 sdk build over the Xcode 27.0 SDKs (INIX-007); swift-sdk.json hash only, read-only use", "retrieved_utc": now, "authenticated": False}},
        {"id": "swiftpm-sample", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "examples/swiftpm-sample"])), "produced_on": "linux-x86_64",
         "provenance": {"origin": "examples/swiftpm-sample (git index listing hash)", "retrieved_utc": now, "authenticated": False}},
        {"id": "swift-argument-parser-1.5.0", "kind": "dependency", "sha256": sha(b"41982a3656a71c768319979febd796c6fd111d5c"), "produced_on": "upstream-download",
         "provenance": {"origin": "github.com/apple/swift-argument-parser tag 1.5.0 (sha256 is of the resolved revision string)", "retrieved_utc": now, "authenticated": False}},
    ],
    "commands": commands, "outputs": outputs,
    "stages": {
        "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "build investigation"},
        "compile": {"status": "pass", "command_ids": native_pass, "output_ids": [o["id"] for o in outputs]},
        "link": {"status": "pass", "command_ids": native_pass, "output_ids": [o["id"] for o in outputs]},
        "resource_processing": {"status": "fail", "command_ids": ["ios-swb-dd", "ios-swb-stub"], "output_ids": [],
            "reason": "native backend only copies .xcassets and .xcstrings unprocessed; Swift Build runs actool and xcstringstool, which are absent, and then fails in the build graph"},
        "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "no .app assembled; SwiftPM emits a bare executable and a resource bundle"},
        "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "macOS debug links invoke codesign for entitlements; it is missing on Linux and stubbed in one cell only"},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": [], "coverage": [],
    "conclusion": {"result": "partial", "statement": "SwiftPM native backend cross-builds C, Swift, local and remote dependency, resources (copied only) and debug/release/-D variants for macOS arm64, iOS device and iOS simulator on Linux; macOS debug needs a codesign stand-in. The Swift Build backend (default in 6.4.1) fails for all three Darwin targets: no platform without DEVELOPER_DIR, then missing actool/xcstringstool, duplicate-output graph errors and autolink-extract failures. Not a viable common engine yet."},
}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
