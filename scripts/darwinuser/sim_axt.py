"""sim-ui: the accessibility tree of any app, from outside the app (14.INIX-923).

idb gets the tree of the frontmost app from the device, not from the app: CoreSimulator sends an accessibility request to the simulator's
translator (AXPTranslator, AccessibilityPlatformTranslation.framework), which returns platform elements. The CoreSimulatorBridge stand-in
(scripts/darwinuser/simbridge/simbridge.m) does the same inside the device, with Apple's own classes unchanged. Its names come from the
framework's symbol table and Objective-C metadata only. It writes one JSON reply:

  {"version": 1, "pid": N, "application": ELEMENT, "elements": [ELEMENT, ...]}      or     {"version": 1, "error": "REASON"}
  ELEMENT: {"depth": D, "role": "AXButton", "subrole": null, "roleDescription": "button", "label": ..., "value": ..., "identifier": ..., "help": ...,
            "frame": [x, y, width, height], "enabled": true, "traits": ["Button"], "listed": true}
           (`traitsMask` carries the UIAccessibilityTraits bits. A native iOS entry can omit `role` and let the client derive it from those bits. The reply sets `"platform": "ios"` for these entries.)

`elements` are in walk order, `depth` counts from the application (1 for its first level). `listed` false marks an element that `describe-point` finds
and `describe-all` does not (a tab of a segmented control: idb 1.1.7). Only `frame` is required. The reply carries the values
idb reads from the same platform elements, so the mapping to idb's JSON is direct: the type is the role without its `AX`, and `traits` are idb's names
(`Scrollable` is added when the client sends none, as the translator reports a window's controls). The same element JSON as sim_ui.py gives for
ScreenProbe's own dump; `describe-all` and `describe-point` then work as they do there.
"""
import json
import math


TRAIT_NAMES = None   # [(bit, name)]: sim_ui.py sets its own table here before it calls this module


class AxtError(Exception):
    pass


def num(v):
    f = float(v)
    return int(f) if f == int(f) else f


def fmt(v):
    return str(num(v))


def element(e, pid, render_native=None):
    """idb's element object for one entry of the reply."""
    role = e.get("role")
    x, y, w, h = (num(v) for v in e["frame"])
    mask = e.get("traitsMask")
    if render_native is not None and not role and mask is not None:
        return render_native({
            "id": e.get("identifier") or None, "label": e.get("label"), "hint": e.get("help"),
            "value": e.get("value"), "traits": mask, "x": x, "y": y, "w": w, "h": h,
        }, pid)
    role = role or "AXGenericElement"
    typ = role[2:] if role.startswith("AX") else role
    traits = e.get("traits")
    if traits is None and e.get("traitsMask") is not None:
        names = TRAIT_NAMES
        if names is None:
            import sim_ui   # the same bit names as the app's own dump; sim_ui sets TRAIT_NAMES itself, as the installed `sim-ui` is no module of this name
            names = sim_ui.TRAIT_NAMES
        traits = [n for bit, n in names if int(e["traitsMask"]) & bit] + ["Scrollable"]
    if traits is None:
        traits = ["None"] if role == "AXApplication" else ["Scrollable"]
    return {"AXFrame": "{{%s, %s}, {%s, %s}}" % (fmt(x), fmt(y), fmt(w), fmt(h)), "AXUniqueId": e.get("identifier") or None,
            "frame": {"y": y, "x": x, "width": w, "height": h}, "role_description": e.get("roleDescription") or "", "AXLabel": e.get("label"),
            "content_required": False, "type": typ, "title": None, "help": e.get("help"), "custom_actions": [], "AXValue": e.get("value"),
            "enabled": e.get("enabled") is not False, "role": role, "subrole": e.get("subrole"), "traits": list(traits), "pid": pid}


def check(reply):
    """the reply if it is a usable one, else AxtError with the reason."""
    if not isinstance(reply, dict) or reply.get("version") != 1:
        raise AxtError("the translator reply has version %r, only version 1 is known" % (reply.get("version") if isinstance(reply, dict) else None))
    if reply.get("error"):
        raise AxtError("the translator found no tree: %s" % reply["error"])
    if not isinstance(reply.get("elements"), list) or not isinstance(reply.get("application"), dict):
        raise AxtError("the translator reply has no application or no elements list")
    pid = reply.get("pid")
    if pid is not None and (type(pid) is not int or pid < 0):
        raise AxtError("the translator reply has an invalid pid")
    for index, entry in enumerate([reply["application"], *reply["elements"]]):
        where = "application" if index == 0 else "element %d" % index
        if not isinstance(entry, dict):
            raise AxtError("translator %s is not an object" % where)
        frame = entry.get("frame")
        if not isinstance(frame, list) or len(frame) != 4 or not all(valid_coordinate(n) for n in frame):
            raise AxtError("translator %s has an invalid frame" % where)
        role = entry.get("role")
        if role is not None and not isinstance(role, str):
            raise AxtError("translator %s has an invalid role" % where)
        traits = entry.get("traits")
        if traits is not None and (not isinstance(traits, list) or not all(isinstance(t, str) for t in traits)):
            raise AxtError("translator %s has invalid traits" % where)
        mask = entry.get("traitsMask")
        if mask is not None and (type(mask) is not int or mask < 0):
            raise AxtError("translator %s has an invalid traitsMask" % where)
    return reply


def valid_coordinate(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def all_elements(reply, render_native=None):
    """[(element, listed)] in walk order: the application first, as sim_ui.all_elements gives them."""
    check(reply)
    pid = reply.get("pid")
    if reply.get("platform") != "ios":
        render_native = None
    elif render_native is None:
        from sim_ui import element as render_native
    app = dict(reply["application"], role="AXApplication")
    app.setdefault("roleDescription", "application")
    out = [(element(app, pid), True)]
    for e in reply["elements"]:
        out.append((element(e, pid, render_native), e.get("listed") is not False))
    return out


def describe_all(reply, render_native=None):
    return [e for e, listed in all_elements(reply, render_native) if listed]


def describe_point(reply, x, y, render_native=None):
    """the element at a point as idb finds it: of the elements that hold it, the smallest by area, the last in walk order among equals; None when none holds it."""
    hit = None
    for e, _ in all_elements(reply, render_native)[1:]:
        f = e["frame"]
        if f["x"] <= x < f["x"] + f["width"] and f["y"] <= y < f["y"] + f["height"]:
            if hit is None or f["width"] * f["height"] <= hit["frame"]["width"] * hit["frame"]["height"]:
                hit = e
    return hit


def load(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return check(json.load(stream))
    except (OSError, ValueError) as ex:
        raise AxtError("cannot read the translator reply %s: %s" % (path, ex))


DEFAULT_MOVE_FORWARD_RETRIES = 7  # 8 total attempts (inix-506-voiceover-groups.md)
DEFAULT_MOVE_FORWARD_BACKOFF_S = 2.0
DEFAULT_MOVE_FORWARD_MAX_BACKOFF_S = 2.0
MAX_MOVE_FORWARD_RETRIES = 32
MAX_MOVE_FORWARD_BACKOFF_S = 30.0
MAX_MOVE_FORWARD_TOTAL_WAIT_S = 60.0
MAX_FRAME_DURATION_MS = 1_000_000.0
MAX_VOICEOVER_ATTEMPTS = MAX_MOVE_FORWARD_RETRIES + 1
MAX_VOICEOVER_INITIAL_DELAY_MS = MAX_MOVE_FORWARD_BACKOFF_S * 1000.0
MAX_VOICEOVER_TOTAL_MS = MAX_MOVE_FORWARD_TOTAL_WAIT_S * 1000.0
MAX_CADENCE_TIMESTAMPS = 100_000
MAX_TARGET_HZ = 1000.0


def _validate_positive_finite(value, name, *, upper=None):
    if type(value) not in (int, float) or isinstance(value, bool) or not math.isfinite(value) or value <= 0:
        raise ValueError("%s must be a finite positive number" % name)
    if upper is not None and value > upper:
        raise ValueError("%s must be <= %s" % (name, upper))
    return float(value)


def _validate_nonneg_finite(value, name, *, upper=None):
    if type(value) not in (int, float) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
        raise ValueError("%s must be a finite non-negative number" % name)
    if upper is not None and value > upper:
        raise ValueError("%s must be <= %s" % (name, upper))
    return float(value)


def _nearest_rank_percentile(sorted_values, pct):
    """Return deterministic nearest-rank percentile for a non-empty sorted list."""
    rank = max(1, math.ceil((pct / 100.0) * len(sorted_values)))
    return sorted_values[rank - 1]


def profile_frame_cadence(timestamps, *, target_hz=60.0, unit="ms", jank_multiplier=1.5):
    """Compute deterministic frame cadence metrics from monotonic frame timestamps.

    Parameters
    ----------
    timestamps:
        Sequence of at least 2 finite, strictly non-decreasing monotonic timestamps.
    target_hz:
        Display refresh rate in Hz (default 60.0; e.g. 120.0 for ProMotion).
    unit:
        Timestamp unit: ``"ms"`` (milliseconds) or ``"ns"`` (nanoseconds).
    jank_multiplier:
        Threshold multiple of the target frame budget above which a frame interval
        counts as dropped (default 1.5x).

    Returns a JSON-serializable dict with ``status``, ``target_hz``, ``target_budget_ms``,
    ``jank_threshold_ms``, ``unit``, ``frame_count``, ``interval_count``, ``duration_ms``,
    ``avg_fps``, ``p50_ms``, ``p95_ms``, ``p99_ms``, ``max_ms``, ``dropped_frames``,
    ``jank_ratio``, and ``verification_scope`` (offline calculation only).
    """
    hz = _validate_positive_finite(target_hz, "target_hz", upper=MAX_TARGET_HZ)
    mult = _validate_positive_finite(jank_multiplier, "jank_multiplier", upper=100.0)
    if unit not in ("ms", "ns"):
        raise ValueError("unit must be 'ms' or 'ns', got %r" % (unit,))
    scale = 1.0 if unit == "ms" else 1e-6

    raw = list(timestamps)
    if len(raw) < 2:
        raise ValueError("timestamps must contain at least 2 values")
    if len(raw) > MAX_CADENCE_TIMESTAMPS:
        raise ValueError("timestamps count exceeds cap %d" % MAX_CADENCE_TIMESTAMPS)

    prev = None
    intervals = []
    for idx, val in enumerate(raw):
        if type(val) not in (int, float) or isinstance(val, bool) or not math.isfinite(val):
            raise ValueError("timestamp at index %d must be a finite number" % idx)
        if prev is not None and val < prev:
            raise ValueError("timestamps must be monotonic non-decreasing (index %d: %r < %r)" % (idx, val, prev))
        if prev is not None:
            dt_ms = (val - prev) * scale
            if not math.isfinite(dt_ms) or dt_ms > MAX_FRAME_DURATION_MS:
                raise ValueError("frame interval at index %d exceeds cap %s ms" % (idx, MAX_FRAME_DURATION_MS))
            intervals.append(dt_ms)
        prev = val

    duration_ms = math.fsum(intervals)
    if duration_ms <= 0.0:
        raise ValueError("total cadence duration must be > 0 ms")

    target_budget_ms = 1000.0 / hz
    jank_threshold_ms = target_budget_ms * mult
    sorted_iv = sorted(intervals)
    dropped = sum(1 for dt in intervals if dt > jank_threshold_ms)
    interval_count = len(intervals)
    avg_fps = interval_count * 1000.0 / duration_ms

    return {
        "schema_version": 1,
        "status": "ok" if dropped == 0 else "jank_detected",
        "verification_scope": "offline_timestamp_analysis",
        "unit": unit,
        "target_hz": hz,
        "target_budget_ms": round(target_budget_ms, 6),
        "jank_multiplier": mult,
        "jank_threshold_ms": round(jank_threshold_ms, 6),
        "frame_count": len(raw),
        "interval_count": interval_count,
        "duration_ms": round(duration_ms, 6),
        "avg_fps": round(avg_fps, 6),
        "p50_ms": round(_nearest_rank_percentile(sorted_iv, 50), 6),
        "p95_ms": round(_nearest_rank_percentile(sorted_iv, 95), 6),
        "p99_ms": round(_nearest_rank_percentile(sorted_iv, 99), 6),
        "max_ms": round(sorted_iv[-1], 6),
        "dropped_frames": dropped,
        "jank_ratio": round(dropped / interval_count, 6),
    }


def _nonblank_str(value):
    if isinstance(value, str):
        stripped = value.strip()
        return stripped if stripped else None
    return None


def _is_error_dict(value):
    if not isinstance(value, dict):
        return False
    if value.get("ok") is False:
        return True
    err = value.get("error")
    return err not in (None, False, "")


def _valid_frame_key(frame):
    if isinstance(frame, (list, tuple)) and len(frame) == 4 and all(valid_coordinate(v) for v in frame):
        return tuple(float(v) for v in frame)
    if isinstance(frame, dict):
        coords = (frame.get("x"), frame.get("y"), frame.get("width"), frame.get("height"))
        if all(valid_coordinate(v) for v in coords):
            return tuple(float(v) for v in coords)
    return None


def _default_focus_key(result):
    """Extract a strict, comparable focus identity from a VoiceOver attempt result.

    Returns ``None`` for empty/falsy values, booleans, blank/whitespace strings,
    error dicts (``{"error": ...}`` or ``{"ok": False}``), dicts lacking any valid
    focus identity (``AXUniqueId``/``identifier``, ``AXLabel``/``label``, ``role``,
    or valid 4-coordinate ``frame``), lists containing any invalid item,
    ``AXApplication``-only element lists, or unstructured objects.

    Elements with a non-empty UID (``AXUniqueId`` or ``identifier``) are keyed
    solely on ``("uid", uid)`` so layout shifts, frame format differences, or a
    missing frame on one side do not count as focus movement. ``frame`` is used
    only to distinguish elements that have no UID.
    """
    if result is None or isinstance(result, bool):
        return None
    if isinstance(result, str):
        text = _nonblank_str(result)
        return ("text", text) if text is not None else None
    if isinstance(result, dict):
        if not result or _is_error_dict(result):
            return None
        role = _nonblank_str(result.get("role"))
        if role == "AXApplication":
            return None
        uid = _nonblank_str(result.get("AXUniqueId")) or _nonblank_str(result.get("identifier"))
        if uid is not None:
            return ("uid", uid)
        label = _nonblank_str(result.get("AXLabel")) or _nonblank_str(result.get("label"))
        frame = _valid_frame_key(result.get("frame"))
        if label is None and role is None and frame is None:
            return None
        return ("element", label, role, frame)
    if isinstance(result, (list, tuple)):
        if not result:
            return None
        non_app = [
            item for item in result
            if not (isinstance(item, dict) and _nonblank_str(item.get("role")) == "AXApplication")
        ]
        if not non_app:
            return None
        items = tuple(_default_focus_key(item) for item in non_app)
        if any(item is None for item in items):
            return None
        return ("list", items)
    return None


def settle_voiceover_move_forward(
    attempt_fn,
    *,
    previous_focus=None,
    focus_key_fn=None,
    max_attempts=DEFAULT_MOVE_FORWARD_RETRIES + 1,
    initial_delay_ms=DEFAULT_MOVE_FORWARD_BACKOFF_S * 1000.0,
    max_delay_ms=DEFAULT_MOVE_FORWARD_MAX_BACKOFF_S * 1000.0,
    max_total_ms=MAX_VOICEOVER_TOTAL_MS,
    strategy="exponential",
    clock_fn=None,
    sleep_fn=None,
):
    """Bounded fresh-boot VoiceOver ``moveForward`` retry with focus-settlement status.

    Focus-settlement contract:
    - An attempt result must produce a non-``None`` focus key via ``focus_key_fn``
      (defaulting to ``_default_focus_key``). Error dicts (``{"error": ...}`` or
      ``{"ok": False}``), empty/blank values, booleans, and dicts without any focus
      identity never count as settled, even when ``previous_focus`` is ``None``.
    - When ``previous_focus`` is provided with a valid focus key, the new focus key
      must differ from ``previous_focus`` (stuck focus is retried until exhausted).
    - ``max_total_ms`` is enforced strictly both before sleeping for a retry and
      after each attempt completes; an attempt that finishes with
      ``elapsed_ms > max_total_ms`` fails loudly as ``exhausted``.

    Outcomes:
    - ``settled``: valid focus settled on the first attempt within budget.
    - ``transient_empty_recovered``: early attempts were empty/invalid/stale/erroring,
      then valid focus settled within attempt and time budgets.
    - ``exhausted``: raises ``AxtError`` with ``report`` attached after hitting
      ``max_attempts`` or ``max_total_ms``.

    Supports deterministic ``clock_fn`` (returns monotonic ms) and ``sleep_fn(delay_ms)``
    injection for zero-sleep offline tests.
    """
    if type(max_attempts) is not int or max_attempts < 1 or max_attempts > MAX_VOICEOVER_ATTEMPTS:
        raise AxtError("max_attempts must be an integer in 1..%d" % MAX_VOICEOVER_ATTEMPTS)
    try:
        initial_ms = _validate_nonneg_finite(initial_delay_ms, "initial_delay_ms", upper=MAX_VOICEOVER_INITIAL_DELAY_MS)
        cap_ms = _validate_nonneg_finite(max_delay_ms, "max_delay_ms", upper=MAX_VOICEOVER_INITIAL_DELAY_MS)
        if cap_ms < initial_ms:
            raise ValueError("max_delay_ms must be >= initial_delay_ms")
        total_ms = _validate_nonneg_finite(max_total_ms, "max_total_ms", upper=MAX_VOICEOVER_TOTAL_MS)
    except ValueError as ex:
        raise AxtError(str(ex)) from ex
    if strategy not in ("exponential", "linear"):
        raise AxtError("strategy must be 'exponential' or 'linear', got %r" % (strategy,))

    if clock_fn is None:
        import time
        clock_fn = lambda: time.monotonic() * 1000.0
    if sleep_fn is None:
        import time
        sleep_fn = lambda delay_ms: time.sleep(delay_ms / 1000.0)
    if focus_key_fn is None:
        focus_key_fn = _default_focus_key

    prev_key = focus_key_fn(previous_focus) if previous_focus is not None else None
    start_ms = float(clock_fn())
    delays_ms = []
    waited_ms = 0.0
    last_reason = "no attempt executed"
    attempts_used = 0
    history = []

    for idx in range(max_attempts):
        attempts_used = idx + 1
        elapsed_before_ms = max(0.0, float(clock_fn()) - start_ms, waited_ms)
        if elapsed_before_ms > total_ms:
            attempts_used = idx
            last_reason = "total budget %.3f ms reached before attempt %d (elapsed %.3f ms)" % (
                total_ms, idx + 1, elapsed_before_ms
            )
            break
        try:
            result = attempt_fn(idx)
            elapsed_ms = max(0.0, float(clock_fn()) - start_ms, waited_ms)
            if elapsed_ms > total_ms:
                last_reason = "VoiceOver attempt exceeded total budget %.3f ms (elapsed %.3f ms)" % (
                    total_ms, elapsed_ms
                )
                history.append({"attempt": attempts_used, "outcome": "budget_exceeded", "elapsed_ms": round(elapsed_ms, 6)})
                break
            cur_key = focus_key_fn(result)
            if _is_error_dict(result):
                err_detail = result.get("error") if result.get("error") not in (None, False, "") else "ok=False"
                last_reason = "VoiceOver error response: %s" % (err_detail,)
                history.append({"attempt": attempts_used, "outcome": "error", "reason": last_reason})
            elif not result:
                last_reason = "empty VoiceOver response"
                history.append({"attempt": attempts_used, "outcome": "empty"})
            elif cur_key is None:
                last_reason = "VoiceOver response lacks valid focus identity"
                history.append({"attempt": attempts_used, "outcome": "invalid_focus"})
            elif prev_key is not None and cur_key == prev_key:
                last_reason = "stale VoiceOver focus (unchanged)"
                history.append({"attempt": attempts_used, "outcome": "stale"})
            else:
                status = "settled" if idx == 0 else "transient_empty_recovered"
                history.append({"attempt": attempts_used, "outcome": "advanced"})
                return {
                    "status": status,
                    "attempts": attempts_used,
                    "retries": idx,
                    "delays_ms": delays_ms,
                    "waited_ms": round(waited_ms, 6),
                    "elapsed_ms": round(elapsed_ms, 6),
                    "strategy": strategy,
                    "max_attempts": max_attempts,
                    "max_total_ms": total_ms,
                    "history": history,
                    "result": result,
                    "verification_scope": "offline_or_injected_driver",
                }
        except AxtError as ex:
            elapsed_ms = max(0.0, float(clock_fn()) - start_ms, waited_ms)
            last_reason = str(ex)
            history.append({"attempt": attempts_used, "outcome": "error", "reason": last_reason})
            if elapsed_ms > total_ms:
                last_reason = "%s (total budget %.3f ms exceeded)" % (last_reason, total_ms)
                break

        if idx + 1 < max_attempts:
            if strategy == "linear":
                raw_delay = initial_ms * (idx + 1)
            else:
                try:
                    raw_delay = initial_ms * (2 ** idx)
                except OverflowError:
                    raw_delay = cap_ms
            delay_ms = min(cap_ms, raw_delay)
            elapsed_ms = max(0.0, float(clock_fn()) - start_ms, waited_ms)
            if elapsed_ms + delay_ms > total_ms:
                last_reason = "%s (total budget %.3f ms reached)" % (last_reason, total_ms)
                break
            delays_ms.append(round(delay_ms, 6))
            waited_ms += delay_ms
            if delay_ms > 0:
                sleep_fn(delay_ms)

    elapsed_ms = max(0.0, float(clock_fn()) - start_ms, waited_ms)
    err = AxtError(
        "VoiceOver moveForward exhausted after %d attempt(s) (%.3f ms): %s"
        % (attempts_used, elapsed_ms, last_reason)
    )
    err.report = {
        "status": "exhausted",
        "attempts": attempts_used,
        "retries": max(0, attempts_used - 1),
        "delays_ms": delays_ms,
        "waited_ms": round(waited_ms, 6),
        "elapsed_ms": round(elapsed_ms, 6),
        "strategy": strategy,
        "max_attempts": max_attempts,
        "max_total_ms": total_ms,
        "history": history,
        "last_reason": last_reason,
        "verification_scope": "offline_or_injected_driver",
    }
    raise err


def retry_move_forward(
    attempt_fn,
    *,
    retries=DEFAULT_MOVE_FORWARD_RETRIES,
    backoff_s=DEFAULT_MOVE_FORWARD_BACKOFF_S,
    max_backoff_s=DEFAULT_MOVE_FORWARD_MAX_BACKOFF_S,
    max_total_wait_s=MAX_MOVE_FORWARD_TOTAL_WAIT_S,
    sleep_fn=None,
    clock_fn=None,
):
    """Retry VoiceOver moveForward on a newly foregrounded app with capped exponential backoff.

    Delegates to ``settle_voiceover_move_forward`` so there is a single bounded retry
    and focus-settlement implementation. Preserves the ``(result, attempts, delays_s)``
    return tuple and seconds-based ``sleep_fn`` contract.

    When ``clock_fn`` is provided, it is passed through to
    ``settle_voiceover_move_forward`` (expected to return monotonic ms). When
    ``sleep_fn`` is injected without ``clock_fn``, a virtual clock returning
    ``0.0`` is used so ``max_total_wait_s`` is enforced against accumulated
    virtual ``waited_ms`` rather than wall-clock time. When neither is provided,
    ``time.monotonic`` is used via ``settle_voiceover_move_forward``.
    """
    if type(retries) is not int or retries < 0 or retries > MAX_MOVE_FORWARD_RETRIES:
        raise AxtError("retries must be an integer in 0..%d" % MAX_MOVE_FORWARD_RETRIES)
    if not valid_coordinate(backoff_s) or backoff_s < 0 or backoff_s > MAX_MOVE_FORWARD_BACKOFF_S:
        raise AxtError("backoff_s must be a finite number in 0..%s" % MAX_MOVE_FORWARD_BACKOFF_S)
    if not valid_coordinate(max_backoff_s) or max_backoff_s < backoff_s or max_backoff_s > MAX_MOVE_FORWARD_BACKOFF_S:
        raise AxtError("max_backoff_s must be a finite number in %s..%s" % (backoff_s, MAX_MOVE_FORWARD_BACKOFF_S))
    if not valid_coordinate(max_total_wait_s) or max_total_wait_s < 0 or max_total_wait_s > MAX_MOVE_FORWARD_TOTAL_WAIT_S:
        raise AxtError("max_total_wait_s must be a finite number in 0..%s" % MAX_MOVE_FORWARD_TOTAL_WAIT_S)

    injected_sleep = sleep_fn is not None
    sleep_ms_fn = (lambda delay_ms: sleep_fn(delay_ms / 1000.0)) if injected_sleep else None
    effective_clock_fn = clock_fn if clock_fn is not None else ((lambda: 0.0) if injected_sleep else None)
    report = settle_voiceover_move_forward(
        attempt_fn,
        max_attempts=retries + 1,
        initial_delay_ms=backoff_s * 1000.0,
        max_delay_ms=max_backoff_s * 1000.0,
        max_total_ms=max_total_wait_s * 1000.0,
        strategy="exponential",
        clock_fn=effective_clock_fn,
        sleep_fn=sleep_ms_fn,
    )
    return report["result"], report["attempts"], [d / 1000.0 for d in report["delays_ms"]]


def move_forward(
    reply_loader,
    *,
    retries=DEFAULT_MOVE_FORWARD_RETRIES,
    backoff_s=DEFAULT_MOVE_FORWARD_BACKOFF_S,
    max_backoff_s=DEFAULT_MOVE_FORWARD_MAX_BACKOFF_S,
    max_total_wait_s=MAX_MOVE_FORWARD_TOTAL_WAIT_S,
    max_attempts=None,
    initial_delay_ms=None,
    max_delay_ms=None,
    max_total_ms=None,
    strategy="exponential",
    previous_focus=None,
    clock_fn=None,
    sleep_fn=None,
    render_native=None,
    return_report=False,
):
    """Fetch a translator reply with bounded VoiceOver moveForward retry/settlement."""
    use_report = (
        return_report
        or strategy != "exponential"
        or previous_focus is not None
        or max_attempts is not None
        or initial_delay_ms is not None
        or max_delay_ms is not None
        or max_total_ms is not None
    )
    if use_report:
        eff_attempts = retries + 1 if max_attempts is None else max_attempts
        eff_initial_ms = backoff_s * 1000.0 if initial_delay_ms is None else initial_delay_ms
        eff_max_ms = max_backoff_s * 1000.0 if max_delay_ms is None else max_delay_ms
        eff_total_ms = max_total_wait_s * 1000.0 if max_total_ms is None else max_total_ms
        injected_sleep = sleep_fn is not None
        sleep_ms_fn = (lambda delay_ms: sleep_fn(delay_ms / 1000.0)) if injected_sleep else None
        effective_clock_fn = clock_fn if clock_fn is not None else ((lambda: 0.0) if injected_sleep else None)
        report = settle_voiceover_move_forward(
            lambda _idx: describe_all(reply_loader(), render_native=render_native),
            previous_focus=previous_focus,
            max_attempts=eff_attempts,
            initial_delay_ms=eff_initial_ms,
            max_delay_ms=eff_max_ms,
            max_total_ms=eff_total_ms,
            strategy=strategy,
            clock_fn=effective_clock_fn,
            sleep_fn=sleep_ms_fn,
        )
        if return_report:
            return report
        return report["result"], report["attempts"], [d / 1000.0 for d in report["delays_ms"]]
    return retry_move_forward(
        lambda _idx: describe_all(reply_loader(), render_native=render_native),
        retries=retries,
        backoff_s=backoff_s,
        max_backoff_s=max_backoff_s,
        max_total_wait_s=max_total_wait_s,
        sleep_fn=sleep_fn,
        clock_fn=clock_fn,
    )


def validate_cadence_budget(durations_ms, *, budget_ms=16.67, max_overrun_ratio=0.10):
    """Validate frame render durations (ms) against a cadence budget.

    Returns ``{"ok", "samples", "overruns", "overrun_ratio", "mean_ms", "max_ms", "budget_ms"}``.
    Raises ``ValueError`` for empty samples or invalid/non-finite/unbounded durations or thresholds.
    """
    if not valid_coordinate(budget_ms) or budget_ms <= 0 or budget_ms > MAX_FRAME_DURATION_MS:
        raise ValueError("budget_ms must be a finite number in (0, %s]" % MAX_FRAME_DURATION_MS)
    if not valid_coordinate(max_overrun_ratio) or not (0.0 <= max_overrun_ratio <= 1.0):
        raise ValueError("max_overrun_ratio must be in [0.0, 1.0]")
    samples = list(durations_ms)
    if not samples:
        raise ValueError("durations_ms must not be empty")
    for val in samples:
        if not valid_coordinate(val) or val < 0 or val > MAX_FRAME_DURATION_MS:
            raise ValueError("frame duration must be a finite number in [0, %s]: %r" % (MAX_FRAME_DURATION_MS, val))
    overruns = sum(1 for val in samples if val > budget_ms)
    ratio = overruns / len(samples)
    mean_ms = math.fsum(samples) / len(samples)
    return {
        "ok": ratio <= max_overrun_ratio,
        "samples": len(samples),
        "overruns": overruns,
        "overrun_ratio": ratio,
        "mean_ms": mean_ms,
        "max_ms": max(samples),
        "budget_ms": budget_ms,
    }
