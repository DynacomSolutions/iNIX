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
import shutil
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


def test_cadence_percentiles_skewed_distribution() -> None:
    # 100 intervals with exact nearest-rank percentiles:
    # ranks 1..94 = 10 ms, 95 = 20 ms, 96 = 30 ms, 97 = 40 ms, 98 = 50 ms, 99 = 80 ms, 100 = 120 ms
    intervals = [10.0] * 94 + [20.0, 30.0, 40.0, 50.0, 80.0, 120.0]
    ts = [0.0]
    for dt in intervals:
        ts.append(ts[-1] + dt)
    rep = sim_ui.profile_frame_cadence(ts, target_hz=60.0, unit="ms", jank_multiplier=1.5)
    assert rep["interval_count"] == 100 and rep["frame_count"] == 101, rep
    assert rep["p50_ms"] == 10.0, rep
    assert rep["p95_ms"] == 20.0, rep
    assert rep["p99_ms"] == 80.0, rep
    assert rep["max_ms"] == 120.0, rep
    # Threshold = 25.0 ms -> ranks 96..100 (30, 40, 50, 80, 120) are dropped (5 intervals)
    assert rep["dropped_frames"] == 5 and rep["jank_ratio"] == 0.05, rep
    assert rep["status"] == "jank_detected", rep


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
        (range(sim_axt.MAX_CADENCE_TIMESTAMPS + 1), {}),  # timestamp count cap
    ]
    for timestamps, kwargs in bad_cases:
        try:
            sim_ui.profile_frame_cadence(timestamps, **kwargs)
        except ValueError:
            pass
        else:
            raise AssertionError(f"profile_frame_cadence accepted invalid input: {timestamps!r} {kwargs!r}")


def test_cadence_cli() -> None:
    # --target-hz, --unit, --jank-multiplier, and --fail-on-jank all affect output/exit code
    buf = io.StringIO()
    rc = sim_ui.run(
        ["cadence", "--target-hz", "60", "--unit", "ms", "--jank-multiplier", "1.5", "--timestamps", "0,16.6,33.2,49.8", "--fail-on-jank"],
        buf,
    )
    assert rc == 0
    rep = json.loads(buf.getvalue())
    assert rep["status"] == "ok" and rep["frame_count"] == 4 and rep["dropped_frames"] == 0, rep
    assert rep["target_hz"] == 60.0 and rep["unit"] == "ms" and rep["jank_multiplier"] == 1.5, rep

    # Same intervals under --target-hz 120 trigger jank; --jank-multiplier 3.0 suppresses it
    buf_120 = io.StringIO()
    rc_120 = sim_ui.run(
        ["cadence", "--target-hz", "120", "--unit", "ms", "--jank-multiplier", "1.5", "--timestamps", "0,16.6,33.2,49.8", "--fail-on-jank"],
        buf_120,
    )
    assert rc_120 == 1
    rep_120 = json.loads(buf_120.getvalue())
    assert rep_120["target_hz"] == 120.0 and rep_120["dropped_frames"] == 3, rep_120

    buf_relaxed = io.StringIO()
    rc_relaxed = sim_ui.run(
        ["cadence", "--target-hz", "120", "--unit", "ms", "--jank-multiplier", "3.0", "--timestamps", "0,16.6,33.2,49.8", "--fail-on-jank"],
        buf_relaxed,
    )
    assert rc_relaxed == 0
    rep_relaxed = json.loads(buf_relaxed.getvalue())
    assert rep_relaxed["jank_multiplier"] == 3.0 and rep_relaxed["dropped_frames"] == 0, rep_relaxed

    # --unit ns converts nanoseconds to milliseconds
    buf_ns = io.StringIO()
    rc_ns = sim_ui.run(
        ["cadence", "--target-hz", "60", "--unit", "ns", "--timestamps", "0,16000000,32000000,48000000"],
        buf_ns,
    )
    assert rc_ns == 0
    rep_ns = json.loads(buf_ns.getvalue())
    assert rep_ns["unit"] == "ns" and abs(rep_ns["p50_ms"] - 16.0) < 1e-6, rep_ns

    with tempfile.TemporaryDirectory() as tmp:
        tf = os.path.join(tmp, "ts.json")
        with open(tf, "w", encoding="utf-8") as fh:
            json.dump([0, 16, 60, 76], fh)
        buf2 = io.StringIO()
        rc2 = sim_ui.run(["cadence", "--timestamps-file", tf, "--fail-on-jank"], buf2)
        assert rc2 == 1
        rep2 = json.loads(buf2.getvalue())
        assert rep2["status"] == "jank_detected" and rep2["dropped_frames"] == 1, rep2

        # --timestamps-file byte-size cap must reject oversized files cleanly
        big_tf = os.path.join(tmp, "too-big.json")
        with open(big_tf, "wb") as fh:
            fh.seek(sim_ui.MAX_TIMESTAMPS_FILE_BYTES)
            fh.write(b"0")
        err_buf = io.StringIO()
        old_stderr = sys.stderr
        sys.stderr = err_buf
        try:
            try:
                sim_ui.run(["cadence", "--timestamps-file", big_tf], io.StringIO())
            except SystemExit as exc:
                assert exc.code == 1, exc.code
            else:
                raise AssertionError("cmd_cadence accepted oversized --timestamps-file")
        finally:
            sys.stderr = old_stderr
        assert "exceeds cap" in err_buf.getvalue(), err_buf.getvalue()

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


def test_voiceover_rejects_invalid_and_error_results() -> None:
    invalid_results = [
        None,
        "",
        "   \t\n  ",
        True,
        False,
        {},
        {"error": "accessibilityd not ready"},
        {"ok": False},
        {"ok": False, "AXUniqueId": "btn.b"},
        {"error": "stale", "AXLabel": "Next"},
        {"AXUniqueId": "   ", "AXLabel": "", "role": "  "},
        {"foo": "bar"},
        [],
        [{}],
        [{"AXUniqueId": "btn.a"}, {"error": "bad"}],
        [{"AXUniqueId": "btn.a"}, "   "],
    ]
    for bad in invalid_results:
        clk = FakeClock()
        try:
            sim_axt.settle_voiceover_move_forward(
                lambda _i, _b=bad: _b,
                max_attempts=2,
                initial_delay_ms=10.0,
                max_delay_ms=20.0,
                max_total_ms=100.0,
                clock_fn=clk.clock,
                sleep_fn=clk.sleep,
            )
        except sim_axt.AxtError as exc:
            assert exc.report["status"] == "exhausted", (bad, exc.report)
            assert exc.report["attempts"] == 2, (bad, exc.report)
        else:
            raise AssertionError(f"settle_voiceover_move_forward settled on invalid result: {bad!r}")


def test_voiceover_post_attempt_budget_overrun() -> None:
    clk = FakeClock()

    def slow_valid_attempt(_idx: int):
        clk.now_ms = 250.0  # exceeds max_total_ms=200.0 during the attempt itself
        return {"AXUniqueId": "btn.b", "AXLabel": "Next", "role": "AXButton"}

    try:
        sim_axt.settle_voiceover_move_forward(
            slow_valid_attempt,
            max_attempts=3,
            initial_delay_ms=10.0,
            max_delay_ms=50.0,
            max_total_ms=200.0,
            clock_fn=clk.clock,
            sleep_fn=clk.sleep,
        )
    except sim_axt.AxtError as exc:
        assert exc.report["status"] == "exhausted", exc.report
        assert exc.report["attempts"] == 1, exc.report
        assert exc.report["elapsed_ms"] == 250.0, exc.report
        assert exc.report["history"][0]["outcome"] == "budget_exceeded", exc.report
    else:
        raise AssertionError("settle_voiceover_move_forward settled despite post-attempt budget overrun")


def test_sim_ui_voiceover_uses_unified_settlement() -> None:
    # Verify retry_move_forward and sim_ui.move_forward execute settle_voiceover_move_forward
    calls: list[dict] = []
    orig = sim_axt.settle_voiceover_move_forward

    def spy(attempt_fn, **kwargs):
        calls.append(kwargs)
        return orig(attempt_fn, **kwargs)

    sim_axt.settle_voiceover_move_forward = spy
    try:
        reply_calls = 0

        def fake_reply():
            nonlocal reply_calls
            reply_calls += 1
            if reply_calls == 1:
                return {"version": 1, "error": "accessibilityd busy"}
            return {
                "version": 1,
                "pid": 77,
                "application": {"role": "AXApplication", "frame": [0, 0, 390, 844]},
                "elements": [{"role": "AXButton", "label": "Continue", "frame": [10, 20, 100, 44]}],
            }

        sleeps: list[float] = []
        els, attempts, delays = sim_ui.move_forward(
            fake_reply,
            retries=3,
            backoff_s=0.05,
            max_backoff_s=0.1,
            sleep_fn=sleeps.append,
        )
        assert attempts == 2 and delays == [0.05] and sleeps == [0.05], (attempts, delays, sleeps)
        assert any(e["AXLabel"] == "Continue" for e in els), els
        assert len(calls) == 1, f"expected sim_ui.move_forward to call settle_voiceover_move_forward once, got {len(calls)}"
        assert calls[0]["max_attempts"] == 4, calls[0]
    finally:
        sim_axt.settle_voiceover_move_forward = orig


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


def test_cadence_cli_overflow_and_recursion_errors() -> None:
    sim_ui_path = str(HERE / "sim_ui.py")
    # 401-digit integer causes OverflowError when converted to float / validated
    huge_int_json = "[0," + ("9" * 401) + "]"
    p_overflow = subprocess.run(
        [sys.executable, "-I", sim_ui_path, "cadence", "--timestamps", huge_int_json],
        capture_output=True,
        text=True,
    )
    assert p_overflow.returncode == 1, (p_overflow.returncode, p_overflow.stderr)
    assert "cadence:" in p_overflow.stderr and "Traceback" not in p_overflow.stderr, p_overflow.stderr

    # Deeply nested JSON triggers RecursionError in json.loads
    deep_json = "[" * 2000 + "0" + "]" * 2000
    p_recurse = subprocess.run(
        [sys.executable, "-I", sim_ui_path, "cadence", "--timestamps", deep_json],
        capture_output=True,
        text=True,
    )
    assert p_recurse.returncode == 1, (p_recurse.returncode, p_recurse.stderr)
    assert "cadence:" in p_recurse.stderr and "Traceback" not in p_recurse.stderr, p_recurse.stderr

    # Deterministically exercise the RecursionError handler in cmd_cadence
    orig_loads = sim_ui.json.loads
    old_stderr = sys.stderr
    err_buf = io.StringIO()
    try:
        def _boom_loads(_text):
            raise RecursionError("maximum recursion depth exceeded")

        sim_ui.json.loads = _boom_loads
        sys.stderr = err_buf
        try:
            sim_ui.run(["cadence", "--timestamps", "[0, 16, 32]"], io.StringIO())
        except SystemExit as exc:
            assert exc.code == 1, exc.code
        else:
            raise AssertionError("cmd_cadence did not exit 1 on RecursionError")
    finally:
        sim_ui.json.loads = orig_loads
        sys.stderr = old_stderr
    assert "cadence:" in err_buf.getvalue() and "recursion" in err_buf.getvalue().lower(), err_buf.getvalue()
    assert "Traceback" not in err_buf.getvalue(), err_buf.getvalue()


def test_voiceover_uid_ignores_frame_and_normalises_uidless_frames() -> None:
    prev = {"AXUniqueId": "btn.a", "frame": [10, 20, 100, 44]}
    stale_variants = [
        # (a) 1 pt layout shift with same UID
        {"AXUniqueId": "btn.a", "frame": [11, 20, 100, 44]},
        # (b) list vs dict frame representation with same UID
        {"AXUniqueId": "btn.a", "frame": {"x": 10, "y": 20, "width": 100, "height": 44}},
        # (c) frame absent on one side with same UID
        {"AXUniqueId": "btn.a"},
    ]
    for candidate in stale_variants:
        clk = FakeClock()
        try:
            sim_axt.settle_voiceover_move_forward(
                lambda _i, _c=candidate: _c,
                previous_focus=prev,
                max_attempts=2,
                initial_delay_ms=10.0,
                max_delay_ms=20.0,
                max_total_ms=100.0,
                clock_fn=clk.clock,
                sleep_fn=clk.sleep,
            )
        except sim_axt.AxtError as exc:
            assert exc.report["status"] == "exhausted", (candidate, exc.report)
            assert exc.report["attempts"] == 2, (candidate, exc.report)
            assert all(h["outcome"] == "stale" for h in exc.report["history"]), (candidate, exc.report)
        else:
            raise AssertionError(f"same UID should be treated as stale: {candidate!r}")

    # UID-less elements: [x, y, w, h] and {x, y, width, height} normalise equal
    list_frame_el = {"role": "AXButton", "label": "Save", "frame": [10, 20, 100, 44]}
    dict_frame_el = {"role": "AXButton", "label": "Save", "frame": {"x": 10, "y": 20, "width": 100, "height": 44}}
    assert sim_axt._default_focus_key(list_frame_el) == sim_axt._default_focus_key(dict_frame_el)
    assert sim_axt._valid_frame_key([10, 20, 100, 44]) == (10.0, 20.0, 100.0, 44.0)
    assert sim_axt._valid_frame_key({"x": 10, "y": 20, "width": 100, "height": 44}) == (10.0, 20.0, 100.0, 44.0)

    # UID-less elements: different frames distinguish elements
    moved_el = {"role": "AXButton", "label": "Save", "frame": [11, 20, 100, 44]}
    assert sim_axt._default_focus_key(list_frame_el) != sim_axt._default_focus_key(moved_el)


def test_voiceover_application_only_tree_retries_and_does_not_settle() -> None:
    bare_app = {"role": "AXApplication", "AXLabel": "SampleApp", "frame": [0, 0, 390, 844]}
    assert sim_axt._default_focus_key(bare_app) is None, "bare AXApplication dict must not settle"
    bare_app_with_uid = {"role": "AXApplication", "AXUniqueId": "app.root", "frame": [0, 0, 390, 844]}
    assert sim_axt._default_focus_key(bare_app_with_uid) is None, "bare AXApplication dict with UID must not settle"
    app_only = [bare_app]
    with_child = app_only + [{"role": "AXButton", "AXLabel": "Continue", "frame": [10, 20, 100, 44]}]

    # Recovers when a non-application child appears on a later attempt
    clk = FakeClock()
    seq = [app_only, with_child]
    rep = sim_axt.settle_voiceover_move_forward(
        lambda idx: seq[idx],
        max_attempts=3,
        initial_delay_ms=25.0,
        max_delay_ms=50.0,
        max_total_ms=200.0,
        clock_fn=clk.clock,
        sleep_fn=clk.sleep,
    )
    assert rep["status"] == "transient_empty_recovered", rep
    assert rep["attempts"] == 2, rep
    assert rep["history"][0]["outcome"] == "invalid_focus", rep["history"]
    assert rep["history"][1]["outcome"] == "advanced", rep["history"]

    # Exhausts cleanly when the tree stays AXApplication-only
    clk2 = FakeClock()
    try:
        sim_axt.settle_voiceover_move_forward(
            lambda _idx: app_only,
            max_attempts=2,
            initial_delay_ms=10.0,
            max_delay_ms=20.0,
            max_total_ms=100.0,
            clock_fn=clk2.clock,
            sleep_fn=clk2.sleep,
        )
    except sim_axt.AxtError as exc:
        assert exc.report["status"] == "exhausted", exc.report
        assert exc.report["attempts"] == 2, exc.report
    else:
        raise AssertionError("settle_voiceover_move_forward settled on AXApplication-only tree")


def test_voiceover_pre_attempt_budget_exhausted_without_calling_attempt() -> None:
    ticks = iter([0.0, 250.0, 250.0])  # start_ms=0.0, elapsed_before_ms=250.0 > max_total_ms=200.0
    called = 0

    def move_fn(_idx: int):
        nonlocal called
        called += 1
        return {"AXUniqueId": "btn.b"}

    try:
        sim_axt.settle_voiceover_move_forward(
            move_fn,
            max_attempts=3,
            initial_delay_ms=10.0,
            max_delay_ms=50.0,
            max_total_ms=200.0,
            clock_fn=lambda: next(ticks, 250.0),
            sleep_fn=lambda _d: None,
        )
    except sim_axt.AxtError as exc:
        assert called == 0, f"expected move_fn not to be called, got {called}"
        assert exc.report["status"] == "exhausted", exc.report
        assert exc.report["attempts"] == 0, exc.report
        assert "before attempt 1" in exc.report["last_reason"], exc.report
    else:
        raise AssertionError("settle_voiceover_move_forward executed attempt despite pre-attempt budget overrun")


def test_move_forward_cli() -> None:
    sim_ui_path = str(HERE / "sim_ui.py")

    def run_expect_exit(argv: list[str], expected_code: int) -> str:
        err_buf = io.StringIO()
        old_stderr = sys.stderr
        sys.stderr = err_buf
        try:
            try:
                sim_ui.run(argv, io.StringIO())
            except SystemExit as exc:
                assert exc.code == expected_code, (argv, exc.code, err_buf.getvalue())
            else:
                raise AssertionError(f"expected exit {expected_code} for {argv}")
        finally:
            sys.stderr = old_stderr
        err = err_buf.getvalue()
        assert "Traceback" not in err, (argv, err)
        return err

    # Invalid numeric/strategy flags must fail cleanly with exit 1 and no traceback
    for bad_argv in (
        ["move-forward", "--max-attempts", "0"],
        ["move-forward", "--max-attempts", "-2"],
        ["move-forward", "--max-attempts", str(sim_axt.MAX_VOICEOVER_ATTEMPTS + 1)],
        ["move-forward", "--max-attempts", "abc"],
        ["move-forward", "--initial-delay-ms", "0"],
        ["move-forward", "--initial-delay-ms", "-5"],
        ["move-forward", "--initial-delay-ms", "nan"],
        ["move-forward", "--initial-delay-ms", "inf"],
        ["move-forward", "--initial-delay-ms", str(sim_axt.MAX_VOICEOVER_INITIAL_DELAY_MS + 1)],
        ["move-forward", "--max-delay-ms", "0"],
        ["move-forward", "--initial-delay-ms", "200", "--max-delay-ms", "100"],
        ["move-forward", "--max-total-ms", "0"],
        ["move-forward", "--max-total-ms", "inf"],
        ["move-forward", "--max-total-ms", str(sim_axt.MAX_VOICEOVER_TOTAL_MS + 1)],
        ["move-forward", "--backoff", "cubic"],
    ):
        err = run_expect_exit(bad_argv, 1)
        assert "move-forward:" in err, (bad_argv, err)

    # Extra positional arg is a usage error (exit 2)
    run_expect_exit(["move-forward", "extra"], 2)

    # Unsupported legacy flags are rejected cleanly (exit 2) instead of silently ignored
    for unsupported_argv in (
        ["move-forward", "--pid", "88"],
        ["move-forward", "--app-label", "App"],
        ["move-forward", "--ax-lines", "ax.txt"],
    ):
        err = run_expect_exit(unsupported_argv, 2)
        assert "does not support" in err, (unsupported_argv, err)

    # Mocked transport: recovers from AXApplication-only reply to a tree with a child
    app_only_reply = {
        "version": 1,
        "pid": 88,
        "application": {"role": "AXApplication", "label": "App", "frame": [0, 0, 390, 844]},
        "elements": [],
    }
    ready_reply = {
        "version": 1,
        "pid": 88,
        "application": {"role": "AXApplication", "label": "App", "frame": [0, 0, 390, 844]},
        "elements": [{"role": "AXButton", "label": "Play", "frame": [10, 20, 100, 44]}],
    }
    orig_tr = sim_ui.translator_reply
    seq = iter([app_only_reply, ready_reply])
    try:
        sim_ui.translator_reply = lambda opts, raise_errors=False: next(seq)
        out_buf = io.StringIO()
        rc = sim_ui.run(
            [
                "move-forward",
                "--max-attempts", "3",
                "--initial-delay-ms", "1",
                "--max-delay-ms", "2",
                "--max-total-ms", "500",
                "--backoff", "linear",
                "--nested",
                "--json",
            ],
            out_buf,
        )
        assert rc == 0, rc
        rep = json.loads(out_buf.getvalue())
        assert rep["status"] == "transient_empty_recovered", rep
        assert rep["max_attempts"] == 3, rep
        assert rep["attempts"] == 2 and rep["strategy"] == "linear", rep
        assert rep["history"][0]["outcome"] == "invalid_focus", rep["history"]
        assert rep["history"][1]["outcome"] == "advanced", rep["history"]
        assert len(rep["result"][0]["children"]) == 1 and rep["result"][0]["children"][0]["AXLabel"] == "Play", rep["result"]
    finally:
        sim_ui.translator_reply = orig_tr

    # Exhaustion exits cleanly with code 1 when translator stays AXApplication-only
    try:
        sim_ui.translator_reply = lambda opts, raise_errors=False: app_only_reply
        err = run_expect_exit(
            [
                "move-forward",
                "--max-attempts", "2",
                "--initial-delay-ms", "1",
                "--max-delay-ms", "2",
                "--max-total-ms", "500",
                "--backoff", "exponential",
            ],
            1,
        )
        assert "exhausted" in err, err
    finally:
        sim_ui.translator_reply = orig_tr

    # Installed script invocation via python3 -I works with --translator
    with tempfile.TemporaryDirectory() as tmp:
        tf = os.path.join(tmp, "reply.json")
        with open(tf, "w", encoding="utf-8") as fh:
            json.dump(ready_reply, fh)
        proc = subprocess.run(
            [
                sys.executable, "-I", sim_ui_path,
                "move-forward",
                "--translator", tf,
                "--expect-pid", "88",
                "--max-attempts", "2",
                "--initial-delay-ms", "1",
                "--max-delay-ms", "2",
                "--max-total-ms", "500",
                "--backoff", "exponential",
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, (proc.returncode, proc.stderr)
        parsed = json.loads(proc.stdout)
        assert parsed["status"] == "settled" and parsed["attempts"] == 1, parsed
        assert parsed["max_attempts"] == 2, parsed


def test_move_forward_installed_bin_native_ios() -> None:
    """Installed bin/sim-ui (no sim_ui importable on sys.path) handles native iOS replies."""
    native_ios_reply = {
        "version": 1,
        "platform": "ios",
        "pid": 91,
        "application": {"role": "AXApplication", "label": "App", "frame": [0, 0, 390, 844]},
        "elements": [
            {
                "label": "Play",
                "identifier": "btn.play",
                "frame": [10, 20, 100, 44],
                "traitsMask": 0x1,  # UIAccessibilityTraitButton; role omitted for native iOS
            }
        ],
    }
    with tempfile.TemporaryDirectory() as tmp:
        bin_dir = os.path.join(tmp, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        installed_bin = os.path.join(bin_dir, "sim-ui")
        shutil.copy2(HERE / "sim_ui.py", installed_bin)
        shutil.copy2(HERE / "sim_axt.py", os.path.join(bin_dir, "sim_axt.py"))
        reply_path = os.path.join(tmp, "ios_reply.json")
        with open(reply_path, "w", encoding="utf-8") as fh:
            json.dump(native_ios_reply, fh)
        proc = subprocess.run(
            [
                sys.executable, "-I", installed_bin,
                "move-forward",
                "--translator", reply_path,
                "--expect-pid", "91",
                "--max-attempts", "2",
                "--initial-delay-ms", "1",
                "--max-delay-ms", "2",
                "--max-total-ms", "500",
            ],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, (proc.returncode, proc.stderr)
        parsed = json.loads(proc.stdout)
        assert parsed["status"] == "settled", parsed
        assert parsed["max_attempts"] == 2 and parsed["attempts"] == 1, parsed
        assert parsed["result"][1]["type"] == "Button", parsed["result"]
        assert parsed["result"][1]["role"] == "AXButton", parsed["result"]
        assert parsed["result"][1]["AXLabel"] == "Play", parsed["result"]


def test_translator_reply_raise_errors_recovery() -> None:
    """Exercise the real sim_ui.translator_reply(..., raise_errors=True) path for both error and PID mismatch."""
    valid_reply = {
        "version": 1,
        "pid": 88,
        "application": {"role": "AXApplication", "label": "App", "frame": [0, 0, 390, 844]},
        "elements": [{"role": "AXButton", "label": "Continue", "frame": [10, 20, 100, 44]}],
    }
    cases = [
        ("error_reply", {"version": 1, "error": "accessibilityd attaching"}),
        ("pid_mismatch", dict(valid_reply, pid=11)),
    ]
    for name, initial_payload in cases:
        with tempfile.TemporaryDirectory() as tmp:
            reply_path = os.path.join(tmp, f"{name}.json")
            with open(reply_path, "w", encoding="utf-8") as fh:
                json.dump(initial_payload, fh)
            opts = {"translator": reply_path, "expect-pid": "88"}
            sleeps: list[float] = []

            def _swap_to_valid(delay_s: float, _path: str = reply_path) -> None:
                sleeps.append(delay_s)
                with open(_path, "w", encoding="utf-8") as out_fh:
                    json.dump(valid_reply, out_fh)

            report = sim_ui.move_forward(
                lambda _opts=opts: sim_ui.translator_reply(_opts, raise_errors=True),
                max_attempts=3,
                initial_delay_ms=10.0,
                max_delay_ms=20.0,
                max_total_ms=500.0,
                sleep_fn=_swap_to_valid,
                return_report=True,
            )
            assert report["status"] == "transient_empty_recovered", (name, report)
            assert report["attempts"] == 2 and report["retries"] == 1, (name, report)
            assert report["max_attempts"] == 3, (name, report)
            assert report["history"][0]["outcome"] == "error", (name, report["history"])
            assert report["history"][1]["outcome"] == "advanced", (name, report["history"])
            assert len(sleeps) == 1, (name, sleeps)
            assert any(e["AXLabel"] == "Continue" for e in report["result"]), (name, report["result"])


def main() -> int:
    test_cadence_steady_60hz_and_120hz()
    test_cadence_jank_and_dropped_frames()
    test_cadence_percentiles_skewed_distribution()
    test_cadence_rejects_invalid_inputs()
    test_cadence_cli()
    test_cadence_cli_overflow_and_recursion_errors()
    test_move_forward_cli()
    test_move_forward_installed_bin_native_ios()
    test_translator_reply_raise_errors_recovery()
    test_voiceover_settled_first_attempt()
    test_voiceover_transient_empty_and_stale_recovery()
    test_voiceover_linear_strategy()
    test_voiceover_exhausted_fails_loudly_and_respects_budget()
    test_voiceover_rejects_invalid_and_error_results()
    test_voiceover_post_attempt_budget_overrun()
    test_voiceover_uid_ignores_frame_and_normalises_uidless_frames()
    test_voiceover_application_only_tree_retries_and_does_not_settle()
    test_voiceover_pre_attempt_budget_exhausted_without_calling_attempt()
    test_sim_ui_voiceover_uses_unified_settlement()
    test_voiceover_enforces_hard_caps()
    import selftest_sim_axt_scope  # noqa: E402
    assert selftest_sim_axt_scope.main() == 0
    print("selftest_simui_cadence_voiceover: ok (cadence 60Hz/120Hz, jank, percentiles, VoiceOver retry/settlement, budget, hard caps)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
