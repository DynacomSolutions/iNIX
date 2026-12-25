# INIX-267: the Linux-packaged watchOS and visionOS apps on simulators

Row 8.INIX-267 (follows 8.INIX-044, 8.INIX-179, 8.INIX-424, 10.INIX-396). Date 2026-10-23. Linux packages and signs; the `mac-vm-apple` runner (macOS 26.0, Xcode 26.0 17A324) installs and launches on simulators. **Simulators, not devices.** Only `dev.inix.throwaway` and its existing children were used; no ID, profile or app record was created; nothing was uploaded. Results: `docs/research/inix-267-results.json` (run https://github.com/DynacomSolutions/iNIX/actions/runs/39904957215, commit `f2bfeecae4577770737656c5cf91add9021d898a`).

## 1. Verdict

| App | Install | Launch | Alive after 3 s | Remove |
|---|---|---|---|---|
| watchOS-only app `WatchLab` with its Complication extension (`WKWatchOnly`), Apple Watch Series 10 (46mm), watchOS 26.0 | ok | ok, pid returned | yes | ok |
| companion pair, iPhone 17 Pro (iOS 26.0) paired with Apple Watch Series 11 (46mm, watchOS 26.0): stand-in signature, companion (`WKCompanionAppBundleIdentifier`) and independent (`WKRunsIndependentlyOfCompanionApp`) | ok, both apps | ok, both apps | yes, both | ok |
| companion pair signed with the real Dynacom Apple Distribution identity, no entitlements, no profile used by the simulator | ok | ok, both apps | yes, both | ok |
| visionOS app `VisionLab`, Apple Vision Pro, visionOS 26.0 | ok (listed, container found) | **not met**: VM limit | no | ok |

**watchOS: done.** The standalone watch app and the pair install and launch, and the apps stay alive. Apple's `codesign --verify --deep --strict` calls the app and the Complication extension valid and satisfying their designated requirement.

**visionOS: install done, launch is the 10.INIX-396 VM limit, recorded exactly.** The simulator boots (`bootstatus -b`, first attempt). The control, launching the stock `com.apple.Preferences`, fails the same way as the lab app, so the package is not the cause:

```
The system shell (SurfBoard:2027) probably crashed.
Underlying error (domain=FBSOpenApplicationServiceErrorDomain, code=5):
	The request to open "com.apple.Preferences" failed. The system shell (SurfBoard:2027) probably crashed.
```

For `uk.co.dynacom.inix.visionoslab`: `simctl launch` returned nothing in 90 s (exit 124 from the harness time limit), `simctl spawn` of the executable nothing in 30 s, `simctl uninstall` nothing in 60 s (the app was gone afterwards). An earlier run of the same harness (https://github.com/DynacomSolutions/iNIX/actions/runs/39901252794) read `SurfBoard:1952` with the same result. 10.INIX-396 already tried a longer wait and an erase and found no recipe; no new recipe was tried here. The follow-up for a host where a visionOS app starts is 10.INIX-422.

## 2. What was installed

`scripts/install/pack_watchvision_sim.py` takes the Linux-built simulator labs of 10.INIX-259 (`examples/runtime-artefacts/WatchLab-watchsimulator-arm64.zip`, `VisionLab-xrsimulator-arm64.zip`), signs each bundle ad hoc through the iNIX `codesign` stand-in (nested code first, one call per bundle), and zips `Payload/X.app` with `scripts/bundle/assemble.make_ipa`. **No entitlements** are signed: the simulator refuses a signature that carries them (8.INIX-424). The IPAs are in `examples/install-artefacts/` (`WatchLab-watchsimulator.ipa`, `VisionLab-xrsimulator.ipa`). The signatures are SHA-256, 16 KiB pages, `adhoc`, requirements slot present. The pair IPAs are the 8.INIX-179 builds from `scripts/nested-store/build.py` (variants `pair-standin`, `pair-standin-independent`, `pair-real-noents`), rebuilt for this run from the 7.INIX-036 simulator bundles.

`scripts/install/sim_watchvision.py` (new) installs a watch or vision case on a fresh simulator it creates, boots it (one retry from a shut-down device), launches a stock app as a control, then the case, and records every answer word for word. Workflow `codesign-verify-inix-267.yml` runs it and then `scripts/install/sim_pair.py` on the pair IPAs (carried as assets of a draft release, deleted afterwards).

## 3. installd, amfid and the two Info.plist keys

- **installd** answers `simctl install` with exit 0 for every app; the log lines that name the apps are `applicationsDidInstall` transactions (visionOS) and launch-services app-record saves (watchOS). The rest of the installd log is `MICreateCFBundle: Info.plist missing at /Library/Developer/CoreSimulator/Volumes/...` for runtime-volume paths, which appears for every app. **amfid** logged nothing about any of these apps in the window read (3 minutes, predicate on the process name), neither a refusal nor an approval; the launch results are the evidence that it accepted the signatures.
- **`WKCompanionAppBundleIdentifier` and `WKRunsIndependentlyOfCompanionApp`** change nothing about install or launch in the simulator, as 8.INIX-179 found: both variants install and launch. Neither the companion install nor the independent flag pushed the watch app to the paired watch within 45 s; installing the watch app on the watch simulator directly works. The companion id is checked (a wrong id refuses the iPhone install, 8.INIX-179).
- **WatchConnectivity** on the paired simulators, 50 s after both apps launched (`INIX-WC` log lines): stand-in companion and independent pairs deliver `sendMessage` and `updateApplicationContext` in both directions; `transferUserInfo` and `transferFile` are sent but not received, as in 8.INIX-424. In the real-identity pair the watch side did not log the phone's messages and contexts in the window (the phone side received the watch's); 27 lines against 38 and 40 for the other pairs. One run, so this is not a finding about the identity.

## 4. Real identity without entitlements

8.INIX-424 listed "a real Apple Distribution signature without entitlements on a simulator binary" as not run. The `pair-real-noents` pair is signed with the real Dynacom identity, no entitlements; both apps launch. So the simulator does not need an ad hoc signature, only the absence of signed entitlements.

## 5. Gaps

1. visionOS app launch: the VM's SurfBoard limit above. Needs a host where the visionOS shell starts.
2. `transferUserInfo` and `transferFile` between the simulators, and the automatic install of the watch app from the iPhone install, were not seen (simulator behaviour, not proven to differ on devices).
3. Everything that needs a device: an Apple Watch, a paired iPhone, an Apple Vision Pro, OTA ad hoc install. Not available; the owner decided that simulators stand in (the row text, 2026-10-21).
4. A real-identity signature without entitlements on the watchOS-only and visionOS labs was not run; the pair covers the iPhone app and the watch app.

## 6. Reproduce

`python3 -I scripts/install/pack_watchvision_sim.py --rcodesign BIN --out DIR` writes the two IPAs of section 2 (checked in under `examples/install-artefacts/`). The pair IPAs come from `scripts/nested-store/build.py --variants pair-standin,pair-standin-independent,pair-real-noents`, uploaded as assets named `pair-*.ipa` to a draft release `inix-267-oracle` (deleted after the run). Dispatch `codesign-verify-inix-267.yml`; the results are printed between `INIX-267-JSON` and `INIX-179-JSON` markers. Offline check: `python3 scripts/install/sim_watchvision.py --self-test`.
