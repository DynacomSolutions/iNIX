#!/usr/bin/env python3
"""Compare iNIX with pinned or freshly captured Mac parity evidence.

Subcommands:
  run --side {inix,mac} --mac-runner POOL --source REPO --work DIR --out PATH
      Build, sign, inspect and execute the parity fixture suite, write a JSON
      manifest to PATH, and print the manifest between log markers.
  check-reference --mac-runner POOL --source REPO
      Validate the committed Mac reference before building on iNIX.
  check-pins
      Validate every committed pin against the committed fixture tree.
  compare --inix PATH --mac-runner POOL [--mac PATH] [--summary PATH]
      Compare iNIX and Mac parity manifests and exit 1 on any mismatch.
  encode --in PATH
      Print a single-line gzip+base64 representation of a JSON manifest.
  decode --b64 TEXT --out PATH
      Decode a gzip+base64 manifest into PATH.
  --self-test
      Run offline unit tests (stdlib only).
"""

import argparse
import ast
import base64
import gzip
import hashlib
import inspect
import json
import os
import platform
import plistlib
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MH_MAGIC_64 = 0xFEEDFACF
LC_BUILD_VERSION = 0x32
LC_CODE_SIGNATURE = 0x1D
CSMAGIC_EMBEDDED_SIGNATURE = 0xFADE0CC0
CSMAGIC_CODEDIRECTORY = 0xFADE0C02
CSMAGIC_EMBEDDED_ENTITLEMENTS = 0xFADE7171
CS_ADHOC = 0x0002

CPU_TYPES = {
    0x0100000C: "arm64",
    0x01000007: "x86_64",
}

FILE_TYPES = {
    2: "execute",
    6: "dylib",
    8: "bundle",
}

PLATFORMS = {
    1: "macos",
    2: "ios",
    3: "tvos",
    4: "watchos",
    6: "maccatalyst",
    7: "iossimulator",
    8: "tvossimulator",
    9: "watchossimulator",
    11: "xros",
    12: "xrossimulator",
}

ENTITLEMENTS_PLIST = {
    "com.apple.security.get-task-allow": True,
    "com.dynacom.inix.parity": True,
}


# Bump this version when the measured cases or their build commands change.
SCHEMA_VERSION = "mac-parity-v3"
WORKFLOW = "DynacomSolutions/iNIX/.github/workflows/mac-parity-regression.yml"
MAC_JOBS = {"xcode26": "mac-regression", "xcode27": "mac-regression-xcode27"}
REFERENCE_DIR = "evidence/mac-parity"
PIN_PATHS = {f"{REFERENCE_DIR}/{runner}.{ext}" for runner in MAC_JOBS for ext in ("json", "sha256")}
FIXTURE_DIR = "examples/consumer-ci"
# Each file of the fixture folder is in exactly one of these two sets. run_suite compiles two C files, copies
# app/Info.plist, and gives the folder to SwiftPM. SwiftPM reads the manifest and looks for the sources of every target
# in it, also of the targets that the suite does not build.
MEASURED_FILES = frozenset({
    "Package.swift",
    "Sources/ConsumerApp/ConsumerApp.swift",
    "Sources/ConsumerHost/main.swift",
    "Sources/ConsumerKit/ConsumerKit.swift",
    "Tests/ConsumerKitTests/ConsumerKitTests.swift",
    "app/Info.plist",
    "c/hello.c",
    "c/selftest.c",
})
UNMEASURED_FILES = frozenset({
    "ConsumerHostApp.xcarchive.txt",
    "ConsumerHostApp.xcodeproj/project.pbxproj",
    "ConsumerHostApp.xcodeproj/xcshareddata/xcschemes/ConsumerHostApp.xcscheme",
    "ConsumerHostApp/Assets.xcassets/AccentColor.colorset/Contents.json",
    "ConsumerHostApp/Assets.xcassets/AppIcon.appiconset/Contents.json",
    "ConsumerHostApp/Assets.xcassets/AppIcon.appiconset/Icon1024.png",
    "ConsumerHostApp/Assets.xcassets/Contents.json",
    "ConsumerHostApp/ConsumerHostApp.entitlements",
    "ConsumerHostApp/ConsumerHostApp.swift",
    "ConsumerHostApp/Info.plist",
    "ConsumerHostApp/PrivacyInfo.xcprivacy",
    "ConsumerHostAppTests/ConsumerHostAppTests.swift",
    "ConsumerRenamedApp.xcodeproj/project.pbxproj",
    "ConsumerRenamedApp.xcodeproj/xcshareddata/xcschemes/ConsumerRenamedApp.xcscheme",
    "c/logfilter859.c",
    "c/taskself861.c",
    "check-darwin-clang.sh",
    "check.sh",
    "static/Package.swift",
    "static/Sources/StaticKit/StaticKit.swift",
    "webkit.spec.json",
})
# A pin stays valid when only files of UNMEASURED_FILES changed since its capture:
# {captured fixture tree: {path: its blob ID in that tree}}. With those blobs put back, the current tree
# must hash to the captured tree ID, which proves that every other file is the same, byte for byte.
CAPTURED_BLOBS = {"e329e1451beb3cee53d38b988cb5f36019075475": {"check.sh": "b90eabcb45f80d3bc1e7599a5ff217d0dcc02b09"}}
LAUNCHD_GUARD = "launchd_reply_writes_only_the_trailer_asked_for"
C_SELFTESTS = {
    "sysctl_kern_ostype_is_darwin",
    "corefoundation_string_compare",
    "pthread_create_join",
    "file_write_read_host_dir",
    "absolute_symlink_into_darwin_root",
    "freed_port_name_comes_back_with_a_new_generation",
    "task_name_port_crosses_processes",
}
SHA = r"[0-9a-f]{40}"
SHA256 = r"[0-9a-f]{64}"
VERSION = r"[0-9]+(?:\.[0-9]+){0,2}"

MACHO_FIELDS = {"cputype": str, "filetype": str, "platform": str, "minos": str}
SIGNATURE_FIELDS = {"has_code_signature": bool, "adhoc": bool,
                    "entitlements": dict.fromkeys(ENTITLEMENTS_PLIST, bool)}
EXEC_FIELDS = {"macho": MACHO_FIELDS, "exit_code": int, "stdout": str}
CASE_FIELDS = {
    "clang-macos-hello": EXEC_FIELDS,
    "codesign-entitlements": SIGNATURE_FIELDS,
    "clang-macos-selftest": {"pass_exit_code": int, "ok_cases": int, "fail_exit_code": int,
                            "deliberate_failure_seen": bool, "launchd_guard": str},
    "swift-macos-consumerhost": EXEC_FIELDS,
    "swift-iossim-consumerhost": {"macho": MACHO_FIELDS},
    "bundle-consumerapp": {"bundle_id": str, "executable": str, "package_type": str, "files": list,
                           "macho": MACHO_FIELDS | SIGNATURE_FIELDS},
}
RUN_FIELDS = {"workflow": str, "workflow_sha": str, "run_id": str, "run_attempt": str,
              "job": str, "runner_name": str}
COMMON_TOOLCHAIN_FIELDS = {"swift": str, "clang": str, "macos_sdk": str, "iossim_sdk": str,
                           "macos": str, "macos_build": str}
MAC_TOOLCHAIN_FIELDS = COMMON_TOOLCHAIN_FIELDS | {"xcode": str, "build": str}
INIX_TOOLCHAIN_FIELDS = COMMON_TOOLCHAIN_FIELDS | {
    "clang_macos_sdk": str, "linker": str, "signer": str, "qemu": str,
}


def _decode_version(word):
    major = (word >> 16) & 0xFFFF
    minor = (word >> 8) & 0xFF
    patch = word & 0xFF
    return f"{major}.{minor}" if patch == 0 else f"{major}.{minor}.{patch}"


def inspect_macho(path):
    """Parse 64-bit Mach-O header, LC_BUILD_VERSION, and LC_CODE_SIGNATURE."""
    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 32:
        raise ValueError(f"{path}: truncated Mach-O ({len(data)} bytes)")
    magic, cputype, _cpusubtype, filetype, ncmds, sizeofcmds, _flags, _reserved = struct.unpack_from("<IIIIIIII", data, 0)
    if magic != MH_MAGIC_64:
        raise ValueError(f"{path}: unsupported Mach-O magic 0x{magic:08x}")

    info = {
        "cputype": CPU_TYPES.get(cputype, f"0x{cputype:x}"),
        "filetype": FILE_TYPES.get(filetype, f"0x{filetype:x}"),
        "platform": None,
        "minos": None,
        "has_code_signature": False,
        "adhoc": False,
        "entitlements": None,
    }

    offset = 32
    end_cmds = min(len(data), 32 + sizeofcmds)
    for _ in range(ncmds):
        if offset + 8 > end_cmds:
            break
        cmd, cmdsize = struct.unpack_from("<II", data, offset)
        if cmdsize < 8 or offset + cmdsize > end_cmds:
            break
        if cmd == LC_BUILD_VERSION and cmdsize >= 24:
            plat, minos, _sdk, _ntools = struct.unpack_from("<IIII", data, offset + 8)
            info["platform"] = PLATFORMS.get(plat, f"platform-{plat}")
            info["minos"] = _decode_version(minos)
        elif cmd == LC_CODE_SIGNATURE and cmdsize >= 16:
            dataoff, datasize = struct.unpack_from("<II", data, offset + 8)
            info["has_code_signature"] = True
            sig = data[dataoff : dataoff + datasize]
            if len(sig) >= 12:
                sb_magic, _sb_len, sb_count = struct.unpack_from(">III", sig, 0)
                if sb_magic == CSMAGIC_EMBEDDED_SIGNATURE:
                    for idx in range(sb_count):
                        entry_off = 12 + idx * 8
                        if entry_off + 8 > len(sig):
                            break
                        _slot_type, blob_off = struct.unpack_from(">II", sig, entry_off)
                        if blob_off + 8 > len(sig):
                            continue
                        b_magic, b_len = struct.unpack_from(">II", sig, blob_off)
                        blob = sig[blob_off : blob_off + b_len]
                        if b_magic == CSMAGIC_CODEDIRECTORY and len(blob) >= 16:
                            _ver, cs_flags = struct.unpack_from(">II", blob, 8)
                            info["adhoc"] = bool(cs_flags & CS_ADHOC)
                        elif b_magic == CSMAGIC_EMBEDDED_ENTITLEMENTS and len(blob) > 8:
                            parsed = plistlib.loads(blob[8:])
                            info["entitlements"] = {k: parsed[k] for k in sorted(parsed)}
        offset += cmdsize
    return info


def inspect_bundle(app_dir):
    """Inspect an .app bundle's Info.plist keys and sorted relative layout."""
    plist_path = os.path.join(app_dir, "Info.plist")
    with open(plist_path, "rb") as fh:
        plist = plistlib.load(fh)
    rel_files = []
    for root, _dirs, files in os.walk(app_dir):
        for name in files:
            rel = os.path.relpath(os.path.join(root, name), app_dir).replace(os.sep, "/")
            rel_files.append(rel)
    rel_files.sort()
    exec_name = plist.get("CFBundleExecutable", "")
    exec_info = inspect_macho(os.path.join(app_dir, exec_name)) if exec_name else None
    return {
        "bundle_id": plist.get("CFBundleIdentifier"),
        "executable": exec_name,
        "package_type": plist.get("CFBundlePackageType"),
        "files": rel_files,
        "macho": exec_info,
    }


def _run(argv, cwd=None, env=None, check=True):
    proc = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"command failed ({proc.returncode}): {' '.join(argv)}\n"
            f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
        )
    return proc


def _exec_darwin(side, binary, args, cwd=None):
    if side == "inix":
        cmd = ["darwin-run", "120", binary, *args]
    else:
        cmd = [binary, *args]
    return _run(cmd, cwd=cwd, check=False)


def _write_entitlements(path):
    with open(path, "wb") as fh:
        plistlib.dump(ENTITLEMENTS_PLIST, fh, fmt=plistlib.FMT_XML, sort_keys=True)


def _swift_build_product(base_args, product):
    _run(["swift", "build", *base_args, "--product", product])
    bin_path = _run(["swift", "build", *base_args, "--show-bin-path"]).stdout.strip().splitlines()[-1]
    return os.path.join(bin_path, product)


def _validate_case_invariants(name, data, side_label):
    """Return baseline success invariant violations for a single parity case."""
    errors = []
    if not isinstance(data, dict):
        return [f"{name} ({side_label}): expected dict, got {type(data).__name__}"]

    if name in ("clang-macos-hello", "swift-macos-consumerhost"):
        if data.get("exit_code") != 0:
            errors.append(f"{name} ({side_label}): exit_code={data.get('exit_code')!r} != 0")
    elif name == "clang-macos-selftest":
        if data.get("pass_exit_code") != 0:
            errors.append(f"{name} ({side_label}): pass_exit_code={data.get('pass_exit_code')!r} != 0")
        ok_cases = data.get("ok_cases")
        if ok_cases != len(C_SELFTESTS):
            errors.append(f"{name} ({side_label}): expected {len(C_SELFTESTS)} ok_cases, got {ok_cases!r}")
        guard = data["launchd_guard"]
        if guard != "ok" and (guard != "skipped" or side_label != "mac"):
            errors.append(f"{name} ({side_label}): unexpected launchd_guard={guard!r}")
        fail_rc = data.get("fail_exit_code")
        if fail_rc != 1:
            errors.append(f"{name} ({side_label}): fail_exit_code={fail_rc!r} must be 1")
        if data.get("deliberate_failure_seen") is not True:
            errors.append(
                f"{name} ({side_label}): deliberate_failure_seen={data.get('deliberate_failure_seen')!r} is not True"
            )
    elif name == "codesign-entitlements":
        if data.get("has_code_signature") is not True:
            errors.append(
                f"{name} ({side_label}): has_code_signature={data.get('has_code_signature')!r} is not True"
            )
        if data.get("adhoc") is not True:
            errors.append(f"{name} ({side_label}): adhoc={data.get('adhoc')!r} is not True")
    elif name == "bundle-consumerapp":
        macho = data.get("macho")
        if not isinstance(macho, dict):
            errors.append(f"{name} ({side_label}): macho missing or not a dict")
        else:
            if macho.get("has_code_signature") is not True:
                errors.append(
                    f"{name} ({side_label}): macho.has_code_signature={macho.get('has_code_signature')!r} is not True"
                )
            if macho.get("adhoc") is not True:
                errors.append(f"{name} ({side_label}): macho.adhoc={macho.get('adhoc')!r} is not True")

    return errors


def _selftest_results(passed, failed):
    if passed.returncode != 0 or failed.returncode != 1:
        raise ValueError(f"C self-test exit codes: {passed.returncode}, {failed.returncode}\n"
                         f"{passed.stdout}{passed.stderr}{failed.stdout}{failed.stderr}")

    def read_tests(stdout, expected):
        tests = {}
        for line in stdout.splitlines():
            match = re.fullmatch(r"test ([a-z0-9_]+) \.\.\. (ok|skipped|FAILED)", line)
            if match:
                name, result = match.groups()
                if name in tests:
                    raise ValueError(f"C self-test reported {name} twice")
                tests[name] = result
        if tests.keys() != expected | {LAUNCHD_GUARD}:
            raise ValueError(f"C self-test reported unexpected cases: {tests!r}")
        guard = tests.pop(LAUNCHD_GUARD)
        # Older fixtures printed an ok line even when no launchd replied.
        if guard == "ok" and any(line.startswith("launchd_reply_guard: ") and line.endswith("; skipped")
                                 for line in stdout.splitlines()):
            raise ValueError("C self-test reported success for a skipped launchd guard")
        return tests, guard

    tests, guard = read_tests(passed.stdout, C_SELFTESTS)
    failure_tests, failure_guard = read_tests(failed.stdout, C_SELFTESTS | {"deliberate_failure"})
    deliberate_failure_seen = failure_tests.pop("deliberate_failure") == "FAILED"
    if failure_tests != tests or failure_guard != guard:
        raise ValueError("C self-test results changed during the deliberate failure run")
    return {
        "pass_exit_code": passed.returncode,
        "ok_cases": sum(result == "ok" for result in tests.values()),
        "fail_exit_code": failed.returncode,
        "deliberate_failure_seen": deliberate_failure_seen,
        "launchd_guard": guard,
    }


def _swift_sdks_path():
    return os.environ.get("INIX_SWIFT_SDKS_PATH") or os.path.join(os.environ["INIX_HOME"], "swift-sdks")


def run_suite(side, work_dir, source):
    """Build, sign, inspect and execute the parity fixture suite."""
    os.makedirs(work_dir, exist_ok=True)
    consumer = os.path.join(source, FIXTURE_DIR)
    ent_path = os.path.join(work_dir, "entitlements.plist")
    _write_entitlements(ent_path)

    cases = {}

    if side == "inix":
        clang = os.environ["INIX_CLANG"]
        macos_sdk = os.environ["INIX_SDK_MACOSX"]
        rcodesign = os.environ["INIX_RCODESIGN"]
        sdks_path = _swift_sdks_path()
        clang_link = ["-fuse-ld=lld"]
    else:
        clang = _run(["xcrun", "--find", "clang"]).stdout.strip()
        macos_sdk = _run(["xcrun", "--sdk", "macosx", "--show-sdk-path"]).stdout.strip()
        iossim_sdk = _run(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"]).stdout.strip()
        rcodesign = None
        sdks_path = None
        clang_link = []

    # 1. Clang macOS CoreFoundation binary + execution
    hello_bin = os.path.join(work_dir, "hello")
    _run([
        clang,
        "--target=arm64-apple-macos11",
        "-isysroot", macos_sdk,
        *clang_link,
        "-framework", "CoreFoundation",
        "-o", hello_bin,
        os.path.join(consumer, "c", "hello.c"),
    ])
    hello_proc = _exec_darwin(side, hello_bin, [])
    hello_macho = inspect_macho(hello_bin)
    cases["clang-macos-hello"] = {
        "macho": {
            "cputype": hello_macho["cputype"],
            "filetype": hello_macho["filetype"],
            "platform": hello_macho["platform"],
            "minos": hello_macho["minos"],
        },
        "exit_code": hello_proc.returncode,
        "stdout": hello_proc.stdout.strip(),
    }

    # 2. Codesign + entitlements parity
    signed_bin = os.path.join(work_dir, "hello.signed")
    if side == "inix":
        _run([rcodesign, "sign", "--entitlements-xml-file", ent_path, hello_bin, signed_bin])
    else:
        shutil.copy2(hello_bin, signed_bin)
        _run(["codesign", "--force", "--sign", "-", "--entitlements", ent_path, signed_bin])
    signed_macho = inspect_macho(signed_bin)
    cases["codesign-entitlements"] = {
        "has_code_signature": signed_macho["has_code_signature"],
        "adhoc": signed_macho["adhoc"],
        "entitlements": signed_macho["entitlements"],
    }

    # 3. Clang macOS selftest binary (pass + deliberate failure exit code)
    selftest_bin = os.path.join(work_dir, "selftest")
    _run([
        clang,
        "--target=arm64-apple-macos11",
        "-isysroot", macos_sdk,
        *clang_link,
        "-framework", "CoreFoundation",
        "-o", selftest_bin,
        os.path.join(consumer, "c", "selftest.c"),
    ])
    st_pass = _exec_darwin(side, selftest_bin, [work_dir])
    st_fail = _exec_darwin(side, selftest_bin, [work_dir, "--fail"])
    cases["clang-macos-selftest"] = _selftest_results(st_pass, st_fail)

    # 4. Swift macOS ConsumerHost build + execution
    swift_scratch = os.path.join(work_dir, "swift-build")
    if side == "inix":
        mac_build_args = [
            "--package-path", consumer,
            "--swift-sdk", "arm64-apple-macosx",
            "--swift-sdks-path", sdks_path,
            "--build-system", "native",
            "-c", "release",
            "--scratch-path", swift_scratch,
        ]
    else:
        mac_build_args = [
            "--package-path", consumer,
            "-c", "release",
            "--triple", "arm64-apple-macosx",
            "--sdk", macos_sdk,
            "--scratch-path", swift_scratch,
        ]
    mac_host = _swift_build_product(mac_build_args, "ConsumerHost")
    mac_host_proc = _exec_darwin(side, mac_host, ["parity"])
    mac_host_macho = inspect_macho(mac_host)
    cases["swift-macos-consumerhost"] = {
        "macho": {
            "cputype": mac_host_macho["cputype"],
            "filetype": mac_host_macho["filetype"],
            "platform": mac_host_macho["platform"],
            "minos": mac_host_macho["minos"],
        },
        "exit_code": mac_host_proc.returncode,
        "stdout": mac_host_proc.stdout.strip(),
    }

    # 5. Swift iOS Simulator ConsumerHost build + Mach-O inspection
    if side == "inix":
        sim_build_args = [
            "--package-path", consumer,
            "--swift-sdk", "arm64-apple-ios-simulator",
            "--swift-sdks-path", sdks_path,
            "--build-system", "native",
            "-c", "release",
            "--scratch-path", swift_scratch,
        ]
    else:
        sim_scratch = os.path.join(work_dir, "swift-sim-build")
        sim_build_args = [
            "--package-path", consumer,
            "-c", "release",
            "--sdk", iossim_sdk,
            "--triple", "arm64-apple-ios16.0-simulator",
            "--scratch-path", sim_scratch,
        ]
    sim_host = _swift_build_product(sim_build_args, "ConsumerHost")
    sim_host_macho = inspect_macho(sim_host)
    cases["swift-iossim-consumerhost"] = {
        "macho": {
            "cputype": sim_host_macho["cputype"],
            "filetype": sim_host_macho["filetype"],
            "platform": sim_host_macho["platform"],
            "minos": sim_host_macho["minos"],
        },
    }

    # 6. App bundle layout + Info.plist + signed executable inspection
    # Sign the standalone Mach-O outside the .app directory so Apple codesign
    # does not sign the enclosing bundle and create _CodeSignature/CodeResources.
    staged_app_exec = os.path.join(work_dir, "ConsumerApp.signed")
    if os.path.exists(staged_app_exec):
        os.remove(staged_app_exec)
    if side == "inix":
        _run([rcodesign, "sign", "--entitlements-xml-file", ent_path, sim_host, staged_app_exec])
    else:
        shutil.copy2(sim_host, staged_app_exec)
        _run(["codesign", "--force", "--sign", "-", "--entitlements", ent_path, staged_app_exec])

    app_dir = os.path.join(work_dir, "ConsumerApp.app")
    if os.path.exists(app_dir):
        shutil.rmtree(app_dir)
    os.makedirs(app_dir)
    shutil.copy2(os.path.join(consumer, "app", "Info.plist"), os.path.join(app_dir, "Info.plist"))
    app_exec = os.path.join(app_dir, "ConsumerApp")
    shutil.move(staged_app_exec, app_exec)
    cases["bundle-consumerapp"] = inspect_bundle(app_dir)

    return cases


def _check_fields(value, schema, label):
    if isinstance(schema, dict):
        if type(value) is not dict or value.keys() != schema.keys():
            raise ValueError(f"{label}: expected fields {', '.join(sorted(schema))}")
        for key, child in schema.items():
            _check_fields(value[key], child, f"{label}.{key}")
    elif type(value) is not schema:
        raise ValueError(f"{label}: expected {schema.__name__}")


def _require_match(value, pattern, label):
    if not re.fullmatch(pattern, value):
        raise ValueError(f"{label}: invalid value {value!r}")


def _fixture_identity(source):
    if _run(["git", "status", "--porcelain", "--untracked-files=all", "--", FIXTURE_DIR], cwd=source).stdout:
        raise ValueError(f"{FIXTURE_DIR}: fixture checkout has local changes")
    return {
        "source_sha": _run(["git", "rev-parse", "HEAD"], cwd=source).stdout.strip(),
        "fixture_tree": _run(["git", "rev-parse", f"HEAD:{FIXTURE_DIR}"], cwd=source).stdout.strip(),
    }


def _workflow_run():
    return {
        "workflow": os.environ.get("GITHUB_WORKFLOW_REF", "").partition("@")[0],
        "workflow_sha": os.environ.get("GITHUB_WORKFLOW_SHA", ""),
        "run_id": os.environ.get("GITHUB_RUN_ID", ""),
        "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", ""),
        "job": os.environ.get("GITHUB_JOB", ""),
        "runner_name": os.environ.get("RUNNER_NAME", ""),
    }


def _validate_toolchain(toolchain, side, runner):
    fields = MAC_TOOLCHAIN_FIELDS if side == "mac" else INIX_TOOLCHAIN_FIELDS
    _check_fields(toolchain, fields, f"{side} toolchain")
    for key in fields:
        _require_match(toolchain[key], r"[^\x00-\x1f\x7f]+", f"{side} {key}")
    for key in ("macos", "macos_sdk", "iossim_sdk"):
        _require_match(toolchain[key], VERSION, f"{side} {key}")
    _require_match(toolchain["macos_build"], r"[0-9]+[A-Z][0-9]+[a-z]?", f"{side} macOS build")
    if side == "inix":
        _require_match(toolchain["clang_macos_sdk"], VERSION, "iNIX Clang macOS SDK")
        _require_match(toolchain["swift"], r"(?:swift-driver version: [0-9.]+ )?Swift version [0-9]+\.[0-9]+.*",
                       "iNIX Swift version")
        _require_match(toolchain["clang"], r"clang version [0-9]+\.[0-9]+.*", "iNIX Clang version")
        return
    xcode_pattern = r"26(?:\.[0-9]+){0,2}" if runner == "xcode26" else r"27(?:\.0(?:\.[0-9]+)?)?"
    _require_match(toolchain["xcode"], xcode_pattern, f"{runner} xcode")
    _require_match(toolchain["build"], r"[0-9]+[A-Z][0-9]+[a-z]?", "Xcode build")
    _require_match(toolchain["clang"], r"Apple clang version [0-9]+\.[0-9]+.*", "Apple Clang version")
    _require_match(toolchain["swift"],
                   r"(?:swift-driver version: [0-9.]+ )?Apple Swift version [0-9]+\.[0-9]+[^\r\n]*",
                   "Swift version")


def _version_line(*argv):
    return next(iter(_run(list(argv)).stdout.splitlines()), "").strip()


def _mac_toolchain():
    lines = _run(["xcodebuild", "-version"]).stdout.splitlines()
    if len(lines) != 2 or not lines[0].startswith("Xcode ") or not lines[1].startswith("Build version "):
        raise ValueError("could not identify the active Xcode version and build")
    return {
        "xcode": lines[0].removeprefix("Xcode "),
        "build": lines[1].removeprefix("Build version "),
        "swift": _version_line("swift", "--version"),
        "clang": _version_line("xcrun", "clang", "--version"),
        "macos_sdk": _run(["xcrun", "--sdk", "macosx", "--show-sdk-version"]).stdout.strip(),
        "iossim_sdk": _run(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-version"]).stdout.strip(),
        "macos": _version_line("sw_vers", "-productVersion"),
        "macos_build": _version_line("sw_vers", "-buildVersion"),
    }


def _sdk_version(sdk):
    with (sdk / "SDKSettings.json").open(encoding="utf-8") as fh:
        return json.load(fh)["Version"]


def _inix_toolchain():
    bundle = Path(_swift_sdks_path()) / "darwin.artifactbundle"
    triples = json.loads((bundle / "swift-sdk.json").read_text(encoding="utf-8"))["targetTriples"]
    system_version = Path(os.environ["DXROOT"]) / "System/Library/CoreServices/SystemVersion.plist"
    with system_version.open("rb") as fh:
        os_version = plistlib.load(fh)
    return {
        "swift": _version_line("swift", "--version"),
        "clang": _version_line(os.environ["INIX_CLANG"], "--version"),
        "linker": _version_line(str(bundle / "toolset/bin/orig/ld64.lld"), "--version"),
        "signer": _version_line(os.environ["INIX_RCODESIGN"], "--version"),
        "qemu": _version_line(os.environ["QEMU"], "--version"),
        "clang_macos_sdk": _sdk_version(Path(os.environ["INIX_SDK_MACOSX"])),
        "macos_sdk": _sdk_version(bundle / triples["arm64-apple-macosx"]["sdkRootPath"]),
        "iossim_sdk": _sdk_version(bundle / triples["arm64-apple-ios-simulator"]["sdkRootPath"]),
        "macos": os_version["ProductVersion"],
        "macos_build": os_version["ProductBuildVersion"],
    }


def _validate_manifest(doc, side, runner):
    fields = {"schema_version": str, "side": str, "mac_runner": str,
              "host": {"system": str, "machine": str}, "source_sha": str, "fixture_tree": str,
              "run": RUN_FIELDS, "cases": CASE_FIELDS,
              "toolchain": MAC_TOOLCHAIN_FIELDS if side == "mac" else INIX_TOOLCHAIN_FIELDS}
    _check_fields(doc, fields, side)
    if doc["schema_version"] != SCHEMA_VERSION or doc["side"] != side or doc["mac_runner"] != runner:
        raise ValueError(f"{side}: expected schema {SCHEMA_VERSION}, side {side} and runner {runner}")
    systems = {"mac": ("Darwin", {"arm64"}), "inix": ("Linux", {"x86_64", "aarch64"})}
    system, machines = systems[side]
    if doc["host"]["system"] != system or doc["host"]["machine"] not in machines:
        raise ValueError(f"{side}: unexpected host {doc['host']!r}")
    for key in ("source_sha", "fixture_tree"):
        _require_match(doc[key], SHA, f"{side}.{key}")
    run = doc["run"]
    expected_job = MAC_JOBS[runner] if side == "mac" else "inix-regression"
    if run["workflow"] != WORKFLOW or run["job"] != expected_job:
        raise ValueError(f"{side}: unexpected workflow or job provenance")
    _require_match(run["workflow_sha"], SHA, "workflow commit")
    _require_match(run["runner_name"], r"[A-Za-z0-9_. -]+", "runner name")
    for key in ("run_id", "run_attempt"):
        _require_match(run[key], r"[1-9][0-9]*", key)
    _validate_toolchain(doc["toolchain"], side, runner)
    for name, data in doc["cases"].items():
        errors = _validate_case_invariants(name, data, side)
        if errors:
            raise ValueError("\n".join(errors))
        if "stdout" in data and not data["stdout"]:
            raise ValueError(f"{side}.{name}: missing execution output")
        if "macho" in data:
            macho = data["macho"]
            target = "iossimulator" if name in ("swift-iossim-consumerhost", "bundle-consumerapp") else "macos"
            if (macho["cputype"], macho["filetype"], macho["platform"]) != ("arm64", "execute", target):
                raise ValueError(f"{side}.{name}: unexpected Mach-O target")
            _require_match(macho["minos"], VERSION, f"{side}.{name}.macho.minos")
        if "entitlements" in data and data["entitlements"] != ENTITLEMENTS_PLIST:
            raise ValueError(f"{side}.{name}: unexpected entitlements")
        if name == "bundle-consumerapp":
            if data["macho"]["entitlements"] != ENTITLEMENTS_PLIST:
                raise ValueError(f"{side}.{name}: unexpected bundle entitlements")
            if data["files"] != sorted([data["executable"], "Info.plist"]):
                raise ValueError(f"{side}.{name}: incomplete bundle layout")


def _unique_fields(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate JSON field")
    return value


def _reference_files(repo):
    files = set()
    entries = _run(["git", "ls-tree", "-r", "-t", "-z", "HEAD", "--", REFERENCE_DIR], cwd=repo).stdout
    for entry in entries.split("\0")[:-1]:
        info, path = entry.split("\t", 1)
        if not path.endswith((".json", ".sha256")):
            continue
        if path not in PIN_PATHS:
            raise ValueError(f"{path}: unsupported Mac reference pin")
        if not info.startswith("100644 blob "):
            raise ValueError(f"{path}: Mac reference pins must be regular, non-executable files")
        files.add(path)
    return files


def _tree_id(entries):
    """Git's ID of the tree {path: (mode, blob ID)}, from the listing alone."""
    nodes = {}
    for path, blob in entries.items():
        name, _, rest = path.partition("/")
        if rest:
            nodes.setdefault(name, {})[rest] = blob
        else:
            nodes[name] = blob
    rows = []
    for name, node in nodes.items():
        folder = isinstance(node, dict)
        mode, oid = ("40000", _tree_id(node)) if folder else node
        # Git sorts a folder as if its name ended in a slash.
        rows.append((name.encode() + b"/" * folder, f"{mode} {name}".encode() + b"\0" + bytes.fromhex(oid)))
    body = b"".join(row for _, row in sorted(rows))
    return hashlib.sha1(b"tree %d\0" % len(body) + body).hexdigest()


def _check_fixture_files(repo):
    """Each tracked file of the fixture folder must be in exactly one set, so that a new file needs a decision."""
    listing = _run(["git", "ls-tree", "-r", "-z", "--name-only", f"HEAD:{FIXTURE_DIR}"], cwd=repo).stdout
    tracked, listed = set(listing.split("\0")[:-1]), MEASURED_FILES | UNMEASURED_FILES
    for problem, paths in (
        ("in neither MEASURED_FILES nor UNMEASURED_FILES", tracked - listed),
        ("in both MEASURED_FILES and UNMEASURED_FILES", MEASURED_FILES & UNMEASURED_FILES),
        ("listed, but not in the fixture folder", listed - tracked),
    ):
        if paths:
            raise ValueError(f"fixture files {problem}: {', '.join(sorted(paths))}")


def _captured_trees(repo, fixture_tree):
    """The trees whose capture is valid for FIXTURE_TREE: itself, and those that differ in UNMEASURED_FILES only."""
    for blobs in CAPTURED_BLOBS.values():
        if not blobs.keys() <= UNMEASURED_FILES:
            raise ValueError("CAPTURED_BLOBS names files that are not in UNMEASURED_FILES: "
                             + ", ".join(sorted(blobs.keys() - UNMEASURED_FILES)))
    trees = {fixture_tree}
    listing = _run(["git", "ls-tree", "-r", "-z", fixture_tree], cwd=repo, check=False)
    if listing.returncode != 0:  # not an object of this checkout, so nothing can be proven
        return trees
    entries = {}
    for line in listing.stdout.split("\0")[:-1]:
        info, path = line.split("\t", 1)
        mode, _, oid = info.split(" ")
        entries[path] = (mode, oid)
    for captured, blobs in CAPTURED_BLOBS.items():
        if blobs.keys() <= entries.keys():
            if _tree_id(entries | {path: (entries[path][0], oid) for path, oid in blobs.items()}) == captured:
                trees.add(captured)
    return trees


def _validate_reference(raw, digest, runner, trees):
    _require_match(digest.decode("ascii"), SHA256 + r"\n", "pinned manifest SHA-256")
    if hashlib.sha256(raw).hexdigest().encode("ascii") + b"\n" != digest:
        raise ValueError(f"{runner}.json: pinned manifest SHA-256 mismatch")
    doc = json.loads(raw, object_pairs_hook=_unique_fields)
    _validate_manifest(doc, "mac", runner)
    if doc["fixture_tree"] not in trees:
        raise ValueError(f"{runner}.json: fixture tree changed. Capture a new Mac reference.")
    return doc


def load_pinned_reference(repo, files, runner, trees):
    path = f"{REFERENCE_DIR}/{runner}"
    manifest, digest = path + ".json", path + ".sha256"
    if not {manifest, digest} <= files:
        raise ValueError(f"no complete pinned Mac reference for {runner}. See {REFERENCE_DIR}/README.md")
    raw, sha = (subprocess.check_output(["git", "show", f"HEAD:{name}"], cwd=repo)
                for name in (manifest, digest))
    return _validate_reference(raw, sha, runner, trees)


def _capture_note(doc, fixture_tree):
    if doc["fixture_tree"] == fixture_tree:
        return ""
    names = ", ".join(sorted(CAPTURED_BLOBS[doc["fixture_tree"]]))
    return f", captured for tree {doc['fixture_tree']}: only {names} differs, which the suite does not read"


def check_pins(repo):
    files = _reference_files(repo)
    fixture_tree = _run(["git", "rev-parse", f"HEAD:{FIXTURE_DIR}"], cwd=repo).stdout.strip()
    trees = _captured_trees(repo, fixture_tree)
    for runner in MAC_JOBS:
        prefix = f"{REFERENCE_DIR}/{runner}"
        if files & {prefix + ".json", prefix + ".sha256"}:
            doc = load_pinned_reference(repo, files, runner, trees)
            print(f"Validated committed {runner} Mac reference for fixture tree {fixture_tree}"
                  + _capture_note(doc, fixture_tree))
        else:
            print(f"{runner}: unseeded (no committed Mac reference)")


def _check_current_attempt(doc, run):
    for key in ("workflow_sha", "run_id", "run_attempt"):
        if doc["run"][key] != run[key]:
            raise ValueError(f"{doc['side']} manifest {key} must match this workflow attempt")


def _check_fresh_reference(inix_doc, mac_doc, run):
    if inix_doc["source_sha"] != mac_doc["source_sha"] or inix_doc["fixture_tree"] != mac_doc["fixture_tree"]:
        raise ValueError("fresh parity manifests came from different fixture checkouts")
    _check_current_attempt(inix_doc, run)
    _check_current_attempt(mac_doc, run)


def _diff_values(prefix, left, right, diffs):
    if type(left) is not type(right):
        diffs.append(f"{prefix}: type mismatch inix={left!r} mac={right!r}")
        return
    if isinstance(left, dict):
        for key in sorted(set(left) | set(right)):
            if key not in left:
                diffs.append(f"{prefix}.{key}: missing on inix (mac={right[key]!r})")
            elif key not in right:
                diffs.append(f"{prefix}.{key}: missing on mac (inix={left[key]!r})")
            else:
                _diff_values(f"{prefix}.{key}", left[key], right[key], diffs)
        return
    if left != right:
        diffs.append(f"{prefix}: inix={left!r} != mac={right!r}")


def _consumerhost_stdout(stdout, side):
    label = f"swift-macos-consumerhost.stdout ({side})"
    try:
        output = json.loads(stdout, object_pairs_hook=_unique_fields)
    except ValueError as error:
        raise ValueError(f"{label}: invalid JSON: {error}") from error
    # ConsumerHost prints a greeting from a Swift [String: String] dictionary.
    _check_fields(output, {"name": str, "ui": str}, label)
    return output


def compare_manifests(inix_doc, mac_doc, runner, trees=()):
    """Validate both manifests and compare the observations they share. TREES: see _captured_trees."""
    _validate_manifest(inix_doc, "inix", runner)
    _validate_manifest(mac_doc, "mac", runner)
    if mac_doc["fixture_tree"] not in {inix_doc["fixture_tree"], *trees}:
        raise ValueError("parity manifests came from different fixture trees")
    rows = []
    all_diffs = []
    for name in sorted(CASE_FIELDS):
        case_diffs = []
        inix_case, mac_case = inix_doc["cases"][name], mac_doc["cases"][name]
        status = "PASS"
        if name == "swift-macos-consumerhost":
            inix_case = inix_case | {"stdout": _consumerhost_stdout(inix_case["stdout"], "inix")}
            mac_case = mac_case | {"stdout": _consumerhost_stdout(mac_case["stdout"], "mac")}
        elif name == "clang-macos-selftest" and mac_case["launchd_guard"] == "skipped":
            inix_case = {key: value for key, value in inix_case.items() if key != "launchd_guard"}
            mac_case = {key: value for key, value in mac_case.items() if key != "launchd_guard"}
            status = "PARTIAL"
        _diff_values(name, inix_case, mac_case, case_diffs)
        rows.append((name, "DIFF" if case_diffs else status, case_diffs))
        all_diffs.extend(case_diffs)
    return not all_diffs, rows, all_diffs


def encode_manifest(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    return base64.b64encode(gzip.compress(raw, compresslevel=9)).decode("ascii")


def decode_manifest(b64_text, out_path):
    raw = gzip.decompress(base64.b64decode(b64_text.strip(), validate=True))
    if not raw:
        raise ValueError(f"{out_path}: missing parity manifest")
    Path(out_path).write_bytes(raw)


def _make_fake_macho(platform_id=1, minos=(11, 0, 0), adhoc=True, entitlements=None):
    """Synthesize a minimal valid 64-bit Mach-O with LC_BUILD_VERSION and LC_CODE_SIGNATURE."""
    lc_bv = struct.pack("<IIIIII", LC_BUILD_VERSION, 24, platform_id, (minos[0] << 16) | (minos[1] << 8) | minos[2], 0, 0)

    blobs = []
    cd_flags = CS_ADHOC if adhoc else 0
    cd_blob = struct.pack(">IIII", CSMAGIC_CODEDIRECTORY, 16, 0x20400, cd_flags)
    blobs.append((0, cd_blob))
    if entitlements is not None:
        xml = plistlib.dumps(entitlements, fmt=plistlib.FMT_XML, sort_keys=True)
        ent_blob = struct.pack(">II", CSMAGIC_EMBEDDED_ENTITLEMENTS, 8 + len(xml)) + xml
        blobs.append((5, ent_blob))

    header_len = 12 + 8 * len(blobs)
    sb_entries = bytearray()
    sb_body = bytearray()
    cur = header_len
    for slot_type, blob in blobs:
        sb_entries.extend(struct.pack(">II", slot_type, cur))
        sb_body.extend(blob)
        cur += len(blob)
    superblob = struct.pack(">III", CSMAGIC_EMBEDDED_SIGNATURE, cur, len(blobs)) + bytes(sb_entries) + bytes(sb_body)

    lc_cs = struct.pack("<IIII", LC_CODE_SIGNATURE, 16, 32 + len(lc_bv) + 16, len(superblob))
    cmds = lc_bv + lc_cs
    hdr = struct.pack("<IIIIIIII", MH_MAGIC_64, 0x0100000C, 0, 2, 2, len(cmds), 0, 0)
    return hdr + cmds + superblob


def self_test():
    with tempfile.TemporaryDirectory(prefix="mac-parity-selftest-", dir=os.environ.get("INIX_TEST_TMPDIR")) as tmp:
        bin_path = os.path.join(tmp, "sample")
        with open(bin_path, "wb") as fh:
            fh.write(_make_fake_macho(platform_id=1, minos=(11, 0, 0), adhoc=True, entitlements=ENTITLEMENTS_PLIST))
        parsed = inspect_macho(bin_path)
        assert parsed == {
            "cputype": "arm64",
            "filetype": "execute",
            "platform": "macos",
            "minos": "11.0",
            "has_code_signature": True,
            "adhoc": True,
            "entitlements": ENTITLEMENTS_PLIST,
        }, parsed

        app_dir = os.path.join(tmp, "Demo.app")
        os.makedirs(app_dir)
        with open(os.path.join(app_dir, "Info.plist"), "wb") as fh:
            plistlib.dump(
                {"CFBundleIdentifier": "dev.dynacom.demo", "CFBundleExecutable": "Demo", "CFBundlePackageType": "APPL"},
                fh,
            )
        shutil.copy2(bin_path, os.path.join(app_dir, "Demo"))
        bundle = inspect_bundle(app_dir)
        assert bundle["bundle_id"] == "dev.dynacom.demo"
        assert bundle["files"] == ["Demo", "Info.plist"]
        assert bundle["macho"]["adhoc"] is True

        # Synthetic documents exercise the validator only.
        runner = "xcode27"
        macho = {key: parsed[key] for key in MACHO_FIELDS}
        sim_macho = macho | {"platform": "iossimulator", "minos": "16.0"}
        bundle["macho"].update(sim_macho)
        inix_doc = {
            "schema_version": SCHEMA_VERSION,
            "side": "inix",
            "mac_runner": runner,
            "host": {"system": "Linux", "machine": "x86_64"},
            "source_sha": "1" * 40,
            "fixture_tree": "2" * 40,
            "run": {"workflow": WORKFLOW, "workflow_sha": "3" * 40, "run_id": "4",
                    "run_attempt": "1", "job": "inix-regression", "runner_name": "test-linux"},
            "toolchain": {
                "swift": "Swift version 6.4.1", "clang": "clang version 23.1.3", "linker": "LLD 23.1.3",
                "signer": "rcodesign 0.29.0", "qemu": "QEMU emulator version 11.1.3",
                "macos_sdk": "27.0", "clang_macos_sdk": "27.0", "iossim_sdk": "27.0",
                "macos": "26.6.2", "macos_build": "25G83",
            },
            "cases": {
                "clang-macos-hello": {"macho": macho, "exit_code": 0, "stdout": "11"},
                "codesign-entitlements": {key: parsed[key] for key in SIGNATURE_FIELDS},
                "clang-macos-selftest": {
                    "pass_exit_code": 0,
                    "ok_cases": len(C_SELFTESTS),
                    "launchd_guard": "ok",
                    "fail_exit_code": 1,
                    "deliberate_failure_seen": True,
                },
                "swift-macos-consumerhost": {
                    "macho": macho, "exit_code": 0, "stdout": '{"ui":"NSView","name":"parity"}',
                },
                "swift-iossim-consumerhost": {"macho": sim_macho},
                "bundle-consumerapp": bundle,
            },
        }
        mac_doc = json.loads(json.dumps(inix_doc))
        mac_doc["cases"]["swift-macos-consumerhost"]["stdout"] = '{"name":"parity","ui":"NSView"}'
        mac_doc["side"] = "mac"
        mac_doc["host"] = {"system": "Darwin", "machine": "arm64"}
        mac_doc["source_sha"] = "5" * 40
        mac_doc["run"]["job"] = MAC_JOBS[runner]
        mac_doc["run"]["runner_name"] = "test-mac"
        mac_doc["toolchain"] = {
            "xcode": "27.0", "build": "27A123",
            "swift": "swift-driver version: 1.168.6 Apple Swift version 6.4",
            "clang": "Apple clang version 22.0.0",
            "macos_sdk": "27.0", "iossim_sdk": "27.0", "macos": "26.5", "macos_build": "25F70",
        }
        _validate_toolchain(mac_doc["toolchain"] | {
            "xcode": "26.0", "macos_sdk": "26.0", "iossim_sdk": "26.0",
        }, "mac", "xcode26")

        def rejects(call, message):
            try:
                call()
            except ValueError as error:
                assert message in str(error), error
            else:
                raise AssertionError(f"expected rejection containing {message!r}")

        swift_case = "swift-macos-consumerhost"
        inix_before, mac_before = json.dumps(inix_doc), json.dumps(mac_doc)
        ok, rows, diffs = compare_manifests(inix_doc, mac_doc, runner)
        assert ok and (swift_case, "PASS", []) in rows, diffs
        assert json.dumps(inix_doc) == inix_before and json.dumps(mac_doc) == mac_before

        def with_stdout(doc, name, stdout):
            cases = doc["cases"]
            return doc | {"cases": cases | {name: cases[name] | {"stdout": stdout}}}

        for stdout, message in (
            ('{"name":"parity",}', "invalid JSON"),
            ('{"name":"parity","ui":"NSView","ui":"NSView"}', "duplicate JSON field"),
            ('{"name":"parity","ui":"NSView"}\n{}', "Extra data"),
            ('{"name":"parity","ui":"NSView"}\ninfo', "Extra data"),
            ('["parity","NSView"]', "expected fields"),
            ('{"name":"parity"}', "expected fields"),
            ('{"name":"parity","ui":"NSView","extra":"value"}', "expected fields"),
            ('{"name":"parity","view":"NSView"}', "expected fields"),
            ('{"name":"parity","ui":true}', "expected str"),
            ('{"name":"parity","ui":NaN}', "expected str"),
        ):
            bad_inix = with_stdout(inix_doc, swift_case, stdout)
            bad_mac = with_stdout(mac_doc, swift_case, stdout)
            rejects(lambda: compare_manifests(bad_inix, mac_doc, runner), message)
            rejects(lambda: compare_manifests(inix_doc, bad_mac, runner), message)

        changed_mac = with_stdout(mac_doc, swift_case, '{"name":"parity","ui":"UIView"}')
        ok, _, diffs = compare_manifests(inix_doc, changed_mac, runner)
        assert not ok and len(diffs) == 1 and f"{swift_case}.stdout.ui" in diffs[0], diffs

        clang_case = "clang-macos-hello"
        json_inix = with_stdout(inix_doc, clang_case, inix_doc["cases"][swift_case]["stdout"])
        json_mac = with_stdout(mac_doc, clang_case, mac_doc["cases"][swift_case]["stdout"])
        ok, _, diffs = compare_manifests(json_inix, json_mac, runner)
        assert not ok and len(diffs) == 1 and f"{clang_case}.stdout" in diffs[0], diffs

        output = "".join(f"test {name} ... ok\n" for name in sorted(C_SELFTESTS))
        for guard in ("ok", "skipped"):
            stdout = output + f"test {LAUNCHD_GUARD} ... {guard}\n"
            passed = subprocess.CompletedProcess([], 0, stdout, "")
            failed = subprocess.CompletedProcess([], 1, stdout + "test deliberate_failure ... FAILED\n", "")
            result = _selftest_results(passed, failed)
            assert result["ok_cases"] == len(C_SELFTESTS) and result["launchd_guard"] == guard, result
        passed.stdout = output + "launchd_reply_guard: no session; skipped\n" + f"test {LAUNCHD_GUARD} ... ok\n"
        rejects(lambda: _selftest_results(passed, failed), "success for a skipped launchd guard")
        passed.stdout = output
        rejects(lambda: _selftest_results(passed, failed), "unexpected cases")

        repo = Path(tmp) / "pin-checkout"
        repo.mkdir()
        # Exercise the production check with committed evidence in a synthetic repository.
        _run(["git", "init", "--quiet"], cwd=repo)

        def commit():
            _run(["git", "add", "-A"], cwd=repo)
            _run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                  "-c", "commit.gpgsign=false", "commit", "-qm", "Test parity pin"], cwd=repo)

        fixture = repo / FIXTURE_DIR / "sample"
        fixture.parent.mkdir(parents=True)
        fixture.write_text("fixture\n", encoding="ascii")
        commit()
        inix_doc.update(_fixture_identity(repo))
        mac_doc["fixture_tree"] = inix_doc["fixture_tree"]
        check_pins(repo)

        reference_dir = repo / REFERENCE_DIR
        reference_dir.mkdir(parents=True)
        reference_path = reference_dir / f"{runner}.json"
        digest_path = reference_path.with_suffix(".sha256")

        def pin(doc, pool=runner):
            path = reference_dir / f"{pool}.json"
            raw = json.dumps(doc).encode()
            path.write_bytes(raw)
            path.with_suffix(".sha256").write_text(hashlib.sha256(raw).hexdigest() + "\n", encoding="ascii")

        def load():
            return _validate_reference(reference_path.read_bytes(), digest_path.read_bytes(),
                                       runner, {inix_doc["fixture_tree"]})

        rejects(lambda: load_pinned_reference(repo, _reference_files(repo), runner, {inix_doc["fixture_tree"]}),
                "no complete pinned Mac reference")
        pin(mac_doc)
        assert not _reference_files(repo), "untracked files must not count as pins"
        digest_path.unlink()
        commit()
        rejects(lambda: check_pins(repo), "no complete pinned Mac reference")
        pin(mac_doc)
        commit()
        check_pins(repo)
        mac26 = mac_doc | {
            "mac_runner": "xcode26",
            "run": mac_doc["run"] | {"job": MAC_JOBS["xcode26"]},
            "toolchain": mac_doc["toolchain"] | {
                "xcode": "26.0", "build": "17A324", "macos_sdk": "26.0", "iossim_sdk": "26.0",
            },
        }
        pin(mac26, "xcode26")
        commit()
        check_pins(repo)
        ok, _, diffs = compare_manifests(inix_doc | {"mac_runner": "xcode26"}, mac26, "xcode26")
        assert ok and not diffs, diffs  # Compare fixture observations across SDK versions.
        reference_path.write_bytes(reference_path.read_bytes() + b" ")
        check_pins(repo)  # Local edits do not affect committed pins.
        commit()
        rejects(lambda: check_pins(repo), "SHA-256 mismatch")
        invalid = b"{"
        reference_path.write_bytes(invalid)
        digest_path.write_text(hashlib.sha256(invalid).hexdigest() + "\n", encoding="ascii")
        commit()
        rejects(lambda: check_pins(repo), "Expecting property name")
        (reference_dir / "xcode26.json").unlink()
        (reference_dir / "xcode26.sha256").unlink()
        pin(mac_doc)
        fixture.write_text("fixture changed\n", encoding="ascii")
        commit()
        rejects(lambda: check_pins(repo), "fixture tree changed")

        # A pin survives a change of a file that the suite does not read, and of nothing else.
        def tree():
            commit()
            return _fixture_identity(repo)["fixture_tree"]

        script = fixture.parent / "check.sh"
        script.write_text("# old comment\n", encoding="ascii")
        (fixture.parent / "sample.d").mkdir()  # "sample" sorts before "sample.d/", and a folder sorts by its slash
        (fixture.parent / "sample.d" / "deep").write_text("deep\n", encoding="ascii")
        captured = tree()
        blob = _run(["git", "rev-parse", f"HEAD:{FIXTURE_DIR}/check.sh"], cwd=repo).stdout.strip()
        pin(mac_doc | {"fixture_tree": captured})
        script.write_text("# new comment\n", encoding="ascii")
        current = tree()
        assert current != captured
        rejects(lambda: check_pins(repo), "fixture tree changed")
        # The tree would hash to the captured ID with each of these too. A file that the suite reads, or one that is in
        # no list, must never be excused: the list decides, not the text of run_suite.
        for path in sorted(MEASURED_FILES) + ["sample", "hello.c", "check.sh/", "./check.sh"]:
            CAPTURED_BLOBS[captured] = {"check.sh": blob, path: blob}
            try:
                rejects(lambda: check_pins(repo), "not in UNMEASURED_FILES: " + path)
            finally:
                del CAPTURED_BLOBS[captured]
        CAPTURED_BLOBS[captured] = {"check.sh": blob}
        try:
            check_pins(repo)
            trees = _captured_trees(repo, current)
            assert trees == {current, captured}, trees
            new_inix, old_mac = inix_doc | {"fixture_tree": current}, mac_doc | {"fixture_tree": captured}
            assert compare_manifests(new_inix, old_mac, runner, trees)[0]
            rejects(lambda: compare_manifests(new_inix, old_mac, runner), "different fixture trees")
            assert _captured_trees(repo, "0" * 40) == {"0" * 40}, "an unknown tree proves nothing"
            for path, change in (
                (fixture, lambda: fixture.write_text("another input\n", encoding="ascii")),
                (fixture.parent / "Package.resolved", lambda: (fixture.parent / "Package.resolved").write_text("{}")),
                (script, lambda: script.chmod(0o755)),
                (script, script.unlink),
            ):
                change()
                assert _captured_trees(repo, tree()) == {_fixture_identity(repo)["fixture_tree"]}, path
                rejects(lambda: check_pins(repo), "fixture tree changed")
                _run(["git", "revert", "--no-edit", "HEAD"], cwd=repo, env=os.environ | {
                    f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER")
                    for key, value in (("NAME", "Fixture"), ("EMAIL", "fixture@example.invalid"))})
                check_pins(repo)
        finally:
            del CAPTURED_BLOBS[captured]
        rejects(lambda: _check_fixture_files(repo), "in neither MEASURED_FILES nor UNMEASURED_FILES: sample")

        # The lists agree with run_suite: each path that it joins to the fixture folder is measured, it gives the folder
        # to nothing else but SwiftPM, and everything that SwiftPM can look at there is measured.
        suite = list(ast.walk(ast.parse(inspect.getsource(run_suite))))
        joined = ["/".join(map(ast.literal_eval, node.args[1:])) for node in suite if isinstance(node, ast.Call)
                  and ast.unparse(node.func) == "os.path.join" and ast.unparse(node.args[0]) == "consumer"]
        assert sorted(joined) == ["app/Info.plist", "c/hello.c", "c/selftest.c"] and MEASURED_FILES.issuperset(joined), joined
        packages = [node for node in suite if isinstance(node, ast.List)
                    and [ast.unparse(part) for part in node.elts[:2]] == ["'--package-path'", "consumer"]]
        reads = {name: sum(isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, ast.Load)
                           for node in suite) for name in ("consumer", "source")}
        assert reads == {"consumer": len(joined) + len(packages), "source": 1} and packages, reads
        swiftpm = ("Package", "Sources/", "Tests/", "Plugins/", "Snippets/", ".swiftpm/")
        assert not [path for path in UNMEASURED_FILES if path.startswith(swiftpm)]

        reference_path.unlink()
        commit()
        rejects(lambda: check_pins(repo), "no complete pinned Mac reference")
        pin(mac_doc)
        ok, rows, diffs = compare_manifests(inix_doc, load(), runner)
        assert ok and len(rows) == 6 and not diffs, (ok, diffs)
        skipped_mac = json.loads(json.dumps(mac_doc))
        skipped_mac["cases"]["clang-macos-selftest"]["launchd_guard"] = "skipped"
        ok, rows, _ = compare_manifests(inix_doc, skipped_mac, runner)
        assert ok and ("clang-macos-selftest", "PARTIAL", []) in rows, rows
        skipped_inix = json.loads(json.dumps(inix_doc))
        skipped_inix["cases"]["clang-macos-selftest"]["launchd_guard"] = "skipped"
        rejects(lambda: compare_manifests(skipped_inix, skipped_mac, runner), "unexpected launchd_guard")
        rejects(lambda: _validate_reference(reference_path.read_bytes(), digest_path.read_bytes(),
                                            "xcode26", {inix_doc["fixture_tree"]}), "xcode26")
        rejects(lambda: _check_fresh_reference(inix_doc, mac_doc, inix_doc["run"]), "different fixture checkouts")
        fresh_mac = mac_doc | {"source_sha": inix_doc["source_sha"]}
        _check_fresh_reference(inix_doc, fresh_mac, inix_doc["run"])
        stale_mac = fresh_mac | {"run": fresh_mac["run"] | {"run_attempt": "2"}}
        rejects(lambda: _check_fresh_reference(inix_doc, stale_mac, inix_doc["run"]), "mac manifest run_attempt")

        reference_path.write_bytes(reference_path.read_bytes() + b" ")
        rejects(load, "SHA-256 mismatch")
        pin(mac_doc)
        wrong_format = digest_path.read_bytes().strip()
        digest_path.write_bytes(wrong_format)
        rejects(load, "pinned manifest SHA-256")
        pin(mac_doc)
        duplicate = reference_path.read_bytes().replace(b'{"schema_version":', b'{"side": "mac", "schema_version":', 1)
        reference_path.write_bytes(duplicate)
        digest_path.write_text(hashlib.sha256(duplicate).hexdigest() + "\n", encoding="ascii")
        rejects(load, "duplicate JSON field")
        for path, replacement, message in (
            (("schema_version",), "mac-parity-v1", "expected schema"),
            (("side",), "inix", "expected schema"),
            (("mac_runner",), "xcode26", "expected schema"),
            (("host", "system"), "Linux", "unexpected host"),
            (("run", "job"), "inix-regression", "workflow or job provenance"),
            (("run", "workflow"), "other/workflow", "workflow or job provenance"),
            (("run", "workflow_sha"), "main", "workflow commit"),
            (("run", "run_attempt"), "0", "run_attempt"),
            (("toolchain", "xcode"), "27.1", "xcode27 xcode"),
            (("toolchain", "iossim_sdk"), "unknown", "mac iossim_sdk"),
            (("cases", "swift-iossim-consumerhost"), None, "mac.cases"),
            (("cases", "clang-macos-hello", "stdout"), None, "expected fields"),
            (("cases", "clang-macos-hello", "exit_code"), False, "expected int"),
            (("cases", "clang-macos-hello", "exit_code"), 1, "exit_code"),
            (("cases", "clang-macos-selftest", "ok_cases"), 0, "ok_cases"),
            (("cases", "codesign-entitlements", "adhoc"), False, "adhoc"),
            (("cases", "bundle-consumerapp", "macho", "has_code_signature"), False, "has_code_signature"),
        ):
            candidate = json.loads(json.dumps(mac_doc))
            parent = candidate
            for key in path[:-1]:
                parent = parent[key]
            if replacement is None:
                del parent[path[-1]]
            else:
                parent[path[-1]] = replacement
            pin(candidate)
            rejects(load, message)

        pin(mac_doc)
        changed = json.loads(json.dumps(inix_doc))
        changed["cases"]["clang-macos-hello"]["stdout"] = "12"
        ok, _, diffs = compare_manifests(changed, load(), runner)
        assert not ok and len(diffs) == 1 and "stdout" in diffs[0]
        del changed["cases"]["swift-iossim-consumerhost"]
        rejects(lambda: compare_manifests(changed, load(), runner), "inix.cases")

        # Encode/decode roundtrip
        src = os.path.join(tmp, "inix.json")
        dst = os.path.join(tmp, "inix-decoded.json")
        with open(src, "w", encoding="utf-8") as fh:
            json.dump(inix_doc, fh, sort_keys=True)
        b64 = encode_manifest(src)
        decode_manifest(b64, dst)
        assert Path(dst).read_bytes() == Path(src).read_bytes()

    _check_fixture_files(REPO)
    check_pins(REPO)
    print("mac-parity-regression self-test: ok")
    return 0


def main(argv):
    if argv == ["--self-test"]:
        return self_test()

    parser = argparse.ArgumentParser(description="iNIX vs Mac parity regression harness")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run")
    p_run.add_argument("--side", choices=("inix", "mac"), required=True)
    p_run.add_argument("--work", required=True)
    p_run.add_argument("--out", required=True)
    p_run.add_argument("--source", type=os.path.abspath, default=REPO)
    p_run.add_argument("--mac-runner", choices=MAC_JOBS, required=True)

    p_ref = sub.add_parser("check-reference")
    p_ref.add_argument("--source", default=REPO)
    p_ref.add_argument("--mac-runner", choices=MAC_JOBS, required=True)

    sub.add_parser("check-pins")

    p_cmp = sub.add_parser("compare")
    p_cmp.add_argument("--inix", required=True)
    p_cmp.add_argument("--mac")
    p_cmp.add_argument("--mac-runner", choices=MAC_JOBS, required=True)
    p_cmp.add_argument("--summary", default="")

    p_enc = sub.add_parser("encode")
    p_enc.add_argument("--in", dest="inp", required=True)

    p_dec = sub.add_parser("decode")
    p_dec.add_argument("--b64", required=True)
    p_dec.add_argument("--out", required=True)

    args = parser.parse_args(argv)
    if args.cmd == "run":
        if os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
            raise ValueError("parity manifests must come from the manual workflow")
        doc = {
            "schema_version": SCHEMA_VERSION,
            "side": args.side,
            "mac_runner": args.mac_runner,
            "host": {"system": platform.system(), "machine": platform.machine()},
            **_fixture_identity(args.source),
            "run": _workflow_run(),
        }
        if args.side == "mac":
            if doc["host"] != {"system": "Darwin", "machine": "arm64"}:
                raise ValueError("native Mac reference capture requires Darwin arm64")
        doc["toolchain"] = _mac_toolchain() if args.side == "mac" else _inix_toolchain()
        _validate_toolchain(doc["toolchain"], args.side, args.mac_runner)
        doc["cases"] = run_suite(args.side, args.work, args.source)
        _validate_manifest(doc, args.side, args.mac_runner)
        payload = json.dumps(doc, indent=2, sort_keys=True)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        raw = (payload + "\n").encode("utf-8")
        Path(args.out).write_bytes(raw)
        print(f"Parity manifest SHA-256 {hashlib.sha256(raw).hexdigest()}")
        print("=====INIX-MAC-PARITY-BEGIN=====")
        print(payload)
        print("=====INIX-MAC-PARITY-END=====")
        return 0

    if args.cmd == "encode":
        print(encode_manifest(args.inp))
        return 0

    if args.cmd == "decode":
        decode_manifest(args.b64, args.out)
        return 0

    if args.cmd == "check-pins":
        _check_fixture_files(REPO)
        check_pins(REPO)
        return 0

    if args.cmd == "check-reference":
        fixture_tree = _fixture_identity(args.source)["fixture_tree"]
        # Proven in REPO, as `compare` does it: a candidate with another fixture tree stops here, not after its build.
        trees = _captured_trees(REPO, fixture_tree)
        doc = load_pinned_reference(REPO, _reference_files(REPO), args.mac_runner, trees)
        print(f"Validated pinned {args.mac_runner} Mac reference for fixture tree {fixture_tree}"
              + _capture_note(doc, fixture_tree))
        return 0

    if args.cmd == "compare":
        with open(args.inix, encoding="utf-8") as fh:
            inix_doc = json.load(fh, object_pairs_hook=_unique_fields)
        _validate_manifest(inix_doc, "inix", args.mac_runner)
        run = _workflow_run()
        trees = ()
        if args.mac:
            with open(args.mac, encoding="utf-8") as fh:
                mac_doc = json.load(fh, object_pairs_hook=_unique_fields)
            _validate_manifest(mac_doc, "mac", args.mac_runner)
            _check_fresh_reference(inix_doc, mac_doc, run)
        else:
            _check_current_attempt(inix_doc, run)
            trees = _captured_trees(REPO, inix_doc["fixture_tree"])
            mac_doc = load_pinned_reference(REPO, _reference_files(REPO), args.mac_runner, trees)
        ok, rows, diffs = compare_manifests(inix_doc, mac_doc, args.mac_runner, trees)
        run_id = mac_doc["run"]["run_id"]
        mac_tools = mac_doc["toolchain"]
        inix_tools = inix_doc["toolchain"]
        sdk_fields = ("macos_sdk", "iossim_sdk")
        sdk_versions_match = (all(inix_tools[key] == mac_tools[key] for key in sdk_fields)
                              and inix_tools["clang_macos_sdk"] == mac_tools["macos_sdk"])
        sdk_scope = "Matching SDK version numbers" if sdk_versions_match else "Cross-SDK comparison"
        lines = [
            "### iNIX vs Mac Parity Regression",
            "",
            f"Mac reference from [run {run_id}](https://github.com/DynacomSolutions/iNIX/actions/runs/{run_id})"
            f", attempt {mac_doc['run']['run_attempt']}{_capture_note(mac_doc, inix_doc['fixture_tree'])}.",
            "",
            f"**{sdk_scope}.** Results cover the recorded fixture observations under the toolchains below.",
            "",
            "| Input | iNIX | Mac |",
            "| --- | --- | --- |",
            f"| Xcode | n/a | {mac_tools['xcode']} ({mac_tools['build']}) |",
            f"| Swift | {inix_tools['swift']} | {mac_tools['swift']} |",
            f"| Clang | {inix_tools['clang']} | {mac_tools['clang']} |",
            f"| Linker | {inix_tools['linker']} | Xcode linker |",
            f"| Signer | {inix_tools['signer']} | macOS codesign |",
            f"| C macOS SDK | {inix_tools['clang_macos_sdk']} | {mac_tools['macos_sdk']} |",
            f"| Swift macOS SDK | {inix_tools['macos_sdk']} | {mac_tools['macos_sdk']} |",
            f"| Swift iOS Simulator SDK | {inix_tools['iossim_sdk']} | {mac_tools['iossim_sdk']} |",
            f"| macOS runtime | {inix_tools['macos']} ({inix_tools['macos_build']}) via {inix_tools['qemu']} "
            f"| {mac_tools['macos']} ({mac_tools['macos_build']}) native |",
            "",
            "| Case | Status |",
            "| --- | --- |",
        ]
        for name, status, _ in rows:
            lines.append(f"| `{name}` | {status} |")
        if mac_doc["cases"]["clang-macos-selftest"]["launchd_guard"] == "skipped":
            lines.extend(["", "The iNIX launchd guard passed. The Mac launchd guard skipped, so that probe has no parity result."])
        if diffs:
            lines.append("")
            lines.append("#### Parity mismatches")
            for diff in diffs:
                lines.append(f"- `{diff}`")
        report = "\n".join(lines) + "\n"
        print(report)
        if args.summary:
            with open(args.summary, "a", encoding="utf-8") as fh:
                fh.write(report)
        return 0 if ok else 1

    return 2


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv[1:]))
    except (OSError, RuntimeError, ValueError) as error:
        print(f"Mac parity: {error}", file=sys.stderr)
        raise SystemExit(2) from error
