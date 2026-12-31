#!/usr/bin/env python3
"""Auto Layout of AppKit documents, as ibtool 27.0 runs it before it writes a nib (mo-hmukin).

ibtool loads a document into real views, lets them lay themselves out and writes the frames that come out. solve() does the same: it reads the frames, constraints, intrinsic sizes, stack views,
boxes and autoresizing masks of a document, solves them (autolayout.py) and puts the new frames into the document; the old ones stay beside them as doc-x, doc-y, doc-w and doc-h.
All sizes were measured with ibtool 27.0. What was not measured is refused, unless the constraints fix the frame without it.
"""
import math
from fractions import Fraction
import akgrid
import aktile
from aksizes import SIZES, Size, natural, num
from autolayout import Engine, Expr, Unsatisfiable, exact
from xib2nib import need

HUG, HOLD, STAY = 250.0, 750.0, 900.0
OWN = 999.75  # a view's own size gives way to a required constraint of the document, also when its priority is 1000
AXIS = {**dict.fromkeys(("leading", "left", "trailing", "right", "centerX", "width"), 0), **dict.fromkeys(("top", "bottom", "centerY", "height", "baseline", "lastBaseline", "firstBaseline"), 1)}
Z = Expr({None: 0})


def _frac(text):
    s = text.strip()
    need(bool(s) and len(s) <= 64, f"invalid constraint multiplier: {text!r}")
    parts = s.lower().split("e")
    need(len(parts) <= 2, f"invalid constraint multiplier: {text!r}")
    if len(parts) == 2:
        exp = int(parts[1])
        need(-12 <= exp <= 12, f"constraint multiplier exponent out of range: {text!r}")
    val = float(s)
    need(math.isfinite(val) and (val == 0.0 or 1e-9 <= abs(val) <= 1e9), f"constraint multiplier out of range: {text!r}")
    return Fraction(s)


def _multiplier(text):
    m = text.replace(":", "/")
    if "/" not in m: return _frac(m)
    parts = m.split("/")
    need(len(parts) == 2, f"invalid constraint multiplier: {text!r}")
    den = _frac(parts[1])
    need(den != 0, f"zero constraint multiplier denominator: {text!r}")
    return _frac(parts[0]) / den


def rect_of(e): return e.find("rect[@key='frame']")


def doc_rect(e):
    r = rect_of(e)
    return tuple(exact(float(r.get("doc-" + s) or r.get(k))) for s, k in (("x", "x"), ("y", "y"), ("w", "width"), ("h", "height"))) if r is not None else (0, 0, 0, 0)


def up(q): return math.floor(q + Fraction(1, 2))  # AppKit rounds a frame to whole points, a half to the greater coordinate


class Env(dict):
    """What the sizes depend on beside the views: the images that the document lists, {(catalogue, name): (width, height)}, whether it is a storyboard (story) and for macOS 15 or later (late)."""

    def __init__(self, doc=None, story=False, late=False):
        super().__init__({(i.get("catalog"), i.get("name")): (num(i, "width", 32.0), num(i, "height", 32.0)) for i in doc.findall("resources/image")} if doc is not None else {}); self.story, self.late = story, late


# ---- views -------------------------------------------------------------------------------------------------------------------------------
class View:
    """A view in the solver: its frame as expressions, measured from the top left corner of the root view, y downwards."""

    def __init__(self, e, sup, env=None):
        self.e, self.sup, self.doc, self.kids, self.size = e, sup, doc_rect(e), [], natural(e, env); self.free, self.ghost, self.keeps, self.unsure, self.snug, self.rows = False, False, None, None, None, []; self.L = self.T = self.W = self.H = Z

    def at(self, a):
        l, t, r, b = self.size.ins
        if a in ("leading", "left"): return self.L + l
        if a in ("trailing", "right"): return self.L + self.W - r
        if a == "width": return self.W - l - r
        if a == "centerX": return self.L + self.W * Fraction(1, 2) + Fraction(l - r, 2)
        if a == "top": return self.T + t
        if a == "bottom": return self.T + self.H - b
        if a == "height": return self.H - t - b
        if a == "centerY": return self.T + self.H * Fraction(1, 2) + Fraction(t - b, 2)
        if self.rows and a in ("baseline", "lastBaseline", "firstBaseline"): return self.rows[-1 if a != "firstBaseline" and self.e.get("orientation") == "vertical" else 0].at(a)  # a stack view has the baselines of its views
        if a in ("baseline", "lastBaseline"): return self.T + self.H - b - self.size.last
        if a == "firstBaseline": return self.T + t + self.size.first
        raise ValueError(f"unsupported constraint attribute {a}")


def push(e, tag="button"): c = e.find("*[@key='cell']"); return e.tag == tag and c is not None and c.get("bezelStyle") == "rounded" and c.get("controlSize") in (None, "regular")


def springs(size, flexible):
    """How the autoresizing mask shares a change of the superview's size: (start, length), as factors of the change. size: (space before, length, space after)."""
    total = sum(s for s, on in zip(size, flexible) if on)
    if not any(flexible): return 0, 0
    if not total: k = sum(flexible); return tuple(Fraction(int(on), k) for on in flexible[:2])
    return tuple(Fraction(s) / total if on else 0 for s, on in zip(size[:2], flexible[:2]))


class Layout:
    """One tree of views that is laid out together."""

    def __init__(self, root, size=None, strong=False, env=None, still=False, lend=True, mute=(), tight=()):
        """env: an Env. still: no constraint counts, the views keep their places. lend: a view in a stack view that has no size of its own gets one. tight: the tab views that have placed their content."""
        self.env, self.still, self.mute, self.lend, self.lent, self.tight = env, still, set(mute), lend, False, tight; self.late = getattr(env, "late", False) and not env.story; self.named = {c.get(i) or v.get("id") for v in root.iter() for c in v.findall("constraints/constraint") for i in ("firstItem", "secondItem") if c.get(i) or i == "firstItem" or c.get("secondAttribute")}
        self.solve(root, size, strong)

    def solve(self, root, size, strong):
        """size: the size that the root view gets before the layout (default: the document's). strong: the root view cannot change its size."""
        self.en, self.by, self.all, self.unknown, self.later, self.parts, self.ghosts, self.tables, self.wishes = Engine(), {}, [], [], [], [], 0, [], []; self.checks = []
        self.root = v = View(root, None, self.env); w, h = size or v.doc[2:]; self.start = (exact(w), exact(h)); v.L = v.T = Z; self.adrift = root.get("misplaced") == "YES" and size is None
        if strong: v.W, v.H = Expr({None: self.start[0]}), Expr({None: self.start[1]})
        else:
            v.W, v.H = self.en.var(), self.en.var()
            for q, k in ((v.W, self.start[0]), (v.H, self.start[1])): self.en.add(q, "=", k, LOOSE if self.adrift else 500); self.en.add(q, ">=", 0)  # a misplaced one takes the size that its views need, but no stack view pulls it
        self.note(v); self.fill(v)

    def note(self, v):
        self.by[v.e.get("id") or id(v.e)] = v; self.all.append(v); v.ghost = self.ghosts > 0
        if v.ghost and v.free:  # a view in a prototype cell holds its place in the document, the first one most
            for q, k in zip((v.L - v.sup.L, v.T - v.sup.T, v.W, v.H), (v.doc[0], v.sup.doc[3] - v.doc[1] - v.doc[3], *v.doc[2:])): self.ghosts += 1; self.en.add(q, "=", k, STAY - self.ghosts / 64)

    def part(self, v, make):
        """make(size of v) -> [(view, its frame or None for the document's)]: views that are laid out by themselves when v has its size."""
        if not self.ghosts: self.parts.append((v, make))

    def child(self, e, sup, spot=None, free=False):
        """A view inside sup. spot: (left, top, width, height) as expressions, for a view that its superview places."""
        v = View(e, sup, self.env); sup.kids.append(v); x, y, w, h = v.doc; pw, ph = sup.doc[2:]
        own = e.get("translatesAutoresizingMaskIntoConstraints") == "NO"; v.free = own and not self.still and (e.get("id") in self.named or sup.e.tag == "stackView" or free)  # ibtool gives the others their autoresizing mask back
        if spot is not None: v.L, v.T, v.W, v.H = spot
        elif v.free:
            v.L, v.T, v.W, v.H = (self.en.var() for _ in range(4))
            for q in (v.at("width"), v.at("height")): self.en.add(q, ">=", 0)
        else:
            m = e.find("autoresizingMask"); on = lambda k: m.get(k) == "YES"; flipped = sup.e.tag == "tabView"; top = y if flipped else ph - y - h
            if m is not None: flex_x, flex_y = tuple(map(on, ("flexibleMinX", "widthSizable", "flexibleMaxX"))), tuple(map(on, ("flexibleMinY", "heightSizable", "flexibleMaxY")))
            else: flex_x, flex_y = (False, False, own), (own, False, False)  # without a mask: a view that had constraints stays at the top left corner, another one keeps its origin
            if not flipped: flex_y = flex_y[::-1]
            a, b = springs((x, w, pw - x - w), flex_x); c, d = springs((top, h, ph - top - h), flex_y); dw, dh = sup.W - pw, sup.H - ph
            if not any(flex_y) and not flipped: c = 1  # it keeps its origin, the bottom left corner
            v.L, v.W, v.T, v.H = sup.L + x + dw * a, dw * b + w, sup.T + top + dh * c, dh * d + h
        self.note(v); self.fill(v); return v

    def fill(self, v):
        """The views inside v."""
        e = v.e; inside = PLACE.get(e.tag)
        if inside: inside(self, v)
        else:
            for k in e.findall("subviews/*"):
                if rect_of(k) is not None: self.child(k, v)

    # ---- constraints ----
    def intrinsic(self, wild):
        """The constraints of the intrinsic sizes. wild: the value for a size that was not measured."""
        for v in self.all:
            if v is self.root or not v.free or v.ghost: continue
            for axis, dim, q in ((0, "width", v.size.w), (1, "height", v.size.h)):
                if q is None: continue
                if q == "?": self.unknown.append(v); q = wild
                side = "horizontal" if axis == 0 else "vertical"
                self.en.add(v.at(dim), "<=", q, min(HOLD if v.snug == dim else num(v.e, side + "HuggingPriority", HUG), OWN)); self.en.add(v.at(dim), ">=", q, min(num(v.e, side + "CompressionResistancePriority", HOLD), OWN))

    def constraint(self, c, owner):
        a1, a2 = c.get("firstAttribute"), c.get("secondAttribute"); need(a1 in AXIS and (a2 is None or a2 in AXIS), f"unsupported constraint attribute {a1 if a1 not in AXIS else a2}")
        i1, i2 = c.get("firstItem"), c.get("secondItem"); one = self.by.get(i1) if i1 else owner; two = (self.by.get(i2) if i2 else owner) if a2 else None
        if one is None or a2 and two is None: self.later.append((c, owner)); return
        m = _multiplier(c.get("multiplier", "1")); cv = num(c, "constant"); need(math.isfinite(cv), f"non-finite constraint constant: {c.get('constant')!r}"); k = exact(cv)
        if c.get("symbolic") == "YES":
            if c.get("constant") is None: k = 8 if one is not owner and two is not owner else 20
            elif a1 == "top" and a2 == "bottom" and push(one.e) and push(two.e, "popUpButton"): k = 8
        rel = {None: "=", "equal": "=", "greaterThanOrEqual": ">=", "lessThanOrEqual": "<="}[c.get("relation")]
        left = one.at(a1)
        if two is None: self.en.add(left, rel, k, num(c, "priority", 1000.0)); return
        right = two.at(a2)
        if m != 1 and AXIS[a2] is not None and a2 not in ("width", "height"): right = self.local(two, a2, owner); left = self.local(one, a1, owner)
        self.en.add(left, rel, right * m + k, num(c, "priority", 1000.0))

    def local(self, v, a, owner): q = v.at(a); return q if a in ("width", "height") else q - (owner.L if AXIS[a] == 0 else owner.T)

    def run(self, wild=40, sizes={}):
        """sizes: {element: Size} of the labels whose lines the first pass has broken."""
        if self.still: return self
        for v in self.all: v.size = sizes.get(v.e, v.size)
        self.intrinsic(wild)
        for v in self.all:
            for c in v.e.findall("constraints/constraint"): self.constraint(c, v)
        self.grant(); self.en.optimise()
        for check in self.checks: check(self)  # what a part of the tree asks of the solution (akgrid.py)
        return self

    def grant(self):
        for q in self.wishes: self.en.attempt(*q)

    def refused(self):
        """The tables whose first cell cannot get the height that its views ask for, because a constraint of the document forbids it: ibtool then drops what the cells ask for."""
        out = set()
        for e, k in self.tables:
            free = Layout.__new__(Layout); free.env, free.still, free.mute, free.named, free.late, free.lend, free.lent, free.tight = self.env, False, set(), self.named, self.late, True, False, self.tight
            free.en, free.by, free.all, free.unknown, free.later, free.parts, free.ghosts, free.tables, free.wishes = Engine(), {}, [], [], [], [], 1, [], []; free.checks = []
            c = View(k.e, None, self.env); c.L = c.T = Z; c.doc = k.doc; c.W = Expr({None: self.en.value(k.W)}); c.H = free.en.var(); free.root = c; free.en.add(c.H, ">=", 0); free.note(c); free.fill(c)
            for v in free.all:
                for q in v.e.findall("constraints/constraint"): free.constraint(q, v)
            free.grant(); free.en.optimise()
            if free.en.value(c.H) != self.en.value(k.H) and not free.en.loose([c.H]): out.add(e)
        return out


def in_box(lay, v):
    e, cv = v.e, v.e.find("view[@key='contentView']")
    if cv is None or rect_of(cv) is None: return
    if e.get("boxType") == "separator": return
    l, t, r, b = box_edges(e); firm = lay.late and lay.still and e.get("autoresizesSubviews") == "NO"; w, h = v.doc[2] - l - r, v.doc[3] - t - b
    q = lay.child(cv, v, (v.L + l, v.T + v.H - b - h, Expr({None: w}), Expr({None: h})) if firm else (v.L + l, v.T + t, v.W - l - r, v.H - t - b)); subs = cv.find("subviews/*") is not None; own = e.find("constraints/constraint") is not None
    holds = e.get("autoresizesSubviews") == "NO" and v.free and e.get("fixedFrame") != "YES"  # such a box does not resize its content view when the solver resizes it
    if firm: return
    if own and subs or holds and not subs: q.keeps = (l, b, v.doc[2] - l - r, v.doc[3] - t - b)
    elif holds: q.unsure = v


def box_edges(e):
    """The space around the content of a box: left, top, right, bottom."""
    kind = e.get("boxType", "primary"); pos = e.get("titlePosition", "atTop")
    if kind == "custom": b = 0 if e.get("borderType", "groove") == "none" else exact(num(e, "borderWidth", 1.0)); return b, b, b, b
    if kind == "oldStyle": need(pos == "atTop", "an old style box with its title at another place was not measured"); return 1, 16, 1, 1
    return 0, {"aboveTop": 12, "atTop": 12, "belowTop": 10}.get(pos, 0), 0, {"aboveBottom": 10, "atBottom": 12, "belowBottom": 12}.get(pos, 0)


# The space around the content of a tab view, by the control size (regular, small, mini, large): the side with the tabs; the other sides are 10, 7, 10 and 13.
# The constraints count with more space for small tabs than AppKit leaves when it places the content in a nib for a macOS before 15.
TABS = {"left": (0, (32, 30, 28, 32), (32, 26, 19, 32)), "top": (1, (33, 29, 28, 33), (33, 25, 19, 33)), "right": (2, (31, 29, 28, 31), (31, 25, 19, 31)), "bottom": (3, (31, 29, 28, 31), (31, 25, 19, 31))}


def tab_edges(e, tight=False):
    """The space around the content of a tab view: left, top, right, bottom. tight: as it is placed for a macOS before 15."""
    kind = e.get("type") or "topTabsBezelBorder"
    if kind == "noTabsLineBorder": return 1, 1, 1, 1
    if kind == "noTabsNoBorder": return 0, 0, 0, 0
    out = [10, 7, 10, 13]; side = kind[:-len("TabsBezelBorder")]
    if side != "no": i, *by = TABS[side]; out[i] = by[tight][SIZES.get(e.get("controlSize"), 0)]
    return tuple(out)


def shown_tab(e):
    its = e.findall("tabViewItems/tabViewItem"); first = e.get("initialItem")
    return next((i for i in its if i.get("id") == first), its[0] if its else None)


def in_tabs(lay, v):
    now = shown_tab(v.e); q = now.find("view") if now is not None else None
    for i in v.e.findall("tabViewItems/tabViewItem"):
        if i is not now and i.find("view") is not None and rect_of(i.find("view")) is not None: lay.part(v, lambda size, i=i: [(i.find("view"), None)])
    if q is None or rect_of(q) is None: return
    l, t, r, b = tab_edges(v.e, v.e in lay.tight or lay.still and not lay.env.late); lay.child(q, v, (v.L + l, v.T + t, v.W - l - r, v.H - t - b))


TIE = 0.25  # only decides between solutions that are equally good
LOOSE = 249.9999999  # the size of a misplaced root: it holds against the pull of a stack view (249.99998), but gives way to a view that hugs with 250
INSIDE = 999.6  # the bounds of a stack view give way to a required constraint of the document


SIZELESS = ("customView", "view", "box", "visualEffectView", "scrollView", "tabView", "splitView")


def in_stack(lay, v):
    """NSStackView's own constraints."""
    e, en = v.e, lay.en; flat = e.get("orientation", "horizontal") == "horizontal"; kind = e.get("distribution", "gravityAreas"); every = [k for t in ("beginningViews", "middleViews", "subviews", "endViews") for k in e.findall(t + "/*")]
    need(kind != "gravityAreas" or e.find("subviews/*") is None, "a stack view with gravity areas and views in none of them was not measured")
    kids = [lay.child(k, v) for k in every if rect_of(k) is not None]
    if lay.still: return
    shown = [k for k in kids if not (k.e.get("hidden") == "YES" and e.get("detachesHiddenViews") == "YES")]
    gaps = [exact(num(q, "value")) for q in e.findall("customSpacing/real")]; gap = exact(num(e, "spacing", 8.0)); q = e.find("edgeInsets"); ins = {k: exact(num(q, k)) if q is not None else 0 for k in ("top", "left", "bottom", "right")}
    least = 0 if kind == "gravityAreas" else 50
    for k in shown:  # an arranged view without a size of its own has the one of the document, but at least 50 points outside gravity areas
        keep = lambda q, now, pad: q if q is not None or not lay.lend else max(least, now) - pad
        if not k.free or k.e.tag in ("stackView", "gridView"): continue
        lay.lent = lay.lent or None in (k.size.w, k.size.h)
        if k.e.tag == "slider" and kind != "gravityAreas" and (k.size.w is None) == flat and None in (k.size.w, k.size.h) and tuple(num(k.e, s + "HuggingPriority", HUG) for s in ("horizontal", "vertical")) == ((250, 750) if flat else (750, 250)): k.snug = "width" if flat else "height"  # the class's own priorities hold it tight along the stack
        k.size = Size(keep(k.size.w, k.doc[2], k.size.ins[0] + k.size.ins[2]), keep(k.size.h, k.doc[3], k.size.ins[1] + k.size.ins[3]), k.size.ins, k.size.first, k.size.last, k.size.wrap)
    if not shown: return
    v.rows = shown; names = ("leading", "trailing", "width", "top", "bottom", "height", "centerY") if flat else ("top", "bottom", "height", "leading", "trailing", "width", "centerX"); a, b, dim, c, d, across, mid = names
    pad = (ins["left"], ins["right"], ins["top"], ins["bottom"]) if flat else (ins["top"], ins["bottom"], ins["left"], ins["right"])
    along, cross = ("horizontal", "vertical") if flat else ("vertical", "horizontal"); hug = num(e, along + "StackHuggingPriority", 250.0), num(e, cross + "StackHuggingPriority", 250.0); clip = num(e, along + "ClippingResistancePriority", 1000.0), num(e, cross + "ClippingResistancePriority", 1000.0)
    S = v.at; space = []
    for i, k in enumerate(shown[:-1]):
        g = gaps[every.index(k.e)] if every.index(k.e) < len(gaps) else None; space.append(gap if g is None or g > 1e30 else g)
    en.add(shown[0].at(a), "=", S(a) + pad[0])
    if kind == "gravityAreas": need(not e.findall("middleViews/*") and not e.findall("endViews/*"), "a stack view with several gravity areas is not supported yet"); en.add(shown[-1].at(b), "<=", S(b) - pad[1], clip[0]); en.add(shown[-1].at(b), ">=", S(b) - pad[1], hug[0])
    else: en.add(shown[-1].at(b), "=", S(b) - pad[1])
    prev = None
    for p, q, g in zip(shown, shown[1:], space):
        if kind in ("fill", "fillEqually", "fillProportionally", "gravityAreas"): en.add(q.at(a), "=", p.at(b) + g)
        else:
            en.add(q.at(a), ">=", p.at(b) + g); now = q.at(a) - p.at(b) if kind == "equalSpacing" else q.at("centerX" if flat else "centerY") - p.at("centerX" if flat else "centerY")
            if prev is not None: en.add(now, "=", prev, 1000.0 if kind == "equalSpacing" else 249.0)
            prev = now
    if kind == "fillEqually":
        for p, q in zip(shown, shown[1:]): en.add(q.at(dim), "=", p.at(dim))
    need(kind != "fillProportionally", "a stack view that fills in proportion is not supported yet")
    al = e.get("alignment", "centerY" if flat else "centerX")
    for k in shown:
        en.add(k.at(c), ">=", S(c) + pad[2], min(clip[1], INSIDE)); en.add(k.at(d), "<=", S(d) - pad[3], min(clip[1], INSIDE))
        wish = lay.wishes.append  # the alignment is required too, but it is dropped when the document's required constraints contradict it
        if al in (c, "left"): wish((k.at(c), "=", S(c) + pad[2]))
        elif al in (d, "right"): wish((k.at(d), "=", S(d) - pad[3]))
        elif al == mid: wish((k.at(mid), "=", S(mid) + Fraction(pad[2] - pad[3], 2)))
        elif al == across: wish((k.at(c), "=", S(c) + pad[2])); wish((k.at(d), "=", S(d) - pad[3]))
        elif al in ("firstBaseline", "baseline", "lastBaseline"):
            if k is not shown[0]: wish((k.at(al), "=", shown[0].at(al)))
        else: raise ValueError(f"unsupported alignment={al} on <stackView>")
        for p in (hug[1], TIE): en.add(k.at(c), "<=", S(c) + pad[2], p); en.add(k.at(d), ">=", S(d) - pad[3], p)  # it pulls the edges of each view to its own, and wins a tie
    if kind != "gravityAreas":  # equal wishes along the stack: the first view takes the room that is left, and gives the room that is missing; of scroll views the last one gives
        for i, k in enumerate(shown):
            q = k.size.w if flat else k.size.h
            if q in (None, "?"): continue
            if i: en.add(k.at(dim), "<=", q, TIE)
            if (i == 0) == (k.e.tag == "scrollView"): en.add(k.at(dim), ">=", q, TIE)


DIVIDER = {None: 9, "thick": 9, "thin": 1, "paneSplitter": 10}


def in_split(lay, v):
    """The panes of a split view: they keep their sizes when these fill it, else each gets its share."""
    e = v.e; kids = [k for k in e.findall("subviews/*") if rect_of(k) is not None]; side = e.get("vertical") == "YES"; gap = DIVIDER[e.get("dividerStyle")]
    need(lay.still or not any(k.get("misplaced") == "YES" and k.find("constraints/constraint") is not None for k in kids), "a misplaced pane of a split view was not measured")  # ibtool solves its views in a size of the pane that it does not write
    need(kids, "a split view whose panes have no size")  # a split view controller's: its items give the panes at run time (layout right, but aksb writes the controller in a rule that was not found)

    def panes(size):
        w, h = size; full = (w if side else h) - gap * (len(kids) - 1); had = [doc_rect(k)[2 if side else 3] for k in kids]; total = sum(had)
        if kids and total != full: need(total > 0, "a split view whose panes have no size"); had = [up(q * Fraction(full) / total) for q in had]; had[-1] = full - sum(had[:-1])
        out, at = [], 0
        for k, q in zip(kids, had): out.append((k, (at, 0, q, h) if side else (0, at, w, q))); at += q + gap
        return out
    lay.part(v, panes)


def in_grid(lay, v):
    """NSGridView's own constraints (akgrid.py)."""
    akgrid.in_grid(lay, v, lambda e, sup: lay.child(e, sup, free=True))




def in_scroll(lay, v):
    """A scroll view lays out its parts by itself (aktile.py). Only the cells of a table take part in the solution: a cell grows with its table, and its constraints can so set the size of the scroll view."""
    e = v.e; clip = e.find("clipView"); table = clip.find("subviews/*") if clip is not None else None
    if lay.ghosts: return
    lay.parts.append((v, None))
    if lay.still or e in lay.mute: return
    if not v.free or table is None or table.tag not in ("tableView", "outlineView"): return
    cells = [c for c in cells_of(table) if c.find("constraints/constraint") is not None and c.find("autoresizingMask") is not None]
    if not cells: return
    first, _ = aktile.tile(e, tuple(map(float, v.doc[2:])), env=lay.env); h1 = doc_rect(clip)[3]  # the scrollers are not there yet
    for c in cells:
        k = View(c, None, lay.env); w0, h0 = exact(first[c][2]) if c in first else k.doc[2], k.doc[3]; m = c.find("autoresizingMask"); k.L = k.T = Z; k.doc = (0, 0, w0, h0)
        k.W = v.W - v.doc[2] + w0 if m.get("widthSizable") == "YES" else Expr({None: w0}); k.H = v.H - v.doc[3] + h1 - doc_rect(table)[3] + h0 if m.get("heightSizable") == "YES" else Expr({None: h0})
        lay.ghosts += 1; lay.note(k); lay.fill(k)
        if c is cells[0] and m.get("heightSizable") == "YES": lay.tables.append((e, k))
    lay.ghosts = 0


def cells_of(table): return [c for c in table.findall("tableColumns/tableColumn/prototypeCellViews/*") if rect_of(c) is not None]


PLACE = {"box": in_box, "tabView": in_tabs, "stackView": in_stack, "splitView": in_split, "scrollView": in_scroll, "gridView": in_grid, "tableView": lambda lay, v: None, "outlineView": lambda lay, v: None}


# ---- the document ------------------------------------------------------------------------------------------------------------------------
def place(v):
    """[x, y, width, height] of a view in its superview's coordinates, as expressions. Only a flipped superview counts y from its top edge."""
    down = v.T - v.sup.T
    return [v.L - v.sup.L, down if v.sup.e.tag in FLIPPED else v.sup.H - down - v.H, v.W, v.H]


FLIPPED = ("tabView",)


def frames(lay, astray={}):
    """{element: ((x, y, width, height), the numbers of those that the constraints leave open)}, each in its superview's coordinates. On an open axis a view keeps the document's size and its distance from the
    superview's left or top edge (in a stack view from its bottom edge); a stack view keeps only the distance. astray: {element: the axes that are open but for a borrowed size}, which count as open too."""
    en = lay.en; out = {}
    for v in lay.all:
        if v.ghost: continue
        top = v is lay.root; q = [Z, Z, v.W, v.H] if top else [v.L - v.sup.L, v.T - v.sup.T, v.W, v.H]; open_ = set(en.loose(q if top else place(v))); x, y, w, h = v.doc; flipped = top or v.sup.e.tag in FLIPPED
        stack = v.e.tag == "stackView"; far = astray.get(v.e, set())
        if v.free and not top: open_ |= {i + 2 for i in open_ | far if i < 2 and not stack} | {i - 2 for i in open_ if i > 1 and v.sup.e.tag != "stackView"}
        away = open_ | far; w, h1 = w if 2 in open_ else en.value(q[2]), h if 3 in open_ else en.value(q[3])
        x, down = x if 0 in away else en.value(q[0]), (y if flipped else v.sup.doc[3] - y - h) if 1 in away else en.value(q[1])
        out[v.e] = ((x, y if 1 in away and not top and v.sup.e.tag == "stackView" else down if flipped else out[v.sup.e][0][3] - down - h1, w, h1), open_)
        if v.e.tag == "searchField" and 2 in open_: v.e.set("open-width", "YES")  # AppKit makes the buttons of such a field anew
    return out


def lost(lay, size, strong, wild, sizes={}):
    """{element: axes} of the views whose place or size is open when no view in a stack view borrows a size."""
    if not lay.lent or lay.still: return {}
    bare = Layout(lay.root.e, size, strong, lay.env, False, False, lay.mute, lay.tight).run(wild, sizes); en = bare.en
    return {v.e: {i % 2 for i in en.loose(place(v))} for v in bare.all[1:] if v.free and not v.ghost and (v.sup.e.tag != "stackView" or v.sup.e.get("distribution", "gravityAreas") == "gravityAreas")}


def passes(root, size, strong, env, still, wild, tight=()):
    """AppKit's two passes: a label without a width of its own first asks for one line, then for the lines that the width of the first pass gives."""
    lay = Layout(root, size, strong, env, still, tight=tight).run(wild); mute = lay.refused()
    if mute: lay.mute = mute; lay.solve(root, size, strong); lay.run(wild)
    got = frames(lay, lost(lay, size, strong, wild)); sizes = {}
    for v in lay.all:
        if v.free and v.size.wrap and not v.ghost:
            new = v.size.wrap(up(got[v.e][0][2]))
            if new.h != v.size.h: new.wrap, new.w = None, v.size.w; sizes[v.e] = new  # only the height is asked again
    if not sizes: return lay, got
    lay.solve(root, size, strong); lay.run(wild, sizes)
    return lay, frames(lay, lost(lay, size, strong, wild, sizes))


def staged(root, size, strong, env, still, wild):
    """The frames as AppKit hands them out: a view gives its views their frames in their order, then each of them does the same. For a macOS before 15 a small tab view counts with other edges as soon as it has its
    own frame, so that the views that come after it get the frames of another solution."""
    lay, got = passes(root, size, strong, env, still, wild); small = [] if still or env.late else [v.e for v in lay.all if v.e.tag == "tabView" and tab_edges(v.e) != tab_edges(v.e, True)]
    if not small: return lay, got
    line = lambda v: v.kids + [q for k in v.kids for q in line(k)]; out, tight = {}, set()
    for e in [v.e for v in line(lay.root) if not v.ghost] + [root]:
        out[e] = got[e]
        if e in small: tight.add(e); lay, got = passes(root, size, strong, env, still, wild, tight)
    return lay, out


def layout(root, size=None, strong=False, env=None, still=False):
    """The frames of a tree of views; sizes that were not measured must not matter."""
    lay, got = staged(root, size, strong, env, still, 40)
    if lay.unknown:
        bad = [e for w in (1000, 4) for other in [staged(root, size, strong, env, still, w)[1]] for e in got if got[e] != other[e]]  # a size below a stack's own constraint matters too
        if bad: k = lay.unknown[0].e; raise ValueError(f"the intrinsic size of <{k.tag}> {k.get('id')} was not measured")
    return lay, got


def whole(q):
    """A frame in whole points: AppKit rounds its edges, not its size."""
    x, y, w, h = q; a, b = up(x), up(y)
    return a, b, up(x + w) - a, up(y + h) - b


def settle(lay, got, out, env, still):
    """The frames of all views in a solved tree but the root, and then the trees that depend on them: panes of split views and pages that are not shown."""
    grown = {lay.root.e: out[lay.root.e][3] - float(lay.root.doc[3])}
    for v in lay.all[1:]:
        if v.ghost: continue
        e, sup = v.e, v.sup.e; q = got[e][0]; q = whole(q) if v.free else tuple(map(float, q))
        if v.unsure is not None: need(lay.still or up(lay.en.value(v.unsure.W)) == v.unsure.doc[2] and up(lay.en.value(v.unsure.H)) == v.unsure.doc[3], "a <box> with autoresizesSubviews=NO, no constraints of its own and views in it, which the layout resizes, was not measured")
        if sup in lay.tight: l, t, r, b = tab_edges(sup, True); q = (l, t, out[sup][2] - l - r, out[sup][3] - t - b)
        if v.keeps: q = v.keeps
        elif v.free and (e.get("misplaced") == "YES" or e.get("fixedFrame") == "YES" and v.sup.e.tag == "stackView"): x, y, w, h = map(float, v.doc); q = (x, y + grown[sup], w, h)
        grown[e] = float(q[3] - v.doc[3]); out[e] = tuple(map(float, q))
    for v, make in lay.parts:
        if make: found = make(out[v.e][2:])
        else:
            spots, widths = aktile.tile(v.e, out[v.e][2:], tuple(map(float, v.doc[2:])), env); out.update(widths); table = v.e.find("clipView/subviews/*"); cells = cells_of(table); out.update({k: tuple(map(float, q)) for k, q in spots.items()})
            if table.tag == "collectionView" and out[v.e][2:] != tuple(map(float, v.doc[2:])): v.e.set("laid-out", repr((aktile.collection(v.e, v.e.find("clipView"), table, out[v.e][2:], tuple(map(float, v.doc[2:])))[1] or 0.0) * (not env.late)))
            for c in cells:  # a cell takes the size that its views need, but its frame is the table's
                here = out.setdefault(c, tuple(map(float, doc_rect(c)))); sub, inner = layout(c, here[2:], env=env, still=still); settle(sub, inner, out, env, still)
            continue
        for e, spot in found:
            size = spot[2:] if spot else None; sub, inner = layout(e, size, strong=True, env=env, still=still or spot is None); out[e] = tuple(map(float, spot or doc_rect(e))); settle(sub, inner, out, env, still or spot is None)


def solve(doc, story=False, late=False):
    """{view element: (x, y, width, height)}: the frames that ibtool writes for a parsed document. Views that are not in the result keep the document's."""
    out, env = {}, Env(doc, story, late)
    still = late and not story or doc.get("useAutolayout") != "YES" or int(float((doc.get("toolsVersion") or "0").split(".")[0])) < 11134  # a XIB for macOS 15 or later is not laid out again, nor is an older document
    fixed = late and not story; wins = [(w.find("*[@key='contentView']"), None if fixed and w.find("windowPositionMask") is not None else w) for w in doc.iter("window")]  # a XIB for macOS 15 or later gives a content view the size of its window only when the window has no position mask
    for root, win in [q for q in wins if q[0] is not None and rect_of(q[0]) is not None] + [(e, None) for e in doc.find("objects") if rect_of(e) is not None]:
        cr = win.find("rect[@key='contentRect']") if win is not None else None; W, H = (num(cr, "width"), num(cr, "height")) if win is not None else map(float, doc_rect(root)[2:])
        own = root.get("translatesAutoresizingMaskIntoConstraints") == "NO"  # a content view with constraints only does not take the size of its window
        lay, got = layout(root, (W, H) if win is not None and not own else None, env=env, still=still); dx, dy, dw, dh = map(float, lay.root.doc); (_, _, w1, h1), _ = got[root]; w1, h1 = up(w1), up(h1); move = 0
        if root.get("misplaced") == "YES": here = (0, 0, W, H) if win is not None else (dx, dy, dw, dh)  # its views stand where the free size puts them
        elif win is not None and fixed: here = (0, 0, w1, h1)
        elif win is None: here = (dx, dy + dh - h1, w1, h1) if (w1, h1) != (dw, dh) else (dx, dy, dw, dh)
        elif win.find("windowPositionMask") is not None: here = (0, H - h1, w1, h1)
        else: here = (0, H - h1, W, H); move = H - h1
        out[root] = tuple(map(float, here)); settle(lay, got, out, env, still)
        if move:
            for v in lay.root.kids: x, y, w, h = out[v.e]; out[v.e] = (x, y + move, w, h)
    return out


def apply(doc, story=False, late=False):
    """Puts the frames that ibtool writes into a parsed document. The document's own stay beside them as doc-x, doc-y, doc-w and doc-h, a column's width as doc-width."""
    for e, q in solve(doc, story, late).items():
        if e.tag == "tableColumn": e.set("doc-width", e.get("width")); e.set("width", repr(float(q))); continue
        r = rect_of(e)
        for a, d, v in zip(("x", "y", "width", "height"), ("doc-x", "doc-y", "doc-w", "doc-h"), q): r.set(d, r.get(a)); r.set(a, repr(float(v)))
