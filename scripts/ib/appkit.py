#!/usr/bin/env python3
"""AppKit XIBs as ibtool 27.0 writes them (mo-hmukin): a general encoder, where macnib.py knows single measured shapes.

Every rule here was measured with ibtool 27.0, one attribute at a time. A document that uses anything else is refused with a ValueError that names it.
The nib is one NSIBObjectData: the owner, the windows to show, the connections, then the table of all objects with their parents and the table of their numbers.
"""
import base64, functools, math, struct
import xml.etree.ElementTree as ET
from types import SimpleNamespace
from xib2nib import _X, ATTR, Builder, O, f, ival, need, order_key
import akcolor, aktile, ib_blobs, nibarchive
nibarchive._PARENT.setdefault("NSNibAuxiliaryActionConnector", "NSNibConnector")  # ibtool lists the class of a connector with a trigger with its parent

ATTR = {**ATTR, "baseline": 11, "firstBaseline": 12}

# One total order of keys holds for every view class, and one for every cell class (measured over 1,500 nibs).
VIEW = {k: i for i, k in enumerate("""NSClassName_ NSOriginalClassName NSNextResponder NSNibTouchBar NSvFlags NSSubviews NSDragTypes NSFrame NSFrameSize NSBehavior NSBounds NSSuperview NSWindow NSViewAlphaValue NSNextKeyView
NSViewIsLayerTreeHost NSViewShadow NSViewBackgroundFilters NSViewAnimations NSViewWantsBestResolutionOpenGLSurface NSContentWidth NSReuseIdentifierKey NSAppearance NSDoNotTranslateAutoresizingMask NSUserInterfaceLayoutDirection NSViewConstraints NSHuggingPriority
NSAntiCompressionPriority NSGestureRecognizers NSContentHeight NSViewClipsToBoundsKeyName NSViewLayoutGuides IBNSSafeAreaLayoutGuide IBNSLayoutMarginsGuide IBNSClipsToBounds NSStackViewOrientation NSTag NSEnabled
NSStackViewSecondaryAlignment NSCell NSCellIsDiscardable NSAllowsLogicalLayoutDirection NSControlAllowsExpansionToolTips NSControlAction NSStackViewAlignment NSControlTarget NSControlAutosetMaxLayoutWidth
NSStackViewVerticalClippingResistance NSStackViewHorizontalClippingResistance NSControlContents NSControlSize NSControlSize2 NSOffsets NSControlSizeExtraLarge NSControlContinuous NSStackViewVerticalHugging
NSControlRefusesFirstResponder NSTitleCell NSStackViewHorizontalHugging NSGrid_rowSpacing NSTextContainer NSVisualEffectViewBlendingMode NSControlUsesSingleLineMode NSStackViewSpacing NSStackViewHasEqualSpacing
NSTabViewItems NSGrid_columnSpacing NSStackViewContainerStackView NSControlTextAlignment configuration NSVisualEffectViewState NSSharedData NSAnimates NSStackViewdistribution NSSelectedTabViewItem NSControlLineBreakMode
NSGrid_xPlacement NSStackViewEdgeInsets.top allowsBackForwardNavigationGestures NSVisualEffectViewMaskImage NSDocView NSStackViewContainerViewToCustomAfterSpaceMap NSTVFlags NSControlWritingDirection
NSStackViewEdgeInsets.left NSFont NSIsVertical NSGrid_yPlacement NSBGColor customUserAgent NSControlSendActionMask NSHeaderView NSRuleEditorAlignmentGridWidth NSRuleEditorSliceHeight NSRuleEditorStringsFileName
NSRuleEditorFormattingDictionary NSRuleEditorEditable NSRuleEditorAllowsEmptyCompoundRows NSNumRows NSRuleEditorDisallowEmpty NSsFlags NSVScroller NSRuleEditorNestingMode NSNumCols NSRuleEditorRowTypeKeyPath NSHScroller
NSContentView NSCells NSBorderType NSRuleEditorSubrowsArrayKeyPath NSCellSize NSHeaderClipView NSCornerView NSTableColumns NSIntercellSpacingWidth NSIntercellSpacingHeight NSRuleEditorItemsKeyPath NSBoxType NSIntercellSpacing
NSRuleEditorValuesKeyPath NSRuleEditorBoundArrayKeyPath NSPreferredMaxLayoutWidth NSMatrixFlags NSStepperMinValue NSStackViewEdgeInsets.right NSTitlePosition NSScrollAmts NSVisualEffectViewMaterial NSDividerStyle NSpiFlags
NSMinValue NSRuleEditorRowClass NSTextFieldAlignmentRectInsetsVersion NSTextFieldLineBreakStrategyVersion NSMaxSize IBClassReference NSCellClass NSCursor NSGrid_alignment NSStackViewEdgeInsets.bottom
NSStackViewContainerVisibilityPriorities NSStepperMaxValue allowsLinkPreview NSRuleEditorSlicesHolder NSLineBreakStrategy NSTextContentType NSHasFullSizeContent NSMinMagnification NScvFlags NSProtoCell NSTransparent
NSFullyTransparent NSBorderWidth2 NSCornerRadius2 NSBorderColor2 NSRuleEditorDelegate NSStackViewBeginningContainer NSStackViewMiddleContainer IBVisualEffectViewExternalMaterial NSAllowsWritingTools NSStepperIncrement
NSSelectedRow NSEditable NSGrid_rows NSStackViewEndContainer allowsMagnification NSRuleEditorBoundArrayOwner NSFillColor2 NSMaxMagnification NSTableView NSButtonTintProminence NSMaxValue NSIsBordered NSClassName
NSSelectedCol NSSelectedCell NSBackgroundColor NSGridColor NSRowHeight NSAction NSTvFlags NSDelegate NSAllowTruncatedLabels NSTextFieldAllowsWritingToolsAffordance NSStackViewContainerNonDroppedViews NSStepperWraps
NSAutomaticallyAdjustsContentInsets NSRuleEditorSlices NSImageViewPlaceholderPrecedence NSStackViewDetachesHiddenViews NSContentInsetsName NSProgressIndicatorDoubleValue NSTextViewTextColor NSDrawsBackground
IBVisualEffectViewAppearanceType NSGrid_columns magnification IBNSBoxIsUsingDocumentContentView NSPredicateTemplates NSMagnification presentsCalendarOverlay NSColor IBNSShadowedSymbolConfiguration
NS.resolvesNaturalAlignmentWithBaseWritingDirection NSDataSource NSGridStyleMask NSAutosaveName NSArrangedSubviews NSTarget NSColumnAutoresizingStyle NSCollectionViewCore NSMinGridSize NSMaxGridSize NSMaxNumberOfGridRows NSMaxNumberOfGridColumns NSBackgroundColors NSSelectable NSAllowsMultipleSelection
NSDraggingSourceMaskForLocal NSDraggingSourceMaskForNonLocal
NSAllowsTypeSelect NSTableViewSelectionHighlightStyle NSTableViewStyle NSTableViewDraggingDestinationStyle NSHoldingPriorities NSDoesNotArrangeAllSubviews NSTableViewArchivedReusableViewsKey NSCurValue NSPercent
NSStepperAutorepeat NSStackViewHasFlatViewHierarchy NSTokenFieldVersion NSTableViewGroupRowStyle NSOutlineViewAutoresizesOutlineColumnKey NSOutlineViewIndentationPerLevelKey NSCellBackgroundColor NSTableViewUseARH
NSPredicateEditorPredicate NSTableViewRowSizeStyle NSOutineViewStronglyReferencesItems""".split())}
for _new, _old in (("NSAutorecalculatesCellSize", "NSCellBackgroundColor"), ("NSTableViewShouldFloatGroupRows", "NSTableViewArchivedReusableViewsKey"), ("NSOutlineViewIndentationMarkerFollowsCellKey", "NSOutlineViewIndentationPerLevelKey"), ("NSOutlineViewAutosaveExpandedItemsKey", "NSOutlineViewIndentationPerLevelKey"),
                   ("NSContentInsets", "NSMagnification"), ("NSScrollerInsets", "NSContentInsets"), ("NSTableViewUseARH", "NSTableViewGroupRowStyle"), ("NSTableViewRowSizeStyle", "NSTableViewUseARH")): VIEW[_new] = VIEW[_old] + 0.25
SCROLLER = {**VIEW, "NSTarget": VIEW["NSAction"] - 0.5}
CELL = {k: i for i, k in enumerate("""NSClassName NSOriginalClassName NSCellFlags NSCellFlags2 NSControlSize2 NSControlSizeExtraLarge NSContents NSAccessibilityOverriddenAttributes NSSupport NSRepresentedObject NSFormatter
NSPlaceholderString NSCellIdentifier NSControlView NSAction NSTarget NSTag NSButtonFlags NSButtonFlags2 NSAlign NSBezelStyle NSValue NSMinValue NSTimeInterval NSSegmentImages NSScale NSMaxValue NSAltIncValue
NSDatePickerElements NSDrawsBackground NSTextBezelStyle NSNormalImage NSAlternateImage NSAlternateContents NSKeyEquivalent NSMinDate NSSelectedSegment NSDatePickerType NSPeriodicDelay NSTrackingMode NSPathComponentCells
NSNumberOfTickMarks NSDatePickerMode NSStyle NSMaxDate NSSuppressStepper NSBackgroundColor NSSegmentStyleSeparated NSWarningValue NSPeriodicInterval NSTextColor NSPathStyle NSTickMarkPosition NSIncrement
NSAuxButtonType NSSegmentStyle NSAnimates NSNumberOfMajorTickMarks NSValueWraps NSIsNotBordered NSSelectedSegmentBezelTintColor NSCriticalValue NSAllowsTickMarkValuesOnly NSIndicatorStyle NSImageAnimation
NSContentTintColor NSMenuItem NSMenuItemRespectAlignment NSMenu NSSelectedIndex NSPullDown NSPreferredEdge NSLevelIndicatorPlaceholderVisibility NSURL NSAllowedInputLocales NSCharacterPickerEnabled
NSAutomaticTextCompletionDisabled NSVisibleItemCount NSSearchButtonCell NSHasVerticalScroller NSUsesDataSource NSCancelButtonCell NSCompletionDelay NSRecentsAutosaveName NSCompletes NSPopUpListData NSDataSource
NSMaximumRecents NSDelegate NSTokenStyle NSSendsWholeSearchString NSTableView NSAllowedTypes NSSearchFieldFlags NSUsesItemFromMenu NSAutorepeat NSButtonBordered NSSegmentDistribution NSVertical NS.representedObjects
NSAltersState NSDatePickerUseCurrentDateDuringDecoding NSSliderTrackFillColor NSSliderType NSBezelTintColor NSIsSpringLoaded NSAutomaticTextCompletionStored NSArrowPosition""".split())}

SLIDER = {**CELL, "NSMaxValue": CELL["NSValue"] - 0.2, "NSMinValue": CELL["NSValue"] - 0.1}

ALIGN = {"left": 0, "center": 1, "right": 2, "justified": 3, "natural": 4}  # NSTextAlignment, as a control has it
ALIGN_CELL = {0: 0, 1: 2, 2: 1, 3: 3, 4: 4}  # and as the cell's flags do (<< 26)
BREAK = {"wordWrapping": 0, "charWrapping": 1, "clipping": 2, "truncatingHead": 3, "truncatingTail": 4, "truncatingMiddle": 5}
SIZE = {"regular": 0, "small": 1, "mini": 2, "large": 3, "extraLarge": 0}
YES, NO = "false", "true"  # the archive's type 5 is YES, type 4 NO (nibarchive names them the other way round)


def yn(key, on): return f(key, YES if on else NO)


def drawn(a, o, a1, a2, constant):
    """The order of constraints that are alike, by the line that Interface Builder draws, longest first, then by its place, largest first. a, o: the alignment rectangles of the item and of the other one, from the top left corner.
    The same edge on both sides and no constant: a line along that edge past both of them. Else the line across the gap between the two edges."""
    flat = a1 in _X or a1 == 7; lo, size = (0, 2) if flat else (1, 3); across, extent = (1, 3) if flat else (0, 2)
    kind = lambda x: 0 if x in (9, 10, 19, 20) else 1 if x in (2, 4, 6, 14, 16, 18) else 2 if x in (11, 12) else 3 if x in (7, 8) else 4
    if constant == 0 and kind(a1) == kind(a2): low, high = min(a[across], o[across]), max(a[across] + a[extent], o[across] + o[extent]); return round(low - high, 4), round(-(low + high) / 2, 4)
    at = lambda r, x: r[lo] + (r[size] / 2 if kind(x) == 0 else r[size] if kind(x) == 1 or x == 11 else 0); s = o if o[extent] < a[extent] else a
    return round(-abs(at(a, a1) - at(o, a2)), 4), round(-(s[across] + s[extent] / 2), 4)


def n(x):
    x = float(x)
    return str(int(x)) if x == int(x) else "%.17g" % x


def size(w, h): return "{%s, %s}" % (n(w), n(h))


def frame(x, y, w, h): return "{{%s, %s}, {%s, %s}}" % (n(x), n(y), n(w), n(h))


def g10(x): return "%.10g" % x


def i32(v): return v - (1 << 32) if v & 1 << 31 else v  # a flag word with its top bit set is a negative number


def f32(x): return struct.unpack("<f", struct.pack("<f", x))[0]


def linear(x):
    """An sRGB component as light, from a 32-bit number."""
    x = f32(x)
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


def mangled(cls, mod):
    """The runtime name of a Swift class of a module."""
    return cls if not mod or cls.startswith("_Tt") else "_TtC%d%s%d%s" % (len(mod), mod, len(cls), cls)


def text_of(e):
    """The text of a <string>, which may be in base 64."""
    t = e.text or ""
    if e.get("base64-UTF8") == "YES": t = "".join(t.split()); t = t[:-1] if len(t) % 4 == 1 else t; return base64.b64decode(t + "=" * (-len(t) % 4)).decode()
    return t


class Local(str):
    """A text that a translator can change. key: its name in a .strings file. A document in Base.lproj keeps both (Nib.s)."""
    def __new__(cls, t, key): o = str.__new__(cls, t); o.key = key; return o


LOCAL = {"title", "alternateTitle", "placeholderString", "label", "paletteLabel"}


class Read:
    """An element of the document. It notes what the encoder asked for; done() refuses the rest, so that nothing in a document is dropped without a word."""
    EDITOR = {"id", "key", "userLabel", "fixedFrame", "misplaced", "ambiguous", "verifyAmbiguity", "customClass", "customModule", "customModuleProvider", "sceneMemberID", "placeholderIntrinsicWidth",
              "placeholderIntrinsicHeight", "translatesAutoresizingMaskIntoConstraints", "identifier", "toolTip", "doc-width", "propertyAccessControl"}
    OTHER = {"connections", "constraints", "userDefinedRuntimeAttributes", "accessibility", "subviews", "userGuides"}  # other passes read these
    NOTE = {("point", "canvasLocation"), ("attributedString", "userComments"), ("string", "toolTip")}

    def __init__(self, e, owner=None): self.e, self.seen, self.kids, self.owner = e, set(self.EDITOR), set(self.NOTE), owner

    def get(self, name, default=None): self.seen.add(name); return self.e.get(name, default)

    def pick(self, name, table, default):
        v = self.get(name)
        need(v is None or v in table, f"unsupported {name}={v} on <{self.e.tag}>")
        return default if v is None else table[v]

    def yes(self, name, default=False): return self.pick(name, {"YES": True, "NO": False}, default)

    def num(self, name, default=None): v = self.get(name); return default if v is None else float(v)

    def int(self, name, default=0): return int(self.get(name, default))

    def kid(self, key, *tags):
        k = next((c for c in self.e if c.get("key") == key and (not tags or c.tag in tags)), None)
        if k is not None: self.kids.add((k.tag, key))
        return k

    def list(self, tag): self.kids.add((tag, None)); return list(self.e.findall(tag + "/*"))

    def text(self, name, default=None):
        """An attribute, or the <string> child that takes its place when the text has a line break or a control character."""
        s = self.kid(name, "string"); v = self.get(name); t = text_of(s) if s is not None else v
        return default if t is None else Local(t, f"{self.e.get('id')}.{name}") if name in LOCAL and self.e.get("id") else t

    def done(self):
        extra = sorted(set(self.e.attrib) - self.seen)
        need(not extra, f"unsupported attribute {', '.join(extra)} on <{self.e.tag}>")
        rest = sorted({f"<{c.tag}{' key=' + c.get('key') if c.get('key') else ''}>" for c in self.e if c.tag not in self.OTHER and (c.tag, c.get("key")) not in self.kids})
        need(not rest, f"unsupported {', '.join(rest)} in <{self.e.tag}>")


def hash_name(o): return o.cls


class Nib:
    """One XIB on its way to a nib."""

    def __init__(self, root, module=None, target="14.0", base=False):
        """base: the document is in a folder Base.lproj, so its texts keep their keys."""
        self.base, self.b, self.doc, self.module, self.target = base, Builder(), root, module, tuple(int(x) for x in target.split("."))
        self.direct = root.get("customObjectInstantitationMethod") == "direct"
        self.objects = root.find("objects"); need(self.objects is not None, "a document without objects")
        self.el = {e.get("id"): e for e in self.objects.iter() if e.get("id")}
        self.ids, self.table, self.windows, self.shared, self.helps, self.runtime, self.stacks = {}, [], [], {}, [], [], []
        self.images = {(i.get("catalog"), i.get("name")): (float(i.get("width", 32)), float(i.get("height", 32))) for i in root.findall("resources/image")}
        self.parent = {c: p for p in self.objects.iter() for c in p}
        self.refcfg = {}
        self.story, self.late, self.fresh = False, self.target >= (15,), self.target >= (15,)  # a storyboard: storyboard forms; late: a deployment target of macOS 15 or later (a storyboard window has no full-screen sizes before)
        self.root, self.scope, self.shift, self.reuse = None, None, 0.0, None  # scope: the reusable cell that this nib is for
        self.hpct = {}  # by clip view: the NSPercent of a hidden horizontal scroller
        self.off = set()  # the views of hidden grid rows and columns
        self.specs = {}  # the number formatters, read in advance
        self.inexact = set()  # what this module can only write nearly as ibtool does: compile_xib() refuses such a document
        self.scrolls, self.rows = {}, {}  # by clip view: what its scroll view knows; by table: the scroll amount of its row size
        self.known = None  # every id of a storyboard: a connection to another one is dropped
        self.env = None  # what the sizes of views depend on, for aligned()
        self.guides = {g.get("id") for g in root.iter("viewLayoutGuide")}
        self.tools = float(".".join((root.get("toolsVersion") or "0").split(".")[:2]))  # the Interface Builder that wrote the document
        self.held = {x for c in root.iter("constraint") for x in (c.get("firstItem"), c.get("secondItem")) if x}  # the views that a constraint names
        self.owned = {x.get("id") for x in root.iter() for c in x.findall("constraints/constraint") if not c.get("firstItem")}  # the views with a constraint of their own (no first item); in a storyboard that names the view too (sc-j)

    # ---- shared values ------------------------------------------------------------------------------------------------------------------
    def s(self, t):
        """A string object. A text that can be translated is one of its own in a document of Base.lproj, with its key and the text of the development language."""
        if not self.base or not isinstance(t, Local) or not t: return self.b.s(t)
        return O("NSLocalizableString", f("NS.bytes", "data", t.encode()), f("NSKey", "object", self.b.s(t.key)), f("NSDev", "object", self.b.s(str(t))))

    def share(self, *key, make):
        if key not in self.shared: self.shared[key] = make()
        return self.shared[key]

    def flag(self, on): return self.share("flag", bool(on), make=lambda: O("NSNumber", yn("NS.boolval", on)))

    def strings(self, *texts, cls="NSMutableSet"): return self.b.arr([self.s(x) for x in texts], cls)

    def arr(self, items, cls="NSArray"):
        """The empty NSArray is one object per nib, a mutable one never."""
        return self.b.empty() if not items and cls == "NSArray" else self.b.arr(items, cls)

    def space(self, ident):
        icc = {9: ib_blobs.GRAY_ICC, 7: getattr(ib_blobs, "SRGB_ICC", None)}[ident]; need(icc is not None, f"unknown colour space {ident}")
        return self.share("space", ident, make=lambda: O("NSColorSpace", f("NSID", "int8", ident), *([f("NSModel", "int8", 0)] if ident == 9 else []), f("NSICC", "object", O("NSData", f("NS.bytes", "data", icc)))))

    def grey(self, w, a=1.0, own=True):
        white = g10(f32(linear(w) ** f32(1 / 1.8))) + ("" if a == 1 else " " + g10(a))
        return self.share("grey", white, make=lambda: O("NSColor", f("NSColorSpace", "int8", 3), f("NSWhite", "data", white.encode() + b"\0"), f("NSCustomColorSpace", "object", self.space(9)),
                                                        f("NSComponents", "data", f"{g10(w)} {g10(a)}".encode()), f("NSLinearExposure", "data", b"1" if own else akcolor.exposure((w, a), "grey").encode())))

    def color(self, c):
        """<color>: a catalogue colour with its fallback, or a grey or RGB colour of its own."""
        kind = c.get("colorSpace"); name = c.get("name")
        need(c.find("*") is None, "a colour with content is not supported yet")
        if kind == "catalog":
            if c.get("catalog") == "System" and name == "clearColor": return self.grey(0.0, 0.0)  # no catalogue colour in a nib
            need(c.get("catalog") == "System" and name in SYSTEM, f"the catalogue colour {c.get('catalog')} {name} was not measured")
            return self.system(name)
        a = float(c.get("alpha", 1)); tail = "" if a == 1 else " " + g10(a)
        if kind in ("calibratedWhite", "deviceWhite"):
            t = g10(float(c.get("white"))) + tail
            if a == 1 and kind == "calibratedWhite" and len(repr(float(c.get("white"))).replace("0.", "", 1)) > 6: return O("NSColor", f("NSColorSpace", "int8", 3), f("NSWhite", "data", t.encode() + b"\0"))  # a colour with a long fraction is an object of its own for each use (AppKit shares the common ones)
            return self.share("white", kind, t, make=lambda: O("NSColor", f("NSColorSpace", "int8", 3 if kind == "calibratedWhite" else 4), f("NSWhite", "data", t.encode() + b"\0")))
        if kind in ("calibratedRGB", "deviceRGB"):
            t = " ".join(g10(float(c.get(k))) for k in ("red", "green", "blue")) + tail
            if a == 1 and kind == "calibratedRGB" and any(len(repr(float(c.get(k))).replace("0.", "", 1)) > 6 for k in ("red", "green", "blue")): return O("NSColor", f("NSColorSpace", "int8", 1), f("NSRGB", "data", t.encode() + b"\0"))
            return self.share("rgb", kind, t, make=lambda: O("NSColor", f("NSColorSpace", "int8", 1 if kind == "calibratedRGB" else 2), f("NSRGB", "data", t.encode() + b"\0")))
        own = c.get("customColorSpace")
        if kind == "custom" and own == "genericGamma22GrayColorSpace":
            need(float(c.get("white")) in (0.0, 1.0, 0.22997685185185185), f"the grey {c.get('white')} of the generic gamma 2.2 space was not measured: ibtool converts it by a rule that was not found")
            return self.grey(float(c.get("white")), a, own=False)
        if kind == "custom" and own in ("calibratedWhite", "calibratedRGB"):  # AppKit's old names for its own two spaces
            rgb = own == "calibratedRGB"; t = " ".join(g10(float(c.get(k))) for k in (("red", "green", "blue") if rgb else ("white",))) + tail
            return self.share("named", own, t, make=lambda: O("NSColor", f("NSColorSpace", "int8", 1 if rgb else 3), f("NSRGB" if rgb else "NSWhite", "data", t.encode() + b"\0"), f("NSCustomColorSpace", "object", self.share("space", own, make=lambda: O("NSColorSpace", f("NSID", "int8", 1 if rgb else 2))))))
        if kind is None and name and c.get("catalog") is None and c.get("key") is not None:
            named = next((n for n in self.doc.findall("resources/namedColor") if n.get("name") == name), None); need(named is not None and len(named) == 1, f"the named colour {name} has no colour in the document's resources")
            inner = named[0]; need(inner.get("customColorSpace") in ("sRGB", "genericGamma22GrayColorSpace"), f"the named colour {name} in the colour space {inner.get('customColorSpace')} was not measured")
            return self.share("named", name, make=lambda: O("NSColor", f("NSColorSpace", "int8", 6), f("NSCatalogName", "object", self.s("#$assets-mainBundleID")), f("NSColorName", "object", self.s(name)), f("NSColor", "object", self.color(inner))))
        if kind == "custom" and own == "sRGB":
            q = [float(c.get(k)) for k in ("red", "green", "blue")]; flat = len(set(q)) == 1 and q[0] in (0.0, 1.0)  # pure white and black are exact; the others depend on Apple's own power function
            known = SRGB_MEASURED.get(tuple(round(f32(x), 6) for x in q)); lin = [linear(x) for x in q]; out = []
            try: proven = q if flat else akcolor.generic_rgb(*q)
            except ValueError: proven = None
            if proven is None and known is None: self.inexact.add("an sRGB colour of its own")
            for row in SRGB:
                v = sum(m * x for m, x in zip(row, lin)); out.append(min(max(f32(max(v, 0.0) ** f32(1 / 1.8)) if v >= 2 ** -9 else 16 * v, 0.0), 1.0))
            out = proven or known or out
            return self.srgb(" ".join(x if isinstance(x, str) else g10(x) for x in out) + tail, " ".join(g10(x) for x in (*q, a)), akcolor.exposure((*q, a), "sRGB"))
        raise ValueError(f"unsupported colour space {kind} {c.get('customColorSpace') or ''}".rstrip())

    def system(self, name):
        fb = SYSTEM[name]
        return self.share("system", name, make=lambda: O("NSColor", f("NSColorSpace", "int8", 6), f("NSCatalogName", "object", self.s("System")), f("NSColorName", "object", self.s(name)),
                                                         f("NSColor", "object", self.system(fb) if isinstance(fb, str) else self.fallback(fb))))

    def fallback(self, w):
        return self.srgb(*w) if isinstance(w, tuple) else self.grey(w)

    def srgb(self, rgb, own, exposure):
        return self.share("srgb", own, make=lambda: O("NSColor", f("NSColorSpace", "int8", 1), f("NSRGB", "data", rgb.encode() + b"\0"), f("NSCustomColorSpace", "object", self.space(7)), f("NSComponents", "data", own.encode()), f("NSLinearExposure", "data", exposure.encode())))

    def font(self, e, control=True):
        """<font>: a system font by its use, a text style, or a font by name. control: the cell keeps "the size of the appearance"."""
        if e is None: return self.plain("Helvetica", 12.0, 16)
        a = dict(e.attrib); a.pop("key", None); a.pop("family", None); meta, z, name, style, app = (a.pop(k, None) for k in ("metaFont", "size", "name", "textStyle", "usesAppearanceFont")); need(not a, f"unsupported attribute {sorted(a)} on <font>")
        if style is not None:
            need(style in STYLES, f"the text style {style} was not measured"); return self.styled(*STYLES[style])
        if meta is not None:
            need(meta in META, f"the font {meta} was not measured"); nm, z0, flags = META[meta]; v = z0 if z is None else float(z)
            need(v is not None, f"ibtool writes a random size for the font {meta} without a size attribute")
            if meta == "titleBar": need(v == z0, "a title bar font with a size was not measured"); return self.styled("Headline", nm, v, flags)
            role = ROLE.get((nm, flags, v), flags)
            return self.plain(nm, v, role, fresh=meta in ("menuBar", "fixedUser") or role == flags and v != z0 and meta in ("message", "menu", "controlContent", "toolTip", "label", "palette"))
        if name is None and app == "YES":
            if not control: self.lone = getattr(self, "lone", 0) + 1; need(self.lone == 1, "two buttons with the font of the appearance were not measured"); return self.share("font of a button", make=lambda: O("NSFont", f("NSName", "object", self.s(_S)), f("NSSize", "double", 13.0), ival("NSfFlags", 1044)))
            return self.plain(_S, 13.0, 1044, appearance=True)
        need(name is not None and z is not None, "a font without a name or a size is not supported"); v = float(z)
        if name.startswith((".SFNS", "SFMono", "SFPro", ".AppleSystemUIFont")) and "Bold" not in name or name == "SFProDisplay-Semibold": return self.plain(_S, v, ROLE.get((_S, 1044, v), 1044))
        need(name in NAMED, f"the font {name} was not measured")
        if self.story and name.startswith("LucidaGrande"): need(v == 13, "Lucida Grande of another size than 13 in a storyboard was not measured"); return self.plain(_B, v, 2072) if name.endswith("Bold") else self.plain(_S, v, 1044)
        return self.plain(NAMED[name], v, 80 if name.endswith("Oblique") else 16)

    def plain(self, name, z, flags, fresh=False, appearance=False):
        make = lambda: O("NSFont", f("NSName", "object", self.s(name)), *([yn("NSFontUsesAppearanceFontSize", True)] if appearance else []), f("NSSize", "double", z), ival("NSfFlags", flags))
        return make() if fresh else self.share("font", name, z, flags, appearance, make=make)

    def styled(self, usage, name, z, flags=16):
        """The font of a text style, with the descriptor that names the style."""
        b = self.b
        return self.share("style", usage, flags, make=lambda: O("NSFont", f("NSName", "object", self.s(name)), f("NSSize", "double", z), ival("NSfFlags", flags), f("NSTextStyleDescriptor", "object", O("NSFontDescriptor",
            f("NSFontDescriptorAttributes", "object", self.dict(("NSCTFontSizeCategoryAttribute", b.num(3)), ("NSCTFontUIUsageAttribute", self.s("UICTFontTextStyle" + usage)), ("NSFontSizeAttribute", b.num(z)))),
            f("NSFontDescriptorOptions", "int64", 2147517444))), yn("NSHasWidth", False)))

    def cursor(self, spot, kind): return self.share("cursor", spot, kind, make=lambda: O("NSCursor", f("NSHotSpot", "object", self.s(spot)), f("NSCursorType", "int8", kind)))

    def dict(self, *pairs, cls="NSDictionary"): return self.b.arr([x for k, v in pairs for x in (self.s(k) if isinstance(k, str) else k, v)], cls)

    def image(self, name, catalog=None):
        """An image by name. ibtool knows the size of the system's images; for another one it takes the size from the document's list of resources."""
        if catalog and self.scope is not None and getattr(self, "board", self.story):  # in the nib of a table cell of a storyboard ibtool writes the real size of the image
            need(name in CELL_IMAGES, f"the system image {name} in the nib of a table cell was not measured"); w, h = CELL_IMAGES[name]; return self.share("image", catalog, name, make=lambda: O("NSCustomResource", f("NSClassName", "object", self.s("NSImage")), f("NSResourceName", "object", self.s(name)), f("IBNamespaceID", "object", self.s("system")),
                f("IBDesignSize", "object", O("NSValue", f("NS.special", "int8", 2), f("NS.sizeval", "object", self.s(size(w, h))))), f("IBDesignImageConfiguration", "nil")))
        need(catalog is not None or not any(len(r) for r in self.doc.findall("resources/image") if r.get("name") == name), f"the image {name}, which the document holds as data, is archived by ibtool as an image of its own")
        cfg = self.refcfg.get((catalog, name))
        need(catalog is not None or name in NAMED_IMAGES or (None, name) in self.images or not name.startswith("NS"), f"the system image {name} was not measured")
        known = NAMED_IMAGES.get(name) if catalog is None else None; w, h = known[1:] if known else (32.0, 32.0) if catalog == "system" else self.images.get((catalog, name), (32.0, 32.0))
        space = "system" if catalog == "system" or known and known[0] else catalog
        scale, mode = cfg or (None, None); sym = scale not in (None, -1, 0)
        return self.share("image", catalog, name, cfg, make=lambda: O("NSCustomResource", f("NSClassName", "object", self.s("NSImage")), f("NSResourceName", "object", self.s(name)),
            *([f("NSCatalogName", "object", self.s(catalog))] if catalog else []), *([f("NSImageIsTemplate", "object", self.b.num({1: 0, 2: 1}[mode]))] if mode else []),
            *([f("NSImageSymbolConfiguration", "object", O("NSImageSymbolConfiguration", f("NSPointSize", "double", 13.0), f("NSFontWeight", "double", 0.0), ival("NSSymbolScale", scale)))] if sym else []),
            f("IBNamespaceID", "object", self.s(space)) if space else f("IBNamespaceID", "nil"), f("IBDesignSize", "object", O("NSValue", f("NS.special", "int8", 2), f("NS.sizeval", "object", self.s(size(w, h))))),
            f("IBDesignImageConfiguration", "object", O("IBImageConfiguration", ival("IBSymbolScale", scale), ival("IBRenderingMode", mode or 0), f("IBVariableValue", "nil"), f("IBHierarchicalColors", "object", self.arr([])), f("IBLocale", "nil"))) if cfg else f("IBDesignImageConfiguration", "nil")))

    def class_ref(self, e, cls=None):
        """(runtime name, IBClassReference fields) of an element with a class of its own."""
        c = e.get("customClass"); prov = e.get("customModuleProvider"); mod = self.module if prov == "target" else e.get("customModule")
        need(prov in (None, "target", ""), f"unsupported customModuleProvider={prov}")
        o = lambda v: f("", "nil") if v is None else f("", "object", self.s(v))
        ref = O("IBClassReference", ("IBClassName", *o(c)[1:]), ("IBModuleName", *o(mod)[1:]), ("IBModuleProvider", *o(prov or None)[1:]))
        return mangled(c, mod), ref

    def above(self, e):
        """The tag of an element's owner, without the list that holds it."""
        p = self.parent[e]
        return self.parent[p].tag if p.tag == "subviews" else p.tag

    def nested(self, cell, ident, shift):
        """The nib of a table's reusable cell, which ibtool writes into the nib of the table: the cell and what is in it, as in a storyboard."""
        need(len({x.get("id") for x in cell.iter() if x.find("connections/binding") is not None}) < 3 and (cell.find(".//stackView") is None or len(cell.findall(".//binding")) < 2 and not cell.findall(".//outlet")), "the order of the bindings in the cell nib of a table with bindings of three or more views or a stack view, which ibtool does not write in a rule that was found")
        q = Nib(self.doc, self.module, ".".join(map(str, self.target)), self.base); q.inexact = self.inexact; q.refcfg = self.refcfg; q.story, q.late, q.fresh, q.scope, q.shift, q.reuse = True, self.late, self.fresh, cell, shift, ident; q.board = getattr(self, "board", self.story)  # board: the document is a storyboard
        q.root = O("NSCustomObject", f("NSClassName", "object", q.s("NSObject"))); q.ids["-2"] = q.root; q.view(cell); q.add(O("NSCustomObject", f("NSClassName", "object", q.s("NSApplication"))), None)
        return O("NSNib", f("NSNibFileData", "object", O("NSData", f("NS.bytes", "data", q.finish()))), yn("NSNibFileIsKeyed", True), yn("NSNibFileUseParentBundle", True), f("NSNibFileImages", "nil"), f("NSNibFileSounds", "nil"))

    def finish(self):
        """The bytes of the nib, when the object table is complete."""
        early, first, notes, bound = connections(self); b = self.b; keys = [o for o, _ in self.table]; conns = early + first + bound; oids = [self.root] + keys + first + bound; k = len(oids) - len(bound)
        nums = [b.num(i + 1 + (len(notes) if i >= k else 0)) for i in range(len(oids))]
        data = O("NSIBObjectData", f("NSRoot", "object", self.root), f("NSVisibleWindows", "object", self.arr(self.windows, "NSMutableSet")), f("NSConnections", "object", self.arr(conns, "NSMutableArray")), f("NSObjectsKeys", "object", self.arr(keys)),
                 f("NSObjectsValues", "object", self.arr([p for _, p in self.table])), f("NSOidsKeys", "object", self.arr(oids)), f("NSOidsValues", "object", self.arr(nums)), f("NSAccessibilityConnectors", "object", self.arr(notes, "NSMutableArray")),
                 f("NSAccessibilityOidsKeys", "object", self.arr(notes)), f("NSAccessibilityOidsValues", "object", self.arr([b.num(k + 1 + i) for i in range(len(notes))])))
        b.alloc(O("NSObject", f("IB.objectdata", "object", data), f("IB.systemFontUpdateVersion", "int8", 1)))
        return nibarchive.write(b.out())

    # ---- the object table ---------------------------------------------------------------------------------------------------------------
    def add(self, o, parent): self.table.append((o, parent or self.root)); return o

    def new(self, e, cls):
        o = self.ids.get(e.get("id"))
        if o is None:
            o = O(cls)
            if e.get("id"): self.ids[e.get("id")] = o
        o.cls = cls
        return o

    def ref(self, ident):
        """The object of an id, also one that is written later."""
        need(ident in self.el, f"a reference to the unknown object {ident}")
        if ident not in self.ids: self.ids[ident] = O("")
        return self.ids[ident]

    # ---- views --------------------------------------------------------------------------------------------------------------------------
    def view(self, e, sup=None, parent=None, held=None):
        """The object of a view element. sup: its superview's object; parent: its owner in the object table."""
        kind = KINDS.get(e.tag); need(kind is not None, f"unsupported element <{e.tag}>")
        cls, build = kind; r = Read(e); custom = e.get("customClass"); o = self.new(e, cls); self.add(o, parent if parent is not None else sup); fields = {}
        put = lambda *fs: fields.update({x[0]: x for x in fs})
        if e.tag == "customView" and not self.direct:
            o.cls = "NSCustomView"; name, ref = self.class_ref(e) if custom else ("NSView", None)
            put(f("NSClassName", "object", self.s(name)), *([f("IBClassReference", "object", ref)] if ref else []))
        elif e.tag == "customView" or custom:
            o.cls = "NSClassSwapper"; name = self.class_ref(e)[0] if custom else cls
            put(("NSClassName_", "object", self.s(name)), f("NSOriginalClassName", "object", self.s(cls)))
        put(f("NSNextResponder", "nil") if sup is None else f("NSNextResponder", "weak", sup), f("NSNibTouchBar", "nil"))
        fr = r.kid("frame", "rect"); need(fr is not None or e.tag == "scroller", f"a <{e.tag}> without a frame")
        x, y, w, h = spot(e)
        if self.scope is e: x += self.shift
        put(f("NSFrameSize", "object", self.s(size(w, h))) if x == y == 0 else f("NSFrame", "object", self.s(frame(x, y, w, h))))
        am = r.kid("autoresizingMask")
        if self.story and am is not None and e.get("translatesAutoresizingMaskIntoConstraints") == "NO" and e.get("id") in self.held | self.owned and e.tag in ("customView", "view"): am = None  # a view that constraints lay out has the default mask, whatever the document says (sc-j)
        flags = 12 if am is None else sum(b for k, b in (("flexibleMinX", 1), ("widthSizable", 2), ("flexibleMaxX", 4), ("flexibleMinY", 8), ("heightSizable", 16), ("flexibleMaxY", 32)) if am.get(k) == "YES")
        flags += 256 * r.yes("autoresizesSubviews", True)
        if r.yes("hidden") and not (e.tag == "scroller" and self.parent[e].get("autohidesScrollers") != "YES" and self.parent[e].get("hasHorizontalScroller" if e.get("horizontal") == "YES" else "hasVerticalScroller") != "NO" and self.parent[e].find(".//tableView[@headerView]") is not None): flags |= 1 << 31  # a scroller that stays shows itself whatever the document says
        ring = r.pick("focusRingType", {"default": 0, "none": 4096, "exterior": 8192}, 0)
        if e.find("*[@key='cell']") is None: flags |= ring
        if e.tag == "collectionView": flags &= ~16  # a collection view sets its height itself
        if flags and e.tag != "clipView": put(ival("NSvFlags", i32(flags)))  # a clip view writes its own
        if sup is not None: put(f("NSSuperview", "weak", sup))
        if r.yes("wantsLayer"): put(yn("NSViewIsLayerTreeHost", True))
        bf = e.find("backgroundFilters")
        if bf is not None: r.kids.add(("backgroundFilters", None)); put(f("NSViewBackgroundFilters", "object", background_filters(self, bf)))
        an = e.find("animations")
        if an is not None: need(bf is None, "animations with background filters were not measured"); r.kids.add(("animations", None)); len(an) and put(f("NSViewAnimations", "object", view_animations(self, an)))  # an empty list writes nothing, in every tools version (e4a)
        if e.tag in ("customView", "view") and e.get("appearanceType") and r.pick("appearanceType", LOOKS, 0): put(appearance(self, LOOKS[e.get("appearanceType")]))
        elif e.tag == "button": r.get("appearanceType")  # ibtool leaves it out (e5-b ap-btn)
        put(yn("NSViewWantsBestResolutionOpenGLSurface", True))
        name = self.reuse if self.scope is e else e.get("identifier")
        if name: put(f("NSReuseIdentifierKey", "object", self.s(name)))
        if r.int("tag"): put(ival("NSTag", r.int("tag")))
        root_size = self.story and e.get("key") == "view" and self.above(e) in ("objects", "viewController") and any(c.get("secondItem") is None and c.get("firstItem") is None and c.get("placeholder") != "YES" for c in e.findall("constraints/constraint"))  # a controller's view with a constraint of its own size (e4-a)
        if root_size or e.get("translatesAutoresizingMaskIntoConstraints") == "NO" and e not in self.off and (e.get("id") in self.held or self.story and e.get("id") in self.owned or e.tag == "gridView" or self.above(e) in ("stackView", "gridCell", "beginningViews", "middleViews", "endViews", "objects")): put(yn("NSDoNotTranslateAutoresizingMask", True))
        clip = r.yes("clipsToBounds")
        if clip or self.above(e) == "splitView": put(yn("NSViewClipsToBoundsKeyName", True))
        sa = e.find("viewLayoutGuide[@key='safeArea']")
        if sa is not None and not e.get("id"): sa = None  # (a view without an id cannot be named by a constraint)
        if sa is not None:
            need(not self.story, "a safe area guide in a storyboard was not measured"); need(sa.get("id") and set(sa.attrib) == {"key", "id"} and not len(sa), "unsupported content in <viewLayoutGuide>"); r.kids.add(("viewLayoutGuide", "safeArea")); mk = lambda cls, i, ident: O(cls, f("NSLayoutGuideIdentifier", "object", self.s(ident)), yn("NSShouldBeArchived", True), yn("NSLayoutGuideNegativeSize", True), yn("NSLayoutGuideLockedToOwningView", True), f("NSLayoutGuideSystemConstraints", "object", self.arr([], "NSMutableArray")))
            guides = [self.new(sa, "NSLayoutGuide"), O("NSLayoutGuide")]; guides[0].fields = mk("", 0, "NSViewSafeAreaLayoutGuide").fields; guides[1].fields = mk("", 0, "NSViewLayoutMarginsGuide").fields
            put(f("NSViewLayoutGuides", "object", self.arr(guides)), f("IBNSSafeAreaLayoutGuide", "object", O("IBNSViewAutolayoutGuide", f("IBNSLayoutGuideSystemType", "int8", 2))), f("IBNSLayoutMarginsGuide", "object", O("IBNSViewAutolayoutGuide", f("IBNSLayoutGuideSystemType", "int8", 1))), f("IBNSClipsToBounds", "int8", int(clip)))
        else: put(f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", int(clip)))
        a = r.num("alphaValue", 1.0)
        if a != 1: put(f("NSViewAlphaValue", "double", a))
        build(self, r, o, put)
        for k, names, default in (("NSHuggingPriority", ("horizontalHuggingPriority", "verticalHuggingPriority"), self.hugging(e)), ("NSAntiCompressionPriority", ("horizontalCompressionResistancePriority", "verticalCompressionResistancePriority"), (750, 750))):
            v = tuple(float(r.get(q) or d) for q, d in zip(names, (250, 250) if "Hugging" in k else (750, 750)))
            if e.tag == "progressIndicator" and e.get("style") == "spinning" and "Hugging" in k and e.get(names[1]) and not e.get(names[0]): v = (750.0, v[1])
            if e.tag == "slider" and "Hugging" in k and e.find("*[@key='cell']").get("sliderType") == "circular" and not e.get(names[0]) and (self.story or not self.late): v = (750.0, 750.0)  # a circular slider has both, whatever the document says of the vertical one
            need(default is not None or v == (750, 750), f"the hugging priorities {size(*v)} of this <{e.tag}> were not measured")
            if v != default: put(f(k, "object", self.s(size(*v))))
        inner = e.find("view[@key='contentView']") if e.tag == "box" else None; cons = [] if inner is not None and not inner.get("id") else self.constraints(e, held)
        if cons: put(f("NSViewConstraints", "object", self.arr(cons)))
        r.done(); rank = SCROLLER if e.tag == "scroller" else {**VIEW, "NSAutosaveName": VIEW["NSGridStyleMask"] - 0.5} if custom and e.tag in ("tableView", "outlineView") else VIEW
        o.fields = [("NSClassName" if k == "NSClassName_" else k, *v[1:]) for k, v in sorted(fields.items(), key=lambda q: rank[q[0]])]
        return o

    def hugging(self, e):
        """The priorities that a class has by itself; ibtool leaves them out. None: they were not measured, so an element that has them is refused."""
        c = e.find("*[@key='cell']"); tag = e.tag
        if tag in ("button", "popUpButton"):
            bezel = c.get("bezelStyle") if c is not None and c.get("borderStyle") in ("border", "borderAndBezel") else None
            return (250, 750) if bezel in ("rounded", "roundedRect", "texturedRounded", "recessed") else (750, 750) if bezel in ("helpButton", "disclosure") else (250, 250)
        if tag == "slider":
            fr = e.find("rect[@key='frame']"); tall = float(fr.get("height")) > float(fr.get("width"))
            return (250, 750) if c.get("sliderType") == "circular" else None if tall else (250, 750)
        return (250, 750) if tag in SNUG else (750, 750) if tag in ("stepper", "switch") else None if tag == "datePicker" else (250, 250)

    def subviews(self, r, o, put, always=False, flip=False):
        kids = self.each(r.e.findall("subviews/*"), o)
        if kids or always: put(f("NSSubviews", "object", self.arr(kids[::-1] if flip else kids, "NSMutableArray")))
        return kids

    def each(self, es, o):
        """The views of a list. In the nib of a reusable cell the last one comes first in the object table."""
        return [self.view(c, o) for c in es[::-1]][::-1] if self.scope is not None else [self.view(c, o) for c in es]

    def constraints(self, e, cs=None):
        cs = [c for c in (e.findall("constraints/constraint") if cs is None else cs) if c.get("placeholder") != "YES"]  # a placeholder constraint is for the design only
        if not cs: return []
        me = e.get("id"); none = (0.0,) * 4; spot = {me: none}; solved = self.late; guides = {g.get("id") for g in e.findall("viewLayoutGuide")}  # from macOS 15 on the constraints are ordered by the frames that are written, before by the document's
        side = lambda q, s, k: float((None if solved else q.get("doc-" + s)) or q.get(k))

        def place(v, dx, dy):
            """The frames of all views inside, as the document has them, measured from the top left corner of this view."""
            q = v.find("rect[@key='frame']"); high = side(q, "h", "height") if q is not None else 0.0
            for k in v:
                if k.find("rect[@key='frame']") is None: place_in(k, dx, dy, high)
                else: put(k, dx, dy, high)

        def place_in(k, dx, dy, high):
            for c in k:
                if c.find("rect[@key='frame']") is None: place_in(c, dx, dy, high)
                else: put(c, dx, dy, high)

        def put(k, dx, dy, high):
            q = k.find("rect[@key='frame']"); x, y, w, h = (side(q, s, t) for s, t in (("x", "x"), ("y", "y"), ("w", "width"), ("h", "height")))
            at = (dx + x, dy + high - y - h, w, h)
            if k.get("id"): spot[k.get("id")] = at
            place(k, at[0], at[1])
        place(e, 0.0, 0.0)

        def sides(c):
            i1, i2 = c.get("firstItem", me), c.get("secondItem"); a1, a2 = ATTR[c.get("firstAttribute")], ATTR.get(c.get("secondAttribute"))
            return (i1, i2, a1, a2) if i1 != me and i1 not in guides or i2 is None else (i2, i1, a2, a1)  # a guide in the first place is turned round as the view is

        def head(c):
            own, o, _, _ = sides(c); kind = "-" if o is None else "R" if o == me else "V"; r = spot.get(own, none); r = r if own == me or self.within(own, e) else self.aligned(own, r)  # a deeper view stands where its alignment rectangle is
            return (round(math.hypot(*r[:2]), 6), own != me, id_key(own), kind != "V" or self.within(o, e)) + order_key(kind, ATTR[c.get("firstAttribute")], ATTR.get(c.get("secondAttribute")), {"greaterThanOrEqual": 1, "lessThanOrEqual": -1}.get(c.get("relation"), 0), int(float(c.get("priority", 1000))))

        def tail(c):
            own, o, a1, a2 = sides(c)
            return drawn(self.aligned(own, spot.get(own, none)), self.aligned(o, spot.get(o, none)), a1, a2, float(c.get("constant", 0))) if o not in (None, me) else (0.0, 0.0)
        heads = {}
        for c in cs: heads.setdefault(head(c), []).append(c)
        out = []
        for h in sorted(heads):
            for c in heads[h] if len(heads[h]) == 1 else sorted(heads[h], key=lambda c: tail(c) + (id_key(c.get("id") or ""),)): out.append(self.add(self.constraint(c, me), self.ref(me)))
        return out

    def within(self, ident, e):
        """Whether a view is a direct subview of e; the content view of a box is no level of its own."""
        p = self.parent.get(self.el.get(ident))
        while p is not None and p is not e and (p.find("rect[@key='frame']") is None or e.tag == "box" and p.get("key") == "contentView"): p = self.parent.get(p)
        return p is e

    def aligned(self, ident, r):
        """The alignment rectangle of a view with the frame r, whose y axis points down."""
        import aklayout
        if self.env is None: self.env = aklayout.Env(self.doc, self.story, self.late)
        e = self.el.get(ident); l, t, r_, b = map(float, aklayout.natural(e, self.env).ins) if e is not None and e.find("rect[@key='frame']") is not None else (0.0,) * 4
        return r[0] + l, r[1] + t, r[2] - l - r_, r[3] - t - b

    def constraint(self, c, me):
        a = set(c.attrib) - {"firstItem", "firstAttribute", "secondItem", "secondAttribute", "relation", "constant", "multiplier", "priority", "symbolic", "id", "placeholder", "identifier"}
        need(not a and c.find("*") is None, f"unsupported {sorted(a) or 'content'} on <constraint>")
        need(c.get("identifier") is None, "a constraint with an identifier is not supported yet")
        a1, a2 = c.get("firstAttribute"), c.get("secondAttribute"); need(a1 in ATTR and (a2 is None or a2 in ATTR), f"unsupported constraint attribute {a1} or {a2}")
        need(not (c.get("firstItem") in self.guides and c.get("relation")), "an inequality that starts at a safe area guide was not measured")
        need(not any(c.get(k) in self.guides and c.get(a) in ("width", "height") for k, a in (("firstItem", "firstAttribute"), ("secondItem", "secondAttribute"))), "a size that is related to a safe area guide was not measured")
        need((a2 is None) == (c.get("secondItem") is None), "a constraint with only one of secondItem and secondAttribute, which ibtool drops")
        for i, k in ((c.get("firstItem", me), a1), (c.get("secondItem"), a2)):
            cell = self.el[i].find("*[@key='cell']") if self.story and "aseline" in (k or "") and i in self.el else None
            need(cell is None or not (cell.get("usesSingleLineMode") == "YES" and cell.get("borderStyle") == "bezel"), "a baseline of a bezelled single line field in a storyboard was not measured")
        o = self.new(c, "NSLayoutConstraint"); v = [f("NSFirstItem", "object", self.ref(c.get("firstItem", me))), f("NSFirstAttributeV2", "int8", ATTR[a1]), f("NSFirstAttribute", "int8", ATTR[a1])]
        rel = {None: 0, "equal": 0, "greaterThanOrEqual": 1, "lessThanOrEqual": -1}[c.get("relation")]
        if rel: v.append(ival("NSRelation", rel))
        m = c.get("multiplier", "1").replace(":", "/"); m = float(m.split("/")[0]) / float(m.split("/")[1]) if "/" in m else float(m); m = struct.unpack("<f", struct.pack("<f", m))[0]
        if m != 1: v.append(f("NSMultiplier", "double", m))
        if c.get("secondItem"): v += [f("NSSecondItem", "object", self.ref(c.get("secondItem"))), f("NSSecondAttributeV2", "int8", ATTR[a2]), f("NSSecondAttribute", "int8", ATTR[a2])]
        k = float(c.get("constant", 0)); sym = c.get("symbolic") == "YES"
        if sym: v.append(f("NSSymbolicConstant", "object", self.s("NSSpace")))
        elif k: v.append(f("NSConstantV2", "double", k))
        v.append(yn("NSShouldBeArchived", True))
        p = float(c.get("priority", 1000))
        if p != 1000: v.append(ival("NSPriority", int(p)))
        if k and not sym: v.append(f("NSConstant", "double", k))
        o.fields = v
        return o

    # ---- controls -----------------------------------------------------------------------------------------------------------------------
    def cell(self, r, view, cls, parent=None, listed=True, breaks=0):
        """The common part of a control's cell: (the reader, its object, a dictionary of fields, the control's own fields)."""
        e = r.kid("cell") if isinstance(r, Read) else r; need(e is not None, f"a control without a cell"); c = Read(e); o = self.new(e, cls); fields = {}
        if listed: self.add(o, parent if parent is not None else r.owner if isinstance(r, Read) and r.owner is not None else view)
        put = lambda *fs: fields.update({x[0]: x for x in fs})
        state = c.pick("state", {"on": 1, "off": 0, "mixed": 2}, 0); size_ = c.pick("controlSize", SIZE, 0); cont = c.yes("continuous"); ring = e.tag == "buttonCell" and e.get("bezelStyle") == "circular"
        need(not (ring and size_) or e.get("borderStyle") == "border", "a circular button without a border in another control size was not measured"); size_ = 0 if ring else size_; refuse = c.yes("refusesFirstResponder")
        al = c.pick("alignment", ALIGN, 4); lb = c.pick("lineBreakMode", BREAK, breaks); one = c.yes("usesSingleLineMode") and e.tag != "buttonCell"; wd = c.pick("baseWritingDirection", {"natural": -1, "leftToRight": 0, "rightToLeft": 1}, -1)
        sel, ed = c.yes("selectable"), c.yes("editable")
        flags = 0x04000000 | (state != 0) << 31 | (not c.yes("enabled", True)) << 29 | cont << 19 | (lb >= 2) << 6 | (0x200001 if sel else 0) | (0x10000001 if ed else 0) | (c.yes("scrollable") and lb < 3) << 20
        flags2 = ALIGN_CELL[al] << 26 | lb << 9 | {0: 0, 1: 0x20000, 2: 0x40000, 3: 0}[size_] | refuse << 25 | c.pick("focusRingType", {"none": 0x8000, "exterior": 0x10000, "default": 0}, 0) | c.yes("truncatesLastVisibleLine") << 8 | \
            {-1: 0, 0: 0x2000, 1: 0x4000}[wd] | c.yes("sendsActionOnEndEditing") << 22 | (not c.yes("allowsUndo", True)) << 12
        ctl = [yn("NSEnabled", True), yn("NSAllowsLogicalLayoutDirection", self.base), ival("NSControlSize", 0 if size_ == 3 else size_), yn("NSControlContinuous", cont), yn("NSControlRefusesFirstResponder", refuse), yn("NSControlUsesSingleLineMode", one),
               ival("NSControlTextAlignment", al), ival("NSControlLineBreakMode", lb), ival("NSControlWritingDirection", wd), ival("NSControlSendActionMask", 65540 if cont else 4), f("NSCell", "object", o)]
        if size_ == 3:
            big = [f("NSControlSize2", "int8", 3), yn("NSControlSizeExtraLarge", False)]; ctl += big; put(*big)
        if view is not None: put(f("NSControlView", "weak", view))
        ident = e.get("identifier"); outer = r.e.get("identifier") if isinstance(r, Read) and r.owner is None else None
        need(not (ident and outer) or ident == outer, "a control and its cell with two identifiers were not measured")
        if ident or outer: put(f("NSCellIdentifier", "object", self.s(ident or outer)))
        tag = c.int("tag")
        if tag: put(ival("NSTag", tag))
        c.flags, c.flags2, c.state, c.one, c.sel, c.ed = flags, flags2, state, one, sel, ed
        return c, o, fields, put, ctl

    def close(self, c, o, fields):
        c.done(); own = []
        if c.e.get("customClass"): name, _ = self.class_ref(c.e); own = [f("NSClassName", "object", self.s(name)), f("NSOriginalClassName", "object", self.s(o.cls))]; o.cls = "NSClassSwapper"
        rank = SLIDER if isinstance(o.cls, str) and "NSAltIncValue" in fields else CELL; o.fields = own + [v for _, v in sorted(fields.items(), key=lambda q: rank[q[0]])]
        return o

    def button_bits(self, c, own):
        """(NSButtonFlags, NSButtonFlags2, bezel, NSAuxButtonType): own: the check box or radio button draws its own image."""
        bz = c.pick("bezelStyle", BEZEL, 0); kind = c.get("type"); b = c.kid("behavior"); on = {k for k, v in (b.attrib if b is not None else {}).items() if v == "YES" and k != "key"}
        need(on <= set(BEHAVIOUR), f"unsupported behaviour {sorted(on - set(BEHAVIOUR))} on <{c.e.tag}>")
        style = c.get("borderStyle", ""); need(style in ("", "border", "bezel", "borderAndBezel"), f"unsupported borderStyle={style}"); border = style in ("border", "borderAndBezel")
        pos = c.pick("imagePosition", {"none": 0, "only": 0x400000, "left": 0x380000, "leading": 0x380000, "right": 0x280000, "trailing": 0x280000, "below": 0x180000, "above": 0x080000, "overlaps": 0x480000}, 0)
        scale = c.pick("imageScaling", {"none": 0, "proportionallyDown": 0x80, "axesIndependently": 0xC0, "proportionallyUpOrDown": 0x40}, 0)
        flags = sum(BEHAVIOUR[k] for k in on) | border << 23 | pos | c.int("inset") * 0x2000 | own << 8 | c.yes("transparent") << 15
        mods = c.kid("keyEquivalentModifierMask"); mod = sum({"shift": 0x2000000, "control": 0x4000000, "option": 0x8000000, "command": 0x10000000}[k] for k, v in (mods.attrib if mods is not None else {}).items() if k != "key" and v == "YES")
        flags2 = (bz & 7) | (0x20 if bz >= 8 else 0) | scale | mod | (8 if (kind == "recessed" if self.late else bz == 13 and kind not in ("check", "radio")) else 0)
        base = on - {"doesNotDimImage"}
        aux = {frozenset(("pushIn", "lightByBackground", "lightByGray")): 7, frozenset(("changeContents", "lightByContents")): {"check": 3, "radio": 4}.get(kind, 0) if self.late or not (c.e.get("image") or c.e.get("alternateImage")) else 0, frozenset(("pushIn", "changeBackground", "changeGray", "lightByBackground", "lightByGray")): 1,
               frozenset(("pushIn", "changeBackground", "changeGray", "lightByContents")): 2 if bz == 5 or self.late and kind == "disclosureTriangle" else 0, frozenset(("changeBackground", "changeGray", "lightByBackground", "lightByGray")): 6, frozenset(("lightByContents",)): 5, frozenset(("pushIn", "changeContents", "lightByContents")): 2}.get(frozenset(base), 0)
        return i32(flags), flags2, bz, aux

    def button_font(self, c, bezel, menu=False):
        """The font of a button. The inline bezel brings its own font, and a pop-up button takes the message font for the system font of the normal size.
        A role font of the size that the bezel has by itself (12 for the round rect, else 13) becomes the system font; the recessed bezel keeps it."""
        e = c.kid("font", "font"); role = META.get(e.get("metaFont")) if e is not None else None; own = 12.0 if bezel == 12 else 13.0
        if not menu and bezel not in (13, 15) and role and role[0] == _S and float(e.get("size") or role[1]) == own: return self.plain(_S, own, ROLE.get((_S, 1044, own), 1044))
        if bezel == 15 and c.e.get("borderStyle") in ("border", "borderAndBezel"): return self.styled("EmphasizedSubhead", _S + "Demi", 11.0)
        if menu and bezel not in (12, 13) and e is not None and e.get("size") is None and e.get("metaFont") in ("system", "menu"): return self.plain(_S, 13.0, 1558)
        return self.font(e, control=False)

    # ---- menus --------------------------------------------------------------------------------------------------------------------------
    def menu(self, e, parent=None, cell=None, first=None):
        """A menu with its items. cell: the pop-up button cell that the items belong to; first: the item that has the check mark by itself."""
        r = Read(e); o = self.add(self.new(e, "NSMenu"), parent); own = []
        if e.get("customClass"): name, _ = self.class_ref(e); own = [f("NSClassName", "object", self.s(name)), f("NSOriginalClassName", "object", self.s("NSMenu"))]; o.cls = "NSClassSwapper"
        for k in ("minimumWidth", "allowsContextMenuPlugIns", "presentationStyle", "selectionMode"): r.get(k)  # they are not in the nib
        need(r.kid("font", "font") is None, "a menu with a font is not supported yet")
        items, cut = [], []
        for i in r.list("items"): cut.append(len(self.table)); items.append(self.item(i, o, cell, i is first))
        if self.story and self.late and cut: self.table[cut[0]:] = [x for a, z in reversed(list(zip(cut, cut[1:] + [len(self.table)]))) for x in self.table[a:z]]  # from macOS 15 the items of a storyboard's menu, each with its submenu, are listed last to first
        o.fields = own + [f("NSTitle", "object", self.s(r.text("title", ""))), f("NSMenuItems", "object", self.arr(items, "NSMutableArray"))]
        if e.get("identifier"): o.fields.append(f("NSMenuIdentifier", "object", self.s(e.get("identifier"))))
        name = r.pick("systemMenu", SYSTEM_MENU, None)
        if name: o.fields.append(f("NSName", "object", self.s(name)))
        if not r.yes("showsStateColumn", True): o.fields.append(yn("NSMenuExcludeMarkColumn", True))  # after NSName (d0161)
        if not r.yes("autoenablesItems", True): o.fields.append(yn("NSNoAutoenable", True))
        r.done()
        return o

    def item(self, e, menu, cell, checked):
        need(e.tag == "menuItem", f"unsupported element <{e.tag}> in a menu"); r = Read(e); o = self.add(self.new(e, "NSMenuItem"), menu); S = lambda k, v: f(k, "object", self.s(v)); v = []; add = v.append
        if e.get("customClass"): name, _ = self.class_ref(e); v += [S("NSClassName", name), S("NSOriginalClassName", "NSMenuItem")]; o.cls = "NSClassSwapper"
        sep = r.yes("isSeparatorItem"); below = r.kid("submenu", "menu"); r.yes("allowsAutomaticKeyEquivalentLocalization"); r.yes("allowsAutomaticKeyEquivalentMirroring")
        if menu is not None: add(f("NSMenu", "weak", menu))
        if below is not None and self.story and not self.late: add(yn("NSAllowedForLimitedAppMode", True))
        if r.int("indentationLevel"): add(ival("NSIndent", r.int("indentationLevel")))
        for k, on in (("NSIsDisabled", not r.yes("enabled", True) or sep), ("NSIsSeparator", sep), ("NSIsHidden", r.yes("hidden")), ("NSIsAlternate", r.yes("alternate")), ("NSKEAllowedWhenHidden", r.yes("allowsKeyEquivalentWhenHidden")),
                      ("NSAllowsKeyEquivalentLocalization", True), ("NSAllowsKeyEquivalentMirroring", True), ("NSHasActionImage", r.get("secondaryImage") is not None)):
            if on: add(yn(k, True))
        add(S("NSTitle", r.text("title", "")))
        if e.get("identifier"): add(S("NSMenuItemIdentifier", e.get("identifier")))
        add(S("NSKeyEquiv", r.text("keyEquivalent", ""))); m = r.kid("keyEquivalentModifierMask", "modifierMask"); mask = 0 if sep else 0x100000
        if m is not None:
            bits = {k for k, on in m.attrib.items() if k != "key" and on == "YES"}; need(bits <= set(MODIFIER), f"unsupported modifier {sorted(bits - set(MODIFIER))} on <menuItem>"); mask = sum(MODIFIER[k] for k in bits)
        if mask: add(ival("NSKeyEquivModMask", mask))
        add(ival("NSMnemonicLoc", 0x7fffffff)); state = r.pick("state", {"on": 1, "off": 0, "mixed": -1}, 0)
        if checked: state = 1
        if state: add(ival("NSState", state))
        cat = r.get("catalog")
        if r.get("image"): add(f("NSImage", "object", self.image(r.get("image"), cat)))
        if r.get("secondaryImage"): add(f("NSActionImage", "object", self.image(r.get("secondaryImage"), cat)))
        v += [f("NSOnImage", "object", self.image("NSMenuCheckmark")), f("NSMixedImage", "object", self.image("NSMenuMixedState"))]
        if below is not None: add(S("NSAction", "submenuAction:"))
        elif cell is not None: add(S("NSAction", "_popUpItemAction:"))
        rep = self.represented(r)
        if rep is not None: add(f("NSRepObject", "object", rep))
        if r.int("tag"): add(ival("NSTag", r.int("tag")))
        if below is not None: q = self.menu(below, o, cell); v += [f("NSTarget", "object", q), f("NSSubmenu", "object", q)]
        elif cell is not None: add(f("NSTarget", "weak", cell))
        at = r.kid("attributedTitle", "attributedString")
        if at is not None: need(len(at) == 0 and not at.attrib.keys() - {"key"}, "a menu item with an attributed title that has text was not measured"); add(f("NSAttributedTitle", "object", O("NSAttributedString", f("NSString", "object", self.s("")))))
        add(yn("NSHiddenInRepresentation", False)); r.done(); o.fields = v
        return o

    def represented(self, r):
        k = r.kid("representedObject", "integer", "real", "string")
        return None if k is None else self.s(text_of(k)) if k.tag == "string" else self.b.num(int(k.get("value")) if k.tag == "integer" else float(k.get("value")))


# ---- one function per element: (nib, reader, object, put) --------------------------------------------------------------------------------
BEZEL = {"rounded": 1, "regularSquare": 2, "disclosure": 5, "shadowlessSquare": 6, "circular": 7, "texturedSquare": 8, "helpButton": 9, "smallSquare": 10, "texturedRounded": 11, "roundedRect": 12, "recessed": 13, "roundedDisclosure": 14, "inline": 15}
BEHAVIOUR = {"pushIn": 0x80000000, "changeContents": 0x40000000, "changeBackground": 0x20000000, "changeGray": 0x10000000, "lightByContents": 0x8000000, "lightByBackground": 0x4000000, "lightByGray": 0x2000000, "doesNotDimImage": 0x1000}


def plain_view(nib, r, o, put): nib.subviews(r, o, put, flip=o.cls == "NSCustomView")


def toggles(c):
    """A check box or radio button draws its own image only with the behaviour of its type."""
    b = c.e.find("behavior"); return b is not None and b.get("changeContents") == b.get("lightByContents") == "YES"


def button(nib, r, o, put):
    c, co, fields, cput, ctl = nib.cell(r, o, "NSButtonCell"); kind = c.get("type"); mixed = c.yes("allowsMixedState")
    img, alt = c.get("image"), c.get("alternateImage"); cat = c.get("catalog"); own = kind in ("check", "radio") and img is None and toggles(c)
    flags, flags2, bz, aux = nib.button_bits(c, own)
    cput(ival("NSCellFlags", i32(c.flags | 0x400000 * (nib.late and not nib.story and c.e.get("borderStyle") in ("bezel", "borderAndBezel")))), ival("NSCellFlags2", i32(c.flags2 | mixed << 24 | (mixed and c.state == 2) << 23)), f("NSContents", "object", nib.s(c.text("title", ""))), f("NSSupport", "object", nib.button_font(c, bz)),
         ival("NSButtonFlags", flags), ival("NSButtonFlags2", flags2), ival("NSBezelStyle", bz), f("NSAlternateContents", "object", nib.s(c.text("alternateTitle", ""))), f("NSKeyEquivalent", "object", nib.s(c.text("keyEquivalent", ""))),
         ival("NSPeriodicDelay", 400), ival("NSPeriodicInterval", 75), ival("NSAuxButtonType", aux))
    if img: cput(f("NSNormalImage", "object", nib.image(img, cat)))
    if own: cput(f("NSAlternateImage", "object", nib.share("source", kind, make=lambda: O("NSButtonImageSource", f("NSImageName", "object", nib.s("NSSwitch" if kind == "check" else "NSRadioButton"))))))
    elif alt: cput(f("NSAlternateImage", "object", nib.image(alt)))
    tints(nib, r, cput); nib.close(c, co, fields); put(*ctl, f("IBNSShadowedSymbolConfiguration", "nil"))


def tints(nib, r, cput):
    """The colours that the element has and its cell keeps."""
    for k, a in (("NSContentTintColor", "contentTintColor"), ("NSBezelTintColor", "bezelColor")):
        q = r.kid(a, "color")
        if q is not None: cput(f(k, "object", nib.color(q)))


def pop_up(nib, r, o, put):
    c, co, fields, cput, ctl = nib.cell(r, o, "NSPopUpButtonCell"); flags, flags2, bz, aux = nib.button_bits(c, False); c.get("type"); c.get("title"); c.get("usesItemFromMenu"); c.get("autoenablesItems"); down = c.yes("pullsDown")
    m = c.kid("menu", "menu"); its = m.findall("items/menuItem") if m is not None else []; ids = [i.get("id") for i in its]; sel = c.get("selectedItem"); need(sel is None or sel in ids, "a pop-up button whose selected item is not in its menu")
    k = ids.index(sel) if sel else -1; shown = 0 if down and its else k if k >= 0 else 0 if its and nib.story else None; checked = None if shown is None else its[shown]; plain = down or k >= 0
    for q in ("intercellWidth", "intercellHeight"): c.get(q)
    if its and not nib.story:  # AppKit selects the item: only that one is on; a pull-down button hides its first item
        if down: its[0].set("hidden", "YES")
        elif k < 0 or checked.get("state") != "on" and c.state == 1:
            need(k < 0 or c.yes("altersStateOfSelectedItem", True), "a pop-up button that is on, with a selected item that is off and altersStateOfSelectedItem=NO, was not measured")
            for i in its: i.attrib.pop("state", None)
            if k >= 0: checked.set("state", "on")
    menu = nib.menu(m, co, co, checked if nib.story and k < 0 and not down else None) if m is not None else None
    on = plain and checked is not None and checked.get("state") == "on"; shows = checked.get("title") or "" if plain and checked is not None else ""
    if nib.fresh: on, shows = c.state == 1, c.text("title", "")  # its cell is taken as the document has it
    border = 0x400000 if c.e.get("borderStyle") in ("bezel", "borderAndBezel") else 0
    cput(ival("NSCellFlags", i32(c.flags & 0x7fffffff | on << 31 | border)), ival("NSCellFlags2", i32(c.flags2)), f("NSContents", "object", nib.s(shows)), f("NSSupport", "object", nib.button_font(c, bz, True)),
         ival("NSButtonFlags", flags), ival("NSButtonFlags2", flags2), ival("NSBezelStyle", bz), f("NSAlternateContents", "object", nib.s(c.text("alternateTitle", ""))), f("NSKeyEquivalent", "object", nib.s(c.text("keyEquivalent", ""))),
         ival("NSPeriodicDelay", 400), ival("NSPeriodicInterval", 75), ival("NSAuxButtonType", aux), f("NSMenuItem", "object", nib.ref(checked.get("id"))) if checked is not None else f("NSMenuItem", "nil"), yn("NSMenuItemRespectAlignment", True),
         f("NSMenu", "object", menu) if menu is not None else f("NSMenu", "nil"), yn("NSUsesItemFromMenu", True))
    fields.pop("NSTag", None); rep = nib.represented(Read(checked)) if checked is not None else None
    if rep is not None: cput(f("NSRepresentedObject", "object", rep))
    if k and not (k < 0 and nib.story and checked is not None and checked is its[0] and checked.get("state") == "on"): cput(ival("NSSelectedIndex", k))  # d0633: the first item is on and ibtool takes it
    if down: cput(yn("NSPullDown", True))
    edge = c.pick("preferredEdge", {"minX": 0, "minY": 1, "maxX": 2, "maxY": 3}, 1); arrow = c.pick("arrowPosition", {"noArrow": 0, "arrowAtCenter": 1, "arrowAtBottom": 2}, 2)
    if edge: cput(ival("NSPreferredEdge", edge))
    if c.yes("altersStateOfSelectedItem", True): cput(yn("NSAltersState", True))
    if arrow: cput(ival("NSArrowPosition", arrow))
    if c.get("image"): c.get("catalog")  # a pop-up button shows the image of its item
    if c.get("alternateImage"): cput(f("NSAlternateImage", "object", nib.image(c.get("alternateImage"), c.get("catalog"))))
    tints(nib, r, cput); nib.close(c, co, fields); put(*ctl, f("IBNSShadowedSymbolConfiguration", "nil"))


SYSTEM_MENU = {"main": "_NSMainMenu", "apple": "_NSAppleMenu", "services": "_NSServicesMenu", "window": "_NSWindowsMenu", "recentDocuments": "_NSRecentDocumentsMenu", "help": "_NSHelpMenu", "font": "_NSFontMenu"}
MODIFIER = {"shift": 0x20000, "control": 0x40000, "option": 0x80000, "command": 0x100000}


CONTENT_TYPES = {"username": "username", "password": "password", "oneTimeCode": "one-time-code", "url": "url"}  # as the storyboard probes show them


def text_field(nib, r, o, put, cls="NSTextFieldCell", more=None):
    c, co, fields, cput, ctl = nib.cell(r, o, cls)
    border = c.pick("borderStyle", {"bezel": 0x400000, "border": 0x800000}, 0); rnd = c.pick("bezelStyle", {"round": True}, False); draws = c.yes("drawsBackground"); rich = c.yes("allowsEditingTextAttributes") | c.yes("importsGraphics")
    c.flags2 |= c.one << 6 | rich << 30
    fm = next((k for k in c.e if k.get("key") == "formatter"), None); title = c.text("title", "")
    number = fm is not None and title.isdigit() and fm.tag == "numberFormatter"; string = fm is None or not number and (title or fm.tag in ("dateFormatter", "byteCountFormatter"))
    if fm is not None and string: c.flags2 |= 1 << 31  # a formatter on a text: the cell keeps the top bit
    cput(ival("NSCellFlags", i32(c.flags | border)), ival("NSCellFlags2", i32(c.flags2)), *([f("NSContents", "object", nib.b.num(int(title)) if number else nib.s(title))] if string or number else []), f("NSSupport", "object", nib.plain("Helvetica", 12.0, 273, appearance=True) if c.kid("font", "font") is None else nib.font(c.kid("font", "font"))))
    if fm is not None:
        need(fm.tag in FORMATTERS, f"unsupported <{fm.tag} key=formatter> in <{c.e.tag}>"); need(not title or title.isdigit() and fm.tag == "numberFormatter" or fm.tag in ("numberFormatter", "dateFormatter") and not any(x.isdigit() for x in title), f"a <{fm.tag}> on a field with the title {title!r} was not measured")
        c.kids.add((fm.tag, "formatter")); cput(f("NSFormatter", "object", FORMATTERS[fm.tag](nib, fm, co)))

    ink = c.kid("textColor", "color"); plain = ink is not None and ink.get("colorSpace") == "catalog" and ink.get("name") == "textColor" and c.ed and c.sel and border and nib.tools < 14460  # AppKit's own colour takes its place in a document that is older than Xcode 10
    ground = c.kid("backgroundColor", "color")
    if ground is not None: cput(f("NSBackgroundColor", "object", nib.color(ground)))
    cput(f("NSTextColor", "object", nib.system("controlTextColor") if plain else nib.system("controlColor") if ink is None else nib.color(ink)))
    if r.yes("allowsCharacterPickerTouchBarItem", nib.doc.get("toolsVersion", "").split(".")[0] == "11762"): cput(yn("NSCharacterPickerEnabled", True))
    if not r.yes("textCompletion", True): cput(yn("NSAutomaticTextCompletionDisabled", True))
    ph = c.text("placeholderString")
    if ph is not None: cput(f("NSPlaceholderString", "object", nib.s(ph)))
    if cls != "NSSecureTextFieldCell":  # a secure field has its own list
        locales = [text_of(x) for x in c.list("allowedInputSourceLocales")]
        if locales: cput(f("NSAllowedInputLocales", "object", nib.arr([nib.s(x) for x in locales], "NSMutableArray")))
    if rnd: cput(ival("NSTextBezelStyle", 1))
    if draws and (nib.late or not rnd and not (ground is not None and ground.get("colorSpace") == "catalog" and ground.get("name") == "controlColor")): cput(yn("NSDrawsBackground", True))
    if more: more(c, co, cput, fields)
    nib.close(c, co, fields)
    if r.yes("allowsExpansionToolTips"): put(yn("NSControlAllowsExpansionToolTips", True))
    kind = r.pick("contentType", CONTENT_TYPES, None)
    if kind: put(f("NSTextContentType", "object", nib.s(kind)))
    put(*ctl, ival("NSTextFieldAlignmentRectInsetsVersion", 2), yn("NSAllowsWritingTools", cls in ("NSTextFieldCell", "NSComboBoxCell")), yn("NSTextFieldAllowsWritingToolsAffordance", False), yn("NS.resolvesNaturalAlignmentWithBaseWritingDirection", False))
    if nib.story and not nib.late and not (c.ed and c.sel): put(ival("NSTextFieldLineBreakStrategyVersion", 2), ival("NSLineBreakStrategy", 65535))
    w = r.num("preferredMaxLayoutWidth", 0.0)
    if r.yes("setsMaxLayoutWidthAtFirstLayout"):
        put(yn("NSControlAutosetMaxLayoutWidth", True)); w = float(r.kid("frame", "rect").get("width")) - 4 if not border and c.e.get("lineBreakMode") in (None, "wordWrapping", "charWrapping") else 0.0
    if w > 0: put(f("NSPreferredMaxLayoutWidth", "double", w))


def small_message(font):
    """The message font of size 11 is the font that the title of a box and the label of a tab have already: ibtool gives it their flags."""
    return font.get("metaFont") == "message" and font.get("size") == "11"


def box(nib, r, o, put):
    kind = r.pick("boxType", {"primary": 0, "secondary": 1, "separator": 2, "oldStyle": 3, "custom": 4}, 0); title = r.text("title", "Title" if kind == 2 else ""); cv = r.kid("contentView", "view"); r.e.find("subviews")
    need(not (kind == 2 and cv is not None and not nib.story), "a separator box with a content view, which ibtool drops")
    need(nib.story or cv is not None or kind == 2 and r.e.get("titlePosition") is None and r.e.get("borderType") is None, "a box without a content view or a separator with a title position or border, which ibtool writes in a rule that was not found")
    subs = []
    if cv is not None:
        v = nib.view(cv, o, held=None if cv.get("id") else r.e.findall("constraints/constraint")); nib.story and v.fields.insert([k for k, *_ in v.fields].index("IBNSSafeAreaLayoutGuide"), yn("NSViewClipsToBoundsKeyName", True)) if not any(k == "NSViewClipsToBoundsKeyName" for k, *_ in v.fields) else None
        subs = [v]; put(yn("IBNSBoxIsUsingDocumentContentView", True))
    font = r.kid("titleFont", "font"); fo = nib.font(font) if font is not None and not small_message(font) else nib.plain(".AppleSystemUIFont", 11.0, 3100)
    cell = O("NSTextFieldCell", ival("NSCellFlags", 0x04000000), ival("NSCellFlags2", 0x08000000), f("NSContents", "object", nib.s(title)), f("NSSupport", "object", fo), *([] if nib.story else [f("NSControlView", "nil")]), f("NSBackgroundColor", "object", nib.system("textBackgroundColor")), f("NSTextColor", "object", nib.system("labelColor")))
    put(f("NSSubviews", "object", nib.arr(subs, "NSMutableArray")), f("NSOffsets", "object", nib.s("{5, 5}" if kind == 2 else "{0, 0}")), f("NSTitleCell", "object", cell), *([f("NSContentView", "object", subs[0])] if subs else []),
        ival("NSBorderType", r.pick("borderType", {"none": 0, "line": 1, "bezel": 2, "groove": 3}, 3)), ival("NSBoxType", kind), ival("NSTitlePosition", r.pick("titlePosition", {"noTitle": 0, "aboveTop": 1, "atTop": 2, "belowTop": 3, "aboveBottom": 4, "atBottom": 5, "belowBottom": 6}, 2)), yn("NSTransparent", False))
    if r.yes("transparent"): put(yn("NSFullyTransparent", True))
    w, c = r.num("borderWidth"), r.num("cornerRadius", 0.0)
    if w is not None and kind == 4 and w != 1: put(f("NSBorderWidth2", "object", nib.b.num(w)))
    if c and kind == 4: put(f("NSCornerRadius2", "double", c))
    for k, a in (("NSBorderColor2", "borderColor"), ("NSFillColor2", "fillColor")):
        q = r.kid(a, "color")
        if q is not None and kind == 4: put(f(k, "object", nib.color(q)))


def image_view(nib, r, o, put):
    c, co, fields, cput, ctl = nib.cell(r, o, "NSImageCell"); img, cat = c.get("image"), c.get("catalog"); r.yes("allowsCutCopyPaste", True); need(c.e.get("enabled") is None, "enabled on <imageCell> was not measured")
    style = c.pick("imageFrameStyle", {"none": 0, "photo": 1, "grayBezel": 2, "groove": 3, "button": 4}, 0); scale = c.pick("imageScaling", {"proportionallyDown": 0, "axesIndependently": 1, "none": 2, "proportionallyUpOrDown": 3}, 2)
    al = c.pick("imageAlignment", {"center": 0, "top": 1, "topLeft": 2, "topRight": 3, "left": 4, "bottom": 5, "bottomLeft": 6, "bottomRight": 7, "right": 8}, 0); moves = c.yes("animates") or nib.story; fields.pop("NSTag", None)
    cput(ival("NSCellFlags", (0x200000 if c.sel or c.ed else 0) | (c.sel or c.ed and not (nib.late and not nib.story)) | (0x10000000 if c.ed else 0)), ival("NSCellFlags2", c.flags2), ival("NSAlign", al), ival("NSScale", scale), ival("NSStyle", style), yn("NSAnimates", moves), ival("NSImageAnimation", -1))
    need(not (img and c.e.get("key") == "dataCell" and not cat), "an image in the data cell of a table column that is not a catalogue image, which ibtool writes as an image of its own")
    if img: cput(f("NSContents", "object", nib.image(img, cat)))
    tints(nib, r, cput); nib.close(c, co, fields)
    put(*ctl, f("NSSubviews", "object", nib.arr([], "NSMutableArray")), f("NSDragTypes", "object", nib.strings(*IMAGE_TYPES)), yn("NSEditable", True), ival("NSImageViewPlaceholderPrecedence", 0), f("IBNSShadowedSymbolConfiguration", "nil"))


CELL_IMAGES = {"NSActionTemplate": (19.0, 19.0)}
IMAGE_TYPES = ("Apple PDF pasteboard type", "Apple PICT pasteboard type", "Apple PNG pasteboard type", "NSFilenamesPboardType", "NeXT TIFF v4.0 pasteboard type", "com.apple.NSFilePromiseItemMetaData", "com.apple.pasteboard.promised-file-content-type",
               "dyn.ah62d4rv4gu8yc6durvwwa3xmrvw1gkdusm1044pxqyuha2pxsvw0e55bsmwca7d3sbwu")
SNUG = {"textField", "secureTextField", "searchField", "comboBox", "tokenField", "levelIndicator", "matrix", "outlineView", "tableView", "pathControl", "predicateEditor", "scroller", "segmentedControl", "progressIndicator", "control"}


def clip_flag(c, cput, fields):
    """The search, secure and combo box cells with a truncated end do not scroll, whatever the document says."""
    if c.e.get("lineBreakMode") == "truncatingTail": cput(ival("NSCellFlags", fields["NSCellFlags"][2] & ~0x100000))


def search_field(nib, r, o, put):
    need(nib.story or r.e.get("fixedFrame") == "YES" or r.e.find("*[@key='cell']").get("controlSize") != "small" or r.e.find("constraints") is None, "a small search field with its own constraints, whose buttons ibtool writes with other flags in a rule that was not found")
    def more(c, co, cput, fields):
        bare = not nib.story and c.e.get("borderStyle") == "bezel" and (r.get("open-width") == "YES" or nib.late)  # nothing has laid the field out: its buttons are as the cell made them

        def button(flags, title, spoken, selector):
            said = [f("NSAccessibilityOverriddenAttributes", "object", nib.arr([nib.dict(("AXDescription", nib.s(spoken)), ("NSAccessibilityEncodedAttributesValueType", nib.b.num(1)), cls="NSMutableDictionary")], "NSMutableArray"))] if spoken else []
            return O("NSButtonCell", ival("NSCellFlags", i32(flags | c.flags & 0x20000000)), ival("NSCellFlags2", bare << 25), *([f("NSContents", "object", nib.s(title))] if title else []), *said, f("NSControlView", "nil") if bare else f("NSControlView", "weak", o), f("NSAction", "object", nib.s(selector)), f("NSTarget", "object", co),
                     ival("NSButtonFlags", 138428416), ival("NSButtonFlags2", 0), ival("NSBezelStyle", 0), f("NSKeyEquivalent", "object", nib.s("")), ival("NSPeriodicDelay", 400), ival("NSPeriodicInterval", 75), ival("NSAuxButtonType", 5))
        cput(f("NSSearchButtonCell", "object", button(0, "search", "search" if nib.story and not nib.late else None, "_searchFieldSearch:")), f("NSCancelButtonCell", "object", button(0x80000000, "clear" if nib.story and not nib.late else None, "cancel", "_searchFieldCancel:")),
             f("NSSearchFieldFlags", "data", bytes([6 | 8 * c.yes("sendsSearchStringImmediately"), 0, 0, 0])), yn("NSAutomaticTextCompletionStored", True))
        if c.int("maximumRecents", 255): cput(ival("NSMaximumRecents", c.int("maximumRecents", 255)))
        if c.yes("sendsWholeSearchString"): cput(yn("NSSendsWholeSearchString", True))
        if c.get("recentsAutosaveName") is not None: cput(f("NSRecentsAutosaveName", "object", nib.s(c.get("recentsAutosaveName"))))
        if nib.story or not nib.late: fields.pop("NSDrawsBackground", None)
        clip_flag(c, cput, fields)
    text_field(nib, r, o, put, "NSSearchFieldCell", more)


def secure_field(nib, r, o, put):
    def more(c, co, cput, fields): clip_flag(c, cput, fields); c.list("allowedInputSourceLocales"); c.yes("echosBullets", True) and cput(f("NSAllowedInputLocales", "object", nib.strings("NSAllRomanInputSourcesLocaleIdentifier", cls="NSArray")))
    text_field(nib, r, o, put, "NSSecureTextFieldCell", more)


def token_field(nib, r, o, put):
    def more(c, co, cput, fields):
        need(not c.e.get("title") and c.e.find("objectValue") is None, "a token field with content is not supported yet"); del fields["NSContents"]
        cput(f("NSCompletionDelay", "double", c.num("completionDelay", 0.0)), ival("NSTokenStyle", c.pick("tokenStyle", {"default": 0, "none": 0, "rounded": 2, "squared": 0, "plainSquared": 0}, 0)), f("NS.representedObjects", "object", nib.arr([])))
    text_field(nib, r, o, put, "NSTokenFieldCell", more); put(f("NSDragTypes", "object", nib.strings("NSStringPboardType")), ival("NSTokenFieldVersion", 2))


def combo_box(nib, r, o, put):
    def more(c, co, cput, fields):
        S = nib.s; vals = [text_of(x) for x in c.list("objectValues")]; own = c.yes("usesDataSource"); fo = fields["NSSupport"]; import aksizes; lines = aksizes.Font(c.e.find("font[@key='font']")).lines; need(lines, "the row height of a combo box with this font was not measured"); row = lines[0] + 2.0
        for k in ("intercellWidth", "intercellHeight", "itemHeight", "hasVerticalScroller"): c.get(k)
        need(not nib.story, "a combo box in a storyboard is not supported yet")
        clip_flag(c, cput, fields)
        need(c.e.get("key") != "dataCell", "a combo box cell in a table column, which ibtool writes with other keys in a rule that was not found")
        clear = nib.grey(0.0, 0.0); tb = O("NSComboTableView")
        head = O("NSTableHeaderCell", ival("NSCellFlags", 67108928), ival("NSCellFlags2", 268437504), f("NSContents", "object", S("")), f("NSSupport", "object", nib.styled(*STYLES["subheadline"])), f("NSBackgroundColor", "object", clear), f("NSTextColor", "object", nib.system("headerTextColor")))
        data = O("NSTextFieldCell", ival("NSCellFlags", 337641536), ival("NSCellFlags2", c.flags2 & 0x1c000000 | 0x800), f("NSContents", "object", S("Field")), fo, f("NSControlView", "object", tb), f("NSBackgroundColor", "object", nib.system("controlBackgroundColor")), f("NSTextColor", "object", nib.system("controlTextColor")))
        col = O("NSTableColumn", f("NSIdentifier", "object", S("0")), f("NSWidth", "double", 10.0), f("NSMinWidth", "double", 10.0), f("NSMaxWidth", "double", 3.4028234663852886e+38), f("NSHeaderCell", "object", head), f("NSDataCell", "object", data), ival("NSResizingMask", 3), yn("NSIsResizeable", True), f("NSTableView", "object", tb))
        tb.fields = [f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil"), ival("NSvFlags", 274), f("NSFrameSize", "object", S("{38, 10}")), f("NSSuperview", "nil"), f("NSWindow", "nil"), yn("NSViewWantsBestResolutionOpenGLSurface", True), f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"),
            f("IBNSClipsToBounds", "int8", 0), yn("NSEnabled", True), yn("NSAllowsLogicalLayoutDirection", False), yn("NSControlAllowsExpansionToolTips", True), f("NSControlAction", "object", S("tableViewAction:")), f("NSControlTarget", "object", co), ival("NSControlSize", 0), yn("NSControlContinuous", False),
            yn("NSControlRefusesFirstResponder", False), yn("NSControlUsesSingleLineMode", False), *[ival("NSControl" + k, 0) for k in ("TextAlignment", "LineBreakMode", "WritingDirection", "SendActionMask")], f("NSTableColumns", "object", nib.arr([col], "NSMutableArray")), f("NSIntercellSpacingWidth", "double", 17.0),
            f("NSIntercellSpacingHeight", "double", 0.0), f("NSBackgroundColor", "object", clear), f("NSGridColor", "object", nib.system("separatorColor")), f("NSRowHeight", "double", row), f("NSAction", "object", S("tableViewAction:")), ival("NSTvFlags", -765427712), *([] if own else [f("NSDelegate", "object", co), f("NSDataSource", "object", co)]),
            f("NSTarget", "object", co), ival("NSColumnAutoresizingStyle", 1), ival("NSDraggingSourceMaskForLocal", -1), ival("NSDraggingSourceMaskForNonLocal", 0), yn("NSAllowsTypeSelect", True), ival("NSTableViewDraggingDestinationStyle", 0), ival("NSTableViewGroupRowStyle", 1)]
        cput(yn("NSHasVerticalScroller", True), f("NSTableView", "object", tb), yn("NSAutomaticTextCompletionStored", True))
        if c.int("numberOfVisibleItems"): cput(ival("NSVisibleItemCount", c.int("numberOfVisibleItems")))
        if own: cput(yn("NSUsesDataSource", True), f("NSDataSource", "nil")); put(f("NSDataSource", "nil"))  # the data source of the view is its own, whatever the outlet says (e4c)
        if c.yes("completes", True): cput(yn("NSCompletes", True))
        if vals: cput(f("NSPopUpListData", "object", nib.arr([S(x) for x in vals], "NSMutableArray")))
        if not c.yes("buttonBordered", True): cput(yn("NSButtonBordered", False))
    text_field(nib, r, o, put, "NSComboBoxCell", more)




def plain_cell(nib, r, o, cls, flags):
    """A cell without a text: the title flag is there with a font only."""
    c, co, fields, cput, ctl = nib.cell(r, o, cls); font = c.kid("font", "font"); c.get("title")
    if font is not None: cput(f("NSSupport", "object", nib.font(font)))
    cput(ival("NSCellFlags", i32(flags | (font is not None) << 26 | c.flags & 0x20000000)), ival("NSCellFlags2", c.flags2))
    return c, co, fields, cput, {x[0]: x for x in ctl}


def slider(nib, r, o, put):
    c, co, fields, cput, ctl = plain_cell(nib, r, o, "NSSliderCell", 0); cont = c.yes("continuous"); fr = r.kid("frame", "rect"); tall = float(fr.get("height")) > float(fr.get("width")); circle = c.pick("sliderType", {"linear": 0, "circular": 1}, 0); D = lambda k, a, d=0.0: f(k, "double", c.num(a, d)); c.get("altIncrementValue")
    need(c.e.get("maxValue") is not None, "a slider without a maximum was not measured")
    cput(ival("NSCellFlags", i32(fields["NSCellFlags"][2] | (c.state != 0) << 31 | cont * 0x40100)), D("NSMaxValue", "maxValue"), D("NSMinValue", "minValue"), D("NSValue", "doubleValue"), f("NSAltIncValue", "double", 0.0), ival("NSNumberOfTickMarks", c.int("numberOfTickMarks")),
         ival("NSTickMarkPosition", c.pick("tickMarkPosition", {"above": 1, "left": 1, "below": 0, "right": 0, "leading": 0, "trailing": 0}, 0) * (not circle or nib.late and not nib.story)), yn("NSAllowsTickMarkValuesOnly", c.yes("allowsTickMarkValuesOnly")), yn("NSVertical", tall and not circle))
    if circle: cput(ival("NSSliderType", 1))
    q = r.kid("trackFillColor", "color")
    if q is not None: cput(f("NSSliderTrackFillColor", "object", nib.color(q)))
    nib.close(c, co, fields); ctl["NSControlSendActionMask"] = ival("NSControlSendActionMask", 70 if cont else 4); put(*ctl.values(), f("NSSubviews", "object", nib.arr([], "NSMutableArray")))


def stepper(nib, r, o, put):
    c, co, fields, cput, ctl = plain_cell(nib, r, o, "NSStepperCell", 0); auto = c.yes("autorepeat", True); lo, hi = c.num("minValue", 0.0), c.num("maxValue"); need(hi is not None, "a stepper without a maximum was not measured"); v = min(max(c.num("doubleValue", 0.0), lo), hi)
    cput(ival("NSCellFlags", fields["NSCellFlags"][2] | auto * 0xC0020), f("NSMaxValue", "double", hi), f("NSIncrement", "double", c.num("increment", 1.0)))
    if v: cput(f("NSValue", "double", v))
    if lo: cput(f("NSMinValue", "double", lo))
    if c.yes("valueWraps"): cput(yn("NSValueWraps", True))
    if auto: cput(yn("NSAutorepeat", True))
    nib.close(c, co, fields); ctl["NSControlContinuous"] = yn("NSControlContinuous", auto); ctl["NSControlSendActionMask"] = ival("NSControlSendActionMask", 65538 if auto else 4)
    put(*ctl.values(), *[f("NSStepper" + k, "double", 0.0) for k in ("MinValue", "MaxValue", "Increment")], yn("NSStepperWraps", False), yn("NSStepperAutorepeat", False))


def segments(nib, r, o, put):
    c, co, fields, cput, ctl = plain_cell(nib, r, o, "NSSegmentedCell", 0); items = []; border = c.pick("borderStyle", {"border": True, "borderAndBezel": True}, False); mode = c.pick("trackingMode", {"selectOne": 0, "selectAny": 1, "momentary": 2, "momentaryAccelerator": 3}, 0); on = []; last = -1
    style = c.pick("style", {"rounded": 1, "automatic": 1, "texturedRounded": 2, "roundRect": 3, "texturedSquare": 4, "capsule": 5, "smallSquare": 6, "separated": 9}, None); need(style is not None, "a segmented control without a style was not measured")
    for i, e in enumerate(c.list("segments")):
        s = Read(e); v = []; w = s.num("width"); img = s.get("image"); cat = s.get("catalog"); s.get("alignment"); label = Local(s.text("label") or "", f"{c.e.get('id')}.ibShadowedLabels[{i}]"); empty = s.kid("label", "nil") is not None; picked = s.yes("selected"); sel = picked and mode < 2
        if picked and not sel and nib.fresh: last = i
        if w is not None: v.append(f("NSSegmentItemWidth", "double", w))
        if img: v.append(f("NSSegmentItemImage", "object", nib.image(img, cat)))
        if not empty: v.append(f("NSSegmentItemLabel", "object", nib.s(label)))
        tip = Local(e.get("toolTip") or "", f"{c.e.get('id')}.ibShadowedToolTips[{i}]")
        if tip: v.append(f("NSSegmentItemTooltip", "object", nib.s(tip)))
        if s.int("tag"): v.append(ival("NSSegmentItemTag", s.int("tag")))
        if sel: v.append(yn("NSSegmentItemSelected", True)); on.append(i)
        if not s.yes("enabled", True): v.append(yn("NSSegmentItemDisabled", True))
        v.append(ival("NSSegmentItemImageScaling", s.pick("imageScaling", {"proportionallyDown": 0, "axesIndependently": 1, "none": 2, "proportionallyUpOrDown": 3}, 0))); s.done(); items.append(O("NSSegmentItem", *v))
    need(len(on) < 2, "several selected segments were not measured"); k = on[0] if on else last
    cput(ival("NSCellFlags", i32(fields["NSCellFlags"][2] | border << 23 | (c.state != 0) << 31)), ival("NSSegmentStyle", style), ival("NSSegmentDistribution", c.pick("segmentDistribution", {"fit": 0, "fill": 1, "fillEqually": 2, "fillProportionally": 3}, 0)))
    if items: cput(f("NSSegmentImages", "object", nib.arr(items, "NSMutableArray")))
    if k: cput(ival("NSSelectedSegment", k))
    if mode: cput(ival("NSTrackingMode", mode))
    if style == 9: cput(ival("NSSegmentStyleSeparated", 1))
    if not border: cput(yn("NSIsNotBordered", True))
    q = r.kid("selectedSegmentBezelColor", "color")
    if q is not None: cput(f("NSSelectedSegmentBezelTintColor", "object", nib.color(q)))
    nib.close(c, co, fields); put(*ctl.values(), f("NSSubviews", "object", nib.arr([], "NSMutableArray")))


def level(nib, r, o, put):
    c, co, fields, cput, ctl = plain_cell(nib, r, o, "NSLevelIndicatorCell", 0); style = c.pick("levelIndicatorStyle", {"relevancy": 0, "continuousCapacity": 1, "discreteCapacity": 2, "rating": 3}, 0); c.get("tickMarkPosition"); r.yes("drawsTieredCapacityLevels")
    if c.ed: cput(ival("NSCellFlags", fields["NSCellFlags"][2] | 0x10200000))
    cput(f("NSMaxValue", "double", c.num("maxValue", 0.0)))
    for k, a in (("NSValue", "doubleValue"), ("NSMinValue", "minValue"), ("NSWarningValue", "warningValue"), ("NSCriticalValue", "criticalValue")):
        v = c.num(a, 0.0)
        if v and not ((nib.story or style == 3 and not nib.late) and k[2] in "WC"): cput(f(k, "double", v))
    for k, a in (("NSNumberOfTickMarks", "numberOfTickMarks"), ("NSNumberOfMajorTickMarks", "numberOfMajorTickMarks")):
        if c.int(a): cput(ival(k, c.int(a)))
    if style: cput(ival("NSIndicatorStyle", style))
    if r.pick("placeholderVisibility", {"automatic": 0, "always": 1}, 0): cput(ival("NSLevelIndicatorPlaceholderVisibility", 1))
    nib.close(c, co, fields); put(*ctl.values())


def date_picker(nib, r, o, put):
    c, co, fields, cput, ctl = nib.cell(r, o, "NSDatePickerCell"); need(not nib.story, "a date picker in a storyboard is not supported yet"); day = lambda k: (lambda e: None if e is None else O("NSDate", f("NS.time", "double", float(e.get("timeIntervalSinceReferenceDate")))))(c.kid(k, "date"))
    when, first, last = day("date"), day("minDate"), day("maxDate"); need(when is not None, "a date picker without a date shows the current time"); el = c.kid("datePickerElements"); need(el is not None, "a date picker without elements was not measured"); need(c.e.find("*[@key='timeZone']") is None and c.e.find("*[@key='locale']") is None, "the time zone or locale of a date picker is not supported yet")
    bits = {"year": 0xC0, "month": 0xC0, "day": 0x20, "hour": 0x0C, "minute": 0x0C, "second": 0x02, "timeZone": 0x10, "era": 0}; v = 0
    for k, x in el.attrib.items():
        if k != "key" and x == "YES": need(k in bits, f"unsupported {k} on <datePickerElements>"); v |= bits[k]
    cput(ival("NSCellFlags", i32(c.flags | c.pick("borderStyle", {"bezel": 0x400000, "border": 0x800000}, 0))), ival("NSCellFlags2", c.flags2), f("NSContents", "object", when), f("NSSupport", "object", nib.font(c.kid("font", "font"))), f("NSTimeInterval", "double", c.num("timeInterval", 0.0)), ival("NSDatePickerElements", v),
         *[f(k, "object", nib.color(q)) for k, d, q in (("NSBackgroundColor", "controlBackgroundColor", c.kid("backgroundColor", "color")), ("NSTextColor", "controlTextColor", c.kid("textColor", "color"))) if q is not None], yn("NSDatePickerUseCurrentDateDuringDecoding", c.yes("useCurrentDate")))
    kind = c.pick("datePickerStyle", {"textFieldAndStepper": None, "clockAndCalendar": 1, "textField": 0}, None)
    if kind is not None: cput(ival("NSDatePickerType", kind))
    if kind == 0: cput(yn("NSSuppressStepper", True))
    if c.pick("datePickerMode", {"single": 0, "range": 1}, 0): cput(ival("NSDatePickerMode", 1))
    if not c.yes("drawsBackground", True): cput(yn("NSDrawsBackground", False))
    for k, x in (("NSMinDate", first), ("NSMaxDate", last)):
        if x is not None: cput(f(k, "object", x))
    nib.close(c, co, fields); put(*ctl, yn("presentsCalendarOverlay", False))


def path_control(nib, r, o, put):
    c, co, fields, cput, ctl = nib.cell(r, o, "NSPathCell"); need(c.kid("url", "url") is None, "ibtool names the components of the URL of a path control after the startup volume of the Mac that runs it: not reproducible"); kinds = [text_of(x) for x in c.list("allowedTypes")]; style = c.pick("pathStyle", {"standard": 0, "navigationBar": 1, "popUp": 2}, 0)
    cput(ival("NSCellFlags", i32(c.flags | 0x200000 * (c.e.get("editable") == "YES"))), ival("NSCellFlags2", c.flags2), f("NSSupport", "object", nib.font(c.kid("font", "font"))), f("NSDelegate", "object", o))
    if style: cput(ival("NSPathStyle", style))
    if kinds: cput(f("NSAllowedTypes", "object", nib.strings(*kinds, cls="NSArray")))
    r.kid("backgroundColor", "color"); c.kid("backgroundColor", "color"); nib.close(c, co, fields); put(*ctl, f("NSDragTypes", "object", nib.strings("Apple URL pasteboard type", "NSFilenamesPboardType")))
    if r.yes("allowsExpansionToolTips"): put(yn("NSControlAllowsExpansionToolTips", True))


def bare_control(nib, r, size_=0, al=0, wd=0):
    """The control's fields of a class without a cell."""
    return [*([yn("NSEnabled", True)] if r.yes("enabled", True) else []), yn("NSAllowsLogicalLayoutDirection", nib.base), ival("NSControlSize", size_), yn("NSControlContinuous", False), yn("NSControlRefusesFirstResponder", False), yn("NSControlUsesSingleLineMode", False), ival("NSControlTextAlignment", al),
            ival("NSControlLineBreakMode", 0), ival("NSControlWritingDirection", wd), ival("NSControlSendActionMask", 4)]


def color_well(nib, r, o, put):
    r.get("colorWellStyle"); r.get("supportsAlpha"); q = r.kid("color", "color"); need(q is not None, "a colour well without a colour was not measured"); need(r.e.get("continuous") is None and r.e.get("alignment") is None, "continuous or alignment on <colorWell> was not measured")
    put(*bare_control(nib, r), f("NSSubviews", "object", nib.arr([], "NSMutableArray")), f("NSDragTypes", "object", nib.strings("NSColor pasteboard type")), f("NSColor", "object", nib.color(q)))
    if r.yes("bordered", True): put(yn("NSIsBordered", True))


def switch(nib, r, o, put):
    sz = r.pick("controlSize", {"regular": 0, "small": 1, "mini": 2}, 0); al = r.pick("alignment", ALIGN, 4); wd = r.pick("baseWritingDirection", {"natural": -1, "leftToRight": 0, "rightToLeft": 1}, -1)
    q = r.e.find("rect[@key='frame']")
    if not nib.story and not nib.late and q.get("doc-w") and tuple(float(q.get(a)) for a in ("doc-w", "doc-h")) != spot(r.e)[2:]: put(f("NSSubviews", "object", nib.arr([], "NSMutableArray")))
    put(*bare_control(nib, r, sz, al, wd), ival("NSUserInterfaceLayoutDirection", 0), f("NSControlContents", "object", nib.b.num(r.pick("state", {"on": 1, "off": 0}, 0))))


def progress(nib, r, o, put):
    turns = r.e.get("style") == "spinning"; ends = float(r.e.get("minValue", 0)), float(r.e.get("doubleValue", 0)); still = turns and r.e.get("indeterminate") == "YES" and ends == (0, 0)  # pg2: a regular one that only turns has no layer
    need(not turns or 0 not in ends or ends == (0, 0) or r.e.get("indeterminate") != "YES", "a spinning progress indicator with either a minimum or a value was not measured")
    if nib.story:  # a storyboard (e4b, 192 combinations at 14.0 and 15.0): every one has the layer, but a regular one that only turns, with the maximum 100
        if not (still and r.e.get("controlSize") in (None, "regular") and float(r.e.get("maxValue", 0)) == 100): put(yn("NSViewIsLayerTreeHost", True))
    elif not still and (turns or not (nib.late and r.e.get("indeterminate") == "YES" and float(r.e.get("maxValue", 0)) == 100)): put(yn("NSViewIsLayerTreeHost", True))
    if not nib.story and r.e.get("controlSize") in ("small", "mini") and not r.yes("wantsLayer"): put(yn("NSViewIsLayerTreeHost", True))  # e5-a: every small or mini one
    v, lo = r.num("doubleValue", 0.0), r.num("minValue", 0.0); r.yes("usesThreadedAnimation"); hi = r.num("maxValue"); need(hi is not None, "a progress indicator without a maximum was not measured")
    put(ival("NSpiFlags", 0x4004 | 2 * r.yes("indeterminate") | r.yes("bezeled", True) | r.pick("controlSize", {"regular": 0, "small": 256, "mini": 512}, 0) | r.pick("style", {"bar": 0, "spinning": 4096}, 0) | 8192 * (not r.yes("displayedWhenStopped", True))), f("NSMaxValue", "double", hi))
    if lo: put(f("NSMinValue", "double", lo))
    if max(v, lo): put(f("NSProgressIndicatorDoubleValue", "double", max(v, lo)))


STACK_ALIGN = {"top": (3, 1), "bottom": (4, 4), "centerY": (10, 3), "firstBaseline": (12, 2), "leading": (5, 1), "trailing": (6, 4), "centerX": (9, 3)}


def stack_view(nib, r, o, put):
    am = r.e.find("autoresizingMask"); need(nib.story or r.e.get("translatesAutoresizingMaskIntoConstraints") != "NO" or am is None or not any(am.attrib.get(k) == "YES" for k in am.attrib), "a stack view that has a mask of its own and does not translate it, which ibtool writes with a key of its own")
    need(not r.e.get("customClass"), "a stack view with a class of its own, whose containers ibtool writes in a rule that was not found")
    F = lambda k, v: f(k, "float", float(v)); how = r.pick("distribution", {"fill": 0, "fillEqually": 1, "fillProportionally": 2, "equalSpacing": 3, "equalCentering": 4, "gravityAreas": None}, None); al = r.pick("alignment", STACK_ALIGN, None); need(al is not None, "a stack view without an alignment was not measured")
    parts = [r.e.findall(k + "/*") for k in ("beginningViews", "middleViews", "endViews")]; [r.list(k) for k in ("beginningViews", "middleViews", "endViews", "customSpacing")]; flat = not any(parts); parts = [r.e.findall("subviews/*"), [], []] if flat else parts
    pri = [float(x.get("value")) for x in r.list("visibilityPriorities")]; ins = r.kid("edgeInsets", "edgeInsets"); kids = [[nib.view(c, o) for c in p] for p in parts]; every = [v for p in kids for v in p]
    put(ival("NSStackViewOrientation", r.pick("orientation", {"horizontal": 0, "vertical": 1}, 0)), ival("NSStackViewSecondaryAlignment", al[1]), ival("NSStackViewAlignment", al[0]), F("NSStackViewVerticalClippingResistance", r.get("verticalClippingResistancePriority", 1000)), F("NSStackViewHorizontalClippingResistance", r.get("horizontalClippingResistancePriority", 1000)),
        F("NSStackViewVerticalHugging", r.get("verticalStackHuggingPriority", 250)), F("NSStackViewHorizontalHugging", r.get("horizontalStackHuggingPriority", 250)), F("NSStackViewSpacing", r.get("spacing", 8)), *[F("NSStackViewEdgeInsets." + k, ins.get(k, 0) if ins is not None else 0) for k in ("top", "left", "right", "bottom")],
        yn("NSStackViewDetachesHiddenViews", r.yes("detachesHiddenViews")), yn("NSStackViewHasFlatViewHierarchy", True))
    if how is not None: put(ival("NSStackViewdistribution", how))
    if how in (None, 3): put(yn("NSStackViewHasEqualSpacing", how == 3))
    if every: put(f("NSSubviews", "object", nib.arr(every, "NSMutableArray")))
    for i, (k, vs) in enumerate(zip(("Beginning", "Middle", "End"), kids)):
        if not vs and (how is not None or flat and not every): continue
        first = sum(len(p) for p in kids[:i]); low = [(v, p) for v, p in zip(vs, pri[first:first + len(vs)]) if p != 1000]; need(len(low) < 2, "several views with a visibility priority were not measured")
        table = [f("NSStackViewContainerVisibilityPriorities", "nil")] if not low else [f("NSStackViewContainerVisibilityPriorities", "object", O("NSMapTable", ival("$0", 517), ival("$1", 0), f("$2", "object", low[0][0]), f("$3", "object", nib.b.num(low[0][1])), f("$4", "nil"), ival("NS.count", 1)))]
        put(f(f"NSStackView{k}Container", "object", O("NSStackViewContainer", f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil"), ival("NSvFlags", 256), f("NSFrameSize", "object", nib.s("{0, 0}")), yn("NSViewWantsBestResolutionOpenGLSurface", True), yn("NSDoNotTranslateAutoresizingMask", True), f("IBNSSafeAreaLayoutGuide", "nil"),
            f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0), f("NSStackViewContainerStackView", "object", o), f("NSStackViewContainerViewToCustomAfterSpaceMap", "nil"), *table, f("NSStackViewContainerNonDroppedViews", "object", nib.arr(vs, "NSMutableArray")))))


GRID_X = {"none": 1, "leading": 2, "trailing": 3, "center": 4, "fill": 5}
GRID_Y = {"none": 1, "top": 2, "bottom": 3, "center": 4, "fill": 5}
GRID_BASE = {"none": 1, "firstBaseline": 2, "lastBaseline": 3}
FLT_MIN = 1.1754943508222875e-38  # the size of a row or a column that has none of its own


def grid_view(nib, r, o, put):
    """A grid. The table holds the rows, then the columns, then each cell with its view. The views of hidden rows and columns are not subviews."""
    D = lambda k, v: f(k, "double", v)
    xp, yp, al = r.pick("xPlacement", GRID_X, 0), r.pick("yPlacement", GRID_Y, 0), r.pick("rowAlignment", GRID_BASE, 0); rs, cs = r.num("rowSpacing", 6.0), r.num("columnSpacing", 6.0)
    rows, cols, made, hid = r.list("rows"), r.list("columns"), {}, {}
    for e, row in [(e, True) for e in rows] + [(e, False) for e in cols]:
        need(e.tag == ("gridRow" if row else "gridColumn"), f"unsupported <{e.tag}> in <gridView>")
        q = Read(e); x = nib.add(nib.new(e, "NSGridRow" if row else "NSGridColumn"), o); made[e.get("id")] = x; a, b = ("top", "bottom") if row else ("leading", "trailing"); hid[e.get("id")] = q.yes("hidden")
        x.fields = [f("NSGrid_owningGrid", "object", o), *([ival("NSGrid_yPlacement", q.pick("yPlacement", GRID_Y, 0)), ival("NSGrid_alignment", q.pick("rowAlignment", GRID_BASE, 0))] if row else [ival("NSGrid_xPlacement", q.pick("xPlacement", GRID_X, 0))]),
                    D("NSGrid_height" if row else "NSGrid_width", q.num("height" if row else "width", FLT_MIN)), D(f"NSGrid_{a}Padding", q.num(a + "Padding", 0.0)), D(f"NSGrid_{b}Padding", q.num(b + "Padding", 0.0)), yn("NSGrid_hidden", hid[e.get("id")])]
        q.done()
    index = {c.get("id"): i for i, c in enumerate(cols)}; by_row = {e.get("id"): [] for e in rows}; seen = {}; shown = []
    for e in r.list("gridCells"):
        q = Read(e); row, col = q.get("row"), q.get("column"); need(row in by_row and col in made, "a grid cell outside its rows and columns"); body = q.kid("contentView"); head = q.get("headOfMergedCell"); x = nib.add(nib.new(e, "NSGridCell"), o); by_row[row].append((index[col], x))
        x.fields = [f("NSGrid_owningRow", "object", made[row]), f("NSGrid_owningColumn", "object", made[col]), f("NSGrid_mergeHead", "object", nib.ref(head)) if head else f("NSGrid_mergeHead", "nil"), ival("NSGrid_xPlacement", q.pick("xPlacement", GRID_X, 0)), ival("NSGrid_yPlacement", q.pick("yPlacement", GRID_Y, 0)),
                    ival("NSGrid_alignment", q.pick("rowAlignment", GRID_BASE, 0))]; q.done()
        if body is None: x.fields.append(f("NSGrid_content", "nil")); continue
        off = hid[row] or hid[col]; nib.off.update([body] if off else []); v = nib.view(body, None if off else o, parent=x); x.fields.append(f("NSGrid_content", "object", v))
        if not off: shown.append(v)
    for e in rows: made[e.get("id")].fields.append(f("NSGrid_cells", "object", nib.arr([x for _, x in sorted(by_row[e.get("id")], key=lambda t: t[0])], "NSMutableArray")))
    put(f("NSSubviews", "object", nib.arr(shown, "NSMutableArray")), D("NSGrid_rowSpacing", rs), D("NSGrid_columnSpacing", cs), ival("NSGrid_xPlacement", xp), ival("NSGrid_yPlacement", yp), ival("NSGrid_alignment", al),
        f("NSGrid_rows", "object", nib.arr([made[e.get("id")] for e in rows], "NSMutableArray")), f("NSGrid_columns", "object", nib.arr([made[e.get("id")] for e in cols], "NSMutableArray")))


def split_view(nib, r, o, put):
    kids = nib.subviews(r, o, put); style = r.pick("dividerStyle", {"thick": 0, "thin": 2, "paneSplitter": 3}, 0); hold = [(i, float(x.get("value"))) for i, x in enumerate(r.list("holdingPriorities"))]; hold = [q for q in hold if q[1] != 250]
    if r.yes("vertical"): put(yn("NSIsVertical", True))
    if style: put(ival("NSDividerStyle", style))
    if r.get("autosaveName"): put(f("NSAutosaveName", "object", nib.s(r.get("autosaveName"))))
    if not r.yes("arrangesAllSubviews", True): put(f("NSArrangedSubviews", "object", nib.arr(kids, "NSMutableArray")), yn("NSDoesNotArrangeAllSubviews", True))
    need(len(hold) < 2, "several holding priorities were not measured")
    if hold: put(f("NSHoldingPriorities", "object", nib.dict((nib.b.num(hold[0][0]), nib.b.num(hold[0][1])), cls="NSMutableDictionary")))


MATERIAL = {k: i for k, i in (("appearanceBased", 0), ("light", 1), ("dark", 2), ("titlebar", 3), ("selection", 4), ("menu", 5), ("popover", 6), ("sidebar", 7), ("mediumLight", 8), ("ultraDark", 9), ("headerView", 10), ("sheet", 11), ("windowBackground", 12), ("HUDWindow", 13), ("fullScreenUI", 15), ("toolTip", 17),
                              ("contentBackground", 18), ("underWindowBackground", 21), ("underPageBackground", 22))}


def effect_view(nib, r, o, put):
    nib.subviews(r, o, put); m = r.pick("material", MATERIAL, 0); mask = r.get("maskImage"); r.yes("emphasized")
    put(ival("NSVisualEffectViewBlendingMode", r.pick("blendingMode", {"behindWindow": 0, "withinWindow": 1}, 0)), ival("NSVisualEffectViewState", r.pick("state", {"followsWindowActiveState": 0, "active": 1, "inactive": 2}, 0)), f("NSVisualEffectViewMaskImage", "object", nib.image(mask)) if mask else f("NSVisualEffectViewMaskImage", "nil"),
        ival("NSVisualEffectViewMaterial", m), ival("IBVisualEffectViewExternalMaterial", m), ival("IBVisualEffectViewAppearanceType", r.pick("appearanceType", {"inheritedVibrantLight": 8}, 0)))


def box_of(v):
    """(x, y, width, height, hidden) of a view object."""
    d = {k: x for k, _, x in v.fields}; s = d.get("NSFrame") or d.get("NSFrameSize"); q = [float(x) for x in s.fields[0][2].decode().replace("{", "").replace("}", "").split(",")]
    return ((0.0, 0.0) if len(q) == 2 else tuple(q[:2])) + tuple(q[-2:]) + (bool(d.get("NSvFlags", 0) and d["NSvFlags"] < 0),)


def visual(a, b):
    """The order of two views in a key view loop: from the top down; views side by side (their heights overlap) from the left."""
    (ax, ay, aw, ah, _), (bx, by, bw, bh, _) = box_of(a), box_of(b)
    return -1 if ay >= by + bh else 1 if by >= ay + ah else (ax > bx) - (ax < bx)


def key_loop(page, tab):
    """The key view loop that ibtool writes inside a tab: every view below the page, each one's subviews in visual order, then back to the tab view."""
    def walk(v):
        yield v; subs = next((x for k, _, x in v.fields if k == "NSSubviews"), None)
        for c in sorted([x for k, _, x in subs.fields if k == "UINibEncoderEmptyKey"] if subs is not None else [], key=functools.cmp_to_key(visual)): yield from walk(c)
    order = list(walk(page)); order.append(tab)
    need(not any(v.cls in ("NSScrollView", "NSSplitView") for v in order), "the key view loop of a scroll view or split view inside a tab was not measured")
    for v, w in zip(order, order[1:]): set_key(v, w)


def set_key(v, w):
    """NSNextKeyView of a view; a view that has one keeps the place of the key."""
    if any(k == "NSNextKeyView" for k, *_ in v.fields): return
    at = max([i for i, (k, *_) in enumerate(v.fields) if VIEW.get(k, 99) < VIEW["NSNextKeyView"]], default=-1); v.fields.insert(at + 1, f("NSNextKeyView", "weak", w))


def tab_view(nib, r, o, put):
    font = r.kid("font", "font"); items = r.list("tabViewItems"); bare = not items and nib.story and r.e.get("key") == "tabView"  # the tab view of a tab view controller has no tabs of its own
    need(items or bare, "a tab view without tabs was not measured"); first = r.get("initialItem"); shown = next((e for e in items if e.get("id") == first), items[0] if items else None); out = []; S = nib.s; page = None
    need(nib.story or bare or shown is items[0], "an initial tab that is not the first, which ibtool writes with a key view in a rule that was not found")
    for e in items:
        q = Read(e); it = nib.add(nib.new(e, "NSTabViewItem"), o); ve = q.kid("view", "view"); need(ve is not None, "a tab without a view was not measured"); v = nib.view(ve, o if e is shown else None, parent=it); name = [f("NSIdentifier", "object", S(e.get("identifier")))] if e.get("identifier") else []; img = q.get("image"); cat = q.get("catalog")
        need(not img, "a tab with an image is not supported yet")
        it.fields = [*([] if nib.story else name), f("NSView", "object", v), *([f("NSLabel", "object", S(q.text("label", "")))] if q.text("label", "") or nib.story else []), f("NSColor", "object", nib.system("controlColor")), f("NSTabView", "object", o), *(name if nib.story else [])]; q.done(); out.append(it)
        if e is shown: page, now = v, it
    flags = r.pick("type", {"topTabsBezelBorder": 0, "leftTabsBezelBorder": 1, "bottomTabsBezelBorder": 2, "rightTabsBezelBorder": 3, "noTabsBezelBorder": 4, "noTabsLineBorder": 5, "noTabsNoBorder": 6}, 0) | r.pick("controlSize", {"regular": 0, "small": 1, "mini": 2, "large": 3}, 0) << 27
    put(f("NSSubviews", "object", nib.arr([page] * (not bare), "NSMutableArray")), f("NSTabViewItems", "object", nib.arr(out, "NSMutableArray")), *([] if bare else [f("NSSelectedTabViewItem", "object", now)]), f("NSFont", "object", nib.font(font) if font is not None and not small_message(font) else nib.plain(_S, 11.0, 3100)), ival("NSTvFlags", flags))
    if not nib.story: put(f("NSNextKeyView", "object", page)); key_loop(page, o)
    if r.yes("allowsTruncatedLabels", True): put(yn("NSAllowTruncatedLabels", True))
    if r.yes("drawsBackground", True): put(yn("NSDrawsBackground", True))


def spot(e):
    """The frame of an element: x, y, width, height."""
    q = e.find("rect[@key='frame']")
    return (0.0,) * 4 if q is None else tuple(float(q.get(k)) for k in ("x", "y", "width", "height"))


def insets(e): return "{%s, %s, %s, %s}" % tuple(n(e.get(k, 0)) for k in ("top", "left", "bottom", "right"))


BORDER = {"none": 0, "line": 1, "bezel": 2, "groove": 3}


def corner_place(nib, e, clip, table, head, bar, hides, has, tall):
    """The frame of the corner view beside a vertical scroller, one point wider than the scroller; None when it is hidden. With a header it follows the last layout. Without one it is no part of the scroll view
    and stays where the first layout put it, which used the document's sizes and showed a hiding scroller when a cell-based table had no room for two rows."""
    if head is not None:
        x, y, w, _ = spot(clip); shown = has and (tall or not hides and e.get("hasVerticalScroller") != "NO" or bar.get("hidden") != "YES") and not (hides and not tall)
        return (x + w, y, spot(bar)[2] + 1, spot(head)[3]) if shown else None
    if not has: return None
    w, h = aktile.loaded(e)[2:]; edge = aktile.BORDER[e.get("borderType") or "bezel"]
    if hides:
        if table.get("viewBased") == "YES": return None
        gap = table.find("size[@key='intercellSpacing']"); room = h - 2 * edge - 2 * (float(table.get("rowHeight") or 17) + (float(gap.get("height")) if gap is not None else 2.0))
        need(not 0 < room < 4, "a table with autohiding scrollers that has room for hardly more than two rows was not measured")
        if room > 0: return None
    return w - edge - 17, edge, 18.0, 28.0


def scroll_view(nib, r, o, put):
    S = nib.s; border = r.pick("borderType", BORDER, 2); hides = r.yes("autohidesScrollers"); has = [r.yes(k, True) for k in ("hasHorizontalScroller", "hasVerticalScroller")]; has[0] &= r.get("laid-out") is None; clip = r.kid("contentView", "clipView"); need(clip is not None, "a scroll view without a clip view")
    bars = [r.kid(k, "scroller") for k in ("horizontalScroller", "verticalScroller")]; need(None not in bars, "a scroll view without two scrollers was not measured"); head = r.kid("headerView", "tableHeaderView"); doc = next(iter(clip.findall("subviews/*")), None)
    r.get("horizontalScrollElasticity"); r.get("verticalScrollElasticity"); r.get("scrollsDynamically"); r.get("scrollerKnobStyle"); r.get("automaticallyAdjustsContentInsets")
    need(all(r.e.get(k) is None for k in ("magnification", "minMagnification", "maxMagnification")), "a scroll view with a magnification of its own is not supported yet")
    cw, ch = spot(clip)[2:]; dw, dh = spot(doc)[2:] if doc is not None else (0.0, 0.0); hh = spot(head)[3] if head is not None else 0.0; wide, tall = dw > cw, dh + hh > ch; own = r.kid("contentInsets", "edgeInsets"); bar_in = r.kid("scrollerInsets", "edgeInsets")
    need(own is None or all(float(own.get(k) or 0) == 0 for k in ("top", "left", "bottom", "right")), "a scroll view with content insets other than zero was not measured")  # d0948: zero insets of its own
    flags = 0x800 | border | has[1] << 4 | has[0] << 5 | tall << 6 | wide << 7 | hides << 9 | r.yes("usesPredominantAxisScrolling", True) << 16 | r.yes("allowsMagnification") << 19 | r.pick("findBarPosition", {"aboveContent": 0x20000, "belowContent": 0x40000}, 0x20000)
    flags += 0x100000 * (own is not None) + {"none": 0x4000, "allowed": 0x8000}.get(r.e.get("horizontalScrollElasticity"), 0) + {"none": 0x1000, "allowed": 0x2000}.get(r.e.get("verticalScrollElasticity"), 0)
    made = {}; clip_o = nib.new(clip, "NSClipView"); table = nib.new(doc, KINDS[doc.tag][0]) if doc is not None and doc.tag in ("tableView", "outlineView") else None; hc = O("NSClipView") if head is not None else None; corner = O("_NSCornerView") if table is not None else None
    nib.scrolls[clip] = (hh, wide, tall, (cw, ch), (dw, dh), corner)
    for e in r.e:
        if e is clip or e in bars: made[e] = nib.view(e, o)
        elif e is head: made[e] = nib.view(e, hc, parent=o); made[e].fields.append(f("NSTableView", "weak", table))
    subs = [clip_o]
    if head is not None:
        cx, cy = spot(clip)[:2]; h_o = made[head]
        hc.fields = [f("NSNextResponder", "weak", o), f("NSNibTouchBar", "nil"), ival("NSvFlags", 256), f("NSSubviews", "object", nib.arr([h_o], "NSMutableArray")), f("NSFrame", "object", S(frame(cx, cy, cw, hh))) if cx or cy else f("NSFrameSize", "object", S(size(cw, hh))), f("NSSuperview", "weak", o), f("NSNextKeyView", "object", h_o),
                     yn("NSViewWantsBestResolutionOpenGLSurface", True), f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0), f("NSDocView", "object", h_o), yn("NSAutomaticallyAdjustsContentInsets", True)]
        subs.append(hc)
    late_h = doc is not None and doc.tag in aktile.PLAIN and hides and has[0] and aktile.loaded(doc)[0] > 0 and sum(aktile.loaded(doc)[0::2]) > aktile.loaded(clip)[2]    # d0948: a document view that stands right of the origin and reaches past the clip view at first makes the scroll view add its horizontal scroller again, after the vertical one
    if not late_h: subs.append(made[bars[0]])
    if corner is not None:
        tail = [yn("NSViewWantsBestResolutionOpenGLSurface", True), f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0)]; at = corner_place(nib, r.e, clip, doc, head, bars[1], hides, has[1], tall)
        up = [f("NSNextResponder", "weak", o) if head is not None else f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil")]
        corner.fields = up + ([ival("NSvFlags", 256), f("NSFrame", "object", S(frame(*at)))] if at else [ival("NSvFlags", i32(0x80000100)), f("NSFrameSize", "object", S("{17, 28}"))]) + ([f("NSSuperview", "weak", o)] if head is not None else []) + tail
        if head is not None: subs.append(corner)
    subs.append(made[bars[1]])
    if late_h: subs.append(made[bars[0]])
    amounts = [r.num(k, 10.0) for k in ("horizontalPageScroll", "verticalPageScroll", "horizontalLineScroll", "verticalLineScroll")]
    if table is not None and nib.rows.get(table): amounts[2] = amounts[3] = nib.rows[table]
    put(f("NSSubviews", "object", nib.arr(subs, "NSMutableArray")), f("NSNextKeyView", "object", clip_o), ival("NSsFlags", flags), f("NSVScroller", "object", made[bars[1]]), f("NSHScroller", "object", made[bars[0]]), f("NSContentView", "object", clip_o),
        f("NSGestureRecognizers", "object", nib.arr([O("NSPanGestureRecognizer", f("NSGestureRecognizer.allowedTouchTypes", "int8", 1), f("NSGestureRecognizer.action", "object", S("_panWithGestureRecognizer:")), f("NSGestureRecognizer.target", "weak", o), f("NSGestureRecognizer.delegate", "weak", o),
            f("NSPanGestureRecognizer.buttonMask", "int8", 0), f("NSPanGestureRecognizer.numberOfTouchesRequired", "int8", 1))])), f("NSMinMagnification", "double", 0.25), f("NSMaxMagnification", "double", 4.0), f("NSMagnification", "double", 1.0))
    if amounts != [10.0] * 4: put(f("NSScrollAmts", "data", struct.pack(">4f", *amounts)))
    if own is not None: put(f("NSContentInsets", "object", S("{0, 0, 0, 0}")))
    if head is not None: put(f("NSHeaderClipView", "object", hc), f("NSCornerView", "object", corner))
    if bar_in is not None: put(f("NSScrollerInsets", "object", S(insets(bar_in))))


def clip_view(nib, r, o, put):
    hh, _, _, (cw, ch), _, corner = nib.scrolls[r.e]; subs = nib.subviews(r, o, put); need(len(subs) < 2, "a clip view with more than one view was not measured"); doc = r.e.find("subviews/*"); bg = r.kid("backgroundColor", "color"); own = r.kid("contentInsets", "edgeInsets")
    cf = 256 * r.yes("autoresizesSubviews", True) | {"none": 4096, "exterior": 8192}.get(r.e.get("focusRingType"), 0); need(own is None, "a clip view with content insets is not supported yet"); flags = 4 * r.yes("drawsBackground", True) | 2 * (not r.yes("copiesOnScroll", True)); put(*([ival("NSvFlags", cf)] if cf else []), yn("NSAutomaticallyAdjustsContentInsets", True))
    if subs: put(f("NSNextKeyView", "object", subs[0]), f("NSDocView", "object", subs[0]))
    if r.kid("backgroundColor", "nil") is None: put(f("NSBGColor", "object", nib.color(bg) if bg is not None else nib.system("controlBackgroundColor")))
    if doc is not None and doc.tag == "textView": put(f("NSCursor", "object", nib.cursor("{1, -1}", 0)))
    if flags: put(ival("NScvFlags", flags))
    if hh: put(f("NSBounds", "object", nib.s(frame(0.0, scrolled(nib.parent[r.e], nib.scrolls[r.e]) - hh, cw, ch))))


def scrolled(sv, state):
    """How far the first layout scrolls a cell-based table with a header that is higher than its clip view: by its header, to the end"""
    hh, _, tall, (cw, ch), (dw, dh), _ = state; doc = sv.find("clipView/subviews/*")
    if not (hh and tall and doc is not None and doc.tag in ("tableView", "outlineView") and doc.get("viewBased") != "YES" and sv.get("hasVerticalScroller") != "NO"): return 0.0
    need(ch >= hh and ch >= dh, "the value of the vertical scroller beside a table and its header in a low scroll view was not measured")
    return dh + hh - ch


def scroller(nib, r, o, put):
    sv = nib.parent[r.e]; so = nib.ref(sv.get("id")); hh, wide, tall, (cw, ch), (dw, dh), _ = nib.scrolls[sv.find("clipView")]; flat = r.yes("horizontal"); used = wide if flat else tall; v = r.num("doubleValue", 0.0); r.get("knobProportion"); doc = sv.find("clipView/subviews/*")
    has = sv.get("hasHorizontalScroller" if flat else "hasVerticalScroller") != "NO" and not (flat and sv.get("laid-out"))  # a collection view that was laid out has no horizontal scroller
    if doc is not None and (wide or tall or doc.tag in ("tableView", "outlineView") or aktile.loaded(sv)[2:] != spot(sv)[2:]): put(ival("NSvFlags", 256 if has and (used or sv.get("autohidesScrollers") != "YES") else i32(0x80000100)))  # each time it tiles, a scroll view shows and hides its scrollers itself
    left = nib.hpct.get(sv.find("clipView")) if flat else float(sv.get("laid-out", 0))
    cells = doc is not None and doc.tag in ("tableView", "outlineView") and doc.get("viewBased") != "YES"; row = nib.rows.get(nib.ref(doc.get("id"))) if cells else None; still = aktile.loaded(sv)[2:] == spot(sv)[2:]
    if cells and not flat and has and not used and not hh and sv.get("autohidesScrollers") == "YES" and ch < row + 28:  # the first layout gives the table one row and a header of 28 points, and shows the hiding scroller
        need(still, "the vertical scroller of a cell-based table that did not fit its first layout in a scroll view that changes was not measured"); left = ch / (row + 28)
    if not flat and has and scrolled(sv, nib.scrolls[sv.find("clipView")]): v = 1.0
    if v and sv.get("laid-out"): need(left, "the value of a scroller beside a collection view that was laid out was not measured"); v = 0.0
    if used and has: v = v if v == 1.0 and not flat and scrolled(sv, nib.scrolls[sv.find("clipView")]) else 0.0 if flat or doc.tag in ("textView", "tableView", "outlineView") else 1.0; put(yn("NSEnabled", True), f("NSPercent", "double", left or (cw / dw if flat else ch / (dh + hh))))
    elif used and not has: put(yn("NSEnabled", True))
    elif left: put(f("NSPercent", "double", left))
    if v: put(f("NSCurValue", "double", v))
    sz = r.pick("controlSize", {"regular": 0, "small": 256, "mini": 512}, 0) | flat
    if sz: put(ival("NSsFlags", sz))
    put(*[x for x in bare_control(nib, r) if x[0] != "NSEnabled"], f("NSControlAction", "object", nib.s("_doScroller:")), f("NSControlTarget", "weak", so), f("NSTarget", "weak", so), f("NSAction", "object", nib.s("_doScroller:")))


def header_view(nib, r, o, put): pass


def text_view(nib, r, o, put):
    S = nib.s; b = nib.b; ink, bg, caret = (r.kid(k, "color") for k in ("textColor", "backgroundColor", "insertionPointColor")); cat = nib.story and caret is not None and caret.get("colorSpace") == "catalog"; need(not cat or caret.get("catalog") == "System" and caret.get("name") in ("textColor", "controlTextColor", "textInsertionPointColor"), "this catalogue colour as the insertion point colour of a text view in a storyboard was not measured"); caret_nil = cat and caret.get("name") != "textInsertionPointColor"  # textColor and controlTextColor are lost (s2-y)
    sv = r.e
    for _ in range(3): sv = nib.parent.get(sv) if sv is not None else None
    big_ = r.kid("maxSize", "size")
    need(not (nib.story and big_ is not None and sv is not None and sv.tag == "scrollView" and float(big_.get("width")) < spot(sv)[2]), "a text view whose maximum width is less than its scroll view in a storyboard was not measured (ibtool writes the width of the scroll view)")
    need(ink is not None or r.yes("editable", True) or not r.yes("richText", True) or nib.story, "a rich text view that is not editable and has no text colour, which ibtool writes with a colour and another flag in a rule that was not found"); find = r.pick("findStyle", {"none": 0, "panel": 1, "bar": 2}, 0); w, h = spot(r.e)[2:]; big = r.kid("maxSize", "size"); r.kid("minSize", "size"); r.get("importsGraphics")
    bits = (("selectable", True, 1), ("editable", True, 2), ("richText", True, 4), ("fieldEditor", False, 0x10), ("usesFontPanel", False, 0x20), ("usesRuler", False, 0x40), ("continuousSpellChecking", False, 0x80), ("drawsBackground", True, 0x100), ("smartInsertDelete", False, 0x200), ("allowsUndo", False, 0x400),
            ("allowsDocumentBackgroundColorChange", False, 0x4000), ("grammarChecking", False, 0x8000), ("quoteSubstitution", False, 0x20000), ("linkDetection", False, 0x40000), ("dataDetection", False, 0xC00000), ("dashSubstitution", False, 0x1000000), ("textReplacement", False, 0x2000000), ("spellingCorrection", False, 0x4000000),
            ("incrementalSearchingEnabled", False, 0x40000000), ("usesInspectorBar", False, 0x80000000))
    # a storyboard turns grammar, quote, dash, replacement and correction on whatever the document says (s2-y)
    flags = 0x800 | sum(v for k, d, v in bits if r.yes(k, d)) | (0x2000 if find == 1 else 0) | 0x7028000 * nib.story; text = r.kid("textStorage", "attributedString"); need(r.kid("font", "font") is None and r.kid("textContainerInset") is None, "a font or an inset on a text view is not supported yet")
    lay = O("NSLayoutManager"); box = O("NSTextContainer", f("NSLayoutManager", "object", lay), f("NSTextLayoutManager", "nil"), f("NSTextView", "weak", o), f("NSWidth", "double", w), f("NSMinWidth", "double", 15.0), f("NSTCFlags", "int8", 1))
    store, styled, high = text_storage(nib, text); clip = nib.parent.get(r.e); ch = spot(clip)[3] if clip is not None and clip.tag == "clipView" and clip.find("rect[@key='frame']") is not None else None
    need(not styled or ch is not None and h > ch + 0.5 or high(w - 2) <= h, "a text that may be taller than its text view was not measured")
    lay.fields = [f("NSTextStorage", "object", store), f("NSTextContainers", "object", nib.arr([box], "NSMutableArray")), ival("NSLMFlags", 102 + 128 * r.yes("allowsNonContiguousLayout")), f("NSDelegate", "nil")]
    link = nib.dict(("NSColor", nib.system("linkColor")), ("NSCursor", nib.cursor("{8, -8}", 13)), ("NSUnderline", b.num(1))); chosen = nib.dict(("NSBackgroundColor", nib.system("selectedTextBackgroundColor")), ("NSColor", nib.system("selectedTextColor")))
    data = O("NSTextViewSharedData", yn("NSAutomaticTextCompletionDisabled", not r.yes("textCompletion", True)), ival("NSFlags", i32(flags)), ival("NSMoreFlags", 1 | 2 * (not r.yes("allowsCharacterPickerTouchBarItem", True))), f("NSTextCheckingTypes", "int8", 0), f("NSMarkedAttributes", "nil"),
             f("NSBackgroundColor", "object", nib.color(bg)) if bg is not None else f("NSBackgroundColor", "nil"), f("NSSelectedAttributes", "object", chosen), f("NSInsertionColor", *(("nil",) if caret_nil else ("object", nib.color(caret) if caret is not None else nib.system("textInsertionPointColor")))), f("NSLinkAttributes", "object", link),
             f("NSDefaultParagraphStyle", "nil"), f("NSTextFinder", "nil"), ival("NSPreferredTextFinderStyle", find), f("NSTextHighlightAttributes", "nil"), ival("NSWritingToolsFlags", 256))
    put(f("NSTextContainer", "object", box), f("NSSharedData", "object", data), ival("NSTVFlags", 0x84 | 2 * r.yes("verticallyResizable") | r.yes("horizontallyResizable")), f("NSDelegate", "nil"))
    if big is not None and (float(big.get("width")), float(big.get("height"))) != (w, h): put(f("NSMaxSize", "object", S(size(big.get("width"), big.get("height")))))
    if ink is not None and not styled: put(f("NSTextViewTextColor", "object", nib.color(ink)))

TEXT_KEYS = {"NSColor": "color", "NSUnderlineColor": "color", "NSFont": "font", "NSOriginalFont": "font", "NSParagraphStyle": "paragraphStyle", "NSUnderline": "integer", "NSLink": "url"}
BREAKS = {"wordWrapping": 0, "charWrapping": 1, "clipping": 2, "truncatingHead": 3, "truncatingTail": 4, "truncatingMiddle": 5}
TAB_KINDS = {"left": (0, 0), "right": (1, 1), "center": (2, 2), "natural": (4, 0)}  # AppKit's alignment and tab type
LATIN = {"\u2019", "\u2026"}  # measured with every font that was tried
HELVETICA = {"\u2014", "\u20ac", "\u2022", "\u2122", "\u00b0", "\u00a9"}


def paragraph_style(nib, e):
    """<paragraphStyle>: only what is measured; the fields stay in AppKit's order."""
    r = Read(e); b = nib.b; v = []; num = lambda k: r.num(k)
    al = r.pick("alignment", {"left": 0, "right": 1, "center": 2, "justified": 3, "natural": 4}, 0); br = r.pick("lineBreakMode", BREAKS, 0); need(r.pick("baseWritingDirection", {"natural": 0}, 0) == 0, "a writing direction in a paragraph style also writes a default paragraph style: not measured")
    if al: v.append(ival("NSAlignment", al))
    if br: v.append(ival("NSLineBreakMode", br))
    for key, k in (("lineSpacing", "NSLineSpacing"), ("paragraphSpacing", "NSParagraphSpacing"), ("headIndent", "NSHeadIndent"), ("firstLineHeadIndent", "NSFirstLineHeadIndent"), ("tailIndent", "NSTailIndent"),
                   ("minimumLineHeight", "NSMinLineHeight"), ("maximumLineHeight", "NSMaxLineHeight"), ("lineHeightMultiple", "NSLineHeightMultiple"), ("paragraphSpacingBefore", "NSParagraphSpacingBefore")):
        x = num(key)
        if x is not None: need(x != 0, f"a paragraph style with {key}=0 was not measured"); v.append(f(k, "double", x))
    t = num("tighteningFactorForTruncation"); t = 0.05 if t is None else t
    if t: v.append(f("NSTighteningFactorForTruncation", "double", f32(t)))
    stops = e.find("tabStops"); r.kids.add(("tabStops", None))
    if stops is None: v.append(f("NSTabStops", "nil"))
    else:
        tabs = []
        for x in stops:
            need(x.tag == "textTab" and len(x) == 1 and x[0].tag == "options" and not len(x[0]) and not x[0].attrib, "a tab stop with options was not measured")
            q = Read(x); a = q.pick("alignment", TAB_KINDS, (0, 0)); loc = float(q.get("location")); q.kids.add(("options", None)); q.done()
            tabs.append(nib.share("tab", a, loc, make=lambda: O("NSTextTab", *([ival("NSTextAlignment", a[0])] if a[0] else []), f("NSTabOptions", "object", b.empty("NSDictionary")), *([ival("NSType", a[1])] if a[1] else []), f("NSLocation", "double", loc))))
        v.append(f("NSTabStops", "object", nib.arr(tabs)))
    if r.yes("allowsDefaultTighteningForTruncation", True): v.append(ival("NSAllowsTighteningForTruncation", 1))
    r.done(); return O("NSParagraphStyle", *v)


def text_storage(nib, e):
    """The text of a text view as AppKit stores it: one dictionary of attributes, or the dictionaries and the lengths of their runs (as 7-bit groups).
    A paragraph has one paragraph style, the style of its first character."""
    b = nib.b; atoms = []; text = ""
    for fr in (e if e is not None else []):
        need(fr.tag == "fragment", f"unsupported <{fr.tag}> in <attributedString>"); r = Read(fr); body = r.kid("content", "string", "mutableString"); s = text_of(body) if body is not None else r.get("content", ""); at = fr.find("attributes"); r.kids.add(("attributes", None))
        need(at is not None, "a fragment without attributes was not measured"); r.done()
        need(all(c in "\n\t" or 32 <= ord(c) < 127 or c in LATIN or 0xa0 <= ord(c) < 0x100 or c in HELVETICA for c in s), "a character outside the measured set: ibtool may change the font")
        got = {}
        for a in at:
            k = a.get("key"); need(TEXT_KEYS.get(k) == a.tag and k not in got, f"unsupported <{a.tag} key={k}> in a text attribute")
            if a.tag == "paragraphStyle": got[k] = ("ps", ET_key(a), a)
            elif a.tag in ("font", "color"): got[k] = (a.tag, tuple(sorted((x, y) for x, y in a.attrib.items() if x != "key")), a)
            elif a.tag == "integer": got[k] = ("int", int(a.get("value")), a)
            else: got[k] = ("url", a.get("string"), a)
        if "NSFont" not in got: got["NSFont"] = ("font", (("name", "Helvetica"), ("size", "12")), None)
        for piece in s.splitlines(keepends=True) if s else []: atoms.append((piece, got)); text += piece
    para = None; runs = []
    for piece, got in atoms:
        want = dict(got)
        if para is None: para = got.get("NSParagraphStyle")
        if para is not None: want["NSParagraphStyle"] = para
        else: need("NSParagraphStyle" not in got, "a paragraph style that does not start its paragraph was not measured")
        runs.append((len(piece.encode("utf-16-le")) // 2, tuple(sorted((k, v[0], v[1]) for k, v in want.items())), want))
        if piece.endswith("\n"): para = None
    info = bytearray(); uniq = []
    for n, key, got in runs:
        if uniq and uniq[-1][1] == key: uniq[-1][0] += n
        else: uniq.append([n, key, got])
    made = {}
    for n, key, got in uniq:
        if key not in made: made[key] = text_dict(nib, got)
    order = list(dict.fromkeys(k for _, k, _ in uniq))
    fields = [f("NSString", "object", O("NSMutableString", f("NS.bytes", "data", text.encode())))]
    if len(order) == 1: fields.append(f("NSAttributes", "object", made[order[0]]))
    elif order:
        fields.append(f("NSAttributes", "object", b.arr([made[k] for k in order])))
        for n, key, _ in uniq:
            for x in (n, order.index(key)): info += varint(x)
        fields.append(f("NSAttributeInfo", "object", O("NSMutableData", f("NS.bytes", "data", bytes(info)))))
    return O("NSTextStorage", *fields, f("NSDelegate", "nil")), bool(order), bound(runs, text)


def bound(runs, text):
    """A generous upper bound of the height of the text in a container 100 points wide, for the 'taller than the view' check: 0.5 em for each character, 1.2 em for each line (an estimate: a tall text makes ibtool change the frame and write NSMinSize, which was measured on texts several lines too tall)."""
    z = max([float(v[2].get("size", 12)) for _, _, got in runs for k, v in got.items() if k == "NSFont" and v[2] is not None] or [12.0])
    m = max([float(v[2].get("lineHeightMultiple", 1)) for _, _, got in runs for k, v in got.items() if k == "NSParagraphStyle"] or [1.0])
    extra = max([sum(float(v[2].get(a, 0)) for a in ("lineSpacing", "paragraphSpacing", "paragraphSpacingBefore", "minimumLineHeight")) for _, _, got in runs for k, v in got.items() if k == "NSParagraphStyle"] or [0.0])
    return lambda width: sum(max(1, math.ceil(len(p) * 0.5 * z / max(width, 1))) * (1.2 * z * m + extra) for p in text.split("\n"))


def ET_key(e): return (tuple(sorted(e.attrib.items())), tuple(ET_key(c) for c in e), (e.text or "").strip())


def varint(x):
    out = bytearray()
    while x >= 0x80: out.append(x & 0x7f | 0x80); x >>= 7
    return out + bytes([x])


def text_dict(nib, got):
    """One dictionary of attributes (shared by value in the whole nib), its keys in alphabetical order."""
    def make():
        pairs = []
        for k in sorted(got):
            kind, _, a = got[k]
            if kind == "color": v = nib.color(a)
            elif kind == "font":
                v = nib.font(a, control=True) if a is not None else nib.plain("Helvetica", 12.0, 16)
            elif kind == "ps": v = paragraph_style(nib, a)
            elif kind == "int": v = nib.b.num(got[k][1])
            else: v = O("NSURL", f("NS.base", "nil"), f("NS.relative", "object", nib.s(got[k][1])))
            pairs.append((k, v))
        return nib.dict(*pairs)
    return nib.share("text", tuple(sorted((k, v[0], v[1]) for k, v in got.items())), make=make)


DATA_CELLS = {"textFieldCell": "text_field", "buttonCell": "button", "popUpButtonCell": "pop_up", "comboBoxCell": "combo_box", "imageCell": "image_view", "levelIndicatorCell": "level", "sliderCell": "slider", "datePickerCell": "date_picker", "searchFieldCell": "search_field", "segmentedCell": "segments", "stepperCell": "stepper"}
TABLE_STYLE = {"automatic": 0, "fullWidth": 1, "inset": 2, "sourceList": 3, "plain": 4}


def table_view(nib, r, o, put):
    S = nib.s; b = nib.b; tree = r.e.tag == "outlineView"; clip = nib.parent[nib.parent[r.e]]; need(clip in nib.scrolls, "a table outside a scroll view is not supported yet"); sv = nib.parent[clip]; hh, wide, tall, (cw, ch), _, corner = nib.scrolls[clip]
    ident = r.e.get("identifier"); need(ident is None or sum(1 for e in nib.parent if e.tag in ("tableView", "outlineView") and e.get("identifier") == ident) < 2, "tables that share an identifier were not measured")    # tl-m000: ibtool warns and drops their outlets
    style = r.pick("tableStyle", TABLE_STYLE, 0); light = r.pick("selectionHighlightStyle", {"regular": 0, "none": -1, "sourceList": 1}, 0); side = light == 1 or style == 3
    if light == 1 and style: style = 3  # the source list highlight wins
    gap = r.kid("intercellSpacing", "size"); gw, gh = (float(gap.get(k)) for k in ("width", "height")) if gap is not None else (0.0, 0.0); based = r.yes("viewBased"); cols, cells = [], []; look = r.get("columnAutoresizingStyle")
    if r.e.get("enabled") == "NO":  # the cells of a disabled table are disabled
        for ce in r.e.iterfind("tableColumns/tableColumn"):
            for k in ("headerCell", "dataCell"):
                for cell in ce.findall(f"*[@key='{k}']"): cell.set("enabled", cell.get("enabled", "NO"))
    for i, ce in enumerate(r.list("tableColumns")):
        c = Read(ce); co = nib.add(nib.new(ce, "NSTableColumn"), o); name = ce.get("identifier") or f"AutomaticTableColumnIdentifier.{i}"; hd, dc, mk, so = c.kid("headerCell", "tableHeaderCell"), c.kid("dataCell"), c.kid("resizingMask", "tableColumnResizingMask"), c.kid("sortDescriptorPrototype", "sortDescriptor")
        need(hd is not None and dc is not None, "a table column without a header cell or a data cell was not measured"); need(dc.tag in DATA_CELLS, f"unsupported <{dc.tag}> as a data cell"); shim = Read(ce, owner=co); shim.kid = lambda key, *tags, dc=dc: dc if key == "cell" else None; got = {}
        shim.get = lambda name, default=None: default; globals()[DATA_CELLS[dc.tag]](nib, shim, o, lambda *fs: got.update({x[0]: x for x in fs}))
        m = 0 if mk is None else (mk.get("resizeWithTable") == "YES") | 2 * (mk.get("userResizable") == "YES")
        co.fields = [f("NSIdentifier", "object", S(name)), f("NSWidth", "double", c.num("width")), f("NSMinWidth", "double", c.num("minWidth", 10.0)), f("NSMaxWidth", "double", c.num("maxWidth", 3.4028234663852886e+38)), f("NSHeaderCell", "object", header_cell(nib, hd)), f("NSDataCell", "object", nib.ref(dc.get("id"))),
            *([ival("NSResizingMask", m), yn("NSIsResizeable", True)] if m else []), *([yn("NSIsEditable", True)] if c.yes("editable", True) else []), f("NSTableView", "weak", o), *([yn("NSHidden", True)] if c.yes("hidden") else []), *([f("NSHeaderToolTip", "object", S(c.get("headerToolTip")))] if c.get("headerToolTip") else [])]
        if so is not None:
            q = Read(so); co.fields.append(f("NSSortDescriptorPrototype", "object", O("NSSortDescriptor", f("NSKey", "object", S(q.get("sortKey"))) if q.get("sortKey") else f("NSKey", "nil"), yn("NSAscending", q.yes("ascending", True)), f("NSSelector", "object", S(q.get("selector"))) if q.get("selector") else f("NSSelector", "nil"), yn("NSReverseNullOrder", False)))); q.done()
        for v in c.list("prototypeCellViews"):
            if not (nib.story and nib.scope is None): nib.view(v, None, parent=co)  # a storyboard keeps the cell in the nib of the table only
            cells.append((v.get("identifier") or name, v, i))
        c.done(); cols.append((co, ce, c.num("width"), c.yes("hidden")))
    border = BORDER[sv.get("borderType", "bezel")]; pad = gw if style == 4 else 12.0 if style == 1 or not style and light != 1 and border else 32.0; vis = [float(math.floor(w + 0.5)) for _, _, w, hid in cols if not hid]; slack = cw - sum(vis) - max(len(vis) - 1, 0) * gw
    dw = nib.scrolls[clip][4][0]
    if not style and light != 1 and border:  # an automatic table is laid out as inset first (the slack 32), then with the slack 12
        if wide and nib.late and not nib.story: pad = 32.0
        elif wide and nib.story and not nib.late: nib.hpct[clip] = cw / (dw - 20)
        elif not wide: nib.hpct[clip] = aktile.knob(sv, nib.story, nib.late)
    elif not wide: nib.hpct[clip] = aktile.knob(sv, nib.story, nib.late)  # a table that did not fit its clip view at first leaves its NSPercent there too
    bits = (("columnReordering", True, 1 << 31), ("columnResizing", True, 1 << 30), ("emptySelection", True, 1 << 28), ("multipleSelection", True, 1 << 27), ("columnSelection", False, 1 << 26), ("autosaveColumns", True, 1 << 24), ("alternatingRowBackgroundColors", False, 1 << 23))
    grid = r.kid("gridStyleMask", "tableViewGridLines"); g = 0 if grid is None else sum(v for k, v in (("vertical", 1), ("horizontal", 2), ("dashed", 8)) if grid.get(k) == "YES")
    flags = 1 << 25 | sum(v for k, d, v in bits if r.yes(k, d)) | bool(g) << 29 | (look in (None, "uniform")) << 15 | (0x400000 if slack == pad else 0x200000 if slack > pad else 0x600000)
    rs = r.pick("rowSizeStyle", {"automatic": 0, "custom": 0, "systemDefault": -1, "small": 1, "medium": 2, "large": 3}, 0); r.get("rowHeight"); row = aktile.row_height(r.e, nib.story, nib.late)
    if rs:
        row = {-1: 32.0, 1: 24.0, 2: 32.0, 3: 40.0}[rs] if side else 17.0 if style == 4 else 24.0
        if rs == -1 and side: gh = 0.0
    nib.rows[o] = row + gh
    if rs == -1 and side and nib.late and not nib.story:  # for macOS 15 a XIB's source list of the system's row size scrolls by the document's row height (l15-x c069)
        line = float(r.get("rowHeight") or 0) + gh; need(line == float(sv.get("verticalLineScroll") or 10), "a source list of the system's row size whose line scroll is not its row height was not measured"); nib.rows[o] = line
    need(not (tree and r.get("rowSizeStyle") == "automatic" and light == 1 and r.e.get("rowHeight") and r.e.get("indentationPerLevel") == "16"), "the row height of a source list outline with an automatic row size, a row height of its own and an indentation of 16 was not found")
    head = r.get("headerView"); need(head is None or head in nib.el, "a table whose header view is missing")
    need(not (based and sv.get("autohidesScrollers") == "YES" and ch < 2 * (row + gh)), "a view-based table with autohiding scrollers in a scroll view that is lower than two rows: ibtool decides there from its rows whether the scrollers show")
    put(*[x for x in bare_control(nib, r) if x[0] != "NSControlSendActionMask"], ival("NSControlSendActionMask", 0), *([yn("NSControlAllowsExpansionToolTips", True)] if r.yes("allowsExpansionToolTips") else []), f("NSCornerView", "object", corner), f("NSTableColumns", "object", nib.arr([q[0] for q in cols], "NSMutableArray")),
        f("NSIntercellSpacingWidth", "double", gw), f("NSIntercellSpacingHeight", "double", gh), f("NSBackgroundColor", "object", nib.color(r.kid("backgroundColor", "color"))), f("NSGridColor", "object", grid_color(nib, r.kid("gridColor", "color"))), f("NSRowHeight", "double", row), ival("NSTvFlags", i32(flags)),
        f("NSDelegate", "nil"), f("NSDataSource", "nil"), ival("NSColumnAutoresizingStyle", {None: 1, "none": 0, "uniform": 1, "sequential": 2, "reverseSequential": 3, "lastColumnOnly": 4, "firstColumnOnly": 5}[look]), f("NSDraggingSourceMaskForLocal", "int64", -1), ival("NSDraggingSourceMaskForNonLocal", 0),
        yn("NSAllowsTypeSelect", r.yes("typeSelect", True)), ival("NSTableViewDraggingDestinationStyle", int(side)), ival("NSTableViewGroupRowStyle", 1))
    if head: put(f("NSHeaderView", "object", nib.ref(head)))
    am = r.e.find("autoresizingMask"); put(ival("NSvFlags", 274 | i32((1 << 31) * (r.e.get("hidden") == "YES")) | {"none": 4096, "exterior": 8192}.get(r.e.get("focusRingType"), 0)))  # a scroll view makes its table as wide and high as it can be
    if g: put(ival("NSGridStyleMask", g))
    if style: put(ival("NSTableViewStyle", style))
    if light: put(ival("NSTableViewSelectionHighlightStyle", light))
    if rs: put(ival("NSTableViewRowSizeStyle", rs))
    if r.yes("usesAutomaticRowHeights"): put(yn("NSTableViewUseARH", True))
    if not r.yes("floatsGroupRows", True): put(yn("NSTableViewShouldFloatGroupRows", False))
    if r.get("autosaveName"): put(f("NSAutosaveName", "object", S(r.get("autosaveName"))))
    if based and cells:
        stays = nib.late and not nib.story  # nothing lays the table out again, so its cells stand where the tiling put them
        nibs = {k: nib.nested(v, k, 10.0 if not style and light != 1 and border and i and not stays and (all(ce.get("doc-width", ce.get("width")) == ce.get("width") or float(ce.get("doc-width")) == float(ce.get("width")) for _, ce, _, _ in cols) or aktile.pushed(sv, nib.story, nib.late)) else 0.0) for k, v, i in cells}; need(len(nibs) == len(cells), "two reusable cells with one identifier")
        put(f("NSTableViewArchivedReusableViewsKey", "object", nib.dict(*sorted(nibs.items()), cls="NSMutableDictionary")), f("NSSubviews", "object", nib.arr([], "NSMutableArray")))
    if tree:
        ind = r.num("indentationPerLevel", 0.0); lead = r.get("outlineTableColumn"); need(lead is None or lead == cols[0][1].get("id"), "an outline whose outline column is not the first one was not measured")
        if not r.yes("autoresizesOutlineColumn"): put(yn("NSOutlineViewAutoresizesOutlineColumnKey", False))
        if ind != (16.0 if style == 4 else 13.0): put(f("NSOutlineViewIndentationPerLevelKey", "float", ind))
        if not r.yes("indentationMarkerFollowsCell", True): put(yn("NSOutlineViewIndentationMarkerFollowsCellKey", False))
        if r.yes("autosaveExpandedItems"): put(yn("NSOutlineViewAutosaveExpandedItemsKey", True))
        put(yn("NSOutineViewStronglyReferencesItems", True))


def header_cell(nib, e):
    c = Read(e); S = nib.s; c.get("lineBreakMode"); c.get("borderStyle"); c.kid("font", "font"); al = c.pick("alignment", ALIGN, 4); bg, ink = c.kid("backgroundColor", "color"), c.kid("textColor", "color"); own = bg is not None and bg.get("colorSpace") == "calibratedWhite" and float(bg.get("alpha", 1)) == 1
    bc = nib.color(bg)
    if own: bc = O("NSColor", *bc.fields)  # its own grey is written again for every cell
    o = O("NSTableHeaderCell", ival("NSCellFlags", 0x04800040 | (not c.yes("enabled", True)) << 29), ival("NSCellFlags2", ALIGN_CELL[al] << 26 | 0x800), f("NSContents", "object", S(Local(c.text("title", ""), f"{nib.parent[e].get('id')}.headerCell.title"))), f("NSSupport", "object", nib.styled(*STYLES["subheadline"])), f("NSBackgroundColor", "object", bc), f("NSTextColor", "object", nib.color(ink)))
    c.done()
    return o


def collection_view(nib, r, o, put):
    """A collection view with a flow layout. Spacings of 10 and items of 50 x 50 are the defaults that ibtool leaves out."""
    b, S = nib.b, nib.s; le = r.kid("collectionViewLayout", "collectionViewFlowLayout"); need(le is not None, "a collection view without a flow layout is not supported yet"); q = Read(le); lay = nib.add(nib.new(le, "NSCollectionViewFlowLayout"), o); v = []
    for k, a in (("NSInteritemSpacing", "minimumInteritemSpacing"), ("NSLineSpacing", "minimumLineSpacing")):
        g = q.num(a, 0.0)
        if g != 10: v.append(f(k, "float", g))
    it, ins = q.kid("itemSize", "size"), q.kid("sectionInset", "edgeInsets"); need(it is not None, "a flow layout without an item size was not measured"); it = float(it.get("width")), float(it.get("height"))
    if it != (50, 50): v.append(f("NSItemSize", "object", O("NSValue", f("NS.special", "int8", 2), f("NS.sizeval", "object", S(size(*it))))))
    if ins is not None: v.append(f("NSSectionInset", "object", O("NSValue", f("NS.special", "int8", 12), *[f("NS.edgeval." + k, "double", float(ins.get(k, 0))) for k in ("top", "left", "bottom", "right")])))
    for k, a in (("NSSectionHeadersPinToVisibleBounds", "sectionHeadersPinToVisibleBounds"), ("NSSectionFootersPinToVisibleBounds", "sectionFootersPinToVisibleBounds")):
        if q.yes(a): v.append(yn(k, True))
    q.done(); lay.fields = v; on, many = r.yes("selectable"), r.yes("allowsMultipleSelection"); need(on or not many, "multiple selection in a collection view that is not selectable was not measured")
    looks = [r.kid(k, "color") for k in ("primaryBackgroundColor", "secondaryBackgroundColor")]; need(looks[0] is not None, "a collection view without a background colour was not measured")
    core = O("_NSCollectionViewCore", f("UICollectionLayout", "object", lay), *([] if on else [yn("UIAllowsSelection", False)]), *([yn("UIAllowsMultipleSelection", True)] if many else []))
    back = nib.parent[nib.parent[r.e]].find("color[@key='backgroundColor']"); back = "controlBackgroundColor" if back is None else back.get("name"); need(back in ("controlColor", "controlBackgroundColor", "textBackgroundColor", "windowBackgroundColor", "underPageBackgroundColor"), "a collection view in a clip view with this background colour was not measured")
    if back == "controlColor": put(f("NSSubviews", "object", nib.arr([], "NSMutableArray")))  # the only one of these colours that is not opaque
    put(f("NSCollectionViewCore", "object", core), f("NSMinGridSize", "object", S("{0, 0}")), f("NSMaxGridSize", "object", S("{0, 0}")), ival("NSMaxNumberOfGridRows", 0), ival("NSMaxNumberOfGridColumns", 0), f("NSBackgroundColors", "object", nib.arr([nib.color(c) for c in looks if c is not None])),
        *([yn("NSSelectable", True)] if on else []), *([yn("NSAllowsMultipleSelection", True)] if many else []), f("NSDraggingSourceMaskForLocal", "int64", -1), ival("NSDraggingSourceMaskForNonLocal", 0))


def matrix(nib, r, o, put):
    """A matrix of radio buttons: the prototype and the cells are button cells that no control owns."""
    proto = r.kid("prototype", "buttonCell"); need(proto is not None and proto.get("type") == "radio", "a matrix whose prototype is not a radio button was not measured"); cols = r.e.find("cells"); r.kids.add(("cells", None))
    need(cols is not None and len(cols) and all(c.tag == "column" for c in cols), "a matrix without cells was not measured")
    rows = len(cols[0]); need(all(len(c) == rows for c in cols) and rows, "a matrix with columns of different lengths was not measured")
    for a in ("enabled", "drawsCellBackground", "cellBackgroundColor", "prototype"): need(r.e.get(a) is None, f"unsupported attribute {a} on <matrix>")
    cell = lambda e, listed: matrix_cell(nib, e, o, listed)
    protoc = cell(proto, True); made = {}
    for ci, col in enumerate(cols):
        for ri, e in enumerate(col): made[ri, ci] = cell(e, True)
    mode = r.pick("mode", {"track": 0, "highlight": 0x80000000, "radio": 0x40000000, "list": 0x20000000}, 0x40000000)
    flags = 0x800000 * r.yes("autosizesCells", True) | mode | 0x04000000 * r.yes("selectionByRect", True) | 0x10000000 * r.yes("allowsEmptySelection", True) | 0x01000000 * r.yes("drawsBackground")
    cs, sp = r.kid("cellSize", "size"), r.kid("intercellSpacing", "size"); need(cs is not None and sp is not None, "a matrix without a cell size or spacing was not measured")
    bg = r.kid("backgroundColor", "color"); need(bg is not None, "a matrix without a background colour was not measured"); bg = nib.color(bg)
    ac = r.get("autorecalculatesCellSize"); need(ac in (None, "YES"), "autorecalculatesCellSize=NO on a <matrix> was not measured")
    base = O("NSActionCell", ival("NSCellFlags", 32), ival("NSCellFlags2", 8192))
    put(yn("NSEnabled", True), f("NSCell", "object", base), yn("NSCellIsDiscardable", True), yn("NSAllowsLogicalLayoutDirection", nib.base), ival("NSControlSize", 0), yn("NSControlContinuous", False), yn("NSControlRefusesFirstResponder", False), yn("NSControlUsesSingleLineMode", False),
        *[ival("NSControl" + k, 0) for k in ("TextAlignment", "LineBreakMode", "WritingDirection", "SendActionMask")], ival("NSNumRows", rows), ival("NSNumCols", len(cols)), f("NSCells", "object", nib.arr([made[ri, ci] for ri in range(rows) for ci in range(len(cols))], "NSMutableArray")),
        f("NSCellSize", "object", nib.s(size(cs.get("width"), cs.get("height")))), f("NSIntercellSpacing", "object", nib.s(size(sp.get("width"), sp.get("height")))), ival("NSMatrixFlags", i32(flags)), f("NSCellClass", "object", nib.s("NSActionCell")), f("NSProtoCell", "object", protoc),
        ival("NSSelectedRow", -1), ival("NSSelectedCol", -1), f("NSBackgroundColor", "object", bg), f("NSCellBackgroundColor", "object", bg))
    if ac: put(yn("NSAutorecalculatesCellSize", True))


def matrix_cell(nib, e, parent, listed):
    c, co, fields, cput, ctl = nib.cell(e, None, "NSButtonCell", parent=parent, listed=listed); kind = c.get("type"); mixed = c.yes("allowsMixedState"); own = kind in ("check", "radio") and c.get("image") is None and toggles(c)
    need(kind == "radio" and not mixed and c.get("image") is None and c.get("alternateImage") is None, "a matrix cell that is not a plain radio button was not measured")
    flags, flags2, bz, aux = nib.button_bits(c, own)
    cput(ival("NSCellFlags", i32(c.flags)), ival("NSCellFlags2", i32(c.flags2)), f("NSContents", "object", nib.s(c.text("title", ""))), f("NSSupport", "object", nib.button_font(c, bz)), ival("NSButtonFlags", flags), ival("NSButtonFlags2", flags2), ival("NSBezelStyle", bz),
         f("NSAlternateContents", "object", nib.s(c.text("alternateTitle", ""))), f("NSKeyEquivalent", "object", nib.s(c.text("keyEquivalent", ""))), ival("NSPeriodicDelay", 400), ival("NSPeriodicInterval", 75), ival("NSAuxButtonType", aux),
         f("NSAlternateImage", "object", nib.share("source", kind, make=lambda: O("NSButtonImageSource", f("NSImageName", "object", nib.s("NSRadioButton"))))))
    return nib.close(c, co, fields)


WK_TYPES = ("Apple HTML pasteboard type", "Apple PDF pasteboard type", "Apple URL pasteboard type", "Apple Web Archive pasteboard type", "Apple WebKit dummy pasteboard type", "Apple files promise pasteboard type", "NSColor pasteboard type", "NSFilenamesPboardType",
            "NSStringPboardType", "NeXT RTFD pasteboard type", "NeXT Rich Text Format v1.0 pasteboard type", "NeXT TIFF v4.0 pasteboard type", "WebURLsWithTitlesPboardType", "com.apple.webarchive", "public.png", "public.url", "public.url-name")


def web_view(nib, r, o, put):
    """A <wkWebView>: the web view with its flipped content view, the pan recognisers (three in a storyboard before macOS 15) and the configuration. The audiovisual media types change nothing in the nib."""
    w, h = spot(r.e)[2:]; S = nib.s
    flipped = O("WKFlippedView", f("NSNextResponder", "weak", o), f("NSNibTouchBar", "nil"), ival("NSvFlags", 274), f("NSFrameSize", "object", S(size(w, h))), f("NSSuperview", "weak", o), yn("NSViewIsLayerTreeHost", True), yn("NSViewWantsBestResolutionOpenGLSurface", True),
                yn("NSViewClipsToBoundsKeyName", True), f("IBNSSafeAreaLayoutGuide", "nil"), f("IBNSLayoutMarginsGuide", "nil"), f("IBNSClipsToBounds", "int8", 0))
    act = S("panGestureRecognized:"); pan = lambda *more: O("NSPanGestureRecognizer", yn("NSGestureRecognizer.disabled", True), yn("NSGestureRecognizer.delaysPrimaryMouseButtonEvents", True), f("NSGestureRecognizer.action", "object", act), *more, f("NSPanGestureRecognizer.numberOfTouchesRequired", "int8", 1))
    tail = (f("NSGestureRecognizer.target", "nil"), f("NSGestureRecognizer.delegate", "nil"))
    cfg = r.kid("configuration", "wkWebViewConfiguration"); need(cfg is not None, "a <wkWebView> without a configuration was not measured"); c = Read(cfg); pr = c.kid("preferences", "wkPreferences"); need(pr is not None, "a <wkWebView> without preferences was not measured")
    av = c.kid("mediaTypesRequiringUserActionForPlayback", "audiovisualMediaTypes"); air = c.yes("allowsAirPlayForMediaPlayback", True); p = Read(pr)
    if av is not None: a = Read(av); [a.get(k) for k in ("none", "audio", "video", "all")]; a.done()
    mfs = p.num("minimumFontSize", 0.0); jw = p.yes("javaScriptCanOpenWindowsAutomatically", True); js = p.yes("javaScriptEnabled", True); c.done(); p.done()
    conf = O("WKWebViewConfiguration", f("processPool", "object", O("WKProcessPool")), f("preferences", "object", O("WKPreferences", f("minimumFontSize", "double", mfs), yn("javaScriptCanOpenWindowsAutomatically", jw), yn("javaScriptEnabled", js), yn("shouldPrintBackgrounds", False), yn("tabFocusesLinks", False), yn("textInteractionEnabled", True))),
             f("userContentController", "object", O("WKUserContentController")), f("websiteDataStore", "object", O("WKWebsiteDataStore", yn("isDefaultDataStore", True))), yn("suppressesIncrementalRendering", False), f("applicationNameForUserAgent", "object", S("")),
             yn("allowsAirPlayForMediaPlayback", air), yn("drawsBackground", True), ival("userInterfaceDirectionPolicy", 0), yn("scrollToTextFragmentIndicatorEnabled", True), yn("scrollToTextFragmentMarkingEnabled", True), yn("multiRepresentationHEICInsertionEnabled", False))
    put(f("NSSubviews", "object", nib.arr([flipped], "NSMutableArray")), f("NSDragTypes", "object", nib.strings(*WK_TYPES)),
        f("NSGestureRecognizers", "object", nib.arr([pan(), pan(), pan(*tail)] if nib.story and not nib.late else [pan(*tail)])), f("configuration", "object", conf), yn("allowsBackForwardNavigationGestures", r.yes("allowsBackForwardNavigationGestures")),
        f("customUserAgent", "object", S("")), yn("allowsLinkPreview", r.yes("allowsLinkPreview", True)), yn("allowsMagnification", r.yes("allowsMagnification")), f("magnification", "double", 1.0))


KINDS = {"matrix": ("NSMatrix", matrix), "collectionView": ("NSCollectionView", collection_view), "scrollView": ("NSScrollView", scroll_view), "clipView": ("NSClipView", clip_view), "scroller": ("NSScroller", scroller), "tableHeaderView": ("NSTableHeaderView", header_view), "textView": ("NSTextView", text_view), "tableView": ("NSTableView", table_view), "outlineView": ("NSOutlineView", table_view),
         "tableCellView": ("NSTableCellView", plain_view), "view": ("NSView", plain_view), "customView": ("NSView", plain_view), "button": ("NSButton", button), "popUpButton": ("NSPopUpButton", pop_up), "textField": ("NSTextField", text_field), "box": ("NSBox", box), "imageView": ("NSImageView", image_view), "searchField": ("NSSearchField", search_field),
         "secureTextField": ("NSSecureTextField", secure_field), "tokenField": ("NSTokenField", token_field), "comboBox": ("NSComboBox", combo_box), "slider": ("NSSlider", slider), "stepper": ("NSStepper", stepper), "segmentedControl": ("NSSegmentedControl", segments), "levelIndicator": ("NSLevelIndicator", level),
         "datePicker": ("NSDatePicker", date_picker), "pathControl": ("NSPathControl", path_control), "colorWell": ("NSColorWell", color_well), "switch": ("NSSwitch", switch), "progressIndicator": ("NSProgressIndicator", progress), "stackView": ("NSStackView", stack_view), "splitView": ("NSSplitView", split_view),
         "visualEffectView": ("NSVisualEffectView", effect_view), "wkWebView": ("WKWebView", web_view), "tabView": ("NSTabView", tab_view), "gridView": ("NSGridView", grid_view)}

# ---- formatters --------------------------------------------------------------------------------------------------------------------------
NF_STYLES = {"none": 0, "decimal": 1}  # the percent, currency, scientific and spell-out styles add prefixes, multipliers and no format: not measured
NF_TEXT = ("decimalSeparator", "groupingSeparator", "currencyDecimalSeparator", "plusSign", "minusSign", "notANumberSymbol", "perMillSymbol", "percentSymbol", "exponentSymbol", "paddingCharacter",
           "positivePrefix", "positiveSuffix", "negativePrefix", "negativeSuffix", "positiveFormat", "negativeFormat")


def number_pattern(lo, hi, flo, fhi, group, always, step):
    """The format that ibtool derives from the digits (a NSNumberFormatter in the 10.4 manner), as ICU writes it."""
    need(not always or fhi > 0, "a number formatter that always shows the separator without fraction digits was not measured")
    need(step in (None, 1) and (step is None or lo >= 1), "a number formatter with this rounding increment was not measured")
    width = hi if hi < 309 else max(lo, group + 1 if group else 1)
    digits = ["#"] * (width - lo) + ["0"] * lo
    if step: digits[-1] = "1"
    if group and width > group: digits.insert(width - group, ",")  # one separator, before the last group
    return "".join(digits) + ("." + "0" * flo + "#" * (fhi - flo) if fhi else "")


def number_spec(nib, e):
    """What a <numberFormatter> says. Its numbers are made when the document is read, before the cells make theirs: equal numbers are one object, and the first one decides whether it is whole."""
    r = Read(e); b = nib.b
    behaviour = r.pick("formatterBehavior", {"default10_4": 1040, "custom10_4": 1040}, 1040); style = r.pick("numberStyle", NF_STYLES, 0)
    num = lambda k, d: int(r.get(k, d)); yes = r.yes; lo, hi, flo, fhi = num("minimumIntegerDigits", 1), num("maximumIntegerDigits", 42), num("minimumFractionDigits", 0), num("maximumFractionDigits", 0)
    use, size_ = yes("usesGroupingSeparator", True), num("groupingSize", 3); floats, always, lenient = yes("allowsFloats", True), yes("alwaysShowsDecimalSeparator"), yes("lenient")
    need(0 <= lo <= hi and 0 <= flo <= fhi, "a number formatter with these digit counts was not measured")
    text = {k: r.get(k) for k in NF_TEXT if r.get(k) is not None}; width = num("formatWidth", 0); local = yes("localizesFormat", True)
    limits, drop = {}, set()
    step = None
    for c in e:
        key = c.get("key"); r.kids.add((c.tag, key))
        if c.tag in ("real", "integer") and key in ("minimum", "maximum"): limits[key] = float(c.get("value")) if c.tag == "real" else int(c.get("value"))
        elif c.tag in ("real", "integer") and key == "roundingIncrement": step = float(c.get("value")); limits[key] = int(step) if step == int(step) else step
        elif c.tag == "nil" and key in ("negativeInfinitySymbol", "positiveInfinitySymbol"): drop.add(key)
        else: raise ValueError(f"unsupported <{c.tag} key={key}> in <numberFormatter>")
    lazy = {"allowsFloats": lambda: nib.flag(floats), "alwaysShowsDecimalSeparator": lambda: nib.flag(always), "formatWidth": lambda: b.num(width), "formatterBehavior": lambda: b.num(behaviour), "generatesDecimalNumbers": lambda: nib.flag(False),
            "groupingSize": lambda: b.num(size_), "lenient": lambda: nib.flag(lenient), "maximumFractionDigits": lambda: b.num(fhi), "maximumIntegerDigits": lambda: b.num(hi), "minimumFractionDigits": lambda: b.num(flo), "minimumIntegerDigits": lambda: b.num(lo),
            "negativeInfinitySymbol": lambda: nib.s("-\u221e"), "nilSymbol": lambda: nib.s(""), "paddingPosition": lambda: b.num(0), "positiveInfinitySymbol": lambda: nib.s("+\u221e"), "roundingMode": lambda: b.num(4), "secondaryGroupingSize": lambda: b.num(0),
            "usesGroupingSeparator": lambda: nib.flag(use)}  # the numbers are made in the order of the keys: equal numbers are one object, and the first one decides whether it is whole or not
    if style: lazy["numberStyle"] = lambda: b.num(style)
    if not local: lazy["locale"] = lambda: nib.share("locale", make=lambda: O("NSLocale", f("NS.identifier", "object", nib.s(""))))
    for k, v in limits.items(): lazy[k] = lambda v=v: b.num(v)
    for k in drop: lazy.pop(k)
    for k, v in text.items(): lazy[k] = lambda v=v: nib.s(v)
    pairs = {k: lazy[k]() for k in sorted(lazy, key=lambda k: (k != "roundingIncrement", k))}  # the rounding increment is the first number of its formatter, and whole
    need(text.get("notANumberSymbol", "NaN") == "NaN", "a number formatter with another not-a-number symbol was not measured")
    r.done()
    return SimpleNamespace(**locals())


def number_formatter(nib, e, cell):
    """<numberFormatter>: its attributes become entries of a dictionary, and the 10.4 fields repeat some of them."""
    q = nib.specs.pop(e, None) or number_spec(nib, e); b = nib.b; o = nib.new(e, "NSNumberFormatter"); nib.add(o, cell)
    lo, hi, flo, fhi, use, size_, floats, always, local, text, limits, pairs, step = (getattr(q, k) for k in "lo hi flo fhi use size_ floats always local text limits pairs step".split())
    use_size = size_ if use and size_ else 0
    auto = number_pattern(lo, hi, flo, fhi, use_size, always, step)
    pos = text.get("positiveFormat", auto); neg = text.get("negativeFormat", auto)
    need(e.get("formatterBehavior") == "custom10_4" or text.get("positiveFormat") is None and text.get("negativeFormat") is None, "a format of a number formatter that is not custom, whose rounding ibtool writes in a rule that was not found")
    holder = lambda: nib.share("decimal", make=lambda: O("NSDecimalNumberPlaceholder", ival("NS.exponent", 0), ival("NS.length", 0), yn("NS.negative", True), yn("NS.compact", False), f("NS.mantissa.bo", "int8", 1), f("NS.mantissa", "data", bytes(16))))
    attr = lambda t, *rest: O("NSAttributedString", f("NSString", "object", nib.s(t)), *rest)
    o.fields = [f("NS.attributes", "object", nib.dict(*[(k, pairs[k]) for k in sorted(pairs)], cls="NSMutableDictionary")), f("NS.positiveformat", "object", nib.s(pos)), f("NS.negativeformat", "object", nib.s(neg)), f("NS.positiveattrs", "nil"), f("NS.negativeattrs", "nil"), f("NS.zero", "nil"),
                f("NS.nil", "object", attr("")), f("NS.nan", "object", attr("NaN", f("NSAttributes", "object", b.empty("NSDictionary")))), f("NS.min", "object", pairs["minimum"] if "minimum" in limits else holder()), f("NS.max", "object", pairs["maximum"] if "maximum" in limits else holder()),
                f("NS.rounding", "object", O("NSDecimalNumberHandler", ival("NS.roundingmode", 3), yn("NS.raise.overflow", True), yn("NS.raise.underflow", True), yn("NS.raise.dividebyzero", True))),
                f("NS.decimal", "object", nib.s(text.get("decimalSeparator", "."))), f("NS.thousand", "object", nib.s(text.get("groupingSeparator", ","))), yn("NS.hasthousands", use), yn("NS.localized", local), yn("NS.allowsfloats", floats)]
    return o


DATE_STYLES = {"none": 0, "short": 1, "medium": 2, "long": 3, "full": 4}
DATES = {0: "", 1: "dd/MM/y", 2: "d MMM y", 3: "d MMMM y", 4: "EEEE, d MMMM y"}  # as the English (United Kingdom) locale of the reference machine writes them
TIMES = {0: "", 1: "h:mm\u202fa", 2: "h:mm:ss\u202fa", 3: "h:mm:ss\u202fa z", 4: "h:mm:ss\u202fa zzzz"}
BYTES = (("allowsNonnumericFormatting", "NSNoNonnumeric", True, False), ("includesUnit", "NSNoUnit", True, False), ("includesCount", "NSNoCount", True, False), ("includesActualByteCount", "NSActual", False, True),
         ("zeroPadsFractionDigits", "NSZeroPad", False, True), ("adaptive", "NSNoAdaptive", True, False))  # (attribute, key, default, the value that sets the key)


def date_formatter(nib, e, cell):
    r = Read(e); b = nib.b; o = nib.new(e, "NSDateFormatter"); nib.add(o, cell)
    r.pick("formatterBehavior", {"default": 0, "10_4": 0}, 0); ds, ts = r.pick("dateStyle", DATE_STYLES, 0), r.pick("timeStyle", DATE_STYLES, 0); rel = r.yes("doesRelativeDateFormatting"); text = r.get("dateFormat")
    r.done()
    pairs = {"dateStyle": b.num(ds), "formatterBehavior": b.num(1040), "timeStyle": b.num(ts)}
    if rel: pairs["doesRelativeDateFormatting"] = nib.flag(True)
    if text is not None: pairs["dateFormat"] = nib.s(text)
    auto = DATES[ds] + ("" if not ds or not ts else ", " if ds == 1 else " 'at' ") + TIMES[ts]
    o.fields = [f("NS.attributes", "object", nib.dict(*[(k, pairs[k]) for k in sorted(pairs)], cls="NSMutableDictionary")), f("NS.format", "object", nib.s(auto if text is None else text)), yn("NS.natural", False)]
    return o


def byte_formatter(nib, e, cell):
    r = Read(e); o = nib.new(e, "NSByteCountFormatter"); nib.add(o, cell); size_ = r.pick("countStyle", {"file": 0, "memory": 1, "decimal": 2, "binary": 3}, 0); fields = [ival("NSKBSize", size_)] if size_ else []
    for attr, key, default, sets in BYTES:
        if r.yes(attr, default) == sets: fields.append(yn(key, True))
    r.done(); o.fields = fields
    return o


def custom_formatter(nib, e, cell):
    r = Read(e); o = nib.new(e, "IBCustomFormatter"); nib.add(o, cell); r.done()
    if e.get("customClass"): o.cls = "NSClassSwapper"; o.fields = [f("NSClassName", "object", nib.s(nib.class_ref(e)[0])), f("NSOriginalClassName", "object", nib.s("IBCustomFormatter"))]
    return o


FORMATTERS = {"numberFormatter": number_formatter, "dateFormatter": date_formatter, "byteCountFormatter": byte_formatter, "customFormatter": custom_formatter}


# ---- fonts and colours -------------------------------------------------------------------------------------------------------------------
_S, _B = ".AppleSystemUIFont", ".AppleSystemUIFontBold"
# The use of a system font: (name, size without a size attribute, NSfFlags). The weights have no size of their own: ibtool then writes whatever the memory held.
META = {"system": (_S, 13.0, 1044), "cellTitle": (_S, 12.0, 1044), "smallSystem": (_S, 11.0, 1044), "miniSystem": (_S, 9.0, 1044), "systemBold": (_B, 13.0, 2072), "smallSystemBold": (_B, 11.0, 2072), "miniSystemBold": (_B, 9.0, 2072),
        "menu": (_S, 13.0, 1301), "menuBar": (_S, 14.0, 4112), "message": (_S, 13.0, 1558), "toolTip": (_S, 11.0, 2329), "controlContent": (_S, 12.0, 2586), "label": (_S, 10.0, 2843), "user": ("Helvetica", 12.0, 273), "palette": (_S, 11.0, 1815),
        "fixedUser": ("Menlo-Regular", 10.0, 530), "titleBar": (_B, 13.0, 787),
        **{"system" + w: (_S + n, None, k) for w, n, k in (("Semibold", "Demi", 6164), ("Medium", "Medium", 5908), ("Heavy", "Heavy", 6424), ("Black", "Black", 6680), ("Light", "Light", 5652), ("Thin", "Thin", 5396), ("UltraLight", "UltraLight", 5140))}}
# A system font whose size is that of another use takes the flags of that use.
ROLE = {(_S, 1044, 9.0): 3614, (_S, 1044, 11.0): 3100, (_S, 1044, 12.0): 4883, (_S, 1558, 12.0): 4883, (_B, 2072, 9.0): 3871, (_B, 2072, 11.0): 3357}
STYLES = {"largeTitle": ("Title0", _S, 26.0), "title1": ("Title1", _S, 22.0), "title2": ("Title2", _S, 17.0), "title3": ("Title3", _S, 15.0), "headline": ("Headline", _B, 13.0), "subheadline": ("Subhead", _S, 11.0), "body": ("Body", _S, 13.0),
          "callout": ("Callout", _S, 12.0), "footnote": ("Footnote", _S, 10.0), "caption1": ("Caption1", _S, 10.0), "caption2": ("Caption2", _S + "Medium", 10.0)}
NAMED = {n: n for n in ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "LucidaGrande", "LucidaGrande-Bold", "Menlo-Regular", "Menlo-Bold", "Courier", "Monaco", "ArialMT", "Times-Roman", "Avenir-Book", "GillSans", "HelveticaNeue", "HelveticaNeue-Thin", "HelveticaNeue-Bold", "Apple-Chancery", "Futura-Medium", "Georgia", "Verdana",
         "HelveticaNeue-Light", "HelveticaNeue-Medium", "Helvetica-Light", "Courier-Bold", "Courier-Oblique", "CourierNewPSMT", "TimesNewRomanPSMT", "Optima-Regular", "AmericanTypewriter", "Avenir-Heavy", "AvenirNext-Regular", "Palatino-Roman", "Symbol")}; NAMED["Arial"] = "ArialMT"
# The images that ibtool finds by name, without the prefix NS: in the system's list (1) or not (0), width, height, names
NAMED_IMAGES = {"NS" + x: (int(q[0]), float(q[1]), float(q[2])) for q in (g.split() for g in """
0 5 5 MenuRadio; 0 11 17 ScriptTemplate; 0 15 15 Switch; 0 16 15 RadioButton; 0 16 16 NavEjectButton.normal StatusAvailableFlat StatusNoneFlat StatusPartiallyAvailableFlat StatusUnavailableFlat; 0 18 4 MenuMixedState; 0 18 16
MenuCheckmark; 0 20 16 ToolbarMoreTemplate; 0 24 15 FastForwardTemplate RewindTemplate; 0 32 32 DotMac GenericDocument ToolbarCustomizeToolbarItemImage ToolbarPrintItemImage; 0 128 128 Database DescriptorTemplate
RecentAliasBadgeTemplate; 1 7 30 TouchBarPlayheadTemplate; 1 12 16 GoBackTemplate GoForwardTemplate GoLeftTemplate GoRightTemplate LeftFacingTriangleTemplate RightFacingTriangleTemplate TouchBarGoBackTemplate
TouchBarGoForwardTemplate; 1 13 14 TouchBarTextItalicTemplate; 1 13 30 TouchBarColorPickerFont; 1 14 14 SmartBadgeTemplate TouchBarTextBoldTemplate; 1 14 16 TouchBarPauseTemplate TouchBarPlayTemplate; 1 14 17
TouchBarTextUnderlineTemplate; 1 15 13 IChatTheaterTemplate; 1 16 16 StatusAvailable StatusNone StatusPartiallyAvailable StatusUnavailable; 1 16 17 TouchBarAudioOutputVolumeOffTemplate; 1 16 18 LockLockedTemplate; 1 16 20
BluetoothTemplate TouchBarAudioInputTemplate; 1 17 15 StopProgressTemplate; 1 17 19 TouchBarAudioOutputMuteTemplate; 1 17 20 RefreshTemplate TouchBarAudioInputMuteTemplate TouchBarRefreshTemplate; 1 18 4
MenuMixedStateTemplate RemoveTemplate TouchBarRemoveTemplate; 1 18 10 FlowViewTemplate TouchBarGoDownTemplate TouchBarGoUpTemplate; 1 18 15 TouchBarTextStrikethroughTemplate; 1 18 16 AddTemplate MenuOnStateTemplate
TouchBarAddTemplate TouchBarRecordStopTemplate; 1 18 17 TouchBarUserTemplate; 1 18 19 TouchBarAlarmTemplate; 1 18 21 TouchBarDeleteTemplate; 1 18 30 TouchBarColorPickerFill TouchBarColorPickerStroke; 1 19 15
TouchBarSkipToEndTemplate TouchBarSkipToStartTemplate; 1 19 17 IconViewTemplate TouchBarAudioOutputVolumeLowTemplate TouchBarIconViewTemplate TouchBarVolumeDownTemplate; 1 19 19 ActionTemplate FollowLinkFreestandingTemplate
InvalidDataFreestandingTemplate RefreshFreestandingTemplate RevealFreestandingTemplate StopProgressFreestandingTemplate TouchBarAddDetailTemplate TouchBarDownloadTemplate TouchBarGetInfoTemplate TouchBarHistoryTemplate
TouchBarOpenInBrowserTemplate TouchBarRecordStartTemplate; 1 19 20 TouchBarRotateLeftTemplate TouchBarRotateRightTemplate; 1 19 21 TouchBarSkipAhead15SecondsTemplate TouchBarSkipAhead30SecondsTemplate
TouchBarSkipBack15SecondsTemplate TouchBarSkipBack30SecondsTemplate; 1 19 22 ShareTemplate TouchBarShareTemplate; 1 20 18 EnterFullScreenTemplate TouchBarCommunicationAudioTemplate TouchBarEnterFullScreenTemplate; 1 20 19
ExitFullScreenTemplate TouchBarExitFullScreenTemplate TouchBarSearchTemplate; 1 21 14 ListViewTemplate TouchBarListViewTemplate TouchBarTextListTemplate; 1 21 16 TouchBarTextCenterAlignTemplate
TouchBarTextJustifiedAlignTemplate TouchBarTextLeftAlignTemplate TouchBarTextRightAlignTemplate; 1 21 18 LockUnlockedTemplate TouchBarNewMessageTemplate; 1 21 20 TouchBarComposeTemplate; 1 22 17 BookmarksTemplate
TouchBarBookmarksTemplate; 1 22 20 TouchBarUserAddTemplate; 1 23 17 TouchBarAudioOutputVolumeMediumTemplate TouchBarFolderMoveToTemplate TouchBarFolderTemplate; 1 23 21 TouchBarTagIconTemplate; 1 24 15
TouchBarFastForwardTemplate TouchBarRewindTemplate; 1 24 16 TouchBarCommunicationVideoTemplate TouchBarMailTemplate; 1 24 17 ColumnViewTemplate SlideshowTemplate TouchBarSidebarTemplate TouchBarSlideshowTemplate; 1 24 20
HomeTemplate; 1 25 14 PathTemplate; 1 25 17 TouchBarTextBoxTemplate; 1 25 18 TouchBarFolderCopyToTemplate; 1 25 19 TouchBarNewFolderTemplate; 1 26 18 TouchBarAudioOutputVolumeHighTemplate TouchBarVolumeUpTemplate; 1 27 16
QuickLookTemplate TouchBarQuickLookTemplate; 1 27 18 TouchBarUserGroupTemplate; 1 28 15 TouchBarPlayPauseTemplate; 1 30 15 TouchBarSkipAheadTemplate TouchBarSkipBackTemplate; 1 32 32 Advanced ApplicationIcon Bonjour Caution
ColorPanel Computer Everyone Folder FolderBurnable FolderSmart FontPanel Info MobileMe MultipleDocuments Network PreferencesGeneral TrashEmpty TrashFull User UserAccounts UserGroup UserGuest""".split(";")) for x in q[3:]}
# System catalogue colours: the fallback's grey, an sRGB triple, or the name of another colour
_T = 2 / 3; _D = 1 / 3
# Light of sRGB to light of the calibrated RGB space (fitted to 167 colours that ibtool converted)
SRGB_MEASURED = {(0.031, 0.416, 0.933): ("0.0493131876", "0.3120345175", "0.9147195816"), (1.0, 0.0, 0.0): ("0.9859541655", "0", "0.02694000863"), (0.0, 0.0, 1.0): ("0", "0", "0.9981992245"), (0.9, 0.5, 0.1): ("0.8669893742", "0.4196997881", "0.08427867293"), (0.5, 0.5, 0.5): ("0.4246723652",) * 3}  # measured with ibtool 27.0
SRGB = ((0.9748595952987671, 0.027293767780065536, -0.002153419889509678), (-0.02000810205936432, 1.0542303323745728, -0.03422226384282112), (0.0016837574075907469, 0.0015554300043731928, 0.9967607855796814))
SYSTEM = {"controlTextColor": 0.0, "labelColor": 0.0, "textBackgroundColor": 1.0, "controlBackgroundColor": _T, "controlColor": _T, "gridColor": 0.5, "headerColor": 1.0, "headerTextColor": 0.0, "textColor": 0.0, "secondaryLabelColor": _D, "tertiaryLabelColor": 0.5,
          "quaternaryLabelColor": _T, "quinaryLabelColor": _T, "windowBackgroundColor": 0.5, "windowFrameColor": 0.0, "windowFrameTextColor": 1.0, "disabledControlTextColor": _D, "selectedTextBackgroundColor": _T, "selectedTextColor": 0.0, "selectedControlColor": 1.0,
          "selectedControlTextColor": 0.0, "alternateSelectedControlTextColor": 1.0, "placeholderTextColor": 0.5, "highlightColor": 1.0, "shadowColor": 0.0, "knobColor": _T, "selectedKnobColor": 1.0, "scrollBarColor": 0.5, "controlShadowColor": _D, "controlDarkShadowColor": 0.0,
          "controlHighlightColor": 1.0, "controlLightHighlightColor": 1.0, "controlAlternatingRowColor": _T, "keyboardFocusIndicatorColor": 0.0, "selectedMenuItemColor": _D, "selectedMenuItemTextColor": 1.0, "systemGrayColor": 0.5, "underPageBackgroundColor": _T, "selectedInactiveColor": _T,
          "unemphasizedSelectedTextColor": 0.0, "separatorColor": "gridColor", "alternatingContentBackgroundColor": "controlAlternatingRowColor", "_sourceListBackgroundColor": "controlBackgroundColor", "selectedContentBackgroundColor": "alternateSelectedControlTextColor",
          "unemphasizedSelectedContentBackgroundColor": "selectedInactiveColor", "unemphasizedSelectedTextBackgroundColor": "selectedInactiveColor", "textInsertionPointColor": "systemBlueColor",
          # an sRGB fallback: the calibrated components that ColorSync makes of it, its own components, NSLinearExposure
          **{k: ("0 0 0.9981992245", "0 0 1 1", "1") for k in ("linkColor", "controlAccentColor", "alternateSelectedControlColor", "systemBlueColor", "systemIndigoColor", "systemMintColor", "systemTealColor")},
          **{k: ("0.9859541655 0 0.02694000863", "1 0 0 1", "1") for k in ("systemRedColor", "systemPinkColor")}, **{k: ("1 1 0.04139120132", "1 1 0 1", "1") for k in ("systemYellowColor", "findHighlightColor")},
          "systemBrownColor": ("0.5255188942 0.3254353404 0.1521621644", "0.6 0.4 0.2 1", "1"), "systemCyanColor": ("0.1292162985 1 0.9990642667", "0 1 1 1", "1"), "systemGreenColor": ("0.1352528036 1 0.02488683537", "0 1 0 1", "1"),
          "systemOrangeColor": ("0.9892322421 0.41533041 0.03181087598", "1 0.5 0 1", "0"), "systemPurpleColor": ("0.4181933999 0 0.4243052602", "0.5 0 0.5 1", "0")}


# ---- top-level objects -------------------------------------------------------------------------------------------------------------------
def custom_object(nib, e):
    r = Read(e); o = nib.new(e, "NSCustomObject"); app = e.get("id") == "-3"
    if not e.get("customClass") and e.get("id") not in ("-1", "-2", "-3"):  # d0916: a class swapper from NSObject to NSObject
        need(nib.story, "a custom object without a class in a XIB was not measured"); r.done(); o.cls = "NSClassSwapper"
        o.fields = [f("NSClassName", "object", nib.s("NSObject")), f("NSOriginalClassName", "object", nib.s("NSObject")), yn("NSInitializeWithInit", True)]
        return o
    name, ref = nib.class_ref(e) if e.get("customClass") else ("NSObject", None)
    if e.get("id") == "-2" and name == "NSObject" and (nib.story or not nib.late): ref = None  # a File's Owner of the plain class has no class reference before macOS 15
    if app and ref is None and (nib.story or not nib.late): ref = O("IBClassReference", f("IBClassName", "object", nib.s("NSObject")), f("IBModuleName", "nil"), f("IBModuleProvider", "nil"))
    o.fields = ([f("IBClassReference", "object", ref)] if ref else []) + [f("NSClassName", "object", nib.s("NSApplication" if app else name))]
    r.done()
    if nib.direct and ref and e.get("id") not in ("-1", "-2", "-3") and e.get("customClass") not in COCOA_OBJECTS:
        o.cls = "NSClassSwapper"; o.fields = [f("NSClassName", "object", nib.s(name)), f("NSOriginalClassName", "object", nib.s("NSObject")), yn("NSInitializeWithInit", True)]
    return o


CONTROLLERS = {"arrayController", "objectController", "treeController", "dictionaryController", "viewController"}
COCOA_OBJECTS = {"NSFontManager"}  # classes of a custom object that ibtool finds in AppKit itself
STYLE = {"titled": 1, "closable": 2, "miniaturizable": 4, "resizable": 8, "utility": 16, "documentModal": 64, "nonactivatingPanel": 128, "texturedBackground": 256, "unifiedTitleAndToolbar": 0, "HUD": 8192, "fullScreen": 16384, "fullSizeContentView": 32768}
BEHAVE = {"canJoinAllSpaces": 1, "moveToActiveSpace": 2, "managed": 4, "transient": 8, "stationary": 16, "participatesInCycle": 32, "ignoresCycle": 64, "fullScreenPrimary": 128, "fullScreenAuxiliary": 256, "fullScreenNone": 512, "fullScreenAllowsTiling": 2048, "fullScreenDisallowsTiling": 4096}


def window(nib, e, parent=None):
    r = Read(e); o = nib.add(nib.new(e, "NSWindowTemplate"), parent); S = lambda t: nib.s(t); custom = e.get("customClass"); name, ref = nib.class_ref(e) if custom else ("NSWindow", None)
    bits = lambda k, t: sum(t[a] for a, v in (r.kid(k).attrib if r.kid(k) is not None else {}).items() if a != "key" and v == "YES")
    style = bits("styleMask", STYLE); cr, sr = (tuple(float(r.kid(k, "rect").get(a)) for a in ("x", "y", "width", "height")) for k in ("contentRect", "screenRect"))
    pm = r.kid("initialPositionMask"); on = {k[0].upper() for k, v in (pm.attrib if pm is not None else {}).items() if k != "key" and v == "YES"}
    h = {"L": 1, "R": 2}.get("".join(sorted(on & {"L", "R"})), 3); v = {"B": 8, "T": 4}.get("".join(sorted(on & {"T", "B"})), 12); m = 0 if (h, v) == (1, 8) else h | v
    x = cr[0] if on & {"L", "R"} else sr[0] + (sr[2] - cr[2]) / 2; y = cr[1] if on & {"T", "B"} else sr[1] + (sr[3] - cr[3]) / 2  # centred on the screen rect, not on the origin (s2-x)
    flags = m << 19 | (not r.yes("releasedWhenClosed", True)) << 30 | r.yes("deferred", True) << 29 | r.yes("hidesOnDeactivate") << 31 | r.yes("allowsToolTipsWhenApplicationIsInactive", True) << 13 | r.yes("autorecalculatesKeyViewLoop", True) << 11 | (not r.yes("hasShadow", True)) << 12
    visible = r.yes("visibleAtLaunch", True) and not nib.story; r.yes("oneShot", True); r.yes("showsToolbarButton", True); r.get("backingType"); r.get("canBecomeVisibleWithoutLogin"); r.get("tag"); r.get("preventsApplicationTerminationWhenModal")
    for a in ("becomesKeyOnlyIfNeeded", "worksWhenModal", "floatingPanel"): r.get(a)
    sizes = {k: (lambda q: None if q is None else (float(q.get("width")), float(q.get("height"))))(r.kid(k, "value")) for k in ("minSize", "maxSize", "minFullScreenContentSize", "maxFullScreenContentSize", "contentResizeIncrements", "contentAspectRatio")}
    need(sizes["contentResizeIncrements"] is None and sizes["contentAspectRatio"] is None, "resize increments and aspect ratios of a window are not supported yet"); bar = 0 if not style & 1 or style & 32768 else 32 if custom != "NSPanel" or not style & 16 else 19 if style & 8192 else 24
    fields = [ival("NSWindowStyleMask", style)] if style else []
    if style & 8 and not style & 1: fields.append(yn("NSWindowAllowNontitledResizable", True))
    fields += [f("NSWindowBacking", "int8", 2), f("NSWindowRect", "object", S(frame(x, y, *cr[2:]))), ival("NSWTFlags", i32(flags)), f("NSWindowTitle", "object", S(r.text("title", ""))), f("NSWindowSubtitle", "object", S(r.text("subtitle", ""))),
               f("NSWindowClass", "object", S(name)), f("NSViewClass", "nil"), f("NSUserInterfaceItemIdentifier", "object", S(e.get("identifier"))) if e.get("identifier") else f("NSUserInterfaceItemIdentifier", "nil")]
    for k, a in (("NSWindowContentMaxSize", "maxSize"), ("NSWindowContentMinSize", "minSize")):
        if sizes[a]: fields.append(f(k, "object", S(size(*sizes[a]))))
    cv = r.kid("contentView"); tbe = r.e.find("toolbar"); r.kids.add(("toolbar", "toolbar")); need(tbe is None or not nib.story, "a toolbar in a storyboard was not measured")
    need(cv is None or cv.find("constraints") is None or not (sizes["minSize"] and sizes["minSize"] == sizes["maxSize"]), "a window of a fixed size whose content view has constraints: ibtool gives its content view another resizing mask there, for a reason that was not found")
    if cv is None and nib.story: cv = ET.Element("view", {"key": "contentView", "id": e.get("id") + "-content"}); ET.SubElement(cv, "rect", {"key": "frame", "x": "0.0", "y": "0.0", "width": str(cr[2]), "height": str(cr[3])}); ET.SubElement(cv, "autoresizingMask", {"key": "autoresizingMask"}); nib.parent[cv] = e
    if tbe is not None and cv is not None and cv.find("autoresizingMask") is not None: cv.find("autoresizingMask").set("widthSizable", "YES"); cv.find("autoresizingMask").set("heightSizable", "YES")  # e5-h: a toolbar makes the content view follow the window
    fields += [f("NSWindowView", "object", nib.view(cv, None, parent=o)) if cv is not None else f("NSWindowView", "nil"), f("NSScreenRect", "object", S(frame(*sr)))]
    if tbe is not None: need(cv is not None, "a toolbar of a window without content"); fields = [f("NSViewClass", "object", toolbar(nib, tbe, o)) if x[0] == "NSViewClass" else x for x in fields]
    if sizes["minSize"]: fields.append(f("NSMinSize", "object", S(size(sizes["minSize"][0], sizes["minSize"][1] + bar))))
    if tbe is None or sizes["maxSize"]: fields.append(f("NSMaxSize", "object", S(size(sizes["maxSize"][0], sizes["maxSize"][1] + bar) if sizes["maxSize"] else "{10000000000000, 10000000000000}")))
    auto = r.get("frameAutosaveName")
    if auto is not None: fields.append(f("NSFrameAutosaveName", "object", S(auto)))
    edge = r.e.find("contentBorderThickness"); r.kids.add(("contentBorderThickness", None))
    if edge is not None:
        need(set(edge.attrib) <= {"key", "minY"} and len(edge) == 0, "a content border on another edge was not measured"); fields.append(yn("NSAutorecalculatesContentBorderThicknessMinY", False))
        if float(edge.get("minY", 0)): fields.append(f("NSContentBorderThicknessMinY", "double", float(edge.get("minY"))))
    cb = bits("collectionBehavior", BEHAVE); an = r.pick("animationBehavior", {"default": 0, "none": 2, "documentWindow": 3, "utilityWindow": 4, "alertPanel": 5}, 0)
    anim = [ival("NSWindowAnimationBehavior", an)] if an else []; coll = [ival("NSWindowCollectionBehavior", cb)] if cb else []
    fields += anim + coll if nib.story else coll + anim  # a storyboard writes the animation first (s2-x)
    fields.append(yn("NSWindowIsRestorable", r.yes("restorable", True)))
    look = r.pick("appearanceType", LOOKS, 0)
    if look: fields.append(appearance(nib, look))
    fields += [f(k, "object", S(size(*(sizes[a] or (0, 0))))) for k, a in (("NSMinFullScreenContentSize", "minFullScreenContentSize"), ("NSMaxFullScreenContentSize", "maxFullScreenContentSize")) if nib.late or not nib.story or sizes[a]]  # before macOS 15 a storyboard writes those that are set (d0042)
    need(nib.story or not (r.get("titleVisibility") and r.get("toolbarStyle")), "titleVisibility with toolbarStyle was not measured in a XIB")  # a storyboard writes the toolbar style first (s2-x)
    tv = ("NSWindowTitleVisibility", "titleVisibility", {"visible": 0, "hidden": 1}); ts = ("NSWindowToolbarStyle", "toolbarStyle", {"automatic": 0, "expanded": 1, "preference": 2, "unified": 3, "unifiedCompact": 0})
    for k, a, t in (("NSWindowTabbingMode", "tabbingMode", {"automatic": 0, "preferred": 1, "disallowed": 2}), *((ts, tv) if nib.story else (tv, ts)), ("NSTitlebarAppearsTransparent", "titlebarAppearsTransparent", None),
                    ("NSTitlebarSeparatorStyle", "separatorStyle", {"automatic": 0, "none": 1, "line": 2, "shadow": 3})):
        q = r.yes(a) if t is None else r.pick(a, t, 0)
        if q: fields.append(yn(k, True) if t is None else ival(k, q))
    tab = r.get("tabbingIdentifier"); tabbed = [f("NSWindowTabbingIdentifier", "object", S(tab))] if tab else []
    fields += (tabbed if nib.story else []) + ([f("IBClassReference", "object", ref)] if ref else []) + ([] if nib.story else tabbed)  # a storyboard window writes the tabbing identifier first (d0107)
    r.done(); o.fields = fields
    if visible: nib.windows.append(o)
    return o


def controller(nib, e):
    """The array, object, tree and dictionary controllers and the view controller of a XIB. A key is written when its flag is on, so that a flag that is off leaves the key out."""
    r = Read(e); tag = e.tag; cls = {"arrayController": "NSArrayController", "objectController": "NSObjectController", "treeController": "NSTreeController", "dictionaryController": "NSDictionaryController", "viewController": "NSViewController"}[tag]
    o = nib.add(nib.new(e, cls), None); fields = []; name = r.get("objectClassName"); ref = r.kid("objectClass", "classReference")
    if ref is not None:
        need(name is None or name == ref.get("className"), f"a <{tag}> with two class names was not measured"); name = ref.get("className"); [ref.get(k) for k in ()]
        need(set(ref.attrib) <= {"key", "className"}, "unsupported attribute on <classReference>")
    declared = r.list("declaredKeys") if e.find("declaredKeys") is not None else None
    if tag == "viewController":
        for a in ("nibName", "title", "storyboardIdentifier"): r.get(a)
        extra = [a for a in ("nibName", "title", "storyboardIdentifier") if e.get(a) is not None]; need(len(extra) < 2, "a view controller with two of nibName, title and storyboardIdentifier was not measured")
        fields = [f({"nibName": "NSNibName", "title": "NSTitle", "storyboardIdentifier": "NSStoryboardIdentifier"}[a], "object", nib.s(e.get(a))) for a in extra]
        fields.append(ival("showSeguePresentationStyle", r.pick("showSeguePresentationStyle", {"single": 1, "multiple": 0}, 0)))
    else:
        on = lambda a, d=True: r.yes(a, d); manage = tag != "dictionaryController"
        if declared is not None: fields.append(f("NSDeclaredKeys", "object", nib.b.arr([nib.s(x.text or "") for x in declared])))
        if name and tag != "dictionaryController": fields.append(f("NSObjectClassName", "object", nib.s(name)))
        if tag == "dictionaryController": need(name in (None, "_NSDictionaryControllerKeyValuePair"), "a dictionary controller with another object class was not measured")
        if on("editable"): fields.append(yn("NSEditable", True))
        if on("automaticallyPreparesContent", False): fields.append(yn("NSAutomaticallyPreparesContent", True))
        if manage: fields.append(f("_NSManagedProxy", "object", O("_NSManagedProxy")))
        if tag in ("arrayController", "treeController", "dictionaryController"):
            for a, k in (("avoidsEmptySelection", "NSAvoidsEmptySelection"), ("preservesSelection", "NSPreservesSelection"), ("selectsInsertedObjects", "NSSelectsInsertedObjects")):
                if on(a): fields.append(yn(k, True))
        if tag in ("arrayController", "dictionaryController"):
            if r.yes("filterRestrictsInsertion", True): fields.append(yn("NSFilterRestrictsInsertion", True))
            if tag == "dictionaryController": fields.append(f("NSSortDescriptors", "object", nib.arr([O("NSSortDescriptor", f("NSKey", "object", nib.s("key")), yn("NSAscending", True), f("NSSelector", "object", nib.s("compare:")), yn("NSReverseNullOrder", False))])))
            if on("clearsFilterPredicateOnInsertion"): fields.append(yn("NSClearsFilterPredicateOnInsertion", True))
            if on("automaticallyRearrangesObjects", False): fields.append(yn("NSAutomaticallyRearrangesObjects", True))
        if tag == "treeController":
            for a, k in (("childrenKeyPath", "NSTreeContentChildrenKey"), ("leafKeyPath", "NSTreeContentLeafKey"), ("countKeyPath", "NSTreeContentCountKey")):
                if r.get(a) is not None: fields.append(f(k, "object", nib.s(e.get(a))))
        if tag == "dictionaryController": fields += [f("NSInitialKey", "object", nib.s("key")), f("NSInitialValue", "object", nib.s("value"))]
    if e.get("customClass"):
        base = o.cls; o.cls = "NSClassSwapper"; fields = [f("NSClassName", "object", nib.s(nib.class_ref(e)[0])), f("NSOriginalClassName", "object", nib.s(base))] + fields
    if e.get("usesLazyFetching") is not None: r.get("usesLazyFetching")
    r.done(); o.fields = fields
    return o


def popover(nib, e):
    r = Read(e); o = nib.add(nib.new(e, "NSPopover"), None); size_ = r.kid("contentSize", "size"); need(size_ is None, "a popover with a content size was not measured")
    o.fields = [f("NSNextResponder", "nil"), f("NSNibTouchBar", "nil"), ival("NSBehavior", r.pick("behavior", {"t": 1}, 0)), f("NSContentWidth", "double", 0.0), f("NSContentHeight", "double", 0.0), yn("NSAnimates", r.yes("animates", True)), yn("NSHasFullSizeContent", False)]
    r.done(); return o


def page_controller(nib, e):
    r = Read(e); o = nib.add(nib.new(e, "NSPageController"), None); o.fields = [ival("showSeguePresentationStyle", r.pick("showSeguePresentationStyle", {"single": 1, "multiple": 0}, 0)), ival("NSTransitionStyle", r.pick("transitionStyle", {"stackBook": 0}, 0))]
    r.done(); return o


def defaults_controller(nib, e):
    r = Read(e); o = nib.add(nib.new(e, "NSUserDefaultsController"), None)
    declared = r.list("declaredKeys") if e.find("declaredKeys") is not None else None
    o.fields = ([f("NSDeclaredKeys", "object", nib.b.arr([nib.s(x.text or "") for x in declared]))] if declared else []) + ([yn("NSSharedInstance", True)] if r.yes("representsSharedInstance") else [yn("NSAppliesImmediately", True)])
    r.done()
    return o


# ---- connections -------------------------------------------------------------------------------------------------------------------------
def id_key(i):
    """The order of ids: whole numbers first and by their value, then the others as text."""
    return (0, int(i), "") if i.lstrip("-").isdigit() else (1, 0, i)


AX_ATTRIBUTES = {"description": "AXDescription", "help": "AXHelp", "identifier": "AXIdentifier"}
AX_RELATIONS = {"title": "AXTitleUIElement", "link": "AXLinkedUIElements"}


AX_KEYS = {"description": "ibExternalAccessibilityDescription"}
PLACEHOLDERS = {"NSNullPlaceholder": "ibShadowedIsNilPlaceholder"}  # of a binding: the name in a .strings file


def option(nib, e):
    need(e.tag in ("bool", "integer", "real", "string") and e.find("*") is None, f"unsupported <{e.tag}> in the options of a binding"); v = e.get("value")
    if e.tag == "string" and e.get("key", "").endswith("Placeholder"):
        need(not nib.base or e.get("key") in PLACEHOLDERS, f"the binding option {e.get('key')} in a document of Base.lproj was not measured")
        return nib.s(Local(text_of(e), f"{nib.parent[nib.parent[e]].get('id')}.{PLACEHOLDERS.get(e.get('key'))}"))
    return nib.s(text_of(e)) if e.tag == "string" else nib.flag(v == "YES") if e.tag == "bool" else nib.b.num(int(v) if e.tag == "integer" else float(v))


def runtime_value(nib, a):
    """The value of a runtime attribute."""
    kind, v = a.get("type"), a.get("value"); k = a.find("*"); g = lambda *names: [float(k.get(x)) for x in names]; boxed = lambda what, key, s: O("NSValue", f("NS.special", "int8", what), f(key, "object", nib.s(s)))
    if kind == "boolean": return nib.flag(v == "YES")
    if kind in ("string", "localizedString"): return O("NSMutableString", f("NS.bytes", "data", text_of(k).encode())) if k is not None and k.tag == "mutableString" else nib.s(text_of(k) if k is not None else v or "")
    if kind == "number": return nib.b.num(int(k.get("value")) if k.tag == "integer" else float(k.get("value")))
    if kind == "color": return nib.color(k)
    if kind == "image": return nib.image(v, a.get("catalog"))
    if kind == "nil": return nib.share("null", make=lambda: O("NSNull"))
    if kind == "point": return boxed(1, "NS.pointval", size(*g("x", "y")))
    if kind == "size": return boxed(2, "NS.sizeval", size(*g("width", "height")))
    if kind == "rect": return boxed(3, "NS.rectval", frame(*g("x", "y", "width", "height")))
    if kind == "range": return O("NSValue", f("NS.special", "int8", 4), f("NS.rangeval.length", "object", nib.b.num(int(k.get("length")))), f("NS.rangeval.location", "object", nib.b.num(int(k.get("location")))))
    raise ValueError(f"a runtime attribute of the type {kind} is not supported yet")


TINT = {1: ("0.04081478715 0.3748140335 0.998367548", "0 0.4784313725 1 1"), 2: ("0.04081478715 0.3748140335 0.998367548", "0 0.4784313725 1 1"), 3: ("0.03549256176 0.3348736167 0.9491817951", "0 0.4392156863 0.9607843137 1"), 4: None}
LOOKS = {"aqua": 1, "darkAqua": 2, "vibrantLight": 3, "vibrantDark": 4, "inheritedVibrantLight": 0, "accessibilityHighContrastAqua": 0}


def appearance(nib, look):
    tint = TINT[look]
    return f("NSAppearance", "object", O("NSAppearance", f("NSAppearanceName", "object", nib.s("NSAppearanceName" + {1: "Aqua", 2: "DarkAqua", 3: "VibrantLight", 4: "VibrantDark"}[look])), *([f("NSAppearanceTintColor", "object", nib.srgb(*tint, "1"))] if tint else [])))


def background_filters(nib, e):
    """<backgroundFilters>: one CIFilter object per <ciFilter>, with a real input as CI_<key> (e5-b). An empty input image is left out."""
    out = []
    for c in e:
        need(c.tag == "ciFilter" and set(c.attrib) == {"name"}, "unsupported content in <backgroundFilters>"); cfg = c.find("configuration"); params = [] if cfg is None else [x for x in cfg if not (x.tag == "null" and x.get("key") == "inputImage")]
        need(len(params) <= 1 and all(x.tag == "real" and x.get("key") and set(x.attrib) == {"key", "value"} for x in params) and len(c) == (cfg is not None), f"the inputs of the filter {c.get('name')} were not measured: only one real input is supported")
        out.append(O(c.get("name"), *[f("CI_" + x.get("key"), "object", nib.b.num(float(x.get("value")))) for x in params]))
    return nib.arr(out)


def view_animations(nib, e):
    """<animations>: one transition per key, which carries only its type (e5-f). Another archive is refused."""
    import plistlib
    pairs = []
    for c in e:
        md = c.find("mutableData"); need(c.tag == "caTransition" and c.get("key") and set(c.attrib) == {"key"} and md is not None and md.get("key") == "keyedArchiveRepresentation" and len(c) == 1, "unsupported content in <animations>")
        raw = "".join((md.text or "").split()); raw = raw[:len(raw) - len(raw) % 4]
        try: top = plistlib.loads(base64.b64decode(raw)); objs = top["$objects"]; at = lambda u: objs[u.data]; root = at(top["$top"]["root"]); ty = at(root["type"]); body = at(root["__CACodingContents"])
        except Exception: ty = root = None
        ok = isinstance(ty, str) and set(root) == {"type", "$class", "__CACodingContents"} and at(root["$class"]).get("$classname") == "CATransition" and set(body) == {"NS.objects", "$class"} and [at(u) for u in body["NS.objects"]] == ["type"]
        need(ok, "the transition in <animations> carries more than its type, which was not measured")
        pairs.append((c.get("key"), O("CATransition", f("type", "object", nib.s(ty)), f("__CACodingContents", "object", nib.arr([nib.s("type")])))))
    return nib.dict(*sorted(pairs, key=lambda q: q[0]))


TOOLBAR_ITEMS = {"NSToolbarFlexibleSpaceItem": ("NSToolbarFlexibleSpaceItem", "Flexible Space", True, "{8, 24}", "{20000, 24}"), "NSToolbarSpaceItem": ("NSToolbarSpaceItem", "Space", True, "{8, 24}", "{8, 24}"), "NSToolbarSeparatorItem": ("NSToolbarItem", "Separator", False, "{24, 24}", "{24, 24}")}


def custom_toolbar_item(nib, e):
    """An item with a label and no image, view or action (e5-i). Its size is 24 with a border and 32 without."""
    r = Read(e); S = nib.s; tip = e.find("nil[@key='toolTip']"); r.kids.add(("nil", "toolTip")); r.kids.add(("connections", None))
    need(all(c is tip or c.tag == "connections" and all(x.tag == "action" for x in c) for c in e), "a toolbar item with content (a view or a menu) was not measured")
    for k in ("label", "paletteLabel", "tag", "sizingBehavior"): need(e.get(k) is not None, f"a toolbar item without {k} was not measured")
    need(e.get("sizingBehavior") == "auto", "a toolbar item whose sizing behaviour is not auto was not measured"); need(e.get("toolTip") is None, "a tool tip text on a toolbar item, which adds a help connection that ibtool does not write there")
    for k in ("implicitItemIdentifier", "label", "paletteLabel", "tag", "sizingBehavior", "toolTip", "visibilityPriority", "selectable"): r.get(k)
    bordered = r.yes("bordered"); nav = r.yes("navigational"); prio = r.int("visibilityPriority", 0); size = S("{24, 24}" if bordered else "{32, 32}"); r.done()
    return O("NSToolbarItem", f("NSToolbarItemIdentifier", "object", S(e.get("implicitItemIdentifier"))), f("NSToolbarItemLabel", "object", S(r.text("label"))), f("NSToolbarItemPaletteLabel", "object", S(r.text("paletteLabel"))),
             f("NSToolbarItemToolTip", "nil") if tip is not None else f("NSToolbarItemToolTip", "object", S(e.get("toolTip", ""))), f("NSToolbarItemView", "nil"), yn("NSToolbarItemBordered", bordered), f("NSToolbarItemImage", "nil"), f("NSToolbarItemTitle", "object", S("")), f("NSToolbarItemTarget", "nil"),
             f("NSToolbarItemAction", "nil"), f("NSToolbarItemMinSize", "object", size), f("NSToolbarItemMaxSize", "object", size), f("NSToolbarItemIgnoreMinMaxSizes", "false"), f("NSToolbarItemEnabled", "false"), f("NSToolbarItemAutovalidates", "false"), f("NSToolbarItemTag", "int64", int(e.get("tag"))),
             ival("NSToolbarItemVisibilityPriority", prio), yn("NSToolbarItemNavigational", nav), f("NSToolbarIsUserRemovable", "false"), f("NSToolbarItemStyle", "int8", 0))


def toolbar(nib, tb, parent):
    """<toolbar> with only the standard space, flexible space and separator items (e5-h). The object goes into the table after the window's content."""
    need(set(tb.attrib) <= {"key", "id", "implicitIdentifier", "autosavesConfiguration", "allowsUserCustomization", "showsBaselineSeparator", "displayMode", "sizeMode"} and all(c.tag in ("allowedToolbarItems", "defaultToolbarItems") for c in tb), "unsupported content in <toolbar>")
    r = Read(tb); S = nib.s; allowed = tb.find("allowedToolbarItems"); default = tb.find("defaultToolbarItems"); allowed = [] if allowed is None else list(allowed); default = [] if default is None else list(default)
    need(all(i.tag == "toolbarItem" for i in allowed), "an item of a toolbar other than <toolbarItem> was not measured")
    ids = {i.get("id"): i for i in allowed}; need(all(i.tag == "toolbarItem" and set(i.attrib) == {"reference"} and i.get("reference") in ids for i in default), "the default items of a toolbar must be its allowed items")
    need(len({i.get("implicitItemIdentifier") for i in allowed}) == len(allowed), "a toolbar that allows an item twice was not measured")
    tbo = nib.add(O("NSToolbar"), parent); items = {}
    for i in allowed:
        ident = i.get("implicitItemIdentifier")
        if ident not in TOOLBAR_ITEMS:
            items[i.get("id")] = nib.ids[i.get("id")] = nib.add(custom_toolbar_item(nib, i), tbo); continue
        need(set(i.attrib) == {"implicitItemIdentifier", "id"} and not len(i), f"the standard toolbar item {ident} with content was not measured")
        cls, label, bordered, lo, hi = TOOLBAR_ITEMS[ident]; menu = cls != "NSToolbarItem"
        mi = O("NSMenuItem", f("NSIsDisabled", "false"), f("NSIsSeparator", "false"), f("NSAllowsKeyEquivalentLocalization", "false"), f("NSAllowsKeyEquivalentMirroring", "false"), f("NSTitle", "object", S("")), f("NSKeyEquiv", "object", S("")), f("NSKeyEquivModMask", "int32", 1048576), f("NSMnemonicLoc", "int32", 2147483647),
               f("NSOnImage", "object", nib.image("NSMenuCheckmark")), f("NSMixedImage", "object", nib.image("NSMenuMixedState")), f("NSHiddenInRepresentation", "true")) if menu else None
        o = nib.add(O(cls, f("NSToolbarItemIdentifier", "object", S(ident)), f("NSToolbarItemLabel", "object", S("")), f("NSToolbarItemPaletteLabel", "object", S(label)), f("NSToolbarItemToolTip", "nil"), f("NSToolbarItemView", "nil"), f("NSToolbarItemBordered", "true" if bordered else "false"), f("NSToolbarItemImage", "nil"),
                       f("NSToolbarItemTitle", "object", S("")), f("NSToolbarItemTarget", "nil"), f("NSToolbarItemAction", "nil"), f("NSToolbarItemMinSize", "object", S(lo)), f("NSToolbarItemMaxSize", "object", S(hi)), f("NSToolbarItemIgnoreMinMaxSizes", "true"), f("NSToolbarItemEnabled", "false"), f("NSToolbarItemAutovalidates", "false"),
                       f("NSToolbarItemTag", "int64", -1), f("NSToolbarItemVisibilityPriority", "int8", 0), f("NSToolbarItemNavigational", "true"), *([f("NSToolbarItemMenuFormRepresentation", "object", mi)] if menu else []), f("NSToolbarIsUserRemovable", "false"), f("NSToolbarItemStyle", "int8", 0)), tbo)
        items[i.get("id")] = o
    mode = r.pick("displayMode", {"default": 1, "iconAndLabel": 1, "iconOnly": 2, "labelOnly": 3}, 1); size = r.pick("sizeMode", {"default": 1, "regular": 1}, 1); need(tb.get("sizeMode") != "small", "the size mode small of a toolbar, which ibtool wrote as regular in the one probe, was not measured further"); r.get("implicitIdentifier"); r.get("showsBaselineSeparator")
    tbo.fields = [f("NSToolbarIdentifier", "object", S(tb.get("implicitIdentifier"))) if tb.get("implicitIdentifier") else f("NSToolbarIdentifier", "nil"), f("NSToolbarDelegate", "nil"), f("NSToolbarPrefersToBeShown", "false"), yn("NSToolbarAllowsUserCustomization", r.yes("allowsUserCustomization", True)), yn("NSToolbarAutosavesConfiguration", r.yes("autosavesConfiguration", True)),
                  f("NSToolbarDisplayMode", "int8", mode), f("NSToolbarSizeMode", "int8", size), f("NSToolbarCenteredItemIdentifier", "nil"),
                  f("NSToolbarIBIdentifiedItems", "object", nib.dict(*sorted(((i.get("implicitItemIdentifier"), items[i.get("id")]) for i in allowed), key=lambda q: q[0]), cls="NSMutableDictionary")),
                  *([f("NSToolbarIBAllowedItems", "object", nib.arr([items[i.get("id")] for i in allowed]))] if tb.find("allowedToolbarItems") is not None else []), *([f("NSToolbarIBDefaultItems", "object", nib.arr([items[i.get("reference")] for i in default]))] if tb.find("defaultToolbarItems") is not None else []), f("NSToolbarIBSelectableItems", "object", nib.arr([items[i.get("id")] for i in allowed if i.get("selectable") == "YES"], "NSMutableArray"))]
    return tbo


def grid_color(nib, c):
    """A storyboard writes the default grid colour of a table as the separator colour (d0632, d1072)."""
    return nib.system("separatorColor") if nib.story and c is not None and c.get("name") == "gridColor" and c.get("catalog") == "System" else nib.color(c)


def ancestors(nib, e):
    e = nib.parent.get(e)
    while e is not None: yield e; e = nib.parent.get(e)


def connections(nib):
    """(stack views, which have no number; other connections before the accessibility; accessibility; bindings), each group in the archive's order: by the id of the source, then by the label; stack views from the outside in; bindings backwards, but one that builds on another after it."""
    S = nib.s; ref = lambda k, i: f(k, "object", nib.ref(i)); outlets, actions, aux, helps, runtime, stacks, notes, relations, bindings = ([] for _ in range(9)); note_src = []
    for e in (nib.objects if nib.scope is None else nib.scope).iter():
        if nib.story and nib.scope is None and any(p.tag == "prototypeCellViews" for p in ancestors(nib, e)): continue
        ident = e.get("id"); key = (-1, 0, "") if e is nib.scope and not e.get("customClass") else id_key(ident or "")
        tip = e.find("string[@key='toolTip']"); tip = text_of(tip) if tip is not None else e.get("toolTip") if e.tag not in ("tableColumn", "segment") else None
        need(not (tip and e.tag == "tabViewItem"), "a tool tip on a tab, which ibtool writes in a rule that was not found")
        if tip: helps.append((tip, key, O("NSIBHelpConnector", ref("NSDestination", ident), f("NSFile", "object", S("NSToolTipHelpKey")), f("NSMarker", "object", S(Local(tip, f"{ident}.ibShadowedToolTip"))))))
        if e.tag == "stackView" and any(e.findall(k + "/*") for k in ("subviews", "beginningViews", "middleViews", "endViews")):
            n_, p = 1000000, nib.parent.get(e)
            while p is not None:  # the count stops at the cell of a table, which is a nib of its own
                n_ -= 10 * (p.find("rect[@key='frame']") is not None); p = None if p.tag == "tableCellView" else nib.parent.get(p)
            stacks.append((-n_, key, O("NSNibConnector", ref("NSSource", ident), f("NSLabel", "object", S(f"Encoding NSStackView requires being decoded before other connections with an early decoding order priority of {n_}.")))))
        rt = [(a.get("keyPath"), a) for a in e.findall("userDefinedRuntimeAttributes/userDefinedRuntimeAttribute")]
        if rt: runtime.append((key, 0, O("NSIBUserDefinedRuntimeAttributesConnector", ref("NSObject", ident), f("NSValues", "object", nib.arr([runtime_value(nib, a) for _, a in rt])), f("NSKeyPaths", "object", nib.arr([S(k) for k, _ in rt])))))
        if e.tag == "box" and e.get("autoresizesSubviews") == "NO": runtime.append((key, 1, O("NSIBUserDefinedRuntimeAttributesConnector", ref("NSObject", ident), f("NSValues", "object", nib.arr([nib.flag(False)])), f("NSKeyPaths", "object", nib.arr([S("autoresizesSubviews")])))))
        for a in e.findall("accessibility"):
            extra = set(a.attrib) - set(AX_ATTRIBUTES); need(not extra, f"unsupported {sorted(extra)} on <accessibility>"); need(all(c.tag == "connections" for c in a), "unsupported content in <accessibility>")
            for k, q in AX_ATTRIBUTES.items():
                if a.get(k) is not None: note_src.append(e); notes.append((key, q, O("NSNibAXAttributeConnector", ref("AXDestinationArchiveKey", ident), f("AXAttributeTypeArchiveKey", "object", O("NSMutableString", f("NS.bytes", "data", q.encode()))), f("AXAttributeValueArchiveKey", "object", S(Local(a.get(k), f"{ident}.{AX_KEYS[k]}") if k in AX_KEYS else a.get(k))))))
        for c in e.findall("connections/*") + e.findall("accessibility/connections/*"):
            known = {"outlet": {"property", "destination"}, "action": {"selector", "target", "trigger"}, "binding": {"destination", "name", "keyPath", "previousBinding"}, "accessibilityConnection": {"property", "destination"}}
            need(c.tag in known, f"unsupported connection <{c.tag}>"); extra = set(c.attrib) - known[c.tag] - {"id"}; need(not extra, f"unsupported {sorted(extra)} on <{c.tag}>"); to = c.get("destination") or c.get("target")
            if c.tag in ("outlet", "action") and nib.known is not None and not (to in nib.known or to in nib.el or to.startswith("-")): continue  # a storyboard drops a connection to an id that is not in the document (macos/TableViewS01, macos551/CollectionMenu)
            if c.tag == "outlet": outlets.append((key, c.get("property"), O("NSNibOutletConnector", ref("NSSource", ident), ref("NSDestination", to), f("NSLabel", "object", S(c.get("property"))), f("NSChildControllerCreationSelectorName", "nil"))))
            elif c.tag == "action":
                trigger = c.get("trigger"); (aux if trigger else actions).append((key, c.get("selector"), O("NSNibAuxiliaryActionConnector" if trigger else "NSNibControlConnector", ref("NSSource", ident), *([] if to == "-1" else [ref("NSDestination", to)]), f("NSLabel", "object", S(c.get("selector"))),
                    *([f("NSTrigger", "object", S(trigger))] if trigger else []))))
            elif c.tag == "accessibilityConnection":
                need(c.get("property") in AX_RELATIONS, f"unsupported accessibility connection {c.get('property')}")
                relations.append((key, c.get("property"), O("NSNibAXRelationshipConnector", ref("NSSource", ident), ref("NSDestination", to), f("NSLabel", "object", S(AX_RELATIONS[c.get("property")])))))
            else:
                ops = c.find("dictionary[@key='options']"); need(all(k is ops for k in c), "unsupported content in <binding>"); path = c.get("keyPath"); label = c.get("name") + ": " + (path or "")
                bindings.append((key, c.get("name"), c, O("NSNibBindingConnector", ref("NSSource", ident), ref("NSDestination", to), f("NSLabel", "object", S(label)), f("NSBinding", "object", S(c.get("name"))), *([f("NSKeyPath", "object", S(path))] if path else []),
                    *([f("NSOptions", "object", nib.dict(*sorted(((k.get("key"), option(nib, k)) for k in ops), key=lambda q: q[0])))] if ops is not None and len(ops) else []))))
    made = {b[2].get("id"): b for b in bindings}; done = []

    def place(b):
        if b in done: return
        if b[2].get("previousBinding") in made: place(made[b[2].get("previousBinding")]); b[3].fields.append(f("NSPreviousConnector", "object", made[b[2].get("previousBinding")][3]))
        b[3].fields.append(ival("NSNibBindingConnectorVersion", 2)); done.append(b)
    for b in sorted(bindings, key=lambda b: b[:2], reverse=True): place(b)
    line = lambda *gs: [q[-1] for g in gs for q in sorted(g, key=lambda q: q[:2])]
    if nib.story and nib.scope is None: seq = {x: i for i, x in enumerate(nib.objects.iter())}; notes = [((0, seq[e], ""), q, o) for (_, q, o), e in zip(notes, note_src)]  # e5: d0743
    return line(stacks), line(runtime, outlets, actions, aux, helps), line(notes, relations), [b[3] for b in done]


SYMBOL_SCALES = {None: 0, "default": -1, "small": 1, "large": 3}
RENDERING = {None: 0, "original": 1, "template": 2}


def image_references(root):
    """<imageReference> of an image view's or a button's cell becomes its image and catalog; what is left (scale, rendering) goes to the nib's table (e5-d). A document that uses a name twice with another configuration is refused."""
    refs = {}
    for p in list(root.iter()):
        for c in list(p):
            if c.tag != "imageReference": continue
            need(p.tag in ("imageCell", "buttonCell") and c.get("key") == "image" and c.get("catalog") == "system" and set(c.attrib) <= {"key", "image", "catalog", "symbolScale", "renderingMode"} and not len(c), f"unsupported <imageReference> in <{p.tag}>")
            need(c.get("symbolScale") in SYMBOL_SCALES and c.get("renderingMode") in RENDERING, f"the symbol scale {c.get('symbolScale')} or rendering mode {c.get('renderingMode')} of an <imageReference> was not measured")
            cfg = (SYMBOL_SCALES[c.get("symbolScale")], RENDERING[c.get("renderingMode")]); key = ("system", c.get("image")); need(refs.setdefault(key, cfg) == cfg, f"the image {c.get('image')} is used with two configurations")
            p.set("image", c.get("image")); p.set("catalog", "system"); p.remove(c)
    return refs


def own_target(root, target):
    """The deployment target that counts for a document: a version that the document has itself (<deployment version="140000">) wins over the one of the command."""
    dep = root.find("dependencies/deployment"); v = dep.get("version") if dep is not None else None
    if v is None: return target
    need(v.isdigit() and int(v) >= 101300, f"a document with the deployment version {v} of its own (before macOS 10.13, where ibtool also writes a legacy keyed archive) is not supported yet")
    own = int(v) // 10000, int(v) // 100 % 100; asked = tuple(int(x) for x in target.split("."))
    need(own <= asked, f"a document whose own deployment version {own[0]}.{own[1]} is later than the target {target} was not measured")
    return "%d.%d" % own


def compile_xib(root, module=None, target="14.0", solved=False, nearly=None, base=False):
    """The nib of a parsed macOS XIB. solved: the frames in the document are final. base: the document is in a folder Base.lproj. nearly: a set that takes what is not exact, for the comparison during development; without it such a document is refused."""
    need(root.tag == "document" and root.get("type") == "com.apple.InterfaceBuilder3.Cocoa.XIB", "not a macOS XIB")
    target = own_target(root, target or "14.0")
    if not solved:
        import aklayout; named = [(c, k, c.get(k)) for v in root.iter() for g in v.findall("viewLayoutGuide[@key='safeArea']") for c in root.iter("constraint") for k in ("firstItem", "secondItem") if c.get(k) == g.get("id") and v.get("id")]
        for c, k, i in named: c.set(k, next(v.get("id") for v in root.iter() for g in v.findall("viewLayoutGuide") if g.get("id") == i))  # the layout takes the safe area of a view for its bounds (e4g)
        aklayout.apply(root, late=tuple(int(x) for x in (target or "14.0").split(".")) >= (15,))
        for c, k, i in named: c.set(k, i)
    refs = image_references(root)
    nib = Nib(root, module, target or "14.0", base); nib.refcfg.update(refs); tops = [e for e in nib.objects]; own = next((e for e in tops if e.get("id") == "-2"), None); need(own is not None, "a document without a File's Owner")
    for e in root.iter("numberFormatter"):
        up, inside = nib.parent.get(e), False
        while up is not None: inside, up = inside or up.tag == "tableCellView", nib.parent.get(up)
        if not inside: nib.specs[e] = number_spec(nib, e)
    nib.root = custom_object(nib, own); app = next((e for e in tops if e.get("id") == "-3"), None)
    for e in tops:
        if e.get("id") in ("-1", "-2"): continue
        if e.get("id") == "-3": nib.add(custom_object(nib, e), None); continue
        if e.tag == "customObject": nib.add(custom_object(nib, e), None)
        elif e.tag == "window": window(nib, e)
        elif e.tag == "userDefaultsController": defaults_controller(nib, e)
        elif e.tag in CONTROLLERS: controller(nib, e)
        elif e.tag == "popover": popover(nib, e)
        elif e.tag == "pagecontroller": page_controller(nib, e)
        elif e.tag == "customFormatter": custom_formatter(nib, e, None)
        elif e.tag == "menu": nib.menu(e)
        elif e.tag == "menuItem": nib.item(e, None, None, False)
        elif e.tag in KINDS: nib.view(e)
        else: raise ValueError(f"unsupported element <{e.tag}> at the top of a XIB")
    out = nib.finish(); need(nearly is not None or not nib.inexact, f"{', '.join(sorted(nib.inexact))} is not supported yet")
    if nearly is not None: nearly |= nib.inexact
    return out
