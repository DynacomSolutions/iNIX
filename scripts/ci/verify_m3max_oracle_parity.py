#!/usr/bin/env python3
"""Verify Xcode 27.3 resource compiler parity and speed vs M3 Max baseline.

5/6 compilers are verified byte-for-byte (`actool`, `coremlc`, `ibtool`,
`metal`, `momc`); `scntool` is a canonical-content match on the empty-scene
fixture (`INIXSCN1`, normalising key order, source URL directory, `-0.0`, and
plist encoding).

Runs under `python3 -I` using only the Python standard library.

Usage:
  python3 -I scripts/ci/verify_m3max_oracle_parity.py --self-test
  python3 -I scripts/ci/verify_m3max_oracle_parity.py --inix-bin /path/to/inix --samples 5 --perf-gate
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import plistlib
import re
import shutil
import statistics
import struct
import subprocess
import sys
import tempfile
import time
from typing import Callable

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIXTURES_DIR = os.path.join(REPO_ROOT, "apps", "inix-parity-runner", "Resources", "fixtures")
ORACLE_DIGESTS_PATH = os.path.join(FIXTURES_DIR, "oracle-digests.json")
BASELINE_PATH = os.path.join(FIXTURES_DIR, "m3max-xcode27.3-baseline.json")

EXPECTED_TOOLS = ("actool", "coremlc", "ibtool", "metal", "momc", "scntool")
XCODE_VERSION = "27.3"
APPLE_EPOCH = datetime(2001, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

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


@dataclass
class ToolResult:
    tool: str
    oracle_sha256: str
    mac_sha256: str
    linux_sha256: str
    mac_ms: float
    linux_ref_ms: float
    linux_median_ms: float
    samples_ms: list[float]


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
            value = 0.0  # normalize -0.0 to +0.0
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
        # Match PRSCNXMLPlistParser / internal/scntool CF$UID representation.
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


def canonical_scn_data(raw: bytes) -> bytes:
    """Mirror PRCanonicalSCNData (Checks.m) and CanonicalSCNData (internal/scntool)."""
    root = plistlib.loads(raw)
    out = bytearray(b"INIXSCN1")
    _encode_canonical_scn_value(out, root)
    return bytes(out)


def canonical_scn_sha256(path: str) -> str:
    with open(path, "rb") as fh:
        raw = fh.read()
    return hashlib.sha256(canonical_scn_data(raw)).hexdigest()


def load_manifests(
    oracle_path: str = ORACLE_DIGESTS_PATH,
    baseline_path: str = BASELINE_PATH,
) -> tuple[dict, dict]:
    with open(oracle_path, "r", encoding="utf-8") as fh:
        oracle_doc = json.load(fh)
    with open(baseline_path, "r", encoding="utf-8") as fh:
        baseline_doc = json.load(fh)
    return oracle_doc, baseline_doc


def _validate_hex_sha(tool: str, label: str, value: object) -> str:
    if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
        raise ValueError(f"{tool}: invalid {label}: {value!r}")
    return value


COMPILER_TIMEOUT_SECONDS = 60
BUILD_TIMEOUT_SECONDS = 120


def _validate_pos_ms(tool: str, label: str, value: object) -> float:
    if (
        not isinstance(value, (int, float))
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value <= 0.0
    ):
        raise ValueError(f"{tool}: invalid {label}: {value!r}")
    return float(value)


def evaluate_results(
    oracle_doc: dict,
    baseline_doc: dict,
    live_by_tool: dict[str, tuple[str, float, list[float]]],
    *,
    perf_gate: bool,
) -> tuple[list[ToolResult], list[str]]:
    errors: list[str] = []
    results: list[ToolResult] = []
    oracles = oracle_doc.get("oracles") or {}
    base_oracles = baseline_doc.get("oracles") or {}

    for tool in EXPECTED_TOOLS:
        if tool not in oracles:
            errors.append(f"{tool}: missing from oracle-digests.json")
            continue
        if tool not in base_oracles:
            errors.append(f"{tool}: missing from m3max-xcode27.3-baseline.json")
            continue
        if tool not in live_by_tool:
            errors.append(f"{tool}: missing live compilation result")
            continue

        o_entry = oracles[tool]
        b_entry = base_oracles[tool]

        oracle_sha = _validate_hex_sha(
            tool,
            f"oracle expected_sha256_by_xcode[{XCODE_VERSION}]",
            (o_entry.get("expected_sha256_by_xcode") or {}).get(XCODE_VERSION),
        )
        mac_sha = _validate_hex_sha(tool, "baseline mac_sha256", b_entry.get("mac_sha256"))
        mac_ms = _validate_pos_ms(tool, "baseline mac_ms", b_entry.get("mac_ms"))
        linux_ref_ms = _validate_pos_ms(
            tool,
            f"oracle linux_reference_ms_by_xcode[{XCODE_VERSION}]",
            (o_entry.get("linux_reference_ms_by_xcode") or {}).get(XCODE_VERSION),
        )
        linux_sha, linux_median_ms, samples_ms = live_by_tool[tool]
        linux_sha = _validate_hex_sha(tool, "live linux_sha256", linux_sha)
        linux_median_ms = _validate_pos_ms(tool, "live linux_median_ms", linux_median_ms)

        if oracle_sha != mac_sha:
            errors.append(
                f"{tool}: oracle-digests.json[{XCODE_VERSION}] ({oracle_sha}) != baseline mac_sha256 ({mac_sha})"
            )
        if linux_sha != mac_sha:
            errors.append(
                f"{tool}: live Linux sha256 ({linux_sha}) != baseline mac_sha256 ({mac_sha})"
            )

        ref_ratio = mac_ms / linux_ref_ms
        if not math.isfinite(ref_ratio) or ref_ratio < 1.0:
            errors.append(
                f"{tool}: reference ratio mac_ms/linux_ref_ms = {ref_ratio:.3f}x < 1.000x "
                f"(mac={mac_ms:.3f}ms, linux_ref={linux_ref_ms:.3f}ms)"
            )

        if perf_gate:
            live_ratio = mac_ms / linux_median_ms
            if not math.isfinite(live_ratio) or live_ratio < 1.0:
                errors.append(
                    f"{tool}: live ratio mac_ms/linux_median_ms = {live_ratio:.3f}x < 1.000x "
                    f"(mac={mac_ms:.3f}ms, linux_median={linux_median_ms:.3f}ms, samples={[round(s, 3) for s in samples_ms]})"
                )

        results.append(
            ToolResult(
                tool=tool,
                oracle_sha256=oracle_sha,
                mac_sha256=mac_sha,
                linux_sha256=linux_sha,
                mac_ms=mac_ms,
                linux_ref_ms=linux_ref_ms,
                linux_median_ms=linux_median_ms,
                samples_ms=samples_ms,
            )
        )

    return results, errors


def _prepare_fixture_xcassets(dest_dir: str) -> str:
    colors_dir = os.path.join(dest_dir, "Colors.colorset")
    os.makedirs(colors_dir, exist_ok=True)
    with open(os.path.join(dest_dir, "Contents.json"), "w", encoding="utf-8") as fh:
        fh.write(FIXTURE_XCASSETS_ROOT)
    with open(os.path.join(colors_dir, "Contents.json"), "w", encoding="utf-8") as fh:
        fh.write(FIXTURE_XCASSETS_COLOR)
    return dest_dir


def _prepare_fixture_dae(dest_path: str) -> str:
    with open(dest_path, "w", encoding="utf-8") as fh:
        fh.write(FIXTURE_DAE_XML)
    return dest_path


def _measure_tool(
    cmd_builder: Callable[[str], tuple[list[str], dict[str, str] | None]],
    hash_fn: Callable[[str], str],
    work_root: str,
    tool: str,
    samples: int,
) -> tuple[str, float, list[float]]:
    if samples < 1:
        raise ValueError(f"--samples must be >= 1, got {samples}")

    # 1 warmup run (not timed)
    warm_dir = os.path.join(work_root, f"{tool}-warmup")
    os.makedirs(warm_dir, exist_ok=True)
    cmd, env = cmd_builder(warm_dir)
    try:
        warm_proc = subprocess.run(
            cmd,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=COMPILER_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"{tool} warmup timed out after {COMPILER_TIMEOUT_SECONDS}s") from exc
    if warm_proc.returncode != 0:
        err_txt = warm_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"{tool} warmup failed (exit {warm_proc.returncode}): {err_txt}")
    warm_digest = hash_fn(warm_dir)

    timings: list[float] = []
    digest = warm_digest
    for idx in range(samples):
        run_dir = os.path.join(work_root, f"{tool}-sample-{idx}")
        os.makedirs(run_dir, exist_ok=True)
        cmd, env = cmd_builder(run_dir)
        t0 = time.perf_counter_ns()
        try:
            proc = subprocess.run(
                cmd,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=COMPILER_TIMEOUT_SECONDS,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"{tool} sample {idx} timed out after {COMPILER_TIMEOUT_SECONDS}s") from exc
        t1 = time.perf_counter_ns()
        if proc.returncode != 0:
            err_txt = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"{tool} sample {idx} failed (exit {proc.returncode}): {err_txt}")
        timings.append((t1 - t0) / 1_000_000.0)
        cur_digest = hash_fn(run_dir)
        if cur_digest != digest:
            raise RuntimeError(f"{tool} non-deterministic output on sample {idx}: {cur_digest} != {digest}")

    return digest, float(statistics.median(timings)), timings


def _build_or_find_inix(inix_bin: str | None, tmp_dir: str) -> str:
    if inix_bin:
        resolved = os.path.abspath(inix_bin)
        if not (os.path.isfile(resolved) and os.access(resolved, os.X_OK)):
            raise FileNotFoundError(f"--inix-bin is not an executable file: {resolved}")
        return resolved

    found = shutil.which("inix")
    if found:
        return found

    out_bin = os.path.join(tmp_dir, "inix")
    try:
        build_proc = subprocess.run(
            ["go", "build", "-o", out_bin, "."],
            cwd=REPO_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=BUILD_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"go build timed out after {BUILD_TIMEOUT_SECONDS}s") from exc
    if build_proc.returncode != 0:
        err_txt = build_proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"go build failed (exit {build_proc.returncode}): {err_txt}")
    return out_bin


def run_live_checks(inix_bin: str, samples: int) -> dict[str, tuple[str, float, list[float]]]:
    maccar_py = os.path.join(REPO_ROOT, "scripts", "assets", "maccar.py")
    coredata_py = os.path.join(REPO_ROOT, "scripts", "appletools", "coredata.py")

    main_menu_xib = os.path.join(FIXTURES_DIR, "MainMenu.xib")
    shader_metal = os.path.join(FIXTURES_DIR, "Shader.metal")
    tiny_mlmodel = os.path.join(FIXTURES_DIR, "Tiny.mlmodel")
    fixture_xcdatamodeld = os.path.join(FIXTURES_DIR, "Fixture.xcdatamodeld")

    results: dict[str, tuple[str, float, list[float]]] = {}
    with tempfile.TemporaryDirectory(prefix="inix-m3max-parity-") as tmp:
        xcassets_dir = _prepare_fixture_xcassets(os.path.join(tmp, "Fixture.xcassets"))
        fixture_dae = _prepare_fixture_dae(os.path.join(tmp, "fixture.dae"))

        # 1. actool
        actool_env = dict(os.environ, INIX_ACTOOL_XCODE="27", INIX_ACTOOL_XCODE_RELEASE=XCODE_VERSION)
        results["actool"] = _measure_tool(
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
                actool_env,
            ),
            lambda d: _dir_sha256(os.path.join(d, "actool-out")),
            tmp,
            "actool",
            samples,
        )

        # 2. coremlc (native Go)
        results["coremlc"] = _measure_tool(
            lambda d: (
                [inix_bin, "tool", "coremlc", "--xcode", "27", tiny_mlmodel, d],
                None,
            ),
            lambda d: _dir_sha256(os.path.join(d, "Tiny.mlmodelc")),
            tmp,
            "coremlc",
            samples,
        )

        # 3. ibtool (native Go)
        results["ibtool"] = _measure_tool(
            lambda d: (
                [inix_bin, "tool", "ibtool", "--compile", os.path.join(d, "MainMenu.nib"), main_menu_xib],
                None,
            ),
            lambda d: _file_sha256(os.path.join(d, "MainMenu.nib")),
            tmp,
            "ibtool",
            samples,
        )

        # 4. metal (native Go)
        results["metal"] = _measure_tool(
            lambda d: (
                [
                    inix_bin,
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
            tmp,
            "metal",
            samples,
        )

        # 5. momc
        momc_env = dict(os.environ, INIX_COREDATA_XCODE=XCODE_VERSION)
        results["momc"] = _measure_tool(
            lambda d: (
                [
                    sys.executable,
                    "-I",
                    coredata_py,
                    "compile",
                    fixture_xcdatamodeld,
                    os.path.join(d, "Fixture.momd"),
                ],
                momc_env,
            ),
            lambda d: _dir_sha256(os.path.join(d, "Fixture.momd")),
            tmp,
            "momc",
            samples,
        )

        # 6. scntool (native Go; canonical-content match on empty scene, not raw .scn bytes)
        results["scntool"] = _measure_tool(
            lambda d: (
                [
                    inix_bin,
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
            tmp,
            "scntool",
            samples,
        )

    return results


def _print_table(results: list[ToolResult], perf_gate: bool) -> None:
    header = f"{'Tool':<9} {'SHA Match':<10} {'Mac ms':>9} {'Ref ms':>9} {'Ref Ratio':>10} {'Live ms':>9} {'Live Ratio':>11} {'Gate':<6}"
    print(header)
    print("-" * len(header))
    for r in results:
        sha_ok = (r.oracle_sha256 == r.mac_sha256 == r.linux_sha256)
        ref_ratio = r.mac_ms / r.linux_ref_ms
        live_ratio = r.mac_ms / r.linux_median_ms
        gate_ok = sha_ok and ref_ratio >= 1.0 and (not perf_gate or live_ratio >= 1.0)
        print(
            f"{r.tool:<9} {'PASS' if sha_ok else 'FAIL':<10} "
            f"{r.mac_ms:9.3f} {r.linux_ref_ms:9.3f} {ref_ratio:9.2f}x "
            f"{r.linux_median_ms:9.3f} {live_ratio:10.2f}x {'PASS' if gate_ok else 'FAIL':<6}"
        )


def run_self_test() -> int:
    # 1. Verify canonical SCN encoding normalises sourceURL and -0.0 deterministically.
    p1 = plistlib.dumps(
        {
            "sourceURL": "file:///var/folders/tmp/a/fixture.dae",
            "val": -0.0,
            "nested": plistlib.dumps({"z": 1, "a": 2}, fmt=plistlib.FMT_BINARY),
        },
        fmt=plistlib.FMT_BINARY,
    )
    p2 = plistlib.dumps(
        {
            "nested": plistlib.dumps({"a": 2, "z": 1}, fmt=plistlib.FMT_BINARY),
            "val": 0.0,
            "sourceURL": "file:///other/path/fixture.dae",
        },
        fmt=plistlib.FMT_BINARY,
    )
    c1 = canonical_scn_data(p1)
    c2 = canonical_scn_data(p2)
    assert c1.startswith(b"INIXSCN1"), "Canonical SCN missing INIXSCN1 header"
    assert c1 == c2, "Canonical SCN failed to normalise sourceURL / -0.0 / key order"

    # 2. Construct synthetic matching manifests and live data -> must pass.
    fake_sha = "a" * 64
    base_doc = {
        "oracles": {
            t: {"mac_sha256": fake_sha, "mac_ms": 50.0} for t in EXPECTED_TOOLS
        }
    }
    oracle_doc = {
        "oracles": {
            t: {
                "expected_sha256_by_xcode": {XCODE_VERSION: fake_sha},
                "linux_reference_ms_by_xcode": {XCODE_VERSION: 25.0},
            }
            for t in EXPECTED_TOOLS
        }
    }
    live_ok = {t: (fake_sha, 25.0, [25.0]) for t in EXPECTED_TOOLS}
    _, errs = evaluate_results(oracle_doc, base_doc, live_ok, perf_gate=True)
    assert not errs, f"Expected synthetic pass, got errors: {errs}"

    # 3. Digest mismatch must fail cleanly.
    live_bad_sha = dict(live_ok)
    live_bad_sha["metal"] = ("b" * 64, 10.0, [10.0])
    _, errs = evaluate_results(oracle_doc, base_doc, live_bad_sha, perf_gate=True)
    assert any("metal: live Linux sha256" in e for e in errs), f"Expected digest mismatch error, got {errs}"

    # 4. Oracle vs baseline digest mismatch must fail cleanly.
    bad_oracle_doc = json.loads(json.dumps(oracle_doc))
    bad_oracle_doc["oracles"]["ibtool"]["expected_sha256_by_xcode"][XCODE_VERSION] = "c" * 64
    _, errs = evaluate_results(bad_oracle_doc, base_doc, live_ok, perf_gate=True)
    assert any("ibtool: oracle-digests.json" in e for e in errs), f"Expected oracle mismatch error, got {errs}"

    # 5. Live ratio < 1.0x must fail cleanly when --perf-gate is enabled.
    live_slow = dict(live_ok)
    live_slow["coremlc"] = (fake_sha, 60.0, [60.0])
    _, errs = evaluate_results(oracle_doc, base_doc, live_slow, perf_gate=True)
    assert any("coremlc: live ratio" in e and "< 1.000x" in e for e in errs), f"Expected live ratio error, got {errs}"

    # 6. Reference ratio < 1.0x must fail cleanly even without --perf-gate.
    slow_oracle_doc = json.loads(json.dumps(oracle_doc))
    slow_oracle_doc["oracles"]["momc"]["linux_reference_ms_by_xcode"][XCODE_VERSION] = 55.0
    _, errs = evaluate_results(slow_oracle_doc, base_doc, live_ok, perf_gate=False)
    assert any("momc: reference ratio" in e and "< 1.000x" in e for e in errs), f"Expected ref ratio error, got {errs}"

    # 7. Non-finite floats (NaN / Inf) must be rejected in baseline, reference, and live timings.
    for bad_val in (float("nan"), float("inf"), float("-inf")):
        bad_base = json.loads(json.dumps(base_doc))
        bad_base["oracles"]["coremlc"]["mac_ms"] = bad_val
        try:
            evaluate_results(oracle_doc, bad_base, live_ok, perf_gate=True)
            raise AssertionError(f"Expected ValueError for baseline mac_ms={bad_val!r}")
        except ValueError:
            pass
        bad_live = dict(live_ok)
        bad_live["coremlc"] = (fake_sha, bad_val, [bad_val])
        try:
            evaluate_results(oracle_doc, base_doc, bad_live, perf_gate=True)
            raise AssertionError(f"Expected ValueError for live linux_median_ms={bad_val!r}")
        except ValueError:
            pass

    # 8. Real checked-in manifests match each other on all 6/6 tools.
    real_oracle, real_base = load_manifests()
    assert real_base.get("schema") == "inix.parity-runner.m3max-baseline.v1"
    for t in EXPECTED_TOOLS:
        o_sha = real_oracle["oracles"][t]["expected_sha256_by_xcode"][XCODE_VERSION]
        b_sha = real_base["oracles"][t]["mac_sha256"]
        assert o_sha == b_sha, f"Manifest mismatch for {t}: oracle={o_sha} baseline={b_sha}"
        mac_ms = real_base["oracles"][t]["mac_ms"]
        ref_ms = real_oracle["oracles"][t]["linux_reference_ms_by_xcode"][XCODE_VERSION]
        assert mac_ms / ref_ms >= 1.0, f"Manifest ref ratio < 1.0x for {t}: {mac_ms}/{ref_ms}"

    print("OK: verify_m3max_oracle_parity.py --self-test passed (canonical SCN, digest mismatch, ratio < 1.0x, checked-in manifests)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify 6/6 Xcode 27.3 oracle parity and speed vs M3 Max baseline.")
    parser.add_argument("--inix-bin", help="Path to built inix binary (defaults to PATH or `go build`).")
    parser.add_argument("--samples", type=int, default=5, help="Number of warm timing samples per tool (default: 5).")
    parser.add_argument("--perf-gate", action="store_true", help="Fail if any live mac_ms/linux_median_ms < 1.0x.")
    parser.add_argument("--self-test", action="store_true", help="Run offline unit tests and exit.")
    args = parser.parse_args(argv)

    if args.self_test:
        return run_self_test()

    oracle_doc, baseline_doc = load_manifests()
    with tempfile.TemporaryDirectory(prefix="inix-m3max-bin-") as tmp:
        inix_bin = _build_or_find_inix(args.inix_bin, tmp)
        live = run_live_checks(inix_bin, args.samples)

    results, errors = evaluate_results(oracle_doc, baseline_doc, live, perf_gate=args.perf_gate)
    _print_table(results, perf_gate=args.perf_gate)
    if errors:
        print("\nFAILURES:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(f"\nOK: Xcode {XCODE_VERSION} parity passed vs M3 Max baseline: 5/6 byte-for-byte, scntool canonical-content match (empty scene) (perf_gate={args.perf_gate})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
