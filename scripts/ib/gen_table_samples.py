#!/usr/bin/env python3
"""Writes examples/ib-fixtures/macos/TableViewS19.. (4.INIX-475): NSTableView samples with need (columns plus intercell 17) in cw-16..cw.
Usage: python3 -I scripts/ib/gen_table_samples.py. Based on TableViewS18 (one column) with the column block repeated."""
import os, re
FX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../examples/ib-fixtures/macos")
# (scroll view width, column widths); cw = width - 2, need = sum + 17 n
SAMPLES = [(300, [265]), (300, [270]), (300, [275]), (300, [279]), (300, [281]), (300, [282]), (300, [264]),
           (300, [124, 124]), (300, [130, 130]), (300, [131, 132]), (300, [132, 132]), (300, [77, 77, 77]), (300, [80, 80, 80]),
           (200, [165]), (200, [175]), (200, [181]), (440, [405]), (440, [413]), (440, [421]), (400, [180, 170]),
           # round 2: the edges of the bands round 1 found (cw-15..cw-12 and cw+1..cw+16), and two columns, other widths
           (300, [266]), (300, [267]), (300, [268]), (300, [269]), (300, [283]), (300, [284]), (300, [285]), (300, [286]), (300, [287]),
           (300, [290]), (300, [297]), (300, [132, 133]), (300, [134, 135]), (300, [124, 125]), (300, [125, 125]), (200, [182]), (440, [422])]


# 4.INIX-519: heights other than 200, to separate the height from the width in the original 440 x 230 [426] sample (d = 5).
# (scroll view width, column widths, scroll view height); written as TableViewS56...
SAMPLES_H = [(440, [426], 200), (440, [426], 215), (440, [426], 230), (440, [426], 260), (440, [426], 300), (300, [286], 230), (300, [286], 260),
             (200, [186], 230), (440, [422], 230), (440, [421], 230), (440, [420], 230), (440, [405], 230), (440, [500], 230), (440, [200], 230),
             (300, [286], 215), (300, [124, 125], 230)]


# 4.INIX-519 round 2: S58 (440 x 230, [426]) is NOT the original TableView sample; the original also has its vertical scroller frame at x=224, height=102.
# (scroll view width, column widths, height, vertical scroller x, vertical scroller height); None keeps the generated value (cw - 14, height - 128 + 0)
SAMPLES_V = [(440, [426], 230, 224, 102), (440, [426], 230, 424, 102), (440, [426], 230, 224, 72), (440, [426], 200, 224, 102), (440, [426], 200, 224, 72),
             (440, [426], 200, 424, 102), (300, [286], 200, 224, 72), (300, [286], 230, 224, 102), (440, [200], 230, 224, 102), (440, [500], 230, 224, 102),
             (440, [426], 230, 438, 102), (440, [426], 230, 100, 102)]


# 4.INIX-519 round 3: S58 differs from the original TableView only by the scroll view origin (10, 10) against (20, 20); (width, columns, height, x, y)
SAMPLES_P = [(440, [426], 230, 20, 20), (440, [426], 230, 20, 10), (440, [426], 230, 10, 20), (440, [426], 230, 15, 15), (440, [426], 230, 30, 30),
             (440, [426], 200, 20, 20), (300, [286], 230, 20, 20), (300, [286], 200, 20, 20), (440, [200], 230, 20, 20), (440, [500], 230, 20, 20),
             (440, [420], 230, 20, 20), (440, [405], 230, 20, 20), (200, [186], 200, 20, 20), (440, [426], 230, 0, 0), (440, [426], 230, 40, 40),
             (440, [426], 230, 25, 25)]


def make(n, width, cols, base, height=200, vs=None, pos=None):
    s = base.replace("TS18", f"TS{n:02d}").replace("S18", f"S{n:02d}")
    cw = width - 2
    s = s.replace('width="500" height="200"', f'width="{width}" height="200"').replace('width="498"', f'width="{cw}"')
    s = s.replace('width="540" height="270"', f'width="{width + 40}" height="270"').replace('x="484" y="17"', f'x="{cw - 14}" y="17"')
    m = re.search(r'( *)<tableColumn width="480".*?</tableColumn>\n', s, re.S)
    blocks = ""
    for i, c in enumerate(cols, 1):
        b = m.group(0).replace('width="480"', f'width="{c}"')
        if len(cols) > 1:
            b = b.replace("TBA-01-co", f"TBA-01-co{i}").replace("TBA-01-dc", f"TBA-01-dc{i}")
        blocks += b
    if height != 200:  # scroll view, clip and table frames, the horizontal scroller at the bottom, a window tall enough for the scroll view
        s = s.replace('width="540" height="270"', f'width="540" height="{max(270, height + 70)}"')
        s = s.replace(f'width="{width}" height="200"', f'width="{width}" height="{height}"').replace(f'width="{cw}" height="198"', f'width="{cw}" height="{height - 2}"')
        s = s.replace(f'x="1" y="183" width="{cw}"', f'x="1" y="{height - 17}" width="{cw}"')
    if pos:  # the scroll view origin (the frame of the scroll view is the first rect of that size)
        s = s.replace(f'x="10" y="10" width="{width}" height="{height}"', f'x="{pos[0]}" y="{pos[1]}" width="{width}" height="{height}"')
    if vs:  # the vertical scroller frame as given (x, height); the generated one is x = cw - 14, height 72
        s = s.replace(f'<rect key="frame" x="{cw - 14}" y="17" width="15" height="72"/>', f'<rect key="frame" x="{vs[0]}" y="17" width="15" height="{vs[1]}"/>')
    return s.replace(m.group(0), blocks)


# 4.INIX-519 round 4: the original TableView.storyboard (440 x 230, [426]) compiles differently from every generated sample of the same geometry.
# Each variant changes one thing of the original: id prefix, view controller class, window title, column id, text cell id.
VARIANTS = [("prefix", lambda s: s.replace("TBL-", "TXY-")), ("class", lambda s: s.replace('customClass="TableViewController"', 'customClass="TableViewControllerQ"')),
            ("title", lambda s: s.replace('title="Table"', 'title="Table Q"')), ("colid", lambda s: s.replace('id="TBL-01-co"', 'id="TBA-01-co"')),
            ("cellid", lambda s: s.replace('id="TBL-01-dc"', 'id="TBA-01-dc"')), ("same", lambda s: s),
            ("coldc", lambda s: s.replace('id="TBL-01-co"', 'id="TBA-01-co"').replace('id="TBL-01-dc"', 'id="TBA-01-dc"')),
            ("prefix3", lambda s: s.replace("TBL-", "TS99-"))]


def variants():  # S100... : TableViewS100.storyboard needs the prefix TS100; ids stay unique per file
    base = open(f"{FX}/TableView.storyboard", encoding="utf-8").read()
    for n, (name, fn) in enumerate(VARIANTS, 100):
        open(f"{FX}/TableViewS{n}.storyboard", "w", encoding="utf-8").write(fn(base))


if __name__ == "__main__":
    variants()
    base = open(f"{FX}/TableViewS18.storyboard", encoding="utf-8").read()
    for n, (w, cols) in enumerate(SAMPLES, 19):
        open(f"{FX}/TableViewS{n:02d}.storyboard", "w", encoding="utf-8").write(make(n, w, cols, base))
    for n, (w, cols, h) in enumerate(SAMPLES_H, 56):
        open(f"{FX}/TableViewS{n:02d}.storyboard", "w", encoding="utf-8").write(make(n, w, cols, base, h))
    for n, (w, cols, h, x, y) in enumerate(SAMPLES_P, 56 + len(SAMPLES_H) + len(SAMPLES_V)):
        open(f"{FX}/TableViewS{n:02d}.storyboard", "w", encoding="utf-8").write(make(n, w, cols, base, h, None, (x, y)))
    for n, (w, cols, h, vx, vh) in enumerate(SAMPLES_V, 56 + len(SAMPLES_H)):
        open(f"{FX}/TableViewS{n:02d}.storyboard", "w", encoding="utf-8").write(make(n, w, cols, base, h, (vx, vh)))
