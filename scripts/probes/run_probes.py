#!/usr/bin/env python3
"""Build and inspect minimal no-SDK arm64 Apple Mach-O compiler smoke files."""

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
from datetime import datetime, timezone
from pathlib import Path

from validate_macho import ValidationError, validate_text


SOURCE_RELATIVE = Path("examples/compiler-smoke/start.c")
PLATFORMS = [
    {"name": "ios-device", "arch": "arm64", "triple": "arm64-apple-ios17.0", "platform": "ios", "minimum": "17.0"},
    {"name": "ios-simulator", "arch": "arm64", "triple": "arm64-apple-ios17.0-simulator", "platform": "ios-simulator", "minimum": "17.0"},
    {"name": "tvos-device", "arch": "arm64", "triple": "arm64-apple-tvos17.0", "platform": "tvos", "minimum": "17.0"},
    {"name": "tvos-simulator", "arch": "arm64", "triple": "arm64-apple-tvos17.0-simulator", "platform": "tvos-simulator", "minimum": "17.0"},
    {"name": "watchos-device", "arch": "arm64", "triple": "arm64-apple-watchos10.0", "platform": "watchos", "minimum": "10.0"},
    {"name": "watchos-simulator", "arch": "arm64", "triple": "arm64-apple-watchos10.0-simulator", "platform": "watchos-simulator", "minimum": "10.0"},
    {"name": "xros-device", "arch": "arm64", "triple": "arm64-apple-xros1.0", "platform": "xros", "minimum": "1.0"},
    {"name": "xros-simulator", "arch": "arm64", "triple": "arm64-apple-xros1.0-simulator", "platform": "xros-simulator", "minimum": "1.0"},
    {"name": "macos-arm64", "arch": "arm64", "triple": "arm64-apple-macosx14.0", "platform": "macos", "minimum": "14.0"},
]


class ProbeFailure(RuntimeError):
    pass


def digest(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def assert_elf_x86_64(path: Path) -> None:
    header = path.read_bytes()[:20]
    if len(header) < 20 or header[:4] != b"\x7fELF":
        raise ProbeFailure(f"compiler driver is not an ELF executable: {path}")
    if header[4] != 2 or header[5] != 1:
        raise ProbeFailure(f"compiler driver must be 64-bit little-endian ELF: {path}")
    machine = int.from_bytes(header[18:20], "little")
    if machine != 62:
        raise ProbeFailure(f"compiler ELF e_machine must be x86_64 (62), found {machine}: {path}")


def run(command: list[str], cwd: Path, checks: list[dict], *, expect_success: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    checks.append(
        {
            "command": command,
            "display": shlex.join(command),
            "exit_code": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    )
    if expect_success and result.returncode != 0:
        raise ProbeFailure(f"command failed ({result.returncode}): {shlex.join(command)}\n{result.stderr}")
    if not expect_success and result.returncode == 0:
        raise ProbeFailure(f"negative command unexpectedly succeeded: {shlex.join(command)}")
    return result


def tool_version(executable: str, args: list[str], cwd: Path, checks: list[dict]) -> str:
    resolved = shutil.which(executable)
    if not resolved:
        raise ProbeFailure(f"required tool not found on PATH: {executable}")
    result = run([resolved, *args], cwd, checks)
    return (result.stdout or result.stderr).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="new or empty external directory for binaries and evidence")
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--linker", default="ld64.lld")
    parser.add_argument("--readobj", default="llvm-readobj")
    parser.add_argument("--objdump", default="llvm-objdump")
    args = parser.parse_args()

    repository = Path(__file__).resolve().parents[2]
    source = repository / SOURCE_RELATIVE
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    if any(output_dir.iterdir()):
        parser.error(f"output directory must be empty: {output_dir}")
    output_dir.mkdir(parents=True, exist_ok=True)
    checks: list[dict] = []
    manifest = {
        "kind": "no-sdk compiler smoke only",
        "sdk_available": False,
        "api_coverage": False,
        "application_or_latest_support_claim": False,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "host": {"system": platform.system(), "machine": platform.machine(), "release": platform.release()},
        "source": str(SOURCE_RELATIVE),
        "source_sha256": digest(source),
        "targets": [],
        "checks": checks,
        "negative_tests": {},
        "result": "running",
    }
    manifest_path = output_dir / "probe-results.json"

    try:
        if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
            raise ProbeFailure(f"host must be x86_64 Linux; found {platform.system()} {platform.machine()}")

        clang_path = shutil.which(args.clang)
        linker_path = shutil.which(args.linker)
        readobj_path = shutil.which(args.readobj)
        objdump_path = shutil.which(args.objdump)
        if not all((clang_path, linker_path, readobj_path, objdump_path)):
            raise ProbeFailure("clang, ld64.lld, llvm-readobj, and llvm-objdump must all be on PATH")

        clang_version = tool_version(clang_path, ["--version"], output_dir, checks)
        linker_version = tool_version(linker_path, ["--version"], output_dir, checks)
        readobj_version = tool_version(readobj_path, ["--version"], output_dir, checks)
        objdump_version = tool_version(objdump_path, ["--version"], output_dir, checks)
        host_target = re.search(r"^Target:\s*(\S+)", clang_version, re.MULTILINE)
        if not host_target or not re.search(r"^x86_64-[^-]+-linux", host_target.group(1)):
            raise ProbeFailure(f"clang must be an ELF compiler hosted on x86_64 Linux; reported target: {host_target.group(1) if host_target else 'missing'}")
        clang_realpath = Path(clang_path).resolve()
        assert_elf_x86_64(clang_realpath)
        manifest["tool_versions"] = {
            "clang": clang_version,
            "ld64.lld": linker_version,
            "llvm-readobj": readobj_version,
            "llvm-objdump": objdump_version,
            "clang_host_target": host_target.group(1),
            "clang_executable": str(clang_realpath),
            "clang_elf_sha256": digest(clang_realpath),
            "clang_elf_e_machine": 62,
        }

        work_dir = output_dir / "work"
        work_dir.mkdir()
        for target in PLATFORMS:
            name = target["name"]
            obj = work_dir / f"{name}.o"
            binary = output_dir / f"{name}.macho"
            compile_command = [
                clang_path,
                "-target", target["triple"],
                "-ffreestanding", "-fno-builtin", "-fno-stack-protector", "-fno-pic", "-nostdinc",
                "-c", str(source), "-o", str(obj),
            ]
            run(compile_command, output_dir, checks)
            link_command = [
                linker_path,
                "-arch", target["arch"],
                "-platform_version", target.get("link_platform", target["platform"]), target["minimum"], target["minimum"],
                "-e", "__start", str(obj), "-o", str(binary),
            ]
            run(link_command, output_dir, checks)
            readobj_result = run(
                [readobj_path, "--file-headers", "--macho-version-min", str(binary)],
                output_dir,
                checks,
            )
            objdump_result = run(
                [objdump_path, "--macho", "--private-headers", str(binary)],
                output_dir,
                checks,
            )
            validate_text(readobj_result.stdout, objdump_result.stdout, target["platform"], target["arch"])
            manifest["targets"].append(
                {
                    **target,
                    "binary": binary.name,
                    "sha256": digest(binary),
                    "size_bytes": binary.stat().st_size,
                    "validation": f"{target['arch']} Mach-O, LC_BUILD_VERSION platform, executable LC_MAIN entry point",
                    "inspection": {"readobj": readobj_result.stdout, "objdump": objdump_result.stdout},
                }
            )

        unsupported_target = [
            clang_path,
            "-target", "not-a-real-arch-apple-ios17.0",
            "-ffreestanding", "-nostdinc", "-c", str(source), "-o", str(work_dir / "unsupported.o"),
        ]
        run(unsupported_target, output_dir, checks, expect_success=False)
        manifest["negative_tests"]["unsupported_target_rejected"] = True

        ios_binary = output_dir / "ios-device.macho"
        try:
            wrong_platform_readobj = run(
                [readobj_path, "--file-headers", "--macho-version-min", str(ios_binary)],
                output_dir,
                checks,
            )
            wrong_platform_objdump = run(
                [objdump_path, "--macho", "--private-headers", str(ios_binary)],
                output_dir,
                checks,
            )
            validate_text(wrong_platform_readobj.stdout, wrong_platform_objdump.stdout, "tvos")
        except ValidationError as error:
            manifest["negative_tests"]["wrong_expected_platform_rejected"] = True
            manifest["negative_tests"]["wrong_expected_platform_diagnostic"] = str(error)
        else:
            raise ProbeFailure("negative validation unexpectedly accepted an iOS binary as tvOS")

        manifest["result"] = "pass"
    except Exception as error:
        manifest["result"] = "fail"
        manifest["failure"] = f"{type(error).__name__}: {error}"
    finally:
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"{manifest['result'].upper()}: {manifest_path}")
    if manifest["result"] != "pass":
        print(manifest.get("failure", "probe failed"), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
