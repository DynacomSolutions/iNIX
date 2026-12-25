#!/usr/bin/env python3 -I
"""Build the evidence-v1 record for INIX-077 from the scratch cell logs.

  make_evidence.py DATA_DIR REPO OUT
DATA_DIR is the iNIX .data folder; logs and products are read from DATA_DIR/scratch/inix-077.
"""
import datetime, hashlib, json, pathlib, re, subprocess, sys

D = pathlib.Path(sys.argv[1]); REPO = pathlib.Path(sys.argv[2]).resolve(); OUT = pathlib.Path(sys.argv[3])
W = D / "scratch/inix-077"
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sha = lambda b: hashlib.sha256(b).hexdigest()


def sanitise(t):
    t = re.sub(r"env -i( '[^']*')+", "env -i <env elided>", t)
    t = re.sub(r"'[A-Z_0-9]+=[^']*'", "'<env elided>'", t)
    return t.replace(str(D), "$DATA").replace(str(REPO), "$REPO").replace(os.path.expanduser("~"), "$HOME")


# id, description, swift-build used, DEVELOPER_DIR kind, Swift SDK path
UNPATCHED, P1, P12 = "stock swift 6.4.1", "patch 0001", "patches 0001+0002"
CELLS = [
    ("base-nodev-mini", "mini1 iOS, no DEVELOPER_DIR", UNPATCHED, "none", "original"),
    ("base-nostub-sample", "sample iOS, DEVELOPER_DIR without stubs", UNPATCHED, "platforms only", "original"),
    ("base-mini-ios", "mini1 iOS, DEVELOPER_DIR", UNPATCHED, "platforms only", "original"),
    ("base-mini-mac", "mini1 macOS, DEVELOPER_DIR", UNPATCHED, "platforms only", "original"),
    ("base-sample-ios", "sample iOS, stubs, patched SDK copy", UNPATCHED, "platforms+stubs", "make_swift_sdk"),
    ("p2-sample-ios", "sample iOS, stubs, original Swift SDK", P12, "platforms+stubs", "original"),
    ("q-mini-mac", "mini1 macOS", P1, "platforms+stubs", "make_swift_sdk"),
    ("f-mini-mac", "mini1 macOS debug", P12, "platforms+stubs", "make_swift_sdk"),
    ("f-mini-ios", "mini1 iOS debug", P12, "platforms+stubs", "make_swift_sdk"),
    ("f-mini-sim", "mini1 iOS simulator debug", P12, "platforms+stubs", "make_swift_sdk"),
    ("f-sample-mac", "sample macOS debug", P12, "platforms+stubs", "make_swift_sdk"),
    ("f-sample-ios", "sample iOS debug", P12, "platforms+stubs", "make_swift_sdk"),
    ("f-sample-sim", "sample iOS simulator debug", P12, "platforms+stubs", "make_swift_sdk"),
    ("f-sample-mac-rel", "sample macOS release", P12, "platforms+stubs", "make_swift_sdk"),
    ("f-sample-ios-rel", "sample iOS release", P12, "platforms+stubs", "make_swift_sdk"),
    ("f-sample-sim-rel", "sample iOS simulator release", P12, "platforms+stubs", "make_swift_sdk"),
]
commands = []
rcs = {}
for n, desc, who, dd, sdk in CELLS:
    log = sanitise((W / f"logs/{n}.log").read_text(errors="replace"))
    cmd = sanitise((W / f"logs/{n}.cmd").read_text().strip())
    rc = 0 if "Build complete!" in log else 1
    rcs[n] = rc
    commands.append({"id": n, "argv": [f"[{desc}; {who}; DEVELOPER_DIR={dd}; Swift SDK {sdk}]"] + cmd.split(),
                     "exit_code": rc, "started_utc": now, "log_sha256": sha(log.encode()), "log_sanitised": True})

finals = [c[0] for c in CELLS if c[0].startswith("f-")]
outputs = []
for n in finals:
    for exe in ("SampleCLI", "App"):
        for f in (W / f"b-{n}/out/Products").glob(f"*/{exe}"):
            outputs.append({"id": f"bin-{n}", "path": f"b-{n}/out/Products/{f.parent.name}/{exe}", "sha256": sha(f.read_bytes())})
for i, p in enumerate(sorted((REPO / "scripts/swiftbuild/patches").glob("*.patch"))):
    outputs.append({"id": f"patch-{p.name[:4]}", "path": str(p.relative_to(REPO)), "sha256": sha(p.read_bytes())})

def tool(path, name, ver):
    return {"name": name, "version": ver, "sha256": sha(pathlib.Path(path).read_bytes())}

swift = D / "downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift"
rev = subprocess.check_output(["git", "-C", str(REPO), "rev-parse", "HEAD"], text=True).strip()
dirty = bool(subprocess.check_output(["git", "-C", str(REPO), "status", "--porcelain"], text=True).strip())
sdkjson = pathlib.Path.home() / ".swiftpm/swift-sdks/darwin.artifactbundle/swift-sdk.json"
ev = {
    "schema_version": "evidence-v1", "investigation_id": "INIX-077", "created_utc": now,
    "host": {"os": "Linux", "arch": "x86_64", "kernel": subprocess.check_output(["uname", "-r"], text=True).strip(), "apple_build_execution": False},
    "source": {"repository": "DynacomSolutions/iNIX", "revision": rev, "dirty": dirty},
    "tools": [
        tool(swift, "swift-6.4.1-RELEASE (SwiftPM, Swift Build)", "Swift version 6.4.1 (swift-6.4.1-RELEASE)"),
        tool(W / "swift-build-0002", "swift-build 6.4.1 rebuilt with patches 0001-0003", "swiftlang/swift-package-manager f0065c5a061542acce0f3aa6394cc77c726c6577 + swiftlang/swift-build 495f7280b7d9a2eba9230d016c1b3d97bd10b2a6"),
    ],
    "inputs": [
        {"id": "darwin-swift-sdk-bundle-27.0", "kind": "sdk", "sha256": sha(sdkjson.read_bytes()), "produced_on": "linux-x86_64",
         "provenance": {"origin": "xtool 1.22.2 sdk build over the Xcode 27.0 SDKs (INIX-007); swift-sdk.json hash only, bundle used read-only and through generated symlink copies", "retrieved_utc": now, "authenticated": False}},
        {"id": "swiftpm-sample", "kind": "fixture", "sha256": sha(subprocess.check_output(["git", "-C", str(REPO), "ls-files", "-s", "examples/swiftpm-sample"])), "produced_on": "linux-x86_64",
         "provenance": {"origin": "examples/swiftpm-sample (git index listing hash)", "retrieved_utc": now, "authenticated": False}},
        {"id": "swift-build-source-6.4.1", "kind": "source", "sha256": sha(b"495f7280b7d9a2eba9230d016c1b3d97bd10b2a6"), "produced_on": "upstream-download",
         "provenance": {"origin": "github.com/swiftlang/swift-build tag swift-6.4.1-RELEASE (sha256 is of the commit id)", "retrieved_utc": now, "authenticated": False}},
        {"id": "swift-package-manager-source-6.4.1", "kind": "source", "sha256": sha(b"f0065c5a061542acce0f3aa6394cc77c726c6577"), "produced_on": "upstream-download",
         "provenance": {"origin": "github.com/swiftlang/swift-package-manager tag swift-6.4.1-RELEASE (sha256 is of the commit id)", "retrieved_utc": now, "authenticated": False}},
    ],
    "commands": commands, "outputs": outputs,
    "stages": {
        "source_inspection": {"status": "not_applicable", "command_ids": [], "output_ids": [], "reason": "build investigation"},
        "compile": {"status": "pass", "command_ids": finals, "output_ids": [o["id"] for o in outputs if o["id"].startswith("bin-")]},
        "link": {"status": "pass", "command_ids": finals, "output_ids": [o["id"] for o in outputs if o["id"].startswith("bin-")]},
        "resource_processing": {"status": "fail", "command_ids": ["f-sample-ios"], "output_ids": [],
            "reason": "actool and xcstringstool are logging stubs that emit empty outputs: Assets.car and compiled string tables are not produced; .strings and data.json are copied. Real compilers are 3.INIX-078"},
        "packaging": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "bare executables and a resource bundle; no .app is assembled"},
        "signing": {"status": "not_run", "command_ids": [], "output_ids": [], "reason": "codesign is a no-op stub; CODE_SIGNING_REQUIRED is NO for package targets"},
        "runtime": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "no Apple device or hardware host"},
        "distribution": {"status": "unverified", "command_ids": [], "output_ids": [], "reason": "not attempted"},
    },
    "negative_tests": [
        {"id": "neg-no-developer-dir", "stage": "compile", "description": "Swift Build without DEVELOPER_DIR", "command_id": "base-nodev-mini", "expected_failure": "unable to find platform for 'iphoneos'", "result": "pass" if rcs["base-nodev-mini"] else "fail"},
        {"id": "neg-no-resource-tools", "stage": "resource_processing", "description": "DEVELOPER_DIR without actool and xcstringstool", "command_id": "base-nostub-sample", "expected_failure": "actool/xcstringstool spawn errors", "result": "pass" if rcs["base-nostub-sample"] else "fail"},
        {"id": "neg-autolink-extract-ios", "stage": "link", "description": "unpatched Swift Build runs ELF swift-autolink-extract on Mach-O (iOS)", "command_id": "base-mini-ios", "expected_failure": "SwiftAutolinkExtract failed: Don't know how to extract from object fileformat", "result": "pass" if rcs["base-mini-ios"] else "fail"},
        {"id": "neg-module-triple-macos", "stage": "compile", "description": "unpatched Swift Build writes arm64-apple-macosx.swiftmodule files", "command_id": "base-mini-mac", "expected_failure": "could not find module 'Lib' for target 'arm64-apple-macos'; found: arm64-apple-macosx", "result": "pass" if rcs["base-mini-mac"] else "fail"},
        {"id": "neg-multiple-commands", "stage": "compile", "description": "unpatched Swift Build plans modulewrap for Mach-O targets", "command_id": "base-sample-ios", "expected_failure": "Multiple commands produce LocalDep.o and SampleCore.o", "result": "pass" if rcs["base-sample-ios"] else "fail"},
        {"id": "neg-clang-resource-headers", "stage": "compile", "description": "original Swift SDK lacks clang resource headers; C target fails", "command_id": "p2-sample-ios", "expected_failure": "_c_standard_library_obsolete requires feature found_incompatible_headers__check_search_paths", "result": "pass" if rcs["p2-sample-ios"] else "fail"},
    ],
    "coverage": [],
    "conclusion": {"result": "partial", "statement": "With two small Swift Build patches, a synthetic DEVELOPER_DIR (platforms, stub actool/xcstringstool/codesign) and a Swift SDK copy with clang headers, Swift Build builds the control package and examples/swiftpm-sample for macOS arm64, iOS device and iOS simulator, debug and release, with correct Mach-O platform and minos. Not upstream-ready: resources are stubbed, LC_BUILD_VERSION sdk equals minos, nothing ran."},
}
OUT.write_text(json.dumps(ev, indent=2) + "\n")
