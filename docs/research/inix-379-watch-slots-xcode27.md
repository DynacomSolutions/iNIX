# INIX-379: do Xcode 27 or other targets give longLook, quickLook and notificationCenter watch slots

Task: 4.INIX-379. Date 2026-10-28. Oracle: `actool` 25098 (Xcode 27.0, build 27A266a, macOS 26.5) on the `[apple-builder, apple-xcode27]` runner, `actool-oracle.yml` scope `sweep379` (runs 40652111955 and 40653315740, dispatched from branch inix-379).

## Verdict: negative

`actool` 25098 places no rendition for any of the slots. `scripts/assets/watchcar.py` keeps rejecting them (`unsupported watch icon entry`); no writer change.

## Probe

`scripts/assets/make_sweep_379.py` writes one catalogue per (role, subtype) holding the 1024 pt marketing icon and every size in 0.5 pt steps at 1x, 2x and 3x (pixel size an integer only):

| role | subtypes | sizes | images per catalogue |
|---|---|---|---|
| longLook | 38mm, 41mm, 42mm, 44mm, 45mm, 49mm | 40 to 150 pt | 443 |
| quickLook | 41mm | 60 to 150 pt | 363 |
| notificationCenter | 41mm, 49mm | 15 to 45 pt | 123 |

Each ran with `--app-icon AppIcon --target-device watch` and with `--target-device iphone --target-device watch`, deployment targets 10.0 and 27.0 (run 1 also 11.0 and 26.0), and platforms `watchos`, `watchsimulator` (and `iphoneos`, run 2).

## Result

- watchos and watchsimulator: exit 0 in every run; `actool` warns `The app icon set "AppIcon" has N unassigned children` with N equal to the image count of the catalogue (443, 363, 123), so every child is unassigned; `assetutil --info` lists only the marketing icon (`m.png`, 1024 px).
- iphoneos: exit 1, `error: The stickers icon set, app icon set, or icon stack named "AppIcon" ...`, no car (a watch-only icon set is not valid for that platform).
- Deployment targets 10.0, 11.0, 26.0 and 27.0 and both `--target-device` forms give the same result.
- Compare 24127 (4.INIX-185, section 3 of inix-185-watch-slots.md): the same roles were unplaced. Xcode 27 adds no slot.

## Open

Only the platforms above were tried (no tvOS, macOS or visionOS targets: they do not take watch roles). Whether CoreUI or a real watch app build (not `actool` alone) emits these slots is untested; the Xcode 26 documented subtype ids (352, 396, 410) remain unmatched.
