#!/usr/bin/env python3 -I
"""One-time USB bootstrap & pairing-file helper (mo-0qpeay, R2/R8).

Runs on Linux with zero Mac required. Gracefully detects available USB tooling
(``pymobiledevice3``, ``idevicepair``, ``ideviceinstaller``, ``idevice_id``,
``usbmuxd``) and exports the device pairing file + installs a signed ``.ipa``.

Stdlib only.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import importlib.util
import json
import os
import shutil
import subprocess
import sys


class BootstrapError(RuntimeError):
    """Raised when USB bootstrap tooling is missing or a device command fails."""


@dataclass(frozen=True)
class BootstrapCapabilities:
    """Detected Linux USB bootstrap tooling."""

    has_pymobiledevice3: bool
    idevice_id: str | None
    idevicepair: str | None
    ideviceinstaller: str | None
    usbmuxd: str | None

    @property
    def can_pair(self) -> bool:
        return self.has_pymobiledevice3 or self.idevicepair is not None

    @property
    def can_install(self) -> bool:
        return self.has_pymobiledevice3 or self.ideviceinstaller is not None

    def as_dict(self) -> dict[str, object]:
        return {
            "has_pymobiledevice3": self.has_pymobiledevice3,
            "idevice_id": self.idevice_id,
            "idevicepair": self.idevicepair,
            "ideviceinstaller": self.ideviceinstaller,
            "usbmuxd": self.usbmuxd,
            "can_pair": self.can_pair,
            "can_install": self.can_install,
        }


def detect_capabilities() -> BootstrapCapabilities:
    """Inspect PATH and Python environment for optional USB bootstrap tools."""
    return BootstrapCapabilities(
        has_pymobiledevice3=importlib.util.find_spec("pymobiledevice3") is not None,
        idevice_id=shutil.which("idevice_id"),
        idevicepair=shutil.which("idevicepair"),
        ideviceinstaller=shutil.which("ideviceinstaller"),
        usbmuxd=shutil.which("usbmuxd"),
    )


def build_pair_command(
    caps: BootstrapCapabilities,
    out_path: str,
    *,
    udid: str | None = None,
) -> list[str]:
    """Return the argv used to pair and export the device pairing file."""
    if caps.has_pymobiledevice3:
        cmd = [sys.executable, "-m", "pymobiledevice3", "lockdown", "pair"]
        if udid:
            cmd += ["--udid", udid]
        return cmd
    if caps.idevicepair:
        cmd = [caps.idevicepair]
        if udid:
            cmd += ["-u", udid]
        cmd.append("pair")
        return cmd
    raise BootstrapError(
        "No USB pairing tool found (install pymobiledevice3 or libimobiledevice/idevicepair)"
    )


def build_install_command(
    caps: BootstrapCapabilities,
    ipa_path: str,
    *,
    udid: str | None = None,
) -> list[str]:
    """Return the argv used to install a signed ``.ipa`` over USB."""
    if caps.has_pymobiledevice3:
        cmd = [sys.executable, "-m", "pymobiledevice3", "apps", "install"]
        if udid:
            cmd += ["--udid", udid]
        cmd.append(ipa_path)
        return cmd
    if caps.ideviceinstaller:
        cmd = [caps.ideviceinstaller]
        if udid:
            cmd += ["-u", udid]
        cmd += ["-i", ipa_path]
        return cmd
    raise BootstrapError(
        "No USB installer tool found (install pymobiledevice3 or ideviceinstaller)"
    )


def export_pairing_file(
    out_path: str,
    *,
    udid: str | None = None,
    dry_run: bool = False,
) -> list[str]:
    caps = detect_capabilities()
    cmd = build_pair_command(caps, out_path, udid=udid)
    if dry_run:
        return cmd
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise BootstrapError(f"Pairing command failed: {proc.stderr.strip() or proc.stdout.strip()}")
    # Copy lockdown pairing record if present on standard Linux path.
    if udid:
        candidate = os.path.join("/var/lib/lockdown", f"{udid}.plist")
        if os.path.isfile(candidate):
            os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
            shutil.copyfile(candidate, out_path)
    return cmd


def install_ipa(
    ipa_path: str,
    *,
    udid: str | None = None,
    dry_run: bool = False,
) -> list[str]:
    if not dry_run and not os.path.isfile(ipa_path):
        raise BootstrapError(f"IPA file not found: {ipa_path}")
    caps = detect_capabilities()
    cmd = build_install_command(caps, ipa_path, udid=udid)
    if dry_run:
        return cmd
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise BootstrapError(f"Install command failed: {proc.stderr.strip() or proc.stdout.strip()}")
    return cmd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One-time USB bootstrap for Personal Team signing (Linux, zero Mac).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show detected USB bootstrap tooling")

    p_pair = sub.add_parser("pair", help="Pair connected iOS device and export pairing file")
    p_pair.add_argument("--out", required=True, help="Output pairing file path")
    p_pair.add_argument("--udid", help="Optional target device UDID")
    p_pair.add_argument("--dry-run", action="store_true", help="Print command without executing")

    p_inst = sub.add_parser("install", help="Install signed .ipa over USB")
    p_inst.add_argument("ipa", help="Path to signed .ipa")
    p_inst.add_argument("--udid", help="Optional target device UDID")
    p_inst.add_argument("--dry-run", action="store_true", help="Print command without executing")

    args = parser.parse_args(argv)
    if args.cmd == "status":
        print(json.dumps(detect_capabilities().as_dict(), indent=2))
        return 0
    if args.cmd == "pair":
        cmd = export_pairing_file(args.out, udid=args.udid, dry_run=args.dry_run)
        print(" ".join(cmd))
        return 0
    if args.cmd == "install":
        cmd = install_ipa(args.ipa, udid=args.udid, dry_run=args.dry_run)
        print(" ".join(cmd))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
