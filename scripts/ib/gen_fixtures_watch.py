#!/usr/bin/env python3
"""mo-hmukin: WatchKit fixtures for the Xcode 27.0 shapes of watchsb.py. Run once by hand; the output is committed.

Writes examples/ib-fixtures/watch-hmukin/*.storyboard: documents written for this project (not copies of anyone's storyboard), one attribute or one element
group per document, so that one refused attribute does not hide the others. watch_record.json holds the digests of what Xcode 27.0's ibtool wrote for them
(make_watch_record.py), selftest_watch.py compares our output with it.

Rules of the documents: no `_` in an object id (ibtool aborts), one controller `a` as the entry (or the pages that the document needs).
Usage: python3 -I gen_fixtures_watch.py [OUTDIR]  (default: examples/ib-fixtures/watch-hmukin); prints the number of documents.
"""
import os, random, sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "watch-hmukin")
HEAD = '''<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<document type="com.apple.InterfaceBuilder.WatchKit.Storyboard" version="3.0" toolsVersion="9531" systemVersion="15C50" targetRuntime="watchKit" propertyAccessControl="none" useAutolayout="YES" useTraitCollections="YES"{extra} initialViewController="cc00-aa-001">
    <dependencies>
        <plugIn identifier="com.apple.InterfaceBuilder.IBCocoaTouchPlugin" version="9529"/>
        <plugIn identifier="com.apple.InterfaceBuilder.IBWatchKitPlugin" version="9515"/>
    </dependencies>
    <scenes>
'''
TAIL = "    </scenes>\n</document>\n"


def scene(i, body):
    return f'        <scene sceneID="sc{i:02d}-aa-001">\n            <objects>\n{body}            </objects>\n        </scene>\n'


def ctrl(i=0, items="", attrs='identifier="a"', conn="", cls=True, tag="controller", extra=""):
    c = ' customClass="InterfaceController" customModule="WatchExt"' if cls else ""
    a = (" " + attrs) if attrs else ""
    return scene(i, f'                <{tag}{a} id="cc{i:02d}-aa-001"{c}>\n' + (f'                    <items>\n{items}\n                    </items>\n' if items else "") + extra
                 + (f'                    <connections>\n{conn}\n                    </connections>\n' if conn else "") + f'                </{tag}>\n')


def doc(body, extra=""): return HEAD.format(extra=extra) + body + TAIL
def one(items, attrs='identifier="a"', conn="", extra="", cls=True): return doc(ctrl(0, items, attrs, conn, cls, extra=extra))


# the attributes an element needs to be valid, and the ones each element has besides the common ones
NEED = {"map": 'height="100"', "picker": 'height="100"', "slider": 'steps="5"', "switch": 'title="S"', "movie": 'width="100" height="100"', "inlineMovie": 'width="100" height="100"',
        "spriteKitScene": 'width="100" height="100"', "sceneKitScene": 'width="100" height="100"', "label": 'text="T"', "button": 'title="B"'}
TYPES = ["label", "button", "group", "imageView", "separator", "switch", "slider", "timer", "dateLabel", "map", "picker", "movie", "inlineMovie", "spriteKitScene", "sceneKitScene",
         "volumeControlView", "activity", "table"]
COMMON = [("alignment", ["center", "right"]), ("verticalAlignment", ["center", "bottom"]), ("width", ["0.5", "30", "1"]), ("height", ["0.5", "30", "1"]), ("hidden", ["YES", "NO"]),
          ("alpha", ["0.5", "0.25", "0"]), ("accessibilityLabel", ["AL"]), ("accessibilityHint", ["AH"]), ("accessibilityValue", ["AV"]),
          ("semanticContentAttribute", ["unspecified", "playback", "spatial", "forceLeftToRight", "forceRightToLeft"]), ("userLabel", ["UL"])]
OWN = {
    "label": [("text", ["Hi", "a b"]), ("textAlignment", ["left", "center", "right"]), ("numberOfLines", ["0", "2"]), ("minimumScaleFactor", ["0.5", "0.75"]),
              ("baselineAdjustment", ["alignBaselines", "alignCenters", "none"]), ("lineBreakMode", ["wordWrap"])],
    "button": [("title", ["Go"]), ("enabled", ["YES", "NO"]), ("backgroundImage", ["bg"])],
    "group": [("layout", ["horizontal", "vertical", "overlap"]), ("spacing", ["5", "0"]), ("radius", ["10", "4"]),
              ("contentMode", ["scaleAspectFit", "scaleAspectFill", "center", "top", "bottom", "left", "right", "topLeft", "bottomRight"]), ("animationDuration", ["1", "0.5"]),
              ("backgroundImage", ["bg"])],
    "imageView": [("image", ["pic"]), ("contentMode", ["scaleAspectFit", "scaleAspectFill", "center", "top", "bottom", "left", "right", "topLeft", "bottomRight"]),
                  ("animationDuration", ["0.65", "1"]), ("initiallyAnimated", ["YES", "NO"])],
    "switch": [("title", ["S2"]), ("value", ["YES", "NO"]), ("enabled", ["YES", "NO"]), ("numberOfLines", ["2"]), ("minimumScaleFactor", ["0.5"])],
    "slider": [("value", ["0", "0.5", "1"]), ("minimum", ["1", "-2.5"]), ("maximum", ["5", "10"]), ("steps", ["0", "5", "20"]), ("continuous", ["YES", "NO"]),
               ("enabled", ["YES", "NO"]), ("minimumImage", ["lo"]), ("maximumImage", ["hi"])],
    "timer": [("text", ["3:00"]), ("textAlignment", ["left", "center", "right"]), ("format", ["positional", "abbreviated", "short", "medium", "long", "full", "spellOut"]),
              ("numberOfLines", ["2", "0"]), ("minimumScaleFactor", ["0.5"]), ("previewedSeconds", ["60"]), ("enabled", ["NO"])],
    "dateLabel": [("textAlignment", ["left", "center", "right"]), ("numberOfLines", ["2"]), ("minimumScaleFactor", ["0.5"])],
    "map": [("enabled", ["YES", "NO"])],
    "picker": [("focusStyle", ["stack", "sequence", "outline", "outlineWithCaption"]), ("style", ["stack", "sequence", "list", "coordinatedImage"]),
               ("indicatorMode", ["shownWhileFocused", "hidden", "alwaysShown", "alwaysHidden"]), ("enabled", ["YES", "NO"])],
    "movie": [("posterImage", ["poster"])],
    "table": [("spacing", ["5"]), ("pagingScroll", ["YES"])],
}
TRAITS = ["button", "link", "image", "selected", "playsSound", "keyboardKey", "staticText", "summaryElement", "notEnabled", "updatesFrequently", "startsMediaSession", "adjustable",
          "allowsDirectInteraction", "causesPageTurn", "header", "none"]
FONTS = ['<fontDescription key="font" type="system" pointSize="12"/>', '<fontDescription key="font" type="system" pointSize="10.5"/>', '<fontDescription key="font" type="boldSystem" pointSize="14"/>',
         '<fontDescription key="font" type="system" weight="medium" pointSize="14"/>', '<fontDescription key="font" type="system" weight="ultraLight" pointSize="14"/>',
         '<fontDescription key="font" type="system" weight="black" pointSize="14"/>', '<fontDescription key="font" type="italicSystem" pointSize="14"/>',
         '<fontDescription key="font" type="monospacedDigitSystem" pointSize="14"/>', '<fontDescription key="font" name="HelveticaNeue" family="Helvetica Neue" pointSize="20"/>',
         '<fontDescription key="font" name="Menlo-Regular" family="Menlo" pointSize="12"/>', '<fontDescription key="font" type="system"/>']
STYLES = ["Headline", "Subhead", "Body", "Footnote", "Caption1", "Caption2", "Title1", "Title2", "Title3", "LargeTitle", "Callout"]
CAL = ["1 0 0", "0 1 0", "0 0 1", "0 0 0", "1 1 1", "1 1 0", "0 1 1", "1 0 1", "1 0.5 0", "0.5 0 0.5", "0.6 0.4 0.2", "0.8 0.4 1", "0.1 0.2 0.3", "0.25 0.5 0.75", "0.999 0 0", "0.5 0.5 0.5"]
COLKEY = {"label": "textColor", "button": "titleColor", "group": "backgroundColor", "imageView": "tintColor", "separator": "color", "switch": "titleColor", "slider": "color",
          "timer": "textColor", "dateLabel": "textColor", "table": "backgroundColor"}
VALID_FONT = ("label", "button", "switch", "timer", "dateLabel")


def attrs(extra=None, **kw):
    d = {"alignment": "left"}
    d.update(kw)
    return " ".join(f'{k}="{v}"' for k, v in d.items())


def need(t): return NEED.get(t, "")


def item(t, i, a=None, inner=""):
    """One element with its needed attributes and the given ones; a map, picker and so on needs a height, and a table and a group are not self-closing with rows."""
    a = dict(a or {})
    base = need(t)
    for kv in base.split():
        k, v = kv.split("=")
        a.setdefault(k, v.strip('"'))
    s = f'<{t} alignment="{a.pop("alignment", "left")}" ' + " ".join(f'{k}="{v}"' for k, v in a.items()) + f' id="e{i}"'
    return s + (f">{inner}</{t}>" if inner else "/>")


def docs():
    d = {}
    # 1. every element alone, then one attribute at a time (each value is its own item of the same controller)
    for t in TYPES:
        d[f"{t}-base"] = one(item(t, 1))
        for k, vs in COMMON + OWN.get(t, []):
            if k in ("width", "height") and t in ("map", "picker", "movie", "inlineMovie", "spriteKitScene", "sceneKitScene") and k in need(t): vs = [v for v in vs if v != "1"]
            if t == "slider" and k == "steps": vs = [v for v in vs]
            d[f"{t}-{k}"] = one("".join(item(t, n, {k: v}) for n, v in enumerate(vs)))
        d[f"{t}-adjust"] = one("".join(item(t, 10 * w + h + 1, {**({"width": w_} if w_ else {}), **({"height": h_} if h_ else {}), "widthAdjustment": "-4", "heightAdjustment": "6"})
                                       for w, w_ in enumerate([None, "1", "0.5", "30"]) for h, h_ in enumerate([None, "1", "0.5", "30"]) if not (t in ("map", "picker") and h_ is None)))
        d[f"{t}-traits"] = one("".join(item(t, n, inner=f'<accessibilityTraits key="accessibilityTraits" {tr}="YES"/>') for n, tr in enumerate(TRAITS)))
        d[f"{t}-traits-two"] = one(item(t, 1, inner='<accessibilityTraits key="accessibilityTraits" staticText="YES" updatesFrequently="YES"/>')
                                   + item(t, 2, inner='<accessibilityTraits key="accessibilityTraits" button="YES" link="YES"/>'))
        if t in COLKEY:
            d[f"{t}-colours"] = one("".join(item(t, n, inner=f'<color key="{COLKEY[t]}" red="{c.split()[0]}" green="{c.split()[1]}" blue="{c.split()[2]}" alpha="1" colorSpace="calibratedRGB"/>')
                                            for n, c in enumerate(CAL)))
            d[f"{t}-colours-alpha"] = one("".join(item(t, n, inner=f'<color key="{COLKEY[t]}" red="0.2" green="0.4" blue="0.8" alpha="{a_}" colorSpace="calibratedRGB"/>')
                                                  for n, a_ in enumerate(["0", "0.14", "0.5", "0.99"])))
            d[f"{t}-colours-white"] = one("".join(item(t, n, inner=f'<color key="{COLKEY[t]}" white="{w}" alpha="{a_}" colorSpace="calibratedWhite"/>')
                                                  for n, (w, a_) in enumerate([("0", "1"), ("1", "1"), ("0.5", "1"), ("0.9", "1"), ("0.75", "0.5"), ("0.3", "0.14")])))
        if t in VALID_FONT:
            d[f"{t}-fonts"] = one("".join(item(t, n, inner=f_) for n, f_ in enumerate(FONTS)))
            d[f"{t}-styles"] = one("".join(item(t, n, inner=f'<fontDescription key="font" style="UICTFontTextStyle{s}"/>') for n, s in enumerate(STYLES)))
    # 2. random mixes of attributes: forty items of one element in one document
    rnd = random.Random(27)
    for t in TYPES:
        if t == "table": continue
        pool = COMMON + OWN.get(t, [])
        for n in range(2):
            its = []
            for i in range(40):
                a = {"alignment": rnd.choice(["left", "center", "right"])}
                for k, vs in pool:
                    if rnd.random() < 0.3 and k not in ("alignment",) and k not in need(t): a[k] = rnd.choice(vs)
                if t in ("map", "picker") and "height" in a and a["height"] == "1": a["height"] = "100"
                inner = ""
                if t in COLKEY and rnd.random() < 0.3:
                    c = rnd.choice(CAL).split()
                    inner += f'<color key="{COLKEY[t]}" red="{c[0]}" green="{c[1]}" blue="{c[2]}" alpha="{rnd.choice(["1", "0.5"])}" colorSpace="calibratedRGB"/>'
                if t in VALID_FONT and rnd.random() < 0.3: inner = rnd.choice(FONTS) + inner
                its.append(item(t, i, a, inner))
            d[f"mix-{t}-{n}"] = one("".join(its))
    # 3. groups, nesting, buttons with content, labels with text elements
    d["group-nested"] = one('<group width="1" alignment="left" id="g1"><items><label alignment="left" text="A" id="e1"/><group alignment="left" layout="vertical" id="g2"><items><label alignment="left" text="B" id="e2"/></items></group></items></group>')
    d["group-margins"] = one('<group alignment="left" id="g1"><edgeInsets key="margins" left="1" right="2" top="3" bottom="4"/></group><group alignment="left" id="g2"><edgeInsets key="margins" left="0.5" right="0.5" top="2.5" bottom="2.5"/></group>')
    d["group-background"] = one('<group alignment="left" id="g1"><color key="backgroundColor" red="1" green="0" blue="0" alpha="1" colorSpace="calibratedRGB"/></group>')
    d["button-content"] = one('<button alignment="left" id="b1"><group key="contentGroup" width="1" alignment="left" id="g1"><items><label alignment="left" text="L" id="e1"/></items></group></button>')
    d["button-content-action"] = one('<button alignment="left" id="b1"><group key="contentGroup" alignment="left" id="g1"/><connections><action selector="tap" destination="cc00-aa-001" id="a1"/></connections></button>')
    d["label-text-element"] = one('<label alignment="left" id="e1"><string key="text">Plain</string></label><label alignment="left" id="e2"><mutableString key="text">Mutable</mutableString></label><button alignment="left" id="e3"><string key="title">BT</string></button>')
    d["label-text-unicode"] = one('<label alignment="left" text="Héllo 世界 😀 &amp; &lt;x&gt; &quot;q&quot;" id="e1"/><button alignment="left" title="Über" id="e2"/><label alignment="left" text="a&#10;b&#9;c" id="e3"/>')
    d["label-text-long"] = one('<label alignment="left" text="' + "abc " * 60 + '" id="e1"/>')
    d["label-no-text"] = one('<label alignment="left" id="e1"/>')
    d["timer-units"] = one("".join(f'<timer alignment="left" id="t{i}"><calendarUnit key="units" {u}/></timer>' for i, u in enumerate(
        ['year="YES"', 'month="YES"', 'day="YES"', 'hour="YES"', 'minute="YES"', 'second="YES"', 'weekOfMonth="YES"', 'minute="YES" second="YES"', 'hour="YES" minute="YES" second="YES"',
         'minute="NO" second="YES"', 'year="YES" month="YES" day="YES" hour="YES" minute="YES" second="YES" weekOfMonth="YES"', ""])))
    d["date-styles"] = one("".join(f'<dateLabel alignment="left" id="d{i}"><dateFormatterStyle key="{k}" {v}="YES"/></dateLabel>' for i, (k, v) in enumerate(
        [("dateStyle", "none"), ("dateStyle", "short"), ("dateStyle", "medium"), ("dateStyle", "long"), ("dateStyle", "full"), ("timeStyle", "none"), ("timeStyle", "short"), ("timeStyle", "medium")])))
    d["date-both-styles"] = one('<dateLabel alignment="left" id="d1"><dateFormatterStyle key="dateStyle" medium="YES"/><dateFormatterStyle key="timeStyle" short="YES"/></dateLabel>')
    # 4. controllers
    for k, vs in [("title", ["T", "Zwei Wörter"]), ("hidesWhenLoading", ["YES", "NO"]), ("spacing", ["0", "5", "2.5"]), ("animationDuration", ["0.5", "2"]), ("fullBounds", ["YES", "NO"]),
                  ("fullScreen", ["YES", "NO"]), ("alwaysBounce", ["YES", "NO"]), ("backgroundImage", ["bg"]), ("userLabel", ["UL"]), ("layout", ["horizontal", "vertical", "overlap"]),
                  ("contentMode", ["scaleAspectFit", "scaleAspectFill", "center", "top", "bottom", "left", "right", "topLeft", "bottomRight"])]:
        for n, v in enumerate(vs): d[f"ctl-{k}-{n}"] = one('<label alignment="left" text="T" id="e1"/>', attrs=f'identifier="a" {k}="{v}"')
    L = '<label alignment="left" text="T" id="e1"/>'
    d["ctl-no-items"] = doc(ctrl(0, "", 'identifier="a"'))
    d["ctl-bgcolor"] = one(L, extra='<color key="backgroundColor" red="0.8" green="0.4" blue="1" alpha="1" colorSpace="calibratedRGB"/>')
    d["ctl-margins"] = one(L, extra='<edgeInsets key="margins" left="1" right="2" top="3" bottom="4"/>')
    d["ctl-margins-zero"] = one(L, extra='<edgeInsets key="margins" left="0" right="0" top="0" bottom="0"/>')
    d["ctl-class-target"] = one(L, attrs='identifier="a"', cls=False).replace('<controller identifier="a"', '<controller identifier="a" customClass="IC" customModuleProvider="target"')
    d["ctl-class-module"] = one(L, attrs='identifier="a"', cls=False).replace('<controller identifier="a"', '<controller identifier="a" customClass="IC" customModule="Foo"')
    d["ctl-class-none"] = one(L, attrs='identifier="a"', cls=False).replace('<controller identifier="a"', '<controller identifier="a" customClass="IC"')
    d["ctl-class-target-mod"] = one(L, attrs='identifier="a"', cls=False).replace('<controller identifier="a"', '<controller identifier="a" customClass="IC" customModule="Foo" customModuleProvider="target"')
    d["ctl-no-class"] = one(L, attrs='identifier="a"', cls=False)
    d["ctl-no-identifier"] = one(L, attrs="")
    d["ctl-hosting"] = doc(scene(0, '                <hostingController identifier="a" id="cc00-aa-001" customClass="InterfaceController" customModule="WatchExt"/>\n'))
    for n, icon in enumerate(["accept", "add", "block", "decline", "info", "maybe", "more", "mute", "pause", "play", "repeat", "resume", "share", "shuffle", "speaker", "trash"]):
        d[f"menu-icon-{icon}"] = one(L, extra=f'<menu key="menu" id="m1"><items><menuItem title="Item" icon="{icon}" id="mi1"><connections><action selector="go" destination="cc00-aa-001" id="ma1"/></connections></menuItem></items></menu>')
    d["menu-image"] = one(L, extra='<menu key="menu" id="m1"><items><menuItem title="Item" image="pic" id="mi1"><connections><action selector="go" destination="cc00-aa-001" id="ma1"/></connections></menuItem></items></menu>')
    d["menu-two"] = one(L, extra='<menu key="menu" id="m1"><items><menuItem title="A" icon="add" id="mi1"><connections><action selector="a" destination="cc00-aa-001" id="ma1"/></connections></menuItem><menuItem title="B" icon="trash" id="mi2"><connections><action selector="b" destination="cc00-aa-001" id="ma2"/></connections></menuItem></items></menu>')
    d["menu-no-action"] = one(L, extra='<menu key="menu" id="m1"><items><menuItem title="A" icon="add" id="mi1"/></items></menu>')
    d["menu-empty"] = one(L, extra='<menu key="menu" id="m1"/>')
    # 5. connections: actions, outlets, segues, gestures, tables
    ACT = '<connections><action selector="tap:" destination="cc00-aa-001" id="a1"/></connections>'
    for t in ("button", "group", "imageView", "switch", "slider", "label", "map", "movie", "picker", "table", "timer"):
        d[f"action-{t}"] = one(item(t, 1, inner=ACT))
    d["action-twice"] = one('<button alignment="left" title="B" id="e1"><connections><action selector="a" destination="cc00-aa-001" id="a1"/><action selector="b" destination="cc00-aa-001" id="a2"/><action selector="c" destination="cc00-aa-001" id="a3"/></connections></button>')
    for t in TYPES:
        if t == "dateLabel": continue
        d[f"outlet-{t}"] = one(item(t, 1), conn='<outlet property="p" destination="e1" id="o1"/>')
    d["outlet-two"] = one('<label alignment="left" text="T" id="e1"/><label alignment="left" text="U" id="e2"/>', conn='<outlet property="p" destination="e1" id="o1"/><outlet property="q" destination="e2" id="o2"/>')
    d["outlet-nested"] = one('<group width="1" alignment="left" id="g1"><items><label alignment="left" text="T" id="e1"/></items></group>', conn='<outlet property="p" destination="e1" id="o1"/>')
    d["outlet-group-and-action"] = one('<button alignment="left" title="B" id="e1"><connections><action selector="tap" destination="cc00-aa-001" id="a1"/></connections></button>', conn='<outlet property="p" destination="e1" id="o1"/>')
    PUSH = '<connections><segue destination="cc01-aa-001" kind="push" id="sg1"/></connections>'
    B = ctrl(1, '<label alignment="left" text="T" id="e9"/>', 'identifier="b"')
    for k, kind, ident in [("push", "push", ""), ("push-id", "push", ' identifier="go"'), ("modal", "modal", ""), ("modal-id", "modal", ' identifier="go"')]:
        for t in ("button", "group", "switch", "table", "separator", "map"):
            d[f"segue-{k}-{t}"] = doc(ctrl(0, item(t, 1, inner=f'<connections><segue destination="cc01-aa-001" kind="{kind}"{ident} id="sg1"/></connections>'), 'identifier="a"') + B)
    d["segue-push-action"] = doc(ctrl(0, '<button alignment="left" title="B" id="e1"><connections><action selector="tap" destination="cc00-aa-001" id="a1"/><segue destination="cc01-aa-001" kind="push" id="sg1"/></connections></button>', 'identifier="a"') + B)
    d["segue-two"] = doc(ctrl(0, '<button alignment="left" title="B" id="e1"><connections><segue destination="cc01-aa-001" kind="push" id="sg2"/></connections></button><button alignment="left" title="B" id="e2"><connections><segue destination="cc01-aa-001" kind="modal" id="sg1"/></connections></button>', 'identifier="a"') + B)
    d["segue-target-noident"] = doc(ctrl(0, '<button alignment="left" title="B" id="e1"><connections><segue destination="cc01-aa-001" kind="push" id="sg1"/></connections></button>', 'identifier="a"') + ctrl(1, '<label alignment="left" text="T" id="e9"/>', ''))
    d["segue-self"] = one('<button alignment="left" title="B" id="e1"><connections><segue destination="cc00-aa-001" kind="push" id="sg1"/></connections></button>')
    d["segue-chain"] = doc(ctrl(0, '<button alignment="left" title="B" id="e1"><connections><segue destination="cc01-aa-001" kind="push" id="sg1"/></connections></button>', 'identifier="a"') + ctrl(1, '<button alignment="left" title="C" id="e2"><connections><segue destination="cc02-aa-001" kind="push" id="sg2"/></connections></button>', 'identifier="b"') + ctrl(2, '<label alignment="left" text="T" id="e9"/>', 'identifier="c"'))
    d["segue-cycle"] = doc(ctrl(0, '<button alignment="left" title="B" id="e1"><connections><segue destination="cc01-aa-001" kind="push" id="sg1"/></connections></button>', 'identifier="a"') + ctrl(1, '<button alignment="left" title="C" id="e2"><connections><segue destination="cc00-aa-001" kind="push" id="sg2"/></connections></button>', 'identifier="b"'))
    NEXT = lambda n, dst: f'<segue destination="cc{dst:02d}-aa-001" kind="relationship" relationship="nextPage" id="sgp{n}"/>'
    d["pages-two"] = doc(ctrl(0, L, 'identifier="a"', conn=NEXT(1, 1)) + ctrl(1, L.replace("e1", "e2"), 'identifier="b"'))
    d["pages-three"] = doc(ctrl(0, L, 'identifier="a"', conn=NEXT(1, 1)) + ctrl(1, L.replace("e1", "e2"), 'identifier="b"', conn=NEXT(2, 2)) + ctrl(2, L.replace("e1", "e3"), 'identifier="c"'))
    d["pages-push-target"] = doc(ctrl(0, '<button alignment="left" title="B" id="e1"><connections><segue destination="cc02-aa-001" kind="push" id="sg1"/></connections></button>', 'identifier="a"', conn=NEXT(1, 1)) + ctrl(1, L.replace("e1", "e2"), 'identifier="b"') + ctrl(2, L.replace("e1", "e3"), 'identifier="c"'))
    d["pages-unreachable-id"] = doc(ctrl(0, L, 'identifier="a"') + ctrl(1, L.replace("e1", "e2"), 'identifier="b"'))
    d["pages-unreachable-noid"] = doc(ctrl(0, L, 'identifier="a"') + ctrl(1, L.replace("e1", "e2"), ""))
    d["pages-third-unreachable"] = doc(ctrl(0, L, 'identifier="a"', conn=NEXT(1, 1)) + ctrl(1, L.replace("e1", "e2"), 'identifier="b"') + ctrl(2, L.replace("e1", "e3"), 'identifier="c"'))
    d["pages-noid-entry"] = doc(ctrl(0, L, "", conn=NEXT(1, 1)) + ctrl(1, L.replace("e1", "e2"), ""))
    # no entry point: ibtool warns and writes what it can
    for n, (name, body) in enumerate([("noentry-one", ctrl(0, L, 'identifier="a"')), ("noentry-two", ctrl(0, L, 'identifier="a"') + ctrl(1, L.replace("e1", "e2"), 'identifier="b"')),
                                       ("noentry-noid", ctrl(0, L, "")), ("noentry-id-only", ctrl(0, "", 'identifier="a"', cls=False)), ("noentry-none", "")]):
        d[name] = doc(body).replace(' initialViewController="cc00-aa-001"', "")
    for k, ex in [("tap", ""), ("tap2", ' numberOfTapsRequired="2"'), ("tap0", ' numberOfTapsRequired="0"'), ("tap-off", ' enabled="NO"'), ("tap-cancel", ' cancelsTouchesInView="NO"'), ("tap-dbegan", ' delaysTouchesBegan="YES"'),
                  ("tap-dend", ' delaysTouchesEnded="NO"'), ("tap-user", ' userLabel="X"')]:
        d[f"gesture-{k}"] = one(f'<label alignment="left" text="T" id="l1"><gestureRecognizers><tapGestureRecognizer{ex} id="t1"><connections><action selector="go:" destination="cc00-aa-001" id="ga1"/></connections></tapGestureRecognizer></gestureRecognizers></label>')
    for tag, ex in [("panGestureRecognizer", ""), ("swipeGestureRecognizer", ""), ("swipeGestureRecognizer", ' direction="2"'), ("swipeGestureRecognizer", ' direction="4"'), ("swipeGestureRecognizer", ' direction="8"'),
                    ("longPressGestureRecognizer", ""), ("longPressGestureRecognizer", ' minimumPressDuration="1.5" delaysTouchesBegan="YES"')]:
        d[f"gesture-{tag[:-17]}{ex.replace(' ', '-').replace('=', '').replace(chr(34), '')}"] = one(f'<label alignment="left" text="T" id="l1"><gestureRecognizers><{tag}{ex} id="t1"><connections><action selector="go:" destination="cc00-aa-001" id="ga1"/></connections></{tag}></gestureRecognizers></label>')
    d["gesture-no-action"] = one('<label alignment="left" text="T" id="l1"><gestureRecognizers><tapGestureRecognizer id="t1"/></gestureRecognizers></label>')
    d["gesture-outlet"] = one('<label alignment="left" text="T" id="l1"><gestureRecognizers><tapGestureRecognizer id="t1"><connections><action selector="go:" destination="cc00-aa-001" id="ga1"/></connections></tapGestureRecognizer></gestureRecognizers></label>', conn='<outlet property="gr" destination="t1" id="o1"/>')
    d["gesture-two"] = one('<label alignment="left" text="T" id="l1"><gestureRecognizers><tapGestureRecognizer id="t1"><connections><action selector="a:" destination="cc00-aa-001" id="ga1"/></connections></tapGestureRecognizer><panGestureRecognizer id="t2"><connections><action selector="b:" destination="cc00-aa-001" id="ga2"/></connections></panGestureRecognizer></gestureRecognizers></label>')
    d["gesture-group"] = one('<group alignment="left" id="g1"><gestureRecognizers><tapGestureRecognizer id="t1"><connections><action selector="go:" destination="cc00-aa-001" id="ga1"/></connections></tapGestureRecognizer></gestureRecognizers></group>')
    # tables
    def tbl(rows, attrs_="", conn="", extra_ctl=""):
        return doc(ctrl(0, f'<table alignment="left"{attrs_} id="t1"><items>{rows}</items></table>', 'identifier="a"', conn=conn) + extra_ctl)
    G1 = '<group key="rootItem" width="1" alignment="left" id="g1"%s</group>'
    d["table-row"] = tbl('<tableRow identifier="row" id="r1"><group key="rootItem" width="1" alignment="left" id="g1"/></tableRow>')
    d["table-row-items"] = tbl('<tableRow identifier="row" id="r1"><group key="rootItem" width="1" alignment="left" id="g1"><items><label alignment="left" text="T" id="e2"/></items></group></tableRow>')
    d["table-row-class"] = tbl('<tableRow identifier="row" id="r1" customClass="RowController" customModule="WatchExt"><group key="rootItem" width="1" alignment="left" id="g1"/></tableRow>')
    d["table-row-class-target"] = tbl('<tableRow identifier="row" id="r1" customClass="RowController" customModuleProvider="target"><group key="rootItem" width="1" alignment="left" id="g1"/></tableRow>')
    d["table-row-selectable"] = tbl('<tableRow identifier="row" id="r1" selectable="NO"><group key="rootItem" width="1" alignment="left" id="g1"/></tableRow>')
    d["table-row-both"] = tbl('<tableRow identifier="row" id="r1" customClass="RowController" customModule="WatchExt" selectable="NO"><group key="rootItem" width="1" alignment="left" id="g1"/></tableRow>')
    d["table-row-noident"] = tbl('<tableRow id="r1"><group key="rootItem" width="1" alignment="left" id="g1"/></tableRow>')
    d["table-row-two"] = tbl('<tableRow identifier="row1" id="r1"><group key="rootItem" width="1" alignment="left" id="g1"/></tableRow><tableRow identifier="row2" id="r2"><group key="rootItem" alignment="left" id="g2"/></tableRow>')
    d["table-row-no-root"] = tbl('<tableRow identifier="row" id="r1"/>')
    d["table-row-group-without-key"] = tbl('<tableRow identifier="row" id="r1"><group width="1" alignment="left" id="g1"/></tableRow>')
    d["table-row-outlet"] = tbl('<tableRow identifier="row" id="r1"><group key="rootItem" width="1" alignment="left" id="g1"/><connections><outlet property="grp" destination="g1" id="o1"/></connections></tableRow>')
    d["table-row-outlet-label"] = tbl('<tableRow identifier="row" id="r1"><group key="rootItem" width="1" alignment="left" id="g1"><items><label alignment="left" text="T" id="e2"/></items></group><connections><outlet property="lbl" destination="e2" id="o1"/></connections></tableRow>')
    for t in ("label", "button", "imageView", "separator", "switch", "slider", "timer", "dateLabel", "map", "picker", "movie", "activity"):
        d[f"table-row-root-{t}"] = tbl(f'<tableRow identifier="row" id="r1">{item(t, 2).replace("<" + t + " ", "<" + t + " key=" + chr(34) + "rootItem" + chr(34) + " ", 1)}</tableRow>')
    d["table-row-margins"] = tbl('<tableRow identifier="row" id="r1"><group key="rootItem" width="1" alignment="left" id="g1"><edgeInsets key="margins" left="1" right="2" top="3" bottom="4"/></group></tableRow>')
    d["table-row-segue"] = tbl('<tableRow identifier="row" id="r1"><group key="rootItem" width="1" alignment="left" id="g1"><connections><segue destination="cc01-aa-001" kind="push" identifier="s" id="sg1"/></connections></group></tableRow>', extra_ctl=B)
    d["table-row-segue-modal"] = tbl('<tableRow identifier="row" id="r1"><group key="rootItem" alignment="left" id="g1"><connections><segue destination="cc01-aa-001" kind="modal" identifier="s" id="sg1"/></connections></group></tableRow>', extra_ctl=B)
    d["table-row-segue-class"] = tbl('<tableRow identifier="row" id="r1" customClass="RowController" customModule="WatchExt" selectable="NO"><group key="rootItem" width="1" alignment="left" id="g1"><connections><segue destination="cc01-aa-001" kind="push" identifier="s" id="sg1"/></connections></group></tableRow>', extra_ctl=B)
    d["table-two"] = one('<table alignment="left" id="t1"><items><tableRow identifier="row" id="r1"><group key="rootItem" width="1" alignment="left" id="g1"/></tableRow></items></table><table alignment="left" id="t2"><items><tableRow identifier="row" id="r2"><group key="rootItem" width="1" alignment="left" id="g2"/></tableRow></items></table>')
    d["table-empty"] = one('<table alignment="left" id="t1"/>')
    # notifications
    def note(items=None, cat="myCategory", conn_extra="", attrs_="", cat_inner="", extra="", dyn=""):
        items = items or '<label alignment="left" text="Alert" id="la1"/>'
        c = f'<notificationCategory key="notificationCategory" identifier="{cat}" id="nc1">{cat_inner}</notificationCategory>' if cat is not None else ""
        return doc(ctrl(0, L, 'identifier="a"') + scene(1, f'                <notificationController id="cc01-aa-001"{attrs_}><items>{items}</items>{extra}{c}<connections><outlet property="notificationAlertLabel" destination="la1" id="ou1"/>{conn_extra}</connections></notificationController>\n') + dyn)
    DYN = scene(2, '                <controller id="cc02-aa-001" customClass="NotificationController" customModule="WatchExt"/>\n')
    d["notify-base"] = note()
    d["notify-sash"] = note(cat_inner='<color key="sashColor" red="0.8" green="0.4" blue="1" alpha="1" colorSpace="calibratedRGB"/>')
    d["notify-title-colour"] = note(cat_inner='<color key="titleColor" red="0.8" green="0.4" blue="1" alpha="1" colorSpace="calibratedRGB"/>')
    d["notify-both-colours"] = note(cat_inner='<color key="sashColor" white="0.5" alpha="1" colorSpace="calibratedWhite"/><color key="titleColor" red="0.8" green="0.4" blue="1" alpha="1" colorSpace="calibratedRGB"/>')
    d["notify-dynamic"] = note(conn_extra='<segue destination="cc02-aa-001" kind="relationship" relationship="dynamicNotificationInterface" id="sgd1"/>', dyn=DYN)
    d["notify-dynamic-interactive"] = note(conn_extra='<segue destination="cc02-aa-001" kind="relationship" relationship="dynamicInteractiveNotificationInterface" id="sgd1"/>', dyn=DYN)
    d["notify-dynamic-both"] = note(conn_extra='<segue destination="cc02-aa-001" kind="relationship" relationship="dynamicNotificationInterface" id="sgd1"/><segue destination="cc03-aa-001" kind="relationship" relationship="dynamicInteractiveNotificationInterface" id="sgd2"/>', dyn=DYN + scene(3, '                <controller id="cc03-aa-001" customClass="NotificationController" customModule="WatchExt"/>\n'))
    d["notify-dynamic-items"] = note(conn_extra='<segue destination="cc02-aa-001" kind="relationship" relationship="dynamicNotificationInterface" id="sgd1"/>', dyn=scene(2, '                <controller id="cc02-aa-001" title="DT" customClass="NotificationController" customModule="WatchExt"><items><label alignment="left" text="D" id="d1"/></items></controller>\n'))
    d["notify-dynamic-no-class"] = note(conn_extra='<segue destination="cc02-aa-001" kind="relationship" relationship="dynamicNotificationInterface" id="sgd1"/>', dyn=scene(2, '                <controller id="cc02-aa-001"/>\n'))
    d["notify-dynamic-identifier"] = note(conn_extra='<segue destination="cc02-aa-001" kind="relationship" relationship="dynamicNotificationInterface" id="sgd1"/>', dyn=scene(2, '                <controller identifier="dd" id="cc02-aa-001" customClass="NotificationController" customModule="WatchExt"/>\n'))
    d["notify-label-attrs"] = note(items='<label alignment="center" width="1" text="Alert" numberOfLines="0" id="la1"><color key="textColor" white="0.5" alpha="1" colorSpace="calibratedWhite"/></label>')
    d["notify-nested-alert"] = note(items='<group width="1" alignment="left" id="gg1"><items><label alignment="left" text="Alert" id="la1"/></items></group>')
    d["notify-more-items"] = note(items='<label alignment="left" text="Alert" id="la1"/><separator alignment="left" id="s1"/><imageView alignment="left" id="i1"/><group width="1" alignment="left" id="g1"/>')
    d["notify-title-subtitle"] = note(items='<label alignment="left" text="Alert" id="la1"/><label alignment="left" text="T" id="lt1"/><label alignment="left" text="S" id="ls1"/>').replace('id="ou1"/>', 'id="ou1"/><outlet property="notificationTitleLabel" destination="lt1" id="ou8"/><outlet property="notificationSubtitleLabel" destination="ls1" id="ou7"/>', 1)
    for k, v in [("title", "T"), ("hidesWhenLoading", "NO"), ("spacing", "5"), ("alwaysBounce", "YES"), ("fullBounds", "YES"), ("fullScreen", "YES"), ("contentMode", "scaleAspectFit"), ("animationDuration", "0.5"), ("backgroundImage", "bg"), ("customClass", "NC"), ("userLabel", "UL")]:
        d[f"notify-ctl-{k}"] = note(attrs_=f' {k}="{v}"')
    d["notify-ctl-module"] = note(attrs_=' customClass="NC" customModule="WatchExt"')
    d["notify-ctl-bgcolour"] = note(extra='<color key="backgroundColor" red="1" green="0" blue="0" alpha="1" colorSpace="calibratedRGB"/>')
    d["notify-ctl-margins"] = note(extra='<edgeInsets key="margins" left="1" right="2" top="3" bottom="4"/>')
    d["notify-two-categories"] = doc(ctrl(0, L, 'identifier="a"') + scene(1, '                <notificationController id="cc01-aa-001"><items><label alignment="left" text="Alert" id="la1"/></items><notificationCategory key="notificationCategory" identifier="catA" id="nc1"/><connections><outlet property="notificationAlertLabel" destination="la1" id="ou1"/></connections></notificationController>\n')
                                     + scene(2, '                <notificationController id="cc02-aa-001"><items><label alignment="left" text="Alert" id="la2"/></items><notificationCategory key="notificationCategory" identifier="catB" id="nc2"/><connections><outlet property="notificationAlertLabel" destination="la2" id="ou2"/></connections></notificationController>\n'))
    d["notify-only"] = doc(scene(1, '                <notificationController id="cc01-aa-001"><items><label alignment="left" text="Alert" id="la1"/></items><notificationCategory key="notificationCategory" identifier="myCategory" id="nc1"/><connections><outlet property="notificationAlertLabel" destination="la1" id="ou1"/></connections></notificationController>\n')).replace(' initialViewController="cc00-aa-001"', "")
    # document and variation
    d["doc-colormatched"] = one(L, extra="").replace('useTraitCollections="YES"', 'useTraitCollections="YES" colorMatched="YES"', 1)
    d["doc-pageorientation"] = one(L).replace('useTraitCollections="YES"', 'useTraitCollections="YES" pageOrientation="vertical"', 1)
    d["doc-resources"] = one(L).replace("    </scenes>", '    </scenes>\n    <resources>\n        <image name="x" width="10" height="10"/>\n    </resources>')
    d["doc-canvas"] = one(L).replace("            </objects>\n        </scene>", '            </objects>\n            <point key="canvasLocation" x="1" y="2"/>\n        </scene>')
    d["doc-deployment"] = one(L).replace("    <scenes>", '    <deployment identifier="watchOS"/>\n    <scenes>', 1)
    two = '<group alignment="left" id="g0"><items><label alignment="left" text="One" id="e1"/><label alignment="left" text="Two" id="e2"/></items>%s</group>'
    d["variation-exclude"] = one(two % '<variation key="default"><mask key="items"><exclude reference="e2"/></mask></variation>')
    d["variation-attribute"] = one('<label alignment="left" text="One" id="e1" width="1"><variation key="default" width="0.5"/></label>')
    d["variation-text"] = one('<label alignment="left" text="One" id="e1"><variation key="default" text="Two"/></label>')
    d["variation-empty"] = one('<label alignment="left" text="One" id="e1"><variation key="default"/></label>')
    # documents that ibtool refuses
    d["refuse-duplicate-id"] = one('<label alignment="left" text="T" id="e1"/><label alignment="left" text="U" id="e1"/>')
    d["refuse-nested-table"] = one('<table alignment="left" id="t1"><items><tableRow identifier="row" id="r1"><table key="rootItem" alignment="left" id="t2"/></tableRow></items></table>')
    d["refuse-button-in-static-notification"] = note(items='<label alignment="left" text="Alert" id="la1"/><button alignment="left" title="B" id="b1"/>')
    d["refuse-same-outlet-twice"] = one('<label alignment="left" text="T" id="e1"/>', conn='<outlet property="a" destination="e1" id="o1"/><outlet property="b" destination="e1" id="o2"/>')
    d["refuse-notify-no-outlet"] = doc(ctrl(0, L, 'identifier="a"') + scene(1, '                <notificationController id="cc01-aa-001"><items><label alignment="left" text="Alert" id="la1"/></items><notificationCategory key="notificationCategory" identifier="c" id="nc1"/></notificationController>\n'))
    d["refuse-notify-no-category"] = doc(ctrl(0, L, 'identifier="a"') + scene(1, '                <notificationController id="cc01-aa-001"><items><label alignment="left" text="Alert" id="la1"/></items><connections><outlet property="notificationAlertLabel" destination="la1" id="ou1"/></connections></notificationController>\n'))
    d["refuse-segue-from-label"] = doc(ctrl(0, '<label alignment="left" text="L" id="e1"><connections><segue destination="cc01-aa-001" kind="push" id="sg1"/></connections></label>', 'identifier="a"') + B)
    return d


def main(out=OUT):
    os.makedirs(out, exist_ok=True)
    ds = docs()
    for n, t in sorted(ds.items()):
        with open(os.path.join(out, n + ".storyboard"), "w", encoding="utf-8") as f: f.write(t)
    print(len(ds), "documents in", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else OUT)
