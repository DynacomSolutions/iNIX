# CoreUI oracle logs

The assetutil and CoreUI sections of `actool-oracle.yml` job logs, committed by 9.INIX-585 so that `compare_coreui_234.py`, `compare_coreui_237.py`, `compare_coreui_239.py` and `compare_coreui_240.py` run with no Mac (runner cells `assets-coreui*`). They were made with `scripts/assets/coreui_fixture.py RUN.log OUT.log.gz [PATH_REGEX]`, which keeps only the marker sections and writes gzip with mtime 0.

All six were captured by 4.INIX-650 on branch `inix-650`, over the cars renewed in the same change, on Xcode 26.0 (17A324, `mac-vm-apple`) and Xcode 27.0 (27A266a, `[apple-builder, apple-xcode27]`).

- `payload234-xcode26.log.gz`: run 41453745383, scope payload234 ("assetutil and CoreUI over cars written on Linux"), Xcode 26.0.
- `payload234-xcode27.log.gz`: run 41453751673, the same job on Xcode 27.0. `docs/research/artifacts/inix-589/coreui27-hashes.json` is made from it (`carread.py hashes`).
- `radiosity239-xcode26.log.gz`: run 41453758204, "tvOS radiosity probe catalogues", Xcode 26.0. The regex `inix-239/|out/r_(half|hgrad|s180_100|two)/` keeps the four pairs that `compare_coreui_239.py` reads. The file is byte-identical to the one of the old cars (run 41099933796, sha256 8e20e57a…): CoreUI reads the same pixels from the renewed cars.
- `radiosity239-xcode27.log.gz`: run 41453765308, the same job on Xcode 27.0. Under the same filter it is byte-identical to the Xcode 26 file. Cell `assets-coreui239-xcode27`.
- `tvos240-xcode26.log.gz`, `tvos240-xcode27.log.gz`: runs 41453772055 and 41453779669, scope tvos240, the CoreUI host sections of the 6 Linux cars and the 38 actool cars (28 valid catalogues and 10 `t240_B_*` small Top Shelf probes). Read by `compare_coreui_240.py` (cell `assets-coreui240`). The two files are equal. The simulator half of those runs (tvOS 26.0 23J352 and 27.0 24J360) loaded all 44 cars with exit 0; it is not kept here.

The cars that CoreUI read are the committed ones in `docs/research/artifacts/inix-{234,237,238,239,240,311}`. `scripts/assets/make_coreui_cars.py check` writes all 24 again (23 cars and `inix-237/visionos-lab-textures.json`) and requires them byte-equal (cell `assets-coreui-cars-check`), so a change to a car writer fails CI until the cars are renewed and these captures are made again.

**Renewed by 7.INIX-664** (branch `inix-664`), after the tvOS writer changed (KEYFORMAT dimension1 only when used, radiosity row bytes rounded up to 32) and the 10 tvOS cars in `inix-{234,239,240}` were written again. Runs: payload234 41581426888 (Xcode 26.0) and 41581431366 (Xcode 27.0, `coreui27-hashes.json` remade from it), radiosity239 41581435676 and 41581441424, tvos240 41581447759 and 41581452360, all successful. The radiosity239 and tvos240 files came out byte-identical to the ones above, so CoreUI reads the same pixels from the renewed cars; only the two payload234 files changed.
