# INIX-602: the INIX-573 launch gaps

Row 11.INIX-602, 2026-10-31. Follow-up of 11.INIX-573 (PR #594), on which this branch is based. All nine scaffolds were rebuilt on x86-64 Linux from this branch, each with an ad hoc copy and a copy signed with the Dynacom Apple Development identity (`scripts/signing/with_identity.py`). The launch set (`scripts/signing/pack_identity.py`, 18 cases) went to the Mac oracle through the draft release `inix-602-oracle`, which was deleted after the runs. The Mac pools are a temporary oracle. They show what Apple's tools and runtime do, and every fix below lives in the Linux build or the Linux tool path. All runs used simulators, not devices.

Mac runs: `codesign-verify-inix-602.yml`.
- Run 41131350679 (ref 305e6bcf). Both jobs ran on macOS 26.5 VMs: Xcode 26.0 (17A324, job 124322797693) and Xcode 27.0 (27A266a, job 124322797890). The Xcode 26 job ran before the keychain probe fix (section 3). The Xcode 27 job ran after the release assets were replaced, so it ran the fixed keychain probe.
- Run 41145865603 (ref f89bf855): both Xcodes on the final artefacts, the same results (section "Run 2"). The draft release `inix-602-oracle` was deleted afterwards.

Tables and records (logs and signature dumps left out): `docs/research/artifacts/inix-602/run1-xcode{26,27}` and `run2-xcode{26,27}` (`-table.txt`, `.json`).

## Before and after

Before: the INIX-573 table (run 41098822407). After: run 41131350679.

| Scaffold | Platform | Xcode 26 before | Xcode 26 after | Xcode 27 before | Xcode 27 after |
|---|---|---|---|---|---|
| ios_lab | iOS sim | not launched: needs iOS 27.0 | refused as expected: MinimumOSVersion 27.0 is above the 26.0 runtime | launched | launched |
| ios_lab | iOS device build | refused as expected | refused as expected | refused as expected | refused as expected |
| ios_extensions | iOS sim | not launched: needs iOS 27.0 | refused as expected: MinimumOSVersion 27.0 is above the 26.0 runtime | not launched: "Unable to Install IOSExt" | **launched** (all six extensions pass `codesign --verify`) |
| ios_extensions | iOS device build | refused as expected | refused as expected | refused as expected | refused as expected |
| watch_companion | iOS sim | launched | launched | launched | launched |
| watch_companion | watchOS sim | launched | launched | launched | launched |
| ui_probes | iOS sim | launched | launched | launched | launched |
| persist_net (filemanager probe) | iOS sim | not launched: SBMainWorkspace denied | **ran to completion**: launch accepted, spawn exit 0, no crash report | not launched: FBSOpenApplicationServiceErrorDomain 3 | **ran to completion** |
| persist_net (keychain probe, new row) | iOS sim | — | **ran to completion**: `SecItemAdd 0` (run 2; run 1 had the old artefact, which printed "signed without keychain-access-groups") | — | **ran to completion**: `SecItemAdd 0`, item read back (3 bytes) |
| media_hw_probes | iOS sim | launched, not alive after 3 s | **ran to completion** | launched, not alive after 3 s | **ran to completion** |
| tvos_lab | tvOS sim | not launched: needs tvOS 27.0 | refused as expected: MinimumOSVersion 27.0 is above the 26.0 runtime | launched | launched |
| tvos_lab | tvOS device build | refused as expected | refused as expected | refused as expected | refused as expected |
| macos_lab | macOS run | SIGABRT: built for macOS 27.0, DiskImageKit missing | **launched**: running after 5 s | same as Xcode 26 | **launched** |
| ui_probes | macOS run | launched | launched | launched | launched |
| persist_net (filemanager probe) | macOS run | exited -9 (SIGKILL) | **ran to completion**: exit 0 after 3.6 s, no crash report | same as Xcode 26 | **ran to completion**: exit 0 after 0.9 s |
| persist_net (keychain probe, new row) | macOS run | — | SIGKILL: AMFI -413 "No matching profile found" | — | same: open, see gap 1 |
| media_hw_probes | macOS run | exited 0 at once | **ran to completion**: exit 0 after 3.4 s, no crash report | same as Xcode 26 | **ran to completion** |
| visionos_lab | visionOS | refused: no simulator launches an app (10.INIX-396) | same | same | same |

`codesign --verify --deep --strict` gave `overall rc=0` on both Xcodes for all 99 identity-signed archives.

## 1. macos_lab: deployment target 26.0

Cause: the app was built with `MACOSX_DEPLOYMENT_TARGET` 27.0. The Mac pools run macOS 26.5, so dyld refuses the app: "built for macOS 27.0 which is newer than running OS". DiskImageKit, which is new in macOS 27, was linked strongly. Apple's behaviour was correct, so the fault was the target choice.

Fix: the lab's default deployment target is now 26.0. The SDK stays at 27.0, as Xcode 27 builds for an older macOS. Changed files: `scripts/macos-lab/run.py`, `swbuild_pif.py`, `swbuild_sign.py` and `embed.py`. The nested bundles now follow the app's minimum OS. Below 27.0, `swbuild_pif.py` already weak-links DiskImageKit (8.INIX-297), and `MacOS27.swift` stays behind `@available(macOS 27.0, *)`. The Linux build gives `LC_BUILD_VERSION` minos 26.0 and sdk 27.0, with `LC_LOAD_WEAK_DYLIB .../DiskImageKit`. `run.py` ended ALL OK. `INIX_DEPLOYMENT_TARGET=27.0` still builds the 27.0 variant.

## 2. ios_extensions on Xcode 27: CFBundleDisplayName

Cause: the error text from the simulator's installd, which the INIX-573 table cut off, reads: "`Share.appex` with ID uk.co.dynacom.inix.iosext.share does not have a CFBundleDisplayName key with a non-zero length string value in its Info.plist". "Please try again later" is only the user-facing wrapper of that refusal. The iOS 27 installd enforces the key on extensions. The Xcode 26 run never reached this check, because the app needs iOS 27.0.

Fix:
- `examples/ios-extensions/config/info.json` gives each extension a `CFBundleDisplayName`.
- `scripts/ios-ext/verify.py` requires a non-empty `CFBundleDisplayName` on every extension.
- The harness has a new negative, `neg-no-display-name`, and the self-test rejects a missing or empty key.

Once the app installed, the second Xcode rule applied as well (section 3): the host and the extensions carry app-group entitlements. They are now linked into the executables, and the signatures carry none. Result: installed and launched on the iOS 27.0 simulator.

## 3. persist_net

**iOS simulator.** `simctl spawn` showed the cause: `LaunchdSimError 163 "Security policy issue"`. In the INIX-573 run, persist_net was the only launch whose signature carried entitlements (application groups and keychain-access-groups); every app without them launched. 8.INIX-424 found the same rule: the simulator does not spawn an executable whose code signature carries entitlements, whoever signed it. Xcode links a simulator target's entitlements into the executable as `__TEXT,__entitlements` (the plist, `<target>-Simulated.xcent`) and `__TEXT,__ents_der` (DER), and signs without them.

Fix in the Linux path:
- `scripts/signing/siments.py` (new, with self-test and runner cell) writes the two files, gives the linker flags (`-sectcreate`), detects a simulator executable that links them, reads the section back, and expands `$(AppIdentifierPrefix)` and `$(TeamIdentifierPrefix)`.
- `scripts/persist-net/run.py` and `scripts/ios-ext/run.py` link the sections into simulator executables.
- `scripts/signing/stage.py` (`ents_for`) and the ios-ext signing loop sign such an executable without `--entitlements`. Device code is unchanged.
- `scripts/ios-ext/verify.py` reads a simulator build's app groups from the section when the signature has none, so `neg-signed-group-mismatch` still fails a wrongly signed extension.

**$(AppIdentifierPrefix).** The identity-signed entitlements carried the literal string `$(AppIdentifierPrefix)uk.co.dynacom.inix.persistnet`. Xcode replaces it with the team ID and a dot.
- `scripts/signing/identity.py` now passes `INIX_SIGN_TEAM` (from `DYNACOM_INIX_APPLE_TEAM_ID`).
- `stage.identity_sign` expands the prefix in the signature entitlements.
- `siments.expand` expands it in the linked simulator entitlements.
- The keychain probe hardcoded the access group `TEAMID0000.…`, so it got `errSecMissingEntitlement` and printed "signed without keychain-access-groups" although it exited 0. That is what the Xcode 26 job of run 1 shows for the old artefact. The probe now reads its prefix from the Info.plist key `AppIdentifierPrefix` (Apple's documented pattern), which the harness sets to the signing team. On the iOS 27 simulator the fixed probe printed `SecItemAdd 0` and read the item back.
- `launch_identity.py` now fails a probe that prints the missing-entitlement line, even when it exits 0.

**macOS (exit -9, no stderr).** The AMFI log of the INIX-573 run gives the cause: taskgated-helper "Disallowing uk.co.dynacom.inix.persistnet because no eligible provisioning profiles found", amfid `-413 "No matching profile found"`, "AMFI: bailing out because of restricted entitlements", then SIGKILL at exec. This happens before the process runs, which is why it writes no stderr. The restricted entitlement is `keychain-access-groups`. Every probe carried it, including the filemanager probe that was launched, which never touches the keychain.

Fix: `scripts/persist-net/common.py` gives each probe only the entitlements its sources need (the `check.requirements` rules), plus the App Sandbox on macOS, as Xcode signs a target with only its own capabilities. The filemanager probe on macOS now carries `app-sandbox`, `application-groups` and `files.user-selected.read-write`. It ran to completion on both Xcodes (exit 0, wrote into `~/Library/Group Containers/group.uk.co.dynacom.inix.persistnet/`).

`stage.identity_sign` now warns when a macOS bundle carries entitlements that need a provisioning profile (`keychain-access-groups`, `com.apple.application-identifier`, `com.apple.developer.*`) without `Contents/embedded.provisionprofile`. Xcode refuses to sign such a target without a profile.

**Gap 1 (open): the macOS keychain probe.** On macOS, `keychain-access-groups` is valid only with a provisioning profile that grants it, so the keychain probe is still killed (new row). Two things block the profile:
- The App Store Connect API refuses every request with `403 FORBIDDEN_ERROR.PLA_NOT_ACCEPTED`, which also blocks reading the existing profiles. The Account Holder must accept the updated Program License Agreement in the developer account. This is the only owner action.
- `uk.co.dynacom.inix.persistnet` is not a registered bundle ID. A Developer ID profile (`MAC_APP_DIRECT`, no device list) needs one, and new bundle IDs are outside the approved scope. The approved route would be a `dev.inix.throwaway.*` child ID or `dev.inix.throwaway` itself, signed with the Developer ID certificate.

The runtime part (AMFI and taskgated profile checks on Linux, with no Mac) goes to **INIX-596** (the Darwin arm64 user space on Linux).

## 4. media_hw_probes: finishing as designed

The probe is a command-line style `@main` that draws into an 8x8 `CGContext` and returns (`examples/media-hw-probes/probes/coregraphics/main.swift`). It has no run loop and no UI, so an exit 0 at once is its contract, not a crash. Evidence:
- macOS: exit 0 after 3.4 s (Xcode 26) and 0.6 s (Xcode 27), no crash report.
- iOS simulator: `simctl launch` accepted (pid printed), a second run under `simctl spawn` exited 0, and no crash report was written in `~/Library/Logs/DiagnosticReports`.

The SpringBoard "Scene update failed" lines are the scene of a process that has already returned.

Launch table: the probe apps (persist_net, media_hw_probes) now have the expectation `run` in `pack_identity.py`. `launch_identity.py` judges them by what they promise:
- iOS: install, `simctl launch --console-pty` accepted and returned, `simctl spawn` exit 0, no crash report, no missing-entitlement line.
- macOS: exit 0 within 60 s, no crash report.

A crash report or a non-zero exit fails the case. All of this is in the self-tests.

## 5. Xcode 26 and the 27.0 targets: decision

Decision: ios_lab, ios_extensions and tvos_lab keep deployment 27.0.

- These scaffolds exist to prove the 27.0 floor (5.INIX-518: "deployment floor 27.0"; the 028 canary gate at 27.1; the `deployment-above-host` and `wrong-minos` negatives).
- Their 27.0 runtimes exist on the Xcode 27 pool, where they launch.
- On the Xcode 26 pool (runtimes 26.0), installd refuses them with "Requires a Newer Version". That is Apple's correct answer, so the launch table now expects it. A launch case whose MinimumOSVersion is above the simulator runtime is recorded as "refused as expected".
- A 26.0 build of each already exists through `INIX_DEPLOYMENT_TARGET=26.0`, used by the 10.INIX-259 runtime cells. It needs no change here.

macOS is different (section 1). No pool has a macOS 27 runtime, because the host OS is the runtime. So the lab's default moved to 26.0 rather than leaving it without any launch.

## Run 2

Run 41145865603 (ref f89bf855, final artefacts, with the missing-entitlement rule):
- Xcode 26.0 job 124370704312: the same table as run 1. Every row matches, and the persist_net keychain probe on the iOS 26.0 simulator now ran to completion with `SecItemAdd 0`. The macOS keychain probe is still SIGKILL (gap 1). `overall rc=0`. Table: `artifacts/inix-602/run2-xcode26-table.txt`.
- Xcode 27.0 job 124370704630: the same table as run 1 Xcode 27, `SecItemAdd 0` from the keychain probe, the macOS keychain probe SIGKILL (gap 1), `overall rc=0`. Table: `artifacts/inix-602/run2-xcode27-table.txt`.

## Linux checks run

- Harness runs, all ending `ALL OK` with every negative passing: persist-net, media-hw, ios-ext (74 negatives), macos-lab, ios-lab, tvos-lab, ui-probes, watch-companion (with the patched `ld64.lld` from `scripts/lld-arm64e/provision.sh`) and visionos-lab.
- Self-tests: `siments.py`, `identity.py`, `pack_identity.py`, `launch_identity.py`, `scripts/ios-ext/selftest.py`, `scripts/persist-net/selftest.py`, `scripts/media-hw/selftest.py`, `scripts/macos-lab/selftest.py` (44 assertions) and `swbuild_sign.py --self-test`.

## Open gaps and hand-offs

1. macOS keychain probe: needs a provisioning profile (see section 3). Signing part: owner PLA acceptance, then a Developer ID profile under `dev.inix.throwaway`. Runtime part: INIX-596.
2. visionOS: still no simulator that launches an app (10.INIX-396). Runtime part: INIX-597 (the simulator runtime on Linux).
3. Every "launched" and "ran to completion" row here is still Mac evidence. Running these apps without a Mac is INIX-596 (macOS apps and probes) and INIX-597 (the iOS, tvOS and watchOS simulator rows).
4. The evidence records in `docs/research/evidence/` (inix-024, 030, 032) were not regenerated. The harness changes alter their outputs (per-probe entitlements, linked simulator entitlements, display names, macOS minos 26.0). Regenerating them and the capability-matrix digests is a follow-up row.

## 11.INIX-615: evidence regenerated

The evidence records `inix-024`, `inix-030` and `inix-032` were rebuilt from a clean tree on Linux at revision 85f6c95e (inix-602 plus main), with the harness changes above. All three ended ALL OK, with no failing negative (29, 74 and 42 negatives). None of these records needs Mac output: runtime stays `unverified` and `apple_build_execution` stays false. The launch evidence remains in the INIX-602 runs 41131350679 and 41145865603, so no new Mac run was needed.

- `inix-024`: per-probe entitlements, and simulator entitlements linked into the executable.
- `inix-030`: extension display names, the `neg-no-display-name` negative, and linked simulator entitlements.
- `inix-032`: deployment target 26.0 with SDK 27.0.

Related updates:
- `examples/shared-core/coverage.json`: the `macos_lab` triples now name `macos26.0`.
- `matrix.py generate` changed one digest (`inix-024`). `inix-030` and `inix-032` are not matrix inputs.
- `matrix.py check`: "capability matrix matches evidence".
- `readiness.py report`: 31 green and 6 red, the same as before (the 6 red cells are platform resources).
