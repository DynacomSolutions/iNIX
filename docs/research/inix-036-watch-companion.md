# INIX-036: iOS and watchOS companion communication

Task: 7.INIX-036 in `TASKS.md`. Date: 2026-10-18. Everything ran on x86-64 Linux (kernel 7.1.5). Nothing ran on a watch, a simulator or any Apple hardware, and nothing is signed. Evidence: `docs/research/evidence/inix-036-evidence.json` (`evidence-v1`, written by `scripts/watch-companion/build.py` from a committed HEAD and validated against the schema). Verdict: **partial**. Build, link, bundle shape, keys, Mach-O platform assertions and the Linux codec tests pass. Paired-device delivery, lifecycle, signing and installation are not shown.

Build validation is not delivery. A bundle that passes every check here says the pieces are in the right places with the right keys; it does not say a message crossed from an iPhone to a Watch.

## 1. What was built

| Part | Where | Content |
|---|---|---|
| Message model and codec | `examples/shared-core/Sources/ShareCore/CompanionMessage.swift` | `CompanionMessage` (version, kind, id, sequence, body) with a property-list `dictionary` form for WatchConnectivity and a sorted-key JSON `Data` form. `CompanionChannel` names the four paths. The initialiser and both decoders reject a bad version, unknown kind, empty or oversize id, negative sequence, oversize body, wrong types, extra fields and non-object JSON. |
| Linux tests | `examples/shared-core/Tests/ShareCoreTests/CompanionMessageTests.swift` | Six cases: dictionary and data round trip for every kind, stable bytes, property-list-only values, the four channels, 13 malformed dictionaries, 9 malformed byte strings. `swift test` runs them with the other 23 shared-core tests (29 pass). |
| `CompanionLink` | `examples/watch-companion/Sources/CompanionLink/SessionLink.swift` | One file for both sides: `WCSession` activation, `sendMessage` with reply, `transferUserInfo`, `updateApplicationContext`, `transferFile` with metadata, and the delegate callbacks for each. iPhone-only members (`isPaired`, `isWatchAppInstalled`, `sessionDidBecomeInactive`, `sessionDidDeactivate`) sit behind `#if os(iOS)`. |
| Apps | `Sources/CompanionWatch`, `Sources/CompanionPhone` | A SwiftUI watch app and a SwiftUI iPhone app that send over each channel through `CompanionLink`. |
| Selector-stub probe | `Sources/Probe/wcsession_probe.m` | Objective-C sends to `WCSession`, linked into every slice. |
| Negative source | `Negative/watch_uses_ios_only.swift` | `isPaired` and `isWatchAppInstalled` used unguarded. |

The lab builds on INIX-035 (`examples/watchos-lab`, `scripts/watchos-lab/build.py`): the same swiftc, clang and `ld64.lld` driver, minimal resource directory, SwiftUI macro server, target table and bundle assembler. INIX-035 only activated a session; this row adds the four paths and the codec.

## 2. How it is built

`scripts/watch-companion/build.py` compiles ShareCore, `CompanionLink` and the app for watchOS device arm64_32 and arm64, watchOS simulator arm64 and x86_64, iOS device arm64 and iOS simulator arm64, against the Xcode 27.0 SDKs. The probe is compiled with clang through the INIX-140 helper `scripts/lib/objc_stubs.py` (`objc_stub_flags`), which adds `-fno-objc-msgsend-selector-stubs` and its class variant for arm64_32 only. Every slice linked.

Mach-O assertions on all six executables: header magic, cputype and cpusubtype, `LC_BUILD_VERSION` platform id (watchos 4, watchossimulator 9, iphoneos 2, iphonesimulator 7), minos, sdk 27.0, and the SwiftUI, WatchConnectivity and libswiftCore dependencies. Minos is 10.0 for watchOS (26.0 for watchOS arm64, where the compiler clamps it, INIX-035), 17.0 for iOS.

## 3. Packaging and install modes

`scripts/watch-companion/specs.py` feeds the INIX-022 assembler (`scripts/bundle/assemble.py`). Four bundles and four IPAs (device and simulator, each in two modes), all passing the 022 checker (39 checks each) and `scripts/watch-companion/verify.py`:

| Mode | Watch app keys |
|---|---|
| companion | `WKApplication` true, `WKCompanionAppBundleIdentifier` = the iPhone app id, no `WKRunsIndependentlyOfCompanionApp` |
| independent | the same plus `WKRunsIndependentlyOfCompanionApp` true |

`verify.py` adds what the 022 checker does not: the companion id must equal the iPhone bundle id in both modes (the checker accepts any id when the independent flag is set), the watch bundle id must be `<iPhone id>.watchkitapp`, `WKWatchOnly` must be absent, `Watch/` holds exactly `CompanionWatch.app`, no `.app` sits anywhere else, and the iPhone and watch executables carry the platform, minos and sdk of their family. `ipa_errors` checks `Payload/CompanionPhone.app/Watch/CompanionWatch.app` inside the IPA.

## 4. Negatives

All 13 reproduced (evidence `negative_tests`). Each has a passing control.

| Negative | Result |
|---|---|
| Companion id changed (companion mode) | 022 checker: `watch app has WKApplication true and WKCompanionAppBundleIdentifier of the host` |
| Companion id changed (independent mode) | `verify.py` only; the 022 checker lets it through |
| `WKApplication` false; independent flag removed | `verify.py` |
| Watch app in `PlugIns/`, `Frameworks/` or the bundle root | 022 checker `sits in`; `verify.py` `app bundle outside Watch/` |
| Watchsimulator app in a device iPhone app | assembler: `cannot hold app/watchsimulator` |
| `isPaired`/`isWatchAppInstalled` in a watch target | `swiftc` for watchOS device and simulator: unavailable in watchOS; compiles for iOS device and simulator |
| Codec with its field and sequence guards removed | `swift test` fails (`XCTAssertThrowsError failed`) |
| Probe without the INIX-140 flags, arm64_32 | `ld64.lld: error: TODO: implement this`; the flagged object links |

## 5. Gaps, tracked

- **INIX-178**: nothing was delivered between a paired iPhone and Watch or a simulator pair.
- **INIX-179**: nothing is signed or provisioned; nested signing order, the child profile and installation of the pair are not shown, and it is unknown whether the two keys change what installs.
- **INIX-180**: session lifecycle (activation states, reachability, pairing switch, background wake, context replacement) is compiled but not exercised.
- Existing: Xcode-built watchOS reference bundles (INIX-123), arm64_32 selector stubs in lld (INIX-140, worked around by the flag helper).
- Not done here: `sendMessage` needs both sides reachable, `transferFile` needs a real file URL on the receiving side; neither was run. The shim `compiler_rt_shim.c` (INIX-028) supplies `__isPlatformVersionAtLeast`; this build does not use the INIX-116 runtime.

## 6. Reproduce

`python3 -I scripts/watch-companion/selftest.py` (offline, seconds; also in `ci.yml`) checks sources, builds synthetic bundles for both families and modes, applies 31 bundle and source mutants, and checks the committed evidence. Codec tests: `cd examples/shared-core && swift test`. Full run (about 8 minutes):

`systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 3000 nice -n19 python3 -I scripts/watch-companion/build.py --data DATA --work WORK --repo REPO --out docs/research/evidence/inix-036-evidence.json`

`--out` refuses a dirty tree, so the record names a committed revision. Coverage: the `watch_companion` block of `examples/shared-core/coverage.json`, checked by `scripts/coverage/validate.py` (9 mutants in `--self-test`).


## 10.INIX-565: why `control-objc-nostubs-arm64_32` failed on this host, and the batches with watch artefacts

**Cause: a stale `INIX_LLD_ARM64E`, not the host.** arm64_32 links use the patched lld named by `INIX_LLD_ARM64E` (`scripts/lib/lld_path.py`, INIX-418); every other target uses the prebuilt one. On 2026-10-29 a session of 10.INIX-546 built that lld under `/var/tmp/inix-546/lld`, kept the variable in its environment and then deleted the directory. From then on every arm64_32 link ran `clang --ld-path=<missing file>` and failed with `invalid linker name in argument '--ld-path=...'` (reproduced: the same clang line with a missing path prints exactly that). The watch device binary `CompanionWatch` was never produced, `ctl-objc-nostubs-link` (the control that links with the stubs left out) returned non-zero, and `watch-companion-run` and `watchos-lab-run` reported `control-objc-nostubs-arm64_32: false`. The same cell run again with a valid lld passes, on `main` and on the older commit 046598e4 (so the 5.INIX-518 pin move did not matter). Sixty repeated links of the probe with the valid lld all succeeded, so there is no flakiness.

Fix: `ld64_lld` now refuses a path that is not an executable file with a message that names the variable and the rebuild command, and `scripts/lib/selftest.py` covers it, so a stale path no longer looks like a failed link control.

### Batches with the watch artefacts

Built on Linux with the pinned inputs (cells `ios-ext-run`, `tvos-lab-run`, `visionos-lab-run`, `macos-lab-run`, `watchos-lab-run`, `watch-companion-run`, all pass) and `nested-store/build.py` with the real Dynacom identity: all 19 variants build, including `companion`, `watchonly-stub`, `watchonly`, `watchonly-plain`, `watchonly-indep` and the `pair-*` simulator IPAs. Carried as assets of draft releases (deleted afterwards) to the codesign-verify workflows and `xcode-bundles-oracle.yml` on the Xcode 26 and the Xcode 27 job. Results are in the table at the end of this section.

| Scope | Xcode 27 run | Xcode 26 run | Comparison |
|---|---|---|---|
| `nested-inix-286` (all artefacts incl. watch) | 41002393724 | 41002406301 | altool verdicts identical on both: companion, ios-ext, tvos, visionos, watchonly-stub VALID; macos REFUSED (1 error); watchonly, watchonly-plain, watchonly-indep REFUSED for both `-t watchos` and `-t ios`. Each job exits 1 on the REFUSED rows as before. |
| `pair-inix-179` | 41002397035 cancelled in "Install the pair" | 41002409433 cancelled in the same step | the same on both; the pair install does not finish inside the job |
| `watchvision-inix-267` | 41002400038 failed | 41002412387 failed | the same summary on both: `watchos-only` met, `visionos` not met |
| `compare-inix-268` (companion, watchonly, visionos IPAs) | 41002403148 success | 41002415242 success | Linux-signed against Apple-resigned: 75 (companion), 53 (watchonly) and 23 (visionos) differing fields on both Xcodes, and the same field set per package |
