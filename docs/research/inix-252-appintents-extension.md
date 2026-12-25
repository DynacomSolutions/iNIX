# INIX-252: a Linux-linked App Intents extension, discovered by Apple's tools

Result for row 5.INIX-252. Date 2026-10-22. Builds on `scripts/appintents/` (INIX-139, INIX-204) and `examples/system-caps` (INIX-027).

## Finding

The Linux-linked SysCaps app and its Widget App Intents extension each carry their own `Metadata.appintents`, and Apple's tools on the macOS VM runner (Xcode 26.0 build 17A324, macOS 26.0) accept and index them. On seven slices (iOS device and simulator, macOS, watchOS device and simulator, visionOS device and simulator):

| Check on the runner | Result |
| --- | --- |
| Apple's `appintentsmetadataprocessor`, replayed with the Linux executable and the Linux swiftc `.swiftconstvalues` in place of Xcode's | exit 0 on all 14 bundles; its `extract.actionsdata` equals Xcode's own build output (resolvableInputTypes compared as a set) |
| Same output against the stand-in's `Metadata.appintents` in the zip | differs only at the paths in `scripts/appintents/fixtures/ext/known-diffs.json` (below), identical on every slice |
| macOS host: ad hoc signed copy, `lsregister`, then Shortcuts' ToolKit database | after: `uk.co.dynacom.inix.syscaps.OpenNoteIntent`, `ShowNoteIntent`, `NoteEntity`, `ProbeConfigIntent` in `Tools-active` and in the sqlite file, with `Tools` rows for both intents; before: no trace |
| iOS simulator (iPhone 11, iOS 26.0) and visionOS simulator (Apple Vision Pro, visionOS 26.0): `simctl install`, launch Shortcuts | same four names and rows; `pluginkit` lists `uk.co.dynacom.inix.syscaps.widget` inside the installed bundle |
| watchOS simulator (Series 6, watchOS 26.0) | install succeeds and `pluginkit` registers the Widget extension; the watch has no Shortcuts app and no ToolKit database, so no more is claimed |
| Device slices (`iphoneos`, `watchos`, `xros`) | processor replay only; nothing can install them here |

The reading of "discovered" is therefore Apple's tooling twice over: the metadata processor consumes our compiler output and executable and writes what Xcode writes, and the OS's own indexer (linkd and siriactionsd, writing the ToolKit database) lists the intents, entity and enum parameter of both the app and the extension after an install. The verdict rules are `scripts/appintents/discovery.py`, run offline against the committed result.

## What was built

- `scripts/appintents/ext_run.py`: per slice, swiftc and `ld64.lld` build `examples/system-caps/Sources/SysCaps` (the app) and `.../Widget` (a WidgetKit bundle with a `WidgetConfigurationIntent`, linked with `-fapplication-extension` and entry `_NSExtensionMain`); `scripts/bundle/assemble.py` embeds the appex in `PlugIns/`; `scripts/appintents/run.py` (the INIX-139 stand-in) writes `Metadata.appintents` into the app and, with `--src .../Widget --module Widget`, into the appex; `check.py --executable` proves every mangled type name is in the linked Mach-O. Output: `examples/appintents-ext/<slice>.zip` (deterministic packing), `manifest.json` (sha256 of each zip and executable) and `constvalues/<slice>/{SysCaps,Widget}.swiftconstvalues` (host paths replaced by `$SRC`). An independent second run gives identical zips for all seven slices (4.INIX-406: ld64.lld raced on four bytes of the arm64_32 Widget; see `docs/research/inix-406-watch-widget-reproducible.md`).
- `scripts/appintents/mac_oracle.py`, run by `.github/workflows/xcode-bundles-oracle.yml` with `scope=appintents-ext` (an existing workflow, a new scope; `appintents-ext-<slice,...>` limits the slices). `ext_project.py` writes one Xcode project per slice from the same sources, `xcodebuild` builds it unsigned, the processor command line is taken from that build's log and replayed with the Linux inputs, then the registration steps above run. Run: https://github.com/DynacomSolutions/iNIX/actions/runs/39711315392 (all steps succeeded; Xcode 26.0 17A324). Result committed as `docs/research/inix-252-discovery.json`, Xcode's output for our sources as `scripts/appintents/fixtures/ext/xcode-*.actionsdata`. `ingest_result.py` turns a job log into those files.
- `scripts/appintents/ext_selftest.py` (cell `appintents-ext-selftest`, offline, in CI): zip hashes, `check.py` on every bundle, stand-in regenerated from the committed const values equals the zip, differences from Xcode equal `known-diffs.json`, the committed discovery result is judged discovered, and 12 mutants are rejected (extension metadata removed, a mangled name changed in the linked executable, empty extension metadata, ToolKit hit or rows missing, ToolKit not clean before, processor refusing the input, processor differing from Xcode, an unlisted difference from Xcode, check failure, Xcode build missing, extension not registered on watchOS).
- `scripts/appintents/make_evidence_252.py` writes `docs/research/evidence/inix-252-evidence.json` (evidence-v1; the Mac run is a reference-only oracle). The 027 evidence (`scripts/system-caps/run.py --discovery`) now records the `appintents` package cell as pass for iOS, macOS, watchOS and visionOS, and the 7.INIX-038 matrix closes the watchOS and visionOS cells.

## Differences between the stand-in and Xcode 26.0

The stand-in follows the Xcode 27.0 output (INIX-139, INIX-204). On the 26.0 runner the identical four differences appear on every slice, and Apple's processor reproduces them from the same const values, so they are tool-version differences, not stand-in errors:

- `generator.version` is 17A324 (26.0) against 27A266a.
- `queries.NoteQuery.capabilities` is 2 in 26.0 and 66 in 27.0 (`check.py` requires the 66 bits, an Xcode 27 rule; it was not run on the 26.0 output).
- `entities.NoteEntity.entitySyncMetadata` and `typeSpecificMetadata`, and `enums[0].systemProtocolMetadata`, exist only in the 27.0 shape.

Apple's processor on 26.0 accepted const values written by Swift 6.4.1 and the Xcode 27.0 SDK, and the 26.0 indexer accepted the 27.0-shaped `extract.actionsdata`.

## Findings on the way

- WidgetKit needs visionOS 26.0 (`StaticConfiguration`, `Timeline`): the visionOS slices use `arm64-apple-xros26.0`, not 1.0.
- A watchOS simulator installs the app only as stand-alone (`WKWatchOnly`). With `WKRunsIndependentlyOfCompanionApp` alone it asks for `WKCompanionAppBundleIdentifier`, and with both keys it refuses ("Having both defined is not allowed").
- A fresh simulator's ToolKit index appears only after Shortcuts has been launched; visionOS took about 6 minutes. A `simctl` call can hang, so every call in `mac_oracle.py` has a timeout.
- Apple's own Notes app has a `NoteEntity`; ToolKit needles carry the bundle id so that a hit is ours.
- The macOS `pluginkit -m -i` returned "(no matches)" for the Widget extension (the ToolKit database did list it). The macOS verdict does not rely on pluginkit.

## Unverified

- No intent ran. Nothing was executed on a device; the watch and visionOS device slices have only the processor replay.
- Siri and Shortcuts UI were not driven: the evidence is the ToolKit database that Shortcuts reads, not a screenshot of the action list.
- App Shortcuts training (`root.ssu.yaml`, `nlu/`) is INIX-203 and INIX-341; the bundles here carry no SSU resources.
- Signing: the Mac signs an ad hoc copy to install it; the bundles in the zips are unsigned (INIX-179).
- tvOS has no extension in this probe set; its `appintents` package cell stays unverified.

## Reproduce

    systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M -p IOWeight=10 nice -n19 \
      python3 -I scripts/appintents/ext_run.py --downloads DL --work WORK --out-dir examples/appintents-ext      # about 35 minutes
    gh workflow run xcode-bundles-oracle.yml --ref BRANCH -f scope=appintents-ext                                # macOS VM, about 25 minutes
    gh run view RUN_ID --log > run.log && python3 -I scripts/appintents/ingest_result.py run.log RUN_ID --write
    python3 -I scripts/appintents/ext_selftest.py && python3 -I scripts/appintents/discovery.py                   # offline
