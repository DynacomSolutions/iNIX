#!/usr/bin/env python3
"""4.INIX-497: file the extracted output of an actool-oracle run (extract_oracle.py) on Xcode 27 under examples/asset-oracle-xcode27 in the layout of examples/asset-oracle.
Usage: collect_497.py SCOPE RUNDIR [OUTDIR]   (SCOPE: slot378 vision310 vision311 radiosity239 tvos240 texture460 texture237 deepmap470 vision440 atlas233 atlas383 payload234 vimage389 symbols122 icon497)
Probe cars the Linux tests read from docs/research/artifacts (inix-239, 440, 445, 470) go to OUTDIR/artifacts/<inix-N>/<name>.car. Python 3.9 standard library only."""
import os, shutil, sys

ART = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "docs", "research", "artifacts")
T471 = {"opx", "opy", "alx", "aly", "phx", "phy", "lut", "lutdata", "mixed"}
def cp(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isdir(src): shutil.copytree(src, dst, dirs_exist_ok=True)
    else: shutil.copy(src, dst)
def keep(d, dst, names=("actool.log", "assetutil.json", "assetutil.err", "exit.txt", "partial.plist", "Assets.car", "dump.json", "car.size")):
    for n in names:
        if os.path.exists(os.path.join(d, n)): cp(os.path.join(d, n), os.path.join(dst, n))
    if os.path.exists(os.path.join(d, "car", "Assets.car")) and not os.path.exists(os.path.join(dst, "Assets.car")): cp(os.path.join(d, "car", "Assets.car"), os.path.join(dst, "car", "Assets.car"))

def main(scope, run, out="examples/asset-oracle-xcode27"):
    for f in ("actool-version.txt", "xcodebuild-version.txt", "sw_vers.txt"):
        if os.path.exists(os.path.join(run, f)) and not os.path.exists(os.path.join(out, f)): cp(os.path.join(run, f), os.path.join(out, f))
    if scope in ("symbols122", "symbols122b"):  # Swift symbol files and logs (no cars)
        for sub in ("str", "sym"):
            if not os.path.isdir(os.path.join(run, sub)): continue
            for d in sorted(os.listdir(os.path.join(run, sub))):
                for f in sorted(os.listdir(os.path.join(run, sub, d))):
                    if f.endswith((".swift", ".h", ".plist")) or f in ("exit.txt", "log.txt", "default-exit.txt"): cp(os.path.join(run, sub, d, f), os.path.join(out, "symbols", sub, d, f))
        if os.path.isdir(os.path.join(run, "versions")): cp(os.path.join(run, "versions"), os.path.join(out, "symbols", "versions"))
        return
    if scope == "vimage389":
        for f in sorted(os.listdir(run)):
            if os.path.isfile(os.path.join(run, f)): cp(os.path.join(run, f), os.path.join(out, "vimage389", f.replace(" ", "-")))
        return
    if scope == "payload234":  # "assetutil PATH" and "coreui PATH" outputs (directories named after the marker)
        for sub in sorted(os.listdir(run)):
            if os.path.isdir(os.path.join(run, sub)) and sub.split(" ")[0] in ("assetutil", "coreui", "texture"): cp(os.path.join(run, sub), os.path.join(out, "payload234", sub.replace(" ", "_")))
        return
    dirs = sorted(d for d in os.listdir(run) if os.path.isdir(os.path.join(run, d)))
    for d in dirs:
        s = os.path.join(run, d)
        if scope == "slot378": keep(s, os.path.join(out, d))
        elif scope == "vision310": keep(s, os.path.join(out, d))                      # v289-*
        elif scope == "vision311": keep(s, os.path.join(out, "v311-" + d))
        elif scope == "radiosity239":
            if os.path.exists(os.path.join(s, "car", "Assets.car")):
                grp = "tvos-p430" if d.startswith("p_") else "tvos-r239"
                if not os.path.isdir(os.path.join(ART, "..", "..", "..", "examples", "asset-oracle", grp, d)): continue  # the probes whose Xcode 26.0 car is committed
                cp(os.path.join(s, "car", "Assets.car"), os.path.join(out, grp, d, "Assets.car")); pass
        elif scope == "tvos240":
            if os.path.exists(os.path.join(s, "car", "Assets.car")): cp(os.path.join(s, "car", "Assets.car"), os.path.join(out, "tvos-valid", d, "Assets.car")); keep(s, os.path.join(out, "tvos-valid", d), ("actool.log", "exit.txt", "partial.plist"))
        elif scope == "texture460":
            if d == "tc": cp(s, os.path.join(out, "t460", "tc")); continue
            base = d.split("--")[0]; dst = os.path.join(out, "t471" if base in T471 else "t460", d)  # flat layout of the Xcode 26.0 oracle: Assets.car beside the logs
            if os.path.exists(os.path.join(s, "car", "Assets.car")): cp(os.path.join(s, "car", "Assets.car"), os.path.join(dst, "Assets.car"))
            keep(s, dst, ("assetutil.json", "exit.txt", "actool.log", "partial.plist"))
        elif scope in ("deepmap470", "vision440", "atlas233", "atlas383", "payload234", "vimage389", "symbols122", "texture237", "icon497"):
            if os.path.exists(os.path.join(s, "car", "Assets.car")):
                if scope == "icon497": keep(s, os.path.join(out, "icon497", d))
                elif scope == "texture237": keep(s, os.path.join(out, "t237", d), ("actool.log", "assetutil.json", "exit.txt"))
                elif scope in ("deepmap470", "vision440"):  # only the probes whose Xcode 26.0 car is committed under docs/research/artifacts
                    for a in ("inix-440", "inix-445", "inix-470"):
                        if os.path.exists(os.path.join(ART, a, d + ".car")): cp(os.path.join(s, "car", "Assets.car"), os.path.join(out, "artifacts", a, d + ".car"))
                else: keep(s, os.path.join(out, scope, d), ("actool.log", "assetutil.json", "exit.txt"))

if __name__ == "__main__": main(*sys.argv[1:4])
