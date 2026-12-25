# xcodeproj corpus: committed Apple side

Apple's side of the corpus settings comparison (3.INIX-520, 4.INIX-538, 4.INIX-550, INIX-561), committed by 9.INIX-585 so that `scripts/xcodeproj-ingest/ci_corpus.py` runs in CI with no Mac.

- `pins.json`: the 13 projects and the commit of each.
- `oracle-xcode26.tar.xz`: the 3206 `xcodebuild -showBuildSettings -json` captures (`.json` and `.err` per project, scheme or target, configuration and destination) of run 41035330242 (4.INIX-575: ReactiveSwift with its submodules; it replaced run 40879092557), `xcodebuild-oracle.yml` suite `corpus`, Xcode 26.0 (17A324) on `mac-vm-apple`. All 13 corpus jobs succeeded.
- `oracle-xcode27.tar.xz`: the same for run 41035334691 (it replaced run 40879111237), Xcode 27.0 (27A266a) on `[apple-builder, apple-xcode27]`. All 13 corpus jobs succeeded.
- `sdkdata/<26|27>/<Platform>.platform/`: what `ingest.py` reads of an Xcode. That is the platform `Info.plist` and the SDK's `SDKSettings.json`, read from the public Cirrus images with `scripts/sdk/xcode_files.py` (no Apple login, no disk reassembly). `usr/lib/libobjc.tbd` is an empty marker. swift-build sets `LINK_OBJC_RUNTIME` from whether that file exists in the SDK (`swb_builtins.py`, `sdk_layers`). All 9 non-DriverKit SDKs of both Cirrus images have it. DriverKit has no marker: no compared target uses DriverKit.

The archives were packed with `tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner` and `xz -9e`, from the output of `corpus_fetch.py RUN_ID DIR`.
