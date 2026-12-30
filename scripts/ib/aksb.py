#!/usr/bin/env python3
"""AppKit storyboards as ibtool 27.0 writes them (mo-hmukin): the general compiler on top of appkit.Nib.

python3 -I scripts/ib/aksb.py IN.storyboard OUT.storyboardc

compile_storyboard(root, module=None, target="14.0", uuids=None, solved=False) -> {file name: bytes}; the warnings that ibtool prints are in compile_storyboard.warnings of the last call.
Every rule here was measured with ibtool 27.0. A document that uses anything else is refused with a ValueError that names it.
A scene is compiled the way ibtool does it: the nib of each controller (a class swapper with its segue templates and placeholders), the nib of each view (an XIB without a File's Owner class,
whose views are the scene's), the nib of the application scene (MainMenu.nib) and Info.plist.
"""
import itertools, copy, os, re, sys, uuid, xml.etree.ElementTree as ET
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appkit, cfplist, nibarchive
from xib2nib import Builder, O, f, need, ival
import macnib
from macnib import finish, outlet_conn, control_conn, mangled

NSVIEW = "NSViewController"
# the controller elements of a scene: tag -> (class of the nib's class swapper, file name prefix)
CONTAINERS = ("tabViewController", "splitViewController")
CONTROLLERS = {"viewController": ("NSViewController", "NSViewController"), "windowController": ("NSWindowController", "NSWindowController"), "tabViewController": ("NSTabViewController", "NSTabViewController"),
               "splitViewController": ("NSSplitViewController", "NSSplitViewController"), "pagecontroller": ("NSPageController", "NSPageController"), "hostingController": ("NSViewController", "NSHostingController"),
               "controllerPlaceholder": (None, "NSViewController")}
DEFAULT_TITLE = {"viewController": "View Controller", "windowController": "Window Controller", "tabViewController": "Tab View Controller", "splitViewController": "Split View Controller",
                 "pagecontroller": "Page Controller", "hostingController": "Hosting Controller"}
IGNORED = {"firstResponder"}


class InfoPlist(macnib.InfoPlist):
    """Info.plist as macnib writes it, with the external storyboard references (a dictionary of one-key dictionaries)."""
    REFS = "NSViewControllerIdentifiersToExternalStoryboardReferences"
    TOP = ("NSStoryboardMainMenu", "NSViewControllerIdentifiersToUUIDs", REFS, "NSStoryboardDesignatedEntryPointIdentifier", "NSStoryboardVersion", "NSViewControllerIdentifiersToNibNames")
    # a placeholder that no action segue leads to (a window's content, a tab or split item, only an identifier): the insertion order differs (e02, e03, 0272, 0392)
    QUIET = ("NSViewControllerIdentifiersToNibNames", REFS, "NSViewControllerIdentifiersToUUIDs", "NSStoryboardDesignatedEntryPointIdentifier", "NSStoryboardVersion", "NSStoryboardMainMenu")
    quiet = False

    def binary(self):
        one = {i: cfplist.Own(i) for i in {*self.shared, "MainMenu"}}; key = lambda t: one.get(t) or cfplist.Own(t)
        def val(k, v):
            if k == self.REFS: return cfplist.Dict([(key(i), cfplist.Dict([(cfplist.Str(a, True), one[i] if i in one and a == "NSReferencedControllerIdentifier" and x == i else cfplist.Own(x)) for a, x in d.items()], True)) for i, d in v.items()], True)  # the referenced identifier is the key's own object (d0003)
            return cfplist.Dict([(key(i), cfplist.Own(x)) for i, x in v.items()], True) if isinstance(v, dict) else key(v) if isinstance(v, str) else v
        top = self.QUIET if self.quiet and self.REFS in self else self.TOP
        return cfplist.write(cfplist.Dict([(k, val(k, self[k])) for k in sorted(self, key=lambda k: top.index(k) if k in top else len(top))], True))


def parse(text):
    """The document's root; the comment before each scene is kept as the scene's title (ibtool names a warning after it)."""
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True)); parser.feed(text if isinstance(text, (str, bytes)) else ET.tostring(text)); root = parser.close(); last = None
    for sc in root.find("scenes") if root.find("scenes") is not None else []:
        if sc.tag is ET.Comment: last = (sc.text or "").strip()
        elif sc.tag == "scene" and last: sc.set("title", last); last = None
    return root


class Story:
    def __init__(self, root, module, target, uuids, solved, inject, base=False):
        need(root.get("type") == "com.apple.InterfaceBuilder3.Cocoa.Storyboard.XIB", "only macOS storyboards are supported")
        target = appkit.own_target(root, target); self.root, self.module, self.target, self.uuids, self.solved, self.inject, self.base = root, module, target, uuids or {}, solved, inject, base
        self.late = tuple(int(x) for x in target.split(".")) >= (15,); self.warnings = []
        self.scenes = [s for s in root.findall("scenes/scene")]; self.ctrls, self.scene_of = {}, {}
        for sc in self.scenes:
            for c in sc.findall("objects/*"):
                if c.tag in CONTROLLERS: self.ctrls[c.get("id")] = c; self.scene_of[c.get("id")] = sc
        self.apps = [sc for sc in self.scenes if sc.find("objects/application") is not None]
        need(len(self.apps) <= 1, "two application scenes")
        self.dropped, self.known, self.memo = [], {e.get("id") for e in root.iter()}, {}
        for e in root.iter():
            if e.get("customModuleProvider") in ("target", "module"):  # the target's own module: --module names it, whatever the document says (sc-l: also for provider "module")
                need(module or e.get("customModule"), "customModuleProvider without --module has no module for the class")
                if module: e.set("customModule", module)

    @staticmethod
    def permute(root, k):
        """ibtool writes the items of a tab or split view controller in an order that changes between runs (sc-m): the k-th permutation of the items (their segues with them), to match one run."""
        for c in root.iter():
            if c.tag in ("tabViewController", "splitViewController"):
                box = c.find("tabViewItems" if c.tag == "tabViewController" else "splitViewItems"); conn = c.find("connections")
                if box is None or conn is None: continue
                segs = [x for x in conn if x.tag == "segue" and x.get("kind") == "relationship"]; its = list(box)
                pm = list(itertools.islice(itertools.permutations(range(len(segs))), k, k + 1))
                if not pm or len(its) != len(segs): continue
                for e in segs + its: (box if e in its else conn).remove(e)
                for i in pm[0]: conn.append(segs[i]); box.append(its[i])

    # ---- names --------------------------------------------------------------------------------------------------------------------------
    def nib_name(self, c): return _safe_nib_name(c.get("storyboardIdentifier") or f"{CONTROLLERS[c.tag][1]}-{c.get('id')}")

    def view_el(self, c): return c.find("*[@key='view']")

    def view_nib_name(self, c): return _safe_nib_name(f"{c.get('id')}-view-{self.view_el(c).get('id')}")

    def content_vc(self, wc):
        sg = wc.find("connections/segue[@relationship='window.shadowedContentViewController']")
        return self.ctrls[sg.get("destination")] if sg is not None else None  # without content the window's contentViewController is null

    def children(self, c):
        """The controllers that a controller needs: its window's content, tab and split items, and the destinations of the segues of its view."""
        own = [sg for sg in c.findall("connections/segue")]; rest = [sg for sg in c.iter("segue") if sg not in own]
        return [sg.get("destination") for sg in own + rest if sg.get("destination") in self.ctrls]

    def reachable(self):
        """The controllers ibtool writes: the entry point, those with a storyboard identifier, and what their segues lead to; the others only warn."""
        entry = self.root.get("initialViewController"); need(entry is None or entry in self.ctrls or self.apps, f"the initial controller {entry} is not in the document")
        roots = [i for i, c in self.ctrls.items() if i == entry or c.get("storyboardIdentifier")]; seen = []
        todo = list(roots)
        while todo:
            i = todo.pop(0)
            if i in seen: continue
            seen.append(i); todo += self.children(self.ctrls[i])
        for i, c in self.ctrls.items():
            if i not in seen and i not in {sg.get("destination") for sg in self.root.iter("segue") if sg.get("relationship") in ("window.shadowedContentViewController", "tabItems", "splitItems")}:
                title = self.scene_of[i].get("title") or c.get("storyboardName") or DEFAULT_TITLE.get(c.tag) or c.tag
                self.warnings.append(f"{i}: warning: “{title}“ is unreachable because it has no entry points, and no identifier for runtime access via -[NSStoryboard instantiateControllerWithIdentifier:] [9]")
        for c in self.ctrls.values():
            for sg in c.findall("connections/segue"):
                if sg.get("kind") not in ("relationship", "embed") and not sg.get("identifier"): self.warnings.append(f"{sg.get('id')}: warning: Segues initiated directly from view controllers must have an identifier [9]")
        return seen

    # ---- the controllers ----------------------------------------------------------------------------------------------------------------
    def own_nib(self, c):
        """A placeholder has a nib of its own when it has an identifier or an action segue leads to it; as a window's content or a tab or split item it has none."""
        return bool(c.get("storyboardIdentifier")) or any(sg.get("kind") != "relationship" and sg.get("destination") == c.get("id") for sg in self.root.iter("segue"))

    def shown(self, c):
        """A destination of an action segue is plain (unless it is the entry point: s18)."""
        return c.get("id") != self.root.get("initialViewController") and not c.get("storyboardIdentifier") and c.get("id") in {sg.get("destination") for sg in self.root.iter("segue") if sg.get("kind") != "relationship"}

    def run(self):
        out, names, uids = {}, {}, {}
        dep = self.root.find("dependencies/deployment"); ver = dep.get("version") if dep is not None else None
        need(not (ver and ver.isdigit() and int(ver) < 101300), f"a document for macOS older than 10.13 (deployment version {ver}): ibtool writes each nib as a folder with a second, legacy keyed archive, which was not measured")
        for sc in self.scenes:
            plain_scene = sc.find("objects/application") is None
            for o in sc.findall("objects/*"): need(o.tag in CONTROLLERS or o.tag in ("customObject", "placeholder", "application", "userDefaultsController") or o.tag == "menu" and not plain_scene, f"<{o.tag}> in a scene was not measured")
        seen = self.reachable(); entry = self.root.get("initialViewController")
        order = cfplist.walk([i for i in [entry, *(i for i, c in self.ctrls.items() if c.get("storyboardIdentifier"))] if i in self.ctrls], lambda i: self.children(self.ctrls[i]))
        self.contents = {v.get("id") for v in (self.content_vc(c) for c in self.ctrls.values() if c.tag == "windowController") if v is not None} | {k.get("id") for c in self.ctrls.values() if c.tag in CONTAINERS for k in self.kids(c)}
        for i in order:
            c = self.ctrls[i]
            if c.tag == "controllerPlaceholder" or i in self.contents and not c.get("storyboardIdentifier") and i != entry: continue
            uids[self.nib_name(c)] = self.uuids.get(i) or self.uuids.get(self.nib_name(c)) or str(uuid.uuid4()).upper(); names[self.nib_name(c)] = self.nib_name(c)
        self.uids = uids
        if self.uuids.get("items"): self.permute(self.root, self.uuids["items"])  # after the Info.plist's order was taken: that does not change between runs
        for i in seen:
            c = self.ctrls[i]
            if i in self.contents and not c.get("storyboardIdentifier") and i != entry: continue
            if c.tag == "controllerPlaceholder":
                if self.own_nib(c): out[self.nib_name(c) + ".nib"] = self.placeholder_nib(c); names[self.nib_name(c)] = self.nib_name(c)
                continue
            self.controller(c, out)
        app_id = self.apps[0].find("objects/application").get("id") if self.apps else None
        if self.apps:
            out["MainMenu.nib"] = self.app_nib(self.apps[0])
            names = self.with_main_menu(names, seen)
        docs = [self.nib_name(c) for c in self.ctrls.values() if c.get("storyboardIdentifier")]  # the order of insertion into the dictionaries of the identifiers: from the entry point (UIKit) or the scenes in order: they differ only in d0929, where the scenes won
        mine = [k for k in names if k in docs]; same = [k for k in docs if k in mine]; text = lambda ks, g: [x.text for x, _ in cfplist.Dict([(k, 0) for k in ks], g).ordered()]
        need(all(text(mine, g) == text(same, g) for g in (False, True)), "the order of insertion of the identifiers (from the entry point or in the order of the scenes) changes the Info.plist, and only the first was measured by UIKit; the scenes' order won in d0929")
        plist = InfoPlist({"NSStoryboardMainMenu": "MainMenu", "NSViewControllerIdentifiersToNibNames": names,
                           "NSStoryboardVersion": 1})
        if entry in self.ctrls or entry == app_id and app_id: plist["NSStoryboardDesignatedEntryPointIdentifier"] = "MainMenu" if entry == app_id and app_id else self.nib_name(self.ctrls[entry])
        if uids: plist["NSViewControllerIdentifiersToUUIDs"] = uids
        need(not any(c.get("storyboardIdentifier") and c.get("storyboardIdentifier") == c.get("storyboardName") for c in self.ctrls.values() if c.tag == "controllerPlaceholder"), "a reference whose identifier equals the name of its storyboard: the bytes of Info.plist differ in a rule that was not found (d0494)")
        refs = {self.nib_name(c): {**({"NSReferencedControllerIdentifier": c.get("referencedIdentifier")} if c.get("referencedIdentifier") else {}), "NSReferencedStoryboardName": c.get("storyboardName")} for c in (self.ctrls[i] for i in seen) if c.tag == "controllerPlaceholder"}
        if refs: plist["NSViewControllerIdentifiersToExternalStoryboardReferences"] = refs
        plist.quiet = not any(sg.get("kind") != "relationship" and sg.get("destination") in self.ctrls and self.ctrls[sg.get("destination")].tag == "controllerPlaceholder" for sg in self.root.iter("segue"))
        plist.shared = frozenset(self.nib_name(self.ctrls[i]) for i in seen if self.ctrls[i].get("storyboardIdentifier"))
        out["Info.plist"] = plist
        for o in self.dropped: need(o.get("destination") not in self.known, f"the outlet {o.get('property')} of a controller to an object outside its view was not measured")
        return out

    def controller(self, c, out):
        known = {"windowController": {"window", "connections", "userDefinedRuntimeAttributes", "touchBar"}}.get(c.tag, {"connections", "userDefinedRuntimeAttributes", "touchBar"})
        for e in c: need(e.tag in known or e.get("key") in ("view", "tabView", "splitView") or c.tag in CONTAINERS, f"<{e.tag}> in a <{c.tag}> was not measured")
        need(c.tag in ("viewController", "windowController") or c.find("userDefinedRuntimeAttributes") is None, f"runtime attributes of a <{c.tag}> were not measured")
        uid = self.uids[self.nib_name(c)]
        if c.tag == "windowController":
            vc = self.content_vc(c)
            if vc is not None and vc.tag in CONTAINERS:
                need(vc.get("id") != self.root.get("initialViewController"), f"a <{vc.tag}> as the entry point and as the content of a window controller was not measured")
                vuid = self.uid_of(vc)
                out[self.nib_name(c) + ".nib"] = self.container_nib(vc, vuid, c, uid)
                if vc.get("storyboardIdentifier"): out[self.nib_name(vc) + ".nib"] = self.container_nib(vc, vuid)
                for k in self.kids(vc):
                    if self.view_el(k) is not None: out[self.view_nib_name(k) + ".nib"] = self.view_nib(k)
                return
            out[self.nib_name(c) + ".nib"] = self.window_controller_nib(c, vc, uid)
            if vc is not None and vc.tag != "controllerPlaceholder" and self.view_el(vc) is not None: out[self.view_nib_name(vc) + ".nib"] = self.view_nib(vc)
        elif c.tag in CONTAINERS:
            out[self.nib_name(c) + ".nib"] = self.container_nib(c, uid)
            for k in self.kids(c):
                if self.view_el(k) is not None: out[self.view_nib_name(k) + ".nib"] = self.view_nib(k)
        else:
            out[self.nib_name(c) + ".nib"] = self.controller_nib(c, uid)
            if self.view_el(c) is not None: out[self.view_nib_name(c) + ".nib"] = self.view_nib(c)

    def uses_controller(self, c):
        """Outlets of the controller to its view, or actions, outlets and bindings in the view that name the controller."""
        v = self.view_el(c)
        return bool(self.outlets(c)) or v is not None and any(a.get("target") == c.get("id") or a.get("destination") == c.get("id") for a in v.iter() if a.tag != "segue")

    def outlets(self, c):
        """The controller's outlets whose destination is in its view; ibtool drops the others."""
        v = self.view_el(c)
        ids = {e.get("id") for e in v.iter()} if v is not None else set()
        mine = [o for o in c.findall("connections/outlet") if o.get("destination") in ids]; objs = {e.get("id") for e in self.cobjs(c)} | {o.get("id") for o in self.scene_of[c.get("id")].findall("objects/customObject") if o.get("sceneMemberID") == "firstResponder"}  # an outlet to the First Responder is dropped (g10)
        for o in c.findall("connections/outlet"):
            if o not in mine and o.get("destination") != c.get("id") and o.get("destination") not in objs: self.dropped.append(o)
        return mine

    def title(self, b, c):
        if c.get("title") is None: return []
        key = f"{c.get('id')}.title"; own = self.base and c.get("title")
        return [f("NSTitle", "object", O("NSLocalizableString", f("NS.bytes", "data", c.get("title").encode()), f("NSKey", "object", b.s(key)), f("NSDev", "object", b.s(c.get("title")))) if own else b.s(c.get("title")))]

    def swapper(self, b, c, sw, uid, templates, tail, content=False, numbered=None, cos=((), ())):
        """The controller object of a nib: a class swapper, or a plain NSViewController for a show destination whose view uses it (ShowOutletPlain)."""
        cust = c.get("customClass"); cls, _ = CONTROLLERS[c.tag]; hosting = c.tag == "hostingController"
        body = ([f("NSNibName", "object", b.s(self.view_nib_name(c)))] if self.view_el(c) is not None else []) + ([f("NSStoryboardIdentifier", "object", b.s(c.get("storyboardIdentifier")))] if c.get("storyboardIdentifier") is not None else []) + \
               self.title(b, c) + ([f("NSReuseIdentifierKey", "object", b.s(c.get("identifier")))] if c.get("identifier") is not None else []) + \
               ([f("NSStoryboardSegueTemplates", "object", b.arr(templates, "NSArray"))] if templates else [])
        if c.tag == "windowController": return
        if self.view_el(c) is not None: body += [f("NSExternalObjectsTableForViewLoading", "object", self.table(b, c, sw, numbered or [], cos))]
        single = self.single(c)
        body += [f("showSeguePresentationStyle", "int8", int(single)), f("uniqueIdentifierForStoryboardCompilation", "object", b.s(uid))] + self.options(b, single, uid)
        plain = (self.shown(c) or content and not self.uses_controller(c) and not c.get("storyboardIdentifier")) and not cust and c.tag == "viewController"
        if plain: sw.cls = cls; sw.fields = body; return
        sw.cls = "NSClassSwapper"; name = mangled(cust, c.get("customModule")) if cust else cls
        sw.fields = [f("NSClassName", "object", b.s(name)), f("NSOriginalClassName", "object", b.s(cls))] + body + tail + ([f("NSTransitionStyle", "int8", 0)] if c.tag == "pagecontroller" else [])

    def single(self, c):
        need(c.get("showSeguePresentationStyle") in (None, "single"), f"unsupported showSeguePresentationStyle={c.get('showSeguePresentationStyle')} on <{c.tag}>")
        return c.get("showSeguePresentationStyle") == "single"

    def options(self, b, single, uid): return [f("NSStoryboardSegueDestinationOptions", "object", b.arr([b.s("NSSingleInstancePresentationIdentifier"), b.s(uid)], "NSDictionary"))] if single else []

    def table(self, b, c, sw, templates, cos=((), ())):
        named = self.ctl_named(c); me = [sw] if self.uses_controller(c) else []
        objs = list(cos[0]) + (me if named else []) + list(cos[1]) + ([] if named else me) + templates; cls = "NSMutableDictionary" if self.late else "NSDictionary"
        return b.arr([x for i, o in enumerate(objs, 1) for x in (b.s(f"UpstreamPlaceholder-{i}"), o)], cls) if objs else b.empty(cls)

    KINDS = {"show": "NSStoryboardShowSegueTemplate", "modal": "NSStoryboardModalSegueTemplate", "sheet": "NSStoryboardSheetSegueTemplate", "popover": "NSStoryboardPopoverSegueTemplate",
             "embed": "NSStoryboardEmbedSegueTemplate", "custom": "NSStoryboardSegueTemplate"}
    EDGE = {"minX": 0, "minY": 1, "maxX": 2, "maxY": 3}

    def segs(self, c):
        """(source element or None, segue) of a controller: those of its view in document order, then its own (started by code)."""
        v = self.view_el(c); out = [(e, sg) for e in v.iter() for sg in e.findall("connections/segue")] if v is not None else []
        return out + [(None, sg) for sg in c.findall("connections/segue") if sg.get("kind") != "relationship"]

    def templates(self, b, c):
        """[(template object, segue, source)] in the order of the controller's object table: the segues of the view backwards (before macOS 15), then the controller's own."""
        out = []; sgs = self.segs(c); v = self.view_el(c)
        if any(sg.get("kind") == "popover" for _, sg in sgs):  # s2-w: ibtool numbers the placeholders of a popover before those of the controller and of other segues, by a rule that was not found
            named = {a.tag for a in (v.iter() if v is not None else []) if a.tag != "segue" and c.get("id") in (a.get("target"), a.get("destination"))} | ({"outlet"} if self.outlets(c) else set())
            need(len(sgs) == 1 and named <= {"action"}, "a popover segue next to another segue, or next to an outlet or binding that names the controller, was not measured")
        for src, sg in sgs:
            kind = sg.get("kind"); need(kind in self.KINDS, f"unsupported segue kind {kind}"); dest = self.ctrls.get(sg.get("destination")); need(dest is not None, f"the segue destination {sg.get('destination')} is not a controller")
            extra = set(sg.attrib) - {"destination", "kind", "id", "identifier", "customClass", "customModule", "customModuleProvider", "popoverAnchorView", "popoverBehavior", "preferredEdge"}
            need(not extra, f"unsupported {sorted(extra)} on <segue>")
            need(src is not None or kind == "show" or kind in ("modal", "sheet"), f"a {kind} segue started by its controller was not measured")
            need((kind == "custom") == (sg.get("customClass") is not None), f"a {kind} segue with customClass was not measured")
            need(kind == "popover" or not {"popoverAnchorView", "popoverBehavior", "preferredEdge"} & set(sg.attrib), f"popover attributes on a {kind} segue")
            trigger = "IBSegueTriggerManual" if src is None else "IBSegueTriggerViewDidLoad" if kind == "embed" else "IBSegueTriggerAction"
            fs = ([f("NSIdentifier", "object", b.s(sg.get("identifier")))] if sg.get("identifier") is not None else []) + [f("NSTrigger", "object", b.s(trigger))]
            if kind == "custom": fs.append(f("NSSegueClassName", "object", b.s(mangled(sg.get("customClass"), sg.get("customModule")))))
            fs.append(f("NSDestinationControllerIdentifier", "object", b.s(self.nib_name(dest))))
            if kind == "show": fs.append(f("NSUniqueControllerIdentifier", "object", b.s(self.uids[self.nib_name(dest)])) if self.nib_name(dest) in self.uids else f("NSUniqueControllerIdentifier", "nil"))
            if kind == "popover":
                need(sg.get("popoverBehavior") in (None, "a", "s", "t") and sg.get("preferredEdge") in (None, *self.EDGE), "unsupported popover behaviour or edge")
                fs += [f("NSAnchorView", "nil"), f("NSPopoverBehavior", "int8", 1), f("NSPreferredEdge", "int8", self.EDGE.get(sg.get("preferredEdge"), 3)), f("NSHasFullSizeContent", "true")]
            if kind == "embed": fs.append(f("NSContainerView", "nil"))
            out.append((O(self.KINDS[kind], *fs), sg, src))
        mine = [x for x in out if x[2] is not None]; own = [x for x in out if x[2] is None]
        return own + mine, (mine if self.late else mine[::-1]) + own  # the array of the segue templates and the object table: those that code starts come first in the array, last in the table

    def cobjs(self, c):
        """The custom objects of a controller's scene (not the First Responder), in document order."""
        return [o for o in self.scene_of[c.get("id")].findall("objects/customObject") if o.get("sceneMemberID") != "firstResponder"]

    def cobj(self, b, e, ref=False):
        """A custom object of a scene is an object of the controller's nib: a class swapper from NSObject to its class, a plain object for a class of AppKit itself."""
        if e.get("customClass") in appkit.COCOA_OBJECTS:  # a class of AppKit: a plain object; one that the view's nib names has a class reference (p21)
            cn = b.s(e.get("customClass")); return O("NSCustomObject", *([f("IBClassReference", "object", O("IBClassReference", f("IBClassName", "object", cn), f("IBModuleName", "nil"), f("IBModuleProvider", "nil")))] if ref else []), f("NSClassName", "object", cn))
        name = mangled(e.get("customClass"), e.get("customModule")) if e.get("customClass") else "NSObject"
        return O("NSClassSwapper", f("NSClassName", "object", b.s(name)), f("NSOriginalClassName", "object", b.s("NSObject")), appkit.yn("NSInitializeWithInit", True))

    def scene_objects(self, b, c):
        """[(element, object)] of the custom objects and user defaults controllers of a controller's scene, in document order (d0649, o12, o13)."""
        us = self.scene_of[c.get("id")].findall("objects/userDefaultsController")
        need(all(u.get("representsSharedInstance") == "YES" and len(u.attrib) == 2 for u in us), "a user defaults controller that is not the shared instance was not measured")
        return [(e, self.cobj(b, e, True) if e.tag == "customObject" else O("NSUserDefaultsController", appkit.yn("NSSharedInstance", True))) for e in self.scene_of[c.get("id")].findall("objects/*") if e.tag == "userDefaultsController" or e in self.cobjs(c)]

    def ctl_named(self, c):
        """An element of the view names the controller as a target or a destination (and not only the controller's own outlets lead to the view)."""
        v = self.view_el(c)
        return v is not None and any(a.get(k) == c.get("id") for a in v.iter() if a.tag != "segue" for k in ("target", "destination"))

    def named_cobjs(self, c):
        """The custom objects that an element of the view names (a target or a destination); the placeholders of these come before the controller's, those of objects that only have outlets into the view after it (p19)."""
        v = self.view_el(c); named = {a.get(k) for a in (v.iter() if v is not None else []) for k in ("target", "destination")}
        return [e for e in self.cobjs(c) if e.get("id") in named]

    def used_cobjs(self, c):
        """The custom objects that the view's nib needs a placeholder for: an element names them as a target or a destination, or they have an outlet to an element."""
        v = self.view_el(c); ids = self.view_ids(c)
        named = {a.get(k) for a in (v.iter() if v is not None else []) for k in ("target", "destination")}
        return [e for e in self.cobjs(c) if e.get("id") in named or any(q.get("destination") in ids for q in e.findall("connections/outlet"))]

    def view_ids(self, c):
        v = self.view_el(c); return {e.get("id") for e in v.iter()} if v is not None else set()

    def cobj_links(self, b, c, sw, so):
        """The connections inside the controller's nib between the controller and the custom objects of its scene, and between those objects; a connection into the view belongs to the view's nib (view_nib)."""
        obj = {e.get("id"): o for e, o in so}; inside = self.view_ids(c); out = []
        for o in c.findall("connections/outlet"):
            if o.get("destination") in obj: out.append(outlet_conn(b, sw, obj[o.get("destination")], o.get("property")))
        for e, o in so:
            for q in e.findall("connections/outlet"):
                d = q.get("destination"); need(d == c.get("id") or d in obj or d in inside, f"the outlet {q.get('property')} of a custom object to an object outside the scene's controller and view was not measured")
                if d == c.get("id"): out.append(outlet_conn(b, obj[e.get("id")], sw, q.get("property")))
                elif d in obj: out.append(outlet_conn(b, obj[e.get("id")], obj[d], q.get("property")))
            need(e.find("connections") is None or all(q.tag == "outlet" for q in e.find("connections")), "a connection of a custom object that is not an outlet was not measured")
        return out

    def defaults(self, c):
        """The user defaults controllers of a controller's scene: objects of its nib, after the controller and its segue templates (d0649)."""
        us = self.scene_of[c.get("id")].findall("objects/userDefaultsController")
        need(all(u.get("representsSharedInstance") == "YES" and len(u.attrib) == 2 for u in us), "a user defaults controller that is not the shared instance was not measured")
        return [O("NSUserDefaultsController", appkit.yn("NSSharedInstance", True)) for _ in us]

    def runtime(self, b, c, sw):
        """The runtime attributes of a controller: one connector (strings and nil), before the others (d0347)."""
        rt = c.findall("userDefinedRuntimeAttributes/userDefinedRuntimeAttribute")
        if not rt: return []
        need(c.get("customClass") or c.tag == "windowController", f"runtime attributes of a <{c.tag}> without a custom class were not measured")
        need(all(a.get("type") in ("string", "nil") and a.find("*") is None for a in rt), f"a runtime attribute of a <{c.tag}> that is not a plain string or nil was not measured")
        null = O("NSNull"); val = lambda a: b.s(a.get("value") or "") if a.get("type") == "string" else null
        return [O("NSIBUserDefinedRuntimeAttributesConnector", f("NSObject", "object", sw), f("NSValues", "object", b.arr([val(a) for a in rt], "NSArray")), f("NSKeyPaths", "object", b.arr([b.s(a.get("keyPath")) for a in rt], "NSArray")))]

    def touch_bar(self, b, tb):
        allowed_attrs = {
            "id", "key", "customClass", "customModule", "customModuleProvider",
            "customizationIdentifier", "principalItemIdentifier",
            "defaultItemIdentifiers", "customizationAllowedItemIdentifiers",
            "customizationRequiredItemIdentifiers", "escapeKeyReplacementItemIdentifier",
        }
        extra_attrs = set(tb.attrib) - allowed_attrs
        need(not extra_attrs, f"unsupported {sorted(extra_attrs)} on <touchBar>")
        item_tags = {"touchBarItem", "touchBarSpacerItem", "touchBarGroupItem", "touchBarPopoverItem", "colorPickerTouchBarItem", "sliderTouchBarItem", "sharingServicePickerTouchBarItem"}
        items = []
        for child in tb:
            if child.tag == "touchBarItems":
                for it in child:
                    need(it.tag in item_tags, f"unsupported element <{it.tag}> in <touchBarItems>")
                    items.append(self._touch_bar_item(b, it))
            elif child.tag in item_tags:
                items.append(self._touch_bar_item(b, child))
            elif child.tag == "connections":
                for conn in child:
                    need(conn.tag == "outlet", f"unsupported connection <{conn.tag}> in <touchBar>")
                    extra_c = set(conn.attrib) - {"id", "property", "destination"}
                    need(not extra_c, f"unsupported {sorted(extra_c)} on <outlet> in <touchBar>")
            else:
                need(False, f"unsupported element <{child.tag}> in <touchBar>")
        fields = []
        if tb.get("customizationIdentifier"):
            fields.append(f("NSTouchBarCustomizationIdentifier", "object", b.s(tb.get("customizationIdentifier"))))
        if tb.get("principalItemIdentifier"):
            fields.append(f("NSTouchBarPrincipalItemIdentifier", "object", b.s(tb.get("principalItemIdentifier"))))
        if tb.get("escapeKeyReplacementItemIdentifier"):
            fields.append(f("NSTouchBarEscapeKeyReplacementItemIdentifier", "object", b.s(tb.get("escapeKeyReplacementItemIdentifier"))))
        for attr, key in (
            ("defaultItemIdentifiers", "NSTouchBarDefaultItemIdentifiers"),
            ("customizationAllowedItemIdentifiers", "NSTouchBarCustomizationAllowedItemIdentifiers"),
            ("customizationRequiredItemIdentifiers", "NSTouchBarCustomizationRequiredItemIdentifiers"),
        ):
            if tb.get(attr):
                ids = [x.strip() for x in tb.get(attr).split(",") if x.strip()]
                fields.append(f(key, "object", b.arr([b.s(x) for x in ids], "NSArray")))
        if items:
            fields.append(f("NSTouchBarItems", "object", b.arr(items, "NSArray")))
        if tb.get("customClass"):
            name = mangled(tb.get("customClass"), tb.get("customModule"))
            return O("NSClassSwapper", f("NSClassName", "object", b.s(name)), f("NSOriginalClassName", "object", b.s("NSTouchBar")), *fields)
        return O("NSTouchBar", *fields)

    def _touch_bar_item(self, b, it):
        base_allowed = {"id", "identifier", "visibilityPriority", "customizationLabel", "customClass", "customModule", "customModuleProvider"}
        if it.tag == "touchBarSpacerItem":
            allowed = base_allowed | {"flexibleSpace", "fixedSpace", "spacerType"}
        elif it.tag == "touchBarPopoverItem":
            allowed = base_allowed | {"collapsedRepresentationLabel", "showsCloseButton"}
        else:
            allowed = base_allowed
        extra = set(it.attrib) - allowed
        need(not extra, f"unsupported {sorted(extra)} on <{it.tag}>")
        fields = []
        if it.get("identifier"):
            fields.append(f("NSTouchBarItemIdentifier", "object", b.s(it.get("identifier"))))
        if it.get("customizationLabel"):
            fields.append(f("NSTouchBarItemCustomizationLabel", "object", b.s(it.get("customizationLabel"))))
        if it.get("visibilityPriority") is not None:
            fields.append(f("NSTouchBarItemVisibilityPriority", "float", float(it.get("visibilityPriority"))))
        if it.tag == "touchBarSpacerItem":
            need(len(it) == 0, f"unsupported children in <{it.tag}>")
            cls = "NSTouchBarItem"
            if it.get("flexibleSpace") == "YES":
                fields.append(f("NSTouchBarItemIdentifier", "object", b.s(it.get("identifier") or "NSTouchBarItemIdentifierFlexibleSpace")))
            elif it.get("fixedSpace"):
                fields.append(f("NSTouchBarItemIdentifier", "object", b.s(it.get("identifier") or "NSTouchBarItemIdentifierFixedSpaceSmall")))
        elif it.tag == "touchBarPopoverItem":
            cls = "NSPopoverTouchBarItem"
            if it.get("collapsedRepresentationLabel") is not None:
                fields.append(f("NSCollapsedRepresentationLabel", "object", b.s(it.get("collapsedRepresentationLabel"))))
            if it.get("showsCloseButton") is not None:
                fields.append(f("NSShowsCloseButton", "true" if it.get("showsCloseButton") == "YES" else "false"))
            for ch in it:
                if ch.tag == "touchBar":
                    key = "NSPressAndHoldTouchBar" if ch.get("key") == "pressAndHoldTouchBar" else "NSPopoverTouchBar"
                    fields.append(f(key, "object", self.touch_bar(b, ch)))
                elif ch.tag == "view":
                    fields.append(f("NSCollapsedRepresentation", "object", O("NSView")))
                elif ch.tag == "connections":
                    for conn in ch:
                        need(conn.tag == "outlet", f"unsupported connection <{conn.tag}> in <{it.tag}>")
                else:
                    need(False, f"unsupported element <{ch.tag}> in <{it.tag}>")
        else:
            view_tags = {"button", "textField", "imageView", "slider", "segmentedControl", "colorWell", "view", "customView"}
            has_custom = False
            for ch in it:
                if ch.tag == "viewController":
                    has_custom = True
                    vc_name = mangled(ch.get("customClass"), ch.get("customModule")) if ch.get("customClass") else "NSViewController"
                    fields.append(f("NSTouchBarItemViewController", "object", O("NSClassSwapper", f("NSClassName", "object", b.s(vc_name)), f("NSOriginalClassName", "object", b.s("NSViewController")))))
                elif ch.tag in view_tags:
                    has_custom = True
                    fields.append(f("NSTouchBarItemView", "object", O("NSView")))
                elif ch.tag == "connections":
                    for conn in ch:
                        need(conn.tag == "outlet", f"unsupported connection <{conn.tag}> in <{it.tag}>")
                else:
                    need(False, f"unsupported element <{ch.tag}> in <{it.tag}>")
            cls = "NSCustomTouchBarItem" if has_custom else "NSTouchBarItem"
        if it.get("customClass"):
            name = mangled(it.get("customClass"), it.get("customModule"))
            return O("NSClassSwapper", f("NSClassName", "object", b.s(name)), f("NSOriginalClassName", "object", b.s(cls)), *fields)
        return O(cls, *fields)

    def controller_nib(self, c, uid):
        need(c.tag in ("viewController", "pagecontroller", "hostingController"), f"<{c.tag}> is not supported yet")
        b = Builder(); root = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject"))); sw = O("NSClassSwapper"); full, table = self.templates(b, c); tmpl = [t for t, _, _ in full]
        so = self.scene_objects(b, c); used = self.used_cobjs(c); named = self.named_cobjs(c)
        tb_el = c.find("touchBar")
        tb_obj = self.touch_bar(b, tb_el) if tb_el is not None else None
        extra_tail = [f("connectionsRequireClassSwapperForStoryboardCompilation", "false")] if not self.shown(c) else []
        if tb_obj is not None:
            extra_tail.append(f("NSNibTouchBar", "object", tb_obj))
        self.swapper(b, c, sw, uid, tmpl, extra_tail, numbered=[t for t, _, src in full if src is not None], cos=([o for e, o in so if e in used and e in named], [o for e, o in so if e in used and e not in named]))
        ph = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("NSStoryboardPlaceholder")))
        app = O("NSCustomObject", f("NSClassName", "object", b.s("NSApplication"))); blank = [O("NSNibExternalObjectPlaceholder")] if self.blank(c) else []
        parts = {"sw": outlet_conn(b, sw, ph, "storyboard")}
        for i, t in enumerate(tmpl): parts[f"t{i}.controller"] = outlet_conn(b, t, sw, "controller"); parts[f"t{i}.storyboard"] = outlet_conn(b, t, ph, "storyboard")
        names = [f"t{i}.{k}" for i in range(len(tmpl)) for k in ("controller", "storyboard")]; names.insert(2 * min(self.uuids.get("sw_at", 0), len(tmpl)), "sw")  # its place changes between runs (an NSSet)
        ud = [o for _, o in so]; need(not (ud and blank), "a user defaults controller next to a placeholder was not measured")
        link = self.cobj_links(b, c, sw, so)
        extra_keys = [tb_obj] if tb_obj is not None else []
        extra_parents = [sw] if tb_obj is not None else []
        return finish(b, root, [], self.runtime(b, c, sw) + [outlet_conn(b, root, sw, "sceneController")] + link + [parts[k] for k in names], [sw, *[t for t, _, _ in table], *ud, *blank, app, ph, *extra_keys], [root] + [sw] * len(tmpl) + [root] * (2 + len(blank) + len(ud)) + extra_parents)[0]

    def kids(self, c):
        """The controllers of the tab or split items of a container, in the document's order."""
        rel = "tabItems" if c.tag == "tabViewController" else "splitItems"; out = []
        for sg in c.findall("connections/segue"):
            need(sg.get("kind") == "relationship" and sg.get("relationship") == rel, f"a {sg.get('kind')} segue of a <{c.tag}> was not measured")
            k = self.ctrls.get(sg.get("destination")); need(k is not None and k.tag in ("viewController", "controllerPlaceholder"), f"an item of a <{c.tag}> that is not a view controller was not measured"); out.append(k)
        need(sum(k.tag == "controllerPlaceholder" for k in out) <= 2, "more than two storyboard references as items of one container, which ibtool writes in an order that was not found")
        return out

    def kid(self, b, nib, k):
        """The controller object of an item of a container: a placeholder for a storyboard reference, else a controller that the item's own nib loads."""
        if k.tag == "controllerPlaceholder": kid = O("NSStoryboardControllerPlaceholder", f("NSStoryboardIdentifier", "object", b.s(self.nib_name(k)))); nib.add(kid, None); return kid
        kid = O("NSViewController"); nib.add(kid, None); self.swapper(b, k, kid, self.uid_of(k), [], [f("connectionsRequireClassSwapperForStoryboardCompilation", "false")] if k.get("storyboardIdentifier") else [], True); return kid

    OPTIONS = {"crossfade": 1, "slideUp": 16, "slideDown": 32, "slideLeft": 64, "slideRight": 128, "slideForward": 320, "slideBackward": 384, "allowUserInteraction": 4096}
    BEHAVIOUR = {"default": (0, False, 250.0), "sidebar": (1, True, 260.0), "contentList": (2, False, 255.0), "inspector": (3, True, 261.0)}
    SEPARATOR = {"automatic": 0, "none": 1, "line": 2, "shadow": 3}

    def container_nib(self, c, uid, wc=None, wuid=None):
        """The nib of a tab or split view controller: the controller with its view, the items (each with its controller) and what ibtool adds for them."""
        tab = c.tag == "tabViewController"; ITEM, VIEW = ("tabViewItem", "tabView") if tab else ("splitViewItem", "splitView")
        mine = {"id", "sceneMemberID", "storyboardIdentifier", "customClass", "customModule", "customModuleProvider", "title", "showSeguePresentationStyle"} | ({"selectedTabViewItemIndex", "tabStyle", "canPropagateSelectedChildViewControllerTitle"} if tab else set())
        need(set(c.attrib) <= mine, f"unsupported {sorted(set(c.attrib) - mine)} on <{c.tag}>")
        need({e.tag for e in c} <= {f"{ITEM}s", VIEW, "connections", *(["viewControllerTransitionOptions"] if tab else [])}, f"unsupported element in <{c.tag}>")
        need(not tab or c.find(VIEW) is None or c.find(VIEW).get("type") in (None, "noTabsNoBorder") or c.find(VIEW).get("type") == "topTabsBezelBorder" and c.get("tabStyle") is None, "a tab view of this type (or with this tabStyle) in a <tabViewController> was not measured: ibtool changes its flags (s2-u2 w5, s2-u3 y3)")
        kids = self.kids(c); items = c.findall(f"{ITEM}s/{ITEM}"); need(len(items) == len(kids) > 0, f"the items of a <{c.tag}> do not match its segues")
        tv = c.find(VIEW); need(tv is not None and tv.get("key") == VIEW, f"a <{c.tag}> without its view")
        need(tv.find(f"{ITEM}s/*") is None, f"the {VIEW} of a <{c.tag}> has {ITEM}s of its own: ibtool adds a next key view by a rule that was not measured (d0307)")
        for k in kids: need(k.tag == "controllerPlaceholder" or not self.segs(k), "a controller with segues as an item of a tab or split view was not measured")
        old = self.old_outlets(c); tv = copy.deepcopy(tv)
        if old and not any(o.get("property") == "delegate" for o in tv.findall("connections/outlet")): ET.SubElement(tv.find("connections") if tv.find("connections") is not None else ET.SubElement(tv, "connections"), "outlet", {"property": "delegate", "destination": c.get("id"), "id": "dlg-" + c.get("id")})
        d = self.doc(c); win = None
        if wc is not None:  # the container is the content of a window controller: one nib holds both
            win = wc.find("window[@key='window']"); self.window_checks(wc, win); d.find("objects").append(win)
        d.find("objects").append(tv)
        self.frames(self.nib_name(wc if wc is not None else c) + ".nib", d)
        nib = appkit.Nib(d, self.module, self.target, self.base); nib.story = True; nib.late = self.late; nib.known = self.known; b = nib.b; nib.el[c.get("id")] = c
        root = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject"))); nib.root = root; sw = O("NSClassSwapper"); nib.ids[c.get("id")] = sw
        phs = [O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("NSStoryboardPlaceholder"))) for _ in range(len(kids) + 1 + (wc is not None))]; n = len(kids); ctl, objs, tpl = [], [], None
        for ph in (phs[n - 1::-1] + [phs[n]] if wc is not None else phs[n - 1::-1]): nib.add(ph, None)
        if wc is not None:
            for k in kids:
                kid = self.kid(b, nib, k); ctl.append(kid)
            wctl = O("NSWindowController"); nib.add(wctl, None); nib.ids[wc.get("id")] = wctl; nib.el[wc.get("id")] = wc; tpl = appkit.window(nib, win, wctl)
        nib.add(sw, tpl); view = nib.view(tv, None, parent=sw); objs = []
        for e in items[::-1]:
            need(set(e.attrib) <= ({"id", "identifier", "label", "image", "userLabel"} if tab else {"id", "behavior", "canCollapse", "collapsed", "holdingPriority", "separatorStyle"}) and not len(e), f"unsupported attribute or content on <{ITEM}>")
            objs.append(nib.add(O("NSTabViewItem" if tab else "NSSplitViewItem"), sw))
        nib.add(O("NSCustomObject", f("NSClassName", "object", b.s("NSApplication"))), None); nib.add(phs[-1], None); body = []; udra = []; after = []
        for k, ph in zip(kids, phs) if wc is None else []:
            kid = self.kid(b, nib, k); ctl.append(kid)
        items_doc = items; objs = objs[::-1]; flag = nib.flag; num = b.num
        for e, o_ in zip(items, objs):
            keys, vals = [], []
            if tab:
                name = e.get("identifier"); image = nib.image(e.get("image"), None) if e.get("image") else None
                o_.fields = [*([f("NSIdentifier", "object", b.s(name))] if name else []), *([f("NSLabel", "object", b.s(e.get("label")))] if e.get("label") is not None else []), f("NSColor", "object", nib.system("controlColor")), *([f("NSImage", "object", image)] if image else [])]
                if image: keys.append("image"); vals.append(image)
                if name: keys.append("identifier"); vals.append(b.s(name))
            else:
                mode, can, prio = self.BEHAVIOUR[e.get("behavior", "default")] if e.get("behavior", "default") in self.BEHAVIOUR else need(False, f"unsupported behavior={e.get('behavior')} on <splitViewItem>")
                if mode == 0: can, prio = e.get("canCollapse") == "YES", float(e.get("holdingPriority", 250))
                sep = self.SEPARATOR.get(e.get("separatorStyle", "automatic")); need(sep is not None, f"unsupported separatorStyle={e.get('separatorStyle')} on <splitViewItem>")
                o_.fields = [*([ival("NSSplitViewItemBehavior", mode)] if mode else [f("NSSplitViewItemHoldingPriority", "float", prio)] if prio != 250 else []), *([appkit.yn("NSSplitViewItemCanCollapseFromDrag", True), appkit.yn("NSSplitViewItemCanCollapseFromDoubleClick", True)] if mode == 0 and can else []),
                             *([appkit.yn("NSSplitViewItemHoldingCollapsed", True)] if e.get("collapsed") == "YES" else []), f("NSSplitViewItemViewController", "nil"), *([ival("NSSplitViewItemTitlebarSeparatorStyle", sep)] if sep else [])]
                keys, vals = ["collapsed", "canCollapse", "holdingPriority"], [flag(e.get("collapsed") == "YES"), flag(can), num(prio)]
            if keys: udra.append(O("NSIBUserDefinedRuntimeAttributesConnector", f("NSObject", "object", o_), f("NSValues", "object", b.arr(vals, "NSArray")), f("NSKeyPaths", "object", b.arr([b.s(x) for x in keys], "NSArray"))))
        udra = udra[::-1]
        sw.cls = "NSClassSwapper"; cust = c.get("customClass"); name = mangled(cust, c.get("customModule")) if cust else CONTROLLERS[c.tag][0]
        plain = (self.shown(c) or wc is not None) and not cust and not c.get("storyboardIdentifier")  # the target of an embed or action segue (and the content of a window) is a plain controller
        every = b.arr(objs, "NSArray"); tail = ([] if plain or wc is not None and not c.get("storyboardIdentifier") else [f("connectionsRequireClassSwapperForStoryboardCompilation", "false")]) + [f("privateRelationshipSegueTrackingItems", "object", every)]
        if tab: tail += [f("NSTabView", "object", view)]
        else: tail += [appkit.yn("NSIsVertical", False), f("NSSplitView", "object", view)]
        single = self.single(c); more = []
        if tab:
            style = c.get("tabStyle"); need(style in (None, "toolbar", "unspecified", "segmentedControlOnTop", "segmentedControlOnBottom", "automatic"), f"unsupported tabStyle={style} on <tabViewController>")
            if style in ("toolbar", "unspecified"): more.append(ival("NSViewControllerTabStyle", 2 if style == "toolbar" else -1))
            opt = c.find("viewControllerTransitionOptions")
            if opt is not None:
                need(set(opt.attrib) <= {"key", *self.OPTIONS}, f"unsupported {sorted(set(opt.attrib) - set(self.OPTIONS) - {'key'})} on <viewControllerTransitionOptions>")
                value = sum(v for k_, v in self.OPTIONS.items() if opt.get(k_) == "YES"); need(not (opt.get("crossfade") == "YES" and opt.get("allowUserInteraction") == "YES"), "crossfade with allowUserInteraction was not measured")
                if value: more.append(ival("NSViewControllerTransitionOption", value))
            if c.get("selectedTabViewItemIndex") is not None: more.append(ival("NSSelectedTabViewItemIndex", int(c.get("selectedTabViewItemIndex"))))
            if c.get("canPropagateSelectedChildViewControllerTitle") == "NO": more.append(f("NSTabViewControllerCanPropagateSelectedChildViewControllerTitle", "true"))
        sw.fields = ([] if plain else [f("NSClassName", "object", b.s(name)), f("NSOriginalClassName", "object", b.s(CONTROLLERS[c.tag][0]))]) + ([f("NSStoryboardIdentifier", "object", b.s(c.get("storyboardIdentifier")))] if c.get("storyboardIdentifier") else []) + \
                    self.title(b, c) + [ival("showSeguePresentationStyle", int(single)), f("uniqueIdentifierForStoryboardCompilation", "object", b.s(uid))] + self.options(b, single, uid) + tail + more
        if plain: sw.cls = CONTROLLERS[c.tag][0]
        early, first, notes, bound = appkit.connections(nib)
        own = []
        for o in c.findall("connections/outlet"):
            need(o.get("property") == VIEW and o.get("destination") == tv.get("id"), f"unsupported outlet {o.get('property')} of a <{c.tag}>"); own.append(outlet_conn(b, sw, view, VIEW))
        if old and not own: own.append(outlet_conn(b, sw, view, VIEW))
        conns = [O("NSNibOutletConnector", f("NSSource", "object", o_), f("NSDestination", "object", k), f("NSLabel", "object", b.s("viewController"))) for o_, k in zip(objs, ctl)] + [outlet_conn(b, root, wctl if wc is not None else sw, "sceneController")] + [outlet_conn(b, o, ph, "storyboard") for o, ph, k in zip(ctl, phs, kids) if k.tag != "controllerPlaceholder"] + [outlet_conn(b, sw, phs[n], "storyboard")]
        if wc is not None: wctl.cls = "NSClassSwapper" if wc.get("customClass") else "NSWindowController"; conns += [outlet_conn(b, wctl, phs[-1], "storyboard"), outlet_conn(b, wctl, tpl, "window")]
        conns += early + first + own + udra
        sw_udra = O("NSIBUserDefinedRuntimeAttributesConnector", f("NSObject", "object", sw), f("NSValues", "object", b.arr([every], "NSArray")), f("NSKeyPaths", "object", b.arr([b.s(ITEM + "s")], "NSArray")))
        if wc is not None:
            conns += [sw_udra, O("NSIBUserDefinedRuntimeAttributesConnector", f("NSObject", "object", tpl), f("NSValues", "object", b.arr([sw], "NSArray")), f("NSKeyPaths", "object", b.arr([b.s("contentViewController")], "NSArray")))] + bound
            wsingle = self.single(wc); cust = wc.get("customClass")
            wctl.fields = ([f("NSClassName", "object", b.s(mangled(cust, wc.get("customModule")))), f("NSOriginalClassName", "object", b.s("IBNSWindowController"))] if cust else []) + [f("IBWindowTemplate", "object", tpl), f("IBWindowTemplateContentViewController", "object", sw)] + \
                ([f("explicitStoryboardIdentifier", "object", b.s(wc.get("storyboardIdentifier")))] if wc.get("storyboardIdentifier") else []) + [f("showSeguePresentationStyle", "int8", int(wsingle)), f("uniqueIdentifierForStoryboardCompilation", "object", b.s(wuid))] + self.options(b, wsingle, wuid)
            need(not notes, "accessibility in a tab or split view controller's window content was not measured"); return self.done(b, root, nib.windows, conns, notes, len(bound), [o for o, _ in nib.table], [p for _, p in nib.table])
        conns += [sw_udra] + bound
        keys, parents = [o for o, _ in nib.table], [p for _, p in nib.table]
        need(not notes, "accessibility in a tab or split view controller was not measured"); return self.done(b, root, [], conns, notes, len(bound), keys, parents)

    def blank(self, c):
        """A <placeholder> in place of the First Responder object adds a placeholder without a name to the controller's nib."""
        return any(p.tag == "placeholder" and p.get("sceneMemberID") == "firstResponder" for p in self.scene_of[c.get("id")].findall("objects/*"))

    def placeholder_nib(self, c):
        b = Builder(); root = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject"))); app = O("NSCustomObject", f("NSClassName", "object", b.s("NSApplication")))
        ph = O("NSStoryboardControllerPlaceholder", f("NSStoryboardIdentifier", "object", b.s(self.nib_name(c)))); ext = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("NSStoryboardPlaceholder")))
        return finish(b, root, [], [outlet_conn(b, root, ph, "sceneController")], [ph, app, ext], [root, root, root])[0]

    def window_controller_nib(self, wc, vc, uid):
        single = self.single(wc)
        d = self.doc(wc); win = wc.find("window[@key='window']"); self.window_checks(wc, win); d.find("objects").append(win)
        self.frames(self.nib_name(wc) + ".nib", d)
        nib = appkit.Nib(d, self.module, self.target, self.base); nib.story = True; nib.late = self.late; nib.known = self.known; b = nib.b; nib.el[wc.get("id")] = wc
        root = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject"))); nib.root = root
        ph1 = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("NSStoryboardPlaceholder")))
        if vc is not None: nib.add(ph1, None)
        ctl = O("NSWindowController"); nib.add(ctl, None)
        nib.ids[wc.get("id")] = ctl; tpl = appkit.window(nib, win, ctl)
        if vc is None: sw = None
        elif vc.tag == "controllerPlaceholder":
            sw = O("NSStoryboardControllerPlaceholder", f("NSStoryboardIdentifier", "object", b.s(self.nib_name(vc)))); nib.add(sw, tpl)
        else:
            sw = O("NSClassSwapper"); nib.add(sw, tpl)
        full, tbl = self.templates(b, vc) if vc is not None and vc.tag != "controllerPlaceholder" else ([], [])
        if vc is not None and vc.tag != "controllerPlaceholder":
            self.swapper(b, vc, sw, self.uid_of(vc), [t for t, _, _ in full], [f("connectionsRequireClassSwapperForStoryboardCompilation", "false")] if vc.get("storyboardIdentifier") else [], True, numbered=[t for t, _, src in full if src is not None])
            for t, _, _ in tbl: nib.add(t, sw)
        cust = wc.get("customClass")
        if cust: ctl.cls = "NSClassSwapper"
        tb_el = wc.find("touchBar")
        tb_obj = self.touch_bar(b, tb_el) if tb_el is not None else None
        ctl.fields = ([f("NSClassName", "object", b.s(mangled(cust, wc.get("customModule")))), f("NSOriginalClassName", "object", b.s("IBNSWindowController"))] if cust else []) + [
            f("IBWindowTemplate", "object", tpl), *([f("IBWindowTemplateContentViewController", "object", sw)] if sw else []),
            *([f("explicitStoryboardIdentifier", "object", b.s(wc.get("storyboardIdentifier")))] if wc.get("storyboardIdentifier") else []), f("showSeguePresentationStyle", "int8", int(single)),
            f("uniqueIdentifierForStoryboardCompilation", "object", b.s(uid))] + self.options(b, single, uid) + ([f("NSNibTouchBar", "object", tb_obj)] if tb_obj is not None else [])
        if tb_obj is not None:
            nib.add(tb_obj, ctl)
        plain_vc = vc is not None and vc.tag != "controllerPlaceholder"; mine, theirs = self.scene_objects(b, wc), self.scene_objects(b, vc) if plain_vc else []
        need(not (mine and theirs), "custom objects in the scenes of a window controller and of its content were not measured")
        for e, u in mine + theirs:
            need(e.find("connections") is None, "a connection of a custom object in the scene of a window controller or its content was not measured")
            nib.add(u, None)
        need(not (plain_vc and self.used_cobjs(vc)), "a custom object of a window's content that its view names was not measured")
        nib.add(O("NSCustomObject", f("NSClassName", "object", b.s("NSApplication"))), None); ph2 = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", b.s("NSStoryboardPlaceholder")))
        nib.add(ph2, None)
        udra = O("NSIBUserDefinedRuntimeAttributesConnector", f("NSObject", "object", tpl), f("NSValues", "object", b.arr([sw or nib.share("null", make=lambda: O("NSNull"))], "NSArray")), f("NSKeyPaths", "object", b.arr([b.s("contentViewController")], "NSArray")))
        # ibtool writes these three in an order that changes between runs (an NSSet): self.uuids["order"] names one
        parts = {**({} if vc is None or vc.tag == "controllerPlaceholder" else {"vc.storyboard": outlet_conn(b, sw, ph1, "storyboard")}), "wc.storyboard": outlet_conn(b, ctl, ph2, "storyboard"), "wc.window": outlet_conn(b, ctl, tpl, "window")}
        for i, (t, _, _) in enumerate(full): parts[f"t{i}.controller"] = outlet_conn(b, t, sw, "controller"); parts[f"t{i}.storyboard"] = outlet_conn(b, t, ph1, "storyboard")
        for n, o in enumerate(wc.findall("connections/outlet")):  # an outlet to the window stays; one to an object of the content view is dropped without a word (s2-oj)
            dest = o.get("destination"); inside = vc is not None and vc.tag != "controllerPlaceholder" and self.view_el(vc) is not None and dest in {e.get("id") for e in self.view_el(vc).iter()}
            need(dest == win.get("id") or inside, f"the outlet {o.get('property')} of a window controller to an object that is neither its window nor in its content view was not measured")
            if dest == win.get("id"): parts[f"o{n}"] = outlet_conn(b, ctl, tpl, o.get("property"))
        early, first, notes, bound = appkit.connections(nib)
        conns = self.runtime(b, wc, ctl) + (self.runtime(b, vc, sw) if plain_vc else []) + [outlet_conn(b, root, ctl, "sceneController")] + early + first + [parts[k] for k in self.uuids.get("order", ["vc.storyboard", "wc.storyboard", "wc.window", *[x for x in parts if x[0] == "o" and x[1:].isdigit()], *[f"t{i}.{k}" for i in range(len(full)) for k in ("controller", "storyboard")]]) if k in parts] + [udra] + bound
        keys, parents = [o for o, _ in nib.table], [p for _, p in nib.table]
        return self.done(b, root, nib.windows, conns, notes, len(bound) + 1, keys, parents)  # the window's runtime attribute connector comes after the accessibility ones

    def done(self, b, root, windows, conns, notes, nb, keys, parents):
        """The nib's bytes. notes: the accessibility connectors, which have a place of their own after the other connections and before the last nb (the bindings)."""
        if not notes: return finish(b, root, windows, conns, keys, parents)[0]
        pre, bound = conns[:len(conns) - nb], conns[len(conns) - nb:]; oids = [root] + keys + pre + bound; k = len(oids) - nb
        nums = [b.num(i + 1 + (len(notes) if i >= k else 0)) for i in range(len(oids))]
        data = O("NSIBObjectData", f("NSRoot", "object", root), f("NSVisibleWindows", "object", b.arr(windows, "NSMutableSet")), f("NSConnections", "object", b.arr(conns, "NSMutableArray")), f("NSObjectsKeys", "object", b.arr(keys, "NSArray")),
                 f("NSObjectsValues", "object", b.arr(parents, "NSArray")), f("NSOidsKeys", "object", b.arr(oids, "NSArray")), f("NSOidsValues", "object", b.arr(nums, "NSArray")), f("NSAccessibilityConnectors", "object", b.arr(notes, "NSMutableArray")),
                 f("NSAccessibilityOidsKeys", "object", b.arr(notes, "NSArray")), f("NSAccessibilityOidsValues", "object", b.arr([b.num(k + 1 + i) for i in range(len(notes))], "NSArray")))
        b.alloc(O("NSObject", f("IB.objectdata", "object", data), f("IB.systemFontUpdateVersion", "int8", 1)))
        return nibarchive.write(b.out())

    def uid_of(self, c):
        """The identifier that ibtool invents for a controller; it is the same in every nib that holds the controller."""
        return self.uids.get(self.nib_name(c)) or self.uuids.get("vc:" + c.get("id")) or self.memo.setdefault(c.get("id"), str(uuid.uuid4()).upper())

    def window_checks(self, wc, win):
        need(win is not None, "a window controller needs a window")
        for x in win.findall("userDefinedRuntimeAttributes"): win.remove(x)  # ibtool drops the runtime attributes of a window in a storyboard, whatever their types (sc-d d01-d05, d13-d18; d0408, d0479)
        self.old_delegate(wc, win)
        need(all(win.find(f"rect[@key='{k}']") is not None for k in ("contentRect", "screenRect")), "a window without contentRect or screenRect was not measured")

    def old_outlets(self, c):
        """A document saved up to 13122.19 has no tabView or splitView outlet and no delegate outlet on a container's view, and ibtool adds both (s2-o)."""
        tv = self.tools(); need(not 13122.19 < tv < 13529, f"toolsVersion {self.root.get('toolsVersion')} was not measured for the outlets of a <{c.tag}>")
        return tv <= 13122.19

    def old_delegate(self, wc, win):
        """A document saved by an Interface Builder up to 13122.19 has no delegate outlet from the window, and ibtool adds it (s2-d, s2-d2)."""
        tv = self.tools()
        need(not 13122.2 < tv < 13156.6, f"toolsVersion {self.root.get('toolsVersion')} was not measured for the delegate of a window")
        if tv <= 13122.2 and not any(o.get("property") == "delegate" for o in win.findall("connections/outlet")):
            cn = win.find("connections")
            if cn is None: cn = ET.SubElement(win, "connections")
            ET.SubElement(cn, "outlet", {"property": "delegate", "destination": wc.get("id"), "id": "dlg-" + wc.get("id")})

    # ---- views --------------------------------------------------------------------------------------------------------------------------
    def doc(self, c):
        d = ET.Element("document", {"type": "com.apple.InterfaceBuilder3.Cocoa.XIB", **{k: self.root.get(k) for k in ("useAutolayout", "toolsVersion") if self.root.get(k)}}); ET.SubElement(d, "objects")
        res = self.root.find("resources")  # the sizes of the images
        if res is not None: d.append(copy.deepcopy(res))
        return d

    def frames(self, name, d):
        """Puts the frames that ibtool computes into the document of one nib. solved: they are in it already; inject: a function of a test that sets them."""
        if self.inject: self.inject(name, d)
        elif not self.solved: import aklayout; aklayout.apply(d, True, self.late)

    def view_nib(self, c):
        v = copy.deepcopy(self.view_el(c)); need(v is not None, "a controller without a view")
        need(not any(c_.get("colorSpace") == "custom" for c_ in v.iter("color")), "a colour of a custom colour space (sRGB) was not measured: ibtool writes its components in another precision (d0612, d0967)")
        need(not any(m.find("connections/action") is not None for pb in v.iter("popUpButton") for m in pb.iter("menuItem")), "a pop up button whose menu items have actions was not measured: ibtool numbers their connectors by a rule that was not found (d0554)")
        need(not any(len(x) > 18 for e in v.iter() for c_ in e.findall("color[@key='contentTintColor']") for x in (c_.get("red"), c_.get("green"), c_.get("blue")) if x), "a content tint colour with 17 digits was not measured: ibtool writes it with another length (d0717)")
        need(not any(o.get("property") == "target" and o.get("destination") == c.get("id") for e in v.iter() for o in e.findall("connections/outlet")) or not self.outlets(c), "an outlet target of a view to its controller next to outlets of the controller to its view was not measured: ibtool orders the connectors by a rule that was not found (d0664)")
        need(all(len([a for a in e.findall("connections/action") if a.get("trigger") is None]) < 2 for e in v.iter()), "two actions on one element: ibtool keeps one of them (g12), and which was measured for First Responder targets only")
        need(not any(w is not t_ for t_ in v.iter("tabView") for w in t_.iter("wkWebView")), "a web view inside a tab view: ibtool gives the tab's view a next key view that was not measured (d0512)")
        need(len(list(v.iter("accessibility"))) < 2, "accessibility on more than one element of a view in a storyboard: the order of their connectors was not measured (d0743)")
        need(self.tools() >= 14460.31 or all(t.get("customClass") is not None and t.get("customModule") is None and t.get("autoresizesSubviews") == "NO" and t.find("color[@key='insertionPointColor']") is not None and t.find("color[@key='insertionPointColor']").get("colorSpace") == "catalog" for t in v.iter("textView")), f"a text view in a storyboard of toolsVersion {self.root.get('toolsVersion')}: before 14460.31 ibtool turns colours into system colours and adds a text colour by rules that were not measured (s2-z); the shape of d0368 (a class of the app without module, autoresizesSubviews off, a catalogue insertion colour) was measured and is kept")
        d = self.doc(c); objs = d.find("objects")
        fr = {o.get("id") for o in self.scene_of[c.get("id")].findall("objects/customObject") if o.get("sceneMemberID") == "firstResponder"}
        for e in v.iter():  # an action to the scene's First Responder has no destination (as in a XIB)
            if e.tag == "action" and e.get("target") in fr: e.set("target", "-1")
            for q in [q for q in e.findall("connections/*") if q.tag in ("outlet", "binding") and q.get("destination") in fr]: e.find("connections").remove(q)  # ibtool drops them without a word (g08, g09)
        for e in v.iter("containerView"):  # a container view is a plain NSView in the nib, not a class swapper (s13)
            need(e.get("customClass") is None, "a container view with a custom class was not measured"); e.tag = "view"
        own = ET.SubElement(objs, "customObject", {"id": "-2", "customClass": "NSObject"}); cn = ET.SubElement(own, "connections"); ET.SubElement(cn, "outlet", {"property": "view", "destination": v.get("id")})
        objs.append(v)
        place = ET.SubElement(objs, "customObject", {"id": c.get("id")}); pc = ET.SubElement(place, "connections")
        for o in self.outlets(c): pc.append(o)
        cos = self.used_cobjs(c); named = self.named_cobjs(c); a_, b_ = [e for e in cos if e in named], [e for e in cos if e not in named]; cos = a_ + ["C"] + b_ if self.ctl_named(c) else a_ + b_ + ["C"]
        for e in cos:
            if e == "C": continue
            pl = ET.SubElement(objs, "customObject", {"id": e.get("id")}); pn = ET.SubElement(pl, "connections")
            for q in e.findall("connections/outlet"):
                if q.get("destination") in self.view_ids(c): pn.append(q)
        first = len(cos) + bool(self.uses_controller(c)); holders = []
        numbered = [(e, sg) for e in v.iter() for sg in e.findall("connections/segue")]
        for n, (e, sg) in enumerate(numbered, first):
            hid = f"UP-{n:03d}"; h = ET.SubElement(objs, "customObject", {"id": hid}); holders.append(hid); ET.SubElement(h, "connections")
            cn_ = e.find("connections"); cn_.remove(sg)
            if sg.get("kind") != "embed":
                for ac in cn_.findall("action"): cn_.remove(ac)  # the segue takes the place of the control's own action (s12)
            if sg.get("kind") == "embed": ET.SubElement(h.find("connections"), "outlet", {"property": "containerView", "destination": e.get("id")})
            else:
                ET.SubElement(cn_, "action", {"selector": "perform:", "target": hid})
                if sg.get("kind") == "popover" and sg.get("popoverAnchorView"): ET.SubElement(h.find("connections"), "outlet", {"property": "anchorView", "destination": sg.get("popoverAnchorView")})
        self.frames(self.view_nib_name(c) + ".nib", d); self.root_flags(v)
        nib = appkit.Nib(d, self.module, self.target, self.base); nib.story = nib.direct = True; nib.late = self.late; nib.known = self.known; nib.root = appkit.custom_object(nib, own); nib.view(v)
        nib.add(O("NSCustomObject", f("NSClassName", "object", nib.s("NSApplication"))), None)
        for n, hid in enumerate([c.get("id") if e == "C" else e.get("id") for e in cos if e != "C" or self.uses_controller(c)] + holders, 1):
            ph = O("NSNibExternalObjectPlaceholder", f("NSExternalObjectPlaceholderIdentifier", "object", nib.s(f"UpstreamPlaceholder-{n}"))); nib.ids[hid] = ph; nib.add(ph, None)
        return nib.finish()

    def root_flags(self, v):
        """The root view of a controller (sc-e, sc-j). NSDoNotTranslateAutoresizingMask is archived only when the view has a size constraint of its own (no items at all; e02, d0430 has one with a second item and no key); a view with translates=NO that
        a constraint names (first or second item) gets the default autoresizing mask (flexible max X and min Y: 268) whatever the document says, and without a constraint it keeps its own."""
        vid = v.get("id"); first = named = False
        for x in v.iter():
            for k in x.findall("constraints/constraint"):
                a, b = k.get("firstItem") or x.get("id"), k.get("secondItem"); first |= x is v and not k.get("firstItem") and not k.get("secondItem"); named |= vid in (a, b)
        no = v.get("translatesAutoresizingMaskIntoConstraints") == "NO"; v.attrib.pop("translatesAutoresizingMaskIntoConstraints", None)
        need(no or not any(not k.get("firstItem") and not k.get("secondItem") for k in v.findall("constraints/constraint")), "a controller's view with a size constraint of its own but translatesAutoresizingMaskIntoConstraints other than NO: ibtool archives NSDoNotTranslateAutoresizingMask (j10), which was measured for no other constraint")
        if first and no: v.set("translatesAutoresizingMaskIntoConstraints", "NO")
        if no and named:
            am = v.find("autoresizingMask")
            if am is None: am = ET.SubElement(v, "autoresizingMask", {"key": "autoresizingMask"})
            for k in list(am.attrib):
                if k != "key": del am.attrib[k]
            am.set("flexibleMaxX", "YES"); am.set("flexibleMinY", "YES")

    def drop_key_equivalents(self, menu, dead=False):
        """A key equivalent written as a padded base64 string is lost (becomes empty) in a menu that holds an item with an action, and in the menus below it (s2-o7, s2-o8)."""
        items = menu.findall("items/menuItem"); dead = dead or any(mi.find("connections/action") is not None for mi in items)
        for mi in items:
            keys = [e for e in mi.findall("string[@key='keyEquivalent']") if e.get("base64-UTF8")]
            need(not (keys and any(c.tag != "action" for c in mi.findall("connections/*"))), "a key equivalent next to other connections of a menu item was not measured")
            if dead:
                for e in keys:
                    t = (e.text or "").strip()
                    if t.endswith("="): mi.remove(e)
                    else: need(len(t) == 2, "an unpadded base64 key equivalent of more than one byte in a menu with an action was not measured")  # an unpadded one is kept (d1011, s2-o9)
            sub = mi.find("menu[@key='submenu']")
            if sub is not None: self.drop_key_equivalents(sub, dead)

    def with_main_menu(self, names, seen):
        """MainMenu enters the dictionary of nib names where the application's scene stands among the scenes: before the first controller whose scene comes after it. It matters only when keys collide in a bucket (173 documents)."""
        at = next(i for i, sc in enumerate(self.scenes) if sc is self.apps[0]); later = lambda n: any(self.scenes.index(self.scene_of[i]) > at for i in self.ctrls if self.nib_name(self.ctrls[i]) == n and i in self.scene_of)
        out = {}; done = False
        for n, v in names.items():
            if not done and later(n): out["MainMenu"] = "MainMenu"; done = True
            out[n] = v
        if not done: out["MainMenu"] = "MainMenu"
        return out

    def tools(self):
        """toolsVersion as a number; a third part (32700.99.1234) is dropped."""
        return float(".".join(self.root.get("toolsVersion", "0").split(".")[:2]))

    def old_selectors(self, main):
        """Up to toolsVersion 14460.31 ibtool renames toggleSourceList: to toggleSidebar: on the item Show Sidebar (control-command-S); only that item (title, key and modifiers together) was renamed (s2-oe, s2-of)."""
        tv = self.tools()
        for mi in main.iter("menuItem"):
            for a in mi.findall("connections/action"):
                if a.get("selector") != "toggleSourceList:" or tv >= 14490.70: continue
                m = mi.find("modifierMask"); on = {k for k, v in (m.attrib if m is not None else {}).items() if v == "YES"}
                if mi.get("title") == "Show Sidebar" and mi.get("keyEquivalent") == "s" and on == {"control", "command"}:
                    need(tv <= 14460.31, f"toolsVersion {self.root.get('toolsVersion')} was not measured for the selector toggleSourceList:"); a.set("selector", "toggleSidebar:")

    def app_nib(self, scene):
        """MainMenu.nib: the application, its custom objects and its main menu, as the XIB of an application would be, with the connections of the menu's items."""
        objs = list(scene.findall("objects/*")); app_el = scene.find("objects/application"); fr = {o.get("id") for o in objs if o.get("sceneMemberID") == "firstResponder"}
        d = self.doc(None); top = d.find("objects"); main = app_el.find("menu[@key='mainMenu']")
        need(main is not None and main.get("systemMenu") == "main", "an application scene without the main menu has no reference output")
        for o in objs:
            if o is app_el or o.get("id") in fr: continue
            need(o.tag in ("customObject", "userDefaultsController", "menu"), f"<{o.tag}> in the application scene was not measured")
            top.append(o)
        top.append(main); self.drop_key_equivalents(main); self.old_selectors(main)
        for e in d.iter():
            if e.get("target") in fr: e.set("target", "-1")
        # the application's own connections, written on the application element
        for e in d.iter():  # the application sorts as -3 (a whole number first) among the sources of connections (d0161)
            for k in ("destination", "target"):
                if e.get(k) == app_el.get("id"): e.set(k, "-3")
        own = ET.Element("customObject", {"id": "-3"}); cn = ET.SubElement(own, "connections")
        for o in app_el.findall("connections/outlet"): cn.append(o)
        top.append(own)
        self.frames("MainMenu.nib", d)
        nib = appkit.Nib(d, self.module, self.target, self.base); nib.story = nib.direct = True; nib.late = self.late; nib.known = self.known; b = nib.b
        root = O("NSCustomObject", f("NSClassName", "object", b.s("NSObject"))); nib.root = root
        app = O("NSCustomObject"); nib.ids["-3"] = app
        for o in objs:  # the objects of the scene in document order, the application among them
            if o is app_el: nib.add(app, None)
            if o is app_el or o.get("id") in fr: continue
            if o.tag == "customObject": appkit.custom_object(nib, o); nib.add(nib.ids[o.get("id")], None)
            elif o.tag == "menu": nib.menu(o, None)
            else: appkit.defaults_controller(nib, o)
        nib.add(O("NSCustomObject", f("NSClassName", "object", b.s("NSApplication"))), None)
        menu = nib.menu(main, None)
        app.fields = [f("IBMainMenu", "object", menu), f("NSClassName", "object", b.s("NSApplication"))]
        return nib.finish()


def compile_storyboard(root, module=None, target="14.0", uuids=None, solved=False, inject=None, base=False):
    """{file name: bytes} of a parsed storyboard (an ElementTree element, or the text of the document). The warnings of ibtool are in compile_storyboard.warnings.
    base: the document is in a folder Base.lproj. uuids: the identifiers of the controllers (ibtool writes random ones; Info.plist names them). Without it they are random as well."""
    if isinstance(root, (str, bytes)): root = parse(root)
    story = Story(root, module, target or "14.0", uuids, solved, inject, base); out = story.run(); compile_storyboard.warnings = story.warnings
    return {k: v.binary() if hasattr(v, "binary") else v for k, v in out.items()}


compile_storyboard.warnings = []
# ibtool writes some parts in an order that changes between runs (it comes from an NSSet): the orders of a window controller's three connections, and the place of the content controller's swapper
CHOICES = [{}, {"order": ["wc.storyboard", "wc.window", "vc.storyboard"]}, {"order": ["wc.window", "vc.storyboard", "wc.storyboard"]}, {"sw_at": 1}, {"sw_at": 2}, {"sw_at": 3}]
UUID = re.compile(rb"[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}")


def canonical(data):
    """A text of a nib that is equal for two runs of ibtool that differ only in an NSSet's order: the tree from the root, connections and set members sorted, object numbers left out."""
    import json
    if data[:10] != nibarchive.MAGIC: return data.hex()
    o = nibarchive.parse(data)["objects"]; top = next(i for i, x in enumerate(o) if x["class"] == "NSIBObjectData"); memo = {}

    def val(t, v, path):
        if t == "object": return walk(v, path)
        if t == "data": return canonical(bytes(v)) if bytes(v[:10]) == nibarchive.MAGIC else bytes(v).hex()
        return [t, round(v, 4) if isinstance(v, float) else v]

    def walk(i, path):
        if i in path: return "^%d" % path.index(i)
        if i in memo and memo[i][0] == len(path): return memo[i][1]
        x = o[i]; path = path + [i]
        if x["class"] in ("NSString", "NSMutableString") and x["values"] and x["values"][0][0] == "NS.bytes" and re.fullmatch(rb"[0-9A-F]{8}(?:-[0-9A-F]{4}){3}-[0-9A-F]{12}|\d{36}", bytes(x["values"][0][2])): return ["NSString", "uuid"]  # a name that ibtool invents per run
        r = [x["class"]] + [[k, val(t, v, path)] for k, t, v in x["values"]]
        if x["class"] in ("NSSet", "NSMutableSet"): r = [r[0]] + sorted(json.dumps(q) for q in r[1:])
        if x["class"] in ("NSDictionary", "NSMutableDictionary"):  # the pairs of a dictionary come in a random order too (the placeholder table): match them by content
            kv = [q for q in r[1:] if q[0] != "NSInlinedValue"]; r = [r[0]] + [q for q in r[1:] if q[0] == "NSInlinedValue"] + sorted(json.dumps(kv[i:i + 2]) for i in range(0, len(kv), 2))
        return r
    out = []
    for k, t, v in o[top]["values"]:
        if k == "NSConnections": out.append([k, sorted(json.dumps(walk(i, [top])) for _, tt, i in o[v]["values"] if tt == "object")])
        elif k in ("NSOidsKeys", "NSOidsValues", "NSObjectsValues", "NSObjectsKeys"): out.append([k, len(o[v]["values"])])
        else: out.append([k, val(t, v, [top])])
    return json.dumps(out)


def normalise(files):
    """The files with each random UUID replaced by its number of first appearance (files in name order): equal for two runs of ibtool that differ only in the names they invent."""
    seen = {}
    return {n: UUID.sub(lambda m: b"%036d" % seen.setdefault(m.group(0), len(seen)), files[n]) for n in sorted(files)}


def _safe_nib_name(name):
    need(isinstance(name, str) and bool(name) and name not in (".", "..") and "/" not in name and "\\" not in name and "\x00" not in name, f"unsafe nib name: {name!r}")
    return name


def main(argv):
    need(len(argv) == 2, "usage: aksb.py IN.storyboard OUT.storyboardc")
    with open(argv[0], "rb") as fh: files = compile_storyboard(fh.read().decode("utf-8"))
    os.makedirs(argv[1], exist_ok=True)
    base = os.path.realpath(argv[1])
    for name, data in files.items():
        need(isinstance(name, str) and bool(name) and not os.path.isabs(name) and "/" not in name and "\\" not in name and "\x00" not in name and name not in (".", ".."), f"unsafe output path: {name!r}")
        dst = os.path.realpath(os.path.join(base, name))
        need(os.path.commonpath([base, dst]) == base and dst != base, f"output path escapes directory: {name!r}")
        with open(dst, "wb") as fh: fh.write(data)
    for w in compile_storyboard.warnings: print(w, file=sys.stderr)


if __name__ == "__main__":
    try: main(sys.argv[1:])
    except ValueError as e: sys.exit(f"aksb: {e}")
