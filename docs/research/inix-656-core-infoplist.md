# INIX-656: the fixture Core.framework generates its Info.plist

Task: 3.INIX-656, follow-up of 3.INIX-639 (#660). Date 2026-11-03. Swift Build source: 495f7280.

## Result

The fixture's Core target (`examples/xcodeproj-fixtures/App.xcodeproj`, the framework App embeds) now sets `GENERATE_INFOPLIST_FILE = YES`
in Debug and Release. Before it Core.framework had no Info.plist, on the Mac as well, and Swift Build's product validation
(`ValidateProductTaskAction.validateFrameworks`) failed any build with a run destination with "Framework .../Core.framework did not contain an
Info.plist". `build_project.py` always passes a run destination, so the 3.INIX-639 Linux builds passed `SKIP_EMBEDDED_FRAMEWORKS_VALIDATION=YES`.

Now, on Xcode 26.0 (17A324) and Xcode 27.0 (27A266a), for iphonesimulator and iphoneos, Debug and Release:

- the Linux builds (`build_project.py`) run without `SKIP_EMBEDDED_FRAMEWORKS_VALIDATION`. The Validate task of App.app runs and passes in
  all 8 cells; the build gets to the `sign` stage, as in 3.INIX-639 (see "Settings the Linux build still adds");
- Core.framework's generated Info.plist and bundle paths equal Xcode's, key for key (19 keys on the simulator, 20 on device; only
  `BuildMachineOSBuild` may differ), and the copy embedded in `App.app/Frameworks` equals the built framework's, on both sides;
- App.app's Info.plist and bundle paths still equal Xcode's (the embedded framework now has its Info.plist in both);
- every setting of Core and App that ingest resolves matches `-showBuildSettings`; of the built-in settings 0 differ and 0 are missing.
  The refusals are 3.INIX-639's, unchanged (Core: 4 on device and 7 on the simulator with Xcode 26, 14 and 15 with Xcode 27).

On the Mac, `xcodebuild -scheme App -destination generic/platform=iOS` and `generic/platform=iOS Simulator` (Debug, unsigned) exit 0
with a Validate task for App.app; no framework validation error.

Nothing is refused for this case.

Mac oracle runs (workflow `xcodebuild-oracle`, ref `inix-656`, commit 53f1b819):
- **41517016143**, suite `plist639` (`oracle639.sh`, which now also captures Core's `-showBuildSettings`, the built and embedded
  Core.framework Info.plist, Core's files and `ProcessInfoPlistFile` line, and one `-scheme App -destination` build per SDK). Jobs
  125523047710 (Xcode 26) and 125523047084 (Xcode 27); every build exited 0.
- **41517022752** and **41517030126**, suite `settings`, runners `xcode26` and `xcode27`: re-record
  `examples/xcodeproj-fixtures/xcodebuild/expected.json` and `expected-xcode27.json`. The only change is 12 Core cells per file gaining
  `GENERATE_INFOPLIST_FILE = YES`. `compare_xcodebuild.py --self-test`: 394 comparisons in 24 cells, 0 differences each.

The SWBMacro oracle corpus (`examples/xcodeproj-fixtures/oracle/expected.json`) was re-recorded with macro-oracle built from 495f7280:
3356 comparisons, 0 differences. The only change is 16 Core `GENERATE_INFOPLIST_FILE` entries.

## Evidence and checks

`docs/research/evidence/inix-656/` (same schemas as `inix-639/`, each cell with a `core` part):
- `oracle-xcode{26,27}.json`: `plist639.py record`, plus `destination` (the `-scheme -destination` builds' exit status and diagnostics);
- `linux-xcode{26,27}.json`: `plist639.py linux`, with Core.framework's paths and Info.plist, the embedded copy's Info.plist, and the
  `--setting` list of the builds (`settings`), which no longer has `SKIP_EMBEDDED_FRAMEWORKS_VALIDATION`;
- `settings-xcode{26,27}.json`: `plist639.py settings` against `ingest.py --builtins App --builtins Core` with the committed SDK and platform
  data of `examples/xcodeproj-corpus/sdkdata/<lane>`; Core cells are `Core:SDK-CONFIG`.

`plist639.py --self-test` (manifest cell `xcodeproj-plist639-selftest`) now checks both evidence folders. For `inix-656` it also
requires Core's settings and Info.plist to match, the embedded copy to equal the framework's, and no `SKIP_EMBEDDED_FRAMEWORKS_VALIDATION` in
the Linux settings. Eight mutants must be rejected: 639's four, plus a changed Core Info.plist key, Core with `GENERATE_INFOPLIST_FILE = NO`, a
Linux embedded copy without Info.plist, and the validation skip.

## Settings the Linux build still adds

1. `CODE_SIGNING_ALLOWED=NO`: the oracle build is unsigned, as in 3.INIX-639. `build_project.py` reports stage `sign` failed ("no
   _CodeSignature/CodeResources"), its ad hoc signature check on an unsigned product; the build itself, Validate included, succeeded.
2. `PBXCP_STRIP_UNSIGNED_BINARIES=NO`: the Mach-O strip gap, 3.INIX-655.

`SKIP_EMBEDDED_FRAMEWORKS_VALIDATION` is gone.

The same 8 builds signed ad hoc (only `PBXCP_STRIP_UNSIGNED_BINARIES=NO`, no `CODE_SIGNING_ALLOWED=NO`) end with status `built`: the
embedded Core.framework carries `_CodeSignature/CodeResources` (3.INIX-555 could not sign it without an Info.plist), and Core's Info.plist is
the same as in the unsigned builds. These are local runs (not committed evidence), since the oracle is unsigned.
