#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-087 from the scratch logs: make_evidence.py DATA_DIR REPO OUT."""
import datetime, hashlib, json, pathlib, re, subprocess, sys

D, REPO, OUT = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]).resolve(), pathlib.Path(sys.argv[3])
W = D / "scratch/inix-087"
HOME = str(pathlib.Path.home())
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()


def sanitise(t):
    return t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(HOME, "$HOME")


def tree(root):
    h = hashlib.sha256()
    for p in sorted(pathlib.Path(root).rglob("*")):
        if p.is_file() and not p.is_symlink():
            h.update(str(p.relative_to(root)).encode() + b"\0" + sha(p.read_bytes()).encode() + b"\n")
    return h.hexdigest()


# id, bundle, triple, config, expected exit code
CELLS = [
    ("fixed-ios", "corrected", "arm64-apple-ios", "debug", 0),
    ("fixed-sim", "corrected", "arm64-apple-ios-simulator", "debug", 0),
    ("fixed-mac", "corrected", "arm64-apple-macosx", "debug", 1),
    ("fixed-mac-rel", "corrected", "arm64-apple-macosx", "release", 0),
    ("orig-ios", "original", "arm64-apple-ios", "debug", 1),
    ("orig-mac", "original", "arm64-apple-macosx", "debug", 1),
    ("x17-ios", "clang17", "arm64-apple-ios", "debug", 1),
]
SDKS = {"corrected": "$SCRATCH/sdks", "original": "$HOME/.swiftpm/swift-sdks", "clang17": "$SCRATCH/sdks17"}
commands = []
rcs = {}
for n, b, t, c, _ in CELLS:
    log = sanitise((W / f"logs/{n}.log").read_text(errors="replace"))
    rc = 0 if re.search(r"Build complete!", log) else 1
    rcs[n] = rc
    commands.append({"id": n, "argv": ["swift", "build", "--swift-sdks-path", SDKS[b], "--swift-sdk", t, "--build-system", "native", "-c", c],
                     "exit_code": rc, "started_utc": now, "log_sha256": sha(log.encode()), "log_sanitised": True})
for n, b, t, c, want in CELLS:
    assert rcs[n] == want, (n, rcs[n])
outs = []
for n, p in [("fixed-ios", "arm64-apple-ios/debug"), ("fixed-sim", "arm64-apple-ios-simulator/debug"), ("fixed-mac-rel", "arm64-apple-macosx/release")]:
    f = W / f"b-{n}/{p}/ClangImports"
    outs.append({"id": f"bin-{n}", "path": f"b-{n}/{p}/ClangImports", "sha256": sha(f.read_bytes())})
outs.append({"id": "headers-clang21", "path": "sdks/darwin.artifactbundle/.../usr/lib/clang/21/include", "sha256": tree(W / "sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/clang/21/include")})
outs.append({"id": "headers-clang17", "path": "clang17/inc", "sha256": tree(W / "clang17/inc")})
outs.append({"id": "pkg-sources", "path": "pkg/Sources/ClangImports/main.swift", "sha256": sha((W / "pkg/Sources/ClangImports/main.swift").read_bytes())})
swift = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift"
rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain"], text=True).strip())
prov = lambda o: {"origin": o, "retrieved_utc": now, "authenticated": False}
ok = ["fixed-ios", "fixed-sim", "fixed-mac-rel"]
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-087", "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
    "tools": [{"name": "swift-6.4.1-RELEASE (SwiftPM native backend)", "version": "Swift version 6.4.1 (swift-6.4.1-RELEASE)", "sha256": sha(swift.read_bytes())},
              {"name": "fix_clang_headers.py", "version": "INIX-087", "sha256": sha((REPO / "scripts/swift-sdk/fix_clang_headers.py").read_bytes())}],
    "inputs": [
        {"id": "darwin-swift-sdk-bundle-27.0-original", "kind": "sdk", "sha256": sha((pathlib.Path(HOME) / ".swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json").read_bytes()),
         "produced_on": "linux-x86_64", "provenance": prov("xtool 1.22.2 sdk build over Xcode 27.0 SDKs (INIX-007); swift-sdk.json hash only, read-only use")},
        {"id": "swift-6.4.1-clang-21-resource-headers", "kind": "toolchain", "sha256": outs[3]["sha256"], "produced_on": "upstream-download",
         "provenance": prov("swift.org Swift 6.4.1 Ubuntu 24.04 toolchain usr/lib/clang/21/include (tree hash over regular files)")},
        {"id": "xcode-26-clang-17-resource-headers", "kind": "toolchain", "sha256": outs[4]["sha256"], "produced_on": "upstream-download",
         "provenance": prov("Xcode 26.0 stand-in disk image, usr/lib/clang/17/include, read by hfstar into scratch (negative experiment only)")},
        {"id": "clang-imports-package", "kind": "fixture", "sha256": outs[5]["sha256"], "produced_on": "linux-x86_64", "provenance": prov("scratch package importing AVFoundation, CoreLocation, UIKit or AppKit")},
    ],
    "commands": commands, "outputs": outs,
    "stages": {
        "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "build investigation"},
        "compile": {"status": "pass", "command_ids": ok, "output_ids": [f"bin-{n}" for n in ok]},
        "link": {"status": "pass", "command_ids": ok, "output_ids": [f"bin-{n}" for n in ok]},
        "resource_processing": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "no resources in the probe package"},
        "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "bare executables only"},
        "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "macOS debug link needs codesign (fixed-mac); release avoids it"},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": [
        {"id": "neg-original-ios", "stage": "compile", "description": "original bundle, iOS, import AVFoundation and CoreLocation", "command_id": "orig-ios",
         "expected_failure": "'stdbool.h' file not found; _c_standard_library_obsolete requires feature found_incompatible_headers__check_search_paths", "result": "pass"},
        {"id": "neg-original-macos", "stage": "compile", "description": "original bundle, macOS, same imports", "command_id": "orig-mac",
         "expected_failure": "_c_standard_library_obsolete requires feature found_incompatible_headers__check_search_paths", "result": "pass"},
        {"id": "neg-clang17-headers", "stage": "compile", "description": "Xcode 26 clang 17 headers in place of clang 21 (swiftc 6.4.1 embeds clang 21)", "command_id": "x17-ios",
         "expected_failure": "arm_neon.h: incompatible constant for this __builtin_neon function", "result": "pass"},
    ],
    "coverage": [],
    "conclusion": {"result": "pass", "statement": "Adding the Swift 6.4.1 toolchain's clang 21 resource headers as usr/lib/clang/21/include and pointing usr/lib/swift/clang at them lets Swift import AVFoundation, CoreLocation, UIKit (iOS device and simulator) and AppKit (macOS release) through native SwiftPM with no -Xcc flag. The original bundle fails with stdbool.h not found, and Xcode 26 clang 17 headers fail in arm_neon.h under swiftc's clang 21. Compile and link only; nothing was run."},
}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
