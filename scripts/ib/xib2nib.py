#!/usr/bin/env python3
"""Linux XIB and storyboard to NIB compiler for the iOS shapes in examples/ib-fixtures (4.INIX-019, 4.INIX-115).

Every class's key list was copied from real ibtool output (Xcode 26.0, docs/research/artifacts/inix-019/oracle), so a result is
only claimed equal to ibtool for documents shaped like the fixtures. Anything outside those shapes raises ValueError instead of
being guessed. Object order is the encoder's pre-order walk of the object graph (conditional references such as a navigation
item's UINavigationBar are not walked at the point of reference). Key and value tables are not byte-compatible (Apple's key
order is hash-like); compare graphs with nibarchive.graph. Rules that rest on one reference sample are marked "one sample".
XIB top-level objects (4.INIX-608): a view (optionally with one tap recogniser), a table view cell, a collection view cell or a
reusable view (examples/ib-fixtures/ios608, Xcode 26.0 and 27.0 references in docs/research/artifacts/inix-608-ibxib).
macOS lives in macnib.py. Usage: xib2nib.py <input.xib|storyboard> <output.nib|.storyboardc>
"""
import math, os, struct, sys, plistlib, unicodedata, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nibarchive as nib

ATTR = {"left": 1, "right": 2, "top": 3, "bottom": 4, "leading": 5, "trailing": 6, "width": 7, "height": 8,
        "centerX": 9, "centerY": 10, "topMargin": 15, "bottomMargin": 16, "leadingMargin": 17, "trailingMargin": 18, "centerXWithinMargins": 19,
        "centerYWithinMargins": 20}
V1ATTR = {"topMargin": 3, "bottomMargin": 4, "leadingMargin": 5, "trailingMargin": 6, "centerXWithinMargins": 9, "centerYWithinMargins": 10}  # the old-format attribute
# Order of constraints inside one owner group, fitted to 13 groups in 8 documents (4.INIX-119: ConstraintKinds, ConstraintOrder):
# first by the kind of the other item - the root view, none (a size constraint), a layout guide, a sibling view - and inside
# each kind: centres (centerX, centerY, then the margin centres) rising, then the edges by falling attribute number (trailing,
# leading, bottom, top, right, left), then width and height rising. A relation or multiplier does not matter. Ties keep
# document order. Hypothesis tested against ConstraintOrder.storyboard, which was written after the rule of the first fit.
KIND = {0: 0, 2: 1, 1: 2, 3: 3}  # cat numbers used in plan(): 0 root, 1 guide, 2 none, 3 sibling


def rank_key(cat, oattr, relation):
    a = ATTR[oattr]
    if oattr in ("centerX", "centerY", "centerXWithinMargins", "centerYWithinMargins"):
        sub = (0, a)
    elif oattr in ("width", "height"):
        sub = (2, a)
    else:
        sub = (1, -a)
    return (KIND[cat],) + sub


CONTENT_MODE = {"scaleToFill": 0, "scaleAspectFit": 1, "scaleAspectFill": 2, "redraw": 3, "center": 4, "top": 5,
                "bottom": 6, "left": 7, "right": 8}
LINE_BREAK = {"tailTruncation": 4, "middleTruncation": 5}  # NSLineBreakMode; the omitted default and one sample (4.INIX-551)
ALIGN = {"left": 0, "center": 1, "right": 2, "justified": 3, "natural": 4}
CLASS = {"view": "UIView", "pickerView": "UIPickerView", "scrollView": "UIScrollView", "containerView": "UIView", "label": "UILabel", "imageView": "UIImageView", "button": "UIButton", "tableView": "UITableView",
         "tableViewCell": "UITableViewCell", "tableViewCellContentView": "UITableViewCellContentView",
         "collectionView": "UICollectionView", "collectionViewCell": "UICollectionViewCell",
         "collectionViewCellContentView": "UIView", "collectionReusableView": "UICollectionReusableView"}  # the last two: top-level XIB objects (4.INIX-608)
CTRL = {"viewController": "UIViewController", "navigationController": "UINavigationController",
        "tableViewController": "UITableViewController", "tabBarController": "UITabBarController",
        "splitViewController": "UISplitViewController", "pageViewController": "UIPageViewController",
        "collectionViewController": "UICollectionViewController", "hostingController": "UIHostingController"}
CONTAINERS = ("navigationController", "tabBarController", "splitViewController", "pageViewController")
# UIBarButtonSystemItem and UIControlEvents are public API numbers; only refresh and touchUpInside occur in the reference.
SYSTEM_ITEM = {"done": 0, "cancel": 1, "edit": 2, "save": 3, "add": 4, "flexibleSpace": 5, "fixedSpace": 6, "compose": 7,
               "reply": 8, "action": 9, "organize": 10, "bookmarks": 11, "search": 12, "refresh": 13, "stop": 14,
               "camera": 15, "trash": 16, "play": 17, "pause": 18, "rewind": 19, "fastForward": 20, "undo": 21, "redo": 22}
EVENT = {"touchDown": 1, "touchDownRepeat": 2, "touchDragInside": 4, "touchDragOutside": 8, "touchDragEnter": 16,
         "touchDragExit": 32, "touchUpInside": 64, "touchUpOutside": 128, "touchCancel": 256, "valueChanged": 4096,
         "primaryActionTriggered": 8192}
SIZE_CLASS = {"compact": 1, "regular": 2}  # all four single-trait cases observed in SizeClasses.storyboard (4.INIX-119)
TRAIT_NAME = {"heightClass": "UITraitCollectionBuiltinTrait-_UITraitNameVerticalSizeClass",
              "widthClass": "UITraitCollectionBuiltinTrait-_UITraitNameHorizontalSizeClass"}


LEGACY = [False]  # the controller being compiled declares the pre-iOS 11 top and bottom layout guides (4.INIX-551, LegacyGuides: the tvOS objects)
TV = [False]  # the document being compiled is a tvOS storyboard (4.INIX-114 and 4.INIX-119: one sample, Main.storyboard)
TINT = [None]  # the document's global tint <color> (4.INIX-551, SplitStatic: the root views, bars and top-level views of every nib carry it)
DEVICE = {}  # the size classes of the document's design device; the compiler bakes the matching variation into the constant


def set_device(root):
    d = root.find("device")
    ok = d is not None and d.get("id", "").startswith("retina") and d.get("orientation") == "portrait"
    # iPhone portrait is compact width, regular height (SizeClasses.storyboard: the stored constant is the variation matching it)
    DEVICE.clear()
    if ok:
        DEVICE.update(widthClass="compact", heightClass="regular")


def tint(b):
    return [f("UITintColor", "object", color_obj(b, TINT[0]))] if TINT[0] is not None else []


def need(cond, msg):
    if not cond:
        raise ValueError(msg)


def fixed(el, **kv):
    """Reject a value that differs from the one the reference shows (attributes are otherwise taken from the fixtures)."""
    for k, v in kv.items():
        need(el.get(k, v) == v, f"unsupported {k}={el.get(k)} on <{el.tag}>")


def only(el, allowed, what=None):
    extra = set(el.attrib) - set(allowed)
    need(not extra, f"unsupported attribute {sorted(extra)} on <{what or el.tag}>")


class O:
    def __init__(self, cls, *fields):
        self.cls, self.fields, self.idx = cls, list(fields), None


def f(k, t, v=None):
    return (k, t, v)


class Builder:
    def __init__(self):
        self.objs, self.strings, self.empties, self.colors = [], {}, {}, {}
        self.trait0 = None

    def s(self, text):
        if text not in self.strings:
            self.strings[text] = O("NSString", f("NS.bytes", "data", text.encode()))
        return self.strings[text]

    def arr(self, items, cls="NSMutableArray"):
        return O(cls, f("NSInlinedValue", "false"), *[f("UINibEncoderEmptyKey", "object", i) for i in items])

    def empty(self, cls="NSArray"):  # one shared empty container per class (reference: one object reused by every empty key)
        if cls not in self.empties:
            self.empties[cls] = self.arr([], cls)
        return self.empties[cls]

    def aset(self, items, cls="NSSet"):
        return O(cls, *[f(f"NS.object.{i}", "object", x) for i, x in enumerate(items)])

    def alloc(self, o):
        if o.idx is not None:
            return o.idx
        o.idx = len(self.objs); self.objs.append(o)
        for _, t, v in o.fields:
            if t == "object":
                self.alloc(v)
        return o.idx

    def out(self):
        res = []
        for o in self.objs:
            vals = []
            for k, t, v in o.fields:
                if t in ("object", "weak"):
                    need(v.idx is not None, f"conditional reference to {v.cls} was never encoded")
                    vals.append((k, "object", v.idx))
                elif t in ("true", "false"):
                    vals.append((k, t, t == "true"))
                elif t == "nil":
                    vals.append((k, t, None))
                else:
                    vals.append((k, t, v))
            res.append({"class": o.cls, "values": vals})
        return res


def proxy(b, name):
    return O("UIProxyObject", f("UIProxiedObjectIdentifier", "object", b.s(name)))


def rect(el, key="frame"):
    r = el.find(f"rect[@key='{key}']")
    if r is None:
        return 0.0, 0.0, 1000.0, 1000.0  # reference: a view without a frame is 1000 x 1000
    return tuple(float(r.get(k)) for k in "x y width height".split())


def pt(*v):
    return b"\x07" + struct.pack(f"<{len(v)}d", *v)


def geom(el):
    x, y, w, h = rect(el)
    # an empty size is not archived (3.INIX-570, CollectionMain: a 0 x 0 label in an AutoSizingTable cell); a zero centre was never seen
    need(w or h or x or y, "a view with an empty frame at the origin has no reference output")
    return ([f("UIBounds", "data", pt(0, 0, w, h))] if w or h else []) + [f("UICenter", "data", pt(x + w / 2, y + h / 2))]


def mask(el, default):
    am = el.find("autoresizingMask")
    if am is None:
        return default
    return sum(bit for k, bit in (("flexibleMinX", 1), ("widthSizable", 2), ("flexibleMaxX", 4), ("flexibleMinY", 8),
                                  ("heightSizable", 16), ("flexibleMaxY", 32)) if am.get(k) == "YES")


def _num(x):  # NSRGB and NSWhite strings: three significant digits, as ibtool writes them
    return ("%.3g" % x).encode()


def _comp(key, x, exact=False):
    """One colour component: a float, plus a double when the float cannot hold it (UIRed-Double and so on)."""
    fl = struct.unpack("<f", struct.pack("<f", x))[0]
    if key == "UIWhite" or (XCODE27 and not exact):  # ibtool 26 writes a grey's double with ten decimals (two samples, 1/3), the RGB doubles at full precision; ibtool 27 also rounds the named system colours (an unnamed colour, the button tint, keeps full precision)
        x = round(x, 10)
    return [f(key, "float", x)] + ([f(key + "-Double", "double", x)] if fl != x else [])


def sys_color(b, name, white, alpha=1.0):  # a grey, optionally a named system colour
    key = ("gray", name, white, alpha)
    if key not in b.colors:  # one UIColor object per distinct colour and nib (ConstraintKinds: three views share one)
        nsw = _num(white) if alpha == 1 else _num(white) + b" " + _num(alpha)
        b.colors[key] = O("UIColor", *([f("UISystemColorName", "object", b.s(name))] if name else []), f("UIColorComponentCount", "int8", 2),
                          *_comp("UIWhite", float(white)), *_comp("UIAlpha", float(alpha)), f("NSWhite", "data", nsw), f("NSColorSpace", "int8", 4))
    return b.colors[key]


def rgb_color(b, name, r, g, bl, alpha=1.0):  # sRGB, optionally a named system colour
    key = ("rgb", name, r, g, bl, alpha)
    if key not in b.colors:
        nsr = b" ".join(_num(x) for x in (r, g, bl) + ((alpha,) if alpha != 1 else ()))
        b.colors[key] = O("UIColor", *([f("UISystemColorName", "object", b.s(name))] if name else []), f("UIColorComponentCount", "int8", 4),
                          *_comp("UIRed", r, name is None), *_comp("UIGreen", g, name is None), *_comp("UIBlue", bl, name is None), *_comp("UIAlpha", alpha),
                          f("NSRGB", "data", nsr), f("NSColorSpace", "int8", 2))
    return b.colors[key]


# System colours ibtool knows (Xcode 26.0 values; the document's own <resources> copy is ignored, SizeClasses/FontsColors proved it).
SYS_COLORS = {"systemBackgroundColor": ("gray", 1.0, 1.0), "labelColor": ("gray", 0.0, 1.0),
              "secondaryLabelColor": ("rgb", 60 / 255, 60 / 255, 67 / 255, 0.6), "systemRedColor": ("rgb", 1.0, 56 / 255, 60 / 255, 1.0),
              # 4.INIX-476, from the FontsColors2 probes (ibtool outputs in docs/research/artifacts/inix-476/oracle/ios/compiled)
              "systemBlueColor": ("rgb", 0.0, 136 / 255, 1.0, 1.0), "systemGreenColor": ("rgb", 52 / 255, 199 / 255, 89 / 255, 1.0),
              "systemGrayColor": ("rgb", 142 / 255, 142 / 255, 147 / 255, 1.0), "tertiaryLabelColor": ("rgb", 60 / 255, 60 / 255, 67 / 255, 76 / 255),
              "secondarySystemBackgroundColor": ("rgb", 242 / 255, 242 / 255, 247 / 255, 1.0), "separatorColor": ("rgb", 60 / 255, 60 / 255, 67 / 255, 0.12),
              "linkColor": ("rgb", 0.0, 122 / 255, 1.0, 1.0), "systemOrangeColor": ("rgb", 1.0, 141 / 255, 40 / 255, 1.0)}


def color_obj(b, c, table=False):
    """The UIColor for a <color> element: a system colour, a custom sRGB colour or a custom grey."""
    sc = c.get("systemColor")
    if sc:
        need(sc in SYS_COLORS, f"unsupported system colour {sc}")
        kind, *v = SYS_COLORS[sc]
        name = "tableBackgroundColor" if table and sc == "systemBackgroundColor" else sc  # table rename: one sample
        return sys_color(b, name, *v) if kind == "gray" else rgb_color(b, name, *v)
    if c.get("red") is not None:
        need(c.get("colorSpace") == "custom" and c.get("customColorSpace") == "sRGB", "only custom sRGB colours are supported")
        # ibtool reads a component with ten significant digits (4.INIX-551, SplitStatic: 0.79647636413574219 is written as the double
        # 0.7964763641, and 0.66666668650000005 and 0.66666668653488159 become one colour object)
        return rgb_color(b, None, *(float("%.10g" % float(c.get(k))) for k in ("red", "green", "blue", "alpha")))
    if c.get("white") is not None and c.get("customColorSpace") == "calibratedWhite":  # 4.INIX-551 (LegacyGuides, SnapKit): ibtool writes an sRGB colour; one sample, white 1
        need(c.get("colorSpace") == "custom" and c.get("white") in ("0.0", "1", "0") and c.get("alpha") == "1", "only calibrated white 0 or 1 is supported (other greys convert by a gamma with no reference)")
        w = float(c.get("white")); return rgb_color(b, None, w, w, w, 1.0)
    if c.get("white") is not None:
        need(c.get("colorSpace") == "custom" and c.get("customColorSpace") == "genericGamma22GrayColorSpace", "only custom generic grey colours are supported")
        return sys_color(b, None, float(c.get("white")), float(c.get("alpha")))
    raise ValueError(f"unsupported colour {c.attrib}")


def bg_color(b, el, table=False):
    c = el.find("color[@key='backgroundColor']")
    return None if c is None else color_obj(b, c, table)


# UIFontName, traits and NSSize of a text style font. Eleven observed (4.INIX-115 headline, 4.INIX-119 five more, 4.INIX-476 the last five);
# the sizes are the "extra small" content size category, not the 17 pt body of a device. IB spells LargeTitle "Title0" (ibtool says
# "Internal error" for UICTFontTextStyleLargeTitle, so that name stays rejected).
TEXT_STYLES = {"UICTFontTextStyleHeadline": (".SFUI-Semibold", 2, 14.0), "UICTFontTextStyleBody": (".SFUI-Regular", 0, 14.0),
               "UICTFontTextStyleTitle1": (".SFUI-Regular", 0, 25.0), "UICTFontTextStyleCaption1": (".SFUI-Regular", 0, 11.0),
               "UICTFontTextStyleSubhead": (".SFUI-Regular", 0, 12.0), "UICTFontTextStyleTitle0": (".SFUI-Regular", 0, 31.0),
               "UICTFontTextStyleTitle2": (".SFUI-Regular", 0, 19.0), "UICTFontTextStyleTitle3": (".SFUI-Regular", 0, 17.0),
               "UICTFontTextStyleCallout": (".SFUI-Regular", 0, 13.0), "UICTFontTextStyleFootnote": (".SFUI-Regular", 0, 12.0),
               "UICTFontTextStyleCaption2": (".SFUI-Regular", 0, 11.0)}
# system font weights: UIFontName, UIFontTraits, CTFont usage (4.INIX-476 probes; bold is the emphasized/bold pair of boldSystem)
WEIGHTS = {"ultraLight": (".SFUI-Ultralight", 16, "CTFontUltraLightUsage"), "thin": (".SFUI-Thin", 4, "CTFontThinUsage"),
           "light": (".SFUI-Light", 8, "CTFontLightUsage"), "regular": (".SFUI-Regular", 0, "CTFontRegularUsage"),
           "medium": (".SFUI-Medium", 0, "CTFontMediumUsage"), "semibold": (".SFUI-Semibold", 2, "CTFontDemiUsage"),
           "heavy": (".SFUI-Heavy", 2, "CTFontHeavyUsage"), "black": (".SFUI-Black", 2, "CTFontBlackUsage")}


NAMED_FONT_TRAITS = {"Georgia": 0, "Courier": 0, "DINAlternate-Bold": 2}


def font(b, el):
    fd = el.find("fontDescription")
    if fd is None:
        return None
    key = ("font", tuple(sorted((k, v) for k, v in fd.attrib.items() if k != "key")))
    if key not in b.colors:  # equal fonts are one object per nib (FontsColors: four labels share the 17 pt system font)
        b.colors[key] = _font(b, fd)
    return b.colors[key]


def _font(b, fd):
    only(fd, ("key", "type", "style", "pointSize", "weight", "name", "family"))
    t, size = fd.get("type"), float(fd.get("pointSize", 0))
    num = lambda: b.colors.setdefault(("num", size), O("NSNumber", f("NS.dblval", "double", size)))  # equal sizes share one NSNumber
    opts, traits_attr, sysfont = 2147517444, [], False
    if t == "system" and fd.get("weight") in WEIGHTS or t == "system" and fd.get("weight") is None:
        name, traits, u = WEIGHTS[fd.get("weight", "regular")]
        cls, usage = "NSDictionary", ["NSCTFontUIUsageAttribute", u]
    elif t == "boldSystem" or t == "system" and fd.get("weight") == "bold":
        name, traits, cls = ".SFUI-Bold", 2, "NSMutableDictionary"
        usage = ["NSCTFontUIUsageAttribute", "CTFontEmphasizedUsage", "NSCTFontUIUsageOverrideAttribute", "CTFontBoldUsage"]
    elif t == "italicSystem":
        name, traits, cls, usage = ".SFUI-RegularItalic", 1, "NSDictionary", ["NSCTFontUIUsageAttribute", "CTFontObliqueUsage"]
        traits_attr = [b.s("NSCTFontTraitsAttribute"), b.arr([b.s("NSCTFontSymbolicTrait"), O("NSNumber", f("NS.intval", "int8", 1))], "NSDictionary")]
    elif fd.get("name"):  # a named font: the descriptor carries the name, UISystemFont is true (one sample, Georgia)
        # UIFontTraits come from the installed font, which Linux does not have: only the measured fonts (3.INIX-570: DINAlternate-Bold is bold)
        need(fd.get("name") in NAMED_FONT_TRAITS, f"named font {fd.get('name')}: its traits were not measured")
        name, traits, cls, usage, opts, sysfont = fd.get("name"), NAMED_FONT_TRAITS[fd.get("name")], "NSDictionary", [], 2147483648, True
        traits_attr = [b.s("NSFontNameAttribute"), b.s(name)]
        need(fd.get("family") is not None, "a named font without a family was never observed")  # family is not archived (Georgia; DINAlternate-Bold, 3.INIX-570)
    elif fd.get("style") in TEXT_STYLES:  # text style fonts carry no descriptor
        name, traits, ns = TEXT_STYLES[fd.get("style")]
        n = b.s(name)
        return O("UIFont", f("UIFontName", "object", n), f("UIIBTextStyle", "object", b.s(fd.get("style"))),
                 f("UIFontPointSize", "double", 0.0), f("UIFontTextStyleForScaling", "nil"),
                 f("UIFontPointSizeForScaling", "double", 0.0), f("UIFontMaximumPointSizeAfterScaling", "double", 0.0),
                 f("UIFontTraits", "int8", traits), f("UISystemFont", "false"), f("NSName", "object", n),
                 f("NSSize", "double", ns))
    else:
        raise ValueError(f"unsupported font description {fd.attrib}")
    n = b.s(name)
    desc = O("UIFontDescriptor", f("UIFontDescriptorAttributes", "object", b.arr(
        traits_attr + [b.s(x) for x in usage] + [b.s("NSFontSizeAttribute"), num()], cls)), f("UIFontDescriptorOptions", "int64", opts))
    return O("UIFont", f("UIFontName", "object", n), f("UIFontDescriptor", "object", desc), f("UIFontPointSize", "double", size),
             f("UIFontTextStyleForScaling", "nil"), f("UIFontPointSizeForScaling", "double", 0.0),
             f("UIFontMaximumPointSizeAfterScaling", "double", 0.0), f("UIFontTraits", "int8", traits),
             f("UISystemFont", "true" if sysfont else "false"), f("NSName", "object", n), f("NSSize", "double", size))


def hug(b, el):
    h, v = el.get("horizontalHuggingPriority"), el.get("verticalHuggingPriority")
    return [f("UIViewContentHuggingPriority", "object", b.s("{%s, %s}" % (h or 250, v or 250)))] if h or v else []


def attr_text(b, text, attrs=True):
    s = b.s(text)
    return O("NSAttributedString", f("NSString", "object", s), *([f("NSAttributes", "object", b.empty("NSDictionary"))] if attrs else []))


class Ctx:
    """One nib under construction: element id -> object, constraints and the encoder's object list."""

    def __init__(self, b, root_el, proxies, vc=None):
        self.b, self.root, self.ids, self.vc, self.proxies = b, root_el, {}, vc, proxies
        self.guides, self.real_guides, self.cons, self.views = {}, {}, [], []
        self.seps, self.cell_labels, self.refresh, self.top_level, self.top_cell = {}, {}, None, False, False
        self.walk(root_el)

    def sep(self, cell_id):  # one separator view per cell
        return self.seps.setdefault(cell_id, O("_UITableViewCellSeparatorView"))

    def kids(self, el):
        if el.tag == "tableView":
            return list(el.findall("*[@key='tableHeaderView']"))
        if el.tag in ("tableViewCell", "collectionViewCell"):
            cv = list(el.findall("*[@key='contentView']"))
            for v in cv:
                if v.get("id") is None:  # a collection view cell's content view has no id in the document
                    v.set("id", el.get("id") + "-contentView")
            return cv
        if el.tag == "collectionView":
            return []  # prototype cells are nibs of their own
        return list(el.findall("subviews/*"))

    def walk(self, el):
        need(el.tag in CLASS, f"unsupported element <{el.tag}>")
        self.ids[el.get("id")] = O(CLASS[el.tag])
        self.views.append(el)
        for g in el.findall("viewLayoutGuide"):
            need(g.get("key") == "safeArea", "only the safe area layout guide is supported")
            self.guides[g.get("id")] = el.get("id")
        for k in self.kids(el):
            self.walk(k)
        if el.tag == "tableViewCell":  # a styled cell's text and detail labels are UITableViewLabel objects (SplitStatic)
            for role in ("textLabel", "detailTextLabel", "imageView"):
                if el.get(role):
                    need(role != "imageView", "a styled cell's image view has no reference output")
                    self.cell_labels[el.get(role)] = role
                    self.ids[el.get(role)].cls = "UITableViewLabel"
        if el.tag == "tableView" and el.get("dataMode") == "static":  # static cells: rows of the table's data source, not subviews
            for cell in el.findall("sections/tableViewSection/cells/tableViewCell"):
                need(cell.get("rowHeight") is None, "a row height on a static cell has no reference output (rows say -1)")
                self.walk(cell)

    def real_guide(self, gid):
        if gid not in self.real_guides:
            b, view = self.b, self.ids[self.guides[gid]]
            ident = "UIViewSafeAreaLayoutGuide"
            g = O("UILayoutGuide")
            sysc = []
            for suffix, a_first, a_attr, flip in (("top", g, 3, 0), ("left", g, 1, 0), ("bottom", view, 4, 1), ("right", view, 2, 1)):
                x, y = (g, view) if not flip else (view, g)
                sysc.append(O("NSLayoutConstraint", f("NSFirstItem", "object", x), f("NSFirstAttributeV2", "int8", a_attr),
                              f("NSFirstAttribute", "int8", a_attr), f("NSSecondItem", "object", y),
                              f("NSSecondAttributeV2", "int8", a_attr), f("NSSecondAttribute", "int8", a_attr),
                              f("NSShouldBeArchived", "true"),
                              f("NSLayoutIdentifier", "object", b.s(f"{ident}-{suffix}"))))
            g.fields = [f("UILayoutGuideOwningView", "object", view), f("UILayoutGuideIdentifier", "object", b.s(ident)),
                        f("UILayoutGuideOwningViewIsLocked", "false"), f("UILayoutGuideShouldBeArchived", "false"),
                        f("UILayoutGuideAllowsNegativeDimensions", "false"),
                        f("UILayoutGuideSystemConstraints", "object", b.arr(sysc, "NSArray"))]
            self.real_guides[gid] = g
        return self.real_guides[gid]

    def ids_tag(self, xid):
        return next((v.tag for v in self.views if v.get("id") == xid), "guide")

    def item(self, xid):
        return self.real_guide(xid) if xid in self.guides else self.ids[xid]

    # ---- constraints ------------------------------------------------------------------------------------------------
    YSIGN = 1  # UIKit's y grows downwards; MacCtx: AppKit's grows upwards

    def plan(self):
        """Create constraint objects; sort them per decl view into owner groups; return {decl id: [records]}."""
        out = {}
        for decl in self.views:
            cs = decl.findall("constraints/constraint")
            if not cs:
                continue
            did = decl.get("id")
            rootish = {did} | {g for g, v in self.guides.items() if v == did}
            excl = {r.get("reference") for m in decl.findall("variation[@key='default']/mask[@key='constraints']/exclude") for r in [m]}
            recs = []
            for n, c in enumerate(cs):
                only(c, ("firstItem", "firstAttribute", "secondItem", "secondAttribute", "constant", "relation", "id", "multiplier",
                         "priority", "symbolic"), "constraint")
                need(not (c.get("multiplier") and c.get("relation")), "a multiplier together with a relation was never observed")
                a1, a2 = c.get("firstAttribute"), c.get("secondAttribute")
                i1, i2 = c.get("firstItem") or did, c.get("secondItem")
                need(a1 in ATTR and (i2 is None or a2 in ATTR), f"unsupported attribute {a1}/{a2}")
                if i2 is None:
                    owner, oattr, group = i1, a1, i1
                elif i1 == i2 == did and decl is not self.root:  # a view's aspect ratio declared on itself (3.INIX-570, CollectionMain: an image view)
                    owner, oattr, group = did, a1, did
                else:
                    owner = i2 if i1 in rootish else i1
                    need(owner not in rootish, "constraint between two root items")
                    if i1 == i2:  # both items are one view: the view owns it (the reference lists it after the views)
                        owner = i1
                    oattr = a2 if owner == i2 else a1
                    group = owner
                other = None if i2 is None else (i1 if owner == i2 else i2)
                if other is None or i1 == i2:
                    cat = 2
                elif other in self.guides:
                    cat = 1
                elif other == did:
                    cat = 0
                else:
                    cat = 3
                # a size constraint a view declares on itself (IB's usual place for it; 3.INIX-570, CollectionMain: labels, image views) lives on that view;
                # 4.INIX-608 (CellPicker608): also on the root of a top-level cell, which declares its own size constraints (IB writes no firstItem)
                need(group in [k.get("id") for k in self.kids(decl)] or (i1 == did and (i2 is None or i2 == did and decl is not self.root)),
                     f"constraint owner {group} is not a direct subview of {did}")
                rank = rank_key(cat, oattr, c.get("relation"))
                if cat == 0 and oattr in ("width", "height"):
                    # a width or height relative to the declaring view follows the edges of its own axis: trailing, leading, width, bottom, top, height
                    # (3.INIX-570, CollectionMain: a scroll view's content view, one group); next to centres or left/right it was never seen. Relative
                    # to a sibling it comes after all edges (4.INIX-119: ConstraintOrder, ConstraintKinds)
                    rank = rank[:1] + (1, -4.5 if oattr == "width" else -2.5)
                recs.append(dict(el=c, n=n, decl=did, i1=i1, i2=i2, owner=group, rank=rank, single=i2 is None, selfc=i1 == i2 and i2 is not None,
                                 itemown=(i2 is None and self.ids_tag(i1) != "view" and (not XCODE27 or i1 == did)) or (i1 == i2 and i2 is not None),  # Xcode 27: a size constraint lives on the declaring view (4.INIX-608: which may be the control itself)
                                 excl=c.get("id") in excl, obj=self.constraint_obj(c, i1, i2, a1, a2, cat)))
            # 4.INIX-551 (the 21 ConstraintOrder551 probes, TemplateLaunch, LaunchCharts, LaunchMultiline): the owner groups follow the views' places on
            # screen, top first (their frames' y, then x, then subview order; AppKit's y grows upwards), not the subview order, which they only matched
            # in the 4.INIX-119 fixtures. A constraint whose first item is the root's layout guide (IB writes `safeArea.centerX == view.centerX` that way)
            # leaves its group: those go in front of all others, the last group's first.
            kids = self.kids(decl)

            def place(ik):
                r = ik[1].find("rect[@key='frame']")
                return (self.YSIGN * float(r.get("y")), float(r.get("x")), ik[0]) if r is not None else (0.0, 0.0, ik[0])

            if self.YSIGN == -1:
                # AppKit (4.INIX-618: CollectionMenu, the 16 macos618e probes, OrderScroll, OrderChain, OrderStagger, OrderTieX, all on Xcode 26.0 and 27.0): by the
                # distance of each view's top-left corner from the superview's, in the document's frames (not the solved ones: MetricsCentre, MetricsTrail)
                dr = decl.find("rect[@key='frame']")
                dh = float(dr.get("height")) if dr is not None else 0.0

                def corner(ik):
                    r = ik[1].find("rect[@key='frame']")
                    if r is None: return (0.0, ik[0])
                    x, top = float(r.get("doc-x", r.get("x"))), dh - float(r.get("doc-y", r.get("y"))) - float(r.get("doc-h", r.get("height")))
                    return (math.hypot(x, top), ik[0])
                order = [did] + [k.get("id") for _, k in sorted(enumerate(kids), key=corner)]
            else:
                order = [did] + [k.get("id") for _, k in sorted(enumerate(kids), key=place)]
            # inside an owner group a view's constraint with itself (an aspect ratio) comes after its size constraints (3.INIX-570, CollectionMain)
            for g in {r["owner"] for r in recs}:
                rk = {r["rank"] for r in recs if r["owner"] == g}
                need(not any(x[1:] in ((1, -4.5), (1, -2.5)) for x in rk) or not any(x[1] == 0 or x[1:] in ((1, -1), (1, -2)) for x in rk if x[0] == next(
                    y[0] for y in rk if y[1:] in ((1, -4.5), (1, -2.5)))), "a relative width or height next to a centre or a left/right edge has no reference output")
            recs.sort(key=lambda r: (order.index(r["owner"]), r["selfc"] and r["owner"] == did, r["rank"], r["n"]))
            gf = [r for r in recs if r["i1"] in self.guides and r["i2"] is not None]
            # the guide-first constraints in rank order, equal ranks the last group's first (4.INIX-551: centerX only; 3.INIX-570, CollectionMain:
            # trailing before bottom, in one group and across two)
            gf.sort(key=lambda r: (r["rank"], -order.index(r["owner"]), r["n"]))
            out[did] = gf + [r for r in recs if r not in gf]
        return out

    def constraint_obj(self, c, i1, i2, a1, a2, cat=None):
        k = float(c.get("constant", 0))
        for var in c.findall("variation"):
            need(DEVICE, "constant variations need an iPhone portrait design device (the stored constant follows it)")
            if all(DEVICE.get(n) == v for n, _, v in (x.partition("=") for x in var.get("key").split(","))):
                k = float(var.get("constant"))
        mg = ("leadingMargin", "trailingMargin", "topMargin", "bottomMargin")  # top and bottom: CollectionGrid (tvOS), also 8
        margin = a1 in mg or a2 in mg
        need(k == 0 or not ({a1, a2} & {"centerXWithinMargins", "centerYWithinMargins"}), "a constant on a centre-within-margins constraint was never observed")
        v = [f("NSFirstItem", "object", self.item(i1)), f("NSFirstAttributeV2", "int8", ATTR[a1]),
             f("NSFirstAttribute", "int8", V1ATTR.get(a1, ATTR[a1]))]
        rel = {None: 0, "equal": 0, "greaterThanOrEqual": 1, "lessThanOrEqual": -1}[c.get("relation")]
        if rel:  # after the first attribute, before the second item (also for the size constraint, which has none)
            v.append(f("NSRelation", "int8" if rel > 0 else "int64", rel))  # -1 is stored as int64 (ConstraintKinds)
        if i2 is not None:
            v += [f("NSSecondItem", "object", self.item(i2)), f("NSSecondAttributeV2", "int8", ATTR[a2]),
                  f("NSSecondAttribute", "int8", V1ATTR.get(a2, ATTR[a2]))]
        mult = c.get("multiplier", "1")
        mult = mult.replace(":", "/")  # IB writes an aspect ratio as "1:1" (3.INIX-570)
        mult = float(mult.split("/")[0]) / float(mult.split("/")[1]) if "/" in mult else float(mult)  # IB writes a fraction as "1/3" (4.INIX-551)
        mult = struct.unpack("<f", struct.pack("<f", mult))[0]  # ibtool keeps the multiplier as a float (1/3 is stored as 0.3333333432674408, ConstraintOrder551)
        if mult != 1:
            need(i2 is not None, "a multiplier on a size constraint was never observed")
            v.insert(3, f("NSMultiplier", "double", mult))  # after NSFirstAttribute, before NSSecondItem (one sample)
        sym = c.get("symbolic") == "YES"
        if sym:  # system spacing (IB's "Standard"): the symbolic NSSpace instead of the constant (4.INIX-551, two samples in TemplateLaunch)
            # 4.INIX-618 (CollectionMenu): 12 in AppKit; 4.INIX-608 (CellPicker608): 8 between two sibling views, the standard sibling spacing
            need((k == 20 or k == 12 and self.YSIGN == -1 or k == 8 and cat == 3) and not margin and rel in (0, 1) and mult == 1 and c.get("priority") in (None, "1000"),
                 "only a plain symbolic constant of 20, 12 in AppKit (CollectionMenu) or 8 between siblings has reference output")
            v.append(f("NSSymbolicConstant", "object", self.b.s("NSSpace")))
        elif k and not margin:
            v.append(f("NSConstantV2", "double", k))
        v.append(f("NSShouldBeArchived", "false"))
        if c.get("priority") not in (None, "1000"):
            v.append(f("NSPriority", "int16", int(c.get("priority"))))
        if margin:  # two samples (leading and trailing margin): the old-format constant adds the 8 pt default margin
            v.append(f("NSConstant", "double", k + 8.0))
        elif k and not sym:
            v.append(f("NSConstant", "double", k))
        return O("NSLayoutConstraint", *v)


def view_fields(ctx, el, plans, cls_swap=False):
    """Fill the object of view element `el` (and recurse); returns nothing, the object is in ctx.ids."""
    b, o, t = ctx.b, ctx.ids[el.get("id")], el.tag
    vid = el.get("id")
    recs = plans.get(vid, [])
    live = [r for r in recs if not r["excl"]]
    kids = ctx.kids(el)
    for k in kids:
        view_fields(ctx, k, plans)
    tvg, tvc = (tv_guides(ctx, o) if (TV[0] or LEGACY[0]) and t == "view" and el is ctx.root else ([], []))
    ctx.tvg = tvg
    sub = [f("UISubviews", "object", b.arr([ctx.ids[k.get("id")] for k in kids] + tvg))] if kids or tvg or t == "tableViewCell" else []
    if t == "tableViewCell":
        sub = [f("UISubviews", "object", b.arr([ctx.ids[k.get("id")] for k in kids] + [ctx.sep(vid)]))]
    # A size constraint on a control (label, button, image view) and a constraint between a view and itself live on the item; every
    # other constraint, including the size of a plain view, lives on the view that declares it (ConstraintKinds, ConstraintOrder).
    own = [r["obj"] for r in sum(plans.values(), []) if r["itemown"] and r["i1"] == vid and not r["excl"]]
    twos = [r["obj"] for r in live if not r["itemown"]]
    cons = [f("UIViewAutolayoutConstraints", "object", b.arr(tvc + twos + own))] if tvc + twos + own else []
    # archived only for a view some constraint refers to (FontsColors2 probes: a lone label with the attribute has no key)
    refd = {c.get(x) for c in ctx.root.iter("constraint") for x in ("firstItem", "secondItem")}
    notr = [f("UIViewDoesNotTranslateAutoresizingMaskIntoConstraints", "false")] if el.get("translatesAutoresizingMaskIntoConstraints") == "NO" and el.get("id") in refd else []
    sem = [f("UIViewSemanticContentAttribute", "int8", 0)] + ([] if TV[0] else [f("UIViewLargeContentStoredProperties", "nil")])
    cm = CONTENT_MODE[el.get("contentMode", "scaleToFill")]
    nui = [f("UIUserInteractionDisabled", "false")] if el.get("userInteractionEnabled") == "NO" else []
    if t in ("view", "tableView", "containerView") and not (t == "view" and el.get("key") == "contentView"):
        only(el, ("key", "id", "opaque", "contentMode", "customClass", "customModule", "customModuleProvider", "clipsSubviews", "translatesAutoresizingMaskIntoConstraints",
                  "alwaysBounceVertical", "dataMode", "style", "separatorStyle", "rowHeight", "estimatedRowHeight",
                  "sectionHeaderHeight", "sectionFooterHeight", "allowsSelection", "userLabel"))  # userLabel: a name in IB only, not archived
        bg = bg_color(b, el, t == "tableView")
        o.fields = geom(el) + sub + ([f("UIBackgroundColor", "object", bg)] if bg else []) + [
            f("UIDeepDrawRect", "false")] + ([] if el.get("opaque") == "NO" else [f("UIOpaque", "false")]) + [
            f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", mask(el, 18 if el is ctx.root else 36))]
        if t == "tableView":
            # 4.INIX-551 (SplitStatic): grouped style, static cells, allowsSelection NO, a refresh control, the document tint
            need(el.get("style") in ("plain", "grouped") and el.get("dataMode") in ("prototypes", "static"), "only plain or grouped, prototype or static tables are supported")
            fixed(el, separatorStyle="default", clipsSubviews="YES", alwaysBounceVertical="YES", allowsSelection=el.get("allowsSelection", "YES"))
            need(el.get("allowsSelection", "YES") in ("YES", "NO"), "allowsSelection is YES or NO")
            need(el is ctx.root or TINT[0] is None, "a document tint on a nested table has no reference output")
            static = el.get("dataMode") == "static"
            style = 1 if el.get("style") == "grouped" else 0
            fl = lambda k, d=-1: float(el.get(k, d))
            rc = [f("UIRefreshControl", "object", ctx.refresh)] if ctx.refresh is not None else []
            need(not cons, "constraints owned by a table view have no reference output")
            o.fields += [f("UIClipsToBounds", "false")] + notr + tint(b) + sem + [  # notr: a table below the root (3.INIX-570, AutoSizingTable)
                f("UIScrollViewIndicatorInsetAdjustmentBehavior", "int8", 1), f("UIBouncesZoom", "false"),
                f("UIAlwaysBounceVertical", "false")] + rc + [f("UIScrollViewContentInsetAdjustmentBehavior", "int8", 0),
                f("UITableViewStyle", "int8", style), f("UIStyle", "int8", style), f("UISeparatorStyle", "int8", 1),
                f("UISeparatorStyleIOS5AndLater", "int8", 1), f("UIPrefetchingEnabled", "false"),
                f("UIRowHeight", "float", fl("rowHeight")), f("UISectionHeaderHeight", "float", fl("sectionHeaderHeight")),
                f("UISectionFooterHeight", "float", fl("sectionFooterHeight")),
                f("UIEstimatedRowHeight", "float", fl("estimatedRowHeight", 0)), f("UIEstimatedSectionHeaderHeight", "float", 0.0),  # absent: 0 (SplitStatic)
                f("UIEstimatedSectionFooterHeight", "float", 0.0), f("UIFillerRowHeight", "double", 0.0),
                f("UISectionHeaderTopPadding", "double", -1.0)] + ([f("UIAllowsSelection", "true")] if el.get("allowsSelection") == "NO" else []) + [
                f("UIInsetsContentViewsToSafeArea", "false"),
                *([f("UITableHeaderView", "object", ctx.ids[el.find("*[@key='tableHeaderView']").get("id")])] if el.find("*[@key='tableHeaderView']") is not None else []),
                *([] if static else [f("UITableViewCellPrototypeNibs", "object", ctx.protos), f("UITableViewCellPrototypeNibExternalObjects", "object", ctx.proto_ext)]),
                f("UISeparatorInsetReference", "int8", 0)]
            if static:
                for cell in el.findall("sections/tableViewSection/cells/tableViewCell"):
                    view_fields(ctx, cell, plans)
        else:
            lg = [f("UIViewLayoutGuides", "object", b.arr([ctx.real_guides[g] for g in ctx.real_guides]))] if ctx.real_guides and el is ctx.root else []
            o.fields += notr + cons + lg + sem
            cust = el.get("customClass")
            if cust:
                mod = el.get("customModule")
                o.cls = "UIClassSwapper"
                o.fields += [f("UIClassName", "object", b.s(f"_TtC{len(mod)}{mod}{len(cust)}{cust}")),
                             f("UIOriginalClassName", "object", b.s("UIView"))]
    elif t == "label" and vid in ctx.cell_labels:
        # the text or detail label of a styled cell (4.INIX-551, SplitStatic: static Default cells, prototype Value1 and Default cells)
        only(el, ("key", "id", "opaque", "multipleTouchEnabled", "contentMode", "text", "textAlignment", "lineBreakMode", "baselineAdjustment",
                  "adjustsFontSizeToFit", "clipsSubviews", "numberOfLines", "insetsLayoutMarginsFromSafeArea", "adjustsFontForContentSizeCategory"))
        fixed(el, opaque="NO", multipleTouchEnabled="YES", lineBreakMode="tailTruncation", baselineAdjustment="alignBaselines", adjustsFontSizeToFit="NO")
        need(not kids and el.find("constraints") is None, "a cell label with subviews or constraints")
        tc, hc = el.find("color[@key='textColor']"), el.find("color[@key='highlightedColor']")
        # 4.INIX-608 (CellValue1608, CellSubtitle608): a nil text colour is the label colour that does not follow the traits, as on a plain label
        tc_nil = el.find("nil[@key='textColor']") is not None
        need(not (tc is not None and tc_nil) and (hc is not None or el.find("nil[@key='highlightedColor']") is not None),
             "a cell label needs at most one text colour (none: the label colour) and a highlighted colour element")
        need(el.get("insetsLayoutMarginsFromSafeArea", "NO") == "NO" and el.get("adjustsFontForContentSizeCategory", "NO") in ("NO", "YES"),
             "insetsLayoutMarginsFromSafeArea YES on a cell label has no reference output")
        ilm = [f("UIViewInsetsLayoutMarginsFromSafeArea", "int8", 0)] if el.get("insetsLayoutMarginsFromSafeArea") == "NO" else []
        dyn = [f("UIAdjustsFontForContentSizeCategory", "false")] if el.get("adjustsFontForContentSizeCategory") == "YES" else []
        st = el.find("string[@key='text']")
        text = st.text or "" if st is not None else el.get("text", "")
        nl = int(el.get("numberOfLines", "1"))
        m = mask(el, 0)
        o.fields = geom(el) + [f("UIDeepDrawRect", "false"), f("UIMultipleTouchEnabled", "false"), f("UIAutoresizeSubviews", "false")] + \
            ([f("UIAutoresizingMask", "int8", m)] if m else []) + [f("UIContentMode", "int8", cm)] + \
            ([f("UIClipsToBounds", "false")] if el.get("clipsSubviews") == "YES" else []) + ilm + sem + [
            f("UIText", "object", b.s(text))] + dyn + [f("UIFont", "object", font(b, el)),
            f("UITextColor", "object", color_obj(b, tc) if tc is not None else sys_color(b, "labelColor", 0.0))] + \
            ([f("UIHighlightedColor", "object", color_obj(b, hc))] if hc is not None else []) + [f("UIShadowOffset", "data", pt(0, -1))] + \
            ([f("UINumberOfLines", "int8", nl)] if nl != 1 else []) + [
            f("UITextAlignment", "int8", ALIGN[el.get("textAlignment", "left")]), f("UIDisableUpdateTextColorOnTraitCollectionChange", "true" if tc_nil else "false")]
    elif t == "label":
        only(el, ("key", "id", "opaque", "userInteractionEnabled", "contentMode", "horizontalHuggingPriority",
                  "verticalHuggingPriority", "text", "textAlignment", "lineBreakMode", "baselineAdjustment",
                  "adjustsFontSizeToFit", "translatesAutoresizingMaskIntoConstraints", "clipsSubviews", "minimumFontSize", "numberOfLines", "userLabel",
                  "adjustsFontForContentSizeCategory"))
        need(el.get("adjustsFontForContentSizeCategory", "NO") in ("NO", "YES"), "adjustsFontForContentSizeCategory is YES or NO")
        dyn = [f("UIAdjustsFontForContentSizeCategory", "false")] if el.get("adjustsFontForContentSizeCategory") == "YES" else []  # after the text (CellPicker608)
        need([c.get("key") for c in el.findall("color") if c.get("key") not in ("textColor", "backgroundColor", "highlightedColor")] == [], "a label colour other than text, background or highlighted")
        hc = el.find("color[@key='highlightedColor']")  # 3.INIX-570 (CollectionMain, one sample): after the text colour
        lbg = bg_color(b, el)  # 3.INIX-570 (CollectionMain, one sample): after the centre
        tc = el.find("color[@key='textColor']")
        # 4.INIX-551 (LaunchMultiline, written by Xcode 12): no textColor element at all is the label colour that follows the traits;
        # a nil textColor (FontsColors) is the label colour that does not
        tc_nil = el.find("nil[@key='textColor']") is not None
        need(not (tc is not None and tc_nil), "a label with two textColor elements")
        st = el.find("string[@key='text']")
        need(st is None or el.get("text") is None, "a label with a text attribute and a text element")
        text = st.text or "" if st is not None else el.get("text", "")
        nl = int(el.get("numberOfLines", "1"))
        need(nl >= 0, "a negative numberOfLines")
        fixed(el, baselineAdjustment="alignBaselines", opaque="NO", clipsSubviews="YES")
        need(el.get("lineBreakMode", "tailTruncation") in LINE_BREAK, f"unsupported line break mode {el.get('lineBreakMode')}")
        # 4.INIX-551 (TemplateLaunch, the Xcode 8 launch screen template): no adjustsFontSizeToFit means YES, with minimumFontSize and its scale factor
        fit = el.get("adjustsFontSizeToFit", "YES")
        need(fit == "NO" or el.get("minimumFontSize"), "a label that adjusts its font size needs minimumFontSize (no other sample)")
        need(fit in ("NO", "YES") and (fit == "YES" or not el.get("minimumFontSize")), "minimumFontSize without font size adjustment has no reference output")
        fd = el.find("fontDescription")
        fitf = [f("UIAdjustsFontSizeToFit", "false"), f("UIMinimumFontSize", "float", float(el.get("minimumFontSize")))] if fit == "YES" else []
        lbm = LINE_BREAK[el.get("lineBreakMode", "tailTruncation")]
        o.fields = geom(el) + ([f("UIBackgroundColor", "object", lbg)] if lbg else []) + [f("UIDeepDrawRect", "false")] + nui + [
            f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", mask(el, 36)), f("UIContentMode", "int8", cm)] + \
            ([f("UIClipsToBounds", "false")] if el.get("clipsSubviews") == "YES" else []) + notr + cons + hug(b, el) + sem + [
            f("UIText", "object", b.s(text))] + dyn + [f("UIFont", "object", font(b, el)),
            f("UITextColor", "object", color_obj(b, tc) if tc is not None else sys_color(b, "labelColor", 0.0))] + \
            ([f("UIHighlightedColor", "object", color_obj(b, hc))] if hc is not None else []) + [f("UIShadowOffset", "data", pt(0, -1))] + \
            ([f("UINumberOfLines", "int8", nl)] if nl != 1 else []) + fitf + \
            ([f("UILineBreakMode", "int8", lbm)] if lbm != 4 else []) + [
            f("UITextAlignment", "int8", ALIGN[el.get("textAlignment", "left")])] + \
            ([f("UIMinimumScaleFactor", "float", float(el.get("minimumFontSize")) / float(fd.get("pointSize")))] if fit == "YES" else []) + [
            f("UIDisableUpdateTextColorOnTraitCollectionChange", "true" if tc_nil else "false")]
    elif t == "collectionView":
        # 4.INIX-551 (CollectionGrid, one tvOS sample): a prototype collection view with a horizontal flow layout. 3.INIX-570 (CollectionMain,
        # seven iOS samples): a vertical flow layout with the default spacing of 10, which is not written, a background colour, no prefetching key value
        only(el, ("key", "id", "clipsSubviews", "multipleTouchEnabled", "contentMode", "dataMode"), "collectionView")
        fixed(el, contentMode="scaleToFill", dataMode="prototypes")
        need(el is ctx.root and [c.get("key") for c in el.findall("color")] in ([], ["backgroundColor"]), "a collection view below the root or with a colour other than its background has no reference output")
        need(TV[0] or el.find("color") is not None, "an iOS collection view without a background colour has no reference output")
        need(not TV[0] or el.find("color") is None, "a tvOS collection view with a colour has no reference output")
        lay = el.find("collectionViewFlowLayout[@key='collectionViewLayout']")
        need(lay is not None, "only a flow layout is supported")
        only(lay, ("key", "id", "scrollDirection", "minimumLineSpacing", "minimumInteritemSpacing"), "collectionViewFlowLayout")
        sz = {z.get("key"): (float(z.get("width")), float(z.get("height"))) for z in lay.findall("size")}
        need(sz.get("headerReferenceSize", (0, 0)) == (0, 0) and sz.get("footerReferenceSize", (0, 0)) == (0, 0) and "itemSize" in sz,
             "only an item size (no header or footer size) has reference output")
        ins = lay.find("inset[@key='sectionInset']")
        inset = [float(ins.get(k)) for k in ("minY", "minX", "maxY", "maxX")] if ins is not None else [0.0] * 4
        if TV[0]:
            need(lay.get("scrollDirection") == "horizontal", "only a horizontal flow layout has reference output on tvOS")
            layout = O("UICollectionViewFlowLayout", f("UIInteritemSpacing", "float", float(lay.get("minimumInteritemSpacing", 10))),
                       f("UILineSpacing", "float", float(lay.get("minimumLineSpacing", 10))), f("UIItemSize", "data", pt(*sz["itemSize"])),
                       f("UISectionInset", "data", pt(*inset)), f("UIScrollDirection", "int8", 1))
        else:
            need(lay.get("scrollDirection") is None and lay.get("minimumLineSpacing", "10") == "10" and lay.get("minimumInteritemSpacing", "10") == "10",
                 "an iOS flow layout has reference output only vertical with the default spacing of 10")
            need(sz["itemSize"] != (50.0, 50.0) and any(inset), "an iOS flow layout with the default item size or no section inset has no reference output")
            layout = O("UICollectionViewFlowLayout", f("UIItemSize", "data", pt(*sz["itemSize"])), f("UISectionInset", "data", pt(*inset)))
        ctx.layout = layout
        bg = bg_color(b, el)
        o.fields = geom(el) + ([f("UIBackgroundColor", "object", bg)] if bg else []) + [f("UIDeepDrawRect", "false")] + ([] if el.get("opaque") == "NO" else [f("UIOpaque", "false")]) + \
            ([f("UIMultipleTouchEnabled", "false")] if el.get("multipleTouchEnabled") == "YES" else []) + [
            f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", mask(el, 18))] + \
            ([f("UIClipsToBounds", "false")] if el.get("clipsSubviews") == "YES" else []) + sem + [
            f("UIScrollViewIndicatorInsetAdjustmentBehavior", "int8", 1), f("UIBouncesZoom", "false"), f("UIDelegate", "nil"),
            f("UIScrollViewContentInsetAdjustmentBehavior", "int8", 0), f("UICollectionLayout", "object", layout),
            f("UIAllowsUserInitiatedMultipleSelection", "false"), f("UICollectionViewCellPrototypeNibExternalObjects", "object", ctx.proto_ext),
            f("UICollectionViewCellNibDict", "object", ctx.protos), f("UICollectionViewPrefetchingEnabled", "true" if TV[0] else "false")]
    elif t == "collectionViewCell":
        only(el, ("key", "id", "opaque", "clipsSubviews", "multipleTouchEnabled", "contentMode", "reuseIdentifier", "customClass", "customModule", "customModuleProvider"), "collectionViewCell")
        fixed(el, opaque="NO", multipleTouchEnabled="YES", contentMode="center")
        need(el.get("clipsSubviews") in (None, "YES"), "clipsSubviews NO on a collection view cell")
        # 4.INIX-608 (CollCell608): a top-level XIB cell names its content view <collectionViewCellContentView>; the storyboard form is <view key="contentView">
        need(not ctx.top_cell or (kids and kids[0].tag == "collectionViewCellContentView"), "a top-level collection view cell needs a <collectionViewCellContentView>")
        need(el is ctx.root and len(kids) == 1, "a collection view cell is the root of its own nib, with a content view")
        cv = ctx.ids[kids[0].get("id")]
        # the cell holds four system constraints that pin the content view to it (UIIBSystemGenerated) when its content view has subviews
        # (CollectionMain, CollectionGrid); an empty content view gets none (3.INIX-570, SbId570S09, one sample)
        auto = kids[0].find("subviews") is not None
        sysc = [O("NSLayoutConstraint", f("NSFirstItem", "object", o), f("NSFirstAttributeV2", "int8", a), f("NSFirstAttribute", "int8", a),
                  f("NSSecondItem", "object", cv), f("NSSecondAttributeV2", "int8", a), f("NSSecondAttribute", "int8", a), f("NSShouldBeArchived", "false"),
                  f("NSLayoutIdentifier", "object", b.s("UIIBSystemGenerated"))) for a in (5, 6, 3, 4)]
        o.fields = geom(el) + sub + [f("UIDeepDrawRect", "false"), f("UIMultipleTouchEnabled", "false"), f("UIAutoresizeSubviews", "false"),
            *([f("UIAutoresizingMask", "int8", mask(el, 36))] if mask(el, 36) else []), f("UIContentMode", "int8", cm)] + ([f("UIClipsToBounds", "false")] if el.get("clipsSubviews") == "YES" else []) + [
            *([f("UIViewAutolayoutConstraints", "object", b.arr(sysc))] if auto else [])] + sem + [
            f("UIReuseIdentifier", "object", b.s(el.get("reuseIdentifier"))), f("UISystemBackgroundView", "nil"),
            f("UIContentConfigurationView", "nil"), f("UIContentView", "object", cv)]
        cust = el.get("customClass")
        if cust:
            mod = el.get("customModule")
            need(mod, "a custom cell class needs a module")
            o.cls = "UIClassSwapper"
            o.fields += [f("UIClassName", "object", b.s(f"_TtC{len(mod)}{mod}{len(cust)}{cust}")),
                         f("UIOriginalClassName", "object", b.s("UICollectionViewCell"))]
    elif t == "collectionViewCellContentView":
        # 4.INIX-608 (CollCell608, one sample): the content view of a top-level XIB collection view cell
        only(el, ("key", "id", "opaque", "clipsSubviews", "multipleTouchEnabled", "contentMode", "insetsLayoutMarginsFromSafeArea"), "collectionViewCellContentView")
        fixed(el, opaque="NO", clipsSubviews="YES", multipleTouchEnabled="YES", contentMode="center", insetsLayoutMarginsFromSafeArea="NO")
        need(ctx.top_cell and el.get("insetsLayoutMarginsFromSafeArea") == "NO" and cons, "only a top-level cell's content view with constraints and insetsLayoutMarginsFromSafeArea NO has reference output")
        o.fields = geom(el) + sub + [f("UIDeepDrawRect", "false"), f("UIMultipleTouchEnabled", "false"), f("UIAutoresizeSubviews", "false"),
            f("UIContentMode", "int8", cm), f("UIClipsToBounds", "false"), f("UIViewDoesNotTranslateAutoresizingMaskIntoConstraints", "false")] + cons + [
            f("UIViewInsetsLayoutMarginsFromSafeArea", "int8", 0)] + sem
    elif t == "collectionReusableView":
        # 4.INIX-608 (CollHeader608, one sample): a top-level XIB reusable view (a section header)
        only(el, ("id", "opaque", "clipsSubviews", "multipleTouchEnabled", "contentMode", "reuseIdentifier", "customClass", "customModule", "customModuleProvider"), "collectionReusableView")
        fixed(el, opaque="NO", clipsSubviews="YES", multipleTouchEnabled="YES", contentMode="center")
        need(el is ctx.root and ctx.top_cell, "a reusable view is the top-level object of its own XIB")
        need(mask(el, None) == 0 and el.get("reuseIdentifier") is not None, "only an empty autoresizing mask and a reuse identifier have reference output")
        bg = bg_color(b, el)
        o.fields = geom(el) + sub + ([f("UIBackgroundColor", "object", bg)] if bg else []) + [f("UIDeepDrawRect", "false"), f("UIMultipleTouchEnabled", "false"),
            f("UIAutoresizeSubviews", "false"), f("UIContentMode", "int8", cm), f("UIClipsToBounds", "false")] + cons + sem + [
            f("UIReuseIdentifier", "object", b.s(el.get("reuseIdentifier")))]
        cust = el.get("customClass")
        if cust:
            mod = el.get("customModule")
            need(mod and el.get("customModuleProvider") == "target", "a custom reusable view class needs its target module")
            o.cls = "UIClassSwapper"
            o.fields += [f("UIClassName", "object", b.s(f"_TtC{len(mod)}{mod}{len(cust)}{cust}")), f("UIOriginalClassName", "object", b.s("UICollectionReusableView"))]
    elif t == "view" and el.get("key") == "contentView":
        # a collection view cell's content view: ibtool writes the same keys whatever the document says (CollectionGrid)
        o.fields = geom(el) + sub + [f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIAutoresizeSubviews", "false")] + \
            ([f("UIViewDoesNotTranslateAutoresizingMaskIntoConstraints", "false")] if cons else []) + cons + sem
    elif t == "imageView":
        only(el, ("key", "id", "clipsSubviews", "userInteractionEnabled", "contentMode", "horizontalHuggingPriority", "verticalHuggingPriority",
                  "translatesAutoresizingMaskIntoConstraints", "image", "catalog", "customClass", "customModule", "customModuleProvider", "userLabel"))  # userLabel: IB's outline name, not archived (CellPicker608)
        img = [f("UIImage", "object", image_obj(b, el.get("image"), el.get("catalog")))] if el.get("image") else []
        if ctx.top_level:  # a scene-level image view (SplitStatic, one sample): the document tint, no content mode or clipping when not set
            need(el.get("userInteractionEnabled") == "NO" and not el.get("clipsSubviews") and not own and not notr and not el.get("customClass"), "only the sampled top-level image view")
            o.fields = geom(el) + [f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIUserInteractionDisabled", "false"),
                f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", mask(el, 36))] + \
                ([f("UIContentMode", "int8", cm)] if cm else []) + tint(b) + hug(b, el) + sem + img
        else:
            # content mode, clipping and disabled interaction only when the document sets them (CollectionGrid: none of the three)
            o.fields = geom(el) + [f("UIDeepDrawRect", "false"), f("UIOpaque", "false")] + nui + [
                f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", mask(el, 36))] + ([f("UIContentMode", "int8", cm)] if cm else []) + \
                ([f("UIClipsToBounds", "false")] if el.get("clipsSubviews") == "YES" else []) + notr + \
                cons + hug(b, el) + sem + img
            if el.get("customClass"):  # 3.INIX-570 (CollectionMain: Kingfisher's AnimatedImageView, one sample)
                need(el.get("customModule"), "a custom image view class needs a module")
                o.cls = "UIClassSwapper"
                o.fields += [f("UIClassName", "object", b.s(f"_TtC{len(el.get('customModule'))}{el.get('customModule')}{len(el.get('customClass'))}{el.get('customClass')}")),
                             f("UIOriginalClassName", "object", b.s("UIImageView"))]
    elif t == "scrollView":  # 3.INIX-570 (CollectionMain: Kingfisher's zooming detail image, one sample)
        only(el, ("key", "id", "clipsSubviews", "multipleTouchEnabled", "contentMode", "showsHorizontalScrollIndicator", "showsVerticalScrollIndicator",
                  "minimumZoomScale", "maximumZoomScale", "translatesAutoresizingMaskIntoConstraints"), "scrollView")
        fixed(el, contentMode="scaleToFill", clipsSubviews="YES", multipleTouchEnabled="YES")
        need(el.find("color") is None and el is not ctx.root, "a scroll view with a colour or as the root view has no reference output")
        zoom = lambda k: struct.unpack("<f", struct.pack("<f", float(el.get(k, 1))))[0]
        o.fields = geom(el) + sub + [f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIMultipleTouchEnabled", "false"), f("UIAutoresizeSubviews", "false"),
            f("UIAutoresizingMask", "int8", mask(el, 36)), f("UIClipsToBounds", "false")] + notr + cons + sem + [
            f("UIScrollViewIndicatorInsetAdjustmentBehavior", "int8", 1)] + \
            [f(k, "true") for a, k in (("showsHorizontalScrollIndicator", "UIShowsHorizontalScrollIndicator"), ("showsVerticalScrollIndicator", "UIShowsVerticalScrollIndicator"))
             if el.get(a) == "NO"] + [f("UIBouncesZoom", "false")] + \
            ([f("UIMinimumZoomScale", "float", zoom("minimumZoomScale"))] if zoom("minimumZoomScale") != 1 else []) + \
            ([f("UIMaximumZoomScale", "float", zoom("maximumZoomScale"))] if zoom("maximumZoomScale") != 1 else []) + [
            f("UIScrollViewContentInsetAdjustmentBehavior", "int8", 0)]
    elif t == "pickerView":  # 3.INIX-570 (CollectionMain: Kingfisher's transition picker, one sample)
        only(el, ("key", "id", "contentMode", "translatesAutoresizingMaskIntoConstraints"), "pickerView")
        fixed(el, contentMode="scaleToFill")
        need(not kids and not cons and [c.get("key") for c in el.findall("color")] in ([], ["backgroundColor"]), "a picker view with subviews, own constraints or a colour other than its background")
        bg = bg_color(b, el)
        o.fields = geom(el) + ([f("UIBackgroundColor", "object", bg)] if bg else []) + [f("UIDeepDrawRect", "false"), f("UIOpaque", "false"),
            f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", mask(el, 36))] + notr + [
            f("UIViewContentHuggingPriority", "object", b.s("{250, 250}"))] + sem + [f("UIAllowSelectingCells", "false")]
    elif t == "button":
        only(el, ("key", "id", "opaque", "contentMode", "contentHorizontalAlignment", "contentVerticalAlignment", "buttonType",
                  "lineBreakMode", "translatesAutoresizingMaskIntoConstraints"))
        bc, typ = el.find("buttonConfiguration"), el.get("buttonType")
        need(typ in BUTTON_TYPE, f"unsupported button type {typ}")
        head = geom(el) + [f("UIDeepDrawRect", "false"), f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", mask(el, 36))] + notr + cons
        if typ in ("detailDisclosure", "infoLight", "contactAdd") and not hug(b, el):
            head += [f("UIViewContentHuggingPriority", "object", b.s("{250, 250}"))]  # these types have an intrinsic size: 250 both ways
        else:
            head += hug(b, el)
        head += sem
        adj = [f("UIAdjustsImageWhenHighlighted", "false"), f("UIAdjustsImageWhenDisabled", "false")]
        tcode = [f("UIButtonType", "int8", BUTTON_TYPE[typ])] if BUTTON_TYPE[typ] else []
        ins = el.findall("inset")
        need(all(i.get("key") == "imageEdgeInsets" for i in ins) and (not ins or bc is not None), "only image edge insets on a configured button have reference output")
        # 3.INIX-570 (CollectionMain, one sample: IB writes DBL_MIN as the right inset): top, left, bottom, right, after the button type
        iei = [f("UIImageEdgeInsets", "data", pt(*(float(ins[0].get(k)) for k in ("minY", "minX", "maxY", "maxX"))))] if ins else []
        if bc is not None:
            need(typ == "system" and bc.get("style") in BUTTON_STYLE, "a button configuration needs a system button and a known style")
            o.fields = head + adj + tcode + iei + [f("UIButtonConfiguration", "object", button_config(b, bc))]
        else:
            st = el.find("state[@key='normal']")
            need(st is not None, "a button without configuration needs a normal state")
            only(st, ("key", "title"), "state")
            need(len(el.findall("state")) == 1, "only the normal state is supported")
            zero = b.colors.setdefault("num0", O("NSNumber", f("NS.intval", "int8", 0)))
            content = O("UIButtonContent", f("UITitle", "object", b.s(st.get("title", ""))))
            stateful = [f("UIButtonStatefulContent", "object", b.arr([zero, content], "NSMutableDictionary"))]
            if XCODE27 and typ in ("detailDisclosure", "infoLight", "contactAdd"):
                stateful = []  # Xcode 27 drops the title content of the three icon button types
            size = {"system": 15.0, "roundedRect": 15.0, "custom": 18.0}.get(typ)  # default title font; the three icon types have none
            if TV[0]:
                need(typ == "system", "only the system button is supported on tvOS")
                size = 29.0
            fd = ET.Element("fontDescription", {"type": "system", "pointSize": str(size)})
            fnt = [f("UIFont", "object", font(b, ET.fromstring(f'<x><fontDescription type="system" pointSize="{size}"/></x>')) if not TV[0] else tv_button_font(b))] if size else []
            o.fields = head + stateful + adj + tcode + fnt + [f("UIButtonConfiguration", "nil")]
    elif t == "tableViewCell":
        x, y, w, h = rect(el)
        need(el.get("accessoryType") in (None, "disclosureIndicator"), "only no accessory or a disclosure indicator is supported")  # enum 1: one sample
        sepy = h - 0.5
        only(el, ("key", "id", "clipsSubviews", "contentMode", "preservesSuperviewLayoutMargins", "selectionStyle", "indentationWidth", "indentationLevel",
                  "reuseIdentifier", "accessoryType", "hidesAccessoryWhenEditing", "textLabel", "detailTextLabel", "style", "rowHeight",
                  "customClass", "customModule", "customModuleProvider"), "tableViewCell")
        # 4.INIX-608 (CellCheck608): a top-level cell with selectionStyle none and a checkmark gets a _UISystemBackgroundView with a background configuration;
        # one sample for two changed attributes, so a top-level cell keeps the selection style default
        need(not ctx.top_cell or el.get("selectionStyle", "default") == "default", "a top-level cell's selection style other than default has one sample (with a checkmark)")
        ins = el.find("inset[@key='separatorInset']")
        need(ins is None or ctx.top_cell, "a separator inset on a prototype cell has no reference output")
        if ins is not None:  # ios608 CellPicker608 and CellPickerFolder608: left insets 50 and 80
            only(ins, ("key", "minX", "minY", "maxX", "maxY"), "inset")
            need(float(ins.get("minY")) == float(ins.get("maxY")) == float(ins.get("maxX")) == 0, "only a left separator inset has reference output")
        inl = float(ins.get("minX")) if ins is not None else 0.0
        fixed(el, contentMode="scaleToFill", hidesAccessoryWhenEditing=el.get("hidesAccessoryWhenEditing", "NO"))
        need(el.get("hidesAccessoryWhenEditing", "NO") == "NO" or el.get("accessoryType") is None, "hidesAccessoryWhenEditing YES with an accessory has no sample")
        # 4.INIX-551 (SplitStatic): IB styles Default and Value1, selection styles blue and none (default is omitted), an indentation level,
        # a background colour; clipping and preserved margins only when the document says so
        cstyle = {None: 0, "IBUITableViewCellStyleDefault": 0, "IBUITableViewCellStyleValue1": 1, "IBUITableViewCellStyleSubtitle": 3}
        need(el.get("style") in cstyle, f"unsupported cell style {el.get('style')}")
        sel = {"default": None, "blue": 1, "none": 0}
        need(el.get("selectionStyle", "default") in sel, f"unsupported selection style {el.get('selectionStyle')}")
        bgc = bg_color(b, el)
        text_l = [ctx.ids[el.get("textLabel")]] if el.get("textLabel") else []
        det_l = [ctx.ids[el.get("detailTextLabel")]] if el.get("detailTextLabel") else []
        o.fields = geom(el) + sub + ([f("UIBackgroundColor", "object", bgc)] if bgc else []) + [
            f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIAutoresizeSubviews", "false")] + \
            ([f("UIClipsToBounds", "false")] if el.get("clipsSubviews") == "YES" else []) + \
            ([f("UIViewPreservesSuperviewMargins", "false"), f("UIViewPreservesSpecificSuperviewMargins", "int8", 15)]
             if el.get("preservesSuperviewLayoutMargins") == "YES" else []) + sem + [
            *([f("UIReuseIdentifier", "object", b.s(el.get("reuseIdentifier")))] if el.get("reuseIdentifier") is not None else [])] + \
            ([f("UITableViewCellStyle", "int8", cstyle[el.get("style")])] if cstyle[el.get("style")] else []) + \
            ([f("UIIndentationLevel", "int8", int(el.get("indentationLevel")))] if el.get("indentationLevel") else []) + \
            ([f("UISelectionStyle", "int8", sel[el.get("selectionStyle")])] if sel[el.get("selectionStyle", "default")] is not None else []) + [
            *([f("UIAccessoryType", "int8", 1)] if el.get("accessoryType") else []),
            f("UIIndentationWidth", "float", float(el.get("indentationWidth")))] + \
            ([f("UISeparatorInset", "data", pt(0, inl, 0, 0))] if ins is not None else []) + \
            ([f("UITableCellBackgroundColorSet", "false")] if bgc else []) + [f("UISystemBackgroundView", "nil"),
            f("UIContentConfigurationView", "nil"), f("UIContentView", "object", ctx.ids[kids[0].get("id")]),
            f("UITextLabel", "object", text_l[0]) if text_l else f("UITextLabel", "nil"),
            f("UIDetailTextLabel", "object", det_l[0]) if det_l else f("UIDetailTextLabel", "nil"), f("UIImageView", "nil")]
        if el.get("customClass"):  # 3.INIX-570 (CollectionMain: a prototype cell, one sample)
            mod = el.get("customModule")
            need(mod, "a custom cell class needs a module")
            o.cls = "UIClassSwapper"
            o.fields += [f("UIClassName", "object", b.s(f"_TtC{len(mod)}{mod}{len(el.get('customClass'))}{el.get('customClass')}")),
                         f("UIOriginalClassName", "object", b.s("UITableViewCell"))]
        # the separator runs from 8 past the left inset to 8 before the right edge; Xcode 27 to the right edge (ios608: insets 0, 50, 80)
        sepw, sepx = (w - 8 - inl, (w + 8 + inl) / 2) if XCODE27 else (w - 16 - inl, (w + inl) / 2)
        ctx.sep(vid).fields = [f("UIBounds", "data", pt(0, 0, sepw, 1)), f("UICenter", "data", pt(sepx, sepy)),
                          f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIAutoresizeSubviews", "false")] + sem
    elif t == "tableViewCellContentView":
        only(el, ("key", "id", "opaque", "clipsSubviews", "multipleTouchEnabled", "contentMode", "preservesSuperviewLayoutMargins",
                  "insetsLayoutMarginsFromSafeArea", "tableViewCell"), "tableViewCellContentView")
        fixed(el, opaque="NO", clipsSubviews="YES", multipleTouchEnabled="YES")
        o.fields = geom(el) + sub + [f("UIDeepDrawRect", "false"), f("UIMultipleTouchEnabled", "false"),
            f("UIAutoresizeSubviews", "false"), f("UIContentMode", "int8", cm), f("UIClipsToBounds", "false")] + cons + \
            ([f("UIViewPreservesSuperviewMargins", "false"), f("UIViewPreservesSpecificSuperviewMargins", "int8", 15)]
             if el.get("preservesSuperviewLayoutMargins") == "YES" else []) + \
            ([f("UIViewInsetsLayoutMarginsFromSafeArea", "int8", 0)] if el.get("insetsLayoutMarginsFromSafeArea") == "NO" else []) + sem
    else:
        raise ValueError(f"unsupported element <{t}>")


BUTTON_TYPE = {"custom": 0, "system": 1, "roundedRect": 1, "detailDisclosure": 2, "infoLight": 3, "infoDark": 4, "contactAdd": 5}
# style number and background colour (sRGB tint, alpha); filled is the opaque tint, plain is clear
BUTTON_STYLE = {"plain": (0, None), "gray": (1, (120 / 255, 120 / 255, 128 / 255, 0.16)), "tinted": (2, (0.0, 136 / 255, 1.0, 0.18)),
                "filled": (3, (0.0, 136 / 255, 1.0, 1.0))}


def tv_button_font(b):  # the tvOS system button title font: 29 pt medium, body text style category (one sample)
    if "tvfont" not in b.colors:
        n = b.s(".SFUI-Medium")
        attrs = b.arr([b.s("NSCTFontSizeCategoryAttribute"), O("NSNumber", f("NS.intval", "int8", 3)), b.s("NSCTFontUIUsageAttribute"),
                       b.s("UICTFontTextStyleBody"), b.s("NSFontSizeAttribute"), O("NSNumber", f("NS.dblval", "double", 29.0))], "NSDictionary")
        desc = O("UIFontDescriptor", f("UIFontDescriptorAttributes", "object", attrs), f("UIFontDescriptorOptions", "int64", 2147517444))
        b.colors["tvfont"] = O("UIFont", f("UIFontName", "object", n), f("UIFontDescriptor", "object", desc), f("UIFontPointSize", "double", 29.0),
                               f("UIFontTextStyleForScaling", "nil"), f("UIFontPointSizeForScaling", "double", 0.0),
                               f("UIFontMaximumPointSizeAfterScaling", "double", 0.0), f("UIFontTraits", "int8", 0), f("UISystemFont", "false"),
                               f("NSName", "object", n), f("NSSize", "double", 29.0))
    return b.colors["tvfont"]


def tv_guides(ctx, root):
    """tvOS without safe areas: a top and a bottom layout guide with their own constraints (Main.storyboard, one sample)."""
    b = ctx.b
    def cons(first, fa, second=None, sa=None):
        v = [f("NSFirstItem", "object", first), f("NSFirstAttributeV2", "int8", fa), f("NSFirstAttribute", "int8", fa)]
        if second is not None:
            v += [f("NSSecondItem", "object", second), f("NSSecondAttributeV2", "int8", sa), f("NSSecondAttribute", "int8", sa)]
        return O("NSLayoutConstraint", *v, f("NSShouldBeArchived", "false"))
    out, sys_all = [], []
    for ident in ("_UIViewControllerTop", "_UIViewControllerBottom"):
        g = O("_UILayoutGuide")
        supp = O("_UILayoutSupportConstraint", f("NSFirstItem", "object", g), f("NSFirstAttributeV2", "int8", 7), f("NSFirstAttribute", "int8", 7),
                 f("NSShouldBeArchived", "false"), f("NSPriority", "int16", 999))
        if ident.endswith("Top"):
            mine = [cons(g, 5, root, 5), cons(g, 3, root, 3), cons(g, 8)]
        else:
            mine = [cons(g, 5, root, 5), cons(g, 8), cons(root, 4, g, 4)]
        g.fields = [f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIHidden", "false"), f("UIAutoresizeSubviews", "false"),
                    f("UIViewDoesNotTranslateAutoresizingMaskIntoConstraints", "false"), f("UIViewAutolayoutConstraints", "object", b.arr([supp])),
                    f("UIViewSemanticContentAttribute", "int8", 0), *([] if TV[0] else [f("UIViewLargeContentStoredProperties", "nil")]),
                    f("_UILayoutGuideIdentifier", "object", b.s(ident)),
                    f("_UILayoutGuideConstraintsToRemove", "object", b.arr(mine, "NSArray"))]
        out.append(g); sys_all += mine
    return out, sys_all


def image_obj(b, name, catalog):
    if catalog is None:  # a project image (SplitStatic: "Logo" from the resources list, 250 x 40): ibtool compiles it as 1 x 1 by name
        return O("UIImageNibPlaceholder", f("UIImageWidth", "float", 1.0), f("UIImageHeight", "float", 1.0), f("UIResourceName", "object", b.s(name)),
                 f("UISystemSymbolResourceName", "nil"), f("UISymbolImageConfiguration", "nil"), f("UIResourceCatalogName", "nil"))
    need(catalog == "system", "only system symbol images are supported (no image catalog has reference output)")
    return O("UIImageNibPlaceholder", f("UIImageWidth", "float", 0.0), f("UIImageHeight", "float", 0.0), f("UIResourceName", "object", b.s(name)),
             f("UISystemSymbolResourceName", "object", b.s(name)), f("UISymbolImageConfiguration", "nil"), f("UIResourceCatalogName", "nil"))


def button_config(b, bc):  # styles plain, gray, tinted, filled (4.INIX-119); medium size, tinted system blue
    style, tint = BUTTON_STYLE[bc.get("style")]
    only(bc, ("key", "style", "title", "image", "catalog"))
    clear = sys_color(b, "clearColor", 0.0, 0.0)
    if XCODE27 and tint:
        b.colors.pop(("rgb", None, *tint), None)  # Xcode 27 gives every button configuration its own tint object (Segues: two filled buttons)
    bgc = rgb_color(b, None, *tint) if tint else clear
    hc = lambda n, v: f("hasCustomized-" + n, "true" if v else "false")
    if XCODE27:  # Xcode 27 writes each key followed by its hasCustomized flag (a plain button, SEG-02 / DET / Buttons)
        el = [("customView", "nil", None, 1), ("cornerRadius", "double", 17.0, 1), ("maskedCorners", "int8", 15, 1), ("backgroundColor", "object", bgc, 1),
              ("backgroundColorTransformerIdentifier", "int8", 0, 1), ("visualEffect", "nil", None, 1), ("visualEffectGroupName", "nil", None, 1),
              ("visualEffectblurClippingMode", "int8", 0, None), ("image", "nil", None, 1), ("imageContentMode", "int8", 0, 1),
              ("backgroundInsets", "object", b.s("{0, 0, 0, 0}"), 1), ("edgesAddingLayoutMarginsToBackgroundInsets", "int8", 0, 1),
              ("strokeColor", "object", clear, 0), ("strokeColorTransformerIdentifier", "int8", 0, 1), ("strokeWidth", "double", 1.0, 0),
              ("strokeOutset", "double", 0.0, 1), ("strokeLocation", "int8", 0, None)]
        fl = [x for n, t, v, h in el for x in [f(n, t) if t == "nil" else f(n, t, v)] + ([hc(n, h)] if h is not None else [])]
        back = O("UIBackgroundConfiguration", *fl, f("defaultStyle", "int8", 0), f("defaultStyle_v2", "int8", 0))
    else:
      back = O("UIBackgroundConfiguration", f("customView", "nil"), f("cornerRadius", "double", 17.0), f("maskedCorners", "int8", 15),
             f("backgroundColor", "object", bgc), f("backgroundColorTransformerIdentifier", "int8", 0), f("visualEffect", "nil"),
             f("visualEffectGroupName", "nil"), f("visualEffectblurClippingMode", "int8", 0), f("image", "nil"),
             f("imageContentMode", "int8", 0), f("backgroundInsets", "object", b.s("{0, 0, 0, 0}")),
             f("edgesAddingLayoutMarginsToBackgroundInsets", "int8", 0), f("strokeColor", "object", clear),
             f("strokeColorTransformerIdentifier", "int8", 0), f("strokeWidth", "double", 1.0), f("strokeOutset", "double", 0.0),
             f("strokeLocation", "int8", 0), f("defaultStyle_v2", "int8", 0), f("defaultStyle", "int8", 0),
             *[hc(n, True) for n in ("customView", "cornerRadius", "backgroundInsets", "edgesAddingLayoutMarginsToBackgroundInsets",
                                     "backgroundColor", "backgroundColorTransformerIdentifier", "visualEffect",
                                     "visualEffectGroupName", "image", "imageContentMode")],
             hc("strokeColor", False), hc("strokeColorTransformerIdentifier", True), hc("strokeWidth", False),
             hc("strokeOutset", True), hc("maskedCorners", True))
    img = f("UIButtonConfigurationImage", "object", image_obj(b, bc.get("image"), bc.get("catalog"))) if bc.get("image") else f("UIButtonConfigurationImage", "nil")
    return O("UIButtonConfiguration", f("UIButtonConfigurationButtonStyle", "int8", style), f("UIButtonConfigurationBackground", "object", back),
             f("UIButtonConfigurationCornerStyle", "int8", 0), f("UIButtonConfigurationButtonSize", "int8", 0),
             f("UIButtonConfigurationMacIdiomStyle", "int8", 0), f("UIButtonConfigurationBaseBackgroundColor", "nil"),
             f("UIButtonConfigurationBaseForegroundColor", "nil"), img,
             f("UIButtonConfigurationPreferredSymbolConfigurationForImage", "nil"),
             f("UIButtonConfigurationSymbolContentTransition", "nil"), f("UIButtonConfigurationShowsActivityIndicator", "true"),
             f("UIButtonConfigurationTitle", "object", attr_text(b, bc.get("title", ""))),
             f("UIButtonConfigurationSubtitle", "object", attr_text(b, "", False)),
             f("UIButtonConfigurationImagePlacement", "int8", 2), f("UIButtonConfigurationImagePadding", "float", 0.0),
             f("UIButtonConfigurationTitlePadding", "float", 1.0), f("UIButtonConfigurationTitleAlignment", "int8", 0))


def object_order(ctx, plans, root):
    """The encoder's list of IB objects: root, safe-area guides, the root's constraints, subviews, nested constraints."""
    rid = root.get("id")
    order = [ctx.ids[rid]]
    order += [ownerless(ctx, g) for g, v in ctx.guides.items() if v == rid]
    order += [r["obj"] for r in plans.get(rid, []) if not r["selfc"]]
    order += getattr(ctx, "tvg", [])  # the tvOS layout guides come before the views
    if rid not in plans or all(did == rid or not ctx.kids(next(v for v in ctx.views if v.get("id") == did)) for did in plans):
        order += [ctx.ids[v.get("id")] for v in ctx.views[1:]]
        order += [r["obj"] for r in plans.get(rid, []) if r["selfc"]]
        for did, recs in plans.items():
            if did != rid:
                order += [r["obj"] for r in recs]
        return order
    # 3.INIX-570 (CollectionMain: a scroll view whose content view holds an image view, one sample): when the root and a view below it with
    # subviews both declare constraints, the walk goes level by level: a view's subviews, then for each subview its constraints and its subviews.
    # (A cell's content view, the only constraint owner of its nib, keeps the order above: SplitStatic, CollectionMain.)
    need(not [r for r in plans.get(rid, []) if r["selfc"]] and not ctx.cell_labels and not any(v.tag in ("tableView", "tableViewCell") for v in ctx.views),
         "a nested constraint owner next to tables or root self-constraints has no reference output")

    def visit(el):
        ks = ctx.kids(el)
        order.extend(ctx.ids[k.get("id")] for k in ks)
        for k in ks:
            order.extend(r["obj"] for r in plans.get(k.get("id"), []))
            visit(k)
    visit(root)
    return order


def ownerless(ctx, gid):
    if gid not in ctx.__dict__.setdefault("ownerless_", {}):
        ctx.ownerless_[gid] = O("UILayoutGuide", f("UILayoutGuideOwningView", "nil"), f("UILayoutGuideIdentifier", "object", ctx.b.s("")),
                                f("UILayoutGuideOwningViewIsLocked", "true"), f("UILayoutGuideShouldBeArchived", "true"),
                                f("UILayoutGuideAllowsNegativeDimensions", "true"))
    return ctx.ownerless_[gid]


def trait_lists(ctx, plans, root, order):
    """_UITraitStorageList for size-class variations of the root view's constraints; empty list when there are none."""
    b, rid = ctx.b, root.get("id")
    recs = plans.get(rid, [])
    varied = [r for r in recs if r["el"].find("variation") is not None]
    vmasks = root.findall("variation[@key!='default']")
    if not varied and not vmasks:
        return b.empty("NSArray")
    byid = {r["el"].get("id"): r["obj"] for r in recs}
    ids = lambda m, tag: [byid[e.get("reference")] for e in m.findall(f"mask[@key='constraints']/{tag}")]
    dmask = root.find("variation[@key='default']")
    default_ex = ids(dmask, "exclude") if dmask is not None else []
    rel = [O("_UIRelationshipTraitStorageRecord", f("UITraitCollection", "object", trait0(ctx)),
             f("UIAddedObjects", "object", b.aset([])), f("UIRemovedObjects", "object", b.aset(default_ex)))]
    for m in vmasks:
        rel.append(O("_UIRelationshipTraitStorageRecord", f("UITraitCollection", "object", trait(ctx, m.get("key"))),
                     f("UIAddedObjects", "object", b.aset(ids(m, "include"))), f("UIRemovedObjects", "object", b.aset(ids(m, "exclude")))))
    cons = [r["obj"] for r in recs]
    st = [O("_UIRelationshipTraitStorage", f("UIObject", "object", ctx.ids[rid]), f("UIKeyPath", "object", b.s("traitStorageConstraints")),
            f("UIRecords", "object", b.arr(rel)), f("UIRelationshipCandidates", "object", b.aset(cons, "NSOrderedSet")))]
    # One attribute storage per varied constraint, then the same again for the varied constraints the default variation keeps
    # active (SizeClasses: 4 varied, 3 active, 7 storages; Main.storyboard's only varied constraint is excluded, so 1).
    for r in varied + [r for r in varied if not r["excl"]]:
        recs2 = []
        for v in r["el"].findall("variation"):
            val = O("_NSLayoutConstraintConstant", f("UISymbolicConstant", "nil"), f("UINumericConstant", "double", float(v.get("constant"))))
            recs2.append(O("_UIAttributeTraitStorageRecord", f("UITraitCollection", "object", trait(ctx, v.get("key"))), f("UIValue", "object", val)))
        val = O("_NSLayoutConstraintConstant", f("UISymbolicConstant", "nil"), f("UINumericConstant", "double", float(r["el"].get("constant", 0))))
        recs2.append(O("_UIAttributeTraitStorageRecord", f("UITraitCollection", "object", trait0(ctx)), f("UIValue", "object", val)))
        st.append(O("_UIAttributeTraitStorage", f("UIObject", "object", r["obj"]), f("UIKeyPath", "object", b.s("encodedConstant")),
                    f("UIRecords", "object", b.arr(recs2))))
    desc = [o for o in order[1:] if o.cls == "UILayoutGuide" or o.cls in CLASS.values()] + [r["obj"] for r in varied]
    return b.arr([O("_UITraitStorageList", f("UITopLevelObject", "object", ctx.ids[rid]), f("UITraitStorages", "object", b.arr(st, "NSArray")),
                    f("UIDescendants", "object", b.aset(desc)))], "NSArray")


def trait0(ctx):
    if ctx.b.trait0 is None:
        ctx.b.trait0 = O("UITraitCollection")
    return ctx.b.trait0


def trait(ctx, key):
    name, _, val = key.partition("=")
    need(name in TRAIT_NAME and val in SIZE_CLASS, f"unsupported variation {key}")  # one trait per variation; combined classes never observed
    return O("UITraitCollection", f(TRAIT_NAME[name], "int8", SIZE_CLASS[val]))


def conn_outlet(b, prop, src, dst):
    return O("UIRuntimeOutletConnection", f("UILabel", "object", b.s(prop)), f("UISource", "object", src), f("UIDestination", "object", dst))


XCODE27 = os.environ.get("INIX_IB_XCODE") == "27"  # Xcode 27.0 ibtool output (4.INIX-519); default is Xcode 26.0


def root_object(b, top, objs, conns, traits, launch=False):
    e = b.empty("NSArray")
    launch = launch or XCODE27  # Xcode 27 writes IBUINibLNEVersionKey into every UIKit nib (101 of 101 reference nibs)
    return O("NSObject", f("UINibTopLevelObjectsKey", "object", top), f("UINibObjectsKey", "object", b.arr(objs, "NSArray")),
             f("UINibConnectionsKey", "object", b.arr(conns, "NSArray") if conns else e), f("UINibVisibleWindowsKey", "object", e),  # none: the shared empty array (SplitStatic prototype cells)
             f("UINibAccessibilityConfigurationsKey", "object", e), f("UINibTraitStorageListsKey", "object", traits),
             f("UINibKeyValuePairsKey", "object", e), *([f("IBUINibLNEVersionKey", "int8", 1)] if launch else []))


def finish(b, rootobj):
    b.alloc(rootobj)
    return nib.write(b.out()), b.out()


# ---- XIB ----------------------------------------------------------------------------------------------------------------
def element_connections(ctx, vc_id=None):
    """Outlets and actions declared on the view tree: (outlets, events)."""
    b, outs, evs = ctx.b, [], []
    segp = getattr(ctx, "segp", {})
    for el in ctx.views:
        for sg in el.findall("connections/segue"):
            if el.tag in ("tableViewCell", "collectionViewCell"):
                continue  # the cell nib carries it
            if sg.get("kind") == "embed":
                outs.append(conn_outlet(b, "containerView", segp[sg.get("id")], ctx.ids[el.get("id")]))
            else:  # a control that triggers a segue: touchUpInside, selector perform:
                evs.append(O("UIRuntimeEventConnection", f("UILabel", "object", b.s("perform:")), f("UISource", "object", ctx.ids[el.get("id")]),
                             f("UIDestination", "object", segp[sg.get("id")]), f("UIEventMask", "int8", 64)))
        for oc in el.findall("connections/outlet"):
            dst = ctx.vc if oc.get("destination") == vc_id else ctx.ids[oc.get("destination")]
            outs.append(conn_outlet(b, oc.get("property"), ctx.ids[el.get("id")], dst))
        for ac in el.findall("connections/action"):
            need(ac.get("destination") == vc_id and vc_id, "an action must target the view controller")
            et = ac.get("eventType")
            need(et in EVENT, f"unsupported event {et}")
            evs.append(O("UIRuntimeEventConnection", f("UILabel", "object", b.s(ac.get("selector"))),
                         f("UISource", "object", ctx.ids[el.get("id")]), f("UIDestination", "object", ctx.vc),
                         f("UIEventMask", "int8" if EVENT[et] < 128 else "int16", EVENT[et])))
    return outs, evs


def compile_xib(xml_text):
    root = ET.fromstring(xml_text)
    set_device(root)
    TINT[0] = root.find("color[@key='tintColor']")
    TV[0] = False
    need(root.get("type") == "com.apple.InterfaceBuilder3.CocoaTouch.XIB" and root.get("targetRuntime") == "iOS.CocoaTouch",
         "only iOS XIB documents are supported")
    tops = [e for e in root.find("objects") if e.tag != "placeholder"]
    need(tops, "no top-level object")
    if tops[0].tag in ("tableViewCell", "collectionViewCell", "collectionReusableView"):
        need(len(tops) == 1, f"top-level objects {[e.tag for e in tops]}: a cell next to other top-level objects has no reference output")
        return top_cell_xib(tops[0])
    view, gests = tops[0], tops[1:]
    need(view.tag == "view", f"top-level <{view.tag}>: only a view, a table or collection view cell or a reusable view is supported")
    # 4.INIX-608 (ViewTap608, one sample): one tap recogniser next to the view, in the view's gestureRecognizers outlet collection, its action to the view
    need(len(gests) <= 1 and all(g.tag == "tapGestureRecognizer" for g in gests),
         f"top-level objects {[e.tag for e in tops]}: only a view with at most one tap gesture recogniser has reference output")
    b = Builder()
    fo, fr = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder")
    ctx = Ctx(b, view, [fo, fr])
    plans = ctx.plan()
    view_fields(ctx, view, plans)
    order = object_order(ctx, plans, view)
    rv = ctx.ids[view.get("id")]
    need(not any(el.find("connections") is not None for el in ctx.views[1:]), "connections on a subview of a XIB view have no reference output")
    outs = [conn_outlet(b, oc.get("property"), rv, ctx.ids[oc.get("destination")]) for oc in view.findall("connections/outlet")]
    gobj, evs = {}, []
    for g in gests:
        only(g, ("id",), "tapGestureRecognizer")
        need([c.tag for c in g] == ["connections"] and [c.tag for c in g.find("connections")] == ["action"], "a tap recogniser with exactly one action")
        gobj[g.get("id")] = O("UITapGestureRecognizer", f("UIGestureRecognizer.allowedTouchTypes", "int8", 15),
                              f("UIGestureRecognizer.requiresExclusiveTouchType", "false"), f("UITapGestureRecognizer._imp", "object", O("UITapRecognizer")))
        ac = g.find("connections/action")
        only(ac, ("selector", "destination", "id"), "action")
        need(ac.get("destination") == view.get("id"), "only a tap action to the top-level view has reference output")
        evs.append(O("UIRuntimeEventConnection", f("UILabel", "object", b.s(ac.get("selector"))), f("UISource", "object", gobj[g.get("id")]), f("UIDestination", "object", rv)))
    cols = view.findall("connections/outletCollection")
    need(sorted(c.get("destination") for c in cols) == sorted(gobj) and all(c.get("property") == "gestureRecognizers" and c.get("appends") == "YES" for c in cols),
         "only the gestureRecognizers outlet collection of the top-level view, holding its tap recogniser, has reference output")
    need(not view.findall("gestureRecognizers/*"), "gesture recognisers declared inside the view")
    colc = [O("UIRuntimeOutletCollectionConnection", f("UILabel", "object", b.s(c.get("property"))), f("UISource", "object", rv),
              f("UIDestination", "object", b.arr([gobj[c.get("destination")]])), f("runtimeCollectionClassName", "object", b.s("NSArray")),
              f("addsContentToExistingCollection", "false")) for c in cols]
    # one sample: the collection came before the plain outlet, which also is the order of their labels; refuse where the two orders differ
    lab = lambda o: o.fields[0][2].fields[0][2]
    need(colc + outs == sorted(colc + outs, key=lab) or not colc, "outlet collection and outlet order: the two orders that fit the sample differ")
    traits = trait_lists(ctx, plans, view, order)
    top = [rv] + list(gobj.values())
    return finish(b, root_object(b, b.arr([fo, fr] + top, "NSArray"), [fo, fr] + top + order[1:], colc + outs + evs, traits))


def top_cell_xib(cell):
    """4.INIX-608: a XIB whose top-level object is a table view cell (NetNewsWire's share extension and settings cells), a collection view cell or a
    collection reusable view. The nib is the storyboard prototype cell nib without the upstream placeholder, plus the cell's outlets (ios608 fixtures,
    references in docs/research/artifacts/inix-608-ibxib, Xcode 26.0 and 27.0)."""
    b = Builder()
    fo, fr = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder")
    px = [fo, fr]
    ctx = Ctx(b, cell, px)
    ctx.top_cell = True
    plans = ctx.plan()
    view_fields(ctx, cell, plans)
    order = object_order(ctx, plans, cell)
    if cell.tag == "collectionViewCell":  # CollCell608: the content view is listed, its constraints right after it, then the views (the cell's own pins are not listed)
        cv = ctx.kids(cell)[0].get("id")
        first = [r["obj"] for r in plans.get(cv, []) if not r["selfc"]]
        order = [o for o in order if o not in first]
        order[2:2] = first
    if cell.get("detailTextLabel") and cell.get("textLabel"):  # as in a prototype cell nib (SplitStatic): the detail label first
        t_, d_ = ctx.ids[cell.get("textLabel")], ctx.ids[cell.get("detailTextLabel")]
        i, j = order.index(t_), order.index(d_)
        order[min(i, j)], order[max(i, j)] = d_, t_
    outs, evs = element_connections(ctx)
    need(not evs, "actions in a top-level cell have no reference output")
    return finish(b, root_object(b, b.arr(px + [ctx.ids[cell.get("id")]], "NSArray"), px + order, outs, b.empty("NSArray")))


# ---- storyboard ---------------------------------------------------------------------------------------------------------
class Storyboard:
    def __init__(self, xml_text):
        self.root = ET.fromstring(xml_text)
        set_device(self.root)
        TV[0] = self.root.get("type") == "com.apple.InterfaceBuilder.AppleTV.Storyboard"
        need(self.root.get("type") != "com.apple.InterfaceBuilder.WatchKit.Storyboard",
             "a WatchKit storyboard (watchOS interface controllers) is not compiled on Linux: no ibtool reference for one exists yet (3.INIX-570 follow-up)")
        need(TV[0] and self.root.get("targetRuntime") == "AppleTV"
             or self.root.get("type") == "com.apple.InterfaceBuilder3.CocoaTouch.Storyboard.XIB" and self.root.get("targetRuntime") == "iOS.CocoaTouch",
             "only iOS and tvOS storyboards are supported")
        self.ctrls, self.nested = {}, {}
        TINT[0] = self.root.find("color[@key='tintColor']")
        # a controller nested in a container gets its own nib too when a segue leads to it (SplitStatic: the detail navigation controller)
        self.dest = {s.get("destination") for s in self.root.iter("segue") if s.get("kind") != "relationship"}
        for scene in self.root.findall("scenes/scene"):
            for c in scene.findall("objects/*"):
                if c.tag.endswith("Controller"):
                    need(c.tag in CTRL, f"unsupported controller <{c.tag}>")
                    need(c.tag != "collectionViewController" or getattr(c.find("*[@key='view']"), "tag", None) == "collectionView",
                         "a collection view controller has reference output with a collection view only (CollectionGrid, CollectionMain)")
                    # a view-less viewController is the Capacitor shape (one oracle sample, 3.INIX-352); other view-less kinds have none
                    need(c.tag in CONTAINERS + ("viewController", "hostingController") or c.find("*[@key='view']") is not None,
                         f"<{c.tag}> {c.get('id')} has no view element (code-built view); ibtool's nib for it is unknown")
                    self.ctrls[c.get("id")] = c
        for c in self.ctrls.values():
            for s in c.findall("connections/segue[@kind='relationship']"):
                rel = (c.tag, s.get("relationship"))
                need(rel in (("navigationController", "rootViewController"), ("tabBarController", "viewControllers"),
                             ("splitViewController", "masterViewController"), ("splitViewController", "detailViewController")),
                     "unsupported relationship segue")
                self.nested[s.get("destination")] = c
        # ibtool compiles only the reachable scenes: the entry point and what its segues lead to. Every other scene gets the
        # "is unreachable because it has no entry points" warning and no nib (4.INIX-551: the first ConstraintOrder551 run, 21 scenes in one
        # document, compiled only the initial one). A controller with a storyboard identifier is the other way in: it is compiled, reachable
        # or not, and its nib takes the identifier's name (3.INIX-570: the SbId570 probes, docs/research/artifacts/inix-570).
        self.ided = {cid for cid, c in self.ctrls.items() if c.get("storyboardIdentifier")}
        todo, self.reach = [self.root.get("initialViewController")] + sorted(self.ided), set()
        while todo:
            cid = todo.pop()
            if cid in self.reach or cid not in self.ctrls:
                continue
            self.reach.add(cid)
            todo += [s.get("destination") for s in self.ctrls[cid].iter("segue")]
        self.launch = self.root.get("launchScreen") == "YES"
        # A plain controller's root view with no safe area guide and no layout guides gets the top and bottom layout guides anyway (4.INIX-551:
        # the destination scenes of the ProtoOrder551 and SegNumber551 probes, 12 view nibs, the same objects as LegacyGuides')
        for c in self.ctrls.values():
            vw = c.find("*[@key='view']")
            if c.tag == "viewController" and vw is not None and vw.tag == "view" and vw.find("viewLayoutGuide") is None and c.find("layoutGuides") is None:
                lg = ET.SubElement(c, "layoutGuides")
                ET.SubElement(lg, "viewControllerLayoutGuide", type="top", id=c.get("id") + "-tlg")
                ET.SubElement(lg, "viewControllerLayoutGuide", type="bottom", id=c.get("id") + "-blg")
        # 4.INIX-551 (TemplateLaunch, the Xcode 8 launch screen template, and the ConstraintOrder551 probes): a document without a design
        # device is laid out on IB's 600 x 600 "any width, any height" canvas, so a controller's root view is 600 x 600 whatever its frame
        # says; the subviews keep their frames
        if self.root.find("device") is None:
            need(not TV[0], "a tvOS storyboard without a design device has no reference output")
            for c in self.ctrls.values():
                vw = c.find("*[@key='view']")
                if vw is None:
                    continue
                need(vw.tag == "view", "a document without a design device has reference output for a plain root view only")
                r = vw.find("rect[@key='frame']")
                need(r is not None and r.get("x") in ("0", "0.0") and r.get("y") in ("0", "0.0"), "a root view frame at the origin is expected")
                r.set("width", "600"); r.set("height", "600")
        # An embedded controller's root view takes the size of its container view (Segues.storyboard: 393 x 852 became 353 x 200).
        for c in self.ctrls.values():
            vw = c.find("*[@key='view']")
            for cv in (vw.iter("containerView") if vw is not None else []):
                for sg in cv.findall("connections/segue[@kind='embed']"):
                    r = self.ctrls[sg.get("destination")].find("*[@key='view']/rect[@key='frame']")
                    cr = cv.find("rect[@key='frame']")
                    r.set("width", cr.get("width")); r.set("height", cr.get("height"))

    def lne_ctrl(self, c):
        """IBUINibLNEVersionKey on a controller nib. Cause unknown; the rule fits 10 nibs with the key and 8 without (4.INIX-119):
        a plain view controller with no navigation or tab item and no segue. Actions are allowed. Outlets are allowed on iOS (3.INIX-570,
        CollectionMain: four controllers with outlets and no navigation item have the key), not on tvOS (Main.storyboard: one sample without it)."""
        v = self.view_el(c)
        # 3.INIX-570: a view-less hosting controller without a navigation item has the key (SbId570S09); with one it has not (CollectionMain)
        if c.tag == "hostingController":
            return c.find("navigationItem") is None
        return (c.tag == "viewController" and not c.findall("connections/segue") and not (TV[0] and c.findall("connections/*[@property]"))
                and c.find("navigationItem") is None and c.find("tabBarItem") is None
                and c.get("useStoryboardIdentifierAsRestorationIdentifier") != "YES"  # 3.INIX-570, SbId570S07: no key (one sample)
                and (v is None or not any(e.tag == "segue" for e in v.iter())))

    def nib_name(self, c):
        return c.get("storyboardIdentifier") or f"{CTRL[c.tag]}-{c.get('id')}"

    def own_nib(self, cid):
        """whether controller cid gets a nib of its own: not nested in a container, or reached by a segue, or named by a storyboard identifier"""
        return cid not in self.nested or cid in self.dest or cid in self.ided

    def view_el(self, c):
        return c.find("*[@key='view']")

    def view_nib_name(self, c):
        v = self.view_el(c)
        return f"{c.get('id')}-view-{v.get('id')}" if v is not None else None

    def needs_vc(self, c):
        v = self.view_el(c)
        return bool(c.findall("connections/outlet")) or (v is not None and any(
            e.get("destination") == c.get("id") for e in v.iter() if e.tag in ("outlet", "action")))

    def cell_segues(self, c):
        """show segues out of prototype cells of controller c: [(cell, segue element)]"""
        v = self.view_el(c)
        return [(cell, s) for cell in (v.iter("tableViewCell") if v is not None else []) for s in cell.findall("connections/segue")]

    def segues(self, c):
        """every segue out of the view tree of controller c in document order: [(source element, segue element)]"""
        v = self.view_el(c)
        return [(e, s) for e in (v.iter() if v is not None else []) for s in e.findall("connections/segue")]

    def first_ph(self, c):  # number of the first template placeholder: 2 when the controller itself is UpstreamPlaceholder-1
        return 2 if self.needs_vc(c) else 1

    PRESENT = {"fullScreen": 0, "pageSheet": 1}  # UIModalPresentationStyle: the two observed (Segues.storyboard)
    TRANSITION = {"flipHorizontal": 1}  # UIModalTransitionStyle: one observed; coverVertical (0) is the omitted default

    def template(self, b, seg):
        kind = seg.get("kind")
        need(kind in ("show", "showDetail", "presentation", "embed", "unwind"), f"unsupported segue kind {kind}")
        if kind == "unwind":  # the destination is the scene's exit placeholder; only the action selector is archived
            only(seg, ("destination", "kind", "id", "unwindAction"), "segue")
            need(seg.get("destination") not in self.ctrls, "an unwind segue goes to an exit placeholder")
            return O("UIStoryboardUnwindSegueTemplate", f("UIDestinationViewControllerIdentifier", "nil"),
                     f("UIAction", "object", b.s(seg.get("unwindAction"))))
        d = self.ctrls[seg.get("destination")]
        dn = b.s(self.nib_name(d))
        if kind == "embed":
            only(seg, ("destination", "kind", "id"), "segue")
            return O("UIStoryboardEmbedSegueTemplate", f("UIDestinationViewControllerIdentifier", "object", dn),
                     f("UIPerformOnViewLoad", "false"), f("UIContainerView", "nil"))
        if kind == "presentation":
            only(seg, ("destination", "kind", "id", "identifier", "modalPresentationStyle", "modalTransitionStyle"), "segue")
            need(seg.get("identifier") is not None, "a presentation segue without an identifier has no reference output")
            need(seg.get("modalPresentationStyle") in self.PRESENT, f"unsupported modalPresentationStyle {seg.get('modalPresentationStyle')}")
            ts = seg.get("modalTransitionStyle")
            need(ts is None or ts in self.TRANSITION, f"unsupported modalTransitionStyle {ts}")
            return O("UIStoryboardPresentationSegueTemplate", f("UIIdentifier", "object", b.s(seg.get("identifier"))),
                     f("UIDestinationViewControllerIdentifier", "object", dn),
                     f("UIModalPresentationStyle", "int8", self.PRESENT[seg.get("modalPresentationStyle")]),
                     *([f("UIModalTransitionStyle", "int8", self.TRANSITION[ts])] if ts else []))
        only(seg, ("destination", "kind", "id", "identifier"), "segue")
        act = "showDetailViewController:sender:" if kind == "showDetail" else "showViewController:sender:"  # showDetail: SplitStatic (4.INIX-551)
        # no identifier: no UIIdentifier key (3.INIX-570, CollectionMain: 18 show segues out of static cells)
        return O("UIStoryboardShowSegueTemplate", *([f("UIIdentifier", "object", b.s(seg.get("identifier")))] if seg.get("identifier") is not None else []),
                 f("UIDestinationViewControllerIdentifier", "object", dn),
                 f("UIActionName", "object", b.s(act)))

    def class_names(self, b, c):
        cust, mod = c.get("customClass"), c.get("customModule")
        need(not cust or mod, f"{cust}: customClass without customModule has no reference output")
        if c.tag == "hostingController":  # 3.INIX-570 (CollectionMain, one sample): a view-less SwiftUI host, archived as a UIViewController swapper
            need(cust and c.find("*[@key='view']") is None and c.find("connections") is None
                 and all(ch.tag == "navigationItem" and set(ch.attrib) <= {"key", "id"} and len(ch) == 0 for ch in c),
                 "only a view-less hostingController with a custom class, an empty navigation item and no connections has reference output")
        orig = b.s("UIViewController" if c.tag == "hostingController" else CTRL[c.tag])
        return (b.s(f"_TtC{len(mod)}{mod}{len(cust)}{cust}") if cust else orig), orig

    def nav_item(self, b, c, bar=None):
        ni = c.find("navigationItem")
        if ni is None and bar is not None and not TV[0]:
            # 3.INIX-570 (SbId570S05, one sample): a navigation controller's root without a navigation item gets one with only these two keys
            it = O("UINavigationItem", f("UILargeTitleDisplayMode", "int8", 0), f("UINavigationBar", "weak", bar))
            it.synth = True  # not a document object, so not in the nib's object list
            return it, []
        if ni is None:
            return None, []
        t = b.s(ni.get("title")) if ni.get("title") is not None else None  # no title: neither field is written (Cells.storyboard)
        fields = [] if t is None else [f("UITitle", "object", t), f("UIAttributedTitle", "object", O("NSAttributedString", f("NSString", "object", t), f("NSAttributes", "object", b.empty("NSDictionary"))))]
        bars = []
        rb = ni.find("barButtonItem[@key='rightBarButtonItem']")
        if rb is not None:
            need(rb.get("systemItem") in SYSTEM_ITEM, "unsupported bar button item")
            bi = O("UIBarButtonItem", f("UIEnabled", "false"), f("UIIsSystemItem", "false"),
                   f("UISystemItem", "int8", SYSTEM_ITEM[rb.get("systemItem")]), f("UIStyle", "int8", 1))
            bars.append((rb, bi))
            fields.append(f("UIRightBarButtonItem", "object", bi))
        fields.append(f("UICenterItemGroups", "object", b.empty("NSArray")))
        if bars:
            fields.append(f("UIRightBarButtonItems", "object", b.arr([bi for _, bi in bars], "NSArray")))
        fields.append(f("UILargeTitleDisplayMode", "int8", 0))
        if bar is not None:
            fields.append(f("UINavigationBar", "weak", bar))
        return O("UINavigationItem", *fields), bars

    def swapper(self, b, c, nibname, vc_ph, sp, parent=None, extra_ext=()):
        # A plain view controller reached only through a segue is the class itself, not a class swapper (Cells.storyboard, 1 sample;
        # the initial controllers CON, IMG and LaunchScreen without a custom class are swappers)
        # a controller with a storyboard identifier is always a swapper (3.INIX-570: SbId570S02, S04 and S10, unreachable or segue-reached)
        plain = c.tag == "viewController" and not c.get("customClass") and c.get("id") != self.root.get("initialViewController") and not c.get("storyboardIdentifier")
        sw = O("UIViewController" if plain else "UIClassSwapper")
        sw.plain = plain
        item, bars = self.nav_item(b, c, parent.bar if parent else None) if c.tag not in CONTAINERS else (None, [])
        ti = c.find("tabBarItem")
        if ti is not None:
            only(ti, ("key", "title", "id"), "tabBarItem")
            need(item is None, "a controller with a navigation item and a tab item was never observed")
            item = O("UITabBarItem", f("UIEnabled", "false"), f("UITitle", "object", b.s(ti.get("title"))))
            tab_item = True
        else:
            tab_item = False
        ext = ([("UpstreamPlaceholder-1", sw)] if self.needs_vc(c) else []) + list(extra_ext)
        cn, on = self.class_names(b, c)
        flds = ([f("UITitle", "object", b.s(c.get("title")))] if c.get("title") is not None else [])  # SplitStatic: before the item
        flds += ([f("UITabBarItem" if tab_item else "UINavigationItem", "object", item)] if item else [])
        if self.view_el(c) is not None or ext:  # the oracle's view-less swapper has neither this table nor a nib name
            flds.append(f("UIExternalObjectsTableForViewLoading", "object",
                          b.arr([x for k, v in ext for x in (b.s(k), v)], "NSDictionary") if ext else b.empty("NSDictionary")))
        if self.view_el(c) is not None:
            flds.append(f("UINibName", "object", b.s(nibname)))
        if c.get("storyboardIdentifier"):  # 3.INIX-570 (SbId570 probes): after the nib name
            flds.append(f("UIStoryboardIdentifier", "object", b.s(c.get("storyboardIdentifier"))))
            if c.get("useStoryboardIdentifierAsRestorationIdentifier") == "YES":  # the same string object (SbId570S07, one sample)
                need(c.tag == "viewController", "a restoration identifier was measured on a plain view controller only")
                flds.append(f("UIRestorationIdentifier", "object", b.s(c.get("storyboardIdentifier"))))
        else:
            need(not c.get("useStoryboardIdentifierAsRestorationIdentifier") and not c.get("restorationIdentifier"), "a restoration identifier without a storyboard identifier was not measured")
        if parent is not None:
            flds.append(f("UIParentViewController", "object", parent.sw))
        sw.fields, sw.item, sw.bars, sw.cn, sw.on = flds, item, bars, cn, on
        return sw

    def controller_nib(self, c):
        b = Builder()
        fo, fr = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder")
        sp = proxy(b, "UIStoryboardPlaceholder")
        if c.tag == "navigationController":
            return self.nav_nib(b, c, fo, fr, sp)
        if c.tag in ("tabBarController", "splitViewController"):
            return self.container_nib(b, c, fo, fr, sp)
        if c.tag == "pageViewController":
            return self.page_nib(b, c, fo, fr, sp)
        tmpl = [self.template(b, s) for _, s in self.segues(c)]
        nums = self.segue_numbers(c)  # document order, but a static table's sections each from the last cell up (SegNumber551 probes)
        # the table is sorted by key as a string: UpstreamPlaceholder-10 before -2 (3.INIX-570, CollectionMain: 19 placeholders)
        ext = sorted(((f"UpstreamPlaceholder-{nums[s.get('id')]}", t) for (_, s), t in zip(self.segues(c), tmpl)), key=lambda x: x[0])
        sw = self.swapper(b, c, self.view_nib_name(c), sp, sp, extra_ext=ext)
        if tmpl:
            sw.fields.append(f("UIStoryboardSegueTemplates", "object", b.arr(tmpl, "NSArray")))
        if not sw.plain:
            sw.fields += [f("UIClassName", "object", sw.cn), f("UIOriginalClassName", "object", sw.on)]
        objs = [fo, fr, sp, sw] + ([sw.item] if sw.item else []) + tmpl
        # the templates' "viewController" outlets come in reverse order (Segues.storyboard: embed, sheet, present)
        conns = [conn_outlet(b, "storyboard", sw, sp), conn_outlet(b, "sceneViewController", fo, sw)] + \
                [conn_outlet(b, "viewController", t, sw) for t in reversed(tmpl)]
        return finish(b, root_object(b, b.arr([fo, fr, sp, sw], "NSArray"), objs, conns, b.empty("NSArray"),
                                         self.lne_ctrl(c)))

    def page_nib(self, b, c, fo, fr, sp):
        only(c, ("id", "sceneMemberID", "autoresizesArchivedViewToFullSize", "transitionStyle", "navigationOrientation", "spineLocation"), "pageViewController")
        need(c.get("autoresizesArchivedViewToFullSize") == "NO" and c.get("transitionStyle") == "scroll"
             and c.get("navigationOrientation") == "horizontal" and c.get("spineLocation") == "none", "only the observed page view controller options are supported")
        name = b.s("UIPageViewController")
        sw = O("UIClassSwapper", f("UIAutoresizesArchivedViewToFullSize", "true"), f("UITransitionStyle", "int8", 1),
               f("UINavigationOrientation", "int8", 0), f("UISpineLocation", "int8", 0), f("UIPageSpacing", "int8", 0),
               f("UIClassName", "object", name), f("UIOriginalClassName", "object", name))
        conns = [conn_outlet(b, "storyboard", sw, sp), conn_outlet(b, "sceneViewController", fo, sw)]
        return finish(b, root_object(b, b.arr([fo, fr, sp, sw], "NSArray"), [fo, fr, sp, sw], conns, b.empty("NSArray")))

    def container_nib(self, b, c, fo, fr, sp):
        """Tab bar and split view controllers: children are nested in the container's nib (Tab/Split reference)."""
        rel = [self.ctrls[s.get("destination")] for s in sorted(c.findall("connections/segue[@kind='relationship']"),
               key=lambda s: s.get("relationship") != "masterViewController")]  # master first; tabs keep document order
        sws = [None] * len(rel)
        # one placeholder per child, created for the last child first
        phs = [proxy(b, "UIStoryboardPlaceholder") for _ in rel][::-1]
        cont = O("UIClassSwapper")
        cont.bar, cont.sw = None, cont
        if c.tag == "splitViewController" and all(ch.tag == "navigationController" for ch in rel):
            return self.split_nav_nib(b, c, rel, fo, fr, sp)
        for i, ch in enumerate(rel):
            need(ch.tag == "viewController", "only plain view controllers are supported inside a tab bar or split view controller")
            sws[i] = self.swapper(b, ch, self.view_nib_name(ch), phs[-1 - i], sp, parent=cont)
            if not sws[i].plain and c.tag == "tabBarController" and ch.get("storyboardIdentifier"):  # 3.INIX-570 (SbId570S06): a named tab is a swapper
                sws[i].fields += [f("UIClassName", "object", sws[i].cn), f("UIOriginalClassName", "object", sws[i].on)]
        cn = b.s(CTRL[c.tag])
        kids = b.arr(sws)
        if c.tag == "tabBarController":
            tb = c.find("tabBar")
            only(tb, ("key", "contentMode", "id"), "tabBar")
            bh = 72  # shortcut: a constant 72 (Xcode 27: 54) fitted to the one sample whose frame is 83 high; any other frame refuses in Xcode 27 mode
            if XCODE27:
                need(tb.find("rect[@key='frame']").get("height") == "83", "Xcode 27 tab bar height was seen for a frame of 83 only")
                bh = 54
            # the background colour as written: systemBackgroundColor (TabBar.storyboard) or none (3.INIX-570, SbId570S06); others were not measured
            bg = tb.find("color[@key='backgroundColor']")
            need(bg is None or (bg.get("systemColor") == "systemBackgroundColor" and len(bg.attrib) == 2), "a tab bar background colour other than systemBackgroundColor was not measured")
            need(all(e.tag in ("rect", "autoresizingMask", "color") for e in tb), "unsupported tab bar content")
            bar = O("UITabBar", f("UIBounds", "data", pt(0, 0, 0, bh)), f("UICenter", "data", pt(0, bh / 2)),  # 72 high whatever the frame says (one sample, 83 given)
                    *([f("UIBackgroundColor", "object", sys_color(b, "systemBackgroundColor", 1.0))] if bg is not None else []), f("UIDeepDrawRect", "false"), f("UIOpaque", "false"),
                    f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", 10), f("UIViewContentHuggingPriority", "object", b.s("{250, 250}")),
                    f("UIViewSemanticContentAttribute", "int8", 0), f("UIViewLargeContentStoredProperties", "nil"), f("UIDelegate", "object", cont),
                    f("UIItems", "object", b.arr([x.item for x in sws], "NSArray")), f("UIBarTranslucence", "int8", 1))
            # 3.INIX-570 (SbId570S06): a tab bar controller's storyboard identifier comes first
            cont.fields = ([f("UIStoryboardIdentifier", "object", b.s(c.get("storyboardIdentifier")))] if c.get("storyboardIdentifier") else []) + [
                           f("UIChildViewControllers", "object", kids), f("UITabBar", "object", bar),
                           f("UICustomizableViewControllers", "object", b.arr(sws)), f("UIViewControllers", "object", b.arr(sws)),
                           f("UIClassName", "object", cn), f("UIOriginalClassName", "object", cn)]
            objs = [fo, fr, sp, cont, bar] + sws + [x.item for x in sws]
        else:
            need(not c.get("storyboardIdentifier"), "a split view controller with a storyboard identifier was not measured")
            cont.fields = [f("UIChildViewControllers", "object", kids), f("UISplitViewControllerPrimaryEdge", "int8", 0),
                           f("UIClassName", "object", cn), f("UIOriginalClassName", "object", cn)]
            objs = [fo, fr, sp, cont] + sws[::-1]  # the reference lists the detail before the master
        conns = [conn_outlet(b, "storyboard", cont, sp)] + [conn_outlet(b, "storyboard", sw, ph) for sw, ph in zip(sws, phs[::-1])] + \
                [conn_outlet(b, "sceneViewController", fo, cont)]
        return finish(b, root_object(b, b.arr(phs + [fo, fr, sp, cont], "NSArray"), phs + objs, conns, b.empty("NSArray")))

    def nav_parts(self, b, c, sp_child, sp, parent=None):
        """A navigation controller with its root controller: (nav, bar, child swapper, item, segue templates, kept-alive objects)."""
        seg = c.find("connections/segue[@kind='relationship']")
        child = self.ctrls[seg.get("destination")]
        only(c, ("id", "sceneMemberID", "title", "customClass", "customModule", "customModuleProvider", "automaticallyAdjustsScrollViewInsets", "storyboardIdentifier"), "navigationController")
        # a plain navigation controller that is not the initial one is the class itself (SplitStatic: both, nested or with its own nib)
        plain = not c.get("customClass") and c.get("id") != self.root.get("initialViewController")
        nav = O("UINavigationController" if plain else "UIClassSwapper")
        cn, on = self.class_names(b, c)
        bar = O("UINavigationBar")
        nav.bar, nav.sw = bar, nav
        tmpl = [self.template(b, s) for _, s in self.segues(child)]
        nums = self.segue_numbers(child)
        keep = self.kept_alive(child)
        ch = self.swapper(b, child, self.view_nib_name(child), sp_child, sp, parent=nav,
                          extra_ext=sorted(((f"UpstreamPlaceholder-{nums[s.get('id')]}", t) for (_, s), t in zip(self.segues(child), tmpl)), key=lambda x: x[0]))  # string order, as above
        if tmpl:
            ch.fields.append(f("UIStoryboardSegueTemplates", "object", b.arr(tmpl, "NSArray")))
        ch.keep = [self.top_view(b, e) for e in keep]
        if ch.keep:  # top-level views of the child's scene that an outlet of the child holds (SplitStatic: the title image view)
            ch.fields.append(f("UITopLevelObjectsToKeepAliveFromStoryboard", "object", b.arr(ch.keep, "NSArray")))
        if child.get("clearsSelectionOnViewWillAppear") == "NO":
            ch.fields.append(f("UIClearsSelectionOnViewWillAppear", "true"))
        ch.fields += [f("UIClassName", "object", ch.cn), f("UIOriginalClassName", "object", ch.on)]
        item = ch.item
        need(c.get("automaticallyAdjustsScrollViewInsets", "NO") == "NO", "automaticallyAdjustsScrollViewInsets YES is the default and was never written")
        aasi = [f("UIKeyAutomaticallyAdjustsScrollViewInsets", "int8", 0)] if c.get("automaticallyAdjustsScrollViewInsets") == "NO" else []  # CollectionMain, one sample
        need(not (c.get("storyboardIdentifier") and (c.get("title") is not None or parent is not None)), "a navigation controller with a storyboard identifier was measured without a title or parent only")
        nav.fields = ([f("UIStoryboardIdentifier", "object", b.s(c.get("storyboardIdentifier")))] if c.get("storyboardIdentifier") else []) + \
                     ([f("UITitle", "object", b.s(c.get("title")))] if c.get("title") is not None else []) + \
                     ([f("UIParentViewController", "object", parent)] if parent is not None else []) + \
                     [f("UIChildViewControllers", "object", b.arr([ch]))] + aasi + [f("UIViewControllers", "object", b.arr([ch])),
                      f("UINavigationBar", "object", bar)] + ([] if plain else [f("UIClassName", "object", cn), f("UIOriginalClassName", "object", on)])
        need(all(len(e) == 0 for e in c.findall("toolbarItems")) and all(n.get("name") == "viewControllers" for n in c.findall("nil")),
             "navigation controller toolbar items have no reference output")  # an empty <toolbarItems/> and <nil name="viewControllers"/>: CollectionMain
        bel = c.find("navigationBar")
        only(bel, ("key", "contentMode", "id", "clipsSubviews", "multipleTouchEnabled"), "navigationBar")
        fixed(bel, contentMode="scaleToFill")
        r = bel.find("rect[@key='frame']")
        y = float(r.get("y")) if r is not None else 0.0
        # an iOS bar is 54 high and has no width whatever its frame says; its centre is 27 below the frame's top (Cells: no frame; SplitStatic: y 44).
        # A tvOS bar keeps the frame's height (CollectionGrid: 145) and has no layout margins or large content keys; Xcode 27.0's is 54 high too.
        h = 54.0
        if TV[0]:
            need(r is not None, "a tvOS navigation bar without a frame has no reference output")
            h = 54.0 if XCODE27 else float(r.get("height"))
        bar.fields = [f("UIBounds", "data", pt(0, 0, 0, h)), f("UICenter", "data", pt(0, y + h / 2)), f("UIDeepDrawRect", "false")] + \
                     ([f("UIMultipleTouchEnabled", "false")] if bel.get("multipleTouchEnabled") == "YES" else []) + \
                     [f("UIAutoresizeSubviews", "false"), f("UIAutoresizingMask", "int8", 2)] + \
                     ([f("UIClipsToBounds", "false")] if bel.get("clipsSubviews") == "YES" else []) + tint(b) + [
                      f("UIViewContentHuggingPriority", "object", b.s("{250, 250}"))] + \
                     ([] if TV[0] else [f("UIViewLayoutMargins", "data", pt(0, 0, 0, 0)), f("UIViewLayoutMarginsAreDirectional", "false")]) + \
                     [f("UIViewSemanticContentAttribute", "int8", 0)] + ([] if TV[0] else [f("UIViewLargeContentStoredProperties", "nil")]) + [
                      f("UIIsLocked", "false"), f("UIItems", "object", b.arr([item])), f("UIDelegate", "object", nav),
                      f("UIBarPosition", "int8", 2), f("UIBarTranslucence", "int8", 1)]
        return nav, bar, ch, item, tmpl, child

    def nav_nib(self, b, c, fo, fr, sp):
        sp2 = proxy(b, "UIStoryboardPlaceholder")  # one per controller in the nib: the child's comes first
        nav, bar, ch, item, tmpl, child = self.nav_parts(b, c, sp2, sp)
        need(not ch.keep, "top-level views kept alive by a navigation controller's child have no reference output")
        top = [sp2, fo, fr, sp, nav]
        objs = [sp2, fo, fr, sp, nav, bar, ch] + ([] if getattr(item, "synth", False) else [item]) + tmpl + [bi for _, bi in ch.bars]
        conns = [conn_outlet(b, "storyboard", nav, sp), conn_outlet(b, "storyboard", ch, sp2),
                 conn_outlet(b, "sceneViewController", fo, nav)] + [conn_outlet(b, "viewController", t, ch) for t in reversed(tmpl)]
        for rb, bi in ch.bars:
            for ac in rb.findall("connections/action"):
                conns.append(O("UIRuntimeEventConnection", f("UILabel", "object", b.s(ac.get("selector"))), f("UISource", "object", bi),
                               f("UIDestination", "object", ch)))
        # the reference walks the top-level array first, so the bar and the item are reached through the swappers
        return finish(b, root_object(b, b.arr(top, "NSArray"), objs, conns, b.empty("NSArray")))

    def split_nav_nib(self, b, c, rel, fo, fr, sp):
        """A split view controller whose master and detail are navigation controllers (SplitStatic, one sample, 4.INIX-551)."""
        kids = [(nav, self.ctrls[nav.find("connections/segue[@kind='relationship']").get("destination")]) for nav in rel]
        order = [x for pair in kids for x in pair]  # master navigation, its root, detail navigation, its root
        phs = [proxy(b, "UIStoryboardPlaceholder") for _ in order]
        ph = {x.get("id"): phs[len(order) - 1 - i] for i, x in enumerate(order)}
        cont = O("UIClassSwapper")
        parts = [self.nav_parts(b, nav, ph[child.get("id")], sp, parent=cont) for nav, child in kids]
        need(not any(getattr(p[3], "synth", False) for p in parts), "a split view navigation root without a navigation item was not measured")
        cn = b.s(CTRL[c.tag])
        cont.fields = [f("UIChildViewControllers", "object", b.arr([p[0] for p in parts])), f("UISplitViewControllerPrimaryEdge", "int8", 0),
                       f("UIClassName", "object", cn), f("UIOriginalClassName", "object", cn)]
        keep = [k for p in parts for k in p[2].keep]
        objs = [fo, fr, sp] + keep + [cont] + [p[0] for p in parts[::-1]] + [x for p in parts[::-1] for x in (p[1], p[2])] + \
               [p[3] for p in parts[::-1]] + [t for p in parts for t in p[4]]
        conns = [conn_outlet(b, "storyboard", cont, sp)] + [conn_outlet(b, "storyboard", p[0], ph[nav.get("id")]) for p, (nav, _) in zip(parts, kids)] + \
                [conn_outlet(b, "storyboard", p[2], ph[child.get("id")]) for p, (_, child) in zip(parts, kids)]
        for p in parts:
            child = p[5]
            for oc in child.findall("connections/outlet"):
                tgt = [k for k, e in zip(p[2].keep, self.kept_alive(child)) if e.get("id") == oc.get("destination")]
                need(tgt, "a controller outlet in a split view nib must point to a kept-alive top-level view")
                conns.append(conn_outlet(b, oc.get("property"), p[2], tgt[0]))
        conns.append(conn_outlet(b, "sceneViewController", fo, cont))
        for p in parts:
            conns += [conn_outlet(b, "viewController", t, p[2]) for t in reversed(p[4])]
        need(not any(p[2].bars for p in parts), "bar button items inside a split view nib have no reference output")
        return finish(b, root_object(b, b.arr(phs + [fo, fr, sp] + keep + [cont], "NSArray"), phs + objs, conns, b.empty("NSArray")))

    def kept_alive(self, c):
        """Views at the top level of controller c's scene (next to the controller, not inside its view)."""
        scene = next(sc for sc in self.root.iter("scene") if c in list(sc.find("objects")))
        return [e for e in scene.find("objects") if e is not c and e.tag in CLASS]

    def top_view(self, b, el):
        """A scene-level view archived in a controller nib (SplitStatic: an image view used as a navigation title view)."""
        need(el.tag == "imageView" and not list(el.iter("subviews")), "only a plain top-level image view has reference output")
        ctx = Ctx(b, el, [])
        ctx.top_level = True
        view_fields(ctx, el, {})
        return ctx.ids[el.get("id")]

    def segue_numbers(self, c):
        """Segue id -> number of its UpstreamPlaceholder in the controller's view nib. Document order, after the controller's own
        placeholder; the cells of a static table are numbered section by section, each section from its last cell up (SplitStatic, one
        sample: GET POST PUT DELETE | DOWNLOAD became 5 4 3 2 | 6)."""
        segs = [s for _, s in self.segues(c)]
        v = self.view_el(c)
        if v is not None and v.tag == "tableView" and v.get("dataMode") == "static":
            segs = [s for sec in v.findall("sections/tableViewSection") for cell in reversed(sec.findall("cells/tableViewCell"))
                    for s in cell.findall("connections/segue")]
        return {s.get("id"): i + self.first_ph(c) for i, s in enumerate(segs)}

    def view_nib(self, c):
        b = Builder()
        v = self.view_el(c)
        lg = c.find("layoutGuides")
        LEGACY[0] = lg is not None
        if lg is not None:
            need(sorted(g.get("type") for g in lg) == ["bottom", "top"] and all(g.tag == "viewControllerLayoutGuide" for g in lg),
                 "only a top and a bottom viewControllerLayoutGuide are supported")
            need(not any(cn.get(k) in {g.get("id") for g in lg} for cn in v.iter("constraint") for k in ("firstItem", "secondItem")),
                 "constraints to the legacy layout guides have no reference output")
        fo, fr = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder")
        px = [fo, fr]
        vc = proxy(b, "UpstreamPlaceholder-1") if self.needs_vc(c) else None
        if vc:
            px.append(vc)
        nums = self.segue_numbers(c)
        byn = sorted(nums, key=nums.get)
        sps = [proxy(b, f"UpstreamPlaceholder-{nums[sid]}") for sid in byn]
        px += sps
        ctx = Ctx(b, v, px, vc)
        ctx.segp = dict(zip(byn, sps))
        static = v.tag == "tableView" and v.get("dataMode") == "static"
        rcel = c.find("refreshControl")
        if rcel is not None:  # 4.INIX-551 (SplitStatic, one sample): archived with the table, after it in the object list
            only(rcel, ("key", "id", "opaque", "multipleTouchEnabled", "contentMode", "enabled", "contentHorizontalAlignment", "contentVerticalAlignment"), "refreshControl")
            fixed(rcel, opaque="NO", contentHorizontalAlignment="center", contentVerticalAlignment="center")
            need(v.tag == "tableView" and rcel.find("rect") is None, "a refresh control needs a table view and no frame")
            rm = mask(rcel, 0)
            ctx.refresh = O("UIRefreshControl", *geom(rcel), f("UIDeepDrawRect", "false"),
                            *([f("UIMultipleTouchEnabled", "false")] if rcel.get("multipleTouchEnabled") == "YES" else []),
                            f("UIAutoresizeSubviews", "false"), *([f("UIAutoresizingMask", "int8", rm)] if rm else []),
                            f("UIContentMode", "int8", CONTENT_MODE[rcel.get("contentMode", "scaleToFill")]), f("UIViewSemanticContentAttribute", "int8", 0),
                            f("UIViewLargeContentStoredProperties", "nil"), *([f("UIDisabled", "false")] if rcel.get("enabled") == "NO" else []),
                            f("UIRefreshControlStyle", "int8", 2), *tint(b))
        ds = None
        if static:
            sections = []
            for sec in v.findall("sections/tableViewSection"):
                only(sec, ("headerTitle", "id"), "tableViewSection")
                rows = [O("UITableViewRow", f("UITableRowCell", "object", ctx.ids[cl.get("id")]), f("UITableRowHeight", "float", -1.0))
                        for cl in sec.findall("cells/tableViewCell")]
                sections.append(O("UITableViewSection", *([f("UITableSectionHeaderTitle", "object", b.s(sec.get("headerTitle")))] if sec.get("headerTitle") is not None else []),
                                  f("UITableSectionRows", "object", b.arr(rows, "NSArray"))))
            ds = O("UITableViewDataSource", f("UITableSections", "object", b.arr(sections, "NSArray")))
            ds.sections = sections
        elif v.tag == "collectionView":
            cells = v.findall("cells/collectionViewCell")
            # one prototype cell, with one show segue or none (CollectionGrid; 3.INIX-570, CollectionMain: the HighResolution cell's segue, wired like a table cell's)
            need(len(cells) == 1 and len(cells[0].findall("connections/segue")) <= 1, "only one prototype cell with at most one segue has reference output")
            protos, exts = [], []
            for cell in cells:
                sg = cell.find("connections/segue")
                need(sg is None or sg.get("kind") == "show", "only a show segue from a collection view cell has reference output")
                name = b.s(cell.get("reuseIdentifier"))
                protos += [name, O("UINib", f("captureEnclosingNIBBundleOnDecode", "false"), f("archiveData", "object", O("NSData", f("NS.bytes", "data", self.collection_cell_nib(cell, sg)))))]
                exts += [name, b.arr([b.s("UpstreamPlaceholder-1")] + [ctx.segp[sg.get("id")]] if sg is not None else [], "NSMutableDictionary")]
            ctx.protos, ctx.proto_ext = b.arr(protos, "NSMutableDictionary"), b.arr(exts, "NSMutableDictionary")
        elif v.tag == "tableView" or any(e.tag == "tableView" for e in v.iter()):
            # the root table, or one prototype table below a plain root view (3.INIX-570, CollectionMain: AutoSizingTable)
            tvs = [e for e in v.iter() if e.tag == "tableView"]
            need(len(tvs) == 1 and tvs[0].get("dataMode") == "prototypes", "one prototype table per view nib has reference output")
            cells = list(v.iter("tableViewCell"))
            need(cells, "a prototype table needs a cell")
            need(len(cells) == 1 or all(len(cl.findall("connections/segue")) == 1 for cl in cells) or not any(cl.findall("connections/segue") for cl in cells),
                 "several prototype cells need one segue each or none (no other sample)")
            protos, exts = [], []
            for cell in cells:
                sg = cell.find("connections/segue")
                data = self.cell_nib(cell, sg)
                name = b.s(cell.get("reuseIdentifier"))
                protos += [name, O("UINib", f("captureEnclosingNIBBundleOnDecode", "false"), f("archiveData", "object", O("NSData", f("NS.bytes", "data", data))))]
                # no segue: an empty dictionary of its own per cell (SplitStatic)
                exts += [name, b.arr([b.s("UpstreamPlaceholder-1")] + [ctx.segp[sg.get("id")]] if sg is not None else [], "NSMutableDictionary")]
            protos, exts = proto_order(protos), proto_order(exts)
            ctx.protos, ctx.proto_ext = b.arr(protos, "NSMutableDictionary"), b.arr(exts, "NSMutableDictionary")
        plans = ctx.plan()
        view_fields(ctx, v, plans)
        order = object_order(ctx, plans, v)
        if ctx.refresh is not None:
            order.insert(1, ctx.refresh)
        if getattr(ctx, "layout", None) is not None:  # CollectionGrid: the flow layout follows the collection view
            order.insert(1, ctx.layout)
        if static:  # the table, its data source, the sections, the cells, then what is inside the cells (SplitStatic)
            cells = [ctx.ids[cl.get("id")] for cl in v.findall("sections/tableViewSection/cells/tableViewCell")]
            order = order[:1] + [ds] + ds.sections + cells + [o for o in order[1:] if o not in cells]
        outs, evs = element_connections(ctx, c.get("id"))
        kept = {e.get("id") for e in self.kept_alive(c)}  # outlets to scene-level views live in the controller nib
        co = [conn_outlet(b, oc.get("property"), vc, ctx.ids[oc.get("destination")]) for oc in c.findall("connections/outlet") if oc.get("destination") not in kept]
        fv = conn_outlet(b, "view", fo, ctx.ids[v.get("id")])
        traits = trait_lists(ctx, plans, v, order)
        top = b.arr(px + [ctx.ids[v.get("id")]] + ([ds] if ds else []), "NSArray")
        if static:
            cellsegs = {s.get("id"): cl for cl in v.findall("sections/tableViewSection/cells/tableViewCell") for s in cl.findall("connections/segue")}
            outs = [conn_outlet(b, "staticDataSource", fo, ds)] + outs + \
                   [conn_outlet(b, "selectionSegueTemplate", ctx.ids[cellsegs[sid].get("id")], ctx.segp[sid]) for sid in byn if sid in cellsegs]
        # same unexplained key on a view nib made of plain views only (one sample: ConstraintKinds)
        lne = all(e.tag in ("view", "constraint", "constraints", "subviews", "rect", "autoresizingMask", "color", "viewLayoutGuide", "variation",
                            "mask", "include", "exclude", "connections") for e in v.iter()) and not outs and not co and not evs and not LEGACY[0]  # not with layout guides (the 12 nibs above)
        return finish(b, root_object(b, top, px + order, outs + co + [fv] + evs, traits, lne))

    def collection_cell_nib(self, cell, seg=None):
        """A collection view prototype cell (CollectionGrid): the cell's constraints move to its content view and refer to it."""
        import copy
        cell = copy.deepcopy(cell)
        cv = Ctx.kids(None, cell)[0]
        cons = cell.find("constraints")
        if cons is not None:
            cell.remove(cons)
            for cn in cons:
                for k in ("firstItem", "secondItem"):
                    if cn.get(k) == cell.get("id"):
                        cn.set(k, cv.get("id"))
                if cn.get("firstItem") is None:
                    cn.set("firstItem", cv.get("id"))
            cv.append(cons)
        b = Builder()
        fo, fr = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder")
        up = proxy(b, "UpstreamPlaceholder-1") if seg is not None else None
        px = [fo, fr] + ([up] if up else [])
        ctx = Ctx(b, cell, px)
        if up:
            ctx.segp = {seg.get("id"): up}
        plans = ctx.plan()
        view_fields(ctx, cell, plans)
        order = [o for o in object_order(ctx, plans, cell) if o is not ctx.ids[cv.get("id")]]  # the content view is not listed
        outs, evs = element_connections(ctx)
        need(not evs, "actions in a collection view cell have no reference output")
        if up:  # after the cell's outlets (CollectionMain, one sample)
            outs.append(conn_outlet(b, "selectionSegueTemplate", ctx.ids[cell.get("id")], up))
        data, _ = finish(b, root_object(b, b.arr(px + [ctx.ids[cell.get("id")]], "NSArray"), px + order, outs, b.empty("NSArray")))
        return data

    def cell_nib(self, cell, seg):
        b = Builder()
        fo, fr = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder")
        up = proxy(b, "UpstreamPlaceholder-1")
        px = [fo, fr, up] if seg is not None else [fo, fr]
        ctx = Ctx(b, cell, px)
        plans = ctx.plan()
        view_fields(ctx, cell, plans)
        order = object_order(ctx, plans, cell)
        if cell.get("detailTextLabel") and cell.get("textLabel"):  # SplitStatic (one sample): the detail label first
            t_, d_ = ctx.ids[cell.get("textLabel")], ctx.ids[cell.get("detailTextLabel")]
            i, j = order.index(t_), order.index(d_)
            order[min(i, j)], order[max(i, j)] = d_, t_
        outs, evs = element_connections(ctx)  # the cell's outlets (3.INIX-570, CollectionMain: AutoSizingTableViewCell), before its segue
        need(not evs, "actions in a table view cell have no reference output")
        conns = outs + ([conn_outlet(b, "selectionSegueTemplate", ctx.ids[cell.get("id")], up)] if seg is not None else [])
        data, _ = finish(b, root_object(b, b.arr(px + [ctx.ids[cell.get("id")]], "NSArray"), px + order, conns, b.empty("NSArray")))
        return data

    def compile(self):
        """{file name inside the .storyboardc: bytes, or a dict for Info.plist}"""
        out = {}
        for cid, c in self.ctrls.items():
            if cid not in self.reach:
                continue
            if self.view_el(c) is not None:
                out[self.view_nib_name(c) + ".nib"] = self.view_nib(c)[0]
            if self.own_nib(cid):
                # the file name is decomposed (NFD), as Foundation writes it; Info.plist keeps the identifier as written (SbId570S08)
                out[unicodedata.normalize("NFD", self.nib_name(c)) + ".nib"] = self.controller_nib(c)[0]
        out["Info.plist"] = self.info()
        return out

    def info(self):
        names = {cid: self.nib_name(c) for cid, c in self.ctrls.items() if cid in self.reach and self.own_nib(cid)}
        info = {"UIViewControllerIdentifiersToNibNames": {v: v for v in names.values()}, "UIStoryboardVersion": 1}
        entry = self.root.get("initialViewController")
        if entry:
            info["UIStoryboardDesignatedEntryPointIdentifier"] = self.nib_name(self.ctrls[entry])
        return info


def proto_order(kv):
    """Key order of the prototype dictionaries (UITableViewCellPrototypeNibs and their external objects): [key, value, ...] pairs.
    The reuse identifiers sorted (4.INIX-551: the 14 ProtoOrder551 probes, with and without segues; Cells and SplitStatic before them).
    3.INIX-570 (ProtoOrder570U01..U03, the same on Xcode 26.0 and 27.0): the order is the code point order of the decomposed (NFD) identifier,
    so case and punctuation sort by code point (Banana, Cell1, Cell10, Cell2, Z, _x, a b, a-b, apple), Ä (A + U+0308) before a, é and its
    decomposed spelling together, Æ and ß after z, and an astral character after U+FF5E (code points, not UTF-16 units). The identifiers are
    written as given. Two identifiers with the same decomposition were not measured, so they are refused."""
    pairs = [kv[i:i + 2] for i in range(0, len(kv), 2)]
    keys = [k.fields[0][2] for k, _ in pairs]
    need(all(isinstance(k, bytes) for k in keys), "a prototype reuse identifier that is not a string")
    sk = lambda k: unicodedata.normalize("NFD", k.decode("utf-8")).encode("utf-8")
    need(len({sk(k) for k in keys}) == len(keys), "two prototype reuse identifiers with the same decomposed form: their order was not measured")
    return [x for p in sorted(pairs, key=lambda p: sk(p[0].fields[0][2])) for x in p]


def geom_zero():
    return [f("UIBounds", "data", pt(0, 0, 0, 54)), f("UICenter", "data", pt(0, 27))]  # a bar without a frame: 54 high (one sample)


def compile_storyboard(xml_text):
    return Storyboard(xml_text).compile()


def storyboard_info(xml_text):
    return Storyboard(xml_text).info()


def write_storyboardc(files, outdir):
    """Assemble a .storyboardc directory: binary-plist Info.plist plus one nib per entry."""
    os.makedirs(outdir, exist_ok=True)
    for name, data in files.items():
        with open(os.path.join(outdir, name), "wb") as fh:
            fh.write(data.binary() if hasattr(data, "binary") else plistlib.dumps(data, fmt=plistlib.FMT_BINARY) if isinstance(data, dict) else data)  # 10.INIX-746: macnib's Info.plist knows ibtool's layout


def compile_file(src, dst):
    text = open(src, encoding="utf-8").read()
    typ = ET.fromstring(text).get("type", "")
    if "Cocoa.XIB" in typ or "Cocoa.Storyboard" in typ:
        import macnib
        if typ.endswith("Storyboard.XIB"):
            return write_storyboardc(macnib.compile_storyboard(text), dst)
        return open(dst, "wb").write(macnib.compile_xib(text)[0])
    if typ.endswith("Storyboard.XIB"):
        return write_storyboardc(compile_storyboard(text), dst)
    return open(dst, "wb").write(compile_xib(text)[0])


if __name__ == "__main__":
    compile_file(sys.argv[1], sys.argv[2])
