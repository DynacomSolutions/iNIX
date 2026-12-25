#!/usr/bin/env python3
"""Compile and link small SDK-backed Objective-C framework canaries on Linux."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

TARGETS = [
    {"name": "ios-device", "sdk": "iPhoneOS", "triple": "arm64-apple-ios17.0", "ld_platform": "ios", "minimum": "17.0", "framework": "UIKit", "symbol": "UIDevice", "method": "currentDevice"},
    {"name": "ios-simulator", "sdk": "iPhoneSimulator", "triple": "arm64-apple-ios17.0-simulator", "ld_platform": "ios-simulator", "minimum": "17.0", "framework": "UIKit", "symbol": "UIDevice", "method": "currentDevice"},
    {"name": "tvos-device", "sdk": "AppleTVOS", "triple": "arm64-apple-tvos17.0", "ld_platform": "tvos", "minimum": "17.0", "framework": "UIKit", "symbol": "UIDevice", "method": "currentDevice"},
    {"name": "tvos-simulator", "sdk": "AppleTVSimulator", "triple": "arm64-apple-tvos17.0-simulator", "ld_platform": "tvos-simulator", "minimum": "17.0", "framework": "UIKit", "symbol": "UIDevice", "method": "currentDevice"},
    {"name": "watchos-device", "sdk": "WatchOS", "triple": "arm64-apple-watchos10.0", "ld_platform": "watchos", "minimum": "10.0", "framework": "WatchKit", "symbol": "WKInterfaceDevice", "method": "currentDevice"},
    {"name": "watchos-simulator", "sdk": "WatchSimulator", "triple": "arm64-apple-watchos10.0-simulator", "ld_platform": "watchos-simulator", "minimum": "10.0", "framework": "WatchKit", "symbol": "WKInterfaceDevice", "method": "currentDevice"},
    {"name": "xros-device", "sdk": "XROS", "triple": "arm64-apple-xros1.0", "ld_platform": "xros", "minimum": "1.0", "framework": "UIKit", "symbol": "UIDevice", "method": "currentDevice"},
    {"name": "xros-simulator", "sdk": "XRSimulator", "triple": "arm64-apple-xros1.0-simulator", "ld_platform": "xros-simulator", "minimum": "1.0", "framework": "UIKit", "symbol": "UIDevice", "method": "currentDevice"},
    {"name": "macos-arm64", "sdk": "MacOSX", "triple": "arm64-apple-macosx12.0", "ld_platform": "macos", "minimum": "12.0", "framework": "AppKit", "symbol": "NSApplication", "method": "sharedApplication"},
]

# Snapshot of Apple's system-requirements table checked on 16 October 2026.
# This is an explicit acceptance profile, not a default for diagnostic runs.
CURRENT_SDK_MINIMUMS = {
    "iPhoneOS": "27.1", "iPhoneSimulator": "27.1",
    "AppleTVOS": "27.0", "AppleTVSimulator": "27.0",
    "WatchOS": "27.0", "WatchSimulator": "27.0",
    "XROS": "27.0", "XRSimulator": "27.0", "MacOSX": "27.0",
}


class ProbeError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run(command: list[str], cwd: Path, records: list[dict], timeout: int) -> dict:
    record = {"command": command, "display": shlex.join(command), "timeout_seconds": timeout}
    try:
        result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        record.update({"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or ""
        stderr = error.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        record.update({"exit_code": None, "timed_out": True, "stdout": stdout, "stderr": stderr})
    except OSError as error:
        record.update({"exit_code": None, "error": str(error)})
    records.append(record)
    return record


def locate_sdk(sdk_root: Path, sdk_name: str) -> Path:
    candidates: list[Path] = []
    visited: set[tuple[int, int]] = set()
    for current, dirs, _files in os.walk(sdk_root, followlinks=True):
        try:
            stat = os.stat(current)
            inode = (stat.st_dev, stat.st_ino)
            if inode in visited:
                dirs[:] = []
                continue
            visited.add(inode)
        except OSError:
            dirs[:] = []
            continue
        for name in dirs[:]:
            if name == f"{sdk_name}.sdk":
                settings = Path(current) / name / "SDKSettings.json"
                if settings.is_file():
                    candidates.append(settings)
                dirs.remove(name)
    if not candidates:
        raise ProbeError(f"SDKSettings.json not found for {sdk_name}.sdk below {sdk_root}")
    if len(candidates) > 1:
        raise ProbeError(f"multiple {sdk_name}.sdk inputs found below {sdk_root}: {candidates}")
    return candidates[0].parent


def sdk_version(sdk: Path) -> tuple[str, Path]:
    settings_path = sdk / "SDKSettings.json"
    settings = json.loads(settings_path.read_text())
    version = settings.get("Version") or settings.get("DefaultDeploymentTarget")
    if not version:
        raise ProbeError(f"no Version or DefaultDeploymentTarget in {settings_path}")
    return str(version), settings_path


def version_tuple(value: str) -> tuple[int, ...]:
    if not re.fullmatch(r"\d+(?:\.\d+)*", value):
        raise ProbeError(f"unrecognised SDK version: {value!r}")
    return tuple(int(part) for part in value.split("."))


def version_at_least(actual: str, minimum: str) -> bool:
    actual_parts = version_tuple(actual)
    minimum_parts = version_tuple(minimum)
    width = max(len(actual_parts), len(minimum_parts))
    return actual_parts + (0,) * (width - len(actual_parts)) >= minimum_parts + (0,) * (width - len(minimum_parts))


def minimum_versions(require_current: bool, overrides: list[str]) -> dict[str, str]:
    result = dict(CURRENT_SDK_MINIMUMS) if require_current else {}
    valid_sdks = {target["sdk"] for target in TARGETS}
    for item in overrides:
        sdk_name, separator, version = item.partition("=")
        if not separator or sdk_name not in valid_sdks:
            raise ProbeError(f"minimum SDK must be SDK_NAME=VERSION for one of {sorted(valid_sdks)}: {item!r}")
        version_tuple(version)
        result[sdk_name] = version
    return result


def source_for(target: dict, include_framework: bool) -> str:
    if not include_framework:
        return '''#import <Foundation/Foundation.h>\n\n__attribute__((visibility("default")))\nid probe_foundation_api(void) {\n    @autoreleasepool { return [NSDate date]; }\n}\n'''
    framework = target["framework"]
    symbol = target["symbol"]
    method = target["method"]
    return f'''#import <Foundation/Foundation.h>\n#import <{framework}/{framework}.h>\n\n__attribute__((visibility("default")))\nid probe_framework_api(void) {{\n    @autoreleasepool {{\n        NSDate *date = [NSDate date];\n        id frameworkObject = [{symbol} {method}];\n        return frameworkObject ? date : nil;\n    }}\n}}\n'''


def validate_inspection(target: dict, readobj_text: str, objdump_text: str) -> None:
    arch = "x86_64" if "x86_64" in target["triple"] else "arm64"
    arch_pattern = {"arm64": r"(?:arm64|aarch64)", "x86_64": r"(?:x86_64|x86-64)"}[arch]
    format_match = re.search(r"^Format:\s*(.+)$", readobj_text, re.MULTILINE)
    if not format_match or not re.search(rf"Mach-O(?: 64-bit)?\s+{arch_pattern}\b", format_match.group(1), re.IGNORECASE):
        raise ProbeError(f"output is not a {arch} Mach-O")
    if "64-bit" not in format_match.group(1) and not re.search(r"\b(?:AddressSize:\s*64bit|Magic:\s*Magic64)\b", readobj_text):
        raise ProbeError("output is not 64-bit")
    if not re.search(r"\bFileType:\s*(?:Dylib|DynamicLibrary)\b", readobj_text):
        raise ProbeError("output is not a Mach-O dynamic library")
    if not re.search(r"\bCmd:\s*LC_BUILD_VERSION\b", readobj_text):
        raise ProbeError("LC_BUILD_VERSION command is missing")
    actual = re.search(r"^\s*Platform:\s*([A-Za-z0-9_-]+)", readobj_text, re.MULTILINE)
    aliases = {
        "ios": {"ios"}, "ios-simulator": {"iossimulator", "ios-simulator"},
        "tvos": {"tvos"}, "tvos-simulator": {"tvossimulator", "tvos-simulator"},
        "watchos": {"watchos"}, "watchos-simulator": {"watchossimulator", "watchos-simulator"},
        "xros": {"xros"}, "xros-simulator": {"xrossimulator", "xrsimulator", "xros-simulator"},
        "macos": {"macos"},
    }
    normalized = actual.group(1).lower().replace("_", "") if actual else ""
    if normalized not in {alias.lower().replace("_", "") for alias in aliases[target["ld_platform"]]}:
        raise ProbeError(f"expected LC_BUILD_VERSION {target['ld_platform']}, found {actual.group(1) if actual else 'none'}")
    if not re.search(r"LC_ID_DYLIB", objdump_text):
        raise ProbeError("linked dynamic library LC_ID_DYLIB install-name command is missing")


def execute_canary(target: dict, sdk: Path, version: str, output: Path, tools: dict, timeout: int, include_framework: bool) -> dict:
    label = "framework" if include_framework else "foundation"
    result = {"status": "fail", "commands": [], "diagnostics": []}
    work = output / "work"
    source = work / f"{target['name']}-{label}.m"
    obj = work / f"{target['name']}-{label}.o"
    dylib = output / f"{target['name']}-{label}.dylib"
    try:
        source.write_text(source_for(target, include_framework))
        module_cache = work / "module-cache"
        module_cache.mkdir(parents=True, exist_ok=True)
        compile_cmd = [tools["clang"], "-target", target["triple"], "-isysroot", str(sdk), "-fobjc-arc", "-fmodules", f"-fmodules-cache-path={module_cache}", "-fvisibility=hidden", "-c", str(source), "-o", str(obj)]
        compiled = run(compile_cmd, output, result["commands"], timeout)
        if compiled.get("exit_code") != 0:
            result["diagnostics"].append("Objective-C compile failed or timed out")
            return result
        frameworks = ["Foundation"] + ([target["framework"]] if include_framework else [])
        link_cmd = [tools["linker"], "-arch", "x86_64" if "x86_64" in target["triple"] else "arm64", "-platform_version", target.get("link_platform", target["ld_platform"]), target["minimum"], version, "-syslibroot", str(sdk), "-dylib", "-install_name", f"@rpath/{dylib.name}"]
        for framework in frameworks:
            link_cmd.extend(["-framework", framework])
        link_cmd.extend(["-lobjc", "-lSystem", str(obj), "-o", str(dylib)])
        linked = run(link_cmd, output, result["commands"], timeout)
        if linked.get("exit_code") != 0:
            result["diagnostics"].append("framework link failed or timed out")
            return result
        readobj = run([tools["readobj"], "--file-headers", "--macho-version-min", str(dylib)], output, result["commands"], timeout)
        objdump = run([tools["objdump"], "--macho", "--private-headers", str(dylib)], output, result["commands"], timeout)
        if readobj.get("exit_code") != 0 or objdump.get("exit_code") != 0:
            result["diagnostics"].append("linked output inspection failed")
            return result
        result["inspection"] = {"readobj": readobj.get("stdout", ""), "objdump": objdump.get("stdout", "")}
        validate_inspection(target, result["inspection"]["readobj"], result["inspection"]["objdump"])
        result.update({"status": "pass", "output": dylib.name, "output_sha256": sha256(dylib), "output_size_bytes": dylib.stat().st_size})
    except Exception as error:
        result["diagnostics"].append(f"{type(error).__name__}: {error}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-root", type=Path, required=True, help="read-only root containing Xcode.app or SDK directories")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--linker", default="ld64.lld")
    parser.add_argument("--readobj", default="llvm-readobj")
    parser.add_argument("--objdump", default="llvm-objdump")
    parser.add_argument("--timeout", type=int, default=120)
    parser.add_argument("--sdk-input-sha256", help="SHA-256 of the source SDK archive or immutable input package")
    parser.add_argument("--require-current-sdk", action="store_true", help="require the documented current stable minimum for every SDK (iOS 27.1; other platforms 27.0 as checked 2026-10-16)")
    parser.add_argument("--minimum-sdk", action="append", default=[], metavar="SDK=VERSION", help="override/add a per-SDK minimum, for example iPhoneOS=27.1")
    parser.add_argument("--continue-on-failure", action="store_true", help="write all target results and return zero even when one or more targets fail")
    args = parser.parse_args()

    try:
        minimums = minimum_versions(args.require_current_sdk, args.minimum_sdk)
    except ProbeError as error:
        parser.error(str(error))

    sdk_root = args.sdk_root.resolve()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error(f"output directory must be empty: {output}")
    checks: list[dict] = []
    report = {
        "kind": "SDK-backed Objective-C compile/link canaries; no execution",
        "host": {"system": platform.system(), "machine": platform.machine(), "release": platform.release()},
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "sdk_input_root": str(sdk_root),
        "sdk_input_sha256": args.sdk_input_sha256,
        "tool_versions": {},
        "acceptance_profile": "current-stable" if args.require_current_sdk else ("minimum-override" if minimums else "diagnostic"),
        "minimum_sdk_versions": minimums,
        "canary_inventory": json.loads((Path(__file__).resolve().parent / "canary-inventory.json").read_text()),
        "targets": [],
        "result": "running",
        "checks": checks,
    }
    report_path = output / "sdk-probe-results.json"
    try:
        if platform.system() != "Linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
            raise ProbeError(f"host must be x86_64 Linux; found {platform.system()} {platform.machine()}")
        if not sdk_root.is_dir():
            raise ProbeError(f"SDK root is not a directory: {sdk_root}")
        required = {}
        configured_tools = {"clang": args.clang, "linker": args.linker, "readobj": args.readobj, "objdump": args.objdump}
        for role, tool in configured_tools.items():
            path = shutil.which(tool)
            if not path:
                raise ProbeError(f"tool not found on PATH: {tool}")
            required[role] = path
            version = run([path, "--version"], output, checks, args.timeout)
            if version.get("exit_code") != 0:
                raise ProbeError(f"unable to read version for {tool}")
            report["tool_versions"][role] = {"configured_name": tool, "path": path, "version": version.get("stdout") or version.get("stderr")}
        report["clang_executable"] = str(Path(required["clang"]).resolve())
        clang_path = Path(required["clang"]).resolve()
        clang_header = clang_path.read_bytes()[:20]
        if len(clang_header) < 20 or clang_header[:4] != b"\x7fELF" or clang_header[4] != 2 or clang_header[5] != 1 or int.from_bytes(clang_header[18:20], "little") != 62:
            raise ProbeError("Clang executable must be 64-bit little-endian x86_64 Linux ELF")
        report["clang_elf_e_machine"] = 62
        report["clang_elf_sha256"] = sha256(clang_path)

        work = output / "work"
        work.mkdir()
        all_builds_ok = True
        all_acceptance_ok = True
        sdk_cache: dict[str, tuple[Path, str, Path]] = {}
        for target in TARGETS:
            result = {**target, "status": "fail"}
            report["targets"].append(result)
            try:
                if target["sdk"] not in sdk_cache:
                    sdk = locate_sdk(sdk_root, target["sdk"])
                    version, settings_path = sdk_version(sdk)
                    sdk_cache[target["sdk"]] = (sdk, version, settings_path)
                sdk, version, settings_path = sdk_cache[target["sdk"]]
                result.update({"sdk_path": str(sdk), "sdk_version": version, "sdk_settings_sha256": sha256(settings_path)})
                minimum = minimums.get(target["sdk"])
                if minimum:
                    try:
                        accepted = version_at_least(version, minimum)
                    except ProbeError as error:
                        accepted = False
                        result.setdefault("diagnostics", []).append(str(error))
                    result["acceptance"] = {"status": "pass" if accepted else "fail", "minimum_sdk_version": minimum}
                    if not accepted:
                        result.setdefault("diagnostics", []).append(f"SDK {version} is below required minimum {minimum}")
                        all_acceptance_ok = False
                else:
                    result["acceptance"] = {"status": "not-requested"}
                result["foundation"] = execute_canary(target, sdk, version, output, required, args.timeout, False)
                result["framework"] = execute_canary(target, sdk, version, output, required, args.timeout, True)
                result["build_status"] = "pass" if result["foundation"]["status"] == "pass" and result["framework"]["status"] == "pass" else "fail"
                result["status"] = result["build_status"]
                all_builds_ok = all_builds_ok and result["build_status"] == "pass"
            except Exception as error:
                result["diagnostics"] = [f"{type(error).__name__}: {error}"]
                result["acceptance"] = {"status": "fail" if target["sdk"] in minimums else "not-evaluated"}
                all_builds_ok = False
                if target["sdk"] in minimums:
                    all_acceptance_ok = False
        report["build_result"] = "pass" if all_builds_ok else "fail"
        report["acceptance_result"] = "not-requested" if not minimums else ("pass" if all_acceptance_ok else "fail")
        report["result"] = "pass" if all_builds_ok and (not minimums or all_acceptance_ok) else "fail"
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        if report["result"] == "pass" or args.continue_on_failure:
            return 0
        return 1
    except Exception as error:
        report["result"] = "fail"
        report["failure"] = f"{type(error).__name__}: {error}"
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        return 0 if args.continue_on_failure else 1


if __name__ == "__main__":
    raise SystemExit(main())
