# Xcode-built bundles: committed Apple side

The bundles of `.github/workflows/xcode-bundles-oracle.yml` (scope `bundles`: the INIX-123 and INIX-247 matrix of iOS, tvOS, watchOS and visionOS probe apps, Debug and Release, device and simulator), committed by 9.INIX-585. `scripts/bundle/xcode_fixture.py check` runs `check.py` on each app and then the `oracle.py roundtrip`, with no Mac (runner cell `bundle-xcode-oracle`).

- `bundles-xcode26.tar.xz`: run 41099878091, job "build and manifest", Xcode 26.0 (17A324), 24 bundles. Run 41118818434 (9.INIX-585 part 2, the same Xcode) packs to a byte-identical file.
- `bundles-xcode27.tar.xz`: run 40850686583, job "build and manifest (Xcode 27)", Xcode 27.0 (27A266a), 24 bundles. Run 41118823151 (9.INIX-585 part 2, Xcode 27.0 27A266a in its `xcodebuild -version`) packs to a byte-identical file.

Made with `xcode_fixture.py pack JOB.log OUT.tar.xz` from the full job log (`gh api repos/DynacomSolutions/iNIX/actions/jobs/ID/logs`). The tar is deterministic: sorted, mtime 0, owner 0.
