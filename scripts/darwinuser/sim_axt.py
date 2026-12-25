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
