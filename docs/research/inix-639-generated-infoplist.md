# INIX-639: the fixture App generates its Info.plist

Task: 3.INIX-639, follow-up of 3.INIX-561 and 4.INIX-575 (which noted that the fixture App had neither an Info.plist nor
`GENERATE_INFOPLIST_FILE`). Date 2026-11-03. Swift Build source: 495f7280.

## Result

The fixture App (`examples/xcodeproj-fixtures/App.xcodeproj`) now sets `GENERATE_INFOPLIST_FILE = YES` in Debug and Release. On Xcode
26.0 (17A324) and Xcode 27.0 (27A266a), for iphonesimulator and iphoneos, Debug and Release:

- every setting the project names that ingest resolves matches `-showBuildSettings`, and of the built-in settings 0 differ and 0 are
  missing. The rest are host inputs or refused with a reason (table below);
- the Info.plist that `inix build` (`build_project.py`, unsigned) writes on Linux equals Xcode's in all 8 cells per Xcode, key for key
  (21 keys on the simulator, 22 on device). The only key allowed to differ is `BuildMachineOSBuild`, which only Xcode writes;
- the bundle paths of the built `App.app` equal Xcode's.

Nothing is refused for this case.

Mac oracle runs (workflow `xcodebuild-oracle`, ref `inix-639`):
- **41491864739**, suite `plist639`: `-showBuildSettings` and an unsigned `-target App -arch arm64` build per cell, with the Info.plist,
  bundle paths, diagnostics and the `ProcessInfoPlistFile` command (`scripts/xcodeproj-ingest/oracle639.sh`). It has one Xcode 26 job
  and one Xcode 27 job, and every build exited 0.
- **41491872667** and **41491881993**, suite `settings`, runners `xcode26` and `xcode27`: the whole fixture capture. It re-records
  `examples/xcodeproj-fixtures/xcodebuild/expected.json` (the only change is 12 cells gaining `GENERATE_INFOPLIST_FILE = YES`) and records the new
  `expected-xcode27.json`. `compare_xcodebuild.py --self-test` now checks both: 382 comparisons in 24 cells, 0 differences each.

The SWBMacro oracle corpus (`examples/xcodeproj-fixtures/oracle/expected.json`) was re-recorded with macro-oracle built from 495f7280:
3340 comparisons, 0 differences. The only change is 16 `GENERATE_INFOPLIST_FILE` entries.

## Evidence and checks

`docs/research/evidence/inix-639/`:
- `oracle-xcode{26,27}.json`: per cell exit status, diagnostics, bundle paths, Info.plist and the Info.plist settings
  (`plist639.py record`);
- `linux-xcode{26,27}.json`: the Linux builds' Info.plist, bundle paths and Xcode lane (`plist639.py linux`);
- `settings-xcode{26,27}.json`: every `-showBuildSettings` setting against `ingest.py --builtins App` (`plist639.py settings`). It uses
  the committed SDK and platform data of `examples/xcodeproj-corpus/sdkdata/<lane>` and `--sdk-version iphoneos=N.0 iphonesimulator=N.0`.

`plist639.py --self-test` (manifest cell `xcodeproj-plist639-selftest`) runs offline. It compares ingest's resolved Info.plist settings
with the oracle's and the Linux Info.plist and paths with Xcode's (`bundle_compare`). It refuses a Linux build from another Xcode lane
and fails on any setting the recorded settings result shows as differing or missing. Four mutants must be rejected: a changed plist
key, an extra path, a wrong lane, and `GENERATE_INFOPLIST_FILE = NO`.

| Refused (reason in `builtins_compare.REFUSED`) | Xcode 26 sim / device | Xcode 27 sim / device |
|---|---|---|
| per-variant tool files (`LINK_FILE_LIST_normal_*`, `LM_AUX_CONST_METADATA_LIST_PATH_normal_*`, `SWIFT_RESPONSE_FILE_PATH_normal_*`) | 6 / 3 | 6 / 3 |
| `PACKAGE_TYPE`: Xcode's closed build system | 1 / 1 | 1 / 1 |
| Xcode 27 build service newer than 495f7280 | - | 8 / 10 |

## Settings the Linux build adds, and why

The Linux evidence builds use the following three settings (`build_project.py --setting`). Each one stands for something xcodebuild
does in this oracle and Swift Build does not do on Linux.

1. `CODE_SIGNING_ALLOWED=NO`: the oracle build is unsigned. `build_project.py` then reports stage `sign` failed, with "no
   _CodeSignature/CodeResources". That is its ad hoc signature check on an unsigned product, not a build failure. The Info.plist
   and paths are recorded before that check.
2. `PBXCP_STRIP_UNSIGNED_BINARIES=NO`. **Gap**: when Core.framework is embedded, PbxCp strips "unsigned" binaries, and its default is
   `$(COPY_PHASE_STRIP)`, which is YES. Off Darwin `pbxcp_path_is_code_signed` always returns false, and Swift Build finds `strip` on
   PATH. On Linux that is GNU `/usr/bin/strip`, which rejects the Mach-O flags (`-D -S -no_atom_info`: "invalid option -- 'n'"), so the
   build fails. On the Mac a linker-signed binary also counts as unsigned and Xcode's strip runs. A Mach-O strip in the Linux
   toolchain is needed before this can be left at its default. It does not change the Info.plist. **Resolved by 3.INIX-655** (`docs/research/inix-655-macho-strip.md`): the developer directory now ships a
   Mach-O `strip` stand-in that matches Xcode's byte for byte. The fixture builds at the default setting, and the Linux JSON here is unchanged.
3. `SKIP_EMBEDDED_FRAMEWORKS_VALIDATION=YES`. Core.framework has no Info.plist, on the Mac as well. ValidateProduct's
   `validateFrameworks` fails the build with "Framework .../Core.framework did not contain an Info.plist", but only when the build has
   an active run destination (`ValidateProductTaskAction.swift`). xcodebuild `-target App -sdk ...` without `-destination` has none,
   and its builds exit 0. `build_project.py` always passes one (`params.json` `activeRunDestination`). The setting is Swift Build's own
   opt-out (`-no-validate-embedded-frameworks`) and gives the oracle's behaviour. An Xcode build of this fixture with a destination
   would most likely fail the same way. Giving Core `GENERATE_INFOPLIST_FILE` is the fix for the fixture, but that is outside this row,
   which names the App target only. 3.INIX-656 did it and dropped the setting (`docs/research/inix-656-core-infoplist.md`).

## Xcode 26 and Xcode 27 differences in the generated Info.plist

These are the `DT*` version keys, plus `UILaunchScreen`. Xcode 26.0 nests the generated `UILaunchScreen` dictionary inside itself
(`{"UILaunchScreen": {"UILaunchScreen": {}}}`), and Xcode 27.0 writes `{}`. `to_pif.py` already reproduces this per lane, and the
Linux builds match both.
