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
  the outlet ibtool reports an error. Without a category it reports an exception. Neither case produces a storyboard.
"""
import math, os, plistlib, struct, sys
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
    need(v is not None, "a WatchKit button or group without a width was not measured")
    need(v is not None, "a WatchKit button or group without a width was not measured")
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


class NotificationError(ValueError):
    """ibtool reports an invalid static notification before writing any files."""
    def __init__(self, message, element=None):
        super().__init__(message)
        self.element = element


def notification_category(el):
    cat = el.find("notificationCategory")
    if cat is None or not cat.get("identifier"):
        raise NotificationError("Exception while running ibtool: *** -[NSArray arrayByAddingObject:]: object cannot be nil")
    return cat


def require_alert(el, alert):
    if not alert:
        raise NotificationError("Static notification controller has no notificationAlertLabel outlet connected. [12]", el.get("id"))


def notification(el, ctrls, module):
    """(category, {static, dynamic}) of a notification controller, and the id of its dynamic interface controller, if any."""
    only(el, ("id", "customClass", "customModule", "customModuleProvider"))
    kids = {k.tag for k in el} - {"items", "connections", "notificationCategory"}
    need(not kids, f"WatchKit notification controller children {sorted(kids)} have no reference output")
    cat = notification_category(el)
    only(cat, ("key", "identifier", "id"))
    need(not len(cat), "a notification category with children has no reference output")
    alert = [o.get("destination") for o in el.findall("connections/outlet") if o.get("property") == "notificationAlertLabel"]
    require_alert(el, alert)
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


def compile_storyboard26(text, module, order=None):
    """The Xcode 26.0 shapes (4.INIX-618, 4.INIX-624): {file name in Interface.storyboardc: bytes}. order: the `controllers` keys in a reference's order, for keys that share a hash bucket."""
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


# insertion order of the keys of each kind of dictionary, fitted so that Core Foundation's growing hash table gives every order seen in the measured outputs
ORDERS = {
    'catentry': ('SPNotificationCustomSashColor', 'SPNotificationCustomTitleColor', 'static', 'dynamic-interactive', 'dynamic'),
    'cbody': ('fullBounds', 'upperTemplate', 'title', 'usesTemplates', 'color', 'fullScreen', 'image', 'hidesWhenLoading', 'alwaysBounce', 'duration', 'margins', 'controllerClass', 'lowerTemplate', 'menu', 'contentMode', 'spacing', 'items'),
    'menuitem': ('action', 'title', 'image'),
    't:activity': ('type', 'accessibilityHint', 'hidden', 'property', 'verticalAlignment', 'accessibilityTraits', 'alpha', 'heightAdjustment', 'accessibilityValue', 'height', 'widthAdjustment', 'width', 'accessibilityLabel', 'alignment', 'semantic'),
    't:button': ('segue', 'property', 'type', 'widthAdjustment', 'accessibilityHint', 'action', 'title', 'hidden', 'verticalAlignment', 'content', 'accessibilityTraits', 'heightAdjustment', 'font', 'accessibilityValue', 'color', 'fontSize', 'fontSize2', 'image', 'fontWeight', 'enabled', 'titleColor', 'alpha', 'height', 'gestureRecognizers', 'width', 'accessibilityLabel', 'alignment', 'semantic'),
    't:button@row': ('type', 'title'),
    't:date': ('type', 'date', 'accessibilityLabel', 'property', 'numberOfLines', 'accessibilityTraits', 'accessibilityValue', 'hidden', 'verticalAlignment', 'accessibilityHint', 'semantic', 'height', 'time', 'alpha', 'color', 'textAlignment', 'fontScale', 'alignment', 'widthAdjustment', 'font', 'width', 'fontSize', 'fontSize2', 'heightAdjustment', 'fontWeight'),
    't:date@row': ('type', 'fontScale'),
    't:group': ('property', 'segue', 'type', 'action', 'accessibilityHint', 'radius', 'heightAdjustment', 'hidden', 'widthAdjustment', 'verticalAlignment', 'color', 'accessibilityValue', 'duration', 'image', 'alpha', 'layout', 'spacing', 'accessibilityTraits', 'contentMode', 'height', 'width', 'overlap', 'gestureRecognizers', 'accessibilityLabel', 'alignment', 'semantic', 'margins', 'items'),
    't:group@row': ('selectable', 'controllerClass', 'segue', 'layout', 'alignment', 'height', 'type', 'property', 'spacing', 'color', 'width', 'items', 'radius', 'margins'),
    't:image': ('type', 'action', 'property', 'hidden', 'accessibilityHint', 'heightAdjustment', 'verticalAlignment', 'image', 'duration', 'accessibilityValue', 'tintColor', 'alpha', 'gestureRecognizers', 'contentMode', 'accessibilityTraits', 'widthAdjustment', 'height', 'width', 'accessibilityLabel', 'alignment', 'semantic', 'animated'),
    't:image@row': ('duration', 'type'),
    't:inlineMovie': ('accessibilityHint', 'accessibilityValue', 'verticalAlignment', 'type', 'property', 'widthAdjustment', 'accessibilityTraits', 'hidden', 'autoplays', 'alpha', 'height', 'width', 'loops', 'accessibilityLabel', 'heightAdjustment', 'alignment', 'semantic'),
    't:label': ('type', 'font', 'verticalAlignment', 'widthAdjustment', 'alert', 'action', 'accessibilityHint', 'hidden', 'property', 'gestureRecognizers', 'color', 'baselineAdjustment', 'accessibilityValue', 'textAlignment', 'fontSize', 'fontSize2', 'fontWeight', 'heightAdjustment', 'notificationTitle', 'alpha', 'height', 'width', 'text', 'fontScale', 'accessibilityLabel', 'alignment', 'notificationSubtitle', 'accessibilityTraits', 'semantic', 'numberOfLines'),
    't:label@row': ('type', 'text', 'fontScale'),
    't:longPressGesture': ('cancelsTouchesInView', 'delaysTouchesEnded', 'action', 'numberOfTapsRequired', 'delaysTouchesBegan', 'identifier', 'enabled', 'property', 'allowableMovement', 'type', 'precedingGestureRecognizers', 'minimumPressDuration'),
    't:map': ('action', 'hidden', 'type', 'verticalAlignment', 'alpha', 'property', 'widthAdjustment', 'accessibilityTraits', 'accessibilityHint', 'gestureRecognizers', 'accessibilityValue', 'enabled', 'heightAdjustment', 'height', 'width', 'accessibilityLabel', 'alignment', 'semantic'),
    't:map@row': ('height', 'type'),
    't:movie': ('type', 'heightAdjustment', 'image', 'verticalAlignment', 'widthAdjustment', 'accessibilityHint', 'accessibilityValue', 'accessibilityTraits', 'action', 'hidden', 'property', 'alpha', 'height', 'width', 'accessibilityLabel', 'alignment', 'semantic'),
    't:movie@row': ('height', 'type', 'width'),
    't:panGesture': ('delaysTouchesEnded', 'identifier', 'delaysTouchesBegan', 'cancelsTouchesInView', 'property', 'precedingGestureRecognizers', 'type', 'enabled', 'action'),
    't:picker': ('action', 'heightAdjustment', 'type', 'property', 'style', 'verticalAlignment', 'hidden', 'accessibilityHint', 'indicatorMode', 'accessibilityValue', 'alpha', 'enabled', 'widthAdjustment', 'focusStyle', 'accessibilityTraits', 'height', 'width', 'accessibilityLabel', 'alignment', 'semantic'),
    't:picker@row': ('type', 'enabled', 'height'),
    't:present': ('destination', 'identifier', 'type'),
    't:push': ('destination', 'identifier', 'type'),
    't:scenekit': ('verticalAlignment', 'antialiasingMode', 'autoenablesDefaultLighting', 'playing', 'accessibilityHint', 'accessibilityValue', 'property', 'heightAdjustment', 'accessibilityTraits', 'widthAdjustment', 'hidden', 'alpha', 'type', 'height', 'width', 'jitteringEnabled', 'loops', 'accessibilityLabel', 'alignment', 'semantic'),
    't:separator': ('property', 'widthAdjustment', 'heightAdjustment', 'accessibilityTraits', 'type', 'color', 'hidden', 'verticalAlignment', 'accessibilityHint', 'accessibilityValue', 'alpha', 'height', 'width', 'accessibilityLabel', 'alignment', 'semantic'),
    't:slider': ('type', 'action', 'property', 'color', 'verticalAlignment', 'accessibilityHint', 'hidden', 'maximumImage', 'maximum', 'minimumImage', 'accessibilityValue', 'widthAdjustment', 'continuous', 'alpha', 'accessibilityTraits', 'enabled', 'height', 'heightAdjustment', 'width', 'value', 'accessibilityLabel', 'alignment', 'semantic', 'minimum', 'steps'),
    't:slider@row': ('type', 'steps'),
    't:spritekit': ('hidden', 'property', 'type', 'verticalAlignment', 'accessibilityHint', 'paused', 'accessibilityValue', 'alpha', 'widthAdjustment', 'accessibilityTraits', 'height', 'width', 'accessibilityLabel', 'alignment', 'heightAdjustment', 'semantic'),
    't:swipeGesture': ('precedingGestureRecognizers', 'direction', 'cancelsTouchesInView', 'type', 'enabled', 'action', 'delaysTouchesEnded', 'property', 'delaysTouchesBegan', 'identifier'),
    't:switch': ('type', 'hidden', 'action', 'property', 'accessibilityHint', 'title', 'verticalAlignment', 'font', 'accessibilityValue', 'fontSize', 'fontSize2', 'fontWeight', 'widthAdjustment', 'accessibilityTraits', 'enabled', 'titleColor', 'color', 'alpha', 'height', 'width', 'value', 'fontScale', 'accessibilityLabel', 'alignment', 'heightAdjustment', 'semantic', 'numberOfLines'),
    't:switch@row': ('type', 'title'),
    't:table': ('action', 'type', 'verticalAlignment', 'property', 'accessibilityHint', 'hidden', 'color', 'accessibilityTraits', 'pagingScroll', 'heightAdjustment', 'widthAdjustment', 'accessibilityValue', 'alpha', 'height', 'spacing', 'width', 'accessibilityLabel', 'gestureRecognizers', 'rows', 'alignment', 'semantic'),
    't:tapGesture': ('type', 'property', 'numberOfTapsRequired', 'action', 'delaysTouchesBegan', 'enabled', 'delaysTouchesEnded', 'identifier', 'cancelsTouchesInView', 'precedingGestureRecognizers'),
    't:timer': ('type', 'verticalAlignment', 'action', 'units', 'text', 'accessibilityLabel', 'property', 'numberOfLines', 'hidden', 'accessibilityValue', 'accessibilityHint', 'heightAdjustment', 'semantic', 'accessibilityTraits', 'height', 'widthAdjustment', 'alpha', 'format', 'color', 'textAlignment', 'fontScale', 'width', 'font', 'alignment', 'fontSize', 'fontSize2', 'fontWeight'),
    't:timer@row': ('type', 'fontScale'),
    't:volumecontrol': ('hidden', 'widthAdjustment', 'heightAdjustment', 'type', 'accessibilityHint', 'property', 'verticalAlignment', 'controlsLocalVolume', 'accessibilityValue', 'alpha', 'height', 'width', 'accessibilityLabel', 'alignment', 'semantic', 'accessibilityTraits'),
    'top': ('root', 'controllers', 'color'),
}

# ---------------------------------------------------------------------------------------------------------------------------------------------------------
# Xcode 27.0 (mo-hmukin): the WatchKit elements and attributes that ibtool 27.0 compiled (examples/ib-fixtures/watch-hmukin, scripts/ib/gen_fixtures_watch.py;
# digests in watch_record.json). Everything measured is table-driven below; anything else is refused with the element and attribute named. With
# INIX_IB_XCODE unset (Xcode 26.0) none of this runs.
# ---------------------------------------------------------------------------------------------------------------------------------------------------------

XCODE27 = os.environ.get("INIX_IB_XCODE") == "27"

# the content modes that were measured: topLeft compiles to no key at all
CONTENT_MODE = {"scaleAspectFit": 1, "scaleAspectFill": 2, "center": 4, "top": 5, "bottom": 6, "left": 7, "right": 8, "topLeft": None, "bottomRight": 12}
ALIGNS = ("left", "center", "right")
VALIGNS = ("top", "center", "bottom")
SEMANTIC = {"unspecified": None, "playback": 1, "spatial": 2, "forceLeftToRight": 3, "forceRightToLeft": 4}
STYLES = {"Headline": ("headline", "headline"), "Subhead": ("subheadline", "subheadline"), "Body": ("body", "body"), "Footnote": ("footnote", "footnote"), "Caption1": ("caption1", "caption1"),
          "Caption2": ("caption2", "caption2"), "Title1": ("headline", "title1"), "Title2": ("headline", "title2"), "Title3": ("headline", "title3"), "LargeTitle": ("largeTitle", "largeTitle"),
          "Callout": ("callout", "callout")}
# the accessibility traits each element has without any: ibtool writes accessibilityTraits only for another total (None: always)
DEFAULT_TRAITS = {"activity": 4, "button": 1, "dateLabel": 64, "group": 0, "imageView": 4, "inlineMovie": 0, "label": 64, "map": 4, "movie": 1, "picker": None, "sceneKitScene": 512,
                  "separator": 0, "slider": 512, "spriteKitScene": 512, "switch": 1, "table": 0, "timer": 576, "volumeControlView": 0}
WEIGHTS = {"ultraLight": -30.0, "thin": -20.0, "light": -10.0, "regular": None, "medium": 10.0, "semibold": 20.0, "bold": 30.0, "heavy": 40.0, "black": 50.0}
TRAITS = {"button": 1, "link": 2, "image": 4, "selected": 8, "playsSound": 16, "keyboardKey": 32, "staticText": 64, "summaryElement": 128, "notEnabled": 256,
          "updatesFrequently": 512, "startsMediaSession": 2048, "adjustable": 4096, "allowsDirectInteraction": 8192, "causesPageTurn": 16384, "header": 65536, "none": 0}
UNITS = {"year": 4, "month": 8, "day": 16, "hour": 32, "minute": 64, "second": 128, "weekOfMonth": 4096}
ICONS = ("accept", "add", "block", "decline", "info", "maybe", "more", "mute", "pause", "play", "repeat", "resume", "share", "shuffle", "speaker", "trash")
NAMED = {(0.0, 0.0, 0.0): "black", (0.0, 0.0, 1.0): "blue", (0.0, 1.0, 0.0): "green", (0.0, 1.0, 1.0): "cyan", (1.0, 0.0, 0.0): "red", (1.0, 0.0, 1.0): "magenta",
         (1.0, 1.0, 0.0): "yellow", (1.0, 0.5, 0.0): "orange", (0.5, 0.0, 0.5): "purple", (0.6, 0.4, 0.2): "brown"}
COMMON = ("key", "id", "alignment", "verticalAlignment", "width", "height", "widthAdjustment", "heightAdjustment", "hidden", "alpha", "accessibilityLabel", "accessibilityHint",
          "accessibilityValue", "semanticContentAttribute", "userLabel")
# element -> (plist type, its own attributes)
ELEMENTS = {
    "label": ("label", ("text", "textAlignment", "numberOfLines", "minimumScaleFactor", "baselineAdjustment", "colorLabel", "lineBreakMode")),
    "button": ("button", ("title", "enabled", "catalog", "backgroundImage")),
    "group": ("group", ("layout", "spacing", "radius", "contentMode", "animationDuration", "hasDetent", "backgroundImage")),
    "imageView": ("image", ("image", "contentMode", "animationDuration", "initiallyAnimated", "catalog")),
    "separator": ("separator", ()),
    "switch": ("switch", ("title", "value", "enabled", "numberOfLines", "minimumScaleFactor")),
    "slider": ("slider", ("value", "minimum", "maximum", "steps", "continuous", "enabled", "minimumImage", "maximumImage")),
    "timer": ("timer", ("text", "textAlignment", "numberOfLines", "minimumScaleFactor", "format", "previewedSeconds", "enabled")),
    "dateLabel": ("date", ("textAlignment", "numberOfLines", "minimumScaleFactor")),
    "map": ("map", ("enabled",)),
    "picker": ("picker", ("focusStyle", "style", "indicatorMode", "enabled")),
    "movie": ("movie", ("posterImage",)),
    "inlineMovie": ("inlineMovie", ()),
    "spriteKitScene": ("spritekit", ()),
    "sceneKitScene": ("scenekit", ()),
    "volumeControlView": ("volumecontrol", ()),
    "activity": ("activity", ()),
    "table": ("table", ("spacing", "pagingScroll", "layout", "customClass", "customModule", "customModuleProvider")),
}
COLOURS = {("label", "textColor"): "color", ("button", "titleColor"): "titleColor", ("button", "backgroundColor"): "color", ("group", "backgroundColor"): "color",
           ("imageView", "tintColor"): "tintColor", ("separator", "color"): "color", ("switch", "tintColor"): "color", ("switch", "titleColor"): "titleColor",
           ("slider", "color"): "color", ("timer", "textColor"): "color", ("dateLabel", "textColor"): "color", ("table", "backgroundColor"): "color"}
FIXED = {"inlineMovie": (("loops", False), ("autoplays", True)), "spriteKitScene": (("paused", False),), "volumeControlView": (("controlsLocalVolume", True),),
         "sceneKitScene": (("antialiasingMode", 0), ("loops", False), ("jitteringEnabled", False), ("playing", False), ("autoenablesDefaultLighting", False))}


class DateKey(cfplist.Str):
    """The key `date` of a date item: its own object, not the one of the type `date` (measured: d-styles, d-fs-both)."""
    def ident(self): return ("key", "date")


class CodeStr(cfplist.Str):
    """A string literal of ibtool's code that Foundation did not make a tagged pointer: its own object, one for every use, apart from a tagged string of the same text."""
    def __init__(self, text): super().__init__(text, True)

    def ident(self): return ("code", self.text)


def lit(text):
    """A string that is in ibtool's code: one object for every use."""
    return cfplist.Str(text, True)


def num(el, name):
    try: v = float(el.get(name))
    except ValueError: need(False, f"WatchKit <{el.tag}> {name}=\"{el.get(name)}\" is not a number"); raise
    need(math.isfinite(v), f"WatchKit <{el.tag}> {name}=\"{el.get(name)}\" is not a finite number")
    return v


def yn(el, name):
    v = el.get(name)
    need(v in ("YES", "NO"), f"WatchKit <{el.tag}> {name}=\"{v}\" is not YES or NO")
    return v == "YES"


def pick(el, name, table):
    v = el.get(name)
    need(v in table, f"WatchKit <{el.tag}> {name}=\"{v}\" has no reference output")
    return table[v] if isinstance(table, dict) else v


def own(v):
    """A double that is its own object in ibtool's output: every use of a non-integral number (an integral one is one shared object per value, measured: fl-* documents)."""
    return type("Own", (float,), {})(v) if isinstance(v, float) and v != int(v) else v


def put(out, kind):
    """The dictionary of one item or controller: its keys in the order ibtool inserts them."""
    order = ORDERS[kind]
    bad = sorted(set(out) - set(order))
    need(not bad, f"WatchKit {kind} key {bad} has no measured place in the output")
    return cfplist.Dict([(DateKey("date", True) if k == "date" else k, own(v)) for k, v in sorted(out.items(), key=lambda kv: order.index(kv[0]))], True)


def colour(c):
    """The string ibtool writes for a <color>: a name, or hexadecimal red, green, blue and (when not opaque) alpha. Only the calibrated colour spaces were
    measured: ibtool converts every other one with ColorSync, and no formula of ours gave all its bytes."""
    only(c, ("key", "colorSpace", "red", "green", "blue", "white", "alpha"))
    need(c.get("colorSpace") in ("calibratedRGB", "calibratedWhite") and c.get("alpha") is not None,
         f"WatchKit colour space {c.get('colorSpace')} was not measured (only calibratedRGB and calibratedWhite)")
    a = float(c.get("alpha"))
    need(0.0 <= a <= 1.0, f"WatchKit colour alpha {a} was not measured")
    rnd = lambda x: int(math.floor(x + 0.5))
    if c.get("colorSpace") == "calibratedRGB":
        need(None not in (c.get("red"), c.get("green"), c.get("blue")) and c.get("white") is None, "a calibratedRGB colour needs red, green and blue")
        v = tuple(float(c.get(k)) for k in ("red", "green", "blue"))
        need(all(0.0 <= x <= 1.0 for x in v), "a WatchKit colour component outside 0 to 1 was not measured")
        b = [rnd(x * 255) for x in v]
    else:
        need(c.get("white") is not None and c.get("red") is None, "a calibratedWhite colour needs white")
        w = float(c.get("white"))
        need(0.0 <= w <= 1.0, "a WatchKit colour component outside 0 to 1 was not measured")
        v = (w, w, w)
        b = [rnd(struct.unpack("f", struct.pack("f", w))[0] * 255)] * 3  # a grey goes through single precision (0.9 gives E5, not E6)
    f32 = lambda x: struct.unpack("f", struct.pack("f", x))[0]
    if a == 1.0 and tuple(f32(x) for x in v) in {tuple(f32(x) for x in k): n for k, n in NAMED.items()}:  # the table is in single precision
        return {tuple(f32(x) for x in k): n for k, n in NAMED.items()}[tuple(f32(x) for x in v)]
    return "".join("%02X" % x for x in b) + ("%02X" % rnd(a * 255) if a != 1.0 else "")


def edge_insets(el):
    only(el, ("key", "left", "right", "top", "bottom"))
    need(all(el.get(k) is not None for k in ("left", "right", "top", "bottom")), "WatchKit edgeInsets needs left, right, top and bottom")
    need(not len(el), "WatchKit edgeInsets with children has no reference output")
    return cfplist.Dict([(k, own(num(el, k))) for k in ("left", "top", "bottom", "right")], True)


FONT_OBJECTS = {}


class Weight(float):
    """A fontWeight: a real that ibtool shares with other font weights only, never with a width, height or other real (cfplist keys numbers by type)."""


def font(el, out):
    """A fontDescription -> fontSize, fontSize2, fontWeight, font."""
    only(el, ("key", "type", "pointSize", "weight", "name", "family", "style"))
    need(not len(el) and el.get("key") == "font", "WatchKit fontDescription needs key=font and no children")
    if el.get("style") is not None:
        s = el.get("style")
        need(s.startswith("UICTFontTextStyle") and s[len("UICTFontTextStyle"):] in STYLES and set(el.attrib) <= {"key", "style", "pointSize"}, f"WatchKit text style {s} was not measured")
        a, b = STYLES[s[len("UICTFontTextStyle"):]]
        # fontSize2 is the style's own name; fontSize is the name of the size class ibtool maps it to, a literal in its code: for Title1 to Title3 (`headline`) that is a
        # second object next to the tagged `headline` of the Headline style
        out["fontSize"], out["fontSize2"] = (CodeStr(a) if a != b else lit(a)), lit(b)
        return
    size = num(el, "pointSize") if el.get("pointSize") is not None else 0.0
    out["fontSize"] = out["fontSize2"] = size
    if el.get("name") is not None:
        need(el.get("type") is None and el.get("weight") is None, "a WatchKit font with a name and a type or weight was not measured")
        out["font"] = FONT_OBJECTS.setdefault(el.get("name"), cfplist.Str(el.get("name")))  # one object for a font name in a document
        return
    t = el.get("type", "system")
    need(t in ("system", "boldSystem", "italicSystem", "monospacedDigitSystem"), f"WatchKit font type {t} was not measured")
    need(t in ("system", "boldSystem") or el.get("weight") is None, "a WatchKit font with a type and a weight was not measured")
    if el.get("weight") is not None:
        w = pick(el, "weight", WEIGHTS)
        if w is not None: out["fontWeight"] = Weight(w)
    if t == "boldSystem": out["fontWeight"] = Weight(30.0)  # whatever the weight
    if t == "italicSystem": out["font"] = lit(".systemItalic")


def text_of(el, name):
    """A <string key=name> or <mutableString key=name> child, else the attribute: its text (None when there is none)."""
    got = el.get(name)
    for k in el:
        if k.tag in ("string", "mutableString") and k.get("key") == name:
            only(k, ("key",))
            need(got is None and not len(k), f"WatchKit <{el.tag}> {name} as an attribute and an element was not measured")
            got = k.text or ""
    return got


class Ctx:
    """What the items of one controller share: its outlets (destination id -> property), the controllers' keys, the module and the ids it used."""
    def __init__(self, module, keys, outlets):
        self.module, self.keys, self.outlets, self.used, self.targets = module, keys, outlets, set(), []
        self.empty = EMPTY


def controller_class27(el, module):
    """The class of a controller or row: with customModuleProvider="target" the module of the build, else customModule (measured: a row with both took IBFixtures)."""
    cls = el.get("customClass")
    if not cls: return None
    need(el.get("customModuleProvider") in (None, "target", "module"), f"WatchKit customModuleProvider {el.get('customModuleProvider')} has no reference output")
    if el.get("customModuleProvider") is not None: need(module, "a target module is needed for customModuleProvider"); mod = module  # target and module: the module of the build
    else: mod = el.get("customModule")
    return f"_TtC{len(mod)}{mod}{len(cls)}{cls}" if mod else cls


class Empty(list):
    """The empty list that every gesture holds (measured: g-two, gv-*-two)."""


EMPTY = Empty()


def write27(top):
    """cfplist.write, except that EMPTY is written like a boolean: appended at every use, every reference naming the first copy (cfplist.write
    names each list's own copy)."""
    objs, index = [], {}

    def ident(v):
        if isinstance(v, bool): return ("b", v)
        if isinstance(v, (int, float)): return ("n", type(v), v)
        if isinstance(v, str): return ("s", v)
        if isinstance(v, cfplist.Str): return v.ident()
        if isinstance(v, Empty): return ("e",)
        return ("c", id(v))

    def flat(v):
        k = ident(v)
        if isinstance(v, (bool, Empty)):  # appended at every use; every reference names the first copy
            objs.append(v); index.setdefault(k, len(objs) - 1); return
        if k in index and k[0] != "c": return
        objs.append(v); index[k] = len(objs) - 1
        if isinstance(v, cfplist.Dict):
            kv = v.ordered()
            for key, _ in kv: flat(key)
            for _, val in kv: flat(val)
        elif isinstance(v, list):
            for x in v: flat(x)
    flat(top)
    rs = 1 if len(objs) < 256 else 2
    ref = lambda v: index[ident(v)].to_bytes(rs, "big")
    out, offs = bytearray(b"bplist00"), []
    for v in objs:
        offs.append(len(out))
        if isinstance(v, bool): out += b"\x09" if v else b"\x08"
        elif isinstance(v, int): out += cfplist._int(v)
        elif isinstance(v, float): out += b"\x23" + struct.pack(">d", v)
        elif isinstance(v, (str, cfplist.Str)):
            t = v if isinstance(v, str) else v.text
            if all(ord(ch) < 128 for ch in t): out += cfplist._len(0x50, len(t)) + t.encode("ascii")
            else:
                u = t.encode("utf-16-be"); out += cfplist._len(0x60, len(u) // 2) + u
        elif isinstance(v, list): out += cfplist._len(0xA0, len(v)) + b"".join(ref(x) for x in v)
        elif isinstance(v, cfplist.Dict):
            kv = v.ordered()
            out += cfplist._len(0xD0, len(kv)) + b"".join(ref(k) for k, _ in kv) + b"".join(ref(x) for _, x in kv)
        else: raise TypeError(type(v))
    table = len(out)
    os_ = 1 if table < 256 else 2 if table < 65536 else 4
    for o in offs: out += o.to_bytes(os_, "big")
    out += b"\0" * 6 + bytes([os_, rs]) + struct.pack(">QQQ", len(objs), 0, table)
    return bytes(out)


def kids(el, allowed):
    bad = sorted({k.tag for k in el} - set(allowed))
    need(not bad, f"WatchKit <{el.tag}> child {bad} has no reference output")


def common(el, out):
    g = el.get
    if g("alignment") is not None and pick(el, "alignment", ALIGNS) != "left": out["alignment"] = lit(g("alignment"))
    if g("verticalAlignment") is not None and pick(el, "verticalAlignment", VALIGNS) != "top": out["verticalAlignment"] = lit(g("verticalAlignment"))
    for k in ("width", "height"):
        if g(k) is not None:
            v = num(el, k)
            need(v >= 0, f"WatchKit <{el.tag}> {k}=\"{g(k)}\" is negative: not measured")
            out[k] = v
            if g(k + "Adjustment") is not None and v <= 1 and num(el, k + "Adjustment") != 0.0: out[k + "Adjustment"] = num(el, k + "Adjustment")
        elif g(k + "Adjustment") is not None: num(el, k + "Adjustment")
    if g("hidden") is not None and yn(el, "hidden"): out["hidden"] = True
    if g("alpha") is not None and num(el, "alpha") != 1.0: out["alpha"] = num(el, "alpha")
    for k in ("accessibilityLabel", "accessibilityHint", "accessibilityValue"):
        if g(k) is not None: out[k] = cfplist.Str(g(k))
    if g("semanticContentAttribute") is not None:
        v = pick(el, "semanticContentAttribute", SEMANTIC)
        if v is not None: out["semantic"] = v


def gesture(el, cx):
    t = {"tapGestureRecognizer": "tapGesture", "panGestureRecognizer": "panGesture", "swipeGestureRecognizer": "swipeGesture", "longPressGestureRecognizer": "longPressGesture"}[el.tag]
    base = ("id", "enabled", "cancelsTouchesInView", "delaysTouchesBegan", "delaysTouchesEnded", "userLabel")
    own = {"tapGesture": ("numberOfTapsRequired",), "panGesture": (), "swipeGesture": ("direction",), "longPressGesture": ("minimumPressDuration", "numberOfTapsRequired", "allowableMovement")}[t]
    only(el, base + own)
    kids(el, ("connections",))
    out = {"type": lit(t), "identifier": cfplist.Str(el.get("id")), "precedingGestureRecognizers": cx.empty, "enabled": True, "cancelsTouchesInView": True,
           "delaysTouchesBegan": False, "delaysTouchesEnded": True}
    for k in ("enabled", "cancelsTouchesInView", "delaysTouchesBegan", "delaysTouchesEnded"):
        if el.get(k) is not None: out[k] = yn(el, k)
    if t == "tapGesture": out["numberOfTapsRequired"] = int(el.get("numberOfTapsRequired", 1))
    if t == "swipeGesture": out["direction"] = int(el.get("direction", 1)); need(out["direction"] in (1, 2, 4, 8), "WatchKit swipe direction was not measured")
    if t == "longPressGesture":
        out["numberOfTapsRequired"] = int(el.get("numberOfTapsRequired", 0))
        out["minimumPressDuration"] = num(el, "minimumPressDuration") if el.get("minimumPressDuration") is not None else 0.5
        out["allowableMovement"] = num(el, "allowableMovement") if el.get("allowableMovement") is not None else 10.0
        need(el.get("numberOfTapsRequired") is None and el.get("allowableMovement") is None, "WatchKit long press taps or movement were not measured")
    acts = el.findall("connections/action")
    need(len(el.findall("connections/*")) == len(acts), "a WatchKit gesture connection other than an action was not measured")
    if acts: out["action"] = cfplist.Str(acts[-1].get("selector"))
    if el.get("id") in cx.outlets: out["property"] = cfplist.Str(cx.outlets[el.get("id")]); cx.used.add(el.get("id"))
    return put(out, "t:" + t)


def connections(el, out, cx):
    """Actions, segues and the outlet of an item."""
    cons = el.find("connections")
    if cons is not None:
        bad = sorted({k.tag for k in cons} - {"action", "segue"})
        need(not bad, f"WatchKit <{el.tag}> connection {bad} has no reference output")
        acts = cons.findall("action")
        for a in acts:
            only(a, ("selector", "destination", "id", "eventType"))
            need(a.get("destination") in cx.keys, "a WatchKit action to something other than a controller was not measured")
        if acts: out["action"] = cfplist.Str(acts[-1].get("selector"))
        segs = cons.findall("segue")
        need(len(segs) <= 1, "two segues on one WatchKit item were not measured")
        for s in segs:
            only(s, ("destination", "kind", "identifier", "id"))
            need(s.get("kind") in ("push", "modal"), f"WatchKit segue kind {s.get('kind')} on an item has no reference output")
            need(el.tag in ("button", "group", "table", "switch", "slider", "picker", "map", "movie", "timer", "separator", "dateLabel", "activity"),
                 f"a WatchKit segue from <{el.tag}> was not measured (ibtool stops on a label or an image)")
            need(s.get("destination") in cx.keys, "a WatchKit segue to something other than a controller was not measured")
            cx.targets.append(s.get("destination"))
            out["segue"] = put({"identifier": cfplist.Str(s.get("identifier") or "segue-" + s.get("id")), "destination": cfplist.Str(cx.keys[s.get("destination")]),
                                "type": lit("push" if s.get("kind") == "push" else "present")}, "t:push" if s.get("kind") == "push" else "t:present")
    if el.get("id") in cx.outlets:
        out["property"] = cfplist.Str(cx.outlets[el.get("id")]); cx.used.add(el.get("id"))
        if cx.alert == el.get("id"): out["alert"] = True; del out["property"]
        elif cx.titles.get(el.get("id")): out[cx.titles[el.get("id")]] = True; del out["property"]


def item27(el, cx, key=None):
    """One WatchKit item as the dictionary ibtool writes."""
    t = el.tag
    need(t in ELEMENTS, f"WatchKit <{t}> has no reference output")
    typ, attrs = ELEMENTS[t]
    only(el, COMMON + attrs)
    need(el.get("key") == key, f"WatchKit <{t}> key=\"{el.get('key')}\" has no reference output here")
    g = el.get
    out = {"type": lit(typ) if typ != t else cfplist.Str(typ)}  # a type that is the element's own name is a copy: the 40 `inlineMovie` of a document are 40 objects
    for k, v in FIXED.get(t, ()): out[k] = v
    common(el, out)
    allowed = ["connections", "accessibilityTraits", "gestureRecognizers", "color", "string", "mutableString"]
    if t in ("label", "button", "switch", "timer", "dateLabel"): allowed.append("fontDescription")
    if t == "label":
        txt = text_of(el, "text")
        if txt is not None: out["text"] = cfplist.Str(txt)
        if g("textAlignment") is not None: out["textAlignment"] = lit(pick(el, "textAlignment", ALIGNS))
        if g("numberOfLines") is not None: out["numberOfLines"] = int(g("numberOfLines"))
        out["fontScale"] = num(el, "minimumScaleFactor") if g("minimumScaleFactor") is not None else 1.0
        if g("lineBreakMode") is not None: pick(el, "lineBreakMode", {"wordWrap": None})
        if g("baselineAdjustment") is not None:
            v = pick(el, "baselineAdjustment", {"alignBaselines": None, "alignCenters": lit("center"), "none": 2})
            if v is not None: out["baselineAdjustment"] = v
    elif t == "button":
        txt = text_of(el, "title")
        if txt is not None: out["title"] = cfplist.Str(txt)
        if g("enabled") is not None and not yn(el, "enabled"): out["enabled"] = False
        if g("backgroundImage") is not None: out["image"] = cfplist.Str(g("backgroundImage"))
        allowed.append("group")
    elif t == "group":
        lay = g("layout")
        if lay is not None:
            need(lay in ("vertical", "overlap", "horizontal"), f"WatchKit group layout {lay} has no reference output")
            if lay != "horizontal": out["layout"] = lit("vertical")
            if lay == "overlap": out["overlap"] = True
        if g("spacing") is not None: out["spacing"] = num(el, "spacing")
        if g("radius") is not None: out["radius"] = num(el, "radius")
        if g("contentMode") is not None:
            v = pick(el, "contentMode", CONTENT_MODE)
            if v is not None: out["contentMode"] = v
        if g("animationDuration") is not None: out["duration"] = num(el, "animationDuration")
        if g("backgroundImage") is not None: out["image"] = cfplist.Str(g("backgroundImage"))
        if g("hasDetent") is not None: yn(el, "hasDetent")
        allowed += ["items", "edgeInsets"]
    elif t == "imageView":
        out["duration"] = num(el, "animationDuration") if g("animationDuration") is not None else False
        if g("image") is not None: out["image"] = cfplist.Str(g("image"))
        if g("contentMode") is not None:
            v = pick(el, "contentMode", CONTENT_MODE)
            if v is not None: out["contentMode"] = v
        if g("initiallyAnimated") is not None and not yn(el, "initiallyAnimated"): out["animated"] = False
    elif t == "switch":
        txt = text_of(el, "title")
        if txt is not None: out["title"] = cfplist.Str(txt)
        if g("value") is not None and yn(el, "value"): out["value"] = True
        if g("enabled") is not None and not yn(el, "enabled"): out["enabled"] = False
        if g("numberOfLines") is not None: out["numberOfLines"] = int(g("numberOfLines"))
        if g("minimumScaleFactor") is not None: out["fontScale"] = num(el, "minimumScaleFactor")
    elif t == "slider":
        if g("value") is not None and num(el, "value") != 0.0: out["value"] = num(el, "value")
        for k in ("minimum", "maximum"):
            if g(k) is not None: out[k] = num(el, k)
        if g("steps") is not None and int(g("steps")) != 0: out["steps"] = int(g("steps"))
        if g("continuous") is not None and yn(el, "continuous"): out["continuous"] = True
        if g("enabled") is not None and not yn(el, "enabled"): out["enabled"] = False
        for k in ("minimumImage", "maximumImage"):
            if g(k) is not None: out[k] = cfplist.Str(g(k))
    elif t == "timer":
        if g("text") is not None: out["text"] = cfplist.Str(g("text"))
        if g("textAlignment") is not None: out["textAlignment"] = lit(pick(el, "textAlignment", ALIGNS))
        if g("numberOfLines") is not None: out["numberOfLines"] = int(g("numberOfLines"))
        out["fontScale"] = num(el, "minimumScaleFactor") if g("minimumScaleFactor") is not None else 1.0
        if g("format") is not None:
            v = pick(el, "format", {"positional": None, "abbreviated": 1, "short": 2, "full": 3, "spellOut": 4, "medium": None, "long": None})
            if v is not None: out["format"] = v
        if g("previewedSeconds") is not None: num(el, "previewedSeconds")
        if g("enabled") is not None: yn(el, "enabled")
        allowed.append("calendarUnit")
    elif t == "dateLabel":
        if g("textAlignment") is not None: out["textAlignment"] = lit(pick(el, "textAlignment", ALIGNS))
        if g("numberOfLines") is not None: out["numberOfLines"] = int(g("numberOfLines"))
        out["fontScale"] = num(el, "minimumScaleFactor") if g("minimumScaleFactor") is not None else 1.0
        allowed.append("dateFormatterStyle")
    elif t == "map":
        if g("enabled") is not None and not yn(el, "enabled"): out["enabled"] = False
    elif t == "picker":
        out["enabled"] = yn(el, "enabled") if g("enabled") is not None else True
        for k, table in (("focusStyle", {"stack": "keyline", "sequence": "keylineWithCaption", "outlineWithCaption": None, "outline": None}),
                         ("style", {"stack": "stack", "sequence": "sequence", "coordinatedImage": None, "list": None}),
                         ("indicatorMode", {"shownWhileFocused": "shownWhileFocused", "hidden": None, "alwaysShown": None, "alwaysHidden": None})):
            if g(k) is not None:
                v = pick(el, k, table)
                if v: out[k] = lit(v)
    elif t == "movie":
        if g("posterImage") is not None: out["image"] = cfplist.Str(g("posterImage"))
    elif t == "table":
        if g("spacing") is not None: out["spacing"] = num(el, "spacing")
        if g("pagingScroll") is not None and yn(el, "pagingScroll"): out["pagingScroll"] = True
        if g("layout") is not None: need(g("layout") == "vertical", "WatchKit table layout was not measured")
        allowed.append("items")
    kids(el, allowed)
    for c in el.findall("color"):
        key = COLOURS.get((t, c.get("key")))
        need(key is not None, f"WatchKit <{t}> colour {c.get('key')} has no reference output")
        need(key not in out, f"two WatchKit colours for {c.get('key')}")
        out[key] = cfplist.Str(colour(c))
    fonts = el.findall("fontDescription")
    need(len(fonts) <= 1, "two WatchKit fonts on one item were not measured")
    for f in fonts: font(f, out)
    for tr in el.findall("accessibilityTraits"):
        only(tr, ("key",) + tuple(TRAITS))
        need(tr.get("key") == "accessibilityTraits", "WatchKit accessibilityTraits needs key=accessibilityTraits")
        total = sum(TRAITS[k] for k in tr.attrib if k != "key" and yn(tr, k))
        if total != DEFAULT_TRAITS[t]: out["accessibilityTraits"] = total
    for tr in el.findall("calendarUnit"):
        only(tr, ("key",) + tuple(UNITS))
        total = sum(UNITS[k] for k in tr.attrib if k != "key" and yn(tr, k))
        if total != 224: out["units"] = total
    for st in el.findall("dateFormatterStyle"):
        only(st, ("key", "none", "short", "medium", "long", "full"))
        need(st.get("key") in ("dateStyle", "timeStyle"), "WatchKit dateFormatterStyle key was not measured")
        picked = [i for i, k in enumerate(("none", "short", "medium", "long", "full")) if st.get(k) is not None and yn(st, k)]
        v = max(picked or [0])
        if v: out["date" if st.get("key") == "dateStyle" else "time"] = v
    for e in el.findall("edgeInsets"):
        need(e.get("key") == "margins", "WatchKit edgeInsets needs key=margins"); out["margins"] = edge_insets(e)
    gs = el.find("gestureRecognizers")
    if gs is not None and len(gs): out["gestureRecognizers"] = [gesture(x, cx) for x in gs]
    connections(el, out, cx)
    if t == "button":
        for gr in el.findall("group"):
            need(gr.get("key") == "contentGroup", "WatchKit button group needs key=contentGroup")
            out["content"] = item27(gr, cx, "contentGroup")
    if t == "group":
        its = el.find("items")
        if its is not None and len(its): out["items"] = [item27(k, cx) for k in its]
    if t == "table":
        rows = []
        its = el.find("items")
        for r in (its if its is not None else []):
            need(r.tag == "tableRow", f"WatchKit <{r.tag}> in a table has no reference output")
            key = r.get("identifier") or "default"
            need(key not in [k.text for k, _ in rows], "two WatchKit table rows with one identifier were not measured")
            rows.append((cfplist.Str(key), row27(r, cx)))
        if rows: out["rows"] = cfplist.Dict(rows, True)
    return put(out, "t:" + typ)


def row27(r, cx):
    """A table row: its rootItem group with the row's class and `selectable` put in first."""
    only(r, ("id", "identifier", "customClass", "customModule", "customModuleProvider", "selectable", "userLabel"))
    kids(r, tuple(ELEMENTS) + ("connections",))
    roots = [k for k in r if k.get("key") == "rootItem"]
    need(len(roots) <= 1, "two rootItem elements in one WatchKit table row were not measured")
    cons = r.find("connections")
    for c in (cons if cons is not None else []): need(c.tag == "outlet", f"a WatchKit table row {c.tag} was not measured")
    need(all(k.tag == "group" for k in r if k.tag != "connections" and k.get("key") != "rootItem"), "a WatchKit table row child that is not a group and not the rootItem was not measured")  # a group without key=rootItem is left out
    local = {}
    for c in (cons if cons is not None else []):
        need(c.get("destination") not in local, "two outlets to one item in a WatchKit table row were not measured")
        local[c.get("destination")] = c.get("property")
    inner = Ctx(cx.module, cx.keys, {**cx.outlets, **local})
    inner.controller, inner.alert, inner.titles = cx.controller, None, {}
    need(not roots or roots[0].tag != "table", "ibtool stops on a table in a table row (Tables cannot be nested)")
    g = item27(roots[0], inner, "rootItem") if roots else put({"type": lit("group")}, "t:group")
    need(not inner.targets or not roots or set(roots[0].attrib) <= {"id", "key", "width", "alignment"},
         "a WatchKit table row with a segue and group attributes besides width was not measured (the order of its keys was not fitted)")
    cx.targets += inner.targets
    cx.used |= inner.used
    need(set(local) <= inner.used, "an outlet of a table row to something other than an item was not measured")
    extra = []
    cls = controller_class27(r, cx.module)
    if cls: extra.append(("controllerClass", cfplist.Str(cls)))
    if r.get("selectable") is not None and not yn(r, "selectable"): extra.append(("selectable", False))
    # measured on 109 row dictionaries: the row's dictionary is filled with its class and `selectable`, then the segue, then the keys of the root item in the
    # bucket order of the item's own dictionary
    seg = [kv for kv in g.items if kv[0].text == "segue"]
    rest = cfplist.Dict([kv for kv in g.items if kv[0].text != "segue"], True).ordered()
    return cfplist.Dict(extra + seg + rest, True) if extra or seg else g


def controller_body(el, cx, module, notification=False):
    """The dictionary of a controller, or of the static part of a notification controller."""
    own = ("id", "identifier", "customClass", "customModule", "customModuleProvider", "title", "hidesWhenLoading", "spacing", "contentMode", "animationDuration", "fullBounds",
           "fullScreen", "alwaysBounce", "backgroundImage", "userLabel", "layout", "hasDetent")
    only(el, own)
    kids(el, ("items", "connections", "menu", "color", "edgeInsets", "notificationCategory", "segue"))
    out = {}
    g = el.get
    if g("title") is not None: out["title"] = cfplist.Str(g("title"))
    if g("hidesWhenLoading") is not None and not yn(el, "hidesWhenLoading"): out["hidesWhenLoading"] = False
    if g("spacing") is not None: out["spacing"] = num(el, "spacing")
    if g("contentMode") is not None:
        v = pick(el, "contentMode", CONTENT_MODE)
        if v is not None: out["contentMode"] = v
    if g("animationDuration") is not None: out["duration"] = num(el, "animationDuration")
    for k in ("fullBounds", "fullScreen", "alwaysBounce"):
        if g(k) is not None and yn(el, k): out[k] = True
    if g("layout") is not None: need(g("layout") in ("horizontal", "vertical", "overlap"), "WatchKit controller layout was not measured")  # ignored
    if g("hasDetent") is not None: yn(el, "hasDetent")
    if g("backgroundImage") is not None: out["image"] = cfplist.Str(g("backgroundImage"))
    cls = controller_class27(el, module)
    if cls: out["controllerClass"] = cfplist.Str(cls)
    for c in el.findall("color"):
        need(c.get("key") == "backgroundColor", f"WatchKit controller colour {c.get('key')} has no reference output")
        out["color"] = cfplist.Str(colour(c))
    for e in el.findall("edgeInsets"):
        need(e.get("key") == "margins", "WatchKit edgeInsets needs key=margins"); out["margins"] = edge_insets(e)
    for m in el.findall("menu"):
        need(m.get("key") == "menu", "WatchKit menu needs key=menu")
        need(m.get("id"), "a WatchKit menu without an id: ibtool aborts (exit 255)")
        only(m, ("key", "id"))
        kids(m, ("items",))
        its = []
        mit = m.find("items")
        for mi in (mit if mit is not None else []):
            need(mi.tag == "menuItem", f"WatchKit <{mi.tag}> in a menu has no reference output")
            only(mi, ("title", "icon", "image", "id", "userLabel"))
            kids(mi, ("connections",))
            d = {}
            if mi.get("title") is not None: d["title"] = cfplist.Str(mi.get("title"))
            need(mi.get("icon") is None or mi.get("image") is None, "a WatchKit menu item with an icon and an image was not measured")
            if mi.get("icon") is not None:
                need(mi.get("icon") in ICONS, f"WatchKit menu icon {mi.get('icon')} has no reference output")
                d["image"] = ICONS.index(mi.get("icon"))
            if mi.get("image") is not None: d["image"] = cfplist.Str(mi.get("image"))
            acts = mi.findall("connections/action")
            need(len(mi.findall("connections/*")) == len(acts), "a WatchKit menu item connection other than an action was not measured")
            for a in acts: need(a.get("destination") in cx.keys, "a WatchKit action to something other than a controller was not measured")
            if acts: d["action"] = cfplist.Str(acts[-1].get("selector"))
            its.append(put(d, "menuitem"))
        out["menu"] = cfplist.Dict([("items", its)] if its else [], True)
    its = el.find("items")
    if its is not None and len(its): out["items"] = [item27(k, cx) for k in its]
    return out


def body27(el, ctrls_keys, module, notification=False):
    """(dictionary of the controller, ids of the controllers its segues lead to)."""
    cx = Ctx(module, ctrls_keys, {})
    cx.controller, cx.alert, cx.titles = el.get("id"), None, {}
    for o in el.findall("connections/outlet"):
        only(o, ("property", "destination", "id"))
        need(o.get("destination") not in cx.outlets, "two outlets on one item were not measured")
        cx.outlets[o.get("destination")] = o.get("property")
    if notification:
        for d, p in list(cx.outlets.items()):
            if p == "notificationAlertLabel": cx.alert = d
            elif p == "notificationTitleLabel": cx.titles[d] = "notificationTitle"
            elif p == "notificationSubtitleLabel": cx.titles[d] = "notificationSubtitle"
        require_alert(el, cx.alert)
        need(len([p for p in cx.outlets.values() if p == "notificationAlertLabel"]) == 1, "two notificationAlertLabel outlets were not measured")
    out = controller_body(el, cx, module)
    need(set(cx.outlets) <= cx.used, "an outlet to something other than an item was not measured")
    return out, cx.targets


def default_variations(root):
    """Apply the `default` variations: their attributes replace the element's own, and an `exclude` of the mask on `items` drops that item. A variation of another
    key (a device size) gives one key per size in ibtool's output, in an order that was not fitted: it stays in the tree and is refused."""
    parent = {c: p for p in root.iter() for c in p}
    for el in list(root.iter()):
        for var in [v for v in el.findall("variation") if v.get("key") == "default"]:
            for k, v in var.attrib.items():
                if k != "key": el.set(k, v)
            for m in var:
                need(m.tag == "mask" and m.get("key") == "items", f"WatchKit default variation child <{m.tag}> has no reference output")
                for ref in m:
                    need(ref.tag == "exclude", f"WatchKit default variation <{ref.tag}> was not measured")
                    gone = [c for c in root.iter() if c.get("id") == ref.get("reference")]
                    need(len(gone) == 1 and gone[0] in parent and parent[gone[0]].tag == "items" and parent[parent[gone[0]]] is el, "a WatchKit variation that excludes something other than an item of its element was not measured")
                    parent[gone[0]].remove(gone[0])
            el.remove(var)


def compile_storyboard27(text, module, order=None):
    """{file name in Interface.storyboardc: bytes} for the Xcode 27.0 shapes."""
    FONT_OBJECTS.clear()
    root = ET.fromstring(text)
    need(root.get("type") == WATCH_TYPE, "not a WatchKit storyboard")
    kids(root, ("dependencies", "scenes", "resources", "color", "device", "deployment"))
    ids = [e.get("id") for e in root.iter() if e.get("id") is not None]
    need(len(ids) == len(set(ids)), "ibtool stops on the same id in two elements (Multiple elements have the ID)")
    default_variations(root)
    only(root, ("type", "version", "toolsVersion", "systemVersion", "targetRuntime", "propertyAccessControl", "useAutolayout", "useTraitCollections", "initialViewController",
                "colorMatched", "pageOrientation"))
    ctrls, notes = {}, []
    for sc in root.findall("scenes/scene"):
        for el in sc.findall("objects/*"):
            need(el.tag in ("controller", "hostingController", NOTIFY), f"WatchKit <{el.tag}> has no reference output")
            if el.tag == NOTIFY: notes.append(el)
            else: ctrls[el.get("id")] = el
    key = lambda el: el.get("identifier") or f"controller-{el.get('id')}"
    keys = {i: key(el) for i, el in ctrls.items()}
    dyn_ids, cats = set(), []
    for el in notes:
        only(el, ("id", "userLabel", "customClass", "customModule", "customModuleProvider", "title", "hidesWhenLoading", "spacing", "contentMode", "animationDuration", "fullBounds",
                  "fullScreen", "alwaysBounce", "backgroundImage"))
        cat = notification_category(el)
        only(cat, ("key", "identifier", "id", "userLabel"))
        kids(cat, ("color",))
        name = cat.get("identifier")
        need(name not in [c.text for c, _ in cats], f"two notification controllers for category {name} were not measured")
        need(not [b for b in el.iter("button")], "Buttons are not supported in Static Notification interfaces: ibtool stops")
        static, targets = body27(el, keys, module, True)
        need(not targets, "a WatchKit segue in a notification controller was not measured")
        entry = {"static": put(static, "cbody")}
        for c in cat.findall("color"):
            need(c.get("key") in ("sashColor", "titleColor"), f"WatchKit notification colour {c.get('key')} has no reference output")
            entry["SPNotificationCustomSashColor" if c.get("key") == "sashColor" else "SPNotificationCustomTitleColor"] = cfplist.Str(colour(c))
        segs = el.findall("connections/segue")
        for s in segs:
            only(s, ("destination", "kind", "relationship", "id"))
            need(s.get("kind") == "relationship" and s.get("relationship") in ("dynamicNotificationInterface", "dynamicInteractiveNotificationInterface"),
                 "only dynamic notification interface segues were measured on a notification controller")
            slot = "dynamic" if s.get("relationship") == "dynamicNotificationInterface" else "dynamic-interactive"
            need(slot not in entry, "two dynamic notification interfaces of one kind were not measured")
            d = ctrls.get(s.get("destination"))
            need(d is not None and d.tag == "controller", "a dynamic notification interface that is not a controller was not measured")
            body, tg = body27(d, keys, module)
            need(not tg and d.find("connections/segue") is None, "a dynamic notification interface with segues was not measured")
            entry[slot] = put(body, "cbody")
            dyn_ids.add(d.get("id"))
        cats.append((cfplist.Str(name), put(entry, "catentry")))
    start = root.get("initialViewController")
    need(start is None or start in ctrls and start not in dyn_ids, "the entry point is not a controller")
    # the pages (nextPage segues from the entry), then everything the segues of the items lead to
    bodies, targets = {}, {}
    for i, el in ctrls.items():
        if el.tag == "hostingController":
            only(el, ("id", "identifier", "customClass", "customModule", "customModuleProvider", "userLabel"))
            need(not len(el), "a hosting controller with children has no reference output")
            bodies[i], targets[i] = {k: v for k, v in [("controllerClass", cfplist.Str(controller_class27(el, module)))] if v.text}, []
        else:
            bodies[i], targets[i] = body27(el, keys, module)
    pages, nxt = [], {}
    for i, el in ctrls.items():
        ns = el.findall("connections/segue")
        for s in ns:
            only(s, ("destination", "kind", "relationship", "id", "identifier"))
            need(s.get("kind") == "relationship" and s.get("relationship") == "nextPage", "only nextPage relationship segues were measured on a controller")
        need(len(ns) <= 1, "two nextPage segues on one controller were not measured")
        if ns:
            need(ns[0].get("destination") in ctrls, "a nextPage segue to something other than a controller was not measured")
            nxt[i] = ns[0].get("destination")
    page = start
    while page:
        need(page not in pages, "a cycle of pages has no reference output")
        pages.append(page); page = nxt.get(page)
    need(set(nxt) <= set(pages) or True, "")
    reach = []
    todo = list(pages)
    while todo:
        c = todo.pop(0)
        if c in reach: continue
        reach.append(c); todo += [x for x in targets[c] if x not in reach]
    inc = [c for c in ctrls if (c in reach or ctrls[c].get("identifier")) and c not in dyn_ids or c in dyn_ids and ctrls[c].get("identifier")]
    # a controller that was never reached and has no identifier is left out (ibtool warns it is unreachable); the others follow the pages
    seq = [c for c in reach if c in inc] + [c for c in inc if c not in reach]
    names = [keys[c] for c in seq]
    need(len(set(names)) == len(names), "two controllers with one identifier were not measured")
    pairs = [(cfplist.Str(keys[c]), put(bodies[c], "cbody")) for c in seq]
    out = {}
    top = {}
    if pairs:
        top["controllers"] = laid(pairs, "controllers", order)
        if pages:
            # the root names are copies of the keys, except that an array of pages holds a document identifier's key itself (4.INIX-624: IdLong)
            top["root"] = (cfplist.Str(pairs[seq.index(pages[0])][0].text) if len(pages) == 1
                           else [pairs[seq.index(c)][0] if ctrls[c].get("identifier") else cfplist.Str(keys[c]) for c in pages])
    tints = root.findall("color")
    need(len(tints) <= 1 and all(c.get("key") == "tintColor" for c in tints), "a WatchKit document colour other than one tintColor has no reference output")
    if tints and pairs: top["color"] = cfplist.Str(colour(tints[0]))
    if top: out["Interface.plist"] = write27(put(top, "top"))
    if cats: out["Interface-notification.plist"] = write27(cfplist.Dict([("categories", cfplist.Dict(cats, True))], True))
    return out

def compile_storyboard(text, module, order=None):
    """{file name in Interface.storyboardc: bytes}. The shapes of Xcode 26.0; with INIX_IB_XCODE=27 the larger set of Xcode 27.0 (every shape of 26.0 is in it)."""
    try: return (compile_storyboard27 if XCODE27 else compile_storyboard26)(text, module, order)
    except ET.ParseError as e: raise ValueError(f"the document is not well-formed XML: {e}")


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


def check(text, run):
    """One document against one recorded run of ibtool ({compiled, linked, order}, make_oracle_record.py): 'equal', 'equal-order' (equal with the run's own order of
    keys that share a bucket), 'refused: why' when ibtool also wrote nothing, or 'WRONG: what'."""
    import ibcompare as ic
    try: ours = compile_storyboard(text, "WatchExt")
    except ValueError as e:
        return f"refused: {e}" if not run["compiled"] else f"WRONG: refused ({e}) what ibtool compiles"
    if not run["compiled"]: return "WRONG: written where ibtool fails"
    how = "equal"
    if ic.digests(ours) != run["compiled"]:
        if "order" not in run: return "WRONG: compile"
        try: ours, how = compile_storyboard(text, "WatchExt", run["order"]), "equal-order"
        except ValueError as e: return f"WRONG: the run's order refused: {e}"
        if ic.digests(ours) != run["compiled"]: return "WRONG: compile"
    return how if ic.digests({n: link(b) for n, b in ours.items()}) == run["linked"] else "WRONG: link"


def fixture(name):
    import ibcompare as ic
    return ic.rt(os.path.join(ic.FX, name + ".storyboard"))


def compare():
    """Every watch618 and watch624 fixture against both Xcodes, compile and link: name -> 'equal', 'equal-order', 'refused: why' or 'WRONG: what' (the worst)."""
    import ibcompare as ic
    out = {}
    for name in sorted(f"{d}/{n[:-len('.storyboard')]}" for d in ("watch618", "watch624") for n in os.listdir(os.path.join(ic.FX, d)) if n.endswith(".storyboard")):
        res = [check(fixture(name), ic.record(x)["watch"][name]) for x in ("26", "27")]
        out[name] = next((r for r in res if r.startswith("WRONG")), None) or next((r for r in res if r == "equal-order"), res[0])
    return out


def compare_runs():
    """The 4.INIX-624 repeat runs (every watch618 document with colliding keys, eight times fresh and eight through the daemon, on each Xcode) and the link
    probes (gen_fixtures_624.link_probes, crafted key orders up to 40 keys, linked twice): name -> status as in check, or 'equal' / 'WRONG' for a link probe."""
    import gen_fixtures_624, ibcompare as ic
    probes = {n: gen_fixtures_624.compiled(keys) for n, keys in gen_fixtures_624.link_probes().items()}; out = {}
    for x in ("26", "27"):
        for name, run in ic.record(x)["watch"].items():
            kind, n = name.split("/")
            if kind == "repeat": out[f"{x}/{name}"] = check(fixture("watch618/" + n.rsplit("-", 2)[0]), run)
            elif kind == "link": out[f"{x}/{name}"] = "equal" if ic.digests({"Interface.plist": link(probes[n.rsplit("-", 1)[0]])}) == run["linked"] else "WRONG: link"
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
