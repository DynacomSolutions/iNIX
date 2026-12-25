#!/usr/bin/env python3
"""Writes the Auto Layout fixtures of examples/ib-fixtures/mac-layout-hmukin: python3 -I scripts/ib/gen_fixtures_mac_layout.py [OUT_DIR]
Every document is one of ours. ibtool solves the constraints of a macOS document again before it writes the nib, so the frames in these documents are wrong on purpose: only a compiler with the same
layout rules (aklayout.py, aksizes.py, aktile.py) writes the same nib. Each control has three markers at the edges of its alignment rectangle and at its baselines."""
import os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "..", "examples", "ib-fixtures", "mac-layout-hmukin")
HEAD = ('<?xml version="1.0" encoding="UTF-8"?>\n<document type="com.apple.InterfaceBuilder3.Cocoa.{kind}" version="3.0" toolsVersion="{tools}" targetRuntime="MacOSX.Cocoa" propertyAccessControl="none" useAutolayout="YES"{more}>\n'
        '    <dependencies>\n        <deployment identifier="macosx"/>\n        <plugIn identifier="com.apple.InterfaceBuilder.CocoaPlugin" version="{tools}"/>\n    </dependencies>\n')
OWNER = '<customObject id="-2" userLabel="File\'s Owner" customClass="NSObject"/><customObject id="-1" userLabel="First Responder" customClass="FirstResponder"/><customObject id="-3" userLabel="Application" customClass="NSObject"/>\n'
T = 'translatesAutoresizingMaskIntoConstraints="NO"'
MAX, FULL, NONE = ('<autoresizingMask key="autoresizingMask"%s/>' % s for s in (' flexibleMaxX="YES" flexibleMinY="YES"', ' widthSizable="YES" heightSizable="YES"', ""))
SYS = lambda key, name: f'<color key="{key}" name="{name}" catalog="System" colorSpace="catalog"/>'
INK, PAPER = SYS("textColor", "labelColor"), SYS("backgroundColor", "textBackgroundColor")
PUSH, CHECK = 'pushIn="YES" lightByBackground="YES" lightByGray="YES"', 'changeContents="YES" doesNotDimImage="YES" lightByContents="YES"'
SIZES = {"r": "", "s": ' controlSize="small"', "m": ' controlSize="mini"', "l": ' controlSize="large"'}
FONT = {"r": "system", "s": "smallSystem", "m": "miniSystem", "l": "system"}


def fr(x, y, w, h, key="frame"): return f'<rect key="{key}" x="{x}" y="{y}" width="{w}" height="{h}"/>'


class Doc:
    """A document in the making: numbers its constraints."""
    def __init__(s): s.n = 0

    def con(s, a, b=None, k=0, rel=None, pr=None, m=None, sym=False):
        """a, b: "item.attribute"; Interface Builder leaves out the item of a when it is the owner of the constraint"""
        s.n += 1; i1, _, a1 = a.rpartition("."); i2, _, a2 = (b or "").rpartition("."); assert b is None or i2, b
        q = [("firstItem", i1), ("firstAttribute", a1), ("secondItem", i2), ("secondAttribute", a2), ("relation", {"<": "lessThanOrEqual", ">": "greaterThanOrEqual"}.get(rel)), ("constant", k or None), ("multiplier", m), ("priority", pr), ("symbolic", "YES" if sym else None)]
        return "<constraint " + " ".join(f'{n}="{v}"' for n, v in q if v not in (None, "")) + f' id="q{s.n:03d}"/>'

    def pin(s, i, x, y, to="root"): return s.con(f"{i}.leading", f"{to}.leading", x) + s.con(f"{i}.top", f"{to}.top", y)

    def size(s, w=None, h=None): return (s.con("width", k=w) if w is not None else "") + (s.con("height", k=h) if h is not None else "")

    def box(s, i, w=None, h=None, frame=(3, 5, 40, 40), subs="", cs="", more=""):
        """A plain view without a size of its own."""
        cs = s.size(w, h) + cs
        return f'<customView {more} {T} id="{i}">{fr(*frame)}' + (f"<subviews>{subs}</subviews>" if subs else "") + (f"<constraints>{cs}</constraints>" if cs else "") + "</customView>"

    def edges(s, i, to="root", k=20): return s.pin(i, k, k, to) + s.con(f"{to}.trailing", f"{i}.trailing", k) + s.con(f"{to}.bottom", f"{i}.bottom", k)


def root(subs, cs, w=600, h=400, tag="customView", more='id="root"', mask=NONE): return f'<{tag} {more}>{fr("0.0", "0.0", w, h)}{mask}<subviews>{subs}</subviews><constraints>{cs}</constraints></{tag}>'
def xib(*tops, tools="23504", more=' customObjectInstantitationMethod="direct"', images=""): return HEAD.format(kind="XIB", tools=tools, more=more) + "<objects>" + OWNER + "\n".join(tops) + "\n</objects>" + images + "\n</document>\n"


# ---- controls ----------------------------------------------------------------------------------------------------------------------------
def view(i, tag, attrs, inner="", frame=(7, 9, 33, 44)): return f'<{tag} {attrs} {T} id="{i}">{fr(*frame)}{inner}</{tag}>'
def font(s): return f'<font key="font" {s}/>'
def meta(z): return font(f'metaFont="{FONT[z]}"')
SYSTEM = font('metaFont="system"')


def label(i, text="Label", f='metaFont="system"', cell='lineBreakMode="clipping"', hug=(251, 750), comp=(750, 750), more="", frame=(7, 9, 33, 44)):
    p = f'horizontalHuggingPriority="{hug[0]}" verticalHuggingPriority="{hug[1]}" horizontalCompressionResistancePriority="{comp[0]}" verticalCompressionResistancePriority="{comp[1]}" {more}'
    return view(i, "textField", p, f'<textFieldCell key="cell" {cell} title="{text}" id="{i}-c">{font(f)}{INK}{PAPER}</textFieldCell>', frame)


KINDS = {"push": ("push", "rounded", "Button", "center", PUSH, ""), "check": ("check", "regularSquare", "Check", "left", CHECK, ' imagePosition="left" state="on"'), "radio": ("radio", "regularSquare", "Radio", "left", CHECK, ' imagePosition="left"'),
         "square": ("square", "shadowlessSquare", "Square", "center", PUSH, ' imagePosition="overlaps" lineBreakMode="truncatingTail"'), "small": ("smallSquare", "smallSquare", "Add", "center", PUSH, ' imagePosition="overlaps" lineBreakMode="truncatingTail"'),
         "help": ("help", "helpButton", "", "center", PUSH, ""), "rrect": ("roundRect", "roundedRect", "Rounded", "center", PUSH, ""), "rtext": ("roundTextured", "texturedRounded", "Textured", "center", PUSH, ""),
         "recess": ("recessed", "recessed", "Recessed", "center", PUSH + ' changeBackground="YES" changeGray="YES"', ""), "tri": ("disclosureTriangle", "disclosure", "", "left", 'pushIn="YES" changeBackground="YES" changeGray="YES" lightByContents="YES"', ' imagePosition="only"'),
         "disc": ("disclosure", "roundedDisclosure", "", "center", PUSH, "")}


def button(i, kind="push", z="r", title=None, f=None, more='verticalHuggingPriority="750"', cell="", frame=(7, 9, 33, 44)):
    ty, bezel, text, al, on, extra = KINDS[kind]; border = "" if kind in ("check", "radio") else ' borderStyle="border"'
    return view(i, "button", more, f'<buttonCell key="cell" type="{ty}" title="{text if title is None else title}" bezelStyle="{bezel}" alignment="{al}"{border} imageScaling="proportionallyDown" inset="2"{extra}{SIZES[z]} {cell} id="{i}-c"><behavior key="behavior" {on}/>{font(f) if f else meta(z)}</buttonCell>', frame)


def pop(i, z="r", items=("One", "Second item"), down=False, bezel="rounded"):
    its = "".join(f'<menuItem title="{t}" id="{i}-i{j}"/>' for j, t in enumerate(items)); sel = 'pullsDown="YES"' if down else f'selectedItem="{i}-i0"'
    return view(i, "popUpButton", 'verticalHuggingPriority="750"', f'<popUpButtonCell key="cell" type="push" title="{items[0]}" bezelStyle="{bezel}" alignment="left" lineBreakMode="truncatingTail" state="on" borderStyle="borderAndBezel" imageScaling="proportionallyDown" inset="2"{SIZES[z]} {sel} id="{i}-c">'
                f'<behavior key="behavior" {PUSH}/>{meta(z)}<menu key="menu" id="{i}-m"><items>{its}</items></menu></popUpButtonCell>')


EDIT = 'scrollable="YES" lineBreakMode="clipping" selectable="YES" editable="YES" sendsActionOnEndEditing="YES"'
def field(i, tag="textField", z="r", text="Text", edit=True, line='borderStyle="bezel" drawsBackground="YES"', frame=(7, 9, 33, 44), more='verticalHuggingPriority="750"'):
    a = (EDIT if edit else EDIT.replace(' selectable="YES" editable="YES"', "")) + " " + line + SIZES[z] + (' bezelStyle="round" usesSingleLineMode="YES"' if tag == "searchField" else "")
    return view(i, tag, more, f'<{tag}Cell key="cell" {a} title="{text}" id="{i}-c">{meta(z)}{INK}{PAPER}' + ("<objectValues/>" if tag == "comboBox" else "") + f"</{tag}Cell>", frame)


def slider(i, z="r", upright=False, ticks="", more=""): return view(i, "slider", ('horizontal' if upright else 'vertical') + f'HuggingPriority="750" {more}', f'<sliderCell key="cell"{SIZES[z]} continuous="YES" alignment="left" maxValue="100" doubleValue="50" {ticks} sliderType="linear" id="{i}-c"/>', (7, 9, 24, 60) if upright else (7, 9, 60, 24))


def others(z):
    """The controls whose size depends on the control size alone."""
    seg = '<segments><segment label="One" width="40"/><segment label="Two" width="60" selected="YES" tag="1"/></segments>'
    return [view("{i}", "stepper", 'horizontalHuggingPriority="750" verticalHuggingPriority="750"', f'<stepperCell key="cell"{SIZES[z]} continuous="YES" alignment="left" maxValue="100" id="{{i}}-c"/>'),
            view("{i}", "segmentedControl", 'verticalHuggingPriority="750"', f'<segmentedCell key="cell"{SIZES[z]} borderStyle="border" alignment="left" style="rounded" trackingMode="selectOne" id="{{i}}-c">{meta(z)}{seg}</segmentedCell>')]


def progress(i, z="r", spin=False): return view(i, "progressIndicator", 'wantsLayer="YES" maxValue="100" ' + ('horizontalHuggingPriority="750" verticalHuggingPriority="750" displayedWhenStopped="NO" indeterminate="YES" style="spinning"' if spin else 'verticalHuggingPriority="750" doubleValue="20" style="bar"') + SIZES[z])


def sheet(items, pitch=60, w=900):
    """Controls below each other at x = 20: only their own size and the markers tell where things are. A control without a width of its own is 90 wide."""
    d, subs, cs = Doc(), "", ""; h = 40 + pitch * len(items)
    for n, x in enumerate(items):
        i, y, wide = f"c{n:02d}", 20 + pitch * n, None
        if isinstance(x, tuple): x, wide = x
        x = x.replace("{i}", i); subs += x if wide is None else re.sub(r"</(\w+)>$", lambda m: f"<constraints>{d.con('width', k=wide)}</constraints></{m[1]}>", x); cs += d.pin(i, 20, y)
        for j, at in enumerate(("bottom", "firstBaseline", "baseline")):
            m = f"{i}m{j}"; subs += d.box(m, 4, 4, (500 + 20 * j, h - y - 30, 4, 4)); cs += d.con(f"{m}.top", f"{i}.{at}") + (d.con(f"{m}.leading", f"{i}.trailing") if j == 0 else d.con(f"{m}.leading", "root.leading", 500 + 20 * j))
    return xib(root(subs, cs, w, h))


# ---- constraints -------------------------------------------------------------------------------------------------------------------------
def attributes():
    d = Doc(); c = d.con
    subs = "".join([d.box("a", 100, 40), d.box("b", cs=c("width", "a.width", 8, m="0.5")), d.box("c", 60, cs=c("height", "c.width", m="2")), d.box("d", 77, 33), d.box("e", h=21), d.box("f", 30, 30), d.box("g", h=12), d.box("h", h=14, cs=c("width", "h.height", m="7:2"))])
    cs = d.pin("a", 20, 20) + c("b.left", "a.right", 10) + c("b.top", "a.top") + c("b.height", "a.height") + c("right", "c.right", 20) + c("bottom", "c.bottom", 20) + c("d.centerX", "root.centerX", 12.5) + c("d.centerY", "root.centerY", -7) + c("e.leading", "a.leading") + c("d.leading", "e.trailing", 8)
    cs += c("e.top", "a.bottom", 8) + c("f.centerX", "root.centerX", m="1.5") + c("f.top", "root.bottom", m="0.25") + c("g.leading", "root.leading", 33) + c("g.width", "root.width", m="1:3") + c("bottom", "g.bottom", 60) + c("h.trailing", "root.trailing", m="0.8") + c("h.centerY", "f.centerY", 50)
    return xib(root(subs, cs))


def priorities():
    d = Doc(); c = d.con
    subs = d.box("a", h=20, cs=c("width", k=80, rel=">") + c("width", k=120, rel="<", pr="750") + c("width", k=200, pr="500")) + d.box("b", h=20, cs=c("width", k=300, pr="250") + c("width", k=100, rel=">")) + d.box("e", h=20, cs=c("width", k=90, pr="999") + c("width", k=70, pr="998"))
    subs += d.box("f", h=20, cs=c("width", k=500, rel=">", pr="400")) + d.box("g", 50, 20) + d.box("h", 50, 20)
    cs = d.pin("a", 20, 20) + c("b.leading", "a.trailing", 8, rel=">") + c("trailing", "b.trailing", 20) + c("b.top", "a.top") + d.pin("e", 20, 60) + d.pin("f", 20, 100) + c("trailing", "f.trailing", 200, rel=">") + c("f.trailing", "e.trailing", 40, pr="100")
    cs += d.pin("g", 20, 140) + c("h.leading", "g.trailing", 30, pr="250") + c("h.leading", "g.trailing", 10, rel="<", pr="600") + c("h.top", "g.top")
    return xib(root(subs, cs))


def symbolic():
    d = Doc(); c = d.con; subs = d.box("a", 80, 30) + d.box("b", h=30) + label("l", "Name:") + field("t") + button("ok", title="OK")
    cs = c("a.leading", "root.leading", sym=True, k=20) + c("a.top", "root.top", sym=True, k=20) + c("b.leading", "a.trailing", sym=True, k=8) + c("trailing", "b.trailing", sym=True, k=20) + c("b.top", "a.top") + c("l.leading", "a.leading") + c("t.leading", "l.trailing", sym=True, k=8) + c("trailing", "t.trailing", sym=True, k=20)
    cs += c("t.top", "a.bottom", sym=True, k=8) + c("l.firstBaseline", "t.firstBaseline") + c("bottom", "ok.bottom", sym=True, k=20) + c("trailing", "ok.trailing", sym=True, k=20)
    return xib(root(subs, cs))


def rows():
    """Labels, fields and buttons that share a width that is too small or too large: the hugging and compression priorities decide."""
    d = Doc(); c = d.con; subs = cs = ""
    for n, (w, ha, hb, ca, cb) in enumerate(((300, 251, 250, 750, 750), (300, 250, 251, 750, 750), (90, 251, 251, 750, 749), (90, 251, 251, 740, 750), (300, 251, 249, 490, 750), (60, 260, 251, 1000, 200))):
        i = f"r{n}"; inner = label(i + "a", "A label", hug=(ha, 750), comp=(ca, 750)) + label(i + "b", "Another label", hug=(hb, 750), comp=(cb, 750))
        subs += d.box(i, w, 30, (3, 5, w, 30), inner, d.pin(i + "a", 0, 4, i) + c(f"{i}b.leading", f"{i}a.trailing", 8) + c(f"{i}b.firstBaseline", f"{i}a.firstBaseline") + c("trailing", f"{i}b.trailing")); cs += d.pin(i, 20, 20 + 40 * n)
    subs += label("n", "Name:", hug=(252, 750)) + field("t") + button("go", title="Go") + slider("s") + label("v", "100 %")
    cs += d.pin("n", 20, 270) + c("t.leading", "n.trailing", 8) + c("t.firstBaseline", "n.firstBaseline") + c("go.leading", "t.trailing", 12) + c("go.centerY", "t.centerY") + c("trailing", "go.trailing", 20)
    cs += c("s.leading", "n.leading") + c("s.top", "n.bottom", 20) + c("v.leading", "s.trailing", 8) + c("v.centerY", "s.centerY") + c("trailing", "v.trailing", 20)
    return xib(root(subs, cs))


LONG = "Some words that do not fit into one line of a narrow label"
def wrapping():
    d = Doc(); c = d.con; w = 'lineBreakMode="wordWrapping"'; subs = cs = ""; y = 20
    for n, (a, wide) in enumerate((('preferredMaxLayoutWidth="120"', None), ('preferredMaxLayoutWidth="200"', None), ('setsMaxLayoutWidthAtFirstLayout="YES"', 150), ("", 150), ('setsMaxLayoutWidthAtFirstLayout="YES"', 260), ('preferredMaxLayoutWidth="96"', 180))):
        i = f"w{n}"; subs += label(i, LONG, cell=w, more=a, comp=(250, 750)) + d.box(i + "m", 4, 4); cs += d.pin(i, 20, y) + (c(f"{i}.width", k=wide) if wide else "") + c(f"{i}m.top", f"{i}.bottom") + c(f"{i}m.leading", f"{i}.trailing"); y += 90
    return xib(root(subs, cs, 600, y))


def growing():
    """The constraints ask for more height and width than the document's root view has."""
    d = Doc(); c = d.con; subs = d.box("a", 340, 120) + label("l", "Below")
    cs = d.pin("a", 20, 20) + c("trailing", "a.trailing", 20) + c("l.top", "a.bottom", 12) + c("l.leading", "a.leading") + c("bottom", "l.bottom", 20)
    return xib(root(subs, cs, 380, 188))


def masks():
    """Views without constraints in a container that the constraints make larger or smaller: the autoresizing masks share the change."""
    d = Doc(); parts = ("flexibleMinX", "widthSizable", "flexibleMaxX", "flexibleMinY", "heightSizable", "flexibleMaxY"); subs = cs = ""
    for n, (w, h) in enumerate(((260, 180), (120, 80))):
        kids = "".join(f'<customView id="m{n}{k:02d}">{fr(20 + 7 * k, 10 + 5 * k, 60, 30)}<autoresizingMask key="autoresizingMask"' + "".join(f' {p}="YES"' for j, p in enumerate(parts) if on >> j & 1) + "/></customView>" for k, on in enumerate((0, 36, 9, 18, 27, 63, 45, 21, 50, 12)))
        subs += d.box(f"p{n}", w, h, (30, 30, 200, 140), kids); cs += d.pin(f"p{n}", 20 + 280 * n, 20)
    return xib(root(subs, cs))


# ---- containers --------------------------------------------------------------------------------------------------------------------------
OPEN = "3.4028234663852886e+38"
def stack(i, kids, cs="", flat=True, al="centerY", dist="fill", gap=None, spaces=None, hug=("249.99998474121094", "249.99998474121094"), inner="", frame=(3, 5, 222, 111)):
    n = len(kids); g = "" if gap is None else f' spacing="{gap}"'
    return (f'<stackView distribution="{dist}" orientation="{"horizontal" if flat else "vertical"}" alignment="{al}"{g} horizontalStackHuggingPriority="{hug[0]}" verticalStackHuggingPriority="{hug[1]}" detachesHiddenViews="YES" {T} id="{i}">{fr(*frame)}{inner}<subviews>{"".join(kids)}</subviews>'
            + (f"<constraints>{cs}</constraints>" if cs else "") + "<visibilityPriorities>" + '<integer value="1000"/>' * n + "</visibilityPriorities><customSpacing>" + "".join(f'<real value="{OPEN if q is None else q}"/>' for q in spaces or [None] * n) + "</customSpacing></stackView>")


def stacks(which):
    d = Doc(); subs = cs = ""; y = 20; three = lambda p: [d.box(p + "a", 40, 20), d.box(p + "b", 60, 34), d.box(p + "c", 25, 12)]; lab = lambda p: [label(p + "a", "First"), label(p + "b", "Second", 'metaFont="system" size="17"'), button(p + "c", title="Third")]
    if which == "fill": rows_ = [("s0", dict(kids=three("a"), al="top")), ("s1", dict(kids=three("b"), al="bottom", gap=20)), ("s2", dict(kids=lab("c"), al="firstBaseline")), ("s3", dict(kids=lab("d"), al="centerY")), ("s4", dict(kids=three("e"), al="centerX", flat=False)), ("s5", dict(kids=lab("f"), al="leading", flat=False, gap=3))]
    elif which == "gaps": rows_ = [("s0", dict(kids=three("a"), spaces=[30, None, None])), ("s1", dict(kids=three("b"), inner='<edgeInsets key="edgeInsets" left="11" right="7" top="5" bottom="3"/>')),
                                   ("s2", dict(kids=[d.box("ca", 40, 20), d.box("cb", 60, 34, more='hidden="YES"'), d.box("cc", 25, 12)])), ("s3", dict(kids=lab("d"), al="trailing", flat=False, spaces=[None, 21, None]))]
    else: rows_ = [("s0", dict(kids=three("a"), dist="equalSpacing", cs=d.con("width", k=300))), ("s1", dict(kids=three("b"), dist="equalCentering", cs=d.con("width", k=300))), ("s2", dict(kids=[label("ca", "One"), label("cb", "Twenty-two"), label("cc", "3")], dist="fillEqually", cs=d.con("width", k=300))),
                   ("s3", dict(kids=[label("da", "One", hug=(250, 750)), label("db", "Two")], dist="fill", cs=d.con("width", k=300))), ("s4", dict(kids=[stack("in", [label("ea", "Inner"), field("eb", frame=(7, 9, 96, 21))], al="firstBaseline"), d.box("ec", 200, 10)], flat=False, al="leading"))]
    for i, kw in rows_: subs += stack(i, **kw); cs += d.pin(i, 20, y); y += 110
    return xib(root(subs, cs, 600, y))


def box(i, kind, more="", title="Box", frame=(3, 5, 200, 100), inner=(3, 3, 194, 82), subs="", cs="", extra=""):
    return (f'<box {more} boxType="{kind}" title="{title}" {T} id="{i}">{fr(*frame)}<view key="contentView" id="{i}-v">{fr(*inner)}{FULL}<subviews>{subs}</subviews>' + (f"<constraints>{cs}</constraints>" if cs else "") + f"</view>{extra}</box>")


def boxes():
    d = Doc(); subs = cs = ""; line = SYS("borderColor", "labelColor") + SYS("fillColor", "windowBackgroundColor")
    for n, (kind, more, extra) in enumerate((("primary", 'borderType="line"', font('metaFont="smallSystem"').replace('"font"', '"titleFont"')), ("primary", 'borderType="line" titlePosition="noTitle"', ""), ("custom", 'borderType="line" cornerRadius="4" titlePosition="noTitle"', line), ("custom", 'borderType="line" borderWidth="0.0" titlePosition="noTitle"', line))):
        i = f"x{n}"; subs += box(i, kind, more, "Box" if "noTitle" not in more else "", subs=label(i + "l", "In a box"), cs=d.pin(i + "l", 10, 10, i + "-v") + d.con("trailing", f"{i}l.trailing", 10) + d.con("bottom", f"{i}l.bottom", 10), extra=extra); cs += d.pin(i, 20, 20 + 90 * n)
    subs += f'<box verticalHuggingPriority="750" boxType="separator" {T} id="line">{fr(3, 5, 96, 5)}</box><box horizontalHuggingPriority="750" boxType="separator" {T} id="post">{fr(3, 5, 5, 96)}</box>'
    cs += d.con("line.leading", "root.leading", 300) + d.con("trailing", "line.trailing", 20) + d.con("line.top", "root.top", 50) + d.con("post.top", "line.bottom", 10) + d.con("bottom", "post.bottom", 20) + d.con("post.leading", "line.leading", 40)
    return xib(root(subs, cs))


def tabs():
    d = Doc(); subs = cs = ""
    for n, (ty, z) in enumerate((("", "r"), (' type="leftTabsBezelBorder"', "r"), (' type="noTabsBezelBorder"', "r"), (' type="noTabsLineBorder"', "r"), (' type="noTabsNoBorder"', "r"), ("", "s"), ("", "m"), ("", "l"))):
        i = f"t{n}"; v = f'<view key="view" id="{i}-v">{fr(10, 33, 140, 74)}{FULL}<subviews>{d.box(i + "k", subs="")}</subviews><constraints>{d.edges(i + "k", i + "-v", 6)}</constraints></view>'
        subs += f'<tabView{ty}{SIZES[z]} {T} id="{i}">{fr(3, 5, 160, 120)}{meta(z)}<tabViewItems><tabViewItem label="One" identifier="1" id="{i}-1">{v}</tabViewItem><tabViewItem label="Two" identifier="2" id="{i}-2"><view key="view" id="{i}-w">{fr(10, 33, 140, 74)}{FULL}</view></tabViewItem></tabViewItems></tabView>'
        cs += d.pin(i, 20 + 220 * (n % 4), 20 + 190 * (n // 4)) + d.con(f"{i}.width", k=200) + d.con(f"{i}.height", k=170)
    return xib(root(subs, cs, 920, 400))


def splits():
    """Split views whose panes fill them in the document, at another size."""
    d = Doc(); subs = cs = ""
    for n, (style, side, w, h) in enumerate((("thin", "YES", 300, 150), ("paneSplitter", "NO", 200, 180), ("thin", "NO", 200, 100))):
        gap = {"thin": 1, "paneSplitter": 10}[style]; i = f"v{n}"
        panes = [(0, 0, 100, 120), (100 + gap, 0, 100, 120)] if side == "YES" else [(0, 60 + gap, 200, 60), (0, 0, 200, 60)]; full = (200 + gap, 120) if side == "YES" else (200, 120 + gap)
        subs += f'<splitView dividerStyle="{style}" vertical="{side}" {T} id="{i}">{fr(3, 5, *full)}<subviews>' + "".join(f'<customView id="{i}{k}">{fr(*p)}{NONE}</customView>' for k, p in enumerate(panes)) + '</subviews><holdingPriorities><real value="250"/><real value="250"/></holdingPriorities></splitView>'
        cs += d.pin(i, 20, 20 + 200 * n) + d.con(f"{i}.width", k=full[0]) + d.con(f"{i}.height", k=full[1])
    return xib(root(subs, cs, 600, 640))


# ---- scroll views ------------------------------------------------------------------------------------------------------------------------
def bars(i, w, h, b):
    return "".join(f'<scroller key="{k}Scroller" hidden="YES" wantsLayer="YES" verticalHuggingPriority="750" horizontal="{on}" id="{i}{k[0]}">{f}{NONE}</scroller>' for k, on, f in (("horizontal", "YES", fr(b, h - 16 - b, w - 2 * b, 16)), ("vertical", "NO", fr(w - 16 - b, b, 16, h - 2 * b))))


def table(i, w, h, border="none", cells=True, columns=(90, 90), style="fullWidth"):
    b = 0 if border == "none" else 1; cw, ch = w - 2 * b, h - 2 * b; cols = ""
    for n, q in enumerate(columns):
        kid = f'<prototypeCellViews><tableCellView id="{i}{n}t">{fr(1 + n * (q + 3), 1, q, 24)}{FULL}<subviews>{label(f"{i}{n}l", "Cell")}</subviews><constraints>' + "{" + f"{i}{n}" + "}" + f'</constraints><connections><outlet property="textField" destination="{i}{n}l" id="{i}{n}o"/></connections></tableCellView></prototypeCellViews>' if cells else ""
        cols += (f'<tableColumn width="{q}" minWidth="40" maxWidth="1000" id="{i}{n}"><tableHeaderCell key="headerCell" lineBreakMode="truncatingTail" borderStyle="border">{SYS("textColor", "headerTextColor")}{SYS("backgroundColor", "headerColor")}</tableHeaderCell><textFieldCell key="dataCell" lineBreakMode="truncatingTail" selectable="YES" editable="YES" '
                 f'title="Text Cell" id="{i}{n}d">{SYSTEM}{SYS("textColor", "controlTextColor")}{SYS("backgroundColor", "controlBackgroundColor")}</textFieldCell><tableColumnResizingMask key="resizingMask" resizeWithTable="YES" userResizable="YES"/>{kid}</tableColumn>')
    t = (f'<tableView verticalHuggingPriority="750" allowsExpansionToolTips="YES" columnAutoresizingStyle="lastColumnOnly" tableStyle="{style}" multipleSelection="NO" autosaveColumns="NO" rowHeight="{24 if cells else 17}"' + (' viewBased="YES"' if cells else "") + f' id="{i}t">{fr(0, 0, cw, ch)}{FULL}<size key="intercellSpacing" width="3" height="2"/>'
         f'{SYS("backgroundColor", "controlBackgroundColor")}{SYS("gridColor", "gridColor")}<tableColumns>{cols}</tableColumns></tableView>')
    return (f'<scrollView borderType="{border}" autohidesScrollers="YES" horizontalLineScroll="19" horizontalPageScroll="10" verticalLineScroll="19" verticalPageScroll="10" usesPredominantAxisScrolling="NO" {T} id="{i}">{fr(3, 5, w, h)}<clipView key="contentView" id="{i}c">{fr(b, b, cw, ch)}{FULL}<subviews>{t}</subviews></clipView>{bars(i, w, h, b)}</scrollView>')


def tables(cells):
    d = Doc(); subs = cs = ""
    for n, (border, columns, w, h, nw, nh) in enumerate((("none", (105, 90), 210, 120, 330, 90), ("none", (195,), 210, 120, 180, 140), ("line", (100, 60, 43), 212, 122, 412, 122))):
        i = f"t{n}"; x = table(i, w, h, border, cells, columns)
        for k in range(len(columns)): x = x.replace("{" + f"{i}{k}" + "}", d.con(f"{i}{k}l.leading", f"{i}{k}t.leading", 4) + d.con("trailing", f"{i}{k}l.trailing", 4) + d.con(f"{i}{k}l.centerY", f"{i}{k}t.centerY"))
        subs += x; cs += d.pin(i, 20, 20 + 170 * n) + d.con(f"{i}.width", k=nw) + d.con(f"{i}.height", k=nh)
    return xib(root(subs, cs, 600, 540))


def text(i, w, h): return (f'<scrollView borderType="none" autohidesScrollers="YES" horizontalLineScroll="10" horizontalPageScroll="10" verticalLineScroll="10" verticalPageScroll="10" hasHorizontalScroller="NO" {T} id="{i}">{fr(3, 5, w, h)}<clipView key="contentView" drawsBackground="NO" id="{i}c">{fr(0, 0, w, h)}{FULL}<subviews>'
                           f'<textView importsGraphics="NO" verticallyResizable="YES" usesFontPanel="YES" findStyle="panel" allowsUndo="YES" spellingCorrection="YES" smartInsertDelete="YES" id="{i}t">{fr(0, 0, w, h)}<autoresizingMask key="autoresizingMask" widthSizable="YES"/>{SYS("textColor", "textColor")}{SYS("backgroundColor", "textBackgroundColor")}<size key="minSize" width="{w}" height="{h}"/>'
                           f'<size key="maxSize" width="463" height="10000000"/>{SYS("insertionPointColor", "textColor")}</textView></subviews></clipView>{bars(i, w, h, 0)}</scrollView>')


def texts():
    d = Doc(); subs = text("a", 200, 100) + text("b", 200, 100); return xib(root(subs, d.edges("a").replace('constant="20"', 'constant="30"') + d.pin("b", 40, 40) + d.con("b.width", k=150) + d.con("b.height", k=70)))


# ---- documents, windows, storyboards -----------------------------------------------------------------------------------------------------
def form(d, r="root"):
    """A small form: the usual content of a window."""
    c = d.con; subs = label("n", "Name:", hug=(251, 750)) + field("nf") + label("p", "Password:") + field("pf", "secureTextField") + button("chk", "check", title="Remember me") + button("no", title="Cancel") + button("ok", title="Sign In")
    cs = c("n.leading", f"{r}.leading", 20, rel=">") + c("n.trailing", "p.trailing") + c("p.leading", f"{r}.leading", 20) + c("nf.leading", "n.trailing", 8) + c(f"{r}.trailing", "nf.trailing", 20) + c("nf.top", f"{r}.top", 20) + c("n.firstBaseline", "nf.firstBaseline") + c("pf.top", "nf.bottom", 10)
    cs += c("pf.leading", "nf.leading") + c("pf.trailing", "nf.trailing") + c("p.firstBaseline", "pf.firstBaseline") + c("chk.leading", "pf.leading") + c("chk.top", "pf.bottom", 12) + c("ok.trailing", "nf.trailing") + c(f"{r}.bottom", "ok.bottom", 20) + c("ok.leading", "no.trailing", 12) + c("no.width", "ok.width") + c("no.centerY", "ok.centerY")
    return subs, cs


def window(view_, w, h, mask=True): return (f'<window title="Window" allowsToolTipsWhenApplicationIsInactive="NO" autorecalculatesKeyViewLoop="NO" releasedWhenClosed="NO" visibleAtLaunch="NO" animationBehavior="default" id="win"><windowStyleMask key="styleMask" titled="YES" closable="YES" miniaturizable="YES" resizable="YES"/>'
                                            + ('<windowPositionMask key="initialPositionMask" leftStrut="YES" rightStrut="YES" topStrut="YES" bottomStrut="YES"/>' if mask else "") + f'{fr(196, 240, w, h, "contentRect")}{fr("0.0", "0.0", 1440, 900, "screenRect")}{view_}</window>')


def inwin(mask, w, h):
    d = Doc(); return xib(window(root(*form(d, "cv"), w, h, "view", 'key="contentView" id="cv"', FULL), w, h, mask))


def misplaced():
    """Misplaced views keep the document's frame, but the views beside them do not."""
    d = Doc(); subs = label("a", "Placed") + label("b", "Misplaced", more='misplaced="YES"', frame=(200, 100, 70, 16)) + d.box("c", 90, 30) + d.box("e", 120, 60, (300, 200, 100, 50), d.box("k", 10, 10), d.pin("k", 5, 5, "e"), 'misplaced="YES"')
    return xib(root(subs, d.pin("a", 20, 20) + d.con("b.leading", "a.trailing", 8) + d.con("b.top", "a.top") + d.con("c.leading", "b.trailing", 8) + d.con("c.top", "a.top") + d.pin("e", 20, 80)))


def old(tools): d = Doc(); return xib(root(*form(d)), tools=tools)


def story(scenes, initial): return HEAD.format(kind="Storyboard.XIB", tools="23504", more=f' initialViewController="{initial}"') + "<scenes>" + "\n".join(scenes) + "</scenes>\n</document>\n"
def scene(i, view_, more="", links=""): return (f'<scene sceneID="{i}-sc"><objects><viewController storyboardIdentifier="{i}" {more} id="{i}" sceneMemberID="viewController">{view_}' + (f"<connections>{links}</connections>" if links else "") + f'</viewController><customObject id="{i}-fr" userLabel="First Responder" customClass="NSResponder" sceneMemberID="firstResponder"/></objects></scene>')
def screen(subs, cs, w=480, h=300): return f'<view key="view" id="root">{fr("0.0", "0.0", w, h)}{NONE}<subviews>{subs}</subviews><constraints>{cs}</constraints></view>'


def story_form(): return story([scene("form", screen(*form(Doc())))], "form")


def story_table():
    d = Doc(); x = table("t0", 210, 120, "none", True, (105, 90))
    for k in range(2): x = x.replace("{" + f"t0{k}" + "}", d.con(f"t0{k}l.leading", f"t0{k}t.leading", 2) + d.con("trailing", f"t0{k}l.trailing", 2) + d.con(f"t0{k}l.centerY", f"t0{k}t.centerY"))
    return story([scene("list", screen(x + button("add", "small"), d.pin("t0", 0, 0) + d.con("trailing", "t0.trailing") + d.con("add.top", "t0.bottom", 8) + d.con("bottom", "add.bottom", 12) + d.con("add.leading", "root.leading", 12)))], "list")


def story_stack():
    d = Doc(); s = stack("s", [label("a", "Title", 'metaFont="system" size="17"'), label("b", LONG, cell='lineBreakMode="wordWrapping"', more='preferredMaxLayoutWidth="180"'), stack("in", [button("no", title="Cancel"), button("ok", title="OK")], gap=12)], flat=False, al="leading", gap=10)
    return story([scene("card", screen(s, d.con("s.centerX", "root.centerX") + d.con("s.centerY", "root.centerY")))], "card")


ITEMS = {"Buttons": lambda: [button("{i}", k, z) for k in ("push", "check", "radio") for z in SIZES] + [button("{i}", "push", title=""), button("{i}", "push", title="Two  words", cell='state="on"')],
         "Bezels": lambda: [button("{i}", k) for k in ("square", "small", "help", "rrect", "rtext", "recess", "tri", "disc")] + [button("{i}", "rrect", "s"), button("{i}", "rrect", "m")],
         "PopUps": lambda: [pop("{i}", z, down=q) for q in (False, True) for z in SIZES] + [pop("{i}", items=("A",)), pop("{i}", items=("The longest item is wide", "B"))],
         "Fields": lambda: [(field("{i}", t, z), 90) for t in ("textField", "secureTextField", "comboBox") for z in SIZES] + [(field("{i}", "searchField", z), 90) for z in ("r", "l")] + [(field("{i}", line='borderStyle="border" drawsBackground="YES"'), 90), (field("{i}", line=""), 90)],
         "FieldTexts": lambda: [field("{i}", t, z, "Text", False) for t in ("textField", "comboBox") for z in SIZES],
         "Labels": lambda: [label("{i}", t, f, c) for t, f, c in (("Label", 'metaFont="system"', 'lineBreakMode="clipping"'), ("AVA To. We", 'metaFont="system"', 'lineBreakMode="clipping"'), ("Label", 'metaFont="smallSystem"', 'lineBreakMode="clipping"'), ("Label", 'metaFont="miniSystem"', 'lineBreakMode="truncatingTail"'),
                                                                 ("Label", 'metaFont="systemBold"', 'lineBreakMode="clipping"'), ("Label", 'metaFont="smallSystemBold"', 'lineBreakMode="clipping"'), ("Label", 'metaFont="system" size="17"', 'lineBreakMode="clipping"'), ("Label", 'metaFont="system" size="24"', 'lineBreakMode="clipping"'),
                                                                 ("0123456789", 'metaFont="system" size="14"', 'lineBreakMode="clipping"'), ("", 'metaFont="system"', 'lineBreakMode="clipping"'), ("Label", 'metaFont="system"', 'lineBreakMode="clipping" alignment="center"'),
                                                                 ("Boxed", 'metaFont="system"', 'lineBreakMode="clipping" borderStyle="bezel" drawsBackground="YES"'), ("Boxed", 'metaFont="system"', 'lineBreakMode="clipping" borderStyle="border" drawsBackground="YES"'))],
         "Controls": lambda: [x for z in SIZES for x in others(z)] + [(slider("{i}", z), 90) for z in SIZES] + [(progress("{i}", z), 90) for z in ("r", "s")] + [progress("{i}", z, True) for z in ("r", "s")]
                             + [view("{i}", "colorWell", "", f'<color key="color" white="1" alpha="1" colorSpace="calibratedWhite"/>'), view("{i}", "switch", 'horizontalHuggingPriority="750" verticalHuggingPriority="750" baseWritingDirection="leftToRight" alignment="left"'), view("{i}", "imageView", 'verticalHuggingPriority="251"', '<imageCell key="cell" alignment="left" imageScaling="proportionallyDown" image="NSCaution" id="{i}-c"/>')]}
DOCS = {**{n: (lambda f=f: sheet(f())) for n, f in ITEMS.items()}, "Attributes": attributes, "Priorities": priorities, "Symbolic": symbolic, "Rows": rows, "Wrapping": wrapping, "Growing": growing, "Masks": masks, "StackFill": lambda: stacks("fill"), "StackGaps": lambda: stacks("gaps"), "StackShare": lambda: stacks("share"),
        "Boxes": boxes, "Tabs": tabs, "Splits": splits, "Tables": lambda: tables(False), "CellTables": lambda: tables(True), "Texts": texts, "Form": lambda: xib(root(*form(Doc()))), "Window": lambda: inwin(True, 480, 270), "WindowNoMask": lambda: inwin(False, 480, 270), "Misplaced": misplaced,
        "OldFormat": lambda: old("10117"), "FirstNewFormat": lambda: old("11134")}
STORIES = {"FormScene": story_form, "TableScene": story_table, "CardScene": story_stack}


def files(): return {**{n + ".xib": f for n, f in DOCS.items()}, **{n + ".storyboard": f for n, f in STORIES.items()}}


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else OUT; os.makedirs(out, exist_ok=True)
    for name, make in files().items():
        with open(os.path.join(out, name), "w", encoding="utf-8") as g: g.write(make())
    print(len(files()), "documents")
