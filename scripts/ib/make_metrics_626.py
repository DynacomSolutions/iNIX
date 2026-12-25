#!/usr/bin/env python3
"""4.INIX-626: builds scripts/ib/font_metrics_626.json.gz, the AppKit font metrics macnib.py lays push buttons and labels out with, from the ib-oracle run's
fontmetrics626.txt.gz (scripts/ib/fontmetrics626.swift on the Xcode 26 and Xcode 27 images; both lanes must give the same table) and the macos626 fixtures.

  python3 scripts/ib/make_metrics_626.py [--check]

Per runtime font (`fontName@pointSize` as AppKit resolves it): the advance of each character of the measured repertoire, every pair whose width differs from the sum
of its advances (kern), and the intrinsic height of a label. For the 13 pt system font also the CJK advances and the CJK pair rule (see cjk_rule). `titles` holds
the whole titles whose measured width the advances and pairs cannot give (shaped text, emoji, kana). `specs` maps a
document's <font> element (its attributes, sorted, without key) to the runtime font. --check rebuilds and compares with the committed table."""
import collections, gzip, json, os, re, sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ART = os.path.join(ROOT, "docs/research/artifacts/inix-626")
FX = os.path.join(ROOT, "examples/ib-fixtures/macos626")
OUT = os.path.join(ROOT, "scripts/ib/font_metrics_626.json.gz")
CJK_KEY = ".AppleSystemUIFont@13.0"
PER_CHAR_MIN = 300  # samples of one (CJK class, repertoire character, side) needed before unsampled pairs of that kind are taken as additive
CLASS_MIN = 1000    # the same for a pair of CJK classes


def cjk_class(c):
    o = ord(c)
    for lo, hi, name in ((0x4E00, 0x9FFF, "han"), (0xAC00, 0xD7A3, "hangul"), (0x3040, 0x309F, "hiragana"), (0x30A0, 0x30FF, "katakana"),
                         (0x3000, 0x303F, "cjkpunct"), (0xFF01, 0xFF60, "fullwidth"), (0xFF61, 0xFF9F, "halfwidth")):
        if lo <= o <= hi: return name
    return None


def spec_of(el):
    return ";".join(f"{k}={v}" for k, v in sorted(el.attrib.items()) if k != "key")


def archive(lane, doc):
    """The NSFont ibtool archives for the controls of one document: (NSName, NSSize, NSfFlags type, NSfFlags, text style or None)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import nibarchive
    d = os.path.join(ART, lane, "macos626/compiled", doc + ".storyboardc")
    with open(os.path.join(d, next(n for n in sorted(os.listdir(d)) if n.startswith("vc00"))), "rb") as fh: g = nibarchive.graph(nibarchive.parse(fh.read()))
    s = lambda i: bytes.fromhex(g[i]["values"][0][2]).decode()
    objs = [tuple(map(tuple, o["values"])) for o in g if o["class"] == "NSFont"]
    fonts = set(objs); controls = sum(1 for o in g if o["class"] in ("NSButtonCell", "NSTextFieldCell"))
    assert len(fonts) == 1 and len(objs) in (1, controls), (doc, fonts, len(objs), controls)
    v = list(fonts.pop()); keys = [k for k, _, _ in v]
    assert keys in (["NSName", "NSSize", "NSfFlags"], ["NSName", "NSSize", "NSfFlags", "NSTextStyleDescriptor", "NSHasWidth"]), keys
    style = None
    if len(v) == 5:
        desc = g[v[3][2]]["values"]; attrs = g[desc[0][2]]["values"]
        assert desc[1] == ["NSFontDescriptorOptions", "int64", 2147517444] and attrs[0][0] == "NSInlinedValue" and len(attrs) == 7
        items = [g[x[2]] for x in attrs[1:]]
        assert [s(attrs[i][2]) for i in (1, 3, 5)] == ["NSCTFontSizeCategoryAttribute", "NSCTFontUIUsageAttribute", "NSFontSizeAttribute"]
        assert items[1]["values"] == [["NS.intval", "int8", 3]] and items[5]["values"] == [["NS.dblval", "double", v[1][2]]]
        style = s(attrs[4][2])
    return (s(v[0][2]), v[1][2], v[2][1], v[2][2], style, len(objs) == 1)


def load(lane):
    adv, kern, cjk, xs, cs, rep_order = collections.defaultdict(dict), collections.defaultdict(dict), {}, {}, [], collections.defaultdict(list)
    cjk_order = []
    with gzip.open(os.path.join(ART, lane, "fontmetrics626.txt.gz"), "rt", encoding="utf-8") as fh:
        for line in fh:
            p = line.rstrip("\n").split("\t")
            if p[0] == "1": adv[p[1]][chr(int(p[2]))] = float(p[3]); rep_order[p[1]].append(chr(int(p[2])))
            elif p[0] == "2": kern[p[1]][chr(int(p[2])) + chr(int(p[3]))] = float(p[4])
            elif p[0] == "K": cjk[chr(int(p[2]))] = float(p[3]); cjk_order.append(chr(int(p[2])))
            elif p[0] == "X": xs[chr(int(p[2])) + chr(int(p[3]))] = float(p[4])
            elif p[0] == "C": cs.append(p)
    return adv, kern, cjk, cjk_order, xs, cs, rep_order


def build(lane):
    adv, kern, cjk, cjk_order, xs, cs, rep_order = load(lane)
    # the C lines come one per control, documents in the C-locale order of their names (all view nibs share one file name)
    docs = sorted(n[:-11] for n in os.listdir(FX) if n.endswith(".storyboard") and n != "FUserFixed.storyboard")  # FUserFixed does not compile (ibtool: font name is required)
    seq = []
    for d in docs:
        root = ET.parse(os.path.join(FX, d + ".storyboard")).getroot()
        for el in root.iter():
            if el.tag in ("button", "textField"):
                seq.append((d, el.tag, el.find("*[@key='cell']").find("font[@key='font']")))
    assert len(seq) == len(cs), (len(seq), len(cs))
    specs, heights, archives = {}, collections.defaultdict(set), {}
    for d in docs: archives[d] = archive(lane, d)
    for (d, tag, fe), p in zip(seq, cs):
        key = f"{p[4]}@{p[5]}"
        s = spec_of(fe)
        rec = {"font": key, "name": archives[d][0], "size": archives[d][1], "flags": archives[d][2:4], "style": archives[d][4], "shared": archives[d][5]}
        assert specs.setdefault(s, rec) == rec, (s, rec, specs[s])
        if tag == "textField": heights[key].add(float(p[7]))
        else: assert (float(p[6]), float(p[7])) == (int(-(-float(p[8]) // 1)) + 24.0, 24.0), p  # a push button is ceil(width) + 24 by 24 in every font
    fonts = {}
    for key in sorted(adv):
        assert len(heights[key]) <= 1, (key, heights[key])
        fonts[key] = {"repertoire": "".join(rep_order[key]), "advance": [adv[key][c] for c in rep_order[key]],
                      "kern": {k: kern[key][k] for k in sorted(kern[key])}}
        if heights[key]: fonts[key]["label_height"] = heights[key].pop()
    # the CJK pair rule for the 13 pt system font: rebuild the pairs the probe sampled (fontmetrics626.swift) and count the non-additive ones
    rep = rep_order[CJK_KEY]; both = rep + cjk_order
    sampled = set()
    for i, a in enumerate(cjk_order):
        if i % 31 == 0:
            for b in rep: sampled.add(a + b); sampled.add(b + a)
    for i, a in enumerate(both):
        if i % 3 == 0: sampled.add(a + cjk_order[(i * 7919) % len(cjk_order)])
    assert set(xs) <= sampled
    per_char, per_class = collections.Counter(), collections.Counter()
    bad_char, bad_class = collections.Counter(), collections.Counter()
    for pr in sampled:
        ca, cb = cjk_class(pr[0]), cjk_class(pr[1])
        k = (ca, cb) if ca and cb else (ca, pr[1], "before") if ca else (cb, pr[0], "after")
        (per_class if ca and cb else per_char)[k] += 1
        if pr in xs: (bad_class if ca and cb else bad_char)[k] += 1
    safe_char = sorted(f"{c}|{side}|{ch}" for (c, ch, side), n in per_char.items() if n >= PER_CHAR_MIN and not bad_char[(c, ch, side)])
    safe_class = sorted(f"{a}|{b}" for (a, b), n in per_class.items() if n >= CLASS_MIN and not bad_class[(a, b)])
    table = {"source": {"xcode26_run": open(os.path.join(ART, "oracle/run-id.txt")).read().strip(),
                       "xcode27_run": open(os.path.join(ART, "oracle-xcode27/run-id.txt")).read().strip()},
            "specs": dict(sorted(specs.items())), "fonts": fonts,
            "cjk": {"font": CJK_KEY, "characters": "".join(cjk_order), "advance": [cjk[c] for c in cjk_order],
                    "pairs": {k: xs[k] for k in sorted(xs)}, "sampled_stride": [31, 3, 7919],
                    "safe_char": safe_char, "safe_class": safe_class}, "titles": {}}
    return {**table, "titles": whole_titles(table, cs)}


def whole_titles(table, cs):
    """{font key: {title: width}} of the measured titles that macnib.text_width refuses with the table so far."""
    import copy, macnib
    macnib._METRICS = macnib.index_metrics(copy.deepcopy(table)); out = {}
    for p in cs:
        key, title = f"{p[4]}@{p[5]}", bytes.fromhex(p[3]).decode()
        try: macnib.text_width(title, key)
        except ValueError:
            if title: assert out.setdefault(key, {}).setdefault(title, float(p[8])) == float(p[8]), (key, title)
    macnib._METRICS = None
    return {k: dict(sorted(out[k].items())) for k in sorted(out)}


def main():
    t26, t27 = build("oracle"), build("oracle-xcode27")
    src = t26.pop("source"); t27.pop("source")
    assert t26 == t27, "the Xcode 26 and Xcode 27 metrics differ"
    t26 = {"source": src, **t26}
    # the 13 pt system font must agree with the 4.INIX-618 table for printable ASCII
    with open(os.path.join(ROOT, "scripts/ib/font_widths_618.json"), encoding="utf-8") as fh: w618 = json.load(fh)
    f13 = t26["fonts"][CJK_KEY]; a13 = dict(zip(f13["repertoire"], f13["advance"]))
    assert all(abs(a13[c] - w) < 1e-6 for c, w in w618["advance"].items()), "advances differ from font_widths_618.json"
    ascii_kern = {k: v for k, v in f13["kern"].items() if all(" " <= c <= "~" for c in k)}
    assert set(ascii_kern) == set(w618["kern"]) and all(abs(ascii_kern[k] - v) < 1e-6 for k, v in w618["kern"].items()), "kerns differ from font_widths_618.json (6 decimals)"
    data = json.dumps(t26, ensure_ascii=False, sort_keys=False, separators=(",", ":")).encode("utf-8")
    if "--check" in sys.argv:
        with gzip.open(OUT, "rb") as fh: same = fh.read() == data
        print("font_metrics_626.json.gz is", "current" if same else "STALE"); return 0 if same else 1
    with open(OUT, "wb") as fh:
        fh.write(gzip.compress(data, compresslevel=9, mtime=0))
    print(f"wrote {OUT}: {len(t26['fonts'])} fonts, {len(t26['specs'])} specs, {sum(len(f['kern']) for f in t26['fonts'].values())} kerns, "
          f"{len(t26['cjk']['characters'])} CJK characters, {len(t26['cjk']['safe_char'])} safe CJK-neighbour rules, safe CJK class pairs {t26['cjk']['safe_class']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
