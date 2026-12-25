#!/usr/bin/env python3
"""Compile every fixture on Linux and compare each file with the one that ibtool wrote (4.INIX-115; by digest since mo-hmukin).

compile_all() -> {case id: bytes | InfoPlist}; compare(compiled) -> {case id: [difference lines]} (empty list = equal).
A case id is a document, '<platform>/<name>.nib', or a file of one, '<platform>/<name>.storyboardc/<file>'. Used by selftest.py, matrix.py and
make_evidence_115.py, so the capability matrix cannot claim more than the comparison shows.

ibtool's own files are not in this repository. oracle_record.json.gz holds a digest of each one, made by make_oracle_record.py from the runs named in
docs/research/artifacts/*/run-id.txt. The compilers never read it. INIX_IB_XCODE=27 compares with the Xcode 27.0 runs, otherwise the Xcode 26.0 ones are used."""
import gzip, hashlib, json, os, plistlib, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import nibarchive as nib, xib2nib, macnib
FX = os.path.join(HERE, "..", "..", "examples/ib-fixtures")
RECORD = os.path.join(HERE, "oracle_record.json.gz")
LANE = "27" if os.environ.get("INIX_IB_XCODE") == "27" else "26"
UUID = re.compile(rb"[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}")

# 4.INIX-623: AppKit storyboards of other folders at eleven deployment targets (platform macos623-<target>): document -> its folder
SRC623 = {"CollectionMenu": "macos618b", **{n: "macos623" for n in ("ShowThree", "ShowFour", "Menus")},
          **{n[:-11]: d for d in ("macos618", "macos618e") for n in sorted(os.listdir(os.path.join(FX, d))) if n.endswith(".storyboard")},
          **{n: "macos" for n in ("Solved", "Controls", "KeyTable01", "KeyTable02", "KeyTable03", "TableViewA", "TableViewB") + tuple(f"TableViewS{i:02d}" for i in range(1, 10))}}
TARGETS623 = ("14.0", "15.0", "15.4", "15.6", "16.0", "20.0", "25.0", "25.9", "26.0", "26.1", "27.0")
# the deployment target of each platform folder's run; macos623-<target> and macos625-<target> name theirs. None: compiled without one (4.INIX-115's shapes)
MAC_TARGET = {"macos": None, "macos551": "12.0", "macos618": "12.0", "macos618b": "11.0", "macos618c": "14.0", "macos618d": "26.0", "macos618e": "12.0", "macos626": "12.0"}
# the same for the UIKit folders: ibtool gives a document without a <device> a root view of 600 x 600 below 17.0 (mo-hmukin)
UIKIT_TARGET = {"ios": "17.0", "tvos": "17.0", "capacitor": "14.0", "ios551": "15.0", "tvos551": "15.0", "ios570": "15.0", "ios608": "18.0"}
# ibtool reports an error for these fixtures and writes nothing (the logs of 4.INIX-462 and 4.INIX-626), so the compiler must refuse them
NO_OUTPUT = {"26": ("ios/FontsColors2Probe01.storyboard", "macos626/FUserFixed.storyboard"), "27": ("macos626/FUserFixed.storyboard",)}[LANE]
# Files whose graph equals the reference but whose bytes do not: the order of an NSSet is a hash of object addresses (4.INIX-476).
UNEQUAL_BYTES = ("ios/SizeClasses.storyboardc/WCL-ab-view-WCL-vw.nib",)
WIN_VIEW = "macos/Window.storyboardc/WIN-01-vc-view-WIN-01-vw.nib"
# Fixture folders with a record and a self-test of their own: selftest_watch.py, selftest_archive.py, selftest_uikit.py and the three of AppKit, selftest_mac*.py
OWN_RECORD = ("watch", "archive", "uikit27", "mac-")
REFUSED = {}  # filled by compile_all: document -> the compiler's refusal
_RECORD = None


def rd(p):
    with open(p, "rb") as fh: return fh.read()


def rt(p):
    with open(p, encoding="utf-8") as fh: return fh.read()


def record(lane=None):
    """The record of one Xcode ("26" or "27"; default INIX_IB_XCODE's): documents, choices, graphs and watch (make_oracle_record.py)."""
    global _RECORD
    if _RECORD is None:
        with gzip.open(RECORD, "rb") as fh: _RECORD = json.loads(fh.read().decode("utf-8"))
    return _RECORD["lanes"][lane or LANE]


def digests(files):
    """{file name: digest} of one document's files. ibtool draws new UUIDs at every run, so each one counts as the number of its first appearance in the document."""
    seen = {}; number = lambda m: b"%036d" % seen.setdefault(m.group(0), len(seen))
    return {n: hashlib.sha256(UUID.sub(number, files[n])).hexdigest()[:32] for n in sorted(files)}


def graph_digest(data):
    """A digest of a nib's object graph, which leaves the order of a set out (nibarchive.graph)."""
    return hashlib.sha256(json.dumps(nib.graph(nib.parse(data))).encode()).hexdigest()[:32]


def split(case):
    """A case id -> its document and the file's name in it ('' for a .nib document)."""
    doc, sb, name = case.partition(".storyboardc/")
    return (doc + ".storyboardc", name) if sb else (case, "")


def source(doc):
    """The fixture of a document: 'macos623-15.0/AppBare.storyboardc' -> .../macos618/AppBare.storyboard."""
    plat, name = doc.split("/", 1); base, ext = os.path.splitext(name)
    return os.path.join(FX, SRC623[base] if plat.startswith("macos623-") else plat.split("-")[0], base + (".storyboard" if ext == ".storyboardc" else ".xib"))


def fixtures():
    """Every UIKit and AppKit fixture as '<folder>/<file>' (the WatchKit ones are watchsb.compare's, the old archives are selftest_archive.py's)."""
    return sorted(f"{d}/{n}" for d in os.listdir(FX) if not d.startswith(OWN_RECORD) and os.path.isdir(os.path.join(FX, d)) for n in os.listdir(os.path.join(FX, d)) if n.endswith((".storyboard", ".xib")))


def not_covered():
    """The fixtures that this Xcode's record does not show as compiled: '<folder>/<file>' -> the compiler's refusal, or None when it writes something."""
    seen = {os.path.normpath(source(d)) for d in record()["documents"]}; out = {}
    for f in fixtures():
        if os.path.normpath(os.path.join(FX, f)) in seen: continue
        try: compile_one(f.replace(".storyboard", ".storyboardc").replace(".xib", ".nib"), rt(os.path.join(FX, f))); out[f] = None
        except (ValueError, KeyError, AttributeError) as e: out[f] = f"{type(e).__name__}: {e}"
    return out


def compile_one(doc, xml):
    """{file name: bytes | InfoPlist} of one document, for a macOS storyboard with the choices of the recorded run."""
    plat = doc.split("/")[0]
    if not plat.startswith("macos"): return xib2nib.compile_storyboard(xml, UIKIT_TARGET[plat]) if doc.endswith("c") else xib2nib.xib_files(xml, UIKIT_TARGET[plat])
    if not doc.endswith("c"): return {"": macnib.compile_xib(xml)[0]}
    target = plat.split("-")[1] if "-" in plat else MAC_TARGET[plat]
    return macnib.compile_storyboard(xml, {**record()["choices"].get(doc, {}), "minimum_target": target})


def compile_all(text=None, targets623=True, only=None):
    """Compile every recorded document; `text(path)` may substitute modified XML (negative tests); targets623=False skips the deployment target copies;
    only: one document. A document that the compiler refuses goes to REFUSED, with the exceptions that the ibtool stand-in turns into a refusal."""
    out = {}; REFUSED.clear()
    for doc in [only] if only else record()["documents"]:
        if doc.startswith("macos623-") and not targets623: continue
        try: files = compile_one(doc, (text or rt)(source(doc)))
        except (ValueError, KeyError, AttributeError) as e: REFUSED[doc] = f"{type(e).__name__}: {e}"; continue
        out.update({f"{doc}/{n}" if n else doc: data for n, data in files.items()})
    return out


def plain(data):
    return data.binary() if hasattr(data, "binary") else data


def compare(compiled, sets=False):
    """Each compiled case against ibtool's digest of it, and each case that a compiled document lacks. sets=True: the order in a set counts too (UNEQUAL_BYTES)."""
    docs, out = {}, {}
    for case, data in compiled.items():
        doc, name = split(case); docs.setdefault(doc, {})[name] = plain(data)
    for doc, files in docs.items():
        want, got = record()["documents"].get(doc, {}), digests(files)
        for name in sorted({*want, *got}):
            case = f"{doc}/{name}" if name else doc; ref = None if sets else record()["graphs"].get(case)
            equal = name in got and (got[name] == want.get(name) or ref is not None and graph_digest(files[name]) == ref)
            out[case] = [] if equal else [f"digest {got.get(name, 'none')}, ibtool's {want.get(name, 'none')}"]
    return out


def reference_names():
    """Every file that ibtool wrote for the recorded documents, as case ids."""
    return sorted(f"{doc}/{n}" if n else doc for doc, files in record()["documents"].items() for n in files)


# ---- what one run of ibtool does not repeat, read from its files (make_oracle_record.py, selftest_746.py) ------------------------------
_text = lambda g, i: bytes.fromhex(g[i]["values"][0][2]).decode()
_val = lambda o: {k: v for k, t, v in o["values"]}


def wc_order(g):
    """The order of a window controller nib's connections, in the names of macnib.window_controller_nib."""
    val, text = _val, _text
    sw = val(next(o for o in g if o["class"] == "NSWindowController"))["IBWindowTemplateContentViewController"]
    tmpl = [v for k, t, v in g[val(g[sw])["NSStoryboardSegueTemplates"]]["values"] if k == "UINibEncoderEmptyKey"] if "NSStoryboardSegueTemplates" in val(g[sw]) else []
    out = []
    for o in g:
        if o["class"] != "NSNibOutletConnector" or text(g, val(o)["NSLabel"]) == "sceneController": continue
        src = val(o)["NSSource"]; cls = g[src]["class"]
        out.append((f"t{tmpl.index(src)}" if src in tmpl else "wc" if cls == "NSWindowController" else "win" if cls == "NSWindowTemplate" else "vc") + "." + text(g, val(o)["NSLabel"]))
    return out


def run_choices(xml, read):
    """What a run chose for a macOS storyboard, as options of macnib.compile_storyboard: the order of a nib's connections (4.INIX-642) and whether its table view
    was the first one of an ibtoold process, which is laid out differently (4.INIX-519, tiling.py). read: file name -> the bytes that the run wrote."""
    val, text = _val, _text
    story = macnib.Storyboard(xml); out = {"view_order": {}, "perform_order": {}}
    graph = lambda name: nib.graph(nib.parse(read(name + ".nib")))
    for c in story.reachable():
        vc = c
        if c.tag == "windowController":
            vc = story.content_vc(c); g = graph(story.nib_name(c))
            labels = [text(g, val(o)["NSLabel"]) for o in g if o["class"] == "NSNibOutletConnector" and val(o).get("NSLabel")]
            out["swapper_last"], out["wc_order"] = labels[3] == "storyboard", wc_order(g)
        g = graph(story.view_nib_name(vc)); i = vc.get("id")
        out["view_order"][i] = [text(g, val(o)["NSLabel"]) for o in g if o["class"] == "NSNibOutletConnector"]
        out["perform_order"][i] = [int(text(g, val(g[val(o)["NSDestination"]])["NSExternalObjectPlaceholderIdentifier"]).rsplit("-", 1)[1])
                                   for o in g if o["class"] == "NSNibControlConnector" and text(g, val(o)["NSLabel"]) == "perform:"]
        if c.tag == "windowController" and "table_cold" not in out:
            tables = [val(o) for o in g if o["class"] == "NSTableView"]
            out["table_cold"] = bool(tables) and tables[0]["NSTvFlags"] == 39845888 and next(val(o) for o in g if o["class"] == "_NSCornerView")["NSvFlags"] == 256
    if story.app_scene is not None: out["menu_order"] = [text(g, val(o)["NSLabel"]) for g in [graph("MainMenu")] for o in g if o["class"] == "NSNibControlConnector"]
    out = {k: {i: x for i, x in v.items() if x} if isinstance(v, dict) else v for k, v in out.items()}
    return {k: v for k, v in out.items() if v}


def run_uuids(xml, read):
    """The UUIDs that a run drew for a macOS storyboard: nib name -> UUID (Info.plist), 'vc:<id>' -> that of a window's content view controller."""
    story = macnib.Storyboard(xml); out = dict(plistlib.loads(read("Info.plist")).get("NSViewControllerIdentifiersToUUIDs", {}))
    for c in story.reachable():
        if c.tag != "windowController": continue
        g = nib.graph(nib.parse(read(story.nib_name(c) + ".nib")))
        for o in g:
            if o["class"] in ("NSClassSwapper", "NSViewController"): out["vc:" + story.content_vc(c).get("id")] = _text(g, _val(o)["uniqueIdentifierForStoryboardCompilation"])
    return out


if __name__ == "__main__":
    res = compare(compile_all())
    for c in sorted(res): print("equal  " if not res[c] else "UNEQUAL", c, *res[c][:3])
    for d, why in REFUSED.items(): print("REFUSED", d, why)
    rest = not_covered(); ok = sorted(rest) == sorted(NO_OUTPUT) and all(rest.values())
    for d, why in rest.items(): print("refused, as ibtool does" if why and d in NO_OUTPUT else "NO RECORD", d, why)
    sys.exit(1 if REFUSED or any(res.values()) or not ok else 0)
