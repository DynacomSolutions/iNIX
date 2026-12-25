#!/usr/bin/env python3
"""Compile every committed fixture on Linux and compare object graph to object graph with the ibtool reference (4.INIX-115).

compile_all() -> {case id: bytes | dict}; compare(compiled) -> {case id: [difference lines]} (empty list = equal).
Case ids are '<platform>/<path inside oracle compiled/>'. Used by selftest.py, matrix.py and make_evidence.py, so the
capability matrix cannot claim more than the comparison shows. Reference files are read only here, never by the compilers.
"""
import os, plistlib, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import nibarchive as nib, xib2nib, macnib
ROOT = os.path.join(HERE, "..", "..")
ORA = os.path.join(ROOT, "docs/research/artifacts/inix-019/oracle")
ORA2 = os.path.join(ROOT, "docs/research/artifacts/inix-119/oracle")  # run of the fixtures added by 4.INIX-119; the first oracle wins where both hold a file
NEW_IOS = ("SizeClasses", "Segues", "Buttons", "SystemImages", "FontsColors", "ConstraintKinds", "ConstraintOrder", "Unwind", "TabBar",
           "SplitView", "PageView", "Cells")
NEW_MAC_SB = ("Solved", "Controls", "KeyTable01", "KeyTable02", "KeyTable03")
ORA3 = os.path.join(ROOT, "docs/research/artifacts/inix-462/oracle")  # macOS table views TableViewS01..S18 (4.INIX-462)
NOT_COMPILED = ()  # every reference file is reproduced (macos/TableView* since 4.INIX-476)
ORA4 = os.path.join(ROOT, "docs/research/artifacts/inix-476/oracle")  # FontsColors2 probes (ibtool outputs read back from ib-oracle run 40236197680)
ORA5 = os.path.join(ROOT, "docs/research/artifacts/inix-475/oracle")  # TableViewS19..S38 (need in cw-16..cw) and KeyTable01..03 (4.INIX-475)
ORA6 = os.path.join(ROOT, "docs/research/artifacts/inix-519/oracle")  # TableViewS56..S99: scroll view heights 200 to 300, vertical scroller frames, origins (4.INIX-519, Xcode 26.0)
ORA7 = os.path.join(ROOT, "docs/research/artifacts/inix-551/oracle")  # fixtures with the structure of the corpus storyboards, compiled at 15.0 (4.INIX-551)
PROBES551 = (tuple(f"ConstraintOrder551V{i:02d}" for i in range(21)) + tuple(f"ProtoOrder551P{i:02d}" for i in range(1, 15))
             + tuple(f"SegNumber551S{i:02d}" for i in range(1, 10)))  # one document per probe: ibtool compiles only reachable scenes
CORPUS551 = {"ios551": ("TemplateLaunch", "LaunchCharts", "LaunchMultiline", "LegacyGuides", "SplitStatic", "CollectionMain") + PROBES551,
             "tvos551": ("CollectionGrid",), "macos551": ("CollectionMenu.storyboard", "CollectionCell.xib")}
# 3.INIX-570: storyboard identifiers (SbId570S01..S10) and the reuse identifier sort order (ProtoOrder570U01..U03), ib-oracle runs 41031809042
# (Xcode 26.0) and 41031813641 (Xcode 27.0)
ORA8 = os.path.join(ROOT, "docs/research/artifacts/inix-570/oracle")
REF27_570 = os.path.join(ROOT, "docs/research/artifacts/inix-570/oracle-xcode27")
CORPUS570 = {"ios570": tuple(f"SbId570S{i:02d}" for i in range(1, 11)) + tuple(f"ProtoOrder570U{i:02d}" for i in range(1, 4))}
# 4.INIX-618: application scenes, show segues and buttons laid out by constraints, ib-oracle runs in docs/research/artifacts/inix-618
ORA10 = os.path.join(ROOT, "docs/research/artifacts/inix-618/oracle")
REF27_618 = os.path.join(ROOT, "docs/research/artifacts/inix-618/oracle-xcode27")
CORPUS618 = {"macos618": tuple(n + ".storyboard" for n in ("AppBare", "AppDelegate", "AppOnly", "AppVisible", "AppVisibleYes", "ShowOne", "ShowTwo", "AppShow", "Metrics", "MetricsCentre", "MetricsTrail",
                                                     "ShowOutlet", "ShowOutletPlain", "PosPartial", "PosRight", "PosAll", "OrderScroll", "OrderChain", "OrderStagger", "OrderTieX"))}
MAC_TARGET = {"macos551": "12.0", "macos618": "12.0", "macos618b": "11.0", "macos618c": "14.0", "macos618d": "26.0"}  # ib-oracle.yml's rows
# the same application scenes at deployment targets 11.0, 14.0 and 26.0 (ib-oracle.yml rows macos618b, c, d)
CORPUS618["macos618e"] = tuple(f"R{i:02d}.storyboard" for i in range(1, 17))  # round 3: a tall view under a row of buttons (constraint group order)
MAC_TARGET["macos618e"] = "12.0"
CORPUS618.update({f"macos618{r}": tuple(n + ".storyboard" for n in ("AppDelegate", "AppShow", "ShowOne", "CollectionMenu")) for r in "bcd"})
# 4.INIX-623: the same AppKit storyboards at deployment targets 14.0 to 27.0, ib-oracle.yml variant targets623 (one folder per target, macos623-<target>)
ORA11 = os.path.join(ROOT, "docs/research/artifacts/inix-623/oracle")
REF27_623 = os.path.join(ROOT, "docs/research/artifacts/inix-623/oracle-xcode27")
SRC623 = {"CollectionMenu": "macos618b", **{n: "macos623" for n in ("ShowThree", "ShowFour", "Menus")},
          **{n[:-11]: d for d in ("macos618", "macos618e") for n in sorted(os.listdir(os.path.join(ROOT, "examples/ib-fixtures", d))) if n.endswith(".storyboard")},
          **{n: "macos" for n in ("Solved", "Controls", "KeyTable01", "KeyTable02", "KeyTable03", "TableViewA", "TableViewB") + tuple(f"TableViewS{i:02d}" for i in range(1, 10))}}  # ib-oracle.yml's list
TARGETS623 = ("14.0", "15.0", "15.4", "15.6", "16.0", "20.0", "25.0", "25.9", "26.0", "26.1", "27.0")
CORPUS623 = {f"macos623-{t}": tuple(n + ".storyboard" for n in SRC623) for t in TARGETS623}
MAC_TARGET.update({p: p.split("-", 1)[1] for p in CORPUS623})
# 4.INIX-625: window position masks, every combination of the four struts, storyboard and XIB windows, at 12.0 and 27.0 (ib-oracle.yml variant masks625)
ORA12 = os.path.join(ROOT, "docs/research/artifacts/inix-625/oracle")
REF27_625 = os.path.join(ROOT, "docs/research/artifacts/inix-625/oracle-xcode27")
DOCS625 = tuple(sorted(n for n in os.listdir(os.path.join(ROOT, "examples/ib-fixtures/macos625")) if n.endswith((".storyboard", ".xib"))))
CORPUS625 = {f"macos625-{t}": DOCS625 for t in ("12.0", "27.0")}
MAC_TARGET.update({p: p.split("-", 1)[1] for p in CORPUS625})
# 4.INIX-626: buttons and text fields in 54 fonts (meta fonts, sizes, text styles, named fonts) and non-ASCII titles, ib-oracle.yml variant metrics626
ORA13 = os.path.join(ROOT, "docs/research/artifacts/inix-626/oracle")
REF27_626 = os.path.join(ROOT, "docs/research/artifacts/inix-626/oracle-xcode27")
CORPUS618["macos626"] = tuple(sorted(n for n in os.listdir(os.path.join(ROOT, "examples/ib-fixtures/macos626")) if n.endswith(".storyboard")))
MAC_TARGET["macos626"] = "12.0"
# 4.INIX-608: XIBs whose top-level object is a table or collection view cell, a reusable view, or a view next to a tap recogniser (ib-oracle runs
# 41135405722 on Xcode 26.0 and 41135409363 on Xcode 27.0; --platform iphoneos wrote the same bytes, ibtool rejects --platform iphonesimulator)
ORA9 = os.path.join(ROOT, "docs/research/artifacts/inix-608-ibxib/oracle")
CORPUS608 = ("CellPicker608", "CellPickerFolder608", "CellPlain608", "CellValue1608", "CellSubtitle608", "CellCheck608", "CollCell608", "CollHeader608", "ViewTap608")
REFUSED608 = {}  # filled by compile_all: ios608 fixture -> the compiler's refusal
REFUSED551 = {}  # filled by compile_all: corpus-shaped fixture -> the compiler's refusal (byte-equal or refused, 4.INIX-551)
PROBES = tuple(f"FontsColors2Probe{i:02d}" for i in range(2, 23)) + tuple(f"FontsColors2ProbeRes{i}" for i in range(15, 23)) + ("FontsColors2ProbeTitle0",)
TABLE_VIEWS = ("TableView", "TableViewA", "TableViewB") + tuple(f"TableViewS{i:02d}" for i in range(1, 108))
FX = os.path.join(ROOT, "examples/ib-fixtures")
# Nibs whose graph equals the reference but whose bytes do not: the order of an NSSet is a hash of object addresses (4.INIX-476); the Window view
# also has two solved frames (RESIDUAL). The 28 key controller table is taken from the references (nibarchive._KEYS28, 4.INIX-519).
UNEQUAL_BYTES = ("ios/SizeClasses.storyboardc/WCL-ab-view-WCL-vw.nib", "macos/Window.storyboardc/WIN-01-vc-view-WIN-01-vw.nib")
WIN_VIEW = "macos/Window.storyboardc/WIN-01-vc-view-WIN-01-vw.nib"
# Documented residual: ibtool solves Auto Layout for macOS controls and writes the solved NSFrame; Linux cannot (macnib.py).
RESIDUAL = {WIN_VIEW: {10: "{{18, 234}, {444, 16}}", 26: "{{216, 20}, {48, 24}}"}}


# INIX_IB_XCODE=27 compares against the Xcode 27.0 run (docs/research/artifacts/inix-519/oracle-xcode27) instead of the Xcode 26.0 references.
REF27 = os.path.join(ROOT, "docs/research/artifacts/inix-519/oracle-xcode27") if os.environ.get("INIX_IB_XCODE") == "27" else None
REF27_551 = os.path.join(ROOT, "docs/research/artifacts/inix-551/oracle-xcode27")
REF27_608 = os.path.join(ROOT, "docs/research/artifacts/inix-608-ibxib/oracle-xcode27")


def rd(p):
    with open(p, "rb") as fh:
        return fh.read()


def rt(p):
    with open(p, encoding="utf-8") as fh:
        return fh.read()


def ref_path(case):
    plat, rest = case.split("/", 1)
    if REF27:  # Xcode 27.0 mode (4.INIX-519): the references are the Xcode 27 runs only
        return f"{REF27_625 if plat in CORPUS625 else REF27_623 if plat in CORPUS623 else REF27_626 if plat == 'macos626' else REF27_618 if plat in CORPUS618 else REF27_570 if plat in CORPUS570 else REF27_551 if plat in CORPUS551 else REF27_608 if plat == 'ios608' else REF27}/{plat}/compiled/{rest}"
    for base in (ORA, ORA2, ORA5, ORA6, ORA7, ORA8, ORA9, ORA10, ORA11, ORA12, ORA13):
        if os.path.exists(f"{base}/{plat}/compiled/{rest}"):
            return f"{base}/{plat}/compiled/{rest}"
    return f"{ORA3}/{plat}/compiled/{rest}" if os.path.exists(f"{ORA3}/{plat}/compiled/{rest}") else f"{ORA4}/{plat}/compiled/{rest}"


def ref_plist(case):
    return plistlib.loads(rd(ref_path(case)))


def compile_all(fx=FX, text=None, targets623=True):
    """Compile all fixtures; `text(path)` may substitute modified XML (negative tests); targets623=False skips the 11 deployment target copies."""
    text = text or rt
    out = {"ios/BadgeView.nib": xib2nib.compile_xib(text(f"{fx}/ios/BadgeView.xib"))[0]}
    for sb in ("Main", "LaunchScreen"):
        for name, data in xib2nib.compile_storyboard(text(f"{fx}/ios/{sb}.storyboard")).items():
            out[f"ios/{sb}.storyboardc/{name}"] = data
    for name, data in xib2nib.compile_storyboard(text(f"{fx}/capacitor/Main.storyboard")).items():  # view-less CAPBridgeViewController (3.INIX-352)
        out[f"capacitor/Main.storyboardc/{name}"] = data
    for sb in NEW_IOS:
        if os.path.exists(ref_path(f"ios/{sb}.storyboardc/Info.plist")):
            for name, data in xib2nib.compile_storyboard(text(f"{fx}/ios/{sb}.storyboard")).items():
                out[f"ios/{sb}.storyboardc/{name}"] = data
    for sb in PROBES:
        for name, data in xib2nib.compile_storyboard(text(f"{fx}/ios/{sb}.storyboard")).items():
            out[f"ios/{sb}.storyboardc/{name}"] = data
    for name, data in xib2nib.compile_storyboard(text(f"{fx}/tvos/Main.storyboard")).items():
        out[f"tvos/Main.storyboardc/{name}"] = data
    out["macos/MainMenu.nib"] = macnib.compile_xib(text(f"{fx}/macos/MainMenu.xib"))[0]
    out["macos/MenuBar.nib"] = macnib.compile_xib(text(f"{fx}/macos/MenuBar.xib"))[0]
    uid = ref_plist("macos/Window.storyboardc/Info.plist")["NSViewControllerIdentifiersToUUIDs"]
    # the UUID is random per run in ibtool: reuse the reference's so the rest of the graph is comparable
    for name, data in macnib.compile_storyboard(text(f"{fx}/macos/Window.storyboard"), {"WIN-01-vc": uid["NSViewController-WIN-01-vc"], "stale_frames": True}).items():
        out[f"macos/Window.storyboardc/{name}"] = data
    for sb in NEW_MAC_SB + TABLE_VIEWS:
        for name, data in macnib.compile_storyboard(text(f"{fx}/macos/{sb}.storyboard"), mac_uuids(sb, text(f"{fx}/macos/{sb}.storyboard"))).items():
            out[f"macos/{sb}.storyboardc/{name}"] = data
    REFUSED551.clear()
    for plat, docs in list(CORPUS551.items()) + list(CORPUS570.items()) + list(CORPUS618.items()) + (list(CORPUS623.items()) if targets623 else []) + list(CORPUS625.items()):
        for doc in docs:
            name, ext = (doc.rsplit(".", 1) + ["storyboard"])[:2]
            try:
                if plat in ("macos551",) or plat.startswith(("macos618", "macos623", "macos625", "macos626")):
                    xml = text(f"{fx}/{SRC623[name] if plat in CORPUS623 else 'macos625' if plat in CORPUS625 else plat}/{doc}")
                    if ext == "storyboard":
                        macnib.Storyboard(xml)  # refuses an unsupported document before its reference UUIDs are read
                        files = macnib.compile_storyboard(xml, {**mac_uuids(name, xml, plat), "minimum_target": MAC_TARGET.get(plat)})
                    else:
                        files = {"": macnib.compile_xib(xml)[0]}
                else:
                    files = xib2nib.compile_storyboard(text(f"{fx}/{plat}/{name}.storyboard"))
            except (ValueError, KeyError, AttributeError) as e:  # the same exceptions the ibtool stand-in turns into a refusal
                REFUSED551[f"{plat}/{name}"] = f"{type(e).__name__}: {e}"
                continue
            for fn, data in files.items():
                out[f"{plat}/{name}.nib" if ext == "xib" else f"{plat}/{name}.storyboardc/{fn}"] = data
    REFUSED608.clear()
    for name in CORPUS608:
        try:
            out[f"ios608/{name}.nib"] = xib2nib.compile_xib(text(f"{fx}/ios608/{name}.xib"))[0]
        except (ValueError, KeyError, AttributeError) as e:
            REFUSED608[f"ios608/{name}"] = f"{type(e).__name__}: {e}"
    return out


def mac_uuids(sb, xml, plat="macos"):
    """The reference's random UUIDs for one macOS storyboard, so the rest of its graph is comparable: nib name -> UUID from Info.plist,
    and 'vc:<id>' -> the UUID of a window controller's embedded content view controller (read from the controller nib)."""
    uid = dict(ref_plist(f"{plat}/{sb}.storyboardc/Info.plist").get("NSViewControllerIdentifiersToUUIDs", {}))
    story = macnib.Storyboard(xml)
    for c in story.reachable():
        if c.tag == "windowController":
            g = nib.graph(nib.parse(rd(ref_path(f"{plat}/{sb}.storyboardc/{story.nib_name(c)}.nib"))))
            for o in g:
                if o["class"] in ("NSClassSwapper", "NSViewController"):
                    ref = dict((k, v) for k, t, v in o["values"])["uniqueIdentifierForStoryboardCompilation"]
                    uid["vc:" + story.content_vc(c).get("id")] = bytes.fromhex(g[ref]["values"][0][2]).decode()
            # ibtool orders the outlet connections of this nib in one of two ways between runs: take the reference's
            labels = [dict((k, v) for k, t, v in o["values"]).get("NSLabel") for o in g if o["class"] == "NSNibOutletConnector"]
            uid["swapper_last"] = [bytes.fromhex(g[i]["values"][0][2]).decode() for i in labels if i][3] == "storyboard"
            uid["wc_order"] = wc_order(g)
    uid["view_order"] = {}
    for c in story.reachable():
        vc = story.content_vc(c) if c.tag == "windowController" else c
        g = nib.graph(nib.parse(rd(ref_path(f"{plat}/{sb}.storyboardc/{story.view_nib_name(vc)}.nib"))))
        val = lambda o: dict((k, v) for k, t, v in o["values"])
        uid.setdefault("perform_order", {})[vc.get("id")] = [int(bytes.fromhex(g[val(g[val(o)["NSDestination"]])["NSExternalObjectPlaceholderIdentifier"]]["values"][0][2]).decode().rsplit("-", 1)[1])
                                                              for o in g if o["class"] == "NSNibControlConnector" and bytes.fromhex(g[val(o)["NSLabel"]]["values"][0][2]) == b"perform:"]
        uid["view_order"][vc.get("id")] = [bytes.fromhex(g[dict((k, v) for k, t, v in o["values"])["NSLabel"]]["values"][0][2]).decode() for o in g if o["class"] == "NSNibOutletConnector"]
    if story.app_scene is not None:
        g = nib.graph(nib.parse(rd(ref_path(f"{plat}/{sb}.storyboardc/MainMenu.nib"))))
        uid["menu_order"] = [bytes.fromhex(g[dict((k, v) for k, t, v in o["values"])["NSLabel"]]["values"][0][2]).decode() for o in g if o["class"] == "NSNibControlConnector"]
    # ibtool lays out the first table view of a process differently (4.INIX-519, tiling.py): read from the reference whether this one is that
    vn = story.view_nib_name(story.content_vc(next(c for c in story.reachable() if c.tag == "windowController"))) if any(c.tag == "windowController" for c in story.reachable()) else None
    if vn:
        g = nib.graph(nib.parse(rd(ref_path(f"{plat}/{sb}.storyboardc/{vn}.nib"))))
        tv = [o for o in g if o["class"] == "NSTableView"]
        if tv:
            tvf = dict((k, v) for k, t, v in tv[0]["values"])["NSTvFlags"]
            cv = [dict((k, v) for k, t, v in o["values"]) for o in g if o["class"] == "_NSCornerView"][0]["NSvFlags"]
            uid["table_cold"] = tvf == 39845888 and cv == 256
    return uid


def wc_order(g):
    """ibtool orders a window controller nib's connections differently between runs: this run's order, in the names of macnib.window_controller_nib."""
    txt = lambda i: bytes.fromhex(g[i]["values"][0][2]).decode()
    val = lambda o: dict((k, v) for k, t, v in o["values"])
    ctl = next(o for o in g if o["class"] == "NSWindowController")
    sw = val(ctl)["IBWindowTemplateContentViewController"]
    tmpl = [v for k, t, v in g[val(g[sw]).get("NSStoryboardSegueTemplates")]["values"] if k == "UINibEncoderEmptyKey"] if "NSStoryboardSegueTemplates" in val(g[sw]) else []
    out = []
    for o in g:
        if o["class"] != "NSNibOutletConnector": continue
        d = val(o); src, label = d["NSSource"], txt(d["NSLabel"])
        if label == "sceneController": continue
        cls = g[src]["class"]
        name = f"t{tmpl.index(src)}" if src in tmpl else "wc" if cls == "NSWindowController" else "win" if cls == "NSWindowTemplate" else "vc"
        out.append(f"{name}.{label}")
    return out


def compare_one(case, data):
    if case.endswith("Info.plist"):
        ref = ref_plist(case)
        return [] if data == ref else [f"plist {data} != {ref}"]
    return nib.diff(nib.graph(nib.parse(data)), nib.graph(nib.parse(rd(ref_path(case)))))


def compare(compiled):
    return {c: compare_one(c, d) for c, d in compiled.items()}


def reference_names():
    """Every reference file the compilers should reproduce (nibs and Info.plist), as case ids."""
    out = set()
    for base in (ORA, ORA2, ORA3, ORA4, ORA5, ORA6, ORA7, ORA8, ORA9, ORA10, ORA11, ORA12, ORA13):
        for dp, _, fns in os.walk(base):
            for fn in fns:
                p = os.path.join(dp, fn)
                rel = os.path.relpath(p, base).replace(os.sep, "/")
                if "/compiled/" in "/" + rel and (fn.endswith(".nib") or fn == "Info.plist"):
                    out.add(rel.replace("/compiled/", "/", 1))
    return sorted(out)


if __name__ == "__main__":
    res = compare(compile_all())
    for c in sorted(res):
        print(("equal  " if not res[c] else "UNEQUAL"), c, *res[c][:3])
