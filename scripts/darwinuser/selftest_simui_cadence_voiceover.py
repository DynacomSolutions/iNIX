#!/usr/bin/env python3
"""Offline self-tests for frame cadence profiling and fresh-boot VoiceOver moveForward settlement (mo-l6kn6y).

Verification scope:
- Deterministic Linux offline tests with injected clocks/sleepers and synthetic timestamps.
- Does NOT claim live macOS/iOS simulator runtime verification (that requires a booted simulator).
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import sim_axt  # noqa: E402
import sim_ui  # noqa: E402


class FakeClock:
    """Deterministic zero-sleep monotonic clock (ms) for unit tests."""

    def __init__(self) -> None:
        self.now_ms = 0.0
        self.sleeps_ms: list[float] = []

    def clock(self) -> float:
        return self.now_ms

    def sleep(self, delay_ms: float) -> None:
        self.sleeps_ms.append(delay_ms)
        self.now_ms += delay_ms


def test_cadence_steady_60hz_and_120hz() -> None:
    # Steady 60 Hz in ms (16.6667 ms per frame, 60 intervals = 1000 ms)
    ts_60_ms = [i * (1000.0 / 60.0) for i in range(61)]
    r60 = sim_ui.profile_frame_cadence(ts_60_ms, target_hz=60.0, unit="ms")
    assert r60["status"] == "ok", r60
    assert r60["verification_scope"] == "offline_timestamp_analysis", r60
    assert r60["frame_count"] == 61 and r60["interval_count"] == 60, r60
    assert r60["dropped_frames"] == 0 and r60["jank_ratio"] == 0.0, r60
    assert abs(r60["duration_ms"] - 1000.0) < 1e-4, r60
    assert abs(r60["avg_fps"] - 60.0) < 1e-4, r60
    assert abs(r60["p50_ms"] - 1000.0 / 60.0) < 1e-4, r60
    assert abs(r60["p95_ms"] - 1000.0 / 60.0) < 1e-4, r60
    assert abs(r60["p99_ms"] - 1000.0 / 60.0) < 1e-4, r60
    assert abs(r60["max_ms"] - 1000.0 / 60.0) < 1e-4, r60

    # Steady 120 Hz ProMotion in ns (8,333,333 ns per frame)
    step_ns = round(1_000_000_000 / 120)
    ts_120_ns = [i * step_ns for i in range(121)]
    r120 = sim_axt.profile_frame_cadence(ts_120_ns, target_hz=120.0, unit="ns")
    assert r120["status"] == "ok", r120
    assert r120["target_hz"] == 120.0 and r120["dropped_frames"] == 0, r120
    assert abs(r120["avg_fps"] - 120.0) < 0.01, r120
    assert abs(r120["target_budget_ms"] - (1000.0 / 120.0)) < 1e-4, r120

    # Deterministic JSON output across repeated calls
    j1 = json.dumps(r120, sort_keys=True)
    j2 = json.dumps(sim_ui.profile_frame_cadence(ts_120_ns, target_hz=120.0, unit="ns"), sort_keys=True)
    assert j1 == j2


def test_cadence_jank_and_dropped_frames() -> None:
    # 60 Hz budget = 16.6667 ms, 1.5x threshold = 25.0 ms
    # Intervals: 16, 16, 30 (dropped), 16, 50 (dropped), 16, 25 (not > 25), 16
    intervals = [16.0, 16.0, 30.0, 16.0, 50.0, 16.0, 25.0, 16.0]
    ts = [0.0]
    for dt in intervals:
        ts.append(ts[-1] + dt)
    rep = sim_ui.profile_frame_cadence(ts, target_hz=60.0, unit="ms")
    assert rep["status"] == "jank_detected", rep
    assert rep["dropped_frames"] == 2, rep
    assert rep["interval_count"] == 8 and rep["frame_count"] == 9, rep
    assert rep["jank_ratio"] == 0.25, rep
    assert rep["p50_ms"] == 16.0 and rep["max_ms"] == 50.0, rep
    assert rep["p95_ms"] == 50.0 and rep["p99_ms"] == 50.0, rep

    # Same timestamps at 120 Hz (threshold 12.5 ms): every interval is dropped
    rep120 = sim_ui.profile_frame_cadence(ts, target_hz=120.0, unit="ms")
    assert rep120["dropped_frames"] == 8 and rep120["jank_ratio"] == 1.0, rep120


def test_cadence_rejects_invalid_inputs() -> None:
    bad_cases = [
        ([], {"target_hz": 60.0}),
        ([10.0], {"target_hz": 60.0}),
        ([0.0, 16.0], {"target_hz": 0.0}),
        ([0.0, 16.0], {"target_hz": -60.0}),
        ([0.0, 16.0], {"target_hz": float("nan")}),
        ([0.0, 16.0], {"target_hz": float("inf")}),
        ([0.0, 16.0], {"target_hz": sim_axt.MAX_TARGET_HZ + 1.0}),
        ([0.0, 16.0], {"target_hz": True}),
        ([0.0, 16.0], {"unit": "s"}),
        ([0.0, 16.0], {"jank_multiplier": 0.0}),
        ([0.0, 16.0], {"jank_multiplier": -1.5}),
        ([10.0, 20.0, 19.9], {}),  # non-monotonic
        ([0.0, 0.0, 0.0], {}),  # zero total duration
        ([0.0, float("nan"), 16.0], {}),
        ([0.0, float("inf"), 16.0], {}),
        ([0.0, True], {}),
        ([0.0, sim_axt.MAX_FRAME_DURATION_MS + 1.0], {}),
    ]
    for timestamps, kwargs in bad_cases:
        try:
            sim_ui.profile_frame_cadence(timestamps, **kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError(f"profile_frame_cadence accepted invalid input: {timestamps!r} {kwargs!r}")


def test_cadence_cli() -> None:
    buf = io.StringIO()
    rc = sim_ui.run(["cadence", "--target-hz", "60", "--unit", "ms", "--timestamps", "0,16.6,33.2,49.8"], buf)
    assert rc == 0
    rep = json.loads(buf.getvalue())
    assert rep["status"] == "ok" and rep["frame_count"] == 4 and rep["dropped_frames"] == 0, rep

    with tempfile.TemporaryDirectory() as tmp:
        tf = os.path.join(tmp, "ts.json")
        with open(tf, "w", encoding="utf-8") as fh:
            json.dump([0, 16, 60, 76], fh)
        buf2 = io.StringIO()
        rc2 = sim_ui.run(["cadence", "--timestamps-file", tf, "--fail-on-jank"], buf2)
        assert rc2 == 1
        rep2 = json.loads(buf2.getvalue())
        assert rep2["status"] == "jank_detected" and rep2["dropped_frames"] == 1, rep2

    # Ensure installed script invocation via python3 -I works cleanly
    sim_ui_path = str(HERE / "sim_ui.py")
    proc = subprocess.run(
        [sys.executable, "-I", sim_ui_path, "cadence", "--timestamps", "[0, 8.33, 16.66, 24.99]", "--target-hz", "120"],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout)["status"] == "ok"


def test_voiceover_settled_first_attempt() -> None:
    clk = FakeClock()
    prev = {"AXUniqueId": "btn.a", "AXLabel": "First", "role": "AXButton"}
    nxt = {"AXUniqueId": "btn.b", "AXLabel": "Second", "role": "AXButton"}
    rep = sim_ui.settle_voiceover_move_forward(
        lambda _i: nxt,
        previous_focus=prev,
        clock_fn=clk.clock,
        sleep_fn=clk.sleep,
    )
    assert rep["status"] == "settled", rep
    assert rep["attempts"] == 1 and rep["retries"] == 0, rep
    assert rep["delays_ms"] == [] and clk.sleeps_ms == [], rep
    assert rep["result"] == nxt


def test_voiceover_transient_empty_and_stale_recovery() -> None:
    clk = FakeClock()
    prev = {"AXUniqueId": "btn.a", "AXLabel": "First", "role": "AXButton"}
    nxt = {"AXUniqueId": "btn.b", "AXLabel": "Second", "role": "AXButton"}
    seq = [None, prev, sim_axt.AxtError("accessibilityd attaching"), nxt]

    def step(idx: int):
        item = seq[idx]
        if isinstance(item, Exception):
            raise item
        return item

    rep = sim_axt.settle_voiceover_move_forward(
        step,
        previous_focus=prev,
        max_attempts=5,
        initial_delay_ms=100.0,
        max_delay_ms=300.0,
        max_total_ms=2000.0,
        strategy="exponential",
        clock_fn=clk.clock,
        sleep_fn=clk.sleep,
    )
    assert rep["status"] == "transient_empty_recovered", rep
    assert rep["attempts"] == 4 and rep["retries"] == 3, rep
    assert rep["delays_ms"] == [100.0, 200.0, 300.0], rep
    assert clk.sleeps_ms == [100.0, 200.0, 300.0], clk.sleeps_ms
    assert [h["outcome"] for h in rep["history"]] == ["empty", "stale", "error", "advanced"], rep["history"]
    assert rep["elapsed_ms"] == 600.0, rep


def test_voiceover_linear_strategy() -> None:
    clk = FakeClock()
    calls = 0

    def step(_idx: int):
        nonlocal calls
        calls += 1
        return {"AXUniqueId": "ok"} if calls == 4 else None

    rep = sim_axt.settle_voiceover_move_forward(
        step,
        max_attempts=4,
        initial_delay_ms=50.0,
        max_delay_ms=120.0,
        max_total_ms=1000.0,
        strategy="linear",
        clock_fn=clk.clock,
        sleep_fn=clk.sleep,
    )
    assert rep["status"] == "transient_empty_recovered", rep
    assert rep["delays_ms"] == [50.0, 100.0, 120.0], rep


def test_voiceover_exhausted_fails_loudly_and_respects_budget() -> None:
    # Focus stuck on previous element until max_attempts exhausted
    clk = FakeClock()
    prev = {"AXUniqueId": "stuck", "AXLabel": "Stuck", "role": "AXButton"}
    try:
        sim_axt.settle_voiceover_move_forward(
            lambda _i: prev,
            previous_focus=prev,
            max_attempts=4,
            initial_delay_ms=50.0,
            max_delay_ms=200.0,
            max_total_ms=2000.0,
            clock_fn=clk.clock,
            sleep_fn=clk.sleep,
        )
    except sim_axt.AxtError as exc:
        assert "exhausted" in str(exc), exc
        rep = exc.report
        assert rep["status"] == "exhausted" and rep["attempts"] == 4 and rep["retries"] == 3, rep
        assert rep["delays_ms"] == [50.0, 100.0, 200.0], rep
    else:
        raise AssertionError("settle_voiceover_move_forward silently succeeded on stuck focus")

    # Total time budget stops retrying before max_attempts
    clk2 = FakeClock()
    try:
        sim_axt.settle_voiceover_move_forward(
            lambda _i: None,
            max_attempts=8,
            initial_delay_ms=100.0,
            max_delay_ms=500.0,
            max_total_ms=250.0,
            clock_fn=clk2.clock,
            sleep_fn=clk2.sleep,
        )
    except sim_axt.AxtError as exc:
        rep2 = exc.report
        assert rep2["status"] == "exhausted" and rep2["attempts"] == 2, rep2
        assert rep2["delays_ms"] == [100.0] and clk2.sleeps_ms == [100.0], rep2
    else:
        raise AssertionError("settle_voiceover_move_forward exceeded max_total_ms budget")


def test_voiceover_enforces_hard_caps() -> None:
    bad_kwargs = [
        {"max_attempts": 0},
        {"max_attempts": -1},
        {"max_attempts": True},
        {"max_attempts": sim_axt.MAX_VOICEOVER_ATTEMPTS + 1},
        {"initial_delay_ms": -1.0},
        {"initial_delay_ms": float("nan")},
        {"initial_delay_ms": sim_axt.MAX_VOICEOVER_INITIAL_DELAY_MS + 1.0},
        {"initial_delay_ms": 200.0, "max_delay_ms": 100.0},
        {"max_delay_ms": sim_axt.MAX_VOICEOVER_INITIAL_DELAY_MS + 1.0},
        {"max_total_ms": -1.0},
        {"max_total_ms": sim_axt.MAX_VOICEOVER_TOTAL_MS + 1.0},
        {"strategy": "cubic"},
    ]
    for kwargs in bad_kwargs:
        try:
            sim_axt.settle_voiceover_move_forward(lambda _i: {"AXUniqueId": "ok"}, **kwargs)
        except sim_axt.AxtError:
            pass
        else:
            raise AssertionError(f"settle_voiceover_move_forward accepted invalid args: {kwargs!r}")


def main() -> int:
    test_cadence_steady_60hz_and_120hz()
    test_cadence_jank_and_dropped_frames()
    test_cadence_rejects_invalid_inputs()
    test_cadence_cli()
    test_voiceover_settled_first_attempt()
    test_voiceover_transient_empty_and_stale_recovery()
    test_voiceover_linear_strategy()
    test_voiceover_exhausted_fails_loudly_and_respects_budget()
    test_voiceover_enforces_hard_caps()
    print("selftest_simui_cadence_voiceover: ok (cadence 60Hz/120Hz, jank, VoiceOver retry/settlement, hard caps)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
