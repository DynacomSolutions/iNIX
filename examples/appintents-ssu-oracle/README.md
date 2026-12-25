# App Shortcuts training: committed Apple side

Xcode's App Shortcuts training of the SSUProbe app (`.github/workflows/appshortcuts-ssu-oracle.yml`, job "build and print", iOS), committed by 9.INIX-585. `scripts/appintents/ssu_fixture.py check RESOURCES` runs `selftest.py` with `INIX_SSU_RESOURCES` and then `ssu_compare.py` on each fixture, with no Mac (runner cell `appintents-ssu-oracle`). In CI, RESOURCES is the SiriSSUKitModel `Resources` directory read from the public Cirrus image by `scripts/sdk/lazy_xcode.py extract` (`xcode-27-cirrus/ssu-resources`).

- `xcode26/SSUProbe.app`: run 41118720960, Xcode 26.0 (17A324) (9.INIX-585 part 2; it replaces run 39205290169). The two runs order the parameter variables differently, as Xcode orders them by Swift hash on each run; `ssu_compare.py` takes that order from Xcode's `root.ssu.yaml`, and the Linux training is byte-identical to both.
- `xcode27/SSUProbe.app`: run 41118725885, Xcode 27.0 (27A266a) (9.INIX-585 part 2; it replaces run 40811914739).

Each holds `Info.plist` (the string and boolean keys of the `plutil -p` print), `Metadata.appintents/root.ssu.yaml`, `nlu/<md5>.version`, `nlu/nlu.lzfse`, and `nlu/nlu.lzfse.raw`. The last is Xcode's archive as `compression_tool` decoded it on the Mac. `ssu_compare.py` takes the archive timestamp from the `.raw` file and compares the compressed bytes, so Linux needs no LZFSE decoder. Made with `ssu_fixture.py JOB.log OUT_APP_DIR`.
