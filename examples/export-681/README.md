Mac oracle captures for 9.INIX-681 (Linux `xcodebuild -exportArchive`). Every `xcodebuild -exportArchive` the Mac ever ran for iNIX refused, so these are refusal transcripts, not exported IPAs.

- `xcode-26.0-*`: run 41118844166, `mac-vm-apple`, Xcode 26.0 (17A324). `xcode-27.0-*`: run 41118850969, `[apple-builder, apple-xcode27]`, Xcode 27.0 (27A266a). Both ran `scripts/bundle/vm_export_344.sh EXAMPLE001`, now deleted along with `.github/workflows/xcode-bundles-oracle.yml`. The script is in git history before INIX-681.
- `*-Throwaway.app.tgz`: the unsigned archived `Throwaway.app` (executable, `Info.plist`, `PkgInfo`) that Xcode put in `Products/Applications/` of the archive.
- `*-archive-Info.txt`: `plutil -p` of the archive's top-level `Info.plist` (`Team` and `SigningIdentity` empty).
- `*-refusals.txt`: the three ExportOptions variants, the exact xcodebuild output and the exit code, taken from the job logs between the `BEGIN export-N` and `END export-N` markers.

Checked by `python3 -I scripts/bundle/export681.py refusals` (cell `bundle-export681-refusals`).
