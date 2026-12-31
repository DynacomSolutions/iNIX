#!/usr/bin/env python3
"""Deterministic, memory-aware parallel build and link job capping for iNIX.

Offline, Python 3 standard library only (runs under ``python3 -I``).

Prevents runaway compiler/linker fan-out (e.g. 130+ parallel processes on a
high-core node inside an 8-12 GiB cgroup) while preserving full ``>= 1:1``
native parallelism on unconstrained hosts.

Precedence:
  1. Explicit user override (``--override N`` or ``INIX_JOBS`` / ``INIX_LINK_JOBS``).
  2. Memory cap from cgroup v2 (``memory.high``, ``memory.max``), ignoring ``max``.
  3. Fallback to ``/proc/meminfo`` (``MemAvailable``, then ``MemTotal``).
  4. CPU cap from host CPU count clamped by cgroup v2 ``cpu.max`` when finite.
  5. Always at least 1 job.

Usage:
  python3 -I scripts/ci/parallel_jobs.py [--mode build|link] [--override N]
  python3 -I scripts/ci/parallel_jobs.py --lld-threads [--override N]
  python3 -I scripts/ci/parallel_jobs.py --env [--override N]
  python3 -I scripts/ci/parallel_jobs.py --json [--override N]
  python3 -I scripts/ci/parallel_jobs.py --self-test
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

MIB = 1024 * 1024
DEFAULT_PER_COMPILE_BYTES = 1536 * MIB  # 1.5 GiB per Swift/Clang/LLVM compile
DEFAULT_PER_LINK_BYTES = 2048 * MIB     # 2.0 GiB per ld64.lld/lld link process

CGROUP_MEM_HIGH = Path("/sys/fs/cgroup/memory.high")
CGROUP_MEM_MAX = Path("/sys/fs/cgroup/memory.max")
CGROUP_CPU_MAX = Path("/sys/fs/cgroup/cpu.max")
PROC_MEMINFO = Path("/proc/meminfo")


def _parse_positive_int(raw: str | int, label: str) -> int:
    text = str(raw).strip()
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError(f"{label} must be a positive integer, got {raw!r}")
    value = int(text)
    if value < 1:
        raise ValueError(f"{label} must be >= 1, got {value}")
    return value


def _read_cgroup_int(path: Path) -> int | None:
    try:
        raw = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw or raw == "max":
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def read_memory_bytes(
    *,
    mem_high_path: Path = CGROUP_MEM_HIGH,
    mem_max_path: Path = CGROUP_MEM_MAX,
    meminfo_path: Path = PROC_MEMINFO,
) -> tuple[int | None, str]:
    """Return ``(bytes_limit, source)`` from cgroup v2 or ``/proc/meminfo``."""
    limits: list[tuple[int, str]] = []
    high = _read_cgroup_int(mem_high_path)
    if high is not None:
        limits.append((high, "cgroup:memory.high"))
    maximum = _read_cgroup_int(mem_max_path)
    if maximum is not None:
        limits.append((maximum, "cgroup:memory.max"))
    if limits:
        return min(limits, key=lambda item: item[0])

    try:
        text = meminfo_path.read_text(encoding="utf-8")
    except OSError:
        return None, "unavailable"

    fields: dict[str, int] = {}
    for line in text.splitlines():
        m = re.match(r"^(MemAvailable|MemTotal):\s+(\d+)\s+kB$", line.strip())
        if m:
            fields[m.group(1)] = int(m.group(2)) * 1024

    if "MemAvailable" in fields and fields["MemAvailable"] > 0:
        return fields["MemAvailable"], "proc:MemAvailable"
    if "MemTotal" in fields and fields["MemTotal"] > 0:
        return fields["MemTotal"], "proc:MemTotal"
    return None, "unavailable"


def read_cpu_limit(
    *,
    cpu_max_path: Path = CGROUP_CPU_MAX,
    host_cpus: int | None = None,
) -> int:
    """Return usable CPU count clamped by cgroup v2 ``cpu.max`` when finite."""
    cpus = host_cpus if host_cpus is not None else (os.cpu_count() or 1)
    if cpus < 1:
        cpus = 1
    try:
        raw = cpu_max_path.read_text(encoding="utf-8").strip()
    except OSError:
        return cpus
    parts = raw.split()
    if len(parts) == 2 and parts[0] != "max":
        try:
            quota = int(parts[0])
            period = int(parts[1])
        except ValueError:
            return cpus
        if quota > 0 and period > 0:
            cgroup_cpus = max(1, math.ceil(quota / period))
            return min(cpus, cgroup_cpus)
    return cpus


def compute_job_plan(
    *,
    override_jobs: str | int | None = None,
    override_link_jobs: str | int | None = None,
    env: dict[str, str] | None = None,
    mem_high_path: Path = CGROUP_MEM_HIGH,
    mem_max_path: Path = CGROUP_MEM_MAX,
    meminfo_path: Path = PROC_MEMINFO,
    cpu_max_path: Path = CGROUP_CPU_MAX,
    host_cpus: int | None = None,
    per_compile_bytes: int = DEFAULT_PER_COMPILE_BYTES,
    per_link_bytes: int = DEFAULT_PER_LINK_BYTES,
) -> dict[str, Any]:
    """Compute build and link job counts with explicit override support."""
    if per_compile_bytes < 1 or per_link_bytes < 1:
        raise ValueError("per-job byte budgets must be >= 1")

    environ = os.environ if env is None else env
    cpus = read_cpu_limit(cpu_max_path=cpu_max_path, host_cpus=host_cpus)
    mem_bytes, mem_source = read_memory_bytes(
        mem_high_path=mem_high_path,
        mem_max_path=mem_max_path,
        meminfo_path=meminfo_path,
    )

    if mem_bytes is not None:
        mem_compile_cap = max(1, mem_bytes // per_compile_bytes)
        mem_link_cap = max(1, mem_bytes // per_link_bytes)
        auto_jobs = max(1, min(cpus, mem_compile_cap))
        auto_link_jobs = max(1, min(auto_jobs, mem_link_cap))
    else:
        auto_jobs = cpus
        auto_link_jobs = cpus

    raw_jobs = override_jobs if override_jobs is not None else environ.get("INIX_JOBS")
    if raw_jobs is not None and str(raw_jobs).strip() != "":
        jobs = _parse_positive_int(raw_jobs, "INIX_JOBS/--override")
        jobs_override = True
    else:
        jobs = auto_jobs
        jobs_override = False

    raw_link = override_link_jobs if override_link_jobs is not None else environ.get("INIX_LINK_JOBS")
    if raw_link is not None and str(raw_link).strip() != "":
        link_jobs = _parse_positive_int(raw_link, "INIX_LINK_JOBS")
        link_override = True
    elif jobs_override:
        link_jobs = max(1, min(jobs, auto_link_jobs)) if mem_bytes is not None else jobs
        link_override = False
    else:
        link_jobs = auto_link_jobs
        link_override = False

    return {
        "jobs": jobs,
        "link_jobs": link_jobs,
        "cpus": cpus,
        "mem_bytes": mem_bytes,
        "mem_source": mem_source,
        "override": jobs_override,
        "link_override": link_override,
        "per_compile_bytes": per_compile_bytes,
        "per_link_bytes": per_link_bytes,
    }


def _assert_raises_value_error(fn, msg: str) -> None:
    try:
        fn()
    except ValueError:
        return
    raise AssertionError(f"expected ValueError: {msg}")


def self_test() -> int:
    with tempfile.TemporaryDirectory(prefix="inix-parallel-jobs-") as td:
        root = Path(td)
        high = root / "memory.high"
        maximum = root / "memory.max"
        cpu = root / "cpu.max"
        meminfo = root / "meminfo"

        # 1. cgroup v2 memory.high (8 GiB) tighter than memory.max (12 GiB) on 128-core host
        high.write_text(str(8 * 1024 * MIB) + "\n", encoding="utf-8")
        maximum.write_text(str(12 * 1024 * MIB) + "\n", encoding="utf-8")
        cpu.write_text("max 100000\n", encoding="utf-8")
        meminfo.write_text("MemTotal: 268435456 kB\nMemAvailable: 268435456 kB\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            mem_high_path=high,
            mem_max_path=maximum,
            meminfo_path=meminfo,
            cpu_max_path=cpu,
            host_cpus=128,
        )
        assert plan["jobs"] == 5, plan       # 8 GiB / 1.5 GiB = 5
        assert plan["link_jobs"] == 4, plan  # 8 GiB / 2.0 GiB = 4
        assert plan["mem_source"] == "cgroup:memory.high", plan
        assert not plan["override"], plan

        # 2. cgroup v2 memory.max (12 GiB) with memory.high = max on 128-core host
        high.write_text("max\n", encoding="utf-8")
        maximum.write_text(str(12 * 1024 * MIB) + "\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            mem_high_path=high,
            mem_max_path=maximum,
            meminfo_path=meminfo,
            cpu_max_path=cpu,
            host_cpus=128,
        )
        assert plan["jobs"] == 8, plan       # 12 GiB / 1.5 GiB = 8
        assert plan["link_jobs"] == 6, plan  # 12 GiB / 2.0 GiB = 6
        assert plan["mem_source"] == "cgroup:memory.max", plan

        # 3. Unlimited cgroups ("max") fall back to /proc/meminfo MemAvailable (unconstrained host keeps full CPUs)
        high.write_text("max\n", encoding="utf-8")
        maximum.write_text("max\n", encoding="utf-8")
        meminfo.write_text("MemTotal: 268435456 kB\nMemAvailable: 134217728 kB\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            mem_high_path=high,
            mem_max_path=maximum,
            meminfo_path=meminfo,
            cpu_max_path=cpu,
            host_cpus=32,
        )
        assert plan["jobs"] == 32, plan
        assert plan["link_jobs"] == 32, plan
        assert plan["mem_source"] == "proc:MemAvailable", plan

        # 4. /proc/meminfo fallback to MemTotal when MemAvailable is missing
        meminfo.write_text("MemTotal: 6291456 kB\n", encoding="utf-8")  # 6 GiB
        plan = compute_job_plan(
            env={},
            mem_high_path=root / "missing-high",
            mem_max_path=root / "missing-max",
            meminfo_path=meminfo,
            cpu_max_path=root / "missing-cpu",
            host_cpus=64,
        )
        assert plan["jobs"] == 4, plan       # 6 GiB / 1.5 GiB = 4
        assert plan["link_jobs"] == 3, plan  # 6 GiB / 2.0 GiB = 3
        assert plan["mem_source"] == "proc:MemTotal", plan

        # 5. Tiny memory clamps to minimum 1 job
        maximum.write_text(str(512 * MIB) + "\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            mem_high_path=root / "missing-high",
            mem_max_path=maximum,
            meminfo_path=meminfo,
            cpu_max_path=cpu,
            host_cpus=16,
        )
        assert plan["jobs"] == 1 and plan["link_jobs"] == 1, plan

        # 6. cgroup v2 cpu.max clamps host CPUs
        high.write_text("max\n", encoding="utf-8")
        maximum.write_text("max\n", encoding="utf-8")
        meminfo.write_text("MemAvailable: 134217728 kB\n", encoding="utf-8")
        cpu.write_text("400000 100000\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            mem_high_path=high,
            mem_max_path=maximum,
            meminfo_path=meminfo,
            cpu_max_path=cpu,
            host_cpus=128,
        )
        assert plan["cpus"] == 4 and plan["jobs"] == 4 and plan["link_jobs"] == 4, plan

        # 7. Explicit override via env and parameter, plus invalid overrides rejected
        high.write_text(str(8 * 1024 * MIB) + "\n", encoding="utf-8")
        plan = compute_job_plan(
            env={"INIX_JOBS": "12", "INIX_LINK_JOBS": "3"},
            mem_high_path=high,
            mem_max_path=maximum,
            meminfo_path=meminfo,
            cpu_max_path=cpu,
            host_cpus=128,
        )
        assert plan["jobs"] == 12 and plan["link_jobs"] == 3 and plan["override"] and plan["link_override"], plan

        plan = compute_job_plan(
            override_jobs=7,
            env={"INIX_JOBS": "99"},
            mem_high_path=high,
            mem_max_path=maximum,
            meminfo_path=meminfo,
            cpu_max_path=cpu,
            host_cpus=128,
        )
        assert plan["jobs"] == 7 and plan["override"], plan

        for bad in ("0", "-1", "abc", "1.5"):
            _assert_raises_value_error(
                lambda b=bad: compute_job_plan(override_jobs=b, env={}),
                f"invalid override {bad!r}",
            )

    # 8. Real-host smoke check
    live = compute_job_plan()
    assert live["jobs"] >= 1 and live["link_jobs"] >= 1, live
    print(
        f"parallel_jobs: ok (live jobs={live['jobs']}, link_jobs={live['link_jobs']}, "
        f"cpus={live['cpus']}, source={live['mem_source']})"
    )
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument("--mode", choices=("build", "link"), default="build")
    parser.add_argument("--override", default=None)
    parser.add_argument("--lld-threads", action="store_true")
    parser.add_argument("--env", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    try:
        plan = compute_job_plan(override_jobs=args.override)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(plan, indent=2, sort_keys=True))
    elif args.env:
        print(f"export INIX_JOBS={plan['jobs']}")
        print(f"export INIX_LINK_JOBS={plan['link_jobs']}")
        print(f"export SWIFT_BUILD_JOBS={plan['jobs']}")
    elif args.lld_threads:
        print(f"--threads={plan['link_jobs']}")
    elif args.mode == "link":
        print(plan["link_jobs"])
    else:
        print(plan["jobs"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
