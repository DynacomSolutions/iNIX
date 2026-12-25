# 9.INIX-681: Linux `xcodebuild -exportArchive` (export-ipa)

Date 2026-11-05. Stacked on 9.INIX-595 (#743). Tools: rcodesign 0.29.0, openssl, Python 3 standard library and the epic 8 signing code (`scripts/signing/signlib.py`, `sig_dump.py`). No Apple binary was run, opened or changed.

## 1. What the Mac gave

Every export the Mac ran for iNIX refused (`inix-344-xcode-export.md`, run 39919335560; fresh runs 41118844166 on Xcode 26.0 and 41118850969 on Xcode 27.0). No Xcode-exported IPA exists to compare bytes against, and the owner decision in INIX-344 keeps keys, certificates and profiles off the Mac runner. The fresh captures are committed in `examples/export-681/` (README there).

| ExportOptions | Xcode 26.0 and 27.0, rc 70 | Xcode 27 adds the hint line |
|---|---|---|
| `app-store-connect`, manual, no `teamID` | `error: exportArchive No Team Found in Archive` | `Use the Signing & Capabilities editor to assign a team to the targets and build a new archive.` |
| same plus `teamID EXAMPLE001` | `error: exportArchive No signing certificate "iOS Distribution" found` | `No "iOS Distribution" signing certificate matching team ID "EXAMPLE001" with a private key was found.` |
| `teamID`, `signingStyle automatic` | `error: exportArchive No profiles for 'dev.inix.throwaway' were found` | `Xcode couldn't find any iOS App Store provisioning profiles matching 'dev.inix.throwaway'. Automatic signing is disabled and unable to generate a profile. To enable automatic signing, pass -allowProvisioningUpdates to xcodebuild.` |

Each is followed by a blank line and `** EXPORT FAILED **`. The only other output is xcodebuild's timestamped `IDEDistributionLogging` line, which the comparer drops.

## 2. The Linux replacement

`scripts/bundle/export_archive.py` takes xcodebuild's own flags (`-exportArchive -archivePath A -exportPath D -exportOptionsPlist P`). iNIX adds flags for what Xcode reads from the Keychain and `~/Library/MobileDevice`: `--identity P12=PASSWORD_FILE` (repeatable), `--profiles DIR`, `--apple-root PEM`, `--wwdr DIR`, `--rcodesign BIN` (default `$INIX_RCODESIGN`), `--xcode 26.0|27.0` (sets whether hint lines are printed) and `--now`.

The checks run in the order the Mac showed:

1. The team: `teamID`, or the archive's `ApplicationProperties.Team`.
2. Manual signing: the certificate (`signingCertificate`, or the method default such as `iOS Distribution`, matched by class across the iPhone, iOS and Apple names and by team, with a private key and in date), then the profiles.
3. Automatic signing: the profiles for each bundle (kind by method, platform, team, app ID, expiry), then a certificate the profile includes.

It then:

1. copies the app into `Payload/`;
2. embeds each bundle's profile;
3. signs deepest first with rcodesign, one bundle per call, `--team-name`, and with entitlements;
4. packs with `assemble.make_ipa`, adding `SwiftSupport/` when present;
5. writes `ExportOptions.plist` (resolved, the way Xcode writes it), `DistributionSummary.plist` and `Packaging.log`.

The signed entitlements are the archived ones plus `application-identifier`, `com.apple.developer.team-identifier`, `get-task-allow` and `beta-reports-active`, each checked against the profile (`signlib.check_entitlements`). Success prints `Exported NAME to: PATH` and `** EXPORT SUCCEEDED **`. A refusal prints the Mac's form above and exits 70.

Refusals iNIX adds, each worded the way Xcode words similar errors. None was seen on the Mac, so their wording is not oracle-checked:

- `"X.appex" requires a provisioning profile.` (manual signing, a bundle missing from `provisioningProfiles`)
- ~~`No profile for team 'T' matching 'N' found`~~: replaced in 9.INIX-702 by Xcode's own wording, `No "iOS App Store" profiles for team 'T' matching 'N' are installed.` (Mac oracle, `docs/research/inix-702-export-refusals.md`)
- `Provisioning profile "N" doesn't include signing certificate "CN".`
- an unknown method or `signingStyle`
- `-allowProvisioningUpdates`: needs Apple's servers
- no rcodesign
- code signing failed

Method aliases are mapped as Xcode maps them: `app-store` to `app-store-connect`, `ad-hoc` to `release-testing`, `development` to `debugging`.

## 3. Checks

- `export681.py refusals` (offline cell `bundle-export681-refusals`): rebuilds each archive from `examples/export-681/` (the archived app plus an `Info.plist` that round-trips to the captured `plutil -p`), runs the three captured ExportOptions and compares output and exit code with the transcripts for 26.0 and 27.0. 0 failed.
- `export681.py selftest` (toolchain cell `bundle-export681-selftest`, `ci: xcode-inputs`, needs `INIX_RCODESIGN`), with `fake_apple` (team TESTTEAM01, throwaway CA). It covers:
  - manual and automatic exports of the Xcode 27 archive;
  - a Linux-assembled archive with a widget appex;
  - for each IPA: `bundle/check.py check_ipa` (22 checks), CodeDirectory identifier and team, entitlements, the embedded profile verified against the root, and `rcodesign verify` of every executable;
  - the negative cases above.
  
  0 failed locally.
- `export681.py real`: local only, never in CI. It uses the Dynacom DISTRIBUTION identity and the `dev.inix.throwaway` App Store profile from `~/.secrets`, and Apple's roots and WWDR G3. Automatic and manual exports both succeed. Every check above passes. The signing certificate chains to Apple Root CA through `AppleWWDRCAG3.cer`. Both styles give the same IPA (sha256 `d372adb018f7dda4a87910cb875cd020cfa4945d5ef92490a2247bc1968e607c`, certificate SHA-1 `49217F22F74E2811BB93C7600C6E56F4084AC603`). The IPA was not uploaded and was not committed. Use of the Apple team stays within validation only.

## 4. Gaps

`Packaging.log` states each gap when it applies:

- No byte comparison with an Xcode-exported IPA: none exists (section 1).
- `Symbols/` is not produced when `uploadSymbols` is on and the archive has dSYMs. Apple's `symbols` tool has no Linux build.
- `stripSwiftSymbols` is not applied.
- App thinning variants are not produced.
- `-allowProvisioningUpdates` (fetching or creating profiles) is refused. Profiles come from `--profiles`. Creating them is the App Store Connect API work in `scripts/signing`, not export.
- App Store Connect validation of the IPA (what Xcode's Organizer "Validate" does) is not run here.

## 5. Mac lane removed

`.github/workflows/xcode-bundles-oracle.yml` held only the `export-ipa` and `export-ipa27` jobs after INIX-595, so the file is deleted. Its `RETAINED` entry in `scripts/ci/no_mac_runners.py` goes with it, leaving 13 files. `scripts/bundle/vm_export_344.sh`, run only by those jobs, is deleted; the captures name the runs it came from.
