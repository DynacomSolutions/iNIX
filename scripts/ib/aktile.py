"""What an AppKit scroll view does by itself when ibtool loads a document: a pure function from a <scrollView> element
and its new size to the new frames of its clip view, document view, header view, scrollers and cell views, and to
the new widths of its table columns. Every rule was measured with ibtool 27.0 (see selftest_mac_tile.py); a case that
was not measured raises ValueError.

tile(scroll, new, old=None, env=None) -> ({element: (x, y, width, height)}, {tableColumn element: width})"""
import math
from fractions import Fraction

BORDER = {"none": 0, "line": 1, "bezel": 1, "groove": 2}
THICK = {"regular": 17.0, "small": 13.0, "mini": 13.0}
FILL, INSET = 12.0, 32.0    # the slack of a table that fills its clip view: fullWidth and automatic styles, inset and source list styles (plain: the gap)


def refuse(e, why):
    raise ValueError(f"<{e.tag} id={e.get('id')}>: {why}")


def frame(e):
    r = e.find("rect[@key='frame']")
    if r is None and e.tag == "scroller": return (0.0,) * 4    # an old document leaves out the frame of a scroller that it never placed
    if r is None: refuse(e, "no frame")
    return tuple(float(r.get(k)) for k in ("x", "y", "width", "height"))


def loaded(e):
    """the frame that the document gives an element, also when aklayout.apply() has put another one in"""
    r = e.find("rect[@key='frame']")
    if r is None and e.tag == "scroller": return (0.0,) * 4
    if r is None: refuse(e, "no frame")
    return tuple(float(r.get("doc-" + s) or r.get(k)) for s, k in (("x", "x"), ("y", "y"), ("w", "width"), ("h", "height")))


def row_height(doc, story=False, late=False):
    """The row height of a table. An automatic one is the highest cell view; a storyboard for macOS 15 or later has its cells in another nib by then."""
    if doc.get("rowSizeStyle") != "automatic": return float(doc.get("rowHeight") or 17)
    if doc.get("viewBased") != "YES": refuse(doc, "an automatic row size in a cell-based table, which ibtool refuses too")
    return (0.0 if story and late else max((loaded(c)[3] for c in doc.findall("tableColumns/tableColumn/prototypeCellViews/*")), default=0.0)) or 17.0


def half_up(x): return float(math.floor(x + 0.5))


def share(delta, count):
    """delta in whole parts: each column takes what is left divided by the columns left, rounded away from zero (tl-l004: 29 points over 13 columns give 3, 3, 3, then 2)"""
    out = []
    for k in range(count):
        d = delta / (count - k); d = math.copysign(math.ceil(abs(d) - 1e-9), d) if d else 0.0; out.append(d); delta -= d
    return out


class Table:
    """the width rules of a table; slack = clip width - columns - the gaps between them. story: in a storyboard; late: for macOS 15 or later"""

    def __init__(t, doc, border, story=False, late=False):
        t.doc, t.story, t.late, t.knob = doc, story, late, None; t.cols = list(doc.findall("tableColumns/tableColumn"))
        if not t.cols: refuse(doc, "a table without columns was not measured")
        if any(c.get("hidden") == "YES" for c in t.cols): refuse(doc, "hidden columns were not measured")
        sv = doc.find("size[@key='intercellSpacing']"); t.vgap = float(sv.get("height")) if sv is not None else 2.0
        first = [float(c.get("doc-width") or c.get("width")) for c in t.cols]; t.frac = any(q % 1 for q in first); t.w = [half_up(min(max(q, float(c.get("minWidth") or 10)), float(c.get("maxWidth") or 1e9))) for q, c in zip(first, t.cols)]    # clamped to the limits and rounded when the table loads
        t.part = [q - half_up(q) if late and not story and half_up(q) == w else 0.0 for q, w in zip(first, t.w)]    # a XIB for macOS 15 or later keeps the part of a point that the document has
        sp = doc.find("size[@key='intercellSpacing']"); t.gap = float(sp.get("width")) if sp is not None else 0.0
        t.cas = doc.get("columnAutoresizingStyle") or "uniform"; t.style = doc.get("tableStyle") or "automatic"; t.hl = doc.get("selectionHighlightStyle") or "regular"
        if t.style not in ("automatic", "fullWidth", "inset", "sourceList", "plain"): refuse(doc, f"table style {t.style} was not measured")
        if t.hl not in ("regular", "sourceList", "none"): refuse(doc, f"highlight {t.hl} was not measured")
        if t.hl == "sourceList" and t.style not in ("automatic", "sourceList"): refuse(doc, "a source list highlight with another style was not measured")
        auto = t.style == "automatic"; t.inset = t.style in ("inset", "sourceList") or (auto and (border == 0 or t.hl == "sourceList"))
        t.two = auto and not t.inset    # laid out as inset first, then as fullWidth
        t.final = t.gap if t.style == "plain" else INSET if t.inset else FILL
        t.capped = t.pushed = False; t.seen = None; t.early = late and not story and t.two    # early: its cells stay as the first layout, the inset one, left them
        t.first = INSET if (t.inset or t.two) else t.final

    def slack(t, clip): return clip - sum(t.w) - (len(t.w) - 1) * t.gap

    def shrink(t, delta):
        """the columns shrink by delta in total (grow when negative)"""
        ok = [k for k, c in enumerate(t.cols) if (c.find("tableColumnResizingMask") is not None and c.find("tableColumnResizingMask").get("resizeWithTable") == "YES")]    # only these columns follow the table
        if t.cas not in ("lastColumnOnly", "sequential", "firstColumnOnly", "reverseSequential", "none", "uniform"): refuse(t.doc, f"column autoresizing {t.cas} was not measured")
        who = ok if t.cas == "uniform" else ok[-1:] if t.cas in ("lastColumnOnly", "sequential") else ok[:1]
        if not delta or not who: return
        if len(who) > 1 and any(t.w[k] <= float(t.cols[k].get("minWidth") or 10) if delta > 0 else t.w[k] >= float(t.cols[k].get("maxWidth") or 1e9) for k in who): refuse(t.doc, "a column at its minimum or maximum width was not measured")    # AppKit shares the change among the others in a rule that was not found
        for k, d in zip(who, share(delta, len(who))):
            c = t.cols[k]; t.w[k] -= d
            if not float(c.get("minWidth") or 10) - 1e-6 <= t.w[k] <= float(c.get("maxWidth") or 1e9) + 1e-6: refuse(t.doc, "a column at its minimum or maximum width was not measured")

    def to_slack(t, clip, want):
        t.shrink(want - t.slack(clip))

    def load(t, clip):
        """the first layout, at the clip width of the document"""
        s = t.slack(clip); g, P = t.gap, t.first
        if t.doc.get("columnResizing") == "NO" and t.cas == "uniform":    # the slack always settles on the one of the style
            if t.early and any(t.part) and not all(t.part): refuse(t.doc, "column widths of which only some have a part of a point were not measured for macOS 15 in a table with fixed columns")    # ibtool loses one column's share of the last layout
            return t.to_slack(clip, t.final)
        if g <= s < P: want = s + P - g
        elif P - 2 <= s <= P: want = P
        else: want = s
        t.pushed = want != s    # the first layout changed the columns: the cell nibs were made then, with its offset for the cells of all columns
        if t.two and want < INSET:    # too wide for the first layout: the horizontal scroller shows up
            if not t.late: t.knob = clip / (clip - want + INSET)    # and keeps its NSPercent when it is hidden again
            elif not t.story: t.inset, t.two, t.final = True, False, INSET    # and the table stays as it is
        t.capped = t.two and FILL < want <= INSET
        if t.early: t.to_slack(clip, want); t.seen = list(t.w)
        if t.capped: want = FILL
        t.to_slack(clip, want)
        if t.early and not t.inset and t.slack(clip) < t.final: t.inset, t.two, t.final = True, False, INSET    # its columns cannot shrink, so it did not fit

    def resize(t, was, clip):
        """the clip view changes its width: the slack moves with it but does not cross the slack of the style"""
        if t.doc.get("columnResizing") == "NO" and t.cas == "uniform": refuse(t.doc, "a table with fixed column resizing in a clip view that changes was not measured")
        s_old = t.slack(was); s_new = s_old + clip - was; P = t.final
        if s_old >= P and s_new < P or s_old <= P and s_new > P: s_new = P
        t.to_slack(clip, s_new)

    def scroller(t, clip, was):
        """a legacy scroller takes room from the clip view"""
        if not (t.inset or t.two): return t.resize(was, clip)
        s_old = t.slack(was); s_new = s_old + clip - was
        if s_old >= INSET and s_new < INSET: s_new = INSET
        if t.two and FILL < s_new <= INSET: s_new = FILL
        t.to_slack(clip, s_new)

    def cells(t, frames):
        """the reusable cell views of the columns: their x and width follow the column, y and height stay"""
        out, x, n, g = {}, 0.0, len(t.cols), t.gap; inset = t.inset or t.early; ws = t.seen if t.early and t.seen else t.w; lead = 10.0 if inset or (t.two and not t.capped and not t.frac) else 0.0
        for i, col in enumerate(t.cols):
            w = half_up(ws[i])
            if t.sv and t.two and (t.early or not t.capped) and col.find("prototypeCellViews/*") is not None: refuse(col, "cell views beside a vertical scroller of an automatic table were not measured")
            for k in col.findall("prototypeCellViews/*"):
                m = k.find("autoresizingMask")
                if m is None or m.get("widthSizable") != "YES": refuse(k, "a cell view that is not width sizable was not measured")
                _, y, _, h = frames(k); ky = math.floor(t.vgap / 2)    # a lone cell sits at half the row spacing
                if len(col.findall("prototypeCellViews/*")) == 1 or t.story: y = ky    # in a XIB several cell views keep their y, at every row spacing (c069, c166); in a storyboard each one is at half the row spacing (d1072)
                if t.style == "plain": a = e = math.floor(g / 2)
                else:
                    ld = lead if i == 0 or inset else 0.0
                    a = math.floor(g / 2) + ld if i == 0 else 6 + ld
                    e = (12 - math.ceil(g / 2) if i == n - 1 else 6) + ld if i else 6 + ld
                    if n == 1: e = 12 - math.ceil(g / 2) + ld
                out[k] = (x + a, y, w + e - a, h)
            x += w + g
        return out

    def natural(t): return sum(t.w) + (len(t.w) - 1) * t.gap + t.final

    def width(t, room):
        """the width of the table itself: at least the clip view's; one in a storyboard that does not fit is laid out as inset again"""
        w = t.natural()
        return room if w <= room else w + INSET - FILL if t.two and t.story else w


def base_width(scroll, border, thick=17.0):
    """the width of the clip view when the table loads: the document is believed when its vertical scroller explains it"""
    bar = loaded(next(s for s in scroll.findall("scroller") if s.get("horizontal") != "YES")); w = loaded(scroll)[2] - 2 * border; c = loaded(scroll.find("clipView"))[2]
    return c if w - c == (bar[2] if bar[0] > 0 and bar[2] == thick else 0) else w


def knob(scroll, story=False, late=False):
    """The NSPercent that the first layout of an automatic table leaves in a horizontal scroller that is hidden in the end, or None."""
    doc = scroll.find("clipView/subviews/*"); border = BORDER[scroll.get("borderType") or "bezel"]
    if any(c.get("hidden") == "YES" for c in doc.findall("tableColumns/tableColumn")): return None
    t = Table(doc, border, story, late); base = base_width(scroll, border); t.load(base); now = frame(scroll.find("clipView"))[2]
    if t.natural() > base < now:    # it did not fit: the table grows with the clip view first, and only then with its columns
        if story and late: refuse(doc, "a table that fits its clip view only after the layout was not measured for macOS 15 in a storyboard")
        return now / (t.natural() + now - base)
    return t.knob


def pushed(scroll, story=False, late=False):
    """Whether the first layout of a table changed its columns and left its offset in the cells."""
    border = BORDER[scroll.get("borderType") or "bezel"]; t = Table(scroll.find("clipView/subviews/*"), border, story, late); t.load(base_width(scroll, border)); return t.pushed and t.two and not t.capped and not t.frac


PLAIN = ("view", "customView", "predicateEditor", "ruleEditor")


def collection(scroll, clip, doc, new, old):
    """-> (frames, the NSPercent that the vertical scroller keeps). A collection view with a flow layout and no items fills its clip view each time its scroll view changes its size. The scrollers that its old size still
    asks for are there for a moment: a horizontal one takes its room from the collection view for good. The first change also takes the horizontal scroller away from the scroll view."""
    lay = doc.find("collectionViewFlowLayout"); m = doc.find("autoresizingMask"); mask = {k for k in (m.attrib if m is not None else {}) if k != "key"}; border = BORDER.get(scroll.get("borderType") or "bezel")
    if lay is None: refuse(doc, "a collection view without a flow layout was not measured")
    if doc.get("translatesAutoresizingMaskIntoConstraints") == "NO" or mask not in ({"widthSizable"}, {"widthSizable", "heightSizable"}): refuse(doc, "a collection view with this autoresizing mask was not measured")
    if scroll.find("edgeInsets") is not None or clip.find("edgeInsets") is not None or any(scroll.get(k) is not None for k in ("magnification", "findBarPosition", "scrollerKnobStyle")) or border is None: refuse(scroll, "this scroll view attribute was not measured")
    bars = {s.get("horizontal") == "YES": s for s in scroll.findall("scroller")}
    if set(bars) != {True, False} or any((s.get("controlSize") or "regular") != "regular" for s in bars.values()): refuse(scroll, "these scrollers beside a collection view were not measured")
    if scroll.get("autohidesScrollers") != "YES": refuse(scroll, "a collection view beside scrollers that are always shown was not measured")
    has_h, has_v = (scroll.get(k) != "NO" for k in ("hasHorizontalScroller", "hasVerticalScroller")); ow, oh = old if old is not None else frame(scroll)[2:]; nw, nh = new; cw, ch = frame(clip)[2:]; x, y, dw, dh = frame(doc); moved = (nw, nh) != (ow, oh)
    if x or y or (cw, ch) != (ow - 2 * border, oh - 2 * border): refuse(clip, "a clip view that is not the scroll view inside its border was not measured")
    if dw > cw or dh > ch: refuse(doc, "a collection view that is larger than its clip view in the document was not measured")
    out = {bars[True]: frame(bars[True]), bars[False]: frame(bars[False])}; ins = lay.find("edgeInsets"); least = sum(float(ins.get(k, 0)) for k in ("top", "bottom")) if ins is not None else 0.0
    if not moved: out[clip] = (float(border), float(border), cw, ch); out[doc] = (0.0, 0.0, dw, dh); return out, None
    w, h = nw - 2 * border, nh - 2 * border; hs = vs = False
    for _ in range(2): vs = has_v and dh > h - 17.0 * hs; hs = has_h and dw > w - 17.0 * vs
    vs = has_v and dh > h - 17.0 * hs
    if least > h - 17.0 * hs: refuse(doc, "a collection view whose section insets need a scroller was not measured")
    out[clip] = (float(border), float(border), w, h); out[doc] = (0.0, 0.0, w - 17.0 * (hs and vs), h - 17.0 * hs)
    if has_h: out[bars[True]] = (-100.0, -100.0) + frame(bars[True])[2:]
    return out, (h - 17.0 * hs) / dh if vs else None


SPRING = ("flexibleMinX", "widthSizable", "flexibleMaxX", "flexibleMinY", "heightSizable", "flexibleMaxY")


def spring(pos, size, room, flex, delta):
    """AppKit's autoresizing of one axis: the change of the superview is shared by the flexible parts in proportion to their old sizes, or equally when those are 0"""
    if not delta or not any(flex): return pos, size
    parts = (pos, size, room - pos - size); total = sum(q for q, on in zip(parts, flex) if on)
    a, b = ((Fraction(int(flex[0]), sum(flex)), Fraction(int(flex[1]), sum(flex))) if not total else (Fraction(parts[0]) / total if flex[0] else 0, Fraction(parts[1]) / total if flex[1] else 0))
    return pos + delta * a, size + delta * b


def insets(scroll, clip):
    """content insets that are zero count as none (d0948); others were not measured"""
    q = scroll.find("edgeInsets[@key='contentInsets']")
    if clip.find("edgeInsets") is not None or any(x.tag == "edgeInsets" and x is not q for x in scroll) or q is not None and any(float(q.get(k) or 0) for k in ("top", "left", "bottom", "right")): refuse(scroll, "content insets were not measured")


def plain(scroll, clip, doc, new, old):
    """A document view without rules of its own: the autoresizing mask moves it as the clip view changes. Scrollers that appear and the sequence of
    layouts are not understood: a view that needs one, or that a constraint lays out, is refused."""
    if doc.tag not in PLAIN: refuse(doc, "this document view was not measured")
    if doc.get("translatesAutoresizingMaskIntoConstraints") == "NO": refuse(doc, "a document view that constraints lay out belongs to the layout solver")
    m = doc.find("autoresizingMask"); mask = {} if m is None else {k: v for k, v in m.attrib.items() if k != "key"}
    if set(mask) - {"widthSizable", "heightSizable"} and new != (old if old is not None else frame(scroll)[2:]): refuse(doc, "flexible margins of a document view in a scroll view that changes its size were not measured")    # d0948: they do not count while it keeps its size
    insets(scroll, clip)
    if any(scroll.get(k) is not None for k in ("magnification", "findBarPosition", "scrollerKnobStyle")): refuse(scroll, "this scroll view attribute was not measured")
    border = BORDER.get(scroll.get("borderType") or "bezel")
    if border is None: refuse(scroll, "this border was not measured")
    hide = scroll.get("autohidesScrollers") == "YES"; has_h, has_v = (scroll.get(k) != "NO" for k in ("hasHorizontalScroller", "hasVerticalScroller"))
    bars = {s.get("horizontal") == "YES": s for s in scroll.findall("scroller")}
    if set(bars) != {True, False}: refuse(scroll, "a scroll view without two scrollers")
    h, v = bars[True], bars[False]
    if any((s.get("controlSize") or "regular") != "regular" for s in (h, v)): refuse(scroll, "small scrollers beside this document view were not measured")
    ow, oh = old if old is not None else frame(scroll)[2:]; nw, nh = new
    cx, cy, cw0, ch0 = frame(clip); dx, dy, dw0, dh0 = frame(doc)
    shown = (frame(v)[2] if has_v and not hide and v.get("hidden") != "YES" else 0.0, frame(h)[3] if has_h and not hide and h.get("hidden") != "YES" else 0.0)    # d0961: a clip view beside scrollers that always show
    if (cw0, ch0) not in ((ow - 2 * border, oh - 2 * border), (ow - 2 * border - shown[0], oh - 2 * border - shown[1])): refuse(clip, "a clip view that is not the scroll view inside its border was not measured")
    flex = [mask.get(k) == "YES" for k in SPRING]
    dx = dy = 0.0    # the clip view puts its document view at its origin
    st = {"clip": (cw0, ch0), "doc": (dx, dy, dw0, dh0), "h": None, "v": None}

    def grow(prev, now):    # the autoresizing mask moves the document view when the clip view changes
        x, y, w, hh = st["doc"]; x, w = spring(x, w, prev[0], flex[:3], now[0] - prev[0]); y, hh = spring(y, hh, prev[1], flex[3:], now[1] - prev[1]); st["doc"] = (x, y, w, hh)

    def layout(w, hgt, last):
        """one layout of the scroll view at the inner size w x hgt: the clip view takes the full size, then makes room for the scrollers that the document view needs"""
        grow(st["clip"], (w, hgt)); x, y, dw, dh = st["doc"]; right, top = x + dw, y + dh
        ev, eh = top > hgt, right > w - 17.0 * (has_v and (not hide or top > hgt)); nv = has_v and (not hide or ev); nh = has_h and (not hide or eh)
        c = (w - 17.0 * nv, hgt - 17.0 * nh); grow((w, hgt), c); st["clip"] = c    # the first layout places the scrollers that have something to scroll, the last one all that are shown
        if nh and (last or eh): st["h"] = (float(border), border + c[1], c[0], 17.0)
        if nv and (last or ev): st["v"] = (border + c[0], float(border), 17.0, c[1])
    moved = (nw, nh) != (ow, oh); layout(ow - 2.0 * border, oh - 2.0 * border, False)
    narrow = (cw0, ch0) != (ow - 2 * border, oh - 2 * border)    # the clip view of the document leaves room for the scrollers already
    if (st["h"] or st["v"]) and (not narrow or dw0 > cw0 or dh0 > ch0): refuse(doc, "a document view that is larger than its clip view in the document was not measured")    # the order of the layouts is not understood
    if moved: layout(nw - 2.0 * border, nh - 2.0 * border, True)
    out = {clip: (float(border), float(border)) + st["clip"], doc: tuple(map(float, st["doc"])), h: st["h"] or frame(h), v: st["v"] or frame(v)}
    return out, {}


def tile(scroll, new, old=None, env=None):
    """env: an object that says whether the document is a storyboard (story) and for macOS 15 or later (late)"""
    out, cw = tiles(scroll, new, old, env)
    for s in scroll.findall("scroller"):
        if s.find("rect[@key='frame']") is None and s in out:
            if any(out[s]): refuse(s, "a scroller without a frame that the scroll view places was not measured")
            del out[s]
    return out, cw


def tiles(scroll, new, old=None, env=None):
    story, late = getattr(env, "story", False), getattr(env, "late", False)
    if scroll.tag != "scrollView": refuse(scroll, "not a scroll view")
    clip = scroll.find("clipView"); doc = clip.find("subviews/*") if clip is not None else None
    if doc is None: refuse(scroll, "a scroll view without a document view")
    if doc.tag == "collectionView": return collection(scroll, clip, doc, new, old)[0], {}
    if doc.tag not in ("tableView", "outlineView", "textView"): return plain(scroll, clip, doc, new, old)
    if any(scroll.get(k) is not None for k in ("magnification", "minMagnification", "maxMagnification", "findBarPosition", "scrollerKnobStyle")): refuse(scroll, "this scroll view attribute was not measured")
    insets(scroll, clip)
    border = BORDER.get(scroll.get("borderType") or "bezel")
    if border is None: refuse(scroll, "this border was not measured")
    hide = scroll.get("autohidesScrollers") == "YES"; has_h, has_v = (scroll.get(k) != "NO" for k in ("hasHorizontalScroller", "hasVerticalScroller"))
    bars = {s.get("horizontal") == "YES": s for s in scroll.findall("scroller")}
    if set(bars) != {True, False}: refuse(scroll, "a scroll view without two scrollers")
    head = scroll.find("tableHeaderView"); hh = frame(head)[3] if head is not None else 0.0
    fw, fh = frame(scroll)[2:]; ow, oh = old if old is not None else (fw, fh); nw, nh = new; moved = (nw, nh) != (ow, oh)
    h, v = bars[True], bars[False]
    for s in (h, v):
        if (s.get("controlSize") or "regular") not in THICK: refuse(s, "this scroller size was not measured")
    th, tv = THICK[h.get("controlSize") or "regular"], THICK[v.get("controlSize") or "regular"]
    out, cw = {}, {}; iw, ih = nw - 2 * border, nh - 2 * border; text = doc.tag == "textView"; need_v = has_v and not hide
    if text:
        if hh: refuse(scroll, "a header on a text view")
        need_h = has_h and not hide
        if not moved: th = tv = 17.0    # a scroll view that keeps its size is tiled with the regular thickness
        cwd, chg = iw - tv * need_v, ih - th * need_h; dw, dh = cwd, chg; tiled = moved
        if frame(doc)[2] < frame(clip)[2] and hide and not border: refuse(doc, "a text view that is narrower than its clip view in a scroll view without a border and with autohiding scrollers was not measured")    # tl-h021: ibtool keeps its width and writes the clip view's as its minimum size
    else:
        if frame(doc)[0] != 0: refuse(doc, "a document view that is not at the origin of its clip view was not measured")
        if not hide and moved and not border and has_v and v.get("hidden") == "YES" and doc.get("tableStyle") == "fullWidth": refuse(scroll, "a full width table without a border whose scrollers do not hide by themselves but are hidden in the document was not measured")    # tbl-197-noauto: ibtool shows them and widens the column further
        t = Table(doc, border, story, late); slack = ow - 2 * border - sum(t.w) - (len(t.w) - 1) * t.gap; base = base_width(scroll, border, tv)
        t.load(base); prev = base
        if nw != ow: t.resize(prev, iw); prev = iw
        sp = doc.find("size[@key='intercellSpacing']"); custom = doc.get("rowSizeStyle") in (None, "automatic", "custom")
        row = row_height(doc, story, late) + (float(sp.get("height")) if sp is not None else 2.0) if custom else 0.0    # a table has one row at compile time
        need_h = False
        if need_v and prev != iw - tv: t.scroller(iw - tv, prev)
        for _ in range(3):      # a scroller that appears can make the other one necessary
            cwd = iw - tv * need_v; chg = ih - th * need_h; v2 = has_v and (need_v or not hide or row > chg - hh)
            if v2 and not need_v: need_v = True; t.scroller(iw - tv, prev); continue
            wide = t.natural() > cwd; h2 = has_h and (not hide or wide)
            if h2 == need_h: break
            need_h = h2
        else: refuse(scroll, "the scrollers did not settle")
        if not custom and has_v and chg - hh < 30: refuse(scroll, "the row height of a system row size style beside a vertical scroller was not measured")    # it decides whether the scroller shows (c262 has none)
        dw = t.width(cwd); dh = max(chg - hh, row if row > chg - hh else 0); tiled = True
        for c, w, q in zip(t.cols, t.w, t.part): cw[c] = half_up(w) + q
        t.sv = need_v
        out.update(t.cells(frames=frame))
        # a table that fills the clip view in the first layout places the hidden scroller (tl-f, tl-g)
        if t.style == "fullWidth" and t.gap > 10 and len(t.w) > 1: refuse(doc, "a full width table with several columns and a spacing over 10 was not measured")
        fills = slack <= 0 if t.style == "plain" else slack < min(t.gap, 10) if t.style == "fullWidth" else slack < t.gap
        if not need_h and has_h and fills and not (t.doc.get("columnResizing") == "NO" and t.cas == "uniform"):
            out[h] = (float(border), oh - border - th, ow - 2 * border, th)
    out[clip] = (float(border), float(border), cwd, chg); out[doc] = (0.0, 0.0, dw, dh)
    if head is not None: out[head] = (0.0, 0.0, dw, hh)
    if h not in out: out[h] = (float(border), border + ih - th, cwd, th) if need_h and tiled else frame(h)
    out[v] = (border + cwd, border + hh, tv, chg - hh) if need_v and tiled else frame(v)
    return out, cw
