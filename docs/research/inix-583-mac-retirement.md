# INIX-583: plan to switch off the Mac runners

Date 2026-10-31. Base: origin/main at `3a9db8a7`. Open rows were read from board PR #593 (branch `board-20261031a`) and the coordinator hand-off, because rows 561 to 583 are not yet on main. No Mac run was dispatched and no build was run for this row. Every claim below comes from a workflow file, a committed document, `gh run list`, or a public source named in section 7.

Owner goal: no Mac hardware at all. Every build, check and test runs in a Linux container.

**Status 2026-11-05 (9.INIX-595):** the repo side is done in `inix-595-mac-switch-off.md`. 30 Mac workflows are deleted; 14 stay for lanes with no Linux run yet (tvOS, watchOS, visionOS and macOS runtime, WatchConnectivity, arm64e PAC execution, live Gatekeeper and Rosetta, RealityKit, `-exportArchive`), held by `scripts/ci/no_mac_runners.py`. The runners themselves are switched off by the coordinator.

## 0. Summary

- **REFERENCE (Xcode output to compare against): can leave the Mac.** Most fixtures are already committed and checked by Linux CI. One last capture batch is still needed, plus wiring for the comparers that are not in CI yet. After that, a new Xcode release is handled by reading Apple's binaries from the public Cirrus image on Linux, as INIX-580 did. Proposed switch-off: **2026-11-10**.
- **VERDICT (Apple's checks): mostly leaves the Mac.** Notarisation and App Store Connect upload already run from Linux and are Apple's own verdicts. Committed Apple verdicts can then calibrate the Linux verifiers. Gatekeeper's live decision and AMFI cannot be reproduced. They only appear when an app runs, so they move to RUNTIME. Proposed switch-off: **2026-11-07**.
- **RUNTIME (simulators, launches, UI tests, Metal on GPU, watch pairing): replacement in progress (INIX-596 to 598).** No existing project runs Apple's simulator runtimes, macOS apps or Metal on x86 Linux, and the project's own negative results stand (INIX-046, 047, 048, 054, 081, 441). That is why iNIX builds the replacement itself:
  - INIX-596: Darwin user space for arm64 on Linux, through a Mach-O loader plus syscall and Mach translation.
  - INIX-597: the iOS simulator runtime and XCTest, built on 596.
  - INIX-598: Metal execution through AIR, SPIR-V and Vulkan.

  Owner direction (2026-10-31): the Mac runners are replaced completely, runtime included. No class is Apple-only, and runtime evidence is not dropped. The static launch-readiness checks (INIX-593) are an early gate on the way, not the replacement. Switch-off date: **TBD until INIX-596's first gate reports**.

Earliest date when no iNIX job runs on Mac hardware: **TBD**, set by INIX-596's first gate. The Mac runners stay on until 595 has merged, and 595 waits for 597 and 598.

## 1. Inventory

### 1.1 Runner labels

- Xcode 26: `runs-on: mac-vm-apple`, in 62 jobs. This is the ARC scale set of ephemeral macOS VM pods. cluster-89 also names it `[legacy-mac-runner]`.
- Xcode 27: `runs-on: [apple-builder, apple-xcode27]`, in 47 jobs. Xcode 27.0 (27A266a) runs on a macOS 26.5 VM.
- The Linux pools are `k3s-runners` and `k3s-org-main`. These serve `ci.yml`, `secret-scan.yml`, `release.yml` and `xcode-intake.yml`, and no job in them touches a Mac.
- Every Mac workflow is `workflow_dispatch` only. None runs on pull requests, so no merge gate depends on a Mac today.

### 1.2 Mac workflows, jobs and scopes

The class is R (reference), V (verdict) or X (runtime). A mixed job lists every class.

| Workflow | Jobs (Xcode 26 / Xcode 27 twin) | Scopes, suites or modes | Class |
|---|---|---|---|
| `actool-oracle.yml` | 31 / 31: actool, watch141, slot378, vision149/310/311/440, atlas233/383, payload234, texture237/460, deepmap470, radiosity239, tvos240, corpus552, vimage389, symbols122/122b, icon497/503/509/527/542, sweep379 (X27 only), probe | `scope` input, `groups` | R. Exceptions: payload234, radiosity239 and tvos240 load cars in CoreUI, and tvos240 does so on a tvOS simulator, which makes them R plus X. icon509/527/542 dump RenderBox state at run time (R plus introspection). |
| `apple-tools-oracle.yml` | 9 / 8: apple-tools, coredata-hash, mapc-lab, texture, texture-probe, texture-trace, texture-lab27, preview556 (both) | `mode`: tools, the coredata labs (coredata, vinfo, dictlab, taglab, cfplist, momctrace, omo, omo2, omo3, mom4, mom5, mom6, momc, momcdis), mapclab, texture, texture-probe, texture-trace, texture-lab-{gamma,mips,enc,hdr}, preview556 | R. The labs add lldb disassembly. |
| `appshortcuts-ssu-oracle.yml` | 3 / 3: build-and-print, locales, entities | `variants`, `entities`, `training` | R |
| `ib-oracle.yml` | ibtool / ibtool27 | `variants`: tvos-diag, nib-load | R. nib-load loads the nibs in AppKit/UIKit, which makes it R plus X. |
| `xcodebuild-oracle.yml` | 7 / 5: show-build-settings, run-path, corpus, multi537 (X27), watch553, link557, fixtures555 | `suite` | R |
| `xcode-bundles-oracle.yml` | 3 / 0: build-manifest, export-ipa, compare | `scope`: bundles, debugdylib, appintents-ext, export-inix-344, compare-inix-268 | R. compare-inix-268 compares against Linux-signed IPAs. |
| `xcode-dt-macos-oracle.yml` | dt-keys / none | none | R |
| `reality-oracle.yml` | realitytool / none | `developer_dir` | R plus X: it compiles the input, then loads it in RealityKit. |
| `hfsdmg-hdiutil.yml` | hdiutil / none | none | V: hdiutil verify and fsck_hfs on Linux-written DMGs. |
| `codesign-verify.yml` | 7 / 2: codesign, real-identity, nested-bundles, sim-pair, accept, sim-watchvision, identity-xcode26; x1-xcode27, identity-xcode27 | `scope`: '' (253), lab-357, restricted-298, package-219, fat-355, real-356, constraints-300, query-393, seal-228, slots-398, nouuid-411, array-404, real-220, arm64e-x1-235, repro-218, nested-286, pair-179, arm64e-pac-206, accept-263, watchvision-267, pair-178, wc-435, arm64e-swift-448, x1-419, identity-559 | V for most scopes. X for pair-178/179, wc-435, watchvision-267, accept-263 (simulator part), arm64e-pac-206 and arm64e-swift-448 (they run binaries). R for repro-218, x1-419 and arm64e-x1-235. |
| `gatekeeper.yml` | gatekeeper / gatekeeper-xcode27 | `enforce`, `probe`, `rosetta` | V (spctl, stapler) plus X (first launch, Rosetta) |
| `xctest-oracle.yml` | xctest-oracle / xctest-oracle27 | `script`: any script. It is used as a general Mac carrier: oracle_run.sh, runner_reference.sh, runner_oracle.sh, oracle27*.sh, oracle5xx.sh, ext-run/oracle.sh, metal-wine/load533.sh | X for test runs, Metal load and Catalyst launch. R when the script only captures (runner_reference). |
| `runtime-sim.yml` | runtime-sim / runtime-sim-27, diag-466, wc-order | `only` cells, xctest, xctest_runners, sign508, wc_order, aqua, diag466, loopback466, boot_args | X |
| `vm-runtime.yml` | vm-runtime / none | none | X: sanitiser, coverage and back-deploy binaries, plus Metal, Core Data and Core ML loads on the paravirtual GPU |
| `install-sim.yml` | install-sim / none | none | X |

Indirect Mac use: `xcode-intake.yml` and `xcode-intake-beta.yml` run on Linux. With `ref` set, `scripts/intake/oracles.py` dispatches the 15-run Mac batch in `scripts/intake/oracles.json`, which covers actool (5 scopes), ibtool, apple-tools, App Intents, signing (2 scopes), gatekeeper, xcodebuild settings, xcode-bundles, xctest and runtime-sim. `inix-059-architecture.md` section 1.2 calls this batch "a permanent maintenance input". It is the main thing this plan removes.

Dispatch volume since 2026-10-24: `gh run list --event workflow_dispatch` shows about 400 Mac runs. The largest users are actool-oracle (527: 24, 521: 16, 542: 13), xctest-oracle (547: 18, 526: 16, 544: 11), apple-tools-oracle (528: 17, 519: 16), xcodebuild-oracle (567: 16) and codesign-verify (546: 15, 564: 10).

### 1.3 Open rows and PRs that still dispatch Mac runs

Queued or running on 2026-10-31 (`gh run list --status queued|in_progress`):
- Branches 581, 580, 578, 567, 567a, 568, 579.
- codesign-verify on 573 and on 576-run.
- actool-oracle on 563b.
- xcodebuild-oracle on 575.

Open rows that depend on Mac runs. In-progress status is taken from board PR #593.

| Row | Mac use | Class | What happens at switch-off |
|---|---|---|---|
| 4.INIX-504, 7.INIX-493 | actool cars, tvOS and visionOS | R | Finish against committed oracles. Re-fit from disassembly if needed. |
| 10.INIX-531 | intake batch, X27 twins | R, V | Replaced by INIX-586. |
| 2.INIX-539 | tvOS and watchOS UITests on simulators | X | Stops at switch-off. Results stay as dated evidence. |
| INIX-540, 10.INIX-543, INIX-547 | Metal oracle and GPU load (xctest-oracle carrier) | R, X | The oracle part is committed (`inix-530`, `inix-532`). The GPU load is runtime. |
| 10.INIX-546 | X27 twin compare | R | Folds into INIX-585. |
| 4.INIX-554, 3.INIX-568, 3.INIX-567/567a, 3.INIX-570, 3.INIX-571, 4.INIX-574, INIX-575 | xcodebuild/ibtool/actool corpus oracles | R | Final capture in INIX-585. |
| 5.INIX-560, 5.INIX-566, 4.INIX-569 | CSI writer and actool forms | R | As above. Refused forms stay refused unless disassembly resolves them. |
| 11.INIX-559, 11.INIX-573, 10.INIX-564, 10.INIX-578 | identity-signed codesign verdicts, launch on simulators | V, X | Verdicts frozen in INIX-590. Launches are runtime. |
| 10.INIX-565, 10.INIX-576 | pair install, watch companion | X | Runtime. |
| 4.INIX-562, 577, 579, 580, 581, 582 | TextureConverter lab captures | R | INIX-580 already works from the binary. INIX-584 (existing row, assigned by the coordinator) makes the texture checks Mac-free: it commits fixtures and reads the Cirrus binaries. |
| 4.INIX-563 / 563b | Icon Composer RenderBox GPU passes | R plus introspection | **At risk.** The glass render runs on the GPU in RenderBox. Without a Mac, layered icons stay refused unless disassembly is enough. |
| 5.INIX-572, 3.INIX-556 | preview macro expansion | R | Committed in `examples/previews-kit/expected/xcode2{6,7}`. A CI check is missing. |
| 4.INIX-427, 8.INIX-434, 7.INIX-436, 10.INIX-485, 10.INIX-507, 10.INIX-514, 9.INIX-048, 9.INIX-049 (blocked or parked) | old-OS host, physical iPhone, physical Watch, visionOS audio in the VM, foreground macOS session, visionOS tests, Linux macOS guest | X | Today these need Apple hardware. 595 re-scopes them onto the Linux runtime (596, 597). |
| 5.INIX-453 (blocked) | waits for a 27.2 Cirrus image | none | Not a Mac use. Unaffected. |

## 2. REFERENCE class

### 2.1 What exists

The Mac jobs never commit their own output. A worker extracts the output from the log or artifact and commits it under `examples/*` or `docs/research/artifacts/inix-NNN/`. Linux CI reads these files through the offline cells of `scripts/runner/manifest.json`, which `ci.yml` runs as `run.py run --mode offline`. The main fixture sets:

- **actool:**
  - Oracles: `examples/asset-oracle` (860 files, X26) and `examples/asset-oracle-xcode27` (1909, X27).
  - Inputs: `examples/asset-fixtures`.
  - Checked by `assets-selftest(-xcode27)`, `assets-parity141`, `assets-atlas-selftest`, `tvcar-selftest`, `assets-visioncar-selftest`, `assets-texturecar-selftest`, `assets-vtexture-selftest`, `assets-compare552(-xcode27)` and `assets-icon503-selftest`.
- **symbols:** `examples/symbols-oracle` (709 files), checked by `swiftbuild-standins-selftest122`.
- **apple-tools:**
  - Metal and Core Data oracles: `artifacts/inix-021`, `inix-127`, `inix-519/oracle-xcode27`, `inix-530`, `inix-532` and `examples/appletools-wide-fixtures` (945 files).
  - Lab outputs: `inix-392`.
  - Texture: `inix-428` and `inix-528/oracle{,-xcode27}`.
  - Checked by `appletools-selftest`, `appletools-bitcode-selftest`, `metal-wine-*`, `texture-native-tc27` and `assets-texture-probe528`.
- **TextureConverter labs:** `inix-545/oracle-xcode27/lab-*` (653 files). `lab_compare.py` is not in CI yet. Existing row INIX-584 covers this, with the rest of the texture checks.
- **ibtool:**
  - Oracles: `inix-019`, `119`, `462`, `475`, `476`, `519` (X26 and X27, 1828 files) and `551`.
  - Checked by `ib-selftest`: 459 of 461 nibs byte-equal in both Xcode modes.
- **App Intents:** `scripts/appintents/fixtures/` (425 files), checked by `appintents-selftest` and `appintents-ext-selftest`. The SSU byte check runs only when `INIX_SSU_RESOURCES` points at Xcode's SiriSSUKitModel resources. Those resources are in the Cirrus image.
- **xcodebuild:**
  - `examples/xcodeproj-fixtures/oracle`, `evidence/inix-561/runpath-xcode2{6,7}.json`, `inix-537`, `inix-553`, `inix-555` and `inix-557`.
  - Checked by the `xcodeproj-*` selftests.
- **DT keys:** `examples/xcode-dt-oracle/xcode-26.0-dt-keys.json` (Xcode 26 only).
- **XCTest runner:** `examples/xctest-runner-ref/expected.xctestrun`.
- **DMG:** `artifacts/inix-207` with `hfsdmg-hdiutil-results`.

### 2.2 What is missing

1. **Raw captures not committed:**
   - corpus `-showBuildSettings`. Only compare outputs are committed.
   - watch553 logs, which sit in `.data`, outside the repo.
   - xcode-bundles `bundles` manifests, which exist only in logs.
   - Xcode 27 DT keys, never captured.
   - debugdylib, captured but read by no script.
2. **Comparers not in CI:**
   - `compare_240.py`, `compare_symbols_497.py`, `collect_497.py`
   - `scripts/texture-native/lab_compare.py` (texture: existing INIX-584)
   - `builtins_compare.py`, `corpus_compare`
   - `compare_coreui_234/237/239.py`, `coreui_tvsim.py`
   - `scripts/apple-macros/expand556.sh`
3. **Oracles that run Apple code on new Linux output.** A frozen fixture cannot replace them, because they answer a question about input that did not exist when the fixture was taken:
   - payload234 and radiosity239: assetutil and CoreUI over the Linux cars.
   - tvos240: CoreUI on a tvOS simulator.
   - ib nib-load.
   - appintents-ext: Apple's metadata processor on Linux-linked binaries.
   - reality-oracle: realitytool, then RealityKit load.
   - hfsdmg: hdiutil and fsck_hfs.
   - export-344 and compare-268.
   - repro-218.
4. **Per-release re-fit.** The writers fail closed on unknown Xcode versions. Today the intake batch re-captures outputs on the Mac for every Xcode release.
5. **Introspection.** icon509, icon527 and icon542 dump RenderBox display lists and GPU colour output. The coredata labs and mapclab single-step Apple code in lldb.

### 2.3 Replacement path

- **Items 1 and 2:** commit the outputs in one last capture batch and wire the comparers in (new INIX-585). This is the last planned Mac use.
- **Item 4:** read the binaries instead of their output (new INIX-586 and 587). The pieces exist:
  - `scripts/sdk/lazy_sdks.py` pulls only the image layers it needs from `ghcr.io/cirruslabs/macos-tahoe-xcode`.
  - `xcode_files.py ls|get` fetches any file from `Xcode_27.app`.
  - `dyldcache.py` maps and dumps dylibs from the Preboot cryptex.
  - `scripts/intake/fetch.py` hashes tool bundles per component (actool, ibtool, momc, mapc, coremlc, App Intents, signing, Swift Build, LLVM).

  INIX-580 used this to take TextureConverter and libm `powf` apart with llvm-objdump. It reached 68 of 69 fixtures equal, 0 refused and 1 without an oracle, with nothing run on a Mac. INIX-238 (CoreUI), 402 (CoreData/CF), 479 (vImage) and 509 (IconRendering) did the same. What is missing:
  - a single extract-and-disassemble-and-diff tool;
  - ictool/IconRendering, CoreUI, realitytool and xcstringstool in `fetch.py` COMPONENTS (TextureConverter is covered by existing INIX-584);
  - an intake policy: if a component's hash did not change, the fixtures still hold. If it did, the writers refuse that Xcode version until it is re-fitted from the binary.
- **Item 3:** fixtures cover regressions only. A writer change can no longer be shown to load in Apple's code. Linux readers give self-consistency (new INIX-589):
  - a CSI/car reader in place of assetutil;
  - a NIBArchive decoder in place of nib-load;
  - `fsck.hfsplus` from hfsprogs in place of fsck_hfs;
  - the existing App Intents stand-in.

  A Linux runner for Apple's arm64 command-line tools would close the gap properly. INIX-596 builds it (it absorbs INIX-588). No such runner exists today: Darling runs x86_64 and i386 Mach-O only, and every Xcode tool is arm64 (63 of 63 files, INIX-046). It is a go/no-go study, not something to plan on.
- **Item 5:** disassembly from the Cirrus image already replaced lldb for CoreData/CF (INIX-402) and vImage (INIX-479). The RenderBox GPU passes cannot be read this way. Their CPU port is partial (INIX-542). Layered Icon Composer icons stay refused if INIX-563 does not finish before the Mac goes.

**Remaining risk.** After switch-off, every new Apple format behaviour comes from disassembly alone. A wrong reading is not caught until a user's build fails on Apple's side, for example at App Store Connect processing. Failing closed on unknown tool hashes keeps this safe but slows support for new Xcode releases.

## 3. VERDICT class

| Apple check (where it runs today) | Linux candidate | What the candidate proves | Gap that remains |
|---|---|---|---|
| `codesign --verify --deep --strict`, `-dvv` (codesign-verify '' 253, lab-357, restricted-298, package-219, nested-286, identity-559) | `rcodesign verify`, `scripts/signing/adhoc.py`, `suite.py` (identity, CMS, 183 tamper cases) | Structural validity: page hashes, special slots, nested seals, CMS chain against the committed Apple roots. Today `suite.py` is "partial" because Apple never ran it. | Apple's verdict on **new** fixture shapes. Fix: freeze Apple's verdict on every committed fixture and tamper case as a fixture, and require the Linux verifier to agree on all of them (INIX-590). |
| Constraint validator (constraints-300, query-393, array-404) | `constraint-oracle.json` (230 cases, 369 verdicts) and the stand-in | Grammar parity on the recorded cases | The `$query` grammar is unknown, so the stand-in refuses it. That stays refused. |
| Stand-in layout parity (seal-228, slots-398, nouuid-411, fat-355, real-356) | Committed logs, `inix-355` refusals | Byte and layout parity on the recorded cases | rcodesign cannot sign fat64 or hidden-arm64, which stay refused. |
| `altool --validate-app` (real-220, accept-263, nested-286) | **App Store Connect API upload to processing** (`scripts/asc-upload/owner_upload.py`). This is already done from Linux for iOS, tvOS, visionOS and macOS: builds 417760, 417776 and 417801 reached VALID (INIX-273). | Apple's server-side validation, which is stricter than altool's local check | Each check uses a build number in a real app record. It runs owner-approved, outside CI. Apple's Linux Transporter reports "Unable to perform software analysis on Linux" for app binaries (fastlane #14349), so Transporter is not a validate-only substitute. |
| Notarisation (gatekeeper.yml prerequisite) | `rcodesign sign --for-notarization` and `rcodesign notary-submit --wait --staple`, already done from Linux (INIX-269): zip and dmg Accepted, tickets stapled | Apple's notary service verdict on Developer ID signing, hardened runtime and malware scan | It runs from the owner's script with the shared Developer ID p12, not in CI. The pkg is not covered because there is no Developer ID Installer certificate. Running it in CI would put that identity in CI secrets, which the owner must decide (section 6). |
| `spctl --assess`, `stapler validate` (gatekeeper.yml) | A static Linux check: Developer ID chain, notary Accepted, stapled ticket present and matching the cdhash (INIX-591) | The inputs Gatekeeper decides on | syspolicyd's live decision, translocation and the first-launch prompt. These are runtime (section 4). |
| AMFI (sign508, and indirectly every launch) | A static rule set in `scripts/xctest/linux_sign.py` (ad hoc plus restricted entitlements is refused, INIX-508), extended in INIX-593 | Known AMFI refusal rules | Unknown AMFI rules only show at launch, which is runtime. |
| hdiutil verify, fsck_hfs (hfsdmg-hdiutil) | `check_results.py` hashes, plus `fsck.hfsplus` (INIX-589) | Volume consistency on Linux | Apple's own HFS+ checker is not available. |

Verdict class result: notarisation and App Store Connect processing are Apple's own verdicts, and both are already reachable from Linux. The local codesign verdict is replaced by committed Apple verdicts plus Linux verifiers. What cannot leave the Mac is anything that only happens when macOS runs the app: Gatekeeper's live decision and AMFI.

## 4. RUNTIME class

### 4.1 What runs today

- runtime-sim cells on iOS, tvOS and watchOS 26.0 and 27.0 simulators.
- A native macOS lifecycle cell.
- XCTest, Swift Testing and XCUITest runners on iOS, tvOS, watchOS and macOS. The macOS runner cannot foreground apps: INIX-507.
- WatchConnectivity on paired simulators (pair-178/179, wc-435, wc_order). `transferUserInfo` and `transferFile` deliver 0 of 6 even for Xcode-built pairs.
- Metal: 70 Linux-written metallibs per release load and dispatch on the macOS paravirtual GPU and on the iOS and tvOS simulators (INIX-533). Mesh draws segfault even with Xcode's own library.
- The Catalyst app launches.
- Gatekeeper first launch.
- The x86_64 slice runs under Rosetta (INIX-523).
- arm64e PAC binaries run (206, 448).
- Sanitiser, coverage and back-deploy binaries run (vm-runtime, INIX-245).
- visionOS is parked: backboardd aborts in PHASE audio (INIX-435, 485).

### 4.2 Linux-container options, assessed

| Option | Status | Can it run iNIX runtime checks? | Licence |
|---|---|---|---|
| Darling | Active upstream, release 0.1.20260222. Runs many command-line tools. Most GUI apps do not run. Ships x86_64 and i386 only, with no CPU emulation. | **No.** Xcode 26/27 tools and the iOS 26/27 simulator runtimes are arm64 only: 63 of 63 tool files (INIX-046), and 12,901 runtime Mach-O files across iOS 26.0 to 27.1 with no x86_64 or i386 slice (INIX-441). CoreSimulator, launchd_sim and dyld_sim need the host's Mach, XPC and CoreSimulator (INIX-054). Darling needs a setuid root helper, which breaks R1. | Darling itself is GPL. Running Apple's binaries on it is still governed by Apple's licences. |
| x86 macOS guest under QEMU/KVM (legacy-mac-vm style) | Works for older x86 macOS releases in the community | **No for Xcode 27.** Apple's Xcode 27 release notes say it installs and runs only on Apple silicon. iOS 27 simulators have no x86_64 runtime: Apple forum thread 837071 reports none in betas 1 and 2, and INIX-441 found no x86 slice in the 27.1 runtime. A macOS 26 x86 guest with Xcode 26 would cover only the old lane. It also needs KVM, which breaks R1. | The macOS licence allows virtual copies only on Apple-branded hardware. A macOS guest on non-Apple hardware breaks it. |
| arm64 macOS guest under QEMU TCG on x86 | Upstream `vmapple` builds only with HVF (macOS hosts). Local QEMU 11.0.3 has no vmapple machine. AVPBooter and auxiliary storage are missing (INIX-047, 048). The only non-Apple boot report is on an ARM KVM host, not reproduced (INIX-047). | **No.** No x86 boot exists to build on. TCG speed is unmeasured and would be far slower than the Mac. | As above: Apple-branded hardware only. |
| Linux-built restore and bootstrap (INIX-080, 081) | Apple's TSS signed a Linux-built request. Nothing runs VirtualMac2,1 on x86. | **No.** INIX-081 recommends not pursuing it. | As above |
| iOS device emulation in QEMU (qemu-t8030, ChefKiss Inferno) | iPhone 11 on iOS 14.0 beta 5 only. Boot reports are partial: the Apple logo, then stalls. qemu-t8030 has had no push since 2022-10-22. | **No.** There is no iOS 26/27, no tvOS, watchOS or macOS, no way to install development-signed apps, and no XCTest. It is research-grade. | It needs Apple firmware outside Apple's terms. |
| Apple simulator runtimes off macOS | No public project runs them. | **No.** The runtimes are macOS processes on the host XNU kernel. | |
| Metal on a non-Apple GPU | No public implementation of Apple's Metal runtime on Linux GPUs. iNIX's Linux side writes and validates AIR and metallib files offline (INIX-530 to 535). | **No** runtime load or draw. Offline structural validation only. | |
| Cloud device farms (AWS Device Farm, BrowserStack, Firebase Test Lab, similar) | Real iPhones and iPads hosted on the vendor's Macs | Partly: iOS and iPadOS device runs, some XCUITest. Not checked here for tvOS, watchOS or macOS coverage. | Allowed by the vendor's terms. **It is still Mac and Apple hardware**, run by someone else, and not a Linux container. It fails the owner's goal as stated. |
| Hosted virtual iOS devices on ARM servers (for example Corellium) | Commercial. Runs iOS on ARM server hardware, not Macs. Support for iOS 26/27, tvOS and watchOS was **not verified** for this row. | Possibly iOS-only runtime without a Mac. It is a remote service, not a Linux container on our hosts. | Commercial licence and cost. Needs an owner decision. |

### 4.3 Conclusion for runtime: replacement in progress

No existing option runs Apple's runtime inside our Linux containers. The facts stand:
- the code is arm64-only Darwin user space on an XNU host;
- Xcode 27 runs only on Apple silicon;
- macOS virtualisation is licensed only on Apple-branded hardware, which rules out a macOS guest.

No project does what is needed, so iNIX builds it. Owner direction (2026-10-31): runtime moves to Linux as well. Runtime evidence is not dropped, and nothing is left as Apple-only. Three rows carry the work (section 6). Workers are already on 596 and 598.

- **INIX-596, Darwin user space for arm64 on Linux.**
  - A Mach-O loader and dyld-compatible binding.
  - Translation of BSD syscalls and Mach traps and messages onto Linux.
  - arm64 code runs under TCG on the x86 hosts.
  - This is a guest-free route: Apple's user-space binaries run on a Linux kernel, with no macOS kernel or VM.
  - It also runs Apple's command-line tools (assetutil, CoreUI, ibtool, appintentsmetadataprocessor), so it absorbs the INIX-588 study and later the input-dependent oracles of section 2.2.
- **INIX-597, iOS simulator runtime and XCTest on Linux, on top of 596.**
  - The simulator runtime's launchd_sim, dyld_sim and frameworks.
  - App install and launch.
  - XCTest and XCUITest runners.
- **INIX-598, Metal execution on Linux.**
  - Lower AIR to SPIR-V and run it on Vulkan.
  - This executes the Linux-written metallibs, replacing load533 and the vm-runtime Metal checks.

INIX-593 still adds static **launch-readiness** checks, as an early gate that does not wait for 596:
- every `LC_LOAD_DYLIB` and bound symbol resolves against the SDK `.tbd` files for the deployment target;
- entitlements agree with the profile;
- the known AMFI rules hold;
- the Info.plist keys needed to launch are present;
- each metallib passes the Linux AIR validator.

These checks are not a runtime pass, and TASKS.md already forbids counting them as one.

Risk is high for all three rows. Nothing comparable exists publicly. The licence position of running Apple's user-space binaries outside Apple hardware must be recorded in INIX-596. TASKS.md puts licensing outside this investigation, but it is still a dependency to record.

## 5. Table: use, class, Linux replacement, row, effort, risk

Effort is in worker-days and is estimated, not measured. Risk means the chance that the replacement does not hold.

| Use | Class | Linux replacement | Row | Effort | Risk |
|---|---|---|---|---|---|
| actool scopes (all, watch141, slot378, vision*, atlas*, texture*, deepmap470, sweep379, corpus552, symbols122/b, icon497/503) | R | Committed `asset-oracle*`, `symbols-oracle`. Per-release re-fit from Cirrus binaries. | existing 504, 493, 560, 566, 569 finish. New 585, 586, 587. | 2 (in 585) | Medium: refused forms stay refused. |
| actool payload234, radiosity239, tvos240 (CoreUI) | R+X | Linux CSI reader. Committed CoreUI JSON. | new 589 | 2 | Medium: self-consistency only. |
| actool icon509/527/542 (RenderBox) | R introspection | Cirrus disassembly of IconRendering. Otherwise refuse layered icons. | existing 563 (finish before switch-off) | done by 563, or 0 | **High**: GPU path. |
| apple-tools texture, texture-probe, texture-trace, texture-lab-*; actool texture237/460 | R | Committed fixtures. TextureConverter read from the Cirrus image (580). `lab_compare.py` in CI. | **existing 584**, plus 580, 581, 582 | (in 584) | Low |
| apple-tools tools, Metal, coredata, mapclab | R | Committed oracles. Cirrus/dyld-cache disassembly (402, 479). | new 585 | 1 | Low |
| apple-tools preview556 | R | Committed `previews-kit/expected`. `expand556.sh` in CI. | new 585 | 0.5 | Low |
| appshortcuts-ssu | R | Committed fixtures. `INIX_SSU_RESOURCES` from the Cirrus image in CI. | new 585 | 0.5 | Low |
| ib-oracle ibtool, tvos-diag | R | Committed `inix-519`, `inix-551` (459 of 461 equal) | existing 551, 570 | 0 | Low |
| ib-oracle nib-load | R+X | NIBArchive decoder self-check | new 589 | 1.5 | Medium |
| xcodebuild settings, run-path, fixtures555, link557, multi537 | R | Committed expected JSON. Cirrus platform plists (INIX-561). | new 585 (commit raw corpus and watch553 captures) | 1 | Low |
| xcode-bundles bundles, debugdylib, appintents-ext, export-344, compare-268 | R | Commit the manifests. Wire debugdylib. App Intents stand-in. | new 585 | 1 | Medium: export-344 has no replacement and stays unverified. |
| xcode-dt-macos | R | One last Xcode 27 capture, then Cirrus `Info.plist` reading | new 585 | 0.5 | Low |
| reality-oracle | R+X | No Linux realitytool. Committed USDZ checks only. | none: stays unverified | 0 | High (accepted loss) |
| hfsdmg-hdiutil | V | `check_results.py` plus `fsck.hfsplus` | new 589 | 0.5 | Low |
| intake Mac batch (`oracles.json`) | R, V, X | Tool-hash gating, binary diff, fail-closed policy | new 586, 587 | 7 | Medium |
| codesign-verify verdict scopes | V | Frozen Apple verdict corpus. rcodesign, `adhoc.py`, `suite.py` must agree. | new 590. Existing 559, 573 finish. | 3 | Low |
| codesign constraints-300, query-393, array-404 | V | `constraint-oracle.json` | new 590 | 0.5 | Low (`$query` stays refused) |
| altool validate (real-220, accept-263, nested-286) | V | App Store Connect upload to processing (INIX-273 flow) | new 592 | 2 | Low technically. Account use is owner-gated. |
| Notarisation | V | `rcodesign notary-submit` (INIX-269) | new 591 (CI or owner-run) | 1 | Low |
| gatekeeper assess | V | Static Developer ID, notary and ticket check | new 591 | 1 | Medium: no live syspolicyd. |
| gatekeeper launch, Rosetta | X | Launch path of the macOS app on the Darwin user space | new 596 | in 596 | High: replacement in progress |
| runtime-sim, install-sim, vm-runtime, xctest-oracle runs, sim-pair, accept (simulator part), sim-watchvision, wc-order, diag466 | X | Simulator runtime and XCTest on the Darwin user space. Static launch-readiness checks as the early gate. | new 596, 597; 593 | 597 TBD, 593: 5 | High: replacement in progress |
| Metal GPU load (load533) | X | AIR to SPIR-V to Vulkan execution. AIR validator (530 to 535) as the early gate. | new 598; 593 | 598 TBD | High: replacement in progress |
| arm64e-pac-206, arm64e-swift-448 execution | X | Execution under 596 (TCG covers PAuth). Static fixup and PAC checks as the early gate. | new 596; 593 | in 596 | High: replacement in progress |
| repro-218, x1-419, arm64e-x1-235 | R | Committed logs | new 585 | 0.5 | Low |
| Blocked rows 427, 434, 436, 485, 507, 514, 048, 049 | X | Re-scope onto 596 and 597 (old-OS runtimes, visionOS, foreground sessions). Physical-device rows (434, 436) are re-scoped to simulated devices. | 595 re-scopes | 0 | High |
| Retire workflows, oracle batch and Mac pools | all | | new 595 | 2 | Low |

## 6. New rows

Numbered from INIX-585. INIX-584 already exists: it makes the texture checks Mac-free by committing fixtures and reading the Cirrus binaries. It is counted above as an existing row, and the new rows leave texture to it. The coordinator adds the new rows to TASKS.md. This PR does not edit TASKS.md.

| ID | Title | Goal | Depends | Effort |
|---|---|---|---|---|
| INIX-585 | Final Mac capture and CI wiring for every reference oracle | One last batch on both Xcodes commits every raw capture still in logs or `.data`: corpus `-showBuildSettings`, watch553 logs, xcode-bundles manifests, Xcode 27 DT keys, debugdylib, repro-218 and x1 logs. Then wire every comparer that is not yet in CI (`compare_240.py`, `compare_symbols_497.py`, `builtins_compare.py`, `corpus_compare`, `compare_coreui_*`, `expand556.sh`, SSU check with Cirrus resources) into offline CI cells. | none | 4 |
| INIX-586 | Mac-free Xcode intake | Replace the `oracles.json` Mac batch with per-component tool-hash gating from the Cirrus image. Add ictool/IconRendering, CoreUI, realitytool and xcstringstool to `fetch.py` COMPONENTS (TextureConverter comes from INIX-584). Writers refuse a new Xcode version whose component hash changed until it is re-fitted. Remove `ref` and the Mac dispatch from `xcode-intake*.yml`. | 585, 587 | 4 |
| INIX-587 | Binary re-fit toolkit | One script on top of `xcode_files.py` and `dyldcache.py`: extract tool X from Xcode N and N+1, disassemble the named functions with llvm-objdump, and diff them. Self-test in CI. Write up the INIX-580 method as the standard way to re-fit. | none | 3 |
| INIX-588 | (absorbed into INIX-596) | Running Apple's arm64 command-line tools on Linux is now part of INIX-596's Darwin user space. No separate row. | | 0 |
| INIX-589 | Linux readers for the input-dependent oracles | CSI/car reader that replays the payload234, radiosity239 and tvos240 CoreUI checks against committed CoreUI JSON. NIBArchive decoder self-check for nib-load. `fsck.hfsplus` cell for the DMG writer. | 585 | 4 |
| INIX-590 | Frozen Apple signing verdict corpus | Commit Apple's codesign, `-dvv`, constraint and spctl answers for every committed signing fixture and tamper case. A CI cell requires rcodesign, `adhoc.py` and `suite.py` to agree with each one. Move `suite.py` from partial to pass where they agree. | 585 | 3 |
| INIX-591 | Notarisation and Gatekeeper inputs from Linux | Static Linux check of Developer ID chain, hardened runtime, notary log Accepted and stapled ticket matching the cdhash. It replaces `spctl --assess` as a verdict input. `notary-submit` stays an owner-run script unless the owner moves the Developer ID identity into CI secrets. | 590 | 2 |
| INIX-592 | App Store Connect processing as the validate step | Replace `altool --validate-app` (real-220, accept-263, nested-286) with the INIX-273 upload-to-processing flow, and parse processing errors into evidence. Document that Transporter on Linux cannot analyse app binaries. | 590 | 2 |
| INIX-593 | Static launch-readiness checks on Linux | Every dylib and symbol resolves against SDK `.tbd` files for the deployment target. Entitlements agree with the profile. Known AMFI rules hold. Launch Info.plist keys are present. Each metallib passes the AIR validator. arm64e fixup and PAC sections are checked. Reported as `static`, never as runtime. | none | 5 |
| INIX-594 | (withdrawn) | It was an owner decision to drop runtime evidence. The owner ruled that runtime is replaced, not dropped, so INIX-596 to 598 replace it. | | 0 |
| INIX-595 | Switch the Mac runners off | Delete the Mac jobs and Mac-only workflows. Remove the `xctest-oracle` carrier. Re-scope the blocked runtime rows (427, 434, 436, 485, 507, 514, 048, 049) onto 596 and 597. Re-scope in-flight rows onto committed fixtures. Ask .cluster to scale `mac-vm-apple` and `apple-xcode27` to zero. | 585 to 587, 589 to 593, 597, 598 | 2 |
| INIX-596 | Darwin user space for arm64 on Linux | Mach-O loader, plus BSD syscall and Mach trap and message translation onto Linux, with arm64 code run under TCG on x86. It runs Apple's command-line tools and macOS apps without a macOS kernel or VM, and absorbs INIX-588. Records the licence position. Worker assigned. | none | TBD at first gate |
| INIX-597 | iOS simulator runtime and XCTest on Linux | On top of 596: launchd_sim, dyld_sim and the simulator runtime frameworks; app install and launch; XCTest, Swift Testing and XCUITest runners. Replaces runtime-sim, install-sim and the xctest-oracle runs. | 596 | TBD |
| INIX-598 | Metal execution on Linux | Lower AIR to SPIR-V and run it on Vulkan. Execute the Linux-written metallibs (the load533 corpus) and compare results with the committed Mac outputs. Worker assigned. | none | TBD at first gate |

Effort for 585 to 587 and 589 to 593: about 29.5 worker-days. INIX-596 to 598 are open research and engineering. Their effort is set when 596's first gate reports.

## 7. Critical path and dates

All dates are ICT. Today is 2026-10-31. These are planning dates, and they assume workers run in parallel, as the board does today.

```
584 (existing, texture) ─────────────────────────────┐
585 (4d, last Mac use) ─┬─ 589 (4d) ───────────────┤
                        ├─ 590 (3d) ─┬─ 591 (2d) ──┤
587 (3d) ───────────────┼─ 586 (4d) ─┼─ 592 (2d) ──┤
593 (5d, early gate) ───┘            │             ├─ 595 (2d)  Mac off
596 (TBD) ── 597 (TBD) ──────────────┴─────────────┤
598 (TBD) ─────────────────────────────────────────┘
```

Critical path: 596, then 597, then 595. Its length is unknown until 596's first gate reports. The reference and verdict work (585, then 586) takes about 10 worker-days and finishes well before then. 587 runs in parallel with 585. The last Mac dispatch for reference capture is when 585's batch completes, about 2026-11-04. The Mac runners stay on for runtime evidence until 597 and 598 replace it.

| Class | Mac no longer needed | Condition | What still runs on the Mac until then |
|---|---|---|---|
| VERDICT | 2026-11-07 | 590, 591 and 592 merged | Gatekeeper's live decision and AMFI move to runtime (596). The pkg notarisation needs a Developer ID Installer certificate. |
| REFERENCE | 2026-11-10 | existing 584, plus new 585, 586, 587 and 589 merged | Nothing. Residual risk: re-fits come from disassembly alone until 596 can run Apple's tools. reality-oracle and export-344 stay unverified until 596. Layered Icon Composer icons stay refused if 563 is not finished. |
| RUNTIME | TBD, set by 596's first gate | 596, 597 and 598 merged; 593 as the early gate | Replacement in progress: simulator launch, XCTest and XCUITest, Metal on GPU, WatchConnectivity, Gatekeeper launch, Rosetta, arm64e PAC execution, visionOS and old-OS back-deploy. |
| All Mac runners off | TBD | 595 merged, after 597 and 598 | The runtime lanes, until then |

## 8. Sources

Project documents:
- `docs/research/inix-046-darling-evaluation.md`
- `inix-047-qemu-arm-emulation.md`
- `inix-048-linux-guest-bootstrap.md`
- `inix-050-compat-decision.md`
- `inix-054-x86-linux-simulator.md`
- `inix-081-linux-restore-client-scope.md`
- `inix-058-verdict.md`
- `inix-059-architecture.md`
- `inix-269-notarisation.md`
- `inix-273-asc-upload-all.md`
- `inix-435-vm-simulator-limits.md`
- `inix-521-xcode-intake.md`
- `inix-533-metal-runtime-load.md`
- `inix-545-native-textureconverter.md` (INIX-580 section, branch `inix-580`)

Scripts and workflows:
- `scripts/intake/oracles.json`
- `scripts/sdk/xcode_files.py`
- `scripts/sdk/dyldcache.py`
- `.github/workflows/*.yml`

Public sources:
- Xcode 27 is Apple-silicon only: Apple Developer Forums [thread 829619](https://origin-devforums.apple.com/forums/thread/829619), quoting the Xcode 27 release notes.
- No x86 iOS 27 simulators in Xcode 27 betas: [thread 837071](https://developer.apple.com/forums/thread/837071).
- Darling status: [darlinghq/darling](https://github.com/darlinghq/darling).
- QEMU vmapple needs HVF: [QEMU vmapple documentation](https://www.qemu.org/docs/master/system/arm/vmapple.html).
- iOS on QEMU: [qemu-t8030 wiki](https://github.com/TrungNguyen1909/qemu-t8030/wiki/Bringing-up-the-emulator) and [The Apple Wiki, QEMUAppleSilicon](https://theapplewiki.com/wiki/QEMUAppleSilicon).
- rcodesign notarisation: [apple-codesign documentation](https://gregoryszorc.com/docs/apple-codesign/main/apple_codesign_rcodesign_notarizing.html).
- Transporter on Linux: [fastlane issue 14349](https://github.com/fastlane/fastlane/issues/14349) and [Apple Developer Forums thread 719443](https://developer.apple.com/forums/thread/719443).
