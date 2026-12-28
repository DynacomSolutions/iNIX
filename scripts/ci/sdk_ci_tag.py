#!/usr/bin/env python3
"""Compute deterministic tags for private iNIX SDK CI images and validate Dockerfile.sdk-ci.

Usage:
  python3 -I scripts/ci/sdk_ci_tag.py tag --target macos-ci|ios-ci [--dockerfile PATH]
  python3 -I scripts/ci/sdk_ci_tag.py image --target macos-ci|ios-ci [--registry REG] [--dockerfile PATH]
  python3 -I scripts/ci/sdk_ci_tag.py validate [--dockerfile PATH]
  python3 -I scripts/ci/sdk_ci_tag.py --self-test
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
DEFAULT_DOCKERFILE = os.path.join(REPO, "Dockerfile.sdk-ci")
DEFAULT_REGISTRY = "ghcr.io/dynacomsolutions"
TARGETS = ("macos-ci", "ios-ci")
REQUIRED_LABELS = (
    "org.opencontainers.image.title=",
    "org.opencontainers.image.description=",
    "org.inix.xcode.pin=",
    "org.inix.platforms=",
    'org.inix.visibility="private-only"',
)
FORBIDDEN_RUNTIME_PACKAGES = ("build-essential", "cmake", "libssl-dev", "zlib1g-dev", "libbz2-dev", "uuid-dev")


def _load_xcode_pins() -> tuple[str, dict]:
    sdk_dir = os.path.join(REPO, "scripts", "sdk")
    if sdk_dir not in sys.path:
        sys.path.insert(0, sdk_dir)
    import xcode_images

    pin_name = xcode_images.STABLE["pin"]
    return pin_name, {
        "stable": xcode_images.STABLE,
        "pin": xcode_images.PINS[pin_name],
    }


def _read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _extract_llvm_version(linux_host_text: str) -> str:
    match = re.search(r"llvm_tree=LLVM-([0-9]+\.[0-9]+\.[0-9]+)-Linux-", linux_host_text)
    if not match:
        raise ValueError("could not find llvm_tree version in scripts/ci/linux-host.sh")
    return match.group(1)


def _extract_xcode_short(pin_name: str) -> str:
    match = re.search(r"xcode-([0-9]+(?:\.[0-9]+)*)", pin_name)
    if not match:
        raise ValueError(f"could not parse Xcode version from pin {pin_name!r}")
    return match.group(1)


def _split_stages(dockerfile_text: str) -> dict[str, str]:
    stages: dict[str, str] = {}
    current_name: str | None = None
    lines: list[str] = []
    for line in dockerfile_text.splitlines():
        m = re.match(r"^\s*FROM\s+\S+(?:\s+AS\s+([A-Za-z0-9._-]+))?\s*$", line, re.IGNORECASE)
        if m:
            if current_name is not None:
                stages[current_name] = "\n".join(lines)
            current_name = m.group(1) or f"_unnamed_{len(stages)}"
            lines = [line]
        elif current_name is not None:
            lines.append(line)
    if current_name is not None:
        stages[current_name] = "\n".join(lines)
    return stages


VALID_INSTRUCTIONS = {
    "ADD", "ARG", "CMD", "COPY", "ENTRYPOINT", "ENV", "EXPOSE", "FROM",
    "HEALTHCHECK", "LABEL", "MAINTAINER", "ONBUILD", "RUN", "SHELL",
    "STOPSIGNAL", "USER", "VOLUME", "WORKDIR",
}


def _validate_dockerfile_syntax(text: str) -> list[str]:
    """Check that every non-continuation logical line starts with a valid Dockerfile instruction."""
    errors: list[str] = []
    in_continuation = False
    for lineno, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not in_continuation:
            if not stripped or stripped.startswith("#"):
                continue
            head = stripped.split(None, 1)[0].upper()
            if head not in VALID_INSTRUCTIONS:
                errors.append(f"line {lineno}: unknown Dockerfile instruction {head!r}")
        if re.search(r"<<-?\s*['\"]?[A-Za-z_][A-Za-z0-9_]*['\"]?", raw):
            errors.append(f"line {lineno}: heredoc inside Dockerfile instruction is disallowed for parser safety")
        in_continuation = raw.rstrip().endswith("\\")
    return errors


def _hash_sdk_scripts(sdk_dir: str) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(glob.glob(os.path.join(sdk_dir, "*.py"))):
        name = os.path.basename(path)
        with open(path, "rb") as fh:
            hashes[name] = hashlib.sha256(fh.read()).hexdigest()
    return hashes


def validate_dockerfile(dockerfile_path: str = DEFAULT_DOCKERFILE) -> list[str]:
    errors: list[str] = []
    text = _read_text(dockerfile_path)
    errors.extend(_validate_dockerfile_syntax(text))
    if not re.search(r"^\s*ARG\s+BASE_IMAGE=\S+@sha256:[0-9a-f]{64}\s*$", text, re.MULTILINE):
        errors.append("BASE_IMAGE must be pinned by @sha256:<64 hex>")

    stages = _split_stages(text)
    for target in TARGETS:
        if target not in stages:
            errors.append(f"missing required target stage: {target}")
            continue
        stage_text = stages[target]
        for label in REQUIRED_LABELS:
            if label not in stage_text:
                errors.append(f"target {target} missing required label {label}")
        for pkg in FORBIDDEN_RUNTIME_PACKAGES:
            if re.search(rf"\b{re.escape(pkg)}\b", stage_text):
                errors.append(f"target {target} must not install build dependency {pkg}")

    if "runtime-base" in stages:
        rb = stages["runtime-base"]
        for pkg in FORBIDDEN_RUNTIME_PACKAGES:
            if re.search(rf"\b{re.escape(pkg)}\b", rb):
                errors.append(f"runtime-base must not install build dependency {pkg}")

    runtime_text = stages.get("runtime-base", "")
    if "macos-ci" in stages:
        mac_env = runtime_text + "\n" + stages["macos-ci"]
        for needle in ("INIX_LLVM_BIN=", "INIX_MACOS_SDK=", "INIX_RCODESIGN=", "INIX_HFS_TOOLS="):
            if needle not in mac_env:
                errors.append(f"target macos-ci missing env {needle}")
    if "ios-ci" in stages:
        ios_env = runtime_text + "\n" + stages["ios-ci"]
        for needle in ("INIX_LLVM_BIN=", "INIX_IOS_SDK=", "INIX_RCODESIGN="):
            if needle not in ios_env:
                errors.append(f"target ios-ci missing env {needle}")

    return errors


def compute_tag(
    target: str,
    dockerfile_path: str = DEFAULT_DOCKERFILE,
    sdk_dir: str | None = None,
) -> str:
    if target not in TARGETS:
        raise ValueError(f"unsupported target {target!r}; expected one of {TARGETS}")
    pin_name, xcode_info = _load_xcode_pins()
    linux_host_text = _read_text(os.path.join(REPO, "scripts", "ci", "linux-host.sh"))
    pip_fsapfs_text = _read_text(os.path.join(REPO, "scripts", "ci", "pip-fsapfs.txt"))
    dockerfile_text = _read_text(dockerfile_path)
    resolved_sdk_dir = sdk_dir or os.path.join(REPO, "scripts", "sdk")

    llvm_ver = _extract_llvm_version(linux_host_text)
    xcode_ver = _extract_xcode_short(pin_name)

    payload = json.dumps(
        {
            "target": target,
            "xcode": xcode_info,
            "linux_host_sha256": hashlib.sha256(linux_host_text.encode("utf-8")).hexdigest(),
            "pip_fsapfs_sha256": hashlib.sha256(pip_fsapfs_text.encode("utf-8")).hexdigest(),
            "dockerfile_sha256": hashlib.sha256(dockerfile_text.encode("utf-8")).hexdigest(),
            "sdk_scripts_sha256": _hash_sdk_scripts(resolved_sdk_dir),
        },
        sort_keys=True,
    )
    short_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]
    return f"xcode{xcode_ver}-llvm{llvm_ver}-{short_hash}"


def self_test() -> None:
    errs = validate_dockerfile(DEFAULT_DOCKERFILE)
    assert not errs, f"Dockerfile.sdk-ci validation failed: {errs}"

    mac_tag_1 = compute_tag("macos-ci", DEFAULT_DOCKERFILE)
    mac_tag_2 = compute_tag("macos-ci", DEFAULT_DOCKERFILE)
    ios_tag = compute_tag("ios-ci", DEFAULT_DOCKERFILE)
    assert mac_tag_1 == mac_tag_2, "tag must be deterministic"
    assert mac_tag_1 != ios_tag, "macos-ci and ios-ci tags must differ"
    assert re.fullmatch(r"xcode[0-9.]+-llvm[0-9.]+-[0-9a-f]{12}", mac_tag_1), mac_tag_1
    assert re.fullmatch(r"xcode[0-9.]+-llvm[0-9.]+-[0-9a-f]{12}", ios_tag), ios_tag

    with tempfile.TemporaryDirectory() as td:
        modified_df = os.path.join(td, "Dockerfile.sdk-ci")
        with open(modified_df, "w", encoding="utf-8") as fh:
            fh.write(_read_text(DEFAULT_DOCKERFILE) + "\n# tag-change-test\n")
        assert compute_tag("macos-ci", modified_df) != mac_tag_1, "Dockerfile edit must change tag"

        fake_sdk = os.path.join(td, "sdk")
        os.makedirs(fake_sdk)
        with open(os.path.join(fake_sdk, "lazy_sdks.py"), "w", encoding="utf-8") as fh:
            fh.write("# v1\n")
        t1 = compute_tag("macos-ci", DEFAULT_DOCKERFILE, sdk_dir=fake_sdk)
        with open(os.path.join(fake_sdk, "lazy_sdks.py"), "w", encoding="utf-8") as fh:
            fh.write("# v2\n")
        t2 = compute_tag("macos-ci", DEFAULT_DOCKERFILE, sdk_dir=fake_sdk)
        assert t1 != t2, "scripts/sdk/*.py edit must change tag"

        bad_heredoc = os.path.join(td, "bad-heredoc.Dockerfile")
        with open(bad_heredoc, "w", encoding="utf-8") as fh:
            fh.write(
                "FROM ubuntu:24.04 AS base\n"
                "RUN python3 - <<'PY'\n"
                "print('hi')\n"
                "PY\n"
                ": > /tmp/x\n"
            )
        heredoc_errs = validate_dockerfile(bad_heredoc)
        assert any("heredoc" in e for e in heredoc_errs), heredoc_errs
        assert any("unknown Dockerfile instruction" in e for e in heredoc_errs), heredoc_errs

    with tempfile.NamedTemporaryFile("w", suffix=".Dockerfile", delete=False) as tf:
        bad_path = tf.name
        tf.write("FROM ubuntu:24.04 AS macos-ci\nRUN apt-get install -y cmake\n")
    try:
        bad_errs = validate_dockerfile(bad_path)
        assert any("BASE_IMAGE" in e for e in bad_errs), bad_errs
        assert any("ios-ci" in e for e in bad_errs), bad_errs
        assert any("private-only" in e for e in bad_errs), bad_errs
        assert any("cmake" in e for e in bad_errs), bad_errs
    finally:
        os.unlink(bad_path)

    print("sdk_ci_tag self-test ok")


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic tags and validation for Dockerfile.sdk-ci")
    parser.add_argument("--self-test", action="store_true", help="Run offline self-test")
    sub = parser.add_subparsers(dest="cmd")

    p_tag = sub.add_parser("tag", help="Print deterministic tag for a target")
    p_tag.add_argument("--target", choices=TARGETS, required=True)
    p_tag.add_argument("--dockerfile", default=DEFAULT_DOCKERFILE)

    p_img = sub.add_parser("image", help="Print full image reference for a target")
    p_img.add_argument("--target", choices=TARGETS, required=True)
    p_img.add_argument("--registry", default=DEFAULT_REGISTRY)
    p_img.add_argument("--dockerfile", default=DEFAULT_DOCKERFILE)

    p_val = sub.add_parser("validate", help="Validate Dockerfile.sdk-ci targets, pins, and labels")
    p_val.add_argument("--dockerfile", default=DEFAULT_DOCKERFILE)

    args = parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.cmd == "tag":
        print(compute_tag(args.target, args.dockerfile))
        return 0
    if args.cmd == "image":
        tag = compute_tag(args.target, args.dockerfile)
        print(f"{args.registry.rstrip('/')}/inix-{args.target}:{tag}")
        return 0
    if args.cmd == "validate":
        errs = validate_dockerfile(args.dockerfile)
        if errs:
            for err in errs:
                print(f"error: {err}", file=sys.stderr)
            return 1
        print("Dockerfile.sdk-ci validation ok")
        return 0

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
