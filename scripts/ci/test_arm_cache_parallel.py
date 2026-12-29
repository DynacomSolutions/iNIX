#!/usr/bin/env python3
"""Caching & parallelization regression harness for Apple ARM modular builds.

Uses real host C compilation (`cc`/`clang`) and archiving (`ar`) backed by a
content-addressed build cache (SHA-256 of module source, transitive public
headers, compiler flags, and compiler version) with atomic temp+rename writes.

Verifies:
1. Cold vs warm incremental build cache hits:
   - Cold build compiles every module with the real host compiler.
   - Warm rebuild performs 0 compiler invocations and hits the cache 100%,
     producing an identical static archive SHA-256.
2. Shared build/module cache reuse across a clean workspace.
3. Cross-module incremental invalidation:
   - Implementation-only edit in a leaf module -> only leaf recompiles and
     produces a new real binary archive.
   - Public header edit in a core module -> core + all transitive dependents
     recompile cleanly and produce updated outputs.
4. High-parallelism multi-module compilation (-j concurrency race safety and
   deterministic output SHA-256 across serial vs parallel runs, plus atomic
   concurrent cache writes).
5. Real runtime execution of the linked test binary to verify the compiled
   modules behave identically across cold, warm, parallel, and invalidated runs.
6. Optional invocation of real iNIX cache self-tests (`dxrun_cache_test.sh`,
   `lazy_sdks.py --self-test`).

Modes:
  --self-test       Run all real compiler/cache/parallel checks.
  --jobs N          Parallel worker count for concurrency test (default: 8).
  --with-inix-cache Also run `dxrun_cache_test.sh` and `lazy_sdks.py --self-test`.
  --json PATH       Write structured JSON report to PATH.

Task: mo-ao6s0c
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple


REPO_ROOT = Path(__file__).resolve().parents[2]
COMPILE_FLAGS: Tuple[str, ...] = ("-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-fno-ident")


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
    compiler_invocations: int = 0
    elapsed_ms: float = 0.0
    object_hashes: Dict[str, str] = field(default_factory=dict)
    archive_sha256: str = ""
    binary_output: str = ""


@dataclass
class CheckResult:
    name: str
    status: str  # pass | fail | skip
    detail: str
    metrics: Dict[str, object] = field(default_factory=dict)


def _find_tool(*candidates: str) -> str:
    for cand in candidates:
        found = shutil.which(cand)
        if found:
            return found
    raise RuntimeError(f"required build tool not found in PATH: {', '.join(candidates)}")


def _tool_version(tool: str) -> str:
    proc = subprocess.run([tool, "--version"], capture_output=True, text=True, check=False)
    first = (proc.stdout or proc.stderr or "").splitlines()
    return first[0].strip() if first else tool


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
    # CoreTypes
    (src_dir / "CoreTypes.h").write_text(
        "#pragma once\ntypedef struct { int value; } inix_val_t;\ninix_val_t coretypes_make(int v);\n",
        encoding="utf-8",
    )
    (src_dir / "CoreTypes.c").write_text(
        '#include "CoreTypes.h"\ninix_val_t coretypes_make(int v) { inix_val_t r = { v }; return r; }\n',
        encoding="utf-8",
    )
    # CoreMath
    (src_dir / "CoreMath.h").write_text(
        '#pragma once\n#include "CoreTypes.h"\n#define INIX_MATH_FACTOR 3\nint coremath_eval(int x);\n',
        encoding="utf-8",
    )
    (src_dir / "CoreMath.c").write_text(
        '#include "CoreMath.h"\nint coremath_eval(int x) { return coretypes_make(x).value * INIX_MATH_FACTOR; }\n',
        encoding="utf-8",
    )
    # CoreIO
    (src_dir / "CoreIO.h").write_text(
        '#pragma once\n#include "CoreTypes.h"\nint coreio_read(int x);\n',
        encoding="utf-8",
    )
    (src_dir / "CoreIO.c").write_text(
        '#include "CoreIO.h"\nint coreio_read(int x) { return coretypes_make(x).value + 5; }\n',
        encoding="utf-8",
    )
    # NetLayer
    (src_dir / "NetLayer.h").write_text(
        '#pragma once\n#include "CoreIO.h"\nint netlayer_fetch(int x);\n',
        encoding="utf-8",
    )
    (src_dir / "NetLayer.c").write_text(
        '#include "NetLayer.h"\nint netlayer_fetch(int x) { return coreio_read(x) + 11; }\n',
        encoding="utf-8",
    )
    # RenderLayer
    (src_dir / "RenderLayer.h").write_text(
        '#pragma once\n#include "CoreMath.h"\nint renderlayer_score(int x);\n',
        encoding="utf-8",
    )
    (src_dir / "RenderLayer.c").write_text(
        '#include "RenderLayer.h"\nint renderlayer_score(int x) { return coremath_eval(x) + 2; }\n',
        encoding="utf-8",
    )
    # FeatureA
    (src_dir / "FeatureA.h").write_text(
        '#pragma once\n#include "NetLayer.h"\n#include "RenderLayer.h"\nint featurea_run(int x);\n',
        encoding="utf-8",
    )
    (src_dir / "FeatureA.c").write_text(
        '#include "FeatureA.h"\nint featurea_run(int x) { return netlayer_fetch(x) + renderlayer_score(x); }\n',
        encoding="utf-8",
    )
    # FeatureB
    (src_dir / "FeatureB.h").write_text(
        '#pragma once\n#include "CoreMath.h"\n#include "CoreIO.h"\nint featureb_run(int x);\n',
        encoding="utf-8",
    )
    (src_dir / "FeatureB.c").write_text(
        '#include "FeatureB.h"\nint featureb_run(int x) { return coremath_eval(x) + coreio_read(x); }\n',
        encoding="utf-8",
    )
    # AppShell
    (src_dir / "AppShell.h").write_text(
        '#pragma once\n#include "FeatureA.h"\n#include "FeatureB.h"\nint appshell_total(int x);\n',
        encoding="utf-8",
    )
    (src_dir / "AppShell.c").write_text(
        '#include "AppShell.h"\nint appshell_total(int x) { return featurea_run(x) + featureb_run(x); }\n',
        encoding="utf-8",
    )
    # Main driver (outside module graph, links libinix_modular.a)
    (src_dir / "main.c").write_text(
        '#include <stdio.h>\n#include "AppShell.h"\nint main(void) { printf("%d\\n", appshell_total(4)); return 0; }\n',
        encoding="utf-8",
    )


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _cache_key(
    node: BuildNode,
    src_dir: Path,
    dep_iface_hashes: Dict[str, str],
    compiler_ver: str,
) -> str:
    h = hashlib.sha256()
    h.update(f"cc:{compiler_ver}\0".encode("utf-8"))
    h.update(f"flags:{' '.join(COMPILE_FLAGS)}\0".encode("utf-8"))
    h.update(f"mod:{node.name}\0".encode("utf-8"))
    h.update(b"hdr:")
    h.update((src_dir / node.public_header).read_bytes())
    h.update(b"\0src:")
    h.update((src_dir / node.impl_file).read_bytes())
    for dep in sorted(node.deps):
        h.update(f"\0dep:{dep}:{dep_iface_hashes[dep]}".encode("utf-8"))
    return h.hexdigest()


def _atomic_write(dest: Path, data: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    tmp.replace(dest)


def _compile_unit(
    node: BuildNode,
    src_dir: Path,
    out_dir: Path,
    cache_dir: Path,
    dep_iface_hashes: Dict[str, str],
    cc: str,
    compiler_ver: str,
) -> Tuple[str, bool, str]:
    """Compile one C module with real host cc, or restore from content-addressed cache."""
    key = _cache_key(node, src_dir, dep_iface_hashes, compiler_ver)
    cache_obj = cache_dir / f"{key}.o"
    out_obj = out_dir / f"{node.name}.o"

    if cache_obj.is_file():
        data = cache_obj.read_bytes()
        _atomic_write(out_obj, data)
        return node.name, True, _sha256_bytes(data)

    tmp_obj = out_dir / f".{node.name}.{os.getpid()}.{threading.get_ident()}.o"
    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [cc, *COMPILE_FLAGS, "-I", str(src_dir), "-c", str(src_dir / node.impl_file), "-o", str(tmp_obj)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"cc failed for {node.name}: {proc.stderr.strip()}")

    data = tmp_obj.read_bytes()
    tmp_obj.replace(out_obj)
    _atomic_write(cache_obj, data)
    return node.name, False, _sha256_bytes(data)


def _create_deterministic_archive(ar: str, out_archive: Path, obj_paths: Sequence[Path]) -> str:
    """Create a deterministic static archive (ar rcsD) and return its SHA-256."""
    if out_archive.exists():
        out_archive.unlink()
    sorted_objs = [str(p) for p in sorted(obj_paths, key=lambda p: p.name)]
    # GNU ar supports 'D' for deterministic timestamps/uid/gid.
    proc = subprocess.run([ar, "rcsD", str(out_archive), *sorted_objs], capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        proc = subprocess.run([ar, "rcs", str(out_archive), *sorted_objs], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"ar failed: {proc.stderr.strip()}")
    return _sha256_file(out_archive)


def _link_and_run(cc: str, src_dir: Path, out_dir: Path, archive: Path) -> str:
    exe = out_dir / "modular_runner"
    cmd = [cc, *COMPILE_FLAGS, "-I", str(src_dir), str(src_dir / "main.c"), str(archive), "-o", str(exe)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"link failed: {proc.stderr.strip()}")
    run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
    if run.returncode != 0:
        raise RuntimeError(f"linked binary exited {run.returncode}: {run.stderr.strip()}")
    return run.stdout.strip()


def build_parallel(
    nodes: Sequence[BuildNode],
    src_dir: Path,
    out_dir: Path,
    cache_dir: Path,
    cc: str,
    ar: str,
    compiler_ver: str,
    jobs: int = 4,
    link_binary: bool = True,
) -> BuildStats:
    """Build the DAG level-by-level in parallel with a real shared object cache."""
    t0 = time.monotonic()
    by_name = {n.name: n for n in nodes}
    iface_hashes = {n.name: _sha256_file(src_dir / n.public_header) for n in nodes}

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
                    cc,
                    compiler_ver,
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

    obj_paths = [out_dir / f"{n.name}.o" for n in nodes]
    archive_path = out_dir / "libinix_modular.a"
    archive_sha = _create_deterministic_archive(ar, archive_path, obj_paths)
    binary_out = _link_and_run(cc, src_dir, out_dir, archive_path) if link_binary else ""

    return BuildStats(
        compiled_modules=sorted(compiled),
        cache_hits=sorted(hits),
        compiler_invocations=len(compiled),
        elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
        object_hashes=dict(sorted(hashes.items())),
        archive_sha256=archive_sha,
        binary_output=binary_out,
    )


def _run_inix_cache_script(name: str, cmd: Sequence[str]) -> CheckResult:
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=False)
    elapsed_ms = round((time.monotonic() - t0) * 1000, 2)
    last_line = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip().splitlines()
    summary = last_line[-1] if last_line else f"rc={proc.returncode}"
    return CheckResult(
        name=name,
        status="pass" if proc.returncode == 0 else "fail",
        detail=summary,
        metrics={"elapsed_ms": elapsed_ms, "returncode": proc.returncode},
    )


def run_suite(jobs: int, with_inix_cache: bool) -> List[CheckResult]:
    cc = _find_tool("cc", "clang", "gcc")
    ar = _find_tool("ar", "llvm-ar")
    compiler_ver = _tool_version(cc)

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

        # Expected value for x=4 with INIX_MATH_FACTOR=3:
        # coremath(4)=12, coreio(4)=9, netlayer(4)=20, renderlayer(4)=14
        # featurea(4)=34, featureb(4)=21, appshell(4)=55
        expected_v1 = "55"

        # 1. Real cold build vs real warm rebuild
        cold = build_parallel(nodes, ws1_src, ws1_out, cache_dir, cc, ar, compiler_ver, jobs=jobs)
        warm = build_parallel(nodes, ws1_src, ws1_out, cache_dir, cc, ar, compiler_ver, jobs=jobs)
        warm_ok = (
            cold.compiler_invocations == len(nodes)
            and warm.compiler_invocations == 0
            and len(warm.cache_hits) == len(nodes)
            and cold.archive_sha256 == warm.archive_sha256
            and cold.binary_output == expected_v1
            and warm.binary_output == expected_v1
        )
        results.append(
            CheckResult(
                name="cold_vs_warm_incremental",
                status="pass" if warm_ok else "fail",
                detail=(
                    f"cold={cold.elapsed_ms}ms ({cold.compiler_invocations} cc calls) -> "
                    f"warm={warm.elapsed_ms}ms ({warm.compiler_invocations} cc calls, {len(warm.cache_hits)} cache hits), "
                    f"archive_sha256={warm.archive_sha256[:12]}, output={warm.binary_output}"
                ),
                metrics={
                    "compiler": compiler_ver,
                    "cold_ms": cold.elapsed_ms,
                    "warm_ms": warm.elapsed_ms,
                    "cold_cc_calls": cold.compiler_invocations,
                    "warm_cc_calls": warm.compiler_invocations,
                    "warm_cache_hits": len(warm.cache_hits),
                    "archive_sha256": warm.archive_sha256,
                },
            )
        )

        # 2. Shared cache reuse across a clean workspace
        write_sources(ws2_src, nodes)
        shared = build_parallel(nodes, ws2_src, ws2_out, cache_dir, cc, ar, compiler_ver, jobs=jobs)
        shared_ok = (
            shared.compiler_invocations == 0
            and len(shared.cache_hits) == len(nodes)
            and shared.archive_sha256 == cold.archive_sha256
            and shared.binary_output == expected_v1
        )
        results.append(
            CheckResult(
                name="shared_cache_clean_workspace",
                status="pass" if shared_ok else "fail",
                detail=f"clean workspace reused {len(shared.cache_hits)}/{len(nodes)} real .o files, archive match={shared.archive_sha256 == cold.archive_sha256}",
                metrics={"cache_hits": len(shared.cache_hits), "cc_calls": shared.compiler_invocations},
            )
        )

        # 3. Implementation-only edit in leaf module -> only AppShell recompiles
        leaf_impl = ws1_src / "AppShell.c"
        leaf_impl.write_text(
            '#include "AppShell.h"\nint appshell_total(int x) { return featurea_run(x) + featureb_run(x) + 1; }\n',
            encoding="utf-8",
        )
        leaf_inc = build_parallel(nodes, ws1_src, ws1_out, cache_dir, cc, ar, compiler_ver, jobs=jobs)
        leaf_ok = (
            leaf_inc.compiled_modules == ["AppShell"]
            and len(leaf_inc.cache_hits) == len(nodes) - 1
            and leaf_inc.binary_output == "56"
            and leaf_inc.archive_sha256 != cold.archive_sha256
        )
        results.append(
            CheckResult(
                name="invalidation_leaf_impl_only",
                status="pass" if leaf_ok else "fail",
                detail=f"recompiled={leaf_inc.compiled_modules}, cache_hits={len(leaf_inc.cache_hits)}, output={leaf_inc.binary_output}",
                metrics={"recompiled": leaf_inc.compiled_modules, "output": leaf_inc.binary_output},
            )
        )

        # 4. Public header edit in CoreMath.h -> CoreMath + transitive dependents recompile
        core_hdr = ws1_src / "CoreMath.h"
        core_hdr.write_text(
            '#pragma once\n#include "CoreTypes.h"\n#define INIX_MATH_FACTOR 5\nint coremath_eval(int x);\n',
            encoding="utf-8",
        )
        core_inc = build_parallel(nodes, ws1_src, ws1_out, cache_dir, cc, ar, compiler_ver, jobs=jobs)
        expected_rebuilt = {"CoreMath", "RenderLayer", "FeatureA", "FeatureB", "AppShell"}
        actual_rebuilt = set(core_inc.compiled_modules)
        # x=4, factor=5: coremath=20, coreio=9, net=20, render=22, featA=42, featB=29, shell=71+1=72
        core_ok = actual_rebuilt == expected_rebuilt and core_inc.binary_output == "72"
        results.append(
            CheckResult(
                name="invalidation_core_public_header",
                status="pass" if core_ok else "fail",
                detail=f"recompiled={sorted(actual_rebuilt)}, output={core_inc.binary_output} (expected 72)",
                metrics={"recompiled": sorted(actual_rebuilt), "output": core_inc.binary_output},
            )
        )

        # 5. Parallel determinism (-j1 vs -jN bit-for-bit identical archive + binary output)
        serial = build_parallel(nodes, ws2_src, par_out_a, par_cache_a, cc, ar, compiler_ver, jobs=1)
        parallel = build_parallel(nodes, ws2_src, par_out_b, par_cache_b, cc, ar, compiler_ver, jobs=max(2, jobs))
        det_ok = (
            serial.archive_sha256 == parallel.archive_sha256
            and serial.object_hashes == parallel.object_hashes
            and serial.binary_output == parallel.binary_output == expected_v1
        )
        results.append(
            CheckResult(
                name="parallel_determinism",
                status="pass" if det_ok else "fail",
                detail=(
                    f"-j1 archive={serial.archive_sha256[:12]} vs -j{max(2, jobs)} archive={parallel.archive_sha256[:12]} "
                    f"match={det_ok}"
                ),
                metrics={
                    "jobs": max(2, jobs),
                    "serial_ms": serial.elapsed_ms,
                    "parallel_ms": parallel.elapsed_ms,
                    "archive_sha256": parallel.archive_sha256,
                },
            )
        )

    if with_inix_cache:
        results.append(_run_inix_cache_script("inix_dxrun_cache_test", ["sh", "scripts/darwinuser/dxrun_cache_test.sh"]))
        results.append(_run_inix_cache_script("inix_lazy_sdks_selftest", ["python3", "-I", "scripts/sdk/lazy_sdks.py", "--self-test"]))

    return results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Real-compiler caching & parallelization regression harness")
    p.add_argument("--self-test", action="store_true", help="Run real cc/ar cache and parallel checks")
    p.add_argument("--jobs", type=int, default=4, help="Parallel worker count for concurrency test")
    p.add_argument("--with-inix-cache", action="store_true", help="Also run iNIX dxrun/lazy_sdks cache self-tests")
    p.add_argument("--json", type=Path, help="Write structured JSON report to this path")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.jobs < 1:
        print("error: --jobs must be >= 1", file=sys.stderr)
        return 2

    results = run_suite(args.jobs, args.with_inix_cache)
    failed = [r for r in results if r.status == "fail"]
    passed = [r for r in results if r.status == "pass"]
    skipped = [r for r in results if r.status == "skip"]
    report = {
        "schema": 1,
        "suite": "arm_cache_parallel",
        "task": "mo-ao6s0c",
        "jobs": args.jobs,
        "passed": len(passed),
        "failed": len(failed),
        "skipped": len(skipped),
        "status": "fail" if failed else "pass",
        "checks": [asdict(r) for r in results],
    }

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    for r in results:
        print(f"{r.status.upper():4s} {r.name}: {r.detail}")

    if failed:
        print(f"arm_cache_parallel: {len(failed)} check(s) failed ({len(passed)} passed, {len(skipped)} skipped)", file=sys.stderr)
        return 1
    print(f"arm_cache_parallel: {len(passed)} check(s) passed ({len(skipped)} skipped)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
