# INIX-194: ad hoc verifier, frameworks and the remaining signature slots

Task: 3.INIX-194. Date 2026-10-19. Tool: `scripts/signing/adhoc.py` (extends 3.INIX-167 and the 8.INIX-254 framework skeleton check); real-bundle negatives: `scripts/signing/adhoc_fw_tamper.py` (manifest cell `signing-adhoc-framework-tamper`, toolchain: needs `INIX_RCODESIGN` and `INIX_SIGNING_LABS`).

## Added checks

| Area | Check | Rejection text |
|---|---|---|
| Entitlements, DER Entitlements, RequirementSet | per slice, the SHA-256 of the embedded blob (`rcodesign extract superblob`) equals the CodeDirectory special slot 5, 7 and 2 | `A slice 1: Entitlements blob differs from the CodeDirectory slot digest (entitlements changed after signing)` |
| Slot without blob, blob without slot | a set slot needs its blob; a blob needs a non-zero slot digest | `... slot is set but the signature has no Entitlements blob`, `... blob is not covered by a CodeDirectory slot` |
| SHA-1 CodeDirectory | a primary SHA-1 CodeDirectory, or any alternate CodeDirectory (slots 4096 to 4100), is rejected | `F: SHA-1 CodeDirectory (only SHA-256 is accepted)`, `alternate CodeDirectory (slot 4096) present` |
| Legacy `files` table | each SHA-1 entry (plain digest or `{hash, optional}`) equals the file; a missing non-optional file is rejected | `legacy files (SHA-1) entry changed: ...`, `legacy files entry missing: ...` |
| Symlinked frameworks | already walked by 8.INIX-254 (`Versions/A`, `Current`); now exercised with a really signed framework nested in an app | `a version that Current does not select`, `does not point into Versions/Current` |

The content of the blobs is not judged here (suite.py compares them with the expected entitlements); this check only ties them to the CodeDirectory.

## Results

- Real fixture: an app (`Contents/` layout) embedding `Frameworks/F.framework` (`Versions/A`, `Current`, root symlinks), signed by rcodesign 0.29.0 with an entitlements file. `adhoc.py` accepts it; the macOS-lab universal app of 3.INIX-167 (with DER Entitlements) and the flat 3.INIX-121 iOS bundles are unaffected.
- `adhoc_fw_tamper.py`: 8 copies, each rejected for its own reason: Entitlements blob flipped, DER Entitlements blob flipped, RequirementSet blob flipped, framework re-signed SHA-1, framework re-signed with an extra SHA-1 alternate, wrong legacy `files` SHA-1, extra framework version, retargeted root symlink.
- Self-test (`signing-adhoc-selftest`): 3 slot mismatches, slot without blob, blob without slot, SHA-1 CodeDirectory, alternate CodeDirectory, 2 legacy-table negatives (wrong, missing) plus 3 accepting controls (all slots, correct entry, optional entry absent).

## Not covered

`optional` sealed `files2` entries that are absent are tolerated as before. No Apple `codesign --verify` was run (no macOS host here).
