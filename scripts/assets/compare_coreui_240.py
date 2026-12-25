#!/usr/bin/env python3
"""9.INIX-585: what Apple's CoreUI printed over the tvOS cars of 7.INIX-240 (workflow actool-oracle.yml, scope tvos240, step that runs coreui_check on the Mac host):
  python3 -I scripts/assets/compare_coreui_240.py examples/coreui-oracle/tvos240-xcode26.log.gz [more fixtures]
For each fixture every car section must end in `DONE bad=0` with no `E` line and list at least one named image, the 6 Linux cars of docs/research/artifacts/inix-240 must all be there and
still be on disk, and the 38 actool cars must all be there: 28 valid catalogues and the 10 small Top Shelf probes (t240_B_*) that make_oracle_240.py writes. Exit status 1 otherwise. The fixture is written by coreui_fixture.py. Stdlib only."""
import gzip, os, re, sys
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LINUX = {"t240_I_grey", "t240_L_mixed", "t240_L_two_trans", "t240_S_both", "t240_S_gmix", "valid"}


def sections(path):
    out, cur = {}, None
    for line in gzip.open(path, "rt", errors="replace"):
        text = re.sub(r"^[^\t]*\t[^\t]*\t\S+ ", "", line.rstrip("\n"))
        m = re.search(r"=====BEGIN coreui (.+?)=====", text)
        if m: cur = out.setdefault(m.group(1), []); continue
        if "=====END coreui" in text: cur = None; continue
        if cur is not None: cur.append(text)
    return out


def check(path):
    sec, bad = sections(path), []
    for car, lines in sec.items():
        if "DONE bad=0" not in lines: bad.append(f"{car}: no `DONE bad=0`")
        if any(l.startswith("E ") for l in lines): bad.append(f"{car}: CoreUI printed an error")
        if not any(l.startswith("N ") for l in lines): bad.append(f"{car}: no named image")
    linux = [c for c in sec if "docs/research/artifacts/inix-240/" in c]
    if {os.path.basename(c)[:-4] for c in linux} != LINUX: bad.append(f"Linux cars: {sorted(linux)}")
    bad += [f"{c}: not in the tree" for c in linux if not os.path.exists(os.path.join(REPO, c))]
    if len(sec) - len(linux) != 38: bad.append(f"{len(sec) - len(linux)} actool cars, expected 38")
    print(f"{os.path.basename(path)}: {len(sec)} cars ({len(linux)} Linux, {len(sec) - len(linux)} actool), CoreUI loaded {'all' if not bad else 'NOT all'}")
    return bad


def main(paths):
    bad = [b for p in paths for b in check(p)]
    print("\n".join(bad) or "tvOS cars of 7.INIX-240: DONE bad=0 in every section")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
