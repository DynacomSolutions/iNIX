# INIX-203: App Shortcuts training output (root.ssu.yaml and nlu) for Metadata.appintents

Result for row 5.INIX-203. Date 2026-10-19. Builds on `scripts/appintents/` (INIX-139, INIX-204).

## Finding

`scripts/appintents/appintentsmeta.py` already carried the training step (`write_training`: `root.ssu.yaml`, `nlu/nlu.lzfse`, `nlu/<md5>.version`); it needs the two resource lists of Xcode's `SiriSSUKitModel.framework`
(`prefix/<locale>.yaml`, `standardAppShortcutNegatives/<locale>.yaml`), which the Xcode 27 extract lacks. This row found them, enabled the step and compared the output with Xcode's.

- Where the resources are: `Xcode.app/Contents/Frameworks/SiriSSUKitModel.framework/Versions/A/Resources`, 21 prefix and 23 negatives locales, 192 KB in all. The Cirrus extract keeps only platform SDKs, so nothing under `Contents/Frameworks` was extracted.
  Rather than extract the 140 GB image (disk I/O rule), the oracle run below printed the two directories from the macOS VM's Xcode 26.0 to the job log. Xcode 27's copy is not read (INIX-340).
- Oracle: workflow `.github/workflows/appshortcuts-ssu-oracle.yml` (`workflow_dispatch`, runner `mac-vm-apple`) builds `scripts/appintents/fixtures/ssu/src/Probe.swift` (3 App Shortcuts: application name only, an entity phrase, an enum phrase; display name "SSU Probe", region `en`)
  as an unsigned iOS app (device and Simulator) with Xcode 26.0 (17A324), and prints `Metadata.appintents`, the LZFSE-decoded NLU archive and the resources between markers. Run 39164700330, success.
  `appintentsnltrainingprocessor` ran for both destinations; its two outputs are identical.
- Result: from the Swift 6.4.1 const values and the English resources, the stand-in writes `root.ssu.yaml` (1605 bytes), `nlu/969fc23464379b65d16a4f11daa7bf73.version` (the MD5 name equals Xcode's) and `nlu/nlu.lzfse` (2387 bytes) byte-identical to Xcode's.
  The decoded FlatBuffer (8032 bytes) is also identical. The one input not derivable is the archive's timestamp (Xcode stores the build time, 1792356345 here); the stand-in takes `--timestamp`, `SOURCE_DATE_EPOCH` or the current time.
- Wiring: `scripts/appintents/run.py --ssu-resources DIR [--app-name NAME]` trains App Shortcuts for iOS targets (`iphoneos`, `iphonesimulator`), as Xcode does; without the option the step is skipped as before.
- Offline cell `appintents-selftest` requires an error when resources are missing and no training output for non-iOS targets; the byte-exact comparison needs `INIX_SSU_RESOURCES` (below).

## Xcode content is not redistributed

The SiriSSUKitModel resources and the NLU archive (which embeds their text) are Apple's and are not in the repository. `fixtures/ssu` holds only our own probe source, its Swift 6.4.1 const values and Xcode's `root.ssu.yaml` and `.version` golden (no Apple text; `root.ssu.yaml` only refers to the resources).
The resources come from Xcode at test time: `INIX_SSU_RESOURCES=<SiriSSUKitModel Resources dir> python3 -I scripts/appintents/selftest.py` runs the byte-exact check, and without it the check skips with a message.
The oracle workflow's last step runs `scripts/appintents/ssu_compare.py` and that selftest against the runner's own Xcode, including `nlu.lzfse` (the first run, before this change, found it byte-identical), once the workflow is on main.

## Unverified

- Xcode 26.0 is the only oracle: the runner has no Xcode 27. Xcode 26.0 writes `version.json` as `{"version", "toolsVersion"}` plus a trailing newline and a different `extract.actionsdata` shape than Xcode 27.0 (the stand-in follows 27.0); training output is independent of both (INIX-340).
- Only `en` is compared; other locales are INIX-341 (`docs/research/inix-341-appshortcuts-locales.md`, which also corrects the NLU text spacing for resource lists with double spaces).
- Not compared: several parameters in one phrase, optional parameters, entity and enum synonyms beyond display names, negative phrases and alternate phrase sets (INIX-342).
- Nothing was run on a device, and Siri or Shortcuts discovery of the output is untried (INIX-252).

## Variable order (found by the post-merge oracle runs)

Xcode writes the `ssu/parameter` variables (here `NoteEntity`, `NoteKind`) in Swift hash order, which differs between builds: in run 39180238413 the device build gave `NoteKind, NoteEntity` and the Simulator build `NoteEntity, NoteKind`.
The order changes `root.ssu.yaml`, the model hash (`969fc...` against `fafeec...`, the `.version` name) and the NLU archive's data-version string (offset 7996 of the decoded archive), nothing else. The stand-in emits first-use order by default;
`--ssu-variable-order` pins an observed one, and `ssu_compare.py` takes it from Xcode's own `root.ssu.yaml`. The selftest reproduces both `.version` names offline with placeholder resource lists (the names depend only on which files exist).
Hash order is not predictable here, so a build without a recorded order may differ from Xcode in this one respect.
