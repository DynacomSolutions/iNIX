#!/usr/bin/env python3
"""Cross-module invalidation and cache-key isolation regression suite.

Directly exercises REAL iNIX build-cache and cache-key code paths (no mock
cache reimplementation):

1. `scripts/ci/test_arm_cache_parallel.py`:
   - Real `build_parallel`, `_cache_key`, `make_graph`, `write_sources` backed
     by host `cc`/`ar` compilation and deterministic static archiving.
   - Cold baseline build compiles all 8 modules and executes expected output.
   - Implementation-only edit in leaf `AppShell.c` recompiles only `AppShell`,
     hits cache for the other 7 modules, and updates runtime output.
   - Public header edit in `CoreMath.h` invalidates `CoreMath` and transitive
     dependents (`RenderLayer`, `FeatureA`, `FeatureB`, `AppShell`) while
     keeping unrelated modules (`CoreTypes`, `CoreIO`, `NetLayer`) cached.
   - `_cache_key` changes across compiler versions (no cross-compiler collision).
2. `scripts/metal-wine/toolchain.py` (INIX-294):
   - Real `verified_cache()` rejects unpinned alien keys and rejects entries
     whose `ok.json` `sha256` disagrees with the directory key, while accepting
     a legitimate pinned+marked entry.
   - Real `prefix_for()` keys prefixes by host architecture and Wine version.
3. `scripts/runner/perf.py` (INIX-294):
   - Runs the real key-poisoning harness self-test (`perf.py --self-test`) to
     confirm wrong-key plants are caught loudly or ignored, never `FALSE-PASS`.

Modes:
  --self-test   Run all regression checks.
  --json PATH   Write structured JSON report to PATH.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence


REPO_ROOT = Path(__file__).resolve().parents[2]
CI_DIR = REPO_ROOT / "scripts" / "ci"
METAL_WINE_DIR = REPO_ROOT / "scripts" / "metal-wine"

for _p in (str(CI_DIR), str(METAL_WINE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import test_arm_cache_parallel as acp  # noqa: E402
import toolchain as mw_toolchain  # noqa: E402


@dataclass
class CheckResult:
    name: str
    status: str  # pass | fail | skip
    detail: str
    elapsed_ms: float = 0.0
    metrics: Dict[str, object] = field(default_factory=dict)


def run_suite() -> List[CheckResult]:
    cc = acp._find_tool("cc", "clang", "gcc")
    ar = acp._find_tool("ar", "llvm-ar")
    compiler_ver = acp._tool_version(cc)

    results: List[CheckResult] = []
    nodes = acp.make_graph()

    with tempfile.TemporaryDirectory(prefix="inix-invalidation-") as tmp:
        root = Path(tmp)
        src = root / "src"
        out = root / "out"
        cache = root / "cache"
        acp.write_sources(src, nodes)

        # 1. Cold baseline build via real test_arm_cache_parallel.build_parallel
        t0 = time.monotonic()
        cold = acp.build_parallel(nodes, src, out, cache, cc, ar, compiler_ver, jobs=4)
        cold_ok = (
            cold.compiler_invocations == len(nodes)
            and len(cold.cache_hits) == 0
            and cold.binary_output == "55"
        )
        results.append(
            CheckResult(
                name="cold_baseline_build",
                status="pass" if cold_ok else "fail",
                detail=f"compiled={cold.compiler_invocations}/{len(nodes)}, output={cold.binary_output} (expected 55)",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 2. Implementation-only edit in leaf AppShell.c -> only AppShell recompiles
        t0 = time.monotonic()
        (src / "AppShell.c").write_text(
            '#include "AppShell.h"\nint appshell_total(int x) { return featurea_run(x) + featureb_run(x) + 1; }\n',
            encoding="utf-8",
        )
        leaf_inc = acp.build_parallel(nodes, src, out, cache, cc, ar, compiler_ver, jobs=4)
        leaf_ok = (
            leaf_inc.compiled_modules == ["AppShell"]
            and len(leaf_inc.cache_hits) == len(nodes) - 1
            and leaf_inc.binary_output == "56"
            and leaf_inc.archive_sha256 != cold.archive_sha256
        )
        results.append(
            CheckResult(
                name="impl_only_leaf_avoids_cascade",
                status="pass" if leaf_ok else "fail",
                detail=f"recompiled={leaf_inc.compiled_modules}, cache_hits={len(leaf_inc.cache_hits)}, output={leaf_inc.binary_output} (expected 56)",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 3. Public header edit in CoreMath.h -> CoreMath + transitive dependents recompile, unrelated stay cached
        t0 = time.monotonic()
        (src / "CoreMath.h").write_text(
            '#pragma once\n#include "CoreTypes.h"\n#define INIX_MATH_FACTOR 5\nint coremath_eval(int x);\n',
            encoding="utf-8",
        )
        hdr_inc = acp.build_parallel(nodes, src, out, cache, cc, ar, compiler_ver, jobs=4)
        expected_rebuilt = {"CoreMath", "RenderLayer", "FeatureA", "FeatureB", "AppShell"}
        expected_hits = {"CoreTypes", "CoreIO", "NetLayer"}
        hdr_ok = (
            set(hdr_inc.compiled_modules) == expected_rebuilt
            and set(hdr_inc.cache_hits) == expected_hits
            and hdr_inc.binary_output == "72"
        )
        results.append(
            CheckResult(
                name="public_header_edit_cascades_dependents",
                status="pass" if hdr_ok else "fail",
                detail=(
                    f"recompiled={sorted(hdr_inc.compiled_modules)}, "
                    f"cache_hits={sorted(hdr_inc.cache_hits)}, "
                    f"output={hdr_inc.binary_output} (expected 72)"
                ),
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 4. Real _cache_key isolation across compiler versions
        t0 = time.monotonic()
        core_node = next(n for n in nodes if n.name == "CoreMath")
        dep_hashes = {"CoreTypes": acp._sha256_file(src / "CoreTypes.h")}
        key_a = acp._cache_key(core_node, src, dep_hashes, "cc-version-A")
        key_b = acp._cache_key(core_node, src, dep_hashes, "cc-version-B")
        key_ok = key_a != key_b
        results.append(
            CheckResult(
                name="real_cache_key_compiler_isolation",
                status="pass" if key_ok else "fail",
                detail=f"key_a={key_a[:12]} vs key_b={key_b[:12]} distinct={key_ok}",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 5. Real INIX-294 Metal/Wine cache-key poisoning rejection (scripts/metal-wine/toolchain.py)
        t0 = time.monotonic()
        pinned_sha = next(iter(mw_toolchain.PINNED))
        alien_sha = "0" * 64
        mw_cache = root / "mw-cache"

        # 5a. Alien unpinned key must be rejected
        alien_dir = mw_cache / alien_sha
        alien_dir.mkdir(parents=True, exist_ok=True)
        (alien_dir / "ok.json").write_text(json.dumps({"sha256": alien_sha}) + "\n", encoding="utf-8")
        alien_rejected = False
        try:
            mw_toolchain.verified_cache({"INIX_METAL_CACHE": str(mw_cache)})
        except mw_toolchain.ToolError:
            alien_rejected = True

        # 5b. Pinned directory with mismatched ok.json sha256 must be rejected
        poison_dir = mw_cache / pinned_sha
        poison_dir.mkdir(parents=True, exist_ok=True)
        (poison_dir / "ok.json").write_text(json.dumps({"sha256": alien_sha}) + "\n", encoding="utf-8")
        mismatch_rejected = False
        try:
            mw_toolchain.verified_cache({"INIX_METAL_CACHE": str(mw_cache)})
        except mw_toolchain.ToolError:
            mismatch_rejected = True

        # 5c. Properly pinned and marked entry must succeed
        (poison_dir / "ok.json").write_text(json.dumps({"sha256": pinned_sha}) + "\n", encoding="utf-8")
        accepted_sha = mw_toolchain.verified_cache({"INIX_METAL_CACHE": str(mw_cache)})

        mw_ok = alien_rejected and mismatch_rejected and (accepted_sha == pinned_sha)
        results.append(
            CheckResult(
                name="inix294_metal_cache_key_poison_rejected",
                status="pass" if mw_ok else "fail",
                detail=(
                    f"alien_rejected={alien_rejected}, mismatch_rejected={mismatch_rejected}, "
                    f"accepted_pinned={accepted_sha == pinned_sha}"
                ),
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 6. Real scripts/runner/perf.py INIX-294 key-poisoning harness self-test
        t0 = time.monotonic()
        proc = subprocess.run(
            [sys.executable, "-I", str(REPO_ROOT / "scripts" / "runner" / "perf.py"), "--self-test"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        lines = (proc.stdout or proc.stderr or "").strip().splitlines()
        summary = lines[-1] if lines else f"rc={proc.returncode}"
        results.append(
            CheckResult(
                name="inix294_runner_perf_key_poison_selftest",
                status="pass" if proc.returncode == 0 else "fail",
                detail=summary,
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

    return results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Cross-module invalidation and cache-key isolation regression suite")
    p.add_argument("--self-test", action="store_true", help="Run all invalidation checks")
    p.add_argument("--json", type=Path, help="Write structured JSON report to this path")
    return p.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    results = run_suite()
    passed = [r for r in results if r.status == "pass"]
    failed = [r for r in results if r.status == "fail"]
    report = {
        "schema": 1,
        "suite": "cross_module_invalidation",
        "passed": len(passed),
        "failed": len(failed),
        "status": "fail" if failed else "pass",
        "checks": [asdict(r) for r in results],
    }
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    for r in results:
        print(f"{r.status.upper():4s} {r.name}: {r.detail}")
    if failed:
        print(f"cross_module_invalidation: {len(failed)} check(s) failed ({len(passed)} passed)", file=sys.stderr)
        return 1
    print(f"cross_module_invalidation: {len(passed)} check(s) passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
