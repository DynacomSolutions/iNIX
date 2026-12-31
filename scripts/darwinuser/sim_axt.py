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


def retry_move_forward(
    attempt_fn,
    *,
    retries=DEFAULT_MOVE_FORWARD_RETRIES,
    backoff_s=DEFAULT_MOVE_FORWARD_BACKOFF_S,
    max_backoff_s=DEFAULT_MOVE_FORWARD_MAX_BACKOFF_S,
    max_total_wait_s=MAX_MOVE_FORWARD_TOTAL_WAIT_S,
    sleep_fn=None,
):
    """Retry VoiceOver moveForward on a newly foregrounded app with capped exponential backoff.

    On fresh boot, VoiceOver queries a newly foregrounded app for accessibility elements for only
    a few seconds and stays silent until the screen updates (see inix-506-voiceover-groups.md:
    8 total attempts, 2 s apart). ``attempt_fn(attempt_index)`` should return a truthy value
    once focus advances or a falsy value / raise ``AxtError`` to retry.
    Returns ``(result, attempts, delays)`` on success or raises ``AxtError`` after exhausting
    ``retries + 1`` total attempts or ``max_total_wait_s``.
    """
    if type(retries) is not int or retries < 0 or retries > MAX_MOVE_FORWARD_RETRIES:
        raise AxtError("retries must be an integer in 0..%d" % MAX_MOVE_FORWARD_RETRIES)
    if not valid_coordinate(backoff_s) or backoff_s < 0 or backoff_s > MAX_MOVE_FORWARD_BACKOFF_S:
        raise AxtError("backoff_s must be a finite number in 0..%s" % MAX_MOVE_FORWARD_BACKOFF_S)
    if not valid_coordinate(max_backoff_s) or max_backoff_s < backoff_s or max_backoff_s > MAX_MOVE_FORWARD_BACKOFF_S:
        raise AxtError("max_backoff_s must be a finite number in %s..%s" % (backoff_s, MAX_MOVE_FORWARD_BACKOFF_S))
    if not valid_coordinate(max_total_wait_s) or max_total_wait_s < 0 or max_total_wait_s > MAX_MOVE_FORWARD_TOTAL_WAIT_S:
        raise AxtError("max_total_wait_s must be a finite number in 0..%s" % MAX_MOVE_FORWARD_TOTAL_WAIT_S)
    if sleep_fn is None:
        import time
        sleep_fn = time.sleep
    delays = []
    waited = 0.0
    last_error = None
    for idx in range(retries + 1):
        try:
            result = attempt_fn(idx)
            if result:
                return result, idx + 1, delays
            last_error = "empty VoiceOver response"
        except AxtError as ex:
            last_error = str(ex)
        if idx < retries:
            try:
                raw_delay = backoff_s * (2 ** idx)
            except OverflowError:
                raw_delay = max_backoff_s
            delay = min(max_backoff_s, raw_delay)
            if waited + delay > max_total_wait_s:
                break
            delays.append(delay)
            waited += delay
            if delay > 0:
                sleep_fn(delay)
    raise AxtError("VoiceOver moveForward failed after %d attempt(s): %s" % (idx + 1, last_error))


def move_forward(reply_loader, *, retries=DEFAULT_MOVE_FORWARD_RETRIES, backoff_s=DEFAULT_MOVE_FORWARD_BACKOFF_S,
                 max_backoff_s=DEFAULT_MOVE_FORWARD_MAX_BACKOFF_S, max_total_wait_s=MAX_MOVE_FORWARD_TOTAL_WAIT_S,
                 sleep_fn=None):
    """Fetch a translator reply with VoiceOver moveForward retry/backoff."""
    return retry_move_forward(
        lambda _idx: describe_all(reply_loader()),
        retries=retries,
        backoff_s=backoff_s,
        max_backoff_s=max_backoff_s,
        max_total_wait_s=max_total_wait_s,
        sleep_fn=sleep_fn,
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
