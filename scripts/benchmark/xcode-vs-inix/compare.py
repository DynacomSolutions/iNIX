#!/usr/bin/env python3
"""Compare validated timings from one revision. Write JSON and a job summary."""

import argparse
import json
import math
import re
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark import EXPECTED, HOSTS, STAGES, workload_hash  # noqa: E402

LABELS = {**STAGES, "build": "Build through signing", "total": "Build and run"}
COLUMNS = {
    "xcode": "Native macOS (Xcode)",
    "linux-x86_64": "iNIX Linux (x86-64)",
    "linux-arm64": "iNIX Linux (ARM64)",
}


def validate(row, revision, count):
    """Reject stale or incomplete reports before computing any speedup."""
    host = row["host"]
    system, arch, engine = HOSTS[host]
    required = {
        "schema": 1, "os": system, "architecture": arch, "engine": engine,
        "workload_sha256": workload_hash(), "commit": revision, "warmups": 1,
        "stdout_hex": EXPECTED.hex(), "colour": "AccentColor #3366ccff",
    }
    for field, value in required.items():
        if row[field] != value:
            raise ValueError(f"{host} has a different {field}")
    if row["signature_verified"] is not True:
        raise ValueError(f"{host} did not verify its signature")
    if not row.get("tools") or not row.get("os_release"):
        raise ValueError(f"missing host details for {host}")
    resources = row["resource_sha256"]
    if len(resources) != count or any(not re.fullmatch("[0-9a-f]{64}", h) for h in resources):
        raise ValueError(f"invalid resource evidence for {host}")
    if not count or len(row["samples_seconds"]) != count:
        raise ValueError(f"wrong sample count for {host}")
    for times in row["samples_seconds"]:
        if times.keys() != LABELS.keys():
            raise ValueError(f"wrong stage list for {host}")
        for value in times.values():
            if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"invalid timing for {host}")
        build = sum(times[s] for s in STAGES if s != "execute")
        if build > times["build"] + 1e-9 or times["build"] + times["execute"] > times["total"] + 1e-9:
            raise ValueError(f"inconsistent wall times for {host}")


def compare(rows, revision):
    if not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("expected a Git commit SHA")
    runs = {row["host"]: row for row in rows}
    if len(rows) != len(HOSTS) or runs.keys() != HOSTS.keys():
        raise ValueError("expected one report for each host")
    count = len(runs["xcode"]["samples_seconds"])
    for row in rows:
        validate(row, revision, count)
    stages = {}
    for key in LABELS:
        seconds = {
            host: statistics.median(sample[key] for sample in runs[host]["samples_seconds"])
            for host in HOSTS
        }
        stages[key] = {
            "median_seconds": seconds,
            "ratio_vs_xcode": {host: value / seconds["xcode"] for host, value in seconds.items()},
            "arm64_speedup_vs_x86_64": seconds["linux-x86_64"] / seconds["linux-arm64"],
        }
    return {
        "schema": 1, "commit": revision, "measured_samples": count, "stages": stages,
        "runs": runs, "workload_sha256": workload_hash(),
    }


def markdown(result):
    lines = [
        "## Native macOS (Xcode) vs iNIX on Linux",
        "",
        f"Each column gives the median of {result['measured_samples']} clean builds after one warm-up. "
        f"All hosts ran revision `{result['commit'][:12]}`.",
        "",
        "| Stage | " + " | ".join(COLUMNS.values()) + " | ARM64 speedup vs x86-64 |",
        "|:--|--:|--:|--:|--:|",
    ]
    for stage, name in LABELS.items():
        values = result["stages"][stage]
        cells = [
            f"{values['median_seconds'][host]:.4f} s ({values['ratio_vs_xcode'][host]:.2f}×)"
            for host in HOSTS
        ]
        lines.append(f"| {name} | " + " | ".join(cells) + f" | {values['arm64_speedup_vs_x86_64']:.2f}× |")
    lines += [
        "",
        "Lower time and a lower ratio to Xcode are better. "
        "The last column divides x86-64 Linux time by ARM64 Linux time. Above 1× means ARM64 was faster.",
        "",
        "Every run verified the ARM64 executable, ad hoc signature, colour and pixel checksum. "
        "The raw JSON includes tool versions, catalogue hashes and individual wall times.",
        "",
        "Xcode uses the macOS loader. Linux uses a freestanding entry under dxrun, with QEMU only on x86-64. "
        "The runners use different hardware. These timings describe this workload on those hosts.",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", default=Path("."), type=Path)
    parser.add_argument("reports", type=Path, nargs=len(HOSTS))
    args = parser.parse_args()
    result = compare([json.loads(path.read_text()) for path in args.reports], args.commit)
    report = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
    summary = markdown(result)
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "benchmark-results.json").write_text(report)
    (args.output / "benchmark-summary.md").write_text(summary)
    print(summary)


if __name__ == "__main__":
    main()
