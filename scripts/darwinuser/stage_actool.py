#!/usr/bin/env python3
"""4.INIX-616: put the images of the inix-528 actool probe next to its committed Contents.json files, as texture_probe_mac.sh did on the Mac.

  python3 -I scripts/darwinuser/stage_actool.py IN examples/texture-fixtures docs/research/artifacts/inix-528/oracle-xcode27/probe/actool/half.png

IN is a copy of docs/research/artifacts/inix-528/oracle-xcode27/probe/actool/in. The probe's warnings count the images in each set
("has 2 unassigned children"), so each case gets exactly the images its Mac step copied."""
import os, shutil, sys
D, FX, HALF = sys.argv[1:4]; n = 0
for case in sorted(os.listdir(D)):
    x = os.path.join(D, case, "X.xcassets")
    if case.startswith("y-"): continue                                   # TextureConverter outputs, not committed
    if case.startswith(("m-",)): dirs, ims = [os.path.join(x, "Wall.textureset", "Wall.mipmapset")], ["swatch.png", "odd.png"]   # mkms
    elif case.startswith(("v-", "w-", "x-")): dirs, ims = [os.path.join(x, "Wall.textureset", "Wall.mipmapset")], ["odd.png", HALF]  # mkmc
    else: dirs, ims = [os.path.join(x, d) for d in os.listdir(x) if d.startswith("Wall.")], ["swatch.png", "odd.png"]               # mkset
    for d in dirs:
        assert os.path.isdir(d), d
        for im in ims: shutil.copy(im if os.path.isabs(im) else os.path.join(FX, im), d); n += 1
print(n, "images")
