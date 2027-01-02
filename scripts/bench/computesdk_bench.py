#!/usr/bin/env python3
"""ComputeSDK-structured benchmark harness for iNIX (`dynacom.benchmark.v1`).

Runs reproducible multi-sample benchmarks for all 6 Apple resource compilers
(`actool`, `coremlc`, `ibtool`, `metal`, `momc`, `scntool`) plus CLI startup
overhead, separating cold and warm runs, verifying parity on every run
(5/6 byte-for-byte; `scntool` canonical-content match on the empty-scene
fixture (`INIXSCN1`), not raw `.scn` bytes), and comparing against the verified
Apple M3 Max Xcode 27.3 baseline.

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
COMPILER_TIMEOUT_SECONDS = 60
BUILD_TIMEOUT_SECONDS = 120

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
    # Replace longest prefixes first so nested paths do not leave fragments.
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
    # Flush dirty pages so POSIX_FADV_DONTNEED can drop the newly built binary before cold runs.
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

    # Aggregate median per phase across successful iterations.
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
            "timing_note": timing_note,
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
            # -I ignores PYTHON* env vars, so pass -B and a fresh empty -X pycache_prefix on the CLI
            # so Python compiles .py sources from scratch rather than loading pre-existing __pycache__/*.pyc.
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

    # Warmup runs (unmeasured) to prime binary pages, interpreter cache, and fixture pages.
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
    reliability_results: list[dict[str, Any]] = []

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

        for tool, provider, title, parity_kind in COMPILER_TOOLS:
            expected_sha = base_oracles[tool]["mac_sha256"]
            oracle_sha = oracles[tool]["expected_sha256_by_xcode"][XCODE_VERSION]
            if expected_sha != oracle_sha:
                raise RuntimeError(
                    f"Manifest mismatch for {tool}: baseline={expected_sha} != oracle={oracle_sha}"
                )
            mac_ms = float(base_oracles[tool]["mac_ms"])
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
                f"The Apple M3 Max Xcode {XCODE_VERSION} baseline entry reflects the checked-in 3-run warm median "
                f"including xcrun invocation overhead on Apple Silicon hardware; only the median was recorded, so "
                f"min, max, mean, p95, and p99 carry no tail-spread data and its composite score is median-only."
                f"{extra_mac_note}"
            )

            suites.append(
                make_suite(
                    suite_id=f"inix-compiler-{tool}",
                    category="compilers",
                    name=title,
                    description=f"Compile parity fixture with iNIX {tool} vs Apple M3 Max Xcode {XCODE_VERSION} baseline.",
                    generated_at=generated_at,
                    git_sha=git_sha,
                    environment=environment,
                    ceiling_ms=COMPILER_CEILING_MS,
                    mode="sequential",
                    disclosure=disclosure,
                    results=[warm_res, cold_res, mac_res],
                )
            )

            # Combined reliability entry (cold + warm iterations) for this compiler.
            combined_iters = [
                {**it, "index": idx}
                for idx, it in enumerate(cold_res["iterations"] + warm_res["iterations"])
            ]
            reliability_results.append(
                build_result_entry(
                    provider=f"{provider}:{tool}",
                    mode="sequential",
                    warmth="mixed",
                    iterations=combined_iters,
                    ceiling_ms=COMPILER_CEILING_MS,
                    capabilities={
                        "tool": tool,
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
            )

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

    # Reliability rollup suite across all 6 resource compilers (cold + warm combined).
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
            results=reliability_results,
        )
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


def print_summary_table(bundle: dict[str, Any]) -> None:
    print(f"iNIX ComputeSDK-Structured Benchmark Summary ({bundle['schema_version']}, commit {bundle['git_sha'][:12]})")
    print(
        f"{'Suite':<24} {'Provider':<22} {'Warmth':<6} {'N':>3} {'Pass':>6} "
        f"{'p50 ms':>8} {'p95 ms':>8} {'p99 ms':>8} {'Min':>7} {'Max':>7} {'Score':>7} {'vs M3 Max':>9}"
    )
    print("-" * 124)
    for suite in bundle["suites"]:
        if suite["category"] == "reliability":
            continue
        for res in suite["results"]:
            s = res["summary"]
            is_mac = res["provider"] == "apple-m3max-xcode27.3"
            speedup = res["capabilities"].get("speedup_vs_m3max")
            sp_str = f"{speedup:.2f}x" if isinstance(speedup, (int, float)) else ("1.00x" if is_mac else "-")
            min_str = "    n/a" if is_mac else f"{s['min_ms']:>7.3f}"
            max_str = "    n/a" if is_mac else f"{s['max_ms']:>7.3f}"
            print(
                f"{suite['suite_id']:<24} {res['provider']:<22} {res['warmth']:<6} "
                f"{res['sample_count']:>3} {res['success_rate'] * 100:>5.1f}% "
                f"{s['median_ms']:>8.3f} {s['p95_ms']:>8.3f} {s['p99_ms']:>8.3f} "
                f"{min_str} {max_str} {res['composite_score']:>7.2f} {sp_str:>9}"
            )


def run_self_test() -> int:
    """Deterministic offline self-tests for percentiles, scoring, cold/warm separation, and failure accounting."""
    # 1. Nearest-rank percentile and summary math on known sorted distribution (N=15 and N=20).
    vals15 = [float(i) for i in range(1, 16)]  # 1..15
    s15 = compute_summary(vals15)
    assert s15["min_ms"] == 1.0, s15
    assert s15["median_ms"] == 8.0, s15
    # ceil(0.95 * 15) - 1 = ceil(14.25) - 1 = 14 -> vals15[14] = 15.0
    assert s15["p95_ms"] == 15.0, s15
    assert s15["p99_ms"] == 15.0, s15
    assert s15["max_ms"] == 15.0, s15
    assert s15["mean_ms"] == 8.0, s15

    vals20 = [float(i * 10) for i in range(1, 21)]  # 10, 20, ..., 200
    s20 = compute_summary(vals20)
    assert s20["median_ms"] == 105.0, s20  # (100 + 110) / 2
    # ceil(0.95 * 20) - 1 = 18 -> 190.0; ceil(0.99 * 20) - 1 = 19 -> 200.0
    assert s20["p95_ms"] == 190.0, s20
    assert s20["p99_ms"] == 200.0, s20

    # 2. Composite score matches exact ComputeSDK formula (1000ms ceiling and 10000ms ceiling).
    # 200ms median/p95/p99 on 10,000ms ceiling -> 98.00 (matches ComputeSDK docs example).
    s_const = compute_summary([200.0] * 10)
    assert compute_composite_score(s_const, 1.0, 10000.0) == 98.0

    # Mixed percentiles on 1000ms ceiling:
    # median=100 (score 90), p95=200 (score 80), p99=500 (score 50)
    # timing_score = 0.60*90 + 0.25*80 + 0.15*50 = 54 + 20 + 7.5 = 81.5
    s_mix = {"min_ms": 50.0, "median_ms": 100.0, "p95_ms": 200.0, "p99_ms": 500.0, "max_ms": 500.0, "mean_ms": 120.0}
    assert compute_composite_score(s_mix, 1.0, 1000.0) == 81.5
    # 50% success rate halves the composite score cleanly (81.5 * 0.5 = 40.75).
    assert compute_composite_score(s_mix, 0.5, 1000.0) == 40.75
    # Above ceiling clamps to 0.0.
    s_over = compute_summary([1500.0, 2000.0, 3000.0])
    assert compute_composite_score(s_over, 1.0, 1000.0) == 0.0
    # 0% success rate scores 0.0.
    assert compute_composite_score(s_mix, 0.0, 1000.0) == 0.0

    # 3. Failure accounting: SHA-256 mismatch or error reduces success_rate and excludes failed durations from latency summary.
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
    assert res_fail["sample_count"] == 4
    assert res_fail["success_count"] == 3
    assert res_fail["success_rate"] == 0.75
    assert res_fail["summary"]["min_ms"] == 10.0, "Failed 5ms run must not pollute successful latency summary"
    assert res_fail["summary"]["median_ms"] == 12.0
    # timing_score = 0.60*(98.8) + 0.25*(98.6) + 0.15*(98.6) = 59.28 + 24.65 + 14.79 = 98.72
    # composite = round(98.72 * 0.75 * 100) / 100 = 74.04
    assert res_fail["composite_score"] == 74.04, res_fail["composite_score"]

    # 4. Cold vs warm separation and strict schema conformance check.
    cold_iters = [
        {"index": i, "duration_ms": 20.0 + i, "phases_ms": {"compile_ms": 20.0 + i}, "error": None, "timestamp_utc": "2027-01-01T00:00:00Z"}
        for i in range(5)
    ]
    warm_iters = [
        {"index": i, "duration_ms": 5.0 + i * 0.5, "phases_ms": {"compile_ms": 5.0 + i * 0.5}, "error": None, "timestamp_utc": "2027-01-01T00:00:05Z"}
        for i in range(5)
    ]
    cold_entry = build_result_entry(provider="inix-linux-go", mode="sequential", warmth="cold", iterations=cold_iters, ceiling_ms=1000.0)
    warm_entry = build_result_entry(provider="inix-linux-go", mode="sequential", warmth="warm", iterations=warm_iters, ceiling_ms=1000.0)
    assert cold_entry["warmth"] == "cold" and warm_entry["warmth"] == "warm"
    assert warm_entry["summary"]["median_ms"] < cold_entry["summary"]["median_ms"]
    assert warm_entry["composite_score"] > cold_entry["composite_score"]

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
    schema_errors = validate_suite_schema(suite)
    assert not schema_errors, f"Schema validation failed: {schema_errors}"

    # 5. Checked-in manifests exist and match across all 6 compilers.
    oracle_doc = _load_json(ORACLE_DIGESTS_PATH)
    baseline_doc = _load_json(BASELINE_PATH)
    for tool, _, _, _ in COMPILER_TOOLS:
        o_sha = oracle_doc["oracles"][tool]["expected_sha256_by_xcode"][XCODE_VERSION]
        b_sha = baseline_doc["oracles"][tool]["mac_sha256"]
        assert SHA256_RE.fullmatch(b_sha), f"Invalid baseline sha for {tool}"
        assert o_sha == b_sha, f"Oracle/baseline sha mismatch for {tool}"
        assert float(baseline_doc["oracles"][tool]["mac_ms"]) > 0.0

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
    assert REPO_ROOT not in san and "/tmp/inix-bench-123" not in san, san
    assert "<repo>/scripts/foo.py" in san and "<tmp>/out.nib" in san, san

    # 8. Best-effort eviction returns structured counts and fsync works on a real temp file.
    with tempfile.TemporaryDirectory(prefix="inix-bench-selftest-") as st_tmp:
        sample_file = os.path.join(st_tmp, "probe.bin")
        with open(sample_file, "wb") as fh:
            fh.write(b"0123456789" * 1024)
        _fsync_path(sample_file)
        ev = _advise_dontneed([sample_file])
        assert isinstance(ev["supported"], bool)
        if ev["supported"]:
            assert ev["advised_files"] == 1 and ev["failed_files"] == 0, ev

    # 9. Mac baseline result includes median-only and actool partial Info.plist disclosures.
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
    assert "partial Info.plist" in mac_actool["capabilities"]["timing_note"]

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

    print(
        "OK: computesdk_bench.py --self-test passed "
        "(percentiles, composite scoring, failure accounting, cold/warm separation, "
        "path sanitisation, fsync/fadvise eviction, baseline disclosures, dynacom.benchmark.v1 schema, checked-in manifests)"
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

    if args.output:
        out_path = os.path.abspath(args.output)
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as fh:
            json.dump(bundle, fh, indent=2, allow_nan=False)
            fh.write("\n")
        print(f"Wrote {len(bundle['suites'])} suites to {out_path}")

    print_summary_table(bundle)

    # Non-zero exit if any compiler failed parity or execution.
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
