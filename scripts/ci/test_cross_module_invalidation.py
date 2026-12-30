#!/usr/bin/env python3
"""Cross-module ABI/interface vs implementation invalidation regression suite.

Tests the exact incremental invalidation and cache-key isolation guarantees
required for Apple ARM modular builds using real host C compilation (`cc`) and
deterministic static archiving (`ar`):

1. Implementation-only edit in Module A (no public header / ABI change):
   - Module A's object key changes and Module A recompiles.
   - Module A's public interface hash stays identical.
   - Downstream Module B and transitive Module C keep identical cache keys
     (0 compiler invocations, 100% cache hit).
   - Unrelated sibling Module U stays a cache hit.
   - Relinking with the new Module A `.o` and cached B/C/U `.o` produces the
     updated runtime output.
2. Public header / interface edit in Module A:
   - Module A's public interface hash changes.
   - Module A, Module B, and transitive Module C all get new cache keys and
     recompile cleanly.
   - Unrelated sibling Module U remains a cache hit.
   - Relinked binary executes with the updated runtime output.
3. Cross-target cache key poisoning rejection (INIX-294 regression):
   - Builds separate entries for distinct `(target, sdk, flags)` tuples in a
     shared content-addressed cache with metadata sidecars.
   - Verifies a valid donor entry planted under the wrong target key is
     explicitly rejected and never silently reused or linked.
   - Verifies a shared cache cleanly serves each target its own entry without
     cross-contamination.
4. Byte-flip cache corruption detection (INIX-055 regression):
   - Flipping one byte in a cached `.o` is detected via SHA-256 verification
     and rejected loudly rather than linked.

Modes:
  --self-test   Run all regression checks.
  --json PATH   Write structured JSON report to PATH.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple


@dataclass(frozen=True)
class ModUnit:
    name: str
    deps: Tuple[str, ...] = ()


@dataclass(frozen=True)
class BuildTarget:
    triple: str
    sdk: str
    flags: Tuple[str, ...]


@dataclass
class BuildOutcome:
    recompiled: List[str] = field(default_factory=list)
    cache_hits: List[str] = field(default_factory=list)
    object_keys: Dict[str, str] = field(default_factory=dict)
    iface_hashes: Dict[str, str] = field(default_factory=dict)
    binary_output: str = ""


@dataclass
class CheckResult:
    name: str
    status: str  # pass | fail | skip
    detail: str
    elapsed_ms: float = 0.0
    metrics: Dict[str, object] = field(default_factory=dict)


class CacheIntegrityError(RuntimeError):
    """Raised when a cached entry fails integrity or key-metadata validation."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _find_tool(*candidates: str) -> str:
    for c in candidates:
        p = shutil.which(c)
        if p:
            return p
    raise RuntimeError(f"required tool not found in PATH: {', '.join(candidates)}")


def _tool_version(tool: str) -> str:
    proc = subprocess.run([tool, "--version"], capture_output=True, text=True, check=False)
    lines = (proc.stdout or proc.stderr or "").splitlines()
    return lines[0].strip() if lines else tool


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _write_initial_sources(src: Path) -> None:
    # ModA: base module with public ABI header + private impl
    _write(
        src / "ModA.h",
        "#pragma once\n#define MOD_A_SCALE 2\nint mod_a_compute(int x);\n",
    )
    _write(
        src / "ModA.c",
        '#include "ModA.h"\nint mod_a_compute(int x) { return x * MOD_A_SCALE + 1; }\n',
    )
    # ModB: depends on ModA
    _write(
        src / "ModB.h",
        '#pragma once\n#include "ModA.h"\nint mod_b_transform(int x);\n',
    )
    _write(
        src / "ModB.c",
        '#include "ModB.h"\nint mod_b_transform(int x) { return mod_a_compute(x) + 10; }\n',
    )
    # ModC: transitive dependent on ModB -> ModA
    _write(
        src / "ModC.h",
        '#pragma once\n#include "ModB.h"\nint mod_c_total(int x);\n',
    )
    _write(
        src / "ModC.c",
        '#include "ModC.h"\nint mod_c_total(int x) { return mod_b_transform(x) * 2; }\n',
    )
    # ModUnrelated: independent sibling module
    _write(
        src / "ModUnrelated.h",
        "#pragma once\nint mod_u_value(void);\n",
    )
    _write(
        src / "ModUnrelated.c",
        '#include "ModUnrelated.h"\nint mod_u_value(void) { return 7; }\n',
    )
    # Driver
    _write(
        src / "main.c",
        (
            "#include <stdio.h>\n"
            '#include "ModC.h"\n'
            '#include "ModUnrelated.h"\n'
            'int main(void) { printf("%d\\n", mod_c_total(5) + mod_u_value()); return 0; }\n'
        ),
    )


def _compute_iface_hash(
    unit: ModUnit,
    src_dir: Path,
    memo: Dict[str, str],
    by_name: Dict[str, ModUnit],
) -> str:
    if unit.name in memo:
        return memo[unit.name]
    h = hashlib.sha256()
    h.update(f"iface:{unit.name}\0".encode("utf-8"))
    h.update((src_dir / f"{unit.name}.h").read_bytes())
    for dep in sorted(unit.deps):
        h.update(f"\0dep_iface:{dep}:".encode("utf-8"))
        h.update(_compute_iface_hash(by_name[dep], src_dir, memo, by_name).encode("utf-8"))
    res = h.hexdigest()
    memo[unit.name] = res
    return res


def _compute_object_key(
    unit: ModUnit,
    src_dir: Path,
    dep_iface_hashes: Dict[str, str],
    target: BuildTarget,
    compiler_ver: str,
) -> str:
    h = hashlib.sha256()
    h.update(f"cc:{compiler_ver}\0".encode("utf-8"))
    h.update(f"triple:{target.triple}\0".encode("utf-8"))
    h.update(f"sdk:{target.sdk}\0".encode("utf-8"))
    h.update(f"flags:{' '.join(target.flags)}\0".encode("utf-8"))
    h.update(f"mod:{unit.name}\0".encode("utf-8"))
    h.update(b"hdr:")
    h.update((src_dir / f"{unit.name}.h").read_bytes())
    h.update(b"\0src:")
    h.update((src_dir / f"{unit.name}.c").read_bytes())
    for dep in sorted(unit.deps):
        h.update(f"\0dep:{dep}:{dep_iface_hashes[dep]}".encode("utf-8"))
    return h.hexdigest()


def _store_cache_entry(
    cache_dir: Path,
    key: str,
    obj_bytes: bytes,
    target: BuildTarget,
    mod_name: str,
    compiler_ver: str,
) -> None:
    entry_dir = cache_dir / key
    entry_dir.mkdir(parents=True, exist_ok=True)
    obj_path = entry_dir / f"{mod_name}.o"
    meta_path = entry_dir / "meta.json"
    tmp_obj = entry_dir / f".{mod_name}.{os.getpid()}.tmp"
    tmp_obj.write_bytes(obj_bytes)
    tmp_obj.replace(obj_path)
    meta = {
        "key": key,
        "module": mod_name,
        "triple": target.triple,
        "sdk": target.sdk,
        "flags": list(target.flags),
        "compiler": compiler_ver,
        "obj_sha256": _sha256(obj_bytes),
    }
    tmp_meta = entry_dir / f".meta.{os.getpid()}.tmp"
    tmp_meta.write_text(json.dumps(meta, sort_keys=True) + "\n", encoding="utf-8")
    tmp_meta.replace(meta_path)


def _load_cache_entry(
    cache_dir: Path,
    key: str,
    target: BuildTarget,
    mod_name: str,
    compiler_ver: str,
) -> Optional[bytes]:
    entry_dir = cache_dir / key
    obj_path = entry_dir / f"{mod_name}.o"
    meta_path = entry_dir / "meta.json"
    if not obj_path.is_file() or not meta_path.is_file():
        return None
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    if meta.get("key") != key:
        raise CacheIntegrityError(f"cache key mismatch: dir={key[:12]} meta={str(meta.get('key'))[:12]}")
    if meta.get("module") != mod_name:
        raise CacheIntegrityError(f"module mismatch in cache entry {key[:12]}: got {meta.get('module')!r}")
    if meta.get("triple") != target.triple or meta.get("sdk") != target.sdk:
        raise CacheIntegrityError(
            f"cross-target cache poison rejected for {mod_name}: "
            f"expected ({target.triple}, {target.sdk}), got ({meta.get('triple')}, {meta.get('sdk')})"
        )
    if meta.get("flags") != list(target.flags) or meta.get("compiler") != compiler_ver:
        raise CacheIntegrityError(f"flags/compiler mismatch in cache entry {key[:12]}")
    data = obj_path.read_bytes()
    actual_sha = _sha256(data)
    if actual_sha != meta.get("obj_sha256"):
        raise CacheIntegrityError(
            f"cache corruption detected for {mod_name} ({key[:12]}): "
            f"expected {str(meta.get('obj_sha256'))[:12]}, got {actual_sha[:12]}"
        )
    return data


def _build(
    units: Sequence[ModUnit],
    src_dir: Path,
    out_dir: Path,
    cache_dir: Path,
    target: BuildTarget,
    cc: str,
    ar: str,
    compiler_ver: str,
    link: bool = True,
) -> BuildOutcome:
    by_name = {u.name: u for u in units}
    iface_memo: Dict[str, str] = {}
    for u in units:
        _compute_iface_hash(u, src_dir, iface_memo, by_name)

    out_dir.mkdir(parents=True, exist_ok=True)
    outcome = BuildOutcome(iface_hashes=dict(iface_memo))

    remaining: Set[str] = {u.name for u in units}
    built: Set[str] = set()
    while remaining:
        ready = sorted(n for n in remaining if all(d in built for d in by_name[n].deps))
        if not ready:
            raise RuntimeError(f"cycle in {sorted(remaining)}")
        for name in ready:
            unit = by_name[name]
            key = _compute_object_key(unit, src_dir, iface_memo, target, compiler_ver)
            outcome.object_keys[name] = key
            cached = _load_cache_entry(cache_dir, key, target, name, compiler_ver)
            out_obj = out_dir / f"{name}.o"
            if cached is not None:
                out_obj.write_bytes(cached)
                outcome.cache_hits.append(name)
            else:
                proc = subprocess.run(
                    [cc, *target.flags, "-I", str(src_dir), "-c", str(src_dir / f"{name}.c"), "-o", str(out_obj)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if proc.returncode != 0:
                    raise RuntimeError(f"cc failed for {name}: {proc.stderr.strip()}")
                _store_cache_entry(cache_dir, key, out_obj.read_bytes(), target, name, compiler_ver)
                outcome.recompiled.append(name)
            built.add(name)
            remaining.remove(name)

    if link:
        archive = out_dir / "libinvalidation.a"
        objs = [str(out_dir / f"{u.name}.o") for u in sorted(units, key=lambda x: x.name)]
        proc = subprocess.run([ar, "rcsD", str(archive), *objs], capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            proc = subprocess.run([ar, "rcs", str(archive), *objs], capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                raise RuntimeError(f"ar failed: {proc.stderr.strip()}")
        exe = out_dir / "runner"
        lk = subprocess.run(
            [cc, *target.flags, "-I", str(src_dir), str(src_dir / "main.c"), str(archive), "-o", str(exe)],
            capture_output=True,
            text=True,
            check=False,
        )
        if lk.returncode != 0:
            raise RuntimeError(f"link failed: {lk.stderr.strip()}")
        run = subprocess.run([str(exe)], capture_output=True, text=True, check=False)
        if run.returncode != 0:
            raise RuntimeError(f"runner exited {run.returncode}: {run.stderr.strip()}")
        outcome.binary_output = run.stdout.strip()

    outcome.recompiled.sort()
    outcome.cache_hits.sort()
    return outcome


def run_suite() -> List[CheckResult]:
    cc = _find_tool("cc", "clang", "gcc")
    ar = _find_tool("ar", "llvm-ar")
    compiler_ver = _tool_version(cc)

    units = [
        ModUnit("ModA"),
        ModUnit("ModB", ("ModA",)),
        ModUnit("ModC", ("ModB",)),
        ModUnit("ModUnrelated"),
    ]
    base_flags = ("-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-fno-ident")
    tgt_device = BuildTarget("arm64-apple-ios17.0", "iphoneos", base_flags)
    tgt_sim = BuildTarget("x86_64-apple-ios17.0-simulator", "iphonesimulator", base_flags)
    tgt_debug = BuildTarget("arm64-apple-ios17.0", "iphoneos", ("-std=c11", "-O0", "-Wall", "-Wextra", "-Werror", "-fno-ident"))

    results: List[CheckResult] = []
    with tempfile.TemporaryDirectory(prefix="inix-invalidation-") as tmp:
        root = Path(tmp)
        src = root / "src"
        out = root / "out"
        cache = root / "cache"
        _write_initial_sources(src)

        # 1. Cold build baseline
        # x=5, scale=2: a=11, b=21, c=42, u=7 -> 49
        t0 = time.monotonic()
        cold = _build(units, src, out, cache, tgt_device, cc, ar, compiler_ver)
        cold_ok = (
            cold.recompiled == ["ModA", "ModB", "ModC", "ModUnrelated"]
            and cold.cache_hits == []
            and cold.binary_output == "49"
        )
        results.append(
            CheckResult(
                name="cold_baseline_build",
                status="pass" if cold_ok else "fail",
                detail=f"recompiled={cold.recompiled}, output={cold.binary_output} (expected 49)",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 2. Implementation-only edit in ModA (no public header change)
        # x=5, scale=2, offset changed 1->4: a=14, b=24, c=48, u=7 -> 55
        t0 = time.monotonic()
        _write(
            src / "ModA.c",
            '#include "ModA.h"\nint mod_a_compute(int x) { return x * MOD_A_SCALE + 4; }\n',
        )
        impl_inc = _build(units, src, out, cache, tgt_device, cc, ar, compiler_ver)
        impl_ok = (
            impl_inc.recompiled == ["ModA"]
            and impl_inc.cache_hits == ["ModB", "ModC", "ModUnrelated"]
            and impl_inc.iface_hashes["ModA"] == cold.iface_hashes["ModA"]
            and impl_inc.object_keys["ModA"] != cold.object_keys["ModA"]
            and impl_inc.object_keys["ModB"] == cold.object_keys["ModB"]
            and impl_inc.object_keys["ModC"] == cold.object_keys["ModC"]
            and impl_inc.object_keys["ModUnrelated"] == cold.object_keys["ModUnrelated"]
            and impl_inc.binary_output == "55"
        )
        results.append(
            CheckResult(
                name="impl_only_edit_avoids_cascade",
                status="pass" if impl_ok else "fail",
                detail=(
                    f"recompiled={impl_inc.recompiled}, cache_hits={impl_inc.cache_hits}, "
                    f"ModA_iface_stable={impl_inc.iface_hashes['ModA'] == cold.iface_hashes['ModA']}, "
                    f"output={impl_inc.binary_output} (expected 55)"
                ),
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 3. Public header/interface edit in ModA invalidates ModA, ModB, ModC only
        # x=5, scale=3, offset=4: a=19, b=29, c=58, u=7 -> 65
        t0 = time.monotonic()
        _write(
            src / "ModA.h",
            "#pragma once\n#define MOD_A_SCALE 3\nint mod_a_compute(int x);\n",
        )
        hdr_inc = _build(units, src, out, cache, tgt_device, cc, ar, compiler_ver)
        hdr_ok = (
            hdr_inc.recompiled == ["ModA", "ModB", "ModC"]
            and hdr_inc.cache_hits == ["ModUnrelated"]
            and hdr_inc.iface_hashes["ModA"] != impl_inc.iface_hashes["ModA"]
            and hdr_inc.object_keys["ModB"] != impl_inc.object_keys["ModB"]
            and hdr_inc.object_keys["ModC"] != impl_inc.object_keys["ModC"]
            and hdr_inc.object_keys["ModUnrelated"] == impl_inc.object_keys["ModUnrelated"]
            and hdr_inc.binary_output == "65"
        )
        results.append(
            CheckResult(
                name="public_header_edit_cascades_dependents",
                status="pass" if hdr_ok else "fail",
                detail=(
                    f"recompiled={hdr_inc.recompiled}, cache_hits={hdr_inc.cache_hits}, "
                    f"ModUnrelated_isolated={hdr_inc.object_keys['ModUnrelated'] == impl_inc.object_keys['ModUnrelated']}, "
                    f"output={hdr_inc.binary_output} (expected 65)"
                ),
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 4. Shared cache isolation across targets/SDKs/flags + key-poisoning rejection (INIX-294)
        t0 = time.monotonic()
        sim_out = _build(units, src, root / "out_sim", cache, tgt_sim, cc, ar, compiler_ver, link=False)
        dbg_out = _build(units, src, root / "out_dbg", cache, tgt_debug, cc, ar, compiler_ver, link=False)
        distinct_keys = (
            hdr_inc.object_keys["ModA"] != sim_out.object_keys["ModA"]
            and hdr_inc.object_keys["ModA"] != dbg_out.object_keys["ModA"]
            and sim_out.object_keys["ModA"] != dbg_out.object_keys["ModA"]
        )
        # Plant simulator entry (with simulator meta) into device key slot
        victim_key = hdr_inc.object_keys["ModA"]
        donor_key = sim_out.object_keys["ModA"]
        poison_cache = root / "poison_cache"
        shutil.copytree(cache, poison_cache)
        victim_dir = poison_cache / victim_key
        donor_dir = poison_cache / donor_key
        shutil.copy2(donor_dir / "ModA.o", victim_dir / "ModA.o")
        donor_meta = json.loads((donor_dir / "meta.json").read_text(encoding="utf-8"))
        donor_meta["key"] = victim_key  # keep donor triple/sdk to simulate alien-target entry under victim key
        (victim_dir / "meta.json").write_text(json.dumps(donor_meta, sort_keys=True) + "\n", encoding="utf-8")

        poison_rejected = False
        poison_detail = ""
        try:
            _load_cache_entry(poison_cache, victim_key, tgt_device, "ModA", compiler_ver)
        except CacheIntegrityError as exc:
            poison_rejected = "cross-target cache poison rejected" in str(exc)
            poison_detail = str(exc)

        results.append(
            CheckResult(
                name="cross_target_key_poisoning_rejected",
                status="pass" if (distinct_keys and poison_rejected) else "fail",
                detail=f"distinct_keys={distinct_keys}; {poison_detail or 'poison was NOT rejected'}",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

        # 5. Byte-flip corruption detection (INIX-055)
        t0 = time.monotonic()
        corrupt_cache = root / "corrupt_cache"
        shutil.copytree(cache, corrupt_cache)
        corrupt_obj = corrupt_cache / victim_key / "ModA.o"
        raw = bytearray(corrupt_obj.read_bytes())
        raw[0] ^= 0xFF
        corrupt_obj.write_bytes(bytes(raw))
        corrupt_rejected = False
        corrupt_detail = ""
        try:
            _load_cache_entry(corrupt_cache, victim_key, tgt_device, "ModA", compiler_ver)
        except CacheIntegrityError as exc:
            corrupt_rejected = "cache corruption detected" in str(exc)
            corrupt_detail = str(exc)
        results.append(
            CheckResult(
                name="cache_corruption_detected",
                status="pass" if corrupt_rejected else "fail",
                detail=corrupt_detail or "corruption was NOT detected",
                elapsed_ms=round((time.monotonic() - t0) * 1000, 2),
            )
        )

    return results


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Cross-module ABI/interface vs impl invalidation regression suite")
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
