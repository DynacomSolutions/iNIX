#!/usr/bin/env python3
"""4.INIX-625: write the window position mask fixtures (examples/ib-fixtures/macos625). Run once by hand; the output is committed.
Every combination of the four struts, as a storyboard window (from macos618/PosAll) and as a XIB window (from macos/MainMenu.xib),
plus a XIB window without a mask and two storyboard windows at another origin. ib-oracle.yml variant masks625 compiles them at 12.0 and 27.0."""
import itertools, os, re
HERE = os.path.dirname(os.path.abspath(__file__)); FX = os.path.join(HERE, "../../examples/ib-fixtures")
STRUTS = (("L", "leftStrut"), ("R", "rightStrut"), ("T", "topStrut"), ("B", "bottomStrut"))
MASK = re.compile(r'<windowPositionMask key="initialPositionMask"[^>]*/>')


def combos():
    for bits in itertools.product((0, 1), repeat=4):
        on = [s for s, b in zip(STRUTS, bits) if b]
        yield "".join(c for c, _ in on) or "None", "".join(f' {a}="YES"' for _, a in on)


def main():
    d = os.path.join(FX, "macos625"); os.makedirs(d, exist_ok=True)
    sb = open(os.path.join(FX, "macos618/PosAll.storyboard"), encoding="utf-8").read()
    xib = open(os.path.join(FX, "macos/MainMenu.xib"), encoding="utf-8").read()
    assert len(MASK.findall(sb)) == 1 and len(MASK.findall(xib)) == 1
    docs = {}
    for code, attrs in combos():
        m = f'<windowPositionMask key="initialPositionMask"{attrs}/>'
        docs[f"Sb{code}.storyboard"] = MASK.sub(m, sb)
        docs[f"Xib{code}.xib"] = MASK.sub(m, xib)
    docs["XibNoMask.xib"] = re.sub(r'\n\s*<windowPositionMask key="initialPositionMask"[^>]*/>', "", xib)
    # another origin: is the document's rectangle kept for a partial mask, or moved?
    for code in ("RT", "None"):
        docs[f"Sb{code}At.storyboard"] = docs[f"Sb{code}.storyboard"].replace('<rect key="contentRect" x="196" y="240"', '<rect key="contentRect" x="37" y="611"')
    for k, v in docs.items():
        open(os.path.join(d, k), "w", encoding="utf-8").write(v)


if __name__ == "__main__":
    main()
