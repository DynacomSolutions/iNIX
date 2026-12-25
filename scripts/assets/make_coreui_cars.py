#!/usr/bin/env python3
"""9.INIX-585: every Linux-written car that the CoreUI checks of actool-oracle.yml load, made in one place.

  python3 -I scripts/assets/make_coreui_cars.py write OUTDIR [SET...]  # OUTDIR/inix-<N>/<name>.car (and inix-237/visionos-lab-textures.json)
  python3 -I scripts/assets/make_coreui_cars.py check [SET...]         # write to a temporary directory and require byte equality with docs/research/artifacts

SET is one of inix-234 inix-237 inix-238 inix-311 inix-239 inix-240; none means all six. 13.INIX-905: CI runs the six sets as four cells (one `check` each) so that no cell runs long.

The cars are inputs of committed Apple captures (examples/coreui-oracle): CoreUI on the Mac loaded exactly these bytes. When a writer changes, `check` fails,
and the cars and the CoreUI captures must be renewed together (scopes payload234, radiosity239 and tvos240 of actool-oracle.yml), or the captures check old writers.
Sets: inix-234 (make_payload_cars_234.py), inix-237 (make_payload_cars_237.py), inix-238 and inix-311 (make_oracle_311.py --grey-car / --payload-car),
inix-239 (tvcar.py over make_oracle_239.py catalogues r_half, r_hgrad, r_s180_100, r_two) and inix-240 (tvcar.py over make_oracle_240.py catalogues),
both tvOS sets compiled as the workflow compiles them with actool: minimum deployment target 17.0, app icon Brand. Writing is deterministic.
"""
import filecmp, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE))
ART = os.path.join(REPO, "docs", "research", "artifacts")
SETS = {"inix-239": ("make_oracle_239.py", ["r_half", "r_hgrad", "r_s180_100", "r_two"]),
        "inix-240": ("make_oracle_240.py", ["valid", "t240_I_grey", "t240_L_mixed", "t240_L_two_trans", "t240_S_both", "t240_S_gmix"])}


ALL = ("inix-234", "inix-237", "inix-238", "inix-311", "inix-239", "inix-240")


def py(*a): subprocess.run([sys.executable, "-I", *a], check=True, stdout=subprocess.DEVNULL)


def write(out, sets=ALL):
    for d in sets: os.makedirs(os.path.join(out, d), exist_ok=True)
    if "inix-234" in sets: py(os.path.join(HERE, "make_payload_cars_234.py"), os.path.join(out, "inix-234"))
    if "inix-237" in sets: py(os.path.join(HERE, "make_payload_cars_237.py"), os.path.join(out, "inix-237"))
    if "inix-238" in sets: py(os.path.join(HERE, "make_oracle_311.py"), "--grey-car", os.path.join(out, "inix-238"))
    if "inix-311" in sets: py(os.path.join(HERE, "make_oracle_311.py"), "--payload-car", os.path.join(out, "inix-311"))
    for d, (gen, names) in SETS.items():
        if d not in sets: continue
        work = tempfile.mkdtemp(); os.makedirs(os.path.join(out, d), exist_ok=True)
        try:
            py(os.path.join(HERE, gen), work, *names)
            for n in names:
                c = os.path.join(work, "car-" + n)
                py(os.path.join(HERE, "tvcar.py"), os.path.join(work, n + ".xcassets"), "--compile", c, "--minimum-deployment-target", "17.0", "--app-icon", "Brand")
                shutil.copyfile(os.path.join(c, "Assets.car"), os.path.join(out, d, n + ".car"))
        finally: shutil.rmtree(work)


def check(sets=ALL):
    t = tempfile.mkdtemp()
    try:
        write(t, sets); bad = []; n = 0
        for d in sorted(os.listdir(t)):
            for f in sorted(os.listdir(os.path.join(t, d))):
                n += 1; ref = os.path.join(ART, d, f)
                if not os.path.isfile(ref) or not filecmp.cmp(os.path.join(t, d, f), ref, shallow=False): bad.append(f"{d}/{f}")
        print(f"CoreUI input cars: {n - len(bad)} of {n} byte-equal to docs/research/artifacts" + (": differ " + ", ".join(bad) if bad else ""))
        if bad: print("A writer changed: renew the cars with `write docs/research/artifacts` and the CoreUI captures (examples/coreui-oracle) together.")
        return 1 if bad else 0
    finally: shutil.rmtree(t)


if __name__ == "__main__":
    a = sys.argv[1:]
    sets = tuple(a[2:] if a[:1] == ["write"] else a[1:])
    if a[:1] not in (["write"], ["check"]) or len(a) < (2 if a[0] == "write" else 1) or not set(sets) <= set(ALL) or len(set(sets)) != len(sets): sys.exit(__doc__)
    if a[0] == "write": write(a[1], sets or ALL)
    else: sys.exit(check(sets or ALL))
