#!/usr/bin/env python3 -I
"""10.INIX-718: black-box probes for the macOS icon scaler forms still refused after 10.INIX-696 (docs/research/inix-696-macos-icon-scaler-chains-forms.md section 8).

  make_oracle_718.py WORK      writes WORK/<case>/Assets.xcassets for every actool case, WORK/cases.txt and WORK/ci_jobs.tsv
actool cases:
  u_<form>   all ten mac slots present in the 16-bit form (rgba16, grey16, greya16, rgb16): the unscaled 16-bit entries, the 1024 px slot included.
Core Image jobs (ci_scale_669.swift): identity renders (float) of the 512 px 16-bit sources of c696 s_<form> (256@2x) and of the 1024 px c_grey16 source,
to show how Core Image decodes 16-bit sources above 256 px.
Nothing here touches an Apple binary: vm_718.sh runs actool and the public filter and prints what they write.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_oracle_569 import put, MAC_SLOTS
from make_oracle_683 import mac_set
from make_oracle_696 import src_png

U_FORMS = ("rgba16", "grey16", "greya16", "rgb16")


def main(work):
    os.makedirs(os.path.join(work, "src"), exist_ok=True); names = []; rows = []
    for form in U_FORMS:
        case = f"u_{form}"; slots = {sl: src_png(form, j, sl[0] * sl[1]) for j, sl in enumerate(MAC_SLOTS)}
        cat = os.path.join(work, case, "Assets.xcassets"); put(cat, {}); mac_set(cat, slots); names.append(case)
    for form in U_FORMS:  # the same sources as c696 s_<form> 256@2x (seed 7, 512 px)
        fn = f"src/s_{form}-256-2.png"; open(os.path.join(work, fn), "wb").write(src_png(form, 7, 512))
        rows.append(f"png\t{fn}\t512\thalve\tsw\tf\t1\trgbaf\tci/dec-s_{form}-256-2.rgbaf")
    fn = "src/c_grey16-512-2.png"; open(os.path.join(work, fn), "wb").write(src_png("grey16", 9, 1024))  # as c696 c_grey16
    rows.append(f"png\t{fn}\t1024\thalve\tsw\tf\t1\trgbaf\tci/dec-c_grey16-512-2.rgbaf")
    open(os.path.join(work, "cases.txt"), "w").write("\n".join(names) + "\n")
    open(os.path.join(work, "ci_jobs.tsv"), "w").write("\n".join(rows) + "\n")
    print(work, len(names), "cases", len(rows), "ci jobs")


if __name__ == "__main__": main(sys.argv[1])
