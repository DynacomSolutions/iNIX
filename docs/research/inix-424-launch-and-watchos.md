# INIX-424: why the Linux-signed pair would not launch, WatchConnectivity traffic, and the watchOS-only IPA

Row 8.INIX-424 (follow-up of 8.INIX-286, 8.INIX-266, 8.INIX-179), also 7.INIX-178 for the traffic. Date 2026-10-22. Linux builds and signs; the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0) runs iPhone 17 Pro (iOS 26.0) and Apple Watch Series 11 46mm (watchOS 26.0) simulators, paired. Simulators, not devices. Only `dev.inix.throwaway` and its existing children were used; no ID, profile or app record was created; nothing was uploaded.

## 1. Verdict

**Launch: fixed, and it was not an rcodesign bug.** The simulator refuses to spawn a binary whose code signature carries entitlements (`LaunchdSimError` 162 "Codesigning issue"), whoever signs it: Apple's own `codesign -s - --entitlements` fails the same way as rcodesign. The 8.INIX-179 builds were signed with entitlements (the real identity with `application-identifier`, ad hoc with `get-task-allow`, and one pass that kept the entitlements of an earlier signature). Signed without entitlements, by rcodesign directly and by the `codesign` stand-in, the iPhone app and the watch app both launch, for the companion and the independent watch app. Xcode does the same for simulators: it links the entitlements into the executable (`__TEXT,__entitlements`, `__ents_der`, see inix-022-bundle-layouts.md) and does not sign them.

**WatchConnectivity (7.INIX-178): partly shown.** With both apps launched and reachable, `sendMessage` and `updateApplicationContext` are delivered in both directions (6 of 6 each way); `transferUserInfo` and `transferFile` are sent but did not arrive within the 50 s window.

**watchOS-only IPA: no validation path without an upload.** See section 4.

## 2. The bisect (launch of the iPhone app, iPhone 17 Pro simulator)

| Signer | Entitlements in the signature | Result |
|---|---|---|
| rcodesign, Apple Distribution identity | `application-identifier`, team identifier | refused 162 |
| rcodesign, ad hoc | kept from an earlier signature | refused 162 |
| rcodesign, ad hoc | `get-task-allow` | refused 162 |
| Apple `codesign -s -` on the VM | `get-task-allow` | refused 162 |
| Apple `codesign -s -` on the VM | none | launches |
| rcodesign, ad hoc | none | launches (iPhone and watch app) |
| `scripts/swiftbuild/standins/codesign.py`, ad hoc | none | launches (iPhone and watch app; companion and independent) |

The control, the 8.INIX-041 simulator IPA, launched on the same phone in every run. `scripts/signing/sig_dump.py` dumps a signature field by field (header, `LC_CODE_SIGNATURE` offset, size, alignment and end of file, `__LINKEDIT`, every blob, CodeDirectory version, flags, hash type, page size, special slots, execSeg, entitlements and DER entitlements). The rcodesign signature with `get-task-allow` differs from Apple's signature with the same entitlement only in the CodeDirectory page size (4 KiB against 16 KiB, so 89 against 23 code slots), the resources slot digest, the entitlements blob (231 against 232 bytes) and the signature size; Apple's refuses to launch too, so none of these is the cause. Page size, special slots, requirements, the DER blob, `LC_CODE_SIGNATURE` size and alignment and the linker-signed flag were all compared (`inix-424-results.json`).

**SHA-1 primary CodeDirectory (the 8.INIX-266 finding): not the cause.** Every simulator signature here has one CodeDirectory, hash type 2 (SHA-256), no alternate; launching and refused ones alike. rcodesign 0.29.0 writes a SHA-1 primary only on device watchOS executables.

Not tested: a real Apple Distribution signature without entitlements on a simulator binary (the chain is real, the profile is ignored by the simulator).

## 3. What changed in the repository

- `scripts/swiftbuild/standins/codesign.py` warns when `--entitlements` is given for a binary whose `LC_BUILD_VERSION` platform is a simulator (iOS 7, tvOS 8, watchOS 9, visionOS 12): such a binary will not launch. It still signs (a Swift Build target that needs a signed entitlement for a simulator build should link it instead). Self-test `test_codesign_simulator_entitlements_warning`.
- `scripts/nested-store/build.py`: simulator variants `pair-standin`, `pair-standin-independent` (through the stand-in), `pair-adhoc-noents`, `pair-real-noents`; the ad hoc pair no longer signs `get-task-allow`.
- `examples/watch-companion`: the delegate callbacks and the sends log with `NSLog` and the tag `INIX-WC`, and the launch argument `-inix-autosend` sends over every channel six times, so two simulators show traffic without a tap. `scripts/install/sim_pair.py` launches both apps with it, waits 50 s and reads the `INIX-WC` lines of each simulator's log, retries a simulator boot once and deletes simulators a cancelled run left behind.

## 4. A validation path for the standalone watchOS-only IPA

Tried on the runner (`inix-424-mac.log`):

- `altool --validate-app -t watchos` and `-t ios`, with and without `WKWatchOnly`: "Cannot determine the platform; please specify --platform". Its help lists `-t, --platform {macos | ios | appletvos | visionos}`; ContentDelivery has an `embeddedWatchOSInfoPlist` (a watch app inside an iOS app) but no standalone watchOS platform.
- `iTMSTransporter`: Xcode 26.0 ships a shim that says "iTMSTransporter is now part of Transporter. Please install Transporter from the Mac App Store". Transporter needs a Mac App Store install, which needs an Apple login on the VM; not done.
- App Store Connect API: its only route to a build is `buildUploads`, which is an upload. Not tried.

So nothing validates the standalone form without an upload. The legacy form (iPhone placeholder with `LSApplicationLaunchProhibited`, `ITSWatchOnlyContainer` and a `WKWatchOnly` watch app) validates (8.INIX-266). Next step, if the owner allows an upload that stops at processing: the 8.INIX-273 upload flow with the standalone IPA.

## 5. Gaps

1. `transferUserInfo` and `transferFile` are not delivered between the simulators. The phone side logged `WCErrorDomain 7006 "Watch app is not installed."` once: the watch app was installed on the watch simulator directly, not through the companion install, and `simctl install` of the iPhone app does not push its `Watch/` app to the paired watch (45 s). Whether queued transfers arrive with a companion-installed watch app is open.
2. Real-identity signature without entitlements on a simulator binary: not run.
3. Standalone watchOS-only IPA: unvalidated (section 4).

## 10.INIX-576: why "Install the pair" never finished, and the two verdicts that no longer fail

**Pair install: a time budget, not a hang.** Runs 40955790379, 40955795352, 41002397035 and 41002409433 (Xcode 27 and 26, 11 pair IPAs) were cancelled by the 75-minute job limit while still making progress: every `simctl` call returned and every step is in the log. A case whose watch app never arrives from the iPhone install runs the whole ladder of `companion_install` (wait 90 s, launch the phone app 60 s, reboot the watch 90 s, reboot both 90 s, plus the boots) and takes about 7 minutes; 11 cases and then the same number of fresh-pair cases need well over 75 minutes. Nothing was refused by the simulator. Fixes in `scripts/install/sim_pair.py`: `--budget` (default 5400 s) after which the remaining cases are recorded as `skipped` and the JSON is still printed; the same on SIGTERM and SIGINT; after two cases in which the full ladder found nothing, later cases wait once (`companion_install_short_ladder: true` in their record); the fresh-pair phase stops after three pairs that also did not show the watch app (the others are recorded as skipped with that reason); the exit code no longer fails on the cases that are meant to be refused at install (`pair-mismatch`, `pair-watchonly`); and the job limit is 120 minutes. Self-test `sim_pair.py --self-test` covers the short ladder.

Result on Xcode 26 (run 41067259532): the job finishes in 44 minutes and passes; 10 cases, 3 with the full ladder, 7 with the short one; the watch app arrives from the iPhone install in none of them and the fresh-pair phase shows the same for the first three pairs. That is the documented behaviour of INIX-178 on these runtimes, now recorded within the limit.

**watchvision: visionOS is a refusal.** The visionOS simulator of these VMs cannot launch any app (10.INIX-485 is parked): on Xcode 27 its own stock app `com.apple.Preferences` fails with "The system shell (SurfBoard) probably crashed" exactly as the case does; on Xcode 26 the simulator does not even finish `bootstatus` within 300 s twice. `scripts/install/sim_watchvision.py` now reports `refused: <reason>` for a visionOS case in those two situations (the stock-app control fails the same way and the case install times out or its launch hits the dead shell, or the simulator does not boot) and still reports `not met` for anything else. A refused case does not fail the job; a failing watchOS case still does. Self-test `sim_watchvision.py --self-test`.

## 10.INIX-578: Xcode 27 proofs

- **Pair job on Xcode 27** (run 41048363704, Xcode 27.0): finishes in 44 minutes and passes. 10 cases, 3 with the full ladder and 7 with the short one; the watch app does not arrive from the iPhone install in any case; the fresh-pair phase stops after three pairs that also show no watch app. Same as Xcode 26 (run 41067259532).
- **visionOS refusal, end to end:** watchvision on Xcode 27 (run 41048367339) and Xcode 26 (run 41074645395) both succeed with `watchos-only: met` and `visionos: refused: the visionOS 27.0 / 26.0 simulator cannot launch even its own stock app (com.apple.Preferences, exit 5, system shell crash), so no app can be judged here (10.INIX-485 parked)`.
- compare-268 with 16 KiB identity signatures: see `inix-268-watch-vision-compare.md`.
