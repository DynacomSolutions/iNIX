# 10.INIX-678: macOS app lifecycle, Catalyst launch and macOS XCTest under dxrun

Row 10.INIX-678. Date 2026-11-05. Result: **partial.**

- macOS XCTest runs on Linux under dxrun and prints exactly what the Mac printed, line for line, once dates and durations are masked. This covers the Xcode 27 `xctest` with the UnitTests, SwiftTests and UITests bundles.
- The `api` half of the macOS lifecycle cell also equals the Mac record.
- Refused: the `lifecycle` half (launch, alive, terminate) of the AppKit/SwiftUI lab app, and the Mac Catalyst launch. Both apps abort during start-up under dxrun. The Mac keeps them running.

The host is x86_64 Linux. dxrun runs under `qemu-aarch64 -cpu neoverse-n2,pauth-impdef=on` with the macOS 26.6.2 + Xcode 27 Darwin root (`scripts/darwinuser/sysvol.py many`). Apple binaries were only run and observed. Nothing was disassembled, decompiled or patched.

## 1. What the retained Mac jobs do, and what this row covers

The two workflows are kept in `RETAINED` in `scripts/ci/no_mac_runners.py` (PR #743). This row does not edit that list.

| Mac job | What it runs on the Mac | Linux under dxrun (this row) | Verdict |
| --- | --- | --- | --- |
| `xctest-oracle.yml`, macOS XCTest | `scripts/xctest/oracle_run.sh` macOS section: `xcrun xctest` on `UIProbe.app/Contents/PlugIns/{UnitTests,SwiftTests,UITests}.xctest` | `mac678.py xctest` runs `Xcode_27.app/Contents/Developer/usr/bin/xctest` on the same three bundles; `mac678.py compare` against `inix-386-oracle27-run1.txt` | **covered**: 3 of 3 bundles equal |
| `runtime-sim.yml`, `macos-native-lifecycle-api`, `api` | `runtime.py macos`: `codesign -f -s - --deep`, `codesign --verify --deep --strict`, Info.plist bundle id, `lipo -archs` | `mac678.py api`: `rcodesign sign` (ad hoc), the seal checked by `scripts/signing/adhoc.py`, bundle id from Info.plist, slices from the fat header | **covered**: equal to the record of run 41030117653 |
| `runtime-sim.yml`, `macos-native-lifecycle-api`, `lifecycle` | start the MacLab executable, still running after 5 s, SIGTERM, wait | `mac678.py launch` with a 60 s window (qemu start-up is slower than a Mac's) | **refused**: aborts after 4.1 s |
| `xctest-oracle.yml`, Catalyst launch | `scripts/catalyst-lab/vm_check.sh`: launch `CatalystLab` directly, alive after 8 s | `mac678.py launch` on `CatalystLab-maccatalyst-adhoc-min26.zip` | **refused**: aborts after 3.5 s as signed, 11.8 s without entitlements |
| `runtime-sim.yml`, `wc_order` | `scripts/install/sim_pair.py --order-test`: WatchConnectivity activation order between paired iOS and watchOS simulators | not in this row | **refused here**: this is not window ordering; it needs the watchOS runtime (10.INIX-674) and WatchConnectivity pairing (10.INIX-675) |
| `runtime-sim.yml`, `diag466` | `scripts/runner/vm_466.py` and `vm_diag.py`: audio and network probes of the Mac VM's visionOS and watchOS simulators | not in this row | **refused here**: a diagnostic of the VM's simulators; the watchOS lane is 10.INIX-674, visionOS is parked (10.INIX-485) |
| Catalyst XCTest | none | none | **not applicable**: the repository has no Catalyst XCTest bundle and no Mac Catalyst XCTest oracle; "Catalyst" in `RETAINED` is the `vm_check.sh` launch above |

`vm_check.sh` also runs `spctl` and `stapler`. Those belong to the Gatekeeper row, 10.INIX-677.

## 2. macOS XCTest (covered)

The commands, with `DXRUN` and `DXROOT` set:

```
python3 -I scripts/xctest/run.py --only macos --downloads DOWNLOADS --work WORK --repo . --out evidence.json   # builds the bundles in WORK
INIX_MAC678_BUNDLES=UnitTests,SwiftTests python3 -I scripts/darwinuser/mac678.py xctest OUTDIR BUNDLES         # runs both, then compares. BUNDLES: the folder that holds macos/UIProbe.app
python3 -I scripts/darwinuser/mac678.py compare docs/research/artifacts/inix-678/dxrun
```

Results under dxrun (`docs/research/artifacts/inix-678/dxrun/*.txt`) next to the Mac (Xcode 27.0, macOS VM, `docs/research/artifacts/inix-386-oracle27-run1.txt`, section "INIX-195 MACOS"):

| Bundle | Mac | dxrun | Lines compared |
| --- | --- | --- | --- |
| UnitTests | 3 tests, 0 failures, exit 0 | 3 tests, 0 failures, exit 0 | 16 equal |
| SwiftTests (mo-734w4v) | 2 tests in 1 suite passed, exit 0 | the same | 17 equal |
| UITests | 1 test skipped ("XCUIVoiceOverService needs the 27.0 OS"), exit 0 | the same | 13 equal |

Masking:

- Masked: timestamps, durations, and the build's source path in the skip message.
- Not masked: everything else, including the test names, the order, the skip reason and the exit status.
- The selftest checks that a failed test case or a different exit status does not compare equal.

The Mac re-signs each bundle (`codesign --force -s -`). Under dxrun the bundles run as built.

The XCTest frameworks are fetched into the Darwin root by six new lines in `scripts/darwinuser/root/data.txt`:

- the `MacOSX.platform/Developer` `Library/Frameworks` and `Library/PrivateFrameworks` trees
- three dylibs from its `usr/lib`
- the closure of `usr/bin/xctest`

That is 39 MB.

One detail: dxrun serves `/tmp` and `/var/tmp` paths from the host, not from the root. So the bundles must sit on a host path; `mac678.py` uses a directory under `/var/tmp`.

Not covered:

- The macOS XCUITest runner, the foreground UI part. It is blocked on the Mac too, where the VM has no foreground session (10.INIX-507).

### Swift Testing (mo-734w4v, 2026-12-25)

The first version of this row compared a SwiftTests bundle that ran no test: the bundle linked only `Testing`, and then `xctest` runs 0 tests on the Mac too. Since 2.INIX-500 the bundle also links `XCTest` and `libXCTestSwiftSupport`, as Xcode does, and the Mac runs its `@Test` functions.

- **Mac record:** `artifacts/inix-678/mac-swift-testing.txt`, the macOS part of the third Mac run of 2.INIX-500 (`xcodebuild test-without-building`, no host app).
- **dxrun:** `usr/bin/xctest` runs the same source and prints the same 17 lines. No change to dxrun was necessary.
- **Order:** Swift Testing runs tests in parallel, so the order of its lines changes between two runs on a Mac. `compare` keeps the first and the last line in place and sorts the lines between them.
- **UITests today:** its Mac record belongs to an older source with one skipped test, and the bundle of that source is no longer in the repository. The present source starts an app with `XCUIApplication`. Under dxrun that stops with `Failed to initiate daemon session`, because the root has no `com.apple.testmanagerd`, and then `xctest` ends with signal 5. So only UnitTests and SwiftTests run again from a fresh build.
- **Selftest:** a run with no `@Test`, a failed test, a missing case and another exit status do not compare equal.
- **CI:** the sample consumer (`examples/consumer-ci`) builds its `@Test` functions with SwiftPM for macOS and runs them. The check needs the line `Test run with 2 tests in 0 suites passed`, and a control with one failing `@Test` must give exit code 1. Before this change the Darwin root had no Swift module of `Testing`, so no macOS source could import it.

## 3. macOS app: the api checks (covered)

`mac678.py api examples/runtime-artefacts/MacLab-macos-universal.zip WORK --rcodesign BIN` gives:

| Item | Mac (run 41030117653, macOS 26.5 25F71, VirtualMac2,1) | Linux |
| --- | --- | --- |
| artefact sha256 | 457b8d7e…0106 | 457b8d7e…0106 |
| signature after ad hoc re-sign, `--deep --strict` | `codesign --verify` passes | `adhoc.py` passes: page hashes, Info and Resources slots, sealed files, nested cdhashes |
| bundle id | uk.co.dynacom.inix.macoslab | uk.co.dynacom.inix.macoslab |
| executable slices | `['x86_64', 'arm64']` | `['x86_64', 'arm64']` |

`rcodesign verify` cannot stand in for `codesign --verify`: it needs a CMS signature, which an ad hoc one does not have. `scripts/signing/adhoc.py` recomputes what a verifier checks instead.

The zip itself has no bundle seal (`Contents/_CodeSignature/CodeResources`). The re-sign creates it on both sides.

The Mac log excerpt is in `docs/research/artifacts/inix-678/mac-41030117653.txt`.

## 4. macOS app lifecycle and Catalyst launch (refused)

`mac678.py launch ZIP WORK [--no-entitlements] [--alive 60]` starts the app's executable under dxrun. It requires the app to still be running at the end of the window, then sends SIGTERM and waits.

The records are in `docs/research/artifacts/inix-678/dxrun/lifecycle-*.json`:

| App | Signature as launched | Mac | dxrun |
| --- | --- | --- | --- |
| MacLab (SwiftUI/AppKit, universal) | entitlements dropped, as `codesign -f -s -` on the Mac drops them | alive after 5 s, ends on SIGTERM (run 41030117653) | aborts by itself after 4.1 s (SIGABRT) |
| CatalystLab adhoc -min26 | as signed (app sandbox, hardened runtime) | alive after 8 s, direct and through `open` (`inix-526-catalyst-app.md`, section 5) | aborts after 3.5 s: `abort_with_payload ... Failed to look up com.apple.secinitd. Session shutting down?` |
| CatalystLab adhoc -min26 | entitlements dropped (information only, not what the Mac ran) | not run | aborts after 11.8 s (SIGABRT) |

What the dxrun traces show (`DXRUN_TRACE=2`, the process observed from outside):

1. The images load, fixups bind and the Swift runtime starts. SwiftUI's `App` start-up enters AppKit, AppKit then calls into HIServices, and the abort happens there.
   - This is the frame-pointer backtrace at `__pthread_kill`.
   - The addresses were mapped to images with the shared cache's `.map` file only.
   - The order: SwiftUI → AppKit → HIServices (inside a `dispatch_once`) → `abort`.
2. dxrun gives a macOS process no bootstrap server. There is no `launchd` for macOS processes on Linux, and without a machbroker the task's bootstrap special port is empty. So every service lookup finds nothing:
   - libxpc logs `assertion failed: ... libxpc.dylib + 47144 ... 0x8d`;
   - two MIG requests (ids 29010 and 32006) go to a null port just before the abort.
3. With the app sandbox in force, libsystem_secinit stops even earlier, because `com.apple.secinitd` cannot be looked up.

On the Mac VM the runner's session is Background and has no window-server session. The apps still live there (`inix-526-catalyst-app.md`, gap 1). So the missing window server alone does not explain the stop. The difference is that the Mac's per-user launchd answers the lookups and serves the per-user services; under dxrun nothing answers.

The next step is a launchd stand-in for macOS processes. That means a bootstrap server answering libxpc's pipe routines, for example "no such service" for an absent name, and serving whichever services HIServices and secinit need. Whether "no such service" is enough for HIServices is not known; finding out is the first experiment. Until then the lifecycle and the Catalyst launch stay on the Mac.

The `darwinuser-mac678-launch-refused` cell checks that MacLab still stops before the window ends. It fails, as a signal to revisit this row, once MacLab survives the window.

No new Mac oracle run was needed. The comparisons use:

- run 41030117653 (macOS lifecycle and api);
- the Xcode 27 XCTest run in `inix-386-oracle27-run1.txt`;
- the row 526 runs of `vm_check.sh` (Catalyst).

## 5. Runner cells

In `scripts/runner/manifest.json`:

| Cell | Kind | Checks |
| --- | --- | --- |
| `darwinuser-mac678-selftest` | offline | masking, the comparison (a failed case and a changed exit status are caught), the fat-header slice parser, the lifecycle classifier, and that the committed lifecycle records say "refused" |
| `darwinuser-mac678-compare` | offline | the committed dxrun XCTest outputs equal the Mac's |
| `darwinuser-mac678-api` | toolchain (`INIX_RCODESIGN`) | the api assertion against the Mac record |
| `darwinuser-mac678-xctest` | toolchain (`INIX_DXRUN`, `INIX_DXROOT`, qemu, systemd-run) | runs the three bundles under dxrun and compares |
| `darwinuser-mac678-launch-refused` | toolchain (as above plus `INIX_RCODESIGN`) | MacLab under dxrun still stops before 60 s (the refusal above) |

All five passed through `scripts/runner/run.py run --mode all --only ...` on 2026-11-05. The xctest cell takes 18 s, and `scripts/runner/selftest.py` passes.

## 6. Files

- `scripts/darwinuser/mac678.py`: the harness (`xctest`, `compare`, `api`, `launch`, `selftest`)
- `scripts/darwinuser/root/data.txt`: the macOS XCTest frameworks and `xctest` closure
- `docs/research/artifacts/inix-678/dxrun/{UnitTests,SwiftTests,UITests}.txt`: dxrun XCTest output
- `docs/research/artifacts/inix-678/dxrun/lifecycle-{maclab,catalyst,catalyst-noent}.json`: the launch records
- `docs/research/artifacts/inix-678/mac-41030117653.txt`: the Mac lifecycle and api record
- `scripts/capability-matrix/stages.json`: macOS `run` (owner 10.INIX-678) and `test` cite this row
