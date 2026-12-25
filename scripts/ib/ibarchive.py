#!/usr/bin/env python3
"""Read the XIB archives of Interface Builder before Xcode 5 and give back the modern `<document>` tree.

An old XIB is an `<archive type="com.apple.InterfaceBuilder3.CocoaTouch.XIB" version="7.10" or "8.00">`.
It holds an object graph: `object class=... id=...`, `reference ref=...`, NSFrame strings, NSvFlags bits and IBUI* properties.
`IBDocument.Objects` holds the connection records, the object records and the flattened properties.
`document(root)` turns that graph into the element tree that Xcode 5 and later write.
xib2nib.py then compiles the tree as it compiles any XIB, so the nib is the one that ibtool writes for the old file.

Rules of this module:
- It learns only from documents and from the nibs that ibtool wrote for them (see archive_record.json).
- Every property is taken by name. A property that is not known raises ValueError with its key.
  The module never guesses and never drops a property without a measurement.
- The modern tree has no colorMatched and a toolsVersion below 11022. So the compiler uses the old colour
  conversion and the old defaults for such a document.
"""
import base64
import math
import re
import xml.etree.ElementTree as ET

DECLARED = [False]  # the archive declares its smallest Xcode, whichever it is (77 probes): xib2nib.py reads it
KINDS = ("com.apple.InterfaceBuilder3.CocoaTouch.XIB", "com.apple.InterfaceBuilder3.CocoaTouch.iPad.XIB")
VERSIONS = ("7.10", "8.00")


def need(cond, msg):
    if not cond:
        raise ValueError(msg)


class Node:
    """One archived object: its class, its id and its properties in the order of the file."""

    def __init__(self, cls, ident):
        self.cls, self.id, self.props, self.used = cls, ident, {}, set()

    def __repr__(self):
        return f"<{self.cls} {self.id}>"

    def has(self, key):
        return key in self.props

    def take(self, key, default=None):
        """The value of a property. Each key is marked as used."""
        self.used.add(key)
        return self.props.get(key, default)

    def done(self, *ignore):
        """Raise for a property that no code took (so that nothing is dropped without a measurement)."""
        extra = [k for k in self.props if k not in self.used and k not in ignore]
        if extra:
            raise ValueError(f"unsupported property {extra[0]} of {self.cls}")


NUMBER = {"int": int, "integer": int, "float": float, "double": float, "real": float}
BOOL = {"bool": 1, "boolean": 1}


class Reader:
    """Build the graph of an archive. A reference may come before its object, so objects are made on demand."""

    def __init__(self, data):
        self.data, self.by_id, self.made = data, {}, {}
        for e in data.iter():
            if e.get("id") is not None and e.tag in ("object", "array", "dictionary"):
                self.by_id[e.get("id")] = e

    def value(self, e):
        tag = e.tag
        if tag == "string":
            return e.text or ""
        if tag in NUMBER:
            raw = e.get("value") if e.get("value") is not None else (e.text or "")
            return NUMBER[tag](raw)
        if tag in BOOL:
            raw = e.get("value") if e.get("value") is not None else (e.text or "")
            need(raw in ("YES", "NO"), f"a boolean that is neither YES nor NO: {raw}")
            return raw == "YES"
        if tag == "bytes":
            raw = (e.text or "").strip()
            raw = raw[:-1] if len(raw) % 4 == 1 else raw  # Interface Builder wrote a stray last character (MSAxIDEAA)
            return base64.b64decode(raw + "=" * (-len(raw) % 4))
        if tag == "nil":
            return None
        if tag == "reference":
            return self.ref(e)
        if tag in ("object", "array", "dictionary"):
            if e.get("id") is not None and e.get("id") in self.made:
                return self.made[e.get("id")]
            return self.make(e)
        raise ValueError(f"unsupported element <{tag}>")

    def ref(self, e):
        if e.get("ref") is None:
            return None
        target = self.by_id.get(e.get("ref"))
        need(target is not None, f"a reference to the missing id {e.get('ref')}")
        return self.value(target)

    def make(self, e):
        cls, ident = e.get("class"), e.get("id")
        kids = [k for k in e if k.get("key") != "EncodedWithXMLCoder"]
        if e.tag == "array" or cls in ("NSArray", "NSMutableArray") and all(k.get("key") is None for k in kids):
            out = []
            if ident is not None:
                self.made[ident] = out
            out.extend(self.value(k) for k in kids)
            return out
        if e.tag == "dictionary" or cls in ("NSDictionary", "NSMutableDictionary"):
            out = {}
            if ident is not None:
                self.made[ident] = out
            raw = {k.get("key"): k for k in kids}
            if any(k.startswith("NS.key.") for k in raw):  # the object form of a dictionary
                for n in sorted((k for k in raw if k.startswith("NS.key.")), key=lambda k: int(k[7:])):
                    out[self.value(raw[n])] = self.value(raw["NS.object." + n[7:]])
            else:
                for k in kids:
                    out[k.get("key")] = self.value(k)
            if "dict.sortedKeys" in out:  # the form of version 7.10
                keys, vals = out.pop("dict.sortedKeys"), out.pop("dict.values")
                need(not out and len(keys) == len(vals), "a malformed dictionary")
                out.update(zip(keys, vals))
            return out
        node = Node(cls, ident)
        if ident is not None:
            self.made[ident] = node
        for k in kids:
            key = k.get("key")
            need(key is not None, f"an element without a key in {cls}")
            need(key not in node.props, f"the key {key} twice in {cls}")
            node.props[key] = self.value(k)
        return node


# ---- small conversions ----------------------------------------------------------------------------------------------

def num(x):
    """A number the way the modern file writes it."""
    x = float(x)
    return str(int(x)) if x == int(x) and abs(x) < 1e15 else repr(x)


def frame_text(text):
    """'{{x, y}, {w, h}}' or '{w, h}' -> (x, y, w, h)."""
    n = [float(v) for v in re.findall(r"-?\d+(?:\.\d+)?(?:e-?\d+)?", text)]
    need(len(n) in (2, 4), f"an unreadable frame {text}")
    return (0.0, 0.0, *n) if len(n) == 2 else tuple(n)


def flags(node):
    """NSvFlags -> the autoresizing mask. Other bits are not known and raise."""
    v = node.take("NSvFlags")
    need(v is not None, f"{node.cls} without NSvFlags")
    need(v & ~(0x3F | 0x100 | 0x400) == 0, f"unsupported NSvFlags {v}")
    return v & 0x3F


MASK = (("flexibleMinX", 1), ("widthSizable", 2), ("flexibleMaxX", 4), ("flexibleMinY", 8), ("heightSizable", 16), ("flexibleMaxY", 32))


def mask_element(bits):
    return ET.Element("autoresizingMask", {"key": "autoresizingMask", **{n: "YES" for n, b in MASK if bits & b}})


def frame_element(node):
    """The frame of a view: NSFrame, or NSFrameSize (an origin of 0, 0)."""
    fr, sz = node.take("NSFrame"), node.take("NSFrameSize")
    need((fr is None) != (sz is None), f"{node.cls} needs exactly one of NSFrame and NSFrameSize")
    x, y, w, h = frame_text(fr if fr is not None else sz)
    return ET.Element("rect", {"key": "frame", "x": num(x), "y": num(y), "width": num(w), "height": num(h)})


def rgba(v):
    return v


CONTENT_MODES = ("scaleToFill", "scaleAspectFit", "scaleAspectFill", "redraw", "center", "top", "bottom", "left", "right",
                 "topLeft", "topRight", "bottomLeft", "bottomRight")


def color_element(node, key):
    """NSColor -> <color>. Spaces: 3 = calibrated white, 1 = calibrated RGB, 2 with a custom space (see the cases below)."""
    need(node.cls == "NSColor", f"{key} is not a colour")
    space = node.take("NSColorSpace")
    path = node.take("IBUIColorCocoaTouchKeyPath")
    custom = node.take("NSCustomColorSpace")
    white, rgb = node.take("NSWhite"), node.take("NSRGB")
    if path is not None:
        el = ET.Element("color", {"key": key, "cocoaTouchSystemColor": path})
        node.done(); return el
    if white is not None:
        comp = white.rstrip(b"\0").decode("ascii").split()
        need(len(comp) in (1, 2), f"{key}: NSWhite with {len(comp)} components")
        at = {"key": key, "white": comp[0], "alpha": comp[1] if len(comp) == 2 else "1"}
    else:
        need(rgb is not None, f"{key}: a colour without components")
        comp = rgb.rstrip(b"\0").decode("ascii").split()
        need(len(comp) in (3, 4), f"{key}: NSRGB with {len(comp)} components")
        at = {"key": key, "red": comp[0], "green": comp[1], "blue": comp[2], "alpha": comp[3] if len(comp) == 4 else "1"}
    if custom is not None:
        need(custom.cls == "NSColorSpace", f"{key}: unexpected custom colour space")
        ident = custom.take("NSID"); custom.done()
        need(ident == 2 and space == 3 and white is not None, f"{key}: unsupported custom colour space {ident}")
        at["colorSpace"] = "custom"; at["customColorSpace"] = "calibratedWhite"
    elif space == 3:
        need(white is not None, f"{key}: unsupported colour space 3")
        at["colorSpace"] = "calibratedWhite"
    elif space == 1:
        need(rgb is not None, f"{key}: unsupported colour space 1")
        at["colorSpace"] = "calibratedRGB"
    else:
        raise ValueError(f"{key}: unsupported colour space {space}")
    node.done()
    return ET.Element("color", at)


# ---- the objects ---------------------------------------------------------------------------------------------------

def sub(parent, el):
    parent.append(el)
    return el


FONT_TYPES = {1: "system", 2: "boldSystem", 3: "italicSystem"}


def font_element(node, desc, key="fontDescription"):
    """IBUIFontDescription (type and pointSize) -> <fontDescription>. The NSFont beside it names the face that the old system font had."""
    need(desc is not None and desc.cls == "IBUIFontDescription", f"{node.cls} has no font description")
    kind, size, name = desc.take("type"), desc.take("pointSize"), desc.take("name")
    if name is not None:  # a font by its name; its traits repeat what the name says
        need(kind is None, "a font description with a name and a type"); family = desc.take("family"); desc.take("traits"); desc.done()
        return ET.Element("fontDescription", {"key": key, "name": name, "family": family or name, "pointSize": num(size)})  # the family changes nothing (probe lb-font-nofamily)
    desc.done()
    need(kind in FONT_TYPES, f"unsupported font description type {kind}")
    return ET.Element("fontDescription", {"key": key, "type": FONT_TYPES[kind], "pointSize": num(size)})


def take_font(node):
    """The two font properties of a label, a button, a text field or a text view."""
    font, desc = node.take("IBUIFont"), node.take("IBUIFontDescription")
    if font is not None:
        font.take("NSName"); font.take("NSSize"); font.take("NSfFlags"); font.done()
    return None if desc is None else font_element(node, desc)


class Doc:
    """The conversion of one archive."""

    def __init__(self, root):
        need(root.tag == "archive", "not an archive")
        need(root.get("type") in KINDS, f"unsupported archive type {root.get('type')}")
        need(root.get("version") in VERSIONS, f"unsupported archive version {root.get('version')}")
        self.root, self.ipad = root, root.get("type").endswith(".iPad.XIB")
        data = root.find("data")
        need(data is not None, "an archive without data")
        DECLARED[0] = data.find("*[@key='IBDocument.PluginDeclaredDevelopmentDependencies']") is not None
        self.reader = Reader(data)
        self.top = {}
        for e in data:
            self.top[e.get("key")] = self.reader.value(e)
        self.ids, self.flat, self.names = {}, {}, {}
        self.out = {}

    def document(self):
        top = self.top
        target, system = top.pop("IBDocument.SystemTarget", None), top.pop("IBDocument.SystemVersion", None)
        tools = top.pop("IBDocument.InterfaceBuilderVersion", None)
        need(target is not None and system is not None and tools is not None, "the archive names no system or tools version")
        for key in ("IBDocument.AppKitVersion", "IBDocument.HIToolboxVersion", "IBDocument.PluginVersions", "IBDocument.IntegratedClassDependencies",
                    "IBDocument.PluginDependencies", "IBDocument.Metadata", "IBDocument.Classes", "IBDocument.localizationMode",
                    "IBDocument.PluginDeclaredDependencyDefaults", "IBDocument.PluginDeclaredDevelopmentDependencies",
                    "IBDocument.PluginDeclaredDependenciesTrackSystemTargetVersion", "IBCocoaTouchPluginVersion",
                    "IBDocument.EditedObjectIDs", "IBDocument.LastKnownImageSizes", "IBDocument.LastKnownRelativeProjectPath",
                    "IBDocument.previouslyAttemptedUpgradeToXcode5", "IBCocoaTouchSimulationTargetRuntimeIdentifier"):
            top.pop(key, None)  # tool bookkeeping: the dependency lists are written again from the objects
        runtime = top.pop("IBDocument.TargetRuntimeIdentifier", None)
        need(runtime in (None, "IBCocoaTouchFramework", "IBIPadFramework"), f"an archive for another runtime: {runtime}")
        access = top.pop("IBDocument.defaultPropertyAccessControl", None)
        need(access in (None, 3), f"unsupported property access control {access}")
        roots, container = top.pop("IBDocument.RootObjects", None), top.pop("IBDocument.Objects", None)
        need(roots is not None and container is not None, "an archive without objects")
        if top:
            raise ValueError(f"unsupported document key {next(iter(top))}")
        doc = ET.Element("document", {"type": "com.apple.InterfaceBuilder3.CocoaTouch.XIB", "version": "3.0", "toolsVersion": str(int(float(tools))),
                                      "systemVersion": system, "targetRuntime": "iOS.CocoaTouch", "propertyAccessControl": "none"})
        deps = sub(doc, ET.Element("dependencies"))
        sub(deps, ET.Element("deployment", {"defaultVersion": str(target), "identifier": "iOS"}))
        sub(deps, ET.Element("plugIn", {"identifier": "com.apple.InterfaceBuilder.IBCocoaTouchPlugin", "version": "3746"}))
        self.records(container)
        objs = sub(doc, ET.Element("objects"))
        for n in roots:
            sub(objs, self.element(n))
        self.attach_connections()
        resources = self.resources(objs)
        if resources is not None:
            doc.append(resources)
        return doc

    # records ------------------------------------------------------------------------------------------------------
    def records(self, container):
        need(container.cls == "IBObjectContainer", "unexpected objects container")
        recs = container.take("objectRecords")
        need(recs is not None and recs.cls == "IBMutableOrderedSet", "no object records")
        for r in recs.take("orderedObjects") or []:
            ident = r.take("objectID") if r.has("objectID") else r.take("id")
            r.take("children"); r.take("parent")
            obj = r.take("object")
            name = r.take("objectName")
            if isinstance(obj, Node):
                self.ids[id(obj)] = str(ident)
                if name:
                    self.names[id(obj)] = name
            r.done()
        self.flat = container.take("flattenedProperties") or {}
        self.conns = container.take("connectionRecords") or []
        for key in ("maxID", "usesAutoincrementingIDs", "unlocalizedProperties", "activeLocalization", "localizations", "sourceID"):
            container.take(key)
        container.done()

    def ident(self, node):
        need(id(node) in self.ids, f"{node.cls} {node.id} has no object record")
        return self.ids[id(node)]

    # elements ------------------------------------------------------------------------------------------------------
    def element(self, node, key=None):
        need(isinstance(node, Node), f"unexpected {type(node).__name__} where an object is needed")
        handler = getattr(self, "e_" + node.cls, None)
        need(handler is not None, f"unsupported class {node.cls}")
        el = handler(node)
        self.out[id(node)] = el
        if key:
            el.set("key", key)
        node.done(*COMMON_GRAPH)
        return el

    def custom(self, node, el):
        """customClass and userLabel from the flattened properties and the records."""
        ident = self.ident(node)
        cc = self.flat.get(ident + ".CustomClassName")
        if cc:
            el.set("customClass", cc)
        return ident

    def e_IBProxyObject(self, node):
        which = node.take("IBProxiedObjectIdentifier")
        need(which in ("IBFilesOwner", "IBFirstResponder"), f"unsupported proxy {which}")
        node.take("targetRuntimeIdentifier")
        ident = self.ident(node)
        el = ET.Element("placeholder", {"placeholderIdentifier": which, "id": ident})
        if id(node) in self.names:
            el.set("userLabel", self.names[id(node)])
        cc = self.flat.get(ident + ".CustomClassName")
        if cc:
            el.set("customClass", cc)
        return el


COMMON_GRAPH = ("NSNextResponder", "NSSuperview", "NSWindow", "NSNextKeyView", "NSReuseIdentifierKey", "NSFrameMatrix", "targetRuntimeIdentifier")


def yesno(v):
    return "YES" if v else "NO"


def view_part(self, node, el, opaque_default=True):
    """The properties that every view has. Attributes go on `el`; the children come back in the order that Interface Builder writes them."""
    bits = flags(node)
    kids = []
    for key, attr in (("IBUIOpaque", "opaque"), ("IBUIClipsSubviews", "clipsSubviews"), ("IBUIMultipleTouchEnabled", "multipleTouchEnabled")):
        v = node.take(key)
        if v is not None:
            el.set(attr, yesno(v))
    mode = node.take("IBUIContentMode")
    el.set("contentMode", "scaleToFill" if mode is None else CONTENT_MODES[mode])
    ui = node.take("IBUIUserInteractionEnabled")
    if ui is not None:
        el.set("userInteractionEnabled", yesno(ui))
    cl = node.take("IBUIClearsContextBeforeDrawing")
    if cl is not None:
        el.set("clearsContextBeforeDrawing", yesno(cl))
    hug = node.take("NSHuggingPriority")
    if hug is not None:
        h, v = (int(float(x)) for x in re.findall(r"[\d.]+", hug))
        el.set("horizontalHuggingPriority", str(h)); el.set("verticalHuggingPriority", str(v))
    el.set("id", self.ident(node))
    self.custom(node, el)
    kids.append(frame_element(node))
    kids.append(mask_element(bits))
    return kids


def view_tail(self, node, el):
    """The background colour and the simulated metrics: the last children of a view."""
    out = []
    bg = node.take("IBUIBackgroundColor")
    if bg is not None:
        out.append(color_element(bg, "backgroundColor"))
    return out


def subviews(self, node):
    subs = node.take("NSSubviews")
    if not subs:
        return []
    box = ET.Element("subviews")
    for s in subs:
        box.append(self.element(s))
    return [box]


STATUS_STYLES = {0: None, 1: "blackTranslucent", 2: "blackOpaque"}


def simulated(self, node):
    """The simulated metrics that the view or the controller carries: how Interface Builder draws it. The compiler does not read them."""
    out = []
    sb = node.take("IBUISimulatedStatusBarMetrics")
    if sb is not None:
        need(sb.cls == "IBUISimulatedStatusBarMetrics", "unexpected status bar metrics")
        style = sb.take("IBUIStatusBarStyle"); sb.done()
        need(style is None or style in STATUS_STYLES, f"unsupported status bar style {style}")
        el = ET.Element("simulatedStatusBarMetrics", {"key": "simulatedStatusBarMetrics"})
        if STATUS_STYLES.get(style):
            el.set("statusBarStyle", STATUS_STYLES[style])
        out.append(el)
    top = node.take("IBUISimulatedTopBarMetrics")
    if top is not None:
        need(top.cls == "IBUISimulatedNavigationBarMetrics", f"unsupported top bar metrics {top.cls}")
        prompted = top.take("IBUIPrompted"); top.done()
        out.append(ET.Element("simulatedNavigationBarMetrics", {"key": "simulatedTopBarMetrics", **({"prompted": yesno(prompted)} if prompted is not None else {})}))
    dest = node.take("IBUISimulatedDestinationMetrics")
    if dest is not None:
        need(dest.cls in ("IBUIScreenMetrics", "IBUISimulatedSizeMetrics"), f"unsupported destination metrics {dest.cls}")
        name = dest.take("IBUIDisplayName")
        for k in list(dest.props):
            dest.take(k)  # the screen of the canvas: Interface Builder only
        need(name in ("Freeform", "iPad Full Screen"), f"unsupported simulated screen {name}")
        out.append(ET.Element("simulatedScreenMetrics", {"key": "simulatedDestinationMetrics"}))
        if name == "iPad Full Screen":
            node.screen = (820.0, 1180.0)  # probes ipad3 to ipad6: ibtool lays the view out for the iPad of Xcode 27 (820 x 1180)
    return out


Doc.view_part, Doc.view_tail, Doc.subviews, Doc.simulated = view_part, view_tail, subviews, simulated


def e_IBUIView(self, node):
    el = ET.Element("view")
    kids = self.view_part(node, el) + self.subviews(node)
    kids += self.view_tail(node, el) + self.simulated(node)
    for k in kids:
        el.append(k)
    if getattr(node, "screen", None):
        import xib2nib
        xib2nib.resize(el, *node.screen)
    return el


Doc.e_IBUIView = e_IBUIView



def number_attr(node, el, key, attr, fmt=num):
    v = node.take(key)
    if v is not None:
        el.set(attr, fmt(v))


def e_IBUITableView(self, node):
    el = ET.Element("tableView")
    kids = self.view_part(node, el)
    a = node.take("IBUIAlwaysBounceVertical")
    if a is not None:
        el.set("alwaysBounceVertical", yesno(a))
    bz = node.take("IBUIBouncesZoom")
    if bz is not None:
        el.set("bouncesZoom", yesno(bz))
    sep = node.take("IBUISeparatorStyle") or 0  # absent: no separator (0465)
    need(sep in SEPARATORS, f"unsupported separator style {sep}")
    el.set("separatorStyle", SEPARATORS[sep])
    el.set("style", "plain")
    for key, attr in (("IBUIRowHeight", "rowHeight"), ("IBUISectionHeaderHeight", "sectionHeaderHeight"), ("IBUISectionFooterHeight", "sectionFooterHeight")):
        number_attr(node, el, key, attr)
    sh = node.take("IBUIShowsHorizontalScrollIndicator")
    if sh is not None:
        el.set("showsHorizontalScrollIndicator", yesno(sh))
    rows = node.take("IBUISectionIndexMinimumDisplayRowCount", -1)  # absent: -1 (probe table1)
    if rows:
        el.set("sectionIndexMinimumDisplayRowCount", str(rows))
    node.take("IBUIShowsSelectionImmediatelyOnTouchBegin")  # the default of the class
    kids += self.subviews(node) + self.view_tail(node, el)
    for k in kids:
        el.append(k)
    return el


SEPARATORS = {0: "none", 1: "default", 2: "singleLineEtched"}
Doc.e_IBUITableView = e_IBUITableView


ALIGN_H = {0: "center", 1: "left", 2: "right", 3: "fill"}
ALIGN_V = {0: "center", 1: "top", 2: "bottom", 3: "fill"}
TEXT_ALIGN = {0: "left", 1: "center", 2: "right"}
BASELINE = {0: "alignBaselines", 1: "alignCenters", 2: "none"}
BREAKS = {0: "wordWrap", 1: "charWrap", 2: "clip", 3: "headTruncation", 4: "tailTruncation", 5: "middleTruncation"}
SYSTEM_ITEMS = {0: "done", 1: "cancel", 2: "edit", 3: "save", 4: "add", 5: "flexibleSpace", 6: "fixedSpace", 7: "compose", 8: "reply", 9: "action", 10: "organize",
                11: "bookmarks", 12: "search", 13: "refresh", 14: "stop", 15: "camera", 16: "trash", 17: "play", 18: "pause", 19: "rewind", 20: "fastForward"}
BAR_STYLES = {0: "plain", 1: "bordered", 2: "done"}
BUTTON_TYPES = {0: "custom", 1: "roundedRect", 2: "detailDisclosure", 3: "infoLight", 4: "infoDark", 5: "contactAdd"}


def control_part(self, node, el):
    """The alignment properties of a control."""
    h, v = node.take("IBUIContentHorizontalAlignment"), node.take("IBUIContentVerticalAlignment")
    if h is not None:
        need(h in ALIGN_H, f"unsupported horizontal alignment {h}")
        el.set("contentHorizontalAlignment", ALIGN_H[h])
    if v is not None:
        need(v in ALIGN_V, f"unsupported vertical alignment {v}")
        el.set("contentVerticalAlignment", ALIGN_V[v])


def plain_view(self, node, tag, fields=None):
    """A view of a class that only adds a few properties: fields = {archive key: (attribute, conversion)}."""
    el = ET.Element(tag)
    kids = self.view_part(node, el)
    self.control_part(node, el)
    for key, (attr, conv) in (fields or {}).items():
        v = node.take(key)
        if v is not None:
            el.set(attr, conv(v))
    return el, kids


def finish(self, node, el, kids, more=()):
    kids += list(more) + self.subviews(node) + self.view_tail(node, el) + self.simulated(node)
    for k in kids:
        el.append(k)
    return el


Doc.control_part, Doc.plain_view, Doc.finish = control_part, plain_view, finish


def e_IBUILabel(self, node):
    el = ET.Element("label")
    kids = self.view_part(node, el)
    text = node.take("IBUIText")
    if text is not None:
        el.set("text", text)
    align = node.take("IBUITextAlignment")
    if align is not None:
        need(align in TEXT_ALIGN, f"unsupported text alignment {align}")
        el.set("textAlignment", TEXT_ALIGN[align])
    el.set("lineBreakMode", "tailTruncation")
    lines = node.take("IBUINumberOfLines")
    if lines is not None:
        el.set("numberOfLines", str(lines))
    base = node.take("IBUIBaselineAdjustment")
    if base is not None:
        need(base in BASELINE, f"unsupported baseline adjustment {base}")
        el.set("baselineAdjustment", BASELINE[base])
    shrink = node.take("IBUIAutoshrinkMode")  # 0, 1, 2 and 3 give the same nib (probes lb2 to lb6)
    need(shrink in (None, 0, 1, 2, 3), f"unsupported autoshrink mode {shrink}")
    least, scale = node.take("IBUIMinimumFontSize"), node.take("IBUIMinimumScaleFactor")
    el.set("adjustsFontSizeToFit", "YES")  # a label of an archive always shrinks to fit (probe lb0)
    if least is not None:
        el.set("minimumFontSize", num(least))
    if scale is not None:
        el.set("minimumScaleFactor", num(scale))
    node.take("useAutomaticPreferredMaxLayoutWidth")
    width = node.take("preferredMaxLayoutWidth")
    if width is not None and DECLARED[0]:  # ibtool leaves it out of the nib of an archive that does not declare its smallest Xcode
        el.set("preferredMaxLayoutWidth", num(width))
    more = []
    fd = take_font(node)
    if fd is not None:
        more.append(fd)
    tc = node.take("IBUITextColor")
    more.append(color_element(tc, "textColor") if tc is not None else ET.Element("color", {"key": "textColor", **({"cocoaTouchSystemColor": "blackColor"} if DECLARED[0] else
                {"red": "0", "green": "0", "blue": "0", "alpha": "1", "colorSpace": "calibratedRGB"})}))  # a label without a text colour is black (probes lb0 and dev4600)
    if node.has("IBUIHighlightedColor"):
        hc = node.take("IBUIHighlightedColor")
        more.append(ET.Element("nil", {"key": "highlightedColor"}) if hc is None else color_element(hc, "highlightedColor"))
    sc, off = node.take("IBUIShadowColor"), node.take("IBUIShadowOffset")
    if sc is not None:
        more.append(color_element(sc, "shadowColor"))
    if off is not None:
        w, h = off.strip("{}").split(", ")
        more.append(ET.Element("size", {"key": "shadowOffset", "width": num(float(w)), "height": num(float(h))}))
    return self.finish(node, el, kids, more)


def is_default_blue(c):
    """The blue of a rounded button's title: Interface Builder 4 wrote it, ibtool leaves it out (0391)."""
    import struct
    f32 = lambda x: struct.unpack("<f", struct.pack("<f", x))[0]
    try:
        got = [f32(float(c.get(k))) for k in ("red", "green", "blue")]
    except (TypeError, ValueError):
        return False
    return got == [f32(50 / 255), f32(79 / 255), f32(133 / 255)]


def e_IBUIButton(self, node):
    el = ET.Element("button")
    kids = self.view_part(node, el)
    self.control_part(node, el)
    kind = node.take("IBUIButtonType")
    need(kind is None or kind in BUTTON_TYPES, f"unsupported button type {kind}")
    if kind is not None:
        el.set("buttonType", BUTTON_TYPES[kind])
    el.set("lineBreakMode", "middleTruncation")
    more = []
    fd = take_font(node)
    if fd is not None:
        more.append(fd)
    states = {}
    for key, state, attr in (("IBUINormalTitle", "normal", "title"), ("IBUINormalTitleColor", "normal", "titleColor"), ("IBUINormalTitleShadowColor", "normal", "titleShadowColor"),
                             ("IBUIHighlightedTitleColor", "highlighted", "titleColor")):
        if node.has(key):
            states.setdefault(state, []).append((attr, node.take(key)))
    for state in ("normal", "highlighted"):
        if state in states:
            st = ET.Element("state", {"key": state})
            for attr, v in states[state]:
                if attr == "title":
                    st.set("title", v)
                else:
                    c = color_element(v, attr)
                    if not (state == "normal" and attr == "titleColor" and is_default_blue(c)):
                        st.append(c)
            more.append(st)
    return self.finish(node, el, kids, more)


def e_IBUIImageView(self, node):
    el = ET.Element("imageView")
    kids = self.view_part(node, el)
    img = node.take("IBUIImage")
    if img is not None:
        need(img.cls == "NSCustomResource", "an image that is not a resource")
        need(img.take("NSClassName") == "NSImage", "an image resource of another class")
        name = img.take("NSResourceName"); img.done()
        el.set("image", name)
    return self.finish(node, el, kids)


def refit(kids, width=None, height=None, switch=False):
    """Give a control the size that the system gives it, as ibtool does for an archive (probes sw0 to sw8, sl0 to sl2).
    The flexible margins of its mask take the change. With none flexible in a direction, a height change keeps the middle."""
    r = next(k for k in kids if k.tag == "rect"); m = next(k for k in kids if k.tag == "autoresizingMask")
    on = lambda n: m.get(n) == "YES"
    need(not (width is not None and on("widthSizable")) and not (height is not None and on("heightSizable")), "a control with a sizable mask was not measured")
    x, y, w, h = (float(r.get(k)) for k in ("x", "y", "width", "height"))
    if width is not None:
        right = on("flexibleMaxX"); share = (0.5 if on("flexibleMinX") else 1.0) if right else 0.0
        x += (w - width) - 28 * share  # an archive switch is 79 wide for the margins: 94 - 51 - 28 (see sw0 to sw8)
        r.set("width", num(width))
    if height is not None:
        d = height - h; top, bottom = on("flexibleMinY"), on("flexibleMaxY")
        if switch:  # probes sw0 to sw8 and swb0 to swb5: a margin below only keeps the top of a 27 point switch; else the middle stays
            need(not (top and not bottom), "a switch with a flexible top margin only was not measured")
            y = math.floor(y + (h - 27) / 2) if bottom and not top else y + (h - 31) / 2
        else:
            y -= d * ((0.5 if bottom else 1.0) if top else 0.0) if (top or bottom) else d / 2
        r.set("height", num(height))
    r.set("x", num(x)); r.set("y", num(y))


def e_IBUISlider(self, node):
    el, kids = self.plain_view(node, "slider", {"IBUIValue": ("value", num)})
    node.take("IBUIMinValue"); node.take("IBUIMaxValue")
    el.set("minValue", "0.0"); el.set("maxValue", "1")  # probes slb0 to slb5: ibtool keeps neither the minimum nor the maximum of an archive
    el.attrib.setdefault("value", "0")
    refit(kids, height=float(next(k for k in kids if k.tag == "rect").get("height")) + 6)  # probes sl0 to sl2: 23, 29 and 40 become 29, 35 and 46
    return self.finish(node, el, kids)


def e_IBUISwitch(self, node):
    el, kids = self.plain_view(node, "switch", {"IBUIOn": ("on", yesno)})
    refit(kids, width=51, height=31, switch=True)  # probes sw0 to sw8: the size of an iOS 7 switch
    return self.finish(node, el, kids)


def e_IBUIPageControl(self, node):
    el, kids = self.plain_view(node, "pageControl", {"IBUINumberOfPages": ("numberOfPages", str)})
    mk = [k for k in kids if k.tag == "autoresizingMask"][0]
    if mk.get("widthSizable") == "YES":  # probes pg0 to pg5: a page control that stretches moves one point to the left
        fr = [k for k in kids if k.tag == "rect"][0]; fr.set("x", num(float(fr.get("x")) - 1))
    return self.finish(node, el, kids)


def traits(self, node):
    t = node.take("IBUITextInputTraits")
    if t is None:
        return []
    need(t.cls == "IBUITextInputTraits", "unexpected text input traits")
    el = ET.Element("textInputTraits", {"key": "textInputTraits"})
    for key, name, values in (("IBUIAutocapitalizationType", "autocapitalizationType", CAPS), ("IBUIAutocorrectionType", "autocorrectionType", YES_NO), ("IBUISpellCheckingType", "spellCheckingType", YES_NO),
                              ("IBUIKeyboardType", "keyboardType", KEYBOARDS), ("IBUIKeyboardAppearance", "keyboardAppearance", LOOKS), ("IBUIReturnKeyType", "returnKeyType", RETURNS)):
        v = t.take(key)
        if v is not None:
            need(v in values, f"unsupported {key} {v}")
            el.set(name, values[v])
    for key, name in (("IBUIEnablesReturnKeyAutomatically", "enablesReturnKeyAutomatically"), ("IBUISecureTextEntry", "secureTextEntry")):
        v = t.take(key)
        if v is not None:
            el.set(name, "YES" if v else "NO")
    t.take("targetRuntimeIdentifier"); t.done()
    return [el]


CAPS = {0: "none", 1: "words", 2: "sentences", 3: "allCharacters"}
YES_NO = {0: "default", 1: "no", 2: "yes"}
LOOKS = {0: "default", 1: "alert"}
KEYBOARDS = dict(enumerate(("default", "alphabet", "numbersAndPunctuation", "URL", "numberPad", "phonePad", "namePhonePad", "emailAddress", "decimalPad", "twitter")))
RETURNS = {0: "default", 1: "go", 2: "google", 3: "join", 4: "next", 5: "route", 6: "search", 7: "send", 8: "yahoo", 9: "done", 10: "emergencyCall"}
BORDERS = {0: "none", 1: "line", 2: "bezel", 3: "roundedRect"}
CLEAR = {0: "never", 1: "whileEditing", 2: "unlessEditing", 3: "always"}
Doc.traits = traits


def e_IBUITextField(self, node):
    el, kids = self.plain_view(node, "textField", {"IBUIText": ("text", str), "IBUIPlaceholder": ("placeholder", str), "IBUIBorderStyle": ("borderStyle", lambda v: BORDERS[v]),
                                                    "IBUIMinimumFontSize": ("minimumFontSize", num), "IBUIClearButtonMode": ("clearButtonMode", lambda v: CLEAR[v])})
    el.attrib.setdefault("contentHorizontalAlignment", "left")  # a text field is aligned left unless the archive says otherwise
    for key, attr in (("IBUIAdjustsFontSizeToFit", "adjustsFontSizeToFit"), ("IBUIClearsOnBeginEditing", "clearsOnBeginEditing")):
        v = node.take(key)
        if v is not None:
            el.set(attr, yesno(v))
    more = []
    fd = take_font(node)
    if fd is not None:
        more.append(fd)
    tc = node.take("IBUITextColor")
    if tc is not None:
        more.append(color_element(tc, "textColor"))
    return self.finish(node, el, kids, more + self.traits(node))


def e_IBUITextView(self, node):
    el = ET.Element("textView")
    kids = self.view_part(node, el)
    text = node.take("IBUIText")
    if text is not None:
        el.set("text", text)
    ed = node.take("IBUIEditable")
    if ed is not None:
        el.set("editable", yesno(ed))
    sh = node.take("IBUIShowsHorizontalScrollIndicator")
    if sh is not None:
        el.set("showsHorizontalScrollIndicator", yesno(sh))
    more = []
    fd = take_font(node)
    if fd is not None:
        more.append(fd)
    return self.finish(node, el, kids, more + self.traits(node))


def e_IBUIToolbar(self, node):
    el = ET.Element("toolbar")
    kids = self.view_part(node, el)
    items = node.take("IBUIItems") or []
    box = ET.Element("items")
    for it in items:
        box.append(self.element(it))
    return self.finish(node, el, kids, [box] if len(box) else [])


def e_IBUIBarButtonItem(self, node):
    el = ET.Element("barButtonItem", {"id": self.ident(node)})
    title = node.take("IBUITitle")
    if title is not None:
        el.set("title", title)
    style = node.take("IBUIStyle")
    need(style is None or style in BAR_STYLES, f"unsupported bar button style {style}")
    el.set("style", BAR_STYLES[style or 0])  # an item without IBUIStyle is plain (the compiler's default would be bordered)
    system = node.take("IBUISystemItemIdentifier")
    if system is not None:
        need(system in SYSTEM_ITEMS, f"unsupported system item {system}")
        el.set("systemItem", SYSTEM_ITEMS[system])
    number_attr(node, el, "IBUIWidth", "width")
    node.take("IBUIToolbar"); node.take("IBUINavigationItem")
    self.custom(node, el)
    return el


def e_IBUINavigationBar(self, node):
    el = ET.Element("navigationBar")
    kids = self.view_part(node, el)
    items = node.take("IBUIItems") or []
    box = ET.Element("items")
    for it in items:
        box.append(self.element(it))
    return self.finish(node, el, kids, [box] if len(box) else [])


def e_IBUINavigationItem(self, node):
    el = ET.Element("navigationItem", {"id": self.ident(node)})
    if node.has("IBUINavigationBar"):
        node.take("IBUINavigationBar")  # changes nothing (probes nav0-bar and nav1-bar)
    if node.has("IBUITitle"):
        t = node.take("IBUITitle")
        if t:
            el.set("title", t)
    for key, name in (("IBUILeftBarButtonItem", "leftBarButtonItem"), ("IBUIRightBarButtonItem", "rightBarButtonItem")):
        b = node.take(key)
        if b is not None:
            el.append(self.element(b, name))
    self.custom(node, el)
    return el


def e_IBMKMapView(self, node):
    el = ET.Element("mapView", {"showsCompass": "NO"})  # an archived map has no compass (0086)
    kids = self.view_part(node, el)
    return self.finish(node, el, kids)


def e_IBUIWindow(self, node):
    el = ET.Element("window")
    kids = self.view_part(node, el)
    r = node.take("IBUIResizesToFullScreen")
    if r is not None:
        el.set("resizesToFullScreen", yesno(r))
    return self.finish(node, el, kids)


def e_IBUICustomObject(self, node):
    el = ET.Element("customObject", {"id": self.ident(node)})
    self.custom(node, el)
    return el


def e_IBUIViewController(self, node):
    el = ET.Element("viewController", {"id": self.ident(node)})
    name = node.take("IBUINibName")
    if name:
        el.set("nibName", name)
    t = node.take("IBUITitle")
    if t:
        el.set("title", t)
    self.custom(node, el)
    node.take("IBUIHorizontal")
    node.take("IBUIParentViewController")
    m = node.take("IBUISimulatedOrientationMetrics")
    if m is not None:
        m.take("IBUIInterfaceOrientation"); m.take("interfaceOrientation"); m.done()
    item = node.take("IBUINavigationItem")
    if item is not None:
        el.append(self.element(item, "navigationItem"))
    for k in self.simulated(node):
        el.append(k)
    return el


def e_IBUINavigationController(self, node):
    el = ET.Element("navigationController", {"id": self.ident(node)})
    self.custom(node, el)
    node.take("IBUIHorizontal")
    t = node.take("IBUITitle")
    if t is not None:
        el.set("title", t)
    bar = node.take("IBUINavigationBar")
    if bar is not None:
        el.append(self.element(bar, "navigationBar"))
    vcs = node.take("IBUIViewControllers") or []
    box = ET.Element("viewControllers")
    for v in vcs:
        box.append(self.element(v))
    if len(box):
        el.append(box)
    node.take("IBUISimulatedOrientationMetrics")
    for k in self.simulated(node):
        el.append(k)
    return el


for _n, _f in list(globals().items()):
    if _n.startswith("e_IB"):
        setattr(Doc, _n, _f)

def connection_elements(self):
    """Outlets and actions go on the element of their source, in the order of the records."""
    for rec in self.conns:
        con = rec.take("connection")
        ident = rec.take("connectionID") if rec.has("connectionID") else rec.take("id")
        rec.done()
        src, dst, label = con.take("source"), con.take("destination"), con.take("label")
        if con.cls == "IBCocoaTouchOutletConnection":
            at = {"property": label, "destination": self.ident(dst), "id": str(ident)}
            tag = "outlet"
        elif con.cls == "IBCocoaTouchEventConnection":
            kind = con.take("IBEventType")
            if kind is None:
                need(src.cls == "IBUIBarButtonItem", f"an action of {src.cls} without an event type")
                at = {"selector": label, "destination": self.ident(dst), "id": str(ident)}
            else:
                need(kind in EVENTS, f"unsupported event type {kind}")
                at = {"selector": label, "destination": self.ident(dst), "eventType": EVENTS[kind], "id": str(ident)}
            tag = "action"
        else:
            raise ValueError(f"unsupported connection {con.cls}")
        con.done()
        el = self.out[id(src)]
        box = el.find("connections")
        if box is None:
            box = ET.SubElement(el, "connections")
        ET.SubElement(box, tag, at)


# the number of an event is the place of its bit in UIControlEvents (all of these are measured)
EVENTS = {**dict(enumerate(("touchDown", "touchDownRepeat", "touchDragInside", "touchDragOutside", "touchDragEnter", "touchDragExit", "touchUpInside", "touchUpOutside", "touchCancel"), 1)),
          13: "valueChanged", 14: "primaryActionTriggered", **dict(enumerate(("editingDidBegin", "editingChanged", "editingDidEnd", "editingDidEndOnExit"), 17))}
Doc.attach_connections = connection_elements


def resources(self, objs):
    names = {}
    for e in objs.iter("imageView"):
        pass
    return None


Doc.resources = resources


def document(root):
    """The `<document>` element of an `<archive>` element."""
    return Doc(root).document()
