#!/usr/bin/env python3
"""Standardised Apple/macOS/iOS Build Benchmark Suite (iNIX Anywhere vs macOS CI Platforms).

Conforms to the unified `dynacom.benchmark.v1` schema and ComputeSDK's absolute
latency-ceiling scoring model (60% p50 / 25% p95 / 15% p99, outcome-weighted):

  score(v)        = max(0.0, 100.0 * (1.0 - v / ceiling_ms))
  timing_score    = 0.60 * score(median_ms) + 0.25 * score(p95_ms) + 0.15 * score(p99_ms)
  composite_score = round(timing_score * success_rate * 100.0) / 100.0

Covers:
  1. End-to-End Apple App & Mach-O Build Pipeline (`inix-apple-app-e2e-build`):
     - Verified live GitHub Actions workflow run 52330388366
       (`benchmark-xcode-vs-inix.yml`, commit `bb8397b77ac7`, 2026-12-28) across
       Native macOS (`macos-26-arm64`, Xcode 26.6), iNIX Linux x86-64
       (`ubuntu-latest`, QEMU), and iNIX Linux ARM64 (`ubuntu-24.04-arm`, native dxrun).
     - Live local iNIX Linux execution of the identical `scripts/benchmark/xcode-vs-inix/`
       workload (C/ObjC compile, Embedded Swift compile, Mach-O ARM64 link, `actool`
       asset catalog, ad-hoc Mach-O `codesign` + verify, `dxrun` execution) in both
       cold and warm modes when the public Swift + QEMU host toolchain is available.
  2. Full `.app` Bundle Assembly & Incremental Rebuild (`inix-apple-app-bundle-pipeline`):
     - Live local clean cold build, clean warm build, and warm incremental rebuild
       (single C file edit reusing unchanged Objective-C, Swift, and `Assets.car`
       outputs) producing a `BenchmarkApp.app` bundle whose Mach-O executable is
       ad-hoc signed and verified (no `_CodeSignature/CodeResources` bundle seal).
  3. Structured `platform_comparisons` Matrix (`measured_live` vs
     `published_specs_and_pricing` retrieved `2027-01-02`):
     - Strict honesty rule: never invents latency numbers for platforms not
       measured live. Every unmeasured platform explicitly records
       `measurement_status: "published_specs_and_pricing"` and `latency_ms: null`.

Standard library only. Runs under `python3 -I`.

Usage:
  python3 -I scripts/bench/apple_platform_bench.py --self-test
  python3 -I scripts/bench/apple_platform_bench.py --samples 5 \\
    --output docs/benchmarks/inix-apple-platforms-latest.json
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import platform
import plistlib
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

BENCH_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(BENCH_DIR))
XCODE_VS_INIX_DIR = os.path.join(REPO_ROOT, "scripts", "benchmark", "xcode-vs-inix")
DARWINUSER_DIR = os.path.join(REPO_ROOT, "scripts", "darwinuser")
ASSETS_DIR = os.path.join(REPO_ROOT, "scripts", "assets")

if BENCH_DIR not in sys.path:
    sys.path.insert(0, BENCH_DIR)

SCHEMA_VERSION = "dynacom.benchmark.v1"
PROJECT_ID = "inix"
SCORING_WEIGHTS: dict[str, float] = {"median": 0.60, "p95": 0.25, "p99": 0.15}
APPLE_E2E_CEILING_MS = 5000.0
APPLE_BUNDLE_CEILING_MS = 5000.0
PRICING_RETRIEVAL_DATE = "2027-01-02"

EXPECTED_STDOUT = struct.pack("<II", 0xB7489AC3, 0x0530220E)
EXPECTED_STDOUT_HEX = EXPECTED_STDOUT.hex()
BENCH_BUNDLE_IDENTIFIER = "org.inix.benchmark"
BENCH_DEPLOYMENT = "15.0"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Verified live GitHub Actions workflow run 52330388366
# (`Native macOS (Xcode) vs iNIX on Linux`, 2026-12-28T15:52:07Z).
# All 5 raw samples per runner copied verbatim from uploaded run artifacts.
GITHUB_E2E_RUN_52330388366: dict[str, Any] = {
    "run_id": 52330388366,
    "workflow": ".github/workflows/benchmark-xcode-vs-inix.yml",
    "workflow_name": "Native macOS (Xcode) vs iNIX on Linux",
    "run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/52330388366",
    "commit_sha": "bb8397b77ac7279a1ec57711b45f34635934f1c6",
    "created_at": "2026-12-28T15:52:07Z",
    "completed_at": "2026-12-28T15:53:10Z",
    "workload_sha256": "ec55e090a4a4b641df08ef9eee9fb3ca4eb5cfe5b6aec78d3376b8e7734041bd",
    "stdout_hex": EXPECTED_STDOUT_HEX,
    "colour": "AccentColor #3366ccff",
    "warmups": 1,
    "measured_samples": 5,
    "disclosure": (
        "Verified live GitHub Actions workflow run 52330388366 (commit bb8397b77ac7, 2026-12-28). "
        "Each runner performed 1 unmeasured warm-up followed by 5 clean builds (empty output directory per "
        "sample) using identical source files (C, Objective-C, Swift, Assets.xcassets) to link an ARM64 "
        "Mach-O, compile Assets.car, ad-hoc sign and verify the executable, and run it verifying pixel "
        "checksum c39a48b70e223005. Key methodology differences: (1) Native macOS compiles standard Swift "
        "linking libswiftCore under Xcode 26.6 (17F113) and runs under the macOS loader, whereas Linux "
        "compiles Embedded Swift (`-enable-experimental-feature Embedded`) into a freestanding ARM64 Mach-O "
        "executed under dxrun (QEMU user-mode on x86-64, native on ARM64); (2) the runners use different "
        "hardware (public-repository GitHub-hosted standard Linux runners are 4 vCPU / 16 GB per GitHub's "
        "runner reference, whereas paid per-minute pricing below is quoted for 2 vCPU / 8 GB private-repo "
        "SKUs; run 52330388366 did not log CPU counts directly); (3) per-sample timestamps were not "
        "recorded in the run artefacts (`timestamp_utc: null`), and runner-level timestamps are GitHub job "
        "completion times."
    ),
    "runners": {
        "github-macos-26-arm64-xcode": {
            "host_key": "xcode",
            "label": "GitHub-Hosted macos-latest (macos-26-arm64, Xcode 26.6)",
            "runner_label": "macos-latest",
            "runner_image": "macos-26-arm64 (20261215.0569.1)",
            "job_id": 161847665123,
            "job_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/52330388366/job/161847665123",
            "captured_at": "2026-12-28T15:52:54Z",
            "os": "macOS 26.7.3 (25G342, Darwin 25.6.0)",
            "architecture": "arm64",
            "engine": "native macOS",
            "tools": {
                "clang": "Apple clang version 21.0.0 (clang-2100.1.1.101)",
                "swift": "Apple Swift version 6.3.3 (swiftlang-6.3.3.1.3 clang-2100.1.1.101)",
                "xcode": "Xcode 26.6 (Build 17F113)",
            },
            "resource_sha256": "b87982a8a2360be8d09f55e2cc5fdc44a5ced2ef3c43935092af58c873556d0b",
            "samples_seconds": [
                {"build": 1.392608833, "clang": 0.139827667, "execute": 0.038239333, "link": 0.115561625, "resources": 0.583668542, "sign": 0.054147125, "swift": 0.499247583, "total": 1.430863083},
                {"build": 1.18559525, "clang": 0.089211417, "execute": 0.027382417, "link": 0.100207542, "resources": 0.461465875, "sign": 0.052421291, "swift": 0.482111, "total": 1.212991084},
                {"build": 1.056554833, "clang": 0.054587625, "execute": 0.029770792, "link": 0.08519325, "resources": 0.463851375, "sign": 0.035222083, "swift": 0.4175765, "total": 1.086349916},
                {"build": 1.232728041, "clang": 0.072944209, "execute": 0.02882575, "link": 0.1063325, "resources": 0.5102245, "sign": 0.028025917, "swift": 0.515068917, "total": 1.261563083},
                {"build": 1.139926375, "clang": 0.066037583, "execute": 0.028541041, "link": 0.093839417, "resources": 0.459022834, "sign": 0.024452584, "swift": 0.496450416, "total": 1.168478792},
            ],
        },
        "github-ubuntu-latest-inix-x86_64": {
            "host_key": "linux-x86_64",
            "label": "iNIX on GitHub-Hosted ubuntu-latest (x86_64, QEMU)",
            "runner_label": "ubuntu-latest",
            "runner_image": "ubuntu-26.04 (20261214.36.1)",
            "job_id": 161847664560,
            "job_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/52330388366/job/161847664560",
            "captured_at": "2026-12-28T15:52:53Z",
            "os": "Ubuntu 26.04.1 LTS (Linux 7.0.0-1024-azure)",
            "architecture": "x86_64",
            "engine": "dxrun under QEMU",
            "tools": {
                "clang": "clang version 21.0.0 (swiftlang/llvm-project 51091bd668a6)",
                "lld": "LLD 21.0.0 (swiftlang/llvm-project 51091bd668a6)",
                "swift": "Swift version 6.4.1 (swift-6.4.1-RELEASE)",
                "qemu": "qemu-aarch64 version 10.0.13 (Debian 1:10.0.13+ds-0+deb13u1)",
            },
            "resource_sha256": "78974b3a7bda8b40894092680e66f33a9feaa8882a8c332fd9dbf2c9f62d9b22",
            "samples_seconds": [
                {"build": 0.352320104, "clang": 0.037334175, "execute": 0.043761494, "link": 0.007648044, "resources": 0.041725916, "sign": 0.036284804, "swift": 0.229249067, "total": 0.3960898},
                {"build": 0.339394357, "clang": 0.037171102, "execute": 0.040991339, "link": 0.007376581, "resources": 0.03990415, "sign": 0.036539021, "swift": 0.218313108, "total": 0.380392035},
                {"build": 0.349146639, "clang": 0.03758604, "execute": 0.041550591, "link": 0.007621379, "resources": 0.039821788, "sign": 0.035512023, "swift": 0.228534193, "total": 0.390702509},
                {"build": 0.356575308, "clang": 0.037645328, "execute": 0.046363751, "link": 0.007767398, "resources": 0.041982434, "sign": 0.039449294, "swift": 0.229656403, "total": 0.402945369},
                {"build": 0.366972716, "clang": 0.040788918, "execute": 0.044480153, "link": 0.007855569, "resources": 0.043877235, "sign": 0.037091814, "swift": 0.237277939, "total": 0.411458948},
            ],
        },
        "github-ubuntu-24.04-arm-inix-arm64": {
            "host_key": "linux-arm64",
            "label": "iNIX on GitHub-Hosted ubuntu-24.04-arm (ARM64, native dxrun)",
            "runner_label": "ubuntu-24.04-arm",
            "runner_image": "ubuntu-24.04-arm (20261213.212.1)",
            "job_id": 161847665060,
            "job_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/52330388366/job/161847665060",
            "captured_at": "2026-12-28T15:52:52Z",
            "os": "Ubuntu 24.04 LTS ARM64 (Linux 7.0.0-1020-azure)",
            "architecture": "arm64",
            "engine": "native dxrun",
            "tools": {
                "clang": "clang version 21.0.0 (swiftlang/llvm-project 51091bd668a6)",
                "lld": "LLD 21.0.0 (swiftlang/llvm-project 51091bd668a6)",
                "swift": "Swift version 6.4.1 (swift-6.4.1-RELEASE)",
            },
            "resource_sha256": "78974b3a7bda8b40894092680e66f33a9feaa8882a8c332fd9dbf2c9f62d9b22",
            "samples_seconds": [
                {"build": 0.46829407, "clang": 0.036296274, "execute": 0.015796882, "link": 0.007346745, "resources": 0.065214247, "sign": 0.036188054, "swift": 0.32316505, "total": 0.484096256},
                {"build": 0.473909313, "clang": 0.036920008, "execute": 0.015961543, "link": 0.007281623, "resources": 0.066739918, "sign": 0.034444648, "swift": 0.328425322, "total": 0.489874746},
                {"build": 0.482396235, "clang": 0.036629133, "execute": 0.015841372, "link": 0.0072974, "resources": 0.067140379, "sign": 0.036279937, "swift": 0.334967191, "total": 0.498242175},
                {"build": 0.485010823, "clang": 0.036910983, "execute": 0.015830835, "link": 0.007488863, "resources": 0.067423862, "sign": 0.036493497, "swift": 0.336610689, "total": 0.500845586},
                {"build": 0.474189555, "clang": 0.036548378, "execute": 0.015826131, "link": 0.007233126, "resources": 0.067869805, "sign": 0.036111187, "swift": 0.32634832, "total": 0.490019702},
            ],
        },
    },
}

# Published specs & pricing verified from official vendor documentation on 2027-01-02.
# STRICT HONESTY RULE: latency_ms is ALWAYS null for published_specs_and_pricing rows
# (never invent latency figures for platforms not measured live).
PUBLISHED_CI_PLATFORMS: tuple[dict[str, Any], ...] = (
    {
        "platform_id": "github-actions-ubuntu-latest",
        "vendor": "GitHub Actions",
        "sku": "Linux 2-core x64 (ubuntu-latest, private-repo SKU)",
        "os_family": "Linux",
        "inix_compatible": True,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": "github-ubuntu-latest-inix-x86_64",
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://docs.github.com/en/billing/reference/actions-runner-pricing",
        "hardware": "2 vCPU x86_64, 8 GB RAM (private-repo paid SKU; public-repo ubuntu-latest uses 4 vCPU / 16 GB per GitHub runner reference)",
        "usd_per_min": 0.006,
        "usd_per_1000_min": 6.0,
        "min_commitment": "Per-minute billing (rounded up per job); free on public repositories",
        "billing_model": "Pay-per-minute (actions_linux 2-core private SKU; measured run 52330388366 ran on a public repo, which uses 4 vCPU / 16 GB runners)",
        "latency_ms": None,
        "latency_note": "See measured_live entry github-ubuntu-latest-inix-x86_64 (public-repo run 52330388366 and run 53188468551; public-repo runner size differs from paid 2-core private SKU).",
    },
    {
        "platform_id": "github-actions-ubuntu-arm64",
        "vendor": "GitHub Actions",
        "sku": "Linux 2-core ARM64 (ubuntu-24.04-arm, private-repo SKU)",
        "os_family": "Linux",
        "inix_compatible": True,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": "github-ubuntu-24.04-arm-inix-arm64",
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://docs.github.com/en/billing/reference/actions-runner-pricing",
        "hardware": "2 vCPU ARM64, 8 GB RAM (private-repo paid SKU; public-repo ubuntu-24.04-arm uses 4 vCPU / 16 GB per GitHub runner reference)",
        "usd_per_min": 0.005,
        "usd_per_1000_min": 5.0,
        "min_commitment": "Per-minute billing (rounded up per job); free on public repositories",
        "billing_model": "Pay-per-minute (actions_linux_arm 2-core private SKU; measured run 52330388366 ran on a public repo, which uses 4 vCPU / 16 GB runners)",
        "latency_ms": None,
        "latency_note": "See measured_live entry github-ubuntu-24.04-arm-inix-arm64 (public-repo run 52330388366; public-repo runner size differs from paid 2-core private SKU).",
    },
    {
        "platform_id": "runwarden-self-hosted-linux",
        "vendor": "Self-Hosted Linux (Runwarden Reference)",
        "sku": "Linux k3s Pod (4 vCPU / 4.0 GiB)",
        "os_family": "Linux",
        "inix_compatible": True,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": "runwarden-k3s-runner-4vcpu",
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": None,
        "source_note": "Self-hosted reference (no external vendor price sheet; $0/min SaaS CI surcharge, operator pays underlying cluster hardware and power).",
        "hardware": "4 vCPU / 4.0 GiB cgroup-verified Linux k3s runner pod",
        "usd_per_min": 0.0,
        "usd_per_1000_min": 0.0,
        "min_commitment": "No per-minute SaaS CI fee; amortised underlying Linux cluster hardware and power only",
        "billing_model": "Self-hosted Linux compute ($0/min metered CI surcharge)",
        "latency_ms": None,
        "latency_note": "See measured_live entry runwarden-k3s-runner-4vcpu for controlled 4 vCPU / 4 GiB execution benchmarks.",
    },
    {
        "platform_id": "github-actions-macos-standard",
        "vendor": "GitHub Actions",
        "sku": "macOS 3-4 core (macos-14 / macos-15 / macos-latest)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": "github-macos-26-arm64-xcode",
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://docs.github.com/en/billing/reference/actions-runner-pricing",
        "hardware": "3-core Apple Silicon (M1/M2) or 4-core Intel, 7-14 GiB RAM",
        "usd_per_min": 0.062,
        "usd_per_1000_min": 62.0,
        "min_commitment": "Per-minute billing (rounded up per job); free on public repositories",
        "billing_model": "Pay-per-minute (actions_macos SKU; 10.33x ubuntu-latest rate)",
        "latency_ms": None,
        "latency_note": "See measured_live entry github-macos-26-arm64-xcode (run 52330388366).",
    },
    {
        "platform_id": "github-actions-macos-large",
        "vendor": "GitHub Actions",
        "sku": "macOS 12-core Larger (macos_l)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://docs.github.com/en/billing/reference/actions-runner-pricing",
        "hardware": "12-core Intel macOS larger runner, 30 GiB RAM",
        "usd_per_min": 0.077,
        "usd_per_1000_min": 77.0,
        "min_commitment": "Per-minute billing (no free public-repo allowance on larger runners)",
        "billing_model": "Pay-per-minute (macos_l SKU)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "github-actions-macos-xlarge",
        "vendor": "GitHub Actions",
        "sku": "macOS 5-core M2 Pro Larger (macos_xl)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://docs.github.com/en/billing/reference/actions-runner-pricing",
        "hardware": "5-core Apple Silicon M2 Pro larger runner, 14 GiB RAM",
        "usd_per_min": 0.102,
        "usd_per_1000_min": 102.0,
        "min_commitment": "Per-minute billing (no free public-repo allowance on larger runners)",
        "billing_model": "Pay-per-minute (macos_xl SKU; 17.00x ubuntu-latest rate)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "apple-xcode-cloud-tier1",
        "vendor": "Apple Xcode Cloud",
        "sku": "Xcode Cloud Paid Tier 1 (100 compute hrs/mo)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://developer.apple.com/xcode-cloud/",
        "hardware": "Apple-managed cloud macOS runners (exact vCPU/RAM specs not published by Apple)",
        "usd_per_min": 0.00833,
        "usd_per_1000_min": 8.33,
        "min_commitment": "$49.99/mo subscription (+ $99/yr Apple Developer Program); 25 hrs/mo included free",
        "billing_model": "Monthly compute-hour subscription (effective $0.00833/min at 100% utilisation; 250 hr tier $99.99/mo = $0.00667/min)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "codemagic-mac-mini-m2",
        "vendor": "Codemagic",
        "sku": "Apple Silicon Mac mini M2 (PAYG)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://codemagic.io/pricing/",
        "hardware": "Apple M2 Mac mini (fixed unlimited annual plan: $3,990/yr, 3 concurrencies)",
        "usd_per_min": 0.095,
        "usd_per_1000_min": 95.0,
        "min_commitment": "Pay-as-you-go per minute (250 free M2 mins/mo on personal tier); extra concurrency $49/mo",
        "billing_model": "Pay-per-minute ($0.095/min; 15.83x GitHub ubuntu-latest rate)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "codemagic-mac-mini-m4",
        "vendor": "Codemagic",
        "sku": "Apple Silicon Mac mini M4 (PAYG)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://codemagic.io/pricing/",
        "hardware": "Apple M4 Mac mini (fixed unlimited annual: $5,400/yr; Mac Studio M4 Max fixed annual: $9,000/yr)",
        "usd_per_min": 0.114,
        "usd_per_1000_min": 114.0,
        "min_commitment": "Pay-as-you-go per minute; extra concurrency $49/mo",
        "billing_model": "Pay-per-minute ($0.114/min; 19.00x GitHub ubuntu-latest rate)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "bitrise-macos-medium",
        "vendor": "Bitrise",
        "sku": "macOS Medium (M4 / M2 Pro Medium)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://bitrise.io/pricing",
        "hardware": "M4 Medium (5 CPU @ 4.4 GHz, 6 GB RAM) or M2 Pro Medium (4 CPU @ 3.7 GHz, 6 GB RAM)",
        "usd_per_min": 0.0072,
        "usd_per_1000_min": 7.2,
        "min_commitment": "Published per-minute unit rate; Hobby plan free with PAYG cap, Starter from $89-$99/mo",
        "billing_model": "Published per-minute platform rate ($0.0072/min base)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "bitrise-macos-m4pro-large",
        "vendor": "Bitrise",
        "sku": "macOS 4Large (M4 Pro Large)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://bitrise.io/pricing",
        "hardware": "Apple M4 Pro Large (7 CPU @ 4.52 GHz, 27 GB RAM); 4X Large 14 CPU / 54 GB is $0.0293/min",
        "usd_per_min": 0.0144,
        "usd_per_1000_min": 14.4,
        "min_commitment": "Published per-minute unit rate; Pro plans from $200-$218/mo, Enterprise custom",
        "billing_model": "Published per-minute platform rate ($0.0144/min; 4X Large $0.0293/min)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "circleci-macos-m4pro-medium",
        "vendor": "CircleCI",
        "sku": "macOS m4pro.medium (200 credits/min)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://circleci.com/pricing/price-list/",
        "hardware": "Apple M4 Pro VM (6 vCPU, 28 GB RAM)",
        "usd_per_min": 0.12,
        "usd_per_1000_min": 120.0,
        "min_commitment": "Per-second credit billing (200 credits/min @ $0.0006/credit = $15 per 25k credits; 30k free credits/mo)",
        "billing_model": "Credit-based ($0.120/min; 20.00x GitHub ubuntu-latest rate)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "circleci-macos-m4pro-large",
        "vendor": "CircleCI",
        "sku": "macOS m4pro.large (400 credits/min)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://circleci.com/pricing/price-list/",
        "hardware": "Apple M4 Pro VM (12 vCPU, 56 GB RAM)",
        "usd_per_min": 0.24,
        "usd_per_1000_min": 240.0,
        "min_commitment": "Per-second credit billing (400 credits/min @ $0.0006/credit; 30k free credits/mo)",
        "billing_model": "Credit-based ($0.240/min; 40.00x GitHub ubuntu-latest rate)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "aws-ec2-mac2-metal",
        "vendor": "AWS EC2 Mac",
        "sku": "mac2.metal Dedicated Host (M1, us-east-1)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://aws.amazon.com/ec2/dedicated-hosts/pricing/",
        "hardware": "Apple M1 Mac mini bare-metal Dedicated Host (8 cores, 16 GiB RAM, 10 Gbps)",
        "usd_per_min": 0.01083,
        "usd_per_1000_min": 10.83,
        "min_commitment": "Strict 24-hour minimum allocation ($15.60 min per host allocation; $0.650/hr us-east-1 On-Demand, ~$475/mo continuous; EBS extra)",
        "billing_model": "Dedicated Host hourly ($0.650/hr us-east-1 On-Demand; effective $/min assumes 100% continuous utilisation)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "aws-ec2-mac2-m2-metal",
        "vendor": "AWS EC2 Mac",
        "sku": "mac2-m2.metal Dedicated Host (M2, us-east-1)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://aws.amazon.com/ec2/dedicated-hosts/pricing/",
        "hardware": "Apple M2 Mac mini bare-metal Dedicated Host (8 cores, 24 GiB RAM, 10 Gbps)",
        "usd_per_min": 0.01463,
        "usd_per_1000_min": 14.63,
        "min_commitment": "Strict 24-hour minimum allocation ($21.07 min per host allocation; $0.878/hr us-east-1 On-Demand, ~$641/mo continuous; EBS extra)",
        "billing_model": "Dedicated Host hourly ($0.878/hr us-east-1 On-Demand; effective $/min assumes 100% continuous utilisation)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
    {
        "platform_id": "aws-ec2-mac2-m2pro-metal",
        "vendor": "AWS EC2 Mac",
        "sku": "mac2-m2pro.metal Dedicated Host (M2 Pro, us-east-1)",
        "os_family": "macOS",
        "inix_compatible": False,
        "measurement_status": "published_specs_and_pricing",
        "measured_live_ref": None,
        "retrieved_at": PRICING_RETRIEVAL_DATE,
        "source_url": "https://aws.amazon.com/ec2/dedicated-hosts/pricing/",
        "hardware": "Apple M2 Pro Mac mini bare-metal Dedicated Host (12 cores, 32 GiB RAM, 10 Gbps)",
        "usd_per_min": 0.026,
        "usd_per_1000_min": 26.0,
        "min_commitment": "Strict 24-hour minimum allocation ($37.44 min per host allocation; $1.560/hr us-east-1 On-Demand, ~$1,139/mo continuous; EBS extra)",
        "billing_model": "Dedicated Host hourly ($1.560/hr us-east-1 On-Demand; effective $/min assumes 100% continuous utilisation)",
        "latency_ms": None,
        "latency_note": "Published pricing and specs only; not measured live by iNIX.",
    },
)


def round2(value: float) -> float:
    return round(float(value), 2)


def round3(value: float) -> float:
    return round(float(value), 3)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def nearest_rank_percentile(sorted_values: list[float], p: float) -> float:
    n = len(sorted_values)
    if n == 0:
        return 0.0
    if p <= 0.0:
        return sorted_values[0]
    if p >= 100.0:
        return sorted_values[-1]
    idx = max(0, min(n - 1, math.ceil((p / 100.0) * n) - 1))
    return sorted_values[idx]


def compute_summary(durations_ms: list[float]) -> dict[str, float | None]:
    if not durations_ms:
        return {
            "min_ms": None,
            "median_ms": None,
            "p95_ms": None,
            "p99_ms": None,
            "max_ms": None,
            "mean_ms": None,
        }
    vals = sorted(float(v) for v in durations_ms)
    for v in vals:
        if not math.isfinite(v) or v < 0.0:
            raise ValueError(f"Invalid non-finite or negative duration: {v!r}")
    return {
        "min_ms": round3(vals[0]),
        "median_ms": round3(float(statistics.median(vals))),
        "p95_ms": round3(nearest_rank_percentile(vals, 95.0)),
        "p99_ms": round3(nearest_rank_percentile(vals, 99.0)),
        "max_ms": round3(vals[-1]),
        "mean_ms": round3(float(statistics.fmean(vals))),
    }


def compute_composite_score(
    summary: dict[str, float | None],
    success_rate: float,
    ceiling_ms: float,
) -> float:
    if ceiling_ms <= 0.0:
        raise ValueError(f"ceiling_ms must be > 0, got {ceiling_ms!r}")
    if success_rate <= 0.0:
        return 0.0
    med = summary.get("median_ms")
    if med is None:
        return 0.0
    p95 = summary.get("p95_ms")
    p99 = summary.get("p99_ms")
    if p95 is None:
        p95 = med
    if p99 is None:
        p99 = med

    def _score(v: float) -> float:
        return max(0.0, 100.0 * (1.0 - float(v) / float(ceiling_ms)))

    timing_score = (
        SCORING_WEIGHTS["median"] * _score(float(med))
        + SCORING_WEIGHTS["p95"] * _score(float(p95))
        + SCORING_WEIGHTS["p99"] * _score(float(p99))
    )
    clamped_rate = max(0.0, min(1.0, float(success_rate)))
    return round(timing_score * clamped_rate * 100.0) / 100.0


def _advise_dontneed(paths: list[str]) -> dict[str, Any]:
    supported = hasattr(os, "posix_fadvise") and hasattr(os, "POSIX_FADV_DONTNEED")
    advised = 0
    failed = 0
    if not supported:
        return {"supported": False, "advised_files": 0, "failed_files": 0, "advice_accepted": False}

    def _advise_file(full: str) -> None:
        nonlocal advised, failed
        try:
            fd = os.open(full, os.O_RDONLY)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
                advised += 1
            finally:
                os.close(fd)
        except OSError:
            failed += 1

    for path in paths:
        if not path:
            continue
        if os.path.isdir(path):
            for dirpath, _, filenames in os.walk(path):
                for fn in filenames:
                    _advise_file(os.path.join(dirpath, fn))
        elif os.path.isfile(path):
            _advise_file(path)
    return {
        "supported": True,
        "advised_files": advised,
        "failed_files": failed,
        "advice_accepted": advised > 0 and failed == 0,
    }


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _dir_sha256(root: str) -> str:
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            h.update(rel.encode("utf-8") + b"\0")
            h.update(_file_sha256(full).encode("ascii") + b"\n")
    return h.hexdigest()


def _workload_hash() -> str:
    here = Path(XCODE_VS_INIX_DIR)
    catalogue = here / "Assets.xcassets"
    digest = hashlib.sha256()
    for path in sorted(
        [here / name for name in ("main.c", "pixel.m", "palette.swift", "start.S")]
        + list(catalogue.rglob("Contents.json"))
    ):
        digest.update(str(path.relative_to(here)).encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _check_car_resource(car_path: Path) -> str:
    if ASSETS_DIR not in sys.path:
        sys.path.insert(0, ASSETS_DIR)
    import car  # type: ignore  # noqa: E402

    data = car_path.read_bytes()
    renditions = car.parse(data)["renditions"]
    if len(renditions) != 1 or renditions[0]["facet"] != "AccentColor" or renditions[0]["layout"] != 1009:
        raise ValueError("expected exactly one AccentColor rendition")
    bom = car.Bom(data)
    value = bom.block(bom.tree("RENDITIONS")[0][1])
    colour = struct.unpack_from("<4d", value, len(value) - 32)
    if tuple(round(v, 6) for v in colour) != (0.2, 0.4, 0.8, 1.0):
        raise ValueError(f"wrong AccentColor components: {colour!r}")
    return hashlib.sha256(data).hexdigest()


def _resolve_toolchain(toolchain_dir: str | None) -> tuple[dict[str, str], dict[str, str]] | tuple[None, None]:
    """Locate clang, swiftc, ld64.lld, and qemu-aarch64 (on x86_64) without hardcoding host paths."""
    env = os.environ.copy()
    for key in list(env):
        if key.startswith("DXRUN_") or key in ("DXTRAP", "QEMU_CPU", "SDKROOT"):
            env.pop(key)

    arch = platform.machine().lower()
    if arch == "aarch64":
        arch = "arm64"
    linux_arch = "aarch64" if arch == "arm64" else "x86_64"

    tdir = toolchain_dir or os.environ.get("INIX_APPLE_TOOLCHAIN_DIR")
    if tdir and os.path.isdir(tdir):
        tpath = Path(tdir)
        # Support either <dir>/usr/bin or <dir>/swift-*/usr/bin
        bin_dirs: list[str] = []
        if (tpath / "usr" / "bin").is_dir():
            bin_dirs.append(str(tpath / "usr" / "bin"))
        for child in sorted(tpath.glob("swift-*/usr/bin")):
            if child.is_dir():
                bin_dirs.append(str(child))
        if bin_dirs:
            env["PATH"] = os.pathsep.join(bin_dirs + [env.get("PATH", "")])
        lib_dirs = [
            str(p)
            for p in (
                tpath / "usr" / "lib" / f"{linux_arch}-linux-gnu",
                tpath / "lib" / f"{linux_arch}-linux-gnu",
            )
            if p.is_dir()
        ]
        if lib_dirs:
            existing_ld = env.get("LD_LIBRARY_PATH", "")
            env["LD_LIBRARY_PATH"] = os.pathsep.join(lib_dirs + ([existing_ld] if existing_ld else []))
        qemu_cand = tpath / "usr" / "bin" / "qemu-aarch64"
        if arch == "x86_64" and qemu_cand.is_file() and os.access(qemu_cand, os.X_OK):
            env["QEMU"] = str(qemu_cand)

    clang = shutil.which("clang", path=env.get("PATH"))
    swiftc = shutil.which("swiftc", path=env.get("PATH"))
    lld = shutil.which("ld64.lld", path=env.get("PATH"))
    if not (clang and swiftc and lld):
        return None, None
    tools: dict[str, str] = {"clang": clang, "swiftc": swiftc, "lld": lld}
    if arch == "x86_64":
        qemu = env.get("QEMU") or shutil.which("qemu-aarch64", path=env.get("PATH"))
        if not (qemu and os.path.isfile(qemu) and os.access(qemu, os.X_OK)):
            return None, None
        env["QEMU"] = qemu
        tools["qemu"] = qemu
    else:
        env.pop("QEMU", None)
    return tools, env


def _build_result_from_iterations(
    *,
    provider: str,
    mode: str,
    warmth: str,
    iterations: list[dict[str, Any]],
    ceiling_ms: float,
    capabilities: dict[str, Any],
    skipped: bool = False,
    skip_reason: str | None = None,
) -> dict[str, Any]:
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
    phases = {k: round3(float(statistics.median(vals))) for k, vals in sorted(phase_buckets.items()) if vals}

    return {
        "provider": provider,
        "mode": mode,
        "warmth": warmth,
        "ceiling_ms": float(ceiling_ms),
        "sample_count": sample_count,
        "success_count": success_count,
        "success_rate": success_rate,
        "composite_score": composite_score,
        "summary": summary,
        "phases": phases,
        "capabilities": capabilities,
        "iterations": iterations,
        "skipped": skipped,
        "skip_reason": skip_reason,
    }


def build_github_e2e_results(ceiling_ms: float = APPLE_E2E_CEILING_MS) -> list[dict[str, Any]]:
    """Build verified `dynacom.benchmark.v1` result entries from live CI run 52330388366."""
    runners = GITHUB_E2E_RUN_52330388366["runners"]
    xcode_samples = runners["github-macos-26-arm64-xcode"]["samples_seconds"]
    xcode_total_med_ms = float(statistics.median(s["total"] * 1000.0 for s in xcode_samples))
    xcode_build_med_ms = float(statistics.median(s["build"] * 1000.0 for s in xcode_samples))

    order = (
        "github-ubuntu-latest-inix-x86_64",
        "github-ubuntu-24.04-arm-inix-arm64",
        "github-macos-26-arm64-xcode",
    )
    entries: list[dict[str, Any]] = []
    for provider_id in order:
        r = runners[provider_id]
        iters: list[dict[str, Any]] = []
        for idx, s in enumerate(r["samples_seconds"]):
            total_ms = round3(s["total"] * 1000.0)
            iters.append(
                {
                    "index": idx,
                    "duration_ms": total_ms,
                    "phases_ms": {
                        "clang_ms": round3(s["clang"] * 1000.0),
                        "swift_ms": round3(s["swift"] * 1000.0),
                        "link_ms": round3(s["link"] * 1000.0),
                        "resources_ms": round3(s["resources"] * 1000.0),
                        "sign_ms": round3(s["sign"] * 1000.0),
                        "build_ms": round3(s["build"] * 1000.0),
                        "execute_ms": round3(s["execute"] * 1000.0),
                        "total_ms": total_ms,
                    },
                    "error": None,
                    "timestamp_utc": None,
                    "timestamp_note": "Per-sample timestamps not recorded in run 52330388366 artefacts; see capabilities.job_completed_at.",
                    "sha256": r["resource_sha256"],
                }
            )
        build_med_ms = float(statistics.median(s["build"] * 1000.0 for s in r["samples_seconds"]))
        total_med_ms = float(statistics.median(s["total"] * 1000.0 for s in r["samples_seconds"]))
        caps: dict[str, Any] = {
            "workload": "apple-app-e2e-build",
            "measurement_status": "measured_live",
            "runner_label": r["runner_label"],
            "runner_image": r["runner_image"],
            "os": r["os"],
            "architecture": r["architecture"],
            "engine": r["engine"],
            "tools": dict(r["tools"]),
            "ci_run_id": GITHUB_E2E_RUN_52330388366["run_id"],
            "ci_job_id": r["job_id"],
            "ci_run_url": GITHUB_E2E_RUN_52330388366["run_url"],
            "ci_job_url": r["job_url"],
            "ci_commit_sha": GITHUB_E2E_RUN_52330388366["commit_sha"],
            "job_completed_at": r["captured_at"],
            "captured_at": r["captured_at"],
            "captured_at_note": "GitHub Actions job completion time; per-sample timestamps were not recorded in the uploaded run artefacts.",
            "workload_sha256": GITHUB_E2E_RUN_52330388366["workload_sha256"],
            "stdout_hex": GITHUB_E2E_RUN_52330388366["stdout_hex"],
            "signature_verified": True,
            "warmups_discarded": GITHUB_E2E_RUN_52330388366["warmups"],
            "build_median_ms": round3(build_med_ms),
            "total_median_ms": round3(total_med_ms),
            "build_speedup_vs_macos_xcode": round2(xcode_build_med_ms / build_med_ms),
            "total_speedup_vs_macos_xcode": round2(xcode_total_med_ms / total_med_ms),
            "baseline_reference": provider_id == "github-macos-26-arm64-xcode",
        }
        entries.append(
            _build_result_from_iterations(
                provider=provider_id,
                mode="sequential",
                warmth="warm",
                iterations=iters,
                ceiling_ms=ceiling_ms,
                capabilities=caps,
            )
        )
    return entries


def _run_local_apple_e2e_and_bundle(
    *,
    samples_cold: int,
    samples_warm: int,
    warmups: int,
    toolchain_dir: str | None,
    e2e_ceiling_ms: float = APPLE_E2E_CEILING_MS,
    bundle_ceiling_ms: float = APPLE_BUNDLE_CEILING_MS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
    """Execute live local Apple E2E Mach-O build and `.app` bundle + incremental rebuild suites."""
    tools, env = _resolve_toolchain(toolchain_dir)
    arch = platform.machine().lower()
    if arch == "aarch64":
        arch = "arm64"
    local_provider = f"inix-local-linux-{arch}"

    if not tools or env is None:
        reason = "public Swift/clang/ld64.lld/qemu-aarch64 cross-toolchain not found on PATH or --toolchain-dir"
        skip_e2e = [
            _build_result_from_iterations(
                provider=local_provider,
                mode="sequential",
                warmth="warm",
                iterations=[],
                ceiling_ms=e2e_ceiling_ms,
                capabilities={"workload": "apple-app-e2e-build", "measurement_status": "skipped"},
                skipped=True,
                skip_reason=reason,
            )
        ]
        skip_bundle = [
            _build_result_from_iterations(
                provider=local_provider,
                mode="sequential",
                warmth="warm",
                iterations=[],
                ceiling_ms=bundle_ceiling_ms,
                capabilities={"workload": "apple-app-bundle-pipeline", "measurement_status": "skipped"},
                skipped=True,
                skip_reason=reason,
            )
        ]
        return skip_e2e, skip_bundle, None

    if XCODE_VS_INIX_DIR not in sys.path:
        sys.path.insert(0, XCODE_VS_INIX_DIR)
    from standalone import make_static  # type: ignore  # noqa: E402

    def _run_cmd(argv: list[str], cwd: str | None = None, run_env: dict[str, str] | None = None) -> bytes:
        proc = subprocess.run(argv, cwd=cwd, env=run_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        if proc.returncode != 0:
            err = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"command {os.path.basename(argv[0])} failed (exit {proc.returncode}): {err[:240]}")
        return proc.stdout

    clang = tools["clang"]
    swiftc = tools["swiftc"]
    lld = tools["lld"]
    tool_versions: dict[str, str] = {
        "clang": _run_cmd([clang, "--version"], run_env=env).decode("utf-8", "replace").splitlines()[0],
        "swift": _run_cmd([swiftc, "--version"], run_env=env).decode("utf-8", "replace").splitlines()[0],
        "lld": _run_cmd([lld, "--version"], run_env=env).decode("utf-8", "replace").splitlines()[0],
    }
    if "qemu" in tools:
        tool_versions["qemu"] = _run_cmd([tools["qemu"], "--version"], run_env=env).decode("utf-8", "replace").splitlines()[0]

    xcode_samples = GITHUB_E2E_RUN_52330388366["runners"]["github-macos-26-arm64-xcode"]["samples_seconds"]
    xcode_build_med_ms = float(statistics.median(s["build"] * 1000.0 for s in xcode_samples))
    xcode_total_med_ms = float(statistics.median(s["total"] * 1000.0 for s in xcode_samples))

    maccar_py = os.path.join(ASSETS_DIR, "maccar.py")
    adhocsign_py = os.path.join(DARWINUSER_DIR, "adhocsign.py")
    catalogue_dir = os.path.join(XCODE_VS_INIX_DIR, "Assets.xcassets")
    main_c = os.path.join(XCODE_VS_INIX_DIR, "main.c")
    pixel_m = os.path.join(XCODE_VS_INIX_DIR, "pixel.m")
    palette_swift = os.path.join(XCODE_VS_INIX_DIR, "palette.swift")
    start_s = os.path.join(XCODE_VS_INIX_DIR, "start.S")
    w_hash = _workload_hash()

    evict_targets = [clang, swiftc, lld, main_c, pixel_m, palette_swift, catalogue_dir, maccar_py, adhocsign_py]
    if "qemu" in tools:
        evict_targets.append(tools["qemu"])

    with tempfile.TemporaryDirectory(prefix="inix-apple-e2e-") as tmp:
        root = Path(tmp)
        env["CC"] = clang
        env["DXRUN"] = str(root / "dxrun")
        env["QEMU_LD_PREFIX"] = "/"
        _run_cmd(["sh", os.path.join(DARWINUSER_DIR, "build.sh"), env["DXRUN"]], run_env=env)
        _run_cmd(
            [clang, "-target", "arm64-apple-none-macho", "-c", start_s, "-o", str(root / "start.o")],
            run_env=env,
        )
        start_o = str(root / "start.o")
        dxrun_sh = os.path.join(DARWINUSER_DIR, "run.sh")

        def _py_cmd(script_path: str, args: list[str], *, cold: bool, run_dir: Path) -> list[str]:
            if cold:
                empty_pyc = run_dir / "_empty_pycache"
                empty_pyc.mkdir(exist_ok=True)
                return [sys.executable, "-B", "-X", f"pycache_prefix={empty_pyc}", "-I", script_path, *args]
            return [sys.executable, "-I", script_path, *args]

        def _run_e2e_trial(idx: int, *, cold: bool, tag: str) -> dict[str, Any]:
            ts = _utc_now_iso()
            work = root / f"e2e-{tag}-{idx}"
            work.mkdir()
            if cold:
                _advise_dontneed(evict_targets)
            run_env = dict(env, DXROOT=str(work))
            exe = work / "render"
            phases: dict[str, float] = {}
            try:
                t_start = time.perf_counter_ns()

                t0 = time.perf_counter_ns()
                _run_cmd(
                    [clang, "-target", "arm64-apple-none-macho", "-O2", "-ffreestanding", "-fno-stack-protector", "-c", main_c, pixel_m],
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["clang_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                _run_cmd(
                    [
                        swiftc,
                        "-enable-experimental-feature",
                        "Embedded",
                        "-wmo",
                        "-parse-as-library",
                        "-O",
                        "-target",
                        "arm64-apple-none-macho",
                        "-module-name",
                        "Palette",
                        "-c",
                        palette_swift,
                        "-o",
                        "palette.o",
                    ],
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["swift_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                _run_cmd(
                    [
                        lld,
                        "-arch",
                        "arm64",
                        "-platform_version",
                        "macos",
                        BENCH_DEPLOYMENT,
                        BENCH_DEPLOYMENT,
                        "-dead_strip",
                        "-e",
                        "_start",
                        "-no_adhoc_codesign",
                        "-headerpad",
                        "400",
                        "main.o",
                        "pixel.o",
                        "palette.o",
                        start_o,
                        "-o",
                        "render",
                    ],
                    cwd=str(work),
                    run_env=run_env,
                )
                make_static(exe)
                phases["link_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                _run_cmd(
                    _py_cmd(
                        maccar_py,
                        [catalogue_dir, "--xcode", "27", "--compile", ".", "--minimum-deployment-target", BENCH_DEPLOYMENT],
                        cold=cold,
                        run_dir=work,
                    ),
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["resources_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                _run_cmd(
                    _py_cmd(adhocsign_py, ["sign", str(exe), "--identifier", BENCH_BUNDLE_IDENTIFIER], cold=cold, run_dir=work),
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["sign_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)
                t_build_end = time.perf_counter_ns()
                phases["build_ms"] = round3((t_build_end - t_start) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                out_bytes = _run_cmd(["sh", dxrun_sh, "0", "/render"], cwd=str(work), run_env=run_env)
                phases["execute_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)
                total_ms = round3((time.perf_counter_ns() - t_start) / 1_000_000.0)
                phases["total_ms"] = total_ms

                if out_bytes != EXPECTED_STDOUT:
                    raise ValueError(f"stdout mismatch: got {out_bytes.hex()}, expected {EXPECTED_STDOUT_HEX}")
                if struct.unpack_from("<II", exe.read_bytes(), 0) != (0xFEEDFACF, 0x0100000C):
                    raise ValueError("expected thin ARM64 Mach-O executable")
                _run_cmd([sys.executable, "-I", adhocsign_py, "verify", str(exe)], cwd=str(work), run_env=run_env)
                res_sha = _check_car_resource(work / "Assets.car")
                return {
                    "index": idx,
                    "duration_ms": total_ms,
                    "phases_ms": phases,
                    "error": None,
                    "timestamp_utc": ts,
                    "sha256": res_sha,
                }
            except Exception as exc:
                return {
                    "index": idx,
                    "duration_ms": round3((time.perf_counter_ns() - t_start) / 1_000_000.0) if "t_start" in locals() else 0.0,
                    "phases_ms": phases,
                    "error": str(exc)[:240],
                    "timestamp_utc": ts,
                }

        def _assemble_app_bundle(work: Path, exe_src: Path, car_src: Path) -> Path:
            app_dir = work / "BenchmarkApp.app"
            contents = app_dir / "Contents"
            macos_dir = contents / "MacOS"
            res_dir = contents / "Resources"
            macos_dir.mkdir(parents=True, exist_ok=True)
            res_dir.mkdir(parents=True, exist_ok=True)
            app_exe = macos_dir / "BenchmarkApp"
            shutil.copy2(exe_src, app_exe)
            os.chmod(app_exe, 0o755)
            shutil.copy2(car_src, res_dir / "Assets.car")
            info_plist = {
                "CFBundleDevelopmentRegion": "en",
                "CFBundleExecutable": "BenchmarkApp",
                "CFBundleIdentifier": BENCH_BUNDLE_IDENTIFIER,
                "CFBundleInfoDictionaryVersion": "6.0",
                "CFBundleName": "BenchmarkApp",
                "CFBundlePackageType": "APPL",
                "CFBundleShortVersionString": "1.0",
                "CFBundleVersion": "1",
                "LSMinimumSystemVersion": BENCH_DEPLOYMENT,
            }
            with open(contents / "Info.plist", "wb") as fh:
                plistlib.dump(info_plist, fh, fmt=plistlib.FMT_XML, sort_keys=True)
            (contents / "PkgInfo").write_bytes(b"APPL????")
            return app_exe

        def _run_bundle_clean_trial(idx: int, *, cold: bool, tag: str) -> dict[str, Any]:
            ts = _utc_now_iso()
            work = root / f"bundle-{tag}-{idx}"
            work.mkdir()
            if cold:
                _advise_dontneed(evict_targets)
            run_env = dict(env, DXROOT=str(work))
            exe_tmp = work / "render"
            phases: dict[str, float] = {}
            t_start = time.perf_counter_ns()
            try:
                t0 = time.perf_counter_ns()
                _run_cmd(
                    [clang, "-target", "arm64-apple-none-macho", "-O2", "-ffreestanding", "-fno-stack-protector", "-c", main_c, pixel_m],
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["clang_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                _run_cmd(
                    [
                        swiftc,
                        "-enable-experimental-feature",
                        "Embedded",
                        "-wmo",
                        "-parse-as-library",
                        "-O",
                        "-target",
                        "arm64-apple-none-macho",
                        "-module-name",
                        "Palette",
                        "-c",
                        palette_swift,
                        "-o",
                        "palette.o",
                    ],
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["swift_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                _run_cmd(
                    [
                        lld,
                        "-arch",
                        "arm64",
                        "-platform_version",
                        "macos",
                        BENCH_DEPLOYMENT,
                        BENCH_DEPLOYMENT,
                        "-dead_strip",
                        "-e",
                        "_start",
                        "-no_adhoc_codesign",
                        "-headerpad",
                        "400",
                        "main.o",
                        "pixel.o",
                        "palette.o",
                        start_o,
                        "-o",
                        "render",
                    ],
                    cwd=str(work),
                    run_env=run_env,
                )
                make_static(exe_tmp)
                phases["link_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                _run_cmd(
                    _py_cmd(
                        maccar_py,
                        [catalogue_dir, "--xcode", "27", "--compile", ".", "--minimum-deployment-target", BENCH_DEPLOYMENT],
                        cold=cold,
                        run_dir=work,
                    ),
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["resources_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                app_exe = _assemble_app_bundle(work, exe_tmp, work / "Assets.car")
                phases["bundle_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                _run_cmd(
                    _py_cmd(adhocsign_py, ["sign", str(app_exe), "--identifier", BENCH_BUNDLE_IDENTIFIER], cold=cold, run_dir=work),
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["sign_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)
                t_build_end = time.perf_counter_ns()
                phases["build_ms"] = round3((t_build_end - t_start) / 1_000_000.0)

                t0 = time.perf_counter_ns()
                out_bytes = _run_cmd(
                    ["sh", dxrun_sh, "0", "/BenchmarkApp.app/Contents/MacOS/BenchmarkApp"],
                    cwd=str(work),
                    run_env=run_env,
                )
                phases["execute_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)
                total_ms = round3((time.perf_counter_ns() - t_start) / 1_000_000.0)
                phases["total_ms"] = total_ms

                if out_bytes != EXPECTED_STDOUT:
                    raise ValueError(f"bundle stdout mismatch: {out_bytes.hex()}")
                _run_cmd([sys.executable, "-I", adhocsign_py, "verify", str(app_exe)], cwd=str(work), run_env=run_env)
                _check_car_resource(work / "BenchmarkApp.app" / "Contents" / "Resources" / "Assets.car")
                bundle_sha = _dir_sha256(str(work / "BenchmarkApp.app"))
                return {
                    "index": idx,
                    "duration_ms": total_ms,
                    "phases_ms": phases,
                    "error": None,
                    "timestamp_utc": ts,
                    "sha256": bundle_sha,
                }
            except Exception as exc:
                return {
                    "index": idx,
                    "duration_ms": round3((time.perf_counter_ns() - t_start) / 1_000_000.0),
                    "phases_ms": phases,
                    "error": str(exc)[:240],
                    "timestamp_utc": ts,
                }

        def _run_bundle_incremental_series(count: int, n_warmups: int) -> list[dict[str, Any]]:
            """Build once, then measure warm incremental rebuilds after modifying only main.c."""
            inc_work = root / "bundle-incremental"
            inc_work.mkdir()
            run_env = dict(env, DXROOT=str(inc_work))
            # Seed initial full build artifacts (`pixel.o`, `palette.o`, `Assets.car`, `BenchmarkApp.app`)
            _run_cmd(
                [clang, "-target", "arm64-apple-none-macho", "-O2", "-ffreestanding", "-fno-stack-protector", "-c", pixel_m],
                cwd=str(inc_work),
                run_env=run_env,
            )
            _run_cmd(
                [
                    swiftc,
                    "-enable-experimental-feature",
                    "Embedded",
                    "-wmo",
                    "-parse-as-library",
                    "-O",
                    "-target",
                    "arm64-apple-none-macho",
                    "-module-name",
                    "Palette",
                    "-c",
                    palette_swift,
                    "-o",
                    "palette.o",
                ],
                cwd=str(inc_work),
                run_env=run_env,
            )
            _run_cmd(
                [sys.executable, "-I", maccar_py, catalogue_dir, "--xcode", "27", "--compile", ".", "--minimum-deployment-target", BENCH_DEPLOYMENT],
                cwd=str(inc_work),
                run_env=run_env,
            )
            base_main_src = Path(main_c).read_text(encoding="utf-8")
            inc_main_c = inc_work / "main.c"
            app_dir = inc_work / "BenchmarkApp.app"
            contents = app_dir / "Contents"
            (contents / "MacOS").mkdir(parents=True, exist_ok=True)
            (contents / "Resources").mkdir(parents=True, exist_ok=True)
            shutil.copy2(inc_work / "Assets.car", contents / "Resources" / "Assets.car")
            with open(contents / "Info.plist", "wb") as fh:
                plistlib.dump(
                    {
                        "CFBundleExecutable": "BenchmarkApp",
                        "CFBundleIdentifier": BENCH_BUNDLE_IDENTIFIER,
                        "CFBundleName": "BenchmarkApp",
                        "CFBundlePackageType": "APPL",
                        "CFBundleShortVersionString": "1.0",
                        "CFBundleVersion": "1",
                        "LSMinimumSystemVersion": BENCH_DEPLOYMENT,
                    },
                    fh,
                    fmt=plistlib.FMT_XML,
                    sort_keys=True,
                )
            (contents / "PkgInfo").write_bytes(b"APPL????")
            app_exe = contents / "MacOS" / "BenchmarkApp"
            exe_tmp = inc_work / "render"

            def _one_inc(step_idx: int) -> dict[str, Any]:
                ts = _utc_now_iso()
                # Touch main.c with a harmless comment edit simulating a single-file developer edit.
                inc_main_c.write_text(f"/* incremental edit {step_idx} */\n" + base_main_src, encoding="utf-8")
                phases: dict[str, float] = {}
                t_start = time.perf_counter_ns()
                try:
                    t0 = time.perf_counter_ns()
                    _run_cmd(
                        [clang, "-target", "arm64-apple-none-macho", "-O2", "-ffreestanding", "-fno-stack-protector", "-c", str(inc_main_c), "-o", "main.o"],
                        cwd=str(inc_work),
                        run_env=run_env,
                    )
                    phases["clang_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                    t0 = time.perf_counter_ns()
                    _run_cmd(
                        [
                            lld,
                            "-arch",
                            "arm64",
                            "-platform_version",
                            "macos",
                            BENCH_DEPLOYMENT,
                            BENCH_DEPLOYMENT,
                            "-dead_strip",
                            "-e",
                            "_start",
                            "-no_adhoc_codesign",
                            "-headerpad",
                            "400",
                            "main.o",
                            "pixel.o",
                            "palette.o",
                            start_o,
                            "-o",
                            "render",
                        ],
                        cwd=str(inc_work),
                        run_env=run_env,
                    )
                    make_static(exe_tmp)
                    phases["link_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                    t0 = time.perf_counter_ns()
                    shutil.copy2(exe_tmp, app_exe)
                    os.chmod(app_exe, 0o755)
                    phases["bundle_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)

                    t0 = time.perf_counter_ns()
                    _run_cmd(
                        [sys.executable, "-I", adhocsign_py, "sign", str(app_exe), "--identifier", BENCH_BUNDLE_IDENTIFIER],
                        cwd=str(inc_work),
                        run_env=run_env,
                    )
                    phases["sign_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)
                    phases["build_ms"] = round3((time.perf_counter_ns() - t_start) / 1_000_000.0)

                    t0 = time.perf_counter_ns()
                    out_bytes = _run_cmd(
                        ["sh", dxrun_sh, "0", "/BenchmarkApp.app/Contents/MacOS/BenchmarkApp"],
                        cwd=str(inc_work),
                        run_env=run_env,
                    )
                    phases["execute_ms"] = round3((time.perf_counter_ns() - t0) / 1_000_000.0)
                    total_ms = round3((time.perf_counter_ns() - t_start) / 1_000_000.0)
                    phases["total_ms"] = total_ms

                    if out_bytes != EXPECTED_STDOUT:
                        raise ValueError(f"incremental stdout mismatch: {out_bytes.hex()}")
                    _run_cmd([sys.executable, "-I", adhocsign_py, "verify", str(app_exe)], cwd=str(inc_work), run_env=run_env)
                    bundle_sha = _dir_sha256(str(app_dir))
                    return {
                        "index": step_idx,
                        "duration_ms": total_ms,
                        "phases_ms": phases,
                        "error": None,
                        "timestamp_utc": ts,
                        "sha256": bundle_sha,
                    }
                except Exception as exc:
                    return {
                        "index": step_idx,
                        "duration_ms": round3((time.perf_counter_ns() - t_start) / 1_000_000.0),
                        "phases_ms": phases,
                        "error": str(exc)[:240],
                        "timestamp_utc": ts,
                    }

            for w in range(n_warmups):
                _one_inc(-1 - w)
            return [_one_inc(i) for i in range(count)]

        # Run E2E cold -> warmup -> warm
        e2e_cold_iters = [_run_e2e_trial(i, cold=True, tag="cold") for i in range(samples_cold)]
        for w in range(warmups):
            _run_e2e_trial(w, cold=False, tag="warmup")
        e2e_warm_iters = [_run_e2e_trial(i, cold=False, tag="warm") for i in range(samples_warm)]

        # Run `.app` bundle cold -> warmup -> warm + incremental rebuild
        bundle_cold_iters = [_run_bundle_clean_trial(i, cold=True, tag="cold") for i in range(samples_cold)]
        for w in range(warmups):
            _run_bundle_clean_trial(w, cold=False, tag="warmup")
        bundle_warm_iters = [_run_bundle_clean_trial(i, cold=False, tag="warm") for i in range(samples_warm)]
        bundle_inc_iters = _run_bundle_incremental_series(samples_warm, warmups)

    def _med_phase(iters: list[dict[str, Any]], key: str) -> float:
        vals = [it["phases_ms"][key] for it in iters if it.get("error") is None and key in (it.get("phases_ms") or {})]
        return round3(float(statistics.median(vals))) if vals else 0.0

    e2e_warm_build = _med_phase(e2e_warm_iters, "build_ms")
    e2e_warm_total = _med_phase(e2e_warm_iters, "total_ms")
    e2e_cold_build = _med_phase(e2e_cold_iters, "build_ms")
    e2e_cold_total = _med_phase(e2e_cold_iters, "total_ms")

    engine_desc = "dxrun under QEMU" if arch == "x86_64" else "native dxrun"
    common_caps = {
        "measurement_status": "measured_live",
        "os": f"{platform.system()} {platform.release()}",
        "architecture": arch,
        "engine": engine_desc,
        "tools": tool_versions,
        "workload_sha256": w_hash,
        "stdout_hex": EXPECTED_STDOUT_HEX,
        "signature_verified": True,
    }

    e2e_warm_res = _build_result_from_iterations(
        provider=local_provider,
        mode="sequential",
        warmth="warm",
        iterations=e2e_warm_iters,
        ceiling_ms=e2e_ceiling_ms,
        capabilities={
            **common_caps,
            "workload": "apple-app-e2e-build",
            "warmups_discarded": warmups,
            "build_median_ms": e2e_warm_build,
            "total_median_ms": e2e_warm_total,
            "build_speedup_vs_macos_xcode": round2(xcode_build_med_ms / e2e_warm_build) if e2e_warm_build > 0 else None,
            "total_speedup_vs_macos_xcode": round2(xcode_total_med_ms / e2e_warm_total) if e2e_warm_total > 0 else None,
        },
    )
    e2e_cold_res = _build_result_from_iterations(
        provider=local_provider,
        mode="sequential",
        warmth="cold",
        iterations=e2e_cold_iters,
        ceiling_ms=e2e_ceiling_ms,
        capabilities={
            **common_caps,
            "workload": "apple-app-e2e-build",
            "eviction": "best-effort POSIX_FADV_DONTNEED on clang, swiftc, ld64.lld, qemu, sources, and scripts + fresh pycache_prefix",
            "build_median_ms": e2e_cold_build,
            "total_median_ms": e2e_cold_total,
            "build_speedup_vs_macos_xcode": round2(xcode_build_med_ms / e2e_cold_build) if e2e_cold_build > 0 else None,
            "total_speedup_vs_macos_xcode": round2(xcode_total_med_ms / e2e_cold_total) if e2e_cold_total > 0 else None,
        },
    )

    b_warm_med = _med_phase(bundle_warm_iters, "total_ms")
    b_cold_med = _med_phase(bundle_cold_iters, "total_ms")
    b_inc_med = _med_phase(bundle_inc_iters, "total_ms")

    bundle_warm_res = _build_result_from_iterations(
        provider=local_provider,
        mode="sequential",
        warmth="warm",
        iterations=bundle_warm_iters,
        ceiling_ms=bundle_ceiling_ms,
        capabilities={
            **common_caps,
            "workload": "apple-app-bundle-clean",
            "bundle_name": "BenchmarkApp.app",
            "warmups_discarded": warmups,
            "build_median_ms": _med_phase(bundle_warm_iters, "build_ms"),
            "total_median_ms": b_warm_med,
        },
    )
    bundle_cold_res = _build_result_from_iterations(
        provider=local_provider,
        mode="sequential",
        warmth="cold",
        iterations=bundle_cold_iters,
        ceiling_ms=bundle_ceiling_ms,
        capabilities={
            **common_caps,
            "workload": "apple-app-bundle-clean",
            "bundle_name": "BenchmarkApp.app",
            "eviction": "best-effort POSIX_FADV_DONTNEED on compilers, sources, and scripts + fresh pycache_prefix",
            "build_median_ms": _med_phase(bundle_cold_iters, "build_ms"),
            "total_median_ms": b_cold_med,
        },
    )
    bundle_inc_res = _build_result_from_iterations(
        provider=f"{local_provider}:incremental",
        mode="sequential",
        warmth="warm",
        iterations=bundle_inc_iters,
        ceiling_ms=bundle_ceiling_ms,
        capabilities={
            **common_caps,
            "workload": "apple-app-bundle-incremental",
            "bundle_name": "BenchmarkApp.app",
            "reused_artifacts": ["pixel.o", "palette.o", "Assets.car", "Info.plist", "PkgInfo"],
            "rebuilt_stages": ["clang (main.c)", "ld64.lld + make_static", ".app copy", "adhocsign", "dxrun"],
            "warmups_discarded": warmups,
            "build_median_ms": _med_phase(bundle_inc_iters, "build_ms"),
            "total_median_ms": b_inc_med,
            "speedup_vs_clean_warm": round2(b_warm_med / b_inc_med) if b_inc_med > 0 else None,
            "speedup_vs_clean_cold": round2(b_cold_med / b_inc_med) if b_inc_med > 0 else None,
        },
    )

    local_meta = {
        "provider_id": local_provider,
        "tools": tool_versions,
        "e2e_warm_build_ms": e2e_warm_build,
        "e2e_warm_total_ms": e2e_warm_total,
        "e2e_cold_build_ms": e2e_cold_build,
        "e2e_cold_total_ms": e2e_cold_total,
        "bundle_warm_total_ms": b_warm_med,
        "bundle_cold_total_ms": b_cold_med,
        "bundle_incremental_total_ms": b_inc_med,
        "incremental_speedup_vs_clean_warm": round2(b_warm_med / b_inc_med) if b_inc_med > 0 else None,
    }
    return [e2e_warm_res, e2e_cold_res], [bundle_warm_res, bundle_cold_res, bundle_inc_res], local_meta


def build_apple_e2e_suites(
    *,
    generated_at: str,
    git_sha: str,
    environment: dict[str, Any],
    samples_cold: int = 5,
    samples_warm: int = 5,
    warmups: int = 1,
    toolchain_dir: str | None = None,
    run_local: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Build the standardised Apple E2E build and `.app` bundle suites (`dynacom.benchmark.v1`)."""
    gh_results = build_github_e2e_results(APPLE_E2E_CEILING_MS)
    local_e2e: list[dict[str, Any]] = []
    local_bundle: list[dict[str, Any]] = []
    local_meta: dict[str, Any] | None = None

    if run_local:
        local_e2e, local_bundle, local_meta = _run_local_apple_e2e_and_bundle(
            samples_cold=samples_cold,
            samples_warm=samples_warm,
            warmups=warmups,
            toolchain_dir=toolchain_dir,
            e2e_ceiling_ms=APPLE_E2E_CEILING_MS,
            bundle_ceiling_ms=APPLE_BUNDLE_CEILING_MS,
        )

    e2e_suite = {
        "schema_version": SCHEMA_VERSION,
        "project": PROJECT_ID,
        "suite_id": "inix-apple-app-e2e-build",
        "category": "ci-workloads",
        "name": "End-to-End Apple App & Mach-O Build Pipeline (Xcode vs iNIX)",
        "description": (
            "Cross-platform end-to-end Apple ARM64 build, ad-hoc Mach-O signing, asset catalog compilation, "
            "and verified execution comparing iNIX on Linux (x86_64 local, GitHub ubuntu-latest, GitHub "
            "ubuntu-24.04-arm) against native macOS Xcode 26.6 (GitHub macos-26-arm64)."
        ),
        "generated_at": generated_at,
        "git_sha": git_sha,
        "methodology": {
            "scoring_kind": "computesdk_weighted_latency_ceiling",
            "ceiling_ms": APPLE_E2E_CEILING_MS,
            "weights": dict(SCORING_WEIGHTS),
            "mode": "sequential",
            "percentile_method": "nearest_rank_untrimmed",
            "disclosure": (
                f"Uses ComputeSDK 60/25/15 scoring with an absolute {int(APPLE_E2E_CEILING_MS):,} ms ceiling on "
                "total build+sign+execute wall time (stage breakdowns recorded in phases). "
                + GITHUB_E2E_RUN_52330388366["disclosure"]
                + " Local Linux results run the same scripts/benchmark/xcode-vs-inix/ workload (Embedded Swift "
                "freestanding Mach-O under dxrun) in both cold (POSIX_FADV_DONTNEED) and warm modes."
            ),
        },
        "environment": environment,
        "results": [*gh_results, *local_e2e],
    }

    suites: list[dict[str, Any]] = [e2e_suite]
    if local_bundle:
        bundle_suite = {
            "schema_version": SCHEMA_VERSION,
            "project": PROJECT_ID,
            "suite_id": "inix-apple-app-bundle-pipeline",
            "category": "ci-workloads",
            "name": "Apple .app Bundle Assembly & Incremental Rebuild (Cold vs Warm vs Incremental)",
            "description": (
                "Full local iNIX `.app` bundle pipeline (C/ObjC + Embedded Swift + Mach-O ARM64 link + "
                "actool Assets.car + Info.plist/PkgInfo bundle assembly + ad-hoc Mach-O codesign + dxrun "
                "execution) comparing cold clean builds, warm clean builds, and warm single-file incremental rebuilds."
            ),
            "generated_at": generated_at,
            "git_sha": git_sha,
            "methodology": {
                "scoring_kind": "computesdk_weighted_latency_ceiling",
                "ceiling_ms": APPLE_BUNDLE_CEILING_MS,
                "weights": dict(SCORING_WEIGHTS),
                "mode": "sequential",
                "percentile_method": "nearest_rank_untrimmed",
                "disclosure": (
                    f"Uses ComputeSDK 60/25/15 scoring with an absolute {int(APPLE_BUNDLE_CEILING_MS):,} ms ceiling. "
                    "Incremental rebuilds modify only main.c and reuse unchanged pixel.o, palette.o, Assets.car, "
                    "Info.plist, and PkgInfo, then relink the ARM64 Mach-O, update BenchmarkApp.app, re-sign ad-hoc, "
                    "verify signature integrity, and execute the bundle binary verifying pixel checksum c39a48b70e223005."
                ),
            },
            "environment": environment,
            "results": local_bundle,
        }
        suites.append(bundle_suite)
    return suites, local_meta


def build_platform_comparisons(
    *,
    generated_at: str,
    git_sha: str,
    environment: dict[str, Any],
    compiler_matrix: list[dict[str, Any]] | None = None,
    e2e_suite: dict[str, Any] | None = None,
    local_meta: dict[str, Any] | None = None,
    runwarden_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the structured `platform_comparisons` block separating `measured_live` and `published_specs_and_pricing`."""
    e2e_by_provider: dict[str, dict[str, Any]] = {}
    if e2e_suite:
        for res in e2e_suite.get("results") or []:
            key = f"{res['provider']}:{res['warmth']}"
            e2e_by_provider[key] = res

    arch = environment.get("arch", "x86_64")
    local_pid = f"inix-local-linux-{arch}"
    local_e2e_warm = e2e_by_provider.get(f"{local_pid}:warm")
    local_e2e_cold = e2e_by_provider.get(f"{local_pid}:cold")
    gh_x86 = e2e_by_provider.get("github-ubuntu-latest-inix-x86_64:warm")
    gh_arm = e2e_by_provider.get("github-ubuntu-24.04-arm-inix-arm64:warm")
    gh_mac = e2e_by_provider.get("github-macos-26-arm64-xcode:warm")

    compiler_speedups_local = [
        m["inix_local_warm_speedup_vs_m3max"] for m in (compiler_matrix or []) if m.get("inix_local_warm_speedup_vs_m3max")
    ]
    compiler_speedups_gh = [
        m["github_ci_speedup_vs_m3max"] for m in (compiler_matrix or []) if m.get("github_ci_speedup_vs_m3max")
    ]

    measured_live: list[dict[str, Any]] = [
        {
            "platform_id": local_pid,
            "label": f"iNIX Local Linux ({arch})",
            "os_family": "Linux",
            "inix_compatible": True,
            "measurement_status": "measured_live",
            "captured_at": generated_at,
            "commit_sha": git_sha,
            "source_url": "https://github.com/DynacomSolutions/iNIX/blob/main/scripts/bench/apple_platform_bench.py",
            "hardware": f"{environment['os']} ({arch}), {environment['cpu_cores']} logical CPUs, {environment['ram_gib']} GiB RAM",
            "usd_per_min": 0.0,
            "usd_per_1000_min": 0.0,
            "min_commitment": "Self-hosted bare metal ($0/min metered CI fee)",
            "metrics": {
                "compiler_warm_speedup_vs_m3max_range": (
                    [min(compiler_speedups_local), max(compiler_speedups_local)] if compiler_speedups_local else None
                ),
                "e2e_build_warm_ms": local_meta.get("e2e_warm_build_ms") if local_meta else None,
                "e2e_total_warm_ms": local_meta.get("e2e_warm_total_ms") if local_meta else None,
                "e2e_total_cold_ms": local_meta.get("e2e_cold_total_ms") if local_meta else None,
                "e2e_warm_score": local_e2e_warm["composite_score"] if (local_e2e_warm and not local_e2e_warm["skipped"]) else None,
                "e2e_cold_score": local_e2e_cold["composite_score"] if (local_e2e_cold and not local_e2e_cold["skipped"]) else None,
                "e2e_build_speedup_vs_github_macos": (
                    local_e2e_warm["capabilities"].get("build_speedup_vs_macos_xcode")
                    if (local_e2e_warm and not local_e2e_warm["skipped"])
                    else None
                ),
                "bundle_warm_total_ms": local_meta.get("bundle_warm_total_ms") if local_meta else None,
                "bundle_incremental_total_ms": local_meta.get("bundle_incremental_total_ms") if local_meta else None,
                "incremental_speedup_vs_clean_warm": local_meta.get("incremental_speedup_vs_clean_warm") if local_meta else None,
            },
            "disclosure": (
                "Live local execution on Linux bare metal covering 6/6 native Apple resource compilers (N=15 cold + "
                "N=15 warm, SHA-256 parity-verified), end-to-end Apple Mach-O build/sign/run, and `.app` bundle "
                "clean vs incremental rebuilds."
            ),
        },
        {
            "platform_id": "github-ubuntu-latest-inix-x86_64",
            "label": "iNIX on GitHub-Hosted ubuntu-latest (x86_64)",
            "os_family": "Linux",
            "inix_compatible": True,
            "measurement_status": "measured_live",
            "captured_at": GITHUB_E2E_RUN_52330388366["runners"]["github-ubuntu-latest-inix-x86_64"]["captured_at"],
            "commit_sha": GITHUB_E2E_RUN_52330388366["commit_sha"],
            "source_url": GITHUB_E2E_RUN_52330388366["runners"]["github-ubuntu-latest-inix-x86_64"]["job_url"],
            "compiler_run_url": "https://github.com/DynacomSolutions/iNIX/actions/runs/53188468551/job/164708075227",
            "hardware": "GitHub-Hosted ubuntu-latest (ubuntu-26.04 x86_64, Linux 7.0.0-1024-azure; public-repo standard runners provide 4 vCPU / 16 GB per GitHub runner reference; CPU count not logged by run)",
            "usd_per_min": 0.006,
            "usd_per_1000_min": 6.0,
            "min_commitment": "Per-minute billing (free on public repos; $0.006/min is the 2 vCPU / 8 GB private-repo SKU rate)",
            "metrics": {
                "compiler_warm_speedup_vs_m3max_range": (
                    [min(compiler_speedups_gh), max(compiler_speedups_gh)] if compiler_speedups_gh else None
                ),
                "e2e_build_warm_ms": gh_x86["capabilities"]["build_median_ms"] if gh_x86 else 352.32,
                "e2e_total_warm_ms": gh_x86["capabilities"]["total_median_ms"] if gh_x86 else 396.09,
                "e2e_warm_score": gh_x86["composite_score"] if gh_x86 else None,
                "e2e_build_speedup_vs_github_macos": gh_x86["capabilities"]["build_speedup_vs_macos_xcode"] if gh_x86 else 3.37,
                "e2e_total_speedup_vs_github_macos": gh_x86["capabilities"]["total_speedup_vs_macos_xcode"] if gh_x86 else 3.06,
            },
            "disclosure": (
                "Measured live across GitHub Actions run 52330388366 (E2E Apple C/ObjC/Swift + Mach-O link + actool "
                "+ ad-hoc codesign + QEMU dxrun, N=5 clean builds after 1 warmup) and Public CI run 53188468551 "
                "(6/6 native Apple resource compilers, 5-run warm median, 2027-01-01T19:34:13Z)."
            ),
        },
        {
            "platform_id": "github-ubuntu-24.04-arm-inix-arm64",
            "label": "iNIX on GitHub-Hosted ubuntu-24.04-arm (ARM64)",
            "os_family": "Linux",
            "inix_compatible": True,
            "measurement_status": "measured_live",
            "captured_at": GITHUB_E2E_RUN_52330388366["runners"]["github-ubuntu-24.04-arm-inix-arm64"]["captured_at"],
            "commit_sha": GITHUB_E2E_RUN_52330388366["commit_sha"],
            "source_url": GITHUB_E2E_RUN_52330388366["runners"]["github-ubuntu-24.04-arm-inix-arm64"]["job_url"],
            "hardware": "GitHub-Hosted ubuntu-24.04-arm (ARM64, Linux 7.0.0-1020-azure, native dxrun; public-repo standard runners provide 4 vCPU / 16 GB per GitHub runner reference; CPU count not logged by run)",
            "usd_per_min": 0.005,
            "usd_per_1000_min": 5.0,
            "min_commitment": "Per-minute billing (free on public repos; $0.005/min is the 2 vCPU / 8 GB private-repo SKU rate)",
            "metrics": {
                "e2e_build_warm_ms": gh_arm["capabilities"]["build_median_ms"] if gh_arm else 474.19,
                "e2e_total_warm_ms": gh_arm["capabilities"]["total_median_ms"] if gh_arm else 490.02,
                "e2e_execute_warm_ms": gh_arm["phases"]["execute_ms"] if gh_arm else 15.831,
                "e2e_warm_score": gh_arm["composite_score"] if gh_arm else None,
                "e2e_build_speedup_vs_github_macos": gh_arm["capabilities"]["build_speedup_vs_macos_xcode"] if gh_arm else 2.5,
                "e2e_total_speedup_vs_github_macos": gh_arm["capabilities"]["total_speedup_vs_macos_xcode"] if gh_arm else 2.48,
            },
            "disclosure": (
                "Measured live in GitHub Actions run 52330388366 (commit bb8397b77ac7, 2026-12-28T15:52:52Z, "
                "N=5 clean builds after 1 warmup). Executes ARM64 Mach-O natively under dxrun with zero QEMU overhead."
            ),
        },
        {
            "platform_id": "runwarden-k3s-runner-4vcpu",
            "label": "iNIX on Runwarden Linux k3s Runner (4 vCPU / 4.0 GiB)",
            "os_family": "Linux",
            "inix_compatible": True,
            "measurement_status": "measured_live",
            "captured_at": (runwarden_summary or {}).get("captured_at", "2027-01-02T10:45:42Z"),
            "commit_sha": None,
            "source_url": "https://github.com/DynacomSolutions/iNIX/blob/main/docs/benchmarks.md",
            "hardware": "4 vCPU / 4.0 GiB cgroup-verified Linux k3s runner pod",
            "usd_per_min": 0.0,
            "usd_per_1000_min": 0.0,
            "min_commitment": "Self-hosted Linux k3s runner ($0/min metered CI surcharge)",
            "metrics": {
                "runner_cpu_compute_score": 95.69,
                "runner_filesystem_io_score": 93.21,
                "runner_build_cold_score": 97.83,
                "runner_build_warm_score": 99.91,
                "runner_build_warm_speedup_vs_cold": 25.16,
            },
            "disclosure": (
                "Measured inside a cgroup-verified 4 vCPU / 4.0 GiB Linux k3s runner pod (2027-01-02T10:45:42Z, "
                "dynacom.benchmark.v1). Uses 5,000 ms (CPU compute) and 15,000 ms (filesystem I/O and build) "
                "ceilings with untrimmed R type 7 linear-interpolated percentiles."
            ),
        },
        {
            "platform_id": "github-macos-26-arm64-xcode",
            "label": "GitHub-Hosted macos-latest (macos-26-arm64, Xcode 26.6)",
            "os_family": "macOS",
            "inix_compatible": False,
            "measurement_status": "measured_live",
            "captured_at": GITHUB_E2E_RUN_52330388366["runners"]["github-macos-26-arm64-xcode"]["captured_at"],
            "commit_sha": GITHUB_E2E_RUN_52330388366["commit_sha"],
            "source_url": GITHUB_E2E_RUN_52330388366["runners"]["github-macos-26-arm64-xcode"]["job_url"],
            "hardware": "GitHub-Hosted macos-26-arm64 (Apple Silicon, macOS 26.7.3 25G342, Xcode 26.6 17F113)",
            "usd_per_min": 0.062,
            "usd_per_1000_min": 62.0,
            "min_commitment": "Per-minute billing (free on public repos; 10.33x ubuntu-latest rate)",
            "metrics": {
                "e2e_build_warm_ms": gh_mac["capabilities"]["build_median_ms"] if gh_mac else 1185.595,
                "e2e_total_warm_ms": gh_mac["capabilities"]["total_median_ms"] if gh_mac else 1212.991,
                "e2e_warm_score": gh_mac["composite_score"] if gh_mac else None,
                "e2e_build_speedup_vs_github_macos": 1.0,
                "e2e_total_speedup_vs_github_macos": 1.0,
            },
            "disclosure": (
                "Measured live in GitHub Actions run 52330388366 (commit bb8397b77ac7, 2026-12-28T15:52:54Z, "
                "N=5 clean builds after 1 warmup) using Apple clang 21.0.0, Apple Swift 6.3.3, Xcode 26.6 actool, "
                "macOS codesign, and native macOS execution."
            ),
        },
        {
            "platform_id": "apple-m3max-xcode27.3",
            "label": "Apple M3 Max (Xcode 27.3 27C47, Hardware Oracle)",
            "os_family": "macOS",
            "inix_compatible": False,
            "measurement_status": "measured_live",
            "captured_at": None,
            "captured_at_note": "capture date not recorded in baseline fixture",
            "commit_sha": None,
            "source_url": "https://github.com/DynacomSolutions/iNIX/blob/main/apps/inix-parity-runner/Resources/fixtures/m3max-xcode27.3-baseline.json",
            "hardware": "Apple M3 Max, macOS 27.3.1 (26C91), Xcode 27.3 (27C47)",
            "usd_per_min": None,
            "usd_per_1000_min": None,
            "min_commitment": "Physical Apple Silicon workstation purchase (no per-minute SaaS billing)",
            "metrics": {
                "compiler_baseline_median_ms": {
                    m["tool"]: m["apple_m3max_warm_ms"] for m in (compiler_matrix or [])
                } if compiler_matrix else None,
            },
            "disclosure": (
                "Checked-in 3-run warm median on Apple M3 Max including xcrun invocation overhead. Capture date "
                "is not recorded in the baseline fixture (captured_at: null). Only the median was recorded "
                "(min, max, mean, p95, and p99 are null / n/a); Mac actool also writes a partial Info.plist."
            ),
        },
    ]

    published = [dict(p) for p in PUBLISHED_CI_PLATFORMS]
    gh_linux_rate = 0.006
    gh_arm_rate = 0.005
    gh_macos_rate = 0.062
    cm_m4_rate = 0.114
    circleci_m4_med_rate = 0.12

    cost_savings = {
        "pricing_retrieved_at": PRICING_RETRIEVAL_DATE,
        "ubuntu_latest_vs_github_macos_standard": {
            "linux_usd_per_1000_min": round2(gh_linux_rate * 1000.0),
            "macos_usd_per_1000_min": round2(gh_macos_rate * 1000.0),
            "savings_percent_per_min": round2((1.0 - gh_linux_rate / gh_macos_rate) * 100.0),
            "cost_ratio_macos_over_linux": round2(gh_macos_rate / gh_linux_rate),
        },
        "ubuntu_arm64_vs_github_macos_standard": {
            "linux_usd_per_1000_min": round2(gh_arm_rate * 1000.0),
            "macos_usd_per_1000_min": round2(gh_macos_rate * 1000.0),
            "savings_percent_per_min": round2((1.0 - gh_arm_rate / gh_macos_rate) * 100.0),
            "cost_ratio_macos_over_linux": round2(gh_macos_rate / gh_arm_rate),
        },
        "ubuntu_latest_vs_codemagic_m4": {
            "linux_usd_per_1000_min": round2(gh_linux_rate * 1000.0),
            "macos_usd_per_1000_min": round2(cm_m4_rate * 1000.0),
            "savings_percent_per_min": round2((1.0 - gh_linux_rate / cm_m4_rate) * 100.0),
            "cost_ratio_macos_over_linux": round2(cm_m4_rate / gh_linux_rate),
        },
        "ubuntu_latest_vs_circleci_m4pro_medium": {
            "linux_usd_per_1000_min": round2(gh_linux_rate * 1000.0),
            "macos_usd_per_1000_min": round2(circleci_m4_med_rate * 1000.0),
            "savings_percent_per_min": round2((1.0 - gh_linux_rate / circleci_m4_med_rate) * 100.0),
            "cost_ratio_macos_over_linux": round2(circleci_m4_med_rate / gh_linux_rate),
        },
        "e2e_run_52330388366_speedups": {
            "ubuntu_latest_build_speedup_vs_macos": 3.37,
            "ubuntu_latest_total_speedup_vs_macos": 3.06,
            "ubuntu_arm64_build_speedup_vs_macos": 2.5,
            "ubuntu_arm64_total_speedup_vs_macos": 2.48,
            "ubuntu_arm64_execute_speedup_vs_macos": 1.82,
        },
    }

    return {
        "pricing_retrieved_at": PRICING_RETRIEVAL_DATE,
        "honesty_policy": (
            "Platforms with live executed runs are tagged `measured_live` with exact run URLs, commit SHAs, "
            "capture timestamps (or explicit null + note where unrecorded), hardware specs, and raw timings. "
            "Platforms not executed by iNIX are tagged `published_specs_and_pricing` with verified official "
            "source URLs (retrieved 2027-01-02), published rates, minimum commitments, and `latency_ms: null`."
        ),
        "measured_live": measured_live,
        "published_specs_and_pricing": published,
        "cost_savings_summary": cost_savings,
    }


def validate_apple_platform_extensions(bundle: dict[str, Any]) -> list[str]:
    """Validate Apple E2E suites, score recomputation, and `platform_comparisons` honesty rules."""
    errors: list[str] = []
    pc = bundle.get("platform_comparisons")
    if not isinstance(pc, dict):
        return ["missing platform_comparisons section"]

    measured = pc.get("measured_live") or []
    published = pc.get("published_specs_and_pricing") or []
    if len(measured) < 5:
        errors.append(f"expected >= 5 measured_live platforms, got {len(measured)}")
    if len(published) < 10:
        errors.append(f"expected >= 10 published_specs_and_pricing platforms, got {len(published)}")

    seen_m: set[str] = set()
    for m in measured:
        pid = m.get("platform_id", "")
        if not pid or pid in seen_m:
            errors.append(f"missing or duplicate measured_live platform_id: {pid!r}")
        seen_m.add(pid)
        if m.get("measurement_status") != "measured_live":
            errors.append(f"measured_live entry {pid!r} has wrong measurement_status={m.get('measurement_status')!r}")
        if "captured_at" not in m:
            errors.append(f"measured_live entry {pid!r} missing captured_at")
        elif m["captured_at"] is None and not m.get("captured_at_note"):
            errors.append(f"measured_live entry {pid!r} has captured_at=null without captured_at_note")
        if not m.get("source_url") or not str(m["source_url"]).startswith("https://"):
            errors.append(f"measured_live entry {pid!r} missing https source_url")
        if not m.get("hardware") or not m.get("disclosure"):
            errors.append(f"measured_live entry {pid!r} missing hardware or disclosure")

    seen_p: set[str] = set()
    for p in published:
        pid = p.get("platform_id", "")
        if not pid or pid in seen_p:
            errors.append(f"missing or duplicate published platform_id: {pid!r}")
        seen_p.add(pid)
        if p.get("measurement_status") != "published_specs_and_pricing":
            errors.append(f"published entry {pid!r} has wrong measurement_status={p.get('measurement_status')!r}")
        if p.get("retrieved_at") != PRICING_RETRIEVAL_DATE:
            errors.append(f"published entry {pid!r} retrieved_at={p.get('retrieved_at')!r} != {PRICING_RETRIEVAL_DATE!r}")
        if p.get("source_url") is None:
            if not p.get("source_note"):
                errors.append(f"published entry {pid!r} has source_url=None without source_note")
        elif not str(p["source_url"]).startswith("https://"):
            errors.append(f"published entry {pid!r} invalid https source_url")
        if p.get("latency_ms") is not None:
            errors.append(f"published entry {pid!r} must have latency_ms=None (never invent latency!)")
        rate = p.get("usd_per_min")
        per1k = p.get("usd_per_1000_min")
        if not isinstance(rate, (int, float)) or isinstance(rate, bool) or rate < 0:
            errors.append(f"published entry {pid!r} invalid usd_per_min={rate!r}")
        elif round2(float(rate) * 1000.0) != round2(float(per1k)):
            errors.append(f"published entry {pid!r} usd_per_1000_min={per1k!r} != round(usd_per_min*1000)={round2(float(rate)*1000.0)}")

    # Verify E2E suite scores recompute cleanly from declared ceilings
    e2e_found = False
    for suite in bundle.get("suites") or []:
        sid = suite.get("suite_id", "")
        if sid not in ("inix-apple-app-e2e-build", "inix-apple-app-bundle-pipeline"):
            continue
        if sid == "inix-apple-app-e2e-build":
            e2e_found = True
        ceiling = (suite.get("methodology") or {}).get("ceiling_ms")
        if not isinstance(ceiling, (int, float)) or ceiling <= 0:
            errors.append(f"{sid}: invalid suite ceiling_ms={ceiling!r}")
            continue
        for res in suite.get("results") or []:
            rc = res.get("ceiling_ms")
            if float(rc) != float(ceiling):
                errors.append(f"{sid}/{res.get('provider')}: row ceiling_ms {rc} != suite {ceiling}")
            if res.get("skipped"):
                expected = 0.0
            else:
                expected = compute_composite_score(res["summary"], float(res["success_rate"]), float(rc))
            if res.get("composite_score") != expected:
                errors.append(
                    f"{sid}/{res.get('provider')}/{res.get('warmth')}: score {res.get('composite_score')} != {expected}"
                )
    if not e2e_found:
        errors.append("missing inix-apple-app-e2e-build suite")

    # Guard against losing compiler metrics in platform_comparisons when compiler_matrix exists
    cmatrix = (bundle.get("multi_provider_comparisons") or {}).get("compiler_matrix") or bundle.get("compiler_matrix")
    if isinstance(cmatrix, list) and len(cmatrix) > 0:
        measured_by_id = {m.get("platform_id"): m for m in measured}
        for m in measured:
            pid = m.get("platform_id", "")
            metrics = m.get("metrics") or {}
            if pid.startswith("inix-local-linux-") or pid == "github-ubuntu-latest-inix-x86_64":
                if not metrics.get("compiler_warm_speedup_vs_m3max_range"):
                    errors.append(f"measured_live entry {pid!r} missing compiler_warm_speedup_vs_m3max_range despite compiler_matrix")
        m3 = measured_by_id.get("apple-m3max-xcode27.3")
        if m3 and not (m3.get("metrics") or {}).get("compiler_baseline_median_ms"):
            errors.append("measured_live entry 'apple-m3max-xcode27.3' missing compiler_baseline_median_ms despite compiler_matrix")
    return errors


def run_self_test(*, skip_snapshot_check: bool = False) -> int:
    """Offline self-tests validating run 52330388366 data, scoring, pricing math, and honesty rules."""
    gh_results = build_github_e2e_results(APPLE_E2E_CEILING_MS)
    by_p = {r["provider"]: r for r in gh_results}
    assert set(by_p.keys()) == {
        "github-ubuntu-latest-inix-x86_64",
        "github-ubuntu-24.04-arm-inix-arm64",
        "github-macos-26-arm64-xcode",
    }

    # Exact median verification against verified CI run 52330388366 benchmark-summary.md
    assert by_p["github-macos-26-arm64-xcode"]["summary"]["median_ms"] == 1212.991
    assert by_p["github-macos-26-arm64-xcode"]["phases"]["build_ms"] == 1185.595
    assert by_p["github-ubuntu-latest-inix-x86_64"]["summary"]["median_ms"] == 396.09
    assert by_p["github-ubuntu-latest-inix-x86_64"]["phases"]["build_ms"] == 352.32
    assert by_p["github-ubuntu-24.04-arm-inix-arm64"]["summary"]["median_ms"] == 490.02
    assert by_p["github-ubuntu-24.04-arm-inix-arm64"]["phases"]["build_ms"] == 474.19

    # Speedups vs GitHub macOS Xcode
    assert by_p["github-ubuntu-latest-inix-x86_64"]["capabilities"]["build_speedup_vs_macos_xcode"] == 3.37
    assert by_p["github-ubuntu-latest-inix-x86_64"]["capabilities"]["total_speedup_vs_macos_xcode"] == 3.06
    assert by_p["github-ubuntu-24.04-arm-inix-arm64"]["capabilities"]["build_speedup_vs_macos_xcode"] == 2.5
    assert by_p["github-ubuntu-24.04-arm-inix-arm64"]["capabilities"]["total_speedup_vs_macos_xcode"] == 2.48

    # Workload hash matches verified CI run 52330388366
    assert _workload_hash() == GITHUB_E2E_RUN_52330388366["workload_sha256"]

    # Validate synthetic bundle without executing local compilers
    env = {"os": "Linux test", "arch": "x86_64", "cpu_cores": 8, "ram_gib": 32.0, "notes": "self-test"}
    suites, _ = build_apple_e2e_suites(
        generated_at="2027-01-02T13:00:00Z",
        git_sha="a" * 40,
        environment=env,
        run_local=False,
    )
    pc = build_platform_comparisons(
        generated_at="2027-01-02T13:00:00Z",
        git_sha="a" * 40,
        environment=env,
        e2e_suite=suites[0],
    )
    bundle = {"suites": suites, "platform_comparisons": pc}
    errs = validate_apple_platform_extensions(bundle)
    assert not errs, f"Self-test validation errors: {errs}"

    # Verify strict honesty rule catches invented latency on published_specs_and_pricing rows
    bad = json.loads(json.dumps(bundle))
    bad["platform_comparisons"]["published_specs_and_pricing"][0]["latency_ms"] = 123.4
    assert validate_apple_platform_extensions(bad), "Expected error when published_specs_and_pricing has non-null latency_ms"

    # Verify checked-in standalone snapshot if present
    snap_path = os.path.join(REPO_ROOT, "docs", "benchmarks", "inix-apple-platforms-latest.json")
    if not skip_snapshot_check and os.path.isfile(snap_path):
        with open(snap_path, "r", encoding="utf-8") as fh:
            snap = json.load(fh)
        snap_errs = validate_apple_platform_extensions(snap)
        assert not snap_errs, f"Checked-in snapshot validation errors: {snap_errs}"

    print(
        "OK: apple_platform_bench.py --self-test passed "
        "(run 52330388366 raw samples & medians, workload SHA-256, 60/25/15 score recomputation, "
        "measured_live vs published_specs_and_pricing honesty & pricing math)"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Standardised Apple/macOS/iOS Build Benchmarks (dynacom.benchmark.v1).")
    parser.add_argument("--samples", type=int, default=5, help="Measured samples per mode (default: 5).")
    parser.add_argument("--warmups", type=int, default=1, help="Unmeasured warmups before warm runs (default: 1).")
    parser.add_argument("--toolchain-dir", help="Optional directory containing staged Swift/clang/lld/qemu host tools.")
    parser.add_argument("--inix-bin", help="Optional path to built inix binary for compiler suites.")
    parser.add_argument("--compiler-samples", type=int, default=15, help="Samples per mode for compiler suites (default: 15).")
    parser.add_argument("--output", help="Write unified Apple platform benchmark JSON snapshot to this path.")
    parser.add_argument("--self-test", action="store_true", help="Run deterministic offline self-tests and exit.")
    parser.add_argument("--skip-snapshot-check", action="store_true", help="Skip validating checked-in JSON snapshot.")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test(skip_snapshot_check=args.skip_snapshot_check)

    # Delegate full bundle generation through computesdk_bench so compiler + E2E + platform_comparisons stay unified.
    import computesdk_bench  # noqa: E402

    bundle = computesdk_bench.run_benchmark_suite(
        inix_bin=args.inix_bin,
        samples_cold=args.compiler_samples,
        samples_warm=args.compiler_samples,
        warmups=3,
        apple_e2e_samples=args.samples,
        apple_e2e_warmups=args.warmups,
        apple_toolchain_dir=args.toolchain_dir,
    )
    errs = validate_apple_platform_extensions(bundle)
    if errs:
        raise RuntimeError(f"Apple platform benchmark validation failed: {errs}")
    if args.output:
        out_path = os.path.abspath(args.output)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh, indent=2, allow_nan=False)
            fh.write("\n")
        print(f"Wrote {len(bundle['suites'])} suites to {out_path}")
    computesdk_bench.print_summary_table(bundle)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
