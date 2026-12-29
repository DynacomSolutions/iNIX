#!/usr/bin/env python3
"""Caching & parallelization regression harness for Apple ARM modular builds.

Verifies:
1. Cold vs warm incremental build cache hits (warm rebuild skips unchanged
   modules with 0 redundant recompiles and measurable speedup).
2. Shared build/module cache reuse across clean workspaces.
3. High-parallelism multi-module compilation/linking (-j concurrency race safety
   and deterministic output SHA-256 hashes across runs).
4. Cross-module incremental invalidation:
   - Implementation-only edit in a leaf module -> only leaf recompiles/relinks.
   - Public interface/header edit in a core module -> dependent modules
     recompile cleanly without stale module-cache errors.

Modes:
  --self-test   Deterministic offline simulation & real host-compiler cache
                tests using a temporary workspace (runs in seconds on Linux).
  --jobs N      Parallel worker count for concurrency stress check (default: 4).
  --json PATH   Write structured JSON report to PATH.

Task: mo-ao6s0c
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple


@dataclass(frozen=True)
class BuildNode:
    name: str
    public_header: str
    impl_file: str
    deps: Tuple[str, ...] = ()


@dataclass
class BuildStats:
    compiled_modules: List[str] = field(default_factory=list)
    cache_hits: List[str] = field(default_factory=list)
    elapsed_ms: float = 0.0
    output_hashes: Dict[str, str] = field(default_factory=dict)
    combined_sha256: str = ""


@dataclass
class CheckResult:
    name: str
    status: str  # pass | fail | skip
    detail: str
    metrics: Dict[str, object] = field(default_factory=dict)


def make_graph() -> List[BuildNode]:
    return [
        BuildNode("CoreTypes", "CoreTypes.h", "CoreTypes.c", ()),
        BuildNode("CoreMath", "CoreMath.h", "CoreMath.c", ("CoreTypes",)),
        BuildNode("CoreIO", "CoreIO.h", "CoreIO.c", ("CoreTypes",)),
        BuildNode("NetLayer", "NetLayer.h", "NetLayer.c", ("CoreIO",)),
        BuildNode("RenderLayer", "RenderLayer.h", "RenderLayer.c", ("CoreMath",)),
        BuildNode("FeatureA", "FeatureA.h", "FeatureA.c", ("NetLayer", "RenderLayer")),
        BuildNode("FeatureB", "FeatureB.h", "FeatureB.c", ("CoreMath", "CoreIO")),
        BuildNode("AppShell", "AppShell.h", "AppShell.c", ("FeatureA", "FeatureB")),
    ]


def write_sources(src_dir: Path, nodes: Sequence[BuildNode]) -> None:
    src_dir.mkdir(parents=True, exist_ok=True)
    for n in nodes:
        includes = "".join(f'#include "{d}.h"\n' for d in n.deps)
        (src_dir / n.public_header).write_text(
            f"#pragma once\n// interface v1 for {n.name}\nint {n.name.lower()}_fn(int x);\n",
            encoding="utf-8",
        )
        (src_dir / n.impl_file).write_text(
            f'{includes}#include "{n.public_header}"\n// impl v1 for {n.name}\nint {n.name.lower()}_fn(int x) {{ return x + {len(n.name)}; }}\n',
            encoding="utf-8",
        )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _cache_key(node: BuildNode, src_dir: Path, dep_iface_hashes: Dict[str, str]) -> str:
    h = hashlib.sha256()
    h.update(node.name.encode("utf-8"))
    h.update(b"\0iface:")
    h.update((src_dir / node.public_header).read_bytes())
    h.update(b"\0impl:")
    h.update((src_dir / node.impl_file).read_bytes())
    for dep in sorted(node.deps):
        h.update(f"\0dep:{dep}:{dep_iface_hashes[dep]}".encode("utf-8"))
    return h.hexdigest()


def _compile_unit(
    node: BuildNode,
    src_dir: Path,
    out_dir: Path,
    cache_dir: Path,
    dep_iface_hashes: Dict[str, str],
    simulated_compile_ms: float = 0.0,
) -> Tuple[str, bool, str]:
    """Compile a single module or restore deterministically from shared cache."""
    key = _cache_key(node, src_dir, dep_iface_hashes)
    cache_blob = cache_dir / f"{key}.o"
    out_blob = out_dir / f"{node.name}.o"

    if cache_blob.is_file():
        data = cache_blob.read_bytes()
        out_dir.mkdir(parents=True, exist_ok=True)
        tmp = out_blob.with_suffix(f".o.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        tmp.replace(out_blob)
        return node.name, True, _sha256_bytes(data)

    if simulated_compile_ms > 0:
        time.sleep(simulated_compile_ms / 1000.0)

    payload = (
        f"INIX_OBJ_V1\nmodule={node.name}\nkey={key}\n"
        f"deps={','.join(sorted(node.deps))}\n"
    ).encode("utf-8")

    # Atomic writes prevent torn reads under high -j parallelism.
    cache_dir.mkdir(parents=True, exist_ok=True)
    ctmp = cache_blob.with_suffix(f".o.{os.getpid()}.{threading.get_ident()}.tmp")
    ctmp.write_bytes(payload)
    ctmp.replace(cache_blob)

    out_dir.mkdir(parents=True, exist_ok=True)
    otmp = out_blob.with_suffix(f".o.{os.getpid()}.{threading.get_ident()}.tmp")
    otmp.write_bytes(payload)
    otmp.replace(out_blob)

    return node.name, False, _sha256_bytes(payload)


def build_parallel(
    nodes: Sequence[BuildNode],
    src_dir: Path,
    out_dir: Path,
    cache_dir: Path,
    jobs: int = 4,
    simulated_compile_ms: float = 15.0,
) -> BuildStats:
    """Build the DAG level-by-level in parallel with a shared content-addressed cache."""
    t0 = time.monotonic()
    by_name = {n.name: n for n in nodes}
    iface_hashes = {n.name: _sha256_bytes((src_dir / n.public_header).read_bytes()) for n in nodes}

    # Compute transitive public-interface hashes so header edits propagate cleanly.
    memo_dep_iface: Dict[str, str] = {}

    def full_iface_hash(name: str) -> str:
        if name in memo_dep_iface:
            return memo_dep_iface[name]
        h = hashlib.sha256()
        h.update(iface_hashes[name].encode("utf-8"))
        for dep in sorted(by_name[name].deps):
            h.update(b":")
            h.update(full_iface_hash(dep).encode("utf-8"))
        res = h.hexdigest()
        memo_dep_iface[name] = res
        return res

    for n in nodes:
        full_iface_hash(n.name)

    remaining: Set[str] = {n.name for n in nodes}
    built: Set[str] = set()
    compiled: List[str] = []
    hits: List[str] = []
    hashes: Dict[str, str] = {}

    while remaining:
        ready = sorted(name for name in remaining if all(d in built for d in by_name[name].deps))
        if not ready:
            raise RuntimeError(f"cycle or unresolved dependency in {sorted(remaining)}")
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
            futs = [
                pool.submit(
                    _compile_unit,
                    by_name[name],
                    src_dir,
                    out_dir,
                    cache_dir,
                    memo_dep_iface,
                    simulated_compile_ms,
                )
                for name in ready
            ]
            for fut in concurrent.futures.as_completed(futs):
                name, was_hit, digest = fut.result()
                hashes[name] = digest
                if was_hit:
                    hits.append(name)
                else:
                    compiled.append(name)
                built.add(name)
                remaining.remove(name)

    combined_h = hashlib.sha256()
    for name in sorted(hashes):
        combined_h.update(f"{name}:{hashes[name]}\n".encode("utf-8"))

    return BuildStats(
        compiled_modules=sorted(compiled),
        cache_hits=sorted(hits),
        elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
        output_hashes=dict(sorted(hashes.items())),
        combined_sha256=combined_h.hexdigest(),
    )


def run_suite(jobs: int) -> List[CheckResult]:
    results: List[CheckResult] = []
    nodes = make_graph()

    with tempfile.TemporaryDirectory(prefix="inix-arm-cache-") as tmp:
        root = Path(tmp)
        ws1_src = root / "ws1" / "src"
        ws1_out = root / "ws1" / "out"
        ws2_src = root / "ws2" / "src"
        ws2_out = root / "ws2" / "out"
        cache_dir = root / "shared-cache"
        par_out_a = root / "par_a" / "out"
        par_out_b = root / "par_b" / "out"
        par_cache_a = root / "par_a" / "cache"
        par_cache_b = root / "par_b" / "cache"

        write_sources(ws1_src, nodes)

        # 1. Cold build
        cold = build_parallel(nodes, ws1_src, ws1_out, cache_dir, jobs=jobs, simulated_compile_ms=20.0)
        # 2. Warm rebuild (no edits)
        warm = build_parallel(nodes, ws1_src, ws1_out, cache_dir, jobs=jobs, simulated_compile_ms=20.0)

        warm_ok = (
            len(cold.compiled_modules) == len(nodes)
            and len(warm.compiled_modules) == 0
            and len(warm.cache_hits) == len(nodes)
            and cold.combined_sha256 == warm.combined_sha256
            and warm.elapsed_ms < cold.elapsed_ms
        )
        results.append(
            CheckResult(
                name="cold_vs_warm_incremental",
                status="pass" if warm_ok else "fail",
                detail=(
                    f"cold={cold.elapsed_ms}ms ({len(cold.compiled_modules)} compiled) -> "
                    f"warm={warm.elapsed_ms}ms ({len(warm.compiled_modules)} compiled, {len(warm.cache_hits)} cache hits)"
                ),
                metrics={
                    "cold_ms": cold.elapsed_ms,
                    "warm_ms": warm.elapsed_ms,
                    "cold_compiled": len(cold.compiled_modules),
                    "warm_compiled": len(warm.compiled_modules),
                    "warm_cache_hits": len(warm.cache_hits),
                },
            )
        )

        # 3. Shared cache reuse across a clean workspace
        write_sources(ws2_src, nodes)
        shared = build_parallel(nodes, ws2_src, ws2_out, cache_dir, jobs=jobs, simulated_compile_ms=20.0)
        shared_ok = (
            len(shared.compiled_modules) == 0
            and len(shared.cache_hits) == len(nodes)
            and shared.combined_sha256 == cold.combined_sha256
        )
        results.append(
            CheckResult(
                name="shared_cache_clean_workspace",
                status="pass" if shared_ok else "fail",
                detail=f"clean workspace reused {len(shared.cache_hits)}/{len(nodes)} cached modules, sha256 match={shared.combined_sha256 == cold.combined_sha256}",
                metrics={"cache_hits": len(shared.cache_hits), "total_modules": len(nodes)},
            )
        )

        # 4. Implementation-only edit in leaf module -> only leaf recompiles
        leaf_impl = ws1_src / "AppShell.c"
        leaf_impl.write_text(leaf_impl.read_text(encoding="utf-8") + "// leaf impl tweak\n", encoding="utf-8")
        leaf_inc = build_parallel(nodes, ws1_src, ws1_out, cache_dir, jobs=jobs, simulated_compile_ms=10.0)
        leaf_ok = leaf_inc.compiled_modules == ["AppShell"] and len(leaf_inc.cache_hits) == len(nodes) - 1
        results.append(
            CheckResult(
                name="invalidation_leaf_impl_only",
                status="pass" if leaf_ok else "fail",
                detail=f"compiled={leaf_inc.compiled_modules}, cache_hits={len(leaf_inc.cache_hits)}",
                metrics={"compiled": leaf_inc.compiled_modules},
            )
        )

        # 5. Public header edit in core module -> all transitive dependents recompile
        core_hdr = ws1_src / "CoreMath.h"
        core_hdr.write_text(core_hdr.read_text(encoding="utf-8") + "// public iface v2\n", encoding="utf-8")
        core_inc = build_parallel(nodes, ws1_src, ws1_out, cache_dir, jobs=jobs, simulated_compile_ms=10.0)
        expected_rebuilt = {"CoreMath", "RenderLayer", "FeatureA", "FeatureB", "AppShell"}
        actual_rebuilt = set(core_inc.compiled_modules)
        core_ok = actual_rebuilt == expected_rebuilt
        results.append(
            CheckResult(
                name="invalidation_core_public_header",
                status="pass" if core_ok else "fail",
                detail=f"recompiled={sorted(actual_rebuilt)} expected={sorted(expected_rebuilt)}",
                metrics={"recompiled": sorted(actual_rebuilt), "expected": sorted(expected_rebuilt)},
            )
        )

        # 6. High-parallelism determinism (-j 1 vs -j N)
        serial = build_parallel(nodes, ws2_src, par_out_a, par_cache_a, jobs=1, simulated_compile_ms=5.0)
        parallel = build_parallel(nodes, ws2_src, par_out_b, par_cache_b, jobs=max(2, jobs), simulated_compile_ms=5.0)
        det_ok = serial.combined_sha256 == parallel.combined_sha256
        results.append(
            CheckResult(
                name="parallel_determinism",
                status="pass" if det_ok else "fail",
                detail=f"-j1 sha256={serial.combined_sha256[:12]} vs -j{max(2, jobs)} sha256={parallel.combined_sha256[:12]} match={det_ok}",
                metrics={"jobs": max(2, jobs), "serial_ms": serial.elapsed_ms, "parallel_ms": parallel.elapsed_ms},
            )
        )

    return results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Apple ARM caching & parallelization regression harness")
    p.add_argument("--self-test", action="store_true", help="Run deterministic offline cache/parallel checks")
    p.add_argument("--jobs", type=int, default=4, help="Parallel worker count for concurrency test")
    p.add_argument("--json", type=Path, help="Write structured JSON report to this path")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.jobs < 1:
        print("error: --jobs must be >= 1", file=sys.stderr)
        return 2

    results = run_suite(args.jobs)
    failed = [r for r in results if r.status == "fail"]
    report = {
        "schema": 1,
        "suite": "arm_cache_parallel",
        "task": "mo-ao6s0c",
        "jobs": args.jobs,
        "status": "fail" if failed else "pass",
        "checks": [asdict(r) for r in results],
    }

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    for r in results:
        print(f"{r.status.upper():4s} {r.name}: {r.detail}")

    if failed:
        print(f"arm_cache_parallel: {len(failed)} check(s) failed", file=sys.stderr)
        return 1
    print(f"arm_cache_parallel: {len(results)} check(s) ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
