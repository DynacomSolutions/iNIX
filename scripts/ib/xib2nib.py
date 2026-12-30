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
import base64, binascii, collections, functools, math, os, re, struct, sys, time, plistlib, unicodedata, xml.etree.ElementTree as ET
from fractions import Fraction
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfplist, nibarchive as nib

ATTR = {"left": 1, "right": 2, "top": 3, "bottom": 4, "leading": 5, "trailing": 6, "width": 7, "height": 8,
        "centerX": 9, "centerY": 10, "leftMargin": 13, "rightMargin": 14, "topMargin": 15, "bottomMargin": 16, "leadingMargin": 17, "trailingMargin": 18, "centerXWithinMargins": 19,
        "centerYWithinMargins": 20}
V1ATTR = {"leftMargin": 1, "rightMargin": 2, "topMargin": 3, "bottomMargin": 4, "leadingMargin": 5, "trailingMargin": 6, "centerXWithinMargins": 9, "centerYWithinMargins": 10}  # the old-format attribute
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


# The order of Xcode 27.0 (mo-hmukin), from 1,223 views with random constraints and probes of every pair of attributes on one view. Groups follow the distance of
# the constraint's first item (a view's top-left corner from the owner's; a guide is at 0), equal ones that of the id. Inside a group the constraints with the owner or with nothing come before
# the ones with a guide or a sibling, each in the order of its table; then see line_key.
_X, _Y = (19, 9, 14, 13, 2, 1, 18, 17, 6, 5), (20, 10, 15, 16, 4, 3, 12, 11)  # centre, right, left, trailing, leading; centre, top and bottom margin, bottom, top, first and last baseline
OWN_RANK = {a: i for i, a in enumerate((*_X[:2], *_Y[:2], *_X[2:], 7, *_Y[2:], 8))}
OTHER_RANK = {a: i for i, a in enumerate((*_X, 7, *_Y, 8))}  # equal sizes of siblings come after everything else
_FAR, _MID = {2, 4, 6, 11, 14, 16, 18}, {9, 10, 19, 20}  # right, bottom, trailing and their margins, the last baseline; the centres
SCROLL_GUIDE = {"contentLayoutGuide": ("_UIScrollViewLayoutGuide", (("minX", 1), ("minY", 3))), "frameLayoutGuide": ("UILayoutGuide", (("minX", 1), ("minY", 3), ("width", 7), ("height", 8)))}
V1 = {13: 1, 14: 2, 15: 3, 16: 4, 17: 5, 18: 6, 19: 9, 20: 10}  # margin attribute -> plain attribute


def symbolic(c):
    """The name of a constraint's standard spacing, or None."""
    return "NSLayoutAnchorConstraintSpace" if c.get("symbolType") == "layoutAnchor" else "NSSpace" if c.get("symbolic") == "YES" else None


def numbered(i):
    """The order of two ids: the plain numbers of old documents come first."""
    return (0, int(i), "") if i.isdigit() else (1, 0, i)


def directional(c):
    """ibtool writes a mix of an absolute and a directional edge (`right` and `trailing`) with two directional ones."""
    a, d = {"left", "right", "leftMargin", "rightMargin"}, {"leading", "trailing", "leadingMargin", "trailingMargin"}; two = {c.get("firstAttribute"), c.get("secondAttribute")}
    if two & a and two & d:
        for k in ("firstAttribute", "secondAttribute"): c.set(k, c.get(k).replace("left", "leading").replace("right", "trailing"))


def order_key(kind, a1, a2, relation, priority):
    """kind: R the owner, - nothing, G its guide, V a sibling, D a view in another branch of the tree (or the owner's guide, for a view deeper down). a1, a2: the attribute
    numbers as written."""
    if kind in "-R":
        rank = OWN_RANK; pair = {V1.get(a1, a1), V1.get(a2, a2)}; head = (0, 0 if 9 in pair else 1 if 10 in pair else 2 + rank[a1], kind == "R")  # a centre on either side counts
    else: rank = OTHER_RANK; head = (-1 if kind == "D" else 1, kind != "D" and a1 == a2 and a1 in (7, 8), False)
    return head + (rank[a1], rank.get(a2, -1), priority, -abs(relation), relation)


def edge_at(r, attr):
    """Where an attribute of the frame r is on its axis; a width counts as the leading edge, a height as the top."""
    lo, extent = (0, 2) if attr in _X or attr == 7 else (1, 3)
    return math.floor(r[lo] + r[extent] / 2) if attr in _MID else r[lo] + (r[extent] if attr in _FAR else 0)


def line_key(a, o, a1, a2, constant):
    """The last word on constraints that differ in their other view only: the length of the line that Interface Builder draws between the two frames, longest first
    (all of 1,310 measured pairs). Without a constant it is an alignment, a line along both frames, unless it joins two opposite edges (`top` to `bottom`, both or
    neither of them margins) or two sizes: those are spacings and the line is the gap between the two edges. Equal lines go by their place, the middle of the smaller frame across them, largest
    first; alignments of one attribute, and all lines from the owner or a guide, go by the constraint's id at once.
    a, o: (x, y, width, height) of the item and of the other view; the owner's and a guide's are all zero."""
    across, wide = (1, 3) if a1 in _X or a1 == 7 else (0, 2); gap = abs(edge_at(a, a1) - edge_at(o, a2)); s = o if o[wide] < a[wide] else a; place = -(s[across] + s[wide] / 2) if any(a) else 0.0
    if gap < 1e-9 or not constant and a1 not in (7, 8) and ({a1, a2} & _MID or (a1 in _FAR) == (a2 in _FAR) or (a1 > 12) != (a2 > 12)):
        opposite = gap < 1e-9 and (a1 in _FAR) != (a2 in _FAR) and not {a1, a2} & _MID  # two frames that touch
        return (min(a[across], o[across]) - max(a[across] + a[wide], o[across] + o[wide]), 0.0 if a1 == a2 or opposite else place)
    return (-gap, place)


XCODE27 = os.environ.get("INIX_IB_XCODE") == "27"  # Xcode 27.0 ibtool output (4.INIX-519); default is Xcode 26.0
if XCODE27: ATTR = {**ATTR, "baseline": 11, "firstBaseline": 12}  # measured with Xcode 27.0 only
CONTENT_MODE = {"scaleToFill": 0, "scaleAspectFit": 1, "scaleAspectFill": 2, "redraw": 3, "center": 4, "top": 5,
                "bottom": 6, "left": 7, "right": 8}
LINE_BREAK = {"tailTruncation": 4, "middleTruncation": 5}  # NSLineBreakMode; the omitted default and one sample (4.INIX-551)
ALIGN = {"left": 0, "center": 1, "right": 2, "justified": 3, "natural": 4}
CLASS = {"view": "UIView", "pickerView": "UIPickerView", "scrollView": "UIScrollView", "containerView": "UIView", "label": "UILabel", "imageView": "UIImageView", "button": "UIButton", "tableView": "UITableView",
         "tableViewCell": "UITableViewCell", "tableViewCellContentView": "UITableViewCellContentView",
         "collectionView": "UICollectionView", "collectionViewCell": "UICollectionViewCell",
         "collectionViewCellContentView": "UIView", "collectionReusableView": "UICollectionReusableView"}  # the last two: top-level XIB objects (4.INIX-608)
CLASS27 = {**CLASS, "window": "UIWindow", "stackView": "UIStackView", "segmentedControl": "UISegmentedControl", "slider": "UISlider", "switch": "UISwitch", "stepper": "UIStepper", "progressView": "UIProgressView",
           "activityIndicatorView": "UIActivityIndicatorView", "pageControl": "UIPageControl", "textField": "UITextField", "textView": "UITextView", "navigationBar": "UINavigationBar", "tabBar": "UITabBar",
           "toolbar": "UIToolbar", "searchBar": "UISearchBar", "datePicker": "UIDatePicker", "refreshControl": "UIRefreshControl",
           "visualEffectView": "UIVisualEffectView", "wkWebView": "WKWebView", "webView": "UIWebView", "mapView": "MKMapView", "sceneKitView": "SCNView", "arscnView": "ARSCNView", "skView": "SKView", "arskView": "ARSKView",
           "mtkView": "MTKView", "glkView": "GLKView", "arView": "RealityKit.ARView", "roomCaptureView": "RoomPlan.RoomCaptureView", "colorWell": "UIColorWell", "pasteControl": "UIPasteControl",
           "clLocationButton": "CLLocationButton", "control": "UIControl"}  # measured with Xcode 27.0 only (mo-hmukin)
ITEM = {"navigationItem": "UINavigationItem", "barButtonItem": "UIBarButtonItem", "tabBarItem": "UITabBarItem"}  # objects of a bar that are no views
CTRL = {"viewController": "UIViewController", "navigationController": "UINavigationController",
        "tableViewController": "UITableViewController", "tabBarController": "UITabBarController",
        "splitViewController": "UISplitViewController", "pageViewController": "UIPageViewController",
        "collectionViewController": "UICollectionViewController", "hostingController": "UIHostingController"}
CTRL27 = {**CTRL, "glkViewController": "GLKViewController", "avPlayerViewController": "AVPlayerViewController", "lookAroundViewController": "MKLookAroundViewController", "hostingController": "UIHostingController"}  # Xcode 27.0 only (mo-hmukin)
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


# The design devices that Interface Builder 27.0 knows: size in points, upright. All are measured; retina6_72 is not in the list, because the
# measuring ibtool did not resolve it. WIDE: phones whose width is regular on their
# side. SPLIT: the widths of an iPad's split views. With any other device or layout a root view keeps the size of the document.
DEVICES = {"retina4_0": (320.0, 568.0), "retina4_7": (375.0, 667.0), "retina5_5": (414.0, 736.0), "retina5_9": (375.0, 812.0), "retina6_0": (390.0, 844.0), "retina6_1": (414.0, 896.0),
           "retina6_12": (393.0, 852.0), "retina6_3": (402.0, 874.0), "retina6_5": (414.0, 896.0), "retina6_54": (420.0, 912.0), "retina6_7": (430.0, 932.0), "retina6_9": (440.0, 956.0),
           "ipad7_9": (744.0, 1133.0), "ipad9_7": (768.0, 1024.0), "ipad10_2": (810.0, 1080.0), "ipad10_9rounded": (820.0, 1180.0), "ipad11_0rounded": (834.0, 1210.0), "ipad12_9rounded": (1024.0, 1366.0),
           "iPad13_0rounded": (1032.0, 1376.0)}
WIDE = ("retina5_5", "retina6_1", "retina6_3", "retina6_5", "retina6_54", "retina6_7", "retina6_9")
SPLIT = {d: {("portrait", "splitview1_3"): a, ("portrait", "splitview2_3"): b, ("landscape", "splitview1_2"): c, ("landscape", "splitview1_3"): a, ("landscape", "splitview2_3"): e}
         for d, a, b, c, e in (("ipad7_9", 320.0, 414.0, 561.5, 803.0), ("ipad9_7", 320.0, 438.0, 507.0, 694.0), ("ipad10_2", 320.0, 480.0, 535.0, 750.0), ("ipad10_9rounded", 375.0, 435.0, 585.0, 795.0),
                               ("ipad11_0rounded", 375.0, 449.0, 600.0, 825.0), ("ipad12_9rounded", 375.0, 639.0, 678.0, 981.0), ("iPad13_0rounded", 375.0, 647.0, 683.0, 991.0))}


def design(d):
    """(size, size classes) of a <device>; (None, {}) when Interface Builder 27.0 does not know it. An iPhone 4s is past its last system and gives way to the default device."""
    if d is None: return None, {}
    old = d.find("adaptation"); i, side, layout = d.get("id"), d.get("orientation", "portrait"), d.get("layout") or (old.get("id") if old is not None else None) or "fullscreen"
    if i == "appleTV": return (1920.0, 1080.0), {}
    if i == "retina3_5": i, side = "retina6_12", "portrait"
    need(i != "retina6_72", "the design device retina6_72 (iPhone 15 Pro Max) was not measured: choose another device in Interface Builder")
    if i not in DEVICES: return None, {}
    size = DEVICES[i] if side == "portrait" else DEVICES[i][::-1]
    if i.startswith("retina"): return size, {"widthClass": "regular" if side == "landscape" and i in WIDE else "compact", "heightClass": "regular" if side == "portrait" else "compact"}
    if layout != "fullscreen":
        w = SPLIT[i].get((side, layout))
        if w is None: return None, {}
        size = (w, size[1])
    return size, {"widthClass": "regular" if size[0] > 647 else "compact", "heightClass": "regular"}


STORED = set()  # images whose data is in the document itself: ibtool writes the name of its broken image (0120)
IMAGES = set()  # the system images that the document's <resources> list; ibtool looks for any other one by name in the project


def unique(root):
    """ibtool does not open a document in which two elements have the same id. It uses a navigation item's single bar button item instead of a list for the same side."""
    for item in root.iter("navigationItem"):
        for side in ("left", "right"):
            if item.find(f"*[@key='{side}BarButtonItem']") is not None:
                for e in item.findall(f"{side}BarButtonItems"): item.remove(e)
    n = collections.Counter(e.get("id") for e in root.iter() if e.get("id") is not None); twice = sorted(i for i, k in n.items() if k > 1)
    need(not twice, f"multiple elements have the id {', '.join(twice)}")


DATED = [False]  # the nib for the systems before iOS 14 is being written: a date picker that shows the current date holds the time of the run there


def clock():
    """The time of the run in seconds since 2001; SOURCE_DATE_EPOCH replaces it for a build that must repeat byte for byte."""
    return float(os.environ.get("SOURCE_DATE_EPOCH") or time.time()) - 978307200


def older_than(major):
    """Is ibtool's deployment target below a version of iOS or tvOS?"""
    return TARGET[0] is not None and int(TARGET[0].split(".")[0]) < major


FROM = {"skView": ("SKView", 10), "wkWebView": ("WKWebView", 11), "arscnView": ("ARSCNView", 11), "arskView": ("ARSKView", 11), "arView": ("ARView", 13), "colorWell": ("UIColorWell", 14),
        "clLocationButton": ("CLLocationButton", 15), "pasteControl": ("Paste Control", 16), "roomCaptureView": ("RoomCaptureView", 16)}  # the first system of each class, from ibtool's own messages


def available(root):
    """ibtool compiles no document with a class that the oldest target system does not have, on iOS and on tvOS."""
    for e in root.iter():
        if e.tag in FROM: need(not older_than(FROM[e.tag][1]), f"{FROM[e.tag][0]} before iOS {FROM[e.tag][1]}.0")


# The attributes and children of the small elements that several encoders share, as ibtool's measured documents have them (2,282 documents). The encoder of a view or a control
# refuses what it does not know; for these elements known() does, so that nothing is dropped without a word.
SMALL = """
accessibilityTraits: adjustable allowsDirectInteraction button causesPageTurn header image key keyboardKey link none notEnabled playsSound searchField selected startsMediaSession
  staticText summaryElement tabBar toggleButton updatesFrequently
action: destination eventType id selector
adaptation: id
attributedString: key | fragment
attributes:  | color font integer paragraphStyle real url
audiovisualMediaTypes: audio key none video
autoresizingMask: flexibleMaxX flexibleMaxY flexibleMinX flexibleMinY heightSizable key widthSizable
blurEffect: key style
bool: key value
cells:  | collectionViewCell tableViewCell
color: alpha blue cocoaTouchSystemColor colorSpace customColorSpace green key name red systemColor white xcode11CocoaTouchSystemColor
connections:  | action outlet outletCollection segue
constraint: constant firstAttribute firstItem id identifier multiplier placeholder priority relation secondAttribute secondItem symbolic symbolType userLabel | variation
constraints:  | constraint
dataDetectorType: address calendarEvent flightNumber key link lookupSuggestion money phoneNumber physicalValue shipmentTrackingNumber
dataDetectorTypes: all key link none phoneNumber
date: key timeIntervalSinceReferenceDate
device: appearance id layout orientation | adaptation
directionalEdgeInsets: bottom key leading top trailing
document: colorMatched initialViewController launchScreen propertyAccessControl systemVersion targetRuntime toolsVersion type useAutolayout useSafeAreas useTraitCollections version variant |
  accessibilityOverrides color customFonts dependencies designables device inferredMetricsTieBreakers objects resources scenes simulatedMetricsContainer
edgeInsets: bottom key left right top
exclude: reference
exit: id sceneMemberID userLabel
extendedEdge: bottom key left top
font: key metaFont name size
fontDescription: design family key name pointSize size style type weight width
fragment: content | attributes string
frame: height key maxX maxY minX minY width
freeformSimulatedSizeMetrics: key
glassEffect: interactive style
imageReference: catalog image key renderingMode symbolScale variableValue | hierarchicalColors
include: reference
inset: key maxX maxY minX minY
integer: key value
items:  | barButtonItem navigationItem tabBarItem
layoutGuides:  | viewControllerLayoutGuide
leftBarButtonItems:  | barButtonItem
locale: key localeIdentifier
mask: key | exclude include
nil: key name
offsetWrapper: horizontal key vertical
outlet: destination id property
outletCollection: appends collectionClass destination id property
placeholder: customClass customModule customModuleProvider id placeholderIdentifier sceneMemberID userLabel | connections
point: key x y
popoverArrowDirection: down key up
prototypes:  | tableViewCell
real: key value
rect: height key width x y
rectEdge: bottom key left right top
rightBarButtonItems:  | barButtonItem
scene: sceneID | objects point
sceneKitViewOptions: debugOptions key
scenes:  | scene
scopeButtonTitles:  | string
sections:  | tableViewSection
segments:  | segment
segue: animates customClass customModule customModuleProvider destination destinationCreationSelector id identifier inheritsFrom key kind modalPresentationStyle modalTransitionStyle
  popoverAnchorBarButtonItem popoverAnchorView reference relationship splitViewControllerTargetIndex trigger unwindAction | nil popoverArrowDirection segue
modalFormSheetSimulatedSizeMetrics: key orientation
modalPageSheetSimulatedSizeMetrics: key orientation
mutableString: key
simulatedNavigationBarMetrics: barStyle key prompted translucent
simulatedOrientationMetrics: key orientation
simulatedScreenMetrics: key type | size
simulatedStatusBarMetrics: key statusBarStyle
simulatedTabBarMetrics: barStyle key translucent
simulatedToolbarMetrics: barStyle key translucent
splitViewDetailSimulatedSizeMetrics: bottomBar key orientation splitViewControllerIdentifier topBar
splitViewMasterSimulatedSizeMetrics: key orientation splitViewControllerIdentifier
string: key
size: height key width
string: key
tabStops:  | textTab
textTab: alignment location
toolbarItems:  | barButtonItem
url: key string
userDefinedRuntimeAttribute: keyPath localized type value | color integer point real rect size mutableString string
userDefinedRuntimeAttributes:  | userDefinedRuntimeAttribute
value: height key type width
variation: alignment alpha ambiguous axis baselineRelativeArrangement catalog clipsSubviews constant contentHorizontalAlignment contentMode distribution enabled hidden highlightedImage
  horizontalHuggingPriority image insetsLayoutMarginsFromSafeArea key layoutMarginsFollowReadableWidth layoutMarginsRelativeArrangement minimumScaleFactor misplaced numberOfLines opaque
  preservesSuperviewLayoutMargins semanticContentAttribute spacing spacingType tag text textAlignment userInteractionEnabled verticalCompressionResistancePriority | color
  directionalEdgeInsets edgeInsets fontDescription imageReference inset mask rect state
viewControllerLayoutGuide: id type
objects:  | *
subviews:  | *
viewControllerPlaceholder: bundleIdentifier id referencedIdentifier sceneMemberID storyboardIdentifier storyboardName | navigationItem tabBarItem
viewControllers:  | *
viewLayoutGuide: id key
"""


def parsed(xml_text):
    """The root element of a document. ibtool reports text that is not well-formed XML, for example an attribute that is there twice."""
    try: root = ET.fromstring(xml_text)
    except ET.ParseError as e: raise ValueError(f"not well-formed XML: {e}") from None
    for e in root.iter():
        if e.tag in ("string", "mutableString") and "base64-UTF8" in e.attrib and e.attrib.pop("base64-UTF8") == "YES": e.text = decoded(e.text or "")
    for e in root.iter() if root.tag == "document" else ():
        for t in e.findall("string") + (e.findall("mutableString") if e.tag == "navigationItem" else []):  # a text with a line break is an element in place of the attribute (24 probes, mo-hmukin)
            k = t.get("key")
            if (k in LONG_TEXT or (e.tag, k) == ("variation", "text")) and set(t.attrib) == {"key"} and not len(t):  # known() names whatever else is there
                need(k not in e.attrib, f"both an attribute {k} and a <string key={k}> in <{e.tag}>"); e.set(k, t.text or ""); e.remove(t)
    return root


LONG_TEXT = {"title", "prompt", "backButtonTitle", "badgeValue", "placeholder", "hint", "label", "value", "largeContentTitle", "headerTitle", "footerTitle"}


def untinted(root):
    """A view whose tint is the tint colour itself has none for ibtool; a bar item keeps it (11 probes)."""
    for e in root.iter():
        if e.tag in ("barButtonItem", "document"): continue
        for c in e.findall("color[@key='tintColor']"):
            if "tintColor" in (c.get("systemColor"), c.get("cocoaTouchSystemColor"), c.get("xcode11CocoaTouchSystemColor")): e.remove(c)


BASE = [False]  # the document lies in a Base.lproj folder


class Local(str):
    """A text that can be translated, with its key in the .strings files."""
    def __new__(cls, text, key): o = str.__new__(cls, text); o.key = key; return o
    def __getnewargs__(self): return str(self), self.key


LOCAL = {"text", "title", "placeholder", "prompt", "headerTitle", "footerTitle", "badgeValue"}  # attributes of an element with an id


def localise(root):
    """Mark the texts of a document in Base.lproj that ibtool writes as localisable strings, each with its key."""
    if not BASE[0]: return
    def mark(e, attr, key):
        if e.get(attr): e.set(attr, Local(e.get(attr), key))
    for e in root.iter():
        i = e.get("id")
        if i is None: continue
        for a in LOCAL & set(e.attrib): mark(e, a, f"{i}.{a}")
        for t in e.findall("string") + e.findall("mutableString"):
            if t.get("key") in LOCAL and t.text: t.text = Local(t.text, f"{i}.{t.get('key')}")
        for q in e.findall("state"): mark(q, "title", f"{i}.{q.get('key')}Title")
        for q in e.findall("buttonConfiguration"):
            for k in ("title", "subtitle"):
                mark(q, k, f"{i}.configuration.{k}")
                for t in q.findall(f"string[@key='{k}']"): t.text = Local(t.text or "", f"{i}.configuration.{k}")
        for n, q in enumerate(e.findall("segments/segment")): mark(q, "title", f"{i}.segmentTitles[{n}]")
        for q in e.findall("*[@key='contentConfiguration']"): mark(q, "text", f"{i}.contentConfiguration.text"); mark(q, "secondaryText", f"{i}.contentConfiguration.secondaryText")
        for n, q in enumerate(e.findall("scopeButtonTitles/string")):
            if q.text: q.text = Local(q.text, f"{i}.scopeButtonTitles[{n}]")
        for q in e.findall("accessibility"): mark(q, "hint", f"{i}.accessibilityHint"); mark(q, "label", f"{i}.accessibilityLabel")


def launch_rules(root):
    """What ibtool refuses in a launch screen, in its own words (38 probes, mo-hmukin). It accepts outlets, actions, images and accessibility."""
    if root.get("launchScreen") != "YES": return
    named = [e for e in root.iter() if e.get("customClass") and e.tag != "placeholder"]; own = [e.tag for e in root.find("objects") or () if e.tag != "placeholder"]
    need(not named, "Launch screens may not set custom classnames"); need(root.find(".//userDefinedRuntimeAttribute") is None, "Launch screens may not contain user-defined runtime attributes")
    need(all(e.get("kind") in ("relationship", "embed") for e in root.iter("segue")), "Launch screens may not have triggered segues"); need(root.find(".//wkWebView") is None and root.find(".//webView") is None, "Launch screens may not use web views")
    need(len(own) < 2, "Launch screens may only have one top level object, which must be a UIView or a kind of UIViewController")


def decoded(text):
    """A string with control characters: Interface Builder writes it as base64 without padding (26 probes, mo-hmukin). ibtool drops one that has padding."""
    code = "".join(text.split()); need("=" not in code, "an encoded string with padding: ibtool drops its text")
    try: return base64.b64decode(code + "=" * (-len(code) % 4), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError): raise ValueError("an encoded string that is not base64 of UTF-8 text") from None


def known(root):
    """Refuse an attribute or a child of a small element that was not measured."""
    table = {}
    for ln in SMALL.strip().replace("\n  ", " ").split("\n"):
        tag, _, rest = ln.partition(":"); a, _, c = rest.partition("|"); table[tag] = (set(a.split()), set(c.split()))
    for e in root.iter():
        if e.tag not in table: continue
        a, c = table[e.tag]; extra, kids = [k for k in e.attrib if k not in a], [k.tag for k in e if k.tag not in c and "*" not in c]
        need(not extra, f"unsupported attribute {extra} on <{e.tag}>"); need(not kids, f"unsupported element {['<' + str(k) + '>' for k in kids]} in <{e.tag}>")


def before_xcode8(root):
    """Whether the document has an older format than Xcode 8's: its colours are not colour matched, and ibtool ignores a <device> (visz: 11000 is old, 11100 is not)."""
    return int((root.get("toolsVersion") or "99999").split(".")[0]) < 11019


def device_of(root): return None if before_xcode8(root) else root.find("device")


def built_for(root):
    """The iOS version that a document is built for (0x1100 is iOS 11), None when it names none. ibtool refuses the oldest ones."""
    d = root.find("dependencies/deployment[@identifier='iOS']"); v = int(d.get("version")) if d is not None and d.get("version") else None
    need(v is None or v >= 0x700, "Compiling IB documents for earlier than iOS 7 is no longer supported.")
    need(v is None or v >= 0x900 or next(root.iter("viewLayoutGuide"), None) is None, "Safe Area Layout Guide before iOS 9.0")
    return v


def set_device(root):
    COLORS.clear(); COLORS.update({e.get("name"): e.find("color") for e in root.findall("resources/namedColor")}); MATCHED[0] = root.get("colorMatched") == "YES"
    IMAGES.clear(); IMAGES.update(e.get("name") for e in root.findall("resources/image") if e.get("catalog") == "system")
    STORED.clear(); STORED.update(e.get("name") for e in root.findall("resources/image") if len(e))
    d = root.find("device")
    ok = d is not None and d.get("id", "").startswith("retina") and d.get("orientation") == "portrait"
    # iPhone portrait is compact width, regular height (SizeClasses.storyboard: the stored constant is the variation matching it)
    DEVICE.clear()
    if XCODE27: DEVICE.update({} if XIB[0] else design(d)[1])  # a XIB always stores the plain values
    elif ok:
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
        self.cls, self.fields, self.idx, self.alike = cls, list(fields), None, ()


def f(k, t, v=None):
    return (k, t, v)


class Builder:
    def __init__(self):
        self.objs, self.strings, self.empties, self.colors = [], {}, {}, {}
        self.trait0 = None

    def s(self, text):
        """A string. Equal ones are one object per nib; a text that can be translated is one per place in the document."""
        if isinstance(text, Local):
            if ("key", text.key) not in self.strings:
                self.strings["key", text.key] = O("NSLocalizableString", f("NS.bytes", "data", text.encode()), f("NSKey", "object", self.s(text.key)), f("NSDev", "object", self.s(str(text))))
            return self.strings["key", text.key]
        if text not in self.strings:
            self.strings[text] = O("NSString", f("NS.bytes", "data", text.encode()))
        return self.strings[text]

    def arr(self, items, cls="NSMutableArray"):
        return O(cls, f("NSInlinedValue", "false"), *[f("UINibEncoderEmptyKey", "object", i) for i in items])

    def num(self, v):
        """An NSNumber. Equal numbers are one object per nib, also 1 and YES; of 0 and 0.0 the one that the nib reaches first gives the form."""
        whole = isinstance(v, int); o = self.colors.get(("num", v, whole))
        if o is None:
            o = self.colors["num", v, whole] = O("NSNumber", ival("NS.intval", v) if whole else f("NS.dblval", "double", v)); o.alike = self.colors.setdefault(("num", v), []); o.alike.append(o)
        return o

    def empty(self, cls="NSArray", use=""):  # one shared empty container per class and use (reference: one object reused by every empty key)
        if (cls, use) not in self.empties:
            self.empties[cls, use] = self.arr([], cls)
        return self.empties[cls, use]

    def aset(self, items, cls="NSSet"):
        return O(cls, *[f(f"NS.object.{i}", "object", x) for i, x in enumerate(items)])

    def alloc(self, o):
        if o.idx is not None:
            return o.idx
        for twin in o.alike:
            if twin.idx is not None: o.idx = twin.idx; return o.idx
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


BARE = set()  # views of a XIB whose frame is an empty inset: they have no frame in the nib from target 17.0 on
INSET = set()  # root views with a frame inset, and the views inside them that follow a new size
OLD = [False]  # a document from before the last Xcode 8 betas: a view without a frame has none in the nib either, a later one is 1000 x 1000 (34 versions)


def inset(near, size, far, soft, room):
    """The place and the size on one axis of a view with a `frameInset`. The autoresizing mask says which of the three parts are flexible (soft): these are shares of what the
    fixed ones leave of the superview's size (room), a plain number too. A flexible size alone takes all of it, and a fixed far side places a view with a flexible near side."""
    val = lambda t: 0.0 if t is None else float(t[:-1]) * 0.01 if t.endswith("%") else float(t)
    a, s, z = map(val, (near, size, far)); rest = room - sum(v for v, k in zip((a, s, z), soft) if not k)
    if soft[1]: s = rest if not soft[0] and not soft[2] else s * rest
    if soft[0]: a = a * rest if soft[2] else room - z - s
    return a, min(s, 10000.0)


def frames(root):
    """Give the views of a document their frames: Xcode 8 wrote a `frameInset` for a time (left3: every mask with 11 sets of values, 10 documents). One that comes out empty is no frame."""
    BARE.clear(); INSET.clear(); ALIKE.clear(); OLD[0] = before_xcode8(root); up = {c: p for p in root.iter() for c in p}
    for el in list(root.iter()):
        for q in el.findall("frame[@key='frameInset']"):
            at = list(el).index(q); el.remove(q); need(set(q.attrib) <= {"key", "minX", "minY", "maxX", "maxY", "width", "height"}, f"unsupported frame inset {q.attrib}")
            over = up.get(el)
            while over is not None and over.tag not in CLASS27: over = up.get(over)
            if over is None and (not XIB[0] or len(q.attrib) > 1): el.insert(at, ET.Element("rect", key="frame", x="0.0", y="0.0", width="1000.0", height="1000.0")); INSET.add(el.get("id")); continue  # an inset says nothing about a root view (48 runs)
            room = rect(over)[2:] if over is not None else (0.0, 0.0); m = mask(el, 36)
            x, w = inset(q.get("minX"), q.get("width"), q.get("maxX"), [m & k for k in (1, 2, 4)], room[0]); y, h = inset(q.get("minY"), q.get("height"), q.get("maxY"), [m & k for k in (8, 16, 32)], room[1])
            if x or y or w or h: el.insert(at, ET.Element("rect", key="frame", x=repr(x), y=repr(y), width=repr(w), height=repr(h)))
            elif XIB[0] and not older_than(17) and el.get("key") != "contentView": BARE.add(el.get("id"))  # below 17.0: 1000 x 1000


# What a control's size is more (or less) than in iOS 6. The classes with nothing have the same size.
SINCE7 = {"stepper": (0, -4), "slider": (0, 6), "switch": (-28, 4), "progressView": (0, -7), ("button", "detailDisclosure"): (-7, -9), ("button", "infoLight"): (4, 3), ("button", "contactAdd"): (-7, -7),
          ("segmentedControl", "plain"): (0, -15), **dict.fromkeys((("button", "custom"), ("button", "roundedRect"), ("button", "system"), ("segmentedControl", "bordered"), ("segmentedControl", "bar"), "view", "label",
          "pageControl", "activityIndicatorView", "textField", "searchBar", "toolbar", "tabBar", "navigationBar", "pickerView", "datePicker", "imageView", "scrollView", "textView", "tableView"), (0, 0))}


SIX = [False]  # the document shows the frames of iOS 6: without a <device> a storyboard's views come on the default canvas (six3)


def _rect_frac(text):
    """Parse a UIKit rect/inset numeric attribute into a Fraction with bounded length/exponent/range (mo-da3j1v)."""
    need(text is not None, "missing rect number attribute")
    s = str(text).strip()
    need(bool(s) and len(s) <= 64, f"invalid rect number: {text!r}")
    if "/" in s:
        parts = s.split("/")
        need(len(parts) == 2 and all(p and len(p) <= 32 for p in parts), f"invalid rect number: {text!r}")
        num_s, den_s = parts[0].strip(), parts[1].strip()
        need(bool(num_s) and bool(den_s) and re.fullmatch(r"[+-]?[0-9]+", num_s) and re.fullmatch(r"[0-9]+", den_s), f"invalid rect number: {text!r}")
        num, den = int(num_s), int(den_s)
        need(den > 0, f"zero rect number denominator: {text!r}")
        f = Fraction(num, den)
        need(f == 0 or abs(f) <= 10**9, f"rect number out of range: {text!r}")
        return f
    parts = s.lower().split("e")
    need(len(parts) <= 2, f"invalid rect number: {text!r}")
    if len(parts) == 2:
        exp = int(parts[1])
        need(-400 <= exp <= 12, f"rect number exponent out of range: {text!r}")
    val = float(s)
    need(math.isfinite(val) and (val == 0.0 or abs(val) <= 1e9), f"rect number out of range: {text!r}")
    return Fraction(s)


def modern(root):
    """A document that shows the frames of iOS 6 (variant="6xAndEarlier"): ibtool writes those of iOS 7. A view follows the whole change of its superview's size, and
    then a control gets its new size and every view its own inset (38 probes, one public document). A document with Auto Layout keeps its frames."""
    SIX[0] = root.get("variant") == "6xAndEarlier"
    if not SIX[0] or root.get("useAutolayout") == "YES": return
    need(root.find(".//tableViewCell") is None and root.find(".//collectionViewCell") is None, "a cell in a document that shows the frames of iOS 6 was not measured")

    def go(v, over):
        r, m = v.find("rect[@key='frame']"), v.find("autoresizingMask"); need(r is not None, f"a <{v.tag}> without a frame in a document that shows the frames of iOS 6 was not measured"); kind = v.get({"button": "buttonType", "segmentedControl": "segmentControlStyle"}.get(v.tag, ""))
        more = SINCE7.get((v.tag, kind) if kind else v.tag); need(more is not None, f"the size of a <{v.tag}> in a document that shows the frames of iOS 6 was not measured"); yes = lambda n: m is not None and m.get(n) == "YES"
        (x, y, w, h), i = (_rect_frac(r.get(k)) for k in ("x", "y", "width", "height")), v.find("inset[@key='insetFor6xAndEarlier']"); was = (w, h); a, b, c, d = (_rect_frac(i.get(k)) if i is not None else 0 for k in ("minX", "minY", "maxX", "maxY"))
        need(more == (0, 0) or not over or over[0] == over[1] or not any(map(yes, ("widthSizable", "heightSizable", "flexibleMinX", "flexibleMinY"))), f"a <{v.tag}> that follows its superview in a document that shows the frames of iOS 6 was not measured")

        def axis(at, size, old, new, low, mid, high):
            parts = [(low, at), (mid, size), (high, old - at - size)]; tot, n = sum(p for f_, p in parts if f_), low + mid + high
            if not low and not mid: return at, size
            share = [((new - old) * p / tot if tot else (new - old) / n) if f_ else 0 for f_, p in parts]; at, size = at + share[0], max(size + share[1], 0); return math.floor(at), math.floor(at + size) - math.floor(at)
        if over and over[0] != over[1]:
            (w0, h0), (w1, h1) = over
            if w0 != w1: x, w = axis(x, w, w0, w1, yes("flexibleMinX"), yes("widthSizable"), yes("flexibleMaxX"))
            if h0 != h1: y, h = axis(y, h, h0, h1, yes("flexibleMinY"), yes("heightSizable"), yes("flexibleMaxY"))
        x, y, w, h = x + a, y + b, w + more[0] - a - c, h + more[1] - b - d
        for k, q in zip(("x", "y", "width", "height"), (x, y, w, h)): r.set(k, repr(float(q)))
        for k in v.findall("subviews/*"): go(k, (was, (w, h)) if v.get("autoresizesSubviews") != "NO" or over is None else None)
    for v in root.iter():
        if v.tag in SINCE7 or v.tag in ("button", "segmentedControl"):
            if v.get("key") == "view" or v in root.findall("objects/*"): go(v, None)


def rect(el, key="frame"):
    r = el.find(f"rect[@key='{key}']")
    if r is None:
        return (0.0,) * 4 if OLD[0] else (0.0, 0.0, 1000.0, 1000.0)  # reference: a view without a frame is 1000 x 1000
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
    if not exact and (XCODE27 or key == "UIWhite"):  # ten decimals: ibtool 26 for every grey, ibtool 27 for the named system colours only
        x = round(x, 10)
    return [f(key, "float", x)] + ([f(key + "-Double", "double", x)] if fl != x else [])


def sys_color(b, name, white, alpha=1.0):  # a grey, optionally a named system colour
    key = ("gray", name, white, alpha)
    if key not in b.colors:  # one UIColor object per distinct colour and nib (ConstraintKinds: three views share one)
        nsw = _num(white) if alpha == 1 else _num(white) + b" " + _num(alpha)
        b.colors[key] = O("UIColor", *([f("UISystemColorName", "object", b.s(name))] if name else []), f("UIColorComponentCount", "int8", 2),
                          *_comp("UIWhite", float(white), XCODE27 and name is None), *_comp("UIAlpha", float(alpha), XCODE27 and name is None), f("NSWhite", "data", nsw), f("NSColorSpace", "int8", 4))
    return b.colors[key]


def rgb_color(b, name, r, g, bl, alpha=1.0):  # sRGB, optionally a named system colour
    key = ("rgb", name, r, g, bl, alpha)
    if key not in b.colors:
        nsr = b" ".join(_num(x) for x in (r, g, bl) + ((alpha,) if alpha != 1 else ()))
        b.colors[key] = O("UIColor", *([f("UISystemColorName", "object", b.s(name))] if name else []), f("UIColorComponentCount", "int8", 4),
                          *_comp("UIRed", r, name is None), *_comp("UIGreen", g, name is None), *_comp("UIBlue", bl, name is None), *_comp("UIAlpha", alpha, XCODE27 and name is None),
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
SYS_COLORS27 = {**SYS_COLORS, "scrollViewTexturedBackgroundColor": ("rgb", 0.4352941176, 0.4431372549, 0.4745098039, 1.0), "underPageBackgroundColor": ("rgb", 0.7098039216, 0.7176470588, 0.7411764706, 1.0),
                "tableBackgroundColor": ("gray", 1.0, 1.0),  # the other ones, measured with Xcode 27.0 (mo-hmukin)
                **{n: ("gray", w, a) for n, w, a in (("blackColor", 0.0, 1.0), ("whiteColor", 1.0, 1.0), ("clearColor", 0.0, 0.0), ("darkTextColor", 0.0, 1.0), ("lightTextColor", 1.0, 0.6),
                                                     ("tertiarySystemBackgroundColor", 1.0, 1.0), ("tableCellGroupedBackgroundColor", 1.0, 1.0), ("secondarySystemGroupedBackgroundColor", 1.0, 1.0))},
                **{n: ("rgb", r / 255, g / 255, bl / 255, a) for n, r, g, bl, a in (
                    ("tintColor", 0, 136, 255, 1.0), ("viewFlipsideBackgroundColor", 31, 33, 36, 1.0), ("quaternaryLabelColor", 60, 60, 67, 45 / 255), ("placeholderTextColor", 60, 60, 67, 76 / 255), ("opaqueSeparatorColor", 198, 198, 200, 1.0),
                    ("systemFillColor", 120, 120, 128, 0.2), ("secondarySystemFillColor", 120, 120, 128, 0.16), ("tertiarySystemFillColor", 118, 118, 128, 0.12), ("quaternarySystemFillColor", 116, 116, 128, 0.08),
                    ("systemGroupedBackgroundColor", 242, 242, 247, 1.0), ("tertiarySystemGroupedBackgroundColor", 242, 242, 247, 1.0), ("groupTableViewBackgroundColor", 242, 242, 247, 1.0),
                    ("systemYellowColor", 255, 204, 0, 1.0), ("systemPinkColor", 255, 45, 85, 1.0), ("systemPurpleColor", 203, 48, 224, 1.0), ("systemTealColor", 0, 195, 208, 1.0), ("systemIndigoColor", 97, 85, 245, 1.0),
                    ("systemBrownColor", 172, 127, 94, 1.0), ("systemMintColor", 0, 200, 179, 1.0), ("systemCyanColor", 0, 192, 232, 1.0), ("systemGray2Color", 174, 174, 178, 1.0), ("systemGray3Color", 199, 199, 204, 1.0),
                    ("systemGray4Color", 209, 209, 214, 1.0), ("systemGray5Color", 229, 229, 234, 1.0), ("systemGray6Color", 242, 242, 247, 1.0))}}
TV_COLORS = {"secondarySystemFillColor": ("gray", 1.0, 0.16)}  # where tvOS differs
FROM_TV = {**TV_COLORS, "tintColor": ("gray", 1.0, 1.0)}
USED = [False]  # for the self-test: a daemon of ibtool gives an iOS or visionOS document tvOS's values of these two colours in about one run of four; a new daemon mostly does not


def sys_colors(): return {**SYS_COLORS27, **(TV_COLORS if TV[0] else FROM_TV if USED[0] else {})}


# Calibrated ("Generic") colours, which ibtool converts to sRGB: a gamma of 1.8 with ColorSync's slope limit of 1/16, for RGB a matrix, then the sRGB curve. The formula gives
# every measured component within 3e-7 (mo-hmukin). For the greys n/255 and n/100 the digits below are ibtool's own last bits (4 = the formula's float, 5 = the next one).
GREY_BITS = {255: "44444444737884959675688877654556555458555558665755445545544545644646565555555465556453545466655446464565565564455455545454555544"
              "45454455444544445446544444554564454555554544455454445455544444545545555546454455554455455455554645445444455555545554455655454534",
             100: "44445677386566275459454554554556656455646555545555444545554545555544454544455554455554445454454544654"}
GENERIC_RGB = ((1.025241771, -0.026545357, 0.001303547), (0.019400782, 0.948008954, 0.032590378), (-0.001762103, -0.001434532, 1.003196783))


def f32(x): return struct.unpack("<f", struct.pack("<f", x))[0]


def srgb_curve(x): return math.copysign(12.92 * abs(x) if abs(x) <= 0.0031308 else 1.055 * abs(x) ** (1 / 2.4) - 0.055, x)


def calibrated(*c):
    """One calibrated grey, or red, green and blue, in sRGB as 32-bit floats."""
    lin = [max(x ** 1.8, x / 16) for x in c]
    if len(c) == 3: return [f32(srgb_curve(sum(m * x for m, x in zip(row, lin)))) for row in GENERIC_RGB] if set(c) != {1.0} else [f32(1 - 2 ** -24), f32(1 + 2 ** -23), f32(1 + 2 ** -23)]
    v = f32(srgb_curve(lin[0]))
    for n, bits in GREY_BITS.items():
        if f32(round(c[0] * n) / n) == f32(c[0]): return [struct.unpack("<f", struct.pack("<i", struct.unpack("<i", struct.pack("<f", v))[0] + int(bits[round(c[0] * n)]) - 4))[0]]
    return [v]


def uncalibrated(*c):
    """The other way round, for a document without colorMatched, whose nib keeps calibrated colours: sRGB components, or a grey with sRGB's curve."""
    if len(c) == 1:  # a grey is converted in 32-bit steps
        if c[0] == 1: return [1.0]
        x = f32(c[0]); x = x / 12.92 if x <= 0.04045 else (f32(x + 0.055) / 1.055) ** f32(2.4)
        return [float("%.10g" % f32(x * 16 if x < 0.03125 / 16 else x ** f32(1 / 1.8)))]
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    if len(c) == 3 and len(set(c)) > 1 or len(c) == 3 and c[0] not in (0.0, 1.0):
        (a, b, d), (e, g, h), (i, j, k) = GENERIC_RGB; det = a * (g * k - h * j) - b * (e * k - h * i) + d * (e * j - g * i)
        inv = ((g * k - h * j, d * j - b * k, b * h - d * g), (h * i - e * k, a * k - d * i, d * e - a * h), (e * j - g * i, b * i - a * j, a * g - b * e))
        lin = [min(max(sum(m * x for m, x in zip(row, lin)) / det, 0.0), 1.0) for row in inv]
    return [float("%.10g" % f32(x * 16 if x < 0.03125 / 16 else x ** (1 / 1.8))) for x in lin]


DISPLAY_P3 = ((1.225002867, -0.224975598, -0.000027313), (-0.042092263, 1.042070913, 0.000021531), (-0.019624927, -0.078609982, 1.098235194))


def display_p3(*c):
    """Red, green and blue of display P3 in sRGB, whose curve it shares (13 measured colours, the last bit or two of the floats can differ)."""
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return [f32(srgb_curve(sum(m * x for m, x in zip(row, lin)))) for row in DISPLAY_P3] if any(c) else [0.0] * 3


GREY_NAMES = {(1.0, 1.0): "whiteColor", (0.0, 1.0): "blackColor", (0.0, 0.0): "clearColor"}


def grey_color(b, white, alpha):
    """A grey of the document. Xcode 27.0 gives white, black and clear their names."""
    return sys_color(b, GREY_NAMES.get((white, alpha)) if XCODE27 else None, white, alpha)


COLORS = {}  # the document's named colours: name -> <color> in its resources
ARCHIVE = [False]  # the XIB was an old archive (ibarchive.py): its navigation items have no centre item groups (0236, 0399, 0461)
XIB = [False]  # the document is a XIB: ibtool keeps its numbers as written; those of a storyboard have ten significant digits (all of 67 measured components)
MATCHED = [True]  # colorMatched="YES"; the nib of a document without it, from before Xcode 8, has calibrated colours


def color_obj(b, c, table=False, exact=False):
    """The UIColor for a <color> element: a system colour, a named one, a custom colour or a grey."""
    sc = c.get("systemColor") or XCODE27 and (c.get("xcode11CocoaTouchSystemColor") or c.get("cocoaTouchSystemColor"))
    if sc:
        known = sys_colors() if XCODE27 else SYS_COLORS
        need(sc in known, f"unsupported system colour {sc}")
        kind, *v = known[sc]
        name = "tableBackgroundColor" if table and sc == "systemBackgroundColor" else sc  # table rename: one sample
        return sys_color(b, name, *v) if kind == "gray" else rgb_color(b, name, *v)
    if XCODE27: return color27(b, c, exact)
    if c.get("red") is not None:
        need(c.get("colorSpace") == "custom" and c.get("customColorSpace") == "sRGB", "only custom sRGB colours are supported")
        # ibtool reads a component with ten significant digits (4.INIX-551, SplitStatic: 0.79647636413574219 is written as the double
        # 0.7964763641, and 0.66666668650000005 and 0.66666666653488159 become one colour object)
        return rgb_color(b, None, *(float("%.10g" % float(c.get(k))) for k in ("red", "green", "blue", "alpha")))
    if c.get("white") is not None and c.get("customColorSpace") == "calibratedWhite":  # 4.INIX-551 (LegacyGuides, SnapKit): ibtool writes an sRGB colour; one sample, white 1
        need(c.get("colorSpace") == "custom" and c.get("white") in ("0.0", "1", "0") and c.get("alpha") == "1", "only calibrated white 0 or 1 is supported (other greys convert by a gamma with no reference)")
        w = float(c.get("white")); return rgb_color(b, None, w, w, w, 1.0)
    if c.get("white") is not None:
        need(c.get("colorSpace") == "custom" and c.get("customColorSpace") == "genericGamma22GrayColorSpace", "only custom generic grey colours are supported")
        return sys_color(b, None, float(c.get("white")), float(c.get("alpha")))
    raise ValueError(f"unsupported colour {c.attrib}")


def color27(b, c, exact=False):
    """A colour of the document that is no system colour, as Xcode 27.0 writes it."""
    if c.get("name"):
        key = ("name", c.get("name"))
        if key not in b.colors:
            own = color27(Builder(), COLORS[c.get("name")], True) if c.get("name") in COLORS else rgb_color(Builder(), None, *map(f32, (0.329, 0.324, 0.478, 0.33)))  # one that the document does not list
            b.colors[key] = O("UIColor", f("UIDynamicCatalogName", "object", b.s(c.get("name"))), f("UIDynamicCatalogUseNibBundle", "false"), *[x for x in own.fields if x[0] != "UISystemColorName"])
        return b.colors[key]
    num = float if XIB[0] or exact else lambda v: float("%.10g" % float(v))
    space = c.get("customColorSpace") if c.get("colorSpace") == "custom" else c.get("colorSpace"); a = num(c.get("alpha", "1"))
    if c.get("red") is not None:
        rgb = [num(c.get(k)) for k in ("red", "green", "blue")]; need(space in ("sRGB", "calibratedRGB", "displayP3", "deviceRGB"), f"unsupported colour space {space}")
        if not MATCHED[0]: return rgb_color(b, None, *(uncalibrated(*rgb) if space == "sRGB" else rgb), a)
        return rgb_color(b, None, *(rgb if space in ("sRGB", "deviceRGB") else calibrated(*rgb) if space == "calibratedRGB" else display_p3(*rgb)), a)
    need(c.get("white") is not None and space in ("genericGamma22GrayColorSpace", "calibratedWhite", "deviceWhite"), f"unsupported colour {c.attrib}"); w = num(c.get("white"))
    if not MATCHED[0]: w = uncalibrated(w)[0] if space == "genericGamma22GrayColorSpace" else float("%.10g" % f32(float(c.get("white")))) if ARCHIVE[0] else num(f32(float(c.get("white")))); return rgb_color(b, None, w, w, w, a)
    return grey_color(b, *(calibrated(w) if space == "calibratedWhite" else (w,)), a)


def background(b, c, el):
    """A view's background. On iOS a colour that equals the default one of a table, text or collection view gets the default's name."""
    o = color_obj(b, c); v = {k: x for k, _, x in o.fields}
    if TV[0] or el.tag not in ("tableView", "textView", "collectionView"): return o
    if el.tag == "tableView" and el.get("style", "plain") != "plain":
        same = "UISystemColorName" not in v and [v.get(k) and f32(v[k]) for k in ("UIRed", "UIGreen", "UIBlue", "UIAlpha")] == [f32(x) for x in (242 / 255, 242 / 255, 247 / 255, 1.0)]
        return color_obj(b, ET.Element("color", {"systemColor": "systemGroupedBackgroundColor"})) if same else o
    name = next((x.fields[0][2] for k, _, x in o.fields if k == "UISystemColorName"), None)
    white = name in (b"whiteColor", b"systemBackgroundColor"); return sys_color(b, "tableBackgroundColor" if el.tag == "tableView" else "systemBackgroundColor", 1.0) if white else o


def bg_color(b, el, table=False):
    c = el.find("color[@key='backgroundColor']")
    return None if c is None else color_obj(b, c, table)


# UIFontName, traits and NSSize of a text style font. Eleven observed (4.INIX-115 headline, 4.INIX-119 five more, 4.INIX-476 the last five);
# the sizes are the "extra small" content size category, not the 17 pt body of a device. IB spells LargeTitle "Title0"; the name
# UICTFontTextStyleLargeTitle is an "Internal error" of Xcode 26.0's ibtool, and Xcode 27.0's writes a font without a name or a size for it.
STYLE_SIZE = ({"Title0": 34.0, "Title1": 28.0, "Title2": 22.0, "Title3": 20.0, "Subhead": 15.0, "Callout": 16.0, "Footnote": 13.0, "Caption1": 12.0, "Caption2": 11.0},  # the size behind a minimum font size: iOS, tvOS;
              {"Title1": 76.0, "Title2": 57.0, "Title3": 48.0, "Headline": 38.0, "Subhead": 29.0, "Body": 29.0, "Callout": 31.0, "Footnote": 29.0, "Caption1": 25.0, "Caption2": 23.0})  # 17 for every other style
TEXT_STYLES = {"UICTFontTextStyleHeadline": (".SFUI-Semibold", 2, 14.0), "UICTFontTextStyleBody": (".SFUI-Regular", 0, 14.0),
               "UICTFontTextStyleTitle1": (".SFUI-Regular", 0, 25.0), "UICTFontTextStyleCaption1": (".SFUI-Regular", 0, 11.0),
               "UICTFontTextStyleSubhead": (".SFUI-Regular", 0, 12.0), "UICTFontTextStyleTitle0": (".SFUI-Regular", 0, 31.0),
               "UICTFontTextStyleTitle2": (".SFUI-Regular", 0, 19.0), "UICTFontTextStyleTitle3": (".SFUI-Regular", 0, 17.0),
               "UICTFontTextStyleCallout": (".SFUI-Regular", 0, 13.0), "UICTFontTextStyleFootnote": (".SFUI-Regular", 0, 12.0),
               "UICTFontTextStyleCaption2": (".SFUI-Regular", 0, 11.0)}
TEXT_STYLES_TV = {"UICTFontTextStyle" + k: (".SFUI-Regular" if k == "Footnote" else ".SFUI-Medium", 0, v) for k, v in STYLE_SIZE[1].items()}  # measured with Xcode 27.0
NO_FONT = {"UICTFontTextStyle" + k for k in ("LargeTitle", "ExtraLargeTitle", "ExtraLargeTitle2")}  # and Title0 of tvOS: ibtool 27.0 writes a font without a name or a size
# system font weights: UIFontName, UIFontTraits, CTFont usage (4.INIX-476 probes; bold is the emphasized/bold pair of boldSystem)
WEIGHTS = {"ultraLight": (".SFUI-Ultralight", 16, "CTFontUltraLightUsage"), "thin": (".SFUI-Thin", 4, "CTFontThinUsage"),
           "light": (".SFUI-Light", 8, "CTFontLightUsage"), "regular": (".SFUI-Regular", 0, "CTFontRegularUsage"),
           "medium": (".SFUI-Medium", 0, "CTFontMediumUsage"), "semibold": (".SFUI-Semibold", 2, "CTFontDemiUsage"),
           "heavy": (".SFUI-Heavy", 2, "CTFontHeavyUsage"), "black": (".SFUI-Black", 2, "CTFontBlackUsage")}


NAMED_FONT_TRAITS = {"Georgia": 0, "Courier": 0, "DINAlternate-Bold": 2}
# UIFontTraits of the fonts of iOS as ibtool 27.0 writes them (211 fonts measured, mo-hmukin): 1 italic, 2 bold, 3 both. Every other font has 0, also one that the platform does not know.
NAMED_FONT_TRAITS27 = {n: t for t, names in ((0, """ArialMT Avenir-Roman AvenirNext-Medium AvenirNext-Regular AvenirNext-UltraLight AvenirNextCondensed-Medium AvenirNextCondensed-Regular AvenirNextCondensed-UltraLight
Baskerville BodoniOrnamentsITCTT BodoniSvtyTwoITCTT-Book BodoniSvtyTwoOSITCTT-Book BodoniSvtyTwoSCITCTT-Book ChalkboardSE-Light ChalkboardSE-Regular Chalkduster Charter-Roman Cochin Copperplate Copperplate-Light Courier CourierNewPSMT Damascus DamascusLight DamascusMedium DevanagariSangamMN Didot DiwanMishafi EuphemiaUCAS Farah Futura-CondensedMedium Futura-Medium Galvji GeezaPro Georgia GillSans GillSans-Light GranthaSangamMN-Regular Helvetica Helvetica-Light HelveticaNeue HelveticaNeue-Light
HelveticaNeue-Medium HelveticaNeue-Thin HelveticaNeue-UltraLight HiraMaruProN-W4 HiraMinProN-W3 HiraginoSans-W3 HoeflerText-Regular Kailasa KhmerSangamMN KohinoorBangla-Light KohinoorBangla-Regular KohinoorDevanagari-Light KohinoorDevanagari-Regular KohinoorGujarati-Light KohinoorGujarati-Regular KohinoorTelugu-Light KohinoorTelugu-Medium KohinoorTelugu-Regular LaoSangamMN MalayalamSangamMN MarkerFelt-Thin Menlo-Regular MuktaMahee-Light MuktaMahee-Regular MyanmarSangamMN Noteworthy-Light
NotoNastaliqUrdu NotoSansKannada-Light NotoSansKannada-Regular NotoSansMyanmar-Light NotoSansMyanmar-Regular NotoSansOriya Optima-Regular Palatino-Roman Papyrus Papyrus-Condensed PartyLetPlain PingFangHK-Light PingFangHK-Medium PingFangHK-Regular PingFangHK-Thin PingFangHK-Ultralight PingFangSC-Light ZapfDingbatsITC Zapfino"""), (1, """Avenir-MediumOblique Avenir-Oblique AvenirNext-Italic AvenirNext-MediumItalic AvenirNext-UltraLightItalic AvenirNextCondensed-Italic AvenirNextCondensed-MediumItalic
    AvenirNextCondensed-UltraLightItalic Baskerville-Italic BodoniSvtyTwoITCTT-BookIta BodoniSvtyTwoOSITCTT-BookIt Charter-Italic Cochin-Italic CourierNewPS-ItalicMT Didot-Italic EuphemiaUCAS-Italic
    Futura-MediumItalic Georgia-Italic GillSans-Italic GillSans-LightItalic Helvetica-LightOblique Helvetica-Oblique HelveticaNeue-Italic HelveticaNeue-LightItalic HelveticaNeue-MediumItalic
    HelveticaNeue-ThinItalic HelveticaNeue-UltraLightItalic HoeflerText-Italic Menlo-Italic Optima-Italic Palatino-Italic Verdana-Italic"""),
                                             (2, """AvenirNext-Bold AvenirNext-DemiBold AvenirNext-Heavy AvenirNextCondensed-Bold AvenirNextCondensed-DemiBold AvenirNextCondensed-Heavy Baskerville-Bold Baskerville-SemiBold BodoniSvtyTwoITCTT-Bold
    BodoniSvtyTwoOSITCTT-Bold BradleyHandITCTT-Bold ChalkboardSE-Bold Charter-Black Charter-Bold Cochin-Bold Copperplate-Bold CourierNewPS-BoldMT DINAlternate-Bold DINCondensed-Bold DamascusBold
    DamascusSemiBold DevanagariSangamMN-Bold Didot-Bold EuphemiaUCAS-Bold Futura-Bold Futura-CondensedExtraBold Galvji-Bold GeezaPro-Bold Georgia-Bold GillSans-Bold GillSans-SemiBold GillSans-UltraBold
    GranthaSangamMN-Bold Helvetica-Bold HelveticaNeue-Bold HelveticaNeue-CondensedBlack HelveticaNeue-CondensedBold HiraMinProN-W6 HiraginoSans-W6 HiraginoSans-W7 HoeflerText-Black Impact Kailasa-Bold
    KohinoorBangla-Semibold KohinoorDevanagari-Semibold KohinoorGujarati-Bold MalayalamSangamMN-Bold MarkerFelt-Wide Menlo-Bold MuktaMahee-Bold MyanmarSangamMN-Bold Noteworthy-Bold NotoNastaliqUrdu-Bold
    NotoSansKannada-Bold NotoSansMyanmar-Bold NotoSansOriya-Bold Optima-Bold Optima-ExtraBlack Palatino-Bold PingFangHK-Semibold Verdana-Bold"""),
                                             (3, """AvenirNext-BoldItalic AvenirNext-DemiBoldItalic AvenirNext-HeavyItalic AvenirNextCondensed-BoldItalic AvenirNextCondensed-DemiBoldItalic AvenirNextCondensed-HeavyItalic Baskerville-BoldItalic
    Baskerville-SemiBoldItalic Charter-BlackItalic Charter-BoldItalic Cochin-BoldItalic CourierNewPS-BoldItalicMT Georgia-BoldItalic GillSans-BoldItalic GillSans-SemiBoldItalic Helvetica-BoldOblique
    HelveticaNeue-BoldItalic HoeflerText-BlackItalic Menlo-BoldItalic Optima-BoldItalic Palatino-BoldItalic Verdana-BoldItalic""")) for n in names.split()}
NOT_ON_TVOS = set("""ArialMT AvenirNextCondensed BodoniOrnamentsITCTT BodoniSvtyTwoITCTT BodoniSvtyTwoOSITCTT BodoniSvtyTwoSCITCTT BradleyHandITCTT ChalkboardSE Chalkduster Charter Cochin
Damascus DamascusBold DamascusLight DamascusMedium DamascusSemiBold DevanagariSangamMN Didot DiwanMishafi Farah GillSans HiraMinProN HoeflerText MarkerFelt Noteworthy
Optima Palatino Papyrus PartyLetPlain Zapfino""".split())  # families


def font(b, el):
    fd = el.find("fontDescription")
    return None if fd is None else font_of(b, fd)


def font_of(b, fd):
    if XCODE27 and fd.get("name") == ".AppleSystemUIFont": fd = ET.Element("fontDescription", type="system", pointSize=fd.get("pointSize"))  # the system font by its private name
    key = ("font", tuple(sorted((k, v) for k, v in fd.attrib.items() if k != "key")))
    if key not in b.colors:  # equal fonts are one object per nib (FontsColors: four labels share the 17 pt system font)
        b.colors[key] = _font(b, fd)
    return b.colors[key]


FONT_SIZE = {"system": 14, "button": 18}  # sizes by name


def _font(b, fd):
    only(fd, ("key", "type", "style", "pointSize", "weight", "name", "family", "size", "design", "width"))  # design and width are not archived
    need(fd.get("size") is None or fd.get("size") in FONT_SIZE, f"unsupported font size {fd.get('size')}")
    t, size = fd.get("type"), float(FONT_SIZE.get(fd.get("size"), 0) or fd.get("pointSize", 0)) or (12.0 if XCODE27 else 0.0)
    opts, traits_attr, sysfont = 2147517444, [], False
    if t == "system" and fd.get("weight") in WEIGHTS or t == "system" and fd.get("weight") is None:
        name, traits, u = WEIGHTS[fd.get("weight", "regular")]
        cls, usage = "NSDictionary", ["NSCTFontUIUsageAttribute", u]
    elif t == "boldSystem" or t == "system" and fd.get("weight") == "bold":
        name, traits, cls = ".SFUI-Bold", 2, "NSMutableDictionary"
        usage = ["NSCTFontUIUsageAttribute", "CTFontEmphasizedUsage", "NSCTFontUIUsageOverrideAttribute", "CTFontBoldUsage"]
    elif t == "italicSystem":
        name, traits, cls, usage = ".SFUI-RegularItalic", 1, "NSDictionary", ["NSCTFontUIUsageAttribute", "CTFontObliqueUsage"]
        traits_attr = [b.s("NSCTFontTraitsAttribute"), b.arr([b.s("NSCTFontSymbolicTrait"), b.num(1)], "NSDictionary")]
    elif fd.get("name"):  # a named font: the descriptor carries the name, UISystemFont is true (one sample, Georgia)
        # UIFontTraits come from the installed font, which Linux does not have: only the measured fonts (3.INIX-570: DINAlternate-Bold is bold)
        need(XCODE27 or fd.get("name") in NAMED_FONT_TRAITS, f"named font {fd.get('name')}: its traits were not measured")
        name, cls, usage, opts, sysfont = fd.get("name"), "NSDictionary", [], 2147483648, True; known = not XCODE27 or name in NAMED_FONT_TRAITS27 and not (TV[0] and name.split("-")[0] in NOT_ON_TVOS)
        traits = NAMED_FONT_TRAITS[name] if not XCODE27 else NAMED_FONT_TRAITS27[name] if known else 0
        traits_attr = [b.s("NSFontNameAttribute"), b.s(name)]
        need(fd.get("family") is not None, "a named font without a family was never observed")  # family is not archived (Georgia; DINAlternate-Bold, 3.INIX-570)
    elif XCODE27 and fd.get("style") and (fd.get("style") not in (TEXT_STYLES_TV if TV[0] else TEXT_STYLES) or fd.get("style") in NO_FONT or TV[0] and fd.get("style") == "UICTFontTextStyleTitle0"):
        none = O("UIFontDescriptor", f("UIFontDescriptorAttributes", "nil"), f("UIFontDescriptorOptions", "int8", 0))
        return O("UIFont", f("UIFontName", "nil"), f("UIFontDescriptor", "object", none), f("UIFontPointSize", "double", 0.0), f("UIFontTextStyleForScaling", "nil"),
                 f("UIFontPointSizeForScaling", "double", 0.0), f("UIFontMaximumPointSizeAfterScaling", "double", 0.0), f("UIFontTraits", "int8", 0),
                 f("UISystemFont", "true"), f("NSName", "nil"), f("NSSize", "double", 0.0))
    elif fd.get("style") in (TEXT_STYLES_TV if XCODE27 and TV[0] else TEXT_STYLES):  # text style fonts carry no descriptor
        name, traits, ns = (TEXT_STYLES_TV if XCODE27 and TV[0] else TEXT_STYLES)[fd.get("style")]
        n = b.s(name)
        return O("UIFont", f("UIFontName", "object", n), f("UIIBTextStyle", "object", b.s(fd.get("style"))),
                 f("UIFontPointSize", "double", 0.0), f("UIFontTextStyleForScaling", "nil"),
                 f("UIFontPointSizeForScaling", "double", 0.0), f("UIFontMaximumPointSizeAfterScaling", "double", 0.0),
                 f("UIFontTraits", "int8", traits), f("UISystemFont", "false"), f("NSName", "object", n),
                 f("NSSize", "double", ns))
    else:
        raise ValueError(f"unsupported font description {fd.attrib}")
    n = b.s(name); attrs = b.arr(traits_attr + [b.s(x) for x in usage] + [b.s("NSFontSizeAttribute"), b.num(size)], cls)
    if fd.get("name") and not known:  # a font that the platform does not have, such as one of the project (299 measured fonts)
        return O("UIFont", f("UIFontName", "object", n), f("UIFontDescriptor", "object", O("UIFontDescriptor", f("UIFontDescriptorAttributes", "object", attrs), f("UIFontDescriptorOptions", "int8", 0))),
                 f("UIFontPointSize", "double", size), f("UIFontTraits", "int8", 0), f("UISystemFont", "true"), f("NSName", "object", n), f("NSSize", "double", size))
    desc = O("UIFontDescriptor", f("UIFontDescriptorAttributes", "object", attrs), f("UIFontDescriptorOptions", "int64", opts))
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


LAYOUT = {"collectionViewFlowLayout": "UICollectionViewFlowLayout", "collectionViewLayout": "UICollectionViewLayout"}


def static(el):
    return el.tag == "tableView" and el.get("dataMode") == "static" and (not XCODE27 or el.find("sections/tableViewSection") is not None)


OLD_CONTENT = {"key", "opaque", "clipsSubviews", "multipleTouchEnabled", "contentMode", "insetsLayoutMarginsFromSafeArea"}  # what documents say of a content view without an id (144 cells): ibtool reads none of it


class Ctx:
    """One nib under construction: element id -> object, constraints and the encoder's object list."""

    def __init__(self, b, root_el, proxies, vc=None):
        self.b, self.root, self.ids, self.vc, self.proxies = b, root_el, {}, vc, proxies
        self.guides, self.real_guides, self.cons, self.views = {}, {}, [], []
        self.seps, self.cell_labels, self.refresh, self.top_level, self.top_cell, self.protos = {}, {}, None, False, False, {}; self.lent = []
        self.scroll_guides = {}  # a scroll view's content and frame guides: id -> key
        self.unlisted = set()  # content views without an id in the document
        self.styled = {c.get(role) for c in root_el.iter("tableViewCell") for role in ("textLabel", "detailTextLabel", "imageView")} - {None}  # the own views of a styled cell
        self.legacy, self.legacy_ids = {}, {}  # a controller's own top and bottom layout guides: by type, by id
        self.pinned = set()  # content views of collection view cells that four constraints pin to their cell
        self.scene = False  # the root is a controller's view
        self.held_ids = {}  # constraint id -> object: the target of an outlet
        self.pairs, self.access = [], []  # runtime attributes (object, value, key path) and accessibility configurations
        self.peeks = {}  # the storages of segues that can be previewed
        self.lent = []  # safe areas of cells that belong to their content views
        self.walk(root_el)

    def sep(self, cell_id):  # one separator view per cell
        return self.seps.setdefault(cell_id, O("_UITableViewCellSeparatorView"))

    def kids(self, el):
        if XCODE27 and self.YSIGN == 1:
            if el.tag == "tableView": return [v for k in ("tableFooterView", "tableHeaderView") for v in el.findall(f"*[@key='{k}']")] + list(el.findall("subviews/*"))
            if el.tag in ("tableViewCell", "collectionViewCell"):
                cv = [v for v in el if v.get("key") == "contentView"]; need(len(cv) == 1, f"a <{el.tag}> without a content view")
                need(el.tag == "tableViewCell" or cv[0].tag != "view" or cv[0].get("id") in (None, el.get("id") + "-contentView"), "a collection view cell with an old content view that has an id was not measured")
                if cv[0].get("id") is None:  # the form before Xcode 11: the content view is no object of the document, and the cell declares its constraints
                    odd = [k.tag for k in cv[0] if not (k.tag in ("rect", "autoresizingMask", "subviews", "color") or k.tag == "constraints" and not len(k))] + [a for a in cv[0].attrib if a not in OLD_CONTENT]
                    need(el.tag == "tableViewCell" or not odd, f"an old collection view cell whose content view has {odd} was not measured")
                    if el.tag == "collectionViewCell":  # its attributes and its colour are not read
                        for k in cv[0].findall("color"): cv[0].remove(k)
                        for a in list(cv[0].attrib):
                            if a != "key": del cv[0].attrib[a]
                    cv[0].set("id", el.get("id") + "-contentView"); self.unlisted.add(cv[0].get("id"))
                    for cs in el.findall("constraints") if el.tag == "collectionViewCell" else []:
                        el.remove(cs); cv[0].append(cs)
                        for c in cs:
                            for k in ("firstItem", "secondItem"):
                                if c.get(k) == el.get("id"): c.set(k, cv[0].get("id"))
                elif el.tag == "collectionViewCell" and cv[0].get("id") not in self.unlisted:  # constraints of the cell itself are lost next to a content view with an id
                    for cs in el.findall("constraints"): el.remove(cs)
                return cv
            if el.tag == "visualEffectView": return el.findall("view[@key='contentView']")
            return list(el.findall("subviews/*"))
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

    def items(self, el):
        """The bar items of a bar, a bar item's views and items, in ibtool's order: a navigation item gives its back item, its title view, the left and the right items."""
        if el.tag in ("navigationBar", "tabBar", "toolbar"): return list(el.findall("items/*"))
        if el.tag == "navigationItem":
            has = [(e.get("key") or e.tag, x) for e in el for x in (list(e) if e.tag in ("leftBarButtonItems", "rightBarButtonItems") else [e] if e.tag in ITEM or e.tag in CLASS27 else [])]
            rank = {"backBarButtonItem": 0, "titleView": 1, "leftBarButtonItem": 2, "leftBarButtonItems": 3, "rightBarButtonItem": 4, "rightBarButtonItems": 5}
            return [x for k, x in sorted(has, key=lambda q: rank.get(q[0], 6))]
        return [e for e in el if e.tag in CLASS27] if el.tag == "barButtonItem" else []

    def walk(self, el):
        known = CLASS27 if XCODE27 else CLASS
        if XCODE27 and el.tag in ITEM:
            self.ids[el.get("id")] = O(ITEM[el.tag])
            for k in self.items(el): self.walk(k)
            return
        need(el.tag in known, f"unsupported element <{el.tag}>")
        self.ids[el.get("id")] = O(known[el.tag])
        self.views.append(el)
        for g in el.findall("viewLayoutGuide"):
            need(g.get("key") == "safeArea" or XCODE27 and self.YSIGN == 1 and el.tag == "scrollView" and g.get("key") in SCROLL_GUIDE, f"unsupported layout guide {g.get('key')} of a <{el.tag}>")
            self.guides[g.get("id")] = el.get("id")
            if g.get("key") != "safeArea": self.scroll_guides[g.get("id")] = g.get("key")
        if XCODE27 and self.YSIGN == 1 and el.tag == "collectionViewCell":
            cv = self.kids(el)[0]
            if cv.get("id") in self.unlisted and cv.find("constraints/constraint") is not None:  # with constraints of the cell, its safe area is the content view's, used or not (3 documents)
                for g in el.findall("viewLayoutGuide"): self.guides[g.get("id")] = cv.get("id"); self.lent.append(g.get("id"))
        for k in self.kids(el) + (self.items(el) if XCODE27 else []):
            self.walk(k)
        if XCODE27 and self.YSIGN == 1:
            for rc in el.findall("refreshControl[@key='refreshControl']"): self.walk(rc)
            for lay in el.findall("*[@key='collectionViewLayout']"):
                need(lay.tag in LAYOUT, f"unsupported <{lay.tag}>"); self.ids[lay.get("id")] = O(LAYOUT[lay.tag])
            if el.tag == "visualEffectView":
                vib = el.find("vibrancyEffect")
                for k in self.kids(el): self.ids[k.get("id")].cls = "_UIVisualEffectContentView"; self.vibrant = {**self.vibrant, **({k.get("id"): vib.get("style")} if vib is not None else {})}
            if el.tag == "tableViewCell":
                for role in ("textLabel", "detailTextLabel"):
                    if el.get(role): self.ids[el.get(role)].cls = "UITableViewLabel"
            if static(el):
                self.ids[el.get("id") + "-dataSource"] = O("UITableViewDataSource")
                for sec in el.findall("sections/tableViewSection"):
                    self.ids[sec.get("id")] = O("UITableViewSection")
                    for cell in sec.findall("cells/tableViewCell"): self.walk(cell)
            return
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
            if gid in self.scroll_guides: return self.scroll_guide(gid)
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

    def scroll_guide(self, gid):
        """A scroll view's content or frame layout guide, which its own constraints tie to the scroll view."""
        b, view, ident = self.b, self.ids[self.guides[gid]], "UIScrollView-" + self.scroll_guides[gid]; cls, tied = SCROLL_GUIDE[self.scroll_guides[gid]]; g = self.real_guides[gid] = O(cls)
        g.fields = [f("UILayoutGuideOwningView", "object", view), f("UILayoutGuideIdentifier", "object", b.s(ident)), f("UILayoutGuideOwningViewIsLocked", "false"), f("UILayoutGuideShouldBeArchived", "true"),
                    f("UILayoutGuideAllowsNegativeDimensions", "true"), f("UILayoutGuideSystemConstraints", "object", b.arr([
                        O("NSLayoutConstraint", f("NSFirstItem", "object", g), f("NSFirstAttributeV2", "int8", a), f("NSFirstAttribute", "int8", a), f("NSSecondItem", "object", view), f("NSSecondAttributeV2", "int8", a),
                          f("NSSecondAttribute", "int8", a), f("NSShouldBeArchived", "true"), f("NSLayoutIdentifier", "object", b.s(f"{ident}-{n}"))) for n, a in tied], "NSArray"))]
        return g

    def ids_tag(self, xid):
        return next((v.tag for v in self.views if v.get("id") == xid), "guide")

    def item(self, xid):
        return self.legacy_ids[xid] if xid in self.legacy_ids else self.real_guide(xid) if xid in self.guides else self.ids[xid]

    def referred(self):
        """The ids that some constraint of this nib names. One without a first item names the view that owns it."""
        if not hasattr(self, "refd"):
            near = self.views if self.root is None else list(self.root.iter())  # a controller nib has the views of its bar items
            self.refd = {c.get(x) for v in near for c in v.findall("constraints/constraint") for x in ("firstItem", "secondItem")} | {v.get("id") for v in near if XCODE27 and any(c.get("firstItem") is None for c in v.findall("constraints/constraint"))}
        return self.refd

    def arranged(self):
        """The ids of every stack view's arranged subviews: the stack's own constraints refer to them."""
        if not hasattr(self, "arr"): self.arr = {k.get("id") for v in self.views if v.tag == "stackView" for k in self.kids(v) if installed(k.get("id"))}
        return self.arr

    # ---- constraints ------------------------------------------------------------------------------------------------
    vibrant = {}  # the content view of a visual effect view -> the style of its vibrancy effect
    legacy_ids, owned, tops, pinned, scene = {}, {}, (), (), False  # owned: a controller's bar -> its items and the controller; tops: elements that carry the document's tint like a root view
    YSIGN = 1  # UIKit's y grows downwards; MacCtx: AppKit's grows upwards

    def plan(self):
        """Create constraint objects; sort them per decl view into owner groups; return {decl id: [records]}."""
        if XCODE27 and self.YSIGN == 1: return self.plan27()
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
                only(c, ("firstItem", "firstAttribute", "secondItem", "secondAttribute", "constant", "relation", "id", "multiplier", "priority", "symbolic"), "constraint")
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

    def plan27(self):
        """{view id: the records of its constraints in ibtool's order}. A constraint between a view and one of its ancestors is held by the ancestor, whichever view
        declares it (281 of 281), and one between a view and itself by that view; every other one stays where it is declared."""
        out, up, els = {}, {**self.guides, **{k.get("id"): v.get("id") for v in self.views for k in self.kids(v)}}, {v.get("id"): v for v in self.views}

        def above(i):
            r = []
            while i in up: i = up[i]; r.append(i)
            return r
        for decl in self.views:
            did = decl.get("id")
            for n, c in enumerate(decl.findall("constraints/constraint")):
                i1, i2 = c.get("firstItem") or did, c.get("secondItem")
                if i1 == did and {c.get("firstAttribute"), c.get("secondAttribute")} == {"width", "height"} and i2 not in (did, None): continue  # ibtool drops the owner's width by a subview's height, and the other way round (59 of 59; the subview's by the owner's stays)
                if c.get("placeholder") == "YES": continue  # "Remove at build time"
                only(c, ("firstItem", "firstAttribute", "secondItem", "secondAttribute", "constant", "relation", "id", "multiplier", "priority", "symbolic", "symbolType", "identifier", "userLabel", "placeholder"), "constraint")
                directional(c); a1, a2 = c.get("firstAttribute"), c.get("secondAttribute"); need(a1 in ATTR and (i2 is None or a2 in ATTR), f"unsupported attribute {a1}/{a2}")
                to = did if i2 is None else i1 if i1 == i2 or i1 in above(i2) else i2 if i2 in above(i1) else did
                made = self.constraint_obj27(c, i1, i2, a1, a2); marks = self.marks(c, to == did, i1, i2, above); there = (to != did or installed(c.get("id"))) and installed(i1) and installed(i2)  # 2,908 of 2,908
                out.setdefault(to, []).append(dict(el=c, n=len(out), decl=to, i1=i1, i2=i2, itemown=False, selfc=i1 == i2, excl=not there, marks=marks, obj=made))
                if c.get("id") is not None: self.held_ids[c.get("id")] = made
        return {i: self.ranked(els[i], recs) for i, recs in out.items()}

    def marks(self, c, stays, i1, i2, above):
        """Where a constraint is installed: {variation key: there, not there, or None}. Its own marks count when it stays with the view that declares it. An item that is not installed
        for some traits takes the constraint along, and one that is installed brings it back, if the other item and all views around that one are there (1,706 of 1,706); else the
        storage has a record for these traits that says nothing (360 of 360 storages)."""
        own = MARKS.get(c.get("id"), {}) if stays else {}; ends = (i1, i2 if i2 is not None else i1); got = {**{k: None for a in ends for k in MARKS.get(a, {})}, **own}
        for a, z in (ends, ends[::-1]):
            for k, there in MARKS.get(a, {}).items():
                if there and got[k] is None and all(installed(v, traits_of(k)) for v in [z] + above(z)) and (not own or installed(c.get("id"), traits_of(k))): got[k] = True
        for a in ends:
            for k, there in MARKS.get(a, {}).items():
                if not there: got[k] = False
        return got

    def ranked(self, decl, recs):
        """The records of one view's constraints in the order of Xcode 27.0 (order_key, line_key, then the constraint's id)."""
        did = decl.get("id"); none = (0.0, 0.0, 0.0, 0.0); spot, at, path = {}, {None: (0.0, 0.0)}, {}

        def place(v, x, y, p):  # frames of all views below, in the coordinates of this one
            i = v.get("id"); r = v.find("rect[@key='frame']"); r = tuple(float(r.get(n)) for n in ("x", "y", "width", "height")) if r is not None else none
            if i != did and not MARKS.get(i, {}).get("default", True): x, y, r, p = 0.0, 0.0, (0.0, 0.0) + r[2:], (None,)  # not installed without traits: it has no superview, and its own corner is the origin
            if i == did: x, y = -r[0], -r[1]
            else: at[i], p = r[:2], p + (i,)
            spot[i], path[i] = (x + r[0], y + r[1]) + r[2:], p
            for g, o in self.guides.items():
                if o == i and g not in self.legacy_ids: at[g], spot[g], path[g] = (0.0, 0.0), (x + r[0], y + r[1], 0.0, 0.0), p + (g,)
            for k in self.kids(v): place(k, x + r[0], y + r[1], p)
        place(decl, 0.0, 0.0, ()); whole = spot[did]; spot[did] = none
        for i, o in self.legacy_ids.items(): at[i] = (0.0, 0.0 if o is self.legacy.get("top") else whole[3]); spot[i], path[i] = at[i] + (whole[2], 0.0), (i,)  # as wide as the view, at its upper or lower edge
        need(all(r[x] is None or r[x] in path for r in recs for x in ("i1", "i2")), "a constraint with an item outside the view that holds it")

        def nearer(a, b):
            """The order of two items: by the distance of their top-left corners from that of the nearest view around both (4,204 of 4,204 pairs), then the owner itself, then by x, then by
            the id."""
            p, q = path[a], path[b]; n = next((n for n, (u, v) in enumerate(zip(p, q)) if u != v), min(len(p), len(q)))
            (x, y), (u, v) = [[sum(at[i][k] for i in z[n:]) for k in (0, 1)] for z in (p, q)]; d, e = math.hypot(x, y), math.hypot(u, v)
            if abs(d - e) < 1e-9: return -1 if (a != did, x, numbered(a)) < (b != did, u, numbered(b)) else 1
            return -1 if d < e else 1
        def own_of(r): return r["i1"] if r["i1"] != did or r["i2"] is None else r["i2"]
        far = {i: n for n, i in enumerate(sorted({own_of(r) for r in recs}, key=functools.cmp_to_key(nearer)))}

        def both_ways(own, a1, a2, first, constant):
            """`view.leading = owner.trailing` and `owner.leading = view.trailing`: opposite edges go by the gap, longest first; a centre and an edge by the place of the view's
            own attribute, farthest first, or without constants the edge first; one attribute on both sides by the constraint's id."""
            mine, side = (a1 if first else a2), {a1, a2}
            if side & _MID and side - _MID and not side & {7, 8}: return (0.0, -edge_at(spot.get(own, none), mine)) if constant else (0.0, -OWN_RANK[V1.get(mine, mine)])
            if (a1 in _FAR) != (a2 in _FAR) and not side & {7, 8}: return (-abs(edge_at(spot.get(own, none), mine) - edge_at(whole, a2 if first else a1)), 0.0)
            return (0.0, 0.0)

        def key(r):
            i1, i2, c = r["i1"], r["i2"], r["el"]; a1, a2 = ATTR[c.get("firstAttribute")], ATTR.get(c.get("secondAttribute")); k = float(c.get("constant", 0))
            own = own_of(r); o = None if i2 is None else i2 if own == i1 else i1
            kind = "-" if o is None else "D" if own != did and path[own][:1] == (None,) else "R" if o == did else "D" if own != did and path[own][:-1] != path[o][:-1] else "G" if o in self.guides else "V"
            last = line_key(spot.get(own, none), spot.get(o, none), a1, a2, k) if kind in "DGV" else both_ways(own, a1, a2, own == i1, k) if kind == "R" else (0.0, 0.0)
            deeper = max(0, len(path[o]) - len(path[own])) if kind == "D" else 0  # to a view further down than the item: before all others, the deepest first
            return (far[own], -deeper) + order_key(kind, a1, a2, {"greaterThanOrEqual": 1, "lessThanOrEqual": -1}.get(c.get("relation"), 0), int(c.get("priority", 1000))) + last + (numbered(c.get("id") or ""), r["n"])
        seen = {}
        for r in recs:
            t = r["el"]; side = {ATTR[t.get("firstAttribute")], ATTR.get(t.get("secondAttribute"))}
            if did in (r["i1"], r["i2"]) and side & _MID and side - _MID - {None}:
                same = (frozenset((r["i1"], r["i2"])),) + tuple(t.get(q) for q in ("firstAttribute", "secondAttribute", "relation", "priority"))
                need(seen.setdefault(same, not float(t.get("constant", 0))) == (not float(t.get("constant", 0))), "a centre and an edge tied both ways between a view and its owner, only one with a constant: the order was not measured")
        return sorted(recs, key=key)

    def inset(self, xid, attr):
        """What the old-format constant (NSConstant) adds for a margin attribute: the view's own layout margin, 8 points by default and 0 for a stack view; none for a layout guide."""
        sides = {"leadingMargin": "left", "leftMargin": "left", "trailingMargin": "right", "rightMargin": "right", "topMargin": "top", "bottomMargin": "bottom"}
        if xid is None or xid in self.guides or not (attr in sides or attr in ("centerXWithinMargins", "centerYWithinMargins")): return 0.0
        el = next((v for v in self.views if v.get("id") == xid), None); own = dict.fromkeys(("left", "right", "top", "bottom"), 0.0 if el is not None and el.tag == "stackView" else 8.0)
        if el is not None:
            e, d = el.find("edgeInsets[@key='layoutMargins']"), el.find("directionalEdgeInsets[@key='directionalLayoutMargins']")
            for k in own:
                for q, n in ((d, {"left": "leading", "right": "trailing"}.get(k, k)), (e, k)):
                    if q is not None and q.get(n): own[k] = float(q.get(n))
        if attr.startswith("center"):
            half = (own["left"] - own["right"] if attr[6] == "X" else own["top"] - own["bottom"]) / 2; return math.copysign(math.ceil(abs(half)), half) if half else 0.0
        return own[sides[attr]] * (1 if sides[attr] in ("left", "top") else -1)

    def constraint_obj27(self, c, i1, i2, a1, a2):
        """A constraint as Xcode 27.0 writes it (9,648 of 9,648 measured): both formats of the attributes and of the constant. System spacing ignores the constant."""
        k = float(c.get("constant", 0)); m = (c.get("multiplier") or "1").replace(":", "/")
        vs = {v.get("key"): v.get("constant") for v in c.findall("variation") if v.get("constant") is not None}; own = chosen(vs) not in vs; k = float(vs.get(chosen(vs), k))
        m = float(m.split("/")[0]) / float(m.split("/")[1]) if "/" in m else float("%g" % float(m))  # a decimal keeps six digits, a ratio all
        m = struct.unpack("<f", struct.pack("<f", m))[0]; rel = {None: 0, "equal": 0, "greaterThanOrEqual": 1, "lessThanOrEqual": -1}[c.get("relation")]
        sym = symbolic(c) if own else None; old = (0.0 if sym else k) + self.inset(i2, a2) - (self.inset(i1, a1) if i2 is not None else 0.0)
        return O("NSLayoutConstraint", f("NSFirstItem", "object", self.item(i1)), f("NSFirstAttributeV2", "int8", ATTR[a1]), f("NSFirstAttribute", "int8", V1ATTR.get(a1, ATTR[a1])),
                 *([f("NSRelation", "int8" if rel > 0 else "int64", rel)] if rel else []), *([f("NSMultiplier", "double", m)] if m != 1 else []),
                 *([f("NSSecondItem", "object", self.item(i2)), f("NSSecondAttributeV2", "int8", ATTR[a2]), f("NSSecondAttribute", "int8", V1ATTR.get(a2, ATTR[a2]))] if i2 is not None else []),
                 *([f("NSSymbolicConstant", "object", self.b.s(sym))] if sym else [f("NSConstantV2", "double", k)] if k else []), f("NSShouldBeArchived", "false"),
                 *([f("NSPriority", "int16" if int(c.get("priority")) > 127 else "int8", int(c.get("priority")))] if c.get("priority") not in (None, "1000") else []),
                 *([f("NSLayoutIdentifier", "object", self.b.s(c.get("identifier")))] if c.get("identifier") else []), *([f("NSConstant", "double", old)] if old else []))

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


# ---- size-class variations (mo-hmukin) ---------------------------------------------------------------------------------------------------
# A <variation> gives other values of a few attributes, or views and constraints that are not installed, for some traits. ibtool 27.0 archives every value as a record of a
# storage, and the object itself holds what is right for the design device. Measured: vary1 to vary8, some 420 nibs.
WHEN27 = {"displayGamut": ("DisplayGamut", {"sRGB": 0, "P3": 1}), "widthClass": ("HorizontalSizeClass", {"regular": 2, "compact": 1}), "heightClass": ("VerticalSizeClass", {"regular": 2, "compact": 1}),
            "userInterfaceStyle": ("UserInterfaceStyle", {"light": 1, "dark": 2}), "userInterfaceIdiom": ("UserInterfaceIdiom", {"mac": 5, "phone": None, "pad": None})}
VARIED = {}  # object id -> (its element as the document has it, its variations): the encoders see the element with the design device's values
MARKS = {}  # object id -> {variation key: installed there or not}, for a view or a constraint that is not installed everywhere
BOOL, COLOR = "bool", "color"
VARIES = {"": {"backgroundColor": COLOR, "tintColor": COLOR, "hidden": (BOOL, "NO"), "layoutMargins": "edgeInsets", "directionalLayoutMargins": "directionalEdgeInsets", "preservesSuperviewLayoutMargins": (BOOL, "NO"),
               "insetsLayoutMarginsFromSafeArea": (BOOL, "YES"), "layoutMarginsFollowReadableWidth": (BOOL, "NO")},
          "label": {"font": "font", "textColor": COLOR, "highlightedColor": COLOR, "shadowColor": COLOR}, "button": {"font": "font"}, "textField": {"font": "font", "textColor": COLOR}, "textView": {"font": "font", "textColor": COLOR},
          "imageView": {"image": "image", "highlightedImage": "image"},
          "stackView": {"axis": {"horizontal": 0, "vertical": 1}, "distribution": {n: i for i, n in enumerate(("fill", "fillEqually", "fillProportionally", "equalSpacing", "equalCentering"))},
                        "alignment": {"fill": 0, "leading": 1, "top": 1, "firstBaseline": 2, "center": 3, "trailing": 4, "bottom": 4, "lastBaseline": 5}, "spacing": "spacing", "baselineRelativeArrangement": (BOOL, "NO")},
          "slider": dict.fromkeys(("minimumTrackTintColor", "maximumTrackTintColor", "thumbTintColor"), COLOR), "switch": dict.fromkeys(("onTintColor", "thumbTintColor"), COLOR), "progressView": dict.fromkeys(("progressTintColor", "trackTintColor"), COLOR),
          "pageControl": dict.fromkeys(("pageIndicatorTintColor", "currentPageIndicatorTintColor"), COLOR), "activityIndicatorView": {"color": COLOR}, "segmentedControl": {"selectedSegmentTintColor": COLOR}, "colorWell": {"selectedColor": COLOR},
          "tableView": dict.fromkeys(("separatorColor", "sectionIndexColor", "sectionIndexBackgroundColor", "sectionIndexTrackingBackgroundColor"), COLOR)}
# what ibtool leaves out of a variation: Interface Builder shows it, the archive does not have it
UNVARIED = {"key", "alpha", "contentMode", "tag", "clipsSubviews", "opaque", "userInteractionEnabled", "semanticContentAttribute", "horizontalHuggingPriority", "verticalHuggingPriority", "horizontalCompressionResistancePriority",
            "verticalCompressionResistancePriority", "misplaced", "ambiguous", "fixedFrame", "text", "numberOfLines", "textAlignment", "enabled", "minimumScaleFactor", "contentHorizontalAlignment", "layoutMarginsRelativeArrangement", "rect", "inset", "state"}


def traits_of(key):
    """The traits of a variation key: 'heightClass=compact-widthClass=regular', or 'default' for none."""
    t = dict(x.partition("=")[::2] for x in key.split("-")) if key != "default" else {}
    need(all(k in WHEN27 and v in WHEN27[k][1] for k, v in t.items()), f"unsupported variation {key}"); return t


def strength(key):
    """Sorts variation keys, the strongest first: many traits before few, a width before a height before the others, regular before compact, but a pair by its height first."""
    t = traits_of(key); near = ["widthClass", "heightClass", "displayGamut", "userInterfaceStyle", "userInterfaceIdiom"]; size = ("heightClass", "widthClass")
    kind = 0 if len(t) == 2 and set(t) == set(size) else sum(1 << near.index(k) for k in t)
    return -len(t), kind, [list(WHEN27[k][1]).index(t[k]) for k in size + tuple(near[2:]) if k in t]


def chosen(keys):
    """The strongest of the keys that hold for the design device, 'default' included; None without one."""
    return next((k for k in sorted(keys, key=strength) if all(DEVICE.get(n) == v for n, v in traits_of(k).items())), None)


def installed(i, keys=None):
    """Is a view or a constraint there on the design device, or where the given traits hold?"""
    m = MARKS.get(i, {}); k = chosen(m) if keys is None else next((k for k in sorted(m, key=strength) if traits_of(k).items() <= keys.items()), None)
    return True if k is None else m[k]


def varies(el):
    """{key path: kind} of the attributes that can vary on this element."""
    return {**VARIES[""], **VARIES.get(el.tag, {})}


def says(v, path, kind):
    """Does the variation v give a value for a key path?"""
    if kind == "font": return v.find("fontDescription[@key='fontDescription']") is not None
    if kind == "spacing": return float(v.get("spacing", 0)) != 0 or v.get("spacingType") is not None
    if kind == "image": return v.get(path) is not None or v.find(f"imageReference[@key='{path}']") is not None
    if kind == COLOR: return any(e.get("key") == path and e.tag in ("color", "nil") for e in v)
    return v.find(f"{kind}[@key='{path}']") is not None if isinstance(kind, str) else v.get(path) is not None


def bake(root):
    """Read the variations of a document, and give each element the values of the design device."""
    VARIED.clear(); MARKS.clear()
    for el in list(root.iter()):
        vs = el.findall("variation")
        if not vs: continue
        for v in vs:
            traits_of(v.get("key"))
            for m in v.findall("mask"):
                need(m.get("key") in ("subviews", "constraints") and all(x.tag in ("include", "exclude") for x in m), f"unsupported mask {m.get('key')}")
                for x in m: MARKS.setdefault(x.get("reference"), {})[v.get("key")] = x.tag == "include"
        vs = [v for v in vs if v.get("key") != "default"]
        if el.tag == "constraint":
            for v in vs: only(v, ("key", "constant"), "variation")
            continue
        known = varies(el); own = ET.Element(el.tag, dict(el.attrib)); own.extend(el); hold = [v for v in vs if any(says(v, k, kind) for k, kind in known.items())]
        for v in vs:
            seen = set(v.attrib) | {e.get("key") if e.tag in ("color", "nil", "edgeInsets", "directionalEdgeInsets", "imageReference") else e.tag for e in v} - {"mask"}
            rest = seen - UNVARIED - set(known) - {"fontDescription", "spacingType"} - ({"catalog"} if el.tag == "imageView" else set()); need(not rest, f"unsupported variation of {sorted(rest)} on <{el.tag}>")
        if not hold: continue
        VARIED[el.get("id")] = (own, hold)
        for path, kind in known.items():
            with_ = {v.get("key"): v for v in hold if says(v, path, kind)}; k = chosen(with_)
            if k is None: continue
            v = with_[k]; drop = lambda *names: [el.remove(e) for e in list(el) if e.get("key") in names and e.tag != "rect"]
            if kind == "font": drop("fontDescription"); el.append(v.find("fontDescription"))
            elif kind == "spacing": el.attrib.pop("spacingType", None); el.attrib.update({a: v.get(a) for a in ("spacing", "spacingType") if v.get(a) is not None})
            elif kind == "image":
                drop(path)
                if v.get(path) is None: el.attrib.pop(path, None); continue  # an <imageReference> in a variation gives no image
                el.set(path, v.get(path)); el.attrib.pop("catalog", None) if path == "image" else None
                if path == "image" and v.get("catalog"): el.set("catalog", v.get("catalog"))
            elif isinstance(kind, str): drop(path, *(("layoutMargins", "directionalLayoutMargins") if "Margins" in path else ())); el.append(next(e for e in v if e.get("key") == path))
            else: el.set(path, v.get(path))


def varied_value(b, el, src, path, kind):
    """The archived value of a key path in the variation or, for the base, in the element `src`; None for nil."""
    base = src.tag != "variation"
    if kind == "font":
        fd = src.find("fontDescription[@key='fontDescription']")
        if fd is not None: return font_of(b, fd)
        return default_font(b, "label") if el.tag == "label" else system_font(b, {"textField": 12, "textView": 17}.get(el.tag) or (15 if el.get("buttonType") == "system" else 18))
    if kind == COLOR:
        c = src.find(f"color[@key='{path}']")
        if c is not None: return color_obj(b, c)
        return sys_named(b, "labelColor") if base and path == "textColor" and (el.tag == "textField" or el.tag == "label" and src.find("nil[@key='textColor']") is None) else None
    if kind == "image": return None if src.get(path) is None else image_obj(b, src.get(path), src.get("catalog") if path == "image" else None)
    if kind == "spacing": return b.num(1.1754943508222875e-38) if src.get("spacingType") == "standard" else b.num(float(src.get("spacing")) if src.get("spacing") is not None else 0)
    if kind in ("edgeInsets", "directionalEdgeInsets"):
        e = src.find(f"{kind}[@key='{path}']"); names = ("top", "left", "bottom", "right") if kind == "edgeInsets" else ("top", "leading", "bottom", "trailing")
        return O("NSValue", f("NS.special", "int8", 11 if kind == "edgeInsets" else 14), *[f(("NS.edgeval." if kind == "edgeInsets" else "NS.dirEdgeVal.") + n, "double", float(e.get(n, 0)) if e is not None else 0.0) for n in names])
    if isinstance(kind, tuple): return b.num(int(src.get(path, kind[1]) == "YES"))
    need(src.get(path) is None or src.get(path) in kind, f"unsupported {path}={src.get(path)} on <{el.tag}>"); return b.num(kind[src.get(path)] if src.get(path) else 0)


def trait27(b, key):
    """The UITraitCollection of a variation key; the empty one is shared."""
    t = {k: v for k, v in traits_of(key).items() if WHEN27[k][1][v] is not None}  # the collection of a phone or a pad is the empty one
    if not t:
        if b.trait0 is None: b.trait0 = O("UITraitCollection")
        return b.trait0
    return O("UITraitCollection", *[f("UITraitCollectionBuiltinTrait-_UITraitName" + n, "int8", v[t[k]]) for k, (n, v) in WHEN27.items() if k in t])


WALKMODE = ["cache"]


def trait_storages(b, top, trees):
    """The _UITraitStorageList of one top-level object, or None. trees: [(context, element)] of the views it stands for. A view gives its own attributes, then its relationships
    (views and constraints that are not installed everywhere), then its constraints twice, all of them and those of the design device, then the views below it. In the first round a
    constraint also gives those of its items that are further down and that nothing gave before; in the second it gives the same ones again (259 of 259 nibs)."""
    out, desc = [], []

    def record(key, *fields): return O(fields[0], f("UITraitCollection", "object", trait27(b, key)), *fields[1:])

    def attribute(o, path, pairs):
        out.append(O("_UIAttributeTraitStorage", f("UIObject", "object", o), f("UIKeyPath", "object", b.s(path)),
                     f("UIRecords", "object", b.arr([record(k, "_UIAttributeTraitStorageRecord", f("UIValue", "object", v) if v is not None else f("UIValue", "nil")) for k, v in pairs])))); desc.append(o)

    def relation(o, path, cands, marks, more=()):
        keys = sorted({k for m in marks for k in m} | set(more), key=strength, reverse=True); pick = lambda k, want: b.aset([c for c, m in zip(cands, marks) if m.get(k) is want])
        out.append(O("_UIRelationshipTraitStorage", f("UIObject", "object", o), f("UIKeyPath", "object", b.s(path)),
                     f("UIRecords", "object", b.arr([record(k, "_UIRelationshipTraitStorageRecord", f("UIAddedObjects", "object", pick(k, True)), f("UIRemovedObjects", "object", pick(k, False))) for k in keys])),
                     f("UIRelationshipCandidates", "object", b.aset(cands, "NSOrderedSet"))))

    for ctx, root in trees:
        done = set(); els = {v.get("id"): v for v in ctx.views}; up = {k.get("id"): v.get("id") for v in ctx.views for k in ctx.kids(v)}; keep = {}

        def own(el):
            """The storages of a view itself."""
            i, o = el.get("id"), ctx.ids[el.get("id")]
            if i in VARIED:
                base, vs = VARIED[i]
                for path, kind in sorted(varies(el).items()):
                    said = sorted((v for v in vs if says(v, path, kind)), key=lambda v: strength(v.get("key")))
                    if said: attribute(o, path, [(v.get("key"), varied_value(b, el, v, path, kind)) for v in said] + [("default", varied_value(b, el, base, path, kind))])
            kids = ctx.kids(el); held = ctx.plans.get(i, [])
            if any(MARKS.get(k.get("id")) for k in kids): relation(o, "traitStorageSubviews", [ctx.ids[k.get("id")] for k in kids], [MARKS.get(k.get("id"), {}) for k in kids]); desc.append(o)
            gone = [k for c in el.findall("constraints/constraint") if c.get("placeholder") == "YES" for k in MARKS.get(c.get("id"), {})]  # one that is removed at build time leaves an empty record
            if any(r["marks"] for r in held) or held and gone:
                relation(o, "traitStorageConstraints", [r["obj"] for r in held], [r["marks"] for r in held], gone)
                desc.extend(ctx.item(x) if x not in ctx.guides or x in ctx.legacy_ids else ownerless(ctx, x) for r in held for x in (r["i1"], r["i2"]) if x is not None); desc.append(o)

        def constant(r):
            """The storage of a constraint whose constant varies."""
            vs = [v for v in r["el"].findall("variation") if v.get("constant") is not None]
            if vs:
                const = lambda k, sym=None: O("_NSLayoutConstraintConstant", f("UISymbolicConstant", "nil") if sym is None else f("UISymbolicConstant", "object", ctx.b.s(sym)), f("UINumericConstant", "double", float(k)))
                attribute(r["obj"], "encodedConstant", [(v.get("key"), const(v.get("constant"))) for v in sorted(vs, key=lambda v: strength(v.get("key")))] + [("default", const(r["el"].get("constant", 0), symbolic(r["el"])))])

        def visit(el):
            """The walk from a view on: [what to write, ...]."""
            i = el.get("id")
            if WALKMODE[0] == "cache":
                if i not in keep: keep[i] = []; keep[i] = go(el)
                return keep[i]
            return go(el)

        def go(el):
            i = el.get("id"); done.add(i); held = ctx.plans.get(i, []); seen, gives = set(), {}; todo = [lambda: own(el)]
            deep = {x for r in held for x in (r["i1"], r["i2"]) if x in up and x != i and up[x] != i and x not in done}
            for r in held:
                gives[id(r)] = g = [lambda r=r: constant(r)]; its = []
                for x in (r["i1"], r["i2"]):
                    if x in deep and x not in seen: seen.add(x); its.append(x); g += visit(els[x])
                r["gives"] = its; todo += g
            for r in held:
                if r["excl"]: continue
                if WALKMODE[0] == "again":
                    todo.append(lambda r=r: constant(r))
                    for x in r["gives"]: todo += visit(els[x])
                else: todo += gives[id(r)]
            for k in below(ctx, el) or (ctx.kids(el) if el.tag == "tableViewCellContentView" else []):  # so a cell gives the views in its content view twice
                if k.tag in CLASS27: todo += visit(k)
                elif k.tag in ITEM: todo += items(k)
            return todo

        def items(it): return [t for k in ctx.items(it) for t in (visit(k) if k.tag in CLASS27 else items(k))]
        for t in visit(root) if root.tag in CLASS27 else items(root): t()
    if not out: return None
    seen = {id(top)}; rest = [o for o in desc if id(o) not in seen and not seen.add(id(o))]
    return O("_UITraitStorageList", f("UITopLevelObject", "object", top), f("UITraitStorages", "object", b.arr(out, "NSArray")), f("UIDescendants", "object", b.aset(rest)))


def storage_lists(b, found):
    """The nib's array of trait storage lists: found = [(top-level object, trees)]."""
    lists = [x for x in (trait_storages(b, top, trees) for top, trees in found) if x is not None]
    return b.arr(lists, "NSArray") if lists else b.empty("NSArray")


# ---- the general view encoder (mo-hmukin) -----------------------------------------------------------------------------------------------
# Measured with ibtool 27.0, one attribute at a time and all together (fixtures_uikit.py). A key is written in the order of the functions below. Xcode 26.0
# was only measured on the older fixtures, so its mode keeps view_fields26, which refuses the rest.
IB_ONLY = {"id", "key", "userLabel", "fixedFrame", "misplaced", "ambiguous", "verifyAmbiguity", "placeholderIntrinsicWidth", "placeholderIntrinsicHeight", "sceneMemberID", "simulatedAppContext", "propertyAccessControl", "colorLabel",
           "customClass", "customModule", "customModuleProvider"}  # not archived, or read by custom_class
STRUCTURE = {"subviews", "constraints", "connections", "variation", "viewLayoutGuide", "userDefinedRuntimeAttributes", "accessibility", "userGuides"}  # children that other passes read
NOTES = ("userComments", "insetFor6xAndEarlier")  # keys of what a developer or an old Xcode noted down
EDITOR = ("point", "animations", "gestureRecognizers")  # empty elements that Interface Builder keeps for itself: a place on the canvas, two empty lists
SIMULATED = {"simulatedStatusBarMetrics", "simulatedTopBarMetrics", "simulatedBottomBarMetrics", "simulatedOrientationMetrics", "simulatedDestinationMetrics"}  # keys of what a view or a controller is drawn with in Interface Builder
MODES = {**CONTENT_MODE, "TopLeft": 9, "topLeft": 0, "topRight": 10, "bottomLeft": 11, "bottomRight": 12}  # ibtool does not write topLeft (9)
SEMANTIC = {"unspecified": 0, "playback": 1, "spatial": 2, "forceLeftToRight": 3, "forceRightToLeft": 4}
# the hugging priorities that a class has by itself, and ibtool leaves out; an absent attribute is 250
HUGGING = {**dict.fromkeys(("segmentedControl", "slider", "progressView"), (250, 750)),
           **dict.fromkeys(("switch", "stepper", "activityIndicatorView", "pageControl", "pickerView", "searchBar", "toolbar", "navigationBar", "tabBar",
                           "detailDisclosure", "infoLight", "infoDark", "contactAdd", "clLocationButton"), (750, 750))}
YES = {"YES": True, "NO": False}


def ival(key, v):
    """An integer in the smallest type that holds it; a negative one takes eight bytes."""
    return f(key, "int8" if 0 <= v < 1 << 7 else "int16" if 0 <= v < 1 << 15 else "int32" if 0 <= v < 1 << 31 else "int64", v)


def fval(key, v):
    return f(key, "float", struct.unpack("<f", struct.pack("<f", v))[0])


class Reader:
    """An element of the document. It notes what an encoder asked for, and done() refuses the rest: nothing in a document is dropped without a word."""

    def __init__(self, b, el):
        self.b, self.el, self.attrs, self.kids = b, el, set(IB_ONLY), set()

    def get(self, name, default=None):
        self.attrs.add(name)
        return self.el.get(name, default)

    def pick(self, name, table, default=None):
        v = self.get(name)
        need(v is None or v in table, f"unsupported {name}={v} on <{self.el.tag}>")
        return default if v is None else table[v]

    def yes(self, name, default=False):
        return self.pick(name, YES, default)

    def num(self, name, default=None):
        v = self.get(name)
        return default if v is None else float(v)

    def child(self, tag, key=None):
        self.kids.add((tag, key))
        return next((e for e in self.el.findall(tag) if e.get("key") == key), None)

    def color(self, key):
        c = self.child("color", key)
        return None if c is None else color_obj(self.b, c)

    def nil(self, key):
        return self.child("nil", key) is not None

    def flag(self, key, name, default=False):
        """[key] for an attribute that is YES."""
        return [f(key, "false")] if self.yes(name, default) else []

    def off_flag(self, key, name):
        """[key] for an attribute that is NO, written like flag's."""
        return [] if self.yes(name, True) else [f(key, "false")]

    def off(self, key, name):
        """[key] for an attribute that is NO and would be YES."""
        return [] if self.yes(name, True) else [f(key, "true")]

    def obj(self, key, o):
        return [] if o is None else [f(key, "object", o)]

    def done(self):
        extra = sorted(set(self.el.attrib) - self.attrs)
        need(not extra, f"unsupported attribute {extra} on <{self.el.tag}>")
        rest = sorted({f"<{e.tag} key={e.get('key')}>" for e in self.el if e.tag not in STRUCTURE and (e.tag, e.get("key")) not in self.kids and not (e.tag in EDITOR and len(e) == 0) and e.get("key") not in SIMULATED and e.get("key") not in NOTES})
        need(not rest, f"unsupported {', '.join(rest)} in <{self.el.tag}>")


def frame_part(r):
    """Bounds and centre. No frame, and an empty one at the origin, stand for 1000 x 1000; an empty size elsewhere is not archived (3.INIX-570).
    A progress view is at least 4 high, its bar style one lower. A date picker with wheels is 320 x 216 whatever the document says (13 probes)."""
    rc = r.child("rect", "frame")
    if rc is None and (OLD[0] or r.el.get("id") in BARE): return []
    x, y, w, h = (float(rc.get(k)) for k in ("x", "y", "width", "height")) if rc is not None else (0.0,) * 4
    if not (x or y or w or h): w = h = 1000.0
    if r.el.tag == "progressView": h = max(h, 4.0) - (r.el.get("progressViewStyle") == "bar")
    if r.el.tag == "datePicker" and r.el.get("style") == "wheels": w, h = 320.0, 216.0
    return ([f("UIBounds", "data", pt(0, 0, w, h))] if w or h else []) + [f("UICenter", "data", pt(x + w / 2, y + h / 2))]


def priorities(r, key, names, default):
    v = [r.get(n) for n in names]
    v = tuple(int(x) if x else d for x, d in zip(v, default[1]))
    return [f(key, "object", r.b.s("{%d, %d}" % v))] if v != default[0] else []


def view_part(ctx, r, sub=(), cons=(), guides=(), mask0=36, tint_key="UITintColor", hugging=None):
    """The keys that every view has."""
    b, el = r.b, r.el
    tag, alpha, mode, rid = int(r.get("tag", 0)), r.num("alpha", 1.0), r.pick("contentMode", MODES, 0), r.get("restorationIdentifier")
    if el.tag == "segmentedControl" and el.get("enabled") == "NO": alpha = 0.5 if alpha == 1 else alpha
    if el.tag == "view": r.get("contentHorizontalAlignment"); r.get("contentVerticalAlignment")  # a control's
    for a in ("largeContentTitle", "largeContentImage", "showsLargeContentViewer", "scalesLargeContentImage"): r.get(a)  # not archived
    r.kids.add(("autoresizingMask", "autoresizingMask")); m = mask0 if alone(ctx, el) else mask(el, mask0)
    if el.get("id") in ctx.styled and el.find("autoresizingMask") is None: m = 40
    if el.get("translatesAutoresizingMaskIntoConstraints") == "NO" and (not m or XCODE27 and el.find("autoresizingMask") is None) and el.tag != "tableViewCell": m = 36
    if not m and el.tag == "toolbar" and el is ctx.root: m = 10
    stretch, lm, dm = r.child("rect", "contentStretch"), r.child("edgeInsets", "layoutMargins"), r.child("directionalEdgeInsets", "directionalLayoutMargins")
    need(lm is None or dm is None, "layout margins given twice")
    margins = [float((lm if lm is not None else dm).get(k)) for k in (("top", "left", "bottom", "right") if lm is not None else ("top", "leading", "bottom", "trailing"))] if lm is not None or dm is not None else None
    own = r.color("tintColor") if el.tag != "clLocationButton" else None
    if ctx.ids[el.get("id")].cls == "_UIVisualEffectContentView" and el.get("id") in ctx.vibrant:  # a vibrancy effect tints its content view, whatever the document says
        own = sys_color(b, None, 0.0, 0.96) if ctx.vibrant[el.get("id")] == "label" else rgb_color(b, None, 2 / 3, 2 / 3, 2 / 3) if TV[0] else sys_color(b, "whiteColor", 1.0)
    if own is None and TINT[0] is not None and not XIB[0] and (el is ctx.root and el.tag not in ("tableViewCell", "collectionViewCell", "collectionReusableView") or el.get("id") in ctx.tops or el.get("key") in ("titleView", "customView")):
        own = color_obj(b, TINT[0])  # neither a cell's nib nor a XIB repeats the document's tint
    used = el.get("translatesAutoresizingMaskIntoConstraints") == "NO" and not (ctx.scene and el is ctx.root) and el.tag not in ("tableViewCell", "tableViewCellContentView") and (el.get("id") in ctx.referred() or el.get("id") in ctx.arranged())  # archived only for a view that some constraint refers to
    r.yes("translatesAutoresizingMaskIntoConstraints", True); used = used or el.get("id") in ctx.pinned or alone(ctx, el)
    hug0 = hugging or HUGGING.get(el.tag if el.tag != "button" else el.get("buttonType"), (250, 250))
    if el.tag == "datePicker" and el.get("style") == "wheels" and el.get("datePickerMode") == "countDownTimer": hug0 = None  # always written
    quiet = symbol_config(r) if el.tag == "imageView" else None  # a symbol configuration makes an image view transparent
    if el.tag == "stackView": margins, used = margins or [0.0] * 4, used or el.get("translatesAutoresizingMaskIntoConstraints") == "NO" and any(installed(k.get("id")) for k in ctx.kids(el))
    if XCODE27 and ctx.scene and el is ctx.root and el.tag == "view" and any(c.get("firstItem") in (None, el.get("id")) and c.get("secondItem") in (None, el.get("id")) for c in el.findall("constraints/constraint")): used = True  # a root view with a constraint for its own size
    solid = r.flag("UIOpaque", "opaque", True) if quiet is None else r.flag("", "opaque")[:0]
    if el.tag in ("navigationBar", "searchBar"): solid = r.off_flag("UIOpaque", "translucent")
    if el.tag == "navigationBar" and not TV[0]:
        need(margins is None, "layout margins on a navigation bar were not measured"); margins, dm = [0.0] * 4, el
    back = r.child("color", "backgroundColor"); back = [] if back is None or el.tag == "clLocationButton" else [f("UIBackgroundColor", "object", background(b, back, el))]
    if not back and el.tag in ("sceneKitView", "arscnView"): back = [f("UIBackgroundColor", "object", sys_color(b, "whiteColor", 1.0))]
    if el.tag in ("skView", "arskView"): solid = [] if el.get("allowsTransparency") == "YES" else [f("UIOpaque", "false")]
    if el.tag == "mapView": margins = margins or [0.0] * 4
    if not back and el.tag == "tableView": back = [f("UIBackgroundColor", "object", c) for c in [sys_color(b, "clearColor", 0.0, 0.0) if TV[0] else sys_named(b, "systemGroupedBackgroundColor") if el.get("style") in ("grouped", "insetGrouped") else None] if c]
    if not back and el.tag == "tableViewCell" and el.get("selectionStyle", "default") != "default":
        back = [f("UIBackgroundColor", "object", sys_color(b, "clearColor", 0.0, 0.0) if TV[0] else sys_color(b, "tableCellPlainBackgroundColor", 1.0)), f("UIDidEncodeCompatibilityBackgroundColor", "false")]
    return frame_part(r) + list(sub) + back + [f("UIDeepDrawRect", "false")] + solid + \
        (r.flag("UIHidden", "hidden") if el.tag != "activityIndicatorView" or el.get("hidesWhenStopped") != "YES" or el.get("animating") == "YES" else r.flag("", "hidden")[:0] + [f("UIHidden", "false")]) + ([ival("UITag", tag)] if tag else []) + ([] if r.yes("userInteractionEnabled", True) else [f("UIUserInteractionDisabled", "false")]) + \
        r.flag("UIMultipleTouchEnabled", "multipleTouchEnabled") + r.flag("UIAutoresizeSubviews", "autoresizesSubviews", True) + ([ival("UIAutoresizingMask", m)] if m else []) + \
        ([f("UIShouldNotAdaptToMaterials", "false")] if not TV[0] and (el.tag in ("visualEffectView", "window") or ctx.ids[el.get("id")].cls == "_UIVisualEffectContentView") else []) + \
        ([fval("UIAlpha", alpha)] if alpha != 1 else []) + r.off("UIClearsContextBeforeDrawing", "clearsContextBeforeDrawing") + ([ival("UIContentMode", mode)] if mode else []) + \
        ([f("UIContentStretch", "data", pt(*(float(stretch.get(k)) for k in ("x", "y", "width", "height"))))] if stretch is not None else []) + \
        (r.flag("UIClipsToBounds", "clipsSubviews") if el.tag != "textView" or el.get("scrollEnabled") != "NO" else r.flag("", "clipsSubviews")[:0]) + (r.obj(tint_key, own) if tint_key else []) + ([f("UIViewDoesNotTranslateAutoresizingMaskIntoConstraints", "false")] if used else []) + \
        list(cons) + list(guides) + \
        priorities(r, "UIViewContentHuggingPriority", ("horizontalHuggingPriority", "verticalHuggingPriority"), (hug0, (250, 250))) + \
        priorities(r, "UIViewContentCompressionResistancePriority", ("horizontalCompressionResistancePriority", "verticalCompressionResistancePriority"), ((750, 750), (750, 750))) + \
        ([f("UIViewLayoutMargins", "data", pt(*margins))] if margins else []) + r.flag("UIViewLayoutMarginsFollowReadableWidth", "layoutMarginsFollowReadableWidth") + \
        ([f("UIViewPreservesSuperviewMargins", "false"), f("UIViewPreservesSpecificSuperviewMargins", "int8", 15)] if r.yes("preservesSuperviewLayoutMargins") else []) + \
        ([f("UIViewLayoutMarginsAreDirectional", "false")] if dm is not None else []) + \
        ([] if r.yes("insetsLayoutMarginsFromSafeArea", True) else [f("UIViewInsetsLayoutMarginsFromSafeArea", "int8", 0)]) + \
        ([f("UIRestorationIdentifier", "object", b.s(rid))] if rid else []) + large_content(r, ctx.peeks.get(PEEK + el.get("id")))


def large_content(r, storage=None):
    sem = [f("UIViewSemanticContentAttribute", "int8", r.pick("semanticContentAttribute", SEMANTIC, 0))] + ([f("UIViewPreviewingSegueTemplateStorage", "object", storage)] if storage is not None else [])
    return sem if TV[0] else sem + [f("UIViewLargeContentStoredProperties", "nil")]


VERTICAL = {"center": 0, "top": 1, "bottom": 2, "fill": 3}
HORIZONTAL = {"center": 0, "left": 1, "right": 2, "fill": 3, "leading": 4, "trailing": 5}


def old_text_color(b, tc, detail=False):
    """The text colour of a label or a field. In a tvOS document without colorMatched, opaque black is the label colour, whatever its colour space, and for the detail label of a
    table cell so is black at 40 percent (52 measured colours)."""
    v = {k: x for k, _, x in tc.fields} if tc is not None else {}
    dark = TV[0] and not MATCHED[0] and f32(v.get("UIAlpha", 0.0)) in ((1.0, f32(0.4)) if detail else (1.0,)) and [v.get(k) for k in ("UIRed", "UIGreen", "UIBlue", "UIWhite") if k in v] in ([0.0] * 3, [0.0])
    return (sys_named(b, "labelColor"), True) if dark else (tc, False)


def label_part(ctx, r):
    b = r.b
    st, tc, hc, fd = next((e for e in (r.child("string", "text"), r.child("mutableString", "text")) if e is not None), None), r.color("textColor"), r.color("highlightedColor"), r.child("fontDescription", "fontDescription")
    text = r.get("text") if st is None else st.text or ""
    nil = r.nil("textColor")  # a nil colour is the label colour, which then does not follow the traits
    if tc is not None and any("tintColor" in (c.get("systemColor"), c.get("cocoaTouchSystemColor")) for c in r.el.findall("color[@key='textColor']")):
        need(not TV[0], "a label in the tint colour was not measured on tvOS"); tc = sys_color(b, "labelColor", 0.0)
    tc, dark = old_text_color(b, tc, any(c.get("detailTextLabel") == r.el.get("id") for c in ctx.root.iter("tableViewCell")) if ctx.root is not None else False); nil = nil or dark
    if hc is None and not r.nil("highlightedColor"): hc = sys_color(b, "blackColor", 0.0)
    off = r.child("size", "shadowOffset"); lines = int(r.get("numberOfLines", 1)); base = r.pick("baselineAdjustment", {"alignBaselines": 0, "alignCenters": 1, "none": 2}, 1)
    fit = r.yes("adjustsFontSizeToFit", True); least, scale = r.num("minimumFontSize"), r.num("minimumScaleFactor"); fnt = font(b, r.el) if fd is not None else default_font(b, "label")
    size = next(v for k, _, v in fnt.fields if k == "NSSize"); need(least is None or scale is None, "a label with a minimum font size and a minimum scale factor was not measured")
    if fd is not None and fd.get("style"): size = STYLE_SIZE[TV[0]].get(fd.get("style")[17:], 17.0)
    rich = rich_of(r)
    if rich is not None: size = next(v for k, _, v in (rich.first("NSFont") or plain_font(b, 17)).fields if k == "NSSize")  # the smallest size is a part of the rich text's own font size
    if fit and scale is not None: least = math.floor(scale * size * 4 + 0.5) / 4 if any(k == "UIFontName" for k, _, _ in fnt.fields) else None
    elif fit and least is not None: scale = least / size
    lb = r.pick("lineBreakMode", BREAKS, 4); width = r.num("preferredMaxLayoutWidth", 0.0); shade = r.color("shadowColor")
    drop = (float(off.get("width")), float(off.get("height"))) if off is not None else (0.0, -1.0); align = r.pick("textAlignment", ALIGN, 0); said = []
    if rich is not None:  # the text's own font, colour and alignment
        text, nil, tc, par = rich.text, True, rich.lead("NSColor") or sys_color(b, "labelColor", 0.0), rich.first("NSParagraphStyle"); align = par[0] if par else 4
        fnt = rich.first("NSFont") or plain_font(b, 17)
        said = [f("UIAttributedText", "object", rich.archive("NSMutableAttributedString", (drop, shade) if shade is not None or len(rich.runs) > 1 else None, lb))]
    for a in ("lineBreakStrategy", "highlighted", "enablesDefaultVibrancy", "simulatedPlaceholder"): r.get(a)  # not archived
    return [f("UIText", "object", b.s(text)) if text is not None else f("UIText", "nil")] + r.flag("UIAdjustsFontForContentSizeCategory", "adjustsFontForContentSizeCategory") + \
        r.flag("UIShowsExpansionTextWhenTruncated", "showsExpansionTextWhenTruncated") + [f("UIFont", "object", fnt), f("UITextColor", "object", tc or sys_color(b, "labelColor", 0.0))] + \
        r.obj("UIHighlightedColor", hc) + r.obj("UIShadowColor", shade) + ([f("UIShadowOffset", "data", pt(*drop))] if any(drop) else []) + ([ival("UINumberOfLines", lines)] if lines != 1 else []) + \
        ([ival("UIBaselineAdjustment", base)] if base else []) + ([f("UIAdjustsFontSizeToFit", "false")] if fit else []) + ([fval("UIMinimumFontSize", least)] if fit and least is not None else []) + \
        ([ival("UILineBreakMode", lb)] if lb != 4 else []) + [ival("UITextAlignment", align)] + r.off("UIEnabled", "enabled") + said + \
        ([fval("UIMinimumScaleFactor", scale)] if fit and scale is not None else []) + r.flag("UIAdjustsLetterSpacingToFit", "adjustsLetterSpacingToFitWidth") + \
        ([fval("UIPreferredMaxLayoutWidth", width)] if width else []) + [f("UIDisableUpdateTextColorOnTraitCollectionChange", "true" if nil else "false")]


def control_part(r, pointer=False):
    """The keys that every control has after the view's. pointer: this class has pointer interaction without being asked."""
    v, h, tip = r.pick("contentVerticalAlignment", VERTICAL, 0), r.pick("contentHorizontalAlignment", HORIZONTAL, 0), r.get("toolTip")
    return r.flag("UIHighlighted", "highlighted") + r.flag("UISelected", "selected") + r.off_flag("UIDisabled", "enabled") + \
        ([f("UIContentVerticalAlignment", "int8", v), f("UIContentVerticalAlignment2", "int8", v)] if v else []) + ([f("UIContentHorizontalAlignment", "int8", h)] if h else []) + \
        (r.flag("UIPointerInteractionEnabled", "pointerInteraction", pointer) if not TV[0] and r.el.tag in ("button", "segmentedControl") else r.flag("", "pointerInteraction")[:0]) + r.flag("UIContextMenuIsPrimary", "showsMenuAsPrimaryAction") + ([f("UIToolTip", "object", r.b.s(tip))] if tip else [])


def doc_image(r, name="image", catalog="catalog"):
    """The image that an attribute names, or an <imageReference>. The attribute wins."""
    img, ref = r.get(name), r.child("imageReference", name)
    if catalog: r.get(catalog)
    if img: return image_obj(r.b, img, r.el.get(catalog) if catalog else None)
    if ref is None: return None
    q = Reader(r.b, ref); cat, how, scale = q.get("catalog"), q.pick("renderingMode", RENDERING, 0), q.pick("symbolScale", SYMBOL_SCALE, 0); value = q.num("variableValue"); shades = q.child("hierarchicalColors", None); q.child("hierarchicalColor", None)  # a single colour is not archived
    plain = cat != "system" or q.get("image") not in IMAGES or not scale and not how and value is None and shades is None  # a project image keeps neither
    o = image_obj(r.b, q.get("image"), cat) if plain else symbol(r.b, q.get("image")); q.done()
    if not plain:
        i = next(n for n, x in enumerate(o.fields) if x[0] == "UISymbolImageConfiguration")
        look = ([ival("UISymbolScale", scale)] if scale else []) + ([f("UIHierarchicalColors", "object", r.b.arr([color_obj(r.b, c) for c in shades], "NSArray")), f("UIDerivativeHierarchicalColors", "true"),
                f("UISpecifiedPrefersMulticolor", "false"), f("UIPrefersMulticolor", "true"), f("UISpecifiedPrefersMonochrome", "false"), f("UIPrefersMonochrome", "true")] if shades is not None else [])
        if look: o.fields[i] = f("UISymbolImageConfiguration", "object", O("UIImageSymbolConfiguration", *look))
        o.fields[i:i] = ([f("UIImageVariableValue", "double", value)] if value is not None else []) + ([f("UIRenderingMode", "int8", how)] if how else [])
    return o


RENDERING = {"template": 2, "original": 1, "hierarchical": 0, "palette": 0, "multicolor": 0, "default": 0, "automatic": 0}
SYMBOL_SCALE = {"unspecified": 0, "default": -1, "small": 1, "medium": 2, "large": 3}
SYMBOL_WEIGHT = {"default": 0, **{n: i for i, n in enumerate(("unspecified", "ultraLight", "thin", "light", "regular", "medium", "semibold", "bold", "heavy", "black"))}}


def symbol_config(r, key="preferredSymbolConfiguration"):
    """A preferred symbol configuration, or None for one that says nothing."""
    b, e = r.b, r.child("preferredSymbolConfiguration", key)
    if e is None: return None
    q = Reader(b, e); kind = q.pick("configurationType", {"pointSize": "size", "font": "font", "unspecified": None})
    scale, weight, size, style = q.pick("scale", SYMBOL_SCALE, 0), q.pick("weight", SYMBOL_WEIGHT, 0), q.num("pointSize"), None
    q.get("renderingMode")  # not archived
    if kind == "font":
        need(weight in (0, SYMBOL_WEIGHT["regular"]) and size is None, "a symbol configuration with a font and a size or weight was not measured")
        d = q.child("fontDescription", "fontDescription"); need(d is not None and d.get("name") is None, "a symbol configuration with a named font was not measured")
        style = d.get("style"); size = None if style else float(d.get("pointSize"))
        need(style in (None, "UICTFontTextStyleBody"), f"a symbol configuration with the text style {style} was not measured")
        weight = {"boldSystem": 7}.get(d.get("type"), SYMBOL_WEIGHT[d.get("weight", "regular")]) if not style else 5 if TV[0] else 4
    q.done()
    out = ([ival("UISymbolScale", scale)] if scale else []) + ([fval("UIPointSize", size)] if kind and size is not None else []) + ([f("UISymbolWeight", "int8", weight)] if weight else []) + \
        ([f("UITextStyle", "object", b.s(style))] if style else [])
    return O("UIImageSymbolConfiguration", *out) if out else None


def image_part(ctx, r):
    r.get("animating"); lit = r.yes("highlighted")
    for a in ("preferredImageDynamicRange", "highlightedCatalog", "preferredSymbolConfiguration"): r.get(a)  # not archived
    front, back = doc_image(r), doc_image(r, "highlightedImage", "highlightedImageCatalog")
    return r.obj("UIImage", front) + r.obj("UIHighlightedImage", back) + ([f("UIHighlighted", "double", 1.0)] if lit else []) + \
        r.flag("UIAdjustsImageWhenAncestorFocused", "adjustsImageWhenAncestorFocused") + \
        r.flag("UIAdjustsImageSizeForAccessibilityContentSizeCategory", "adjustsImageSizeForAccessibilityContentSizeCategory") + r.obj("UIPreferredSymbolConfiguration", symbol_config(r))


def stack_part(ctx, r):
    """The arranged subviews are the subviews. Standard spacing is archived as none. The arrangement is relative to the margins when the document has margins, whatever it says."""
    b, kids = r.b, [ctx.ids[k.get("id")] for k in ctx.kids(r.el) if installed(k.get("id"))]
    gap = r.num("spacing", 0.0) if r.pick("spacingType", {"custom": 0, "standard": 1}, 0) == 0 else r.num("spacing", 0.0) * 0
    yes = lambda k, v: f(k, "false" if v else "true"); r.yes("layoutMarginsRelativeArrangement")
    return ([f("UIStackViewArrangedSubviews", "object", b.arr(kids, "NSArray"))] if kids else []) + [
        f("UIStackViewAxis", "int8", r.pick("axis", {"horizontal": 0, "vertical": 1}, 0)),
        f("UIStackViewDistribution", "int8", r.pick("distribution", {n: i for i, n in enumerate(("fill", "fillEqually", "fillProportionally", "equalSpacing", "equalCentering"))}, 0)),
        f("UIStackViewAlignment", "int8", r.pick("alignment", {"fill": 0, "leading": 1, "top": 1, "firstBaseline": 2, "center": 3, "trailing": 4, "bottom": 4, "lastBaseline": 5}, 0)),
        f("UIStackViewSpacing", "double", gap), yes("UIStackViewBaselineRelative", r.yes("baselineRelativeArrangement")),
        yes("UIStackViewLayoutMarginsRelative", any(r.el.find(f"*[@key='{k}']") is not None for k in ("layoutMargins", "directionalLayoutMargins")))]


BUTTON_KIND = {"custom": 0, "system": 1, "roundedRect": 1, "detailDisclosure": 2, "infoLight": 3, "infoDark": 4, "contactAdd": 5, "plain": 6, "close": 7}
STATE = {"normal": 0, "highlighted": 1, "disabled": 2, "selected": 4, "focused": 8}
BREAKS = {"wordWrap": 0, "characterWrap": 1, "clip": 2, "headTruncation": 3, "tailTruncation": 4, "middleTruncation": 5}


def button_content(b, e):
    """The title, images and colours of one state, or None when it has none."""
    q = Reader(b, e); text = text_of(q, "title"); rich = q.child("attributedString", "attributedTitle")
    front, back = doc_image(q), doc_image(q, "backgroundImage", "catalog")
    out = ([f("UITitle", "object", b.s(text))] if text is not None else []) + ([f("UIAttributedTitle", "object", rich_text(b, rich))] if rich is not None else []) + q.obj("UIImage", front) + \
        q.obj("UIImageSymbolConfiguration", symbol_config(q)) + q.obj("UIBackgroundImage", back) + q.obj("UITitleColor", q.color("titleColor")) + q.obj("UIShadowColor", q.color("titleShadowColor"))
    q.done()
    return O("UIButtonContent", *out) if out else None


def plain_content(b, normal, conf):
    """The normal state of a configured button for a system before iOS 15."""
    q = Reader(b, conf); text, rich = text_of(q, "title"), q.child("attributedString", "attributedTitle"); have = {k: (k, t, v) for k, t, v in (normal.fields if normal is not None else [])}
    for k, v in (("UITitle", b.s(text) if text is not None else None), ("UIAttributedTitle", rich_text(b, rich) if rich is not None else None), ("UIImage", doc_image(q)),
                 ("UIImageSymbolConfiguration", symbol_config(q, "preferredSymbolConfigurationForImage")), ("UITitleColor", q.color("baseForegroundColor"))):
        if v is not None: have[k] = f(k, "object", v)
    return O("UIButtonContent", *[have[k] for k in ("UITitle", "UIAttributedTitle", "UIImage", "UIImageSymbolConfiguration", "UIBackgroundImage", "UITitleColor", "UIShadowColor") if k in have])


def button_part(ctx, r):
    b, el = r.b, r.el
    kind = r.pick("buttonType", BUTTON_KIND, 0); icon = kind in (2, 3, 4, 5, 7); states = {}; r.get("hasAttributedTitle")
    for e in el.findall("state"):
        r.kids.add(("state", e.get("key"))); need(e.get("key") in STATE and STATE[e.get("key")] not in states, f"unsupported button state {e.get('key')}")
        c = button_content(b, e)
        if c is not None: states[STATE[e.get("key")]] = c
    conf = r.child("buttonConfiguration", "configuration"); made = button_config27(ctx, r, conf) if conf is not None else None; lb = r.pick("lineBreakMode", BREAKS, 5)
    fnt = r.child("fontDescription", "fontDescription"); fnt = font(b, el) if fnt is not None else tv_font(b, 29.0) if TV[0] else system_font(b, 15 if kind == 1 else 18)
    shadow = r.child("size", "titleShadowOffset"); role = r.pick("role", {"normal": 0, "primary": 1, "cancel": 2, "destructive": 3}, 0)
    edge = lambda key, name: [f(key, "data", v) for v in [insets(r, name)] if v]
    plain = conf is not None and older_than(15)  # a system without button configurations shows the states: the normal one says what the configuration does
    if plain: states[0] = plain_content(b, states.get(0), conf)
    shown = [f("UIButtonStatefulContent", "object", b.arr([x for n in sorted(states) for x in (b.num(n), states[n])], "NSMutableDictionary"))] if states and not icon and kind != 6 and (conf is None or plain) else []
    spring = r.flag("UISpringLoaded", "springLoaded")
    return control_part(r) + shown + ([ival("UILineBreakMode", lb)] if lb != 5 else []) + r.flag("UIReversesTitleShadowWhenHighlighted", "reversesTitleShadowWhenHighlighted") + \
        r.flag("UIShowsTouchWhenHighlighted", "showsTouchWhenHighlighted") + r.flag("UIAdjustsImageWhenHighlighted", "adjustsImageWhenHighlighted", True) + \
        r.flag("UIAdjustsImageWhenDisabled", "adjustsImageWhenDisabled", True) + ([f("UIButtonType", "int8", kind)] if kind else []) + \
        r.flag("UIAdjustsImageSizeForAccessibilityContentSizeCategory", "adjustsImageSizeForAccessibilityContentSizeCategory") + ([] if icon or made is not None else [f("UIFont", "object", fnt)]) + \
        ([f("UIButtonRole", "int8", role)] if role else []) + edge("UIContentEdgeInsets", "contentEdgeInsets") + edge("UITitleEdgeInsets", "titleEdgeInsets") + \
        ([f("UITitleShadowOffset", "data", pt(float(shadow.get("width")), float(shadow.get("height"))))] if shadow is not None else []) + (edge("UIImageEdgeInsets", "imageEdgeInsets") or ([f("UIImageEdgeInsets", "data", pt(0, 0, 0, float(conf.get("imagePadding", 0)) or 2 ** -1022))] if plain else [])) + \
        ([] if TV[0] else spring) + r.flag("UIButtonChangesSelectionAsPrimaryAction", "changesSelectionAsPrimaryAction") + \
        [f("UIButtonConfiguration", "object", made) if made is not None else f("UIButtonConfiguration", "nil")]


CONFIG_STYLE = {"plain": 0, "borderless": 0, "gray": 1, "tinted": 2, "filled": 3}
GLASS = ("glass", "clearGlass", "prominentGlass", "prominentClearGlass")  # ibtool 27.0 does not know these: the button has no configuration


def nameless(c, alpha=None):
    """A colour object of its own with the components of c: no system colour name, and maybe another alpha."""
    v = {x[0]: x[2] for x in c.fields}; num = lambda k: v.get(k + "-Double", v.get(k)); a = num("UIAlpha") if alpha is None else alpha; keys = ("UIWhite",) if "UIWhite" in v else ("UIRed", "UIGreen", "UIBlue")
    one, own = Builder(), [num(k) for k in keys]
    return sys_color(one, None, own[0], a) if len(own) == 1 else rgb_color(one, None, *own, a)


def customise(back, name, *value):
    """Give a UIBackgroundConfiguration a value of the document's own; its flag then says so."""
    for i, x in enumerate(back.fields):
        if value and x[0] == name: back.fields[i] = f(name, *value)
        if x[0] == "hasCustomized-" + name: back.fields[i] = f(x[0], "false")


def own_background(b, e, back):
    q = Reader(b, e); radius, width, out = q.num("cornerRadius"), q.num("strokeWidth"), q.num("strokeOutset")
    for name, kind, v in (("cornerRadius", "double", radius), ("strokeWidth", "double", width), ("strokeOutset", "double", out), ("backgroundColor", "object", q.color("backgroundColor")),
                          ("strokeColor", "object", q.color("strokeColor")), ("image", "object", doc_image(q)), ("imageContentMode", "int8", q.pick("imageContentMode", MODES))):
        if v is not None: customise(back, name, kind, v)
    q.done()


def button_config27(ctx, r, e):
    """A <buttonConfiguration>. The background holds what the style, size and corner style resolve to."""
    b, q = r.b, Reader(r.b, e)
    if e.get("style") is None or e.get("style") in GLASS: return None
    style, size, corner = q.pick("style", CONFIG_STYLE), q.pick("buttonSize", {"medium": 0, "small": 1, "mini": 2, "large": 3}, 0), q.pick("cornerStyle", {"dynamic": 0, "fixed": -1, "small": 1, "medium": 2, "large": 3, "capsule": 4}, 0)
    q.child("directionalEdgeInsets", "contentInsets")  # not archived
    base, front, own = q.color("baseBackgroundColor"), q.color("baseForegroundColor"), r.color("tintColor")
    if own is not None and style == 0 and any(k == "UISystemColorName" and getattr(v, "fields", None) and v.fields[0][2] == b"clearColor" for k, _, v in own.fields): fill = own
    elif own is not None: fill = nameless(own, 0.18)  # with every style, also next to a base colour (60 buttons)
    elif base is not None: fill = nameless(base)
    elif style == 0: fill = sys_color(b, "clearColor", 0.0, 0.0)
    elif TV[0]: fill = sys_color(b, "whiteColor", 1.0) if style == 3 else nameless(sys_color(b, None, 1.0, 0.16 if style == 1 else 0.18))
    else: fill = nameless(rgb_color(b, None, *((120 / 255, 120 / 255, 128 / 255, 0.16) if style == 1 else (0.0, 136 / 255, 1.0, 0.18 if style == 2 else 1.0))))
    radius = 33.0 if TV[0] else {0: 17.0, 1: 14.0, 2: 14.0, 3: 25.0}[size] * (0.35 if corner and size in (0, 3) else 1)
    back = background_config(b, fill, radius, 1.0, False, 0, 0); bg = q.child("backgroundConfiguration", "background")
    if TV[0]: customise(back, "cornerRadius")
    if bg is not None: own_background(b, bg, back)
    def words(name, key, fd):
        text, rich = text_of(q, name), q.child("attributedString", key); d = q.child("fontDescription", fd)
        if rich is not None and BASE[0]: return O("NSAttributedString", f("NSString", "object", b.s(Rich(b, rich).text)), f("NSAttributes", "object", attributes(b, {})))  # neither fonts nor colours
        if rich is not None: return rich_text(b, rich)
        s = b.s(text or "")
        return O("NSAttributedString", f("NSString", "object", s), *([f("NSAttributes", "object", attributes(b, {"NSFont": font_of(b, d)} if d is not None else {}))] if text else []))
    img, sym = doc_image(q), symbol_config(q, "preferredSymbolConfigurationForImage"); nil = lambda k, o: f(k, "nil") if o is None else f(k, "object", o); P = "UIButtonConfiguration"
    title, sub = words("title", "attributedTitle", "titleFontDescription"), words("subtitle", "attributedSubtitle", "subtitleFontDescription")
    out = O(P, f(P + "ButtonStyle", "int8", style), f(P + "Background", "object", back), ival(P + "CornerStyle", corner), f(P + "ButtonSize", "int8", size),
            f(P + "MacIdiomStyle", "int8", q.pick("macIdiomStyle", {"automatic": 0, "bordered": 1, "borderless": 2, "borderlessTinted": 3}, 0)), nil(P + "BaseBackgroundColor", base),
            nil(P + "BaseForegroundColor", front), nil(P + "Image", img), nil(P + "PreferredSymbolConfigurationForImage", sym), f(P + "SymbolContentTransition", "nil"),
            f(P + "ShowsActivityIndicator", "false" if q.yes("showsActivityIndicator") else "true"), f(P + "Title", "object", title), f(P + "Subtitle", "object", sub),
            f(P + "ImagePlacement", "int8", q.pick("imagePlacement", {"top": 1, "leading": 2, "bottom": 4, "trailing": 8, "all": 15}, 2)), fval(P + "ImagePadding", q.num("imagePadding", 12.0 if TV[0] else 0.0)),
            fval(P + "TitlePadding", q.num("titlePadding", 1.0)), f(P + "TitleAlignment", "int8", q.pick("titleAlignment", {"automatic": 0, "leading": 1, "center": 2, "trailing": 3}, 0)))
    q.done()
    return out


# ---- attributed text ----------------------------------------------------------------------------------------------------------------------
META_FONT = {"system": ("system", 13), "systemBold": ("boldSystem", None), "message": ("system", None), "smallSystem": ("system", 11), "cellTitle": ("system", 12)}  # with the size of one without
WRAP = {"wordWrapping": 0, "charWrapping": 1, "clipping": 2, "truncatingHead": 3, "truncatingTail": 4, "truncatingMiddle": 5}
MAC_ALIGN = {0: 0, 1: 2, 2: 1, 3: 3, 4: 4}  # a paragraph style keeps AppKit's numbers: centre is 2, right is 1
PARAGRAPH = (("lineSpacing", "NSLineSpacing"), ("paragraphSpacing", "NSParagraphSpacing"), ("headIndent", "NSHeadIndent"), ("firstLineHeadIndent", "NSFirstLineHeadIndent"), ("tailIndent", "NSTailIndent"),
             ("minimumLineHeight", "NSMinLineHeight"), ("maximumLineHeight", "NSMaxLineHeight"), ("lineHeightMultiple", "NSLineHeightMultiple"), ("paragraphSpacingBefore", "NSParagraphSpacingBefore"),
             ("hyphenationFactor", "NSHyphenationFactor"))


ALIKE = {}  # {the attributes of a run by value: the marks of their dictionary, shadow and paragraph style}, per document


def value_of(o):
    """An object by value."""
    return (o.cls, tuple((k, t, value_of(v) if t == "object" else v) for k, t, v in o.fields)) if isinstance(o, O) else o


def attributes(b, v, marks=None):
    """The dictionary of text attributes. Equal attributes are one dictionary in the whole document, with the shadow and the paragraph style of the run that had them first.
    marks: the shadow and the paragraph style that belong to this string; else all shadows are one object (a text field's), and a run has a paragraph style of its own."""
    if not v: return b.empty("NSDictionary")
    by = lambda skip=None: tuple((k, value_of(v[k])) for k in sorted(v) if k != skip)
    if not marks: marks = {"NSShadow": "field", "NSParagraphStyle": ALIKE.setdefault(by("NSShadow"), (object(), {"NSParagraphStyle": object()}))[1]["NSParagraphStyle"]}
    whole, parts = ALIKE.setdefault(by(), (object(), marks)); made = b.__dict__.setdefault("alike", {}); parts = {**marks, **parts}
    if whole not in made: made[whole] = b.arr([x for k in sorted(v) for x in (b.s(k), made.setdefault(parts[k], v[k]) if k in parts else v[k])], "NSDictionary")
    return made[whole]


class Rich:
    """An <attributedString>: its runs as (text, {attribute: value}), with equal neighbours joined. A paragraph style is a tuple until it is archived."""

    def __init__(self, b, e):
        self.b, self.runs = b, []
        for fr in e.findall("fragment"):
            st = fr.find("*[@key='content']"); text = fr.get("content") if st is None else st.text or ""
            at = {a.get("key"): v for a in fr.findall("attributes/*") for v in [self.value(a)] if v is not None}
            if not text: continue
            if self.runs and self.same(self.runs[-1][1], at): self.runs[-1] = (self.runs[-1][0] + text, at)
            else: self.runs.append((text, at))
        self.text = "".join(t for t, _ in self.runs)

    @staticmethod
    def same(x, y):
        return x.keys() == y.keys() and all(x[k] is y[k] or isinstance(x[k], tuple) and x[k] == y[k] for k in x)

    def value(self, a):
        b, k = self.b, a.get("key")
        if a.tag == "color" and k in ("NSColor", "NSBackgroundColor", "NSStrokeColor"): return color_obj(b, a, exact=True)
        if a.tag == "font" and k == "NSFont":
            size = a.get("size")
            if a.get("metaFont"):
                need(a.get("metaFont") in META_FONT and (size or META_FONT[a.get("metaFont")][1]), f"unsupported font {a.attrib} in attributed text")
                kind, least = META_FONT[a.get("metaFont")]; at = {"type": kind, "pointSize": size or str(least)}
            else: at = {"type": "system", "pointSize": size} if a.get("name", "").startswith(".") else {"name": a.get("name"), "family": "", "pointSize": size}
            return font_of(b, ET.Element("fontDescription", at))
        if a.tag == "paragraphStyle" and k == "NSParagraphStyle":
            for n in a.attrib: need(n in ("key", "alignment", "lineBreakMode", "baseWritingDirection", "defaultTabInterval", "tighteningFactorForTruncation", "allowsDefaultTighteningForTruncation") or n in dict(PARAGRAPH), f"unsupported paragraph attribute {n}")
            need(all(x.tag == "tabStops" for x in a), "unsupported paragraph style")  # tab stops are not archived
            need(a.get("alignment", "natural") in ALIGN and a.get("lineBreakMode", "wordWrapping") in WRAP, f"unsupported paragraph style {a.attrib}")
            return (ALIGN[a.get("alignment", "natural")], WRAP[a.get("lineBreakMode", "wordWrapping")], a.get("baseWritingDirection", "natural") != "natural",
                    tuple((key, float(a.get(n))) for n, key in PARAGRAPH if float(a.get(n, 0))))
        if a.tag in ("integer", "real") and k in ("NSKern", "NSLigature", "NSUnderline", "NSStrikethrough", "NSBaselineOffset", "NSStrokeWidth"):
            return b.num(int(a.get("value")) if a.tag == "integer" else float(a.get("value")))
        if a.tag == "url" and k == "NSLink" or a.tag == "font" and k == "NSOriginalFont": return None  # ibtool drops them
        raise ValueError(f"unsupported attribute {k} in attributed text")

    def first(self, key):
        """The value of the first run that has one."""
        return next((at[key] for _, at in self.runs if key in at), None)

    def lead(self, key):
        """The first run's own value."""
        return self.runs[0][1].get(key) if self.runs else None

    @staticmethod
    def paragraph(v, cls="NSParagraphStyle", wrap=None):
        align, mode, way, rest = v; mode = mode if wrap is None else wrap
        return O(cls, *([f("NSAlignment", "int8", MAC_ALIGN[align])] if align else []), *([f("NSLineBreakMode", "int8", mode)] if mode else []), *[f(k, "double", x) for k, x in rest], f("NSTabStops", "nil"),
                 *([f("NSWritingDirection", "float", 1.0)] if way else []), *([f("NSLineBreakStrategy", "int32", 65535)] if wrap is not None else []))

    def archive(self, cls="NSAttributedString", shadow=None, wrap=None):
        """The archived string. shadow: what every run gets. wrap: a label's line break mode; a label gives all runs the first paragraph style, and that mode."""
        b, runs = self.b, []; par = self.first("NSParagraphStyle") if wrap is not None else None
        for text, at in self.runs:
            at = {**at, **({"NSParagraphStyle": par} if par else {})}
            if runs and self.same(runs[-1][1], at): runs[-1] = (runs[-1][0] + text, at)
            else: runs.append((text, at))

        marks = {"NSShadow": object(), "NSParagraphStyle": object()} if wrap is not None else {}  # a label has one shadow and one paragraph style for all runs

        def table(at):
            v = {k: x if not isinstance(x, tuple) else self.paragraph(x, "NSMutableParagraphStyle" if wrap is not None else "NSParagraphStyle", wrap) for k, x in at.items()}
            return attributes(b, {**v, **({"NSShadow": text_shadow(*shadow)} if shadow is not None else {})}, marks)
        s = b.s(self.text) if cls == "NSAttributedString" else O("NSMutableString", f("NS.bytes", "data", self.text.encode()))
        if not runs: return O(cls, f("NSString", "object", s))
        kinds, info = [], b""
        for text, at in runs:
            n = next((i for i, k in enumerate(kinds) if self.same(k, at)), None)
            if n is None: n = len(kinds); kinds.append(at)
            info += varint(len(text.encode("utf-16-le")) // 2) + varint(n)
        if len(runs) == 1: return O(cls, f("NSString", "object", s), f("NSAttributes", "object", table(runs[0][1])))
        return O(cls, f("NSString", "object", s), f("NSAttributes", "object", b.arr([table(k) for k in kinds])), f("NSAttributeInfo", "object", O("NSMutableData", f("NS.bytes", "data", info))))


def varint(n):
    out = b""
    while n > 127: out += bytes([n & 127 | 128]); n >>= 7
    return out + bytes([n])


def text_shadow(size=(0.0, -1.0), colour=None):
    return O("NSShadow", *([f("NSShadowHoriz", "double", size[0])] if size[0] else []), *([f("NSShadowVert", "double", -size[1])] if size[1] else []),
             f("NSShadowColor", "object", colour) if colour is not None else f("NSShadowColor", "nil"))


def rich_text(b, e):
    """An attributed string. One that is archived twice (the title of a configured button, for the systems before iOS 15) shares its parts."""
    done = b.__dict__.setdefault("rich", {})
    if e not in done: done[e] = o = Rich(b, e).archive(); return o
    return O(done[e].cls, *done[e].fields)


def rich_of(r, text="attributedText"):
    """The attributed text that an element uses, or None."""
    use = r.yes("usesAttributedText"); e = r.child("attributedString", text)
    if not use: return None
    return Rich(r.b, e if e is not None else ET.Element("attributedString"))


def segmented_fields(ctx, r):
    """Segments are views of their own: all but the selected one in order, then the selected one."""
    b, segs, objs = r.b, r.child("segments"), []
    chosen = int(r.get("selectedSegmentIndex", -1)); els = list(segs) if segs is not None else []
    for n, e in enumerate(els):
        q = Reader(b, e); title, img, off, width = q.get("title"), doc_image(q), q.child("size", "contentOffset"), q.num("width", 0.0)
        info = img if img is not None else b.s(title or ""); place = 3 if n == 1 else 1  # the numbers of the first three segments of any control
        objs.append(O("UISegment", f("UIBounds", "data", pt(0, 0, 0, 32)), f("UICenter", "data", pt(0, 16)), f("UIDeepDrawRect", "false"),
                      *([] if q.yes("enabled", True) else [f("UIUserInteractionDisabled", "false")]), f("UIAutoresizeSubviews", "false"), *large_content(Reader(b, ET.Element("x"))),
                      f("UISegmentInfo", "object", info), *([fval("UISegmentWidth", width)] if width else []),
                      *([f("UISegmentContentOffset", "data", pt(float(off.get("width")), float(off.get("height"))))] if off is not None else []),
                      f("UISegmentStyle", "int8", 5), *([f("UISegmentPosition", "int8", place)] if n else [])))
        q.done()
    front = [o for n, o in enumerate(objs) if n != chosen] + [o for n, o in enumerate(objs) if n == chosen]
    r.pick("segmentControlStyle", dict.fromkeys(("plain", "bordered", "bar", "bezeled")))  # not archived
    return ([f("UISubviews", "object", b.arr(front))] if front else []), control_part(r, not TV[0]) + r.flag("UIMomentary", "momentary") + [f("UISegments", "object", b.arr(objs))] + \
        r.flag("UIUseProportionalWidthSegments", "apportionsSegmentWidthsByContent") + [ival("UISelectedSegmentIndex", chosen)] + (r.flag("UISpringLoaded", "springLoaded") if not TV[0] else r.flag("", "springLoaded")[:0]) + \
        r.obj("UISegmentedControlSelectedSegmentTintColor", r.color("selectedSegmentTintColor"))


def slider_part(ctx, r):
    value, low, high = r.num("value", 0.0), r.num("minValue", 0.0), r.num("maxValue", 1.0)
    r.get("behavioralStyle"); r.get("sliderStyle")  # neither is archived
    return control_part(r) + [fval(k, v) for k, v, d in (("UIValue", value, 0), ("UIMinValue", low, 0), ("UIMaxValue", high, 1)) if v != d] + r.off("UIContinuous", "continuous") + \
        r.obj("UIMinimumValueImage", doc_image(r, "minimumValueImage", "minimumValueImageCatalog")) + r.obj("UIMaximumValueImage", doc_image(r, "maximumValueImage", "maximumValueImageCatalog")) + \
        r.obj("UIMinimumTintColor", r.color("minimumTrackTintColor")) + r.obj("UIMaximumTintColor", r.color("maximumTrackTintColor")) + r.obj("UIThumbTintColor", r.color("thumbTintColor")) + \
        ([f("UIBehavioralStyle", "int8", 0)] if not TV[0] else [])


def switch_part(ctx, r):
    """A switch sets its own size, so its frame is also a runtime attribute."""
    style, title = r.pick("preferredStyle", {"automatic": 0, "checkbox": 1, "sliding": 2}, 0), r.get("title")
    r.get("onImage"); r.get("offImage")  # not archived
    rc = r.child("rect", "frame"); need(rc is not None or not OLD[0] and r.el.get("id") not in BARE, "a switch without a frame in an old document was not measured")
    if rc is None or not any(float(rc.get(k)) for k in ("x", "y", "width", "height")): rc = {"x": 0, "y": 0, "width": 1000, "height": 1000}
    ctx.pairs.append((ctx.ids[r.el.get("id")], ns_value(r.b, "rect", *(float(rc.get(k)) for k in ("x", "y", "width", "height"))), "frame"))
    return control_part(r) + ([f("UISwitchEnabled", "false")] if r.yes("enabled", True) else []) + r.flag("UISwitchOn", "on") + r.obj("UISwitchOnTintColor", r.color("onTintColor")) + \
        r.obj("UISwitchTintColor", r.color("tintColor")) + r.obj("UISwitchThumbTintColor", r.color("thumbTintColor")) + ([f("UISwitchStyle", "int8", style)] if style else []) + \
        ([f("UISwitchTitle", "object", r.b.s(title))] if title is not None else [])


def activity_part(ctx, r):
    b = r.b
    new, old, quiet = r.pick("style", {"whiteLarge": (0, 0, False), "white": (1, 1, False), "gray": (2, 2, False), "medium": (100, 1, True), "large": (101, 0, True)}, (0, 0, False))
    if TV[0]: need(r.el.get("style") in (None, "medium", "large"), "a tvOS activity indicator was measured with the styles medium and large"); new, quiet = 19 if r.el.get("style") == "medium" else 20, False; old = new
    own = r.color("color"); tint_ = own or (sys_named(b, "secondaryLabelColor") if quiet else None)
    return [f("UIActivityIndicatorViewStyle-Modern", "int8", new), f("UIActivityIndicatorViewStyle", "int8", old)] + ([] if r.yes("hidesWhenStopped") else [f("UIHidesWhenStopped", "true")]) + \
        r.flag("UIAnimating", "animating") + [f("UIColor", "object", own) if own else f("UIColor", "nil")] + r.obj("UITintColor", tint_) + \
        ([f("UIDisableUpdateColorOnTraitCollectionChange", "false")] if own else [])


def sys_named(b, name):
    """A system colour that no <color> element of the document names."""
    return color_obj(b, ET.Element("color", {"systemColor": name}))


def progress_part(ctx, r):
    v = r.num("progress", 0.0)
    return ([fval("UIProgress", v)] if v else []) + r.obj("UIProgressProgressImage", doc_image(r, "progressImage", None)) + r.obj("UIProgressProgressTintColor", r.color("progressTintColor")) + \
        ([f("UIProgressViewStyle", "int8", 1)] if r.pick("progressViewStyle", {"default": 0, "bar": 1}, 0) else []) + r.obj("UIProgressTrackImage", doc_image(r, "trackImage", None)) + \
        r.obj("UIProgressTrackTintColor", r.color("trackTintColor"))


def page_part(ctx, r):
    n = r.get("numberOfPages")
    for a in ("backgroundStyle", "direction", "allowsContinuousInteraction", "preferredIndicatorImage", "preferredCurrentPageIndicatorImage"): r.get(a)  # not archived
    return control_part(r) + ([ival("UINumberOfPages", int(n))] if n else []) + [ival("UICurrentPage", int(r.get("currentPage", 0)))] + r.flag("UIHideForSinglePage", "hidesForSinglePage") + \
        r.flag("UIDefersCurrentPageDisplay", "defersCurrentPageDisplay") + r.obj("UICurrentPageIndicatorTintColor", r.color("currentPageIndicatorTintColor")) + \
        r.obj("UIPageIndicatorTintColor", r.color("pageIndicatorTintColor"))


def stepper_part(ctx, r):
    vs = (("UIValue", r.num("value", 0.0), 0), ("UIMinimumValue", r.num("minimumValue", 0.0), 0), ("UIMaximumValue", r.num("maximumValue", 0.0), 100), ("UIStepValue", r.num("stepValue", 1.0), 1))
    return control_part(r) + [f(k, "double", v) for k, v, d in vs if v != d] + r.off("UIContinuous", "continuous") + r.off("UIAutorepeat", "autorepeat") + r.flag("UIWraps", "wraps")


# ---- text and scrolling -------------------------------------------------------------------------------------------------------------------
KEYBOARD = {"default": 0, **{n: i + 1 for i, n in enumerate(("alphabet", "numbersAndPunctuation", "URL", "numberPad", "phonePad", "namePhonePad", "emailAddress", "decimalPad", "twitter", "webSearch",
                                                             "ASCIICapableNumberPad"))}}
RETURN_KEY = {"default": 0, **{n: i + 1 for i, n in enumerate(("go", "google", "join", "next", "route", "search", "send", "yahoo", "done", "emergencyCall", "continue"))}}
CAPITALS = {"none": 0, "words": 1, "sentences": 2, "allCharacters": 3}
THREE = {"default": 0, "no": 1, "yes": 2}


def input_traits(r, view=False):
    """The keys of <textInputTraits>. A text view capitalises sentences by itself, a field nothing; secure entry turns corrections and predictions off."""
    e = r.child("textInputTraits", "textInputTraits")
    q = Reader(r.b, e if e is not None else ET.Element("textInputTraits")); secure = q.yes("secureTextEntry")
    caps, fix = q.pick("autocapitalizationType", CAPITALS, 0), q.pick("autocorrectionType", THREE, 0)
    if secure: need(fix < 2, "secure entry with automatic correction was not measured"); fix = 1
    if secure and view: caps = 0
    look, keys = q.pick("keyboardAppearance", {"default": 0, "alert": 1, "dark": 1, "light": 2}, 0), q.pick("keyboardType", KEYBOARD, 0)
    pair = [ival(k, v) for k, v in ((("UIKeyboardType", keys), ("UIKeyboardAppearance", look)) if view else (("UIKeyboardAppearance", look), ("UIKeyboardType", keys))) if v]
    small = lambda key, name: [ival(key, v) for v in [q.pick(name, THREE, 0)] if v]
    kind = q.get("textContentType")
    for a in ("passwordRules", "inlinePredictionType", "writingToolsBehavior"): q.get(a)  # not archived
    out = ([ival("UIAutocapitalizationType", caps)] if caps != (2 if view else 0) else []) + ([ival("UIAutocorrectionType", fix)] if fix else []) + small("UISpellCheckingType", "spellCheckingType") + pair + \
        [ival("UIReturnKeyType", v) for v in [q.pick("returnKeyType", RETURN_KEY, 0)] if v] + q.flag("UIEnablesReturnKeyAutomatically", "enablesReturnKeyAutomatically") + \
        ([f("UISecureTextEntry", "false")] if secure else []) + ([f("UITextContentType", "object", r.b.s(kind))] if kind else []) + small("UITextSmartInsertDeleteType", "smartInsertDeleteType") + \
        small("UITextSmartQuotesType", "smartQuotesType") + small("UITextSmartDashesType", "smartDashesType") + ([f("UITextInlinePredictionType", "int8", 1)] if secure else [])
    q.done()
    return out, secure


def text_of(r, name="text"):
    """A text attribute, or the <string> or <mutableString> that stands for one with line breaks."""
    for tag in ("string", "mutableString"):
        st = r.child(tag, name)
        if st is not None: return st.text or ""
    return r.get(name)


def field_part(ctx, r):
    b = r.b
    r.child("attributedString", "attributedPlaceholder")  # not archived
    own = rich_of(r)
    text, hint, rich = text_of(r), r.get("placeholder"), r.yes("allowsEditingTextAttributes"); r.nil("textColor")
    border, least, clear = r.pick("borderStyle", {"none": 0, "line": 1, "bezel": 2, "roundedRect": 3}, 0), r.num("minimumFontSize"), r.pick("clearButtonMode", {"never": 0, "whileEditing": 1, "unlessEditing": 2, "always": 3}, 0)
    fd, tc = r.child("fontDescription", "fontDescription"), old_text_color(b, r.color("textColor"))[0]
    fnt = font(b, r.el) if fd is not None else system_font(b, 12)
    align, back = r.pick("textAlignment", ALIGN, 0), doc_image(r, "background", None); tc = tc or sys_named(b, "labelColor"); said = [f("UIText", "object", b.s(text))] if text else []
    if rich: fnt, tc, align, said = None, None, 0, []
    if own is not None:  # a field gives each run the shadow
        need(not rich and (not own.runs or own.lead("NSFont") is own.first("NSFont")), "a text field whose first run has no font was not measured")
        fnt, tc, par = own.first("NSFont"), own.first("NSColor"), own.first("NSParagraphStyle"); align = par[0] if par else 0
        said = [f("UIAttributedText", "object", own.archive(shadow=())), f("UIText", "object", O("NSMutableString", f("NS.bytes", "data", own.text.encode())))]
    return control_part(r) + r.flag("UIAdjustsFontForContentSizeCategory", "adjustsFontForContentSizeCategory") + r.obj("UIFont", fnt) + \
        ([f("UIPlaceholder", "object", b.s(hint))] if hint is not None else []) + [f("UITextAlignment", "int8", align)] + said + r.obj("UITextColor", tc) + \
        r.obj("UITextFieldBackground", back) + r.obj("UITextFieldDisabledBackground", doc_image(r, "disabledBackground", None)) + ([f("UIBorderStyle", "int8", border)] if border else []) + \
        r.flag("UIClearsOnBeginEditing", "clearsOnBeginEditing") + r.flag("UIAdjustsFontSizeToFit", "adjustsFontSizeToFit", True) + ([f("UIAllowsEditingTextAttributes", "false")] if rich else []) + \
        ([fval("UIMinimumFontSize", least)] if least is not None else []) + ([f("UIClearButtonMode", "int8", clear)] if clear else []) + [f("UIClearButtonOffset", "data", pt(3, 1))] + \
        input_traits(r)[0] + [f("UIDisableTextColorUpdateOnTraitCollectionChange", "false" if own is None else "true")] + ([f("UIRoundedRectBackgroundCornerRadius", "double", 0.0)] if not TV[0] and (border == 3 or back) else [])


def insets(r, key):
    e = r.child("inset", key)
    return None if e is None else pt(*(float(e.get(k)) for k in ("minY", "minX", "maxY", "maxX")))


def scroll_part(r, middle=()):
    """The keys of a scroll view. middle: what a table view adds after the bounces."""
    si = insets(r, "scrollIndicatorInsets"); low, high = r.num("minimumZoomScale", 1.0), r.num("maximumZoomScale", 1.0)
    style = r.pick("indicatorStyle", {"default": 0, "black": 1, "white": 2}, 0)
    away = r.pick("keyboardDismissMode", {"none": 0, "onDrag": 1, "interactive": 2, "onDragWithAccessory": 0, "interactiveWithAccessory": 0}, 0)  # ibtool does not know the last two
    for k in ("contentInset", "verticalScrollIndicatorInsets", "horizontalScrollIndicatorInsets"): r.child("inset", k)  # not archived, like the next ones
    r.child("size", "contentSize"); r.child("point", "contentOffset"); r.get("automaticallyAdjustsScrollIndicatorInsets"); r.get("scrollsToTop")
    return ([f("UIScrollIndicatorInsets", "data", si)] if si else []) + [f("UIScrollViewIndicatorInsetAdjustmentBehavior", "int8", 1)] + ([f("UIIndicatorStyle", "int8", style)] if style else []) + \
        r.off("UIBounceEnabled", "bounces") + r.off("UIShowsHorizontalScrollIndicator", "showsHorizontalScrollIndicator") + r.off("UIShowsVerticalScrollIndicator", "showsVerticalScrollIndicator") + \
        r.off_flag("UIScrollDisabled", "scrollEnabled") + r.off("UIDelaysContentTouches", "delaysContentTouches") + r.off("UICanCancelContentTouches", "canCancelContentTouches") + \
        r.flag("UIPagingEnabled", "pagingEnabled") + r.flag("UIBouncesZoom", "bouncesZoom", True) + r.flag("UIAlwaysBounceVertical", "alwaysBounceVertical") + \
        r.flag("UIAlwaysBounceHorizontal", "alwaysBounceHorizontal") + r.flag("UIDirectionalLockEnabled", "directionalLockEnabled") + ([fval("UIMinimumZoomScale", low)] if low != 1 else []) + \
        ([fval("UIMaximumZoomScale", high)] if high != 1 else []) + ([f("UIKeyboardDismissMode", "int8", away)] if away else []) + list(middle) + \
        [f("UIScrollViewContentInsetAdjustmentBehavior", "int8", r.pick("contentInsetAdjustmentBehavior", {"automatic": 0, "scrollableAxes": 1, "never": 2, "always": 3}, 0))]


DETECT = {n: 1 << i for i, n in enumerate(("phoneNumber", "link", "address", "calendarEvent", "shipmentTrackingNumber", "flightNumber", "lookupSuggestion"))}


def long_text(b, text):
    """The text of a text view: over 512 characters it is a mutable string of its own at every use (512 of ASCII or not are still a shared string, 513 are not)."""
    return O("NSMutableString", f("NS.bytes", "data", text.encode())) if len(text) > 512 and not isinstance(text, Local) else b.s(text)


def text_view_part(ctx, r):
    b = r.b
    own = rich_of(r); rough = own is None and r.el.find("attributedString[@key='attributedText']") is not None
    text, rich, align = text_of(r), r.yes("allowsEditingTextAttributes"), r.pick("textAlignment", ALIGN, 0); r.get("clearsOnInsertion")  # not archived
    fnt = font(b, r.el) if r.child("fontDescription", "fontDescription") is not None else system_font(b, 17)
    tc = r.color("textColor") or (sys_named(b, "labelColor") if TV[0] else None)
    if rich: tc, align = sys_named(b, "labelColor"), 4  # whatever the document says
    text = None if rich or rough and r.el.get("text") is None else text
    said = []
    if text:
        par = O("NSMutableParagraphStyle", *([f("NSAlignment", "int8", MAC_ALIGN[align])] if align else []), f("NSTabStops", "nil"))
        one, two = long_text(b, text), b.s(str(text)) if isinstance(text, Local) and r.el.get("text") is None else long_text(b, text)
        said = [f("UIText", "object", one), f("UIAttributedText", "object", O("NSAttributedString", f("NSString", "object", two), f("NSAttributes", "object", attributes(b, {**({"NSColor": tc} if tc else {}), "NSFont": fnt, "NSParagraphStyle": par}))))]
    if own is not None:
        need(not rich and (not own.runs or own.lead("NSFont") is own.first("NSFont")), "a text view whose first run has no font was not measured")
        fnt, tc, par = own.first("NSFont"), own.lead("NSColor") if own.runs else sys_named(b, "labelColor"), own.first("NSParagraphStyle"); align = par[0] if par else 4
        said = [f("UIText", "object", b.s(own.text)), f("UIAttributedText", "object", own.archive())] if own.runs else []
    dt = r.child("dataDetectorType", "dataDetectorTypes"); names = [k for k, v in dt.attrib.items() if k != "key" and v == "YES"] if dt is not None else []
    found = sum(DETECT.get(n, 0) for n in names if n in DETECT or n in ("money", "physicalValue") or need(False, f"unsupported data detector {n}"))
    traits, secure = input_traits(r, True)
    lit = r.color("tintColor") or sys_named(b, "whiteColor" if TV[0] else "systemBlueColor")
    edit = (lambda k, n: [f(k, "true")] if TV[0] and not XIB[0] or not r.yes(n, True) else []); r.yes("editable", True); r.yes("selectable", True)
    return scroll_part(r) + ([f("UIAllowsEditingTextAttributes", "false")] if rich else []) + said + r.flag("UIAdjustsFontForContentSizeCategory", "adjustsFontForContentSizeCategory") + \
        r.obj("UIFont", None if rich else fnt) + r.obj("UITextColor", tc) + [f("UITextAlignment", "int8", align)] + edit("UIEditable", "editable") + \
        ([ival("UIDataDetectorTypes", found)] if found else []) + edit("UISelectable", "selectable") + r.flag("UIFindInteractionEnabled", "findInteractionEnabled") + traits + \
        [f("UITextHighlightAttributes", "object", b.arr([b.s("NSColor"), lit, b.s("NSTextHighlightOutlineColor"), sys_color(b, "secondarySystemFillColor", 1.0, 0.16) if ARCHIVE[0] == "phone" else sys_named(b, "secondarySystemFillColor")], "NSDictionary"))] + \
        ([f("UITextMathExpressionCompletionType", "int8", 1), f("UITextAllowsTextAnimationsType", "int8", 1)] if secure else []) + [f("UITextAllowsNumberPadPopover", "false")]


def plain_font(b, size):
    """The font that a class has by itself: a system font whose descriptor has no options."""
    if ("plain font", size) not in b.colors:
        o = b.colors["plain font", size] = _font(b, ET.Element("fontDescription", {"type": "system", "pointSize": str(size)}))
        d = next(x[2] for x in o.fields if x[0] == "UIFontDescriptor"); d.fields[-1] = f("UIFontDescriptorOptions", "int8", 0)
    return b.colors["plain font", size]


def system_font(b, size):
    return font(b, ET.fromstring(f'<x><fontDescription type="system" pointSize="{size}"/></x>'))


# ---- bars, their items and pickers ----------------------------------------------------------------------------------------------------------
TAB_ITEM = {"more": 0, "favorites": 1, **{n: i + 2 for i, n in enumerate(("featured", "topRated", "recents", "contacts", "history", "bookmarks", "search", "downloads", "mostRecent", "mostViewed"))}}
BAR_STYLE = {"default": 0, "black": 1, "blackOpaque": 1, "blackTranslucent": 2}


def bar_style(r):
    v = r.pick("barStyle", BAR_STYLE, 0)
    return [f("UIBarStyle", "int8", v)] if v else []


def translucence(r):
    return f("UIBarTranslucence", "int8", 1 if r.yes("translucent", True) else 2)


def offset(r, key, some=False):
    """An <offsetWrapper> as the string of a UIOffset; some: only one that is not zero."""
    e = r.child("offsetWrapper", key)
    return None if e is None or some and not float(e.get("horizontal")) and not float(e.get("vertical")) else r.b.s("{%s, %s}" % tuple(plain_num(float(e.get(k))) for k in ("horizontal", "vertical")))


def text_attributes(r, key):
    """A bar's <textAttributes> as a dictionary, or None."""
    b, e = r.b, r.child("textAttributes", key)
    if e is None: return None
    q = Reader(b, e); fd, tc, sc, off = q.child("fontDescription", "fontDescription"), q.color("textColor"), q.color("textShadowColor"), q.child("offsetWrapper", "textShadowOffset"); q.done()
    v = {"NSColor": tc, "NSFont": font_of(b, fd) if fd is not None else None}
    if sc is not None or off is not None: v["NSShadow"] = text_shadow(tuple(float(off.get(k)) for k in ("horizontal", "vertical")) if off is not None else (0.0, 0.0), sc)
    return b.arr([x for k in sorted(v) if v[k] is not None for x in (b.s(k), v[k])], "NSDictionary")


def large_image(r):
    """The image that a bar item shows for the largest text sizes."""
    return r.obj("_UIBarItemLargeContentSizeImageCodingKey", doc_image(r, "largeContentSizeImage", "largeContentSizeImageCatalog"))


def bar_button(ctx, el):
    """Fill the object of a <barButtonItem>."""
    b, o = ctx.b, ctx.ids[el.get("id")]; r = Reader(b, el); view = next((e for e in el if e.get("key") == "customView"), None)
    if view is not None: r.kids.add((view.tag, "customView")); view_fields(ctx, view, ctx.plans)
    system, tag, title = r.pick("systemItem", {**SYSTEM_ITEM, "close": 0}), int(r.get("tag", 0)), r.get("title")
    style = r.pick("style", {"plain": 0, "bordered": 1, "done": 2, "prominent": 1}, 1); width, img, ins = r.num("width", 0.0), doc_image(r), insets(r, "imageInsets")
    for a in ("landscapeImagePhone", "selectedImage", "selected", "springLoaded", "hidesSharedBackground", "sharesBackground"): r.get(a)  # not archived
    space = system in (5, 6) and el.get("systemItem") != "close"
    o.fields = large_image(r) + ([f("UICustomView", "object", ctx.ids[view.get("id")])] if view is not None else []) + r.flag("UIEnabled", "enabled", True) + \
        ([f("UIIsSystemItem", "false"), f("UISystemItem", "int8", system)] if system is not None else []) + ([f("UIStyle", "int8", style)] if style else []) + r.flag("UIItemHidden", "hidden") + \
        ([ival("UITag", tag)] if tag else []) + ([f("UITitle", "object", b.s(title))] if title else []) + ([f("UIHidesSharedBG", "false")] if space else []) + \
        ([fval("UIWidth", width)] if width and (system is None or system == 6) else []) + (r.obj("UIImage", img) if system is None else []) + ([f("UIImageInsets", "data", ins)] if ins and system is None else []) + \
        r.obj("UILandscapeImagePhone", doc_image(r, "landscapeImage", "landscapeImageCatalog")) + r.obj("UITintColor", r.color("tintColor")) + r.flag("UIBarButtonSelectionAsPrimary", "changesSelectionAsPrimaryAction")
    r.done()
    runtime_attributes(ctx, el, o); custom_class(ctx, el, o); unspoken(b, el)
    return o


def navigation_item(ctx, el, bar):
    """Fill the object of a <navigationItem>; bar: the UINavigationBar that shows it, or None."""
    b, o = ctx.b, ctx.ids[el.get("id")]; r = Reader(b, el); title, prompt = r.get("title"), r.get("prompt"); r.nil("title")
    one = {}
    for side in ("backBarButtonItem", "leftBarButtonItem", "rightBarButtonItem"):
        e = r.child("barButtonItem", side)
        if e is not None: one[side] = [bar_button(ctx, e)]
    for side in ("left", "right"):
        r.kids.add((f"{side}BarButtonItems", None)); es = el.findall(f"{side}BarButtonItems/*")
        if es: one[f"{side}BarButtonItem"] = [bar_button(ctx, e) for e in es]
    view = next((e for e in el if e.get("key") == "titleView"), None)
    if view is not None: r.kids.add((view.tag, "titleView")); view_fields(ctx, view, ctx.plans)
    style = r.pick("style", {"navigator": 0, "browser": 1, "editor": 2}, 0); item_appearances(r, "nav")
    for a in ("backButtonTitle", "subtitle", "backButtonDisplayMode", "hidesSearchBarWhenScrolling", "preferredSearchBarPlacement"): r.get(a)  # not archived
    first = lambda key, side: [f(key, "object", one[side][0])] if side in one else []; every = lambda key, side: [f(key, "object", b.arr(one[side], "NSArray"))] if side in one else []
    o.fields = ([f("UITitle", "object", b.s(title)), f("UIAttributedTitle", "object", attr_text(b, title))] if title else []) + ([f("UIPrompt", "object", b.s(prompt))] if prompt is not None else []) + \
        first("UIBackBarButtonItem", "backBarButtonItem") + r.flag("UILeftItemsSupplementBackButton", "leftItemsSupplementBackButton") + first("UILeftBarButtonItem", "leftBarButtonItem") + \
        first("UIRightBarButtonItem", "rightBarButtonItem") + every("UILeftBarButtonItems", "leftBarButtonItem") + ([f("UITitleView", "object", ctx.ids[view.get("id")])] if view is not None else []) + \
        ([] if ARCHIVE[0] and sys.modules["ibarchive"].DECLARED[0] else [f("UICenterItemGroups", "object", b.empty("NSArray"))]) + ([f("UIStyle", "int8", style)] if style else []) + every("UIRightBarButtonItems", "rightBarButtonItem") + \
        [f("UILargeTitleDisplayMode", "int8", r.pick("largeTitleDisplayMode", {"automatic": 0, "always": 1, "never": 2, "inline": 3}, 0))] + ([f("UINavigationBar", "weak", bar)] if bar is not None else [])
    r.done()
    runtime_attributes(ctx, el, o); custom_class(ctx, el, o)
    return o


def tab_item(ctx, el):
    """Fill the object of a <tabBarItem>."""
    b, o = ctx.b, ctx.ids[el.get("id")]; r = Reader(b, el); system, tag, title, badge = r.pick("systemItem", TAB_ITEM), int(r.get("tag", 0)), r.get("title"), r.get("badgeValue")
    item_appearances(r, "tab"); img, sel, ins = doc_image(r), doc_image(r, "selectedImage", "selectedImageCatalog"), insets(r, "imageInsets"); r.get("springLoaded"); r.get("landscapeImagePhone")
    o.fields = large_image(r) + ([f("UISystemItem", "int8", system)] if system is not None else []) + r.flag("UIEnabled", "enabled", True) + ([ival("UITag", tag)] if tag else []) + ([f("UITitle", "object", b.s(title))] if title is not None else []) + \
        ([f("UIBadgeValue", "object", b.s(badge))] if badge is not None else []) + r.obj("UIBadgeColor", r.color("badgeColor")) + r.obj("UIImage", img) + r.obj("UISelectedTemplateImage", sel) + \
        ([f("UIImageInsets", "data", ins)] if ins else []) + r.obj("UILandscapeImagePhone", doc_image(r, "landscapeImage", "landscapeImageCatalog")) + r.obj("UITitlePositionAdjustment", offset(r, "titlePositionAdjustment", True))
    r.done()
    runtime_attributes(ctx, el, o); custom_class(ctx, el, o); unspoken(b, el)
    return o


# ---- bar appearances (Xcode 27.0, mo-hmukin) -----------------------------------------------------------------------------------------------
APPEARANCE_KEYS = (("standardAppearance", "Standard"), ("compactAppearance", "Compact"), ("scrollEdgeAppearance", "ScrollEdge"), ("compactScrollEdgeAppearance", "CompactScrollEdge"))
BAR_BUTTONS = ("buttonAppearance", "doneButtonAppearance", "backButtonAppearance")
TAB_ITEMS = ("stackedLayoutAppearance", "inlineLayoutAppearance", "compactInlineLayoutAppearance")


def ignored(b, e, attrs=(), kids=()):
    """Read an element whose content Xcode 27.0 does not archive (measured): only the listed attributes and children are accepted."""
    q = Reader(b, e)
    for a in attrs: q.get(a)
    for k in kids: q.child(*k)
    q.done()


def ignored_text(b, e):
    ignored(b, e, (), [("fontDescription", "fontDescription"), ("color", "textColor"), ("color", "textShadowColor"), ("offsetWrapper", "textShadowOffset")])


def ignored_states(b, e, states, extra_attrs=()):
    """A button or tab item appearance: its states are read and dropped."""
    q = Reader(b, e)
    for state in states:
        st = q.child("barButtonItemStateAppearance" if e.tag == "barButtonItemAppearance" else "tabBarItemStateAppearance", state)
        if st is None: continue
        ignored(b, st, ("backgroundImage",), [("textAttributes", "titleTextAttributes"), ("textAttributes", "badgeTextAttributes"), ("offsetWrapper", "titlePositionAdjustment"),
                                                ("offsetWrapper", "backgroundImagePositionAdjustment"), ("offsetWrapper", "badgePositionAdjustment"), ("offsetWrapper", "badgeTitlePositionAdjustment"),
                                                ("color", "iconColor"), ("color", "badgeBackgroundColor")])
        for t in st.findall("textAttributes"): ignored_text(b, t)
    q.done()


def appearance_spec(b, r, e, kind):
    """What one appearance element of a bar says: the title parts that are archived, and the button or item kinds that are present. The rest is read and dropped (measured)."""
    q = Reader(b, e); spec = {"inline": None, "large": None, "offset": None, "kinds": []}
    common = ("backgroundImage", "shadowImage", "backgroundImageContentMode")
    for a in common: q.get(a)
    for t, k in (("color", "backgroundColor"), ("blurEffect", "backgroundEffect")): q.child(t, k)
    if kind == "tab":
        for a in ("selectionIndicatorImage", "stackedItemPositioning", "stackedItemWidth", "stackedItemSpacing"): q.get(a)
        q.child("color", "selectionIndicatorTintColor")
        for k in TAB_ITEMS:
            it = q.child("tabBarItemAppearance", k)
            if it is not None: ignored_states(b, it, ("normal", "selected", "disabled", "focused")); spec["kinds"].append(k)
    else:
        q.child("color", "shadowColor")
        if kind == "nav":
            for a in ("backIndicatorImage", "backIndicatorTransitionMask"): q.get(a)
            spec["inline"], spec["large"] = text_attributes(q, "titleTextAttributes"), text_attributes(q, "largeTitleTextAttributes"); spec["offset"] = offset(q, "titlePositionAdjustment", True)
        for k in BAR_BUTTONS[: 3 if kind == "nav" else 2]:
            it = q.child("barButtonItemAppearance", k)
            if it is not None: ignored_states(b, it, ("normal", "highlighted", "disabled", "focused")); spec["kinds"].append(k)
    q.done()
    for key in ("inline", "large"):  # equal dictionaries are one object, also in the listed copy and in other appearances
        if spec[key] is not None: spec[key] = b.colors.setdefault(("barattrs", tuple(id(v) for _, _, v in spec[key].fields)), spec[key])
    return spec


def appearance_object(b, kind, spec):
    """(an appearance object, the extra objects that the nib lists after the copies). Called twice per element: the bar keeps one, the list of objects a copy."""
    k, extras = spec["kinds"], []
    button = lambda n: O("UIBarButtonItemAppearance", f("DefaultStyle", "int8", n)); head = [f("Idiom", "int8", 1), f("Background.Style", "int8", 1)]
    if kind == "tab":
        items = [O("UITabBarItemAppearance", f("DefaultStyle", "int8", 0 if TAB_ITEMS[n] in k else n)) for n in (0, 1, 2)]  # an item appearance of the document has the style 0
        extras = [items[TAB_ITEMS.index(x)] for x in k][::-1]  # the nib lists the bar's own item appearances after the copies, the last first
        return O("UITabBarAppearance", *head, f("Stacked", "object", items[0]), f("Inline", "object", items[1]), f("CompactInline", "object", items[2])), extras
    title = [f("Title.InlineAttributes", "object", O("NSAttributedString", f("NSString", "object", b.s(" ")), f("NSAttributes", "object", spec["inline"])))] if spec["inline"] is not None else []
    title += [f("Title.InlineOffset", "object", spec["offset"])] if spec["offset"] is not None else []
    title += [f("Title.LargeAttributes", "object", O("NSAttributedString", f("NSString", "object", b.s(" ")), f("NSAttributes", "object", spec["large"])))] if spec["large"] is not None else []
    plain, done = button(0), button(0 if "doneButtonAppearance" in k else 2)
    back = [] if kind != "nav" else [f("BackButtons", "object", button(0) if "backButtonAppearance" in k else O("UIBarButtonItemAppearance", f("IsBackButton", "false"), f("BackIndicator", "nil"), f("BackIndicatorTransitionMask", "nil"), f("CustomizedStyle", "int8", 0)))]
    extras = [button(0) for _ in k]
    cls = {"nav": "UINavigationBarAppearance", "tool": "UIToolbarAppearance"}[kind]
    return O(cls, *head, *title, f("PlainButtons", "object", plain), f("DoneButtons", "object", done), *back), extras


def item_appearances(r, kind):
    """The appearances on a navigation item or a tab bar item: they are checked and not archived (measured)."""
    tag = {"nav": "navigationBarAppearance", "tab": "tabBarAppearance"}[kind]
    for key, _ in APPEARANCE_KEYS:
        e = r.child(tag, key)
        if e is not None: appearance_spec(r.b, r, e, kind)


def bar_appearances(ctx, r, kind):
    """The appearance fields of a bar. The listed copies and extra objects go to ctx.bar_copies for the list of objects."""
    b, out, copies, extras, withkinds = ctx.b, [], [], [], 0
    prefix = {"nav": "UINavigationBar", "tab": "UITabBar", "tool": "UIToolbar"}[kind]; tag = {"nav": "navigationBarAppearance", "tab": "tabBarAppearance", "tool": "toolbarAppearance"}[kind]
    for key, name in APPEARANCE_KEYS:
        e = r.child(tag, key)
        if e is None: continue
        spec = appearance_spec(b, r, e, kind)
        if kind == "tab" and key in ("compactAppearance", "compactScrollEdgeAppearance"): continue  # read and dropped: Xcode 27.0 archives neither (measured)
        own, more = appearance_object(b, kind, spec); copy, _ = appearance_object(b, kind, spec)
        out.append(f(prefix + name + "Appearance", "object", own)); copies.append(copy); extras = more + extras; withkinds += bool(more)
    if withkinds: copies.reverse()  # with button appearances the nib lists the copies last first (measured)
    if copies: ctx.__dict__.setdefault("bar_copies", {})[r.el.get("id")] = (copies, extras)
    return out


def nav_bar_part(ctx, r):
    b, o = r.b, ctx.ids[r.el.get("id")]; r.kids.add(("items", None)); items = [navigation_item(ctx, e, o) for e in r.el.findall("items/navigationItem")]
    held = ctx.owned.get(r.el.get("id")); items = held[0] if held else items
    back, mask_ = doc_image(r, "backIndicatorImage", None), doc_image(r, "backIndicatorTransitionMaskImage", None)
    return bar_style(r) + r.flag("UIBarPrefersLargeTitles", "largeTitles") + r.obj("UIBarLargeTitleTextAttributes", text_attributes(r, "largeTitleTextAttributes")) + \
        ([f("UIIsLocked", "false")] if held else []) + r.obj("UIBarTintColor", r.color("barTintColor")) + ([f("UIItems", "object", b.arr(items))] if items else []) + ([f("UIDelegate", "object", held[1])] if held else []) + r.obj("UIShadowImage", doc_image(r, "shadowImage", None)) + r.obj("UITitleTextAttributes", text_attributes(r, "titleTextAttributes")) + \
        [f("UIBarPosition", "int8", 2), translucence(r)] + bar_appearances(ctx, r, "nav") + r.obj("UIBackIndicatorImage", back) + r.obj("UIBackIndicatorTransitionMask", mask_)


def tab_bar_part(ctx, r):
    b = r.b; r.kids.add(("items", None)); items = [tab_item(ctx, e) for e in r.el.findall("items/tabBarItem")]; place = r.pick("itemPositioning", {"automatic": 0, "fill": 1, "centered": 2}, 0)
    r.color("unselectedItemTintColor"); r.get("shadowImage")  # not archived
    held = ctx.owned.get(r.el.get("id")); items = held[0] if held else items; first = r.get("selectedItem"); need(first is None or held and XIB[0] and first in ctx.ids, f"the selected item {first} of a tab bar: it is only supported in a XIB, for the item of a child controller")
    return ([f("UIDelegate", "object", held[1])] if held else []) + [f("UIItems", "object", b.arr(items, "NSArray") if items or held else b.empty("NSArray"))] + ([f("UISelectedItem", "object", ctx.ids[first])] if first else []) + r.obj("UIBarTintColor", r.color("barTintColor")) + r.obj("UISelectedImageTintColor", r.color("selectedImageTintColor")) + \
        r.obj("UISelectionIndicatorImage", doc_image(r, "selectionIndicatorImage", None)) + r.obj("UIBackgroundImage", doc_image(r, "backgroundImage", None)) + \
        ([f("UITabBarItemPositioning", "int8", place)] if place else []) + [fval(k, v) for k, v in (("UITabBarItemWidth", r.num("itemWidth", 0.0)), ("UITabBarItemSpacing", r.num("itemSpacing", 0.0))) if v] + \
        [translucence(r)] + bar_style(r) + bar_appearances(ctx, r, "tab")


def toolbar_part(ctx, r):
    b = r.b; r.kids.add(("items", None)); items = [bar_button(ctx, e) for e in r.el.findall("items/barButtonItem")]
    return bar_style(r) + r.obj("UIBarTintColor", r.color("barTintColor")) + [f("UIItems", "object", b.arr(items, "NSArray") if items else b.empty("NSArray")), f("UIBarPosition", "int8", 1), translucence(r)] + bar_appearances(ctx, r, "tool")


def search_part(ctx, r):
    b, tc = r.b, r.color("barTintColor"); e = r.child("textInputTraits", "textInputTraits"); q = Reader(b, e if e is not None else ET.Element("textInputTraits"))
    names = r.child("scopeButtonTitles"); r.get("selectedScopeButtonIndex"); r.color("tintColor"); prompt, hint = r.get("prompt"), r.get("placeholder"); kind = q.get("textContentType")  # the index is not archived
    three = lambda key, name: [ival(key, v) for v in [q.pick(name, THREE, 0)] if v]; one = lambda key, name, table: [ival(key, v) for v in [q.pick(name, table, 0)] if v]
    traits = one("UIKeyboardType", "keyboardType", KEYBOARD) + three("UISpellCheckingType", "spellCheckingType") + three("UIAutocorrectionType", "autocorrectionType") + one("UIAutocapitalizationType", "autocapitalizationType", CAPITALS) + \
        one("UIKeyboardAppearance", "keyboardAppearance", {"default": 0, "alert": 1, "dark": 1, "light": 2}) + one("UIReturnKeyType", "returnKeyType", RETURN_KEY) + \
        [f("UIEnablesReturnKeyAutomatically", "false" if q.yes("enablesReturnKeyAutomatically") else "true"), f("UISecureTextEntry", "false" if q.yes("secureTextEntry") else "true")] + \
        ([f("UITextContentType", "object", b.s(kind))] if kind else []) + three("UITextSmartInsertDeleteType", "smartInsertDeleteType") + three("UITextSmartQuotesType", "smartQuotesType") + three("UITextSmartDashesType", "smartDashesType")
    for a in ("passwordRules", "inlinePredictionType", "writingToolsBehavior"): q.get(a)  # not archived
    q.done(); style = r.pick("searchBarStyle", {"default": 0, "prominent": 1, "minimal": 2}, 0)
    return bar_style(r) + r.flag("UIShowsCancelButton", "showsCancelButton") + r.flag("UIShowsBookmarkButton", "showsBookmarkButton") + r.flag("UIShowsScopeBar", "showsScopeBar") + \
        r.flag("UIShowSearchResultsButton", "showsSearchResultsButton") + [f("UISearchBarTranslucence", "int8", 1 if r.yes("translucent", True) else 2)] + \
        ([f("UIScopeButtonTitles", "object", b.arr([b.s(x.text or "") for x in names], "NSArray"))] if names is not None and len(names) else []) + ([f("UIPrompt", "object", b.s(prompt))] if prompt is not None else []) + \
        [f("UIText", "object", b.s(text_of(r) or ""))] + ([f("UIPlaceholder", "object", b.s(hint))] if hint is not None else []) + ([f("UIBarTintColor", "object", opaque(tc))] if tc is not None else []) + traits + \
        r.obj("UIBackgroundImage", doc_image(r, "backgroundImage", None)) + r.obj("UIScopeBarBackgroundImage", doc_image(r, "scopeBarBackgroundImage", None)) + \
        r.obj("UISearchTextPositionAdjustment", offset(r, "searchTextPositionAdjustment")) + r.obj("UISearchFieldBackgroundPositionAdjustment", offset(r, "searchFieldBackgroundPositionAdjustment")) + \
        ([f("UISearchBarStyle", "int8", style)] if style else [])


def table_part(ctx, r):
    """A table view. Its cells are in ctx.protos (nibs of their own) or rows of its data source."""
    b, el = r.b, r.el; tv = TV[0]; vid = el.get("id")
    style = r.pick("style", {"plain": 0, "grouped": 1, "insetGrouped": 2}, 0); r.pick("dataMode", {"prototypes": 0, "static": 1, "none": 2}); how = r.get("separatorStyle")
    need(how in (None, "default", "none", "singleLine", "singleLineEtched"), f"unsupported separatorStyle={how}")
    line = lambda *v: [f(k, "int8", x) for k, x in zip(("UISeparatorStyle", "UISeparatorStyleIOS5AndLater", "UISeparatorStyleIOS9AndLater"), v) if x is not None]
    if tv: sep = {None: line(1, 1, 1), "singleLine": line(1, 1, 1), "singleLineEtched": line(1, 2, 2)}.get(how, [])
    else: sep = {"none": line(None, None, 0), "singleLineEtched": line(2, 2, 2)}.get(how, line(1, 1))
    for k in ("sectionHeaderTopPadding", "insetsContentViewsToSafeArea", "fillerRowHeight", "remembersLastFocusedIndexPath", "dragInteractionEnabled", "contentViewsToSafeArea", "contentViewInsetsToSafeArea", "prefetchingEnabled", "selectionFollowsFocus"): r.get(k)  # not archived
    rc = r.child("refreshControl", "refreshControl"); view = {k: next((v for v in el if v.get("key") == k), None) for k in ("tableHeaderView", "tableFooterView")}
    for v in view.values():
        if v is not None: r.kids.add((v.tag, v.get("key")))
    r.kids |= {("prototypes", None), ("sections", None)}; protos = ctx.protos.get(vid) if isinstance(ctx.protos, dict) else None
    middle = [f("UIRefreshControl", "object", ctx.ids[rc.get("id")])] if rc is not None else []
    if rc is not None: view_fields(ctx, rc, ctx.plans)
    count, ins = r.get("sectionIndexMinimumDisplayRowCount"), insets(r, "separatorInset")
    el.set("showsVerticalScrollIndicator", "NO" if tv else "YES")  # ibtool does not read it
    out = scroll_part(r, middle) + [f("UITableViewStyle", "int8", style), f("UIStyle", "int8", min(style, 1))] + sep + [f("UIPrefetchingEnabled", "false")] + \
        [f(k, "float", r.num(n, d)) for k, n, d in (("UIRowHeight", "rowHeight", 44.0), ("UISectionHeaderHeight", "sectionHeaderHeight", 22.0), ("UISectionFooterHeight", "sectionFooterHeight", 22.0),
         ("UIEstimatedRowHeight", "estimatedRowHeight", 0.0), ("UIEstimatedSectionHeaderHeight", "estimatedSectionHeaderHeight", 0.0), ("UIEstimatedSectionFooterHeight", "estimatedSectionFooterHeight", 0.0))] + \
        [f("UIFillerRowHeight", "double", 0.0), f("UISectionHeaderTopPadding", "double", -1.0)] + r.off("UIAllowsSelection", "allowsSelection") + r.flag("UIAllowsSelectionDuringEditing", "allowsSelectionDuringEditing") + \
        r.flag("UIAllowsMultipleSelection", "allowsMultipleSelection") + r.flag("UIAllowsMultipleSelectionDuringEditing", "allowsMultipleSelectionDuringEditing") + [f("UIInsetsContentViewsToSafeArea", "false" if r.yes("contentViewInsetsToSafeArea", True) else "true")] + \
        [f(k, "object", ctx.ids[view[n].get("id")]) for k, n in (("UITableHeaderView", "tableHeaderView"), ("UITableFooterView", "tableFooterView")) if view[n] is not None] + r.obj("UISeparatorColor", r.color("separatorColor")) + \
        ([f("UITableViewCellPrototypeNibs", "object", protos[0]), f("UITableViewCellPrototypeNibExternalObjects", "object", protos[1])] if protos else []) + \
        [x for k in ("sectionIndexColor", "sectionIndexBackgroundColor", "sectionIndexTrackingBackgroundColor") for x in r.obj("UI" + k[0].upper() + k[1:], r.color(k))] + \
        ([ival("UISectionIndexMinimumDisplayRowCount", int(count))] if count else []) + ([f("UISeparatorInset", "data", ins)] if ins else []) + \
        [f("UISeparatorInsetReference", "int8", r.pick("separatorInsetReference", {"fromCellEdges": 0, "fromAutomaticInsets": 0, "fromSafeAreaInsets": 0}, 0))] + ([] if tv and r.yes("springLoaded") is not None else r.flag("UISpringLoaded", "springLoaded"))
    if static(el): data_source(ctx, el)
    return out


def table_ends(el):
    """Place a table's header and footer as ibtool does: the header takes the table's width, the footer comes below it, in a grouped table a section footer lower."""
    head, foot = (next((v for v in el if v.get("key") == k), None) for k in ("tableHeaderView", "tableFooterView")); h = None; own = el.find("rect[@key='frame']")
    if head is not None and head.find("rect[@key='frame']") is not None and own is not None:
        r = head.find("rect[@key='frame']"); h = float(r.get("height")); w = float(r.get("width")); r.set("x", "0.0"); r.set("y", "0.0"); r.set("width", own.get("width")); autoresize(head, (w, h), (float(own.get("width")), h))
    if foot is not None and foot.find("rect[@key='frame']") is not None:
        r = foot.find("rect[@key='frame']"); gap = float(el.get("sectionFooterHeight", 22)); flat = el.get("style", "plain") == "plain"
        r.set("x", "0.0"); r.set("y", repr((h or 0.0) if flat else (35.0 if h is None else h) + (17.0 if gap == -1 else gap)))


def data_source(ctx, el):
    b, rows = ctx.b, lambda sec: sec.findall("cells/tableViewCell")
    for sec in el.findall("sections/tableViewSection"):
        q = Reader(b, sec); q.kids.add(("cells", None)); head, foot = q.get("headerTitle"), q.get("footerTitle"); colour = q.child("color", "backgroundColor"); need(colour is None, "a table section with a colour was not measured")
        for cell in rows(sec): view_fields(ctx, cell, ctx.plans)
        ctx.ids[sec.get("id")].fields = ([f("UITableSectionHeaderTitle", "object", b.s(head))] if head is not None else []) + ([f("UITableSectionFooterTitle", "object", b.s(foot))] if foot is not None else []) + \
            [f("UITableSectionRows", "object", b.arr([O("UITableViewRow", f("UITableRowCell", "object", ctx.ids[c.get("id")]), f("UITableRowHeight", "float", float(c.get("rowHeight", -1)))) for c in rows(sec)], "NSArray"))]
        q.done()
    ctx.ids[el.get("id") + "-dataSource"].fields = [f("UITableSections", "object", b.arr([ctx.ids[sec.get("id")] for sec in el.findall("sections/tableViewSection")], "NSArray"))]


def refresh_part(ctx, r):
    """A refresh control. A tint of its own comes last, a title before it."""
    for a in ("contentHorizontalAlignment", "contentVerticalAlignment", "selected", "highlighted"): r.get(a)
    title = r.child("attributedString", "attributedTitle"); own = r.color("tintColor") or (color_obj(r.b, TINT[0]) if TINT[0] is not None else None)
    return r.off_flag("UIDisabled", "enabled") + [f("UIRefreshControlStyle", "int8", 2)] + r.obj("UIAttributedTitle", rich_text(r.b, title) if title is not None else None) + r.obj("UITintColor", own)


CELL_STYLE = {"IBUITableViewCellStyleDefault": 0, "IBUITableViewCellStyleValue1": 1, "IBUITableViewCellStyleValue2": 2, "IBUITableViewCellStyleSubtitle": 3}
ACCESSORY = {"none": 0, "disclosureIndicator": 1, "detailDisclosureButton": 2, "checkmark": 3, "detailButton": 4}


# ---- list content and background configurations of cells (Xcode 27.0, mo-hmukin) ----------------------------------------------------------
# style: (number, margins top / leading / bottom / trailing, second text in the body font, second text grey, first text grey, header or footer, one line, transform, separator after 8)
LIST_STYLE = {"cell": (0, (11, 16, 11, 8), 0, 0, 0, 0, 0, 0, 1), "default": (0, (11, 16, 11, 8), 0, 0, 0, 0, 0, 0, 1), "subtitleCell": (1, (4, 16, 4, 8), 0, 0, 0, 0, 0, 0, 1),
              "valueCell": (2, (11, 16, 11, 8), 1, 1, 0, 0, 0, 0, 1), "plainHeader": (3, (4, 8, 4, 8), 1, 1, 1, 1, 0, 0, 0), "plainFooter": (4, (4, 8, 4, 8), 1, 1, 1, 1, 0, 0, 0),
              "groupedHeader": (5, (17, 8, 6, 8), 1, 1, 1, 1, 0, 1, 0), "groupedFooter": (6, (6, 8, 12, 8), 1, 1, 1, 1, 0, 0, 0), "sidebarCell": (7, (11, 8, 11, 8), 1, 1, 0, 0, 1, 0, 0),
              "sidebarSubtitleCell": (8, (4, 8, 4, 8), 1, 1, 0, 0, 1, 0, 0), "sidebarHeader": (9, (11, 8, 11, 8), 1, 1, 1, 0, 1, 0, 0),
              "accompaniedSidebarCell": (10, (11, 8, 11, 8), 1, 1, 0, 0, 1, 0, 0), "accompaniedSidebarSubtitleCell": (11, (4, 8, 4, 8), 1, 1, 0, 0, 1, 0, 0)}


def list_font(b, size, usage, apart=False, cell=None):
    """A font of the list content: a system font with a text style, its size category and its size. Equal fonts are one object."""
    key = ("listfont", size, usage, apart, cell, TV[0])
    if key not in b.colors: b.colors[key] = list_font_new(b, size, usage)
    return b.colors[key]


def list_font_new(b, size, usage):
    """tvOS (measured for the cell style): the medium font, 29 and 25 points, and the same size in NSSize."""
    if TV[0]: size = {17.0: 29.0, 12.0: 25.0}[size]; shown = size
    else: shown = {17.0: 14.0, 12.0: 11.0}[size]
    n = b.s(".SFUI-Medium" if TV[0] else ".SFUI-Regular"); attrs = b.colors.setdefault(("listattrs", size, usage), b.arr([b.s("NSCTFontSizeCategoryAttribute"), b.num(3), b.s("NSCTFontUIUsageAttribute"), b.s(usage), b.s("NSFontSizeAttribute"), b.num(size)], "NSDictionary"))
    desc = O("UIFontDescriptor", f("UIFontDescriptorAttributes", "object", attrs), f("UIFontDescriptorOptions", "int64", 2147517444))
    return O("UIFont", f("UIFontName", "object", n), f("UIFontDescriptor", "object", desc), f("UIFontPointSize", "double", size), f("UIFontTextStyleForScaling", "nil"),
             f("UIFontPointSizeForScaling", "double", 0.0), f("UIFontMaximumPointSizeAfterScaling", "double", 0.0), f("UIFontTraits", "int8", 0), f("UISystemFont", "false"),
             f("NSName", "object", n), f("NSSize", "double", shown))


def list_text(b, text, size, usage, grey, single, expansion, transform, apart=False, cell=None):
    """The text properties of a list content configuration. Every property is marked as customised."""
    t, fl = lambda v: f("", "true" if v else "false"), lambda k, v: [f(k, "true" if v else "false"), f("hasCustomized-" + k, "true")]
    mark = lambda k, field: [field, f("hasCustomized-" + k, "true")]
    color = sys_named(b, "secondaryLabelColor" if grey else "labelColor")
    return O("UIListContentTextProperties", f("text", "nil") if text is None else f("text", "object", b.s(text)), *mark("font", f("font", "object", list_font(b, size, usage, apart, cell))),
             *mark("color", f("color", "object", color)), *mark("colorTransformerIdentifier", f("colorTransformerIdentifier", "int8", 0)), *mark("alignment", f("alignment", "int8", 0)),
             *mark("lineBreakMode", f("lineBreakMode", "int8", 4)), f("attributedText", "nil"), *mark("numberOfLines", f("numberOfLines", "int8", 1 if single else 0)),
             *fl("adjustsFontSizeToFitWidth", not single), *mark("minimumScaleFactor", f("minimumScaleFactor", "double", 0.9 if single else 0.0)),
             *fl("allowsDefaultTighteningForTruncation", not single), *fl("adjustsFontForContentSizeCategory", False), *fl("showsExpansionTextWhenTruncated", expansion),
             *mark("transform", f("transform", "int8", transform)), *fl("marqueeWhenAncestorFocused", True))


def list_content(ctx, r, e):
    """A <listContentConfiguration> of a cell: the UIListContentView that takes the place of the content view. Returns (view fields, separator starts 8 in)."""
    b, q = ctx.b, Reader(ctx.b, e)
    text, second, name = q.get("text"), q.get("secondaryText"), q.get("style", "cell")
    for ignored in ("image", "catalog", "configurationStyle"): q.get(ignored)  # measured: Xcode 27.0 drops these attributes of this element
    need(name in LIST_STYLE, f"unsupported style={name} on <listContentConfiguration>")
    need(not TV[0] or name in ("cell", "default"), f"style={name} of a list content configuration on tvOS was not measured")
    n, m, body, grey2, grey1, head, single, transform, sep = LIST_STYLE[name]
    q.done()
    symbol = O("UIImageSymbolConfiguration", f("UISymbolScale", "int8", 3), f("UITextStyle", "object", b.s("UICTFontTextStyleBody"))); mark = lambda k, v: [v, f("hasCustomized-" + k, "true")]
    zero = pt(0, 0); keep = lambda k, v: [f(k, "true" if v else "false"), f("hasCustomized-" + k, "false")]
    image = O("UIListContentImageProperties", f("image", "nil"), *mark("preferredSymbolConfiguration", f("preferredSymbolConfiguration", "object", symbol)), *mark("tintColor", f("tintColor", "nil")),
              *mark("tintColorTransformerIdentifier", f("tintColorTransformerIdentifier", "int8", 0)), *mark("cornerRadius", f("cornerRadius", "double", 0.0)),
              *mark("reservedLayoutSize", f("reservedLayoutSize", "data", zero)), *mark("maximumSize", f("maximumSize", "data", zero)), *mark("accessibilityIgnoresInvertColors", f("accessibilityIgnoresInvertColors", "true")),
              *mark("strokeColor", f("strokeColor", "object", sys_named(b, "clearColor"))), *mark("strokeColorTransformerIdentifier", f("strokeColorTransformerIdentifier", "int8", 0)), *mark("strokeWidth", f("strokeWidth", "double", 0.0)))
    first, secondary = list_text(b, text, 17.0, "UICTFontTextStyleBody", grey1, single, head, transform, False, r.el.get("id")), list_text(b, second, 17.0 if body else 12.0, "UICTFontTextStyleBody" if body else "UICTFontTextStyleCaption1", grey2, single, head, 0, n == 9, r.el.get("id"))  # the second font of a sidebar header is an object of its own
    top, lead, bottom, trail = m; fmt = lambda v: str(int(v))
    config = O("UIListContentConfiguration", f("imageProperties", "object", image), f("textProperties", "object", first), f("secondaryTextProperties", "object", secondary),
               *mark("axesPreservingSuperviewLayoutMargins", f("axesPreservingSuperviewLayoutMargins", "int8", 1)),
               *mark("directionalLayoutMargins", f("directionalLayoutMargins", "object", b.s("{%s, %s, %s, %s}" % tuple(fmt(v) for v in m)))), *keep("prefersSideBySideTextAndSecondaryText", True),
               f("imageToTextPadding", "double", 0.0), f("hasCustomized-imageToTextPadding", "false"), f("textToSecondaryTextHorizontalPadding", "double", 0.0), f("hasCustomized-textToSecondaryTextHorizontalPadding", "false"),
               f("textToSecondaryTextVerticalPadding", "double", 0.0), f("hasCustomized-textToSecondaryTextVerticalPadding", "false"), *mark("enforcesMinimumHeight", f("enforcesMinimumHeight", "true" if head else "false")),
               f("alpha", "double", 1.0), f("defaultStyle", "int8", n), f("defaultStyle_v2", "int8", n), f("isSidebarStyle", "false" if single else "true"))
    return config, (top, lead, bottom, trail), sep


def cell_background(ctx, r, e):
    """A <backgroundConfiguration> of a cell. Xcode 27.0 writes nothing for it: only what was measured is accepted."""
    q = Reader(ctx.b, e)
    for a in ("cornerRadius", "strokeWidth"): q.get(a)
    for k in ("backgroundColor", "strokeColor"): q.color(k)
    q.done()


def cell_configurations(ctx, r):
    """The configurations of the cell of `r`: (identifier and view fields, content view object or None). The content view becomes a UIListContentView."""
    b, el = ctx.b, r.el; lc, bc = r.child("listContentConfiguration", "contentConfiguration"), r.child("backgroundConfiguration", "backgroundConfiguration")
    if bc is not None: cell_background(ctx, r, bc)
    if lc is None: return None, 0.0
    cv = ctx.ids[ctx.kids(el)[0].get("id")]; need(ctx.kids(el)[0].tag == "tableViewCellContentView", "a list content configuration without a content view was not measured")
    config, m, sep = list_content(ctx, r, lc); w, h = rect(el)[2], rect(ctx.kids(el)[0])[3]  # the view is as wide as the cell, whatever the content view is (an accessory narrows that)
    cv.cls = "UIListContentView"
    cv.fields = [f("UIBounds", "data", pt(0, 0, w, h)), f("UICenter", "data", pt(w / 2, h / 2)), f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIAutoresizeSubviews", "false"),
                 f("UIViewLayoutMargins", "data", pt(*(float(v) for v in m))), f("UIViewPreservesSuperviewMargins", "false"), f("UIViewPreservesSpecificSuperviewMargins", "int8", 10),
                 f("UIViewLayoutMarginsAreDirectional", "false"), f("UIViewSemanticContentAttribute", "int8", 0)] + ([] if TV[0] else [f("UIViewLargeContentStoredProperties", "nil")]) + [f("configuration", "object", config)]
    return cv, 8.0 if sep else 0.0


def cell_part(ctx, r):
    """A table view cell. Accessory and background views are not archived."""
    b, el = r.b, r.el; x, y, w, h = rect(el); size = (w, float(math.ceil(h)))
    style, chosen, acc, edit = r.pick("style", CELL_STYLE, 0), r.pick("selectionStyle", {"none": 0, "blue": 1, "gray": 2, "default": None}), r.pick("accessoryType", ACCESSORY, 0), r.pick("editingAccessoryType", ACCESSORY, 0)
    if TV[0]: acc, edit = (0 if x in (2, 4) else x for x in (acc, edit))
    own, level, rid = el.find("color[@key='backgroundColor']") is not None, int(r.get("indentationLevel", 0)), r.get("reuseIdentifier"); inl = r.child("inset", "separatorInset")
    for a in ("shouldIndentWhileEditing", "hidesAccessoryWhenEditing", "rowHeight", "springLoaded"): r.get(a)
    for k in ("accessoryView", "editingAccessoryView", "backgroundView", "selectedBackgroundView", "multipleSelectionBackgroundView"): r.kids |= {(v.tag, k) for v in el if v.get("key") == k}
    r.kids |= {(v.tag, "contentView") for v in el}; named = {n: r.get(n) for n in ("textLabel", "detailTextLabel", "imageView")}
    back = f("UISystemBackgroundView", "nil"); plain = [f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIAutoresizeSubviews", "false")]; sem = [f("UIViewSemanticContentAttribute", "int8", 0)] + ([] if TV[0] else [f("UIViewLargeContentStoredProperties", "nil")])
    if chosen is not None and not own:
        c = sys_color(b, "clearColor", 0.0, 0.0) if TV[0] else sys_color(b, "tableCellPlainBackgroundColor", 1.0)
        back = f("UISystemBackgroundView", "object", O("_UISystemBackgroundView", f("UIBounds", "data", pt(0, 0, *size)), f("UICenter", "data", pt(size[0] / 2, size[1] / 2)), *plain, *sem,
                 f("configurationAPI", "object", background_config(b, c, 33.0 if TV[0] else 0.0, 0.0, True, 1, 11))))
    configured, shift = cell_configurations(ctx, r)
    left = float(inl.get("minX")) if inl is not None else shift
    ctx.sep(el.get("id")).fields = [f("UIBounds", "data", pt(0, 0, w - 8 - left, 1)), f("UICenter", "data", pt((w + 8 + left) / 2, h - 0.5)), *plain, *sem]
    part = lambda key, n: f(key, "object", ctx.ids[named[n]]) if named[n] else f(key, "nil")
    return ([f("UIReuseIdentifier", "object", b.s(rid))] if rid is not None else []) + r.flag("UIShowsReorderControl", "showsReorderControl") + ([f("UITableViewCellStyle", "int8", style)] if style else []) + \
        ([ival("UIIndentationLevel", level)] if level else []) + ([f("UISelectionStyle", "int8", chosen)] if chosen is not None else []) + ([f("UIAccessoryType", "int8", acc)] if acc else []) + \
        ([f("UIEditingAccessoryType", "int8", edit)] if edit else []) + [f("UIIndentationWidth", "float", r.num("indentationWidth", 10.0))] + ([f("UITableCellBackgroundColorSet", "false")] if own else []) + \
        ([f("UISeparatorInset", "data", insets(r, "separatorInset"))] if inl is not None else []) + ([f("UIFocusStyle", "int8", 1)] if r.pick("focusStyle", {"default": 0, "custom": 1}, 0) else []) + \
        [back] + ([f("UIContentConfigurationIdentifier", "object", b.s("UIListContentConfiguration")), f("UIContentConfigurationView", "object", configured)] if configured is not None else [f("UIContentConfigurationView", "nil")]) + [f("UIContentView", "object", ctx.ids[ctx.kids(el)[0].get("id")]), part("UITextLabel", "textLabel"), part("UIDetailTextLabel", "detailTextLabel"), part("UIImageView", "imageView")] + \
        [f("UIAccessoryActionPreviewingSegueTemplateStorage", "object", o) for o in [ctx.peeks.get(PEEK + ACCESSORY_PEEK + el.get("id"))] if o is not None]


def ignored_configurations(ctx, r):
    """A collection view cell: Xcode 27.0 archives neither configuration (measured). Only the attributes of the cell part are accepted."""
    lc, bc = r.child("listContentConfiguration", "contentConfiguration"), r.child("backgroundConfiguration", "backgroundConfiguration")
    if bc is not None: cell_background(ctx, r, bc)
    if lc is not None:
        q = Reader(ctx.b, lc)
        for a in ("text", "secondaryText", "style", "image", "catalog", "configurationStyle"): q.get(a)
        q.done()


def cell_content_part(ctx, r):
    r.get("tableViewCell"); return []


def item_part(ctx, r):
    b, el = r.b, r.el; rid = r.get("reuseIdentifier"); ignored_configurations(ctx, r); r.kids |= {(v.tag, "contentView") for v in el}; r.kids.add(("size", "customSize"))
    for k in ("backgroundView", "selectedBackgroundView"): r.kids |= {(v.tag, k) for v in el if v.get("key") == k}
    return ([f("UIReuseIdentifier", "object", b.s(rid))] if rid is not None else []) + [f("UISystemBackgroundView", "nil"), f("UIContentConfigurationView", "nil"), f("UIContentView", "object", ctx.ids[ctx.kids(el)[0].get("id")])]


def alone(ctx, el):
    """A view at the top of a XIB that has translatesAutoresizingMaskIntoConstraints="NO": ibtool archives that, and no autoresizing mask of its own (mis1: 13 runs)."""
    return XIB[0] and not ctx.scene and el is ctx.root and el.get("translatesAutoresizingMaskIntoConstraints") == "NO" and el.tag not in ("tableViewCell", "tableViewCellContentView")


def pinned_content(el, cv):
    """Whether four constraints pin a collection view cell's content view to it: when the content view holds constraints (Ctx.kids moves those of an old cell there), and in a
    XIB always from iOS and tvOS 17.0 on (mis1: 36 runs)."""
    return XIB[0] and not older_than(17) and not VISION[0] or cv.find("constraints/constraint") is not None


def pins(ctx, o, cv):
    return [O("NSLayoutConstraint", f("NSFirstItem", "object", o), f("NSFirstAttributeV2", "int8", a), f("NSFirstAttribute", "int8", a), f("NSSecondItem", "object", cv), f("NSSecondAttributeV2", "int8", a),
              f("NSSecondAttribute", "int8", a), f("NSShouldBeArchived", "false"), f("NSLayoutIdentifier", "object", ctx.b.s("UIIBSystemGenerated"))) for a in (5, 6, 3, 4)]


def reusable_part(ctx, r):
    rid = r.get("reuseIdentifier")
    return [f("UIReuseIdentifier", "object", r.b.s(rid))] if rid is not None else []


def collection_part(ctx, r):
    b, el = r.b, r.el; lay = next((x for x in el if x.get("key") == "collectionViewLayout"), None); need(lay is not None, "a collection view without a layout"); r.kids |= {(lay.tag, "collectionViewLayout"), ("cells", None)}
    mode = r.pick("dataMode", {"prototypes": 0, "none": 1}, 0); protos = ctx.protos.get(el.get("id")) if isinstance(ctx.protos, dict) else None
    for v in el:
        if v.tag == "collectionReusableView": r.kids.add((v.tag, v.get("key")))
    for a in ("reorderingCadence", "allowsSelection", "allowsMultipleSelection", "allowsSelectionDuringEditing", "allowsMultipleSelectionDuringEditing", "remembersLastFocusedIndexPath", "dragInteractionEnabled", "selectionFollowsFocus"): r.get(a)  # not archived
    early = r.yes("prefetchingEnabled", not TV[0]); o = ctx.ids[lay.get("id")]; layout(ctx, lay, o)
    return scroll_part(r, [] if mode else [f("UIDelegate", "nil")]) + [f("UICollectionLayout", "object", o), f("UIAllowsUserInitiatedMultipleSelection", "false")] + (protos or []) + \
        [f("UICollectionViewPrefetchingEnabled", "false" if early else "true")] + ([] if TV[0] and r.yes("springLoaded") is not None else r.flag("UISpringLoaded", "springLoaded"))


def layout(ctx, el, o):
    """A collection view's layout. iOS leaves the default values out, tvOS writes the spacings and the item size always."""
    b = ctx.b; r = Reader(b, el); tv = TV[0]
    if el.tag == "collectionViewFlowLayout":
        size = {e.get("key"): (float(e.get("width")), float(e.get("height"))) for e in el.findall("size")}; r.kids |= {("size", k) for k in ("itemSize", "headerReferenceSize", "footerReferenceSize", "estimatedItemSize")}
        gap = {k: r.num(n, 0.0) for k, n in (("UIInteritemSpacing", "minimumInteritemSpacing"), ("UILineSpacing", "minimumLineSpacing"))}; ins = insets(r, "sectionInset"); item = size.get("itemSize", (0.0, 0.0))
        ref = r.pick("sectionInsetReference", {"contentInset": 0, "safeArea": 1, "layoutMargins": 2}, 0); r.get("sectionHeadersPinToVisibleBounds"); r.get("sectionFootersPinToVisibleBounds")
        o.fields = [f(k, "float", v) for k, v in gap.items() if tv or v != 10] + ([f("UIItemSize", "data", pt(*item))] if tv or item != (50.0, 50.0) else []) + \
            [f(k, "data", pt(*size[n])) for k, n in (("UIHeaderReferenceSize", "headerReferenceSize"), ("UIFooterReferenceSize", "footerReferenceSize")) if any(size.get(n, ()))] + \
            ([f("UISectionInset", "data", ins)] if ins and any(ins[1:]) else []) + ([f("UISectionInsetReference", "int8", ref)] if ref else []) + ([f("UIScrollDirection", "int8", 1)] if r.pick("scrollDirection", {"vertical": 0, "horizontal": 1}, 0) else [])
        about = (sys.float_info.max,) * 2 if r.yes("automaticEstimatedItemSize") else size.get("estimatedItemSize", (0.0, 0.0))
        if any(about): ctx.pairs.append((o, ns_value(b, "size", *about), "estimatedItemSize"))
    r.done()
    runtime_attributes(ctx, el, o); custom_class(ctx, el, o)


def opaque(c):
    """A colour with an alpha of 1. A system colour stays known as the base of the new one."""
    o = nameless(c, 1.0)
    if c.fields[0][0] == "UISystemColorName":
        o.fields[:0] = [f("UIDynamicModifiedBaseColor", "object", c), f("UIDynamicModifiedAlphaComponent", "double", 1.0), f("UIDynamicModifiedContrast", "int64", -1), f("UIDynamicModifiedProminence", "int64", -1)]
    return o


def picker_part(ctx, r):
    r.get("showsSelectionIndicator")  # not archived
    return [f("UIAllowSelectingCells", "false")]


def date_part(ctx, r):
    """A date picker. The minute interval of a pure date is 0, and a countdown starts at one interval."""
    b = r.b; mode = r.pick("datePickerMode", {"time": 0, "date": 1, "dateAndTime": 2, "countDownTimer": 3, "yearAndMonth": 2}, 2); step = int(r.get("minuteInterval", 0)); style = r.pick("style", {"automatic": 0, "wheels": 1, "compact": 2, "inline": 3}, 0)
    if mode == 1: step = 0
    for a in ("countDownDuration", "roundsToMinuteInterval"): r.get(a)
    r.child("timeZone", "timeZone"); now = r.yes("useCurrentDate", True); loc = r.child("locale", "locale")  # the zone is not archived
    when = {k: r.child("date", k) for k in ("date", "minimumDate", "maximumDate")}
    stamp = lambda t: b.colors.setdefault(("date", t), O("NSDate", f("NS.time", "double", t)))  # pickers share equal dates
    date = lambda key, k: [f(key, "object", stamp(float(when[k].get("timeIntervalSinceReferenceDate"))))] if when[k] is not None and mode != 3 else []
    part = control_part(r)
    if style == 2 and r.el.get("contentHorizontalAlignment", "center") == "center":  # a compact picker sits at the trailing edge by itself
        at = next((i for i, x in enumerate(part) if x[0] in ("UIPointerInteractionEnabled", "UIContextMenuIsPrimary", "UIToolTip")), len(part)); part.insert(at, f("UIContentHorizontalAlignment", "int8", 5))
    fixed_date = [f("UIDate", "object", stamp(clock()))] if DATED[0] and now and mode != 3 else date("UIDate", "date") if not now or XIB[0] else []
    return part + ([f("UIPickerStyle", "int8", style)] if style else []) + ([f("UIDatePickerMode", "int8", mode)] if mode != 2 else []) + \
        ([f("UILocale", "object", O("NSLocale", f("NS.identifier", "object", b.s(loc.get("localeIdentifier")))))] if loc is not None else []) + fixed_date + \
        ([f("UICountDownDuration", "float", 60.0 * step)] if mode == 3 and step else []) + date("UIMinimumDate", "minimumDate") + date("UIMaximumDate", "maximumDate") + ([ival("UIMinuteInterval", step)] if step != 1 else []) + \
        ([f("UIDatePickerUseCurrentDateDuringDecoding", "true")] if mode == 3 or fixed_date and not now else [])


# ---- runtime attributes and accessibility: lists of the nib's root object -----------------------------------------------------------------
TRAITS = {n: 1 << i for i, n in enumerate(("button", "link", "image", "selected", "playsSound", "keyboardKey", "staticText", "summaryElement", "notEnabled", "updatesFrequently", "searchField",
                                           "startsMediaSession", "adjustable", "allowsDirectInteraction", "causesPageTurn", "", "header"))}  # toggleButton and tabBar are not archived


def plain_num(v):
    """A number in a string such as {1, 2.5}."""
    return "%.17g" % v


def ns_value(b, kind, *v):
    n, text = {"point": (1, "{%s, %s}"), "size": (2, "{%s, %s}"), "rect": (3, "{{%s, %s}, {%s, %s}}")}[kind]
    return O("NSValue", f("NS.special", "int8", n), f(f"NS.{kind}val", "object", b.s(text % tuple(plain_num(x) for x in v))))


def runtime_attributes(ctx, el, o):
    b = ctx.b
    for a in el.findall("userDefinedRuntimeAttributes/userDefinedRuntimeAttribute"):
        kind, v = a.get("type"), a.find("*[@key='value']"); need(a.get("keyPath"), "a runtime attribute without a key path")
        if kind == "number" and v is not None: val = b.num(int(v.get("value")) if v.tag == "integer" else float(v.get("value")))
        elif kind == "boolean": val = b.num(int(a.get("value") == "YES"))
        elif kind == "string" and v is not None and v.tag == "mutableString": val = O("NSMutableString", f("NS.bytes", "data", (v.text or "").encode()))
        elif kind == "string" and a.get("value") is not None: val = b.s(a.get("value"))
        elif kind == "color": val = color_obj(b, v) if v is not None else sys_color(b, "blackColor", 0.0)
        elif kind in ("point", "size", "rect") and v is not None: val = ns_value(b, kind, *(float(v.get(k)) for k in {"point": ("x", "y"), "size": ("width", "height"), "rect": ("x", "y", "width", "height")}[kind]))
        elif kind == "range" and v is not None: val = O("NSValue", f("NS.special", "int8", 4), f("NS.rangeval.length", "object", b.num(int(v.get("length")))), f("NS.rangeval.location", "object", b.num(int(v.get("location")))))
        elif kind == "image" and a.get("value"): val = image_obj(b, a.get("value"), a.get("catalog"))
        elif kind == "nil": val = None
        else: raise ValueError(f"unsupported runtime attribute of type {kind}")
        ctx.pairs.append((o, val, a.get("keyPath")))


def unspoken(b, el):
    """The accessibility of a bar item: ibtool leaves it out, so that only its names are checked."""
    for a in el.findall("accessibility"):
        r = Reader(b, a); r.child("accessibilityTraits", "traits"); r.child("bool", "isElement")
        for k in ("hint", "identifier", "label"): r.get(k)
        r.done()


def accessibility(ctx, el, o):
    b, a = ctx.b, el.find("accessibility[@key='accessibilityConfiguration']")
    if a is None: return
    r = Reader(b, a); tr, on = r.child("accessibilityTraits", "traits"), r.child("bool", "isElement")
    texts = [f(k, "object", b.s(v)) for k, v in (("UIAccessibilityHint", r.get("hint")), ("UIAccessibilityIdentifier", r.get("identifier")), ("UIAccessibilityLabel", r.get("label"))) if v or v is not None and k != "UIAccessibilityIdentifier"]
    r.done(); names = [k for k, v in tr.attrib.items() if k != "key" and v == "YES"] if tr is not None else []
    need(all(n in TRAITS or n in ("none", "toggleButton", "tabBar") for n in names), f"unsupported accessibility trait {sorted(set(names) - set(TRAITS))}")
    ctx.access.append((el.get("id"), O("UIRuntimeAccessibilityConfiguration", f("UIAccessibileObject", "object", o), *texts,
                        *([f("UIAccessibilityTraits", "object", b.num(sum(TRAITS.get(n, 0) for n in names)))] if tr is not None else []),
                        *([f("UIIsAccessibilityElement", "object", b.num(int(on.get("value") == "YES")))] if on is not None else []))))


def spoken(ctx, root):
    """The ids of a nib's views in the order of its accessibility entries: a stack gives the last view first and lists its children. In a table or a cell they are listed last one
    first (232 of 232 nibs)."""
    inner = ("tableViewCell", "collectionViewCell", "collectionReusableView")

    def kids(el):
        if el.tag in inner[:2]:
            cv = [k for k in el if k.get("key") == "contentView" and k.tag.endswith("ContentView")]; ks = ctx.kids(el)
            return cv or (ks if not ks or ks[0].tag.endswith("ContentView") else ctx.kids(ks[0]))
        return ctx.kids(el) if el.tag == "tableViewCellContentView" else below(ctx, el)
    out = [root.get("id")]; todo = [(root, root.tag in inner)]
    while todo:
        el, last = todo.pop(); rows = el.tag == "tableView" and static(el); last = last or rows or el.tag in inner
        ks = el.findall("sections/tableViewSection") if rows else el.findall("cells/tableViewCell") if el.tag == "tableViewSection" else kids(el)
        if last: ks = ks[::-1]
        if not rows: out += [k.get("id") for k in ks]
        todo += [(k, last) for k in ks]
    return out


def pair_objects(ctx, objs):
    """The runtime attributes as archived objects, those of one object together. The objects are sorted by the decimal text of their number, which starts at 1 in the nib's list
    of objects (87 of 87 nibs): 10 comes before 2."""
    if XCODE27:
        parts = [ctx, *getattr(ctx, "parts", ())] if XIB[0] else []  # a XIB counts what is not installed last
        off = {id(o) for c in parts for i, o in c.ids.items() if not installed(i)} | {id(r["obj"]) for c in parts for rs in c.plans.values() for r in rs if r["excl"]}
        place = {id(o): n for n, o in enumerate([o for o in objs if id(o) not in off] + [o for o in objs if id(o) in off], 1)}; ctx.pairs.sort(key=lambda p: str(place.get(id(p[0]), 0)))
    return [O("UINibKeyValuePair", f("UIObject", "object", o), f("UIValue", "object", v) if v is not None else f("UIValue", "nil"), f("UIKeyPath", "object", ctx.b.s(k))) for o, v, k in ctx.pairs]


def default_font(b, what):
    """The font of a text element without a <fontDescription>."""
    if TV[0]: return font_of(b, ET.Element("fontDescription", {"style": "UICTFontTextStyleHeadline"}))
    return system_font(b, 17)


MODULE = [None]  # ibtool's --module


def class_name(el):
    """The runtime name of an element's custom class, or None. The name can be any text, a Swift name with dots or a generic one too."""
    cust = el.get("customClass")
    if not cust: return None
    mod = el.get("customModuleProvider") and MODULE[0] or el.get("customModule")  # any provider stands for the target's own module, which is what --module says
    return f"_TtC{len(mod.encode())}{mod}{len(cust.encode())}{cust}" if mod else cust


def custom_class(ctx, el, o):
    """A view with a custom class is archived as a class swapper, unless that is the class it has anyway."""
    name = class_name(el)
    if name in (None, o.cls): return
    o.fields += [f("UIClassName", "object", ctx.b.s(name)), f("UIOriginalClassName", "object", ctx.b.s(o.cls))]
    o.cls = "UIClassSwapper"


# ---- views of other frameworks ------------------------------------------------------------------------------------------------------------
# ibtool archives them with the defaults of its own stand-in classes. Measured: probes spec1 to spec5.
def yn(key, on):
    """A flag that is written whatever its value is."""
    return f(key, "false" if on else "true")


BLUR = {**{n: (0, None, i) for i, n in enumerate(("extraLight", "light", "dark", "extraDark"))}, "regular": (0, 4, 1), "prominent": (0, 5, 0),
        **{f"system{n}{end}": (at + i, auto if n != "ChromeMaterial" or auto is None else 5, style if n != "ChromeMaterial" or end == "Dark" else 0) for end, at, auto, style in (("", 6, 4, 1), ("Light", 11, None, 1), ("Dark", 16, None, 2))
           for i, n in enumerate(("UltraThinMaterial", "ThinMaterial", "Material", "ThickMaterial", "ChromeMaterial"))}}
VIBRANCY = {n: i for i, n in enumerate(("label", "secondaryLabel", "tertiaryLabel", "quaternaryLabel", "fill", "secondaryFill", "tertiaryFill", "separator"))}


def blur_keys(el, prefix):
    material, auto, style = Reader(None, el).pick("style", BLUR) or BLUR["extraLight"]
    return ([f(f"{prefix}MaterialStyle", "int8", material)] if material else []) + ([f(f"{prefix}AutomaticStyle", "int8", auto)] if auto else []) + [f(f"{prefix}Style", "int8", style)]


def effect_part(ctx, r):
    """A visual effect view. Its content view is no subview, and no effect stands for the regular blur."""
    r.kids |= {("view", "contentView"), ("glassEffect", None), ("glassContainerEffect", None)}; blur, vib = r.child("blurEffect"), r.child("vibrancyEffect"); cv = ctx.kids(r.el)
    if vib is not None:
        q = Reader(r.b, vib); under = q.child("blurEffect"); how = q.pick("style", VIBRANCY, 1); q.done(); blur = blur_keys(under if under is not None else ET.Element("blurEffect", style="regular"), "UIVibrancyEffectBlur")
        effect = O("UIVibrancyEffect", *([f("UIVibrancyEffectVibrancyStyle", "int8", how)] if blur[0][0].endswith("MaterialStyle") else []), *blur)
    else: effect = O("UIBlurEffect", *(blur_keys(blur, "UIBlurEffect") if blur is not None else [f("UIBlurEffectAutomaticStyle", "int8", 4), f("UIBlurEffectStyle", "int8", 1)]))
    return [f("UIVisualEffectViewEffect", "object", effect), f("UIVisualEffectViewGroupName", "nil"), f("UIVisualEffectViewContentView", "object", ctx.ids[cv[0].get("id")]) if cv else f("UIVisualEffectViewContentView", "nil")]


def web_part(ctx, r):
    """A WebKit view. ibtool fails without a configuration or without its preferences."""
    b = r.b; conf = r.child("wkWebViewConfiguration", "configuration"); need(conf is not None, "a web view without a configuration does not compile in ibtool")
    q = Reader(b, conf); prefs = q.child("wkPreferences", "preferences"); need(prefs is not None, "a web view configuration without preferences does not compile in ibtool"); w = Reader(b, prefs)
    media = q.child("audiovisualMediaTypes", "mediaTypesRequiringUserActionForPlayback"); found = q.child("dataDetectorTypes", "dataDetectorTypes")
    kinds = 127 if found is None or found.get("all") == "YES" else sum(1 << i for i, k in enumerate(("phoneNumber", "link")) if found.get(k) == "YES")
    need(found is None or not set(found.attrib) - {"key", "all", "none", "phoneNumber", "link"}, "data detectors of a web view other than phone numbers and links were not measured")
    for a in ("upgradeKnownHostsToHTTPS", "limitsNavigationsToAppBoundDomains", "defaultWebpagePreferences"): q.get(a)  # not archived
    for a in ("fraudulentWebsiteWarningEnabled", "textInteractionEnabled"): w.get(a)
    preferences = O("WKPreferences", f("minimumFontSize", "double", w.num("minimumFontSize", 0.0)), yn("javaScriptCanOpenWindowsAutomatically", w.yes("javaScriptCanOpenWindowsAutomatically")),
                    yn("javaScriptEnabled", w.yes("javaScriptEnabled", True)), yn("textInteractionEnabled", True), yn("shouldPrintBackgrounds", False)); w.done()
    asks = media is None or any(media.get(k) == "YES" for k in ("all", "audio", "video"))
    o = O("WKWebViewConfiguration", f("processPool", "object", O("WKProcessPool")), f("preferences", "object", preferences), f("userContentController", "object", O("WKUserContentController")),
          f("websiteDataStore", "object", O("WKWebsiteDataStore", yn("isDefaultDataStore", True))), yn("suppressesIncrementalRendering", q.yes("suppressesIncrementalRendering")),
          f("applicationNameForUserAgent", "object", b.s(q.get("applicationNameForUserAgent", ""))), yn("allowsAirPlayForMediaPlayback", q.yes("allowsAirPlayForMediaPlayback", True)), yn("drawsBackground", True),
          f("dataDetectorTypes", "int8", kinds), yn("allowsInlineMediaPlayback", q.yes("allowsInlineMediaPlayback")), yn("allowsInlineMediaPlaybackAfterFullscreen", False),
          yn("mediaTypesRequiringUserActionForPlayback", asks), f("selectionGranularity", "int8", q.pick("selectionGranularity", {"dynamic": 0, "character": 1}, 0)),
          yn("allowsPictureInPictureMediaPlayback", q.yes("allowsPictureInPictureMediaPlayback", True)), yn("ignoresViewportScaleLimits", q.yes("ignoresViewportScaleLimits")), f("dragLiftDelay", "int8", 0),
          *[yn(k, on) for k, on in (("textInteractionGesturesEnabled", True), ("longPressActionsEnabled", True), ("systemPreviewEnabled", False), ("shouldDecidePolicyBeforeLoadingQuickLookPreview", True),
                                    ("scrollToTextFragmentMarkingEnabled", True), ("multiRepresentationHEICInsertionEnabled", False), ("scrollToTextFragmentIndicatorEnabled", True))]); q.done()
    return [f("configuration", "object", o), yn("allowsBackForwardNavigationGestures", r.yes("allowsBackForwardNavigationGestures")), f("customUserAgent", "object", b.s(r.get("customUserAgent", ""))),
            yn("allowsLinkPreview", r.yes("allowsLinkPreview", True)), yn("findInteractionEnabled", r.yes("findInteractionEnabled"))]


MAP = {"standard": (0, "Standard", 0, 0), "satellite": (1, "Imagery", 0, 0), "hybrid": (2, "Hybrid", 0, 0), "satelliteFlyover": (3, "Imagery", 1, 0), "hybridFlyover": (4, "Hybrid", 1, 0), "mutedStandard": (5, "Standard", 0, 1)}


def map_part(ctx, r):
    """A map view: the old keys and the configuration that stands for them. A configuration in the document wins over the map type."""
    kind, family, high, muted = r.pick("mapType", MAP, MAP["standard"]); traffic = r.yes("showsTraffic"); conf = [(n, c) for n in ("Standard", "Hybrid", "Imagery") for c in [r.child(f"{n.lower()}MapConfiguration", "preferredConfiguration")] if c is not None]
    if conf:
        family, c = conf[0]; q = Reader(r.b, c); need(not traffic, "a map view that shows traffic beside its configuration was not measured"); traffic = q.yes("showsTraffic") if family != "Imagery" else False
        high = q.pick("elevationStyle", {"flat": 0, "realistic": 1}, 0); muted = q.pick("emphasisStyle", {"default": 0, "muted": 1}, 0) if family == "Standard" else 0; q.done()
        kind = {"Standard": 5 * muted, "Hybrid": 2 + 2 * high, "Imagery": 1 + 2 * high}[family]
    r.get("showsBuildings")  # not archived
    o = O(f"MK{family}MapConfiguration", f("MKMapConfigurationElevationStyle", "int8", high), yn("MKMapConfigurationShowsTraffic", traffic and family != "Imagery"), yn("MKMapConfigurationShowsHiking", False), yn("MKMapConfigurationShowsTopographicFeatures", False),
          f("MKMapConfigurationPointOfInterestFilter", "nil"), *([f("MKStandardMapConfigurationEmphasisStyle", "int8", muted)] if family == "Standard" else []))
    return [f("MKDelegate", "nil"), f("MKMapType", "int8", kind), yn("MKZoomEnabled", r.yes("zoomEnabled", True)), yn("MKScrollEnabled", r.yes("scrollEnabled", True)), yn("MKShowsUserLocation", r.yes("showsUserLocation")),
            yn("MKPitchEnabled", r.yes("pitchEnabled", True) and not TV[0]), yn("MKRotateEnabled", r.yes("rotateEnabled", True) and not TV[0]), yn("MKShowsBuildings", True), yn("MKShowsTraffic", traffic),
            yn("MKShowsCompass", r.yes("showsCompass", True)), yn("MKShowsScaleKey", r.yes("showsScale")), yn("MKShowsPointsOfInterest", r.yes("showsPointsOfInterest", True)), f("MKPointOfInterestFilter", "nil"),
            f("MKPreferredConfiguration", "object", o), f("MKPitchButtonVisibility", "int8", r.pick("pitchButtonVisibility", {"adaptive": 0, "hidden": 1, "visible": 2}, 1)), yn("MKShowsUserTrackingButton", r.yes("showsUserTrackingButton"))]


def scene_name(r):
    e = r.child("string", "sceneName"); own = r.get("sceneName"); return own if own is not None else None if e is None else e.text or ""


def scene_part(ctx, r):
    """A SceneKit view, also the one of ARKit. The background colour is archived twice."""
    for a in ("rendersContinuously", "showsStatistics", "temporalAntialiasingEnabled", "usesReverseZ", "wantsHDR", "antialiasingMode", "preferredFramesPerSecond", "automaticallyUpdatesLighting", "rendersCameraGrain", "rendersMotionBlur"): r.get(a)  # not archived
    r.kids.add(("sceneKitViewOptions", "options")); need(r.yes("loops", True), "a scene view that does not loop was not measured"); name = scene_name(r); back = r.child("color", "backgroundColor")
    return [yn("loops", True), yn("playing", r.yes("playing")), yn("autoenablesDefaultLighting", r.yes("autoenablesDefaultLighting")), yn("jitteringEnabled", r.yes("jitteringEnabled")), yn("temporalAntialiasingEnabled", False),
            yn("allowsCameraControl", r.yes("allowsCameraControl")), f("backgroundColor", "nil") if back is None else f("backgroundColor", "object", background(r.b, back, r.el)),
            f("ibSceneName", "nil") if name is None else f("ibSceneName", "object", r.b.s(name)), yn("ibWantsMultisampling", r.yes("wantsMultisampling")), f("ibPreferredRenderingAPI", "int8", 0)]


def sprite_part(ctx, r):
    """A SpriteKit view, also the one of ARKit."""
    for a in ("showsFPS", "showsNodeCount", "showsDrawCount", "showsPhysics", "showsFields", "showsQuadCount", "showsLargeContentViewer"): r.get(a)  # not archived
    rc = r.child("rect", "frame"); name = scene_name(r)
    if rc is None or not any(float(rc.get(k)) for k in ("x", "y", "width", "height")): rc = {"x": 0, "y": 0, "width": 1000, "height": 1000}
    return [f("_version", "int8", 1), f("_frame", "data", pt(*(float(rc.get(k)) for k in ("x", "y", "width", "height")))), f("_info", "object", r.b.arr([r.b.s("_ib_SceneName"), r.b.s(name)] if name is not None else [], "NSMutableDictionary")), f("_scene", "nil"),
            ival("_preferredFramesPerSecond", int(r.get("preferredFramesPerSecond", 60))), yn("_paused", r.yes("paused")), yn("_asynchronous", r.yes("asynchronous", True)), yn("_allowsTransparency", r.yes("allowsTransparency")),
            yn("_ignoresSiblingOrder", r.yes("ignoresSiblingOrder")), yn("_shouldCullNonVisibleNodes", r.yes("shouldCullNonVisibleNodes", True))]


PIXEL = {"Invalid": 0, "BGRA8Unorm": 80, "RGBA16Float": 80, "BGRA8Unorm_sRGB": 81, "BGRA10_XR": 552, "BGRA10_XR_sRGB": 553, "BGR10_XR": 554, "BGR10_XR_sRGB": 555}
DEPTH = {"Invalid": 0, "Depth32Float": 252, "Stencil8": 253, "Depth32Float_Stencil8": 260}


def metal_part(ctx, r):
    form = r.pick("colorPixelFormat", PIXEL, 80); c = r.child("color", "clearColor"); r.get("framebufferOnly"); r.get("presentsWithTransaction")  # neither is archived
    need(c is None or c.get("systemColor") or c.get("customColorSpace") in ("sRGB", "genericGamma22GrayColorSpace"), "a clear colour outside sRGB was not measured")
    if c is None: clear = (0.0,) * 4
    elif c.get("white"): clear = (float(c.get("white")),) * 3 + (float(c.get("alpha")),)
    elif c.get("red"): clear = tuple(float(c.get(k)) for k in ("red", "green", "blue", "alpha"))
    else:
        kind, *v = sys_colors()[c.get("systemColor")]; clear = tuple(v[:1] * 3 + v[1:] if kind == "gray" else v)
    clear = struct.pack("<4d", *clear)
    return [f("MTKViewNumberColorPixelFormatsCoderKey", "int8", 1), f("MTKViewColorPixelFormatArrayCoderKey", "data", struct.pack("<Q", form)), f("MTKViewDrawableAttachmentIndexCoderKey", "int8", 0), ival("MTKViewColorPixelFormatCoderKey", form),
            ival("MTKViewDepthStencilPixelFormatCoderKey", r.pick("depthStencilPixelFormat", DEPTH, 252)), ival("MTKViewSampleCountCoderKey", int(r.get("sampleCount", 1))),
            f("MTKViewClearColorCoderKey", "object", O("NSData", f("NS.bytes", "data", clear))), fval("MTKViewClearDepthCoderKey", r.num("clearDepth", 1.0)), ival("MTKViewClearStencilCoderKey", int(r.get("clearStencil", 0))),
            ival("MTKViewPreferredFramesPerSecondCoderKey", int(r.get("preferredFramesPerSecond", 60))), yn("MTKViewEnableSetNeedsDisplayCoderKey", r.yes("enableSetNeedsDisplay")), yn("MTKViewPausedCoderKey", r.yes("paused")),
            yn("MTKViewFramebufferOnlyCoderKey", True), yn("MTKViewPresentsWithTransactionCoderKey", False), yn("MTKViewAutoResizeDrawableCoderKey", r.yes("autoResizeDrawable", True))]


def gl_part(ctx, r):
    return [f("GLKViewDrawableColorFormatCoderKey", "int8", r.pick("drawableColorFormat", {"RGBA8888": 0, "RGB565": 1, "SRGBA8888": 2}, 0)), f("GLKViewDrawableDepthFormatCoderKey", "int8", r.pick("drawableDepthFormat", {"none": 0, "16": 1, "24": 2}, 0)),
            f("GLKViewDrawableStencilFormatCoderKey", "int8", r.pick("drawableStencilFormat", {"none": 0, "8": 1}, 0)), f("GLKViewDrawableMultisampleCoderKey", "int8", r.pick("drawableMultisample", {"none": 0, "4X": 1}, 0)),
            yn("GLKViewEnableSetNeedsDisplayCoderKey", r.yes("enableSetNeedsDisplay", True))]


def well_part(ctx, r):
    c, title = r.color("selectedColor"), r.get("title"); r.get("supportsEyedropper")  # not archived
    return control_part(r) + [f("UIColorWellColor", "nil") if c is None else f("UIColorWellColor", "object", c), yn("UIColorWellSupportsAlpha", r.yes("supportsAlpha", True)), f("UIColorWellTitle", "nil") if title is None else f("UIColorWellTitle", "object", r.b.s(title))]


def paste_part(ctx, r):
    show, corner = r.pick("displayMode", {"iconAndLabel": 0, "iconOnly": 1, "labelOnly": 2}, 0), r.pick("cornerStyle", {"dynamic": 0, "small": 1, "medium": 2, "large": 3, "capsule": 4, "fixed": -1}); r.get("imagePlacement")  # not archived
    show = show if r.get("cornerRadius") is None else show or 0; plain = not show and r.el.get("cornerRadius") is None  # the radius itself is not archived
    return control_part(r) + [f("UIPasteControlConfiguration", "object", O("_UIImmutablePasteControlConfiguration", f("UIPasteControlConfigurationDisplayMode", "int8", show), ival("UIPasteControlConfigurationCornerStyle", -2 if corner is None and (not plain or XIB[0] and not older_than(17)) else corner or 0),
                                f("UIPasteControlConfigurationBaseBackgroundColor", "nil"), f("UIPasteControlConfigurationBaseForegroundColor", "nil"), f("UIPasteControlConfigurationImagePlacement", "int8", 2),
                                fval("UIPasteControlConfigurationCornerRadius", 0.0))), f("UIPasteControlTarget", "nil")]


def location_part(ctx, r):
    """A location button. Its background and its tint are keys of its own."""
    icon, label = r.pick("icon", {"none": 0, "arrowFilled": 1, "arrowOutline": 2}, 0), r.pick("label", {"none": 0, "currentLocation": 1, "shareCurrentLocation": 4}, 0); back, tint = r.color("backgroundColor"), r.color("tintColor")
    return control_part(r) + [f("kCLLocationButtonVersion", "int8", 1), f("kCLLocationButtonIcon", "int8", icon), f("kCLLocationButtonLabel", "int8", label), fval("kCLLocationButtonCornerRadius", r.num("cornerRadius", 26.0)),
                              fval("kCLLocationButtonFontSize", r.num("fontSize", 0.0)), *[f(k, "nil") if c is None else f(k, "object", c) for k, c in (("kCLLocationButtonBackgroundColor", back), ("kCLLocationButtonTintColor", tint))]]


def old_web_part(ctx, r):
    """A UIWebView: ibtool still compiles it. Most of its attributes are not archived."""
    for a in ("allowsInlineMediaPlayback", "mediaPlaybackRequiresUserAction", "mediaPlaybackAllowsAirPlay", "suppressesIncrementalRendering", "keyboardDisplayRequiresUserAction", "paginationMode", "paginationBreakingMode",
              "gapBetweenPages", "pageLength", "allowsLinkPreview", "allowsPictureInPictureMediaPlayback"): r.get(a)
    e = r.child("dataDetectorType", "dataDetectorTypes"); kinds = 1 if e is None else sum(1 << i for i, k in enumerate(("phoneNumber", "link", "address", "calendarEvent")) if e.get(k) == "YES")
    need(e is None or not set(e.attrib) - {"key", "phoneNumber", "link", "address", "calendarEvent"}, "other data detectors of a UIWebView were not measured")
    return [f("UIDelegate", "nil")] + r.flag("UIScalesPageToFit", "scalesPageToFit") + ([f("UIDataDetectorTypes", "int8", kinds)] if kinds else [])


def reality_part(ctx, r):
    for a in ("environmentBackground", "automaticallyConfigureSession", "enableRaytracedShadows", "cameraMode"): r.get(a)  # not archived
    return [yn("EnableRaytracedShadows", False)]


CLASS_PART = {"window": lambda ctx, r: [f("UIResizesToFullScreen", "false")] if r.yes("resizesToFullScreen", not ARCHIVE[0]) else [], "visualEffectView": effect_part, "wkWebView": web_part, "webView": old_web_part, "mapView": map_part, "sceneKitView": scene_part, "arscnView": scene_part, "skView": sprite_part, "arskView": sprite_part, "mtkView": metal_part,
              "glkView": gl_part, "arView": reality_part, "roomCaptureView": lambda ctx, r: [yn("EnableDollhouse", False)], "colorWell": well_part, "pasteControl": paste_part,
              "clLocationButton": location_part, "control": lambda ctx, r: control_part(r), "view": None, "label": label_part, "segmentedControl": None, "slider": slider_part, "switch": switch_part, "activityIndicatorView": activity_part, "progressView": progress_part,
              "pageControl": page_part, "stepper": stepper_part, "textField": field_part, "textView": text_view_part, "scrollView": lambda ctx, r: scroll_part(r),
              "imageView": image_part, "stackView": stack_part, "button": button_part, "navigationBar": nav_bar_part, "tabBar": tab_bar_part, "toolbar": toolbar_part, "searchBar": search_part,
              "pickerView": picker_part, "datePicker": date_part, "containerView": None, "tableView": table_part, "refreshControl": refresh_part, "tableViewCell": cell_part, "tableViewCellContentView": cell_content_part,
              "collectionView": collection_part, "collectionViewCell": item_part, "collectionViewCellContentView": None, "collectionReusableView": reusable_part}


def general_fields(ctx, el, plans):
    """Fill the object of view element `el` and of what is below it."""
    b, o, t, vid = ctx.b, ctx.ids[el.get("id")], el.tag, el.get("id")
    r = Reader(b, el); kids = ctx.kids(el); ctx.plans = plans; pinned = t == "collectionViewCell" and pinned_content(el, kids[0])
    if pinned: ctx.pinned.add(kids[0].get("id"))
    if t == "tableView": table_ends(el)
    for k in kids: view_fields(ctx, k, plans)
    tvg, tvc = tv_guides(ctx, o) if (TV[0] and ctx.scene or LEGACY[0]) and t == "view" and el is ctx.root else ([], [])
    ctx.tvg = tvg
    line = [ctx.sep(vid)] if t == "tableViewCell" else []
    here = [ctx.ids[k.get("id")] for k in kids if installed(k.get("id"))]
    sub = [f("UISubviews", "object", b.arr(here + line + tvg))] if here or tvg or line else []
    held = tvc + (pins(ctx, o, ctx.ids[kids[0].get("id")]) if pinned else []) + [q["obj"] for q in plans.get(vid, []) if not q["excl"]]
    cons = [f("UIViewAutolayoutConstraints", "object", b.arr(held))] if held else []
    for g in ctx.lent:
        if ctx.guides[g] == vid: ctx.real_guide(g)
    lg = [ctx.real_guides[g] for g in ctx.real_guides if ctx.guides[g] == vid and g not in ctx.scroll_guides]; lg = [f("UIViewLayoutGuides", "object", b.arr(lg))] if lg else []
    tail = []
    if t == "visualEffectView": sub = []
    if t == "segmentedControl": sub, tail = segmented_fields(ctx, r)
    elif CLASS_PART[t]: tail = CLASS_PART[t](ctx, r)
    o.fields = view_part(ctx, r, sub, cons, lg, 18 if el is ctx.root and ctx.scene else 36, {"segmentedControl": "UISegmentedControlTintColor", "tabBar": None, "refreshControl": None}.get(t, "UITintColor")) + tail
    runtime_attributes(ctx, el, o)
    accessibility(ctx, el, o)
    custom_class(ctx, el, o)
    r.done()


def view_fields(ctx, el, plans):
    """Fill the object of view element `el` (and recurse); returns nothing, the object is in ctx.ids."""
    return general_fields(ctx, el, plans) if XCODE27 and el.tag in CLASS_PART else view_fields26(ctx, el, plans)


def view_fields26(ctx, el, plans):
    """view_fields for the shapes of the Xcode 26.0 fixtures."""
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
            zero = b.num(0)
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
        # 4.INIX-608 (CellCheck608): a top-level cell with selectionStyle none and a checkmark gets a _UISystemBackgroundView with a background configuration.
        # Two changed attributes, one sample: only the pair is supported.
        check = bool(ctx.top_cell) and (el.get("selectionStyle"), el.get("accessoryType")) == ("none", "checkmark") and el.find("color[@key='backgroundColor']") is None
        need(check or el.get("accessoryType") in (None, "disclosureIndicator"), "only no accessory or a disclosure indicator is supported (a checkmark: a top-level cell with selection style none)")  # enum 1: one sample
        sepy = h - 0.5
        only(el, ("key", "id", "clipsSubviews", "contentMode", "preservesSuperviewLayoutMargins", "selectionStyle", "indentationWidth", "indentationLevel",
                  "reuseIdentifier", "accessoryType", "hidesAccessoryWhenEditing", "textLabel", "detailTextLabel", "style", "rowHeight",
                  "customClass", "customModule", "customModuleProvider"), "tableViewCell")
        need(check or not ctx.top_cell or el.get("selectionStyle", "default") == "default", "a top-level cell's selection style other than default has one sample (with a checkmark)")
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
        plain = [f("UIDeepDrawRect", "false"), f("UIOpaque", "false"), f("UIAutoresizeSubviews", "false")]
        back, cellbg = f("UISystemBackgroundView", "nil"), []
        if check:
            white = sys_color(b, "tableCellPlainBackgroundColor", 1.0)
            cellbg = [f("UIBackgroundColor", "object", white), f("UIDidEncodeCompatibilityBackgroundColor", "false")]
            back = f("UISystemBackgroundView", "object", O("_UISystemBackgroundView", *geom(el), *plain, *sem, f("configurationAPI", "object", background_config(b, white, 0.0, 0.0, True, 1, 11))))
        o.fields = geom(el) + sub + ([f("UIBackgroundColor", "object", bgc)] if bgc else cellbg) + plain + \
            ([f("UIClipsToBounds", "false")] if el.get("clipsSubviews") == "YES" else []) + \
            ([f("UIViewPreservesSuperviewMargins", "false"), f("UIViewPreservesSpecificSuperviewMargins", "int8", 15)]
             if el.get("preservesSuperviewLayoutMargins") == "YES" else []) + sem + [
            *([f("UIReuseIdentifier", "object", b.s(el.get("reuseIdentifier")))] if el.get("reuseIdentifier") is not None else [])] + \
            ([f("UITableViewCellStyle", "int8", cstyle[el.get("style")])] if cstyle[el.get("style")] else []) + \
            ([f("UIIndentationLevel", "int8", int(el.get("indentationLevel")))] if el.get("indentationLevel") else []) + \
            ([f("UISelectionStyle", "int8", sel[el.get("selectionStyle")])] if sel[el.get("selectionStyle", "default")] is not None else []) + [
            *([f("UIAccessoryType", "int8", 3 if check else 1)] if el.get("accessoryType") else []),
            f("UIIndentationWidth", "float", float(el.get("indentationWidth")))] + \
            ([f("UISeparatorInset", "data", pt(0, inl, 0, 0))] if ins is not None else []) + \
            ([f("UITableCellBackgroundColorSet", "false")] if bgc else []) + [back,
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
BUTTON_STYLE = {"plain": (0, None), "borderless": (0, None), "gray": (1, (120 / 255, 120 / 255, 128 / 255, 0.16)), "tinted": (2, (0.0, 136 / 255, 1.0, 0.18)),
                "filled": (3, (0.0, 136 / 255, 1.0, 1.0))}


def tv_button_font(b):  # the tvOS system button title font: 29 pt medium, body text style category (one sample)
    return tv_font(b, 29.0)


def tv_font(b, size):
    """A default font of tvOS: medium, body text style category."""
    if ("tvfont", size) not in b.colors:
        n = b.s(".SFUI-Medium")
        attrs = b.arr([b.s("NSCTFontSizeCategoryAttribute"), b.num(3), b.s("NSCTFontUIUsageAttribute"),
                       b.s("UICTFontTextStyleBody"), b.s("NSFontSizeAttribute"), b.num(size)], "NSDictionary")
        desc = O("UIFontDescriptor", f("UIFontDescriptorAttributes", "object", attrs), f("UIFontDescriptorOptions", "int64", 2147517444))
        b.colors["tvfont", size] = O("UIFont", f("UIFontName", "object", n), f("UIFontDescriptor", "object", desc), f("UIFontPointSize", "double", size),
                               f("UIFontTextStyleForScaling", "nil"), f("UIFontPointSizeForScaling", "double", 0.0),
                               f("UIFontMaximumPointSizeAfterScaling", "double", 0.0), f("UIFontTraits", "int8", 0), f("UISystemFont", "false"),
                               f("NSName", "object", n), f("NSSize", "double", size))
    return b.colors["tvfont", size]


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
        g = ctx.legacy.get(ident[len("_UIViewController"):].lower()) or O("_UILayoutGuide")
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


def project_image(b, name):
    return O("UIImageNibPlaceholder", f("UIImageWidth", "float", 1.0), f("UIImageHeight", "float", 1.0), f("UIResourceName", "object", b.s(name)),
             f("UISystemSymbolResourceName", "nil"), f("UISymbolImageConfiguration", "nil"), f("UIResourceCatalogName", "nil"))


def symbol(b, name):
    """A system symbol image."""
    return O("UIImageNibPlaceholder", f("UIImageWidth", "float", 0.0), f("UIImageHeight", "float", 0.0), f("UIResourceName", "object", b.s(name)), f("UISystemSymbolResourceName", "object", b.s(name)),
             f("UISymbolImageConfiguration", "nil"), f("UIResourceCatalogName", "nil"))


def image_obj(b, name, catalog):
    if XCODE27 and catalog is None:  # one object per image and nib
        if name in STORED: name = "_IBBrokenImage_"
        if ("image", name) not in b.colors: b.colors["image", name] = project_image(b, name)
        return b.colors["image", name]
    if catalog is None:  # a project image (SplitStatic: "Logo" from the resources list, 250 x 40): ibtool compiles it as 1 x 1 by name
        return project_image(b, name)
    need(catalog == "system", "only system symbol images are supported (no image catalog has reference output)")
    if XCODE27 and name not in IMAGES: return image_obj(b, name, None)
    if XCODE27:  # one object per plain symbol and nib
        if ("symbol", name) not in b.colors: b.colors["symbol", name] = symbol(b, name)
        return b.colors["symbol", name]
    return symbol(b, name)


def background_config(b, colour, radius, stroke, stroked, style, style2):
    """A UIBackgroundConfiguration with no view, image or effect. stroked: the hasCustomized flags of the stroke colour and width (a button leaves them off)."""
    hc = lambda n, v=True: f("hasCustomized-" + n, "true" if v else "false")
    vals = [("customView", "nil", None), ("cornerRadius", "double", radius), ("maskedCorners", "int8", 15), ("backgroundColor", "object", colour),
            ("backgroundColorTransformerIdentifier", "int8", 0), ("visualEffect", "nil", None), ("visualEffectGroupName", "nil", None),
            ("visualEffectblurClippingMode", "int8", 0), ("image", "nil", None), ("imageContentMode", "int8", 0), ("backgroundInsets", "object", b.s("{0, 0, 0, 0}")),
            ("edgesAddingLayoutMarginsToBackgroundInsets", "int8", 0), ("strokeColor", "object", sys_color(b, "clearColor", 0.0, 0.0)),
            ("strokeColorTransformerIdentifier", "int8", 0), ("strokeWidth", "double", stroke), ("strokeOutset", "double", 0.0), ("strokeLocation", "int8", 0)]
    unflagged, off = ("visualEffectblurClippingMode", "strokeLocation"), () if stroked else ("strokeColor", "strokeWidth")
    val = lambda n, t, v: f(n, t) if t == "nil" else f(n, t, v)
    one, two = f("defaultStyle", "int8", style), f("defaultStyle_v2", "int8", style2)
    if XCODE27:  # Xcode 27 writes each key followed by its hasCustomized flag (a plain button, SEG-02 / DET / Buttons; CellCheck608)
        return O("UIBackgroundConfiguration", *[x for n, t, v in vals for x in [val(n, t, v)] + ([] if n in unflagged else [hc(n, n not in off)])], one, two)
    return O("UIBackgroundConfiguration", *[val(*x) for x in vals], two, one, *[hc(n, n not in off) for n in (
        "customView", "cornerRadius", "backgroundInsets", "edgesAddingLayoutMarginsToBackgroundInsets", "backgroundColor", "backgroundColorTransformerIdentifier",
        "visualEffect", "visualEffectGroupName", "image", "imageContentMode", "strokeColor", "strokeColorTransformerIdentifier", "strokeWidth", "strokeOutset", "maskedCorners")])


def button_config(b, bc):  # styles plain, gray, tinted, filled (4.INIX-119); medium size, tinted system blue
    style, tint = BUTTON_STYLE[bc.get("style")]
    only(bc, ("key", "style", "title", "image", "catalog"))
    clear = sys_color(b, "clearColor", 0.0, 0.0)
    if XCODE27 and tint:
        b.colors.pop(("rgb", None, *tint), None)  # Xcode 27 gives every button configuration its own tint object (Segues: two filled buttons)
    bgc = rgb_color(b, None, *tint) if tint else clear
    back = background_config(b, bgc, 17.0, 1.0, False, 0, 0)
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


def below(ctx, el):
    """The elements below `el`, with the storages of segues that can be previewed: an accessory's first, the other one after a cell's content view."""
    ks = below_view(ctx, el); a, z = ([ET.Element("previewing", id=k + el.get("id"))] if k + el.get("id") in ctx.peeks else [] for k in (PEEK + ACCESSORY_PEEK, PEEK)); n = int(el.tag in ("tableViewCell", "collectionViewCell"))
    return a + ks[:n] + z + ks[n:]


def below_view(ctx, el):
    """The elements below `el` in ibtool's order: what has a key by the key's name (a table's data source, refresh control, footer, header), then the subviews."""
    if el.tag == "tableView":
        ds = [ET.Element("dataSource", id=el.get("id") + "-dataSource")] if static(el) else []
        for d in ds: d.extend(el.findall("sections/tableViewSection"))
        return ds + el.findall("refreshControl[@key='refreshControl']") + ctx.kids(el)
    if el.tag == "previewing": return []
    if el.tag == "dataSource": return list(el)
    if el.tag == "tableViewSection": return el.findall("cells/tableViewCell")
    if el.tag == "tableViewCell" or el.tag == "collectionViewCell" and ctx.kids(el)[0].get("id") in ctx.unlisted:  # the cell gives the views in its content view too
        if el.find("listContentConfiguration") is not None: return []  # its content view is a UIListContentView that is not listed
        cv = ctx.kids(el)[0]; own = [k for role in ("detailTextLabel", "imageView", "textLabel") if el.get(role) for k in ctx.kids(cv) if k.get("id") == el.get(role)]
        return [cv] + own + [k for k in ctx.kids(cv) if k not in own]
    if el.tag == "tableViewCellContentView" or el.get("id") in ctx.unlisted: return []
    if el.tag == "collectionView": return el.findall("*[@key='collectionViewLayout']") + ctx.kids(el)
    if el.tag == "visualEffectView": return ctx.kids(el) + [k for cv in ctx.kids(el) for k in ctx.kids(cv)]  # and so does a visual effect view
    return ctx.kids(el) + ctx.items(el)


def listed_guides(ctx, el, top):
    """The layout guides that a view's turn lists. A plain view at the top of its nib lists one also when the document declares none."""
    ids = [g.get("id") for g in el.findall("viewLayoutGuide")]
    return [ownerless(ctx, i) for i in ids or ([el.get("id") + "-guide"] if top and SAFE[0] and el.tag in ("view", "collectionReusableView", "glkView", "scrollView", "stackView") else [])]


def walk(tops, mentions):
    """A nib's list of objects: breadth first. An object is listed when another one mentions it for the first time, and mentions others when its own turn comes: a view its
    layout guides, constraints, subviews and items, a constraint its two items. A node is (object, element or constraint record, listed or not)."""
    order, seen, queue = [], set(), []

    def put(node):
        if id(node[0]) in seen: return
        seen.add(id(node[0])); queue.append(node)
        if node[2]: order.append(node[0])
    for node in tops: put(node)
    for node in queue:
        for other in mentions(node): put(other)
    return order


def turn(ctx, node, top, held):
    """What a view or a constraint mentions. A cell's guides come after its content view and its own constraints last, a collection view's guides after its layout."""
    _, el, _ = node
    if el is None: return []
    if isinstance(el, dict):
        views = {v.get("id"): v for v in ctx.views} if any(el[k] in ctx.ids for k in ("i1", "i2")) else {}
        return [(ownerless(ctx, i), None, True) if i in ctx.guides and i not in ctx.legacy_ids else (ctx.ids[i], views[i], True) for i in (el["i1"], el["i2"]) if i in views or i in ctx.guides and i not in ctx.legacy_ids]
    guides = [(g, None, True) for g in listed_guides(ctx, el, top)]; kids = [(ctx.ids[k.get("id")], k, k.get("id") not in ctx.unlisted) for k in below(ctx, el)]
    if el.tag in ("tableViewCell", "collectionViewCell"): n = 1 if kids and kids[0][1].get("key") == "contentView" else 0; return kids[:n] + guides + kids[n:] + held
    n = int(el.tag == "collectionView"); copies, more = getattr(ctx, "bar_copies", {}).get(el.get("id"), ([], [])); extra = [(c, None, True) for c in copies]; after = [(c, None, True) for c in more]  # a bar's appearance copies and its item appearances
    return kids[:n] + guides + held + extra + kids[n:] + after  # a bar lists its copies before its items and the button appearances after them (measured)


def holders(plans):
    """{view id: the nodes of the constraints it holds}"""
    held = {}
    for recs in plans.values():
        for q in recs: held.setdefault(q["i1"] if q["itemown"] else q["decl"], []).append((q["obj"], q, True))
    return held


def object_order27(ctx, plans, root):
    """The document's objects as Xcode 27.0 lists them."""
    held = holders(plans); held.setdefault(root.get("id"), []).extend((o, None, True) for o in getattr(ctx, "tvg", []))
    return walk([(ctx.ids[root.get("id")], root, True)], lambda node: turn(ctx, node, node[1] is root, held.get(node[1].get("id"), []) if isinstance(node[1], ET.Element) else []))


def object_order(ctx, plans, root):
    """The encoder's list of IB objects: root, safe-area guides, the root's constraints, subviews, nested constraints."""
    rid = root.get("id")
    if XCODE27: return object_order27(ctx, plans, root)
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
    desc = [o for o in order[1:] if o.cls == "UILayoutGuide" or o.cls in CLASS.values()]
    # UIDescendants is an NSSet. Reproduce the captured enumeration for active
    # variations (SizeClasses). When all varied constraints are excluded by
    # default (Main), the capture keeps the layout guide first.
    if any(not r["excl"] for r in varied):
        desc.sort(key=lambda o: o.cls == "UILayoutGuide")
    desc.extend(r["obj"] for r in varied)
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


def root_object(b, top, objs, conns, traits, launch=False, ctx=None):
    e = b.empty("NSArray")
    place = {i: n for n, i in enumerate(getattr(ctx, "said", ()))}
    access, pairs = (b.arr(x, "NSArray") if x else e for x in (([o for _, o in sorted(ctx.access, key=lambda q: place.get(q[0], len(place)))], pair_objects(ctx, objs)) if ctx is not None else ((), ())))
    launch = launch or XCODE27  # Xcode 27 writes IBUINibLNEVersionKey into every UIKit nib (101 of 101 reference nibs)
    return O("NSObject", f("UINibTopLevelObjectsKey", "object", top), f("UINibObjectsKey", "object", b.arr(objs, "NSArray")),
             f("UINibConnectionsKey", "object", b.arr(conns, "NSArray") if conns else e), f("UINibVisibleWindowsKey", "object", e),  # none: the shared empty array (SplitStatic prototype cells)
             f("UINibAccessibilityConfigurationsKey", "object", access), f("UINibTraitStorageListsKey", "object", traits),
             f("UINibKeyValuePairsKey", "object", pairs), *([f("IBUINibLNEVersionKey", "int8", 1)] if launch else []))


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
    """The nib of a XIB: (bytes, objects)."""
    if XCODE27: return Xib27(xml_text).compile()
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
class InfoPlist(dict):
    """The Info.plist of a compiled UIKit storyboard: equal to a plain dict, and write_storyboardc writes it with binary(), ibtool's own bytes."""
    identifiers = frozenset()  # storyboard identifiers: one string object as a dictionary key and as the entry point

    def binary(self):
        """Core Foundation's layout (cfplist.py). A generated name is its own string object at every use. A storyboard identifier is one object as key and as
        entry point and another as nib name (3.INIX-570: SbId570S01..S10, short ones included, so none of them is a tagged pointer). The names in a
        reference to another storyboard can be tagged pointers, and are one object then (mo-hmukin, 9 documents)."""
        one = {i: cfplist.Own(i) for i in self.identifiers}
        key = lambda s: one.get(s) or cfplist.Own(s)
        top = [("UIViewControllerIdentifiersToNibNames", cfplist.Dict([(key(k), cfplist.Own(v)) for k, v in self["UIViewControllerIdentifiersToNibNames"].items()], True))]
        refs = self.get("UIViewControllerIdentifiersToExternalStoryboardReferences")
        if refs: top.append(("UIViewControllerIdentifiersToExternalStoryboardReferences", cfplist.Dict([(key(k), cfplist.Dict([(a, cfplist.Str(v)) for a, v in r.items()], True)) for k, r in refs.items()], True)))
        if "UIStoryboardDesignatedEntryPointIdentifier" in self: top.append(("UIStoryboardDesignatedEntryPointIdentifier", key(self["UIStoryboardDesignatedEntryPointIdentifier"])))
        return cfplist.write(cfplist.Dict(top + [("UIStoryboardVersion", self["UIStoryboardVersion"])], True))


class Storyboard:
    def __init__(self, xml_text):
        self.root = ET.fromstring(xml_text)
        set_device(self.root)
        TV[0] = self.root.get("type") == "com.apple.InterfaceBuilder.AppleTV.Storyboard"
        need(self.root.get("type") != "com.apple.InterfaceBuilder.WatchKit.Storyboard",
             "a WatchKit storyboard (watchOS interface controllers) is not compiled on Linux: no ibtool reference for one exists yet (3.INIX-570 follow-up)")
        need(TV[0] and self.root.get("targetRuntime") == "AppleTV"
             or self.root.get("type") == "com.apple.InterfaceBuilder3.CocoaTouch.Storyboard.XIB" and self.root.get("targetRuntime") in ("iOS.CocoaTouch", "iOS.CocoaTouch.iPad"),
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
            need(not TV[0] or XCODE27, "a tvOS storyboard without a design device has no reference output")
            for c in self.ctrls.values() if not TV[0] else ():  # the one tvOS canvas is what the frames say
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
        return _safe_nib_name(c.get("storyboardIdentifier") or f"{CTRL[c.tag]}-{c.get('id')}")

    def own_nib(self, cid):
        """whether controller cid gets a nib of its own: not nested in a container, or reached by a segue, or named by a storyboard identifier"""
        return cid not in self.nested or cid in self.dest or cid in self.ided

    def view_el(self, c):
        return c.find("*[@key='view']")

    def view_nib_name(self, c):
        v = self.view_el(c)
        return _safe_nib_name(f"{c.get('id')}-view-{v.get('id')}") if v is not None else None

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
        return finish(b, root_object(b, top, px + order, outs + co + [fv] + evs, traits, lne, ctx))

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
        entry = self.root.get("initialViewController")
        order = cfplist.walk([c for c in [entry, *(i for i in self.ctrls if i in self.ided)] if c in self.ctrls],
                             lambda c: [s.get("destination") for s in self.ctrls[c].iter("segue") if s.get("destination") in self.ctrls])
        names = [self.nib_name(self.ctrls[cid]) for cid in order if cid in self.reach and self.own_nib(cid)]
        info = InfoPlist({"UIViewControllerIdentifiersToNibNames": {v: v for v in names}, "UIStoryboardVersion": 1})
        info.identifiers = frozenset(self.ctrls[i].get("storyboardIdentifier") for i in self.ided)
        if entry in self.ctrls:
            info["UIStoryboardDesignatedEntryPointIdentifier"] = self.nib_name(self.ctrls[entry])
        return info


# ---- storyboards of Xcode 27.0 (mo-hmukin) -----------------------------------------------------------------------------------------------
# One assembler for every scene. Its rules were fitted to 7,136 nibs of real ibtool 27.0, random connection documents among them:
# - A connection lives in the nib of its deepest end (cell nib, view nib, controller nib). An end outside that nib is an "UpstreamPlaceholder-N".
# - A nib lists outlet collections, then outlets, then events. Outlets go by label, events by event mask and label; ties by class names, then by the walk of
#   Story27.walk.
GESTURE = {"tapGestureRecognizer": "UITapGestureRecognizer", "pinchGestureRecognizer": "UIPinchGestureRecognizer", "rotationGestureRecognizer": "UIRotationGestureRecognizer",
           "swipeGestureRecognizer": "UISwipeGestureRecognizer", "panGestureRecognizer": "UIPanGestureRecognizer", "screenEdgePanGestureRecognizer": "UIScreenEdgePanGestureRecognizer",
           "pongPressGestureRecognizer": "UILongPressGestureRecognizer"}
EVENT27 = {**EVENT, "allEditingEvents": 0, "editingDidBegin": 1 << 16, "editingChanged": 1 << 17, "editingDidEnd": 1 << 18, "editingDidEndOnExit": 1 << 19}
SEGUE = {"show": "Show", "showDetail": "Show", "presentation": "Presentation", "popoverPresentation": "PopoverPresentation", "custom": "", "push": "Push", "modal": "Modal", "embed": "Embed", "unwind": "Unwind",
         "popover": "Popover", "replace": "Replace"}
PRESENT27 = {"fullScreen": 0, "pageSheet": 1, "formSheet": 2, "currentContext": 3, "custom": 4, "overFullScreen": 5, "overCurrentContext": 6, "popover": 7, "automatic": -2, "none": 0}
TRANSITION27 = {"coverVertical": 0, "flipHorizontal": 1, "crossDissolve": 2, "partialCurl": 3}
EDGE = {"top": 1, "left": 2, "bottom": 4, "right": 8}
PEEK, ACCESSORY_PEEK, REGISTRANT = "peek:", "accessory:", "registrant:"  # the ids of the storages and of the registrant of a view whose segue can be previewed
FRONT = ("AR", "AV", "CL", "GL", "MK", "MT", "PD", "PH")  # classes whose names sort before Interface Builder's proxies: such a view stands before the File's Owner (5 classes measured)
UNARCHIVED = ("accessoryView", "editingAccessoryView", "backgroundView", "selectedBackgroundView", "multipleSelectionBackgroundView")  # views of a cell that ibtool leaves out
DISPLAY = {"secondaryOnly": 1, "beside": 2, "over": 3, "twoBeside": 4, "twoOver": 5, "twoDisplace": 6}  # ibtool leaves every other name out
UNSENT = ("menuActionTriggered", "allEvents", "allTouchEvents")  # events whose actions ibtool leaves out
XIB_TYPE = (("com.apple.InterfaceBuilder3.CocoaTouch.XIB", "iOS.CocoaTouch"), ("com.apple.InterfaceBuilder3.CocoaTouch.iPad.XIB", "iOS.CocoaTouch.iPad"), ("com.apple.InterfaceBuilder.AppleTV.XIB", "AppleTV"))
SAFE = [True]  # the document uses safe areas
TARGET = [None]  # ibtool's --minimum-deployment-target; None for visionOS, which counts its versions anew
VISION = [False]  # ibtool's --platform is xros or xrsimulator
FO, FR, SP = "<FO>", "<FR>", "<SP>"  # the File's Owner, the first responder and a controller's own storyboard placeholder


def edges(e):
    return sum(v for k, v in EDGE.items() if e.get(k) == "YES")


def recogniser(ctx, el, o):
    """Fill the object of a gesture recogniser."""
    r = Reader(ctx.b, el); kind = GESTURE[el.tag]; tv = TV[0]; press = el.tag == "pongPressGestureRecognizer"; name = lambda k: f"{kind}.{k}"
    taps, touches = int(r.get("numberOfTapsRequired", 1)), int(r.get("numberOfTouchesRequired", 1)); one = lambda k, v, n: [ival(k, v)] if v != n else []
    out = r.off_flag("UIGestureRecognizer.disabled", "enabled") + r.off("UIGestureRecognizer.cancelsTouchesInView", "cancelsTouchesInView") + r.flag("UIGestureRecognizer.delaysTouchesBegan", "delaysTouchesBegan") + \
        r.off("UIGestureRecognizer.delaysTouchesEnded", "delaysTouchesEnded") + [f("UIGestureRecognizer.allowedTouchTypes", "int8", 0 if tv and (press or el.tag == "tapGestureRecognizer") else 11 if el.tag == "screenEdgePanGestureRecognizer" else 15)]
    r.get("requiresExclusiveTouchType"); out.append(f("UIGestureRecognizer.requiresExclusiveTouchType", "true" if el.get("requiresExclusiveTouchType" if XIB[0] else "delaysTouchesEnded") == "NO" else "false"))  # in a storyboard it follows the other one, not its own attribute
    if el.tag == "tapGestureRecognizer" or press:
        n = [ival("UITapRecognizer.numberOfTapsRequired", taps)] if taps != 1 or press and el.get("numberOfTapsRequired") is None else []
        out.append(f(name("_imp"), "object", O("UITapRecognizer", *([ival("UITapRecognizer.numberOfTapsRequired", 0 if press and el.get("numberOfTapsRequired") is None else taps)] if n else []), *one("UITapRecognizer.numberOfTouchesRequired", touches, 1))))
        if press:
            out += one(name("numberOfTouchesRequired"), touches, 1) + [fval(name("minimumPressDuration"), v) for v in [r.num("minimumPressDuration", 0.5)] if v != 0.5] + [fval(name("allowableMovement"), v) for v in [r.num("allowableMovement", 10.0)] if v != 10]
    elif el.tag == "swipeGestureRecognizer":
        out += one(name("numberOfTouchesRequired"), touches, 1) + one(name("direction"), r.pick("direction", {"right": 1, "left": 2, "up": 4, "down": 8}, 1), 1)
    elif el.tag == "panGestureRecognizer":
        low, high = int(r.get("minimumNumberOfTouches", 1)), r.get("maximumNumberOfTouches")
        out += one(name("minimumNumberOfTouches"), low, 1) + ([ival(name("maximumNumberOfTouches"), int(high))] if high is not None else []) + [f(name("allowedScrollTypesMask"), "int8", r.pick("allowedScrollTypesMask", {}, 0))]
    elif el.tag == "screenEdgePanGestureRecognizer":
        e = r.child("rectEdge", "edges"); r.get("minimumNumberOfTouches")
        out += [f("UIPanGestureRecognizer.allowedScrollTypesMask", "int8", 0)] + [f("UIScreenEdgePanGestureRecognizer.edges", "int8", edges(e) if e is not None else 0)]
    else: r.get("scale"), r.get("rotation")  # not archived
    r.done(); o.fields = out
    runtime_attributes(ctx, el, o); custom_class(ctx, el, o)


class SceneCtx(Ctx):
    """The objects of a controller nib. A loose view has a context of its own, whose objects are added here."""

    def __init__(self, b):
        self.b, self.root, self.ids, self.vc, self.proxies = b, None, {}, None, []
        self.guides, self.real_guides, self.cons, self.views = {}, {}, [], []
        self.seps, self.cell_labels, self.refresh, self.top_level, self.top_cell, self.protos = {}, {}, None, False, False, {}; self.lent = []
        self.scroll_guides, self.unlisted, self.pairs, self.access, self.plans, self.owned, self.held, self.styled, self.held_ids, self.peeks = {}, set(), [], [], {}, {}, {}, set(), {}, {}

    def adopt(self, sub, plans):
        sub.plans = plans; self.held_ids.update(sub.held_ids)
        self.ids.update(sub.ids); self.pairs += sub.pairs; self.access += sub.access; self.unlisted |= sub.unlisted
        for i, nodes in holders(plans).items(): self.held.setdefault(i, []).extend(nodes)
        self.subs = getattr(self, "subs", {}); self.subs.update({v.get("id"): sub for v in sub.views})


class Kids(Ctx):
    """Only the child helpers of a context: for a walk over elements whose objects are in another nib."""

    def __init__(self): self.unlisted, self.styled, self.peeks = set(), set(), {}


class Rec:
    """One connection of the document: kind 0 a collection, 1 an outlet, 2 an event."""

    def __init__(self, kind, label, src, dst, mask=None, segue=False, extra=()):
        self.kind, self.label, self.src, self.dst, self.mask, self.segue, self.extra = kind, label, src, dst, mask, segue, extra


class Story27:
    view_el, view_nib_name = Storyboard.view_el, Storyboard.view_nib_name

    def nib_name(self, c): return _safe_nib_name(c.get("storyboardIdentifier") or f"{CTRL27.get(c.tag, 'UIViewController')}-{c.get('id')}")

    def __init__(self, xml_text):
        ARCHIVE[0] = False; XIB[0] = False  # before the device
        self.root = root = parsed(xml_text); unique(root); known(root); available(root); modern(root); frames(root); set_device(root); untinted(root); localise(root); bake(root); kind, runtime = root.get("type"), root.get("targetRuntime")
        TV[0] = kind == "com.apple.InterfaceBuilder.AppleTV.Storyboard"; TINT[0] = root.find("color[@key='tintColor']"); LEGACY[0] = False; SAFE[0] = root.get("useSafeAreas") == "YES"
        need(kind != "com.apple.InterfaceBuilder.WatchKit.Storyboard", "a WatchKit storyboard is compiled by watchsb.py"); launch_rules(root)
        for c in root.iter("navigationController"):  # one without a bar gets a plain one
            if c.find("navigationBar[@key='navigationBar']") is None: c.append(ET.Element("navigationBar", key="navigationBar", id=c.get("id") + "-navigationBar", contentMode="scaleToFill", insetsLayoutMarginsFromSafeArea="NO"))
        need(TV[0] and runtime == "AppleTV" or kind == "com.apple.InterfaceBuilder3.CocoaTouch.Storyboard.XIB" and runtime in ("iOS.CocoaTouch", "iOS.CocoaTouch.iPad"), "only iOS and tvOS storyboards are supported")
        self.ctrls, self.scene, self.loose, self.nested, self.stands = {}, {}, {}, {}, {}
        for scene in root.findall("scenes/scene"):
            objs = scene.findall("objects/*"); mine = [c for c in objs if c.tag in CTRL27 or c.tag == "viewControllerPlaceholder"]
            need(all(c in mine for c in objs if c.tag.endswith("Controller")) and len(mine) == 1, f"a scene with {[c.tag for c in objs if c.tag.endswith('Controller')]}")
            c = mine[0]; cid = c.get("id"); self.ctrls[cid], self.scene[cid] = c, scene
            self.loose[cid] = [o for o in objs if o is not c and o.tag not in ("placeholder", "exit")]
            for rc in c.findall("refreshControl[@key='refreshControl']"): c.remove(rc); self.view_el(c).append(rc)  # the table view archives it
            for o in objs:
                if o.tag in ("placeholder", "exit"): self.stands[o.get("id")] = FR if o.get("placeholderIdentifier") == "IBFirstResponder" else o.tag
        self.kids_of = {cid: self.children(c) for cid, c in self.ctrls.items()}
        for cid, ch in self.kids_of.items():
            for _, k in ch: self.nested[k] = cid
        self.dest = {s.get("destination") for s in root.iter("segue") if s.get("kind") != "relationship"}
        self.ided = {cid for cid, c in self.ctrls.items() if c.get("storyboardIdentifier")}
        self.made_by = {s.get("destination") for s in root.iter("segue") if s.get("destinationCreationSelector")}
        todo, self.reach = [root.get("initialViewController")] + sorted(self.ided), set()
        while todo:
            cid = todo.pop()
            if cid in self.reach or cid not in self.ctrls: continue
            self.reach.add(cid); todo += [s.get("destination") for s in self.scene[cid].iter("segue")]
        self.sizes(); self.mark()

    RELATION = {"navigationController": ("rootViewController",), "tabBarController": ("viewControllers",),
                "splitViewController": ("masterViewController", "supplementaryViewController", "detailViewController", "compactViewController")}

    def children(self, c):
        """[(relationship, id)] of a container's children, in the order of its class."""
        rel = [(s.get("relationship"), s.get("destination")) for s in c.findall("connections/segue[@kind='relationship']")]; known = self.RELATION.get(c.tag, ())
        need(all(r in known for r, _ in rel), f"unsupported relationship {[r for r, _ in rel]} of <{c.tag}>"); need(all(d in self.ctrls or True for _, d in rel), "")
        return sorted(rel, key=lambda x: known.index(x[0]))

    def own_nib(self, cid): return cid not in self.nested or cid in self.dest or cid in self.ided or cid == self.root.get("initialViewController")

    # ---- sizes ------------------------------------------------------------------------------------------------------
    def sizes(self):
        """Give each controller's root view its size, a freeform one or the device's. Below target 17.0 and on visionOS it loses its place. An embedded one takes its
        container's size, but not on tvOS and visionOS. visionOS takes a freeform size on to the device, and sizes the loose views of a scene as well (visz, visz2: 75 runs)."""
        d = device_of(self.root)
        for c in self.ctrls.values():
            v = self.view_el(c); free, r = c.find("size[@key='freeformSize']"), None if v is None else v.find("rect[@key='frame']")
            if r is None: continue
            if older_than(17) or VISION[0]: r.set("x", "0.0"); r.set("y", "0.0")
            if free is not None: resize(v, float(free.get("width")), float(free.get("height")), VISION[0])
            if free is None or VISION[0]: screen(v, d, True, free is not None)
        for v in [v for objs in self.loose.values() for v in objs if v.tag in SCREENS and v.find("rect[@key='frame']") is not None] if VISION[0] else (): screen(v, d, True, True)
        for c in self.ctrls.values() if not TV[0] and not VISION[0] else (): self.embed(c, ())

    def embed(self, c, path):
        """Give the controllers embedded in c's view the sizes of their container views."""
        v = self.view_el(c); path += (c,)
        for box in v.iter("containerView") if v is not None else []:
            r = box.find("rect[@key='frame']")
            for s in box.findall("connections/segue[@kind='embed']") if r is not None else []: self.fit(self.ctrls.get(s.get("destination")), float(r.get("width")), float(r.get("height")), path)

    def fit(self, c, w, h, path):
        """Give one embedded controller its size, a container's children too."""
        if c is None or c in path: return
        v = self.view_el(c)
        if v is not None and v.find("rect[@key='frame']") is not None and c.find("size[@key='freeformSize']") is None: resize(v, w, h)
        for _, k in self.kids_of[c.get("id")]: self.fit(self.ctrls.get(k), w, h, path + (c,))
        self.embed(c, path); into = [s.get("destination") for s in self.root.iter("segue")]
        for s in c.iter("segue"):  # what it pushes appears in the same container (6 measured controllers, each with one way in)
            if s.get("kind") in ("push", "show") and into.count(s.get("destination")) == 1: self.fit(self.ctrls.get(s.get("destination")), w, h, path + (c,))

    # ---- which nib holds what ---------------------------------------------------------------------------------------
    def mark(self):
        """home: object id -> its nib, ("ctl", id), ("view", id) or ("cell", id). up: nib -> the nib around it. recs: nib -> its connections."""
        self.home, self.up, self.recs, self.cls, self.el, self.cells = {}, {}, {}, {}, {}, {}; self.segs = {cid: [] for cid in self.ctrls}; self.gone = set(); self.peeks = {}

        def put(el, n, cls):
            i = el.get("id")
            need(i not in self.home, f"the object id {i} twice")
            if i is not None: self.home[i], self.cls[i], self.el[i] = n, cls, el

        def tree(el, n):
            t = el.tag; put(el, n, CLASS27.get(t) or ITEM.get(t) or LAYOUT.get(t) or "")
            for c in el.findall("constraints/constraint"):
                if c.get("id") is not None: put(c, n, "NSLayoutConstraint")
            if t == "tableViewCell":
                for role in ("textLabel", "detailTextLabel"):
                    if el.get(role): styled.add(el.get(role))
            protos = [c for g in ("prototypes", "cells") for c in el.findall(f"{g}/*")] if t in ("tableView", "collectionView") else []
            if t == "collectionView": protos += el.findall("collectionReusableView")
            for c in protos:
                if c.get("reuseIdentifier") is None or XIB[0]: self.gone.update(e.get("id") for e in c.iter()); continue  # a cell without a reuse identifier is not archived, nor is one of a XIB
                m = ("cell", c.get("id")); self.up[m] = n; self.cells.setdefault(n, []).append(c); tree(c, m)
            if static(el):
                for s in el.findall("sections/tableViewSection"):
                    put(s, n, "UITableViewSection")
                    for c in s.findall("cells/tableViewCell"): tree(c, n)
            for k in el:
                if k.tag in ("subviews", "items", "leftBarButtonItems", "rightBarButtonItems", "toolbarItems"):
                    for q in k: tree(q, n)
                elif k.get("key") not in UNARCHIVED and k.tag != "collectionReusableView" and (k.tag in CLASS27 or k.tag in ITEM or k.tag in LAYOUT): tree(k, n)
        styled = set()
        for cid, c in self.ctrls.items():
            n = ("ctl", "" if XIB[0] else cid); v = self.view_el(c); put(c, n, "UIStoryboardViewControllerPlaceholder" if c.tag == "viewControllerPlaceholder" else CTRL27[c.tag])
            if v is not None and XIB[0]: tree(v, n)  # a XIB holds the view in the same nib
            elif v is not None: self.up[("view", cid)] = n; tree(v, ("view", cid))
            for k in c:
                if k is not v and (k.tag in ITEM or k.tag in ("navigationBar", "tabBar", "toolbar")): tree(k, n)
                elif k.tag == "toolbarItems":
                    for q in k: tree(q, n)
        for cid, objs in self.loose.items():
            for o in objs:
                if self.ctrls.get(o.get("id")) is o: continue
                need(o.tag in CLASS27 or o.tag in ITEM or o.tag in GESTURE or o.tag in ("customObject", *LAYOUT), f"unsupported top-level <{o.tag}>")
                if o.tag in GESTURE or o.tag == "customObject": put(o, ("ctl", cid), GESTURE.get(o.tag, "UICustomObject"))
                else: tree(o, ("ctl", cid))
        for i in styled: self.cls[i] = "UITableViewLabel"
        for cid in self.ctrls if not XIB[0] else (): self.connect(cid)

    def deepest(self, *ids):
        """The nib that holds a connection between these objects."""
        n = None
        for i in ids:
            h = self.home.get(i)
            if h is None: continue  # a proxy
            if n is None or n in self.above(h): n = h
            else: need(h == n or h in self.above(n), "a connection between two prototype cells was not measured")
        return n

    def above(self, n):
        out = []
        while n in self.up: n = self.up[n]; out.append(n)
        return out

    def reachable(self, src, dst):
        """Interface Builder rejects an outlet from outside to an object of a prototype cell."""
        there, here = self.home.get(dst), src if isinstance(src, tuple) else self.home.get(src)
        need(there is None or there[0] != "cell" or here is not None and (here == there or there in self.above(here)), f"an outlet to {dst}, which is in a prototype cell: Interface Builder rejects it")

    def connect(self, cid):
        """Read the connections of one scene."""
        self.read(self.scene[cid], self.home[cid], self.ctrls[cid], cid)

    def read(self, scope, me, c=None, cid=None):
        """Read the connections of the elements in `scope`, a scene or a XIB's objects, whose nib is `me`."""
        colls = {}; near = {e.get("id") for e in scope.iter()} | {FO, FR}

        def add(n, rec): self.recs.setdefault(n, []).append(rec)
        for el in scope.iter():
            src = self.stands.get(el.get("id"), el.get("id")); cs = el.findall("connections/*")
            if not cs or src not in self.home and src != FO: continue
            pushed = any(s.tag == "segue" and s.get("kind") != "relationship" for s in cs) and (el.tag in ITEM or el.tag in GESTURE)  # a segue replaces the action
            for k in cs:
                dst = self.stands.get(k.get("destination"), k.get("destination"))
                if k.tag != "segue" and dst not in near and dst in self.home: continue  # an object of another scene: ibtool leaves the connection out
                if k.tag in ("outlet", "outletCollection"): self.reachable(src, dst)
                if k.tag == "outlet":
                    only(k, ("property", "destination", "id"), "outlet")
                    if dst == FR: continue
                    if dst in self.home or dst == FO: add(self.deepest(src, dst) or me, Rec(1, k.get("property"), src, dst))
                    else: need(dst in self.gone, f"an outlet to {dst}, which is no object of this scene")
                elif k.tag == "outletCollection":
                    only(k, ("property", "destination", "id", "collectionClass", "appends"), "outletCollection"); need(dst in self.home or dst == FO, f"an outlet collection with {dst}")
                    n = self.deepest(src, dst) or me; key = (src, k.get("property"), n)
                    if key not in colls: colls[key] = Rec(0, k.get("property"), src, [], extra=(k.get("collectionClass") or "NSArray", k.get("appends") == "YES")); add(n, colls[key])
                    colls[key].dst.append(dst)
                elif k.tag == "action":
                    only(k, ("selector", "destination", "eventType", "id"), "action")
                    if pushed or k.get("eventType") in UNSENT: continue
                    ev = k.get("eventType"); need(ev is None or ev in EVENT27, f"unsupported event {ev}"); need(ev is not None or el.tag in ITEM or el.tag in GESTURE, "an action without an event")
                    need(dst in self.home or dst in (FR, FO), f"an action to {dst}, which is not in the document")
                    add(self.deepest(src, dst), Rec(2, k.get("selector"), src, dst, EVENT27[ev] if ev else None))
                elif k.tag == "segue":
                    need(c is not None, "a segue in a XIB")
                    if k.get("kind") == "relationship" or el.tag == "panGestureRecognizer": continue
                    need(el.tag not in GESTURE or el.tag == "tapGestureRecognizer", f"a segue of a <{el.tag}> was not measured")
                    need(el is c or not any(q is not k and q.get("kind") != "relationship" and q.get("trigger") == k.get("trigger") for q in el.findall("connections/segue")), "two segues of one view with the same trigger were not measured")
                    if k.get("popoverAnchorView"): self.reachable(("ctl", cid), k.get("popoverAnchorView"))
                    t = "seg:" + k.get("id"); self.home[t] = me; self.segs[cid].append((el, k)); self.cls[t] = self.segue_class(k)
                    if k.find("segue") is not None: self.peek(el, k, cid, add)
                    if el is c: pass
                    elif k.get("kind") == "embed": add(self.home[src], Rec(1, "containerView", t, src, segue=True))
                    elif el.tag in ("tableViewCell", "collectionViewCell"): add(self.home[src], Rec(1, ("accessoryAction" if k.get("trigger") == "accessoryAction" else "selection") + "SegueTemplate", src, t, segue=True))
                    elif el.tag in ITEM or el.tag in GESTURE: add(me, Rec(2, "perform:", src, t, segue=True))
                    else: add(self.home[src], Rec(2, "perform:", src, t, {"button": 8192 if TV[0] else 64, "textField": 1 << 18}.get(el.tag, 4096), True))
                    if "Popover" not in self.cls[t]: continue  # the anchors of an older kind of segue are not connected
                    if k.get("popoverAnchorView"): add(self.deepest(k.get("popoverAnchorView")), Rec(1, "anchorView", t, k.get("popoverAnchorView")))
                    if k.get("popoverAnchorBarButtonItem"): add(self.deepest(k.get("popoverAnchorBarButtonItem")), Rec(1, "anchorBarButtonItem", t, k.get("popoverAnchorBarButtonItem")))
                else: raise ValueError(f"unsupported connection <{k.tag}>")
        if c is not None: self.segs[cid].sort(key=lambda x: x[0] is not c)  # the controller's own segues first

    # ---- order -------------------------------------------------------------------------------------------------------
    def walk(self, ctx, root, stack=True, mirror=False):
        """The elements below `root`: breadth first (stack=False), or by a stack that takes the last one first. A static section gives its last cell first. Outlet collections that
        tie get their placeholders' numbers from the mirrored walk: the last child is listed first, and the first one is opened first (6 tie probes)."""
        out = [root]; todo = [root]
        while todo:
            el = todo.pop() if stack else todo.pop(0); ks = below(ctx, el)
            if (el.tag == "tableViewSection" or stack and el.tag == "dataSource" or el.tag == "tableViewCell" and el is not root) != mirror: ks = ks[::-1]
            out += ks; todo += ks
        return out

    def key(self, n, rank, real=False):
        """The sort key of a connection of nib n. rank: object id -> place in the walk. An object of another nib has no class in it, but the placeholders are
        numbered by the real classes (real=True)."""
        def cls(i): return "" if i in (FO, FR, SP) or not real and self.home[i] in self.above(n) else self.cls[i]
        place = lambda i: rank.get(i, len(rank))

        def key(r):
            if r.kind == 0: return (0, r.extra[0], r.label, cls(r.src), min(map(cls, r.dst)), place(r.src)) if r.extra[0] != "NSMutableArray" else (0, r.extra[0])  # these keep the order of the document
            if r.kind == 1: return (1, r.label not in ("staticDataSource", "storyboard"), n[0] == "ctl" and self.el.get(r.src) not in self.ctrls.values(), r.label, cls(r.src), cls(r.dst), place(r.src))
            return (2, r.mask or 0, r.label, cls(r.src), cls(r.dst), place(r.src))
        key.full = lambda r: (r.label, cls(r.src), min(map(cls, r.dst)), place(r.src))
        return key

    def ordered(self, recs, key):
        """Connections in ibtool's order. A nib that holds both arrays and mutable arrays of outlets has no clear order: the collections of one object stay in the document's
        order, all others go by label, and the result depends on the steps of the sort. This merge gives 14 of 24 measured nibs; an app does not see the difference."""
        done = sorted(recs, key=key); cols = sorted((r for r in recs if r.kind == 0), key=lambda r: r.label); at = {id(r): i for i, r in enumerate(recs)}
        if len({r.extra[0] for r in cols}) < 2: return done
        after = lambda a, b: at[id(a)] > at[id(b)] if a.src == b.src else key.full(a) > key.full(b)

        def merged(x):
            if len(x) < 2: return x
            a, b, out = merged(x[:len(x) // 2]), merged(x[len(x) // 2:]), []
            while a and b: out.append(b.pop(0) if after(a[0], b[0]) else a.pop(0))
            return out + a + b
        return merged(cols) + [r for r in done if r.kind]

    def scene_of(self, n):
        return (self.above(n) or [n])[-1][1]

    def scene_ranks(self, ctx, rank, cid):
        """The places of a scene's objects around its view nib (15 tie probes): the objects of the scene, then a stack walk that gives children last one first."""
        c = self.ctrls[cid]; subs = getattr(ctx, "subs", {}); todo = [o for o in self.scene[cid].findall("objects/*") if o is c or o in self.loose[cid]]; root = {o.get("id"): o.get("id") for o in todo}
        for o in todo: rank.setdefault(o.get("id"), len(rank))
        while todo:
            el = todo.pop(); at = root.get(el.get("id"))
            if el is c: ks = [e for e in el if e.tag in ITEM or e.tag in ("navigationBar", "tabBar", "toolbar")] + el.findall("toolbarItems/*")
            elif el.tag in GESTURE or el.tag == "customObject" or el.tag in LAYOUT or el.tag in ("navigationBar", "tabBar", "toolbar") and el.get("id") not in subs: ks = []
            else: ks = below(subs.get(at, ctx), el)
            if el.tag == "navigationItem": ks.sort(key=lambda k: k.get("key") == "titleView" or k in el.findall("rightBarButtonItems/*") + el.findall("*[@key='rightBarButtonItem']"))  # the title view after the left items
            for k in ks[::-1]: root[k.get("id")] = at; rank.setdefault(k.get("id"), len(rank)); todo.append(k)

    def far_ranks(self, rank, cid):
        """The places of the objects around a view nib: those of the scene, then the segues, the last one of the document first."""
        if cid in self.ctrls: self.scene_ranks(Kids(), rank, cid)
        else: [rank.setdefault(o.get("id"), len(rank)) for o in self.loose[cid]]  # the loose objects of a XIB
        for i in self.exits(cid): rank[i] = len(rank)

    def outside(self, n, ctx, rank):
        """The objects outside nib n that it refers to, in the order of their placeholders' numbers."""
        seen = []; over = self.above(n)

        def add(*ids): seen.extend(i for i in dict.fromkeys(ids) if self.home.get(i) in over and i not in seen)
        inner = []

        def dig(m):
            for c in self.cells.get(m, []): inner.append(("cell", c.get("id"))); dig(inner[-1])
        flow = {e.get("id"): i for i, e in enumerate(self.walk(ctx, ctx.root, False))}; first = {**rank, **{PEEK + k + v.get("id"): i for i, v in enumerate(ctx.views) for k in ("", ACCESSORY_PEEK)}}
        dig(n); tied, other = self.key(n, first, True), self.key(n, {**first, **{e.get("id"): i for i, e in enumerate(self.walk(ctx, ctx.root, True, True))}}, True)
        rs = sorted((r for m in [n] + inner for r in self.recs.get(m, []) if not r.segue), key=lambda r: tied(r) if r.kind else other(r))
        for r in rs:
            if r.kind == 0: add(r.src, *r.dst)
        add(*(r.src for r in rs if r.kind == 1 and self.el.get(r.src) in self.ctrls.values()))
        for r in rs:
            if r.kind: add(r.src, r.dst)
        for m in [n] + inner:
            for r in sorted((r for r in self.recs.get(m, []) if r.segue), key=lambda r: flow.get(r.dst if r.label == "containerView" else r.src, 0) if m == n else 0): add(r.src, r.dst)
        return seen

    # ---- nibs --------------------------------------------------------------------------------------------------------
    def connections(self, b, recs, obj):
        """The connection objects for sorted records; obj: id -> object."""
        out = []
        for r in recs:
            if r.kind == 0: out.append(O("UIRuntimeOutletCollectionConnection", f("UILabel", "object", b.s(r.label)), f("UISource", "object", obj(r.src)), f("UIDestination", "object", b.arr([obj(d) for d in r.dst])),
                                         f("runtimeCollectionClassName", "object", b.s(r.extra[0])), f("addsContentToExistingCollection", "false" if r.extra[1] else "true")))
            elif r.kind == 1: out.append(conn_outlet(b, r.label, obj(r.src), obj(r.dst)))
            else: out.append(O("UIRuntimeEventConnection", f("UILabel", "object", b.s(r.label)), f("UISource", "object", obj(r.src)), f("UIDestination", "object", obj(r.dst)), *([ival("UIEventMask", r.mask)] if r.mask else [])))
        return out

    def tree_nib(self, n, root):
        """The nib of a root view or of a prototype cell: (bytes, ids of the outside objects by number)."""
        was, LEGACY[0] = LEGACY[0], False; b = Builder(); fo, fr = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder"); view = n[0] == "view"; ctx = Ctx(b, root, [])
        if view: ctx.scene = True; self.legacy_guides(ctx, self.ctrls[n[1]], root)
        for v in ctx.views:
            for i in (PEEK + v.get("id"), PEEK + ACCESSORY_PEEK + v.get("id")):
                if self.home.get(i) == n: ctx.peeks[i] = ctx.ids[i] = O("UIStoryboardPreviewingSegueTemplateStorage")
        rank = {FO: -1, **{e.get("id"): i for i, e in enumerate(self.walk(ctx, root))}}; self.far_ranks(rank, self.scene_of(n)); out = self.outside(n, ctx, rank)
        for i, x in enumerate(out, len(rank)): rank[x] = i  # connections of outside objects that tie follow the placeholders' numbers
        px = [proxy(b, f"UpstreamPlaceholder-{i + 1}") for i in range(len(out))]; far = dict(zip(out, px)); far.update({FO: fo, FR: fr})
        obj = lambda i: far[i] if i in far else ctx.ids[i] if i in ctx.ids else ctx.held_ids[i]
        self.prototypes(b, ctx, n, obj); plans = ctx.plan(); view_fields(ctx, root, plans); order = object_order(ctx, plans, root); rid = root.get("id"); top = [ctx.ids[rid]]
        rs = list(self.recs.get(n, []))
        if view: rs.append(Rec(1, "view", FO, rid))
        if static(root): top.append(ctx.ids[rid + "-dataSource"]); self.home[rid + "-dataSource"], self.cls[rid + "-dataSource"] = n, "UITableViewDataSource"; rs.append(Rec(1, "staticDataSource", FO, rid + "-dataSource"))
        cs = self.connections(b, self.ordered(rs, self.key(n, rank)), obj); rows = root.findall("sections/tableViewSection/cells/tableViewCell") if static(root) else []
        traits = storage_lists(b, [(ctx.ids[v.get("id")], [(ctx, v)]) for v in [root] + rows]); LEGACY[0] = was; ctx.said = spoken(ctx, root); lead = int(self.cls[rid][:2] in FRONT)
        return finish(b, root_object(b, b.arr(top[:lead] + [fo, fr] + px + top[lead:], "NSArray"), order[:lead] + [fo, fr] + px + order[lead:], cs, traits, True, ctx))[0], out

    def legacy_guides(self, ctx, c, root):
        """The layout guides of a controller without a safe area: declared ones, or the ones a plain root view gets anyway."""
        lg, safe, version = c.find("layoutGuides"), root.find("viewLayoutGuide"), built_for(self.root); early, plain = version is not None and version < 0x1100 and not VISION[0], c.tag == "viewController" and root.tag == "view"  # visionOS has no iOS 10
        if early and safe is not None and plain and not TV[0]:
            need(not any(safe.get("id") in (k.get("firstItem"), k.get("secondItem")) for k in root.iter("constraint")), "a safe area in the constraints of a document for iOS 10 or earlier: ibtool writes two nibs"); root.remove(safe); safe = None
        LEGACY[0] = (lg is not None or plain and (OLD[0] or safe is None and (version is None and not SAFE[0] or early))) and (TV[0] or self.root.get("useAutolayout") == "YES")
        if lg is None: return
        need(sorted(g.get("type") for g in lg) == ["bottom", "top"] and all(g.tag == "viewControllerLayoutGuide" for g in lg), "only a top and a bottom viewControllerLayoutGuide are supported")
        for g in lg: ctx.legacy[g.get("type")] = ctx.legacy_ids[g.get("id")] = O("_UILayoutGuide"); ctx.guides[g.get("id")] = root.get("id")

    def prototypes(self, b, ctx, n, obj):
        """Compile the prototype cells of nib n and hand their dictionaries to the views' encoders."""
        nibs = {}; here = {c.get("id") for v in ctx.views for c in v.findall("prototypes/*") + v.findall("cells/*") + v.findall("collectionReusableView")}
        for c in self.cells.get(n, []):
            if c.get("id") in here: nibs[c.get("id")] = self.tree_nib(("cell", c.get("id")), c)

        def table(cells, name):
            kv, ex = [], []
            for c in cells:
                data, out = nibs[c.get("id")]; k = b.s(name(c)); pairs = sorted((f"UpstreamPlaceholder-{i + 1}", obj(x)) for i, x in enumerate(out)) if out else []
                kv += [k, O("UINib", f("captureEnclosingNIBBundleOnDecode", "false"), f("archiveData", "object", O("NSData", f("NS.bytes", "data", data))))]
                ex += [k, b.arr([q for s, o in pairs for q in (b.s(s), o)], "NSMutableDictionary")]
            return b.arr(proto_order(kv), "NSMutableDictionary"), b.arr(proto_order(ex), "NSMutableDictionary")
        for v in ctx.views:
            mine = [c for c in self.cells.get(n, []) if c in v.findall("prototypes/*") + v.findall("cells/*") + v.findall("collectionReusableView")]
            if not mine: continue
            if v.tag == "tableView": ctx.protos[v.get("id")] = table(mine, lambda c: c.get("reuseIdentifier")); continue
            cells, extra = [c for c in mine if c.tag == "collectionViewCell"], [c for c in mine if c.tag == "collectionReusableView"]; got = []
            kind = {"sectionHeaderView": "UICollectionElementKindSectionHeader", "sectionFooterView": "UICollectionElementKindSectionFooter"}
            if cells: got.append(("Cell", "CellNibDict", table(cells, lambda c: c.get("reuseIdentifier"))))
            if extra: need(all(c.get("key") in kind for c in extra), "unsupported supplementary view"); got.append(("SupplementaryView", "SupplementaryViewNibDict", table(extra, lambda c: kind[c.get("key")] + "/" + c.get("reuseIdentifier"))))
            ctx.protos[v.get("id")] = [f(f"UICollectionView{k}PrototypeNibExternalObjects", "object", t[1]) for k, _, t in got] + [f(f"UICollectionView{k}", "object", t[0]) for _, k, t in got]

    # ---- controllers -------------------------------------------------------------------------------------------------
    def peek(self, el, s, cid, add):
        """A segue with a commit and a preview segue: the scene gets a template for each and one registrant for the view, a cell's table; the sender gets a storage (13 probes)."""
        commit, look = s.find("segue[@key='commit']"), s.find("segue[@key='preview']"); src, me = el.get("id"), self.home[el.get("id")]; ctl = ("ctl", cid); store = PEEK + (ACCESSORY_PEEK if s.get("trigger") == "accessoryAction" else "") + src
        need(commit is not None and look is not None and len(s.findall("segue")) == 2 and look.get("inheritsFrom") == "commit" and commit.get("inheritsFrom") in (None, "parent"), "a commit or a preview segue alone, or a preview segue with a destination of its own: Interface Builder fails too")
        need(me[0] != "ctl" and not any(k + src in self.home for k in (PEEK, PEEK + ACCESSORY_PEEK)) and all(s.get(a) is None for a in ("animates", "destinationCreationSelector")), "this form of a segue with a preview was not measured"); view = el
        if el.tag in ("tableViewCell", "collectionViewCell"): view = next(v for v in self.scene[cid].iter() if v.tag in ("tableView", "collectionView") and any(c is el for c in v.iter()))
        a, z, reg = "seg:" + commit.get("id"), "seg:" + look.get("id"), REGISTRANT + view.get("id"); self.peeks[s.get("id")] = (commit, look, a, z, reg)
        self.home.update({a: ctl, z: ctl, reg: ctl, store: me})
        self.cls.update({a: self.segue_class(s if commit.get("inheritsFrom") else commit), z: "UIStoryboardPreviewingSegueTemplate", reg: "UIStoryboardPreviewingRegistrant", store: "UIStoryboardPreviewingSegueTemplateStorage"})
        for label, dst in (("commitTemplate", a), ("previewTemplate", z), ("sender", src)): add(me, Rec(1, label, store, dst))
        n = self.home[view.get("id")]
        if not any(r.src == reg for r in self.recs.get(n, [])): add(n, Rec(1, "sourceView", reg, view.get("id")))

    def exits(self, cid):
        """The templates and registrants of a scene, the last segue first, and a segue before its commit segue."""
        return list(dict.fromkeys(i for _, s in reversed(self.segs.get(cid, [])) for i in ("seg:" + s.get("id"), *self.peeks.get(s.get("id"), (0, 0))[2:])))

    def previewed(self, cid):
        """The ids of a scene's commit templates, preview templates and registrants, in the order of the document."""
        mine = [self.peeks[s.get("id")] for _, s in self.segs[cid] if s.get("id") in self.peeks]; return [list(dict.fromkeys(p[i] for p in mine)) for i in (2, 3, 4)]

    def peek_templates(self, b, s):
        """The objects for the commit segue, the preview segue and the registrant of a segue."""
        commit, _, a, z, reg = self.peeks[s.get("id")]; own = s if commit.get("inheritsFrom") else commit; name = own.get("identifier")
        made = self.template(b, own)
        for q in made.fields:
            if q[0] == "UIPassthroughViews": made.fields[made.fields.index(q)] = f("UIPassthroughViews", "object", b.empty("NSArray"))  # only the commit template of a popover
        return {a: made, z: O("UIStoryboardPreviewingSegueTemplate", *([f("UIIdentifier", "object", b.s(name))] if name is not None else []), f("UIDestinationViewControllerIdentifier", "object", b.s(self.nib_name(self.ctrls[own.get("destination")])))), reg: O("UIStoryboardPreviewingRegistrant")}

    def segue_class(self, s):
        kind = s.get("kind"); need(kind in SEGUE, f"unsupported segue kind {kind}")
        if kind in ("popover", "replace") and not TV[0]: kind = "push"  # with an iPhone among the target devices
        return f"UIStoryboard{SEGUE[kind]}SegueTemplate"

    def template(self, b, s):
        kind = s.get("kind"); r = Reader(b, s); dst = self.ctrls.get(r.get("destination")); own = [f("UIIdentifier", "object", b.s(s.get("identifier")))] if r.get("identifier") is not None else []
        for a in ("kind", "trigger", "popoverAnchorView", "popoverAnchorBarButtonItem"): r.get(a)
        r.kids |= {("segue", "commit"), ("segue", "preview")}
        need(dst is not None or kind == "unwind", f"a segue to {s.get('destination')}, which is no controller of this document"); cust = class_name(s); [r.get(a) for a in ("customClass", "customModule", "customModuleProvider")]
        r.nil("action"); r.nil("sender"); make, split = r.get("destinationCreationSelector"), r.get("splitViewControllerTargetIndex"); look = [ival(k, t[r.get(a)]) for k, a, t in (("UIModalPresentationStyle", "modalPresentationStyle", PRESENT27), ("UIModalTransitionStyle", "modalTransitionStyle", TRANSITION27)) if r.pick(a, t) is not None]
        out = own + ([f("UISegueClassName", "object", b.s(cust))] if cust else []) + [f("UIDestinationViewControllerIdentifier", "nil") if kind == "unwind" else f("UIDestinationViewControllerIdentifier", "object", b.s(self.nib_name(dst)))] + \
            r.off("UIAnimates", "animates") + ([f("UICustomPrepareForChildViewControllersSegueName", "object", b.s(make))] if make and kind != "embed" else []); c = self.segue_class(s)[12:-13]
        if c == "Show": out.append(f("UIActionName", "object", b.s("showDetailViewController:sender:" if kind == "showDetail" else "showViewController:sender:")))
        elif c in ("Presentation", "Modal"): out += look
        elif c in ("PopoverPresentation", "Popover"):
            e = r.child("popoverArrowDirection", "popoverArrowDirection"); e = ET.Element("none") if e is None else e
            out += [f("UIPermittedArrowDirections", "int8", sum(v for k, v in (("up", 1), ("down", 2), ("left", 4), ("right", 8)) if e.get(k) == "YES"))] + [f(k, "nil") for k in ("UIPassthroughViews", "UIAnchorBarButtonItem", "UIAnchorView")]
        elif c in ("Push", "Replace"):
            if s.find("popoverArrowDirection") is not None: r.child("popoverArrowDirection", "popoverArrowDirection")
            out += [f("UIDestinationContainmentContext", "int8", int(split is not None or c == "Replace")), f("UISplitViewControllerIndex", "int8", int(split or 0))]
        elif c == "Embed": out += [f("UIPerformOnViewLoad", "false")] + ([f("UICustomPrepareForChildViewControllersSegueName", "object", b.s(make))] if make else []) + [f("UIContainerView", "nil")]
        elif c == "Unwind": out.append(f("UIAction", "object", b.s(r.get("unwindAction"))))
        r.done()
        return O(self.segue_class(s), *out)

    def kept_as(self, cid):
        """The class of a controller's object. A SwiftUI host sorts as a UIHostingController and is archived as a plain view controller (host1: 47 documents)."""
        return "UIViewController" if self.ctrls[cid].tag == "hostingController" else self.cls[cid]

    def family(self, cid, up=None):
        """[(id, parent's id, relationship)] of a controller and the ones nested in it, parents first."""
        out = [(cid, up, None)]
        for rel, k in self.kids_of[cid]:
            if k in self.ctrls: more = self.family(k, cid); out += [(k, cid, rel)] + more[1:]
        return out

    def controller_nib(self, c):
        b = Builder(); fo, fr, sp = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder"), proxy(b, "UIStoryboardPlaceholder"); cid = c.get("id"); ctx = SceneCtx(b); fam = self.family(cid); n = ("ctl", cid)
        if c.tag == "viewControllerPlaceholder":
            o = ctx.ids[cid] = O("UIStoryboardViewControllerPlaceholder", f("UIStoryboardIdentifier", "object", b.s(self.nib_name(c))))
            for it in c.findall("navigationItem") + c.findall("tabBarItem"): ctx.walk(it)
            self.fill(ctx, []); self.items(ctx, cid, None)  # nothing refers to the bar items, but they are listed
            return finish(b, root_object(b, b.arr([fo, fr, sp, o], "NSArray"), [fo, fr, sp] + self.objects(ctx, [cid]), [conn_outlet(b, "sceneViewController", fo, o)], b.empty("NSArray"), True, ctx))[0]
        phs = [proxy(b, "UIStoryboardPlaceholder") for _ in fam[1:]]; place = {k: phs[len(phs) - i] for i, (k, _, _) in enumerate(fam) if i}; place[cid] = sp
        plain = lambda x: not x.get("customClass") and not x.get("storyboardIdentifier") and x.get("id") != self.root.get("initialViewController") and x.get("id") not in self.made_by and x.tag != "hostingController"
        for k, _, _ in fam:
            x = self.ctrls[k]; ctx.ids[k] = O(self.kept_as(k))
            for el, s in self.segs[k]:
                ctx.ids["seg:" + s.get("id")] = self.template(b, s)
                if s.get("id") in self.peeks: ctx.ids.update({i: o for i, o in self.peek_templates(b, s).items() if i not in ctx.ids})
            for it in [e for e in x if e.tag in ITEM] + x.findall("toolbarItems/*"): ctx.walk(it)
            for bar in [e for e in x if e.tag in ("navigationBar", "tabBar", "toolbar")]: ctx.ids[bar.get("id")] = O(CLASS27[bar.tag])
        self.fill(ctx, [o for k, _, _ in fam for o in self.loose[k]])
        for k, up, rel in fam: self.items(ctx, k, up)
        for k, up, rel in fam: self.controller(ctx, k, up, rel, plain(self.ctrls[k]))
        far = {FO: fo, FR: fr, SP: sp}; obj = lambda i: far[i] if i in far else ctx.ids[i] if i in ctx.ids else ctx.held_ids[i]
        orig = lambda i: self.cls[i]
        tops = sorted([cid] + [o.get("id") for k, _, _ in fam for o in reversed(self.loose[k])], key=orig)
        order = self.objects(ctx, tops); nth = {k: i for i, (k, _, _) in enumerate(fam)}; rs = [Rec(1, "sceneViewController", FO, cid)]; rank = {}
        for k, _, _ in fam:
            for r in self.recs.get(("ctl", k), []): rs.append(r)
        for k, _, _ in fam: self.scene_ranks(ctx, rank, k)
        board = [conn_outlet(b, "storyboard", ctx.ids[k], place[k]) for k, _, _ in sorted(fam, key=lambda x: (x[0] != cid, orig(x[0]))) if self.ctrls[k].tag != "viewControllerPlaceholder"]
        doors = [(i, k) for k, _, _ in fam for i in self.exits(k)]; doors.sort(key=lambda x: (self.cls[x[0]], orig(x[1]), nth[x[1]]))
        door = [Rec(1, "viewController", t, k) for t, k in doors]; key = self.key(n, rank); rs = sorted(rs + door, key=lambda r: key(r)[:-1] + ((door.index(r) if r in door else key(r)[-1]),))
        cut = next(i for i, r in enumerate(rs + [None]) if r is None or r.kind); cs = self.connections(b, rs, obj); cs[cut:cut] = board
        lead = sum(self.cls[i][:2] in FRONT for i in tops); top = [ctx.ids[i] for i in tops]; subs = getattr(ctx, "subs", {}); bars = [(k, x) for k, _, _ in fam for x in self.ctrls[k] if x.tag in ITEM]
        loose = [(subs[x.get("id")], x) for k, _, _ in fam for x in self.loose[k] if x.get("id") in subs]; one = {i: (sub, x) for sub, x in loose for i in [x.get("id")]}
        traits = storage_lists(b, [(ctx.ids[i], [one[i]] if i in one else [(ctx, x) for k, x in bars if k == cid] + loose) for i in tops if i in one or i == cid])
        need(len(fam) == 1 or not VARIED and not MARKS or trait_storages(b, ctx.ids[cid], [(ctx, x) for k, x in bars if k != cid]) is None, "size class variations in the bar items of an embedded controller were not measured")
        return finish(b, root_object(b, b.arr(top[:lead] + phs + [fo, fr, sp] + top[lead:], "NSArray"), order[:lead] + phs + [fo, fr, sp] + order[lead:], cs, traits, True, ctx))[0]

    def fill(self, ctx, objs):
        """Make and fill top-level objects: the loose ones of scenes or those of a XIB."""
        b, subs = ctx.b, []
        for o in objs:
            if self.ctrls.get(o.get("id")) is o:
                for k, _, _ in self.family(o.get("id")): v = self.objects_of(ctx, k); subs += v
            elif o.tag in ITEM: ctx.walk(o)
            elif o.tag in GESTURE or o.tag == "customObject": ctx.ids[o.get("id")] = O(GESTURE.get(o.tag, "UICustomObject"))
            elif o.tag in LAYOUT: ctx.ids[o.get("id")] = O(LAYOUT[o.tag])
            else:
                sub = Ctx(b, o, []); subs.append((o, sub)); ctx.ids.update(sub.ids)
        ctx.plans = ctx.plan()
        for i, nodes in holders(ctx.plans).items(): ctx.held.setdefault(i, []).extend(nodes)
        for o, sub in subs: self.prototypes(b, sub, self.home[o.get("id")], lambda i: ctx.ids[i] if i in ctx.ids else ctx.held_ids[i]); plans = sub.plan(); view_fields(sub, o, plans); ctx.adopt(sub, plans)
        for o in objs:
            x = ctx.ids[o.get("id")]; fam = self.family(o.get("id")) if self.ctrls.get(o.get("id")) is o else []
            for k, up, _ in fam: self.items(ctx, k, up)
            for k, up, rel in fam: self.controller(ctx, k, up, rel, not self.ctrls[k].get("customClass"))
            if o.tag == "navigationItem": navigation_item(ctx, o, None)
            elif o.tag == "tabBarItem": tab_item(ctx, o)
            elif o.tag == "barButtonItem": bar_button(ctx, o)
            elif o.tag in GESTURE: recogniser(ctx, o, x)
            elif o.tag in LAYOUT: layout(ctx, o, x)
            elif o.tag == "customObject": q = Reader(b, o); runtime_attributes(ctx, o, x); custom_class(ctx, o, x); q.done()
        return subs

    def objects_of(self, ctx, cid):
        """Make the objects of one controller of a XIB, its bar items and its bars; the result: its view with a context of its own."""
        c, v = self.ctrls[cid], self.view_el(self.ctrls[cid]); ctx.ids[cid] = O(self.kept_as(cid))
        for it in [e for e in c if e.tag in ITEM] + c.findall("toolbarItems/*"): ctx.walk(it)
        for bar in [e for e in c if e.tag in ("navigationBar", "tabBar", "toolbar")]: ctx.ids[bar.get("id")] = O(CLASS27[bar.tag])
        if v is None: return []
        sub = Ctx(ctx.b, v, []); need(not any(e.tag in ("tableView", "collectionView") and e.find("prototypes") is not None for e in sub.views), "prototype cells in a XIB were not measured"); ctx.ids.update(sub.ids); return [(v, sub)]

    def objects(self, ctx, tops, xib=False):
        """A controller nib's or a XIB's objects, breadth first from the top-level ones."""
        subs = getattr(ctx, "subs", {})

        def mentions(node):
            el = node[1]
            if el is None: return []
            if isinstance(el, dict): return turn(subs.get(el["decl"], ctx), node, False, [])
            i = el.get("id"); sub = subs.get(i, ctx)
            if i in self.ctrls and self.ctrls[i] is el:
                one = lambda t: [e for e in el if e.tag == t]; rel = {r: self.ctrls[k] for r, k in self.kids_of[i] if k in self.ctrls}; split = el.tag == "splitViewController"
                kids = [e for key in ("compactViewController", "detailViewController", "masterViewController", "navigationBar", "navigationItem", "supplementaryViewController", "tabBar", "tabBarItem", "toolbar")
                        for e in ([rel[key]] if key in rel and split else one(key))] + ([self.view_el(el)] if XIB[0] and self.view_el(el) is not None else [])
                more = el.findall("toolbarItems/*") + ([] if split else [self.ctrls[k] for _, k in self.kids_of[i] if k in self.ctrls])
                return [(ctx.ids[k.get("id")], k, True) for k in kids] + [(ctx.ids[t], None, True) for ts in self.previewed(i) for t in ts] + [(ctx.ids["seg:" + s.get("id")], None, True) for _, s in self.segs[i]] + [(ctx.ids[k.get("id")], k, True) for k in more]
            if el.tag in GESTURE or el.tag == "customObject" or el.tag in LAYOUT: return []
            if el.tag in ("navigationBar", "tabBar", "toolbar") and i not in subs: return [(ctx.ids[t], self.el[t], True) for t in [el.get("selectedItem")] if t] + [(c, None, True) for cs in getattr(ctx, "bar_copies", {}).get(i, ([], [])) for c in cs]  # the appearance copies
            return turn(sub, node, i in (mine if xib else tops), ctx.held.get(i, []))
        mine = {v.get("id") for c in self.ctrls.values() for v in [self.view_el(c)] if v is not None} if xib else ()  # the views of controllers in a XIB
        return walk([(ctx.ids[i], self.el[i], True) for i in tops], mentions)

    def items(self, ctx, cid, up):
        """Fill the bar items and the bars of one controller."""
        b, c = ctx.b, self.ctrls[cid]; parent = self.ctrls.get(up); bar = None
        if parent is not None and parent.tag == "navigationController":
            e = parent.find("navigationBar[@key='navigationBar']")
            bar = ctx.ids[e.get("id")]
        made = ctx.__dict__.setdefault("made", {})
        for it in c.findall("navigationItem"): made[cid, "nav"] = navigation_item(ctx, it, bar)
        for it in c.findall("tabBarItem"): made[cid, "tab"] = tab_item(ctx, it)
        for it in c.findall("toolbarItems/*"): bar_button(ctx, it)
        if bar is not None and (cid, "nav") not in made: made[cid, "nav"] = O("UINavigationItem", f("UILargeTitleDisplayMode", "int8", 0), f("UINavigationBar", "weak", bar))
        if parent is not None and parent.tag == "tabBarController" and parent.find("tabBar[@key='tabBar']") is not None and (cid, "tab") not in made: made[cid, "tab"] = O("UITabBarItem", f("UIEnabled", "false"), *([] if TV[0] else [f("UISpringLoaded", "false")]))

    def bar(self, ctx, el, items, owner):
        """Fill a controller's own bar: 54 points high whatever its frame says, and a navigation or tab bar has no width."""
        r = el.find("rect[@key='frame']"); x, y, w = (float(r.get(k)) for k in ("x", "y", "width")) if r is not None else (0.0, 0.0, 1000.0); copy = ET.Element(el.tag, el.attrib); copy.extend(e for e in el if e.tag not in ("rect", "autoresizingMask"))
        ET.SubElement(copy, "rect", key="frame", x=str(x), y=str(y), width=str(w if el.tag == "toolbar" else 0.0), height="54")
        ET.SubElement(copy, "autoresizingMask", key="autoresizingMask", widthSizable="YES", **({} if el.tag == "navigationBar" else {"flexibleMinY": "YES"}))
        ctx.owned[el.get("id")] = (items, owner); ctx.tops = {el.get("id")}; view_fields(ctx, copy, ctx.plans); ctx.tops = set()
        return ctx.ids[el.get("id")]

    def controller(self, ctx, cid, up, rel, plain):
        """Fill the object of one controller."""
        if self.ctrls[cid].tag == "viewControllerPlaceholder":  # a reference to another storyboard inside a container: its name and its parent, Info.plist says the rest
            ctx.ids[cid].fields = [f("UIStoryboardIdentifier", "object", ctx.b.s(self.nib_name(self.ctrls[cid])))] + ([f("UIParentViewController", "object", ctx.ids[up])] if up is not None else []); return
        b, c, o = ctx.b, self.ctrls[cid], ctx.ids[cid]; r = Reader(b, c); t = c.tag; made = ctx.made; v = self.view_el(c); r.kids |= {(e.tag, e.get("key")) for e in c if e.get("key") == "view" or e.tag in ITEM or e.tag in ("layoutGuides", "toolbarItems")}
        text = lambda key, s: [f(key, "object", b.s(s))] if s is not None else []; kids = [ctx.ids[k] for rl, k in self.kids_of[cid] if rl != "compactViewController" and k in self.ctrls]; sid = r.get("storyboardIdentifier")
        same = r.yes("useStoryboardIdentifierAsRestorationIdentifier"); rest = r.get("restorationIdentifier") or (sid if same else None)
        for a in ("wantsFullScreenLayout", "interfaceStyle"): r.get(a)  # not archived
        for e in c:
            if e.tag in ("size", "nil", "value", "extendedEdge", "simulatedTabBarMetrics", "simulatedNavigationBarMetrics", "simulatedToolbarMetrics", "simulatedStatusBarMetrics", "simulatedOrientationMetrics", "simulatedScreenMetrics", "modalPageSheetSimulatedSizeMetrics", "modalFormSheetSimulatedSizeMetrics", "freeformSimulatedSizeMetrics"): r.kids.add((e.tag, e.get("key")))
        parts = [f("UITabBarItem", "object", made[cid, "tab"])] if (cid, "tab") in made else []; parts += [f("UINavigationItem", "object", made[cid, "nav"])] if (cid, "nav") in made else []
        if XIB[0]:
            r.kids |= {("viewControllers", None)} | {(self.ctrls[k].tag, rl) for rl, k in self.kids_of[cid]}; parts += text("UINibName", r.get("nibName")) + ([] if t == "pageViewController" else r.off("UIAutoresizesArchivedViewToFullSize", "autoresizesArchivedViewToFullSize"))
        elif v is not None:
            out = self.nib_of(cid)[1]; pairs = sorted((f"UpstreamPlaceholder-{i + 1}", x) for i, x in enumerate(out))
            parts += [f("UIExternalObjectsTableForViewLoading", "object", b.arr([q for s, x in pairs for q in (b.s(s), ctx.ids[x])], "NSDictionary") if pairs else b.empty("NSDictionary", "external")), f("UINibName", "object", b.s(self.view_nib_name(c)))] + ([] if t == "pageViewController" else r.off("UIAutoresizesArchivedViewToFullSize", "autoresizesArchivedViewToFullSize"))
        arr = lambda key, xs, cls="NSArray": [f(key, "object", b.arr(xs, cls))] if xs else []; commits, looks, regs = self.previewed(cid)
        size = c.find("value[@key='contentSizeForViewInPopover']"); edge = c.find("extendedEdge[@key='edgesForExtendedLayout']")
        if ARCHIVE[0] and edge is None: edge = ET.Element("extendedEdge")  # an archive is older than the property: none
        look = [ival(k, tb[r.get(a)]) for k, a, tb in (("UIModalTransitionStyle", "modalTransitionStyle", TRANSITION27), ("UIModalPresentationStyle", "modalPresentationStyle", PRESENT27)) if r.pick(a, tb) not in (None, -2)]
        fields = ([f("UIView", "object", ctx.ids[v.get("id")])] if XIB[0] and v is not None and t != "collectionViewController" else []) + text("UITitle", r.get("title")) + parts + text("UIStoryboardIdentifier", sid) + text("UIRestorationIdentifier", rest) + ([f("UIParentViewController", "object", ctx.ids[up])] if up is not None and rel != "compactViewController" else []) + \
            arr("UIToolbarItems", [ctx.ids[e.get("id")] for e in c.findall("toolbarItems/*")]) + arr("UIChildViewControllerSelectors", self.makers(b, c, kids)) + arr("UIChildViewControllers", kids, "NSMutableArray") + arr("UIStoryboardSegueTemplates", [ctx.ids["seg:" + s.get("id")] for _, s in self.segs[cid]]) + \
            [x for key, ts in zip(("UIStoryboardPreviewSegueTemplates", "UIStoryboardCommitSegueTemplates", "UIStoryboardPreviewingRegistrants"), (looks, commits, regs)) for x in arr(key, [ctx.ids[t] for t in ts])] + \
            arr("UITopLevelObjectsToKeepAliveFromStoryboard", [ctx.ids[x.get("id")] for x in self.loose[cid]]) + r.flag("UIDefinesPresentationContext", "definesPresentationContext") + \
            r.flag("UIProvidesPresentationContextTransitionStyle", "providesPresentationContextTransitionStyle") + look + r.flag("UIHidesBottomBarWhenPushed", "hidesBottomBarWhenPushed") + \
            ([f("UIPreferredContentSize", "data", pt(float(size.get("width")), float(size.get("height"))))] if size is not None else []) + ([f("UIKeyEdgesForExtendedLayout", "int8", edges(edge))] if edge is not None else []) + \
            ([f("UIKeyExtendedLayoutIncludesOpaqueBars", "int8", 1)] if r.yes("extendedLayoutIncludesOpaqueBars") else []) + ([] if r.yes("automaticallyAdjustsScrollViewInsets", True) else [f("UIKeyAutomaticallyAdjustsScrollViewInsets", "int8", 0)])
        if t == "navigationController":
            bel, tool = c.find("navigationBar[@key='navigationBar']"), c.find("toolbar[@key='toolbar']"); r.kids |= {("navigationBar", "navigationBar"), ("toolbar", "toolbar")}
            fields += arr("UIViewControllers", kids, "NSMutableArray") + ([f("UINavigationBar", "object", self.bar(ctx, bel, [made[k, "nav"] for _, k in self.kids_of[cid] if (k, "nav") in made], o))] if bel is not None else []) + \
                ([f("UIToolbar", "object", self.bar(ctx, tool, [], o))] if tool is not None else []) + r.flag("UINavigationBarHidden", "navigationBarHidden") + ([f("UIToolbarShown", "false")] if not r.yes("toolbarHidden", True) else []) + \
                [x for k, a in (("CondensesBarsWhenKeyboardAppears", "hidesBarsWhenKeyboardAppears"), ("CondensesBarsOnSwipe", "hidesBarsOnSwipe"), ("HidesBarsWhenVerticallyCompact", "hidesBarsWhenVerticallyCompact"), ("HidesBarsOnTap", "hidesBarsOnTap")) for x in r.flag("UINavigationController" + k, a)]
        elif t == "tabBarController":
            tb = c.find("tabBar[@key='tabBar']"); r.kids.add(("tabBar", "tabBar"))
            fields += ([f("UITabBar", "object", self.bar(ctx, tb, [made[k, "tab"] for _, k in self.kids_of[cid] if (k, "tab") in made], o))] if tb is not None else []) + [f(key, "object", b.arr(kids, "NSMutableArray")) for key in ("UICustomizableViewControllers", "UIViewControllers")]
        elif t in ("tableViewController", "collectionViewController"):
            r.get("installsStandardGestureForInteractiveMovement"); fields += r.off("UIClearsSelectionOnViewWillAppear", "clearsSelectionOnViewWillAppear")
        elif t == "splitViewController": fields += self.split(ctx, r, cid)
        elif t == "glkViewController":
            fields += [ival("GLKViewControllerPreferredFramesPerSecondCoderKey", int(r.num("preferredFramesPerSecond", 1.0)))] + \
                [f(f"GLKViewController{k}CoderKey", "false" if r.yes(a, True) else "true") for k, a in (("PauseOnWillResignActive", "pauseOnWillResignActive"), ("ResumeOnDidBecomeActive", "resumeOnDidBecomeActive"))]
        elif t == "avPlayerViewController":
            way = r.get("videoGravity") or "AVLayerVideoGravityResizeAspect"; need(way in ("AVLayerVideoGravityResizeAspect", "AVLayerVideoGravityResizeAspectFill", "AVLayerVideoGravityResize"), f"unknown videoGravity {way}")
            fields += [f("AVShowsPlaybackControls", "false" if r.yes("showsPlaybackControls", True) else "true"), f("AVVideoLayerGravity", "object", b.s(way))]
        elif t == "lookAroundViewController": fields += [f(k, "false" if r.yes(a) else "true") for k, a in (("MKNavigationEnabled", "navigationEnabled"), ("MKShowsRoadLabels", "showsRoadLabels"))] + [f("MKPointOfInterestFilter", "nil")]
        elif t == "pageViewController":
            fields += r.off("UIAutoresizesArchivedViewToFullSize", "autoresizesArchivedViewToFullSize") + [f("UITransitionStyle", "int8", r.pick("transitionStyle", {"pageCurl": 0, "scroll": 1}, 0)), f("UINavigationOrientation", "int8", r.pick("navigationOrientation", {"horizontal": 0, "vertical": 1}, 0)),
                       f("UISpineLocation", "int8", r.pick("spineLocation", {"none": 0, "min": 1, "mid": 2, "max": 3}, 0))] + r.flag("UIDoubleSided", "doubleSided") + [ival("UIPageSpacing", int(r.num("pageSpacing", 0.0)))]
        for e in list(r.el):
            if e.tag == "layoutGuides": r.kids.add((e.tag, e.get("key")))
        r.done(); o.fields = fields; runtime_attributes(ctx, c, o)
        if c.get("customClass"): custom_class(ctx, c, o)
        elif not plain: o.fields += [f("UIClassName", "object", b.s(o.cls)), f("UIOriginalClassName", "object", b.s(o.cls))]; o.cls = "UIClassSwapper"

    def makers(self, b, c, kids):
        """The methods that make the child view controllers, where the relationship segues name them."""
        said = [s.get("destinationCreationSelector") for s in c.findall("connections/segue") if s.get("kind") == "relationship"]
        need(not any(said) or len(said) == len(kids) == 1, "several child view controllers, one with a method that makes it, were not measured"); return [b.s(x) for x in said if x]

    def split(self, ctx, r, cid):
        kid = next((k for rel, k in self.kids_of[cid] if rel == "compactViewController" and k in self.ctrls), None); width = lambda key, a: [f(key, "double", v) for v in [r.num(a)] if v is not None]
        for a in ("allowDoubleColumnStyle", "preferredPrimaryColumnWidth", "preferredSupplementaryColumnWidth", "preferredPrimaryColumnWidthFraction", "minimumSupplementaryColumnWidth", "maximumSupplementaryColumnWidth", "preferredSupplementaryColumnWidthFraction", "showsSecondaryOnlyButton"): r.get(a)
        style, mode, act = r.pick("style", {"unspecified": 0, "doubleColumn": 1, "tripleColumn": 2}, 0), DISPLAY.get(r.get("preferredDisplayMode")), r.pick("behavior", {"automatic": 0, "tile": 1, "overlay": 2, "displace": 3}, 0); back = r.pick("primaryBackgroundStyle", {"none": 0, "sidebar": 1}, 0)
        return ([f("UISplitViewControllerStyle", "int8", style)] if style else []) + ([f("UISplitViewControllerCompactColumnVC", "object", ctx.ids[kid])] if kid is not None else []) + width("UISplitViewControllerMaximumPrimaryColumnWidth", "maximumPrimaryColumnWidth") + \
            width("UISplitViewControllerMinimumPrimaryColumnWidth", "minimumPrimaryColumnWidth") + r.off("UISplitViewControllerPresentsWithGesture", "presentsWithGesture") + [f("UISplitViewControllerPrimaryEdge", "int8", r.pick("primaryEdge", {"leading": 0, "trailing": 1}, 0))] + \
            ([f("UISplitViewControllerPrimaryBackgroundStyle", "int8", back)] if back else []) + ([f("UISplitViewControllerPreferredDisplayMode", "int8", mode)] if mode else []) + ([f("UISplitViewControllerPreferredSplitBehavior", "int8", act)] if act else [])

    # ---- the whole document --------------------------------------------------------------------------------------------
    def nib_of(self, cid):
        """A controller's view nib, compiled once: (bytes, outside objects)."""
        memo = self.__dict__.setdefault("memo", {})
        if cid not in memo: memo[cid] = self.tree_nib(("view", cid), self.view_el(self.ctrls[cid]))
        return memo[cid]

    def compile(self):
        out = {}
        for cid, c in self.ctrls.items():
            if cid not in self.reach: continue
            if self.view_el(c) is not None: out[self.view_nib_name(c) + ".nib"] = self.nib_of(cid)[0]
            if self.own_nib(cid): out[unicodedata.normalize("NFD", self.nib_name(c)) + ".nib"] = self.controller_nib(c)
        out["Info.plist"] = self.info()
        return out

    def leads(self, cid):
        """The destinations of a scene's segues, the controller's own ones first."""
        mine = self.ctrls[cid].findall("connections/segue"); return [s.get("destination") for s in mine + [s for s in self.scene[cid].iter("segue") if s not in mine]]

    def info(self):
        entry = self.root.get("initialViewController")
        order = cfplist.walk([i for i in self.ctrls if i == entry or i in self.ided], lambda c: [d for d in self.leads(c) if d in self.ctrls])
        order = [cid for cid in order if cid in self.reach and self.own_nib(cid)]; names = [self.nib_name(self.ctrls[cid]) for cid in order]
        info = InfoPlist({"UIViewControllerIdentifiersToNibNames": {v: v for v in names}, "UIStoryboardVersion": 1}); info.identifiers = frozenset(self.ctrls[i].get("storyboardIdentifier") for i in self.ided)
        if entry in self.ctrls: info["UIStoryboardDesignatedEntryPointIdentifier"] = self.nib_name(self.ctrls[entry])
        inner = []

        def inside(cid):
            for d in self.leads(cid):
                if d in self.ctrls and d not in inner and not self.own_nib(d): inner.append(d); inside(d)
        for cid in order: inside(cid)
        apart = [self.ctrls[cid] for cid in inner + [i for i in self.ctrls if i not in inner and not self.own_nib(i)] if self.ctrls[cid].tag == "viewControllerPlaceholder"]  # references inside a container have no nib
        far = {self.nib_name(c): {k: c.get(a) for k, a in (("UIReferencedControllerIdentifier", "referencedIdentifier"), ("UIReferencedBundleIdentifier", "bundleIdentifier"), ("UIReferencedStoryboardName", "storyboardName")) if c.get(a)}
               for c in [self.ctrls[cid] for cid in order] + apart if c.tag == "viewControllerPlaceholder"}
        if far: info["UIViewControllerIdentifiersToExternalStoryboardReferences"] = far
        return info


class Xib27(Story27):
    """A XIB of Xcode 27.0: the pieces of a storyboard for one nib. Its objects and its ties keep the order of the document (42 probes)."""

    def __init__(self, xml_text):
        XIB[0] = True  # before the device: a XIB stores the plain values
        self.root = root = parsed(xml_text)
        ARCHIVE[0] = root.tag == "archive" and ("pad" if root.get("type", "").endswith("iPad.XIB") else "phone")
        if ARCHIVE[0]: import ibarchive; self.root = root = ibarchive.document(root)  # a XIB from before Xcode 5
        unique(root); known(root); available(root); modern(root); frames(root); set_device(root); untinted(root); localise(root); bake(root); kind, runtime = root.get("type"), root.get("targetRuntime"); TINT[0] = root.find("color[@key='tintColor']"); LEGACY[0] = False
        need((kind, runtime) in XIB_TYPE, "only iOS and tvOS XIB documents are supported"); launch_rules(root); TV[0] = runtime == "AppleTV"; SAFE[0] = root.get("useSafeAreas") == "YES"; objs = root.find("objects")
        need(not any(t.find(g) is not None for t in root.iter("tableView") for g in ("prototypes/*", "sections/*")), "Table views with embedded sections and cells are only supported in storyboard documents")
        self.stands = {o.get("id"): {"IBFilesOwner": FO, "IBFirstResponder": FR}.get(o.get("placeholderIdentifier")) for o in objs if o.tag == "placeholder"}; need(None not in self.stands.values(), "an unknown placeholder")
        self.ctrls, self.scene, self.nested, self.kids_of, self.loose = {}, {}, {}, {}, {"": [o for o in objs if o.tag != "placeholder"]}
        for o in self.loose[""]:
            if o.tag in CTRL27: self.nest(o)
        for v in self.loose[""] + [self.view_el(c) for c in self.ctrls.values()]:
            if v is not None and v.tag in SCREENS and v.find("rect[@key='frame']") is not None and v.find("freeformSimulatedSizeMetrics") is None: screen(v, device_of(root), False)
        self.mark(); self.read(objs, ("ctl", ""))

    def nest(self, c):
        """Register a controller and the ones inside it: a split view controller holds them by their keys, the others in <viewControllers>."""
        cid = c.get("id"); self.ctrls[cid] = c; known = self.RELATION.get(c.tag, ()); need(c.tag == "splitViewController" or not any(e.tag in CTRL27 for e in c), f"a controller with a key in <{c.tag}>")
        kids = [(k, e) for k in known for e in c if e.tag in CTRL27 and e.get("key") == k] if c.tag == "splitViewController" else [(known[0] if known else None, e) for e in c.findall("viewControllers/*")]
        need(not kids or known and all(e.tag in CTRL27 for _, e in kids), f"child controllers {sorted({e.tag for _, e in kids})} of a <{c.tag}>"); need(c.tag != "splitViewController" or c.find("viewControllers") is None, "<viewControllers> in a split view controller: ibtool leaves them out")
        need(c.find("layoutGuides") is None, "the top and bottom layout guides of a controller in a XIB"); self.kids_of[cid] = [(k, e.get("id")) for k, e in kids]; self.loose[cid] = []
        for _, e in kids: self.nested[e.get("id")] = cid; self.nest(e)

    def compile(self):
        b = Builder(); fo, fr = proxy(b, "IBFilesOwner"), proxy(b, "IBFirstResponder"); ctx = SceneCtx(b); objs = self.loose[""]; subs = self.fill(ctx, objs); ctx.parts = [sub for _, sub in subs]; n = ("ctl", ""); far = {FO: fo, FR: fr}
        ids = [o.get("id") for o in objs]; rank = {FO: -1}; [rank.setdefault(e.get("id"), len(rank)) for e in self.root.find("objects").iter()]
        cs = self.connections(b, self.ordered(self.recs.get(n, []), self.key(n, rank)), lambda i: far[i] if i in far else ctx.ids[i] if i in ctx.ids else ctx.held_ids[i]); own = {o.get("id"): far[self.stands[o.get("id")]] for o in self.root.find("objects") if o.tag == "placeholder"}
        tops = [own.get(o.get("id")) or ctx.ids[o.get("id")] for o in self.root.find("objects")]; tops = [p for p in (fo, fr) if p not in own.values()] + tops; ctx.said = list(rank); order = self.objects(ctx, ids, True); top = {v.get("id"): o.get("id") for o in objs for k, _, _ in (self.family(o.get("id")) if self.ctrls.get(o.get("id")) is o else []) for v in [self.view_el(self.ctrls[k])] if v is not None}
        trees = {}; [trees.setdefault(top.get(o.get("id"), o.get("id")), []).append((sub, o)) for o, sub in subs]; traits = storage_lists(b, [(ctx.ids[i], t) for i, t in trees.items()])
        return finish(b, root_object(b, b.arr(tops, "NSArray"), tops + [o for o in order if id(o) not in {id(t) for t in tops}], cs, traits, True, ctx))


SCREENS = ("view", "scrollView", "tableView", "collectionView", "textView")  # the classes that Interface Builder sizes to the screen outside a controller


def screen(v, device, board, always=False):
    """Give a view the size of the screen (rootsz to rootsz4 and visz: 555 runs). A storyboard follows its device; a XIB does so below deployment target 17.0 only.
    The default canvas (600 x 600) stands in below 17.0 for a device that Interface Builder does not know. visionOS puts every view on the canvas first, where no
    size falls below zero, and takes a storyboard's on to its device. always: the subviews follow whatever autoresizesSubviews says."""
    early = older_than(17); size = design(device)[0] if board or early else None; follow = size is not None and (board or early and not VISION[0])
    exact_vals = {}
    if VISION[0] or (early or board and SIX[0]) and size is None: resize(v, *((1920.0, 1080.0) if TV[0] else (600.0, 600.0)), True, follow and (always or v.get("autoresizesSubviews") != "NO"), exact_vals=exact_vals)
    if follow: resize(v, *size, always, exact_vals=exact_vals)


def _read_rect_frac(r, attr, exact_vals=None):
    if exact_vals is not None:
        v = exact_vals.get((id(r), attr))
        if v is not None: return v
    return _rect_frac(r.get(attr))


def resize(v, w, h, always=False, exact=False, exact_vals=None):
    """Give a view a new size at its place. Its subviews without constraints follow by their autoresizing masks, unless it says autoresizesSubviews="NO";
    they follow a change to the default canvas always. An exact step is on the way to another size: it rounds nothing."""
    r = v.find("rect[@key='frame']"); old = _read_rect_frac(r, "width", exact_vals), _read_rect_frac(r, "height", exact_vals)
    if old == (w, h): return
    if exact_vals is not None:
        if exact:
            exact_vals[(id(r), "width")] = Fraction(w)
            exact_vals[(id(r), "height")] = Fraction(h)
        else:
            exact_vals.pop((id(r), "width"), None)
            exact_vals.pop((id(r), "height"), None)
    r.set("width", str(w)); r.set("height", str(h))
    if always or v.get("autoresizesSubviews") != "NO": autoresize(v, old, (w, h), exact, exact_vals=exact_vals)


def autoresize(v, old, new, exact=False, exact_vals=None):
    """Move and size the subviews of a view whose size changed: the flexible parts share the difference in proportion to their size (32 probes)."""
    if exact_vals is None: exact_vals = {}
    old, new = [Fraction(q) for q in old], [Fraction(q) for q in new]
    for k in v.findall("subviews/*"):
        r, m = k.find("rect[@key='frame']"), k.find("autoresizingMask"); yes = lambda n: m is not None and m.get(n) == "YES"
        if r is None: continue
        if v.get("id") in INSET: INSET.add(k.get("id"))
        x, y, w, h = (_read_rect_frac(r, n, exact_vals) for n in ("x", "y", "width", "height"))

        def axis(at, size, was, now, low, mid, high):
            parts = [(low, at), (mid, size), (high, was - at - size)]; tot, n, d = sum(p for f_, p in parts if f_), sum(f_ for f_, _ in parts), now - was
            if not low and not mid: return at, size  # neither moved nor sized: it keeps its fractions
            share = [(d * p / tot if tot else d / n) if f_ else 0 for f_, p in parts]; at, size = at + share[0], max(size + share[1], 0)
            need(exact or at.denominator == size.denominator == 1 or v.get("id") not in INSET and was.denominator == 1, "a view at a fraction of a point on its device, inside a root view with a frame inset or a view of a fractional size: the rounding was not measured")
            return (at, size) if exact else (math.floor(at), math.floor(at + size) - math.floor(at))
        x, w = axis(x, w, old[0], new[0], yes("flexibleMinX"), yes("widthSizable"), yes("flexibleMaxX")); y, h = axis(y, h, old[1], new[1], yes("flexibleMinY"), yes("heightSizable"), yes("flexibleMaxY"))
        number = str if exact else lambda q: repr(float(q))
        if exact:
            exact_vals[(id(r), "x")] = x
            exact_vals[(id(r), "y")] = y
        else:
            exact_vals.pop((id(r), "x"), None)
            exact_vals.pop((id(r), "y"), None)
        r.set("x", number(x)); r.set("y", number(y)); resize(k, *((w, h) if exact else (float(w), float(h))), exact=exact, exact_vals=exact_vals)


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


SYMBOL_OF = (("image", "catalog"), ("backgroundImage", "backgroundImageCatalog"), ("selectedImage", "selectedImageCatalog"), ("highlightedImage", "highlightedImageCatalog"), ("landscapeImage", "landscapeImageCatalog"),
             ("largeContentSizeImage", "largeContentSizeImageCatalog"))


def both(xml_text, make):
    """{name: data} of a document. A document with a date picker, or one that shows a system symbol, has a folder of two for each nib when its target is below iOS 14: one for the
    systems before and one for iOS 14 and later. An unused symbol among the resources does not count."""
    files = make()
    if not XCODE27 or not older_than(14): return files
    root = ET.fromstring(xml_text); picker = next(root.iter("datePicker"), None) is not None
    if not picker and not any(e.get(k) and e.get(c) == "system" for e in root.iter() for k, c in SYMBOL_OF): return files
    DATED[0] = True
    try: old = make() if picker else files
    finally: DATED[0] = False
    return {k: v for n, new in files.items() for k, v in ([(n, new)] if n == "Info.plist" else [(f"{n}/runtime.nib".lstrip("/"), old[n]), (f"{n}/objects-14.0+.nib".lstrip("/"), new)])}


def settings(target, module, vision, base):
    """ibtool's --minimum-deployment-target and --module, whether --platform names visionOS, and whether the document lies in Base.lproj; None leaves one as it is."""
    if target is not None: TARGET[0] = target
    if module is not None: MODULE[0] = module
    if vision is not None: VISION[0] = vision
    if base is not None: BASE[0] = base


def compile_storyboard(xml_text, target=None, module=None, vision=None, base=None):
    settings(target, module, vision, base)
    return both(xml_text, lambda: (Story27 if XCODE27 else Storyboard)(xml_text).compile())


def xib_files(xml_text, target=None, module=None, vision=None, base=None):
    """{'': data} of a XIB, or the two files of its folder."""
    settings(target, module, vision, base)
    return both(xml_text, lambda: {"": compile_xib(xml_text)[0]})


def storyboard_info(xml_text):
    return (Story27 if XCODE27 else Storyboard)(xml_text).info()


def _safe_nib_name(name):
    need(isinstance(name, str) and bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name and "\x00" not in name, f"unsafe nib name: {name!r}")
    return name


def _safe_out_path(outdir, name):
    need(isinstance(name, str) and bool(name) and not os.path.isabs(name) and "\\" not in name and "\x00" not in name, f"unsafe output path: {name!r}")
    parts = name.split("/")
    need(all(p and p not in (".", "..") for p in parts), f"unsafe output path: {name!r}")
    base = os.path.realpath(outdir)
    dst = os.path.realpath(os.path.join(base, *parts))
    need(os.path.commonpath([base, dst]) == base and dst != base, f"output path escapes directory: {name!r}")
    return dst


def write_file(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data.binary() if hasattr(data, "binary") else plistlib.dumps(data, fmt=plistlib.FMT_BINARY) if isinstance(data, dict) else data)  # 10.INIX-746: macnib's Info.plist knows ibtool's layout


def write_storyboardc(files, outdir):
    """Assemble a .storyboardc directory: binary-plist Info.plist plus one nib per entry. Also a XIB's files: '' is OUTDIR itself."""
    for name, data in files.items(): write_file(_safe_out_path(outdir, name) if name else outdir, data)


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
    return write_storyboardc(xib_files(text), dst)


if __name__ == "__main__":
    compile_file(sys.argv[1], sys.argv[2])
