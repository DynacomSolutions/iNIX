#!/usr/bin/env python3
"""mo-hmukin: offline self-test of the UIKit compiler (xib2nib.py) as Xcode 27.0: storyboards and XIBs for iOS, tvOS and visionOS. Needs no Apple file.

1. Compiles every document of examples/ib-fixtures/uikit27 with the arguments of every run in uikit_record.json.gz (make_uikit_record.py) and compares the
   digest of each file with the one of the file that ibtool 27.0 wrote. ibtool marks the texts of the documents in Base.lproj as translatable. A nib with a set of two or more objects may differ in the order of the set only, and
   a few nibs have two digests, because ibtool writes them in two ways.
2. Every document that ibtool refuses is refused here, with a ValueError.
3. Nothing is dropped without a word: an unknown attribute and an unknown child are added to one element of every kind (tag and key) in the fixtures, and the
   compiler must refuse each with the name in the message.
4. The comparison can fail: a changed byte, attribute, constant or order of constraints and a missing file are all noticed.
Run: python3 -I scripts/ib/selftest_uikit.py [JOBS]   (exit 0 and the last line `OK` when everything holds)"""
import collections, gzip, hashlib, json, multiprocessing, os, sys, time

os.environ["INIX_IB_XCODE"] = "27"  # before xib2nib is imported: it reads the variable once
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import xml.etree.ElementTree as ET
import ibcompare as ic, xib2nib

FX = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "uikit27")
RECORD = os.path.join(HERE, "uikit_record.json.gz")
# Elements that say how Interface Builder shows a document. ibtool archives nothing of them, whatever they hold.
OUTLINE = {"capability", "dependencies", "deployment", "image", "plugIn", "resources", "systemColor"}
# Views of a table view cell that ibtool leaves out of the nib.
LEFT_OUT = {"accessoryView", "editingAccessoryView", "backgroundView", "selectedBackgroundView", "multipleSelectionBackgroundView"}
CLASSES = """activityIndicatorView arView arscnView arskView barButtonItem button clLocationButton collectionReusableView collectionView collectionViewCell collectionViewController colorWell containerView control customObject datePicker glkView
hostingController imageView label mapView mtkView navigationBar navigationController navigationItem pageControl pageViewController panGestureRecognizer pasteControl pickerView pinchGestureRecognizer pongPressGestureRecognizer progressView
rotationGestureRecognizer sceneKitView screenEdgePanGestureRecognizer scrollView searchBar segmentedControl skView slider splitViewController stackView stepper swipeGestureRecognizer switch tabBar tabBarController tabBarItem tableView tableViewCell
tableViewController tapGestureRecognizer textField textView toolbar view viewController viewControllerPlaceholder visualEffectView webView window wkWebView""".split()
fails = []


def check(ok, what):
    if not ok: fails.append(what); print("FAIL", what)


def fixture(name):
    return ic.rt(os.path.join(FX, name))


def compiled(name, text, run):
    """{file: bytes} of one run. A date picker for the systems before iOS 14 holds the time of the run, which counts as 0 here and in the record."""
    xib2nib.MODULE[0] = "IBFixtures"; xib2nib.VISION[0] = run.get("platform") == "xros"; xib2nib.TARGET[0] = None if xib2nib.VISION[0] else run.get("target"); xib2nib.clock = lambda: 0.0
    xib2nib.USED[0] = run.get("tv_colours", False); xib2nib.BASE[0] = name.startswith("Base.lproj/")
    got = xib2nib.compile_storyboard(text) if name.endswith(".storyboard") else xib2nib.xib_files(text)
    return {n: ic.plain(b) for n, b in got.items()}


def digests(files): return {n: hashlib.sha256(b).hexdigest()[:32] for n, b in files.items()}


def compare(files, run):
    """'equal', 'equal but for the order of a set' or 'WRONG: what'."""
    got = digests(files); also = run.get("also", {}); want = {n: got[n] if n in got and got[n] in also.get(n, ()) else d for n, d in run["files"].items()}
    if got == want: return "equal"
    if set(got) != set(want): return f"WRONG: files {sorted(set(got) ^ set(want))[:4]} on one side only"
    bad = [n for n in want if got[n] != want[n] and not (n in run.get("graphs", {}) and ic.graph_digest(files[n]) == run["graphs"][n])]
    return "WRONG: " + ", ".join(bad[:4]) if bad else "equal but for the order of a set"


def one(item):
    case, run = item; name = case.split("@")[0]
    try: files = compiled(name, fixture(name), run)
    except ValueError as e: return case, "refused" if run.get("refused") else f"WRONG: refused: {e}"
    except Exception as e: return case, f"WRONG: {type(e).__name__}: {e}"
    return case, "WRONG: written where ibtool refuses" if run.get("refused") else compare(files, run)


def unknown(item):
    """What the compiler says when one element of a document has an unknown attribute or an unknown child."""
    name, i, child = item; root = ET.fromstring(fixture(name)); e = list(root.iter())[i]
    if child: ET.SubElement(e, "bogusThing")
    else: e.set("bogusThing", "1")
    try: compiled(name, ET.tostring(root, encoding="unicode"), {"target": "17.0"})
    except ValueError as x: return (e.tag, e.get("key")), child, str(x)
    return (e.tag, e.get("key")), child, None


def kinds(runs):
    """One element of every kind (tag and key), from the smallest document that has it."""
    out = {}
    for name in sorted({c.split("@")[0] for c, r in runs.items() if not r.get("refused")}, key=lambda n: (os.path.getsize(os.path.join(FX, n)), n)):
        for i, e in enumerate(ET.fromstring(fixture(name)).iter()): out.setdefault((e.tag, e.get("key")), (name, i))
    return out


def noticed(runs):
    """The comparison can fail."""
    name = "constraint-guide-tie-same.storyboard" if "constraint-guide-tie-same.storyboard" in runs else next(c for c in sorted(runs) if c.startswith("constraint-") and "@" not in c)
    run, text = runs[name], fixture(name); files = compiled(name, text, run); nib_ = next(n for n in sorted(files) if n.endswith(".nib")); old = files[nib_]
    check(compare(files, run) == "equal", f"{name} is not equal before the changes")
    check(compare({**files, nib_: old[:60] + bytes([old[60] ^ 1]) + old[61:]}, run).startswith("WRONG"), "a changed byte was not noticed")
    check(compare({n: b for n, b in files.items() if n != nib_}, run).startswith("WRONG"), "a missing file was not noticed")
    for what, change in (("frame", lambda r: r.find(".//subviews/*/rect").set("x", "21.5")), ("constraint", lambda r: r.find(".//constraint").set("constant", "77")),
                         ("priority", lambda r: r.find(".//constraint").set("priority", "321")), ("content mode", lambda r: r.find(".//subviews/*").set("contentMode", "bottomRight"))):
        root = ET.fromstring(text); change(root); check(compare(compiled(name, ET.tostring(root, encoding="unicode"), run), run).startswith("WRONG"), f"a changed {what} was not noticed")
    for bad in ("../../other/Victim", "/tmp/Victim", "..", "a\\b"):
        root = ET.fromstring(text); root.find(".//viewController").set("storyboardIdentifier", bad)
        try: compiled(name, ET.tostring(root, encoding="unicode"), run); check(False, f"unsafe storyboardIdentifier {bad!r} was not refused")
        except ValueError: pass
    for bad in ("../../Victim.nib", "/tmp/Victim.nib", "a/../../Victim.nib"):
        try: xib2nib.write_storyboardc({bad: b"x"}, "/tmp/inix-unused-out"); check(False, f"unsafe output path {bad!r} was not refused")
        except ValueError: pass


def main(jobs):
    t0 = time.time()
    with gzip.open(RECORD, "rb") as f: runs = json.loads(f.read().decode())["runs"]
    found = kinds(runs)
    with multiprocessing.Pool(jobs) as pool:
        res = pool.map(one, sorted(runs.items()), chunksize=4)
        odd = pool.map(unknown, [(n, i, c) for n, i in found.values() for c in (False, True)], chunksize=4)
    tally = collections.Counter(r.split(":")[0] for _, r in res); print("runs:", ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
    for case, r in res:
        if r.startswith("WRONG"): check(False, f"{case}: {r}")
    platform = collections.Counter("visionOS" if r.get("platform") == "xros" else "tvOS" if "AppleTV" in fixture(c.split("@")[0])[:700] else "iOS" for c, r in runs.items()); print("platforms:", dict(platform))
    here = {os.path.relpath(os.path.join(d, n), FX).replace(os.sep, "/") for d, _, names in os.walk(FX) for n in names}
    check(here == {c.split("@")[0] for c in runs}, "the fixture folder and the record list different documents")
    check(all(platform[p] >= n for p, n in (("iOS", 300), ("tvOS", 80), ("visionOS", 11))), "too few runs of one platform")
    tags = {t for t, _ in found}; check(not set(CLASSES) - tags, f"no fixture has {sorted(set(CLASSES) - tags)}")
    named = 0
    for (tag, key), child, said in odd:
        if tag in OUTLINE or key in LEFT_OUT: continue
        ok = said is not None and ("bogusThing" in said or (tag, child) == ("paragraphStyle", True)); named += ok
        check(ok, f"an unknown {'child' if child else 'attribute'} of <{tag} key={key}>: {'dropped without a word' if said is None else said}")
    print(f"unknown attributes and children: {named} refused by name, {len(found)} kinds of elements")
    noticed(runs)
    print(f"{time.time() - t0:.0f}s"); print("OK" if not fails else f"{len(fails)} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else min(4, os.cpu_count() or 1)))
