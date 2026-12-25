# 14.INIX-837: feature-flag conditions in launchd job plists (sim-launch)

## Problem

Launchd job plists in the iOS 27.0 runtime (24A434) guard values with feature-flag conditions:

    {"#IfFeatureFlagEnabled" | "#IfFeatureFlagDisabled": "Domain/flag", "#Then": V, "#Else": V}

The conditions can be nested. When the outcome has no branch, the key is left out. sim-launch used the raw plists, so lshost registered
all 39 MachServices keys for SpringBoard. The Mac's launchd_sim lists 35 (0x2c8, `inix-830/mac-oracle-op-43642805594.txt`). Four keys
were extra:

| key | condition | on the Mac |
|---|---|---|
| `com.apple.UIKit.KeyboardManagement.hosted` | `#IfFeatureFlagEnabled UIKit/kbarbiter_in_inputui`, Then false, Else true | absent |
| `com.apple.systemstatus` | `#IfFeatureFlagDisabled SystemStatus/EmbeddedDaemon`, Then true | absent (systemstatusd has it) |
| `com.apple.systemstatus.publisher` | same | absent (systemstatusd has it) |
| `com.apple.systemstatus.activityattribution` | same | absent (systemstatusd has it) |

In R3 run 31, SpringBoard's main thread blocked in a synchronous XPC call to `com.apple.systemstatus.publisher`. lshost held that name
for SpringBoard, and SpringBoard never checked it in, because on its feature-flag path systemstatusd serves it.

## Where the defaults are

The defaults are in the runtime's `System/Library/FeatureFlags`:
- `Domain/<Domain>.plist`: 425 files, flag → entry.
- `Global.plist`: domain → flag → entry. It has 14 entries, all `{Enabled: true}`, 2 of them also in a domain file, 1 with a different value.
- `GlobalDisclosures.plist`: uuid → `{Disclosed: true}`.
- `Unified/Domain`: 4 domains. No launchd plist refers to them.

## Rules (`simlaunch.py`, `FeatureFlags`, `load_job`)

- A flag is on when its entry has `Enabled: true`, or has no `Enabled` key and `DevelopmentPhase: FeatureComplete`. These are the only
  two forms in the 425 domains. A flag with no entry, or with no domain file, is off. OBSERVED: these rules give the Mac's endpoints for all
  16 daemons in the 830 Mac records, SpringBoard's 35 among them.
- A MachServices value `false` is no service. OBSERVED: KeyboardManagement.hosted.
- **INFERRED, NOT OBSERVED:** `Global.plist` overrides the domain file.
- **INFERRED, NOT OBSERVED:** an entry with `DisclosureRequired` is on only when `GlobalDisclosures.plist` has its uuid `Disclosed`.
- sim-launch logs each job key whose result rests on either inferred rule, as "sim-launch: note: JOB KEY: flag F rests on an inferred
  rule (...)". In the iOS 27.0 runtime only intelligenceflowd has such keys: 5 LaunchEvents entries on IntelligenceFlow/Linwood
  (DisclosureRequired, Disclosed), which are kept. No launch plist depends on the `Global.plist` override.
- `scripts/darwinuser/ffcheck837_mac.sh UDID` records the Mac's side of both rules. It prints flags where `Global.plist` and the domain
  file disagree, the job keys those flags or DisclosureRequired flags guard, and `launchctl print` of those jobs. It is not a Mac run of
  its own: `osservice830_sb.sh` calls it, so the next capture records it.

## Results

- SpringBoard: 39 → 35 MachServices, the same names as the Mac's 0x2c8, none of them `systemstatus`. systemstatusd has
  `com.apple.systemstatus`, `.publisher` and `.activityattribution`.
- `sim-launch --self-test` (consumer-setup's "sim-launch selftest" step) runs on a synthetic runtime and checks 9 flag cases, a flagged
  job (nested, branchless, false service, disclosure, Global override) and SpringBoard's form. It fails when the FeatureComplete rule is
  removed (39 MachServices).
- Lanes with the new sim-launch: R2 `rbs738` 30 EQ, 2 KNOWN, 0 DIFF; 830 `oss830` rc 0; no crash.
- simctl.py's three daemons (containermanagerd, installd, lsd) have no conditions and are unchanged.
