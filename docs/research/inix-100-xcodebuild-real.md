# INIX-100: xcodeproj resolver against real xcodebuild output

Task: 3.INIX-100. Date 2026-10-17. Follows `inix-082-xcodebuild-oracle.md`.

**Verdict: done.** Real `xcodebuild -showBuildSettings -json` output agrees with `ingest.py` on every compared setting: 370 comparisons in 24 cells, 0 differences. One modelling gap is recorded below (`[arch=]`), and macosx is not compared.

## Capture

- Workflow: `.github/workflows/xcodebuild-oracle.yml` (`workflow_dispatch` only, runner scale set `mac-vm-apple`, ephemeral macOS VM Pods; the host label `apple-builder` must not run Xcode). Run 39026567880 on main.
- Tools: Xcode 26.0 (Build version 17A324) on macOS 26.0 (25A354). Xcode 26, not an older release.
- Inputs: `examples/xcodeproj-fixtures/App.xcodeproj`, targets App and Core, Debug and Release, `-sdk` iphoneos, iphonesimulator and macosx, each with no `-arch`, `-arch arm64` and `-arch x86_64`: 36 files, all exit 0. No build, signing or Simulator.
- The runner's artifact service finalised the upload but registered nothing with the GitHub API, so the files are also printed to the job log and were extracted from `gh run view --log`.
- Corpus: `examples/xcodeproj-fixtures/xcodebuild/expected.json`, trimmed to the keys `ingest.py` resolves. `SRCROOT` (absolute checkout path) and `SDKROOT` (replaced by the absolute SDK path because the capture passes `-sdk`) are not stored. No user paths or hostnames remain.
- Offline check: `scripts/xcodeproj-ingest/compare_xcodebuild.py` (CI runs `--self-test`, which also rejects a mutated expectation). `--capture DIR --record` regenerates the corpus from a new capture.
- `SDK_NAME` is compared without its version suffix (`iphonesimulator26.0` against `iphonesimulator`); that is the known INIX-099 gap, not a new one.

## Findings

1. The INIX-082 `-DDEBUG` case is confirmed by xcodebuild: Debug on iphonesimulator gives `-DCOMMON -DBASE -DSIMULATOR -DDEBUG`, on iphoneos `-DCOMMON -DBASE -DDEBUG`. A conditional does not beat a later unconditional.
2. `[arch=]` is not applied by `-showBuildSettings`, even with `-arch x86_64`. `Base.xcconfig` has `EXCLUDED_ARCHS[sdk=iphonesimulator*][arch=x86_64] = x86_64`; xcodebuild reports no `EXCLUDED_ARCHS` in any of the six simulator cells. This matches swift-build, which binds `arch` per task, not in the settings scope. `ingest.py`'s `per_arch` therefore cannot be verified with this command; the corpus records the observed unconditional value. Per-task arch resolution would need a verbose build log, which is out of scope here (no build).
3. macosx is captured (the iOS-only fixture still resolves) but `ingest.py` resolves only iphoneos and iphonesimulator, so macosx cells are not compared.
