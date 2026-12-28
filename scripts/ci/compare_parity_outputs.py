#!/usr/bin/env python3
"""Compare cross-host parity outputs deterministically (mo-r8t770).

Reads JSON parity manifests produced by the parallel GitHub Actions jobs
(`macos-oracle`, `linux-arm64`, `linux-x86_64`), validates that every host
passed all required checks, and verifies identical cross-host workload outputs:
  - pixel_checksum
  - car_colour
  - binary_arch == "arm64"
  - signature_valid is True
  - exit_code == 0
  - workload_sha256

Writes `comparison.json` and `summary.md` to the output directory and exits
non-zero on any failure, missing field, or cross-host mismatch.

Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

EXPECTED_HOSTS = ("macos-oracle", "linux-arm64", "linux-x86_64")
REQUIRED_TOP_KEYS = (
    "schema",
    "host",
    "os",
    "arch",
    "commit",
    "status",
    "checks",
    "workload",
    "tools",
)
REQUIRED_WORKLOAD_KEYS = (
    "pixel_checksum",
    "car_colour",
    "binary_arch",
    "signature_valid",
    "exit_code",
    "workload_sha256",
)
HOST_LABELS = {
    "macos-oracle": "macOS ARM64 (Xcode oracle)",
    "linux-arm64": "Linux ARM64 (native dxrun)",
    "linux-x86_64": "Linux x86-64 (dxrun/QEMU)",
}
HEX_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
HEX_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
HEX_BYTES_RE = re.compile(r"^[0-9a-f]+$")


def validate_manifest(data: Any, source: str, expected_commit: str | None = None) -> list[str]:
    """Validate a single host parity manifest and return a list of errors."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{source}: manifest root must be a JSON object"]

    for key in REQUIRED_TOP_KEYS:
        if key not in data:
            errors.append(f"{source}: missing required field '{key}'")
    if errors:
        return errors

    host = data["host"]
    if not isinstance(host, str) or host not in EXPECTED_HOSTS:
        errors.append(f"{source}: unexpected host {host!r} (expected one of {EXPECTED_HOSTS})")
    if data["schema"] != 1:
        errors.append(f"{host}: unsupported schema {data['schema']!r} (expected 1)")
    if not isinstance(data["os"], str) or not data["os"]:
        errors.append(f"{host}: invalid 'os' field {data['os']!r}")
    if not isinstance(data["arch"], str) or not data["arch"]:
        errors.append(f"{host}: invalid 'arch' field {data['arch']!r}")

    commit = data["commit"]
    if not isinstance(commit, str) or not HEX_COMMIT_RE.fullmatch(commit):
        errors.append(f"{host}: invalid 'commit' SHA {commit!r}")
    elif expected_commit and commit != expected_commit:
        errors.append(f"{host}: commit mismatch (got {commit}, expected {expected_commit})")

    if data["status"] != "pass":
        errors.append(f"{host}: host status is {data['status']!r} (expected 'pass')")

    checks = data["checks"]
    if not isinstance(checks, dict) or not checks:
        errors.append(f"{host}: 'checks' must be a non-empty mapping")
    else:
        for check_name, check_entry in sorted(checks.items()):
            if not isinstance(check_entry, dict) or "status" not in check_entry:
                errors.append(f"{host}: check '{check_name}' must be an object with 'status'")
            elif check_entry["status"] != "pass":
                detail = check_entry.get("detail", "")
                suffix = f" ({detail})" if detail else ""
                errors.append(f"{host}: check '{check_name}' failed: {check_entry['status']!r}{suffix}")

    if not isinstance(data["tools"], dict) or not data["tools"]:
        errors.append(f"{host}: 'tools' must be a non-empty mapping")

    workload = data["workload"]
    if not isinstance(workload, dict):
        errors.append(f"{host}: 'workload' must be a JSON object")
        return errors

    for key in REQUIRED_WORKLOAD_KEYS:
        if key not in workload:
            errors.append(f"{host}: missing required workload field '{key}'")

    pixel = workload.get("pixel_checksum")
    if "pixel_checksum" in workload and (
        not isinstance(pixel, str) or not pixel or not HEX_BYTES_RE.fullmatch(pixel)
    ):
        errors.append(f"{host}: invalid pixel_checksum {pixel!r}")

    colour = workload.get("car_colour")
    if "car_colour" in workload and (not isinstance(colour, str) or not colour):
        errors.append(f"{host}: invalid car_colour {colour!r}")

    if "binary_arch" in workload and workload["binary_arch"] != "arm64":
        errors.append(f"{host}: binary_arch is {workload['binary_arch']!r} (expected 'arm64')")

    if "signature_valid" in workload and workload["signature_valid"] is not True:
        errors.append(f"{host}: signature_valid is {workload['signature_valid']!r} (expected true)")

    if "exit_code" in workload and (type(workload["exit_code"]) is not int or workload["exit_code"] != 0):
        errors.append(f"{host}: exit_code is {workload['exit_code']!r} (expected 0)")

    wl_sha = workload.get("workload_sha256")
    if "workload_sha256" in workload and (
        not isinstance(wl_sha, str) or not HEX_SHA256_RE.fullmatch(wl_sha)
    ):
        errors.append(f"{host}: invalid workload_sha256 {wl_sha!r}")

    return errors


def compare_manifests(
    manifests: list[tuple[str, Any]],
    expected_commit: str | None = None,
) -> dict[str, Any]:
    """Validate and compare parity manifests across all expected hosts."""
    if expected_commit is not None and not HEX_COMMIT_RE.fullmatch(expected_commit):
        return {
            "schema": 1,
            "ok": False,
            "commit": expected_commit,
            "errors": [f"expected --commit to be a 40-char lowercase hex SHA, got {expected_commit!r}"],
            "hosts": {},
            "parity_fields": {},
        }

    errors: list[str] = []
    by_host: dict[str, dict[str, Any]] = {}

    for source, data in manifests:
        host_errors = validate_manifest(data, source, expected_commit=expected_commit)
        errors.extend(host_errors)
        if isinstance(data, dict) and isinstance(data.get("host"), str):
            host = data["host"]
            if host in by_host:
                errors.append(f"duplicate manifest for host '{host}' ({source})")
            else:
                by_host[host] = data

    missing = [h for h in EXPECTED_HOSTS if h not in by_host]
    if missing:
        errors.append(f"missing manifest(s) for host(s): {', '.join(missing)}")

    # Compare deterministic workload outputs across all present hosts with a workload dict.
    parity_fields: dict[str, dict[str, Any]] = {}
    comparable_hosts = [
        h for h in EXPECTED_HOSTS
        if h in by_host and isinstance(by_host[h].get("workload"), dict)
    ]

    for field in ("pixel_checksum", "car_colour", "binary_arch", "signature_valid", "exit_code", "workload_sha256"):
        values: dict[str, Any] = {}
        for h in comparable_hosts:
            wl = by_host[h]["workload"]
            if field in wl:
                values[h] = wl[field]
        unique = {json.dumps(v, sort_keys=True) for v in values.values()}
        match = len(unique) == 1 and len(values) == len(EXPECTED_HOSTS)
        if not match and len(values) >= 2 and len(unique) > 1:
            detail = ", ".join(f"{h}={values[h]!r}" for h in comparable_hosts if h in values)
            errors.append(f"cross-host mismatch on '{field}': {detail}")
        parity_fields[field] = {
            "match": match,
            "values": values,
        }

    hosts_summary: dict[str, Any] = {}
    for h in EXPECTED_HOSTS:
        if h not in by_host:
            hosts_summary[h] = {"present": False, "status": "missing", "checks": {}}
            continue
        row = by_host[h]
        hosts_summary[h] = {
            "present": True,
            "status": row.get("status", "unknown"),
            "os": row.get("os"),
            "arch": row.get("arch"),
            "commit": row.get("commit"),
            "checks": row.get("checks", {}),
            "workload": row.get("workload", {}),
            "tools": row.get("tools", {}),
        }

    commit_out = expected_commit
    if commit_out is None:
        commits = {by_host[h].get("commit") for h in comparable_hosts if isinstance(by_host[h].get("commit"), str)}
        if len(commits) == 1:
            commit_out = next(iter(commits))

    return {
        "schema": 1,
        "ok": len(errors) == 0,
        "commit": commit_out,
        "errors": errors,
        "hosts": hosts_summary,
        "parity_fields": parity_fields,
    }


def render_markdown(result: dict[str, Any]) -> str:
    """Render a concise Markdown parity comparison report for GitHub step summary."""
    status_label = "PASS" if result["ok"] else "FAIL"
    commit = result.get("commit") or "unknown"
    commit_short = commit[:12] if isinstance(commit, str) else "unknown"

    lines = [
        f"## Cross-Host Parity Check: {status_label}",
        "",
        f"Revision: `{commit_short}`",
        "",
        "| Check / Field | " + " | ".join(HOST_LABELS[h] for h in EXPECTED_HOSTS) + " | Match |",
        "|:--|:--|:--|:--:|",
    ]

    # Host overall status row
    host_cells = []
    all_pass = True
    for h in EXPECTED_HOSTS:
        info = result["hosts"].get(h, {})
        st = info.get("status", "missing")
        host_cells.append(f"`{st}`")
        if st != "pass":
            all_pass = False
    lines.append("| Host status | " + " | ".join(host_cells) + f" | {'PASS' if all_pass else 'FAIL'} |")

    # Cross-host parity field rows
    for field, info in result["parity_fields"].items():
        cells = []
        for h in EXPECTED_HOSTS:
            if h in info["values"]:
                val = info["values"][h]
                if isinstance(val, str) and len(val) > 20 and HEX_SHA256_RE.fullmatch(val):
                    cells.append(f"`{val[:12]}...`")
                else:
                    cells.append(f"`{val}`")
            else:
                cells.append("`missing`")
        lines.append(
            f"| `{field}` | " + " | ".join(cells) + f" | {'PASS' if info['match'] else 'FAIL'} |"
        )

    # Per-host check breakdown
    lines += [
        "",
        "### Per-host check results",
        "",
        "| Host | Check | Status |",
        "|:--|:--|:--|",
    ]
    for h in EXPECTED_HOSTS:
        checks = result["hosts"].get(h, {}).get("checks") or {}
        if not checks:
            lines.append(f"| {HOST_LABELS[h]} | (none) | `missing` |")
            continue
        for check_name, entry in sorted(checks.items()):
            st = entry.get("status", "unknown") if isinstance(entry, dict) else "invalid"
            lines.append(f"| {HOST_LABELS[h]} | `{check_name}` | `{st}` |")

    if result["errors"]:
        lines += ["", "### Failures", ""]
        for err in result["errors"]:
            lines.append(f"- {err}")

    lines.append("")
    return "\n".join(lines)


def _sample_manifest(host: str, os_name: str, arch: str, commit: str = "a" * 40) -> dict[str, Any]:
    return {
        "schema": 1,
        "host": host,
        "os": os_name,
        "arch": arch,
        "commit": commit,
        "status": "pass",
        "checks": {
            "workload": {"status": "pass"},
        },
        "workload": {
            "pixel_checksum": "c39a48b70e223005",
            "car_colour": "AccentColor #3366ccff",
            "binary_arch": "arm64",
            "signature_valid": True,
            "exit_code": 0,
            "workload_sha256": "b" * 64,
        },
        "tools": {
            "clang": "clang version 18.0.0",
        },
    }


def run_self_test() -> int:
    """Run offline unit tests covering pass and failure cases."""
    fails: list[str] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        if not cond:
            fails.append(f"{name}: {detail}")
        print(("ok   " if cond else "FAIL ") + name + (f": {detail}" if not cond and detail else ""))

    commit = "a" * 40

    def valid_trio() -> list[tuple[str, dict[str, Any]]]:
        return [
            ("parity-macos-oracle.json", _sample_manifest("macos-oracle", "Darwin", "arm64", commit)),
            ("parity-linux-arm64.json", _sample_manifest("linux-arm64", "Linux", "arm64", commit)),
            ("parity-linux-x86_64.json", _sample_manifest("linux-x86_64", "Linux", "x86_64", commit)),
        ]

    # 1. Matching inputs pass
    res = compare_manifests(valid_trio(), expected_commit=commit)
    check("matching-inputs-pass", res["ok"] is True and not res["errors"], str(res["errors"]))
    md = render_markdown(res)
    check("markdown-contains-pass", "Cross-Host Parity Check: PASS" in md, md)

    # 2. Mismatched pixel_checksum fails
    trio = valid_trio()
    trio[1][1]["workload"]["pixel_checksum"] = "deadbeefdeadbeef"
    res = compare_manifests(trio, expected_commit=commit)
    check(
        "mismatched-pixel-checksum-fails",
        res["ok"] is False and any("pixel_checksum" in e for e in res["errors"]),
        str(res["errors"]),
    )

    # 3. Mismatched car_colour fails
    trio = valid_trio()
    trio[2][1]["workload"]["car_colour"] = "AccentColor #ff0000ff"
    res = compare_manifests(trio, expected_commit=commit)
    check(
        "mismatched-car-colour-fails",
        res["ok"] is False and any("car_colour" in e for e in res["errors"]),
        str(res["errors"]),
    )

    # 4. Failed host status and check fail
    trio = valid_trio()
    trio[0][1]["status"] = "fail"
    trio[0][1]["checks"]["pkgbuild"] = {"status": "fail", "detail": "exit 1"}
    res = compare_manifests(trio, expected_commit=commit)
    check(
        "failed-host-check-fails",
        res["ok"] is False
        and any("host status" in e for e in res["errors"])
        and any("pkgbuild" in e for e in res["errors"]),
        str(res["errors"]),
    )

    # 5. Missing required field fails
    trio = valid_trio()
    del trio[1][1]["workload"]["pixel_checksum"]
    res = compare_manifests(trio, expected_commit=commit)
    check(
        "missing-workload-field-fails",
        res["ok"] is False and any("pixel_checksum" in e for e in res["errors"]),
        str(res["errors"]),
    )

    # 6. Invalid binary_arch, signature_valid, exit_code fail
    trio = valid_trio()
    trio[2][1]["workload"]["binary_arch"] = "x86_64"
    trio[2][1]["workload"]["signature_valid"] = False
    trio[2][1]["workload"]["exit_code"] = 1
    res = compare_manifests(trio, expected_commit=commit)
    check(
        "invalid-binary-sig-exit-fails",
        res["ok"] is False
        and any("binary_arch" in e for e in res["errors"])
        and any("signature_valid" in e for e in res["errors"])
        and any("exit_code" in e for e in res["errors"]),
        str(res["errors"]),
    )

    # 7. Missing host report fails
    res = compare_manifests(valid_trio()[:2], expected_commit=commit)
    check(
        "missing-host-fails",
        res["ok"] is False and any("linux-x86_64" in e for e in res["errors"]),
        str(res["errors"]),
    )

    # 8. CLI end-to-end with temp files
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        report_paths = []
        for fname, data in valid_trio():
            p = tmp_path / fname
            p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
            report_paths.append(str(p))
        out_dir = tmp_path / "out"
        rc = main(["--commit", commit, "--output", str(out_dir), *report_paths])
        check(
            "cli-e2e-writes-outputs",
            rc == 0 and (out_dir / "comparison.json").is_file() and (out_dir / "summary.md").is_file(),
            f"rc={rc}",
        )

    if fails:
        print(f"\n{len(fails)} self-test(s) failed", file=sys.stderr)
        return 1
    print("\nall parity comparison self-tests passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", help="Expected 40-char Git commit SHA")
    parser.add_argument("--output", default=Path("."), type=Path, help="Output directory for comparison.json and summary.md")
    parser.add_argument("--self-test", action="store_true", help="Run offline unit tests")
    parser.add_argument("reports", nargs="*", type=Path, help="Host parity JSON manifest paths")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()

    if not args.reports:
        parser.error("provide one or more parity manifest JSON paths, or pass --self-test")

    manifests: list[tuple[str, Any]] = []
    load_errors: list[str] = []
    for path in args.reports:
        try:
            manifests.append((str(path), json.loads(path.read_text(encoding="utf-8"))))
        except Exception as exc:
            load_errors.append(f"{path}: failed to load JSON: {exc}")

    result = compare_manifests(manifests, expected_commit=args.commit)
    if load_errors:
        result["errors"] = load_errors + result["errors"]
        result["ok"] = False

    summary = render_markdown(result)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "comparison.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    (args.output / "summary.md").write_text(summary, encoding="utf-8")
    print(summary)
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
