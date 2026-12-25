#!/usr/bin/env python3
"""14.INIX-809: the entry lists of the trimmed simulator runtime (simroot-cache.sh pack) for a root in the .simruntime layout.

python3 -I simroot_pack_lists.py ROOT OUTDIR REAL    ROOT has RuntimeRoot as a symlink to REAL (Runtime.simruntime/Contents/Resources/RuntimeRoot).
simroot_trim.py is run unchanged, with its layer prefixes moved from RuntimeRoot/ to REAL/, so every entry lands in the layer it has in a plain
root. The three wrapper folders and the RuntimeRoot symlink are then left out of the lists. The names stay REAL/...: pack gives tar
--transform=s,^REAL,RuntimeRoot, so the members are RuntimeRoot/... (RuntimeRoot a folder, never a symlink), the same as from a plain root.
"""
import importlib.util, os, sys


def main(root, out, real):
    spec = importlib.util.spec_from_file_location("simroot_trim", os.path.join(os.path.dirname(os.path.abspath(__file__)), "simroot_trim.py"))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    m.LAYERS = [(n, [(real + p[len("RuntimeRoot"):]) if p.startswith("RuntimeRoot") else p for p in ps]) for n, ps in m.LAYERS]
    m.main(root, out)
    parts = real.split("/")
    skip = {"RuntimeRoot"} | {"/".join(parts[:i]) for i in range(1, len(parts))}
    for f in sorted(os.listdir(out)):
        if f.startswith("layer-") and f.endswith(".list"):
            p = os.path.join(out, f)
            names = [x for x in open(p, "rb").read().split(b"\0") if x and x.decode("utf-8", "surrogateescape") not in skip]
            open(p, "wb").write(b"".join(x + b"\0" for x in names))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    main(*sys.argv[1:])
