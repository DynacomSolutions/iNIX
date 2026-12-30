#!/usr/bin/env python3
"""macOS (AppKit) XIB and storyboard compiler for the shapes in examples/ib-fixtures/macos (4.INIX-115).

Same rules as xib2nib.py: key lists copied from real ibtool output, anything outside the observed shapes raises ValueError.
Known residual: ibtool solves Auto Layout for controls with translatesAutoresizingMaskIntoConstraints="NO" and writes the
solved NSFrame (text field 18,233,444,16 and button 216,20,48,24 for the hand-written fixture frames 17 and 80x32). Linux has no
font metrics, so this compiler writes the XML frame; the two NSFrame strings are the only unequal values (see selftest.py).
Xcode saves solved frames, so a document written by Xcode would not show the difference; no such fixture exists yet.
"""
import os, struct, sys, uuid
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import xml.etree.ElementTree as ET
import cfplist, nibarchive as nib
from xib2nib import Builder, Ctx, O, f, need, only, fixed, rect, proxy, ATTR
import ib_blobs

NSVIEW = "NSViewController"


def iv(key, v):
    """An integer value in the narrowest type the reference uses: negative values are int64, then int8, int16, int32, int64 by size."""
    t = "int64" if v < 0 else "int8" if v < 128 else "int16" if v < 32768 else "int32" if v < 2 ** 31 else "int64"
    return f(key, t, v)


def n(x):
    x = float(x)
    return str(int(x)) if x == int(x) else repr(x)


def size(w, h):
    return "{%s, %s}" % (n(w), n(h))


def frame(x, y, w, h):
    return "{{%s, %s}, {%s, %s}}" % (n(x), n(y), n(w), n(h))


class MacCtx(Ctx):
    YSIGN = -1
    direct = False  # a XIB with customObjectInstantitationMethod="direct" (3.INIX-570)
    late = False  # a storyboard for macOS 15.0 or later (4.INIX-623)
    target = None  # the deployment target of the storyboard (--minimum-deployment-target)

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.constrained = {c.get(x) for c in self.root.iter("constraint") for x in ("firstItem", "secondItem") if c.get(x)}

    def walk(self, el):
        cls = {"view": "NSView", "customView": "NSView", "textField": "NSTextField", "button": "NSButton", "popUpButton": "NSPopUpButton",
               "imageView": "NSImageView", "secureTextField": "NSSecureTextField", "scrollView": "NSScrollView", "stackView": "NSStackView", "wkWebView": "WKWebView"}
        need(el.tag in cls, f"unsupported element <{el.tag}>")
        self.ids[el.get("id")] = O(cls[el.tag])
        self.views.append(el)
        if el.tag in ("scrollView", "stackView", "wkWebView"): return  # 4.INIX-618: their inside is written by collection_scroll and stack_view; 10.INIX-746: by web_view
        for k in self.kids(el):
            self.walk(k)


FONT_FLAGS = {"system": 1044, "menu": 1558}  # NSfFlags per meta font, both 13 pt (button and popup in Controls.storyboard); the pop-up button keeps these
# Meta font defaults from font_metrics_626.json.gz (4.INIX-626) for unmeasured sizes/combinations.
META_FONT_DEFAULTS = {
    "controlContent": (".AppleSystemUIFont", 13.0, 1044),
    "fixedUser": ("Menlo-Regular", 10.0, 530),
    "label": (".AppleSystemUIFont", 10.0, 2843),
    "menu": (".AppleSystemUIFont", 13.0, 1044),
    "menuBar": (".AppleSystemUIFont", 14.0, 4112),
    "message": (".AppleSystemUIFont", 13.0, 1044),
    "miniSystem": (".AppleSystemUIFont", 9.0, 3614),
    "miniSystemBold": (".AppleSystemUIFontBold", 9.0, 3871),
    "palette": (".AppleSystemUIFont", 11.0, 1815),
    "smallSystem": (".AppleSystemUIFont", 11.0, 3100),
    "smallSystemBold": (".AppleSystemUIFontBold", 11.0, 3357),
    "system": (".AppleSystemUIFont", 13.0, 1044),
    "systemBold": (".AppleSystemUIFontBold", 13.0, 2072),
    "boldSystem": (".AppleSystemUIFontBold", 13.0, 2072),
    "systemHeavy": (".AppleSystemUIFontHeavy", 13.0, 6424),
    "systemLight": (".AppleSystemUIFontLight", 13.0, 5652),
    "systemMedium": (".AppleSystemUIFontMedium", 13.0, 5908),
    "systemSemibold": (".AppleSystemUIFontDemi", 13.0, 6164),
    "systemThin": (".AppleSystemUIFontThin", 13.0, 5396),
    "titleBar": (".AppleSystemUIFontBold", 13.0, 787),
    "toolTip": (".AppleSystemUIFont", 11.0, 2329),
    "toolTips": (".AppleSystemUIFont", 11.0, 2329),
    "user": ("Helvetica", 12.0, 273),
    "userFixedPitch": ("Menlo-Regular", 10.0, 530),
}
ANIMATION_BEHAVIOR = {"default": 0, "none": 2, "documentWindow": 3, "utilityWindow": 4, "alertPanel": 5}


def _meta_font_spec(mf, sz_s):
    if mf not in META_FONT_DEFAULTS:
        return None
    name, default_sz, flags = META_FONT_DEFAULTS[mf]
    if sz_s is None:
        return {"name": name, "size": default_sz, "flags": ["int16", flags], "style": None}
    try:
        sz = float(sz_s)
    except ValueError:
        return None
    if not (sz > 0 and sz != float("inf")):
        return None
    return {"name": name, "size": sz, "flags": ["int16", flags], "style": None}


def font_spec(el):
    """The document's <font> of a cell as the key of font_metrics_626.json.gz's specs: its attributes, sorted, without key."""
    fd = el.find("font[@key='font']")
    need(fd is not None, "a cell without a font is not supported")
    return ";".join(f"{k}={v}" for k, v in sorted(fd.attrib.items()) if k != "key")


def font(b, el, measured=False):
    """The cell's NSFont. measured=True (push buttons and labels, 4.INIX-626): any font of the macos626 oracle run, archived as ibtool does on Xcode 26 and 27;
    a font that was not measured is refused. Otherwise the 13 pt system and menu meta fonts of the first samples."""
    if not measured:
        fd = el.find("font[@key='font']")
        need(fd is not None and (fd.get("metaFont") in FONT_FLAGS or fd.get("metaFont") == "message"), "only the system, menu and message meta fonts are supported")
        mf = fd.get("metaFont"); sz_s = fd.get("size")
        try:
            sz_is_13 = sz_s is not None and float(sz_s) == 13.0
        except ValueError:
            sz_is_13 = False
        if sz_s is None and mf in FONT_FLAGS:
            spec = {"name": ".AppleSystemUIFont", "size": 13.0, "flags": ["int16", FONT_FLAGS[mf]], "style": None}
            k = "font-" + mf
        elif mf == "menu" and sz_is_13:
            spec = {"name": ".AppleSystemUIFont", "size": 13.0, "flags": ["int16", FONT_FLAGS["menu"]], "style": None}
            k = "font-menu-13"
        else:
            sp = font_spec(el)
            spec = metrics()["specs"].get(sp) or _meta_font_spec(mf, sz_s)
            need(spec is not None, f"unsupported font size {sz_s!r} for metaFont={mf!r}")
            k = f"font626-{sp}" if spec.get("shared", True) else None
    else:
        sp = font_spec(el)
        spec = metrics()["specs"].get(sp)
        if spec is None:
            fd = el.find("font[@key='font']")
            mf = fd.get("metaFont") if fd is not None else None
            sz_s = fd.get("size") if fd is not None else None
            spec = _meta_font_spec(mf, sz_s) if mf else None
            need(spec is not None, f"the font {sp!r} was not measured (macos626 oracle run, 4.INIX-626)")
        k = "font626-" + sp if spec.get("shared", True) else None  # ibtool archives some fonts once per control (macos626: fixedUser, label 12, menuBar, message 11)
    if k is None or k not in b.__dict__:
        extra = []
        if spec["style"]:
            desc = O("NSFontDescriptor", f("NSFontDescriptorAttributes", "object", b.arr(
                [b.s("NSCTFontSizeCategoryAttribute"), number(b, 3), b.s("NSCTFontUIUsageAttribute"), b.s(spec["style"]),
                 b.s("NSFontSizeAttribute"), number(b, float(spec["size"]))], "NSDictionary")), f("NSFontDescriptorOptions", "int64", 2147517444))
            extra = [f("NSTextStyleDescriptor", "object", desc), f("NSHasWidth", "true")]
        o = O("NSFont", f("NSName", "object", b.s(spec["name"])), f("NSSize", "double", float(spec["size"])), f("NSfFlags", *spec["flags"]), *extra)
        if k is None: return o
        b.__dict__[k] = o
    return b.__dict__[k]


def catalog_color(b, c):
    need(c is not None and c.get("catalog") == "System" and c.get("colorSpace") == "catalog", "only System catalog colours are supported")
    white = {"labelColor": 0, "textBackgroundColor": 1, "controlTextColor": 0, "windowFrameColor": 0}  # System catalog colours
    need(c.get("name") in white, f"unsupported catalog colour {c.get('name')}")
    w = white[c.get("name")]
    if "space" not in b.__dict__:
        b.space = O("NSColorSpace", f("NSID", "int8", 9), f("NSModel", "int8", 0),
                    f("NSICC", "object", O("NSData", f("NS.bytes", "data", ib_blobs.GRAY_ICC))))
    pool = b.__dict__.setdefault("catalog_colors", {})  # one object per colour name in a nib (macos626/T*: six labels share two colours)
    if c.get("name") not in pool:
        fb = O("NSColor", f("NSColorSpace", "int8", 3), f("NSWhite", "data", b"%d\x00" % w), f("NSCustomColorSpace", "object", b.space),
               f("NSComponents", "data", b"%d 1" % w), f("NSLinearExposure", "data", b"1"))
        pool[c.get("name")] = O("NSColor", f("NSColorSpace", "int8", 6), f("NSCatalogName", "object", b.s("System")),
                                f("NSColorName", "object", b.s(c.get("name"))), f("NSColor", "object", fb))
    return pool[c.get("name")]


def view_common(b, el, o, parent, ctx):
    t = el.tag
    x, y, w, h = rect(el)
    # The flag is archived only for a view some constraint refers to (Controls.storyboard has the attribute on every control and no key)
    notr = [f("NSDoNotTranslateAutoresizingMask", "false")] if el.get("translatesAutoresizingMaskIntoConstraints") == "NO" and el.get("id") in ctx.constrained else []
    hp = []
    if el.get("horizontalHuggingPriority"):
        hp = [f("NSHuggingPriority", "object", b.s("{%s, %s}" % (el.get("horizontalHuggingPriority"), el.get("verticalHuggingPriority", 250))))]
    tail = [f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0)]
    # the superview references are conditional: an outlet can reach a control before its superview (3.INIX-570, CollectionCell)
    head = [f("NSNextResponder", "weak", parent), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 268),
            # an origin at 0, 0 is archived as the size only (S97; 3.INIX-570, CollectionCell's image view)
            f("NSFrameSize", "object", b.s(size(w, h))) if (x, y) == (0, 0) else f("NSFrame", "object", b.s(frame(x, y, w, h))), f("NSSuperview", "weak", parent),
            f("NSViewWantsBestResolutionOpenGLSurface", "false")] + notr
    ctl = [f("NSEnabled", "false")]
    cell = el.find("*[@key='cell']")
    ctl2 = lambda align, brk: [f("NSAllowsLogicalLayoutDirection", "true"), f("NSControlSize", "int8", 0), f("NSControlContinuous", "true"),
                               f("NSControlRefusesFirstResponder", "true"), f("NSControlUsesSingleLineMode", "true"),
                               f("NSControlTextAlignment", "int8", align), f("NSControlLineBreakMode", "int8", brk),
                               f("NSControlWritingDirection", "int64", -1), f("NSControlSendActionMask", "int8", 4)]
    if t == "textField":
        only(el, ("id", "horizontalHuggingPriority", "verticalHuggingPriority", "translatesAutoresizingMaskIntoConstraints"))
        only(cell, ("key", "id", "lineBreakMode", "title"))
        fixed(cell, lineBreakMode="clipping")  # NSControlLineBreakMode 2; one sample
        co = O("NSTextFieldCell", f("NSCellFlags", "int32", 67108928), f("NSCellFlags2", "int32", 268436480),
               f("NSContents", "object", b.s(cell.get("title"))), f("NSSupport", "object", font(b, cell, measured=True)),
               f("NSControlView", "object", o),
               f("NSBackgroundColor", "object", catalog_color(b, cell.find("color[@key='backgroundColor']"))),
               f("NSTextColor", "object", catalog_color(b, cell.find("color[@key='textColor']"))))
        o.fields = head + hp + tail + ctl + [f("NSCell", "object", co)] + ctl2(4, 2) + [
            f("NSTextFieldAlignmentRectInsetsVersion", "int8", 2)] + ([] if ctx.late else [f("NSTextFieldLineBreakStrategyVersion", "int8", 2),  # not from macOS 15.0 (4.INIX-623)
            f("NSLineBreakStrategy", "int32", 65535)]) + [f("NSAllowsWritingTools", "false"),
            f("NSTextFieldAllowsWritingToolsAffordance", "true"), f("NS.resolvesNaturalAlignmentWithBaseWritingDirection", "true")]
    elif t == "button" and cell.get("type") == "check":
        only(el, ("id", "translatesAutoresizingMaskIntoConstraints"))
        only(cell, ("key", "id", "type", "title", "bezelStyle", "imagePosition", "state", "inset"))
        fixed(cell, bezelStyle="regularSquare", imagePosition="left", inset="2")
        state = cell.get("state") or "off"
        need(state in ("on", "off"), f"unsupported check box state={state}")
        bh = cell.find("behavior")
        need(bh is not None and (bh.get("changeContents"), bh.get("doesNotDimImage"), bh.get("lightByContents")) == ("YES", "YES", "YES"),
             "only the observed check box behaviour is supported")
        empty = b.s("")
        cflags = -2080374784 if state == "on" else 67108864
        co = O("NSButtonCell", iv("NSCellFlags", cflags), iv("NSCellFlags2", 268435456),
               f("NSContents", "object", b.s(cell.get("title"))), f("NSSupport", "object", font(b, cell)),
               f("NSControlView", "object", o), iv("NSButtonFlags", 1211650304), iv("NSButtonFlags2", 2),
               f("NSBezelStyle", "int8", 2),
               f("NSAlternateImage", "object", O("NSButtonImageSource", f("NSImageName", "object", b.s("NSSwitch")))),
               f("NSAlternateContents", "object", empty), f("NSKeyEquivalent", "object", empty),
               f("NSPeriodicDelay", "int16", 400), f("NSPeriodicInterval", "int8", 75), f("NSAuxButtonType", "int8", 3))
        o.fields = head + tail + ctl + [f("NSCell", "object", co)] + ctl2(4, 0) + [f("IBNSShadowedSymbolConfiguration", "nil")]
    elif t == "popUpButton":
        only(el, ("id", "verticalHuggingPriority", "translatesAutoresizingMaskIntoConstraints"))
        only(cell, ("key", "id", "type", "title", "bezelStyle", "alignment", "lineBreakMode", "state", "borderStyle", "imageScaling", "inset", "selectedItem"))
        fixed(cell, type="push", bezelStyle="rounded", alignment="left", lineBreakMode="truncatingTail", state="on", borderStyle="borderAndBezel",
              imageScaling="proportionallyDown", inset="2")
        menu = cell.find("menu[@key='menu']")
        items = menu.findall("items/menuItem")
        need(len(items) == 2 and items[0].get("state") == "on" and items[1].get("state") is None and cell.get("selectedItem") == items[0].get("id"),
             "only a two item pop-up menu whose first item is selected is supported")
        empty = b.s("")
        co = O("NSPopUpButtonCell")
        sel = None
        its = []
        res = b.__dict__.setdefault("mimg", {})
        for nm, sz in (("NSMenuCheckmark", "{18, 16}"), ("NSMenuMixedState", "{18, 4}")):
            res[nm] = O("NSCustomResource", f("NSClassName", "object", b.s("NSImage")), f("NSResourceName", "object", b.s(nm)),
                        f("IBNamespaceID", "nil"),
                        f("IBDesignSize", "object", O("NSValue", f("NS.special", "int8", 2), f("NS.sizeval", "object", b.s(sz)))),
                        f("IBDesignImageConfiguration", "nil"))
        mn = O("NSMenu")
        for i, it in enumerate(items):
            only(it, ("id", "title", "state"))
            io = O("NSMenuItem", f("NSMenu", "weak", mn), f("NSAllowsKeyEquivalentLocalization", "false"), f("NSAllowsKeyEquivalentMirroring", "false"),
                   f("NSTitle", "object", b.s(it.get("title"))), f("NSKeyEquiv", "object", empty), f("NSKeyEquivModMask", "int32", 1048576),
                   f("NSMnemonicLoc", "int32", 2147483647), *([f("NSState", "int8", 1)] if it.get("state") == "on" else []),
                   f("NSOnImage", "object", res["NSMenuCheckmark"]), f("NSMixedImage", "object", res["NSMenuMixedState"]),
                   f("NSAction", "object", b.s("_popUpItemAction:")), f("NSTarget", "object", co), f("NSHiddenInRepresentation", "true"))
            its.append(io)
        mn.fields = [f("NSTitle", "object", empty), f("NSMenuItems", "object", b.arr(its))]
        co.fields = [iv("NSCellFlags", -2076180416), iv("NSCellFlags2", 2048),
                     f("NSContents", "object", b.s(items[0].get("title"))), f("NSSupport", "object", font(b, cell)),
                     f("NSControlView", "object", o), iv("NSButtonFlags", 109068288), iv("NSButtonFlags2", 129),
                     f("NSBezelStyle", "int8", 1), f("NSAlternateContents", "object", empty), f("NSKeyEquivalent", "object", empty),
                     f("NSPeriodicDelay", "int16", 400), f("NSPeriodicInterval", "int8", 75), f("NSAuxButtonType", "int8", 0),
                     f("NSMenuItem", "object", its[0]), f("NSMenuItemRespectAlignment", "false"), f("NSMenu", "object", mn),
                     f("NSPreferredEdge", "int8", 1), f("NSUsesItemFromMenu", "false"), f("NSAltersState", "false"), f("NSArrowPosition", "int8", 2)]
        o.fields = head + tail + ctl + [f("NSCell", "object", co)] + ctl2(0, 4) + [f("IBNSShadowedSymbolConfiguration", "nil")]
        o.extra_keys = [(mn, co)] + [(i, mn) for i in its]
    elif t == "imageView":
        only(el, ("id", "horizontalHuggingPriority", "verticalHuggingPriority", "translatesAutoresizingMaskIntoConstraints"))
        only(cell, ("key", "refusesFirstResponder", "alignment", "imageScaling", "id"))
        fixed(cell, refusesFirstResponder="YES", alignment="left")
        # NSScale and NSAnimates: two samples, which differ in both the scaling and the document (3.INIX-570: Kingfisher's Cell.xib, saved by Xcode 7
        # with direct instantiation, animates; Controls.storyboard does not). Other pairs were not measured.
        scale = {("proportionallyDown", False): (0, "false"), ("proportionallyUpOrDown", True): (3, "true")}.get((cell.get("imageScaling"), ctx.direct))
        need(scale is not None, f"image scaling {cell.get('imageScaling')} in this kind of document has no reference output")
        drag = ["Apple PDF pasteboard type", "Apple PICT pasteboard type", "Apple PNG pasteboard type", "NSFilenamesPboardType",
                "NeXT TIFF v4.0 pasteboard type", "com.apple.NSFilePromiseItemMetaData", "com.apple.pasteboard.promised-file-content-type",
                "dyn.ah62d4rv4gu8yc6durvwwa3xmrvw1gkdusm1044pxqyuha2pxsvw0e55bsmwca7d3sbwu"]
        co = O("NSImageCell", iv("NSCellFlags", 0), iv("NSCellFlags2", 33554432), f("NSControlView", "object", o),
               f("NSAlign", "int8", 0), f("NSScale", "int8", scale[0]), f("NSStyle", "int8", 0), f("NSAnimates", scale[1]), f("NSImageAnimation", "int64", -1))
        h = head[:3] + [f("NSSubviews", "object", b.arr([], "NSMutableArray")),
                        f("NSDragTypes", "object", b.arr([b.s(x) for x in drag], "NSMutableSet"))] + head[3:]
        o.fields = h + hp + tail + ctl + [f("NSCell", "object", co)] + [
            f("NSAllowsLogicalLayoutDirection", "true"), f("NSControlSize", "int8", 0), f("NSControlContinuous", "true"),
            f("NSControlRefusesFirstResponder", "false"), f("NSControlUsesSingleLineMode", "true"), f("NSControlTextAlignment", "int8", 0),
            f("NSControlLineBreakMode", "int8", 0), f("NSControlWritingDirection", "int64", -1), f("NSControlSendActionMask", "int8", 4),
            f("NSEditable", "false"), f("NSImageViewPlaceholderPrecedence", "int8", 0), f("IBNSShadowedSymbolConfiguration", "nil")]
    elif t == "secureTextField":
        only(el, ("id", "verticalHuggingPriority", "translatesAutoresizingMaskIntoConstraints"))
        only(cell, ("key", "id", "scrollable", "lineBreakMode", "selectable", "editable", "sendsActionOnEndEditing", "borderStyle", "drawsBackground",
                    "usesSingleLineMode"))
        fixed(cell, scrollable="YES", lineBreakMode="clipping", selectable="YES", editable="YES", sendsActionOnEndEditing="YES", borderStyle="bezel",
              drawsBackground="YES", usesSingleLineMode="YES")
        # NSControlUsesSingleLineMode is false in the reference although the cell says usesSingleLineMode="YES"; the XML flag maps to cell flags
        co = O("NSSecureTextFieldCell", iv("NSCellFlags", 342884417), iv("NSCellFlags2", 272630848),
               f("NSContents", "object", b.s("")), f("NSSupport", "object", font(b, cell)), f("NSControlView", "object", o),
               f("NSDrawsBackground", "false"),
               f("NSBackgroundColor", "object", catalog_color(b, cell.find("color[@key='backgroundColor']"))),
               f("NSTextColor", "object", catalog_color(b, cell.find("color[@key='textColor']"))),
               f("NSAllowedInputLocales", "object", b.arr([b.s("NSAllRomanInputSourcesLocaleIdentifier")], "NSArray")))
        o.fields = head + tail + ctl + [f("NSCell", "object", co)] + [
            f("NSAllowsLogicalLayoutDirection", "true"), f("NSControlSize", "int8", 0), f("NSControlContinuous", "true"),
            f("NSControlRefusesFirstResponder", "true"), f("NSControlUsesSingleLineMode", "false"), f("NSControlTextAlignment", "int8", 4),
            f("NSControlLineBreakMode", "int8", 2), f("NSControlWritingDirection", "int64", -1), f("NSControlSendActionMask", "int8", 4),
            f("NSTextFieldAlignmentRectInsetsVersion", "int8", 2), f("NSAllowsWritingTools", "true"),
            f("NSTextFieldAllowsWritingToolsAffordance", "true"), f("NS.resolvesNaturalAlignmentWithBaseWritingDirection", "true")]
    else:
        only(el, ("id", "verticalHuggingPriority", "translatesAutoresizingMaskIntoConstraints"))
        only(cell, ("key", "id", "type", "title", "bezelStyle", "alignment", "borderStyle", "imageScaling", "inset"))
        fixed(cell, type="push", alignment="center", borderStyle="border", imageScaling="proportionallyDown", inset="2")
        bezel = {"rounded": 1, "regularSquare": 2}.get(cell.get("bezelStyle"))
        need(bezel is not None, f"unsupported bezelStyle={cell.get('bezelStyle')}")
        empty = b.s("")
        co = O("NSButtonCell", f("NSCellFlags", "int32", 67108864), f("NSCellFlags2", "int32", 134217728),
               f("NSContents", "object", b.s(cell.get("title"))), f("NSSupport", "object", font(b, cell, measured=True)),
               f("NSControlView", "object", o), f("NSButtonFlags", "int64", -2038415360), f("NSButtonFlags2", "int16", 129),
               f("NSBezelStyle", "int8", bezel), f("NSAlternateContents", "object", empty), f("NSKeyEquivalent", "object", empty),
               f("NSPeriodicDelay", "int16", 400), f("NSPeriodicInterval", "int8", 75), f("NSAuxButtonType", "int8", 7))
        o.fields = head + tail + ctl + [f("NSCell", "object", co)] + ctl2(1, 0) + [f("IBNSShadowedSymbolConfiguration", "nil")]
    return o


def collection_scroll(b, el, o, parent, ctx):
    """4.INIX-618 (CollectionMenu, one sample on Xcode 26.0 and 27.0): a scroll view holding a collection view with a flow layout. Everything but its frame comes from the document."""
    only(el, ("id", "wantsLayer", "autohidesScrollers", "horizontalLineScroll", "horizontalPageScroll", "verticalLineScroll", "verticalPageScroll", "usesPredominantAxisScrolling", "translatesAutoresizingMaskIntoConstraints"), "collection scroll view")
    fixed(el, wantsLayer="YES", autohidesScrollers="YES", horizontalLineScroll="10", horizontalPageScroll="10", verticalLineScroll="10", verticalPageScroll="10", usesPredominantAxisScrolling="NO")
    cl = el.find("clipView[@key='contentView']"); cv = cl.find("subviews/collectionView")
    only(cl, ("key", "id"), "clip view"); only(cv, ("id",), "collection view")
    fl = cv.find("collectionViewFlowLayout[@key='collectionViewLayout']")
    need(fl is not None and (fl.get("minimumInteritemSpacing"), fl.get("minimumLineSpacing")) == ("10", "10"), "only a flow layout with the default spacings was measured")
    am = cv.find("autoresizingMask")
    need(am is not None and am.get("widthSizable") == "YES" and am.get("heightSizable") is None, "only a width-sizable collection view was measured")
    bg = cv.find("color[@key='primaryBackgroundColor']")
    need(bg is not None and bg.get("name") == "controlBackgroundColor", "only the control background colour was measured on a collection view")
    outl = cv.findall("connections/*")
    need(all(c.tag == "outlet" and c.get("property") in ("dataSource", "delegate") for c in outl), "only dataSource and delegate outlets of a collection view were measured")
    x, y, w, h = rect(el); clip, coll, layout = O("NSClipView"), O("NSCollectionView"), O("NSCollectionViewFlowLayout")
    cgray = sys_fallback(b, "controlBackgroundColor", "0.602715373", "0.6666666667 1")
    tail = [f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0)]
    sz = cv.find("collectionViewFlowLayout/size[@key='itemSize']"); ins = fl.find("edgeInsets[@key='sectionInset']")
    layout.fields = [f("NSItemSize", "object", O("NSValue", f("NS.special", "int8", 2), f("NS.sizeval", "object", b.s(size(sz.get("width"), sz.get("height")))))),
                     f("NSSectionInset", "object", O("NSValue", f("NS.special", "int8", 12), *[f("NS.edgeval." + k, "double", float(ins.get(k))) for k in ("top", "left", "bottom", "right")]))]
    cx, cy, cw, ch = rect(cl); _, _, vw, vh = rect(cv)
    coll.fields = [f("NSNextResponder", "object", clip), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 258), f("NSFrameSize", "object", b.s(size(vw, vh))), f("NSSuperview", "object", clip),
                   f("NSViewWantsBestResolutionOpenGLSurface", "false")] + tail + [
        f("NSCollectionViewCore", "object", O("_NSCollectionViewCore", f("UICollectionLayout", "object", layout), f("UIAllowsSelection", "true"))),
        f("NSMinGridSize", "object", b.s("{0, 0}")), f("NSMaxGridSize", "object", b.s("{0, 0}")), f("NSMaxNumberOfGridRows", "int8", 0), f("NSMaxNumberOfGridColumns", "int8", 0),
        f("NSBackgroundColors", "object", b.arr([cgray], "NSArray")), f("NSDraggingSourceMaskForLocal", "int64", -1), f("NSDraggingSourceMaskForNonLocal", "int8", 0)]
    clip.fields = [f("NSNextResponder", "object", o), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 256), f("NSSubviews", "object", b.arr([coll])), f("NSFrame", "object", b.s(frame(cx, cy, cw, ch))),
                   f("NSSuperview", "object", o), f("NSNextKeyView", "object", coll), f("NSViewWantsBestResolutionOpenGLSurface", "false")] + tail + [
        f("NSDocView", "object", coll), f("NSBGColor", "object", cgray), f("NScvFlags", "int8", 4), f("NSAutomaticallyAdjustsContentInsets", "false")]

    def scroller(sc, horizontal):
        only(sc, ("key", "hidden", "wantsLayer", "verticalHuggingPriority", "horizontal", "id", "doubleValue"), "scroller")
        return O("NSScroller", f("NSNextResponder", "object", o), f("NSNibTouchBar", "nil"), f("NSvFlags", "int64", -2147483392), f("NSFrame", "object", b.s(frame(*rect(sc)))), f("NSSuperview", "object", o),
                 f("NSViewIsLayerTreeHost", "false"), f("NSViewWantsBestResolutionOpenGLSurface", "false"), *tail, f("NSAllowsLogicalLayoutDirection", "true"), f("NSControlAction", "object", b.s("_doScroller:")),
                 f("NSControlTarget", "object", o), f("NSControlSize", "int8", 0), f("NSControlContinuous", "true"), f("NSControlRefusesFirstResponder", "true"), f("NSControlUsesSingleLineMode", "true"),
                 f("NSControlTextAlignment", "int8", 0), f("NSControlLineBreakMode", "int8", 0), f("NSControlWritingDirection", "int8", 0), f("NSControlSendActionMask", "int8", 4),
                 *([f("NSsFlags", "int8", 1)] if horizontal else []), f("NSTarget", "object", o), f("NSAction", "object", b.s("_doScroller:")),
                 *([f("NSCurValue", "double", float(sc.get("doubleValue")))] if sc.get("doubleValue") else []))
    hs, vs = el.find("scroller[@key='horizontalScroller']"), el.find("scroller[@key='verticalScroller']")
    need(hs is not None and vs is not None and hs.get("hidden") == "YES" and vs.get("hidden") == "YES", "only hidden scrollers were measured next to a collection view")
    hso, vso = scroller(hs, True), scroller(vs, False)
    pan = O("NSPanGestureRecognizer", f("NSGestureRecognizer.allowedTouchTypes", "int8", 1), f("NSGestureRecognizer.action", "object", b.s("_panWithGestureRecognizer:")),
            f("NSGestureRecognizer.target", "object", o), f("NSGestureRecognizer.delegate", "object", o), f("NSPanGestureRecognizer.buttonMask", "int8", 0), f("NSPanGestureRecognizer.numberOfTouchesRequired", "int8", 1))
    o.fields = [f("NSNextResponder", "weak", parent), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 268), f("NSSubviews", "object", b.arr([clip, hso, vso])),
                f("NSFrameSize", "object", b.s(size(w, h))) if (x, y) == (0, 0) else f("NSFrame", "object", b.s(frame(x, y, w, h))), f("NSSuperview", "weak", parent), f("NSNextKeyView", "object", clip),
                f("NSViewIsLayerTreeHost", "false"), f("NSViewWantsBestResolutionOpenGLSurface", "false"), f("NSDoNotTranslateAutoresizingMask", "false"), f("NSGestureRecognizers", "object", b.arr([pan], "NSArray"))] + tail + [
        f("NSsFlags", "int32", 133682), f("NSVScroller", "object", vso), f("NSHScroller", "object", hso), f("NSContentView", "object", clip), f("NSMinMagnification", "double", 0.25),
        f("NSMaxMagnification", "double", 4.0), f("NSMagnification", "double", 1.0)]
    o.scroll_keys = [(clip, o), (coll, clip), (layout, coll), (hso, o), (vso, o)]
    ctx.ids[cv.get("id")] = coll
    o.outlets_inside = [(coll, c) for c in outl]
    return o


def stack_view(b, el, o, parent):
    """4.INIX-618 (CollectionMenu, one sample): an empty vertical stack view, equal distribution, leading alignment."""
    only(el, ("id", "distribution", "orientation", "alignment", "horizontalStackHuggingPriority", "verticalStackHuggingPriority", "detachesHiddenViews", "translatesAutoresizingMaskIntoConstraints"), "stack view")
    fixed(el, distribution="fillEqually", orientation="vertical", alignment="leading", horizontalStackHuggingPriority="249.99998474121094", verticalStackHuggingPriority="249.99998474121094", detachesHiddenViews="YES")
    need(not el.findall("*[@key='beginningViews']") and not el.findall("views/*") and not el.findall("subviews/*"), "a stack view with views has no reference output")
    x, y, w, h = rect(el)
    o.fields = [f("NSNextResponder", "weak", parent), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 268), f("NSFrameSize", "object", b.s(size(w, h))) if (x, y) == (0, 0) else f("NSFrame", "object", b.s(frame(x, y, w, h))),
                f("NSSuperview", "weak", parent), f("NSViewWantsBestResolutionOpenGLSurface", "false"), f("NSDoNotTranslateAutoresizingMask", "false"),
                f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0), f("NSStackViewOrientation", "int8", 1), f("NSStackViewSecondaryAlignment", "int8", 1),
                f("NSStackViewAlignment", "int8", 5), f("NSStackViewVerticalClippingResistance", "float", 1000.0), f("NSStackViewHorizontalClippingResistance", "float", 1000.0),
                f("NSStackViewVerticalHugging", "float", 249.99998474121094), f("NSStackViewHorizontalHugging", "float", 249.99998474121094), f("NSStackViewSpacing", "float", 8.0), f("NSStackViewdistribution", "int8", 1),
                *[f("NSStackViewEdgeInsets." + k, "float", 0.0) for k in ("top", "left", "right", "bottom")], f("NSStackViewDetachesHiddenViews", "false"), f("NSStackViewHasFlatViewHierarchy", "false")]
    return o


# 10.INIX-746 (docs/research/artifacts/inix-746/storyboard-record.txt, Xcode 27.0, deployment target 26.5): everything below that names this constant was measured
# on the Safari Web Extension converter's Main.storyboard at that one target, so any other target is refused.
TARGET_746 = "26.5"
# NSDragTypes of a WKWebView, in the order of the record (NSMutableSet; the same in all five runs of the record)
WEB_DRAG_TYPES = ["Apple HTML pasteboard type", "Apple PDF pasteboard type", "Apple URL pasteboard type", "Apple Web Archive pasteboard type",
                  "Apple WebKit dummy pasteboard type", "Apple files promise pasteboard type", "NSColor pasteboard type", "NSFilenamesPboardType",
                  "NSStringPboardType", "NeXT RTFD pasteboard type", "NeXT Rich Text Format v1.0 pasteboard type", "NeXT TIFF v4.0 pasteboard type",
                  "WebURLsWithTitlesPboardType", "com.apple.webarchive", "public.png", "public.url", "public.url-name"]


def web_view(b, el, o, parent, ctx):
    """A <wkWebView> with its configuration (10.INIX-746, one sample: the converter's view). The record shows no other attribute, child or value."""
    need(ctx.target == TARGET_746, f"a web view was measured at deployment target {TARGET_746} only")
    only(el, ("id", "wantsLayer", "fixedFrame", "translatesAutoresizingMaskIntoConstraints"), "wkWebView")
    fixed(el, wantsLayer="YES", fixedFrame="YES", translatesAutoresizingMaskIntoConstraints="NO")
    need(el.get("wantsLayer") and el.get("fixedFrame") and el.get("translatesAutoresizingMaskIntoConstraints"), "a web view with other layer or layout attributes was not measured")
    need(not el.findall("constraints") and not el.findall("subviews") and el.get("id") not in ctx.constrained, "a web view with constraints or subviews was not measured")
    x, y, w, h = rect(el)
    need((x, y) == (0, 0), "a web view away from the origin was not measured")
    am = el.find("autoresizingMask[@key='autoresizingMask']")
    need(am is not None and set(am.attrib) == {"key", "widthSizable", "heightSizable"} and am.get("widthSizable") == am.get("heightSizable") == "YES",
         "only a web view that is sizable in both directions was measured")
    cfg = el.find("wkWebViewConfiguration[@key='configuration']")
    need(cfg is not None and set(cfg.attrib) == {"key"} and [(c.tag, dict(c.attrib)) for c in cfg] == [
        ("audiovisualMediaTypes", {"key": "mediaTypesRequiringUserActionForPlayback", "none": "YES"}), ("wkPreferences", {"key": "preferences"})] and not len(cfg[1]),
         "only the default web view configuration (no media type needs a user action, default preferences) was measured")
    need({c.tag for c in el} <= {"rect", "autoresizingMask", "wkWebViewConfiguration", "connections"}, "a web view with other children was not measured")
    sz = b.s(size(w, h))
    flipped = O("WKFlippedView", f("NSNextResponder", "weak", o), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 274), f("NSFrameSize", "object", sz),
                f("NSSuperview", "weak", o), f("NSViewIsLayerTreeHost", "false"), f("NSViewWantsBestResolutionOpenGLSurface", "false"), f("NSViewClipsToBoundsKeyName", "false"),
                f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0))
    pan = O("NSPanGestureRecognizer", f("NSGestureRecognizer.disabled", "false"), f("NSGestureRecognizer.delaysPrimaryMouseButtonEvents", "false"),
            f("NSGestureRecognizer.action", "object", b.s("panGestureRecognized:")), f("NSGestureRecognizer.target", "nil"), f("NSGestureRecognizer.delegate", "nil"),
            f("NSPanGestureRecognizer.numberOfTouchesRequired", "int8", 1))
    empty = b.s("")
    conf = O("WKWebViewConfiguration", f("processPool", "object", O("WKProcessPool")),
             f("preferences", "object", O("WKPreferences", f("minimumFontSize", "double", 0.0), f("javaScriptCanOpenWindowsAutomatically", "false"), f("javaScriptEnabled", "false"),
                                          f("shouldPrintBackgrounds", "true"), f("tabFocusesLinks", "true"), f("textInteractionEnabled", "false"))),
             f("userContentController", "object", O("WKUserContentController")),
             f("websiteDataStore", "object", O("WKWebsiteDataStore", f("isDefaultDataStore", "false"))),
             f("suppressesIncrementalRendering", "true"), f("applicationNameForUserAgent", "object", empty), f("allowsAirPlayForMediaPlayback", "false"),
             f("drawsBackground", "false"), f("userInterfaceDirectionPolicy", "int8", 0), f("scrollToTextFragmentIndicatorEnabled", "false"),
             f("scrollToTextFragmentMarkingEnabled", "false"), f("multiRepresentationHEICInsertionEnabled", "true"))
    o.fields = [f("NSNextResponder", "weak", parent), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 274), f("NSSubviews", "object", b.arr([flipped])),
                f("NSDragTypes", "object", b.arr([b.s(t) for t in WEB_DRAG_TYPES], "NSMutableSet")), f("NSFrameSize", "object", sz), f("NSSuperview", "weak", parent),
                f("NSViewIsLayerTreeHost", "false"), f("NSViewWantsBestResolutionOpenGLSurface", "false"), f("NSGestureRecognizers", "object", b.arr([pan], "NSArray")),
                f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0), f("configuration", "object", conf),
                f("allowsBackForwardNavigationGestures", "true"), f("customUserAgent", "object", empty), f("allowsLinkPreview", "false"), f("allowsMagnification", "true"),
                f("magnification", "double", 1.0)]
    return o


def localized(b, text, key):
    """10.INIX-746: a string of a storyboard in Base.lproj. ibtool keeps its localisation key (<element id>.title) and the development-language text."""
    return O("NSLocalizableString", f("NS.bytes", "data", text.encode()), f("NSKey", "object", b.s(key)), f("NSDev", "object", b.s(text)))


def build_view(b, ctx, el, plans, parent=None):
    o = ctx.ids[el.get("id")]
    kids = ctx.kids(el)
    if el.tag == "scrollView": return collection_scroll(b, el, o, parent, ctx)
    if el.tag == "wkWebView": return web_view(b, el, o, parent, ctx)
    if el.tag == "stackView": return stack_view(b, el, o, parent)
    if el.tag not in ("view", "customView"):
        view_common(b, el, o, parent, ctx)
        return o
    x, y, w, h = rect(el)
    if el.tag == "customView" and parent is not None:  # macos618e (16 samples): an empty custom view under Auto Layout, a class swapper to NSView
        only(el, ("id", "translatesAutoresizingMaskIntoConstraints"), "customView")
        need(not kids and el.get("translatesAutoresizingMaskIntoConstraints") == "NO" and not plans.get(el.get("id")), "only an empty custom view under Auto Layout was measured")
        o.cls = "NSClassSwapper"
        o.fields = [f("NSClassName", "object", b.s("NSView")), f("NSOriginalClassName", "object", b.s("NSView")), f("NSNextResponder", "weak", parent), f("NSNibTouchBar", "nil"),
                    f("NSvFlags", "int16", 268), f("NSFrameSize", "object", b.s(size(w, h))) if (x, y) == (0, 0) else f("NSFrame", "object", b.s(frame(x, y, w, h))),
                    f("NSSuperview", "weak", parent), f("NSViewWantsBestResolutionOpenGLSurface", "false"), f("NSDoNotTranslateAutoresizingMask", "false"),
                    f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0)]
        return o
    need(el.tag == "view" or (el is ctx.root and parent is None), "a nested custom view has no reference output")
    for k in kids:
        build_view(b, ctx, k, plans, o)
    recs = plans.get(el.get("id"), [])
    need(all(not r["single"] and not r["excl"] for r in recs), "only two-item constraints are supported on macOS")
    vf = 256
    if el.tag == "customView":  # a top-level custom view of a direct XIB: a class swapper to itself, the mask in the view flags (CollectionCell, one sample)
        am = el.find("autoresizingMask")
        need(am is not None and set(am.attrib) - {"key"} <= {"flexibleMaxX", "flexibleMinY"} and all(v == "YES" for k, v in am.attrib.items() if k != "key"),
             "only the flexibleMaxX and flexibleMinY autoresizing bits of a custom view were measured")
        vf += sum(bit for k, bit in (("flexibleMaxX", 4), ("flexibleMinY", 8)) if am.get(k) == "YES")
        only(el, ("id",), "customView")
    o.fields = [f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", vf)] + \
        ([f("NSSubviews", "object", b.arr([ctx.ids[k.get("id")] for k in kids]))] if kids else []) + [
        f("NSFrameSize", "object", b.s(size(w, h))), f("NSViewWantsBestResolutionOpenGLSurface", "false")] + \
        ([f("NSViewConstraints", "object", b.arr([r["obj"] for r in recs], "NSArray"))] if recs else []) + [
        f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0)]
    if el.tag == "customView":
        o.cls = "NSClassSwapper"
        o.fields = [f("NSClassName", "object", b.s("NSView")), f("NSOriginalClassName", "object", b.s("NSView"))] + o.fields
    return o


def num(b, i):
    return number(b, i)


def finish(b, root, windows, conns, keys, parents):
    e = b.empty("NSArray")
    oid = [root] + keys + conns
    data = O("NSIBObjectData", f("NSRoot", "object", root), f("NSVisibleWindows", "object", b.arr(windows, "NSMutableSet")),
             f("NSConnections", "object", b.arr(conns)), f("NSObjectsKeys", "object", b.arr(keys, "NSArray")),
             f("NSObjectsValues", "object", b.arr(parents, "NSArray")), f("NSOidsKeys", "object", b.arr(oid, "NSArray")),
             f("NSOidsValues", "object", b.arr([num(b, i + 1) for i in range(len(oid))], "NSArray")),
             f("NSAccessibilityConnectors", "object", b.empty("NSMutableArray")), f("NSAccessibilityOidsKeys", "object", e),
             f("NSAccessibilityOidsValues", "object", e))
    top = O("NSObject", f("IB.objectdata", "object", data), f("IB.systemFontUpdateVersion", "int8", 1))
    b.alloc(top)
    return nib.write(b.out()), b.out()


def outlet_conn(b, src, dst, label):
    return O("NSNibOutletConnector", f("NSSource", "object", src), f("NSDestination", "object", dst), f("NSLabel", "object", b.s(label)),
             f("NSChildControllerCreationSelectorName", "nil"))


def control_conn(b, src, dst, label):
    return O("NSNibControlConnector", f("NSSource", "object", src), *([f("NSDestination", "object", dst)] if dst else []),
             f("NSLabel", "object", b.s(label)))


def mangled(cls, mod):
    return f"_TtC{len(mod)}{mod}{len(cls)}{cls}" if mod else cls


# ---- MainMenu.xib -----------------------------------------------------------------------------------------------------
def compile_xib(xml_text):
    root = ET.fromstring(xml_text)
    need(root.get("type") == "com.apple.InterfaceBuilder3.Cocoa.XIB", "only macOS XIB documents are supported")
    b = Builder()
    ids, keys, parents, conns, windows = {}, [], [], [], []
    todo = []  # (element, object) in key order, for connections

    def cref(name, mod=None, prov=None):
        return O("IBClassReference", f("IBClassName", "object", b.s(name)),
                 f("IBModuleName", "object", b.s(mod)) if mod else f("IBModuleName", "nil"),
                 f("IBModuleProvider", "object", b.s(prov)) if prov else f("IBModuleProvider", "nil"))

    grp = {}  # menu item element id -> index of its top-level item in the main menu

    def menu(el, parent, g=None):
        sm = el.get("systemMenu")
        sys_name = SYS_MENUS.get(sm)
        need(sm is None or sys_name, f"unsupported system menu {sm}")
        m = O("NSMenu")
        ids[el.get("id")] = m
        keys.append(m); parents.append(parent)
        items = []
        for n_, it in enumerate(el.findall("items/menuItem")):
            items.append(menu_item(it, m, n_ if el.get("systemMenu") == "main" else g))
        m.fields = [f("NSTitle", "object", b.s(el.get("title"))), f("NSMenuItems", "object", b.arr(items))] + (
            [f("NSName", "object", b.s(sys_name))] if sys_name else [])
        return m

    def img(name, sz):
        k = "img-" + name
        if k not in b.__dict__:
            b.__dict__[k] = O("NSCustomResource", f("NSClassName", "object", b.s("NSImage")), f("NSResourceName", "object", b.s(name)),
                              f("IBNamespaceID", "nil"),
                              f("IBDesignSize", "object", O("NSValue", f("NS.special", "int8", 2), f("NS.sizeval", "object", b.s(sz)))),
                              f("IBDesignImageConfiguration", "nil"))
        return b.__dict__[k]

    def menu_item(el, parent_menu, g):
        only(el, ("id", "title", "keyEquivalent", "isSeparatorItem"))
        grp[el.get("id")] = g
        it = O("NSMenuItem")
        ids[el.get("id")] = it
        keys.append(it); parents.append(parent_menu)
        todo.append((el, it))
        sub = el.find("menu[@key='submenu']")
        sep = el.get("isSeparatorItem") == "YES"
        ke = el.get("keyEquivalent", "")
        mm = el.find("modifierMask[@key='keyEquivalentModifierMask']")
        mods = sum(bit for k, bit in (("shift", 131072), ("control", 262144), ("option", 524288), ("command", 1048576))
                   if mm is not None and mm.get(k) == "YES") if mm is not None else (0 if sep else 1048576)  # no element: the command default (Clear Menu has it without a key)
        sm = menu(sub, it, g) if sub is not None else None
        it.fields = [f("NSMenu", "weak", parent_menu)] + (
            [f("NSIsDisabled", "false"), f("NSIsSeparator", "false")] if sep else []) + [
            f("NSAllowsKeyEquivalentLocalization", "false"), f("NSAllowsKeyEquivalentMirroring", "false"),
            f("NSTitle", "object", b.s(el.get("title", ""))), f("NSKeyEquiv", "object", b.s(ke))] + (
            [f("NSKeyEquivModMask", "int32", mods)] if mods else []) + [
            f("NSMnemonicLoc", "int32", 2147483647), f("NSOnImage", "object", img("NSMenuCheckmark", "{18, 16}")),
            f("NSMixedImage", "object", img("NSMenuMixedState", "{18, 4}"))] + (
            [f("NSAction", "object", b.s("submenuAction:")), f("NSTarget", "object", sm), f("NSSubmenu", "object", sm)] if sm else []) + [
            f("NSHiddenInRepresentation", "true")]
        return it

    rootobj = None
    pending = []
    direct = root.get("customObjectInstantitationMethod") == "direct"
    need(root.get("customObjectInstantitationMethod") in (None, "direct"), "unsupported customObjectInstantitationMethod")
    for el in root.findall("objects/*"):
        if el.tag == "customObject":
            cid, cls = el.get("id"), el.get("customClass")
            if cid == "-2":
                if cls is None:  # 3.INIX-570 (Kingfisher's Cell.xib, one sample): the plain NSObject, without a class reference
                    need(direct, "a File's Owner without a custom class was measured in a direct XIB only")
                    rootobj = ids[cid] = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject")))
                else:
                    rootobj = ids[cid] = O("NSCustomObject", f("IBClassReference", "object", cref(cls)), f("NSClassName", "object", b.s(cls)))
            elif cid == "-1":
                ids[cid] = None  # First Responder: an action to it has no destination
            elif cid == "-3":
                o = ids[cid] = O("NSCustomObject", f("IBClassReference", "object", cref(cls)), f("NSClassName", "object", b.s("NSApplication")))
                keys.append(o); parents.append("root")
            elif direct:
                # 3.INIX-570 (Cell.xib, one sample: NSCollectionViewItem): a direct XIB instantiates a custom object through a class swapper
                need(cls and not el.get("customModule") and not el.get("customModuleProvider") and set(el.attrib) <= {"id", "customClass"},
                     "only an AppKit class without a module was measured as a custom object of a direct XIB")
                o = ids[cid] = O("NSClassSwapper", f("NSClassName", "object", b.s(cls)), f("NSOriginalClassName", "object", b.s("NSObject")),
                                 f("NSInitializeWithInit", "false"))
                keys.append(o); parents.append("root"); todo.append((el, o))
            else:
                mod = el.get("customModule")
                o = ids[cid] = O("NSCustomObject", f("IBClassReference", "object", cref(cls, mod, el.get("customModuleProvider"))),
                                 f("NSClassName", "object", b.s(mangled(cls, mod))))
                keys.append(o); parents.append("root"); todo.append((el, o))
        elif el.tag == "customView":  # 3.INIX-570 (Cell.xib, one sample): a top-level view with an image view and four constraints
            need(direct, "a top-level custom view was measured in a direct XIB only")
            ctx = MacCtx(b, el, [], None)
            ctx.direct = True
            plans = ctx.plan()
            cv = build_view(b, ctx, el, plans)
            ids.update(ctx.ids)
            keys.append(cv); parents.append("root")
            for v in ctx.views[1:]:
                o = ctx.ids[v.get("id")]
                par = ctx.ids[next(p.get("id") for p in ctx.views if v in ctx.kids(p))]
                cell = dict((k, x) for k, t, x in o.fields).get("NSCell")
                keys.append(o); parents.append(par)
                if cell is not None:
                    keys.append(cell); parents.append(o)
                need(not getattr(o, "extra_keys", None) and not v.findall("connections/*"), "controls with menus or connections in a custom view have no reference output")
            for did, recs in plans.items():
                keys += [r["obj"] for r in recs]; parents += [ctx.ids[did]] * len(recs)
        elif el.tag == "menu":
            m = menu(el, "root")
        elif el.tag == "window":
            only(el, ("title", "allowsToolTipsWhenApplicationIsInactive", "autorecalculatesKeyViewLoop", "releasedWhenClosed",
                      "animationBehavior", "id"))
            fixed(el, allowsToolTipsWhenApplicationIsInactive="NO", autorecalculatesKeyViewLoop="NO", releasedWhenClosed="NO")
            need(el.get("animationBehavior") in (None, *ANIMATION_BEHAVIOR),
                 f"unsupported animationBehavior={el.get('animationBehavior')} on <window>")
            an = ANIMATION_BEHAVIOR.get(el.get("animationBehavior") or "default", 0)
            sm = el.find("windowStyleMask[@key='styleMask']")
            style = sum(bit for k, bit in (("titled", 1), ("closable", 2), ("miniaturizable", 4), ("resizable", 8)) if sm.get(k) == "YES")
            cr, sr = rect(el, "contentRect"), rect(el, "screenRect")
            wtf, cr = position(el, cr, sr)  # 4.INIX-625: XIB windows follow the same mask rule (macos625/Xib*)
            cv = el.find("view[@key='contentView']")
            cw, ch = rect(cv)[2:]
            v = O("NSView", f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 256),
                  f("NSFrameSize", "object", b.s(size(cw, ch))), f("NSViewWantsBestResolutionOpenGLSurface", "false"),
                  f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0))
            w = ids[el.get("id")] = O("NSWindowTemplate", f("NSWindowStyleMask", "int8", style), f("NSWindowBacking", "int8", 2),
                f("NSWindowRect", "object", b.s(frame(*cr))), f("NSWTFlags", "int32", wtf),
                f("NSWindowTitle", "object", b.s(el.get("title"))), f("NSWindowSubtitle", "object", b.s("")),
                f("NSWindowClass", "object", b.s("NSWindow")), f("NSViewClass", "nil"), f("NSUserInterfaceItemIdentifier", "nil"),
                f("NSWindowView", "object", v), f("NSScreenRect", "object", b.s(frame(*sr))),
                f("NSMaxSize", "object", b.s("{10000000000000, 10000000000000}")),
                *([f("NSWindowAnimationBehavior", "int8", an)] if an else []),
                f("NSWindowIsRestorable", "false"),
                f("NSMinFullScreenContentSize", "object", b.s("{0, 0}")), f("NSMaxFullScreenContentSize", "object", b.s("{0, 0}")))
            windows.append(w)
            keys.append(w); parents.append("root"); keys.append(v); parents.append(w)
        else:
            raise ValueError(f"unsupported element <{el.tag}>")
    need(rootobj is not None, "no File's Owner (-2)")
    parents[:] = [rootobj if p == "root" else p for p in parents]
    # The reference lists the connections of the main menu's top-level items last to first (Edit, File, application),
    # each in document order; custom objects come first (one document, MenuBar.xib).
    todo.sort(key=lambda t: (1, -grp[t[0].get("id")]) if t[0].get("id") in grp else (0, 0))
    for el, o in todo:
        for oc in el.findall("connections/outlet"):
            conns.append(outlet_conn(b, o, ids[oc.get("destination")], oc.get("property")))
        for ac in el.findall("connections/action"):
            conns.append(control_conn(b, o, ids[ac.get("target")], ac.get("selector")))
    return finish(b, rootobj, windows, conns, keys, parents)


# 4.INIX-625 (macos625: every combination of the four struts, storyboard and XIB windows, at 12.0 and 27.0, on Xcode 26.0 and 27.0, plus macos618/Pos* and
# macos623-*/Pos* at 11 targets): the window position mask is written as 4 bits at bit 19 of NSWTFlags. Horizontal: left 1, right 2, both or neither 3.
# Vertical: bottom 8, top 4, both or neither 12. The one exception is left with bottom, AppKit's default, which is 0. An axis without a strut, and a window
# without a mask, is centred on the design screen in half points; otherwise the document's origin is kept on that axis.
WT_FLAGS = 1610612736


def position(el, cr, sr):
    """(NSWTFlags, window rectangle) from a <window>'s initialPositionMask."""
    mask = el.find("windowPositionMask[@key='initialPositionMask']")
    on = set()
    if mask is not None:
        struts = ("leftStrut", "rightStrut", "topStrut", "bottomStrut")
        allowed = {"key", *struts, "widthSizable", "heightSizable"}
        need(set(mask.keys()) <= allowed and all(mask.get(k) in ("YES", "NO") for k in mask.keys() if k != "key") and not len(mask),
             "a window position mask accepts strut and sizable flags with YES or NO values")
        on = {k[0].upper() for k in struts if mask.get(k) == "YES"}
    h = {"L": 1, "R": 2}.get("".join(sorted(on & {"L", "R"})), 3)
    v = {"B": 8, "T": 4}.get("".join(sorted(on & {"T", "B"})), 12)
    m = 0 if (h, v) == (1, 8) else h | v
    x = cr[0] if on & {"L", "R"} else (sr[2] - cr[2]) / 2
    y = cr[1] if on & {"T", "B"} else (sr[3] - cr[3]) / 2
    return WT_FLAGS | m << 19, (x, y, cr[2], cr[3])


def window_template(b, el, fullscreen, late=False, localizable=False):
    """NSWindowTemplate and its content view for a <window> element; the XIB form, and a storyboard for macOS 15.0 or later (4.INIX-623), also carry the full-screen size limits.
    10.INIX-746 (one sample, deployment target 26.5): restorable="NO" (archived as true), a collection behaviour of fullScreenNone (512), and a title that Base.lproj keeps localisable."""
    only(el, ("title", "allowsToolTipsWhenApplicationIsInactive", "autorecalculatesKeyViewLoop", "releasedWhenClosed", "visibleAtLaunch", "animationBehavior", "id", "key", "restorable"))
    fixed(el, allowsToolTipsWhenApplicationIsInactive="NO", autorecalculatesKeyViewLoop="NO", releasedWhenClosed="NO")
    need(el.get("animationBehavior") in (None, *ANIMATION_BEHAVIOR),
         f"unsupported animationBehavior={el.get('animationBehavior')} on <window>")
    an = ANIMATION_BEHAVIOR.get(el.get("animationBehavior") or "default", 0)
    need(el.get("restorable") in (None, "NO"), f"unsupported restorable={el.get('restorable')} on <window>: only restorable=\"NO\" was measured")
    cb = el.find("windowCollectionBehavior[@key='collectionBehavior']")
    need(cb is None or (dict(cb.attrib) == {"key": "collectionBehavior", "fullScreenNone": "YES"} and not len(cb) and late), "only fullScreenNone as a window's collection behaviour was measured (macOS 15.0 or later)")
    sm = el.find("windowStyleMask[@key='styleMask']")
    style = sum(bit for k, bit in (("titled", 1), ("closable", 2), ("miniaturizable", 4), ("resizable", 8)) if sm.get(k) == "YES")
    cr, sr = rect(el, "contentRect"), rect(el, "screenRect")
    # 4.INIX-618 (macos618/App*, Show*): without a position mask a storyboard window is centred on the design screen (visibleAtLaunch changes nothing); 4.INIX-625: every mask
    wtf, cr = position(el, cr, sr)
    cv = el.find("view[@key='contentView']")
    cw, ch = (rect(cv)[2:] if cv is not None else cr[2:])
    mn = el.find("value[@key='minSize']")
    need(mn is None or (mn.get("type") == "size" and style & 1), "a minimum window size was measured on a titled window only")
    v = O("NSView", f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 256),
          f("NSFrameSize", "object", b.s(size(cw, ch))), f("NSViewWantsBestResolutionOpenGLSurface", "false"),
          f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0))
    w = O("NSWindowTemplate", f("NSWindowStyleMask", "int8", style), f("NSWindowBacking", "int8", 2),
          f("NSWindowRect", "object", b.s(frame(*cr))), f("NSWTFlags", "int32", wtf),
          f("NSWindowTitle", "object", localized(b, el.get("title"), el.get("id") + ".title") if localizable else b.s(el.get("title"))), f("NSWindowSubtitle", "object", b.s("")),
          f("NSWindowClass", "object", b.s("NSWindow")), f("NSViewClass", "nil"), f("NSUserInterfaceItemIdentifier", "nil"),
          *([f("NSWindowContentMinSize", "object", b.s(size(mn.get("width"), mn.get("height"))))] if mn is not None else []),
          f("NSWindowView", "object", v), f("NSScreenRect", "object", b.s(frame(*sr))),
          *([f("NSMinSize", "object", b.s(size(mn.get("width"), float(mn.get("height")) + 32)))] if mn is not None else []),  # one sample: the title bar adds 32
          f("NSMaxSize", "object", b.s("{10000000000000, 10000000000000}")),
          *([f("NSWindowAnimationBehavior", "int8", an)] if an else []),
          *([f("NSWindowCollectionBehavior", "int16", 512)] if cb is not None else []),
          f("NSWindowIsRestorable", "true" if el.get("restorable") == "NO" else "false"),
          *([f("NSMinFullScreenContentSize", "object", b.s("{0, 0}")), f("NSMaxFullScreenContentSize", "object", b.s("{0, 0}"))] if fullscreen or late else []))
    return w, v


# ---- NSTableView in a scroll view (4.INIX-476; reference nibs docs/research/artifacts/inix-462/oracle/macos, geometry in tiling.py) --------

def sys_fallback(b, name, white, comps):
    """A System catalog colour with its grey fallback (shared per nib: one object per distinct colour)."""
    key = ("cat", name)
    if key not in b.colors:
        if "space" not in b.__dict__:
            b.space = O("NSColorSpace", f("NSID", "int8", 9), f("NSModel", "int8", 0), f("NSICC", "object", O("NSData", f("NS.bytes", "data", ib_blobs.GRAY_ICC))))
        fb = b.colors.setdefault(("fb", white), O("NSColor", f("NSColorSpace", "int8", 3), f("NSWhite", "data", white.encode() + b"\0"),
                                                  f("NSCustomColorSpace", "object", b.space), f("NSComponents", "data", comps.encode()), f("NSLinearExposure", "data", b"1")))
        b.colors[key] = O("NSColor", f("NSColorSpace", "int8", 6), f("NSCatalogName", "object", b.s("System")), f("NSColorName", "object", b.s(name)), f("NSColor", "object", fb))
    return b.colors[key]


def number(b, v):
    """NSNumber shared by value (ibtool: the int 3 and the double 11.0 of a font descriptor are also the oid numbers 3 and 11)."""
    pool = b.__dict__.setdefault("nums", {})
    if v not in pool:
        pool[v] = O("NSNumber", f("NS.dblval", "double", v) if isinstance(v, float) else f("NS.intval", "int8" if v < 128 else "int16", v))
    return pool[v]


def table_nib(story, c):
    """View nib of a controller whose view holds one scroll view with a table view (the shape of TableViewS01..S18)."""
    from tiling import tile
    b = Builder()
    v = c.find("*[@key='view']")
    kids = v.findall("subviews/*")
    need(len(kids) == 1 and kids[0].tag == "scrollView" and not v.findall("constraints"), "only a view with one scroll view is supported")
    sv = kids[0]
    only(sv, ("id", "autohidesScrollers", "horizontalLineScroll", "horizontalPageScroll", "verticalLineScroll", "verticalPageScroll", "usesPredominantAxisScrolling", "translatesAutoresizingMaskIntoConstraints"))
    fixed(sv, autohidesScrollers="YES", horizontalLineScroll="24", verticalLineScroll="24", horizontalPageScroll="10", verticalPageScroll="10")
    cl = sv.find("clipView[@key='contentView']")
    tv = cl.find("subviews/tableView")
    only(tv, ("id", "verticalHuggingPriority", "allowsExpansionToolTips", "columnAutoresizingStyle", "columnReordering", "columnResizing", "multipleSelection", "emptySelection", "autosaveColumns", "rowHeight", "rowSizeStyle", "viewBased"))
    fixed(tv, rowHeight="24", rowSizeStyle="automatic", viewBased="YES", columnAutoresizingStyle="lastColumnOnly")
    xcols = tv.findall("tableColumns/tableColumn")
    need(1 <= len(xcols) <= 4 and all(cc.find("textFieldCell[@key='dataCell']") is not None for cc in xcols), "only text cell columns are supported")
    x, y, w, h = rect(v)
    sx, sy, sw, sh = rect(sv)
    need(rect(cl) == (1, 1, sw - 2, sh - 2), "unsupported scroll view geometry")
    t = tile(int(sw), [int(float(cc.get("width"))) for cc in xcols], cold=story.table_cold)
    shown, cw = t["scroller_shown"], int(sw) - 2
    hs = sv.find("scroller[@horizontal='YES']"); vs = sv.find("scroller[@horizontal='NO']")
    vx = rect(vs)[0]
    need(hs is not None and vs is not None and rect(vs)[1:3] == (17, 15), "unsupported scroller geometry")
    root = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject")))
    ph = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("UpstreamPlaceholder-1")))
    ov, scroll, clip, table, corner = O("NSView"), O("NSScrollView"), O("NSClipView"), O("NSTableView"), None
    base = lambda parent: [f("NSNextResponder", "object", parent), f("NSNibTouchBar", "nil")]
    tail = [f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0)]
    ctrlbg = sys_fallback(b, "controlBackgroundColor", "0.602715373", "0.6666666667 1")
    black = sys_fallback(b, "controlTextColor", "0", "0 1")
    ft = lambda sz, fl, extra=[]: O("NSFont", f("NSName", "object", b.s(".AppleSystemUIFont")), f("NSSize", "double", sz), f("NSfFlags", "int16" if fl > 127 else "int8", fl), *extra)
    desc = O("NSFontDescriptor", f("NSFontDescriptorAttributes", "object", b.arr(
        [b.s("NSCTFontSizeCategoryAttribute"), number(b, 3), b.s("NSCTFontUIUsageAttribute"), b.s("UICTFontTextStyleSubhead"),
         b.s("NSFontSizeAttribute"), number(b, 11.0)], "NSDictionary")), f("NSFontDescriptorOptions", "int64", 2147517444))
    hfont = ft(11.0, 16, [f("NSTextStyleDescriptor", "object", desc), f("NSHasWidth", "true")])
    dfont = ft(13.0, 1044)
    cols, cells = [], []
    for i, cc in enumerate(xcols):
        tc = cc.find("textFieldCell[@key='dataCell']")
        need(cc.find("tableHeaderCell") is not None and tc.get("title") == "Text Cell", "only default column cells are supported")
        hc = O("NSTableHeaderCell", f("NSCellFlags", "int32", 75497536), f("NSCellFlags2", "int16", 2048), f("NSContents", "object", b.s("")),
               f("NSSupport", "object", hfont), f("NSBackgroundColor", "object", sys_fallback(b, "headerColor", "1", "1 1")),
               f("NSTextColor", "object", sys_fallback(b, "headerTextColor", "0", "0 1")))
        dc = O("NSTextFieldCell", f("NSCellFlags", "int32", 337641537), f("NSCellFlags2", "int32", 268437504), f("NSContents", "object", b.s("Text Cell")),
               f("NSSupport", "object", dfont), f("NSControlView", "object", table), f("NSBackgroundColor", "object", ctrlbg), f("NSTextColor", "object", black))
        col = O("NSTableColumn", f("NSIdentifier", "object", b.s(f"AutomaticTableColumnIdentifier.{i}")), f("NSWidth", "double", float(t["columns"][i])),
                f("NSMinWidth", "double", float(cc.get("minWidth"))), f("NSMaxWidth", "double", float(cc.get("maxWidth"))), f("NSHeaderCell", "object", hc),
                f("NSDataCell", "object", dc), f("NSResizingMask", "int8", 3), f("NSIsResizeable", "false"), f("NSIsEditable", "false"), f("NSTableView", "object", table))
        cols.append(col); cells.append(dc)
    corner = O("_NSCornerView", f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 256) if t.get("overlay") else f("NSvFlags", "int64", -2147483392), f("NSFrameSize", "object", b.s("{17, 28}")),
               f("NSViewWantsBestResolutionOpenGLSurface", "false"), *tail)
    grid = O("NSColor", f("NSColorSpace", "int8", 6), f("NSCatalogName", "object", b.s("System")), f("NSColorName", "object", b.s("separatorColor")),
             f("NSColor", "object", sys_fallback(b, "gridColor", "0.4246723652", "0.5 1")))
    th = int(sh) - 19 if shown else int(sh) - 2  # the horizontal scroller takes 17 points of the clip height
    table.fields = base(clip) + [f("NSvFlags", "int16", 274), f("NSFrameSize", "object", b.s(size(t["table_width"], th))), f("NSSuperview", "object", clip),
        f("NSViewWantsBestResolutionOpenGLSurface", "false")] + tail + [
        f("NSEnabled", "false"), f("NSAllowsLogicalLayoutDirection", "true"), f("NSControlAllowsExpansionToolTips", "false"), f("NSControlSize", "int8", 0),
        f("NSControlContinuous", "true"), f("NSControlRefusesFirstResponder", "true"), f("NSControlUsesSingleLineMode", "true"),
        f("NSControlTextAlignment", "int8", 0), f("NSControlLineBreakMode", "int8", 0), f("NSControlWritingDirection", "int8", 0), f("NSControlSendActionMask", "int8", 0),
        f("NSCornerView", "object", corner), f("NSTableColumns", "object", b.arr(cols)), f("NSIntercellSpacingWidth", "double", 17.0),
        f("NSIntercellSpacingHeight", "double", 0.0), f("NSBackgroundColor", "object", ctrlbg), f("NSGridColor", "object", grid), f("NSRowHeight", "double", 17.0),
        f("NSTvFlags", "int32", 39845888 if shown or t.get("overlay") else t.get("tflags", 35651584)), f("NSDelegate", "nil"), f("NSDataSource", "nil"), f("NSColumnAutoresizingStyle", "int8", 4),
        f("NSDraggingSourceMaskForLocal", "int64", -1), f("NSDraggingSourceMaskForNonLocal", "int8", 0), f("NSAllowsTypeSelect", "false"),
        f("NSTableViewDraggingDestinationStyle", "int8", 0), f("NSTableViewGroupRowStyle", "int8", 1)]
    clip.fields = base(scroll) + [f("NSvFlags", "int16", 256), f("NSSubviews", "object", b.arr([table])), f("NSFrame", "object", b.s(frame(1, 1, cw, th))),
        f("NSSuperview", "object", scroll), f("NSNextKeyView", "object", table), f("NSViewWantsBestResolutionOpenGLSurface", "false")] + tail + [
        f("NSDocView", "object", table), f("NSBGColor", "object", ctrlbg), f("NScvFlags", "int8", 4), f("NSAutomaticallyAdjustsContentInsets", "false")]

    def scroller(frm, hidden, horizontal, enabled=None):
        enabled = (not hidden) if enabled is None else enabled
        return O("NSScroller", *base(scroll), f("NSvFlags", "int64", -2147483392) if hidden else f("NSvFlags", "int16", 256), f("NSFrame", "object", b.s(frm)),
                 f("NSSuperview", "object", scroll), f("NSViewIsLayerTreeHost", "false"), f("NSViewWantsBestResolutionOpenGLSurface", "false"), *tail,
                 *([f("NSEnabled", "false")] if enabled else []), f("NSAllowsLogicalLayoutDirection", "true"), f("NSControlAction", "object", b.s("_doScroller:")),
                 f("NSControlTarget", "object", scroll), f("NSControlSize", "int8", 0), f("NSControlContinuous", "true"), f("NSControlRefusesFirstResponder", "true"),
                 f("NSControlUsesSingleLineMode", "true"), f("NSControlTextAlignment", "int8", 0), f("NSControlLineBreakMode", "int8", 0),
                 f("NSControlWritingDirection", "int8", 0), f("NSControlSendActionMask", "int8", 4), *([f("NSsFlags", "int8", 1)] if horizontal else []),
                 f("NSTarget", "object", scroll), f("NSAction", "object", b.s("_doScroller:")),
                 *([f("NSPercent", "double", cw / t.get("pct_den", t["table_width"] - (20 if shown and not story.late else 0)))] if horizontal and t["percent"] is not None else []))  # 4.INIX-623: from macOS 15.0 a shown scroller's percent is over the whole table width
    lay = shown or t.get("overlay") or t.get("lay")
    hsc = scroller(frame(1, sh - 18, cw, 17) if lay else frame(*rect(hs)), not shown, True)
    vsc = scroller(frame(*rect(vs)), True, False)
    pan = O("NSPanGestureRecognizer", f("NSGestureRecognizer.allowedTouchTypes", "int8", 1), f("NSGestureRecognizer.action", "object", b.s("_panWithGestureRecognizer:")),
            f("NSGestureRecognizer.target", "object", scroll), f("NSGestureRecognizer.delegate", "object", scroll),
            f("NSPanGestureRecognizer.buttonMask", "int8", 0), f("NSPanGestureRecognizer.numberOfTouchesRequired", "int8", 1))
    scroll.fields = base(ov) + [f("NSvFlags", "int16", 268), f("NSSubviews", "object", b.arr([clip, hsc, vsc])),
        f("NSFrameSize", "object", b.s(size(sw, sh))) if (sx, sy) == (0, 0) else f("NSFrame", "object", b.s(frame(sx, sy, sw, sh))),  # an origin at 0, 0 is archived as the size only (S97)
        f("NSSuperview", "object", ov), f("NSNextKeyView", "object", clip), f("NSViewWantsBestResolutionOpenGLSurface", "false"),
        f("NSGestureRecognizers", "object", b.arr([pan], "NSArray"))] + tail + [
        f("NSsFlags", "int32", 133810 if shown else 133682), f("NSVScroller", "object", vsc), f("NSHScroller", "object", hsc), f("NSContentView", "object", clip),
        f("NSScrollAmts", "data", struct.pack(">4f", 10, 10, 17, 17)), f("NSMinMagnification", "double", 0.25), f("NSMaxMagnification", "double", 4.0),
        f("NSMagnification", "double", 1.0)]
    ov.fields = [f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil"), f("NSvFlags", "int16", 256), f("NSSubviews", "object", b.arr([scroll])),
                 f("NSFrameSize", "object", b.s(size(w, h))), f("NSViewWantsBestResolutionOpenGLSurface", "false")] + tail
    conns = [outlet_conn(b, root, ov, "view")]  # an outlet to an id that is not in the document is dropped (TableViewS01..S18)
    for oc in story.outlets(c):
        if True:
            conns.append(outlet_conn(b, ph, {e.get("id"): o for e, o in ((sv, scroll), (cl, clip), (tv, table))}[oc.get("destination")], oc.get("property")))
    keys, parents = [ov, scroll, clip, table], [root, ov, scroll, clip]
    for col, dc in zip(cols, cells):
        keys += [col, dc]; parents += [table, col]
    keys += [hsc, vsc, story.common(b)] + ([ph] if len(conns) > 1 else []); parents += [scroll, scroll, root] + [root] * (len(conns) > 1)
    return finish(b, root, [], conns, keys, parents)


# ---- the frames ibtool solves for push buttons and labels (4.INIX-618, 4.INIX-626) ----------------------------------------------------------------------
# ibtool runs Auto Layout over a view's constrained controls and writes the solved frames, whatever the document says. A push button's intrinsic size is
# ceil(text width) + 24 by 24 in every measured font (macos618/Metrics*, macos626/F*, G*: 980 buttons on Xcode 26.0 and 27.0). A label's alignment rect is
# ceil(text width) by the font's label height and its frame 2 points wider on each side (macos626/T*). The text width is the sum of the advances and pair
# differences in font_metrics_626.json.gz (scripts/ib/fontmetrics626.swift, make_metrics_626.py); characters outside the measured repertoire are refused.
# Everything else in the view must be pinned on both sides of each axis; a view the constraints leave open is refused, like a violated inequality, a priority or a multiplier.
_METRICS = None
_CJK_CLASSES = ((0x4E00, 0x9FFF, "han"), (0xAC00, 0xD7A3, "hangul"), (0x3040, 0x309F, "hiragana"), (0x30A0, 0x30FF, "katakana"),
                (0x3000, 0x303F, "cjkpunct"), (0xFF01, 0xFF60, "fullwidth"), (0xFF61, 0xFF9F, "halfwidth"))  # the same classes as make_metrics_626.py


def metrics():
    """font_metrics_626.json.gz (scripts/ib/make_metrics_626.py), loaded once, with per-font advance maps."""
    global _METRICS
    if _METRICS is None:
        import gzip, json
        with gzip.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "font_metrics_626.json.gz"), "rb") as fh: _METRICS = index_metrics(json.loads(fh.read().decode("utf-8")))
    return _METRICS


def index_metrics(m):
    """The loaded table with its lookup maps (make_metrics_626.py uses it too, to find the titles that the pair model cannot give)."""
    for v in m["fonts"].values(): v["adv"] = dict(zip(v["repertoire"], v["advance"]))
    c = m["cjk"]; c["adv"] = dict(zip(c["characters"], c["advance"])); c["index"] = {ch: i for i, ch in enumerate(c["characters"])}
    c["safe_char"] = set(c["safe_char"]); c["safe_class"] = set(c["safe_class"])
    rep = m["fonts"][c["font"]]["repertoire"]; c["rep_index"] = {ch: i for i, ch in enumerate(rep)}; c["both"] = rep + c["characters"]
    return m


def _cjk_class(ch):
    o = ord(ch)
    return next((n for lo, hi, n in _CJK_CLASSES if lo <= o <= hi), None)


def _cjk_pair(c, a, b_):
    """The width a CJK pair adds to the sum of its advances in the 13 pt system font, or None when the run did not establish it: the pair was sampled
    (fontmetrics626.swift's strides, rebuilt here), or its kind (CJK class next to one repertoire character, or two CJK classes) was sampled often enough with no exception."""
    pr = a + b_
    if pr in c["pairs"]: return c["pairs"][pr]
    st, st3, prime = c["sampled_stride"]; idx, rep, n = c["index"], c["rep_index"], len(c["characters"])
    sampled = (a in idx and idx[a] % st == 0 and b_ in rep) or (b_ in idx and idx[b_] % st == 0 and a in rep)
    i = rep[a] if a in rep else len(rep) + idx[a]
    sampled = sampled or (i % st3 == 0 and b_ in idx and c["characters"][(i * prime) % n] == b_)
    if sampled: return 0.0
    ca, cb = _cjk_class(a), _cjk_class(b_)
    if ca and cb: return 0.0 if f"{ca}|{cb}" in c["safe_class"] else None
    return 0.0 if (f"{ca}|before|{b_}" if ca else f"{cb}|after|{a}") in c["safe_char"] else None


def text_width(title, key=".AppleSystemUIFont@13.0"):
    """The typographic width of a single-line title in the runtime font `key` (fontName@pointSize): the sum of the advances plus each pair's difference
    (font_metrics_626.json.gz). Characters outside the measured repertoire are refused; CJK only in the 13 pt system font and only where the pairs are known.
    A title that the oracle measured as a whole (`titles`: emoji, kana, combining marks, right-to-left and other shaped text) has that width."""
    m = metrics(); fm = m["fonts"].get(key)
    need(fm is not None, f"the font {key} was not measured")
    need(title, "an empty title was not measured")
    if title in m["titles"].get(key, ()): return m["titles"][key][title]
    adv, kern, c = fm["adv"], fm["kern"], m["cjk"]
    cjk_ok = key == c["font"]
    for ch in title:
        need(ch in adv or (cjk_ok and ch in c["adv"]), f"the title {title!r} has the character U+{ord(ch):04X}, outside the measured repertoire of {key}")
    w = sum(adv[ch] if ch in adv else c["adv"][ch] for ch in title)
    for a, b_ in zip(title, title[1:]):
        if a in adv and b_ in adv: w += kern.get(a + b_, 0.0); continue
        d = _cjk_pair(c, a, b_)
        need(d is not None, f"the title {title!r} has the pair {a + b_!r}, whose width was not measured")
        w += d
    return w


def runtime_font(cell):
    """The runtime font key of a measured cell font (font_metrics_626.json.gz specs)."""
    sp = font_spec(cell); spec = metrics()["specs"].get(sp)
    need(spec is not None, f"the font {sp!r} was not measured (macos626 oracle run, 4.INIX-626)")
    return spec["font"]


ACROSS = ("leading", "trailing", "centerX", "left", "right", "width")
DOWN = ("top", "bottom", "centerY", "baseline", "firstBaseline", "lastBaseline", "height")


def solve_frames(v, late=False):
    """Writes the solved frames into the <rect> of each constrained direct subview of the view `v`. Returns False when the view has no constrained push button."""
    import math
    cons = v.findall("constraints/constraint"); kids = v.findall("subviews/*"); vid = v.get("id")
    button = lambda k: k.tag == "button" and k.find("buttonCell[@key='cell']") is not None and k.find("buttonCell[@key='cell']").get("type") == "push"
    pins = lambda k, axis: sorted(c.get(a) for c in cons for i, a in (("firstItem", "firstAttribute"), ("secondItem", "secondAttribute")) if c.get(i) == k.get("id") and c.get(a) in axis)
    stretched = lambda k: pins(k, ACROSS) == ["leading", "trailing"]
    label = lambda k: (k.tag == "textField" and k.find("textFieldCell[@key='cell']") is not None and (k.get("horizontalHuggingPriority"), k.get("verticalHuggingPriority")) == ("251", "750")
                       and k.find("textFieldCell[@key='cell']").get("title") and font_spec(k.find("textFieldCell[@key='cell']")) in metrics()["specs"]
                       and "label_height" in metrics()["fonts"][runtime_font(k.find("textFieldCell[@key='cell']"))]
                       and (len(pins(k, ACROSS)) <= 1 or stretched(k)) and len(pins(k, DOWN)) <= 1)
    # A label is measured at its intrinsic size with one constraint per axis at most (macos626/T*), and pinned once to each side (macos/Window): the pins
    # then give its width and its font still gives its height. Any other label stays a control without metrics.
    used = {c.get(x) for c in cons for x in ("firstItem", "secondItem") if c.get(x)}
    moved = [k for k in kids if (button(k) or label(k)) and k.get("id") in used and k.get("translatesAutoresizingMaskIntoConstraints") == "NO"]
    if not moved: return False
    if not all((k.tag in ("button", "scrollView", "stackView", "customView") or label(k)) and k.get("id") in used for k in kids):  # other controls have no metrics: the document's frames stand if they agree with the buttons' measured sizes
        for k in moved:
            if not button(k): continue
            cell = k.find("buttonCell[@key='cell']")
            if cell.get("bezelStyle") == "rounded" and cell.get("title") and font_spec(cell) in metrics()["specs"]:
                need(float(k.find("rect[@key='frame']").get("width")) == math.ceil(text_width(cell.get("title"), runtime_font(cell))) + 24.0, "ibtool re-solves this view's frames: the document's button width is stale and the view has controls without metrics")
        return False
    need(all(c.get("multiplier") is None and c.get("priority") is None for c in cons), "ibtool re-solves this view's frames: a constraint with a multiplier or a priority was not modelled")
    _, _, W, H = rect(v)
    size_of, inset = {}, {}
    for k in kids:
        if button(k):
            cell = k.find("buttonCell[@key='cell']")
            need(cell.get("bezelStyle") in ("rounded", "regularSquare"), "only rounded and regularSquare push buttons were measured")
            size_of[k.get("id")] = (math.ceil(text_width(cell.get("title"), runtime_font(cell))) + 24.0, 24.0)  # every measured font: ceil(width) + 24 by 24 (macos626)
        elif label(k):  # macos626/T*: a label's alignment rect is ceil(width) by the font's label height; its frame is 2 points wider on each side
            cell = k.find("textFieldCell[@key='cell']"); key = runtime_font(cell)
            size_of[k.get("id")] = (None if stretched(k) else float(math.ceil(text_width(cell.get("title"), key))), metrics()["fonts"][key]["label_height"])
            inset[k.get("id")] = 2.0
    # value of (item, attribute) in a top-left coordinate space; the view itself is known
    val = {(vid, "leading"): 0.0, (vid, "trailing"): W, (vid, "top"): 0.0, (vid, "bottom"): H, (vid, "centerX"): W / 2, (vid, "centerY"): H / 2}

    def fill(i):
        if i in size_of:
            w, h = size_of[i]
            for (a, b_, d) in (("leading", "trailing", w), ("top", "bottom", h)):
                if d is None: continue  # a stretched label: both edges come from the constraints
                if (i, a) in val: val.setdefault((i, b_), val[(i, a)] + d)
                if (i, b_) in val: val.setdefault((i, a), val[(i, b_)] - d)
            if w is not None and (i, "centerX") in val: val.setdefault((i, "leading"), val[(i, "centerX")] - w / 2); val.setdefault((i, "trailing"), val[(i, "centerX")] + w / 2)
            if (i, "centerY") in val: val.setdefault((i, "top"), val[(i, "centerY")] - h / 2); val.setdefault((i, "bottom"), val[(i, "centerY")] + h / 2)
    eq = []
    for c in cons:
        need(c.get("firstAttribute") in ("leading", "trailing", "top", "bottom", "centerX", "centerY") and (c.get("secondAttribute") or "") in ("leading", "trailing", "top", "bottom", "centerX", "centerY"),
             "ibtool re-solves this view's frames: only edge and centre constraints between two items were modelled")
        rec = (c.get("firstItem") or vid, c.get("firstAttribute"), c.get("secondItem") or vid, c.get("secondAttribute"), 8.0 if c.get("symbolic") == "YES" and c.get("constant") is None else float(c.get("constant", 0)), c.get("relation"))
        eq.append(rec)
    equal = [r for r in eq if r[5] is None]
    for _ in range(len(eq) + len(kids) + 2):
        for a, aa, b_, ba, k, _r in equal:
            for i in (a, b_): fill(i)
            if (b_, ba) in val: val.setdefault((a, aa), val[(b_, ba)] + k)
            if (a, aa) in val: val.setdefault((b_, ba), val[(a, aa)] - k)
    for k in kids:
        i = k.get("id")
        need(all((i, a) in val for a in ("leading", "trailing", "top", "bottom")), f"ibtool re-solves this view's frames: the constraints leave {i} open, which was not modelled")
    for a, aa, b_, ba, k, r in eq:
        have, want = val[(a, aa)], val[(b_, ba)] + k
        need(abs(have - want) < 1e-6 if r is None else have >= want - 1e-6 if r == "greaterThanOrEqual" else have <= want + 1e-6,
             "ibtool re-solves this view's frames: constraints that conflict or need a priority were not modelled")
    for k in kids:
        i = k.get("id"); l, t, w, h = val[(i, "leading")], val[(i, "top")], val[(i, "trailing")] - val[(i, "leading")], val[(i, "bottom")] - val[(i, "top")]
        if i in size_of and i not in inset: l = math.floor(l + 0.5)  # macos618/MetricsCentre: a button centred on a half point rounds up
        l, w = l - inset.get(i, 0.0), w + 2 * inset.get(i, 0.0)
        r = k.find("rect[@key='frame']")
        if not late:  # Ctx.plan orders the constraint groups by the document's frames; from macOS 15.0 by the solved ones (4.INIX-623, MetricsCentre)
            for a, d in (("x", "doc-x"), ("y", "doc-y"), ("height", "doc-h")): r.set(d, r.get(a))
        r.set("x", n(l)); r.set("y", n(H - t - h)); r.set("width", n(w)); r.set("height", n(h))
    return True


# ---- storyboard ------------------------------------------------------------------------------------------------------
SYS_MENUS = {"main": "_NSMainMenu", "apple": "_NSAppleMenu", "services": "_NSServicesMenu", "font": "_NSFontMenu", "window": "_NSWindowsMenu", "help": "_NSHelpMenu", "recentDocuments": "_NSRecentDocumentsMenu"}


def app_nib(story, scene):
    """MainMenu.nib of a storyboard application scene (4.INIX-618: the Kingfisher macOS Main.storyboard shape and macos618/App*)."""
    b = Builder()
    rootobj = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject")))
    app_el = scene.find("objects/application")
    only(app_el, ("id", "sceneMemberID"), "application")
    ids, keys, parents, todo = {}, [], [], []
    objs = {c.get("id"): c for c in scene.findall("objects/*")}
    fr = next((c.get("id") for c in scene.findall("objects/*") if c.get("sceneMemberID") == "firstResponder"), None)
    shared = {}

    def img(name, sz):
        if name not in shared:
            shared[name] = O("NSCustomResource", f("NSClassName", "object", b.s("NSImage")), f("NSResourceName", "object", b.s(name)), f("IBNamespaceID", "nil"),
                             f("IBDesignSize", "object", O("NSValue", f("NS.special", "int8", 2), f("NS.sizeval", "object", b.s(sz)))), f("IBDesignImageConfiguration", "nil"))
        return shared[name]

    def menu(el, parent):
        only(el, ("key", "title", "systemMenu", "id"), "menu")
        sm = el.get("systemMenu")
        need(sm is None or sm in SYS_MENUS, f"unsupported system menu {sm}")
        m = O("NSMenu"); ids[el.get("id")] = m; keys.append(m); parents.append(parent)
        items, cut = [], []
        for it in el.findall("items/menuItem"):
            cut.append(len(keys)); items.append(item(it, m))
        if story.late and cut:  # 4.INIX-623: from macOS 15.0 a menu's items (each with its submenu) enter the object table last to first
            cut.append(len(keys))
            for lst in (keys, parents):
                lst[cut[0]:] = [x for a, z in reversed(list(zip(cut, cut[1:]))) for x in lst[a:z]]
        need(not story.localizable or el.get("title"), "an untitled menu in a Base.lproj storyboard was not measured")
        m.fields = [f("NSTitle", "object", localized(b, el.get("title"), el.get("id") + ".title") if story.localizable else b.s(el.get("title", ""))), f("NSMenuItems", "object", b.arr(items))] + ([f("NSName", "object", b.s(SYS_MENUS[sm]))] if sm else [])
        return m

    def item(el, parent):
        only(el, ("id", "title", "keyEquivalent", "isSeparatorItem", "tag", "enabled"), "menu item")
        need(el.get("enabled") in (None, "NO"), "unsupported enabled value")
        it = O("NSMenuItem"); ids[el.get("id")] = it; keys.append(it); parents.append(parent); todo.append((el, it))
        need(not story.localizable or el.get("isSeparatorItem") == "YES" or el.get("title"), "an untitled menu item in a Base.lproj storyboard was not measured")
        sub = el.find("menu[@key='submenu']"); sep = el.get("isSeparatorItem") == "YES"
        mm = el.find("modifierMask[@key='keyEquivalentModifierMask']")
        mods = sum(bit for k, bit in (("shift", 131072), ("control", 262144), ("option", 524288), ("command", 1048576)) if mm is not None and mm.get(k) == "YES") if mm is not None else (0 if sep else 1048576)
        sm = menu(sub, it) if sub is not None else None
        tag = int(el.get("tag", 0))
        it.fields = [f("NSMenu", "weak", parent)] + ([f("NSIsDisabled", "false"), f("NSIsSeparator", "false")] if sep else [f("NSIsDisabled", "false")] if el.get("enabled") == "NO" else []) + (
            [f("NSAllowedForLimitedAppMode", "false")] if sm and not story.late else []) + [
            f("NSAllowsKeyEquivalentLocalization", "false"), f("NSAllowsKeyEquivalentMirroring", "false"), f("NSTitle", "object", localized(b, el.get("title"), el.get("id") + ".title") if story.localizable and not sep else b.s(el.get("title") or (el.findtext("string[@key='title']") or ""))), f("NSKeyEquiv", "object", b.s(el.get("keyEquivalent", "")))] + (
            [f("NSKeyEquivModMask", "int32", mods)] if mods else []) + [
            f("NSMnemonicLoc", "int32", 2147483647), f("NSOnImage", "object", img("NSMenuCheckmark", "{18, 16}")), f("NSMixedImage", "object", img("NSMenuMixedState", "{18, 4}"))] + (
            [f("NSAction", "object", b.s("submenuAction:")), f("NSTarget", "object", sm), f("NSSubmenu", "object", sm)] if sm else []) + ([iv("NSTag", tag)] if tag else []) + [f("NSHiddenInRepresentation", "true")]
        return it

    main = app_el.find("menu[@key='mainMenu']")
    need(main is not None and main.get("systemMenu") == "main", "an application scene without the main menu has no reference output")
    app = O("NSCustomObject"); keys.append(app); parents.append("root"); ids[app_el.get("id")] = app
    swappers = {}
    for c in scene.findall("objects/customObject"):
        if c.get("sceneMemberID") == "firstResponder": continue
        only(c, ("id", "customClass", "customModule", "customModuleProvider", "userLabel"), "custom object")
        if c.get("customModuleProvider") != "target" and not c.get("customModule"):
            # 10.INIX-746 (one sample, NSFontManager): a system class without a module is a plain custom object that names the class twice, not a class swapper
            sw = O("NSCustomObject", f("IBClassReference", "object", O("IBClassReference", f("IBClassName", "object", b.s(c.get("customClass"))), f("IBModuleName", "nil"), f("IBModuleProvider", "nil"))),
                   f("NSClassName", "object", b.s(c.get("customClass"))))
        else:
            sw = O("NSClassSwapper", f("NSClassName", "object", b.s(mangled(c.get("customClass"), c.get("customModule")))), f("NSOriginalClassName", "object", b.s("NSObject")), f("NSInitializeWithInit", "false"))
        ids[c.get("id")] = sw; swappers[c.get("id")] = sw; keys.append(sw); parents.append("root")
    common = story.common(b); keys.append(common); parents.append("root")
    mm = menu(main, "root")
    app.fields = [f("IBMainMenu", "object", mm), f("NSClassName", "object", b.s("NSApplication"))]
    conns = []
    for oc in app_el.findall("connections/outlet"):
        need(oc.get("destination") in ids, "an application outlet to an object outside the scene has no reference output")
        conns.append(outlet_conn(b, app, ids[oc.get("destination")], oc.get("property")))
    acts = []
    for el, o in todo:
        need(not el.findall("connections/outlet"), "a menu item outlet has no reference output")
        for ac in el.findall("connections/action"):
            t = ac.get("target")
            if t == fr: acts.append((ac.get("selector"), o, None))  # First Responder: no destination
            elif t in ids: acts.append((ac.get("selector"), o, ids[t]))
            # an action to an id that is not in the document is dropped, as ibtool drops it (CollectionMenu)
    # ibtool orders these differently between runs (macos618: AppDelegate and AppVisible are one shape in two orders): document order here, or the reference's when it is known
    want = story.menu_order or []
    for sel, o, dst in sorted(acts, key=lambda a: want.index(a[0]) if a[0] in want else len(want)): conns.append(control_conn(b, o, dst, sel))
    parents[:] = [rootobj if p == "root" else p for p in parents]
    return finish(b, rootobj, [], conns, keys, parents)


# ---- Info.plist bytes (10.INIX-746, mo-hmukin) ---------------------------------------------------------------------------------
class InfoPlist(dict):
    """The Info.plist of a compiled macOS storyboard: equal to a plain dict, and xib2nib.write_storyboardc writes it with binary(), ibtool's own bytes."""
    shared = frozenset()  # storyboard identifiers, each one string object in ibtool's file
    # An order that gives both layouts ibtool writes, with and without NSViewControllerIdentifiersToUUIDs (macos618/AppOnly); every order that does gives the same bytes.
    TOP = ("NSStoryboardMainMenu", "NSViewControllerIdentifiersToUUIDs", "NSStoryboardDesignatedEntryPointIdentifier", "NSStoryboardVersion", "NSViewControllerIdentifiersToNibNames")

    def binary(self):
        """Core Foundation's layout (cfplist.py). A string is one object only where ibtool uses one string object twice: the "MainMenu" of NSStoryboardMainMenu, the
        nib-name key "MainMenu" and an entry point of "MainMenu"; and a storyboard identifier as nib-name key, entry point and UUID key (never as the nib-name value).
        Generated names (NSWindowController-<id>) are new objects each time. The controllers are in the order of cfplist.walk, "MainMenu" after them."""
        one = {i: cfplist.Own(i) for i in {*self.shared, "MainMenu"}}
        key = lambda s: one.get(s) or cfplist.Own(s)
        val = lambda k, v: cfplist.Dict([(key(i), cfplist.Own(x)) for i, x in v.items()], True) if isinstance(v, dict) else key(v) if isinstance(v, str) else v
        return cfplist.write(cfplist.Dict([(k, val(k, self[k])) for k in sorted(self, key=lambda k: self.TOP.index(k) if k in self.TOP else len(self.TOP))], True))


# the element kinds of the converter's Main.storyboard (10.INIX-746): the only ones whose strings were seen in a Base.lproj record
LOCALIZABLE_TAGS = {"document", "dependencies", "plugIn", "capability", "scenes", "scene", "objects", "application", "menu", "items", "menuItem", "modifierMask", "connections",
                    "action", "outlet", "customObject", "point", "windowController", "window", "windowStyleMask", "windowCollectionBehavior", "rect", "segue", "viewController",
                    "view", "autoresizingMask", "subviews", "wkWebView", "wkWebViewConfiguration", "audiovisualMediaTypes", "wkPreferences"}


class Storyboard:
    view_order, perform_order, menu_order, late = {}, {}, None, False
    target, localizable = None, False

    def __init__(self, xml_text):
        self.root = ET.fromstring(xml_text)
        self.table_cold = False
        need(self.root.get("type") == "com.apple.InterfaceBuilder3.Cocoa.Storyboard.XIB", "only macOS storyboards are supported")
        for fe in self.root.iter("font"):  # ibtool 26.0 and 27.0 fail on this one ("font name is required", macos626/FUserFixed)
            need(fe.get("metaFont") != "userFixedPitch" or fe.get("name"), "the userFixedPitch meta font without a name does not compile in ibtool (font name is required)")
        self.ctrls = {}
        # 4.INIX-618: an application scene becomes MainMenu.nib; a show segue on a control makes its destination reachable and adds a segue template.
        self.app_scene = next((sc for sc in self.root.findall("scenes/scene") if sc.find("objects/application") is not None), None)
        need(len(self.root.findall("scenes/scene/objects/application")) <= 1, "two application scenes")
        for sg in self.root.iter("segue"):
            need(sg.get("kind") == "show" and sg.get("relationship") is None and set(sg.attrib) <= {"destination", "kind", "id"} or sg.get("kind") == "relationship" and sg.get("relationship") == "window.shadowedContentViewController",
                 "macOS segues other than a show segue without an identifier and a window's content relationship are not compiled on Linux")
        for scene in self.root.findall("scenes/scene"):
            for c in scene.findall("objects/*"):
                if c.tag.endswith("Controller"):
                    self.ctrls[c.get("id")] = c
        for e in self.root.iter("button"): e.attrib.pop("userLabel", None)  # Interface Builder's own label (CollectionMenu): nothing of it reaches the nib
        self.warnings = []

    def reachable(self):
        """Controllers ibtool writes: the entry point and those with a storyboard identifier (others only warn)."""
        out, seen = [], set()
        roots = [cid for cid, c in self.ctrls.items() if cid == self.root.get("initialViewController") or c.get("storyboardIdentifier")]
        queue = list(roots)
        while queue:  # 4.INIX-618: show segues reach their destinations
            cid = queue.pop(0)
            if cid in seen: continue
            seen.add(cid)
            c = self.ctrls.get(cid)
            need(c is not None, f"segue destination {cid} is not a controller")
            body = self.content_vc(c) if c.tag == "windowController" else c
            queue += [sg.get("destination") for sg in body.iter("segue") if sg.get("kind") == "show"]
        for cid, c in self.ctrls.items():
            if cid in seen:
                need(c.tag in ("viewController", "windowController"), f"<{c.tag}> nib shape was not observed")
                out.append(c)
            else:
                self.warnings.append(f"{cid}: unreachable controller, no nib written")
        contents = {self.content_vc(c).get("id") for c in out if c.tag == "windowController"}
        need(not contents & {sg.get("destination") for sg in self.root.iter("segue") if sg.get("kind") == "show"}, "a show segue to a window's content controller was not measured")
        return [c for c in out if c.get("id") not in contents or c.tag == "windowController" or c.get("storyboardIdentifier")]

    def outlets(self, c):
        """Outlets whose destination is in the controller's view; ibtool drops the others (TableViewS01..S18 name an id that is not there)."""
        ids = {e.get("id") for e in c.find("*[@key='view']").iter()}
        return [o for o in c.findall("connections/outlet") if o.get("destination") in ids]

    def uses_controller(self, c):
        """Outlets, or actions and outlets in the view that target the controller (KeyTable01: no outlet, one action, and ibtool still fills the table)."""
        return bool(self.outlets(c)) or any(a.get("target") == c.get("id") or a.get("destination") == c.get("id") for v in [c.find("*[@key='view']")] for a in list(v.iter("action")) + list(v.iter("outlet")))

    def show_segues(self, c):
        """(the control's id, destination controller) of each show segue in the view, in document order."""
        return [(el.get("id"), sg.get("destination")) for el in c.find("*[@key='view']").iter() for sg in el.findall("connections/segue") if sg.get("kind") == "show"]

    def external_table(self, b, c, sw, templates):
        """The controller and its segue templates, as the view nib's placeholders name them."""
        objs = ([sw] if self.uses_controller(c) else []) + templates
        cls = "NSMutableDictionary" if self.late else "NSDictionary"  # 4.INIX-623: mutable from macOS 15.0
        if not objs: return b.empty(cls)
        return b.arr([x for i, o in enumerate(objs, 1) for x in (b.s(f"UpstreamPlaceholder-{i}"), o)], cls)

    def controller_object(self, b, c, sw, uid, templates, tail):
        """The view controller of a nib: a class swapper for a custom class or when the view uses the controller (KeyTable02) of a controller that no show segue opens, otherwise a plain NSViewController (macos618/Show*)."""
        cust = c.get("customClass")
        body = [f("NSNibName", "object", b.s(self.view_nib_name(c)))] + ([f("NSStoryboardSegueTemplates", "object", b.arr(templates, "NSArray"))] if templates else []) + [
            f("NSExternalObjectsTableForViewLoading", "object", self.external_table(b, c, sw, templates)), f("showSeguePresentationStyle", "int8", 0),
            f("uniqueIdentifierForStoryboardCompilation", "object", b.s(uid))]
        shown = c.get("id") in {sg.get("destination") for sg in self.root.iter("segue") if sg.get("kind") == "show"}
        if cust or self.uses_controller(c) and not shown:  # ShowOutletPlain: a show destination without a class is plain even when its view uses it
            sw.cls = "NSClassSwapper"
            sw.fields = [f("NSClassName", "object", b.s(mangled(cust, c.get("customModule")) if cust else NSVIEW)), f("NSOriginalClassName", "object", b.s(NSVIEW))] + body + tail
        else:
            sw.cls = NSVIEW
            sw.fields = body

    def templates(self, b, c, uids):
        out = []
        for _, dest in self.show_segues(c):
            d = self.ctrls[dest]
            out.append(O("NSStoryboardShowSegueTemplate", f("NSTrigger", "object", b.s("IBSegueTriggerAction")), f("NSDestinationControllerIdentifier", "object", b.s(self.nib_name(d))),
                         f("NSUniqueControllerIdentifier", "object", b.s(uids[self.nib_name(d)]))))
        return out

    def nib_name(self, c):
        if c.tag == "windowController":  # the storyboard identifier names the nib when there is one (Controls.storyboard)
            return c.get("storyboardIdentifier") or f"NSWindowController-{c.get('id')}"
        return f"NSViewController-{c.get('id')}"

    def content_vc(self, wc):
        sg = wc.find("connections/segue[@relationship='window.shadowedContentViewController']")
        need(sg is not None, "a window controller needs a content view controller")
        return self.ctrls[sg.get("destination")]

    def window_controller_nib(self, wc, uid, vc_uid=None, swapper_last=False, uids=None, order=None):
        b = Builder()
        vc = self.content_vc(wc)
        rootobj = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject")))
        win = wc.find("window[@key='window']")
        tpl, view = window_template(b, win, False, self.late, self.localizable)
        # 10.INIX-746 (one sample, 26.5): showSeguePresentationStyle="single" is style 1 and adds the destination options (the controller's identifier as the single instance)
        style = wc.get("showSeguePresentationStyle")
        need(style in (None, "single") and (style is None or self.target == TARGET_746), "only showSeguePresentationStyle=\"single\" at deployment target 26.5 was measured")
        sw = O("NSClassSwapper")
        tmpl = self.templates(b, vc, uids or {})
        self.controller_object(b, vc, sw, vc_uid or str(uuid.uuid4()).upper(), tmpl, [])
        ctl = O("NSWindowController", f("IBWindowTemplate", "object", tpl), f("IBWindowTemplateContentViewController", "object", sw),
                *([f("explicitStoryboardIdentifier", "object", b.s(wc.get("storyboardIdentifier")))] if wc.get("storyboardIdentifier") else []),
                f("showSeguePresentationStyle", "int8", 1 if style else 0), f("uniqueIdentifierForStoryboardCompilation", "object", b.s(uid)),
                *([f("NSStoryboardSegueDestinationOptions", "object", b.arr([b.s("NSSingleInstancePresentationIdentifier"), b.s(uid)], "NSDictionary"))] if style else []))
        ph1 = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("NSStoryboardPlaceholder")))
        ph2 = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("NSStoryboardPlaceholder")))
        udra = O("NSIBUserDefinedRuntimeAttributesConnector", f("NSObject", "object", tpl), f("NSValues", "object", b.arr([sw], "NSArray")),
                 f("NSKeyPaths", "object", b.arr([b.s("contentViewController")], "NSArray")))
        parts = {"vc.storyboard": lambda: outlet_conn(b, sw, ph1, "storyboard"), "wc.storyboard": lambda: outlet_conn(b, ctl, ph2, "storyboard"), "wc.window": lambda: outlet_conn(b, ctl, tpl, "window")}
        names = ["wc.storyboard", "wc.window", "vc.storyboard"] if swapper_last else ["vc.storyboard", "wc.storyboard", "wc.window"]
        for i, t in enumerate(tmpl):
            parts[f"t{i}.controller"] = lambda t=t: outlet_conn(b, t, sw, "controller")
            parts[f"t{i}.storyboard"] = lambda t=t: outlet_conn(b, t, ph1, "storyboard")
            names += [f"t{i}.controller", f"t{i}.storyboard"]
        for oc in win.findall("connections/outlet"):
            need(oc.get("destination") == wc.get("id") and oc.get("property") == "delegate", "only the window's delegate outlet to its controller was measured")
            parts["win.delegate"] = lambda: outlet_conn(b, tpl, ctl, "delegate")
            names.append("win.delegate")
        # ibtool orders these connections differently between runs (NSSet order; TableViewS01..S18, CollectionMenu, ShowTwo): `order`, read from a reference, reproduces one run
        names = order if order and sorted(order) == sorted(names) else names
        conns = [outlet_conn(b, rootobj, ctl, "sceneController")] + [parts[k]() for k in names] + [udra]
        return finish(b, rootobj, [], conns, [ph1, ctl, tpl, view, sw] + (tmpl if self.late else tmpl[::-1]) + [self.common(b), ph2],  # 4.INIX-623: in order from macOS 15.0
                      [rootobj, rootobj, ctl, tpl, tpl] + [sw] * len(tmpl) + [rootobj, rootobj])

    def view_nib_name(self, c):
        return c.get("id") + "-view-" + c.find("*[@key='view']").get("id")

    def common(self, b):
        app = O("NSCustomObject", f("NSClassName", "object", b.s("NSApplication")))
        return app

    def controller_nib(self, c, uid, uids=None):
        b = Builder()
        rootobj = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject")))
        sw = O("NSClassSwapper")
        tmpl = self.templates(b, c, uids or {})
        need(not tmpl, "a show segue in a controller that is itself shown has no reference output")
        shown = {sg.get("destination") for sg in self.root.iter("segue") if sg.get("kind") == "show"}  # a show destination has no such field (CollectionMenu)
        self.controller_object(b, c, sw, uid, tmpl, [] if c.get("id") in shown else [f("connectionsRequireClassSwapperForStoryboardCompilation", "false")])
        ph = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("NSStoryboardPlaceholder")))
        conns = [outlet_conn(b, rootobj, sw, "sceneController"), outlet_conn(b, sw, ph, "storyboard")]
        app = self.common(b)
        return finish(b, rootobj, [], conns, [sw, app, ph], [rootobj, rootobj, rootobj])

    def view_nib(self, c):
        v = c.find("*[@key='view']")
        solved = solve_frames(v, self.late)
        if v.find("subviews/scrollView") is not None and not solved:
            return table_nib(self, c)
        b = Builder()
        rootobj = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject")))
        phs = {}

        def ph(i):
            if i not in phs: phs[i] = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s(f"UpstreamPlaceholder-{i}")))
            return phs[i]
        first = 1 if self.uses_controller(c) else 0  # the placeholders number the controller (when something uses it), then the segue templates
        ctx = MacCtx(b, v, [], ph(1)); ctx.late = self.late; ctx.target = self.target
        plans = ctx.plan()
        ov = build_view(b, ctx, v, plans)
        conns = [outlet_conn(b, rootobj, ov, "view")]
        outs = [(oc.get("property"), ph(1), ctx.ids[oc.get("destination")]) for oc in sorted(self.outlets(c), key=lambda o: o.get("property"))]  # KeyTable03: ibtool writes runButton before statusField
        for el in ctx.views:
            for src, oc in getattr(ctx.ids[el.get("id")], "outlets_inside", []):
                need(oc.get("destination") == c.get("id"), "an outlet inside a collection view must name the view controller")
                outs.append((oc.get("property"), src, ph(1)))
        want = self.view_order.get(c.get("id"), [])  # the order of an outlet inside the view against the controller's differs between ibtool runs (CollectionMenu on Xcode 26 and 27)
        for label, src, dst in sorted(outs, key=lambda x: want.index(x[0]) if x[0] in want else len(want)):
            conns.append(outlet_conn(b, src, dst, label))
        known = {e.get("id") for e in self.root.iter()}
        trig, performs = 0, []
        for el in ctx.views:
            o = ctx.ids[el.get("id")]
            for ac in el.findall("connections/action"):
                if ac.get("target") not in known: continue  # an action to an id that is not in the document is dropped (CollectionMenu)
                need(ac.get("target") == c.get("id"), "an action must target the view controller")
                conns.append(control_conn(b, o, ph(1), ac.get("selector")))
            for sg in el.findall("connections/segue"):
                trig += 1
                performs.append((first + trig, o))
        # ibtool writes the perform: connectors in either order between runs (CollectionMenu at 11.0 on Xcode 27.0, and at 14.0): placeholder order, or the reference's
        want = self.perform_order.get(c.get("id"), [])
        for i, o in sorted(performs, key=lambda x: want.index(x[0]) if x[0] in want else len(want) + x[0]):
            conns.append(control_conn(b, o, ph(i), "perform:"))
        keys, parents = [ov], [rootobj]
        need(all(el in list(v.find("subviews")) for el in ctx.views[1:]), "only direct subviews of the root view are supported")
        for el in ctx.views[1:]:
            o = ctx.ids[el.get("id")]
            keys.append(o); parents.append(ov)
            names = [k for k, _, _ in o.fields]
            if "NSCell" in names:
                cell = o.fields[names.index("NSCell")][2]
                keys.append(cell); parents.append(o)
            for x, par in getattr(o, "extra_keys", []) + getattr(o, "scroll_keys", []):  # a pop-up's menu and items follow its cell; a scroll view's inside follows it
                keys.append(x); parents.append(par)
        cons = [r["obj"] for r in plans.get(v.get("id"), [])]
        keys += cons; parents += [ov] * len(cons)
        keys += [self.common(b)]; parents += [rootobj]
        for i in sorted(phs):
            if i == 1 and not (self.uses_controller(c) or trig): continue
            keys.append(phs[i]); parents.append(rootobj)
        return finish(b, rootobj, [], conns, keys, parents)

    def compile(self, uuids=None, swapper_last=False):
        uuids = uuids or {}
        swapper_last = swapper_last or bool(uuids.get("swapper_last"))
        mdt = uuids.get("minimum_target")
        # 4.INIX-623 (macos623-*: 14.0, 15.0, 15.4, 15.6, 16.0, 20.0, 25.0, 25.9, 26.0, 26.1, 27.0 on Xcode 26.0 and 27.0): 11.0 to 14.0 write one set of nibs and 15.0 to 27.0 another.
        # From 15.0 a submenu's item has no NSAllowedForLimitedAppMode, a window template carries the full-screen size limits and the external object tables are mutable.
        ver = tuple(int(x) for x in mdt.split(".")) if mdt else None
        self.late = ver is not None and ver >= (15,)
        self.target = mdt
        # 10.INIX-746 (one sample, 26.5): a storyboard in Base.lproj keeps menu, menu item and window titles localisable. The record has no document outside Base.lproj for the
        # same content, so the stand-in passes this for a Base.lproj path only (ibtool.py). Only the elements of the sample are accepted then: other kinds carry strings.
        self.localizable = bool(uuids.get("localizable"))
        if self.localizable:
            need(mdt == TARGET_746, f"a Base.lproj storyboard was measured at deployment target {TARGET_746} only")
            odd = sorted({e.tag for e in self.root.iter()} - LOCALIZABLE_TAGS)
            need(not odd, f"a Base.lproj storyboard with {', '.join('<' + t + '>' for t in odd)} has no reference output (only the converter's menu, window and web view)")
        self.menu_order = uuids.get("menu_order")
        self.view_order = uuids.get("view_order", {})
        self.perform_order = uuids.get("perform_order", {})
        self.table_cold = bool(uuids.get("table_cold"))  # ibtool's first table view in a process is laid out differently (tiling.py); the caller says which
        out, plist_names, plist_uuids = {}, {}, {}
        made = lambda name: str(uuid.uuid4()).upper()  # random per run, as ibtool's
        for e in self.root.iter():  # a class in the target's module: --module names it when the document does not (the Alamofire watch document does the same)
            if e.get("customModuleProvider") == "target" and not e.get("customModule"):
                need(uuids.get("module"), "customModuleProvider without --module has no module for the class")
                e.set("customModule", uuids.get("module"))
        chosen = self.reachable()
        entry = self.root.get("initialViewController"); by_id = {c.get("id"): c for c in chosen}
        order = cfplist.walk([i for i in [entry, *(i for i, c in self.ctrls.items() if c.get("storyboardIdentifier"))] if i in self.ctrls],
                             lambda i: [s.get("destination") for s in self.ctrls[i].iter("segue") if s.get("destination") in self.ctrls])
        assert set(order) >= set(by_id), "a written controller that the walk from the entry point does not reach"
        for c in (by_id[i] for i in order if i in by_id):  # the insertion order of the two identifier dictionaries in Info.plist
            plist_uuids[self.nib_name(c)] = uuids.get(c.get("id")) or uuids.get(self.nib_name(c)) or made(self.nib_name(c)); plist_names[self.nib_name(c)] = self.nib_name(c)
        for c in chosen:
            uid = plist_uuids[self.nib_name(c)]
            if c.tag == "windowController":
                vc = self.content_vc(c)
                out[self.nib_name(c) + ".nib"] = self.window_controller_nib(c, uid, uuids.get("vc:" + vc.get("id")) or made("vc:" + vc.get("id")), swapper_last, plist_uuids, uuids.get("wc_order"))[0]
                out[self.view_nib_name(vc) + ".nib"] = self.view_nib(vc)[0]
            else:
                out[self.nib_name(c) + ".nib"] = self.controller_nib(c, uid, plist_uuids)[0]
                out[self.view_nib_name(c) + ".nib"] = self.view_nib(c)[0]
        if self.app_scene is not None:
            out["MainMenu.nib"] = app_nib(self, self.app_scene)[0]
            plist_names["MainMenu"] = "MainMenu"
        app_id = self.app_scene.find("objects/application").get("id") if self.app_scene is not None else None
        out["Info.plist"] = InfoPlist({"NSStoryboardMainMenu": "MainMenu", "NSViewControllerIdentifiersToNibNames": plist_names,
                             "NSStoryboardDesignatedEntryPointIdentifier": "MainMenu" if entry == app_id and app_id else self.nib_name(self.ctrls[entry]), "NSStoryboardVersion": 1})
        if plist_uuids: out["Info.plist"]["NSViewControllerIdentifiersToUUIDs"] = plist_uuids
        out["Info.plist"].shared = frozenset(self.nib_name(c) for c in chosen if c.get("storyboardIdentifier") and self.nib_name(c) == c.get("storyboardIdentifier"))
        return out


def compile_storyboard(xml_text, uuids=None, swapper_last=False):
    return Storyboard(xml_text).compile(uuids, swapper_last)
