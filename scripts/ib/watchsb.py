#!/usr/bin/env python3
"""WatchKit storyboards on Linux (4.INIX-618, 4.INIX-624): the Interface.plist and Interface-notification.plist that ibtool writes, byte for byte, or a
refusal with a reason.

Measured on Xcode 26.0 and 27.0 with examples/ib-fixtures/watch618 and watch624 (ib-oracle.yml, variants watch618 and watch624), against the Kingfisher and
Alamofire watchOS documents:
- `controllers` maps each controller's identifier, or controller-<id> without one, to {items, controllerClass}; items and class are left out when absent.
- `root` is the entry controller's key, or the array of keys along its nextPage segues when there are several pages.
- A dictionary ibtool fills in the compile step has a fixed key order for its fixed keys (cfplist.Dict(grown=True) with KEYS below).
- The order in which it fills `controllers` is not repeatable when keys share a hash bucket: eight runs each of a fresh ibtoold and of the daemon, in one job on
  one Mac, gave every permutation of Id03's colliding keys and sixteen orders in sixteen runs for Id32 (4.INIX-624). No rule over the document predicts it, so
  with no reference the writer fills `controllers` in page order, one of the layouts ibtool leaves; with the order read from a reference it writes that order
  when it is a layout linear probing can leave (cfplist.is_table_order), as oracle_eq.py's EQ-ORDER does for nib connections (4.INIX-642).
- The link step is repeatable: it reads `controllers` into a table of its final size and inserts the keys in that table's order into a growing one (link).
- A notification controller with a category and a notificationAlertLabel outlet goes to Interface-notification.plist, {categories: {category: {static:
  {items, controllerClass}, dynamic: {controllerClass}}}}, the alert label marked alert; Interface.plist leaves it and its dynamic interface out. Without
  the outlet ibtool reports an error, without a category it throws, so those are refused.
"""
import os, plistlib, sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfplist
from xib2nib import need

WATCH_TYPE = "com.apple.InterfaceBuilder.WatchKit.Storyboard"
WARNING = "WatchKit storyboards are deprecated in watchOS 7.0 and later. Please migrate to SwiftUI and the SwiftUI Lifecycle."
# the one insertion order that gives every dictionary order seen in watch618
KEYS = ("alert", "categories", "dynamic", "static", "action", "controllerClass", "controllers", "duration", "height", "root", "text", "title", "type", "contentMode", "fontScale", "property", "width", "alignment", "verticalAlignment", "items")
NOTIFY = "notificationController"


def is_watch(text):
    try: return ET.fromstring(text).get("type") == WATCH_TYPE
    except ET.ParseError: return False


def only(el, names):
    extra = sorted(set(el.attrib) - set(names))
    need(not extra, f"WatchKit <{el.tag}> attribute {extra} has no reference output")


def dct(pairs):
    """A dictionary with the fixed keys, filled in the measured order."""
    return cfplist.Dict(sorted(pairs, key=lambda kv: KEYS.index(kv[0])), True)


def length(v):
    """A WatchKit width or height: a fraction of the container up to 1, otherwise points; written as a real either way."""
    return float(v)


def item(el, outlets, alert=None):
    t = el.tag
    i = el.get("id")
    if t == "imageView":
        only(el, ("width", "height", "alignment", "verticalAlignment", "contentMode", "id"))
        need(el.find("connections") is None and len(el) == 0, "a WatchKit image with children has no reference output")
        need(el.get("contentMode") in (None, "scaleAspectFit"), f"image content mode {el.get('contentMode')} has no reference output")
        out = [("type", "image"), ("duration", False)]
        if el.get("contentMode"): out.append(("contentMode", 1))
        for k in ("width", "height"):
            if el.get(k): out.append((k, length(el.get(k))))
        if i in outlets: out.append(("property", cfplist.Str(outlets[i])))
        if el.get("alignment", "left") != "left": out.append(("alignment", el.get("alignment")))
        if el.get("verticalAlignment", "top") != "top": out.append(("verticalAlignment", el.get("verticalAlignment")))
    elif t == "label":
        only(el, ("alignment", "text", "id"))
        need(el.get("alignment") == "left" and el.get("text") and len(el) == 0 and i not in outlets, "only a plain left-aligned WatchKit label was measured")
        out = [("type", "label"), ("text", cfplist.Str(el.get("text"))), ("fontScale", 1.0)]
        if i == alert: out.append(("alert", True))
    elif t == "button":
        only(el, ("width", "alignment", "title", "id"))
        acts = el.findall("connections/action")
        need(el.get("alignment") == "left" and len(acts) == 1 and len(el) == 1 and i not in outlets, "only a left-aligned WatchKit button with one action was measured")
        out = [("type", "button"), ("title", cfplist.Str(el.get("title"))), ("width", length(el.get("width"))), ("action", cfplist.Str(acts[0].get("selector")))]
    elif t == "group":
        only(el, ("width", "alignment", "id"))
        need(el.get("alignment") == "left" and [k.tag for k in el] == ["items"] and i not in outlets, "only a plain left-aligned WatchKit group was measured")
        out = [("type", "group"), ("width", length(el.get("width"))), ("items", [item(k, outlets) for k in el.find("items")])]
    else:
        need(False, f"WatchKit <{t}> has no reference output")
    return dct(out)


def controller_class(el, module):
    cls = el.get("customClass")
    if not cls: return None
    mod = el.get("customModule") or (module if el.get("customModuleProvider") == "target" else None)
    if el.get("customModuleProvider") == "target": need(module, "a target module is needed for customModuleProvider")
    return f"_TtC{len(mod)}{mod}{len(cls)}{cls}" if mod else cls


def laid(pairs, what, order):
    """A dictionary of `pairs` in their own order when no two keys share a home bucket; otherwise ibtool's order is not repeatable (see above): the pairs
    in `order` (keys read from a reference) when that is a layout of these keys, else in their own order."""
    names = [k.text for k, _ in pairs]
    size = cfplist.table_size(len(names))
    if len({cfplist.cf_hash(n) % size for n in names}) == len(names) or order is None: return cfplist.Dict(pairs, True)
    need(sorted(order) == sorted(names), f"the reference's {what} keys {sorted(order)} are not this document's {sorted(names)}")
    need(cfplist.is_table_order(order), f"the reference's {what} order {order} is not a layout of a hash table")
    by = dict((k.text, (k, v)) for k, v in pairs)
    return cfplist.Laid([by[n] for n in order])


def controller_items(el, alert=None):
    """A controller's items, its outlets (destination -> property) all on items."""
    outlets = {}
    for o in el.findall("connections/outlet"):
        need(o.get("destination") not in outlets, "two outlets on one item were not measured")
        outlets[o.get("destination")] = o.get("property")
    if alert: del outlets[alert]
    its = [item(k, outlets, alert) for k in el.find("items")] if el.find("items") is not None else []
    need(sorted(k.get("id") for k in el.iter() if k.get("id") in outlets) == sorted(outlets), "an outlet to something other than an item was not measured")
    return its


def notification(el, ctrls, module):
    """(category, {static, dynamic}) of a notification controller, and the id of its dynamic interface controller, if any."""
    only(el, ("id", "customClass", "customModule", "customModuleProvider"))
    kids = {k.tag for k in el} - {"items", "connections", "notificationCategory"}
    need(not kids, f"WatchKit notification controller children {sorted(kids)} have no reference output")
    cat = el.find("notificationCategory")
    need(cat is not None and cat.get("identifier"), "a notification controller without a category: ibtool throws (-[NSArray arrayByAddingObject:]: object cannot be nil)")
    only(cat, ("key", "identifier", "id"))
    need(not len(cat), "a notification category with children has no reference output")
    alert = [o.get("destination") for o in el.findall("connections/outlet") if o.get("property") == "notificationAlertLabel"]
    need(alert, "a static notification controller without a notificationAlertLabel outlet: ibtool reports an error")
    labels = {k.get("id") for k in el.findall("items/label")}
    need(len(alert) == 1 and alert[0] in labels, "a notificationAlertLabel outlet to something other than one label was not measured")
    body = [("items", controller_items(el, alert[0]))]
    cls = controller_class(el, module)
    if cls: body.append(("controllerClass", cfplist.Str(cls)))
    entry = [("static", dct(body))]
    segs = el.findall("connections/segue")
    need(all(s.get("relationship") == "dynamicNotificationInterface" for s in segs) and len(segs) <= 1, "only a dynamicNotificationInterface segue was measured on a notification controller")
    dyn = segs[0].get("destination") if segs else None
    if dyn:
        d = ctrls.get(dyn)
        need(d is not None and d.tag == "controller" and not d.get("identifier") and not len(d), "only a plain dynamic notification interface controller was measured")
        cls = controller_class(d, module)
        need(cls, "a dynamic notification interface without a class was not measured")
        entry.append(("dynamic", dct([("controllerClass", cfplist.Str(cls))])))
    return cat.get("identifier"), dct(entry), dyn


def compile_storyboard(text, module, order=None):
    """{file name in Interface.storyboardc: bytes}. order: the `controllers` keys in a reference's order, for keys that share a hash bucket."""
    root = ET.fromstring(text)
    need(root.get("type") == WATCH_TYPE, "not a WatchKit storyboard")
    ctrls, notes = {}, []
    for sc in root.findall("scenes/scene"):
        for el in sc.findall("objects/*"):
            need(el.tag in ("controller", "hostingController", NOTIFY), f"WatchKit <{el.tag}> has no reference output")
            if el.tag == NOTIFY:
                notes.append(el); continue
            only(el, ("identifier", "id", "customClass", "customModule", "customModuleProvider"))
            need(el.tag == "controller" or not len(el), "a hosting controller with children has no reference output")
            ctrls[el.get("id")] = el
    cats, dyns = [], set()
    for el in notes:
        name, entry, dyn = notification(el, ctrls, module)
        need(name not in [c.text for c, _ in cats], f"two notification controllers for category {name} were not measured")
        cats.append((cfplist.Str(name), entry))
        if dyn: dyns.add(dyn)
    if cats:
        size = cfplist.table_size(len(cats))
        need(len({cfplist.cf_hash(c.text) % size for c, _ in cats}) == len(cats), "notification categories that share a hash bucket were not measured")
    entry = root.get("initialViewController")
    need(entry in ctrls and entry not in dyns, "the entry point is not a controller")
    key = lambda el: el.get("identifier") or f"controller-{el.get('id')}"
    page, seen = entry, []
    while page:
        need(page not in seen, "a cycle of pages has no reference output")
        seen.append(page)
        next_pages = [s for s in ctrls[page].findall("connections/segue")]
        need(len(next_pages) <= 1 and all(s.get("relationship") == "nextPage" for s in next_pages), "only nextPage segues were measured")
        page = next_pages[0].get("destination") if next_pages else None
    need(sorted(seen) == sorted(set(ctrls) - dyns), "a controller outside the entry's chain of pages was not measured")
    names = [key(ctrls[c]) for c in seen]
    need(len(set(names)) == len(names), "two controllers with one identifier were not measured")
    pairs = []
    for c in seen:
        el = ctrls[c]
        kids = {k.tag for k in el} - {"items", "connections"}
        need(not kids, f"WatchKit controller children {sorted(kids)} have no reference output")
        body = []
        its = controller_items(el)
        if its: body.append(("items", its))
        cls = controller_class(el, module)
        if cls: body.append(("controllerClass", cfplist.Str(cls)))
        pairs.append((cfplist.Str(key(el)), dct(body)))
    # the root names are copies of the keys, not the key objects, except that an array of pages holds a document identifier's key itself (visible only for a
    # string too long to be a tagged pointer: NoId, FirstNoId, Empty and Hosting; IdLong, 4.INIX-624; one page with a long identifier was not measured)
    root_v = cfplist.Str(pairs[0][0].text) if len(pairs) == 1 else [k if ctrls[c].get("identifier") else cfplist.Str(k.text) for c, (k, _) in zip(seen, pairs)]
    out = {"Interface.plist": cfplist.write(dct([("controllers", laid(pairs, "controllers", order)), ("root", root_v)]))}
    if cats: out["Interface-notification.plist"] = cfplist.write(dct([("categories", cfplist.Dict(cats, True))]))
    return out


def compile_interface(text, module, order=None):
    """The bytes of Interface.storyboardc/Interface.plist."""
    return compile_storyboard(text, module, order)["Interface.plist"]


def controller_order(data):
    """The `controllers` keys of a compiled Interface.plist, in its order."""
    ctrls = [v for k, v in cfplist.read(data).items if k.text == "controllers"][0]
    return [k.text for k, _ in ctrls.items]


def link(data):
    """A compiled plist in the linked app: read back and written again, `controllers` read into a table of its final size and inserted from that."""
    d = cfplist.read(data)
    d.items = [(k, cfplist.Dict(cfplist.Dict(v.items, False).ordered(), True) if k.text == "controllers" else v) for k, v in d.items]
    return cfplist.write(d)


PARTIAL = plistlib.dumps({})


ORACLES = {"watch618": ("docs/research/artifacts/inix-618/oracle", "docs/research/artifacts/inix-618/oracle-xcode27"),
           "watch624": ("docs/research/artifacts/inix-624/oracle", "docs/research/artifacts/inix-624/oracle-xcode27")}
RUNS = ("docs/research/artifacts/inix-624/oracle", "docs/research/artifacts/inix-624/oracle-xcode27")


def check(text, compiled, linked):
    """One document against one ibtool run: 'equal', 'equal-order' (equal with the run's own order of keys that share a bucket), 'refused: why' when
    ibtool also wrote nothing, or 'WRONG: what'. compiled, linked: {file name: bytes} that the run wrote."""
    try: ours = compile_storyboard(text, "WatchExt")
    except ValueError as e:
        return f"refused: {e}" if not compiled else f"WRONG: refused ({e}) what ibtool compiles"
    if not compiled: return "WRONG: written where ibtool fails"
    bad = [f"link {f}" for f in sorted(compiled) if link(compiled[f]) != linked.get(f)]
    if ours == compiled: return "WRONG: " + ", ".join(bad) if bad else "equal"
    if set(ours) == set(compiled) and all(ours[f] == compiled[f] for f in ours if f != "Interface.plist"):
        try:
            if compile_storyboard(text, "WatchExt", controller_order(compiled["Interface.plist"])) == compiled: return "WRONG: " + ", ".join(bad) if bad else "equal-order"
        except ValueError as e: return f"WRONG: the run's order refused: {e}"
    return "WRONG: " + ", ".join(["compile"] + bad)


def rd(path, text=False):
    with open(path, encoding="utf-8") if text else open(path, "rb") as f: return f.read()


def files(d):
    import glob
    return {os.path.basename(f): rd(f) for f in glob.glob(os.path.join(d, "*.plist"))}


def compare(root=None):
    """Every watch618 and watch624 fixture against both Xcodes, compile and link: name -> 'equal', 'equal-order', 'refused: why' or 'WRONG: what' (the worst)."""
    import glob
    root = root or os.path.join(os.path.dirname(os.path.abspath(__file__)), "../..")
    out = {}
    for var, oracles in ORACLES.items():
        for f in sorted(glob.glob(os.path.join(root, "examples/ib-fixtures", var, "*.storyboard"))):
            n = os.path.basename(f)[:-len(".storyboard")]
            text = rd(f, True)
            sub = "docs/" if var == "watch624" else ""
            res = [check(text, files(os.path.join(root, o, var, sub + "compiled", n, "Interface.storyboardc")), files(os.path.join(root, o, var, sub + "linked", n))) for o in oracles]
            out[f"{var}/{n}"] = next((r for r in res if r.startswith("WRONG")), None) or next((r for r in res if r == "equal-order"), res[0])
    return out


def compare_runs(root=None):
    """The 4.INIX-624 repeat runs (every watch618 document with colliding keys, eight times fresh and eight through the daemon, on each Xcode) and the link
    probes (watch624-link, crafted key orders up to 40 keys, linked twice): name -> status as in check, or 'equal' / 'WRONG' for a link probe."""
    import glob
    root = root or os.path.join(os.path.dirname(os.path.abspath(__file__)), "../..")
    out = {}
    for o in RUNS:
        x = os.path.basename(o)
        for d in sorted(glob.glob(os.path.join(root, o, "watch624/repeat/compiled/*"))):
            run = os.path.basename(d)
            text = rd(os.path.join(root, "examples/ib-fixtures/watch618", run.rsplit("-", 2)[0] + ".storyboard"), True)
            out[f"{x}/repeat/{run}"] = check(text, files(os.path.join(d, "Interface.storyboardc")), files(os.path.join(root, o, "watch624/repeat/linked", run)))
        for d in sorted(glob.glob(os.path.join(root, o, "watch624/link/*"))):
            run = os.path.basename(d)
            src = rd(os.path.join(root, "examples/ib-fixtures/watch624-link", run.rsplit("-", 1)[0], "Interface.storyboardc/Interface.plist"))
            out[f"{x}/link/{run}"] = "equal" if link(src) == rd(os.path.join(d, "Interface.plist")) else "WRONG: link"
    return out


if __name__ == "__main__":
    import sys
    res, runs = compare(), compare_runs()
    for k, v in res.items(): print(f"{k:26} {v[:160]}")
    for k, v in runs.items():
        if v.startswith("WRONG"): print(f"{k:26} {v[:160]}")
    count = lambda r: ", ".join(f"{sum(v.split(':')[0] == s for v in r.values())} {s}" for s in ("equal", "equal-order", "refused", "WRONG"))
    print("watchsb cells:", count(res))
    print("watchsb runs:", count(runs))
    sys.exit(1 if any(v.startswith("WRONG") for v in list(res.values()) + list(runs.values())) else 0)
