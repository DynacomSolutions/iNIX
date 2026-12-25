# INIX-220 and INIX-416: sign the project-route iOS app with a real identity and provisioning profile

Tasks: 8.INIX-220, 8.INIX-416. Date 2026-10-22. x86-64 Linux; Apple team Dynacom Solutions Ltd (EXAMPLE001). Owner approval 2026-10-22: certificates and profiles through the App Store Connect API; validation only, never review, release or distribution upload.

## 1. Verdict

**Pass.** The project-route iOS app is signed on Linux by Swift Build's `CodeSign` task, through the codesign stand-in, with the real Apple Distribution certificate and an App Store profile. On the macOS runner Apple's `codesign`, `security cms -D` and `altool --validate-app` all accept the IPA. The existing App Store Connect record "iNIX" (bundle ID `dev.inix.throwaway`) was used; no app record or bundle ID was created for this.

## 2. Identities (key names only, no values)

All are in the secrets store (`DYNACOM_INIX_*`), mode 0600, backed up before every edit. Private keys were generated with openssl; only CSRs went to Apple (`scripts/signing/mint_identity.py`).

| What | Keys |
|---|---|
| Apple Development certificate (expires 2027-10) | `DYNACOM_INIX_APPLE_DEVELOPMENT_KEY_BASE64`, `_CERT_BASE64`, `_P12_BASE64`, `_P12_PASSWORD`, `_CERT_ID` |
| Apple Distribution certificate, CN `Apple Distribution: Dynacom Solutions Ltd (EXAMPLE001)` (expires 2027-10) | `DYNACOM_INIX_APPLE_DISTRIBUTION_KEY_BASE64`, `_CERT_BASE64`, `_P12_BASE64`, `_P12_PASSWORD`, `_CERT_ID` |
| Team ID `EXAMPLE001` | `DYNACOM_INIX_APPLE_TEAM_ID` |
| Existing bundle ID `dev.inix.throwaway` (API resource id) | `DYNACOM_INIX_THROWAWAY_BUNDLE_ID_RES` |
| Profile `Dynacom iNIX Throwaway App Store` (IOS_APP_STORE, Apple Distribution certificate) | `DYNACOM_INIX_THROWAWAY_STORE_PROFILE_BASE64` |

The p12 files use PBE-SHA1-3DES because rcodesign 0.29.0 cannot read openssl 3's default PBES2 p12. Later rows (8.INIX-266, 8.INIX-286, 4.INIX-344, 7.INIX-179) read these keys. An earlier test bundle ID and its profile were deleted by the owner and are not used anywhere.

## 3. What was built

- `scripts/swiftbuild/patches/0012`: Swift Build's console returns an error for any `CODE_SIGN_IDENTITY` but `-`. With `INIX_PROVISIONING_DIR` set it reads `inputs.json` and `profile.mobileprovision` there, checks that `CODE_SIGN_IDENTITY` and `PROVISIONING_PROFILE_SPECIFIER` match, and returns identity hash and name, profile name and UUID, team prefixes and the merged entitlements. Swift Build then plans the profile embedding and `CodeSign` with the certificate SHA-1. It touches one file, so it applies with or without patch 0011.
- `scripts/signing/provisioning_inputs.py` (self-test in `scripts/runner/manifest.json`): decodes the profile, checks certificate, validity and team, writes the two files.
- `scripts/swiftbuild/standins/codesign.py`: the identity may be the SHA-1 of the certificate in `INIX_CODESIGN_P12` (password file `INIX_CODESIGN_P12_PASSWORD_FILE`); other identities still fail. Self-test `test_codesign_p12_identity`.
- `scripts/xcodeproj-ingest/e2e_real.sh` and `scripts/swiftbuild/standins/e2e_real_assert.py`: `examples/xcodeproj-ios-app` to a signed IPA. `BID` (default `dev.inix.throwaway`) and `PROFILE` (default `THROWAWAY_STORE`, the infix of `DYNACOM_INIX_<PROFILE>_PROFILE_BASE64`) are parameters. Build version 1, marketing version 1.0, `TARGETED_DEVICE_FAMILY=1,2`, the AppIcon, and `examples/xcodeproj-ios-app/App/Info-extra.plist` (UIDeviceFamily and the orientations) make the bundle pass App Store validation. Secrets are decoded under `.data/_secrets` (0700) and removed on exit.
- `scripts/signing/vm_codesign_real.sh` and the job `real-identity` of `codesign-verify-inix-220.yml` (split from `codesign-verify.yml` by 13.INIX-637). The IPA is a draft release asset (tag `inix-220-oracle`, deleted after each run), so `contents: write` is on that job only. The three ASC secrets reach the `altool` step through `env` only; the key is written to `~/private_keys` and removed in an `always()` step.

## 4. Linux result

`e2e_real.sh` builds with rc 0 and `e2e_real_assert.py` passes: the `Sign` task is the stand-in with the certificate SHA-1; `embedded.mobileprovision` equals the profile; the seal check passes (13 sealed files); the CMS signature verifies over the CodeDirectory and carries the team certificate; the entitlements equal the profile's; a changed resource and a changed profile are both rejected. Evidence: `docs/research/inix-220-results.json`.

## 5. Apple's verdict (mac-vm-apple, macOS 26.0, Xcode 26.0)

Log: `docs/research/inix-220-mac.log`.

- `codesign --verify --deep --strict --verbose=4`: valid on disk, satisfies its Designated Requirement.
- `codesign -d -vvv`: identifier `dev.inix.throwaway`, authorities Apple Distribution (EXAMPLE001), WWDR, Apple Root CA.
- `codesign -d --entitlements`: `application-identifier` `EXAMPLE001.dev.inix.throwaway`, team identifier, `get-task-allow` false.
- `security cms -D` on the embedded profile: rc 0, no device list; its certificate equals the signature's leaf certificate.
- `altool --validate-app`: "VERIFY SUCCEEDED with no errors". Earlier attempts failed on, in order: no `CFBundleVersion`, no `UIDeviceFamily`, no orientations; each is fixed in the fixture.

## 6. Gaps

1. Development and ad hoc profiles: no registered device, so none exists (accepted by the owner).
2. No timestamp token (`--timestamp=none`, as Swift Build asks). Debug, device only, one application target.
3. `swbuild` ignores `TARGETED_DEVICE_FAMILY` for the synthesised SDK (no `UIDeviceFamily` key), hence `Info-extra.plist`.


## 10.INIX-564: reproduced with the current patch set

The 8.INIX-220 IPA built by `scripts/xcodeproj-ingest/e2e_real.sh` failed its own assert on 2026-10-29 ("CMS signature over the CodeDirectory is invalid"), and Apple's `codesign --verify` said "invalid signature (code or signature have been modified)". Two causes, both fixed.

1. **The codesign stand-in rewrote the CodeDirectory after signing.** `scripts/swiftbuild/standins/codesign.py` runs `cdflags.repage` (16 KiB code pages, 3.INIX-398, 2026-10-22 after the 8.INIX-220 evidence), `cdflags.drop_sha1`, `cdflags.set_flags` and `constraints.patch` after rcodesign. An ad hoc signature has no CMS, so that is harmless there. With an identity (`INIX_CODESIGN_P12`) the CMS signed attributes hold the CodeDirectory hash, so any later byte change invalidates it. Fix: with a p12 the stand-in keeps rcodesign's 4 KiB pages and returns at once; the requests that would still need a patch (constraint data, `restrict` or `linker-signed`, an MH_BUNDLE with entitlements) are refused with a message, never signed wrongly. Documented difference from Apple: identity-signed code is hashed in 4 KiB pages, ad hoc code in 16 KiB pages. Apple's `codesign --verify` accepts both.
2. **The installed `swbuild` had no patch 0012** (it reads the provisioning inputs of a real identity), so `e2e_real.sh` stopped at "unable to supply accurate provisioning inputs". It also lacked 0011, so the app recorded `LC_BUILD_VERSION` sdk 17.0 and altool refused it ("built with the iOS 17.0 SDK"). `build_swbuild.sh` now defaults to `0001 0002 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014`.

Rebuilt with the documented script (`BUILDS=2`, two builds in two work folders): `swbuild` sha256 `3f3475b8...9e21` identical in both, `SWBBuildServiceBundle` `b93ae991...` and the resource sums unchanged. Installed in `toolchains/swift-build-patched/` beside the previous builds. I replaced `swbuild` 15fb0927 (patches 0001 to 0010 and 0013, which INIX-559's inix-032 record names) and rebuilt it from the old patch list; it is stored as `swbuild.prev-15fb0927`.

Gate: `e2e_real.sh` passes all asserts (the CMS verifies over the CodeDirectory, the certificate is the profile's, the seal check passes), the Mach-O records `LC_BUILD_VERSION` sdk 27.0, and the IPA goes to the `real-identity` job of `codesign-verify-inix-220.yml` (validation only, nothing uploaded). Results are in the table at the end of this section.

| Check | Xcode 27 (run 41012117593, Xcode 27.0, macOS 26.5) | Xcode 26 (run 41012121430) |
|---|---|---|
| `codesign --verify --deep --strict` | valid on disk, satisfies its Designated Requirement | same |
| Authority chain | Apple Distribution: Dynacom Solutions Ltd, WWDR CA, Apple Root CA | same |
| signing certificate equals the profile certificate | yes | yes |
| `altool --validate-app` (validation only, nothing uploaded) | VERIFY SUCCEEDED with no errors | VERIFY SUCCEEDED with no errors |
| Linux `e2e_real.sh` asserts | pass (CMS verifies over the CodeDirectory, seal check, entitlements equal the profile, tamper cases rejected) | same IPA |

Limit: `swbuild` now defaults to 0011, so macOS lab cells that run `swbuild` (`macos-lab-run`, `macos-lab-swbuild-sign`) could not be rerun here: they fail at `lipo -create` ("lipo stand-in: only -extract, -info and -archs"), with the previous `swbuild` too, so the cause is on `main` and not in this change (the stand-in `lipo` lacks `-create`, 3.INIX-553 era). The old patch list reproduces the previous binary bit for bit (`084bdf31` for patches 0001 to 0010 and 0013, as the README records), so nothing else about the recipe moved.
