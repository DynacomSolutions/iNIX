# 9.INIX-702: Xcode's refusal for a named profile that is not installed

Date 2026-11-06. Follows 9.INIX-681 (`docs/research/inix-681-linux-export-archive.md`). Mac runs 42104218344 (Xcode 26.0, `mac-vm-apple`) and 42104224305 (Xcode 27.0, `[apple-builder, apple-xcode27]`), both from 9.INIX-700's oracle branch `inix-700-oracle`. Captures in `examples/export-702/` (README there). Black-box only: xcodebuild's inputs, output and exit code were recorded; no Apple binary was opened or changed.

## 1. What ran

9.INIX-700 tried to get an exported IPA without a real identity on the runner (owner decision in 4.INIX-344). The job made a throwaway CA, distribution and development identities for team `TESTTEAM01` and five profiles signed by that CA, and installed them in a temporary keychain and in `~/Library/Developer/Xcode/UserData/Provisioning Profiles`. Neither half was usable:

- Trusting the throwaway root failed: `security add-trusted-cert` (admin domain under `sudo -n`, and user domain) gave `SecTrustSettingsSetTrustSettings: The authorization was denied since no user interaction was possible.` `security find-identity -v -p codesigning` showed 0 valid identities.
- Xcode loaded none of the profiles: `DVTProvisioningProfileManager: Failed to load profile "…" (… "Failed to load profile." … NSLocalizedRecoverySuggestion=Profile is missing the required UUID property.)`, although `security cms -D` decodes each one and the plist has `UUID`.

The archive signed with the throwaway identity failed at build time (`No profile for team 'TESTTEAM01' matching 'iNIX700 AppStore Throwaway' found: Xcode couldn't find any provisioning profiles matching 'TESTTEAM01/iNIX700 AppStore Throwaway'. …`). Three unsigned archives succeeded and had `Team` set to `TESTTEAM01`. Eight exports of them followed, and all were refused with rc 70. Getting a real IPA stays with 9.INIX-700 (owner decision).

## 2. The refusals

| ExportOptions (team TESTTEAM01, `teamID` set) | Xcode 26.0 and 27.0 |
|---|---|
| `app-store-connect`, manual, named App Store profile (also with `uploadSymbols` / `stripSwiftSymbols` off, and on the no-strip archive) | `error: exportArchive No "iOS App Store" profiles for team 'TESTTEAM01' matching 'iNIX700 AppStore Throwaway' are installed.` |
| `release-testing`, manual, named Ad Hoc profile, `thinning <thin-for-all-variants>` | `… No "iOS Ad Hoc" profiles for team 'TESTTEAM01' matching 'iNIX700 AdHoc Throwaway' are installed.` |
| `debugging`, manual, `Apple Development`, named development profile | `… No "iOS App Development" profiles for team 'TESTTEAM01' matching 'iNIX700 Dev Throwaway' are installed.` |
| `app-store-connect`, manual, app and widget appex each with a named profile | one error per bundle: Xcode 26.0 printed the appex (`iNIX700 AppStore ExtHost Widget`) first, Xcode 27.0 the app first |
| `app-store-connect`, automatic | `No profiles for 'dev.inix.throwaway' were found`, as in 681 |

Xcode 27.0 follows each error with `  Install a profile (by dragging and dropping it onto Xcode's dock item) or specify a different profile in your Export Options property list.`, and each error (with its hint) is followed by a blank line before `** EXPORT FAILED **`. Xcode 26.0 prints no hint line.

What the runs show about order: the Mac held no valid identity, yet it named the profile. So when `provisioningProfiles` names a profile, the profile lookup comes before the certificate check. In 681 case 2 no profile was named, and the certificate refusal came first.

## 3. Linux change

`scripts/bundle/export_archive.py`, manual signing: every bundle's named profile is looked up by name or UUID, team, kind (by method) and platform. Each one not found gives `not_installed` (origin ORACLE). All of them are raised together, in deepest-first order for `--xcode 26.0` and reversed for 27.0. The certificate check and the remaining checks (bundle with no named profile, app ID, expiry, certificate in profile) follow, still with iNIX wording. This replaces iNIX's own `No profile for team 'T' matching 'N' found`. The Xcode 26 and 27 bundle orders are fitted from one run each with two bundles.

## 4. Checks

- `export702.py refusals` (offline cell `bundle-export702-refusals`): unpacks the captured archives and runs the eight captured ExportOptions per Xcode with no identity or profile, as the Mac effectively had. Output and rc must equal the transcripts line for line. 51 checks, 0 failed.
- `export681.py refusals`: 0 failed. `export681.py selftest` (rcodesign 0.29.0): 0 failed, with its "manual profile name unknown" case now expecting the oracle wording.
