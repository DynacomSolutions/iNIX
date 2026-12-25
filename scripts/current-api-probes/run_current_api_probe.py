#!/usr/bin/env python3
"""Check one macOS 27 AppKit API on Linux without executing Apple binaries."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import shlex
import shutil
import subprocess
import sys
import os
from datetime import datetime, timezone
from pathlib import Path


class ProbeError(RuntimeError):
    pass


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def sdk_version(sdk_root: Path) -> str:
    settings = sdk_root / "SDKSettings.json"
    if not settings.is_file():
        raise ProbeError(f"SDKSettings.json is missing from {sdk_root}")
    try:
        version = json.loads(settings.read_text())["Version"]
    except (ValueError, KeyError, TypeError) as error:
        raise ProbeError(f"invalid SDKSettings.json in {sdk_root}: {error}") from error
    return str(version)


def locate_sdk(root: Path, expected: str) -> Path:
    candidates: set[Path] = set()
    visited: set[tuple[int, int]] = set()
    for current, dirs, files in os.walk(root, followlinks=True):
        try:
            stat = os.stat(current)
        except OSError:
            dirs[:] = []
            continue
        identity = (stat.st_dev, stat.st_ino)
        if identity in visited:
            dirs[:] = []
            continue
        visited.add(identity)
        if "SDKSettings.json" not in files:
            continue
        sdk = Path(current)
        if "MacOSX" not in sdk.name:
            continue
        try:
            if sdk_version(sdk) == expected:
                candidates.add(sdk.resolve())
        except ProbeError:
            continue
    if len(candidates) != 1:
        raise ProbeError(f"expected exactly one macOS {expected} SDK under {root}, found {len(candidates)}")
    return next(iter(candidates))


def run(command: list[str], cwd: Path, checks: list[dict], *, expect_success: bool) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=180)
    except subprocess.TimeoutExpired as error:
        stdout, stderr = error.stdout or "", error.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        checks.append({"command": command, "display": shlex.join(command), "timed_out": True,
                       "stdout": stdout, "stderr": stderr})
        raise ProbeError(f"command timed out: {shlex.join(command)}") from error
    checks.append({"command": command, "display": shlex.join(command), "exit_code": result.returncode,
                   "stdout": result.stdout, "stderr": result.stderr,
                   "expected": "success" if expect_success else "failure"})
    if expect_success and result.returncode:
        raise ProbeError(f"command failed ({result.returncode}): {shlex.join(command)}\n{result.stderr}")
    if not expect_success and result.returncode == 0:
        raise ProbeError(f"SDK 26 negative compile unexpectedly succeeded: {shlex.join(command)}")
    return result


def execute(clang: str, linker: str, sdk27: Path, sdk26: Path, source: Path, output: Path) -> dict:
    if platform.system() != "Linux" or platform.machine().lower() not in ("x86_64", "amd64"):
        raise ProbeError("runner host must be Linux x86_64")
    sdk27, sdk26 = locate_sdk(sdk27.resolve(), "27.0"), locate_sdk(sdk26.resolve(), "26.0")
    source = source.resolve()
    output = output.resolve()
    v27, v26 = sdk_version(sdk27), sdk_version(sdk26)
    if v27 != "27.0" or v26 != "26.0":
        raise ProbeError(f"expected SDK inputs 27.0 and 26.0, found {v27} and {v26}")
    clang_path = shutil.which(clang)
    linker_path = shutil.which(linker)
    if not clang_path or not linker_path:
        raise ProbeError("clang and ld64.lld must both be available on PATH")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ProbeError(f"output directory must be empty: {output}")
    checks: list[dict] = []
    clang_version = run([clang_path, "--version"], output, checks, expect_success=True).stdout.strip()
    linker_version = run([linker_path, "--version"], output, checks, expect_success=True).stdout.strip()
    positive_obj = output / "macos27.o"
    positive_binary = output / "macos27-canary.dylib"
    negative_obj = output / "macos26.o"
    run([clang_path, "-target", "arm64-apple-macosx27.0", "-isysroot", str(sdk27), "-fobjc-arc",
         "-c", str(source), "-o", str(positive_obj)], output, checks, expect_success=True)
    run([linker_path, "-dylib", "-arch", "arm64", "-platform_version", "macos", "27.0", "27.0",
         "-syslibroot", str(sdk27), "-framework", "AppKit", "-lobjc", "-lSystem", str(positive_obj),
         "-o", str(positive_binary)], output, checks, expect_success=True)
    negative = run([clang_path, "-target", "arm64-apple-macosx27.0", "-isysroot", str(sdk26), "-fobjc-arc",
                    "-c", str(source), "-o", str(negative_obj)], output, checks, expect_success=False)
    if not re.search(r"unknown type name ['\"]NSViewCornerRadius['\"]", negative.stderr):
        raise ProbeError("SDK 26 compile failed for a reason other than the missing NSViewCornerRadius API")
    if not positive_obj.is_file() or not positive_binary.is_file() or positive_binary.stat().st_size == 0:
        raise ProbeError("successful compile/link did not produce the expected object and linked canary")
    manifest = {
        "schema_version": 1,
        "probe": "macos27-nsview-corner-radius",
        "scope": "finite Objective-C declaration compile and link check; no Apple binary execution or broad API coverage",
        "host": {"system": platform.system(), "architecture": platform.machine()},
        "sdk_versions": {"positive": v27, "expected_negative": v26},
        "input_sha256": {"source": sha256(source),
                         "sdk27_settings": sha256(sdk27 / "SDKSettings.json"),
                         "sdk26_settings": sha256(sdk26 / "SDKSettings.json")},
        "tools": {"clang": clang_version, "linker": linker_version},
        "checks": checks,
        "result": "pass",
        "artifacts": {"linked_canary": positive_binary.name, "sha256": sha256(positive_binary)},
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
    (output / "current-api-probe-results.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk27", type=Path, required=True)
    parser.add_argument("--sdk26", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--linker", default="ld64.lld")
    args = parser.parse_args()
    try:
        manifest = execute(args.clang, args.linker, args.sdk27, args.sdk26, args.source, args.output_dir)
    except ProbeError as error:
        print(f"current API probe failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps({"result": manifest["result"], "sdk_versions": manifest["sdk_versions"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
