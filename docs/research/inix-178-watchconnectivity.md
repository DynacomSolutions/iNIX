# INIX-178: WatchConnectivity between the Linux-built iPhone and Watch apps on paired simulators

Row 7.INIX-178 (follow-up of 8.INIX-424). Date 2026-10-23. Simulators, not devices: `mac-vm-apple` (macOS 26.0, Xcode 26.0), iPhone 17 (iOS 26.0) paired with Apple Watch Series 11 46mm (watchOS 26.0). Results: `docs/research/inix-178-results.json`. Workflow: `codesign-verify-inix-178.yml`. Nothing was uploaded; only `dev.inix.throwaway` and its children were used.

## 1. Verdict

| Path | Linux-built pair (companion and independent) | Xcode-built control | Verdict |
|---|---|---|---|
| `sendMessage` (with reply) | 6 of 6 each way | 6 of 6 each way | delivered |
| `updateApplicationContext` | 6 of 6 each way | 6 of 6 each way | delivered |
| `transferUserInfo` | sent 6, received 0 | sent 6, received 0 | not delivered; simulator limit |
| `transferFile` | sent 6, received 0 | sent 6, received 0 | not delivered; simulator limit |

The Xcode-built control behaves exactly like the Linux-built pair on every path, in all three runs. `transferUserInfo` and `transferFile` are therefore a simulator limit, not an iNIX defect, and the row's goal of "all four paths delivered" cannot be met on simulators. A device would be needed to show these two paths (INIX-436).

## 2. Why the watch app is not installed as a companion

`simctl install` of the iPhone app with `Watch/` inside does not put the watch app on the paired watch, for the Linux pair and for the Xcode pair alike. Tried, with `watch_app_pushed_by_companion` false every time:

- wait 90 s after the install;
- launch the iPhone app, then wait 60 s;
- reboot the watch, then wait 90 s;
- reboot both simulators, then wait 90 s;
- install the iPhone app first, then create, pair and boot a fresh watch (`late_pair`), wait 120 s.

The companion keys (`WKCompanionAppBundleIdentifier` = the iPhone ID, optional `WKRunsIndependentlyOfCompanionApp`) are accepted at install (a wrong ID is refused, 8.INIX-179) but change nothing about the push. The watch app was then installed on the watch directly. This is the 7006 "Watch app is not installed" the 8.INIX-424 run logged; the Xcode pair has the same install state, so Xcode's pair is not pushed to the watch on this simulator either. Without a companion-installed watch app, `isWatchAppInstalled` is not set, and queued transfers (`transferUserInfo`, `transferFile`) have no installed counterpart to be handed to; the two live paths work because both apps are running and reachable.

Run 1 also showed WCErrorDomain 7006 (phone) and 7018 "Companion app is not installed" (watch) for the first case, the independent pair, and 0 of 6 received on the phone, and run 2 showed 7004 and 7007 on that case with nothing received. In run 3, with that case last, all three cases delivered `sendMessage` and `updateApplicationContext` 6 of 6. So the independent pair's failures were a first-case effect on freshly booted simulators, not a property of the keys; run 1 and run 2 are kept in the results as they ran.

## 3. What changed

- `scripts/install/sim_pair.py`: companion-install ladder (above), `--late-pair`, `wc_summary` (sent and received per channel and side), conduit log capture, 70 s traffic window, `--self-test`.
- `scripts/install/xcode_pair.py`: builds the same sources with `xcodebuild` from a generated project (iPhone app embedding `Watch/`, watch app naming it as companion) for the iOS Simulator, as the control; `--self-test`.
- `codesign-verify-inix-178.yml`: 75 min timeout, own draft-release carrier.
- `scripts/runner/manifest.json`: both self-tests registered.

## 4. Gaps

1. `transferUserInfo` and `transferFile` are not delivered on simulators, with or without Xcode. Showing them needs a physical iPhone and Watch (follow-up INIX-436).
2. Whether a real Apple Watch simulator pair can be given a companion-installed watch app by another route (Xcode's Run on a scheme, which uses a different install service than `simctl install`) was not tried.
