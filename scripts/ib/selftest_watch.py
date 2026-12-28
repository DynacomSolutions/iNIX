#!/usr/bin/env python3
"""mo-hmukin: offline self-test of the Xcode 27.0 WatchKit compiler (watchsb.py). Needs no Apple file.

Compares the SHA-256 digests of what watchsb.py writes for every document of examples/ib-fixtures/watch-hmukin with watch_record.json (digests of what Xcode
27.0's ibtool wrote for them, make_watch_record.py). Keys that share a hash bucket come in an order that ibtool does not repeat, so a document whose `controllers`
keys collide is compared with the order in the record ('equal-order', as watchsb.compare does).

Checks that the comparison can fail (one changed byte, one changed attribute), that every shape that was not measured is refused with the element and
attribute named, that Xcode 26.0 still refuses the new shapes, and that the documents ibtool refuses are refused here.
Run: python3 -I scripts/ib/selftest_watch.py   (exit 0 and the last line `OK` when everything holds)."""
import hashlib, json, os, sys

os.environ["INIX_IB_XCODE"] = "27"  # before watchsb is imported: it reads the variable once, as xib2nib.py does
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import watchsb

FX = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "watch-hmukin")
RECORD = os.path.join(HERE, "watch_record.json")
MODULE = "IBFixtures"
# Documents that ibtool 27.0 compiles and that watchsb.py still refuses, with the reason. Every other fixture must be byte-equal. Listed so that a new gap is a failure.
KNOWN_GAPS = {}
fails = []


def digests(files): return {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}


def compare(text, rec):
    """'equal', 'equal-order', 'refused' (ibtool refused too), 'gap: why' (only we refuse) or 'WRONG: what'."""
    try: ours, err = watchsb.compile_storyboard(text, MODULE), None
    except ValueError as e: ours, err = None, str(e)
    if rec.get("refused"): return "WRONG: written where ibtool refuses" if ours is not None else "refused"
    if err: return "gap: " + err
    if digests(ours) == rec["files"]: return "equal"
    if "order" in rec:
        try:
            if digests(watchsb.compile_storyboard(text, MODULE, rec["order"])) == rec["files"]: return "equal-order"
        except ValueError as e: return f"WRONG: the run's order refused: {e}"
    return "WRONG: digests differ"


def check(ok, what):
    if not ok: fails.append(what); print("FAIL", what)


def refuses(text, *words):
    try: watchsb.compile_storyboard(text, MODULE)
    except ValueError as e: return all(w in str(e) for w in words)
    return False


def fixture(name):
    return open(os.path.join(FX, name + ".storyboard"), encoding="utf-8").read()


def main():
    rec = json.load(open(RECORD))
    docs = rec["docs"]
    tally = {}
    for name, r in sorted(docs.items()):
        res = compare(fixture(name), r)
        kind = res.split(":")[0]
        tally[kind] = tally.get(kind, 0) + 1
        if kind == "WRONG": check(False, f"{name}: {res}")
        elif kind == "gap": check(name in KNOWN_GAPS, f"{name}: refused by us but not by ibtool, not in KNOWN_GAPS: {res}")
        elif name in KNOWN_GAPS: check(False, f"{name} is in KNOWN_GAPS but no longer a gap")
    print("fixtures:", ", ".join(f"{v} {k}" for k, v in sorted(tally.items())))
    check(tally.get("equal", 0) + tally.get("equal-order", 0) >= 500, "fewer than 500 byte-equal fixtures")
    check(set(os.path.splitext(f)[0] for f in os.listdir(FX)) == set(docs), "the fixture folder and the record list different documents")

    # the comparison can fail: one changed byte, one changed attribute
    name = "group-spacing"
    text, r = fixture(name), docs[name]
    ours = watchsb.compile_storyboard(text, MODULE)
    check(digests(ours) == r["files"], f"{name} is not equal before the change")
    broken = dict(ours); b = bytearray(broken["Interface.plist"]); b[20] ^= 1; broken["Interface.plist"] = bytes(b)
    check(digests(broken) != r["files"], "one changed byte was not noticed")
    changed = text.replace('spacing="5"', 'spacing="6"', 1)
    check(changed != text and digests(watchsb.compile_storyboard(changed, MODULE)) != r["files"], "one changed attribute was not noticed")
    check(compare(changed, r).startswith("WRONG"), "compare did not report a changed attribute as WRONG")
    check(compare(text, {"refused": True}).startswith("WRONG"), "compare did not report a document written where ibtool refuses")

    # what is not measured is refused, with the element and the attribute in the message
    base = fixture("label-base")
    cases = [
        ("a colour space other than the calibrated ones", base.replace('<label alignment="left" text="T" id="e1"/>', '<label alignment="left" text="T" id="e1"><color key="textColor" red="1" green="0" blue="0" alpha="1" colorSpace="custom" customColorSpace="sRGB"/></label>'), ("color", "customColorSpace")),
        ("a deviceRGB colour", base.replace('<label alignment="left" text="T" id="e1"/>', '<label alignment="left" text="T" id="e1"><color key="textColor" red="1" green="0" blue="0" alpha="1" colorSpace="deviceRGB"/></label>'), ("colour space",)),
        ("a system colour", base.replace('<label alignment="left" text="T" id="e1"/>', '<label alignment="left" text="T" id="e1"><color key="textColor" systemColor="labelColor"/></label>'), ("color", "systemColor")),
        ("an unknown label attribute", base.replace('<label alignment="left"', '<label bogus="1" alignment="left"'), ("label", "bogus")),
        ("an unknown element", base.replace('<label alignment="left" text="T" id="e1"/>', '<carousel alignment="left" id="e1"/>'), ("carousel",)),
        ("a bad number", base.replace('<label alignment="left"', '<label width="wide" alignment="left"'), ("label", "width")),
        ("a negative width", base.replace('<label alignment="left"', '<label width="-1" alignment="left"'), ("width",)),
        ("a content mode that was not measured", fixture("group-base").replace('<group alignment="left"', '<group contentMode="redraw" alignment="left"'), ("group", "contentMode")),
        ("an alignment that does not exist", base.replace('alignment="left"', 'alignment="middle"'), ("alignment",)),
        ("a font type that was not measured", fixture("label-fonts").replace('type="boldSystem"', 'type="bogus"', 1), ("font",)),
        ("a text style that was not measured", fixture("label-styles").replace("UICTFontTextStyleBody", "UICTFontTextStyleBogus", 1), ("style",)),
        ("a menu icon that does not exist", fixture("menu-icon-add").replace('icon="add"', 'icon="bogus"'), ("icon",)),
        ("a segue from a label", fixture("refuse-segue-from-label"), ("label", "segue")),
        ("a document that ibtool refuses: duplicate id", fixture("refuse-duplicate-id"), ("id",)),
        ("a document that ibtool refuses: nested table", fixture("refuse-nested-table"), ("able",)),
        ("a document that ibtool refuses: button in a static notification", fixture("refuse-button-in-static-notification"), ("Buttons",)),
        ("a notification without the alert outlet (ibtool refuses)", fixture("refuse-notify-no-outlet"), ("notificationAlertLabel",)),
        ("a notification without a category (ibtool refuses)", fixture("refuse-notify-no-category"), ("arrayByAddingObject:", "cannot be nil")),
        ("two outlets on one item (ibtool refuses)", fixture("refuse-same-outlet-twice"), ("outlet",)),
        ("a document that is not XML", "<document", ("XML",)),
        ("a storyboard of another platform", base.replace("com.apple.InterfaceBuilder.WatchKit.Storyboard", "com.apple.InterfaceBuilder3.CocoaTouch.Storyboard"), ("WatchKit",)),
        ("a device-size variation", base.replace('<label alignment="left" text="T" id="e1"/>', '<label alignment="left" text="T" id="e1"><variation key="device=watch42mm" text="U"/></label>'), ("variation",)),
        ("an unknown document child", base.replace("    <scenes>", "    <mystery/>\n    <scenes>", 1), ("mystery",)),
        ("a table row with a segue and a group attribute that was not fitted", fixture("table-row-segue").replace('<group key="rootItem" width="1"', '<group key="rootItem" width="1" spacing="2" radius="3"'), ("table row",)),
    ]
    for what, text, words in cases: check(refuses(text, *words), f"not refused with {words}: {what}")

    # Xcode 26.0 keeps its measured shapes and refuses every new one
    watchsb.XCODE27 = False
    try:
        for n in ("group-spacing", "table-row", "menu-icon-add", "switch-base", "slider-base", "label-fonts"):
            check(refuses(fixture(n), "WatchKit"), f"{n}: Xcode 26.0 did not refuse a shape that was measured on 27.0 only")
    finally:
        watchsb.XCODE27 = True
    print("OK" if not fails else f"{len(fails)} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
