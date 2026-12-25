# INIX-223 and INIX-224: the macOS lab run on the swbuild build

Rows 3.INIX-223 and 3.INIX-224. Date 2026-10-18. Result: **done, partial. `scripts/macos-lab/run.py` builds `examples/macos-lab` through `swbuild` (Swift Build 6.4.1, patches 0001 to 0008), the .pkg, .dmg, 028 canary gate and all negatives run on that bundle, and `verify.py` holds every check on it (185 of 185 signed, 0 failures). `rcodesign` 0.29.0 still writes no DER entitlements blob for the `MH_BUNDLE` plug-in (row INIX-292).**

## 1. INIX-223: application-identifier

Swift Build's console (`PlanningOperationDelegate.provisioningTaskInputs`) adds `application-identifier = PRODUCT_BUNDLE_IDENTIFIER` to the entitlements of every ad hoc signature (the `.xcent`). There is no team, so the value is the bare bundle identifier (`lab-helper` for the tool), unlike a profile-backed `TEAMID.bundle-id`. `verify.py` read that key from the signature and failed twice per product: the INIX-039 signing map refuses `application-identifier` without a profile, and the embedded entitlements no longer equalled the committed file.

`verify.adhoc_entitlements(entitlements, identifier)` now drops that one key, and only when its value equals the identifier in the signature's own CodeDirectory. A team-prefixed value, another product's identifier, any other key and an `application-identifier` in the committed file all stay and meet the signing map. `selftest.py` covers the accepted form, a team-prefixed value, another identifier and the helper itself. The expected entitlements of the swbuild assertions (`codesign_assert.py`) still list `application-identifier`, so they pin what Swift Build wrote.

DER blob: `rcodesign sign` has no option for it, and it writes none for an `MH_BUNDLE` with any entitlements (tested with the tool's entitlements on a copy of the plug-in: slots CodeDirectory, RequirementSet, Entitlements, CMS only). Apple's `codesign` writes it. Fixed later by the `codesign` stand-in (3.INIX-292); the plug-in is asserted by `codesign_assert.py` and `plugin_check` is gone (3.INIX-357, `inix-357-der-standin-lab.md`).

## 2. INIX-224: run.py on swbuild

`run.py` now runs `swbuild_sign.py --gate` (build, CodeSign task order, `print-signature-info`, adhoc.py, verify.py, the no-codesign negative) and takes the signed `MacLab.app` from its derived data. The direct `swiftc` and `clang` build, the INIX-022 assembler and `embed.py` are gone from `run.py`; no fallback flag was kept (git history before this row has the route). The source-level negatives still call `swiftc` and `clang` with explicit `-sdk`.

- `swbuild_pif.py`: new target `MacLabGate` (the lab sources plus `canaries.swift`, `canaries.m` with `-Dmain=inix_canary_main` and `compiler_rt_shim.c`, unsigned, `GCC_SYMBOLS_PRIVATE_EXTERN = NO` so the gate sees the canary symbols). `swbuild_sign.py --gate` builds it and cuts one thin Mach-O per architecture with `llvm-lipo`; `gate.py check --floor 27.0` passes on both, and the floor 27.1 negative still fails.
- The nib and `default.metallib` come from the swbuild build (Swift Build compiles `Lab.metal` through the Wine stand-in; `INIX_WINE`, `INIX_METAL_INSTALLER`, `INIX_METAL_CACHE`, `INIX_7Z` or the flags).
- The unsigned layout the plist and layout negatives start from is a copy of the built app without `_CodeSignature` folders. The signing negatives re-sign copies of the swbuild-signed app through the codesign stand-in (a no-runtime copy takes `--options library`; the plug-in keeps its metadata), nested code first.
- `embeddedBinaryValidationUtility` stand-in: with `$INIX_RCODESIGN` set (Swift Build's environment) it now runs `adhoc.py` on the embedded bundle, so a login item changed after signing fails the `ValidateEmbeddedBinary` task as with Apple's tool. Without rcodesign it only checks that `CodeResources` exists. `make_developer_dir.py` installs `signing/adhoc.py` with the stand-ins. Not checked: team identifier agreement (an ad hoc signature has none), certificate chain.
- Two new negatives: `neg-swbuild-no-codesign-standin` and `neg-embedded-validation-tampered`. 29 negative and control tests, all as expected.

## 3. Result of one run

`run.py` with the Xcode 27.0 SDK, swbuild with patches 0001 to 0008 (built from the patched tree, newer than every source file), under `systemd-run` limits: `schema ok`, `ALL OK`, `{"arm64": true, "x86_64": true, "gate": {"arm64": true, "x86_64": true}, "signed": true, "dist": true}`; `assert-unsigned` 161 of 161, `assert-signed` 185 of 185, `swbuild_sign` verify.py 185 of 185 (0 failures). Evidence: `docs/research/evidence/inix-032-evidence.json` (regenerated).

## 4. Not done

- DER entitlements blob for the plug-in: done in INIX-292, proven in the lab by INIX-357.
- Nothing ran on Apple hardware; debug configuration only.

## 3.INIX-225 addendum (2026-10-19)

`run.py` now runs `scripts/signing/adhoc_tamper.py` against the swbuild-signed app and records its 13 cases as negatives `neg-adhoc-<case>` (42 negative and control tests, all as expected). The `adhoc-verifier-macos` gap in `examples/shared-core/coverage.json` is closed.
