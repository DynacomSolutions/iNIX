#!/usr/bin/env python3
"""Build, sign and package minimal Apple GUI bundles on x86_64 Linux; never execute them."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path

CURRENT_MINIMUMS = {"iPhoneOS": "27.1", "iPhoneSimulator": "27.1", "AppleTVOS": "27.0", "AppleTVSimulator": "27.0", "MacOSX": "27.0"}
TARGETS = [
    {"name": "ios-arm64", "platform": "ios", "sdk": "iPhoneOS", "triple": "arm64-apple-ios17.0", "min_os": "17.0", "framework": "UIKit", "family": [1, 2], "platform_name": "iPhoneOS", "kind": "ipa"},
    {"name": "tvos-arm64", "platform": "tvos", "sdk": "AppleTVOS", "triple": "arm64-apple-tvos17.0", "min_os": "17.0", "framework": "UIKit", "family": [3], "platform_name": "AppleTVOS", "kind": "ipa"},
    {"name": "macos-arm64", "platform": "macos", "sdk": "MacOSX", "triple": "arm64-apple-macosx12.0", "min_os": "12.0", "framework": "AppKit", "family": [], "platform_name": "MacOSX", "kind": "zip"},
    {"name": "ios-simulator-arm64", "platform": "ios", "linker_platform": "ios-simulator", "macho_platform": "iossimulator", "sdk": "iPhoneSimulator", "triple": "arm64-apple-ios17.0-simulator", "min_os": "17.0", "framework": "UIKit", "family": [1, 2], "platform_name": "iPhoneSimulator", "kind": "ipa"},
    {"name": "tvos-simulator-arm64", "platform": "tvos", "linker_platform": "tvos-simulator", "macho_platform": "tvossimulator", "sdk": "AppleTVSimulator", "triple": "arm64-apple-tvos17.0-simulator", "min_os": "17.0", "framework": "UIKit", "family": [3], "platform_name": "AppleTVSimulator", "kind": "ipa"},
]
RESOURCE_BYTES = b"iNIX Linux GUI app packaging probe\n"
APP_NAME = "iNIXProbe"
RCODESIGN_BINARY_SHA256 = "dab9a7465f96aba3c81e793775510f745b91a46b6418e89f7317b5d8fc7bcea2"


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


def locate_sdk(root: Path, name: str) -> Path:
    sdk_name = re.compile(rf"^{re.escape(name)}(?:\d+(?:\.\d+)*)?\.sdk$")
    matches: dict[Path, Path] = {}
    visited: set[tuple[int, int]] = set()
    for current, dirs, _files in os.walk(root, followlinks=True):
        try:
            st = os.stat(current)
            ident = (st.st_dev, st.st_ino)
            if ident in visited:
                dirs[:] = []
                continue
            visited.add(ident)
        except OSError:
            dirs[:] = []
            continue
        for directory in dirs[:]:
            if sdk_name.fullmatch(directory):
                candidate = Path(current) / directory
                if (candidate / "SDKSettings.json").is_file():
                    resolved = candidate.resolve()
                    matches.setdefault(resolved, candidate)
                dirs.remove(directory)
    if len(matches) != 1:
        raise ProbeError(f"expected one {name}.sdk below {root}, found {len(matches)}")
    return next(iter(matches))


def select_targets(requested: list[str] | None) -> list[dict]:
    if not requested:
        return TARGETS.copy()
    by_name = {target["name"]: target for target in TARGETS}
    selected: list[dict] = []
    seen: set[str] = set()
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


def sdk_version(sdk: Path) -> tuple[str, Path]:
    settings_path = sdk / "SDKSettings.json"
    settings = json.loads(settings_path.read_text())
    version = settings.get("Version") or settings.get("DefaultDeploymentTarget")
    if not isinstance(version, str) or not re.fullmatch(r"\d+(?:\.\d+)*", version):
        raise ProbeError(f"SDKSettings.json has no usable SDK version: {settings_path}")
    return version, settings_path


def version_at_least(actual: str, minimum: str) -> bool:
    a, b = tuple(map(int, actual.split("."))), tuple(map(int, minimum.split(".")))
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) >= b + (0,) * (width - len(b))


def bundle_info(target: dict) -> dict:
    info = {
        "CFBundleDevelopmentRegion": "en",
        "CFBundleDisplayName": APP_NAME,
        "CFBundleExecutable": APP_NAME,
        "CFBundleIdentifier": f"org.example.inix.probe.{target['name']}",
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": APP_NAME,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": "0.1",
        "CFBundleVersion": "1",
        "CFBundleSupportedPlatforms": [target["platform_name"]],
    }
    if target["kind"] == "ipa":
        info.update({"LSRequiresIPhoneOS": True, "MinimumOSVersion": target["min_os"], "UIDeviceFamily": target["family"]})
    else:
        info.update({"LSMinimumSystemVersion": target["min_os"], "NSPrincipalClass": "NSApplication", "NSHighResolutionCapable": True})
    return info


def validate_macho(target: dict, readobj_text: str, objdump_text: str) -> None:
    arch = "x86_64" if "x86_64" in target["triple"] else "arm64"
    arch_pattern = r"x86_64|x86-64" if arch == "x86_64" else r"arm64|aarch64"
    fmt = re.search(r"^Format:\s*(.+)$", readobj_text, re.MULTILINE)
    if not fmt or not re.search(rf"Mach-O(?: 64-bit)?\s+(?:{arch_pattern})\b", fmt.group(1), re.I):
        raise ProbeError(f"output is not a 64-bit {arch} Mach-O")
    if "64-bit" not in fmt.group(1) and not re.search(r"\b(?:AddressSize:\s*64bit|Magic:\s*Magic64)\b", readobj_text):
        raise ProbeError("Mach-O output is not 64-bit")
    if not re.search(r"\bFileType:\s*(?:Executable|Execute)\b", readobj_text):
        raise ProbeError("output is not a Mach-O executable")
    # llvm-readobj reports Mach-O headers and platform metadata. Load commands
    # such as LC_MAIN and LC_CODE_SIGNATURE are reported by llvm-objdump.
    load_commands = objdump_text
    if not re.search(r"\bLC_BUILD_VERSION\b", load_commands):
        raise ProbeError("LC_BUILD_VERSION is missing")
    actual = re.search(r"^\s*Platform:\s*([\w-]+)", readobj_text, re.MULTILINE)
    if not actual or actual.group(1).lower().replace("_", "") != target.get("macho_platform", target["platform"]).lower().replace("_", ""):
        raise ProbeError(f"expected {target['platform']} build platform, got {actual.group(1) if actual else 'none'}")
    if not re.search(r"\bLC_MAIN\b", load_commands):
        raise ProbeError("LC_MAIN entry-point command is missing")
    if not re.search(r"\bLC_LOAD_DYLIB\b", load_commands):
        raise ProbeError("linked framework load commands are missing")
    framework = re.escape(target["framework"])
    install_name = rf"(?m)^[ \t]*name[ \t]+/System/Library/Frameworks/{framework}\.framework/(?:Versions/[^/\s]+/)?{framework}(?:\s|$)"
    if not re.search(install_name, objdump_text):
        raise ProbeError(f"{target['framework']} dependency is missing")
    if "LC_CODE_SIGNATURE" not in load_commands:
        raise ProbeError("signed Mach-O lacks LC_CODE_SIGNATURE")


def parse_code_directory_specials(raw: bytes, info_bytes: bytes, code_resources_bytes: bytes,
                                 requirement_bytes: bytes | None = None, signed_code: bytes | None = None) -> dict[int, str]:
    if len(raw) < 44 or int.from_bytes(raw[0:4], "big") != 0xFADE0C02:
        raise ProbeError("rcodesign returned an invalid CodeDirectory blob")
    length = int.from_bytes(raw[4:8], "big")
    version = int.from_bytes(raw[8:12], "big")
    flags = int.from_bytes(raw[12:16], "big")
    hash_offset = int.from_bytes(raw[16:20], "big")
    special_slots = int.from_bytes(raw[24:28], "big")
    code_slots = int.from_bytes(raw[28:32], "big")
    code_limit = int.from_bytes(raw[32:36], "big")
    hash_size, hash_type = raw[36], raw[37]
    page_exponent = raw[39]
    if version >= 0x20100 and (len(raw) < 48 or int.from_bytes(raw[44:48], "big") != 0):
        raise ProbeError("CodeDirectory scatter vectors are unsupported")
    if version >= 0x20300 and code_limit == 0xFFFFFFFF:
        if len(raw) < 64:
            raise ProbeError("CodeDirectory is truncated before its 64-bit code limit")
        code_limit = int.from_bytes(raw[56:64], "big")
    if (length != len(raw) or hash_type != 2 or hash_size != 32 or special_slots != 3 or
            flags & 0x2 == 0 or hash_offset > length):
        raise ProbeError("CodeDirectory must use SHA-256 and include Info.plist and CodeResources special slots")
    if hash_offset < special_slots * hash_size or hash_offset + code_slots * hash_size > length:
        raise ProbeError("CodeDirectory hash slots are outside the blob")
    slots = {}
    for slot in (1, 2, 3):
        start = hash_offset - slot * hash_size
        end = start + hash_size
        if start < 44 or end > length:
            raise ProbeError(f"CodeDirectory special slot {slot} is outside the blob")
        slots[slot] = raw[start:end]
    if requirement_bytes is None:
        if slots[2] != bytes(hash_size):
            raise ProbeError("CodeDirectory requirement special slot cannot be checked without its blob")
        expected = {1: hashlib.sha256(info_bytes).digest(), 3: hashlib.sha256(code_resources_bytes).digest()}
    else:
        expected = {1: hashlib.sha256(info_bytes).digest(), 2: hashlib.sha256(requirement_bytes).digest(),
                    3: hashlib.sha256(code_resources_bytes).digest()}
    for slot, digest in expected.items():
        if slots[slot] != digest:
            name = {1: "Info.plist", 2: "requirements", 3: "CodeResources"}[slot]
            raise ProbeError(f"CodeDirectory special slot {slot} does not bind {name}")
    page_hashes = 0
    if signed_code is not None:
        if code_limit != len(signed_code):
            raise ProbeError("CodeDirectory code limit must end at the embedded signature boundary")
        if page_exponent > 30:
            raise ProbeError("CodeDirectory page size is unreasonable")
        page_size = 1 << page_exponent if page_exponent else max(code_limit, 1)
        expected_count = (code_limit + page_size - 1) // page_size
        if expected_count != code_slots:
            raise ProbeError("CodeDirectory code-slot count does not match its code limit and page size")
        for index in range(code_slots):
            start = index * page_size
            end = min(start + page_size, code_limit)
            digest = hashlib.sha256(signed_code[start:end]).digest()
            offset = hash_offset + index * hash_size
            if raw[offset:offset + hash_size] != digest:
                raise ProbeError(f"CodeDirectory page hash mismatch at code slot {index}")
            page_hashes += 1
    elif code_slots:
        raise ProbeError("signed Mach-O bytes are required to verify CodeDirectory page hashes")
    return {slot: digest.hex() for slot, digest in slots.items()} | {"verified_code_pages": page_hashes}


def parse_macho_adhoc_signature(binary: bytes, info_bytes: bytes, code_resources_bytes: bytes) -> dict:
    if binary[:4] != b"\xcf\xfa\xed\xfe":
        raise ProbeError("signature integrity check requires a little-endian 64-bit Mach-O")
    ncmds = int.from_bytes(binary[16:20], "little")
    cursor = 32
    signature_range = None
    for _ in range(ncmds):
        if cursor + 8 > len(binary):
            raise ProbeError("Mach-O load command table is truncated")
        command = int.from_bytes(binary[cursor:cursor + 4], "little")
        size = int.from_bytes(binary[cursor + 4:cursor + 8], "little")
        if size < 8 or cursor + size > len(binary):
            raise ProbeError("Mach-O load command has an invalid size")
        if command == 0x1D:
            if size < 16 or signature_range is not None:
                raise ProbeError("Mach-O has an invalid or duplicate LC_CODE_SIGNATURE")
            data_offset = int.from_bytes(binary[cursor + 8:cursor + 12], "little")
            data_size = int.from_bytes(binary[cursor + 12:cursor + 16], "little")
            signature_range = data_offset, data_size
        cursor += size
    if signature_range is None:
        raise ProbeError("Mach-O lacks LC_CODE_SIGNATURE")
    data_offset, data_size = signature_range
    if data_offset > len(binary) or data_size > len(binary) - data_offset:
        raise ProbeError("LC_CODE_SIGNATURE exceeds the Mach-O file")
    superblob = binary[data_offset:data_offset + data_size]
    if len(superblob) < 12 or int.from_bytes(superblob[:4], "big") != 0xFADE0CC0:
        raise ProbeError("LC_CODE_SIGNATURE does not contain an embedded signature SuperBlob")
    blob_length = int.from_bytes(superblob[4:8], "big")
    count = int.from_bytes(superblob[8:12], "big")
    if blob_length < 12 + count * 8 or blob_length > len(superblob):
        raise ProbeError("signature SuperBlob has an invalid length or index table")
    blobs = {}
    ranges = []
    for index in range(count):
        item_type = int.from_bytes(superblob[12 + index * 8:16 + index * 8], "big")
        offset = int.from_bytes(superblob[16 + index * 8:20 + index * 8], "big")
        if item_type in blobs or offset < 12 + count * 8 or offset + 8 > blob_length:
            raise ProbeError("signature SuperBlob has a duplicate or out-of-range blob")
        item_length = int.from_bytes(superblob[offset + 4:offset + 8], "big")
        if item_length < 8 or offset + item_length > blob_length:
            raise ProbeError("signature SuperBlob contains a malformed blob")
        ranges.append((offset, offset + item_length))
        blobs[item_type] = superblob[offset:offset + item_length]
    ordered_ranges = sorted(ranges)
    if set(blobs) != {0, 2, 0x10000} or any(left[1] > right[0] for left, right in zip(ordered_ranges, ordered_ranges[1:])):
        raise ProbeError("signature SuperBlob contains unsupported entries or overlapping blobs")
    code_directory = blobs.get(0)
    requirements = blobs.get(2)
    if not code_directory or not requirements or int.from_bytes(requirements[:4], "big") != 0xFADE0C01:
        raise ProbeError("ad-hoc signature is missing its CodeDirectory or requirement set")
    cms = blobs.get(0x10000)
    cms_empty = cms is None or (len(cms) == 8 and int.from_bytes(cms[:4], "big") == 0xFADE0B01)
    if not cms_empty:
        raise ProbeError("signature contains a non-empty CMS blob; this probe accepts ad-hoc signatures only")
    special_slots = parse_code_directory_specials(code_directory, info_bytes, code_resources_bytes,
                                                   requirement_bytes=requirements,
                                                   signed_code=binary[:data_offset])
    return {"code_directory_sha256": hashlib.sha256(code_directory).hexdigest(),
            "superblob_sha256": hashlib.sha256(superblob[:blob_length]).hexdigest(),
            "cms_blob": "absent-or-empty", "adhoc_flag": True,
            "code_directory_special_slots_sha256": special_slots}


def extract_code_directory_specials(rcodesign: str, executable: Path, app: Path, info_path: Path, code_resources: Path,
                                    records: list[dict], timeout: int) -> tuple[dict, dict]:
    command = [rcodesign, "extract", "code-directory-raw", "--config-file", "/dev/null", str(executable)]
    record = {"command": command, "display": shlex.join(command), "timeout_seconds": timeout}
    try:
        result = subprocess.run(command, cwd=app, capture_output=True, timeout=timeout)
        record.update({"exit_code": result.returncode, "stdout_size_bytes": len(result.stdout),
                       "stdout_sha256": hashlib.sha256(result.stdout).hexdigest(),
                       "stderr": result.stderr.decode("utf-8", errors="replace")})
        if result.returncode != 0:
            raise ProbeError("rcodesign could not extract the signed CodeDirectory")
        signature = parse_macho_adhoc_signature(executable.read_bytes(), info_path.read_bytes(), code_resources.read_bytes())
        if hashlib.sha256(result.stdout).hexdigest() != signature["code_directory_sha256"]:
            raise ProbeError("rcodesign CodeDirectory extraction differs from the embedded signature")
        slots = signature["code_directory_special_slots_sha256"]
        record["special_slots_sha256"] = slots
        record["embedded_signature"] = signature
        return slots, signature
    except subprocess.TimeoutExpired as error:
        record.update({"exit_code": None, "timed_out": True, "stderr": str(error)})
        raise ProbeError("rcodesign CodeDirectory extraction timed out") from error
    finally:
        records.append(record)


def validate_bundle(target: dict, app: Path, special_slots: dict[int, str]) -> tuple[Path, str]:
    if target["kind"] == "ipa":
        info_path = app / "Info.plist"
        executable = app / APP_NAME
        resource = app / "Resources" / "probe.txt"
    else:
        info_path = app / "Contents" / "Info.plist"
        executable = app / "Contents" / "MacOS" / APP_NAME
        resource = app / "Contents" / "Resources" / "probe.txt"
        if (app / "Contents" / "PkgInfo").read_bytes() != b"APPL????":
            raise ProbeError("macOS PkgInfo must contain APPL????")
    info = plistlib.loads(info_path.read_bytes())
    for key, expected in bundle_info(target).items():
        if info.get(key) != expected:
            raise ProbeError(f"Info.plist {key} mismatch: expected {expected!r}, got {info.get(key)!r}")
    if not executable.is_file() or not resource.is_file() or resource.read_bytes() != RESOURCE_BYTES:
        raise ProbeError("bundle executable or expected resource is missing or has changed")
    if executable.stat().st_mode & 0o111 == 0:
        raise ProbeError("bundle executable does not have an executable POSIX mode")
    code_root = app if target["kind"] == "ipa" else app / "Contents"
    code_resources = code_root / "_CodeSignature" / "CodeResources"
    if not code_resources.is_file():
        raise ProbeError("ad-hoc signed bundle is missing _CodeSignature/CodeResources")
    sealed = plistlib.loads(code_resources.read_bytes())
    files = sealed.get("files2")
    if not isinstance(files, dict):
        raise ProbeError("CodeResources has no files2 resource seal")
    # Info.plist and CodeResources are bound by CodeDirectory special slots 1
    # and 3. Validate every explicit files2 digest and require the probe
    # resource to be sealed.
    required = {resource.relative_to(code_root).as_posix(): resource}
    for relative, entry in files.items():
        candidate = Path(relative)
        if candidate.is_absolute() or ".." in candidate.parts or not isinstance(entry, dict):
            raise ProbeError(f"CodeResources contains an invalid files2 entry: {relative!r}")
        path = code_root / candidate
        if "hash2" in entry:
            digest = entry["hash2"]
            if not isinstance(digest, bytes) or not path.is_file() or hashlib.sha256(path.read_bytes()).digest() != digest:
                raise ProbeError(f"CodeResources SHA-256 digest mismatch for {relative}")
        elif "hash" in entry:
            digest = entry["hash"]
            if not isinstance(digest, bytes) or not path.is_file() or hashlib.sha1(path.read_bytes()).digest() != digest:
                raise ProbeError(f"CodeResources SHA-1 digest mismatch for {relative}")
    for relative, path in required.items():
        entry = files.get(relative)
        expected_hash = hashlib.sha256(path.read_bytes()).digest()
        if not isinstance(entry, dict) or entry.get("hash2") != expected_hash:
            raise ProbeError(f"CodeResources SHA-256 seal is missing or incorrect for {relative}")
    if special_slots.get(1) != hashlib.sha256(info_path.read_bytes()).hexdigest():
        raise ProbeError("CodeDirectory special slot 1 does not bind Info.plist")
    if special_slots.get(3) != hashlib.sha256(code_resources.read_bytes()).hexdigest():
        raise ProbeError("CodeDirectory special slot 3 does not bind CodeResources")
    return executable, sha256(executable)


def package(target: dict, app: Path, package_path: Path, output: Path) -> dict:
    if target["kind"] == "ipa":
        prefix = f"Payload/{app.name}/"
    else:
        prefix = f"{app.name}/"
    with zipfile.ZipFile(package_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(app.rglob("*")):
            if path.is_file():
                info = zipfile.ZipInfo(prefix + path.relative_to(app).as_posix())
                info.external_attr = (path.stat().st_mode & 0xFFFF) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, path.read_bytes())
    with zipfile.ZipFile(package_path) as archive:
        names = set(archive.namelist())
        info_name = prefix + ("Info.plist" if target["kind"] == "ipa" else "Contents/Info.plist")
        executable_name = prefix + (APP_NAME if target["kind"] == "ipa" else f"Contents/MacOS/{APP_NAME}")
        resource_name = prefix + ("Resources/probe.txt" if target["kind"] == "ipa" else "Contents/Resources/probe.txt")
        code_resources_name = prefix + ("_CodeSignature/CodeResources" if target["kind"] == "ipa" else "Contents/_CodeSignature/CodeResources")
        required = {info_name, executable_name, resource_name, code_resources_name}
        if not required.issubset(names):
            raise ProbeError(f"package is missing required bundle entries: {sorted(required - names)}")
        packaged_info = plistlib.loads(archive.read(info_name))
        if packaged_info != bundle_info(target):
            raise ProbeError("packaged Info.plist does not match the app bundle")
        source_info = app / ("Info.plist" if target["kind"] == "ipa" else "Contents/Info.plist")
        source_resources = app / ("_CodeSignature/CodeResources" if target["kind"] == "ipa" else "Contents/_CodeSignature/CodeResources")
        if archive.read(info_name) != source_info.read_bytes() or archive.read(code_resources_name) != source_resources.read_bytes():
            raise ProbeError("packaging changed signed Info.plist or CodeResources bytes")
        if archive.read(resource_name) != RESOURCE_BYTES:
            raise ProbeError("packaged resource bytes do not match")
        if not plistlib.loads(archive.read(code_resources_name)).get("files2"):
            raise ProbeError("packaged CodeResources envelope is missing its resource seal")
        executable_info = archive.getinfo(executable_name)
        if ((executable_info.external_attr >> 16) & 0o111) == 0:
            raise ProbeError("packaged executable has no executable POSIX mode")
        verified_executable = output / "work" / f"{target['name']}-packaged-{APP_NAME}"
        verified_executable.parent.mkdir(parents=True, exist_ok=True)
        verified_executable.write_bytes(archive.read(executable_name))
        return {"path": package_path.name, "sha256": sha256(package_path), "size_bytes": package_path.stat().st_size,
                "entries": sorted(names), "packaged_executable": str(verified_executable)}


def rcodesign_verify_status(record: dict, signature: dict) -> dict:
    if record.get("exit_code") == 0:
        return {"status": "pass", "rcodesign": "pass", "classification": "rcodesign-verifier-pass"}
    stdout = record.get("stdout", "")
    stderr = record.get("stderr", "")
    expected_stderr = "(the verify command is known to be buggy and gives misleading results; we highly recommend using Apple's tooling until this message is removed)\nError: problems reported during verification"
    if (signature.get("cms_blob") == "absent-or-empty" and signature.get("adhoc_flag") is True and
            stdout.strip() == "CMS error: missing further values (at position 0)" and stderr.strip() == expected_stderr):
        return {"status": "pass", "rcodesign": "known-adhoc-cms-parser-limitation",
                "classification": "independent-code-directory-integrity-pass"}
    raise ProbeError("rcodesign verification failed outside its observed empty-ad-hoc-CMS parser limitation")


def corrupt_signature_rejected(rcodesign: str, executable: Path, output: Path, info_path: Path,
                               code_resources: Path, records: list[dict], timeout: int) -> dict:
    corrupted = output / "work" / "signature-tamper-test"
    corrupted.write_bytes(executable.read_bytes())
    with corrupted.open("r+b") as stream:
        stream.seek(1024)
        byte = stream.read(1)
        if not byte:
            raise ProbeError("signed executable is too small for signature-tamper test")
        stream.seek(1024)
        stream.write(bytes([byte[0] ^ 1]))
    check = run([rcodesign, "verify", "--config-file", "/dev/null", str(corrupted)], output, records, timeout)
    try:
        parse_macho_adhoc_signature(corrupted.read_bytes(), info_path.read_bytes(), code_resources.read_bytes())
        independently_rejected = False
    except ProbeError as error:
        independently_rejected = True
        rejection = str(error)
    if check.get("exit_code") in (0, None) or not independently_rejected:
        raise ProbeError("signed Mach-O tampering was not rejected by both verifier and independent hash checks")
    return {"status": "pass", "exit_code": check.get("exit_code"), "independent_rejection": rejection,
            "description": "a changed signed Mach-O code page fails independent CodeDirectory hash validation"}


def build_target(target: dict, sdk: Path, version: str, output: Path, tools: dict, timeout: int) -> dict:
    result = {"target": target, "build_status": "fail", "commands": [], "diagnostics": []}
    try:
        work = output / "work" / target["name"]
        work.mkdir(parents=True, exist_ok=True)
        source = tools["examples_root"] / ("macos" if target["platform"] == "macos" else "tvos" if target["platform"] == "tvos" else "ios") / "main.m"
        obj = work / "main.o"
        app = output / (f"{APP_NAME}-{target['name']}.app")
        if target["kind"] == "ipa":
            app.mkdir(parents=True)
            binary = app / APP_NAME
            resource = app / "Resources" / "probe.txt"
            info_path = app / "Info.plist"
        else:
            (app / "Contents" / "MacOS").mkdir(parents=True)
            binary = app / "Contents" / "MacOS" / APP_NAME
            resource = app / "Contents" / "Resources" / "probe.txt"
            info_path = app / "Contents" / "Info.plist"
            (app / "Contents" / "PkgInfo").write_bytes(b"APPL????")
        resource.parent.mkdir(parents=True, exist_ok=True)
        resource.write_bytes(RESOURCE_BYTES)
        info_path.write_bytes(plistlib.dumps(bundle_info(target), sort_keys=True))
        module_cache = work / "module-cache"
        module_cache.mkdir(exist_ok=True)
        compile_command = [tools["clang"], "-target", target["triple"], "-isysroot", str(sdk), "-fobjc-arc", "-fmodules", f"-fmodules-cache-path={module_cache}", "-c", str(source), "-o", str(obj)]
        compiled = run(compile_command, output, result["commands"], timeout)
        if compiled.get("exit_code") != 0:
            result["diagnostics"].append("Objective-C GUI source compilation failed or timed out")
            return result
        arch = "x86_64" if "x86_64" in target["triple"] else "arm64"
        link_command = [tools["linker"], "-arch", arch, "-platform_version", target.get("linker_platform", target["platform"]), target["min_os"], version, "-syslibroot", str(sdk), "-e", "_main", "-no_adhoc_codesign"]
        link_command.extend(["-framework", "Foundation", "-framework", target["framework"], "-lobjc", "-lSystem", str(obj), "-o", str(binary)])
        linked = run(link_command, output, result["commands"], timeout)
        if linked.get("exit_code") != 0:
            result["diagnostics"].append("Mach-O GUI executable link failed or timed out")
            return result
        sign = run([tools["rcodesign"], "sign", "--config-file", "/dev/null", "--timestamp-url", "none", str(app)], output, result["commands"], timeout)
        if sign.get("exit_code") != 0:
            result["diagnostics"].append("rcodesign ad-hoc bundle signing failed or timed out")
            return result
        code_root = app if target["kind"] == "ipa" else app / "Contents"
        info_path = code_root / "Info.plist"
        code_resources = code_root / "_CodeSignature" / "CodeResources"
        signature = parse_macho_adhoc_signature(binary.read_bytes(), info_path.read_bytes(), code_resources.read_bytes())
        verify = run([tools["rcodesign"], "verify", "--config-file", "/dev/null", str(binary)], output, result["commands"], timeout)
        verifier = rcodesign_verify_status(verify, signature)
        readobj = run([tools["readobj"], "--file-headers", "--macho-version-min", str(binary)], output, result["commands"], timeout)
        objdump = run([tools["objdump"], "--macho", "--private-headers", str(binary)], output, result["commands"], timeout)
        if readobj.get("exit_code") != 0 or objdump.get("exit_code") != 0:
            result["diagnostics"].append("Mach-O inspection failed")
            return result
        result["inspection"] = {"readobj": readobj.get("stdout", ""), "objdump": objdump.get("stdout", "")}
        validate_macho(target, result["inspection"]["readobj"], result["inspection"]["objdump"])
        special_slots, signature = extract_code_directory_specials(tools["rcodesign"], binary, app, info_path, code_resources,
                                                                   result["commands"], timeout)
        executable, executable_hash = validate_bundle(target, app, special_slots)
        tamper = corrupt_signature_rejected(tools["rcodesign"], executable, output, info_path, code_resources,
                                            result["commands"], timeout)
        if tamper["status"] != "pass":
            raise ProbeError("signature verifier accepted a tampered executable")
        package_path = output / (f"{APP_NAME}-{target['name']}.ipa" if target["kind"] == "ipa" else f"{APP_NAME}-{target['name']}.zip")
        packaged = package(target, app, package_path, output)
        packaged_binary = Path(packaged.pop("packaged_executable"))
        packaged_signature = parse_macho_adhoc_signature(packaged_binary.read_bytes(), info_path.read_bytes(), code_resources.read_bytes())
        if packaged_signature["code_directory_sha256"] != signature["code_directory_sha256"]:
            raise ProbeError("packaged executable CodeDirectory differs from the signed app")
        package_verify = run([tools["rcodesign"], "verify", "--config-file", "/dev/null", str(packaged_binary)], output, result["commands"], timeout)
        packaged["rcodesign_verification"] = rcodesign_verify_status(package_verify, packaged_signature)
        packaged["packaged_executable_sha256"] = sha256(packaged_binary)
        if packaged["packaged_executable_sha256"] != executable_hash:
            raise ProbeError("packaging changed the signed executable bytes")
        result.update({"build_status": "pass", "sdk_version": version, "bundle": app.name, "executable_sha256": executable_hash,
                       "package": packaged, "code_directory_special_slots_sha256": special_slots,
                       "signature_integrity": signature, "rcodesign_verification": verifier,
                       "signing": {"result": "verified-ad-hoc-code-signature", "distribution_identity": "not-used",
                                                           "provisioning_profile": "not-used", "device-distribution-eligibility": "not-asserted"},
                       "tamper_test": tamper})
    except Exception as error:
        result["diagnostics"].append(f"{type(error).__name__}: {error}")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--linker", default="ld64.lld")
    parser.add_argument("--readobj", default="llvm-readobj")
    parser.add_argument("--objdump", default="llvm-objdump")
    parser.add_argument("--rcodesign", required=True, help="rcodesign binary for ad-hoc bundle signing and verification")
    parser.add_argument("--examples-root", type=Path)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--sdk-input-sha256")
    parser.add_argument("--target", action="append",
                        help="target to build; repeat to select multiple targets (default: all targets)")
    parser.add_argument("--require-current-sdk", action="store_true")
    parser.add_argument("--continue-on-failure", action="store_true")
    args = parser.parse_args()
    try:
        selected_targets = select_targets(args.target)
    except ProbeError as error:
        parser.error(str(error))
    examples_root = args.examples_root or Path(__file__).resolve().parents[2] / "examples" / "app-probes"
    root, output = args.sdk_root.resolve(), args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        parser.error(f"output directory must be empty: {output}")
    report = {"kind": "SDK-backed minimal Objective-C GUI app compile, sign and package probes; no execution",
              "host": {"system": platform.system(), "machine": platform.machine(), "release": platform.release()},
              "created_utc": datetime.now(timezone.utc).isoformat(), "sdk_input_sha256": args.sdk_input_sha256,
              "acceptance_profile": "current-stable" if args.require_current_sdk else "diagnostic",
              "acceptance_scope": "selected-targets-only" if args.target else "full-matrix",
              "signing_scope": "rcodesign ad-hoc code signatures only; no Apple distribution identity or provisioning profile",
              "requested_targets": [target["name"] for target in selected_targets],
              "target_results": [], "tool_versions": {}}
    report_path = output / "app-probe-results.json"
    records: list[dict] = []
    try:
        if platform.system() != "Linux" or platform.machine().lower() not in {"x86_64", "amd64"}:
            raise ProbeError(f"host must be x86_64 Linux; found {platform.system()} {platform.machine()}")
        if not root.is_dir():
            raise ProbeError(f"SDK root is not a directory: {root}")
        configured = {"clang": args.clang, "linker": args.linker, "readobj": args.readobj, "objdump": args.objdump, "rcodesign": args.rcodesign}
        tools = {}
        for role, name in configured.items():
            path = shutil.which(name)
            if not path:
                raise ProbeError(f"tool not found on PATH: {name}")
            tools[role] = path
            if role == "rcodesign" and sha256(Path(path).resolve()) != RCODESIGN_BINARY_SHA256:
                raise ProbeError("rcodesign binary does not match the pinned verified 0.29.0 Linux build")
            version = run([path, "--version"], output, records, args.timeout)
            if version.get("exit_code") != 0:
                raise ProbeError(f"unable to read {role} version")
            report["tool_versions"][role] = {"configured_name": name, "path": path, "version": version.get("stdout") or version.get("stderr")}
        tools["examples_root"] = examples_root.resolve()
        clang_path = Path(tools["clang"]).resolve()
        header = clang_path.read_bytes()[:20]
        if len(header) < 20 or header[:4] != b"\x7fELF" or header[4] != 2 or header[5] != 1 or int.from_bytes(header[18:20], "little") != 62:
            raise ProbeError("Clang must be a 64-bit little-endian x86_64 Linux ELF executable")
        report["clang_elf_sha256"] = sha256(clang_path)
        all_builds = True
        all_accepted = True
        sdk_cache: dict[str, tuple[Path, str]] = {}
        for target in selected_targets:
            entry = {"target": target, "build_status": "not-run"}
            report["target_results"].append(entry)
            try:
                if target["sdk"] not in sdk_cache:
                    sdk = locate_sdk(root, target["sdk"])
                    version, settings = sdk_version(sdk)
                    sdk_cache[target["sdk"]] = sdk, version
                    report.setdefault("sdk_inputs", {})[target["sdk"]] = {"version": version, "settings_sha256": sha256(settings)}
                sdk, version = sdk_cache[target["sdk"]]
                minimum = CURRENT_MINIMUMS.get(target["sdk"]) if args.require_current_sdk else None
                entry["sdk"] = {"name": target["sdk"], "version": version, "acceptance": "not-requested"}
                if minimum:
                    accepted = version_at_least(version, minimum)
                    entry["sdk"]["acceptance"] = "pass" if accepted else "fail"
                    entry["sdk"]["minimum"] = minimum
                    all_accepted = all_accepted and accepted
                result = build_target(target, sdk, version, output, tools, args.timeout)
                entry.update(result)
                all_builds = all_builds and result["build_status"] == "pass"
            except Exception as error:
                entry.update({"build_status": "fail", "diagnostics": [f"{type(error).__name__}: {error}"]})
                all_builds = False
                if args.require_current_sdk:
                    all_accepted = False
        report["build_result"] = "pass" if all_builds else "fail"
        report["acceptance_result"] = ("pass" if all_accepted else "fail") if args.require_current_sdk else "not-requested"
        report["result"] = "pass" if all_builds and (not args.require_current_sdk or all_accepted) else "fail"
        report["commands"] = records
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        return 0 if report["result"] == "pass" or args.continue_on_failure else 1
    except Exception as error:
        report.update({"result": "fail", "failure": f"{type(error).__name__}: {error}", "commands": records})
        report_path.write_text(json.dumps(report, indent=2) + "\n")
        return 0 if args.continue_on_failure else 1


if __name__ == "__main__":
    raise SystemExit(main())
