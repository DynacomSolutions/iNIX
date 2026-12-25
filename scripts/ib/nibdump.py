#!/usr/bin/env python3
"""4.INIX-589: turn a compiled .nib into a structured dump on Linux, without AppKit or UIKit.

  python3 -I scripts/ib/nibdump.py dump A.nib                  the structured dump as JSON
  python3 -I scripts/ib/nibdump.py lines A.nib                 the lines scripts/ib/nibload/{mac,ios}.swift print for the fixture nibs
  python3 -I scripts/ib/nibdump.py check [--out result.json]   every entry of docs/research/artifacts/inix-589/nibload-oracle.json against the Mac output, and the nib of every fixture through the dump
  python3 -I scripts/ib/nibdump.py --self-test

The dump is read from the archive (scripts/ib/nibarchive.py): the top-level objects a load returns (proxies are not returned), the outlet and action connections, and for each view its class,
subview count and constraint count. It shows what the nib asks for, not what a live AppKit or UIKit made of it, so an object that fails to load at run time is not found here. A file that is
not a NIBArchive, or an archive whose root is neither the UIKit nor the AppKit form, is refused with a reason."""
import json, os, re, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import nibarchive as nib
ROOT = os.path.join(HERE, "..", "..")
ORACLE = os.path.join(ROOT, "docs/research/artifacts/inix-589/nibload-oracle.json")


class Refused(Exception): pass


def swift_class(s):
    """_TtC10IBFixtures9BadgeView -> BadgeView; any other name stays."""
    m = re.fullmatch(r"_TtC(\d+)(.+)", s)
    if not m: return s
    rest = m.group(2)[int(m.group(1)):]; m2 = re.match(r"(\d+)", rest)
    return rest[len(m2.group(1)):len(m2.group(1)) + int(m2.group(1))] if m2 else s


class Archive:
    def __init__(self, b):
        if b[:10] != nib.MAGIC: raise Refused("not a NIBArchive (" + repr(b[:8]) + ")")
        try: self.a = nib.parse(b)
        except (ValueError, IndexError, UnicodeDecodeError, struct.error) as e: raise Refused(f"damaged NIBArchive: {e}")
        self.o = self.a["objects"]
    def get(self, i, key, default=None):
        for k, t, v in self.o[i]["values"]:
            if k == key: return v if t != "nil" else default
        return default
    def has(self, i, key): return any(k == key for k, _, _ in self.o[i]["values"])
    def items(self, i):
        """The members of a collection object (NSInlinedValue form)."""
        return [v for k, t, v in self.o[i]["values"] if k == "UINibEncoderEmptyKey" and t == "object"] if i is not None else []
    def text(self, i):
        if i is None: return None
        if self.o[i]["class"] not in ("NSString", "NSMutableString", "NSLocalizableString"): return None
        return self.get(i, "NS.bytes", b"").decode("utf-8", "replace")
    def cls(self, i): return self.o[i]["class"]


def uikit(x):
    root = 0; tops = x.items(x.get(root, "UINibTopLevelObjectsKey")); conns = []
    out = []
    for t in tops:
        if x.cls(t) == "UIProxyObject": continue
        c = x.cls(t); name = x.text(x.get(t, "UIClassName")) if c == "UIClassSwapper" else c
        out.append({"id": t, "class": swift_class(name or c), "runtime_class": name or c, "subviews": len(x.items(x.get(t, "UISubviews"))), "constraints": len(x.items(x.get(t, "UIViewAutolayoutConstraints")))})
    for c in x.items(x.get(root, "UINibConnectionsKey")):
        k = x.cls(c)
        conns.append({"kind": {"UIRuntimeOutletConnection": "outlet", "UIRuntimeEventConnection": "action"}.get(k, k), "label": x.text(x.get(c, "UILabel")), "source": x.get(c, "UISource"), "destination": x.get(c, "UIDestination")})
    return {"form": "uikit", "top_level": out, "connections": conns}


def appkit(x):
    d = x.get(0, "IB.objectdata"); own = x.get(d, "NSRoot")
    keys, vals = x.items(x.get(d, "NSObjectsKeys")), x.items(x.get(d, "NSObjectsValues"))
    if len(keys) != len(vals): raise Refused("NSObjectsKeys and NSObjectsValues differ in length")
    tops = [k for k, p in zip(keys, vals) if p == own and k != own]; out = []
    for t in tops:
        c = x.cls(t); name = x.text(x.get(t, "NSClassName")) if c == "NSCustomObject" else x.text(x.get(t, "NSWindowClass")) if c == "NSWindowTemplate" else c
        row = {"id": t, "class": swift_class(name or c), "runtime_class": name or c}
        if c == "NSWindowTemplate": row["title"] = x.text(x.get(t, "NSWindowTitle"))
        if c == "NSMenu": row["items"] = [x.text(x.get(i, "NSTitle")) for i in x.items(x.get(t, "NSMenuItems"))]
        out.append(row)
    conns = []
    for c in x.items(x.get(d, "NSConnections")):
        k = x.cls(c)
        conns.append({"kind": {"NSNibOutletConnector": "outlet", "NSNibControlConnector": "action", "NSNibBindingConnector": "binding"}.get(k, k), "label": x.text(x.get(c, "NSLabel")), "source": x.get(c, "NSSource"), "destination": x.get(c, "NSDestination")})
    return {"form": "appkit", "root_class": x.text(x.get(own, "NSClassName")), "top_level": out, "connections": conns}


def dump(b):
    x = Archive(b)
    if not x.o: raise Refused("empty archive")
    if x.has(0, "UINibTopLevelObjectsKey"): return uikit(x), x
    if x.has(0, "IB.objectdata"): return appkit(x), x
    raise Refused("root object has neither UINibTopLevelObjectsKey nor IB.objectdata (a storyboard scene list or a nested archive)")


def outlet(d, src, label):
    return next((c["destination"] for c in d["connections"] if c["kind"] == "outlet" and c["source"] == src and c["label"] == label), None)


def lines(b):
    """What the fixture harness prints (nibload/ios.swift for BadgeView, nibload/mac.swift for AppDelegate)."""
    d, x = dump(b)
    if d["form"] == "uikit":
        v = next((t for t in d["top_level"] if t["class"] == "BadgeView"), None)
        if v is None: raise Refused("no BadgeView among the top-level objects: the harness has no output to compare")
        cap, icon = outlet(d, v["id"], "captionLabel"), outlet(d, v["id"], "iconView")
        return [f"objects={len(d['top_level'])} badge=true", f"captionLabel={str(cap is not None).lower()} text={x.text(x.get(cap, 'UIText')) if cap is not None else 'nil'}",
                f"iconView={str(icon is not None).lower()}", f"subviews={v['subviews']} constraints={v['constraints']}"]
    v = next((t for t in d["top_level"] if t["class"] == "AppDelegate"), None)
    if v is None: raise Refused("no AppDelegate among the top-level objects: the harness has no output to compare")
    w = outlet(d, v["id"], "window"); title = x.text(x.get(w, "NSWindowTitle")) if w is not None else None
    menu = next((c["destination"] for c in d["connections"] if c["kind"] == "outlet" and c["label"] == "mainMenu"), None)
    if menu is None: menu = next((t["id"] for t in d["top_level"] if "items" in t), None)
    items = [x.text(x.get(i, "NSTitle")) for i in x.items(x.get(menu, "NSMenuItems"))] if menu is not None else []
    return [f"instantiate=true objects={len(d['top_level'])} delegate=true", f"window={str(w is not None).lower()} title={title or 'nil'}", "mainMenu=" + json.dumps(items, ensure_ascii=False)]


def compiled(only=None, xcode=None):
    """{case id: bytes} of every fixture's nibs that equal ibtool's; only: one document; xcode: "26" or "27" (default INIX_IB_XCODE's)."""
    import ibcompare as ic, xib2nib
    was = ic.LANE, xib2nib.XCODE27
    if xcode: ic.LANE, xib2nib.XCODE27 = xcode, xcode == "27"
    try: out = ic.compile_all(targets623=False, only=only); res = ic.compare(out)
    finally: ic.LANE, xib2nib.XCODE27 = was
    return {c: d for c, d in out.items() if c.endswith(".nib") and not res[c]}


def check(out=None):
    # The nibs that the Mac loaded are not in this repository. The compiler makes the same bytes (ibcompare.py), so its output stands for them.
    ref = json.load(open(ORACLE)); res = {"oracle": [], "corpus": {}}; bad = 0; nibs = compiled()
    for e in ref["entries"]:
        want = [l for l in open(os.path.join(ROOT, e["mac_output"]), encoding="utf-8").read().splitlines() if not l.startswith("+ ") and not l.startswith("exit=") and l.strip()]
        doc = {"MainMenu.nib": "macos/MainMenu.nib", "BadgeView.nib": "ios/BadgeView.nib"}[os.path.basename(e["nib"])]
        try: got = lines(compiled(doc, "27" if "xcode27" in e["nib"] else "26")[doc])  # Xcode 27.0 writes two more constraints
        except Refused as r: got = [f"refused: {r}"]
        ok = got == want; bad += not ok
        res["oracle"].append({**e, "equal": ok, **({} if ok else {"got": got, "want": want})})
        print(("equal " if ok else "DIFFERENT ") + e["nib"] + " vs " + e["mac_output"])
    c = res["corpus"] = {"files": len(nibs), "uikit": 0, "appkit": 0, "refused": {}, "dangling_connections": 0}
    for b in nibs.values():
        try: d, x = dump(b)
        except Refused as r:
            why = re.sub(r"\(b'.*", "", str(r)).strip(); c["refused"][why] = c["refused"].get(why, 0) + 1; continue
        c[d["form"]] += 1; n = len(x.o)
        c["dangling_connections"] += sum(1 for k in d["connections"] if any(v is not None and not 0 <= v < n for v in (k["source"], k["destination"])))
    bad += c["dangling_connections"]
    print("corpus", json.dumps(c))
    if out: json.dump(res, open(out, "w"), indent=1, sort_keys=True)
    return 1 if bad else 0


def self_test():
    assert swift_class("_TtC10IBFixtures9BadgeView") == "BadgeView" and swift_class("UIView") == "UIView"
    for bad, why in ((b"bplist00xx", "not a NIBArchive"), (b"NIBArchive" + b"\0" * 8, "damaged")):
        try: dump(bad); raise AssertionError("not refused")
        except Refused as r: assert why in str(r), r
    ref = json.load(open(ORACLE)); assert len(ref["entries"]) >= 8
    # a broken outlet shows: the same nib with the outlet's label renamed no longer connects, and that is what the dump says
    b = compiled()["ios/BadgeView.nib"]; good = lines(b)
    assert "captionLabel=true text=Caption" in good
    assert "captionLabel=false text=nil" in lines(b.replace(b"captionLabel", b"captionLabeX")), "renamed outlet still connects"
    try: lines(b.replace(b"_TtC10IBFixtures9BadgeView", b"_TtC10IBFixtures9BadgeVieX")); raise AssertionError("no BadgeView, not refused")
    except Refused as r: assert "no BadgeView" in str(r)
    assert check() == 0
    print("nibdump self-test: ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["dump"]:
        d, _ = dump(open(a[1], "rb").read()); print(json.dumps(d, indent=1))
    elif a[:1] == ["lines"]: print("\n".join(lines(open(a[1], "rb").read())))
    elif a[:1] == ["check"]: sys.exit(check(a[a.index("--out") + 1] if "--out" in a else None))
    elif a == ["--self-test"]: self_test()
    else: sys.exit(__doc__)
