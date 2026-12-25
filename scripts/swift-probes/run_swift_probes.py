#!/usr/bin/env python3
"""Compile and link Swift Apple GUI canaries on Linux; never execute them."""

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
    {"name": "ios-arm64", "sdk": "iPhoneOS", "triple": "arm64-apple-ios17.0", "arch": "arm64", "platform": "IOS", "framework": "UIKit", "source": "ios/main.swift"},
    {"name": "tvos-arm64", "sdk": "AppleTVOS", "triple": "arm64-apple-tvos17.0", "arch": "arm64", "platform": "TVOS", "framework": "UIKit", "source": "tvos/main.swift"},
    {"name": "macos-arm64", "sdk": "MacOSX", "triple": "arm64-apple-macosx12.0", "arch": "arm64", "platform": "MACOS", "framework": "AppKit", "source": "macos/main.swift"},
]


class ProbeError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def locate_sdk(root: Path, name: str) -> Path:
    sdk_pattern = re.compile(rf"^{re.escape(name)}(?:\d+(?:\.\d+)*)?\.sdk$", re.IGNORECASE)
    if sdk_pattern.fullmatch(root.name) and (root / "SDKSettings.json").is_file():
        return root.resolve()
    found: dict[Path, Path] = {}
    visited: set[tuple[int, int]] = set()
    for current, dirs, _files in os.walk(root, followlinks=True):
        try:
            st = os.stat(current)
        except OSError:
            dirs[:] = []
            continue
        identity = (st.st_dev, st.st_ino)
        if identity in visited:
            dirs[:] = []
            continue
        visited.add(identity)
        for directory in dirs[:]:
            if sdk_pattern.fullmatch(directory):
                candidate = Path(current) / directory
                if (candidate / "SDKSettings.json").is_file():
                    found.setdefault(candidate.resolve(), candidate)
                dirs.remove(directory)
    if len(found) != 1:
        raise ProbeError(f"expected one {name}.sdk below {root}, found {len(found)}")
    return next(iter(found))


def read_sdk_version(sdk: Path) -> str:
    settings_path = sdk / "SDKSettings.json"
    settings = json.loads(settings_path.read_text())
    version = settings.get("Version") or settings.get("DefaultDeploymentTarget")
    if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+)*", version):
        raise ProbeError(f"SDKSettings.json has no usable version: {settings_path}")
    return version


def select_targets(requested: list[str] | None) -> list[dict]:
    if not requested:
        return TARGETS.copy()
    by_name = {target["name"]: target for target in TARGETS}
    selected = []
    seen = set()
    for name in requested:
        if name == "macos-x86_64":   # 10.INIX-919
            raise ProbeError("x86_64 macOS is not supported: iNIX makes arm64 macOS apps only (use macos-arm64)")
        if name in seen:
            raise ProbeError(f"target was requested more than once: {name}")
        if name not in by_name:
            raise ProbeError(f"unknown target: {name} (choose from {', '.join(by_name)})")
        selected.append(by_name[name])
        seen.add(name)
    return selected


def run(command: list[str], cwd: Path, records: list[dict], timeout: int) -> dict:
    record = {"command": command, "display": shlex.join(command), "timeout_seconds": timeout}
    try:
        result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        record.update({"exit_code": result.returncode, "stdout": result.stdout, "stderr": result.stderr})
    except subprocess.TimeoutExpired as error:
        stdout, stderr = error.stdout or "", error.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        record.update({"exit_code": None, "timed_out": True, "stdout": stdout, "stderr": stderr})
    except OSError as error:
        record.update({"exit_code": None, "error": str(error)})
    records.append(record)
    return record


def validate_macho(target: dict, text: str) -> None:
    fmt = re.search(r"^Format:\s*(.+)$", text, re.MULTILINE)
    arch_pattern = r"x86_64|x86-64" if target["arch"] == "x86_64" else r"arm64|aarch64"
    if not fmt or not re.search(rf"Mach-O(?: 64-bit)?\s+(?:{arch_pattern})\b", fmt.group(1), re.IGNORECASE):
        raise ProbeError(f"output is not a 64-bit {target['arch']} Mach-O")
    if "64-bit" not in fmt.group(1) and not re.search(r"\b(?:AddressSize:\s*64bit|Magic:\s*Magic64)\b", text):
        raise ProbeError("Mach-O output is not 64-bit")
    if not re.search(r"\bFileType:\s*(?:Executable|Execute)\b", text):
        raise ProbeError("output is not a Mach-O executable")
    actual = re.search(r"^\s*Platform:\s*([\w-]+)", text, re.MULTILINE)
    normalize = lambda value: re.sub(r"[^a-z0-9]", "", value.lower())
    if not actual or normalize(actual.group(1)) != normalize(target["platform"]):
        raise ProbeError(f"expected {target['platform']} platform, got {actual.group(1) if actual else 'none'}")
    if not re.search(r"\bLC_BUILD_VERSION\b", text):
        raise ProbeError("LC_BUILD_VERSION is missing")


def swift_common_args(swiftc: str, target: dict, sdk: Path, swift_resource_dir: Path,
                      clang_include_dir: Path, resource_dir: Path | None, module_cache: Path,
                      clang_cache: Path) -> list[str]:
    args = [swiftc, "-target", target["triple"], "-sdk", str(sdk),
            "-resource-dir", str(swift_resource_dir)]
    if resource_dir:
        args.extend(["-Xcc", "-resource-dir", "-Xcc", str(resource_dir)])
    args.extend(["-Xcc", "-isystem", "-Xcc", str(clang_include_dir),
                 "-module-cache-path", str(module_cache), "-Xcc", f"-fmodules-cache-path={clang_cache}"])
    return args


def build_target(target: dict, sdk: Path, version: str, source_root: Path, output: Path,
                 swiftc: str, readobj: str, resource_dir: Path | None, swift_resource_dir: Path,
                 clang_include_dir: Path, tools_directory: Path | None, timeout: int) -> dict:
    result = {"target": target["name"], "sdk": {"name": target["sdk"], "version": version, "path": str(sdk)},
              "compile_status": "not-run", "link_status": "not-run", "commands": [], "diagnostics": []}
    work = output / "work" / target["name"]
    work.mkdir(parents=True, exist_ok=True)
    source = source_root / target["source"]
    object_file = work / "main.o"
    executable = output / f"swift-{target['name']}"
    module_cache = work / "module-cache"
    clang_cache = work / "clang-module-cache"
    module_cache.mkdir(exist_ok=True)
    clang_cache.mkdir(exist_ok=True)
    common = swift_common_args(swiftc, target, sdk, swift_resource_dir, clang_include_dir,
                               resource_dir, module_cache, clang_cache)

    compiled = run(common + ["-c", str(source), "-o", str(object_file)], output, result["commands"], timeout)
    if compiled.get("exit_code") != 0 or not object_file.is_file():
        result["compile_status"] = "fail"
        result["diagnostics"].append("Swift source compilation failed, timed out, or produced no object file")
        return result
    result["compile_status"] = "pass"
    result["object_sha256"] = sha256(object_file)

    link_command = common + (["-tools-directory", str(tools_directory)] if tools_directory else []) + ["-use-ld=lld", str(object_file), "-framework", "Foundation",
                             "-framework", target["framework"], "-o", str(executable)]
    linked = run(link_command, output, result["commands"], timeout)
    if linked.get("exit_code") != 0 or not executable.is_file():
        result["link_status"] = "fail"
        result["diagnostics"].append("Swift target link failed, timed out, or produced no executable")
        return result

    inspected = run([readobj, "--file-headers", "--macho-version-min", str(executable)], output, result["commands"], timeout)
    if inspected.get("exit_code") != 0:
        result["link_status"] = "fail"
        result["diagnostics"].append("linked Mach-O inspection failed")
        return result
    result["inspection"] = inspected.get("stdout", "")
    try:
        validate_macho(target, result["inspection"])
    except ProbeError as error:
        result["link_status"] = "fail"
        result["diagnostics"].append(str(error))
        return result
    result["link_status"] = "pass"
    result["executable"] = executable.name
    result["executable_sha256"] = sha256(executable)
    result["execution"] = "not-run"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-root", type=Path, required=True, help="root containing Apple SDK directories")
    parser.add_argument("--resource-dir", type=Path, help="optional Linux Clang resource override; omit when Swift resource dir already contains host Clang headers")
    parser.add_argument("--clang-include-dir", type=Path, required=True, help="Linux Clang builtin headers, usually usr/lib/clang/21/include")
    parser.add_argument("--swift-resource-dir", type=Path, required=True, help="Apple Swift runtime and modules, usually the generated SDK toolchain usr/lib/swift")
    parser.add_argument("--tools-directory", type=Path, help="directory containing an external ld64.lld compatible with the Apple SDK")
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--swiftc", default="swiftc")
    parser.add_argument("--readobj", default="llvm-readobj")
    parser.add_argument("--target", action="append", help="target to build; repeat to select several (default: all)")
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()
    try:
        targets = select_targets(args.target)
    except ProbeError as error:
        parser.error(str(error))
    try:
        sdk_root = args.sdk_root.resolve()
        resource_dir = args.resource_dir.resolve() if args.resource_dir else None
        clang_include_dir = args.clang_include_dir.resolve()
        swift_resource_dir = args.swift_resource_dir.resolve()
        tools_directory = args.tools_directory.resolve() if args.tools_directory else None
        source_root = (args.source_root or Path(__file__).resolve().parents[2] / "examples" / "swift-app-probes").resolve()
        output = args.output_dir.resolve()
        output.mkdir(parents=True, exist_ok=True)
        if any(output.iterdir()):
            parser.error(f"output directory must be empty: {output}")
        required_dirs = (sdk_root, clang_include_dir, swift_resource_dir, source_root)
        if not all(path.is_dir() for path in required_dirs) or (resource_dir and not resource_dir.is_dir()):
            raise ProbeError("SDK root, Swift and Clang resource directories, Clang headers and source root must be directories")
        if tools_directory and not tools_directory.is_dir():
            raise ProbeError("--tools-directory must be a directory")
        if platform.system() != "Linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
            raise ProbeError(f"host must be x86_64 Linux; found {platform.system()} {platform.machine()}")
        swiftc = shutil.which(args.swiftc)
        readobj = shutil.which(args.readobj)
        if not swiftc or not readobj:
            raise ProbeError("swiftc and llvm-readobj must be available")
        swiftc_path = Path(swiftc).resolve()
        header = swiftc_path.read_bytes()[:20]
        if len(header) < 20 or header[:4] != b"\x7fELF" or header[4] != 2 or header[5] != 1 or int.from_bytes(header[18:20], "little") != 62:
            raise ProbeError("swiftc must be a 64-bit little-endian x86_64 Linux ELF executable")
        output.mkdir(parents=True, exist_ok=True)
        report = {"kind": "Swift compile and link probes for Apple GUI targets; no execution or app packaging",
                  "host": {"system": platform.system(), "machine": platform.machine(), "release": platform.release()},
                  "created_utc": datetime.now(timezone.utc).isoformat(),
                  "swiftc": swiftc, "swiftc_sha256": sha256(swiftc_path), "readobj": readobj,
                  "resource_dir": str(resource_dir) if resource_dir else None,
                  "clang_include_dir": str(clang_include_dir),
                  "swift_resource_dir": str(swift_resource_dir),
                  "tools_directory": str(tools_directory) if tools_directory else None,
                  "requested_targets": [target["name"] for target in targets],
                  "target_results": [], "commands": []}
        versions = []
        for path, role in ((swiftc, "swiftc"), (readobj, "readobj")):
            result = run([path, "--version"], output, report["commands"], args.timeout)
            versions.append({"tool": role, "version": result.get("stdout") or result.get("stderr"), "exit_code": result.get("exit_code")})
        report["tool_versions"] = versions
        sdk_cache: dict[str, tuple[Path, str]] = {}
        for target in targets:
            try:
                if target["sdk"] not in sdk_cache:
                    sdk = locate_sdk(sdk_root, target["sdk"])
                    sdk_cache[target["sdk"]] = (sdk, read_sdk_version(sdk))
                sdk, version = sdk_cache[target["sdk"]]
                result = build_target(target, sdk, version, source_root, output, swiftc, readobj,
                                      resource_dir, swift_resource_dir, clang_include_dir, tools_directory, args.timeout)
            except Exception as error:
                result = {"target": target["name"], "compile_status": "fail", "link_status": "not-run",
                          "commands": [], "diagnostics": [f"{type(error).__name__}: {error}"]}
            report["target_results"].append(result)
            report["commands"].extend(result.pop("commands", []))
        report["compile_result"] = "pass" if all(item["compile_status"] == "pass" for item in report["target_results"]) else "fail"
        report["link_result"] = "pass" if all(item["link_status"] == "pass" for item in report["target_results"]) else "fail"
        report["result"] = "pass" if report["compile_result"] == "pass" and report["link_result"] == "pass" else "fail"
        (output / "swift-probe-results.json").write_text(json.dumps(report, indent=2) + "\n")
        return 0 if report["result"] == "pass" else 1
    except Exception as error:
        output = args.output_dir.resolve()
        output.mkdir(parents=True, exist_ok=True)
        (output / "swift-probe-results.json").write_text(json.dumps({"result": "fail", "failure": f"{type(error).__name__}: {error}"}, indent=2) + "\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
