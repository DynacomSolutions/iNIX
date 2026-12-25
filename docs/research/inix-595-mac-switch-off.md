# 9.INIX-595: switch the Mac runners off (repo side)

Date 2026-11-05. Base: origin/main at `596203fa`. Last row of the Mac retirement plan (`inix-583-mac-retirement.md`). This change removes the repo side only. No runner was deregistered, stopped or rescaled; the coordinator does the switch-off (section 4). No Mac run was dispatched for this row.

## 1. Inventory before this change

- `runs-on: mac-vm-apple` (Xcode 26) in 96 jobs and `runs-on: [apple-builder, apple-xcode27]` (Xcode 27) in 94 jobs, across 44 workflow files. No GitHub-hosted macOS image, no `self-hosted` plus macOS label, no Mac matrix.
- Every Mac workflow was `workflow_dispatch` only. No pull request or push gate ran on a Mac.
- Mac dispatch from scripts: none left. #653 (INIX-643) removed `scripts/intake/oracles.json`, `oracles.py` and the `ref` input of `xcode-intake*.yml`; `scripts/intake/intake.py` already fails when an intake workflow dispatches a Mac run. No script calls `gh workflow run`.
- `.github/actionlint.yaml` declares `mac-vm-apple`.
- `scripts/texture-native/mac_inventory.py` (cell `texture-mac-inventory`) read the texture selectors of `apple-tools-oracle.yml` and `actool-oracle.yml`.
- Scripts that ran on the Mac inside those jobs (`scripts/*/vm_*.sh`, `scripts/xctest/oracle*.sh`, `scripts/xcodeproj-ingest/oracle*.sh`, `scripts/darwinuser/oracle66*.sh` and similar) stay: they record how each committed capture was taken, and several Linux comparers import their helpers. Nothing dispatches them now.
- Research notes and evidence JSON that name the Mac runners are dated records of past runs and are not changed.

## 2. Removed: lanes with a Linux replacement

30 workflow files deleted, and `xcode-bundles-oracle.yml` cut to its export-344 jobs. 9.INIX-681 later deleted those jobs too (the whole file) with a Linux `-exportArchive`; see the `xcode-bundles-oracle.yml` export-ipa row below.

| Workflow | Linux replacement |
|---|---|
| `actool-oracle.yml` (every scope) | Committed `examples/asset-oracle*`, `symbols-oracle` and the offline comparers (INIX-585); Apple's actool under dxrun (INIX-596, INIX-597 for tvOS, watchOS, visionOS); car reader (INIX-589); Icon Composer passes on dxrun (INIX-563); texture fixtures (INIX-584) |
| `apple-tools-oracle.yml` | Committed oracles (INIX-585); momc, mapc, coremlc byte-equal under dxrun (INIX-596); TextureConverter fixtures (INIX-584, INIX-606); previews (`expand556.sh` in CI) |
| `appshortcuts-ssu-oracle.yml` | Committed `scripts/appintents/fixtures/`, SSU check with Cirrus resources (INIX-585) |
| `ib-oracle.yml` | Committed ibtool oracles; ibtool 118/118 under dxrun (INIX-616, INIX-642); NIBArchive self-check for nib-load (INIX-589) |
| `xcodebuild-oracle.yml` | Committed corpus, run-path, watch553, fixtures555, link557 and later captures (INIX-585) |
| `xcode-dt-macos-oracle.yml` | Committed `examples/xcode-dt-oracle/xcode-2{6,7}.0-dt-keys.json`; Cirrus `Info.plist` reading (INIX-586) |
| `xcode-bundles-oracle.yml` scopes bundles, debugdylib, appintents-ext, compare-inix-268 | Committed manifests and the App Intents stand-in (INIX-585) |
| `xcode-bundles-oracle.yml` export-ipa jobs (removed by INIX-681) | `scripts/bundle/export_archive.py` (Linux `xcodebuild -exportArchive`), with the three Mac refusals reproduced byte-for-byte from `examples/export-681/` (cells `bundle-export681-refusals`, `bundle-export681-selftest`; `inix-681-linux-export-archive.md`) |
| `hfsdmg-hdiutil.yml` | `fsck_hfs` from hfs-704 on Linux, verdicts equal to the Mac (INIX-605, INIX-589) |
| `codesign-verify.yml` and `codesign-verify-inix-{218,219,220,228,235,286,298,300,355,356,357,393,398,404,411,419,559,573,590,602,603,609}.yml` | Frozen Apple verdict corpus with rcodesign, `adhoc.py` and `suite.py` (INIX-590); App Store Connect processing for the altool step (INIX-592); static Gatekeeper inputs (INIX-591); Linux pkg writer (INIX-652); committed repro and x1 logs (INIX-585) |
| xcode intake Mac batch | Tool-hash gating and refit (INIX-586, INIX-587, INIX-643) |

## 3. Kept: lanes with no Linux run yet

The task rule is to stop and report, not delete, where no Linux replacement exists. The Linux runtime that exists today is iOS 27 only: dxrun (INIX-596), the iOS simulator runtime and XCTest (INIX-597), launchd_sim, logd_sim, testmanagerd and the simctl stand-in (INIX-660 to 663), and Metal on Vulkan (INIX-598). INIX-673 adds tvOS 27 install, lifecycle and XCTest, but not UIKit app launch (`inix-673-tvos-runtime.md`). None of the docs for those rows shows the lanes below on Linux. These 13 files were listed in `RETAINED` of `scripts/ci/no_mac_runners.py`; that list may only shrink. INIX-681 took `xcode-bundles-oracle.yml` off it, leaving 12; later rows removed more (table below), and 10.INIX-723 took `codesign-verify-inix-448.yml` off it, leaving 8.

| Workflow | Lane with no Linux run | Evidence that it is missing |
|---|---|---|
| `runtime-sim.yml` | iOS lifecycle on the iOS 26.x and 27.1 runtimes and `ios27-sim-multiapp-537` (iOS 27.0 launch, alive 5 s and terminate are EQ: 10.INIX-770), iOS and tvOS XCUITest (10.INIX-727), macOS XCUITest (10.INIX-507), watchOS spawn probes (10.INIX-771), `vm-runtime-sim-run` (10.INIX-772), `diag466`; watch cells and `wc_order` dropped (10.INIX-737) | `inix-739-drop-watch-launch.md` |
| ~~`install-sim.yml`~~ | removed in 10.INIX-699 | `inix-699-tvos-uikit-launch.md`: the TVLab launch, alive 5 s and terminate equal the Mac under dxrun, with the runtime's backboardd beside the app |
| `xctest-oracle.yml` | iOS, tvOS and watchOS XCUITest and the VoiceOver UI test (macOS XCTest, tvOS/watchOS XCTest and the Catalyst launch are EQ: 678, 673, 674, 713); also the Mac oracle carrier of open rows | `inix-723-retire-five-workflows.md` section 5; 10.INIX-727 |
| ~~`codesign-verify-inix-263.yml`~~ | removed in 10.INIX-699 (the altool part is INIX-592) | as for `install-sim.yml` |
| `codesign-verify-inix-267.yml` | visionOS launch (10.INIX-691, 485), install-side log lines (10.INIX-725); the watch cells dropped (10.INIX-737) | `inix-723-retire-five-workflows.md` section 3; `inix-739-drop-watch-launch.md` |
| ~~`codesign-verify-inix-179.yml`~~ | removed in 10.INIX-770 | `inix-770-ios-launch-verdict.md`: the iPhone UIKit/SwiftUI app launch, alive 5 s and terminate equal the Mac under dxrun (pair739.sh 49 EQ), with the runtime's backboardd beside the app; 178 and 435 deleted, watch launch and WatchConnectivity dropped (10.INIX-737) |
| `codesign-verify-inix-206.yml` | Apple ld link, `objdump`, `arch`, the ptrauth ABI-version kill, simulator runs, Apple clang builds, lldb on the crashing images (the PAC run, codesign and the inspect tools are EQ: 686, 701, 703) | `inix-723-retire-five-workflows.md` section 2; 10.INIX-724 |
| ~~`codesign-verify-inix-448.yml`~~ | removed in 10.INIX-723 | `inix-723-retire-five-workflows.md` section 1: every call of the job (Apple ld, dyld_info, codesign, runs, Apple swiftc controls) EQ under dxrun, 62 of 62 |
| `gatekeeper.yml` | `hdiutil attach`, first launch, Rosetta (18 of 19 `vm_check.sh` steps EQ: 693, 697, 698, 707) | `inix-723-retire-five-workflows.md` section 4; 10.INIX-726 |
| `reality-oracle.yml` | realitytool compile and RealityKit load | `inix-643-refit-27-1.md` section 4: realitytool was not run under dxrun |

`vm-runtime.yml` left this list with INIX-685. Every one of its checks of a binary or file has a dxrun cell (INIX-679, `docs/research/inix-679-vm-runtime-dxrun.md`: 11 of 11 compared sections EQ or METAL-ELSEWHERE, cells `darwinuser-vmrt679-*`); the Metal compiler-service bisects (246, 414, 439) were answered investigations guarded by byte equality (`appletools-selftest`, `bisect_414.py --check`), metallib loading and dispatch are the `metal-linux-*` cells (INIX-598); the old-OS back-deploy run was never done on the Mac either (every run was macOS 26.0), a gap of both lanes noted in the 679 doc. The workflow was deleted.

Each kept lane needs its own row on top of dxrun before its file can go. Rows for them are the coordinator's call; this change does not edit TASKS.md. The blocked rows the plan said 595 would re-scope (INIX-427, INIX-434, INIX-436, INIX-485, INIX-507, INIX-514, INIX-048, INIX-049) fall in these lanes too.

## 4. Runners (read on 2026-11-05, not changed)

`gh api orgs/DynacomSolutions/actions/runners`: three Mac registrations, all offline, in runner group 4 `apple-builders`. The repository has no runners of its own (`repos/DynacomSolutions/iNIX/actions/runners`: 0). No runner carries `apple-builder` or `apple-xcode27` today.

| ID | Name | Status |
|---|---|---|
| 237254 | `mac-vm-apple-runner-klhz6` | offline |
| 237217 | `mac-vm-apple-ui-runner-7vzwv` | offline |
| 237229 | `mac-vm-apple-ui-runner-mdr8g` | offline |

## 5. Guard

`scripts/ci/no_mac_runners.py`, cells `ci-no-mac-runners` and `ci-no-mac-runners-selftest` in `scripts/runner/manifest.json` (offline, inputs `.github/`). It fails when a workflow outside `RETAINED` names a Mac label in `runs-on` (inline, list, block or group/labels) or in a `matrix`, including inside an expression: GitHub-hosted macOS images, `self-hosted` with a macOS label, `mac-vm-apple`, `apple-*`, `xcode*`, `mac-mini`, `darwin`, `osx`. It also fails when a `RETAINED` file is gone but still listed, and when `.github/actionlint.yaml` declares a Mac label no retained file uses. The self-test has nine negative cases and runs the real Linux workflows as positives.

`texture-mac-inventory` now accepts that both texture workflows are retired: their selector cross-check is skipped, and every entry must be `fixture-only` with its fixtures and consumer cells present.

## 6. Capability matrix

`matrix check` failed on main before this change: the macOS resources cell named INIX-668, which is done (#731). Its remaining refusals (incomplete or wrong-size icon sets) belong to INIX-669, which is open, so the owner moves there. The macOS install, run and test cells keep their dated Mac VM basis; they are the lanes of section 3.
