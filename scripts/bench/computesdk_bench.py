#!/usr/bin/env python3
"""ComputeSDK-structured benchmark harness for iNIX (`dynacom.benchmark.v1`).

Runs reproducible multi-sample benchmarks covering:
  - All 6 Apple resource compilers (`actool`, `coremlc`, `ibtool`, `metal`,
    `momc`, `scntool`) with cold/warm separation and Xcode 27.3 oracle parity
    verification (5/6 byte-for-byte; `scntool` canonical-content match on the
    empty-scene fixture (`INIXSCN1`), not raw `.scn` bytes), compared against
    Apple M3 Max (Xcode 27.3 `27C47`) and GitHub-Hosted `ubuntu-latest` CI.
  - CLI startup workloads (`inix version --json`, `inix tool --help`).
  - Filesystem / Storage I/O workloads (`inix-fs-sequential-io` with sequential
    write/read, `fsync`, `POSIX_FADV_DONTNEED`, and deterministic range reads;
    `inix-fs-small-files` create/stat/read/unlink churn).
  - Compute / Command Execution workloads (`inix-compute-cmd-spawn`,
    `inix-compute-concurrent-burst` executing all 6 compilers in parallel with
    parity verification, and `inix-compute-cpu-throughput` single-core +
    multi-core SHA-256 and zlib compression).
  - Reliability & Consistency rollups (`inix-compiler-reliability` and
    `inix-suite-reliability`).
  - Complete 100% ComputeSDK upstream benchmark coverage inventory (46/46 tests
    on `github.com/computesdk/benchmarks` branch `master`) and multi-provider
    comparison attribution with explicit capture dates, sources, and
    disclosures.

Emits JSON strictly conforming to the unified `dynacom.benchmark.v1` schema
(aligned with ComputeSDK's `benchmarks/sandbox/scoring.ts` and `types.ts`):

  score(v)        = max(0.0, 100.0 * (1.0 - v / ceiling_ms))
  timing_score    = 0.60 * score(median_ms) + 0.25 * score(p95_ms) + 0.15 * score(p99_ms)
  composite_score = round(timing_score * success_rate * 100.0) / 100.0

Standard library only. Runs under `python3 -I`.

Usage:
  python3 -I scripts/bench/computesdk_bench.py --self-test
  python3 -I scripts/bench/computesdk_bench.py --samples 15 --output docs/benchmarks/inix-computesdk-latest.json
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import platform
import plistlib
import re
import statistics
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from typing import Any, Callable

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES_DIR = os.path.join(REPO_ROOT, "apps", "inix-parity-runner", "Resources", "fixtures")
ORACLE_DIGESTS_PATH = os.path.join(FIXTURES_DIR, "oracle-digests.json")
BASELINE_PATH = os.path.join(FIXTURES_DIR, "m3max-xcode27.3-baseline.json")

SCHEMA_VERSION = "dynacom.benchmark.v1"
PROJECT_ID = "inix"
XCODE_VERSION = "27.3"
APPLE_EPOCH = datetime(2001, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

SCORING_WEIGHTS: dict[str, float] = {
    "median": 0.60,
    "p95": 0.25,
    "p99": 0.15,
}
COMPILER_CEILING_MS = 1000.0
CLI_CEILING_MS = 500.0
STORAGE_IO_CEILING_MS = 1000.0
COMPUTE_CEILING_MS = 1000.0
CMD_SPAWN_CEILING_MS = 500.0
COMPILER_TIMEOUT_SECONDS = 60
BUILD_TIMEOUT_SECONDS = 120

FS_SEQ_PAYLOAD_BYTES = 16 * 1024 * 1024  # 16 MiB deterministic payload
FS_RANGE_OFFSETS = (0, 4 * 1024 * 1024, 8 * 1024 * 1024, 12 * 1024 * 1024)
FS_RANGE_LEN = 64 * 1024  # 64 KiB range reads
FS_SMALL_FILE_COUNT = 200
FS_SMALL_FILE_BYTES = 4096
CMD_SPAWN_BURST_COUNT = 10
CPU_SINGLE_SHA_BYTES = 32 * 1024 * 1024  # 32 MiB single-core SHA-256
CPU_ZLIB_BYTES = 4 * 1024 * 1024  # 4 MiB zlib level-6 compression
CPU_MULTI_SHA_PER_WORKER_BYTES = 16 * 1024 * 1024  # 16 MiB per worker thread
CPU_MULTI_MAX_WORKERS = 8

COMPILER_TOOLS: tuple[tuple[str, str, str, str], ...] = (
    ("actool", "inix-linux-python", "Asset Catalogue Compiler (actool)", "byte_for_byte"),
    ("coremlc", "inix-linux-go", "Core ML Model Compiler (coremlc)", "byte_for_byte"),
    ("ibtool", "inix-linux-go", "Interface Builder Compiler (ibtool)", "byte_for_byte"),
    ("metal", "inix-linux-go", "Metal Shader Compiler (metal)", "byte_for_byte"),
    ("momc", "inix-linux-python", "Core Data Model Compiler (momc)", "byte_for_byte"),
    ("scntool", "inix-linux-go", "SceneKit Scene Compiler (scntool)", "canonical_content"),
)

CLI_WORKLOADS: tuple[tuple[str, str, str], ...] = (
    ("cli-version", "inix version --json", "CLI cold and warm startup latency for `inix version --json`"),
    ("cli-tool-help", "inix tool --help", "CLI cold and warm startup latency for `inix tool --help`"),
)

# Verified live GitHub-Hosted ubuntu-latest Public CI run 53188468551 (job 164708075227).
GITHUB_CI_RUN_53188468551: dict[str, Any] = {
    "provider": "github-ubuntu-latest-ci",
    "label": "GitHub-Hosted ubuntu-latest (iNIX Public CI)",
    "run_id": 53188468551,
    "job_id": 164708075227,
    "commit_sha": "3766dc293f1a715a7a50e161d2646ef6c9dbad8d",
    "captured_at": "2027-01-01T19:34:13Z",
    "samples": 5,
    "source_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/53188468551",
    "job_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/53188468551/job/164708075227",
    "command": "python3 -I scripts/ci/verify_m3max_oracle_parity.py --samples 5 --perf-gate",
    "disclosure": (
        "Verified 5-run warm median captured on GitHub-Hosted ubuntu-latest during iNIX Public CI run 53188468551 "
        "(commit 3766dc293f1a715a7a50e161d2646ef6c9dbad8d, 2027-01-01T19:34:13Z). Only the 5-run warm median was "
        "printed by the CI gate, so min, max, mean, p95, and p99 carry no tail-spread data and composite_score is "
        "median-only."
    ),
    "median_ms_by_tool": {
        "actool": 38.095,
        "coremlc": 2.281,
        "ibtool": 2.309,
        "metal": 3.277,
        "momc": 40.824,
        "scntool": 2.236,
    },
}

# Verified real controlled execution benchmarks from Runwarden (4 vCPU / 4.0 GiB cgroup-verified runner pod).
RUNWARDEN_CONTROLLED_EXEC_BASELINES: dict[str, Any] = {
    "provider": "runwarden-k3s-runner-4vcpu",
    "label": "Runwarden Runner Pod (4 vCPU / 4.0 GiB, cgroup-verified)",
    "captured_at": "2027-01-02T00:00:00Z",
    "source": "DynacomSolutions/Runwarden controlled execution suite (mo-4ta5yv, PR #451)",
    "passive_telemetry": {
        "tracking_id": "mo-8nndzl",
        "pr_number": 452,
        "api_endpoint": "GET /api/v1/benchmarks?window_hours=24|72|168",
        "suites": [
            "runner-execution-runtime",
            "runner-pickup-latency",
            "runner-reliability",
        ],
        "cache_ttl_seconds": 300,
        "snapshot_window_hours": 168,
        "overhead": "Zero synthetic pods, zero hot-loop scheduling impact; detached single-flight rollup over existing job history.",
    },
    "disclosure": (
        "Measured inside a cgroup-verified 4 vCPU / 4.0 GiB Runwarden k3s runner pod using Runwarden's controlled "
        "execution harness (scripts/bench/exec_workloads.py, dynacom.benchmark.v1). Uses Runwarden suite ceilings "
        "(15,000 ms for CPU/FS I/O; 30,000 ms for cold/warm build) and 60/25/15 weights; not directly interchangeable "
        "with iNIX's 1,000 ms local single-fixture ceilings."
    ),
    "suites": [
        {
            "suite_id": "runner-cpu-compute",
            "category": "compute",
            "ceiling_ms": 15000.0,
            "samples": 10,
            "success_rate": 1.0,
            "composite_score": 95.69,
            "p50_ms": 170.9,
            "p95_ms": 263.2,
            "p99_ms": 315.8,
            "throughput_mb_s": 561.85,
        },
        {
            "suite_id": "runner-filesystem-io",
            "category": "storage-cache",
            "ceiling_ms": 15000.0,
            "samples": 10,
            "success_rate": 1.0,
            "composite_score": 93.21,
            "p50_ms": 989.6,
            "p95_ms": 1055.4,
            "p99_ms": None,
            "throughput_mb_s": 129.35,
        },
        {
            "suite_id": "runner-build-warm-cold",
            "category": "ci-workloads",
            "ceiling_ms": 30000.0,
            "samples": 5,
            "success_rate": 1.0,
            "cold": {
                "composite_score": 97.83,
                "p50_ms": 318.6,
                "p95_ms": 334.6,
            },
            "warm": {
                "composite_score": 99.91,
                "p50_ms": 12.7,
                "p95_ms": 12.9,
                "speedup_vs_cold": 25.2,
            },
        },
    ],
}

# Published ComputeSDK third-party provider reference figures from computesdk-llms-full.txt
# (generated 2027-01-02T09:13:05.651Z) and github.com/computesdk/benchmarks (branch master).
COMPUTESDK_PUBLIC_BASELINES: dict[str, Any] = {
    "provider_group": "computesdk-public-providers",
    "label": "ComputeSDK Public Provider Baselines (Published Reference)",
    "captured_at": "2027-01-02T09:13:05Z",
    "source_url": "https://www.computesdk.com/llms-full.txt",
    "repo_url": "https://github.com/computesdk/benchmarks/tree/master",
    "disclosure": (
        "Published third-party provider reference figures copied verbatim from ComputeSDK's official "
        "llms-full.txt snapshot (generated 2027-01-02T09:13:05.651Z; runs dated 2027-01-01 and 2027-01-02) "
        "and github.com/computesdk/benchmarks (branch master). These numbers were measured by ComputeSDK on "
        "remote cloud sandbox and cloud object-storage workloads, NOT executed on our local host, and are "
        "presented strictly as industry context alongside local iNIX, GitHub CI, Runwarden, and Apple M3 Max data."
    ),
    "leaderboards": [
        {
            "slug": "sandbox-tti",
            "name": "Burst TTI (100 concurrent sandboxes)",
            "category": "Sandboxes",
            "metric": "Median time to interactive (ms)",
            "direction": "lower_is_better",
            "last_run": "2027-01-01",
            "ranked_providers": 54,
            "url": "https://www.computesdk.com/benchmarks/sandboxes/burst-tti",
            "top_providers": [
                {"rank": 1, "provider": "Kedge", "value": 20.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 2, "provider": "Isorun", "value": 105.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 3, "provider": "Promigence", "value": 189.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 4, "provider": "Miosa", "value": 193.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 5, "provider": "Runtime", "value": 259.0, "unit": "ms", "success_rate": 1.0},
            ],
        },
        {
            "slug": "sandbox-dax",
            "name": "DAX (Developer workload: packages + Bun + clone + install + typecheck)",
            "category": "Sandboxes",
            "metric": "Median total workload time (s)",
            "direction": "lower_is_better",
            "last_run": "2027-01-01",
            "ranked_providers": 49,
            "url": "https://www.computesdk.com/benchmarks/sandboxes/dax",
            "top_providers": [
                {"rank": 1, "provider": "Kedge", "value": 24.22, "unit": "s", "success_rate": 1.0},
                {"rank": 2, "provider": "Mosaic", "value": 29.48, "unit": "s", "success_rate": 1.0},
                {"rank": 3, "provider": "Promigence", "value": 31.09, "unit": "s", "success_rate": 1.0},
                {"rank": 4, "provider": "Runtime", "value": 32.58, "unit": "s", "success_rate": 1.0},
                {"rank": 5, "provider": "Isorun", "value": 32.99, "unit": "s", "success_rate": 1.0},
            ],
        },
        {
            "slug": "sandbox-cpu",
            "name": "Sandbox CPU (Single-core & multi-core SHA-256)",
            "category": "Sandboxes",
            "metric": "Weekly composite score (0-100)",
            "direction": "higher_is_better",
            "last_run": "2027-01-02",
            "ranked_providers": 61,
            "url": "https://www.computesdk.com/benchmarks/sandboxes/cpu",
            "top_providers": [
                {"rank": 1, "provider": "LithosAI", "value": 66.28, "unit": "score", "success_rate": None},
                {"rank": 2, "provider": "Miosa", "value": 61.77, "unit": "score", "success_rate": None},
                {"rank": 3, "provider": "Platinum", "value": 61.28, "unit": "score", "success_rate": None},
                {"rank": 4, "provider": "Kedge", "value": 58.73, "unit": "score", "success_rate": None},
                {"rank": 5, "provider": "Runtime", "value": 56.71, "unit": "score", "success_rate": None},
            ],
        },
        {
            "slug": "sandbox-cpu-burst",
            "name": "Sandbox CPU Burst",
            "category": "Sandboxes",
            "metric": "Weekly composite score (0-100)",
            "direction": "higher_is_better",
            "last_run": "2027-01-02",
            "ranked_providers": 61,
            "url": "https://www.computesdk.com/benchmarks/sandboxes/cpu-burst",
            "top_providers": [
                {"rank": 1, "provider": "Kedge", "value": 89.79, "unit": "score", "success_rate": None},
                {"rank": 2, "provider": "Miosa", "value": 77.54, "unit": "score", "success_rate": None},
                {"rank": 3, "provider": "Freestyle", "value": 76.99, "unit": "score", "success_rate": None},
                {"rank": 4, "provider": "Daytona", "value": 75.61, "unit": "score", "success_rate": None},
                {"rank": 5, "provider": "Sprites", "value": 75.12, "unit": "score", "success_rate": None},
            ],
        },
        {
            "slug": "sandbox-fs-io",
            "name": "Sandbox Filesystem I/O",
            "category": "Sandboxes",
            "metric": "Weekly composite score (0-100)",
            "direction": "higher_is_better",
            "last_run": "2027-01-02",
            "ranked_providers": 61,
            "url": "https://www.computesdk.com/benchmarks/sandboxes/filesystem-io",
            "top_providers": [
                {"rank": 1, "provider": "Kedge", "value": 92.54, "unit": "score", "success_rate": None},
                {"rank": 2, "provider": "Amber", "value": 82.62, "unit": "score", "success_rate": None},
                {"rank": 3, "provider": "LithosAI", "value": 80.39, "unit": "score", "success_rate": None},
                {"rank": 4, "provider": "Runtime", "value": 80.29, "unit": "score", "success_rate": None},
                {"rank": 5, "provider": "Miosa", "value": 79.96, "unit": "score", "success_rate": None},
            ],
        },
        {
            "slug": "sandbox-rootfs",
            "name": "Sandbox Rootfs",
            "category": "Sandboxes",
            "metric": "Weekly composite score (0-100)",
            "direction": "higher_is_better",
            "last_run": "2027-01-02",
            "ranked_providers": 61,
            "url": "https://www.computesdk.com/benchmarks/sandboxes/rootfs",
            "top_providers": [
                {"rank": 1, "provider": "Kedge", "value": 90.43, "unit": "score", "success_rate": None},
                {"rank": 2, "provider": "Amber", "value": 84.88, "unit": "score", "success_rate": None},
                {"rank": 3, "provider": "Isorun", "value": 84.83, "unit": "score", "success_rate": None},
                {"rank": 4, "provider": "Modal", "value": 84.55, "unit": "score", "success_rate": None},
                {"rank": 5, "provider": "Runtime", "value": 81.36, "unit": "score", "success_rate": None},
            ],
        },
        {
            "slug": "storage-lifecycle-upload-10mb",
            "name": "Storage Lifecycle — Upload (10 MB)",
            "category": "Storage",
            "metric": "Median upload time (ms)",
            "direction": "lower_is_better",
            "last_run": "2027-01-01",
            "ranked_providers": 9,
            "url": "https://www.computesdk.com/benchmarks/storage/lifecycle",
            "top_providers": [
                {"rank": 1, "provider": "Azure Blob Storage", "value": 134.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 2, "provider": "Archil", "value": 287.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 3, "provider": "Vercel Blob", "value": 356.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 4, "provider": "Tensorlake", "value": 397.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 5, "provider": "AWS S3", "value": 455.0, "unit": "ms", "success_rate": 1.0},
            ],
        },
        {
            "slug": "storage-lifecycle-download-10mb",
            "name": "Storage Lifecycle — Download (10 MB)",
            "category": "Storage",
            "metric": "Median download time (ms)",
            "direction": "lower_is_better",
            "last_run": "2027-01-01",
            "ranked_providers": 9,
            "url": "https://www.computesdk.com/benchmarks/storage/lifecycle",
            "top_providers": [
                {"rank": 1, "provider": "AWS S3", "value": 127.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 2, "provider": "Azure Blob Storage", "value": 152.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 3, "provider": "Tensorlake", "value": 163.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 4, "provider": "Archil", "value": 209.0, "unit": "ms", "success_rate": 1.0},
                {"rank": 5, "provider": "Cloudflare R2", "value": 225.0, "unit": "ms", "success_rate": 1.0},
            ],
        },
    ],
}

# Complete 100% inventory of EVERY benchmark test under `benchmarks/**/*.bench.ts`
# in `github.com/computesdk/benchmarks` (branch `master`, audited 2027-01-02): 46 / 46 tests.
COMPUTESDK_UPSTREAM_INVENTORY: tuple[dict[str, Any], ...] = (
    # --- Sandboxes (Public): 2 ---
    {
        "upstream_path": "benchmarks/sandbox/dax.bench.ts",
        "upstream_slug": "sandbox-dax",
        "upstream_name": "Sandbox DAX",
        "upstream_category": "Sandboxes (Public)",
        "status": "implemented_measured",
        "mapped_suite_ids": [
            "inix-compiler-actool",
            "inix-compiler-coremlc",
            "inix-compiler-ibtool",
            "inix-compiler-metal",
            "inix-compiler-momc",
            "inix-compiler-scntool",
            "inix-compute-concurrent-burst",
            "runner-build-warm-cold",
        ],
        "rationale": "Real developer build workload mapped to all 6 iNIX Apple resource compilers, parallel 6-compiler burst, and Runwarden cold/warm build execution.",
    },
    {
        "upstream_path": "benchmarks/sandbox/tti.bench.ts",
        "upstream_slug": "sandbox-tti",
        "upstream_name": "Sandbox TTI (Burst)",
        "upstream_category": "Sandboxes (Public)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-pickup-latency", "runner-execution-runtime"],
        "rationale": "Multi-sandbox burst provisioning to first command; governed by Runwarden runner pod lifecycle and pickup telemetry (mo-og0m1q / mo-8nndzl).",
    },
    # --- Sandboxes (Stealth): 20 ---
    {
        "upstream_path": "benchmarks/stealth/sandbox/cpu.bench.ts",
        "upstream_slug": "sandbox-cpu",
        "upstream_name": "Sandbox CPU",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-compute-cpu-throughput", "runner-cpu-compute"],
        "rationale": "Single-core and multi-core SHA-256 + zlib compression throughput measured locally in iNIX and inside 4 vCPU Runwarden runner pods.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-cpu-burst.bench.ts",
        "upstream_slug": "sandbox-cpu-burst",
        "upstream_name": "Sandbox CPU Burst",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-compute-concurrent-burst", "inix-compute-cpu-throughput", "runner-cpu-compute"],
        "rationale": "Concurrent burst CPU execution measured via parallel 6-compiler burst and multi-threaded SHA-256 throughput.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-fs-io.bench.ts",
        "upstream_slug": "sandbox-fs-io",
        "upstream_name": "Sandbox FS I/O",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-fs-sequential-io", "inix-fs-small-files", "runner-filesystem-io"],
        "rationale": "In-environment filesystem read/write, fsync durability, cold page-cache eviction, and metadata churn measured directly.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/rootfs.bench.ts",
        "upstream_slug": "sandbox-rootfs",
        "upstream_name": "Sandbox Rootfs",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-fs-sequential-io", "inix-fs-small-files", "runner-filesystem-io"],
        "rationale": "Workspace disk sequential throughput and small-file create/stat/unlink operations directly exercise root/workspace storage.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-fs-api.bench.ts",
        "upstream_slug": "sandbox-fs-api",
        "upstream_name": "Sandbox Filesystem API Throughput",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-fs-small-files"],
        "rationale": "High-frequency file create, stat, read, and unlink API latency and ops/sec measured across 200 deterministic files per iteration.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-reliability.bench.ts",
        "upstream_slug": "sandbox-reliability",
        "upstream_name": "Sandbox Reliability",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-compiler-reliability", "inix-suite-reliability", "runner-reliability"],
        "rationale": "End-to-end determinism, error rate, and SHA-256 parity pass rate rolled up across all measured suites plus Runwarden passive reliability.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-ci-capabilities.bench.ts",
        "upstream_slug": "sandbox-ci-capabilities",
        "upstream_name": "Sandbox CI Capabilities",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-cli-version", "inix-cli-tool-help", "inix-compute-cmd-spawn"],
        "rationale": "CI toolchain command execution, JSON CLI readiness, and Apple compiler capabilities verified directly on every run.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/os-capabilities.bench.ts",
        "upstream_slug": "os-capabilities",
        "upstream_name": "Sandbox OS Capabilities",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-compute-cmd-spawn", "inix-fs-sequential-io"],
        "rationale": "OS process spawning, POSIX fsync and posix_fadvise page-cache controls, and multi-core concurrency verified on every run.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/oci-tti.bench.ts",
        "upstream_slug": "oci-tti",
        "upstream_name": "OCI Boot TTI",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-pickup-latency"],
        "rationale": "Container image boot and first-command readiness belong to Runwarden k3s pod scheduling and image-pull lifecycle.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-burst-survival.bench.ts",
        "upstream_slug": "sandbox-burst-survival",
        "upstream_name": "Sandbox Burst Survival",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-reliability"],
        "rationale": "Concurrent runner pod survival under fleet burst load belongs to Runwarden pool scaling and admission control.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-burst-tti-1k.bench.ts",
        "upstream_slug": "sandbox-burst-tti-1k",
        "upstream_name": "Sandbox Burst TTI 1k",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-pickup-latency"],
        "rationale": "1,000-sandbox scale-out burst TTI is an orchestrator/fleet benchmark mapped to Runwarden infrastructure.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/filesystem-snapshot.bench.ts",
        "upstream_slug": "filesystem-snapshot",
        "upstream_name": "Sandbox Filesystem Snapshot & Restore",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-build-warm-cold"],
        "rationale": "Filesystem snapshot and restore lifecycle is a container/storage infrastructure capability mapped to Runwarden.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-snapshot.bench.ts",
        "upstream_slug": "sandbox-snapshot",
        "upstream_name": "Sandbox Snapshot",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-build-warm-cold"],
        "rationale": "Whole-sandbox snapshot creation and restore belongs to Runwarden VM/container lifecycle management.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-heavy-snapshot.bench.ts",
        "upstream_slug": "sandbox-heavy-snapshot",
        "upstream_name": "Sandbox Heavy Snapshot",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-build-warm-cold"],
        "rationale": "Large working-set snapshot and restore belongs to Runwarden warm-image and snapshot infrastructure.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-snapshot-fanout.bench.ts",
        "upstream_slug": "sandbox-snapshot-fanout",
        "upstream_name": "Sandbox Snapshot Fanout",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-pickup-latency"],
        "rationale": "Cloning many runner instances concurrently from one base snapshot belongs to Runwarden pool fanout.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-pause-resume.bench.ts",
        "upstream_slug": "sandbox-pause-resume",
        "upstream_name": "Sandbox Pause Resume",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-build-warm-cold"],
        "rationale": "Warm-pool pause and resume while preserving state belongs to Runwarden runner lifecycle management.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-criu.bench.ts",
        "upstream_slug": "sandbox-criu",
        "upstream_name": "Sandbox CRIU",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-build-warm-cold"],
        "rationale": "Linux CRIU process checkpoint/restore is a kernel/container runtime capability owned by Runwarden.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-fidelity.bench.ts",
        "upstream_slug": "sandbox-fidelity",
        "upstream_name": "Sandbox Fidelity",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-reliability"],
        "rationale": "Application and file state fidelity across sandbox snapshot/restore belongs to Runwarden container lifecycle.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/sandbox-soak.bench.ts",
        "upstream_slug": "sandbox-soak",
        "upstream_name": "Sandbox Soak",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-reliability"],
        "rationale": "Multi-hour sustained soak availability is tracked continuously by Runwarden passive 24h/72h/7d rollups.",
    },
    {
        "upstream_path": "benchmarks/stealth/sandbox/volumes.bench.ts",
        "upstream_slug": "sandbox-volumes",
        "upstream_name": "Sandbox Volumes",
        "upstream_category": "Sandboxes (Stealth)",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-filesystem-io"],
        "rationale": "Persistent volume mount performance and cross-sandbox data durability belong to Runwarden cache volumes.",
    },
    # --- Storage (Public + Stealth): 5 ---
    {
        "upstream_path": "benchmarks/storage/storage.bench.ts",
        "upstream_slug": "storage-lifecycle",
        "upstream_name": "Storage Lifecycle",
        "upstream_category": "Storage",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-fs-sequential-io", "runner-filesystem-io"],
        "rationale": "Full write -> fsync -> read -> SHA-256 verify -> unlink storage lifecycle measured on local NVMe and Runwarden runner volumes.",
    },
    {
        "upstream_path": "benchmarks/stealth/storage/storage-cold-start.bench.ts",
        "upstream_slug": "storage-cold-start",
        "upstream_name": "Storage Cold First Request",
        "upstream_category": "Storage",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-fs-sequential-io"],
        "rationale": "Cold uncached read latency measured after fsync + POSIX_FADV_DONTNEED page-cache eviction.",
    },
    {
        "upstream_path": "benchmarks/stealth/storage/storage-concurrency.bench.ts",
        "upstream_slug": "storage-concurrency",
        "upstream_name": "Storage Concurrency",
        "upstream_category": "Storage",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-fs-small-files", "inix-compute-concurrent-burst"],
        "rationale": "Concurrent workspace I/O and high-frequency small-file metadata churn measured under parallel execution.",
    },
    {
        "upstream_path": "benchmarks/stealth/storage/storage-range-reads.bench.ts",
        "upstream_slug": "storage-range-reads",
        "upstream_name": "Storage Range Reads",
        "upstream_category": "Storage",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-fs-sequential-io"],
        "rationale": "Four deterministic 64 KiB byte-range reads across a 16 MiB file with SHA-256 digest verification measured per iteration.",
    },
    {
        "upstream_path": "benchmarks/storage/snapshot-fork.bench.ts",
        "upstream_slug": "snapshot-fork",
        "upstream_name": "Storage Snapshot/Fork",
        "upstream_category": "Storage",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-filesystem-io"],
        "rationale": "Copy-on-write bucket/volume snapshot and fork lifecycle belongs to Runwarden cache storage infrastructure.",
    },
    # --- Reliability & Composite: 2 ---
    {
        "upstream_path": "benchmarks/stealth/composite/provider-weekly-composite.bench.ts",
        "upstream_slug": "provider-weekly-composite",
        "upstream_name": "Provider Weekly Composite",
        "upstream_category": "Reliability & Composite",
        "status": "implemented_measured",
        "mapped_suite_ids": ["inix-suite-reliability", "runner-reliability"],
        "rationale": "Cross-suite composite scoring rolled up in iNIX (`inix-suite-reliability`) and continuously over 168h windows in Runwarden (`mo-8nndzl`).",
    },
    {
        "upstream_path": "benchmarks/reliability/sandbox-opencode.bench.ts",
        "upstream_slug": "tensorlake-opencode-reliability",
        "upstream_name": "Sandbox OpenCode Reliability",
        "upstream_category": "Reliability & Composite",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-reliability"],
        "rationale": "Long-running coding-agent reliability inside remote sandboxes maps to Runwarden passive job reliability tracking.",
    },
    # --- Cloud Computer: 1 ---
    {
        "upstream_path": "benchmarks/stealth/cloud-computer/cloud-computer-persistence.bench.ts",
        "upstream_slug": "cloud-computer-persistence",
        "upstream_name": "Cloud Computer Persistence",
        "upstream_category": "Cloud Computer",
        "status": "runwarden_mapped",
        "mapped_suite_ids": ["runner-build-warm-cold"],
        "rationale": "Installed toolchain persistence across idle windows and reattach maps to Runwarden persistent runner/cache lifecycles.",
    },
    # --- Browsers & Web Data: 11 (Explicitly Non-Applicable) ---
    {
        "upstream_path": "benchmarks/browser/browser.bench.ts",
        "upstream_slug": "browser-lifecycle",
        "upstream_name": "Browser Lifecycle",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures third-party remote headless browser CDP provisioning and teardown, not Apple resource compilation or CI runner execution.",
    },
    {
        "upstream_path": "benchmarks/browser/browser-throughput.bench.ts",
        "upstream_slug": "browser-throughput",
        "upstream_name": "Browser Throughput",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures sequential Wikipedia DOM actions/sec inside cloud browser sessions.",
    },
    {
        "upstream_path": "benchmarks/browser/browser-concurrent.bench.ts",
        "upstream_slug": "browser-concurrency-public",
        "upstream_name": "Browser Concurrent (Public Entrypoint)",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: public wrapper for cloud headless browser concurrency sessions.",
    },
    {
        "upstream_path": "benchmarks/stealth/browser/browser-concurrency.bench.ts",
        "upstream_slug": "browser-concurrency",
        "upstream_name": "Browser Concurrency",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures concurrent remote cloud browser fleet capacity.",
    },
    {
        "upstream_path": "benchmarks/stealth/browser/browser-playwright-readiness.bench.ts",
        "upstream_slug": "browser-playwright-readiness",
        "upstream_name": "Playwright-native Browser Readiness",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures managed Playwright browser session provision-to-page-load readiness.",
    },
    {
        "upstream_path": "benchmarks/stealth/browser/browser-playwright-throughput.bench.ts",
        "upstream_slug": "browser-playwright-throughput",
        "upstream_name": "Playwright-native Browser Throughput",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures managed Playwright sequential web navigation actions per second.",
    },
    {
        "upstream_path": "benchmarks/stealth/browser/file-transfer.bench.ts",
        "upstream_slug": "browser-file-transfer",
        "upstream_name": "Browser File Transfer",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures browser upload/download transfers through remote CDP sessions.",
    },
    {
        "upstream_path": "benchmarks/stealth/browser/idle-resume.bench.ts",
        "upstream_slug": "browser-idle-resume",
        "upstream_name": "Browser Idle Resume",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures headless cloud browser idle suspension and reconnection.",
    },
    {
        "upstream_path": "benchmarks/stealth/browser/protected-sites.bench.ts",
        "upstream_slug": "browser-protected-sites",
        "upstream_name": "Browser Protected Sites",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: tests stealth anti-bot evasion against protected third-party websites.",
    },
    {
        "upstream_path": "benchmarks/stealth/browser/session-persistence.bench.ts",
        "upstream_slug": "browser-session-persistence",
        "upstream_name": "Browser Session Persistence",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures browser cookie/localStorage persistence across remote CDP sessions.",
    },
    {
        "upstream_path": "benchmarks/stealth/web-data/web-data-scrape.bench.ts",
        "upstream_slug": "web-data-scrape",
        "upstream_name": "Web Data Scrape",
        "upstream_category": "Browsers & Web Data",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: benchmarks third-party managed URL-to-markdown web scraping APIs.",
    },
    # --- AI Gateway: 5 (Explicitly Non-Applicable) ---
    {
        "upstream_path": "benchmarks/ai-gateway/ai-gateway.bench.ts",
        "upstream_slug": "ai-gateway-latency-anthropic",
        "upstream_name": "AI Gateway Latency — Anthropic",
        "upstream_category": "AI Gateway",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures third-party LLM gateway API token latency to Anthropic models, unrelated to offline deterministic compilers.",
    },
    {
        "upstream_path": "benchmarks/ai-gateway/ai-gateway-openai.bench.ts",
        "upstream_slug": "ai-gateway-latency-openai",
        "upstream_name": "AI Gateway Latency — OpenAI",
        "upstream_category": "AI Gateway",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures third-party LLM gateway API token latency to OpenAI models.",
    },
    {
        "upstream_path": "benchmarks/ai-gateway/ai-gateway-gemini.bench.ts",
        "upstream_slug": "ai-gateway-latency-gemini",
        "upstream_name": "AI Gateway Latency — Gemini",
        "upstream_category": "AI Gateway",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures third-party LLM gateway API token latency to Gemini models.",
    },
    {
        "upstream_path": "benchmarks/ai-gateway/ai-gateway-kimi.bench.ts",
        "upstream_slug": "ai-gateway-latency-kimi",
        "upstream_name": "AI Gateway Latency — Kimi",
        "upstream_category": "AI Gateway",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: measures third-party LLM gateway API token latency to Kimi models.",
    },
    {
        "upstream_path": "benchmarks/ai-gateway/ai-gateway-model-index.bench.ts",
        "upstream_slug": "ai-gateway-model-index",
        "upstream_name": "AI Gateway Model Index",
        "upstream_category": "AI Gateway",
        "status": "non_applicable",
        "mapped_suite_ids": [],
        "rationale": "Out of scope: scrapes third-party LLM gateway model catalogues and per-million-token pricing tables.",
    },
)

FIXTURE_DAE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>'
    '<COLLADA xmlns="http://www.collada.org/2005/11/COLLADASchema" version="1.4.1">'
    '<asset><up_axis>Y_UP</up_axis></asset>'
    '<library_visual_scenes><visual_scene id="Scene" name="Scene"/></library_visual_scenes>'
    '<scene><instance_visual_scene url="#Scene"/></scene></COLLADA>\n'
)

FIXTURE_XCASSETS_ROOT = '{"info":{"author":"xcode","version":1}}\n'
FIXTURE_XCASSETS_COLOR = (
    '{"colors":[{"idiom":"universal","color":{"color-space":"srgb",'
    '"components":{"alpha":"1.0","blue":"0.5","green":"0.5","red":"0.5"}}}],'
    '"info":{"author":"xcode","version":1}}\n'
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def round2(value: float) -> float:
    return math.floor(value * 100.0 + 0.5) / 100.0


def round3(value: float) -> float:
    return round(float(value), 3)


def nearest_rank_percentile(sorted_values: list[float], p: float) -> float:
    """Compute nearest-rank percentile on a non-empty sorted list.

    Matches ComputeSDK `Math.ceil((p / 100) * sorted.length) - 1`.
    """
    if not sorted_values:
        return 0.0
    if p <= 0.0:
        return float(sorted_values[0])
    if p >= 100.0:
        return float(sorted_values[-1])
    idx = math.ceil((p / 100.0) * len(sorted_values)) - 1
    idx = max(0, min(idx, len(sorted_values) - 1))
    return float(sorted_values[idx])


def compute_summary(durations_ms: list[float]) -> dict[str, float]:
    """Compute min, median, p95, p99, max, and mean over successful durations."""
    if not durations_ms:
        return {
            "min_ms": 0.0,
            "median_ms": 0.0,
            "p95_ms": 0.0,
            "p99_ms": 0.0,
            "max_ms": 0.0,
            "mean_ms": 0.0,
        }
    for v in durations_ms:
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v < 0.0:
            raise ValueError(f"Invalid non-finite or negative duration: {v!r}")
    ordered = sorted(float(v) for v in durations_ms)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 0:
        med = (ordered[mid - 1] + ordered[mid]) / 2.0
    else:
        med = ordered[mid]
    return {
        "min_ms": round3(ordered[0]),
        "median_ms": round3(med),
        "p95_ms": round3(nearest_rank_percentile(ordered, 95.0)),
        "p99_ms": round3(nearest_rank_percentile(ordered, 99.0)),
        "max_ms": round3(ordered[-1]),
        "mean_ms": round3(sum(ordered) / n),
    }


def score_latency(value_ms: float, ceiling_ms: float) -> float:
    """Score a latency against a fixed ceiling (0-100, higher is better)."""
    if ceiling_ms <= 0.0 or not math.isfinite(ceiling_ms):
        raise ValueError(f"ceiling_ms must be finite and > 0, got {ceiling_ms!r}")
    if not math.isfinite(value_ms) or value_ms < 0.0:
        raise ValueError(f"value_ms must be finite and >= 0, got {value_ms!r}")
    return max(0.0, 100.0 * (1.0 - value_ms / ceiling_ms))


def compute_composite_score(
    summary: dict[str, float],
    success_rate: float,
    ceiling_ms: float,
    weights: dict[str, float] | None = None,
) -> float:
    """Compute ComputeSDK composite score (0-100, higher is better).

    Formula:
      score(v) = max(0.0, 100.0 * (1.0 - v / ceiling_ms))
      timing_score = w_median * score(median_ms) + w_p95 * score(p95_ms) + w_p99 * score(p99_ms)
      composite_score = round(timing_score * success_rate * 100.0) / 100.0
    """
    w = weights or SCORING_WEIGHTS
    if not (0.0 <= success_rate <= 1.0) or not math.isfinite(success_rate):
        raise ValueError(f"success_rate must be in [0.0, 1.0], got {success_rate!r}")
    if success_rate == 0.0:
        return 0.0
    timing_score = (
        w["median"] * score_latency(summary["median_ms"], ceiling_ms)
        + w["p95"] * score_latency(summary["p95_ms"], ceiling_ms)
        + w["p99"] * score_latency(summary["p99_ms"], ceiling_ms)
    )
    return round(timing_score * success_rate * 100.0) / 100.0


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _dir_sha256(root: str) -> str:
    if not os.path.isdir(root):
        raise FileNotFoundError(f"Expected output directory does not exist: {root}")
    rels: list[str] = []
    for dirpath, _, filenames in os.walk(root):
        for fn in filenames:
            rels.append(os.path.relpath(os.path.join(dirpath, fn), root).replace(os.sep, "/"))
    if not rels:
        raise ValueError(f"Output directory is empty: {root}")
    rels.sort()
    h = hashlib.sha256()
    for rel in rels:
        h.update(rel.encode("utf-8"))
        h.update(b"\x00")
        with open(os.path.join(root, rel), "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
    return h.hexdigest()


def _normalize_scn_source_url(s: str) -> str:
    if s.startswith("file://") and s.lower().endswith(".dae"):
        idx = s.rfind("/")
        if idx >= 0 and idx + 1 < len(s):
            return "file:///" + s[idx + 1:]
    return s


def _encode_canonical_scn_value(out: bytearray, value: object) -> None:
    if isinstance(value, bool):
        out.append(ord("B"))
        out.append(1 if value else 0)
        return
    if isinstance(value, int):
        out.append(ord("I"))
        out.extend(struct.pack(">Q", value & 0xFFFFFFFFFFFFFFFF))
        return
    if isinstance(value, float):
        if value == 0.0:
            value = 0.0
        out.append(ord("F"))
        out.extend(struct.pack(">d", value))
        return
    if isinstance(value, str):
        norm = _normalize_scn_source_url(value).encode("utf-8")
        out.append(ord("S"))
        out.extend(struct.pack(">Q", len(norm)))
        out.extend(norm)
        return
    if isinstance(value, (bytes, bytearray)):
        raw = bytes(value)
        if len(raw) >= 8 and raw[:8] == b"bplist00":
            try:
                nested = plistlib.loads(raw)
            except Exception:
                nested = None
            if nested is not None:
                out.append(ord("P"))
                _encode_canonical_scn_value(out, nested)
                return
        out.append(ord("D"))
        out.extend(struct.pack(">Q", len(raw)))
        out.extend(raw)
        return
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        secs = (dt - APPLE_EPOCH).total_seconds()
        if secs == 0.0:
            secs = 0.0
        out.append(ord("T"))
        out.extend(struct.pack(">d", secs))
        return
    if isinstance(value, plistlib.UID):
        _encode_canonical_scn_value(out, {"CF$UID": int(value.data)})
        return
    if isinstance(value, list):
        out.append(ord("A"))
        out.extend(struct.pack(">Q", len(value)))
        for elem in value:
            _encode_canonical_scn_value(out, elem)
        return
    if isinstance(value, dict):
        for k in value:
            if not isinstance(k, str):
                raise TypeError(f"Canonical SCN dict key must be str, got {type(k).__name__}")
        keys = sorted(value.keys(), key=lambda k: k.encode("utf-8"))
        out.append(ord("M"))
        out.extend(struct.pack(">Q", len(keys)))
        for k in keys:
            kbytes = k.encode("utf-8")
            out.append(ord("K"))
            out.extend(struct.pack(">Q", len(kbytes)))
            out.extend(kbytes)
            _encode_canonical_scn_value(out, value[k])
        return
    raise TypeError(f"Unsupported value type in canonical SCN encoder: {type(value).__name__}")


def canonical_scn_sha256(path: str) -> str:
    with open(path, "rb") as fh:
        raw = fh.read()
    root = plistlib.loads(raw)
    out = bytearray(b"INIXSCN1")
    _encode_canonical_scn_value(out, root)
    return hashlib.sha256(bytes(out)).hexdigest()


def _fsync_path(path: str) -> None:
    """Flush dirty pages for a file or directory tree before cold eviction."""
    if not path:
        return
    if os.path.isdir(path):
        for dirpath, _, filenames in os.walk(path):
            for fn in filenames:
                _fsync_path(os.path.join(dirpath, fn))
        return
    if os.path.isfile(path):
        try:
            fd = os.open(path, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass


def _advise_dontneed(paths: list[str]) -> dict[str, Any]:
    """Issue best-effort POSIX_FADV_DONTNEED page-cache advice before a cold run.

    Never requires root. Returns actual counts of files advised vs failed so
    provenance records whether eviction advice succeeded. The Python interpreter
    binary and standard library are intentionally not evicted.
    """
    supported = hasattr(os, "posix_fadvise") and hasattr(os, "POSIX_FADV_DONTNEED")
    advised = 0
    failed = 0
    if not supported:
        return {"supported": False, "advised_files": 0, "failed_files": 0}
    for path in paths:
        if not path:
            continue
        if os.path.isdir(path):
            for dirpath, _, filenames in os.walk(path):
                for fn in filenames:
                    full = os.path.join(dirpath, fn)
                    try:
                        fd = os.open(full, os.O_RDONLY)
                        try:
                            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                            advised += 1
                        finally:
                            os.close(fd)
                    except OSError:
                        failed += 1
        elif os.path.isfile(path):
            try:
                fd = os.open(path, os.O_RDONLY)
                try:
                    os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                    advised += 1
                finally:
                    os.close(fd)
            except OSError:
                failed += 1
    return {"supported": True, "advised_files": advised, "failed_files": failed}


def _sanitize_error_text(text: str, *, tmp_root: str | None = None, repo_root: str = REPO_ROOT) -> str:
    """Replace local temporary and repository paths with neutral placeholders."""
    cleaned = str(text)
    replacements: list[tuple[str, str]] = []
    if tmp_root:
        replacements.append((os.path.abspath(tmp_root), "<tmp>"))
        if tmp_root != os.path.abspath(tmp_root):
            replacements.append((tmp_root, "<tmp>"))
    if repo_root:
        replacements.append((os.path.abspath(repo_root), "<repo>"))
        if repo_root != os.path.abspath(repo_root):
            replacements.append((repo_root, "<repo>"))
    for prefix, token in sorted(replacements, key=lambda kv: len(kv[0]), reverse=True):
        if prefix:
            cleaned = cleaned.replace(prefix, token)
    return cleaned


def _prepare_fixture_xcassets(dest_dir: str) -> str:
    colors_dir = os.path.join(dest_dir, "Colors.colorset")
    os.makedirs(colors_dir, exist_ok=True)
    root_json = os.path.join(dest_dir, "Contents.json")
    color_json = os.path.join(colors_dir, "Contents.json")
    with open(root_json, "w", encoding="utf-8") as fh:
        fh.write(FIXTURE_XCASSETS_ROOT)
        fh.flush()
        os.fsync(fh.fileno())
    with open(color_json, "w", encoding="utf-8") as fh:
        fh.write(FIXTURE_XCASSETS_COLOR)
        fh.flush()
        os.fsync(fh.fileno())
    return dest_dir


def _prepare_fixture_dae(dest_path: str) -> str:
    with open(dest_path, "w", encoding="utf-8") as fh:
        fh.write(FIXTURE_DAE_XML)
        fh.flush()
        os.fsync(fh.fileno())
    return dest_path


def _deterministic_bytes(size: int, seed_label: bytes) -> bytes:
    """Generate a deterministic byte buffer of exact length `size` using SHA-256 blocks."""
    seed = hashlib.sha256(seed_label).digest()
    # Expand a 64 KiB pseudo-random block deterministically and tile to requested length.
    chunks: list[bytes] = []
    cur = seed
    for _ in range(2048):  # 2048 * 32 = 65536 bytes
        cur = hashlib.sha256(cur).digest()
        chunks.append(cur)
    block = b"".join(chunks)
    reps = (size + len(block) - 1) // len(block)
    return (block * reps)[:size]


def _load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _git_head_sha() -> str:
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=REPO_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        if proc.returncode == 0:
            sha = proc.stdout.decode("utf-8", errors="replace").strip()
            if re.fullmatch(r"[0-9a-f]{40}", sha):
                return sha
    except Exception:
        pass
    return "0" * 40


def _git_is_dirty() -> bool | None:
    """Return True if the git working tree has uncommitted changes, False if clean, None if unknown."""
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=REPO_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        if proc.returncode == 0:
            return bool(proc.stdout.decode("utf-8", errors="replace").strip())
    except Exception:
        pass
    return None


def _detect_ram_gib() -> float:
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return round(kb / (1024.0 * 1024.0), 1)
    except OSError:
        pass
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        phys_pages = os.sysconf("SC_PHYS_PAGES")
        if page_size > 0 and phys_pages > 0:
            return round((page_size * phys_pages) / (1024.0 ** 3), 1)
    except (AttributeError, ValueError, OSError):
        pass
    return 0.0


def _detect_cpu_model() -> str:
    try:
        with open("/proc/cpuinfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.lower().startswith("model name"):
                    parts = line.split(":", 1)
                    if len(parts) == 2 and parts[1].strip():
                        return parts[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _detect_go_version() -> str:
    try:
        proc = subprocess.run(["go", "version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10)
        if proc.returncode == 0:
            return proc.stdout.decode("utf-8", errors="replace").strip()
    except Exception:
        pass
    return "unknown"


def _collect_python_modules(directory: str) -> list[str]:
    """Return sorted .py module paths directly under a helper directory."""
    if not os.path.isdir(directory):
        return []
    return sorted(
        os.path.join(directory, name)
        for name in os.listdir(directory)
        if name.endswith(".py") and os.path.isfile(os.path.join(directory, name))
    )


def collect_environment(*, inix_bin_external: bool = False, git_dirty: bool | None = None) -> dict[str, Any]:
    arch = platform.machine().lower()
    if arch == "aarch64":
        arch = "arm64"
    cpu_model = _detect_cpu_model()
    py_ver = platform.python_version()
    go_ver = _detect_go_version()
    bin_src = "external(--inix-bin)" if inix_bin_external else "built_from_head"
    dirty_str = "unknown" if git_dirty is None else ("true" if git_dirty else "false")
    return {
        "os": f"{platform.system()} {platform.release()}",
        "arch": arch,
        "cpu_cores": os.cpu_count() or 1,
        "ram_gib": _detect_ram_gib(),
        "notes": (
            f"CPU: {cpu_model}; Python {py_ver}; {go_ver}; "
            f"inix_bin_source={bin_src}; git_dirty={dirty_str}; "
            f"best-effort unprivileged POSIX_FADV_DONTNEED cold page-cache advice "
            f"(Python interpreter and stdlib are not evicted)"
        ),
    }


def _build_or_find_inix(inix_bin: str | None, tmp_dir: str) -> str:
    if inix_bin:
        resolved = os.path.abspath(inix_bin)
        if not (os.path.isfile(resolved) and os.access(resolved, os.X_OK)):
            raise FileNotFoundError(f"--inix-bin is not an executable file: {resolved}")
        _fsync_path(resolved)
        return resolved
    out_bin = os.path.join(tmp_dir, "inix")
    try:
        proc = subprocess.run(
            ["go", "build", "-o", out_bin, "."],
            cwd=REPO_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=BUILD_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"go build timed out after {BUILD_TIMEOUT_SECONDS}s") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"go build failed (exit {proc.returncode}): {err}")
    _fsync_path(out_bin)
    return out_bin


def build_result_entry(
    *,
    provider: str,
    mode: str,
    warmth: str,
    iterations: list[dict[str, Any]],
    ceiling_ms: float,
    capabilities: dict[str, Any] | None = None,
    skipped: bool = False,
    skip_reason: str | None = None,
) -> dict[str, Any]:
    """Assemble one `dynacom.benchmark.v1` results[] item from raw iterations."""
    sample_count = len(iterations)
    ok_durations = [
        float(it["duration_ms"])
        for it in iterations
        if it.get("error") is None and it.get("duration_ms") is not None
    ]
    success_count = len(ok_durations)
    success_rate = round(success_count / sample_count, 6) if sample_count > 0 else 0.0
    summary = compute_summary(ok_durations)
    composite_score = 0.0 if (skipped or success_rate == 0.0) else compute_composite_score(
        summary, success_rate, ceiling_ms
    )

    phase_buckets: dict[str, list[float]] = {}
    for it in iterations:
        if it.get("error") is not None:
            continue
        for k, v in (it.get("phases_ms") or {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v):
                phase_buckets.setdefault(k, []).append(float(v))
    phases: dict[str, float] = {
        k: round3(float(statistics.median(vals)))
        for k, vals in sorted(phase_buckets.items())
        if vals
    }

    return {
        "provider": provider,
        "mode": mode,
        "warmth": warmth,
        "sample_count": sample_count,
        "success_count": success_count,
        "success_rate": success_rate,
        "composite_score": composite_score,
        "summary": summary,
        "phases": phases,
        "capabilities": capabilities or {},
        "iterations": iterations,
        "skipped": skipped,
        "skip_reason": skip_reason,
    }


def build_mac_baseline_result(
    *,
    tool: str,
    mac_ms: float,
    mac_sha256: str,
    parity_kind: str,
    ceiling_ms: float,
    baseline_host: dict[str, Any],
) -> dict[str, Any]:
    """Represent the checked-in Apple M3 Max Xcode 27.3 baseline as a results[] entry."""
    summary = {
        "min_ms": round3(mac_ms),
        "median_ms": round3(mac_ms),
        "p95_ms": round3(mac_ms),
        "p99_ms": round3(mac_ms),
        "max_ms": round3(mac_ms),
        "mean_ms": round3(mac_ms),
    }
    composite_score = compute_composite_score(summary, 1.0, ceiling_ms)
    parity_scope = (
        "canonical-content match on the empty-scene fixture (INIXSCN1), not raw .scn bytes"
        if tool == "scntool"
        else "byte-for-byte"
    )
    timing_note = (
        "3-run warm median from checked-in Apple M3 Max Xcode 27.3 hardware baseline "
        "(includes xcrun invocation overhead). Only the median was recorded, so min, max, mean, "
        "p95, and p99 carry no tail-spread data and composite_score is median-only."
    )
    if tool == "actool":
        timing_note += " Mac actool also writes a partial Info.plist whereas Linux actool does not."
    return {
        "provider": "apple-m3max-xcode27.3",
        "mode": "sequential",
        "warmth": "warm",
        "sample_count": 3,
        "success_count": 3,
        "success_rate": 1.0,
        "composite_score": composite_score,
        "summary": summary,
        "phases": {"compile_ms": round3(mac_ms)},
        "capabilities": {
            "tool": tool,
            "baseline_reference": True,
            "median_only_baseline": True,
            "includes_partial_info_plist": tool == "actool",
            "parity_mode": parity_kind,
            "parity_scope": parity_scope,
            "expected_sha256": mac_sha256,
            "hardware": baseline_host.get("hardware", "Apple M3 Max"),
            "os": baseline_host.get("os", "macOS 27.3.1"),
            "xcode": baseline_host.get("xcode", XCODE_VERSION),
            "captured_at": "2027-01-01T00:00:00Z",
            "source": "apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json",
            "timing_note": timing_note,
        },
        "iterations": [],
        "skipped": False,
        "skip_reason": None,
    }


def build_github_ci_baseline_result(
    *,
    tool: str,
    ci_ms: float,
    mac_ms: float,
    expected_sha256: str,
    parity_kind: str,
    ceiling_ms: float,
) -> dict[str, Any]:
    """Represent the verified live GitHub-Hosted ubuntu-latest CI run 53188468551 timing."""
    summary = {
        "min_ms": round3(ci_ms),
        "median_ms": round3(ci_ms),
        "p95_ms": round3(ci_ms),
        "p99_ms": round3(ci_ms),
        "max_ms": round3(ci_ms),
        "mean_ms": round3(ci_ms),
    }
    composite_score = compute_composite_score(summary, 1.0, ceiling_ms)
    parity_scope = (
        "canonical-content match on the empty-scene fixture (INIXSCN1), not raw .scn bytes"
        if tool == "scntool"
        else "byte-for-byte"
    )
    return {
        "provider": GITHUB_CI_RUN_53188468551["provider"],
        "mode": "sequential",
        "warmth": "warm",
        "sample_count": int(GITHUB_CI_RUN_53188468551["samples"]),
        "success_count": int(GITHUB_CI_RUN_53188468551["samples"]),
        "success_rate": 1.0,
        "composite_score": composite_score,
        "summary": summary,
        "phases": {"compile_ms": round3(ci_ms)},
        "capabilities": {
            "tool": tool,
            "baseline_reference": True,
            "median_only_baseline": True,
            "parity_mode": parity_kind,
            "parity_scope": parity_scope,
            "expected_sha256": expected_sha256,
            "baseline_mac_ms": round3(mac_ms),
            "speedup_vs_m3max": round2(mac_ms / ci_ms) if ci_ms > 0 else None,
            "captured_at": GITHUB_CI_RUN_53188468551["captured_at"],
            "ci_run_id": GITHUB_CI_RUN_53188468551["run_id"],
            "ci_job_id": GITHUB_CI_RUN_53188468551["job_id"],
            "ci_commit_sha": GITHUB_CI_RUN_53188468551["commit_sha"],
            "source_url": GITHUB_CI_RUN_53188468551["source_url"],
            "timing_note": GITHUB_CI_RUN_53188468551["disclosure"],
        },
        "iterations": [],
        "skipped": False,
        "skip_reason": None,
    }


def _execute_iteration(
    index: int,
    cmd: list[str],
    env: dict[str, str] | None,
    verify_fn: Callable[[], tuple[bool, str | None, str | None]],
    *,
    tmp_root: str | None = None,
    timeout_s: int = COMPILER_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Run one timed command iteration plus deterministic output verification."""
    ts = _utc_now_iso()
    t0 = time.perf_counter_ns()
    try:
        proc = subprocess.run(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        t1 = time.perf_counter_ns()
        return {
            "index": index,
            "duration_ms": round3((t1 - t0) / 1_000_000.0),
            "phases_ms": {"compile_ms": round3((t1 - t0) / 1_000_000.0)},
            "error": f"timeout after {timeout_s}s",
            "timestamp_utc": ts,
        }
    except OSError as exc:
        t1 = time.perf_counter_ns()
        return {
            "index": index,
            "duration_ms": round3((t1 - t0) / 1_000_000.0),
            "phases_ms": {"compile_ms": round3((t1 - t0) / 1_000_000.0)},
            "error": _sanitize_error_text(f"exec error: {exc}", tmp_root=tmp_root),
            "timestamp_utc": ts,
        }
    t1 = time.perf_counter_ns()
    compile_ms = (t1 - t0) / 1_000_000.0

    if proc.returncode != 0:
        err_txt = _sanitize_error_text(
            proc.stderr.decode("utf-8", errors="replace").strip(),
            tmp_root=tmp_root,
        )
        return {
            "index": index,
            "duration_ms": round3(compile_ms),
            "phases_ms": {"compile_ms": round3(compile_ms)},
            "error": f"exit {proc.returncode}: {err_txt[:240]}",
            "timestamp_utc": ts,
        }

    v0 = time.perf_counter_ns()
    ok, digest, err_msg = verify_fn()
    v1 = time.perf_counter_ns()
    verify_ms = (v1 - v0) / 1_000_000.0

    sanitized_err = None if ok else _sanitize_error_text(err_msg or "verification failed", tmp_root=tmp_root)
    entry: dict[str, Any] = {
        "index": index,
        "duration_ms": round3(compile_ms),
        "phases_ms": {
            "compile_ms": round3(compile_ms),
            "verify_ms": round3(verify_ms),
        },
        "error": sanitized_err,
        "timestamp_utc": ts,
    }
    if digest:
        entry["sha256"] = digest
    return entry


def _run_cold_and_warm_compiler(
    *,
    tool: str,
    provider: str,
    parity_kind: str,
    expected_sha: str,
    cmd_builder: Callable[[str], tuple[list[str], dict[str, str] | None]],
    hash_fn: Callable[[str], str],
    evict_paths: list[str],
    work_root: str,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
    mac_ms: float,
    ceiling_ms: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run N cold iterations (with best-effort page-cache advice) and N warm iterations."""
    parity_scope = (
        "canonical-content match on the empty-scene fixture (INIXSCN1), not raw .scn bytes"
        if tool == "scntool"
        else "byte-for-byte"
    )
    evict_supported = True
    evict_advised_total = 0
    evict_failed_total = 0

    cold_iterations: list[dict[str, Any]] = []
    for idx in range(samples_cold):
        run_dir = os.path.join(work_root, f"{tool}-cold-{idx}")
        os.makedirs(run_dir, exist_ok=True)
        ev = _advise_dontneed(evict_paths)
        evict_supported = evict_supported and bool(ev["supported"])
        evict_advised_total += int(ev["advised_files"])
        evict_failed_total += int(ev["failed_files"])

        cmd, env = cmd_builder(run_dir)
        if provider == "inix-linux-python":
            empty_pycache = os.path.join(run_dir, "_empty_pycache")
            os.makedirs(empty_pycache, exist_ok=True)
            cmd = [cmd[0], "-B", "-X", f"pycache_prefix={empty_pycache}", *cmd[1:]]

        def _verify_cold(d: str = run_dir) -> tuple[bool, str | None, str | None]:
            try:
                digest = hash_fn(d)
            except Exception as exc:
                return False, None, _sanitize_error_text(f"hash failed: {exc}", tmp_root=work_root)
            if digest != expected_sha:
                return False, digest, f"sha256 mismatch: got {digest}, expected {expected_sha}"
            return True, digest, None

        cold_iterations.append(_execute_iteration(idx, cmd, env, _verify_cold, tmp_root=work_root))

    warmups_failed = 0
    for w_idx in range(warmups):
        w_dir = os.path.join(work_root, f"{tool}-warmup-{w_idx}")
        os.makedirs(w_dir, exist_ok=True)
        cmd, env = cmd_builder(w_dir)
        try:
            proc = subprocess.run(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=COMPILER_TIMEOUT_SECONDS,
            )
            if proc.returncode != 0:
                warmups_failed += 1
        except (subprocess.TimeoutExpired, OSError):
            warmups_failed += 1

    warm_iterations: list[dict[str, Any]] = []
    for idx in range(samples_warm):
        run_dir = os.path.join(work_root, f"{tool}-warm-{idx}")
        os.makedirs(run_dir, exist_ok=True)
        cmd, env = cmd_builder(run_dir)

        def _verify_warm(d: str = run_dir) -> tuple[bool, str | None, str | None]:
            try:
                digest = hash_fn(d)
            except Exception as exc:
                return False, None, _sanitize_error_text(f"hash failed: {exc}", tmp_root=work_root)
            if digest != expected_sha:
                return False, digest, f"sha256 mismatch: got {digest}, expected {expected_sha}"
            return True, digest, None

        warm_iterations.append(_execute_iteration(idx, cmd, env, _verify_warm, tmp_root=work_root))

    eviction_desc = (
        "best-effort posix_fadvise(POSIX_FADV_DONTNEED) on fsynced scripts, helper modules, and fixtures "
        "+ python3 -B -X pycache_prefix=<empty-dir> (Python interpreter and stdlib are not evicted)"
        if provider == "inix-linux-python"
        else "best-effort posix_fadvise(POSIX_FADV_DONTNEED) on fsynced binary and fixture files"
    )
    eviction_result = {
        "supported": evict_supported,
        "advised_files_total": evict_advised_total,
        "failed_files_total": evict_failed_total,
        "all_succeeded": evict_supported and evict_advised_total > 0 and evict_failed_total == 0,
    }

    cold_res = build_result_entry(
        provider=provider,
        mode="sequential",
        warmth="cold",
        iterations=cold_iterations,
        ceiling_ms=ceiling_ms,
        capabilities={
            "tool": tool,
            "parity_mode": parity_kind,
            "parity_scope": parity_scope,
            "expected_sha256": expected_sha,
            "all_runs_sha256_verified": all(it["error"] is None for it in cold_iterations),
            "eviction": eviction_desc,
            "eviction_result": eviction_result,
            "baseline_mac_ms": round3(mac_ms),
            "speedup_vs_m3max": None,
        },
    )
    if cold_res["summary"]["median_ms"] > 0:
        cold_res["capabilities"]["speedup_vs_m3max"] = round2(mac_ms / cold_res["summary"]["median_ms"])

    warm_res = build_result_entry(
        provider=provider,
        mode="sequential",
        warmth="warm",
        iterations=warm_iterations,
        ceiling_ms=ceiling_ms,
        capabilities={
            "tool": tool,
            "parity_mode": parity_kind,
            "parity_scope": parity_scope,
            "expected_sha256": expected_sha,
            "all_runs_sha256_verified": all(it["error"] is None for it in warm_iterations),
            "warmups_discarded": warmups,
            "warmups_failed": warmups_failed,
            "baseline_mac_ms": round3(mac_ms),
            "speedup_vs_m3max": None,
        },
    )
    if warm_res["summary"]["median_ms"] > 0:
        warm_res["capabilities"]["speedup_vs_m3max"] = round2(mac_ms / warm_res["summary"]["median_ms"])

    return cold_res, warm_res


def _run_cold_and_warm_cli(
    *,
    workload_id: str,
    cmd: list[str],
    expected_substring: str,
    evict_paths: list[str],
    work_root: str,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
    ceiling_ms: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    def _run_one(index: int) -> dict[str, Any]:
        ts = _utc_now_iso()
        t0 = time.perf_counter_ns()
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=COMPILER_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            t1 = time.perf_counter_ns()
            return {
                "index": index,
                "duration_ms": round3((t1 - t0) / 1_000_000.0),
                "phases_ms": {"exec_ms": round3((t1 - t0) / 1_000_000.0)},
                "error": _sanitize_error_text(str(exc), tmp_root=work_root),
                "timestamp_utc": ts,
            }
        t1 = time.perf_counter_ns()
        elapsed_ms = (t1 - t0) / 1_000_000.0
        out = proc.stdout.decode("utf-8", errors="replace")
        err = None
        if proc.returncode != 0:
            err = f"exit {proc.returncode}"
        elif expected_substring not in out:
            err = f"stdout missing expected token {expected_substring!r}"
        return {
            "index": index,
            "duration_ms": round3(elapsed_ms),
            "phases_ms": {"exec_ms": round3(elapsed_ms)},
            "error": err,
            "timestamp_utc": ts,
        }

    evict_supported = True
    evict_advised_total = 0
    evict_failed_total = 0
    cold_iterations: list[dict[str, Any]] = []
    for idx in range(samples_cold):
        ev = _advise_dontneed(evict_paths)
        evict_supported = evict_supported and bool(ev["supported"])
        evict_advised_total += int(ev["advised_files"])
        evict_failed_total += int(ev["failed_files"])
        cold_iterations.append(_run_one(idx))

    warmups_failed = 0
    for _ in range(warmups):
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=COMPILER_TIMEOUT_SECONDS,
            )
            if proc.returncode != 0:
                warmups_failed += 1
        except (subprocess.TimeoutExpired, OSError):
            warmups_failed += 1

    warm_iterations: list[dict[str, Any]] = []
    for idx in range(samples_warm):
        warm_iterations.append(_run_one(idx))

    cold_res = build_result_entry(
        provider="inix-linux-go",
        mode="sequential",
        warmth="cold",
        iterations=cold_iterations,
        ceiling_ms=ceiling_ms,
        capabilities={
            "workload": workload_id,
            "eviction": "best-effort posix_fadvise(POSIX_FADV_DONTNEED) on fsynced binary",
            "eviction_result": {
                "supported": evict_supported,
                "advised_files_total": evict_advised_total,
                "failed_files_total": evict_failed_total,
                "all_succeeded": evict_supported and evict_advised_total > 0 and evict_failed_total == 0,
            },
        },
    )
    warm_res = build_result_entry(
        provider="inix-linux-go",
        mode="sequential",
        warmth="warm",
        iterations=warm_iterations,
        ceiling_ms=ceiling_ms,
        capabilities={
            "workload": workload_id,
            "warmups_discarded": warmups,
            "warmups_failed": warmups_failed,
        },
    )
    return cold_res, warm_res


def _run_fs_sequential_io_suite(
    *,
    work_root: str,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
    ceiling_ms: float,
    payload_bytes: int = FS_SEQ_PAYLOAD_BYTES,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Measure sequential write, fsync, cold/warm read, deterministic range reads, and unlink."""
    payload = _deterministic_bytes(payload_bytes, b"inix-fs-sequential-io-v1")
    expected_full_sha = hashlib.sha256(payload).hexdigest()
    range_specs = [
        (off, min(FS_RANGE_LEN, payload_bytes - off), hashlib.sha256(payload[off : off + FS_RANGE_LEN]).hexdigest())
        for off in FS_RANGE_OFFSETS
        if off < payload_bytes
    ]

    evict_supported = True
    evict_advised_total = 0
    evict_failed_total = 0

    def _run_one(index: int, *, cold: bool, tag: str) -> dict[str, Any]:
        nonlocal evict_supported, evict_advised_total, evict_failed_total
        ts = _utc_now_iso()
        path = os.path.join(work_root, f"seq-io-{tag}-{index}.bin")
        err: str | None = None
        digest: str | None = None

        t_start = time.perf_counter_ns()
        try:
            # Phase 1: Sequential write (+ fsync for cold durability)
            w0 = time.perf_counter_ns()
            with open(path, "wb") as fh:
                fh.write(payload)
                fh.flush()
                if cold:
                    os.fsync(fh.fileno())
            w1 = time.perf_counter_ns()

            # Cold cache eviction before reading back
            if cold:
                ev = _advise_dontneed([path])
                evict_supported = evict_supported and bool(ev["supported"])
                evict_advised_total += int(ev["advised_files"])
                evict_failed_total += int(ev["failed_files"])

            # Phase 2: Full sequential read + SHA-256 verification
            r0 = time.perf_counter_ns()
            h = hashlib.sha256()
            read_bytes = 0
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(262144), b""):
                    read_bytes += len(chunk)
                    h.update(chunk)
            r1 = time.perf_counter_ns()
            digest = h.hexdigest()

            # Phase 3: Deterministic byte-range reads (storage-range-reads alignment)
            rr0 = time.perf_counter_ns()
            with open(path, "rb") as fh:
                for off, length, exp_range_sha in range_specs:
                    fh.seek(off)
                    seg = fh.read(length)
                    if hashlib.sha256(seg).hexdigest() != exp_range_sha:
                        err = f"range read digest mismatch at offset {off}"
                        break
            rr1 = time.perf_counter_ns()

            # Phase 4: Unlink
            u0 = time.perf_counter_ns()
            os.unlink(path)
            u1 = time.perf_counter_ns()

            if err is None and (read_bytes != payload_bytes or digest != expected_full_sha):
                err = f"sequential read mismatch: bytes={read_bytes}, sha={digest}"
        except Exception as exc:
            t_end = time.perf_counter_ns()
            if os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError:
                    pass
            return {
                "index": index,
                "duration_ms": round3((t_end - t_start) / 1_000_000.0),
                "phases_ms": {"total_ms": round3((t_end - t_start) / 1_000_000.0)},
                "error": _sanitize_error_text(str(exc), tmp_root=work_root),
                "timestamp_utc": ts,
            }

        write_ms = (w1 - w0) / 1_000_000.0
        read_ms = (r1 - r0) / 1_000_000.0
        range_ms = (rr1 - rr0) / 1_000_000.0
        unlink_ms = (u1 - u0) / 1_000_000.0
        total_ms = write_ms + read_ms + range_ms + unlink_ms

        entry: dict[str, Any] = {
            "index": index,
            "duration_ms": round3(total_ms),
            "phases_ms": {
                "write_ms": round3(write_ms),
                "read_ms": round3(read_ms),
                "range_read_ms": round3(range_ms),
                "unlink_ms": round3(unlink_ms),
            },
            "error": err,
            "timestamp_utc": ts,
        }
        if digest:
            entry["sha256"] = digest
        return entry

    cold_iters = [_run_one(i, cold=True, tag="cold") for i in range(samples_cold)]

    warmups_failed = 0
    for w in range(warmups):
        res_w = _run_one(w, cold=False, tag="warmup")
        if res_w["error"] is not None:
            warmups_failed += 1

    warm_iters = [_run_one(i, cold=False, tag="warm") for i in range(samples_warm)]

    mib = payload_bytes / (1024.0 * 1024.0)

    def _throughput_caps(res: dict[str, Any]) -> dict[str, Any]:
        p = res["phases"]
        w_ms = p.get("write_ms", 0.0)
        r_ms = p.get("read_ms", 0.0)
        tot_ms = res["summary"]["median_ms"]
        return {
            "workload": "fs-sequential-io",
            "payload_mib": round2(mib),
            "range_read_count": len(range_specs),
            "range_read_kib": FS_RANGE_LEN // 1024,
            "expected_sha256": expected_full_sha,
            "all_runs_sha256_verified": all(it["error"] is None for it in res["iterations"]),
            "write_mb_s": round2(mib / (w_ms / 1000.0)) if w_ms > 0 else 0.0,
            "read_mb_s": round2(mib / (r_ms / 1000.0)) if r_ms > 0 else 0.0,
            "combined_mb_s": round2((2.0 * mib) / (tot_ms / 1000.0)) if tot_ms > 0 else 0.0,
        }

    cold_res = build_result_entry(
        provider="inix-linux-fs",
        mode="sequential",
        warmth="cold",
        iterations=cold_iters,
        ceiling_ms=ceiling_ms,
    )
    cold_res["capabilities"] = {
        **_throughput_caps(cold_res),
        "eviction": "fsync + best-effort posix_fadvise(POSIX_FADV_DONTNEED) before sequential and range reads",
        "eviction_result": {
            "supported": evict_supported,
            "advised_files_total": evict_advised_total,
            "failed_files_total": evict_failed_total,
            "all_succeeded": evict_supported and evict_advised_total > 0 and evict_failed_total == 0,
        },
    }

    warm_res = build_result_entry(
        provider="inix-linux-fs",
        mode="sequential",
        warmth="warm",
        iterations=warm_iters,
        ceiling_ms=ceiling_ms,
    )
    warm_res["capabilities"] = {
        **_throughput_caps(warm_res),
        "warmups_discarded": warmups,
        "warmups_failed": warmups_failed,
    }
    return cold_res, warm_res


def _run_fs_small_files_suite(
    *,
    work_root: str,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
    ceiling_ms: float,
    file_count: int = FS_SMALL_FILE_COUNT,
    file_bytes: int = FS_SMALL_FILE_BYTES,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Measure small-file create, stat, read, and unlink metadata churn (cold vs warm)."""
    chunk = _deterministic_bytes(file_bytes, b"inix-fs-small-file-v1")
    expected_sha = hashlib.sha256(chunk).hexdigest()

    evict_supported = True
    evict_advised_total = 0
    evict_failed_total = 0

    def _run_one(index: int, *, cold: bool, tag: str) -> dict[str, Any]:
        nonlocal evict_supported, evict_advised_total, evict_failed_total
        ts = _utc_now_iso()
        sub = os.path.join(work_root, f"small-files-{tag}-{index}")
        os.makedirs(sub, exist_ok=True)
        paths = [os.path.join(sub, f"f-{i:04d}.dat") for i in range(file_count)]
        err: str | None = None

        t_start = time.perf_counter_ns()
        try:
            c0 = time.perf_counter_ns()
            for p in paths:
                with open(p, "wb") as fh:
                    fh.write(chunk)
                    if cold:
                        fh.flush()
                        os.fsync(fh.fileno())
            c1 = time.perf_counter_ns()

            if cold:
                ev = _advise_dontneed(paths)
                evict_supported = evict_supported and bool(ev["supported"])
                evict_advised_total += int(ev["advised_files"])
                evict_failed_total += int(ev["failed_files"])

            s0 = time.perf_counter_ns()
            total_size = 0
            for p in paths:
                total_size += os.stat(p).st_size
            s1 = time.perf_counter_ns()

            r0 = time.perf_counter_ns()
            for i, p in enumerate(paths):
                with open(p, "rb") as fh:
                    data = fh.read()
                if len(data) != file_bytes:
                    err = f"short read on file {i}: {len(data)} != {file_bytes}"
                    break
                if i == 0 and hashlib.sha256(data).hexdigest() != expected_sha:
                    err = "small-file content sha256 mismatch"
                    break
            r1 = time.perf_counter_ns()

            u0 = time.perf_counter_ns()
            for p in paths:
                os.unlink(p)
            os.rmdir(sub)
            u1 = time.perf_counter_ns()

            if err is None and total_size != file_count * file_bytes:
                err = f"stat total_size mismatch: {total_size} != {file_count * file_bytes}"
        except Exception as exc:
            t_end = time.perf_counter_ns()
            return {
                "index": index,
                "duration_ms": round3((t_end - t_start) / 1_000_000.0),
                "phases_ms": {"total_ms": round3((t_end - t_start) / 1_000_000.0)},
                "error": _sanitize_error_text(str(exc), tmp_root=work_root),
                "timestamp_utc": ts,
            }

        create_ms = (c1 - c0) / 1_000_000.0
        stat_ms = (s1 - s0) / 1_000_000.0
        read_ms = (r1 - r0) / 1_000_000.0
        unlink_ms = (u1 - u0) / 1_000_000.0
        total_ms = create_ms + stat_ms + read_ms + unlink_ms
        return {
            "index": index,
            "duration_ms": round3(total_ms),
            "phases_ms": {
                "create_ms": round3(create_ms),
                "stat_ms": round3(stat_ms),
                "read_ms": round3(read_ms),
                "unlink_ms": round3(unlink_ms),
            },
            "error": err,
            "timestamp_utc": ts,
            "sha256": expected_sha,
        }

    cold_iters = [_run_one(i, cold=True, tag="cold") for i in range(samples_cold)]

    warmups_failed = 0
    for w in range(warmups):
        if _run_one(w, cold=False, tag="warmup")["error"] is not None:
            warmups_failed += 1

    warm_iters = [_run_one(i, cold=False, tag="warm") for i in range(samples_warm)]

    total_ops = file_count * 4  # create + stat + read + unlink

    cold_res = build_result_entry(
        provider="inix-linux-fs",
        mode="sequential",
        warmth="cold",
        iterations=cold_iters,
        ceiling_ms=ceiling_ms,
    )
    cold_med = cold_res["summary"]["median_ms"]
    cold_res["capabilities"] = {
        "workload": "fs-small-files",
        "file_count": file_count,
        "file_bytes": file_bytes,
        "ops_per_iteration": total_ops,
        "ops_per_sec": round2(total_ops / (cold_med / 1000.0)) if cold_med > 0 else 0.0,
        "eviction": "per-file fsync + best-effort posix_fadvise(POSIX_FADV_DONTNEED) before stat/read",
        "eviction_result": {
            "supported": evict_supported,
            "advised_files_total": evict_advised_total,
            "failed_files_total": evict_failed_total,
            "all_succeeded": evict_supported and evict_advised_total > 0 and evict_failed_total == 0,
        },
    }

    warm_res = build_result_entry(
        provider="inix-linux-fs",
        mode="sequential",
        warmth="warm",
        iterations=warm_iters,
        ceiling_ms=ceiling_ms,
    )
    warm_med = warm_res["summary"]["median_ms"]
    warm_res["capabilities"] = {
        "workload": "fs-small-files",
        "file_count": file_count,
        "file_bytes": file_bytes,
        "ops_per_iteration": total_ops,
        "ops_per_sec": round2(total_ops / (warm_med / 1000.0)) if warm_med > 0 else 0.0,
        "warmups_discarded": warmups,
        "warmups_failed": warmups_failed,
    }
    return cold_res, warm_res


def _run_cmd_spawn_suite(
    *,
    bin_path: str,
    work_root: str,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
    ceiling_ms: float,
    burst_count: int = CMD_SPAWN_BURST_COUNT,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Measure sequential command spawn burst latency (10 `inix version --json` spawns/iter)."""
    cmd = [bin_path, "version", "--json"]
    evict_supported = True
    evict_advised_total = 0
    evict_failed_total = 0

    def _run_one(index: int, *, cold: bool) -> dict[str, Any]:
        nonlocal evict_supported, evict_advised_total, evict_failed_total
        ts = _utc_now_iso()
        if cold:
            ev = _advise_dontneed([bin_path])
            evict_supported = evict_supported and bool(ev["supported"])
            evict_advised_total += int(ev["advised_files"])
            evict_failed_total += int(ev["failed_files"])
        t0 = time.perf_counter_ns()
        err: str | None = None
        for sub_idx in range(burst_count):
            try:
                proc = subprocess.run(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    timeout=COMPILER_TIMEOUT_SECONDS,
                )
            except Exception as exc:
                err = _sanitize_error_text(f"spawn {sub_idx}: {exc}", tmp_root=work_root)
                break
            if proc.returncode != 0 or b'"version"' not in proc.stdout:
                err = f"spawn {sub_idx}: exit={proc.returncode}"
                break
        t1 = time.perf_counter_ns()
        total_ms = (t1 - t0) / 1_000_000.0
        return {
            "index": index,
            "duration_ms": round3(total_ms),
            "phases_ms": {
                "spawn_burst_ms": round3(total_ms),
                "per_cmd_avg_ms": round3(total_ms / burst_count),
            },
            "error": err,
            "timestamp_utc": ts,
        }

    cold_iters = [_run_one(i, cold=True) for i in range(samples_cold)]
    warmups_failed = 0
    for w in range(warmups):
        if _run_one(w, cold=False)["error"] is not None:
            warmups_failed += 1
    warm_iters = [_run_one(i, cold=False) for i in range(samples_warm)]

    cold_res = build_result_entry(
        provider="inix-linux-go",
        mode="sequential",
        warmth="cold",
        iterations=cold_iters,
        ceiling_ms=ceiling_ms,
    )
    c_med = cold_res["summary"]["median_ms"]
    cold_res["capabilities"] = {
        "workload": "compute-cmd-spawn",
        "commands_per_iteration": burst_count,
        "commands_per_sec": round2(burst_count / (c_med / 1000.0)) if c_med > 0 else 0.0,
        "eviction": "best-effort posix_fadvise(POSIX_FADV_DONTNEED) on fsynced inix binary before burst",
        "eviction_result": {
            "supported": evict_supported,
            "advised_files_total": evict_advised_total,
            "failed_files_total": evict_failed_total,
            "all_succeeded": evict_supported and evict_advised_total > 0 and evict_failed_total == 0,
        },
    }

    warm_res = build_result_entry(
        provider="inix-linux-go",
        mode="sequential",
        warmth="warm",
        iterations=warm_iters,
        ceiling_ms=ceiling_ms,
    )
    w_med = warm_res["summary"]["median_ms"]
    warm_res["capabilities"] = {
        "workload": "compute-cmd-spawn",
        "commands_per_iteration": burst_count,
        "commands_per_sec": round2(burst_count / (w_med / 1000.0)) if w_med > 0 else 0.0,
        "warmups_discarded": warmups,
        "warmups_failed": warmups_failed,
    }
    return cold_res, warm_res


def _run_concurrent_compiler_burst_suite(
    *,
    tool_specs: dict[str, tuple[Callable[[str], tuple[list[str], dict[str, str] | None]], Callable[[str], str], list[str]]],
    expected_shas: dict[str, str],
    work_root: str,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
    ceiling_ms: float,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run all 6 Apple resource compilers simultaneously in parallel and verify 6/6 parity."""
    all_evict_paths: list[str] = []
    seen: set[str] = set()
    for tool, _, _, _ in COMPILER_TOOLS:
        for p in tool_specs[tool][2]:
            if p not in seen:
                seen.add(p)
                all_evict_paths.append(p)

    evict_supported = True
    evict_advised_total = 0
    evict_failed_total = 0

    def _run_one_tool(tool: str, provider: str, run_dir: str, *, cold: bool) -> tuple[str, float, float, str | None]:
        cmd_builder, hash_fn, _ = tool_specs[tool]
        os.makedirs(run_dir, exist_ok=True)
        cmd, env = cmd_builder(run_dir)
        if cold and provider == "inix-linux-python":
            empty_pycache = os.path.join(run_dir, "_empty_pycache")
            os.makedirs(empty_pycache, exist_ok=True)
            cmd = [cmd[0], "-B", "-X", f"pycache_prefix={empty_pycache}", *cmd[1:]]
        t0 = time.perf_counter_ns()
        try:
            proc = subprocess.run(
                cmd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=COMPILER_TIMEOUT_SECONDS,
            )
        except Exception as exc:
            t1 = time.perf_counter_ns()
            return tool, (t1 - t0) / 1_000_000.0, 0.0, _sanitize_error_text(f"{tool}: {exc}", tmp_root=work_root)
        t1 = time.perf_counter_ns()
        compile_ms = (t1 - t0) / 1_000_000.0
        if proc.returncode != 0:
            return tool, compile_ms, 0.0, f"{tool}: exit {proc.returncode}"
        v0 = time.perf_counter_ns()
        try:
            digest = hash_fn(run_dir)
        except Exception as exc:
            v1 = time.perf_counter_ns()
            return tool, compile_ms, (v1 - v0) / 1_000_000.0, _sanitize_error_text(f"{tool}: hash {exc}", tmp_root=work_root)
        v1 = time.perf_counter_ns()
        if digest != expected_shas[tool]:
            return tool, compile_ms, (v1 - v0) / 1_000_000.0, f"{tool}: sha256 mismatch"
        return tool, compile_ms, (v1 - v0) / 1_000_000.0, None

    def _run_burst(index: int, *, cold: bool, tag: str) -> dict[str, Any]:
        nonlocal evict_supported, evict_advised_total, evict_failed_total
        ts = _utc_now_iso()
        if cold:
            ev = _advise_dontneed(all_evict_paths)
            evict_supported = evict_supported and bool(ev["supported"])
            evict_advised_total += int(ev["advised_files"])
            evict_failed_total += int(ev["failed_files"])
        burst_dir = os.path.join(work_root, f"burst-{tag}-{index}")
        t0 = time.perf_counter_ns()
        with ThreadPoolExecutor(max_workers=len(COMPILER_TOOLS)) as pool:
            futs = [
                pool.submit(_run_one_tool, tool, provider, os.path.join(burst_dir, tool), cold=cold)
                for tool, provider, _, _ in COMPILER_TOOLS
            ]
            outcomes = [f.result() for f in futs]
        t1 = time.perf_counter_ns()
        wall_ms = (t1 - t0) / 1_000_000.0
        slowest_ms = max(o[1] for o in outcomes)
        verify_sum_ms = sum(o[2] for o in outcomes)
        errs = [o[3] for o in outcomes if o[3] is not None]
        return {
            "index": index,
            "duration_ms": round3(wall_ms),
            "phases_ms": {
                "wall_ms": round3(wall_ms),
                "slowest_tool_ms": round3(slowest_ms),
                "verify_ms": round3(verify_sum_ms),
            },
            "error": "; ".join(errs) if errs else None,
            "timestamp_utc": ts,
        }

    cold_iters = [_run_burst(i, cold=True, tag="cold") for i in range(samples_cold)]
    warmups_failed = 0
    for w in range(warmups):
        if _run_burst(w, cold=False, tag="warmup")["error"] is not None:
            warmups_failed += 1
    warm_iters = [_run_burst(i, cold=False, tag="warm") for i in range(samples_warm)]

    tool_names = [t for t, _, _, _ in COMPILER_TOOLS]
    cold_res = build_result_entry(
        provider="inix-linux-mixed",
        mode="concurrent",
        warmth="cold",
        iterations=cold_iters,
        ceiling_ms=ceiling_ms,
        capabilities={
            "workload": "compute-concurrent-burst",
            "concurrency": len(COMPILER_TOOLS),
            "tools": tool_names,
            "all_runs_sha256_verified": all(it["error"] is None for it in cold_iters),
            "eviction": "best-effort posix_fadvise(POSIX_FADV_DONTNEED) on all binaries, Python scripts, helper modules, and fixtures + fresh pycache_prefix",
            "eviction_result": {
                "supported": evict_supported,
                "advised_files_total": evict_advised_total,
                "failed_files_total": evict_failed_total,
                "all_succeeded": evict_supported and evict_advised_total > 0 and evict_failed_total == 0,
            },
        },
    )
    warm_res = build_result_entry(
        provider="inix-linux-mixed",
        mode="concurrent",
        warmth="warm",
        iterations=warm_iters,
        ceiling_ms=ceiling_ms,
        capabilities={
            "workload": "compute-concurrent-burst",
            "concurrency": len(COMPILER_TOOLS),
            "tools": tool_names,
            "all_runs_sha256_verified": all(it["error"] is None for it in warm_iters),
            "warmups_discarded": warmups,
            "warmups_failed": warmups_failed,
        },
    )
    return cold_res, warm_res


def _run_cpu_throughput_suite(
    *,
    work_root: str,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
    ceiling_ms: float,
    single_bytes: int = CPU_SINGLE_SHA_BYTES,
    zlib_bytes: int = CPU_ZLIB_BYTES,
    multi_per_worker_bytes: int = CPU_MULTI_SHA_PER_WORKER_BYTES,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Measure single-core SHA-256, zlib level-6 compression, and multi-core parallel SHA-256."""
    workers = max(1, min(CPU_MULTI_MAX_WORKERS, os.cpu_count() or 1))
    single_buf = _deterministic_bytes(single_bytes, b"inix-cpu-single-sha256-v1")
    # Compressible structured text/JSON-like payload for zlib realism.
    zlib_unit = (b'{"tool":"inix","arch":"arm64","xcode":"27.3","parity":"verified","seq":0123456789}\n' * 64)
    zlib_buf = (zlib_unit * ((zlib_bytes + len(zlib_unit) - 1) // len(zlib_unit)))[:zlib_bytes]
    multi_buf = _deterministic_bytes(multi_per_worker_bytes, b"inix-cpu-multi-sha256-v1")

    expected_single_sha = hashlib.sha256(single_buf).hexdigest()
    expected_zlib_sha = hashlib.sha256(zlib.compress(zlib_buf, level=6)).hexdigest()
    expected_multi_sha = hashlib.sha256(multi_buf).hexdigest()

    # Stage input buffer on disk so cold runs genuinely reload from storage after POSIX_FADV_DONTNEED.
    cold_seed_path = os.path.join(work_root, "cpu-seed.bin")
    with open(cold_seed_path, "wb") as fh:
        fh.write(single_buf)
        fh.flush()
        os.fsync(fh.fileno())

    evict_supported = True
    evict_advised_total = 0
    evict_failed_total = 0

    def _hash_worker(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def _run_one(index: int, *, cold: bool, pool: ThreadPoolExecutor) -> dict[str, Any]:
        nonlocal evict_supported, evict_advised_total, evict_failed_total
        ts = _utc_now_iso()
        err: str | None = None

        if cold:
            ev = _advise_dontneed([cold_seed_path])
            evict_supported = evict_supported and bool(ev["supported"])
            evict_advised_total += int(ev["advised_files"])
            evict_failed_total += int(ev["failed_files"])

        t_load0 = time.perf_counter_ns()
        if cold:
            with open(cold_seed_path, "rb") as fh:
                s_data = fh.read()
        else:
            s_data = single_buf
        t0 = time.perf_counter_ns()
        s_sha = hashlib.sha256(s_data).hexdigest()
        t1 = time.perf_counter_ns()
        z_out = zlib.compress(zlib_buf, level=6)
        z_sha = hashlib.sha256(z_out).hexdigest()
        t2 = time.perf_counter_ns()
        futs = [pool.submit(_hash_worker, multi_buf) for _ in range(workers)]
        m_shas = [f.result() for f in futs]
        t3 = time.perf_counter_ns()

        if s_sha != expected_single_sha:
            err = "single-core sha256 mismatch"
        elif z_sha != expected_zlib_sha:
            err = "zlib digest mismatch"
        elif any(d != expected_multi_sha for d in m_shas):
            err = "multi-core sha256 mismatch"

        load_ms = (t0 - t_load0) / 1_000_000.0
        single_ms = (t1 - t0) / 1_000_000.0
        zlib_ms = (t2 - t1) / 1_000_000.0
        multi_ms = (t3 - t2) / 1_000_000.0
        total_ms = load_ms + single_ms + zlib_ms + multi_ms
        return {
            "index": index,
            "duration_ms": round3(total_ms),
            "phases_ms": {
                "load_ms": round3(load_ms),
                "single_sha256_ms": round3(single_ms),
                "zlib_compress_ms": round3(zlib_ms),
                "multi_sha256_ms": round3(multi_ms),
            },
            "error": err,
            "timestamp_utc": ts,
            "sha256": s_sha,
        }

    with ThreadPoolExecutor(max_workers=workers) as pool:
        cold_iters = [_run_one(i, cold=True, pool=pool) for i in range(samples_cold)]
        warmups_failed = 0
        for w in range(warmups):
            if _run_one(w, cold=False, pool=pool)["error"] is not None:
                warmups_failed += 1
        warm_iters = [_run_one(i, cold=False, pool=pool) for i in range(samples_warm)]

    single_mib = single_bytes / (1024.0 * 1024.0)
    zlib_mib = zlib_bytes / (1024.0 * 1024.0)
    multi_mib = (multi_per_worker_bytes * workers) / (1024.0 * 1024.0)

    def _cpu_caps(res: dict[str, Any]) -> dict[str, Any]:
        p = res["phases"]
        s_ms = p.get("single_sha256_ms", 0.0)
        z_ms = p.get("zlib_compress_ms", 0.0)
        m_ms = p.get("multi_sha256_ms", 0.0)
        return {
            "workload": "compute-cpu-throughput",
            "workers": workers,
            "single_sha256_mib": round2(single_mib),
            "zlib_mib": round2(zlib_mib),
            "multi_sha256_total_mib": round2(multi_mib),
            "single_sha256_mb_s": round2(single_mib / (s_ms / 1000.0)) if s_ms > 0 else 0.0,
            "zlib_mb_s": round2(zlib_mib / (z_ms / 1000.0)) if z_ms > 0 else 0.0,
            "multi_sha256_mb_s": round2(multi_mib / (m_ms / 1000.0)) if m_ms > 0 else 0.0,
            "all_runs_sha256_verified": all(it["error"] is None for it in res["iterations"]),
        }

    cold_res = build_result_entry(
        provider="inix-linux-cpu",
        mode="concurrent",
        warmth="cold",
        iterations=cold_iters,
        ceiling_ms=ceiling_ms,
    )
    cold_res["capabilities"] = {
        **_cpu_caps(cold_res),
        "eviction": "best-effort posix_fadvise(POSIX_FADV_DONTNEED) on fsynced seed payload before cold buffer load",
        "eviction_result": {
            "supported": evict_supported,
            "advised_files_total": evict_advised_total,
            "failed_files_total": evict_failed_total,
            "all_succeeded": evict_supported and evict_advised_total > 0 and evict_failed_total == 0,
        },
    }

    warm_res = build_result_entry(
        provider="inix-linux-cpu",
        mode="concurrent",
        warmth="warm",
        iterations=warm_iters,
        ceiling_ms=ceiling_ms,
    )
    warm_res["capabilities"] = {
        **_cpu_caps(warm_res),
        "warmups_discarded": warmups,
        "warmups_failed": warmups_failed,
    }
    return cold_res, warm_res


def build_computesdk_coverage_document() -> dict[str, Any]:
    """Build the 100% ComputeSDK upstream benchmark coverage inventory."""
    items = [dict(entry) for entry in COMPUTESDK_UPSTREAM_INVENTORY]
    counts = {
        "implemented_measured": sum(1 for x in items if x["status"] == "implemented_measured"),
        "runwarden_mapped": sum(1 for x in items if x["status"] == "runwarden_mapped"),
        "non_applicable": sum(1 for x in items if x["status"] == "non_applicable"),
    }
    return {
        "upstream_repo": "https://github.com/computesdk/benchmarks",
        "upstream_branch": "master",
        "audited_at": "2027-01-02",
        "total_upstream_tests": len(items),
        "coverage_percent": 100.0,
        "counts": counts,
        "inix_native_apple_compilers": [t for t, _, _, _ in COMPILER_TOOLS],
        "tests": items,
    }


def build_multi_provider_comparisons(
    *,
    suites: list[dict[str, Any]],
    generated_at: str,
    git_sha: str,
    environment: dict[str, Any],
) -> dict[str, Any]:
    """Build explicit provenance-attributed multi-provider comparison tables."""
    compiler_rows: list[dict[str, Any]] = []
    for suite in suites:
        if suite["category"] != "compilers":
            continue
        warm_local = next(
            (r for r in suite["results"] if r["provider"].startswith("inix-") and r["warmth"] == "warm"),
            None,
        )
        cold_local = next(
            (r for r in suite["results"] if r["provider"].startswith("inix-") and r["warmth"] == "cold"),
            None,
        )
        gh_ci = next(
            (r for r in suite["results"] if r["provider"] == GITHUB_CI_RUN_53188468551["provider"]),
            None,
        )
        mac = next(
            (r for r in suite["results"] if r["provider"] == "apple-m3max-xcode27.3"),
            None,
        )
        if not (warm_local and cold_local and gh_ci and mac):
            continue
        compiler_rows.append(
            {
                "tool": warm_local["capabilities"]["tool"],
                "suite_id": suite["suite_id"],
                "parity_mode": warm_local["capabilities"]["parity_mode"],
                "inix_local_warm_ms": warm_local["summary"]["median_ms"],
                "inix_local_warm_score": warm_local["composite_score"],
                "inix_local_cold_ms": cold_local["summary"]["median_ms"],
                "inix_local_cold_score": cold_local["composite_score"],
                "github_ci_warm_ms": gh_ci["summary"]["median_ms"],
                "github_ci_warm_score": gh_ci["composite_score"],
                "github_ci_speedup_vs_m3max": gh_ci["capabilities"]["speedup_vs_m3max"],
                "apple_m3max_warm_ms": mac["summary"]["median_ms"],
                "apple_m3max_score": mac["composite_score"],
                "inix_local_warm_speedup_vs_m3max": warm_local["capabilities"]["speedup_vs_m3max"],
            }
        )

    return {
        "providers": [
            {
                "provider_id": "inix-local-linux",
                "label": f"iNIX on Linux ({environment['arch']})",
                "kind": "live_measured",
                "captured_at": generated_at,
                "source": f"Local live execution of scripts/bench/computesdk_bench.py at commit {git_sha[:12]}",
                "hardware": f"{environment['os']}, {environment['cpu_cores']} logical CPUs, {environment['ram_gib']} GiB RAM",
                "disclosure": "Live N=15 cold + N=15 warm multi-sample measurements with full per-iteration raw timings and SHA-256 parity verification.",
            },
            {
                "provider_id": GITHUB_CI_RUN_53188468551["provider"],
                "label": GITHUB_CI_RUN_53188468551["label"],
                "kind": "verified_ci_run",
                "captured_at": GITHUB_CI_RUN_53188468551["captured_at"],
                "source": GITHUB_CI_RUN_53188468551["source_url"],
                "hardware": "GitHub-Hosted ubuntu-latest runner (x86_64)",
                "disclosure": GITHUB_CI_RUN_53188468551["disclosure"],
            },
            {
                "provider_id": "apple-m3max-xcode27.3",
                "label": "Apple M3 Max (Xcode 27.3 27C47)",
                "kind": "hardware_baseline",
                "captured_at": "2027-01-01T00:00:00Z",
                "source": "apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json",
                "hardware": "Apple M3 Max, macOS 27.3.1 (26C91), Xcode 27.3 (27C47)",
                "disclosure": (
                    "Checked-in 3-run warm median on Apple M3 Max including xcrun invocation overhead. "
                    "Only the median was recorded (no tail-spread data); Mac actool also writes a partial Info.plist."
                ),
            },
            {
                "provider_id": RUNWARDEN_CONTROLLED_EXEC_BASELINES["provider"],
                "label": RUNWARDEN_CONTROLLED_EXEC_BASELINES["label"],
                "kind": "controlled_runner_benchmark",
                "captured_at": RUNWARDEN_CONTROLLED_EXEC_BASELINES["captured_at"],
                "source": RUNWARDEN_CONTROLLED_EXEC_BASELINES["source"],
                "hardware": "Runwarden k3s runner pod (4 vCPU / 4.0 GiB, cgroup-verified)",
                "disclosure": RUNWARDEN_CONTROLLED_EXEC_BASELINES["disclosure"],
            },
            {
                "provider_id": COMPUTESDK_PUBLIC_BASELINES["provider_group"],
                "label": COMPUTESDK_PUBLIC_BASELINES["label"],
                "kind": "published_reference",
                "captured_at": COMPUTESDK_PUBLIC_BASELINES["captured_at"],
                "source": COMPUTESDK_PUBLIC_BASELINES["source_url"],
                "hardware": "Third-party cloud sandbox and storage providers (ComputeSDK public leaderboards)",
                "disclosure": COMPUTESDK_PUBLIC_BASELINES["disclosure"],
            },
        ],
        "compiler_matrix": compiler_rows,
        "runwarden_controlled_exec": RUNWARDEN_CONTROLLED_EXEC_BASELINES,
        "computesdk_public_baselines": COMPUTESDK_PUBLIC_BASELINES,
    }


def make_suite(
    *,
    suite_id: str,
    category: str,
    name: str,
    description: str,
    generated_at: str,
    git_sha: str,
    environment: dict[str, Any],
    ceiling_ms: float,
    mode: str,
    disclosure: str,
    results: list[dict[str, Any]],
) -> dict[str, Any]:
    """Create one strictly conformant `dynacom.benchmark.v1` suite document."""
    return {
        "schema_version": SCHEMA_VERSION,
        "project": PROJECT_ID,
        "suite_id": suite_id,
        "category": category,
        "name": name,
        "description": description,
        "generated_at": generated_at,
        "git_sha": git_sha,
        "methodology": {
            "scoring_kind": "computesdk_weighted_latency_ceiling",
            "ceiling_ms": ceiling_ms,
            "weights": dict(SCORING_WEIGHTS),
            "mode": mode,
            "disclosure": disclosure,
        },
        "environment": environment,
        "results": results,
    }


def run_benchmark_suite(
    *,
    inix_bin: str | None,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
) -> dict[str, Any]:
    """Execute all iNIX ComputeSDK-structured benchmark suites and return the bundle."""
    if samples_cold < 1 or samples_warm < 1:
        raise ValueError("samples_cold and samples_warm must both be >= 1")

    oracle_doc = _load_json(ORACLE_DIGESTS_PATH)
    baseline_doc = _load_json(BASELINE_PATH)
    oracles = oracle_doc["oracles"]
    base_oracles = baseline_doc["oracles"]
    base_host = baseline_doc.get("host") or {}

    git_sha = _git_head_sha()
    git_dirty = _git_is_dirty()
    inix_bin_external = bool(inix_bin)
    generated_at = _utc_now_iso()
    environment = collect_environment(
        inix_bin_external=inix_bin_external,
        git_dirty=git_dirty,
    )

    assets_dir = os.path.join(REPO_ROOT, "scripts", "assets")
    appletools_dir = os.path.join(REPO_ROOT, "scripts", "appletools")
    maccar_py = os.path.join(assets_dir, "maccar.py")
    coredata_py = os.path.join(appletools_dir, "coredata.py")
    assets_py_modules = _collect_python_modules(assets_dir)
    appletools_py_modules = _collect_python_modules(appletools_dir)
    main_menu_xib = os.path.join(FIXTURES_DIR, "MainMenu.xib")
    shader_metal = os.path.join(FIXTURES_DIR, "Shader.metal")
    tiny_mlmodel = os.path.join(FIXTURES_DIR, "Tiny.mlmodel")
    fixture_xcdatamodeld = os.path.join(FIXTURES_DIR, "Fixture.xcdatamodeld")

    suites: list[dict[str, Any]] = []
    compiler_reliability_results: list[dict[str, Any]] = []
    overall_reliability_results: list[dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="inix-computesdk-bench-") as tmp:
        bin_path = _build_or_find_inix(inix_bin, tmp)
        xcassets_dir = _prepare_fixture_xcassets(os.path.join(tmp, "Fixture.xcassets"))
        fixture_dae = _prepare_fixture_dae(os.path.join(tmp, "fixture.dae"))

        tool_specs: dict[str, tuple[Callable[[str], tuple[list[str], dict[str, str] | None]], Callable[[str], str], list[str]]] = {
            "actool": (
                lambda d: (
                    [
                        sys.executable,
                        "-I",
                        maccar_py,
                        "--compile",
                        os.path.join(d, "actool-out"),
                        "--minimum-deployment-target",
                        "14.0",
                        xcassets_dir,
                    ],
                    dict(os.environ, INIX_ACTOOL_XCODE="27", INIX_ACTOOL_XCODE_RELEASE=XCODE_VERSION),
                ),
                lambda d: _dir_sha256(os.path.join(d, "actool-out")),
                [*assets_py_modules, xcassets_dir],
            ),
            "coremlc": (
                lambda d: ([bin_path, "tool", "coremlc", "--xcode", "27", tiny_mlmodel, d], None),
                lambda d: _dir_sha256(os.path.join(d, "Tiny.mlmodelc")),
                [bin_path, tiny_mlmodel],
            ),
            "ibtool": (
                lambda d: ([bin_path, "tool", "ibtool", "--compile", os.path.join(d, "MainMenu.nib"), main_menu_xib], None),
                lambda d: _file_sha256(os.path.join(d, "MainMenu.nib")),
                [bin_path, main_menu_xib],
            ),
            "metal": (
                lambda d: (
                    [
                        bin_path,
                        "tool",
                        "metal",
                        "compile",
                        shader_metal,
                        os.path.join(d, "Shader.metallib"),
                        "--target",
                        f"macosx{XCODE_VERSION}",
                    ],
                    None,
                ),
                lambda d: _file_sha256(os.path.join(d, "Shader.metallib")),
                [bin_path, shader_metal],
            ),
            "momc": (
                lambda d: (
                    [
                        sys.executable,
                        "-I",
                        coredata_py,
                        "compile",
                        fixture_xcdatamodeld,
                        os.path.join(d, "Fixture.momd"),
                    ],
                    dict(os.environ, INIX_COREDATA_XCODE=XCODE_VERSION),
                ),
                lambda d: _dir_sha256(os.path.join(d, "Fixture.momd")),
                [*appletools_py_modules, fixture_xcdatamodeld],
            ),
            "scntool": (
                lambda d: (
                    [
                        bin_path,
                        "tool",
                        "scntool",
                        "--convert",
                        fixture_dae,
                        "--format",
                        "scn",
                        "--output",
                        os.path.join(d, "fixture.scn"),
                    ],
                    None,
                ),
                lambda d: canonical_scn_sha256(os.path.join(d, "fixture.scn")),
                [bin_path, fixture_dae],
            ),
        }

        expected_shas: dict[str, str] = {}
        for tool, provider, title, parity_kind in COMPILER_TOOLS:
            expected_sha = base_oracles[tool]["mac_sha256"]
            oracle_sha = oracles[tool]["expected_sha256_by_xcode"][XCODE_VERSION]
            if expected_sha != oracle_sha:
                raise RuntimeError(
                    f"Manifest mismatch for {tool}: baseline={expected_sha} != oracle={oracle_sha}"
                )
            expected_shas[tool] = expected_sha
            mac_ms = float(base_oracles[tool]["mac_ms"])
            ci_ms = float(GITHUB_CI_RUN_53188468551["median_ms_by_tool"][tool])
            cmd_builder, hash_fn, evict_paths = tool_specs[tool]

            cold_res, warm_res = _run_cold_and_warm_compiler(
                tool=tool,
                provider=provider,
                parity_kind=parity_kind,
                expected_sha=expected_sha,
                cmd_builder=cmd_builder,
                hash_fn=hash_fn,
                evict_paths=evict_paths,
                work_root=tmp,
                samples_cold=samples_cold,
                samples_warm=samples_warm,
                warmups=warmups,
                mac_ms=mac_ms,
                ceiling_ms=COMPILER_CEILING_MS,
            )
            gh_ci_res = build_github_ci_baseline_result(
                tool=tool,
                ci_ms=ci_ms,
                mac_ms=mac_ms,
                expected_sha256=expected_sha,
                parity_kind=parity_kind,
                ceiling_ms=COMPILER_CEILING_MS,
            )
            mac_res = build_mac_baseline_result(
                tool=tool,
                mac_ms=mac_ms,
                mac_sha256=expected_sha,
                parity_kind=parity_kind,
                ceiling_ms=COMPILER_CEILING_MS,
                baseline_host=base_host,
            )

            if provider == "inix-linux-python":
                cold_note = (
                    "best-effort POSIX_FADV_DONTNEED page-cache advice on fsynced Python scripts, "
                    "helper modules, and fixture files plus python3 -B -X pycache_prefix=<empty-dir> "
                    "(the Python interpreter binary and stdlib are not evicted)"
                )
            else:
                cold_note = (
                    "best-effort POSIX_FADV_DONTNEED page-cache advice on the fsynced inix binary "
                    "and fixture files"
                )

            if tool == "scntool":
                parity_clause = (
                    f"Every run verifies canonical-content match on the empty-scene fixture (INIXSCN1), "
                    f"not raw .scn bytes, against the Apple M3 Max Xcode {XCODE_VERSION} baseline; "
                )
            else:
                parity_clause = (
                    f"Every run verifies exact byte-for-byte SHA-256 parity against the Apple M3 Max "
                    f"Xcode {XCODE_VERSION} baseline; "
                )

            extra_mac_note = (
                " Mac actool also writes a partial Info.plist whereas Linux actool does not."
                if tool == "actool"
                else ""
            )

            disclosure = (
                f"Runs {samples_cold} cold ({cold_note}) and {samples_warm} warm "
                f"(after {warmups} unmeasured warmups) sequential invocations of {tool}. "
                f"{parity_clause}"
                f"any exit error or digest mismatch marks the iteration failed and reduces success_rate proportionally. "
                f"Also includes the verified GitHub-Hosted ubuntu-latest Public CI run 53188468551 5-run warm median "
                f"(2027-01-01T19:34:13Z, median-only) and the checked-in Apple M3 Max Xcode {XCODE_VERSION} 3-run "
                f"warm median (includes xcrun overhead, median-only)."
                f"{extra_mac_note}"
            )

            suites.append(
                make_suite(
                    suite_id=f"inix-compiler-{tool}",
                    category="compilers",
                    name=title,
                    description=f"Compile parity fixture with iNIX {tool} vs GitHub-Hosted ubuntu-latest CI and Apple M3 Max Xcode {XCODE_VERSION}.",
                    generated_at=generated_at,
                    git_sha=git_sha,
                    environment=environment,
                    ceiling_ms=COMPILER_CEILING_MS,
                    mode="sequential",
                    disclosure=disclosure,
                    results=[warm_res, cold_res, gh_ci_res, mac_res],
                )
            )

            combined_iters = [
                {**it, "index": idx}
                for idx, it in enumerate(cold_res["iterations"] + warm_res["iterations"])
            ]
            rel_entry = build_result_entry(
                provider=f"{provider}:{tool}",
                mode="sequential",
                warmth="mixed",
                iterations=combined_iters,
                ceiling_ms=COMPILER_CEILING_MS,
                capabilities={
                    "tool": tool,
                    "suite_id": f"inix-compiler-{tool}",
                    "parity_mode": parity_kind,
                    "parity_scope": (
                        "canonical-content match on the empty-scene fixture (INIXSCN1), not raw .scn bytes"
                        if tool == "scntool"
                        else "byte-for-byte"
                    ),
                    "expected_sha256": expected_sha,
                    "cold_samples": samples_cold,
                    "warm_samples": samples_warm,
                },
            )
            compiler_reliability_results.append(rel_entry)
            overall_reliability_results.append(rel_entry)

        # CLI startup workloads
        cli_cmds = {
            "cli-version": ([bin_path, "version", "--json"], '"version"'),
            "cli-tool-help": ([bin_path, "tool", "--help"], "coremlc"),
        }
        for workload_id, label, desc in CLI_WORKLOADS:
            cmd, token = cli_cmds[workload_id]
            cold_res, warm_res = _run_cold_and_warm_cli(
                workload_id=workload_id,
                cmd=cmd,
                expected_substring=token,
                evict_paths=[bin_path],
                work_root=tmp,
                samples_cold=samples_cold,
                samples_warm=samples_warm,
                warmups=warmups,
                ceiling_ms=CLI_CEILING_MS,
            )
            suites.append(
                make_suite(
                    suite_id=f"inix-{workload_id}",
                    category="ci-workloads",
                    name=f"CLI Startup ({label})",
                    description=desc,
                    generated_at=generated_at,
                    git_sha=git_sha,
                    environment=environment,
                    ceiling_ms=CLI_CEILING_MS,
                    mode="sequential",
                    disclosure=(
                        f"Runs {samples_cold} cold (best-effort POSIX_FADV_DONTNEED page-cache advice on the fsynced binary) "
                        f"and {samples_warm} warm invocations of `{label}` verifying exit code 0 and expected stdout output."
                    ),
                    results=[warm_res, cold_res],
                )
            )
            combined_cli = [
                {**it, "index": idx}
                for idx, it in enumerate(cold_res["iterations"] + warm_res["iterations"])
            ]
            overall_reliability_results.append(
                build_result_entry(
                    provider=f"inix-linux-go:{workload_id}",
                    mode="sequential",
                    warmth="mixed",
                    iterations=combined_cli,
                    ceiling_ms=CLI_CEILING_MS,
                    capabilities={
                        "suite_id": f"inix-{workload_id}",
                        "cold_samples": samples_cold,
                        "warm_samples": samples_warm,
                    },
                )
            )

        # Filesystem / Storage I/O suites (aligned with ComputeSDK storage-lifecycle, storage-cold-start, storage-range-reads, sandbox-fs-io, sandbox-rootfs, sandbox-fs-api)
        fs_seq_cold, fs_seq_warm = _run_fs_sequential_io_suite(
            work_root=tmp,
            samples_cold=samples_cold,
            samples_warm=samples_warm,
            warmups=warmups,
            ceiling_ms=STORAGE_IO_CEILING_MS,
        )
        suites.append(
            make_suite(
                suite_id="inix-fs-sequential-io",
                category="storage-cache",
                name="Filesystem Sequential I/O & Range Reads (16 MiB)",
                description=(
                    "Deterministic 16 MiB sequential write, fsync, cold POSIX_FADV_DONTNEED eviction, "
                    "full sequential read, 4x 64 KiB byte-range reads, SHA-256 verification, and unlink."
                ),
                generated_at=generated_at,
                git_sha=git_sha,
                environment=environment,
                ceiling_ms=STORAGE_IO_CEILING_MS,
                mode="sequential",
                disclosure=(
                    f"Runs {samples_cold} cold (fsync + POSIX_FADV_DONTNEED page-cache eviction before reading) "
                    f"and {samples_warm} warm (after {warmups} warmups) full write/read/range-read/unlink cycles "
                    f"over a 16 MiB deterministic payload, verifying exact SHA-256 on full and range reads."
                ),
                results=[fs_seq_warm, fs_seq_cold],
            )
        )
        overall_reliability_results.append(
            build_result_entry(
                provider="inix-linux-fs:fs-sequential-io",
                mode="sequential",
                warmth="mixed",
                iterations=[{**it, "index": idx} for idx, it in enumerate(fs_seq_cold["iterations"] + fs_seq_warm["iterations"])],
                ceiling_ms=STORAGE_IO_CEILING_MS,
                capabilities={"suite_id": "inix-fs-sequential-io", "cold_samples": samples_cold, "warm_samples": samples_warm},
            )
        )

        fs_small_cold, fs_small_warm = _run_fs_small_files_suite(
            work_root=tmp,
            samples_cold=samples_cold,
            samples_warm=samples_warm,
            warmups=warmups,
            ceiling_ms=STORAGE_IO_CEILING_MS,
        )
        suites.append(
            make_suite(
                suite_id="inix-fs-small-files",
                category="storage-cache",
                name=f"Filesystem Small-File Metadata Churn ({FS_SMALL_FILE_COUNT}x 4 KiB)",
                description=(
                    f"Create, stat, read-verify, and unlink {FS_SMALL_FILE_COUNT} deterministic 4 KiB files per "
                    "iteration (cold with per-file fsync + POSIX_FADV_DONTNEED vs warm)."
                ),
                generated_at=generated_at,
                git_sha=git_sha,
                environment=environment,
                ceiling_ms=STORAGE_IO_CEILING_MS,
                mode="sequential",
                disclosure=(
                    f"Runs {samples_cold} cold (per-file fsync + POSIX_FADV_DONTNEED eviction) and {samples_warm} warm "
                    f"(after {warmups} warmups) metadata churn cycles covering {FS_SMALL_FILE_COUNT * 4} filesystem "
                    "operations per iteration."
                ),
                results=[fs_small_warm, fs_small_cold],
            )
        )
        overall_reliability_results.append(
            build_result_entry(
                provider="inix-linux-fs:fs-small-files",
                mode="sequential",
                warmth="mixed",
                iterations=[{**it, "index": idx} for idx, it in enumerate(fs_small_cold["iterations"] + fs_small_warm["iterations"])],
                ceiling_ms=STORAGE_IO_CEILING_MS,
                capabilities={"suite_id": "inix-fs-small-files", "cold_samples": samples_cold, "warm_samples": samples_warm},
            )
        )

        # Compute / Command Execution suites (aligned with sandbox-ci-capabilities, os-capabilities, sandbox-cpu, sandbox-cpu-burst, sandbox-dax)
        spawn_cold, spawn_warm = _run_cmd_spawn_suite(
            bin_path=bin_path,
            work_root=tmp,
            samples_cold=samples_cold,
            samples_warm=samples_warm,
            warmups=warmups,
            ceiling_ms=CMD_SPAWN_CEILING_MS,
        )
        suites.append(
            make_suite(
                suite_id="inix-compute-cmd-spawn",
                category="ci-workloads",
                name=f"Command Execution Spawn Burst ({CMD_SPAWN_BURST_COUNT}x inix)",
                description=(
                    f"Spawns {CMD_SPAWN_BURST_COUNT} sequential `inix version --json` subprocesses per iteration, "
                    "verifying exit code 0 and JSON output on every spawn."
                ),
                generated_at=generated_at,
                git_sha=git_sha,
                environment=environment,
                ceiling_ms=CMD_SPAWN_CEILING_MS,
                mode="sequential",
                disclosure=(
                    f"Runs {samples_cold} cold (POSIX_FADV_DONTNEED on fsynced binary before each burst) and "
                    f"{samples_warm} warm (after {warmups} warmups) 10-command spawn bursts."
                ),
                results=[spawn_warm, spawn_cold],
            )
        )
        overall_reliability_results.append(
            build_result_entry(
                provider="inix-linux-go:compute-cmd-spawn",
                mode="sequential",
                warmth="mixed",
                iterations=[{**it, "index": idx} for idx, it in enumerate(spawn_cold["iterations"] + spawn_warm["iterations"])],
                ceiling_ms=CMD_SPAWN_CEILING_MS,
                capabilities={"suite_id": "inix-compute-cmd-spawn", "cold_samples": samples_cold, "warm_samples": samples_warm},
            )
        )

        burst_cold, burst_warm = _run_concurrent_compiler_burst_suite(
            tool_specs=tool_specs,
            expected_shas=expected_shas,
            work_root=tmp,
            samples_cold=samples_cold,
            samples_warm=samples_warm,
            warmups=warmups,
            ceiling_ms=COMPUTE_CEILING_MS,
        )
        suites.append(
            make_suite(
                suite_id="inix-compute-concurrent-burst",
                category="ci-workloads",
                name="Concurrent 6-Compiler Parallel Burst (Parity-Gated)",
                description=(
                    "Executes all 6 Apple resource compilers simultaneously in parallel (6 concurrent subprocesses) "
                    "and verifies Xcode 27.3 oracle SHA-256 parity on all 6 outputs on every iteration."
                ),
                generated_at=generated_at,
                git_sha=git_sha,
                environment=environment,
                ceiling_ms=COMPUTE_CEILING_MS,
                mode="concurrent",
                disclosure=(
                    f"Runs {samples_cold} cold (POSIX_FADV_DONTNEED on all binaries, Python scripts, helper modules, "
                    f"and fixtures plus fresh pycache_prefix) and {samples_warm} warm (after {warmups} warmups) "
                    "parallel 6-compiler bursts with full 6/6 parity verification."
                ),
                results=[burst_warm, burst_cold],
            )
        )
        overall_reliability_results.append(
            build_result_entry(
                provider="inix-linux-mixed:compute-concurrent-burst",
                mode="concurrent",
                warmth="mixed",
                iterations=[{**it, "index": idx} for idx, it in enumerate(burst_cold["iterations"] + burst_warm["iterations"])],
                ceiling_ms=COMPUTE_CEILING_MS,
                capabilities={"suite_id": "inix-compute-concurrent-burst", "cold_samples": samples_cold, "warm_samples": samples_warm},
            )
        )

        cpu_cold, cpu_warm = _run_cpu_throughput_suite(
            work_root=tmp,
            samples_cold=samples_cold,
            samples_warm=samples_warm,
            warmups=warmups,
            ceiling_ms=COMPUTE_CEILING_MS,
        )
        suites.append(
            make_suite(
                suite_id="inix-compute-cpu-throughput",
                category="ci-workloads",
                name="CPU & Compression Throughput (SHA-256 + zlib)",
                description=(
                    "Single-core SHA-256 (32 MiB), zlib level-6 compression (4 MiB), and multi-core parallel "
                    "SHA-256 across up to 8 threads, aligned with ComputeSDK Sandbox CPU and CPU Burst."
                ),
                generated_at=generated_at,
                git_sha=git_sha,
                environment=environment,
                ceiling_ms=COMPUTE_CEILING_MS,
                mode="concurrent",
                disclosure=(
                    f"Runs {samples_cold} cold (reloading fsynced seed payload from disk after POSIX_FADV_DONTNEED) "
                    f"and {samples_warm} warm (after {warmups} warmups) iterations verifying deterministic SHA-256 "
                    "digests for single-core SHA-256, zlib level-6 output, and all parallel worker threads."
                ),
                results=[cpu_warm, cpu_cold],
            )
        )
        overall_reliability_results.append(
            build_result_entry(
                provider="inix-linux-cpu:compute-cpu-throughput",
                mode="concurrent",
                warmth="mixed",
                iterations=[{**it, "index": idx} for idx, it in enumerate(cpu_cold["iterations"] + cpu_warm["iterations"])],
                ceiling_ms=COMPUTE_CEILING_MS,
                capabilities={"suite_id": "inix-compute-cpu-throughput", "cold_samples": samples_cold, "warm_samples": samples_warm},
            )
        )

    # Reliability rollup suites
    suites.append(
        make_suite(
            suite_id="inix-compiler-reliability",
            category="reliability",
            name="Resource Compiler Parity Reliability (6/6 Tools)",
            description=(
                "End-to-end determinism and parity pass rate across all cold and warm runs of all 6 iNIX resource "
                "compilers (5/6 byte-for-byte; scntool canonical-content match on the empty-scene fixture (INIXSCN1), "
                "not raw .scn bytes)."
            ),
            generated_at=generated_at,
            git_sha=git_sha,
            environment=environment,
            ceiling_ms=COMPILER_CEILING_MS,
            mode="sequential",
            disclosure=(
                f"Aggregates all {samples_cold} cold and {samples_warm} warm verified runs per compiler "
                f"({(samples_cold + samples_warm) * len(COMPILER_TOOLS)} total compiler executions). "
                "Parity scope: 5/6 byte-for-byte (actool, coremlc, ibtool, metal, momc); scntool is a "
                "canonical-content match on the empty-scene fixture (INIXSCN1), not raw .scn bytes. "
                "Any non-zero exit, timeout, or digest mismatch counts as a failure."
            ),
            results=compiler_reliability_results,
        )
    )

    suites.append(
        make_suite(
            suite_id="inix-suite-reliability",
            category="reliability",
            name="Full Benchmark Suite Reliability & Consistency (13/13 Suites)",
            description=(
                "End-to-end pass rate and deterministic consistency across all 13 measured iNIX suites "
                "(6 resource compilers, 2 CLI startup suites, 2 storage I/O suites, and 3 compute/burst suites)."
            ),
            generated_at=generated_at,
            git_sha=git_sha,
            environment=environment,
            ceiling_ms=COMPILER_CEILING_MS,
            mode="sequential",
            disclosure=(
                f"Aggregates all {samples_cold} cold and {samples_warm} warm iterations across every measured "
                f"local suite ({(samples_cold + samples_warm) * len(overall_reliability_results)} total executions). "
                "Any non-zero exit, timeout, I/O error, or SHA-256 mismatch reduces success_rate proportionally."
            ),
            results=overall_reliability_results,
        )
    )

    coverage_doc = build_computesdk_coverage_document()
    multi_provider_doc = build_multi_provider_comparisons(
        suites=suites,
        generated_at=generated_at,
        git_sha=git_sha,
        environment=environment,
    )

    return {
        "schema_version": SCHEMA_VERSION,
        "project": PROJECT_ID,
        "generated_at": generated_at,
        "git_sha": git_sha,
        "provenance": {
            "inix_bin_external": inix_bin_external,
            "git_dirty": git_dirty,
        },
        "environment": environment,
        "computesdk_coverage": coverage_doc,
        "multi_provider_comparisons": multi_provider_doc,
        "suites": suites,
    }


def validate_suite_schema(suite: dict[str, Any]) -> list[str]:
    """Validate that a suite dict conforms strictly to `dynacom.benchmark.v1`."""
    errors: list[str] = []
    required_top = (
        "schema_version",
        "project",
        "suite_id",
        "category",
        "name",
        "description",
        "generated_at",
        "git_sha",
        "methodology",
        "environment",
        "results",
    )
    for key in required_top:
        if key not in suite:
            errors.append(f"missing top-level key: {key}")
    if suite.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"unexpected schema_version: {suite.get('schema_version')!r}")
    if suite.get("category") not in ("compilers", "ci-workloads", "storage-cache", "reliability"):
        errors.append(f"invalid category: {suite.get('category')!r}")

    meth = suite.get("methodology") or {}
    for key in ("scoring_kind", "ceiling_ms", "weights", "mode", "disclosure"):
        if key not in meth:
            errors.append(f"missing methodology.{key}")
    weights = meth.get("weights") or {}
    if weights != SCORING_WEIGHTS:
        errors.append(f"weights mismatch: {weights!r} != {SCORING_WEIGHTS!r}")

    env = suite.get("environment") or {}
    for key in ("os", "arch", "cpu_cores", "ram_gib", "notes"):
        if key not in env:
            errors.append(f"missing environment.{key}")

    required_res = (
        "provider",
        "mode",
        "warmth",
        "sample_count",
        "success_count",
        "success_rate",
        "composite_score",
        "summary",
        "phases",
        "capabilities",
        "iterations",
        "skipped",
        "skip_reason",
    )
    for idx, res in enumerate(suite.get("results") or []):
        for key in required_res:
            if key not in res:
                errors.append(f"results[{idx}] missing key: {key}")
        if res.get("warmth") not in ("cold", "warm", "mixed"):
            errors.append(f"results[{idx}] invalid warmth: {res.get('warmth')!r}")
        summ = res.get("summary") or {}
        for skey in ("min_ms", "median_ms", "p95_ms", "p99_ms", "max_ms", "mean_ms"):
            if skey not in summ:
                errors.append(f"results[{idx}].summary missing key: {skey}")
        for it_idx, it in enumerate(res.get("iterations") or []):
            for ikey in ("index", "duration_ms", "phases_ms", "error", "timestamp_utc"):
                if ikey not in it:
                    errors.append(f"results[{idx}].iterations[{it_idx}] missing key: {ikey}")

    return errors


def validate_bundle_extensions(bundle: dict[str, Any]) -> list[str]:
    """Validate 100% ComputeSDK coverage inventory and multi-provider attribution."""
    errors: list[str] = []
    cov = bundle.get("computesdk_coverage")
    if not isinstance(cov, dict):
        return ["missing computesdk_coverage section"]
    tests = cov.get("tests") or []
    if cov.get("total_upstream_tests") != len(tests) or len(tests) != 46:
        errors.append(f"expected 46 upstream ComputeSDK tests, got {len(tests)}")
    if cov.get("coverage_percent") != 100.0:
        errors.append(f"expected 100.0% coverage, got {cov.get('coverage_percent')!r}")
    seen_paths: set[str] = set()
    valid_statuses = {"implemented_measured", "runwarden_mapped", "non_applicable"}
    status_counts = {k: 0 for k in valid_statuses}
    for t in tests:
        p = t.get("upstream_path", "")
        if not p or p in seen_paths:
            errors.append(f"missing or duplicate upstream_path: {p!r}")
        seen_paths.add(p)
        st = t.get("status")
        if st not in valid_statuses:
            errors.append(f"invalid status {st!r} for {p}")
        else:
            status_counts[st] += 1
        if not t.get("rationale"):
            errors.append(f"missing rationale for {p}")
    if cov.get("counts") != status_counts:
        errors.append(f"coverage counts mismatch: {cov.get('counts')} != {status_counts}")

    mp = bundle.get("multi_provider_comparisons")
    if not isinstance(mp, dict):
        errors.append("missing multi_provider_comparisons section")
        return errors
    providers = mp.get("providers") or []
    pids = {p.get("provider_id") for p in providers}
    required_pids = {
        "inix-local-linux",
        GITHUB_CI_RUN_53188468551["provider"],
        "apple-m3max-xcode27.3",
        RUNWARDEN_CONTROLLED_EXEC_BASELINES["provider"],
        COMPUTESDK_PUBLIC_BASELINES["provider_group"],
    }
    missing = required_pids - pids
    if missing:
        errors.append(f"missing multi-provider entries: {sorted(missing)}")
    for p in providers:
        for req_k in ("provider_id", "label", "captured_at", "source", "disclosure"):
            if not p.get(req_k):
                errors.append(f"provider {p.get('provider_id')!r} missing {req_k}")

    pub = mp.get("computesdk_public_baselines") or {}
    if not pub.get("disclosure") or "NOT executed on our local host" not in pub["disclosure"]:
        errors.append("computesdk_public_baselines missing explicit non-local disclosure")
    return errors


def print_summary_table(bundle: dict[str, Any]) -> None:
    print(f"iNIX ComputeSDK-Structured Benchmark Summary ({bundle['schema_version']}, commit {bundle['git_sha'][:12]})")
    cov = bundle.get("computesdk_coverage") or {}
    if cov:
        c = cov.get("counts", {})
        print(
            f"ComputeSDK Coverage: {cov.get('total_upstream_tests', 0)}/{cov.get('total_upstream_tests', 0)} (100.0%) — "
            f"{c.get('implemented_measured', 0)} Implemented & Measured, "
            f"{c.get('runwarden_mapped', 0)} Runwarden-Mapped, "
            f"{c.get('non_applicable', 0)} Explicitly Non-Applicable"
        )
    print(
        f"{'Suite':<30} {'Provider':<24} {'Warmth':<6} {'N':>3} {'Pass':>6} "
        f"{'p50 ms':>8} {'p95 ms':>8} {'p99 ms':>8} {'Min':>7} {'Max':>7} {'Score':>7} {'vs M3 Max':>9}"
    )
    print("-" * 134)
    for suite in bundle["suites"]:
        if suite["category"] == "reliability":
            continue
        for res in suite["results"]:
            s = res["summary"]
            is_median_only = bool(res["capabilities"].get("median_only_baseline"))
            is_mac = res["provider"] == "apple-m3max-xcode27.3"
            speedup = res["capabilities"].get("speedup_vs_m3max")
            sp_str = f"{speedup:.2f}x" if isinstance(speedup, (int, float)) else ("1.00x" if is_mac else "-")
            min_str = "    n/a" if is_median_only else f"{s['min_ms']:>7.3f}"
            max_str = "    n/a" if is_median_only else f"{s['max_ms']:>7.3f}"
            print(
                f"{suite['suite_id']:<30} {res['provider']:<24} {res['warmth']:<6} "
                f"{res['sample_count']:>3} {res['success_rate'] * 100:>5.1f}% "
                f"{s['median_ms']:>8.3f} {s['p95_ms']:>8.3f} {s['p99_ms']:>8.3f} "
                f"{min_str} {max_str} {res['composite_score']:>7.2f} {sp_str:>9}"
            )


def run_self_test() -> int:
    """Deterministic offline self-tests for scoring, new suites, coverage, and multi-provider attribution."""
    # 1. Nearest-rank percentile and summary math on known sorted distribution (N=15 and N=20).
    vals15 = [float(i) for i in range(1, 16)]
    s15 = compute_summary(vals15)
    assert s15["min_ms"] == 1.0 and s15["median_ms"] == 8.0 and s15["p95_ms"] == 15.0 and s15["p99_ms"] == 15.0

    vals20 = [float(i * 10) for i in range(1, 21)]
    s20 = compute_summary(vals20)
    assert s20["median_ms"] == 105.0 and s20["p95_ms"] == 190.0 and s20["p99_ms"] == 200.0

    # 2. Composite score matches exact ComputeSDK formula.
    s_const = compute_summary([200.0] * 10)
    assert compute_composite_score(s_const, 1.0, 10000.0) == 98.0
    s_mix = {"min_ms": 50.0, "median_ms": 100.0, "p95_ms": 200.0, "p99_ms": 500.0, "max_ms": 500.0, "mean_ms": 120.0}
    assert compute_composite_score(s_mix, 1.0, 1000.0) == 81.5
    assert compute_composite_score(s_mix, 0.5, 1000.0) == 40.75
    assert compute_composite_score(compute_summary([1500.0, 2000.0, 3000.0]), 1.0, 1000.0) == 0.0
    assert compute_composite_score(s_mix, 0.0, 1000.0) == 0.0

    # 3. Failure accounting excludes failed durations from latency summary.
    iters_with_failures = [
        {"index": 0, "duration_ms": 10.0, "phases_ms": {"compile_ms": 10.0}, "error": None, "timestamp_utc": "2027-01-01T00:00:00Z"},
        {"index": 1, "duration_ms": 12.0, "phases_ms": {"compile_ms": 12.0}, "error": None, "timestamp_utc": "2027-01-01T00:00:01Z"},
        {"index": 2, "duration_ms": 14.0, "phases_ms": {"compile_ms": 14.0}, "error": None, "timestamp_utc": "2027-01-01T00:00:02Z"},
        {"index": 3, "duration_ms": 5.0, "phases_ms": {"compile_ms": 5.0}, "error": "sha256 mismatch", "timestamp_utc": "2027-01-01T00:00:03Z"},
    ]
    res_fail = build_result_entry(
        provider="inix-linux-go",
        mode="sequential",
        warmth="warm",
        iterations=iters_with_failures,
        ceiling_ms=1000.0,
    )
    assert res_fail["success_rate"] == 0.75 and res_fail["summary"]["min_ms"] == 10.0 and res_fail["composite_score"] == 74.04

    # 4. Cold vs warm separation and strict schema validation.
    cold_entry = build_result_entry(
        provider="inix-linux-go",
        mode="sequential",
        warmth="cold",
        iterations=[{"index": i, "duration_ms": 20.0 + i, "phases_ms": {"compile_ms": 20.0 + i}, "error": None, "timestamp_utc": "2027-01-01T00:00:00Z"} for i in range(5)],
        ceiling_ms=1000.0,
    )
    warm_entry = build_result_entry(
        provider="inix-linux-go",
        mode="sequential",
        warmth="warm",
        iterations=[{"index": i, "duration_ms": 5.0 + i * 0.5, "phases_ms": {"compile_ms": 5.0 + i * 0.5}, "error": None, "timestamp_utc": "2027-01-01T00:00:05Z"} for i in range(5)],
        ceiling_ms=1000.0,
    )
    assert warm_entry["summary"]["median_ms"] < cold_entry["summary"]["median_ms"]
    suite = make_suite(
        suite_id="inix-compiler-selftest",
        category="compilers",
        name="Self-Test Suite",
        description="Synthetic suite verifying dynacom.benchmark.v1 conformance.",
        generated_at="2027-01-01T00:00:00Z",
        git_sha="a" * 40,
        environment={"os": "Linux test", "arch": "x86_64", "cpu_cores": 4, "ram_gib": 16.0, "notes": "self-test"},
        ceiling_ms=1000.0,
        mode="sequential",
        disclosure="Synthetic self-test disclosure.",
        results=[warm_entry, cold_entry],
    )
    assert not validate_suite_schema(suite)

    # 5. Checked-in manifests match across all 6 compilers + GitHub CI run 53188468551 entries.
    oracle_doc = _load_json(ORACLE_DIGESTS_PATH)
    baseline_doc = _load_json(BASELINE_PATH)
    for tool, _, _, parity_kind in COMPILER_TOOLS:
        o_sha = oracle_doc["oracles"][tool]["expected_sha256_by_xcode"][XCODE_VERSION]
        b_sha = baseline_doc["oracles"][tool]["mac_sha256"]
        assert SHA256_RE.fullmatch(b_sha) and o_sha == b_sha
        mac_ms = float(baseline_doc["oracles"][tool]["mac_ms"])
        ci_ms = float(GITHUB_CI_RUN_53188468551["median_ms_by_tool"][tool])
        assert mac_ms > 0.0 and ci_ms > 0.0
        gh_res = build_github_ci_baseline_result(
            tool=tool,
            ci_ms=ci_ms,
            mac_ms=mac_ms,
            expected_sha256=b_sha,
            parity_kind=parity_kind,
            ceiling_ms=COMPILER_CEILING_MS,
        )
        assert gh_res["capabilities"]["median_only_baseline"] is True
        assert gh_res["capabilities"]["ci_run_id"] == 53188468551
        assert gh_res["capabilities"]["speedup_vs_m3max"] > 1.0

    # 6. Reject non-finite values.
    for bad in (float("nan"), float("inf"), -1.0):
        try:
            compute_summary([bad])
            raise AssertionError(f"Expected ValueError for {bad!r}")
        except ValueError:
            pass

    # 7. Error path sanitisation removes local tmp and repo paths cleanly.
    san = _sanitize_error_text(
        f"failed opening {REPO_ROOT}/scripts/foo.py and /tmp/inix-bench-123/out.nib",
        tmp_root="/tmp/inix-bench-123",
        repo_root=REPO_ROOT,
    )
    assert REPO_ROOT not in san and "/tmp/inix-bench-123" not in san
    assert "<repo>/scripts/foo.py" in san and "<tmp>/out.nib" in san

    # 8. Exercise new storage I/O, small-file churn, and CPU throughput suites at miniature self-test scale.
    with tempfile.TemporaryDirectory(prefix="inix-bench-selftest-") as st_tmp:
        seq_c, seq_w = _run_fs_sequential_io_suite(
            work_root=st_tmp,
            samples_cold=2,
            samples_warm=2,
            warmups=1,
            ceiling_ms=STORAGE_IO_CEILING_MS,
            payload_bytes=512 * 1024,
        )
        assert seq_c["success_rate"] == 1.0 and seq_w["success_rate"] == 1.0
        assert seq_c["capabilities"]["all_runs_sha256_verified"] is True
        assert seq_c["capabilities"]["write_mb_s"] > 0.0 and seq_w["capabilities"]["read_mb_s"] > 0.0

        sm_c, sm_w = _run_fs_small_files_suite(
            work_root=st_tmp,
            samples_cold=2,
            samples_warm=2,
            warmups=1,
            ceiling_ms=STORAGE_IO_CEILING_MS,
            file_count=16,
            file_bytes=1024,
        )
        assert sm_c["success_rate"] == 1.0 and sm_w["success_rate"] == 1.0
        assert sm_c["capabilities"]["ops_per_sec"] > 0.0

        cpu_c, cpu_w = _run_cpu_throughput_suite(
            work_root=st_tmp,
            samples_cold=2,
            samples_warm=2,
            warmups=1,
            ceiling_ms=COMPUTE_CEILING_MS,
            single_bytes=512 * 1024,
            zlib_bytes=128 * 1024,
            multi_per_worker_bytes=256 * 1024,
        )
        assert cpu_c["success_rate"] == 1.0 and cpu_w["success_rate"] == 1.0
        assert cpu_c["capabilities"]["single_sha256_mb_s"] > 0.0
        assert cpu_w["capabilities"]["multi_sha256_mb_s"] > 0.0

    # 9. Mac baseline disclosures.
    mac_actool = build_mac_baseline_result(
        tool="actool",
        mac_ms=293.955,
        mac_sha256="a" * 64,
        parity_kind="byte_for_byte",
        ceiling_ms=1000.0,
        baseline_host={"hardware": "Apple M3 Max", "os": "macOS 27.3.1", "xcode": "27.3"},
    )
    assert mac_actool["capabilities"]["median_only_baseline"] is True
    assert mac_actool["capabilities"]["includes_partial_info_plist"] is True

    mac_scn = build_mac_baseline_result(
        tool="scntool",
        mac_ms=33.859,
        mac_sha256="b" * 64,
        parity_kind="canonical_content",
        ceiling_ms=1000.0,
        baseline_host={"hardware": "Apple M3 Max", "os": "macOS 27.3.1", "xcode": "27.3"},
    )
    assert "empty-scene fixture (INIXSCN1), not raw .scn bytes" in mac_scn["capabilities"]["parity_scope"]
    assert mac_scn["capabilities"]["includes_partial_info_plist"] is False

    # 10. Full 100% ComputeSDK coverage inventory & multi-provider attribution validation.
    fake_bundle = {
        "computesdk_coverage": build_computesdk_coverage_document(),
        "multi_provider_comparisons": build_multi_provider_comparisons(
            suites=[],
            generated_at="2027-01-02T00:00:00Z",
            git_sha="a" * 40,
            environment={"os": "Linux test", "arch": "x86_64", "cpu_cores": 8, "ram_gib": 32.0, "notes": "self-test"},
        ),
    }
    ext_errs = validate_bundle_extensions(fake_bundle)
    assert not ext_errs, f"Bundle extension validation failed: {ext_errs}"
    assert fake_bundle["computesdk_coverage"]["total_upstream_tests"] == 46
    assert sum(fake_bundle["computesdk_coverage"]["counts"].values()) == 46

    print(
        "OK: computesdk_bench.py --self-test passed "
        "(percentiles, composite scoring, failure accounting, cold/warm separation, "
        "storage I/O, small-file churn, CPU throughput, path sanitisation, fsync/fadvise eviction, "
        "baseline & GitHub CI disclosures, 46/46 ComputeSDK 100% coverage, multi-provider attribution, "
        "dynacom.benchmark.v1 schema, checked-in manifests)"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run ComputeSDK-structured benchmarks for iNIX (dynacom.benchmark.v1).")
    parser.add_argument("--inix-bin", help="Path to built inix binary (defaults to building from repo HEAD).")
    parser.add_argument("--samples", type=int, default=15, help="Number of samples per warmth mode (default: 15).")
    parser.add_argument("--samples-cold", type=int, help="Override cold sample count (defaults to --samples).")
    parser.add_argument("--samples-warm", type=int, help="Override warm sample count (defaults to --samples).")
    parser.add_argument("--warmups", type=int, default=3, help="Number of unmeasured warmups before warm runs (default: 3).")
    parser.add_argument("--output", help="Write full JSON bundle to this path.")
    parser.add_argument("--self-test", action="store_true", help="Run deterministic offline unit tests and exit.")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()

    samples_cold = args.samples_cold if args.samples_cold is not None else args.samples
    samples_warm = args.samples_warm if args.samples_warm is not None else args.samples

    bundle = run_benchmark_suite(
        inix_bin=args.inix_bin,
        samples_cold=samples_cold,
        samples_warm=samples_warm,
        warmups=args.warmups,
    )

    for suite in bundle["suites"]:
        errs = validate_suite_schema(suite)
        if errs:
            raise RuntimeError(f"Suite {suite['suite_id']} failed schema validation: {errs}")
    ext_errs = validate_bundle_extensions(bundle)
    if ext_errs:
        raise RuntimeError(f"Bundle extensions failed validation: {ext_errs}")

    if args.output:
        out_path = os.path.abspath(args.output)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh, indent=2, allow_nan=False)
            fh.write("\n")
        print(f"Wrote {len(bundle['suites'])} suites to {out_path}")

    print_summary_table(bundle)

    failures = [
        f"{suite['suite_id']}/{res['provider']}/{res['warmth']} ({res['success_count']}/{res['sample_count']})"
        for suite in bundle["suites"]
        for res in suite["results"]
        if res["success_rate"] < 1.0
    ]
    if failures:
        print("\nFAILURES:", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
