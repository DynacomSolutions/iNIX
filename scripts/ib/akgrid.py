#!/usr/bin/env python3
"""NSGridView's own constraints for the layout solver (aklayout.py), as ibtool 27.0 lays out a grid view (mo-hmukin).

A grid view places each view of a cell inside the cell, by the placement of the cell, else of its row (y) or column (x), else of the grid. A column is as wide as the widest view in it, a row as high as the
highest one, and the columns and rows follow each other with the spacing of the grid (6 points by default). Measured with ibtool 27.0 (probes tbg1). What was not measured is refused:
- room beyond what the views need: AppKit gives it to one column or row in a rule that was not found (the last one, or the first one when cells are empty);
- room that is missing: AppKit then breaks one of the required constraints;
- merged cells, hidden rows and columns, padding, row alignment on baselines and the placement "none".
"""
from fractions import Fraction
from autolayout import exact
from aksizes import num
OWN = 999.75  # as in aklayout.py
from xib2nib import need

SPACING = 6  # rowSpacing and columnSpacing when the document has none
X = {"leading": ("leading", "trailing"), "trailing": ("trailing", "leading"), "center": ("centerX", None), "fill": ("leading", "trailing")}
Y = {"top": ("top", "bottom"), "bottom": ("bottom", "top"), "center": ("centerY", None), "fill": ("top", "bottom")}


def placement(cell, row, col, grid, axis):
    """The placement of a cell on an axis: of the cell, else of its column (x) or row (y), else of the grid."""
    k = axis + "Placement"; own = cell.get(k)
    if own in (None, "inherited"): own = (col if axis == "x" else row).get(k)
    if own in (None, "inherited"): own = grid.get(k)
    need(own is not None, f"a grid view without a {k} was not measured")
    need(own in (X if axis == "x" else Y), f"the {k} {own} of a grid view was not measured")
    return own


def in_grid(lay, v, child_free):
    """lay: the Layout; v: the grid's View; child_free(element, sup) -> a View that the constraints place."""
    e, en = v.e, lay.en
    rows, cols = e.findall("rows/gridRow"), e.findall("columns/gridColumn")
    if lay.still or not rows:
        for q in e.findall("gridCells/gridCell/*[@key='contentView']"):  # nothing lays out the grid: its views keep their frames, but a scroll view still tiles its own
            if q.find("rect[@key='frame']") is not None: lay.child(q, v)
        return
    gid = e.get("id"); need(not any(c.get("relation") not in (None, "equal") and gid in (c.get("firstItem"), c.get("secondItem")) for c in lay.root.e.iter("constraint")), "a grid view with an inequality on its edges was not measured")  # c075: ibtool leaves 7 more points beside it
    need(e.get("rowAlignment") == "none", "a grid view that aligns its rows on baselines was not measured")
    for r in rows: need(r.get("hidden") != "YES", "a hidden row of a grid view was not measured"); need(r.get("rowAlignment") in (None, "inherited", "none"), "a row of a grid view that aligns on baselines was not measured")
    for c in cols: need(c.get("hidden") != "YES", "a hidden column of a grid view was not measured")
    for q in rows + cols:
        need(not any(q.get(k) for k in ("topPadding", "bottomPadding", "leadingPadding", "trailingPadding")), "padding in a grid view was not measured")
    need(not any(r.get("xPlacement") not in (None, "inherited") for r in rows) and not any(c.get("yPlacement") not in (None, "inherited") for c in cols), "a placement of a row on x or of a column on y was not measured")
    ri, ci = {r.get("id"): i for i, r in enumerate(rows)}, {c.get("id"): i for i, c in enumerate(cols)}
    gx, gy = exact(num(e, "columnSpacing", SPACING)), exact(num(e, "rowSpacing", SPACING))
    # the edges of the columns and rows: left and right, top and bottom, measured from the root's top left corner
    L = [en.var() for _ in cols]; R = [en.var() for _ in cols]; T = [en.var() for _ in rows]; B = [en.var() for _ in rows]
    en.add(L[0], "=", v.at("leading")); en.add(R[-1], "=", v.at("trailing")); en.add(T[0], "=", v.at("top")); en.add(B[-1], "=", v.at("bottom"))
    for i in range(len(cols) - 1): en.add(L[i + 1], "=", R[i] + gx)
    for i in range(len(rows) - 1): en.add(T[i + 1], "=", B[i] + gy)
    for a, b, q, k in [(L[i], R[i], c, "width") for i, c in enumerate(cols)] + [(T[i], B[i], r, "height") for i, r in enumerate(rows)]:
        en.add(b - a, ">=", 0)
        if q.get(k) is not None: en.add(b - a, "=", exact(num(q, k)))
    seen, needs = set(), []
    for cell in e.findall("gridCells/gridCell"):
        need(cell.get("headOfMergedCell") is None, "merged cells of a grid view were not measured")
        r, c = ri.get(cell.get("row")), ci.get(cell.get("column")); need(r is not None and c is not None, "a grid cell outside the rows and columns of its grid view")
        need((r, c) not in seen, "two cells of a grid view in one place"); seen.add((r, c))
        q = cell.find("*[@key='contentView']")
        if q is None or q.find("rect[@key='frame']") is None: continue
        need(q.get("translatesAutoresizingMaskIntoConstraints") == "NO", "a view in a grid cell with an autoresizing mask was not measured")
        need(q.get("hidden") != "YES", "a hidden view in a grid cell was not measured")
        k = child_free(q, v)
        for axis, (lo, hi), table in (("x", (L[c], R[c]), X), ("y", (T[r], B[r]), Y)):
            p = placement(cell, rows[r], cols[c], e, axis); first, second = ("leading", "trailing") if axis == "x" else ("top", "bottom"); mid = "centerX" if axis == "x" else "centerY"
            if p == "center": en.add(k.at(mid), "=", (lo + hi) * Fraction(1, 2))
            if p in ("leading", "top", "fill"): en.add(k.at(first), "=", lo)
            if p in ("trailing", "bottom", "fill"): en.add(k.at(second), "=", hi)
            en.add(k.at(first), ">=", lo); en.add(k.at(second), "<=", hi)  # a view stays inside its cell
            q = k.size.w if axis == "x" else k.size.h
            if q not in (None, "?"): needs.append((hi - lo, q)); en.add(hi - lo, ">=", q, OWN)  # the grid holds a row or column at the size that each view asks for: a filled view stretches before another one shrinks (tbg1 form-none-fill)
    # the columns and rows are as narrow as their views let them be; the grid's own hugging priorities
    hx, hy = num(e, "horizontalHuggingPriority", 250.0), num(e, "verticalHuggingPriority", 250.0)
    for a, b in zip(L, R): en.add(b - a, "<=", 0, hx)
    for a, b in zip(T, B): en.add(b - a, "<=", 0, hy)

    def check(lay):
        need(all(lay.en.value(span) >= q for span, q in needs), "a grid view with less room than its views ask for was not measured")
        need(not lay.en.loose([b - a for a, b in zip(L, R)] + [b - a for a, b in zip(T, B)]), "a grid view whose views do not fix the sizes of its rows and columns was not measured")
    lay.checks.append(check)
