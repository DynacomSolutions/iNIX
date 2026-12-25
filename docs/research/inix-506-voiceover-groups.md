# INIX-506: VoiceOver Groups navigation style, fresh-boot moveForward and the audit

Task: 2.INIX-506 in `TASKS.md` (follow-up of `inix-500-swift-testing-uiscene.md`). Run date 2026-10-29 (UTC). Reference only. **Simulator, not device.** Evidence: `docs/research/evidence/inix-506-evidence.json`; logs `docs/research/artifacts/inix-506-key-strings.txt`, `inix-506-fresh-boot.txt`, `inix-506-final.txt`.

## 1. Verdict

**Done for the iOS 27.0 simulator.** `XCUIVoiceOverService.moveIn()` and `moveOut()` work (they return `<XCUIVoiceOverOutput: Back button>`) once the simulator preference `com.apple.VoiceOverTouch` `AXSVoiceOverNavigationStyle` is the integer 1 before VoiceOver starts. `scripts/xctest/sim_voiceover_groups.sh` sets it from the host. 3 of 3 fresh simulators (run 40782536752, Xcode 27.0 27A266a). The audit failure is gone; the fresh-boot `moveForward` failure is handled by retrying.

## 2. The key

- The message `%@() requires VoiceOver Navigation Style to be set to Groups.` is in the simulator's dyld cache (`dyld_sim_shared_cache_arm64`, string next to `AXVoiceOverAutomationErrorDomain`, `moveIn`, `moveOut`, `VOAutomationIgnoreOwnershipCheck`). Found with `strings` on the VM, not with `scripts/sdk/dyldcache.py`: that script reads the macOS cache of the Cirrus image, and the iOS simulator runtime sits on the VM's Xcode volume, where `strings -a` finds it in a minute.
- The setting is `AXSettings.voiceOverNavigationStyle` (`AccessibilityUtilities`), backed by `AXSVoiceOverNavigationStyle`; the VoiceOver app `vot` reads it as `navigationStyle` and `navigationStyleHonorsGroups`; the settings labels are `NAVIGATION_STYLE_FLAT` "Flat" and `NAVIGATION_STYLE_GROUPS` "Grouped".
- Storage (read back with `CFPreferencesCopyKeyList` after `AXSettings` set it): domain `com.apple.VoiceOverTouch`, key `AXSVoiceOverNavigationStyle`, integer. Setting the string "Groups" through KVC gives 0, so 0 is Flat and 1 is Groups; 2 and 3 are accepted but do not enable `moveIn`.
- The earlier tries (INIX-500) used the wrong key names (`VoiceOverNavigationStyle`, `NavigationStyle` in `com.apple.Accessibility`).

## 3. When it takes effect

| Way of setting | moveIn / moveOut |
|---|---|
| `simctl spawn defaults write com.apple.VoiceOverTouch AXSVoiceOverNavigationStyle -int 1`, simulator booted, VoiceOver not yet enabled (runs 40765295437 and 40782536752) | works |
| the same value 2 or 3 | fails (requires Groups) |
| `AXSettings` KVC from the test runner process, before VoiceOver starts (run 40778851878) | fails: the runner writes its own preference domain and `vot` does not see it |
| `AXSettings` KVC after VoiceOver already ran in that boot (runs 40711210760 to 40757530757) | fails: `vot` reads it when it starts |

So the setup has to run on the host after boot (`sim_voiceover_groups.sh`), before the first test that enables VoiceOver.

## 4. Fresh-boot "Failed to send moveForward command"

Run 40753950756 (5 fresh simulators, `moveForward` retried every 2 s): first attempt failed on 3 of 5 boots, success on attempts 1, 2, 2, 1 and 3. Run 40782536752 (3 boots, first VoiceOver test): attempts 2, 3 and 2. Always within 3 attempts. Cause not found: it is VoiceOver not yet attached to the app after `enable()`. Fix kept: `testAVoiceOverNavigation` retries up to 8 times, 2 s apart. Not helping: enabling before launching the app (attempts 7, 3, 1 and 6, 1, 1 across runs), and an 8 s settle after enabling worked on attempt 1 in 8 of 9 cases but only after the app's first VoiceOver test had already warmed the boot, so it is not proof.

## 5. `performAccessibilityAudit` "Invalid XCUIApplication"

With the UIScene host (2.INIX-500) and `XCUIApplication(bundleIdentifier:)`, `performAccessibilityAudit()` passes on every fresh boot (`INIX506 audit default ok`, 5 of 5 in run 40753950756, 3 of 3 in the final run), including with a 3 s settle and the contrast audit alone. The earlier failures (`Code=-51 Invalid XCUIApplication`, `-902 Invalid target app`) came from the hosts that had no scene life cycle, whose windows the accessibility audit could not snapshot. The reason is inferred from the change, not isolated: no run varied only the scene manifest. The Xcode-built app comparison in `oracle506c.sh` did not run its tests (the `-only-testing` filter matched nothing), so it gives no result.

## 6. Gaps

- The `iOS` preference write is a host step; a macOS or tvOS run needs its own (`moveIn` and `moveOut` exist on iOS and macOS only; macOS not tried).
- The "needs 2 or 3 attempts" `moveForward` cause is unexplained.
- Dumping the key from the dyld cache with `scripts/sdk/dyldcache.py` was not needed.

## 7. Reproduce

```
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref inix-506 -f ref=inix-506 -f script=scripts/xctest/oracle506h.sh -f runner=xcode27
```
