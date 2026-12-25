#!/usr/bin/env python3
"""4.INIX-624: WatchKit fixtures for ib-oracle.yml variant watch624. Run once by hand; the output is committed.
- examples/ib-fixtures/watch624/*.storyboard: notification controllers, and dictionaries over 20 controllers whose identifiers have no shared home bucket.
- examples/ib-fixtures/watch624-link/<name>/Interface.storyboardc/Interface.plist: compiled files written here in a chosen key order, for `ibtool --link`
  alone. They show the order in which the link step inserts keys, with collisions and wrap-around, at sizes 3 to 40, without ibtool's compile order.
The variant also compiles the watch618 documents whose identifiers share a bucket several times over, to see whether ibtool's order is repeatable."""
import os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import cfplist
from gen_fixtures_618 import FX, W_HEAD, W_TAIL, scene, page, chain

CLS = "_TtC8WatchExt19InterfaceController"


class Fixed(cfplist.Dict):
    """A dictionary written in the given key order, whatever its hashes say."""
    def ordered(self): return list(self.items)


def free_names(n, prefix):
    """n identifiers whose home buckets differ in the table that holds n keys."""
    size = cfplist.SIZES[next(i for i, c in enumerate(cfplist.CAPS) if c >= n)]
    out, used, i = [], set(), 0
    while len(out) < n:
        s = f"{prefix}{i}"; h = cfplist.cf_hash(s) % size; i += 1
        if h not in used: used.add(h); out.append(s)
    return out


NOTE = '''                <notificationController id="cc{i:02d}-aa-001"{attrs}>
                    <items>
{items}
                    </items>
{cat}{conn}                </notificationController>
'''
LBL = '                        <label alignment="left" text="{t}" id="la{i:02d}-aa-00{k}"/>'
ALERT = '                        <outlet property="notificationAlertLabel" destination="la{i:02d}-aa-00{k}" id="ou{i:02d}-aa-001"/>\n'
CAT = '                    <notificationCategory key="notificationCategory" identifier="{c}" id="nc{i:02d}-aa-001"/>\n'
MAIN = scene(0, '                <controller id="cc00-aa-001" customClass="InterfaceController" customModule="WatchExt"/>\n')


def note(i, items=("Alert Label",), alert=0, cat="myCategory", attrs="", extra_conn="", raw_items=None):
    its = raw_items if raw_items is not None else "\n".join(LBL.format(t=t, i=i, k=k + 1) for k, t in enumerate(items))
    conn = (ALERT.format(i=i, k=alert) if alert else "") + extra_conn
    conn = f"                    <connections>\n{conn}                    </connections>\n" if conn else ""
    return scene(i, NOTE.format(i=i, attrs=attrs, items=its, cat=CAT.format(c=cat, i=i) if cat is not None else "", conn=conn))


def docs():
    d = {}
    d["NotifyNoOutlet"] = MAIN + note(1)
    d["NotifyAlert"] = MAIN + note(1, alert=1)  # the watch618 Notify shape again
    d["NotifySecond"] = MAIN + note(1, ("Title", "Body"), alert=2)
    d["NotifyCategory"] = MAIN + note(1, alert=1, cat="alpha")
    d["NotifyNoCategory"] = MAIN + note(1, alert=1, cat=None)
    d["NotifyTwo"] = MAIN + note(1, alert=1, cat="alpha") + note(2, alert=1, cat="beta")
    d["NotifyImage"] = MAIN + note(1, raw_items='                        <imageView width="1" height="1" alignment="left" id="im01-aa-001"/>')
    d["NotifyPages"] = chain(["main", "detail"]) + note(2, alert=1)
    dyn = ('                        <segue destination="cc02-aa-001" kind="relationship" relationship="dynamicNotificationInterface" id="sg01-aa-001"/>\n')
    d["NotifyDynamic"] = MAIN + note(1, alert=1, extra_conn=dyn) + scene(2, '                <controller id="cc02-aa-001" customClass="NotificationController" customModule="WatchExt"/>\n')
    d["NotifyClass"] = MAIN + note(1, alert=1, attrs=' customClass="NotificationController" customModule="WatchExt"')
    for n in (21, 25, 32, 40):  # over 20 keys, no shared home bucket: the order is the bucket order whatever the insertion order
        d[f"Big{n}"] = chain(free_names(n, "p"), items=False)
    # Id03 with its scenes in reverse document order (same chain of pages)
    d["Id03Rev"] = "".join(reversed([page(i, x, i + 1 if i < 2 else None) for i, x in enumerate(["one", "two", "three"])]))
    return d


def link_probes():
    """name -> controllers key order of a compiled file."""
    rnd = random.Random(624)
    out = {}
    for n in (3, 5, 7, 11, 13, 19, 20, 21, 24, 28, 32, 33, 36, 40):
        keys = [f"key{i}" for i in range(n)]
        out[f"L{n:02d}fwd"] = keys
        out[f"L{n:02d}rev"] = keys[::-1]
        for r in range(2):
            k = keys[:]; rnd.shuffle(k); out[f"L{n:02d}r{r}"] = k
    # Id32 in the two compile orders measured in 4.INIX-618 (the link dictionary the model did not explain)
    import glob
    base = os.path.join(HERE, "../../docs/research/artifacts/inix-618")
    for tag, o in (("26", "oracle"), ("27", "oracle-xcode27")):
        dct = cfplist.read(open(os.path.join(base, o, "watch618/compiled/Id32/Interface.storyboardc/Interface.plist"), "rb").read())
        ctr = [v for k, v in dct.items if k.text == "controllers"][0]
        out[f"Id32x{tag}"] = [k.text for k, _ in ctr.items]
    return out


def compiled(keys):
    ctr = Fixed([(cfplist.Str(k), Fixed([("controllerClass", cfplist.Str(CLS))], True)) for k in keys], True)
    return cfplist.write(Fixed([("controllers", ctr), ("root", [cfplist.Str(k) for k in keys])], True))


if __name__ == "__main__":
    d = os.path.join(FX, "watch624"); os.makedirs(d, exist_ok=True)
    for k, v in docs().items():
        entry = "cc00-aa-001"
        open(os.path.join(d, k + ".storyboard"), "w", encoding="utf-8").write(W_HEAD.format(entry=entry) + v + W_TAIL)
    for k, keys in link_probes().items():
        p = os.path.join(FX, "watch624-link", k, "Interface.storyboardc"); os.makedirs(p, exist_ok=True)
        open(os.path.join(p, "Interface.plist"), "wb").write(compiled(keys))
