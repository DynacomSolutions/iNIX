#!/usr/bin/env python3
"""Deterministic, memory-aware parallel build and link job capping for iNIX.

Offline, Python 3 standard library only (runs under ``python3 -I``).

Prevents runaway compiler/linker fan-out (e.g. 130+ parallel processes on a
high-core node inside an 8-12 GiB cgroup) while preserving full ``>= 1:1``
native parallelism on unconstrained hosts.

Precedence:
  1. Explicit user override (``--override N`` > ``INIX_JOBS`` > ``SWIFT_BUILD_JOBS``;
     and ``INIX_LINK_JOBS`` for link concurrency), validated in ``1..1024``.
  2. Memory cap from cgroup v2 hierarchy (``/proc/self/cgroup`` walked up to
     ``/sys/fs/cgroup``), taking the tightest finite ``memory.high``/``memory.max``
     (ignoring ``max`` and missing files) and clamping it against ``MemAvailable``
     from ``/proc/meminfo``.
  3. Fallback to ``/proc/meminfo`` (``MemAvailable``, then ``MemTotal``) when no
     finite cgroup memory limit is present.
  4. Reserves 25% headroom against the effective memory budget before dividing
     by per-job budgets (1.5 GiB compile, 2.0 GiB link).
  5. CPU cap from ``os.sched_getaffinity(0)`` (falling back to ``os.cpu_count()``),
     clamped by the tightest finite ``cpu.max`` in the cgroup v2 hierarchy.
  6. Always at least 1 job.

Usage:
  python3 -I scripts/ci/parallel_jobs.py [--mode build|link] [--override N]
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
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

MIB = 1024 * 1024
DEFAULT_PER_COMPILE_BYTES = 1536 * MIB  # 1.5 GiB per Swift/Clang/LLVM compile
DEFAULT_PER_LINK_BYTES = 2048 * MIB     # 2.0 GiB per ld64.lld/lld link process
DEFAULT_HEADROOM_RATIO = 0.25           # Reserve 25% RAM headroom for OS/drivers
MAX_JOB_OVERRIDE = 1024

CGROUP_ROOT = Path("/sys/fs/cgroup")
PROC_SELF_CGROUP = Path("/proc/self/cgroup")
PROC_MEMINFO = Path("/proc/meminfo")


def _parse_positive_int(raw: str | int, label: str, *, max_value: int = MAX_JOB_OVERRIDE) -> int:
    text = str(raw).strip()
    if not re.fullmatch(r"[0-9]+", text):
        raise ValueError(f"{label} must be a positive integer, got {raw!r}")
    value = int(text)
    if value < 1:
        raise ValueError(f"{label} must be >= 1, got {value}")
    if value > max_value:
        raise ValueError(f"{label} must be <= {max_value}, got {value}")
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


def cgroup_v2_dirs(
    *,
    cgroup_root: Path = CGROUP_ROOT,
    proc_cgroup_path: Path = PROC_SELF_CGROUP,
) -> list[Path]:
    """Return cgroup v2 directories from the process's own cgroup up to ``cgroup_root``."""
    rel = ""
    try:
        for line in proc_cgroup_path.read_text(encoding="utf-8").splitlines():
            if line.startswith("0::"):
                rel = line[3:].strip()
                break
    except OSError:
        rel = ""

    parts = [p for p in rel.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        parts = []

    dirs: list[Path] = []
    for depth in range(len(parts), -1, -1):
        dirs.append(cgroup_root.joinpath(*parts[:depth]) if depth else cgroup_root)
    return dirs


def read_memory_bytes(
    *,
    cgroup_root: Path = CGROUP_ROOT,
    proc_cgroup_path: Path = PROC_SELF_CGROUP,
    meminfo_path: Path = PROC_MEMINFO,
) -> tuple[int | None, str]:
    """Return ``(bytes_limit, source)`` using the tightest cgroup v2 ancestor or ``/proc/meminfo``."""
    limits: list[tuple[int, str]] = []
    for d in cgroup_v2_dirs(cgroup_root=cgroup_root, proc_cgroup_path=proc_cgroup_path):
        for fname in ("memory.high", "memory.max"):
            val = _read_cgroup_int(d / fname)
            if val is not None:
                limits.append((val, f"cgroup:{fname}"))
    meminfo_fields: dict[str, int] = {}
    try:
        text = meminfo_path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    for line in text.splitlines():
        m = re.match(r"^(MemAvailable|MemTotal):\s+(\d+)\s+kB$", line.strip())
        if m:
            meminfo_fields[m.group(1)] = int(m.group(2)) * 1024

    if limits:
        best_val, best_src = min(limits, key=lambda item: item[0])
        mem_avail = meminfo_fields.get("MemAvailable", 0)
        if mem_avail > 0 and mem_avail < best_val:
            return mem_avail, "proc:MemAvailable"
        return best_val, best_src

    if "MemAvailable" in meminfo_fields and meminfo_fields["MemAvailable"] > 0:
        return meminfo_fields["MemAvailable"], "proc:MemAvailable"
    if "MemTotal" in meminfo_fields and meminfo_fields["MemTotal"] > 0:
        return meminfo_fields["MemTotal"], "proc:MemTotal"
    return None, "unavailable"


def read_affinity_cpus() -> int:
    """Return usable CPU count from process CPU affinity, falling back to ``os.cpu_count()``."""
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except (AttributeError, OSError):
        return max(1, os.cpu_count() or 1)


def read_cpu_limit(
    *,
    cgroup_root: Path = CGROUP_ROOT,
    proc_cgroup_path: Path = PROC_SELF_CGROUP,
    host_cpus: int | None = None,
) -> int:
    """Return usable CPU count clamped by the tightest finite cgroup v2 ``cpu.max``."""
    cpus = host_cpus if host_cpus is not None else read_affinity_cpus()
    if cpus < 1:
        cpus = 1

    best = cpus
    for d in cgroup_v2_dirs(cgroup_root=cgroup_root, proc_cgroup_path=proc_cgroup_path):
        try:
            raw = (d / "cpu.max").read_text(encoding="utf-8").strip()
        except OSError:
            continue
        parts = raw.split()
        if len(parts) == 2 and parts[0] != "max":
            try:
                quota = int(parts[0])
                period = int(parts[1])
            except ValueError:
                continue
            if quota > 0 and period > 0:
                cgroup_cpus = max(1, math.ceil(quota / period))
                best = min(best, cgroup_cpus)
    return best


def _first_nonempty(candidates: list[tuple[str | int | None, str]]) -> tuple[str | int | None, str | None]:
    for val, label in candidates:
        if val is not None and str(val).strip() != "":
            return val, label
    return None, None


def compute_job_plan(
    *,
    override_jobs: str | int | None = None,
    override_link_jobs: str | int | None = None,
    env: dict[str, str] | None = None,
    cgroup_root: Path = CGROUP_ROOT,
    proc_cgroup_path: Path = PROC_SELF_CGROUP,
    meminfo_path: Path = PROC_MEMINFO,
    host_cpus: int | None = None,
    per_compile_bytes: int = DEFAULT_PER_COMPILE_BYTES,
    per_link_bytes: int = DEFAULT_PER_LINK_BYTES,
    headroom_ratio: float = DEFAULT_HEADROOM_RATIO,
) -> dict[str, Any]:
    """Compute build and link job counts with explicit override support."""
    if per_compile_bytes < 1 or per_link_bytes < 1:
        raise ValueError("per-job byte budgets must be >= 1")
    if not (0.0 <= headroom_ratio < 1.0):
        raise ValueError("headroom_ratio must be in [0.0, 1.0)")

    environ = os.environ if env is None else env
    cpus = read_cpu_limit(
        cgroup_root=cgroup_root,
        proc_cgroup_path=proc_cgroup_path,
        host_cpus=host_cpus,
    )
    mem_bytes, mem_source = read_memory_bytes(
        cgroup_root=cgroup_root,
        proc_cgroup_path=proc_cgroup_path,
        meminfo_path=meminfo_path,
    )

    if mem_bytes is not None:
        usable_bytes = max(1, int(mem_bytes * (1.0 - headroom_ratio)))
        mem_compile_cap = max(1, usable_bytes // per_compile_bytes)
        mem_link_cap = max(1, usable_bytes // per_link_bytes)
        auto_jobs = max(1, min(cpus, mem_compile_cap))
        auto_link_jobs = max(1, min(auto_jobs, mem_link_cap))
    else:
        usable_bytes = None
        auto_jobs = cpus
        auto_link_jobs = cpus

    raw_jobs, jobs_label = _first_nonempty([
        (override_jobs, "--override"),
        (environ.get("INIX_JOBS"), "INIX_JOBS"),
        (environ.get("SWIFT_BUILD_JOBS"), "SWIFT_BUILD_JOBS"),
    ])
    if raw_jobs is not None and jobs_label is not None:
        jobs = _parse_positive_int(raw_jobs, jobs_label)
        jobs_override = True
    else:
        jobs = auto_jobs
        jobs_override = False

    raw_link, link_label = _first_nonempty([
        (override_link_jobs, "--override-link"),
        (environ.get("INIX_LINK_JOBS"), "INIX_LINK_JOBS"),
    ])
    if raw_link is not None and link_label is not None:
        link_jobs = _parse_positive_int(raw_link, link_label)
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
        "usable_mem_bytes": usable_bytes,
        "headroom_ratio": headroom_ratio,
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


def _run_cli(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    run_env = os.environ.copy()
    for key in ("INIX_JOBS", "INIX_LINK_JOBS", "SWIFT_BUILD_JOBS"):
        run_env.pop(key, None)
    if env is not None:
        run_env.update(env)
    return subprocess.run(
        [sys.executable, "-I", str(Path(__file__).resolve()), *args],
        capture_output=True,
        text=True,
        env=run_env,
        check=False,
    )


def self_test() -> int:
    with tempfile.TemporaryDirectory(prefix="inix-parallel-jobs-") as td:
        root = Path(td)
        cg = root / "cgroup"
        scope = cg / "user.slice" / "user-1000.slice" / "run-scope.scope"
        scope.mkdir(parents=True)
        proc_cg = root / "proc_self_cgroup"
        meminfo = root / "meminfo"

        # 1. Nested cgroup v2 hierarchy: root has "max", nested scope has MemoryHigh=8G / MemoryMax=12G
        proc_cg.write_text("0::/user.slice/user-1000.slice/run-scope.scope\n", encoding="utf-8")
        (cg / "memory.high").write_text("max\n", encoding="utf-8")
        (cg / "memory.max").write_text("max\n", encoding="utf-8")
        (cg / "cpu.max").write_text("max 100000\n", encoding="utf-8")
        (scope / "memory.high").write_text(str(8 * 1024 * MIB) + "\n", encoding="utf-8")
        (scope / "memory.max").write_text(str(12 * 1024 * MIB) + "\n", encoding="utf-8")
        meminfo.write_text("MemTotal: 268435456 kB\nMemAvailable: 268435456 kB\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=128,
        )
        # 8 GiB * 0.75 = 6 GiB usable -> 6/1.5 = 4 compile, 6/2.0 = 3 link
        assert plan["jobs"] == 4, plan
        assert plan["link_jobs"] == 3, plan
        assert plan["jobs"] * plan["per_compile_bytes"] <= 8 * 1024 * MIB, plan
        assert plan["link_jobs"] * plan["per_link_bytes"] <= 8 * 1024 * MIB, plan
        assert plan["mem_source"] == "cgroup:memory.high", plan
        assert not plan["override"], plan

        # 2. Ancestor cgroup tighter than leaf scope: parent 6 GiB beats child 12 GiB
        parent = cg / "user.slice" / "user-1000.slice"
        (scope / "memory.high").write_text("max\n", encoding="utf-8")
        (scope / "memory.max").write_text(str(12 * 1024 * MIB) + "\n", encoding="utf-8")
        (parent / "memory.max").write_text(str(6 * 1024 * MIB) + "\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=128,
        )
        # 6 GiB * 0.75 = 4.5 GiB usable -> 4.5/1.5 = 3 compile, 4.5/2.0 = 2 link
        assert plan["jobs"] == 3, plan
        assert plan["link_jobs"] == 2, plan
        assert plan["mem_source"] == "cgroup:memory.max", plan

        # 2b. Large cgroup limit on a nearly full host is clamped against MemAvailable
        (parent / "memory.max").unlink()
        (scope / "memory.high").write_text("max\n", encoding="utf-8")
        (scope / "memory.max").write_text(str(64 * 1024 * MIB) + "\n", encoding="utf-8")
        meminfo.write_text("MemTotal: 268435456 kB\nMemAvailable: 6291456 kB\n", encoding="utf-8")  # 6 GiB
        plan = compute_job_plan(
            env={},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=128,
        )
        # 6 GiB * 0.75 = 4.5 GiB usable -> 4.5/1.5 = 3 compile, 4.5/2.0 = 2 link
        assert plan["mem_bytes"] == 6 * 1024 * MIB, plan
        assert plan["jobs"] == 3 and plan["link_jobs"] == 2, plan
        assert plan["mem_source"] == "proc:MemAvailable", plan

        # 3. Unlimited cgroups ("max") fall back to /proc/meminfo MemAvailable (unconstrained keeps full CPUs)
        (scope / "memory.max").write_text("max\n", encoding="utf-8")
        meminfo.write_text("MemTotal: 268435456 kB\nMemAvailable: 134217728 kB\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=32,
        )
        assert plan["jobs"] == 32 and plan["link_jobs"] == 32, plan
        assert plan["mem_source"] == "proc:MemAvailable", plan

        # 4. /proc/meminfo fallback to MemTotal when MemAvailable is missing
        meminfo.write_text("MemTotal: 8388608 kB\n", encoding="utf-8")  # 8 GiB
        plan = compute_job_plan(
            env={},
            cgroup_root=root / "missing-cg",
            proc_cgroup_path=root / "missing-proc",
            meminfo_path=meminfo,
            host_cpus=64,
        )
        assert plan["jobs"] == 4 and plan["link_jobs"] == 3, plan
        assert plan["mem_source"] == "proc:MemTotal", plan

        # 5. Tiny memory clamps to minimum 1 job
        (scope / "memory.max").write_text(str(512 * MIB) + "\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=16,
        )
        assert plan["jobs"] == 1 and plan["link_jobs"] == 1, plan

        # 6. Nested cgroup v2 cpu.max clamps host CPUs
        (scope / "memory.max").write_text("max\n", encoding="utf-8")
        (parent / "cpu.max").write_text("600000 100000\n", encoding="utf-8")
        (scope / "cpu.max").write_text("300000 100000\n", encoding="utf-8")
        meminfo.write_text("MemAvailable: 134217728 kB\n", encoding="utf-8")
        plan = compute_job_plan(
            env={},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=128,
        )
        assert plan["cpus"] == 3 and plan["jobs"] == 3 and plan["link_jobs"] == 3, plan

        # 7. CPU affinity helper matches sched_getaffinity (mocked so unconstrained hosts catch regressions)
        if hasattr(os, "sched_getaffinity"):
            orig_getaffinity = os.sched_getaffinity
            try:
                fake_cpus = {0, 2, 4}
                os.sched_getaffinity = lambda pid: fake_cpus
                assert read_affinity_cpus() == 3, read_affinity_cpus()
            finally:
                os.sched_getaffinity = orig_getaffinity
            aff_cpus = read_affinity_cpus()
            assert aff_cpus == len(os.sched_getaffinity(0)), aff_cpus
        else:
            aff_cpus = read_affinity_cpus()
            assert aff_cpus >= 1, aff_cpus

        # 8. Explicit override precedence (--override > INIX_JOBS > SWIFT_BUILD_JOBS), plus link_jobs cap
        (scope / "memory.high").write_text(str(8 * 1024 * MIB) + "\n", encoding="utf-8")
        (scope / "cpu.max").write_text("max 100000\n", encoding="utf-8")
        (parent / "cpu.max").write_text("max 100000\n", encoding="utf-8")
        plan = compute_job_plan(
            env={"INIX_JOBS": "12"},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=128,
        )
        assert plan["jobs"] == 12 and plan["link_jobs"] == 3 and plan["override"] and not plan["link_override"], plan

        plan = compute_job_plan(
            env={"SWIFT_BUILD_JOBS": "6"},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=128,
        )
        assert plan["jobs"] == 6 and plan["link_jobs"] == 3 and plan["override"], plan

        plan = compute_job_plan(
            env={"INIX_JOBS": "12", "SWIFT_BUILD_JOBS": "6", "INIX_LINK_JOBS": "2"},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=128,
        )
        assert plan["jobs"] == 12 and plan["link_jobs"] == 2 and plan["link_override"], plan

        plan = compute_job_plan(
            override_jobs=7,
            env={"INIX_JOBS": "99"},
            cgroup_root=cg,
            proc_cgroup_path=proc_cg,
            meminfo_path=meminfo,
            host_cpus=128,
        )
        assert plan["jobs"] == 7 and plan["override"], plan

        # 9. Invalid and out-of-range overrides are rejected (including > MAX_JOB_OVERRIDE)
        for bad in ("0", "-1", "abc", "1.5", str(MAX_JOB_OVERRIDE + 1)):
            _assert_raises_value_error(
                lambda b=bad: compute_job_plan(override_jobs=b, env={}),
                f"invalid override {bad!r}",
            )

        # 10. Path traversal in /proc/self/cgroup cannot escape cgroup_root
        proc_cg.write_text("0::/../../etc\n", encoding="utf-8")
        assert cgroup_v2_dirs(cgroup_root=cg, proc_cgroup_path=proc_cg) == [cg]

    # 11. CLI interface checks (--env, --mode build, --mode link, invalid override exit 2)
    r_env = _run_cli(["--env"], env={"INIX_JOBS": "5", "INIX_LINK_JOBS": "2"})
    assert r_env.returncode == 0, r_env.stderr
    assert r_env.stdout.splitlines() == [
        "export INIX_JOBS=5",
        "export INIX_LINK_JOBS=2",
        "export SWIFT_BUILD_JOBS=5",
    ], r_env.stdout

    r_build = _run_cli(["--mode", "build"], env={"SWIFT_BUILD_JOBS": "4"})
    assert r_build.returncode == 0 and r_build.stdout.strip() == "4", (r_build.returncode, r_build.stdout)

    r_link = _run_cli(["--mode", "link"], env={"INIX_LINK_JOBS": "2"})
    assert r_link.returncode == 0 and r_link.stdout.strip() == "2", (r_link.returncode, r_link.stdout)

    r_bad = _run_cli(["--mode", "build"], env={"INIX_JOBS": str(MAX_JOB_OVERRIDE + 1)})
    assert r_bad.returncode == 2, (r_bad.returncode, r_bad.stderr)

    # 12. Real-host smoke check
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
    elif args.mode == "link":
        print(plan["link_jobs"])
    else:
        print(plan["jobs"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
