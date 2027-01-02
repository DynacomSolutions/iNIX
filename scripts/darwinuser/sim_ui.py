#!/usr/bin/env python3
"""sim-ui: the accessibility and input commands of an iNIX simulator device, shaped like `idb ui ...` (14.INIX-811, 14.INIX-812).

  sim-ui [--json] ui describe-all [--udid UDID] [--home DIR] [--json] [--nested] [--ax-lines FILE | --translator FILE [--expect-pid N]] [--max-depth N] [--max-nodes N] [--with-scope] [--fail-on-truncated] [--app-label NAME] [--pid N]
  sim-ui [--json] ui describe-point X Y [--udid UDID] [--home DIR] [--json] [--ax-lines FILE | --translator FILE [--expect-pid N]] [--max-depth N] [--max-nodes N] [--fail-on-truncated] [--app-label NAME] [--pid N]

The words and the places of the options are idb's (fb-idb 1.1.x): the subcommand group `ui`, the command, then `--udid` and `--json`
after the command (a consumer iOS panel also puts `--json` before `ui`; both work). The output is idb's JSON: a list of element
objects (AXFrame, AXUniqueId, frame, role_description, AXLabel, content_required, type, title, help, custom_actions, AXValue,
enabled, role, subrole, traits, pid); the first element is the application. `--nested` adds a `children` list to each element instead of a flat list.
Without `--json` the same list is printed as one JSON document too (idb's own text form has no stable shape).

Where the tree comes from (14.INIX-811, first slice): the app's own accessibility walk. An app that prints the walk of
fixtures/screenprobe.m (lines `screenprobe: ax runtime ...`) gives its tree in its launch log, `HOME/UDID/Logs/launch-BUNDLE.log` (HOME is
sim-launch's SIM_LAUNCH_HOME). `--ax-lines FILE` reads such lines from a file instead (the Mac's record, a lane's `screenprobe-ax.txt`).
14.INIX-923: a tree for any app, from outside the app as idb gets it, comes from the accessibility translator in the device (sim_axt.py): `--translator FILE`
reads its reply, and a device whose logs hold no app dump uses the bridge's reply in HOME/UDID/Logs/ctl/ax.dump.done.

How a line becomes an element: only the lines of the `runtime` pass (UIKit's accessibility bundle loaded) with `elem 1` and `hidden 0` are
elements, as idb lists accessibility elements and not the views around them. The type, role and role description come from the traits
(UIAccessibilityTraits bits, TRAIT_TYPES below), `AXLabel` from the label, `AXValue` from the value, `help` from the hint,
`AXUniqueId` from the accessibility identifier, `enabled` from the NotEnabled trait. The values of idb's own names are from idb's documented
output. 14.INIX-922: the reference is a real `idb ui describe-all --json` and `describe-point` of ScreenProbe on the Mac (companion v1.6.9, fb-idb 1.1.7,
Mac run 45634775103, docs/research/artifacts/inix-922/). Where the Mac's record differs from idb: a UISwitch is type CheckBox, role AXCheckBox, subrole
AXSwitch (role description "switch"); a UISlider's AXValue is a number (0.5), not the "50%" the app says; every element has `traits` (idb's trait names,
in no fixed order) and `pid`; the controls of a window carry `Scrollable`; `describe-point` outside every element is an error, not the application.
14.INIX-934: more controls, from real runs on the Mac (oracle934.sh, Mac run 45672266619, docs/research/artifacts/inix-934/: 23 controls, a view for each trait bit, all pairs of the type
bits, those bits with the subrole, description, selected and not-enabled bits). idb's type is the first match in TRAIT_TYPES (its priority, measured pair by pair), its
`traits` names come from TRAIT_NAMES (every bit that idb names), its subrole from the traits (switch, tab, map, search, secure field). The classes that are not elements
for idb: a UIStepper is two buttons "ID-Decrement" and "ID-Increment"; a UISegmentedControl is a TabGroup, and its tabs are RadioButtons (value 1 when selected, else 0)
that only `describe-point` finds; a picker's component is a Slider whose value is the selected row. A slider's AXValue is its real number: the app prints it in an
`axvalue` line (its accessibility text is a rounded percent: 0.337 says "34%"); a dump without that line gives the percent as a number. `describe-point` gives, of the
elements that hold the point, the smallest by area. The pid is the app's: the app prints `screenprobe: dump pid N` inside its dump (its own getpid); a dump without that
line takes the last spawn line of lshost before the dump (a later spawn is another process).
Comparison of two lists ignores the order of `traits` (`sim-ui compare A.json B.json`); the pid must be the same number, or with `--any-pid` any whole number (a Linux
run and a Mac run are two processes).

  sim-ui compare [--any-pid] A.json B.json    exit 0 when two element lists (or one element) are equal as idb's are (traits unordered; the same pid, or any whole number with --any-pid)
  python3 -I scripts/darwinuser/sim_ui.py self-test       (the offline checks; the CI cell ci-sim-ui811-selftest runs them)
"""
import glob
import json
import os
import plistlib
import re
import shutil
import sys

LINE = re.compile(
    r'^screenprobe: ax (public|runtime) (\d+) (\S+) elem ([01]) id "((?:[^"\\]|\\.)*)" label "((?:[^"\\]|\\.)*)" value "((?:[^"\\]|\\.)*)" '
    r'hint "((?:[^"\\]|\\.)*)" traits 0x([0-9a-f]+) frame \{\{(-?[0-9.]+), (-?[0-9.]+)\}, \{(-?[0-9.]+), (-?[0-9.]+)\}\} hidden ([01])$')

# UIAccessibilityTraits to idb's type (14.INIX-934, Mac runs of oracle934.sh: one view per bit, all pairs of the type bits, and the type bits with the subrole, description,
# selected, back-button and not-enabled bits; docs/research/artifacts/inix-934/). The first row whose mask has a bit set wins, so the order is idb's priority, measured
# pair by pair. A view with none of these bits is a GenericElement with role description "". A row's bits that were measured alone only (PopupButton, TextArea) sit
# where the pairs of the others suggest; no pair with them is on record.
# row: mask, idb type, AX role, role description
TRADIO, TTAB, TOGGLE, TSEARCH, TSECURE, TMAP, TBACK = 0x100000, 0x10000000, 0x20000000000000, 0x400, 0x1000000, 0x1000000000, 0x8000000
TRAIT_TYPES = [
    (TRADIO | TTAB, "RadioButton", "AXRadioButton", "radio button"),      # RadioButton, TabButton
    (TOGGLE, "CheckBox", "AXCheckBox", "switch"),                         # UIAccessibilityTraitToggleButton (UISwitch)
    (0x1 | 0x20 | 0x400000, "Button", "AXButton", "button"),              # Button, KeyboardKey, LaunchIcon
    (1 << 40, "PopUpButton", "AXPopUpButton", "pop up button"),           # PopupButton
    (0x10000, "Heading", "AXHeading", "heading"),                         # Header
    (0x2, "Link", "AXLink", "link"),
    (0x4 | TMAP | 1 << 60, "Image", "AXImage", "image"),                  # Image, Map, bit 60
    (0x40, "StaticText", "AXStaticText", "text"),
    (0x40000, "TextField", "AXTextField", "text field"),                  # TextEntry
    (1 << 47, "TextArea", "AXTextArea", "text entry area"),               # TextArea
    (0x1000, "Slider", "AXSlider", "slider"),                             # Adjustable
    (0x2000000000, "StaticText", "AXStaticText", "text"),                 # TextOperationsAvailable
]
GENERIC = ("GenericElement", "AXGenericElement", "")
# idb's `traits` names, by bit (one name per bit; 1 << 33 has none, 1 << 53 is Toggle)
TRAIT_NAMES = [
    (0x1, "Button"), (0x2, "Link"), (0x4, "Image"), (0x8, "Selected"), (0x10, "PlaysSound"), (0x20, "KeyboardKey"), (0x40, "StaticText"), (0x80, "SummaryElement"),
    (0x100, "NotEnabled"), (0x200, "UpdatesFrequently"), (0x400, "SearchField"), (0x800, "StartsMediaSession"), (0x1000, "Adjustable"), (0x2000, "AllowsDirectInteraction"),
    (0x4000, "CausesPageTurn"), (0x8000, "TabBar"), (0x10000, "Header"), (0x20000, "WebContent"), (0x40000, "TextEntry"), (0x80000, "PickerElement"),
    (0x100000, "RadioButton"), (0x200000, "IsEditing"), (0x400000, "LaunchIcon"), (0x800000, "StatusBarElement"), (0x1000000, "SecureTextField"), (0x2000000, "Inactive"),
    (0x4000000, "Footer"), (0x8000000, "BackButton"), (0x10000000, "TabButton"), (0x20000000, "AutoCorrectCandidate"), (0x40000000, "DeleteKey"),
    (0x80000000, "SelectionDismissesItem"), (1 << 32, "Visited"), (1 << 34, "Spacer"), (1 << 35, "TableIndex"), (1 << 36, "Map"),
    (1 << 37, "TextOperationsAvailable"), (1 << 38, "Draggable"), (1 << 39, "GesturePracticeRegion"), (1 << 40, "PopupButton"), (1 << 41, "AllowsNativeSliding"),
    (1 << 42, "MathEquation"), (1 << 43, "ContainedByTable"), (1 << 44, "ContainedByList"), (1 << 45, "TouchContainer"), (1 << 46, "SupportsZoom"), (1 << 47, "TextArea"),
    (1 << 48, "BookContent"), (1 << 49, "ContainedByLandmark"), (1 << 50, "FolderIcon"), (1 << 51, "ReadOnly"), (1 << 52, "MenuItem"), (1 << 53, "Toggle"),
    (1 << 54, "IgnoreItemChooser"), (1 << 55, "SupportsTrackingDetail"), (1 << 56, "Alert"), (1 << 57, "ContainedByFieldset"),
    (1 << 58, "AllowsLayoutChangeInStatusBar"), (1 << 59, "Unknown"), (1 << 60, "Unknown"), (1 << 61, "Unknown"), (1 << 62, "Unknown"), (1 << 63, "Unknown"),
]
NOT_ENABLED = 0x100
SELECTED = 0x8
# the classes whose views idb gives TextOperationsAvailable (a text field's traits as UIKit reports them lack that bit)
TEXT_CLASSES = ("UITextField", "UISearchTextField", "UITextView")


def unescape(s):
    """the inverse of screenprobe.m's axesc: backslash, quote, newline, return."""
    return re.sub(r'\\(.)', lambda m: {"n": "\n", "r": "\r"}.get(m.group(1), m.group(1)), s)


def nil(s):
    """screenprobe prints a missing string as -."""
    return None if s == "-" else unescape(s)


def num(s):
    f = float(s)
    return int(f) if f == int(f) else f


DUMP_PID = re.compile(r"^screenprobe: dump pid (\d+)$")
AXVALUE = re.compile(r"^screenprobe: axvalue (-?[0-9.e+-]+)$")


def parse_dump(lines):
    """the last complete accessibility dump in `lines`: (records of the `runtime` pass, the pid the app printed for that dump or None, the index of the
    dump's first line), or None when no dump is complete. A dump starts at `ax runtime lib` (before it the `public` pass) and is complete at `ax end`.
    14.INIX-934: the app prints `screenprobe: dump pid N` inside the dump (its own getpid); that is the pid of the process that made it."""
    cur, pid, start, done, picks = None, None, None, None, []
    for i, ln in enumerate(lines):
        ln = ln.rstrip("\n")
        if ln.startswith("screenprobe: ax runtime lib "):
            cur, pid, start, picks = [], None, i, []
            continue
        if ln.startswith("screenprobe: ax end "):
            if cur is not None:
                done, cur = (cur, pid, start), None
            continue
        m = DUMP_PID.match(ln)
        if m and cur is not None:
            pid = int(m.group(1))
            continue
        m = AXVALUE.match(ln)
        if m and cur:
            if cur[-1]["cls"] == "UIPickerView":
                picks.append(float(m.group(1)))   # one line per component, for the component records that follow
            else:
                cur[-1]["num"] = float(m.group(1))
            continue
        m = LINE.match(ln)
        if not m or m.group(1) != "runtime" or cur is None:
            continue
        g = m.groups()
        if g[2] == "UIAccessibilityPickerComponent" and picks:
            numval = picks.pop(0)
        else:
            numval = None
        cur.append({"num": numval, "depth": int(g[1]), "cls": g[2], "elem": g[3] == "1", "id": nil(g[4]), "label": nil(g[5]), "value": nil(g[6]), "hint": nil(g[7]),
                    "traits": int(g[8], 16), "x": g[9], "y": g[10], "w": g[11], "h": g[12], "hidden": g[13] == "1"})
    return done


def parse(lines):
    """the records of the last complete dump (see parse_dump), or None."""
    d = parse_dump(lines)
    return d[0] if d else None


def fmt(v):
    return str(num(str(v)))


def value_of(r, typ):
    """idb's AXValue: a slider's and a picker component's is a number (the app prints the real one in an `axvalue` line; else a percent such as "50%" gives
    0.5), a tab's is 1 when it is selected and 0 when not, any other element's is the app's text."""
    v = r["value"]
    if typ == "Slider":
        if r.get("num") is not None:
            return num(repr(r["num"]))
        if isinstance(v, str):
            m = re.match(r'^(-?[0-9]+(?:\.[0-9]+)?)%$', v)
            if m:
                return num(str(float(m.group(1)) / 100))
    if typ == "RadioButton":
        return 1 if r["traits"] & SELECTED else 0
    return v


def subrole_of(tr, typ):
    """idb's AX subrole: a tab for a RadioButton that has TabButton and not RadioButton, a switch for a CheckBox, else MapArea, SearchField or SecureTextField."""
    if typ == "RadioButton":
        return "AXTabButton" if tr & TTAB and not tr & TRADIO else None
    if typ == "CheckBox":
        return "AXSwitch"
    return next((sr for bit, sr in ((TMAP, "AXMapArea"), (TSEARCH, "AXSearchField"), (TSECURE, "AXSecureTextField")) if tr & bit), None)


def element(r, pid=None, seg=False):
    """idb's element object for one record. `seg`: a UISegment (a tab of a segmented control)."""
    tr = r["traits"]
    typ, role, desc = GENERIC
    for mask, t, ro, d in TRAIT_TYPES:
        if tr & mask:
            typ, role, desc = t, ro, d
            break
    if seg:
        typ, role, desc = "RadioButton", "AXRadioButton", "tab"
    sub = subrole_of(tr, typ)
    if seg:
        sub = "AXTabButton"
    elif typ == "TextField" and tr & TSECURE:
        desc = "secure text field"
    elif typ == "TextField" and tr & TSEARCH:
        desc = "search text field"
    elif typ == "RadioButton" and tr & TTAB and not tr & TRADIO:
        desc = "tab"
    if tr & TBACK:
        desc = "back button"
    names = [n for bit, n in TRAIT_NAMES if tr & bit]
    if r.get("cls") in TEXT_CLASSES and "TextOperationsAvailable" not in names:
        names.append("TextOperationsAvailable")
    if seg and "Button" not in names:
        names.append("Button")
    x, y, w, h = (num(r[k]) for k in ("x", "y", "w", "h"))
    return {"AXFrame": "{{%s, %s}, {%s, %s}}" % (fmt(x), fmt(y), fmt(w), fmt(h)), "AXUniqueId": r["id"],
            "frame": {"y": y, "x": x, "width": w, "height": h}, "role_description": desc, "AXLabel": r["label"],
            "content_required": False, "type": typ, "title": None, "help": r["hint"], "custom_actions": [], "AXValue": value_of(r, typ),
            "enabled": not (tr & NOT_ENABLED), "role": role, "subrole": sub, "traits": names + ["Scrollable"], "pid": pid}


def stepper_buttons(r, pid):
    """a UIStepper is not an element for idb; its two halves are buttons "ID-Decrement" and "ID-Increment"."""
    w = float(r["w"]) / 2
    out = []
    for word, dx in (("Decrement", 0), ("Increment", w)):
        out.append(element({"id": "%s-%s" % (r["id"], word) if r["id"] else None, "label": word, "value": None, "hint": None, "traits": 0x1,
                            "x": fmt(float(r["x"]) + dx), "y": r["y"], "w": fmt(w), "h": r["h"], "cls": "UIButton"}, pid))
    return out


def all_elements(records, app_label, pid=None):
    """[(element, listed)] in walk order: the application, then each accessibility element idb knows. `listed` is false for the tabs of a segmented
    control: `describe-all` has the group only, `describe-point` finds a tab (idb 1.1.7)."""
    win = records[0]
    app = element({"id": None, "label": app_label, "value": None, "hint": None, "traits": 0, "x": win["x"], "y": win["y"], "w": win["w"], "h": win["h"]}, pid)
    app.update({"type": "Application", "role": "AXApplication", "role_description": "application", "traits": ["None"], "subrole": None})
    out = [(app, True)]
    for r in records:
        if r["hidden"]:
            continue
        if r["cls"] == "UIStepper" and not r["elem"]:
            out += [(e, True) for e in stepper_buttons(r, pid)]
        elif r["cls"] == "UISegmentedControl" and not r["elem"]:
            out.append((dict(element(dict(r, traits=0), pid), type="TabGroup", role="AXTabGroup", role_description="tab group", subrole=None), True))
        elif r["cls"] == "UISegment" and r["elem"]:
            out.append((element(r, pid, seg=True), False))
        elif r["elem"]:
            out.append((element(r, pid), True))
    return out


def describe_all(records, app_label, pid=None):
    """the flat list idb prints: the application, then each accessibility element in walk order. The application covers the first window."""
    return [e for e, listed in all_elements(records, app_label, pid) if listed]


def nested(flat):
    """`--nested`: the application with every element under it as `children`."""
    return [dict(flat[0], children=[dict(e, children=[]) for e in flat[1:]])]


def describe_point(flat, x, y):  # `flat`: all_elements() with its flags dropped, or describe_all()
    """the element that idb finds at a point: of the elements that hold it, the smallest by area, and the last in walk order among equals (a picker's
    component has a frame that covers controls beside it; idb gives the control: Mac run 45672266619, 14.INIX-934). None when no element holds the point:
    idb then fails ("No translation object returned for simulator", exit 1), also for a point that only the application covers."""
    hit = None
    for e in flat[1:]:
        f = e["frame"]
        if f["x"] <= x < f["x"] + f["width"] and f["y"] <= y < f["y"] + f["height"]:
            if hit is None or f["width"] * f["height"] <= hit["frame"]["width"] * hit["frame"]["height"]:
                hit = e
    return hit


def same(a, b, any_pid=False):
    """equal as idb's outputs are: `traits` is a set of names (idb gives it in no fixed order). `pid` is a whole number on both sides and must be the same
    number, unless `any_pid` (a Linux run and a Mac run are different processes, so their pids differ; null never equals a number). Every other value
    must be equal in value and type."""
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y, any_pid) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return False
        for k in a:
            if k == "traits":
                if not (isinstance(a[k], list) and isinstance(b[k], list) and all(isinstance(t, str) for t in a[k] + b[k]) and sorted(a[k]) == sorted(b[k])):
                    return False
            elif k == "pid":
                if not all(isinstance(v, int) and not isinstance(v, bool) for v in (a[k], b[k])) or (not any_pid and a[k] != b[k]):
                    return False
            elif not same(a[k], b[k], any_pid):
                return False
        return True
    return type(a) is type(b) and a == b


NO_TRANSLATION = "No translation object returned for simulator. This means you have likely specified a point onscreen that is invalid or invisible due to a fullscreen dialog"


def die(msg, code=1):
    sys.stderr.write("sim-ui: %s\n" % msg)
    sys.exit(code)


def default_home():
    h = os.environ.get("SIM_LAUNCH_HOME")
    if h:
        return h
    return os.path.join(os.environ["INIX_HOME"], "sim-launch") if os.environ.get("INIX_HOME") else None


def app_label_of(dev, bundle_id):
    """the display name of the installed app with this bundle identifier, from its Info.plist under the device's data."""
    for p in glob.glob(os.path.join(dev, "data", "Containers", "Bundle", "Application", "*", "*.app", "Info.plist")):
        try:
            d = plistlib.load(open(p, "rb"))
        except Exception:
            continue
        if d.get("CFBundleIdentifier") == bundle_id:
            return d.get("CFBundleDisplayName") or d.get("CFBundleName") or bundle_id
    return bundle_id.rsplit(".", 1)[-1]


SPAWN = re.compile(r"^lshost: (?:job \S+: )?spawned \S*/[^/\s]+\.app/[^/\s]+ pid (\d+)\b")


def app_pid(lines, before=None):
    """the pid of the app process that made a dump. Among `lines[:before]` (the lines before the dump's first line, or all of them), the last app that
    lshost spawned (`lshost: spawned .../X.app/X pid N`; SpringBoard is `SpringBoard.app/SpringBoard` too and is not the app), else None.
    A later spawn line (the app started again, another app opened) is a different process, so it is not used."""
    pid = None
    for ln in lines[:before]:
        m = SPAWN.match(ln)
        if m and "/SpringBoard.app/" not in ln:
            pid = int(m.group(1))
    return pid


def dump_pid(lines):
    """(records, pid) of the last complete dump in a log: the pid the app printed inside the dump, else the last spawn line before the dump."""
    d = parse_dump(lines)
    if d is None:
        return None, None
    recs, pid, start = d
    return recs, pid if pid is not None else app_pid(lines, start)


def source(opts):
    """(records, app label, pid): from --ax-lines (pid from --pid), else from the newest launch log of the device that holds a complete dump."""
    if opts.get("ax-lines"):
        recs, dpid = dump_pid(open(opts["ax-lines"], errors="replace").read().splitlines())
        if recs is None:
            die("%s holds no complete accessibility dump (no `ax runtime lib` line before an `ax end` line)" % opts["ax-lines"])
        return recs, opts.get("app-label") or "app", int(opts["pid"]) if opts.get("pid") else dpid
    home = opts.get("home") or default_home()
    if not home:
        die("no device folder: pass --home (sim-launch's SIM_LAUNCH_HOME) or --ax-lines FILE")
    devs = [d for d in sorted(glob.glob(os.path.join(home, "*"))) if os.path.isdir(os.path.join(d, "Logs"))]
    if opts.get("udid"):
        devs = [d for d in devs if os.path.basename(d).lower() == opts["udid"].lower()]
    if not devs:
        die("no device %s under %s" % (opts.get("udid") or "(any)", home))
    logs = sorted((p for d in devs for p in glob.glob(os.path.join(d, "Logs", "launch-*.log"))), key=os.path.getmtime, reverse=True)
    for p in logs:
        text = open(p, errors="replace").read().splitlines()
        recs, dpid = dump_pid(text)
        if recs:
            bid = os.path.basename(p)[len("launch-"):-len(".log")]
            return recs, opts.get("app-label") or app_label_of(os.path.dirname(os.path.dirname(p)), bid), dpid
    die("no launch log under %s holds a complete accessibility dump" % home)


# idb's commands, one table: 14.INIX-812 adds tap, swipe, key, text and button here with the same option reading.
# A command takes (positional words, options) and returns the value to print as JSON.
def translator_reply(opts, *, raise_errors=False):
    """14.INIX-923: the accessibility translator's reply (sim_axt.py) for this command, or None when the app's own dump is to be used. `--translator FILE`
    reads a reply file. Without it, the app's own dump wins: when any launch log of the devices in question (all under HOME, or the --udid one) holds a
    complete dump, this returns None, as before. Only when none does (an app that prints none) is the bridge's reply in HOME/UDID/Logs/ctl/ax.dump.done
    used, the newest one. A device folder is made fresh for each sim-launch run (its Logs folder must not exist), so a reply of an earlier run is in another folder."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import sim_axt
    sim_axt.TRAIT_NAMES = TRAIT_NAMES
    try:
        expected = opts.get("expect-pid")
        if expected is not None and (not opts.get("translator") or not re.fullmatch(r"[1-9][0-9]*", expected)):
            die("--expect-pid requires --translator FILE and a positive PID", 2)
        if opts.get("translator"):
            reply = sim_axt.load(opts["translator"])
            if expected is not None and str(reply.get("pid")) != expected:
                msg = "translator reply PID %s does not match expected PID %s" % (reply.get("pid"), expected)
                if raise_errors:
                    raise sim_axt.AxtError(msg)
                die(msg)
            return reply
        if opts.get("ax-lines"):
            return None
        home = opts.get("home") or default_home()
        devs = [d for d in sorted(glob.glob(os.path.join(home, "*"))) if os.path.isdir(os.path.join(d, "Logs"))] if home else []
        if opts.get("udid"):
            devs = [d for d in devs if os.path.basename(d).lower() == opts["udid"].lower()]
        if any(dump_pid(open(p, errors="replace").read().splitlines())[0] for d in devs for p in glob.glob(os.path.join(d, "Logs", "launch-*.log"))):
            return None
        replies = [r for r in (os.path.join(d, "Logs", "ctl", "ax.dump.done") for d in devs) if os.path.exists(r)]
        if replies:
            return sim_axt.load(max(replies, key=os.path.getmtime))
    except sim_axt.AxtError as ex:
        if raise_errors:
            raise
        die(str(ex))
    return None


def _parse_optional_scope_opts(opts, *, allow_with_scope=True):
    sim_axt = _load_sim_axt()
    has_scope_opt = any(k in opts for k in ("max-depth", "max-nodes", "with-scope", "fail-on-truncated"))
    if not allow_with_scope and opts.get("with-scope"):
        die("ui describe-point does not support --with-scope", 2)
    try:
        max_depth = (
            _parse_positive_int_opt(opts, "max-depth", None, sim_axt.HARD_AX_MAX_DEPTH)
            if "max-depth" in opts else None
        )
        max_nodes = (
            _parse_positive_int_opt(opts, "max-nodes", None, sim_axt.HARD_AX_MAX_NODES)
            if "max-nodes" in opts else None
        )
    except ValueError as ex:
        die(str(ex), 2)
    return max_depth, max_nodes, bool(opts.get("with-scope")), bool(opts.get("fail-on-truncated")), has_scope_opt


def _warn_if_truncated(sim_axt, scope_meta):
    msg = sim_axt.format_truncation_warning(scope_meta)
    if msg:
        sys.stderr.write(msg + "\n")


def cmd_describe_all(words, opts):
    if words:
        die("ui describe-all takes no arguments", 2)
    max_depth, max_nodes, with_scope, fail_on_truncated, has_scope_opt = _parse_optional_scope_opts(opts, allow_with_scope=True)
    tr = translator_reply(opts)
    if tr is not None:
        sim_axt = _load_sim_axt()
        try:
            if with_scope:
                return sim_axt.describe_scoped(
                    tr,
                    element,
                    max_depth=max_depth,
                    max_nodes=max_nodes,
                    nested=bool(opts.get("nested")),
                    strict_complete=fail_on_truncated,
                )
            scoped, scope_meta = sim_axt.apply_scope(
                tr,
                max_depth=max_depth,
                max_nodes=max_nodes,
                strict_complete=fail_on_truncated,
            )
            flat = sim_axt.describe_all(scoped, element)
            _warn_if_truncated(sim_axt, scope_meta)
        except sim_axt.AxtError as ex:
            die(str(ex), 1)
        return nested(flat) if opts.get("nested") else flat
    if has_scope_opt:
        die("--max-depth, --max-nodes, --with-scope, and --fail-on-truncated require an accessibility translator reply", 2)
    recs, label, pid = source(opts)
    flat = describe_all(recs, label, pid)
    return nested(flat) if opts.get("nested") else flat


def cmd_describe_point(words, opts):
    if len(words) != 2:
        die("usage: ui describe-point X Y", 2)
    try:
        x, y = float(words[0]), float(words[1])
    except ValueError:
        die("ui describe-point: X and Y are numbers", 2)
    max_depth, max_nodes, _with_scope, fail_on_truncated, has_scope_opt = _parse_optional_scope_opts(opts, allow_with_scope=False)
    tr = translator_reply(opts)
    if tr is not None:
        sim_axt = _load_sim_axt()
        try:
            scoped, scope_meta = sim_axt.apply_scope(
                tr,
                max_depth=max_depth,
                max_nodes=max_nodes,
                strict_complete=fail_on_truncated,
            )
            hit = sim_axt.describe_point(scoped, x, y, element)
        except sim_axt.AxtError as ex:
            die(str(ex), 1)
        _warn_if_truncated(sim_axt, scope_meta)
        if hit is None:
            die(NO_TRANSLATION)
        return hit
    if has_scope_opt:
        die("--max-depth, --max-nodes, and --fail-on-truncated require an accessibility translator reply", 2)
    recs, label, pid = source(opts)
    hit = describe_point([e for e, _ in all_elements(recs, label, pid)], x, y)
    if hit is None:
        die(NO_TRANSLATION)
    return hit


def cmd_compare(words, opts):
    """`sim-ui compare A.json B.json`: exit 0 when the two idb outputs are equal as idb's are (see same())."""
    if len(words) != 2:
        die("usage: sim-ui compare [--any-pid] A.json B.json", 2)
    a, b = (json.load(open(w)) for w in words)
    if not same(a, b, opts.get("any-pid")):
        sys.stderr.write("sim-ui compare: %s and %s differ\n" % tuple(words))
        for i, (x, y) in enumerate(zip(a if isinstance(a, list) else [a], b if isinstance(b, list) else [b])):
            for k in sorted(set(x) | set(y)):
                if not same({k: x.get(k)}, {k: y.get(k)}, opts.get("any-pid")):
                    sys.stderr.write("  element %d %s: %r vs %r\n" % (i, k, x.get(k), y.get(k)))
        return 1
    return 0


def _load_sim_axt():
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import sim_axt
    sim_axt.TRAIT_NAMES = TRAIT_NAMES
    return sim_axt


def profile_frame_cadence(timestamps, *, target_hz=60.0, unit="ms", jank_multiplier=1.5):
    """Delegate deterministic frame cadence profiling to sim_axt."""
    return _load_sim_axt().profile_frame_cadence(
        timestamps, target_hz=target_hz, unit=unit, jank_multiplier=jank_multiplier
    )


MAX_TIMESTAMPS_FILE_BYTES = 4 * 1024 * 1024  # 4 MiB cap before reading --timestamps-file


def settle_voiceover_move_forward(attempt_fn, **kwargs):
    """Delegate bounded fresh-boot VoiceOver moveForward settlement to sim_axt."""
    return _load_sim_axt().settle_voiceover_move_forward(attempt_fn, **kwargs)


def move_forward(reply_loader, **kwargs):
    """Fetch a translator reply through the unified bounded VoiceOver retry/settlement helper."""
    kwargs.setdefault("render_native", element)
    return _load_sim_axt().move_forward(reply_loader, **kwargs)


def _read_bounded_timestamps_file(path):
    st = os.stat(path)
    if st.st_size > MAX_TIMESTAMPS_FILE_BYTES:
        raise ValueError(
            "timestamps file exceeds cap %d bytes (%d bytes)"
            % (MAX_TIMESTAMPS_FILE_BYTES, st.st_size)
        )
    with open(path, "rb") as stream:
        raw_bytes = stream.read(MAX_TIMESTAMPS_FILE_BYTES + 1)
    if len(raw_bytes) > MAX_TIMESTAMPS_FILE_BYTES:
        raise ValueError("timestamps file exceeds cap %d bytes" % MAX_TIMESTAMPS_FILE_BYTES)
    return raw_bytes.decode("utf-8")


def _parse_timestamps_arg(raw_text):
    stripped = raw_text.strip()
    if not stripped:
        raise ValueError("timestamps input is empty")
    if stripped.startswith("["):
        data = json.loads(stripped)
        if not isinstance(data, list):
            raise ValueError("JSON timestamps input must be a list of numbers")
        return data
    parts = [p.strip() for p in re.split(r"[\s,]+", stripped) if p.strip()]
    return [float(p) for p in parts]


def cmd_cadence(words, opts, out=None):
    """`sim-ui cadence [--target-hz HZ] [--unit ms|ns] [--jank-multiplier M] [--fail-on-jank] (--timestamps VAL | --timestamps-file FILE)`."""
    if words:
        die("usage: sim-ui cadence [--target-hz HZ] [--unit ms|ns] [--jank-multiplier M] [--fail-on-jank] (--timestamps VAL | --timestamps-file FILE)", 2)
    has_inline = "timestamps" in opts
    has_file = "timestamps-file" in opts
    if has_inline == has_file:
        die("cadence requires exactly one of --timestamps or --timestamps-file", 2)
    try:
        if has_file:
            raw_text = _read_bounded_timestamps_file(opts["timestamps-file"])
        else:
            raw_text = opts["timestamps"]
        timestamps = _parse_timestamps_arg(raw_text)
        target_hz = float(opts["target-hz"]) if "target-hz" in opts else 60.0
        jank_mult = float(opts["jank-multiplier"]) if "jank-multiplier" in opts else 1.5
        unit = opts.get("unit", "ms")
        report = profile_frame_cadence(
            timestamps,
            target_hz=target_hz,
            unit=unit,
            jank_multiplier=jank_mult,
        )
    except (OSError, ValueError, json.JSONDecodeError, TypeError, OverflowError, RecursionError) as ex:
        die("cadence: %s" % ex, 1)
    (out or sys.stdout).write(json.dumps(report, sort_keys=True) + "\n")
    if opts.get("fail-on-jank") and report["dropped_frames"] > 0:
        return 1
    return 0


def _parse_positive_int_opt(opts, name, default, upper):
    if name not in opts:
        return default
    raw = opts[name].strip()
    if not re.fullmatch(r"[0-9]+", raw):
        raise ValueError("--%s must be a positive integer (got %r)" % (name, opts[name]))
    val = int(raw)
    if val < 1 or val > upper:
        raise ValueError("--%s must be in 1..%d (got %d)" % (name, upper, val))
    return val


def _parse_positive_float_opt(opts, name, default, upper):
    if name not in opts:
        return default
    import math
    val = float(opts[name])
    if not math.isfinite(val) or val <= 0:
        raise ValueError("--%s must be a finite positive number (got %r)" % (name, opts[name]))
    if val > upper:
        raise ValueError("--%s must be <= %s (got %r)" % (name, upper, val))
    return val


def cmd_move_forward(words, opts, out=None):
    """`sim-ui move-forward [--max-attempts N] [--initial-delay-ms MS] [--max-delay-ms MS] [--max-total-ms MS] [--backoff exponential|linear] [--udid UDID] [--home DIR] [--translator FILE [--expect-pid N]] [--nested] [--json]`."""
    usage = (
        "usage: sim-ui move-forward [--max-attempts N] [--initial-delay-ms MS] [--max-delay-ms MS] "
        "[--max-total-ms MS] [--backoff exponential|linear] [--udid UDID] [--home DIR] "
        "[--translator FILE [--expect-pid N]] [--nested] [--json]"
    )
    if words:
        die(usage, 2)
    for ignored in ("pid", "app-label", "ax-lines", "max-depth", "max-nodes", "with-scope", "fail-on-truncated"):
        if ignored in opts:
            die("move-forward does not support --%s" % ignored, 2)
    sim_axt = _load_sim_axt()
    try:
        max_attempts = _parse_positive_int_opt(
            opts, "max-attempts", sim_axt.DEFAULT_MOVE_FORWARD_RETRIES + 1, sim_axt.MAX_VOICEOVER_ATTEMPTS
        )
        initial_delay_ms = _parse_positive_float_opt(
            opts, "initial-delay-ms", sim_axt.DEFAULT_MOVE_FORWARD_BACKOFF_S * 1000.0, sim_axt.MAX_VOICEOVER_INITIAL_DELAY_MS
        )
        max_delay_ms = _parse_positive_float_opt(
            opts, "max-delay-ms", sim_axt.DEFAULT_MOVE_FORWARD_MAX_BACKOFF_S * 1000.0, sim_axt.MAX_VOICEOVER_INITIAL_DELAY_MS
        )
        if max_delay_ms < initial_delay_ms:
            raise ValueError("--max-delay-ms (%s) must be >= --initial-delay-ms (%s)" % (max_delay_ms, initial_delay_ms))
        max_total_ms = _parse_positive_float_opt(
            opts, "max-total-ms", sim_axt.MAX_VOICEOVER_TOTAL_MS, sim_axt.MAX_VOICEOVER_TOTAL_MS
        )
        strategy = opts.get("backoff", "exponential")
        if strategy not in ("exponential", "linear"):
            raise ValueError("--backoff must be 'exponential' or 'linear' (got %r)" % (strategy,))
    except (ValueError, OverflowError) as ex:
        die("move-forward: %s" % ex, 1)

    def _reply_loader():
        reply = translator_reply(opts, raise_errors=True)
        if reply is None:
            raise sim_axt.AxtError("no translator reply found")
        return reply

    try:
        report = move_forward(
            _reply_loader,
            max_attempts=max_attempts,
            initial_delay_ms=initial_delay_ms,
            max_delay_ms=max_delay_ms,
            max_total_ms=max_total_ms,
            strategy=strategy,
            render_native=element,
            return_report=True,
        )
    except sim_axt.AxtError as ex:
        die("move-forward: %s" % ex, 1)

    if opts.get("nested") and isinstance(report.get("result"), list) and report["result"]:
        report = dict(report, result=nested(report["result"]))
    (out or sys.stdout).write(json.dumps(report, sort_keys=True) + "\n")
    return 0


UI_COMMANDS = {"describe-all": cmd_describe_all, "describe-point": cmd_describe_point}
VALUE_OPTIONS = ("udid", "home", "ax-lines", "translator", "expect-pid", "app-label", "pid", "spool", "duration", "delta", "size", "target", "at", "units", "dz", "spread", "angle", "timestamps", "timestamps-file", "target-hz", "unit", "jank-multiplier", "max-attempts", "initial-delay-ms", "max-delay-ms", "max-total-ms", "backoff", "max-depth", "max-nodes")
FLAG_OPTIONS = ("json", "nested", "any-pid", "home-indicator", "fail-on-jank", "with-scope", "fail-on-truncated")


def INPUT_COMMANDS():
    """the input commands of sim_input.py, which sits beside this file (setup.sh copies both)"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import sim_input
    return sim_input.COMMANDS


def run(argv, out=None):
    """parse as idb does (global flags, group, command, then its options in any order) and print the result; returns the exit status."""
    out = out or sys.stdout
    opts, words, i = {}, [], 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            name, equals, val = a[2:].partition("=")
            if name == "at" and name in opts:
                die("--at may be specified only once", 2)
            if equals:
                if name not in VALUE_OPTIONS:
                    die("unknown option --%s" % name, 2)
                opts[name] = val
            elif name in FLAG_OPTIONS:
                opts[name] = True
            elif name in VALUE_OPTIONS:
                i += 1
                if (i >= len(argv) or argv[i].partition("=")[0] == "--at"
                        or (name == "at" and argv[i].startswith("--"))):
                    die("--%s needs a value" % name, 2)
                opts[name] = argv[i]
            else:
                die("unknown option --%s" % name, 2)
        else:
            words.append(a)
        i += 1
    if words[:1] == ["compare"]:
        return cmd_compare(words[1:], opts)
    if words[:1] == ["cadence"]:
        return cmd_cadence(words[1:], opts, out=out)
    if words[:1] == ["move-forward"]:
        return cmd_move_forward(words[1:], opts, out=out)
    if len(words) >= 2 and words[0] == "ui" and words[1] in INPUT_COMMANDS():  # 14.INIX-812: tap, swipe, key, key-sequence, text
        import sim_input
        sim_input.run(words[1], words[2:], {k: v for k, v in opts.items() if k in sim_input.OPTS})
        return 0
    if len(words) < 2 or words[0] != "ui" or words[1] not in UI_COMMANDS:
        die("usage: sim-ui [--json] ui (%s) [options] [args]" % " | ".join(sorted(list(UI_COMMANDS) + list(INPUT_COMMANDS()))), 2)
    res = UI_COMMANDS[words[1]](words[2:], opts)
    out.write(json.dumps(res) + "\n")
    return 0


def self_test():
    """offline checks (no device): the Mac's accessibility record to idb's elements, the parser's limits, the command line. The expected
    output is the real idb's (Mac run 45634775103, docs/research/artifacts/inix-922/), compared as idb's outputs are (same())."""
    import io
    import tempfile
    here = os.path.dirname(os.path.abspath(__file__))
    art = os.path.join(here, "..", "..", "docs", "research", "artifacts", "inix-922")
    mac = os.path.join(here, "..", "..", "docs", "research", "artifacts", "inix-809", "mac-ax-44787733024.txt")
    golden = json.load(open(os.path.join(art, "idb-describe-all-screenprobe.json")))
    nested_golden = json.load(open(os.path.join(art, "idb-describe-all-nested-screenprobe.json")))
    points = json.load(open(os.path.join(art, "idb-describe-point-screenprobe.json")))
    n = [0]

    def ok(cond, what):
        n[0] += 1
        print("test %s ... %s" % (what, "ok" if cond else "FAILED"))
        if not cond:
            sys.exit(1)

    def quiet(argv):
        """run() with stderr kept: the exit status, or the SystemExit code of a die()."""
        err, sys.stderr = sys.stderr, io.StringIO()
        try:
            return run(argv, io.StringIO()), sys.stderr.getvalue()
        except SystemExit as e:
            return e.code, sys.stderr.getvalue()
        finally:
            sys.stderr = err

    recs = parse(open(mac).read().splitlines())
    ok(recs is not None and len(recs) == 9, "the Mac record (Mac run 44787733024) holds the runtime pass of 9 views")
    got = describe_all(recs, "ScreenProbe", 3097)
    ok(same(got, golden), "describe-all of the Mac record equals the real idb's list (%d elements)" % len(golden))
    ok(all(isinstance(e["pid"], int) for e in golden) and len({e["pid"] for e in golden}) == 1, "the real idb gives every element the app's pid")
    ok(not same(got, [dict(e, AXValue=("x" if e["type"] == "Slider" else e["AXValue"])) for e in golden]), "the comparison sees a changed value")
    ok(not same(got, golden[:-1]), "the comparison sees a missing element")
    ok(same([dict(golden[1], traits=list(reversed(golden[1]["traits"])))], [golden[1]]) and not same([dict(golden[1], traits=["Button"])], [golden[1]])
       and not same([dict(golden[1], pid=None)], [golden[1]], True) and not same([dict(golden[1], traits="None")], [dict(golden[1], traits=list("None"))])
       and not same([dict(golden[1], frame=dict(golden[1]["frame"], x=20.5))], [golden[1]]),
       "traits are a set, nothing else is loose")
    ok(not same([dict(golden[1], pid=7)], [golden[1]]) and same([dict(golden[1], pid=7)], [golden[1]], True) and not same([dict(golden[1], pid=7.0)], [golden[1]], True)
       and same([dict(golden[1])], [golden[1]]), "pid must be the same number, unless any pid is allowed (then still a whole number on both sides, never null)")
    ok(not same({"v": 20.0}, {"v": 20}) and same({"v": 20}, {"v": 20}) and not same({"v": True}, {"v": 1}), "values are equal in type as well as value")
    ok([e["AXUniqueId"] for e in got] == [None, "probe.label", "probe.button", "probe.switch", "probe.slider", "probe.field"],
       "the application comes first, then the five controls in walk order")
    ok([e["type"] for e in got] == ["Application", "StaticText", "Button", "CheckBox", "Slider", "TextField"], "types come from the traits (a switch is a CheckBox)")
    ok(got[3]["subrole"] == "AXSwitch" and got[3]["role"] == "AXCheckBox" and got[3]["role_description"] == "switch", "a switch is AXCheckBox with subrole AXSwitch")
    ok(got[3]["AXValue"] == "1" and got[4]["AXValue"] == 0.5 and got[5]["AXValue"] == "Name", "values: the app's text, but a slider's percent is a number")
    ok(sorted(got[5]["traits"]) == ["Scrollable", "TextEntry", "TextOperationsAvailable"] and got[0]["traits"] == ["None"], "traits are idb's names")
    ok(got[1]["frame"] == {"y": 120, "x": 20, "width": 200, "height": 30} and got[1]["AXFrame"] == "{{20, 120}, {200, 30}}", "frames are in points")
    ok(got[0]["frame"] == {"y": 0, "x": 0, "width": 402, "height": 874}, "the application covers the window")
    for k, want in sorted(points.items()):
        x, y = (float(w) for w in k.split())
        hit = describe_point(got, x, y)
        ok((hit is None) if "exit" in want else same(hit, want), "describe-point %s equals the real idb's (%s)" % (k, "an error" if "exit" in want else want["AXUniqueId"]))
    rc, err = quiet(["ui", "describe-point", "300", "600", "--ax-lines", mac])
    ok(rc == 1 and NO_TRANSLATION in err, "describe-point outside every element fails as idb does (exit 1, its message)")
    ok(same(nested(got), nested_golden), "--nested equals the real idb's nested list")
    ok(len(nested(got)[0]["children"]) == 5, "--nested puts the five controls under the application")
    # the public pass alone is not a dump; a dump needs its end line; the last complete dump wins
    pub = [l for l in open(mac).read().splitlines() if " ax public " in l]
    ok(parse(pub) is None, "the public pass alone gives no dump")
    body = open(mac).read().splitlines()
    ok(parse(body[:-1]) is None, "a dump without its end line is not used")
    changed = [l.replace('label "Tap"', 'label "Go"') for l in body]
    ok(parse(body + changed)[5]["label"] == "Go", "the last complete dump wins")
    esc = parse(['screenprobe: ax runtime lib found enabled-before 0', 'screenprobe: ax runtime 0 UILabel elem 1 id "a\\"b" label "x\\\\y\\nz" value "-" hint "-" '
                 'traits 0x40 frame {{0, 0}, {1.5, 2}} hidden 0', 'screenprobe: ax end public 1 runtime 1'])
    ok(esc[0]["id"] == 'a"b' and esc[0]["label"] == "x\\y\nz" and esc[0]["value"] is None, "escapes are undone and - is nothing")
    ok(element(esc[0])["frame"]["width"] == 1.5, "a fractional size stays fractional")
    dis = dict(esc[0], traits=0x40 | NOT_ENABLED)
    ok(element(dis)["enabled"] is False, "the NotEnabled trait gives enabled false")
    ok(describe_all([dict(esc[0], hidden=True, elem=True), dict(esc[0])], "A")[1:] == [element(esc[0])], "hidden views are not listed")
    sl = lambda v, n=None: {"value": v, "num": n, "traits": 0x1000}
    ok(value_of(sl("25%"), "Slider") == 0.25 and value_of(sl("7"), "Slider") == "7" and value_of(sl("50%"), "TextField") == "50%" and value_of(sl(None), "Slider") is None,
       "without the app's own number, only a slider's percent becomes a number")
    ok(value_of(sl("34%", 0.33700001239776611), "Slider") == 0.3370000123977661 and value_of(sl("34%"), "Slider") == 0.34,
       "the app's own slider number is used when it printed one (14.INIX-934): 34% is 0.3370000123977661 for a slider at 0.337")
    # the command line: idb's option places, both on the command and before the group
    buf = io.StringIO()
    ok(run(["--json", "ui", "describe-all", "--ax-lines", mac, "--app-label", "ScreenProbe", "--pid", "3097"], buf) == 0 and same(json.loads(buf.getvalue()), golden) and [e["pid"] for e in json.loads(buf.getvalue())] == [e["pid"] for e in golden],
       "--json before the group, --ax-lines and --pid work (the output equals the real idb's, pid too)")
    buf = io.StringIO()
    run(["ui", "describe-all", "--udid", "X", "--json", "--ax-lines=" + mac, "--app-label=ScreenProbe", "--pid=3097"], buf)
    ok(same(json.loads(buf.getvalue()), golden), "--udid and --json after the command work")
    buf = io.StringIO()
    run(["ui", "describe-point", "30", "130", "--ax-lines", mac], buf)
    ok(json.loads(buf.getvalue())["AXLabel"] == "iNIX probe", "ui describe-point X Y")
    with tempfile.TemporaryDirectory() as t:
        a, b = os.path.join(t, "a.json"), os.path.join(t, "b.json")
        json.dump(golden, open(a, "w")); json.dump([dict(e, traits=list(reversed(e["traits"])), pid=1) for e in golden], open(b, "w"))
        ok(run(["compare", "--any-pid", a, b]) == 0 and quiet(["compare", a, b])[0] == 1, "sim-ui compare: equal as idb's are; the pid must match unless --any-pid")
        json.dump(golden[:-1], open(b, "w"))
        ok(quiet(["compare", a, b])[0] == 1, "sim-ui compare: a missing element differs")
    sp = lambda n, app="ScreenProbe": "lshost: job UIKitApplication:x[0d5b][rb-legacy]: spawned /r/data/Containers/Bundle/Application/U/%s.app/%s pid %d" % (app, app, n)
    sb = "lshost: spawned /r/System/Library/CoreServices/SpringBoard.app/SpringBoard pid 7"
    ok(app_pid([sb, sp(4242)]) == 4242 and app_pid(["lshost: hello"]) is None, "the app's pid is the last app that lshost spawned, not SpringBoard")
    ok(app_pid([sb, sp(4242), sp(4300, "Other"), "x", sp(4400)], 2) == 4242 and app_pid([sb, sp(4242)], 1) is None, "only a spawn line before the given line counts")
    dump = open(mac).read().splitlines()
    ok(dump_pid([sb, sp(100)] + dump + [sp(200)])[1] == 100, "no pid line in the dump: the spawn line before the dump, not the app that started after it")
    ok(dump_pid([sb, sp(100), sp(150)] + dump)[1] == 150 and dump_pid([sb] + dump)[1] is None, "the last spawn before the dump; none before it gives no pid")
    li = next(i for i, l in enumerate(dump) if l.startswith("screenprobe: ax runtime lib "))
    ok(dump_pid([sb, sp(100)] + dump[:li + 1] + ["screenprobe: dump pid 555"] + dump[li + 1:] + [sp(200)])[1] == 555 and dump_pid(["screenprobe: dump pid 9"] + dump)[1] is None,
       "the pid the app printed inside its dump wins over any spawn line (outside a dump it means nothing)")
    # 14.INIX-934: more controls, from real idb 1.1.7 runs (Mac run 45672266619, docs/research/artifacts/inix-934/): the app's lines to idb's list, pid and all
    a934 = os.path.join(here, "..", "..", "docs", "research", "artifacts", "inix-934")
    for v in ("more", "traits", "pairs", "mixed"):
        want = json.load(open(os.path.join(a934, "idb-describe-all-%s.json" % v)))
        lines = open(os.path.join(a934, "mac-ax-%s.txt" % v)).read().splitlines()
        recs2, pid2 = dump_pid(lines)
        got2 = describe_all(recs2, "ScreenProbe", pid2)
        ok(same(got2, want) and all(e["pid"] == want[0]["pid"] for e in got2) and pid2 == want[0]["pid"],
           "variant %s: %d elements equal the real idb's, with its pid (the app's own `dump pid` line)" % (v, len(want)))
        pf = os.path.join(a934, "idb-describe-point-%s.json" % v)
        if os.path.exists(pf):
            allx = [e for e, _ in all_elements(recs2, "ScreenProbe", pid2)]
            pts2 = json.load(open(pf))
            bad = [k for k, w in pts2.items() if not ((describe_point(allx, *map(float, k.split())) is None) if "exit" in w
                                                      else same(describe_point(allx, *map(float, k.split())) or {}, w))]
            ok(not bad, "variant %s: describe-point at %d points equals the real idb's (%s)" % (v, len(pts2), "all" if not bad else bad))
    more = json.load(open(os.path.join(a934, "idb-describe-all-more.json")))
    mrecs, mpid = dump_pid(open(os.path.join(a934, "mac-ax-more.txt")).read().splitlines())
    byid = {e["AXUniqueId"]: e for e in more}
    ok(byid["probe.slider2"]["AXValue"] == 0.3370000123977661 and byid["probe.slider3"]["AXValue"] == 0 and byid["probe.slider4"]["AXValue"] == 1
       and [e["AXValue"] for e in more if e["traits"].count("PickerElement")] == [2], "slider values are the true numbers (0.337 is not 0.34), a picker's is its row")
    ok(byid["probe.stepper-Decrement"]["AXFrame"] == "{{20, 340}, {47, 32}}" and byid["probe.stepper-Increment"]["AXFrame"] == "{{67, 340}, {47, 32}}",
       "a stepper is two buttons, one half of its frame each")
    ok(byid["probe.segment"]["type"] == "TabGroup" and not any(e["type"] == "RadioButton" for e in more) and
       [e["AXLabel"] for e, listed in all_elements(mrecs, "ScreenProbe", mpid) if not listed] == ["One", "Two", "Three"],
       "a segmented control is a TabGroup in describe-all; its tabs are only found by describe-point")
    ok(same(nested(describe_all(mrecs, "ScreenProbe", mpid)), json.load(open(os.path.join(a934, "idb-describe-all-nested-more.json")))), "--nested of the more variant equals the real idb's")
    ok(byid["probe.disabled"]["enabled"] is False and "NotEnabled" in byid["probe.disabled"]["traits"] and byid["probe.plain"]["type"] == "GenericElement"
       and byid["probe.header"]["type"] == "Heading" and byid["probe.secure"]["subrole"] == "AXSecureTextField", "disabled, plain, header and secure field are as idb has them")
    pairs = {e["AXUniqueId"]: e for e in json.load(open(os.path.join(a934, "idb-describe-all-pairs.json"))) if e["AXUniqueId"]}
    ok(len(pairs) > 90 and len({e["type"] for e in pairs.values()}) >= 8, "the pairs variant has more than 90 trait pairs and 8 or more types")
    # a device folder: HOME/UDID/Logs/launch-BUNDLE.log, the app's name from its Info.plist, its pid from the spawn line
    with tempfile.TemporaryDirectory() as t:
        u = "5B865000-0000-4000-8000-000000000865"
        os.makedirs(os.path.join(t, u, "Logs"))
        app = os.path.join(t, u, "data", "Containers", "Bundle", "Application", "11111111-2222-3333-4444-555555555555", "ScreenProbe.app")
        os.makedirs(app)
        plistlib.dump({"CFBundleIdentifier": "uk.co.dynacom.inix.screenprobe", "CFBundleName": "ScreenProbe"}, open(os.path.join(app, "Info.plist"), "wb"))
        open(os.path.join(t, u, "Logs", "launch-uk.co.dynacom.inix.screenprobe.log"), "w").write(
            "lshost: hello\nlshost: job UIKitApplication:x[0d5b][rb-legacy]: spawned /r/data/Containers/Bundle/Application/U/ScreenProbe.app/ScreenProbe pid 3097\n" + open(mac).read())
        open(os.path.join(t, u, "Logs", "launch-other.log"), "w").write("nothing here\n")
        buf = io.StringIO()
        ok(run(["ui", "describe-all", "--udid", u.lower(), "--home", t, "--json"], buf) == 0 and same(json.loads(buf.getvalue()), golden) and [e["pid"] for e in json.loads(buf.getvalue())] == [e["pid"] for e in golden],
           "the dump is read from the device's launch log, the name from the app's Info.plist, the pid from the spawn line")
    # 14.INIX-923: the tree of any app from outside the app. The reply of the in-device accessibility translator client (scripts/darwinuser/simbridge, AXPTranslator)
    # is mapped to idb's elements without the app's own dump. The reply file is shaped like the client's output; it is derived from the real idb list of
    # 14.INIX-922 (the Mac has no idb run for it); a real reply from a device is what the CI lane (sb865 check 1e) compares.
    sys.path.insert(0, here)
    import sim_axt
    a923 = os.path.join(here, "..", "..", "docs", "research", "artifacts", "inix-923")
    rfile = os.path.join(a923, "axtrans-reply-screenprobe.json")
    reply = json.load(open(rfile))
    ok(same(sim_axt.describe_all(reply), golden), "translator reply: describe-all equals the real idb's list (%d elements, pid from the reply)" % len(golden))
    ok(not same(sim_axt.describe_all(dict(reply, pid=1)), golden) and same(sim_axt.describe_all(dict(reply, pid=1)), golden, True), "translator reply: the pid is the reply's")
    buf = io.StringIO()
    ok(run(["--json", "ui", "describe-all", "--translator", rfile], buf) == 0 and same(json.loads(buf.getvalue()), golden), "--translator FILE: describe-all equals the real idb's list")
    checked = ["ui", "describe-all", "--translator", rfile, "--expect-pid", str(reply["pid"])]
    ok(run(checked, io.StringIO()) == 0, "--expect-pid accepts the running app's PID")
    with tempfile.TemporaryDirectory() as t:
        bf = os.path.join(t, "r.json")
        for pid in (0, reply["pid"] + 1):
            with open(bf, "w") as stream:
                json.dump(dict(reply, pid=pid), stream)
            rc, err = quiet(["ui", "describe-all", "--translator", bf, "--expect-pid", str(reply["pid"])])
            ok(rc == 1 and "translator reply PID %s does not match" % pid in err, "--expect-pid rejects reply PID %s" % pid)
    buf = io.StringIO()
    run(["ui", "describe-all", "--translator=" + rfile, "--nested"], buf)
    ok(same(json.loads(buf.getvalue()), nested_golden), "--translator FILE --nested equals the real idb's nested list")
    for k, want in sorted(points.items()):
        buf = io.StringIO()
        rc, err = quiet(["ui", "describe-point"] + k.split() + ["--translator", rfile])
        if "exit" in want:
            ok(rc == 1 and NO_TRANSLATION in err, "translator reply: describe-point %s fails as idb does" % k)
        else:
            run(["ui", "describe-point"] + k.split() + ["--translator", rfile], buf)
            ok(same(json.loads(buf.getvalue()), want), "translator reply: describe-point %s equals the real idb's (%s)" % (k, want["AXUniqueId"]))
    tab = dict(reply["elements"][1], listed=False, label="Hidden tab", frame=[300, 500, 50, 20])
    r2 = dict(reply, elements=reply["elements"] + [tab])
    ok(len(sim_axt.describe_all(r2)) == len(golden) and sim_axt.describe_point(r2, 310, 510)["AXLabel"] == "Hidden tab",
       "translator reply: an element with listed false is only found by describe-point")
    odd = {"version": 1, "pid": 77, "application": {"label": "SampleApp", "frame": [0, 0, 402, 874], "role": "AXApplication"},
           "elements": [{"depth": 1, "role": "AXGenericElement", "frame": [0, 0, 10, 10]}]}
    e1 = sim_axt.describe_all(odd)
    ok(e1[0]["type"] == "Application" and e1[0]["role_description"] == "application" and e1[0]["traits"] == ["None"] and e1[1]["type"] == "GenericElement" and e1[1]["enabled"] is True
       and e1[1]["AXLabel"] is None and e1[1]["AXFrame"] == "{{0, 0}, {10, 10}}" and e1[1]["pid"] == 77 and e1[1]["traits"] == ["Scrollable"],
       "translator reply: missing fields default as idb's (a generic element, enabled, no label)")
    m1 = sim_axt.describe_all(dict(odd, elements=[{"role": "AXButton", "frame": [1, 2, 3, 4], "traitsMask": 0x1 | NOT_ENABLED, "enabled": False}]))[1]
    ok(sorted(m1["traits"]) == ["Button", "NotEnabled", "Scrollable"] and m1["enabled"] is False, "translator reply: traitsMask gives idb's trait names")
    native = {"version": 1, "pid": 77, "platform": "ios", "application": {"label": "ScreenProbe", "frame": [0, 0, 402, 874]},
              "elements": [{"label": "Volume", "identifier": "probe.slider", "traitsMask": 0x1000,
                            "frame": [20, 200, 220, 30], "value": 0.25}]}
    with tempfile.TemporaryDirectory() as t:
        nf = os.path.join(t, "native.json")
        with open(nf, "w") as stream:
            json.dump(native, stream)
        buf = io.StringIO()
        run(["ui", "describe-all", "--translator", nf, "--expect-pid", "77"], buf)
        slider = json.loads(buf.getvalue())[1]
        ok(slider["role"] == "AXSlider" and slider["AXValue"] == 0.25 and slider["pid"] == 77,
           "native iOS reply: derive the slider role and preserve its numeric value and pid")
    ok(quiet(["ui", "describe-all", "--translator", rfile + ".none"])[0] == 1, "--translator with a missing file fails")
    for bad, what in (({"version": 1, "error": "no frontmost application"}, "no frontmost application"), ({"version": 2}, "version"), ({"version": 1, "pid": 1}, "elements")):
        with tempfile.TemporaryDirectory() as t:
            bf = os.path.join(t, "r.json"); json.dump(bad, open(bf, "w"))
            rc, err = quiet(["ui", "describe-all", "--translator", bf])
            ok(rc == 1 and what in err, "a bad translator reply fails with its reason (%s)" % what)
    for fields, reason in (({"frame": [0, 0, float("nan"), 1]}, "invalid frame"),
                           ({"frame": [0, 0, 1]}, "invalid frame"),
                           ({"role": 5}, "invalid role"),
                           ({"traits": "Button"}, "invalid traits"),
                           ({"traitsMask": "broken"}, "invalid traitsMask")):
        with tempfile.TemporaryDirectory() as t:
            bf = os.path.join(t, "r.json")
            with open(bf, "w") as stream:
                json.dump(dict(odd, elements=[dict(odd["elements"][0], **fields)]), stream)
            rc, err = quiet(["ui", "describe-all", "--translator", bf])
            ok(rc == 1 and reason in err, "a malformed translator entry fails with its reason (%s)" % reason)
    # a device folder whose app printed no dump (a consumer app): the bridge's reply in Logs/ctl/ax.dump.done is used
    with tempfile.TemporaryDirectory() as t:
        u = "5B865000-0000-4000-8000-000000000923"
        os.makedirs(os.path.join(t, u, "Logs", "ctl"))
        open(os.path.join(t, u, "Logs", "launch-com.example.sample.log"), "w").write("lshost: hello\n")
        shutil.copy(rfile, os.path.join(t, u, "Logs", "ctl", "ax.dump.done"))
        buf = io.StringIO()
        ok(run(["ui", "describe-all", "--udid", u, "--home", t, "--json"], buf) == 0 and same(json.loads(buf.getvalue()), golden),
           "no dump in any launch log: the device's translator reply gives the list")
    # the app's own dump always wins: a device with a dump beside a device with only a reply (no --udid) gives the dump; of two replies the newer is used
    with tempfile.TemporaryDirectory() as t:
        ua, ub, uc = ("5B865000-0000-4000-8000-00000000092%d" % i for i in (1, 2, 3))
        for u in (ua, ub, uc):
            os.makedirs(os.path.join(t, u, "Logs", "ctl"))
            open(os.path.join(t, u, "Logs", "launch-x.log"), "w").write("lshost: hello\n")
        for u, label, age in ((ua, "FROM-OLD-REPLY", 100), (uc, "FROM-NEW-REPLY", 0)):
            rp = os.path.join(t, u, "Logs", "ctl", "ax.dump.done")
            json.dump(dict(reply, application=dict(reply["application"], label=label)), open(rp, "w"))
            os.utime(rp, (os.path.getmtime(rp) - age, os.path.getmtime(rp) - age))
        labels = lambda: json.loads(buf.getvalue())[0]["AXLabel"]
        buf = io.StringIO(); run(["ui", "describe-all", "--home", t, "--json"], buf)
        ok(labels() == "FROM-NEW-REPLY", "two devices with replies and no dump: the newest reply is used")
        shutil.copy(mac, os.path.join(t, ub, "Logs", "launch-x.log"))
        buf = io.StringIO(); run(["ui", "describe-all", "--home", t, "--json"], buf)
        ok(labels() != "FROM-NEW-REPLY" and labels() != "FROM-OLD-REPLY", "a device with the app's dump beside devices with replies: the dump wins (no --udid)")
    # the installed names: `sim-ui` is no module `sim_ui`, and the bridge's reply carries traitsMask: the mapping needs the trait names from sim_ui itself
    with tempfile.TemporaryDirectory() as t:
        import subprocess
        for src, dst in (("sim_ui.py", "sim-ui"), ("sim_input.py", "sim_input.py"), ("sim_axt.py", "sim_axt.py")):
            shutil.copy(os.path.join(here, src), os.path.join(t, dst))
        mf = os.path.join(t, "r.json")
        json.dump(dict(reply, elements=[dict(e, traitsMask=1, traits=None) for e in reply["elements"]]), open(mf, "w"))
        r = subprocess.run([sys.executable, "-I", os.path.join(t, "sim-ui"), "ui", "describe-all", "--translator", mf], capture_output=True, text=True)
        ok(r.returncode == 0 and "Button" in json.loads(r.stdout)[1]["traits"], "the installed `sim-ui` maps a reply with traitsMask (no module sim_ui)")
        spool = os.path.join(t, "indigo.spool")
        scroll = [sys.executable, "-I", os.path.join(t, "sim-ui"), "ui", "scroll"]
        command = scroll + ["0", "-9.5", "--spool", spool]
        for args, reason in (
            (["--at="], "--at requires X,Y"),
            (["--at", ""], "--at requires X,Y"),
            (["--at"], "--at needs a value"),
            (["--at", "--duration=0"], "--at needs a value"),
            (["--at", "201"], "--at requires X,Y"),
            (["--at", "201,710,0"], "--at requires X,Y"),
            (["--at", "nan,710"], "--at must be within the screen"),
            (["--at", "201,inf"], "--at must be within the screen"),
            (["--at", "402,710"], "--at must be within the screen"),
            (["--at=", "--at", "201,710"], "--at may be specified only once"),
            (["--at", "201,710", "--at="], "--at may be specified only once"),
            (["--duration", "--at="], "--duration needs a value"),
        ):
            r = subprocess.run(command + args, capture_output=True, text=True)
            ok(r.returncode != 0 and reason in r.stderr and not os.path.exists(spool),
               "the installed `sim-ui` rejects %r before writing a spool record" % args)

        import sim_input
        import struct

        def contents(messages):
            return b"".join(struct.pack("<I", len(msg)) + msg for msg in messages)

        r = subprocess.run(command + ["--at=201,710"], capture_output=True, text=True)
        with open(spool, "rb") as stream:
            recorded = stream.read()
        ok(r.returncode == 0 and recorded == contents([
            sim_input.touch_message("down", 201, 710),
            sim_input.touch_message("drag", 201, 700.5),
            sim_input.touch_message("up", 201, 700.5),
        ]), "the installed `sim-ui` writes down, move and up for a positioned scroll")
        os.unlink(spool)
        for dx, dy, start, end in (
            ("0.25", "0", "401.25,710", (401.5, 710)),
            ("0", "0.25", "201,873.25", (201, 873.5)),
        ):
            r = subprocess.run(scroll + [dx, dy, "--spool", spool, "--at=" + start], capture_output=True, text=True)
            ok(r.returncode == 0, "the installed `sim-ui` accepts fractional motion from %s" % start)
            with open(spool, "rb") as stream:
                recorded = stream.read()
            record_size = 4 + 0x148
            width, height = sim_input.SIZE
            ok(len(recorded) == 3 * record_size
               and struct.unpack_from("<I", recorded, record_size + 4 + 32)[0] == 4
               and struct.unpack_from("<dd", recorded, record_size + 4 + 36) == (end[0] / width, end[1] / height),
               "the installed `sim-ui` encodes a move to the fractional endpoint %s" % (end,))
            os.unlink(spool)
        r = subprocess.run(scroll + ["5e-324", "0", "--spool", spool, "--at=0,710"], capture_output=True, text=True)
        ok(r.returncode != 0 and "no touch movement" in r.stderr and not os.path.exists(spool),
           "the installed `sim-ui` rejects unencodable motion before writing a spool record")
        r = subprocess.run(command, capture_output=True, text=True)
        with open(spool, "rb") as stream:
            recorded = stream.read()
        ok(r.returncode == 0 and recorded == contents([
            sim_input.mouse_connection_message(sim_input.SCROLL_TARGET),
            sim_input.scroll_message(0, -9.5),
        ]), "the installed `sim-ui` writes mouse registration and wheel records without --at")
        os.unlink(spool)
        r = subprocess.run(scroll + ["3", "-40", "--units=pixels", "--dz=0.5", "--spool", spool], capture_output=True, text=True)
        with open(spool, "rb") as stream:
            recorded = stream.read()
        ok(r.returncode == 0 and recorded == contents([
            sim_input.mouse_connection_message(sim_input.SCROLL_TARGET),
            sim_input.scroll_message(3.0, -40.0, 0.5, units="pixels"),
        ]), "the installed `sim-ui` encodes pixel-unit wheel scroll with horizontal, vertical and depth axes")
        os.unlink(spool)
        for bad_args, reason in (
            (["--units=points"], "lines or pixels"),
            (["--at=201,710", "--units=pixels"], "wheel scroll only"),
            (["--at=201,710", "--dz=1"], "wheel scroll only"),
        ):
            r = subprocess.run(scroll + ["0", "-40", "--spool", spool] + bad_args, capture_output=True, text=True)
            ok(r.returncode != 0 and reason in r.stderr and not os.path.exists(spool),
               "the installed `sim-ui` rejects scroll %r before writing a spool record" % (bad_args,))
        pinch = [sys.executable, "-I", os.path.join(t, "sim-ui"), "ui", "pinch"]
        r = subprocess.run(pinch + ["200", "450", "0.5", "--spread=100", "--duration=0", "--delta=25", "--spool", spool], capture_output=True, text=True)
        with open(spool, "rb") as stream:
            recorded = stream.read()
        ok(r.returncode == 0 and recorded == contents([
            sim_input.touch2_message("down", (150, 450), (250, 450)),
            sim_input.touch2_message("drag", (175, 450), (225, 450)),
            sim_input.touch2_message("up", (175, 450), (225, 450)),
        ]), "the installed `sim-ui` writes two-finger pinch records")
        os.unlink(spool)
        r = subprocess.run(pinch + ["200", "450", "1", "--spool", spool], capture_output=True, text=True)
        ok(r.returncode != 0 and "not 1" in r.stderr and not os.path.exists(spool),
           "the installed `sim-ui` rejects no-op pinch scale 1 before writing a spool record")
    print("sim-ui self-test: %d cases passed" % n[0])


if __name__ == "__main__":
    if sys.argv[1:] == ["self-test"]:
        self_test()
    else:
        sys.exit(run(sys.argv[1:]))
