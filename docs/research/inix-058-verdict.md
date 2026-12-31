# 11.INIX-058: platform and feature verdict

> **Superseded in part by [`docs/PARITY-INVARIANT.md`](../PARITY-INVARIANT.md) (`mo-5l6mu6`) and `mo-03tg72`.**
> Historical snapshot (2026-10-28). Earlier labels in this document that mark non-`x86_64` Apple ARM capabilities as `dropped`, `dropped by the owner`, or `unsupported` are **superseded**: only `macOS x86_64` (and Rosetta) is deferred. Every Apple Silicon / ARM capability stays in scope for `Verified` parity at `>= 1:1` native performance, including Developer ID Installer `.pkg` (un-dropped under `mo-03tg72`), visionOS `.reality` / `reality-assets` (partial, PR #63 / PR #68), and physical-device verification (`Needs Hardware` / yellow, never red `Dropped`).

Date 2026-10-28. Base: origin/main after #509, with the board state of branch `board-20261028b` (#487, not yet merged) as the source of truth for row status. Every claim is read from `TASKS.md` notes, `docs/research/*.md`, `docs/research/*results.json` and `docs/research/evidence/*.json` as committed. Nothing was run for this row. A claim with no citation is marked `unverified`. Rows are taken as done or open per `board-20261028b`. Open PRs at push time: #500 (7.INIX-493, last 2 tvOS renditions) and #505 (7.INIX-501, `pauth-lr`); nothing in this report depends on them.

Goal under test: build, sign and run Apple-platform apps from Linux with no macOS present. The Mac (`mac-vm-apple`, Xcode 26.0 on macOS 26.0; `apple-xcode27`, Xcode 27.0 on macOS 26.5) is an oracle only.

## 0. Vocabulary

| Word | Meaning here |
|---|---|
| demonstrated | The stage ran on x86-64 Linux, the checks are committed, and where an Apple tool or service judges the stage, it accepted the output (run id or PR cited). |
| partial | Demonstrated for the committed fixtures, with named gaps. The gaps are in the Limits column. |
| unsupported | No route exists. Separate from `negative result`. |
| negative result | An investigation ran and found the route closed or blocked. It records what was tried. It is not support, and it is not a defect in iNIX. |
| unverified | No cited run. Never read as a pass. |
| simulator | Run on an Apple simulator on the macOS VM. No physical Apple device ran any iNIX artefact (owner 2026-10-21: iNIX is a build tool, so proof is Apple tool acceptance, not device behaviour). |

## 1. Gaps first

### 1.1 Negative investigation results (route closed, tried and recorded)

| Gap | Result | Evidence |
|---|---|---|
| Run a simulator on x86 Linux | Closed. `launchd_sim_trampoline` has no x86_64 slice; iOS 26.0, 27.0 and 27.1 simulator runtimes hold no x86_64 or i386 slice in 12,901 Mach-O files. Simulator validation stays on the Mac. | 9.INIX-054 #366 (`inix-054-x86-linux-simulator.md`); 9.INIX-441 #415 |
| Darling for Apple's arm64 tools | Closed. Darling ships x86_64 and i386 only; ibtool, momc, mapc, coremlc, intentbuilderc, realitytool and simctl are infeasible. | 9.INIX-046 (`inix-046-darling-evaluation.md`) |
| ARM macOS under QEMU on x86 | Closed. Upstream vmapple needs HVF; local QEMU 11.0.3 is TCG only; TCG with a macOS guest has no evidence. | 9.INIX-047 (`inix-047-qemu-arm-emulation.md`) |
| Linux-only macOS guest bootstrap | Closed. Apple TSS signed a Linux-built request (9.INIX-080, `evidence/inix-080-evidence.json`), so personalisation is not the block. Nothing runs VirtualMac2,1 on x86, and the macOS licence limits VMs to Apple hardware. Row 9.INIX-049 stays blocked. | 9.INIX-048 (`evidence/inix-048-evidence.json`), 9.INIX-081 #433, 9.INIX-050 (`evidence/inix-050-evidence.json`) |
| Compile `.rkassets` to `.reality` on Linux | Closed. `.reality` is a versioned CoreRE archive; `realitytool` is Apple-only. Fallback is a plain USDZ packer. | 7.INIX-148 #140; 7.INIX-249 (`inix-249-realitytool-oracle.md`) |
| Open Metal Shading Language front end | None exists. General MSL to AIR on Linux is impossible. The route is Apple's own Windows `metal.exe` under Wine. | 4.INIX-021 (`inix-021-metal-coreml.md`); 4.INIX-168 (`evidence/inix-168-evidence.json`) |
| Validate a standalone watchOS-only IPA without an upload | Closed. altool 26.0 answers "Cannot determine the platform" for `watchos` and `ios`. | 8.INIX-424 #349 (`inix-424-launch-and-watchos.md`), `inix-286-nested-bundles.md` |
| `xtool` for tvOS, watchOS, visionOS | `xtool sdk build` ignores AppleTV platforms and has no watch or vision targets. iNIX uses its own `ld64.lld` and Swift Build routes. | 2.INIX-009, 2.INIX-010 (`evidence/inix-009-evidence.json`, `inix-010-evidence.json`) |
| Linux Swift 6.4.1 arm64e executables | Crash (rc 138/139) under both linkers: ObjC class metadata is `UNSIGND` where Apple emits `AUTH`. Worked around with a text rewrite of the IR (`swift_ptrauth_ir.py`). Upstream issue drafted, not posted. | 7.INIX-429 #381; 7.INIX-448 #463, #468 (run 40248528137) |
| Device-signed IPA on a 26.0 runtime | installd refuses IPAs with minos 27.0 on a 26.0 runtime. Not a signing fault. | 8.INIX-041 #186 (`inix-041-install-artefacts.md`) |
| Developer ID certificate through the API | HTTP 403, Account Holder only. The shared team Developer ID p12 was used. | 8.INIX-269 #196 (`inix-269-results.json`) |
| Development and ad hoc profiles | Cannot be created: the team has 0 devices (HTTP 409 `ENTITY_ERROR.RELATIONSHIP.REQUIRED`). | 8.INIX-263/264 #382 (run 39903758141) |
| Queued WatchConnectivity (`transferUserInfo`, `transferFile`) | 0 of 6 delivered, for Xcode-built pairs too. A simulator limit. | 7.INIX-178 #393; 8.INIX-435 #443 |
| `swift-driver` cross-import overlays | Closed by a flag (`-Xfrontend -enable-cross-import-overlays`), not by a fix in the driver. | 6.INIX-160 #135 |

### 1.2 Missing runs and missing hardware (stage unverified, or simulator only)

| Missing | Effect | Row |
|---|---|---|
| Any physical Apple device | Device install, launch and run are unverified for every target. | 8.INIX-434 (blocked, owner), 7.INIX-436 (parked), Needs Hardware / superseded (`docs/PARITY-INVARIANT.md`): 10.INIX-257, 7.INIX-180, 7.INIX-287, 8.INIX-265 |
| visionOS apps do not launch on the VM (SurfBoard crash from a `backboardd` abort in PHASE audio) | visionOS launch and run of apps is unverified. Command-line binaries do run. | 10.INIX-466 #464 (run 40248517446) did not fix audio; 10.INIX-485 `blocked_on_owner` (parked; the fix needs host SIP off, .cluster row 75.359) |
| Real macOS 27 host; x86_64 slice run | The Linux-built MacLab, notarised and stapled, passes Gatekeeper with assessments enabled on both Mac VM images (macOS 26.5 arm64); the unnotarised copy is rejected. The x86_64 slice was never run and no real macOS 27 host exists. | 8.INIX-297 #512 |
| Old-OS back-deployment (OS below the Swift 5.5 threshold) | Unverified. The VM host refuses the legacy runtimes. | 4.INIX-427 (blocked) |
| VoiceOver `moveIn`, `moveOut` | Need the Groups navigation style; the defaults keys tried did nothing. `performAccessibilityAudit` still returns "Invalid XCUIApplication". (`moveForward` and `currentSpeech` work once the host launches.) | 2.INIX-500 #509; 2.INIX-506 (open) |
| XCUITest runner on macOS | Assembles and starts, but app activation fails ("Running Background", stock TextEdit too): the VM has no foreground session. | 10.INIX-495 #506; 10.INIX-507 (blocked) |
| rcodesign-signed universal MacLab | Exits 137, "Launchd job spawn failed"; the same app signed by `codesign --deep` runs. | 10.INIX-508 (open) |
| Test bundles run on visionOS | Built, never executed. (tvOS and watchOS 27.0 UI tests pass, see 3.3 and 3.4.) | 2.INIX-196 #237 |
| iOS 27 simulator cell for visionOS | Parked with 10.INIX-485. | 10.INIX-258 #491 |
| Developer ID Installer `.pkg` | **In scope (un-dropped under `mo-03tg72`; see `docs/PARITY-INVARIANT.md`).** Previously listed as dropped when `.app` in zip and dmg was the shipped form. | 8.INIX-296 (superseded by `mo-03tg72`) |
| App Review, TestFlight install, release | Not done by rule. Every Store check stops at "processing VALID" or `altool --validate-app`. | 8.INIX-273/274, 8.INIX-286 |
| Real certificate issuance from a CSR, device registration | **Superseded by `docs/PARITY-INVARIANT.md` (`mo-5l6mu6`).** Previously recorded as dropped by the owner (historical 2026-10-28 snapshot); not a permanent parity drop. | 8.INIX-142, 8.INIX-143 (superseded) |
| Xcode 27.1 SDK compile | Shown for iOS and the iOS simulator (SDK 27.1, API canaries and the iOS lab, 5.INIX-518). tvOS, watchOS, visionOS and macOS: the 27.1 image ships 27.0 SDKs for them, so they stay 27.0. | `inix-518-sdk-27-1-stable.md` |
| `att-expanded` | Unmapped. 27.1 `ATTrackingManager.h` has no expanded-prompt API. Re-check weekly for a 27.2 image. | 5.INIX-453 (blocked) |
| Linux-side watch slots `longLook`, `quickLook`, `notificationCenter` | Negative result: actool 24127 and Xcode 27 actool 25098 place no size for these over a wide sweep; `watchcar.py` keeps refusing them. | 4.INIX-379 #488 (runs 40652111955, 40653315740) |

### 1.3 Missing tools, APIs and resources

| Item | State | Evidence |
|---|---|---|
| `appintentsmetadataprocessor` | Absent from the Xcode 27 extract. An MIT Linux stand-in produces the same files. | 5.INIX-139 #133 |
| Icon Composer `.icon` flattened images | Written byte-equal except the three flattened 1024 px images (IconServices glass lighting). actool is itself not deterministic for `.icon`. `*-specializations` keys, non-solid fills and group scale with translation are refused. | 4.INIX-503 #507; 4.INIX-509 (open) |
| `realitytool` | No Linux equivalent. | see 1.1 |
| `xcodebuild` | Replaced by Swift Build 6.4.1 with patches 0001 to 0010, plus stand-ins for `lsregister`, `embeddedBinaryValidationUtility`, `bitcode_strip` lookup, `codesign`. The patched binary is pinned. | 3.INIX-077 to 3.INIX-079, 3.INIX-189 #164, 3.INIX-227 #267 |
| `ibtool` | Linux compilers `xib2nib.py`, `macnib.py`. 224 of 231 nibs byte-equal. Open: the 440x230 `NSTableView` case and the 28-key controller table. | 4.INIX-475 #474 |
| `actool` | Linux writers: 6 of 9 Xcode 27 whole cars byte-equal (all six watchOS), BOM allocation order read from CoreUI. tvOS 473 of 475 renditions; visionOS 1008 layer 147 bytes off. | 4.INIX-498 #501; 4.INIX-502 #503; 4.INIX-493 (PR #500 open); 4.INIX-504 (open) |
| `simctl`, `installd`, `amfid`, Gatekeeper | Apple-only. No Linux route. | 9.INIX-054, 9.INIX-050 |
| Core Data `.omo` refusals | `.omo` is 124 of 124 byte-equal and the `_Z_FOK_` refusal is lifted. Still refused: non-ASCII names and entities with 1366 or more SQL keys. | 4.INIX-481 #490, 4.INIX-492 #499, 4.INIX-496 #504, 4.INIX-505 #510 |
| Apple `clang` resource headers, Swift back-deployment libraries, `libclang_rt.*` | Not on Linux. Taken from the Xcode 26.0 toolchain extraction (`toolchains/`) or built from `swift-6.4.1-RELEASE`. | 2.INIX-087, 2.INIX-090, 3.INIX-442 #380 |
| arm64e.x1 code differences | Patched LLVM 23.1.3 now builds PAuthLR returns. Against Xcode 27: objc.o identical, swift.o differs only in module name, c.o differs in the `a[i+3]` lowering. No x1 process has run. | 7.INIX-501 #505; 7.INIX-510 (open);  7.INIX-494 #498 (`inix-494-x1-from-linux.md`) |
| APIs absent from a platform SDK | Listed as `n/a (SDK)` in `inix-038-capability-matrix.md` (12 of 47 watchOS rows, 5 of 47 visionOS rows). This is Apple's availability, not an iNIX gap. | `docs/research/inix-201-sdk-availability.json` |

### 1.4 Evidence records that are older than the work

- `docs/research/evidence/inix-0xx-evidence.json` per-lab records (029 to 037, 040, 041) say `signing: not_run` and `runtime: unverified`. Later rows (8.INIX-253, 8.INIX-263, 8.INIX-267, 10.INIX-258, 10.INIX-396) supplied those results in their own docs and result JSONs, not in these records. The citations below follow the later documents.
- The generated matrix (`inix-038-capability-matrix.md`, `python3 scripts/capability-matrix/matrix.py check`: "capability matrix matches evidence") covers watchOS and visionOS API rows only. Its stage tables still show watchOS signing `not run` (7.INIX-179), watchOS runtime `unverified` (7.INIX-178), visionOS signing `not run` (8.INIX-040) and visionOS `reality-assets` compile `not run` (7.INIX-148). Rows 7.INIX-178, 7.INIX-179, 8.INIX-040 and 7.INIX-148/249/250 are done. The matrix is not regenerated here because its inputs are the old evidence JSONs; regenerating gives the same text. It cannot carry iOS, tvOS or macOS or the nine stages of this verdict, so the verdict lives here.
- Per-API runtime tally in the matrix: watchOS 17 pass, 15 unverified, 3 not run of 35 available rows; visionOS 17 pass, 21 unverified, 4 not run of 42 (owners 10.INIX-422, 10.INIX-396). All 'pass' cells are simulator cells.

### 1.5 Follow-up: capability matrix

The generated capability matrix covers watchOS and visionOS API rows only and has stale stage cells (section 1.4). It has no iOS, tvOS or macOS tables and none of the nine stages used here. Row 11.INIX-511 regenerates it for iOS, tvOS, macOS and all nine stages. This report does not do that work.

## 2. What is fitted, read, refused and parked

### 2.1 Read from Apple code or public source

- Core Data property version hash (`NSPropertyDescription.versionHash`) and the `.omo` writers: read from disassembly of CoreData on the VM runner (4.INIX-391 #332, 4.INIX-402 #447).
- Texture filter: vImage `vImageScale_ARGBFFFF` Lanczos 5 with libsystem_m `sinf`, read from the dyld shared cache of the public Cirrus image (7.INIX-479 #477).
- LZVN and LZFSE encoders ported from public sources (7.INIX-445 #441). Normal field of visionOS icon textures: Apple library arithmetic (7.INIX-389 #392).
- Linux swiftc, clang, `ld64.lld` and compiler-rt from `swift-6.4.1-RELEASE` and LLVM 23.1.3 sources with local patches (`arm64e`, `arm64_32` `LazyPointerSection::writeTo`, `llvm-lipo -hideARM64`, profile and xros runtimes).
- Apple's own tools run under compatibility: `metal.exe`, `metallib.exe`, `metal-as.exe`, TextureConverter (Windows binaries under Wine 11.19; owner accepted the licence risk, 4.INIX-288). 56 of 56 Linux-written metallibs byte-equal to Xcode 26; `.air` intermediates 0 of 56 (4.INIX-414 #367).

### 2.2 Fitted to oracle output (not read from Apple code)

- `actool` atlas cuts (`ATLAS_BUDGET` 800 is a marked shortcut; 4.INIX-383, 4.INIX-405), deepmap2 palette tie order (159 of 164), watch subtype ids (430, 484, 502, measured), tvOS stack rules and flattened sizes, LZFSE pending-match caps, and the ASTC texture encoder (container exact, payload a different encoder, median PSNR 35 dB; 7.INIX-460 #439).
- 11 colour texture bytes still differ (7.INIX-486, open).
- `ibtool` compilers and the `NSTableView` tiling model (4.INIX-476 #470, 4.INIX-475 #474).
- `codesign` stand-in: flags, DER entitlements, launch and library constraint DER and requirement text, written to match Apple's `codesign` output (3.INIX-166, 3.INIX-221, 3.INIX-222, 3.INIX-393, 3.INIX-394, 3.INIX-404); the signer underneath is `rcodesign` 0.29.0.
- App Shortcuts training output (`root.ssu.yaml`, `nlu`): byte-equal to Xcode 26.0 for the committed probes; parameter order pinned by a flag because Xcode orders by Swift hash (5.INIX-203).
- Swift macros for SwiftData, TipKit, App Intents, `#Predicate`: one Linux plugin; SwiftUI, Previews and FoundationModels macros come from OpenAppleMacrosServer in the xtool bundle (3.INIX-016, 3.INIX-085, 3.INIX-097).
- Core ML compile: byte-identical to `coremlc` for 10 of 10 models (4.INIX-127 #298).
- Product archive `productbuild` structure copied from an Apple `productbuild --component` oracle (`docs/research/oracle/productbuild-component.txt`, 8.INIX-274).

### 2.3 Refused (by iNIX, by Apple tools, or by Apple services)

- iNIX stand-ins refuse what they cannot write: `actool` prints `PATH: error:` and writes nothing; `codesign` stand-in rejects `--options` it cannot write and `--deep` with per-bundle flags; ibtool compilers reject unknown shapes.
- Platform rejection is tested: wrong SDK, wrong triple, unavailable symbol, extension-unsafe API, missing resource; no silent iOS fallback for tvOS (6.INIX-034 #154).
- Apple refused: ASC error codes 90513 and 90970 (tvOS and visionOS icons) until the Linux Assets.car writers were fixed; 90236, 90230, 90264, 90270, 90255 and 90229 for the first macOS packages (8.INIX-273/274); `Missing Code Signing Entitlements` and `application-identifier` not allowed for nested bundles until each child had its own ID and profile (8.INIX-286); `altool --validate-app` with "Missing Provisioning Profile" for development and ad hoc IPAs (8.INIX-263/264); `simctl` LaunchdSimError 162 for simulator signatures that carry entitlements (8.INIX-424); the Metal compiler service aborts on each LLVM 22 attribute encoding (4.INIX-439 #388); `performAccessibilityAudit` "Invalid XCUIApplication" (2.INIX-490).

### 2.4 Historical parked or superseded items

Parked: 10.INIX-485 (visionOS simulator audio, host SIP off), 7.INIX-436 (physical Apple Watch — `Needs Hardware`), 8.INIX-434 (owner's iPhone — `Needs Hardware`), 5.INIX-453 (27.2 image). **Superseded (`docs/PARITY-INVARIANT.md`, `mo-5l6mu6`, `mo-03tg72`):** Historical 2026-10-28 "dropped" labels on 10.INIX-257, 7.INIX-180, 7.INIX-287, 8.INIX-265, 8.INIX-142, 8.INIX-143, and 8.INIX-296 (Developer ID Installer `.pkg`, un-dropped under `mo-03tg72`) are superseded; no non-`x86_64` capability is dropped.

## 3. Verdict by target and stage

Stage names follow the task: compile, link, resources and assets, sign, package, install, launch and run, test, distribute. SDK for every Linux compile: Xcode 27.0 (27A266a) from the public Cirrus tart image (third-party provenance, no Apple login). Compiler Swift 6.4.1, clang and `ld64.lld` 23.1.3. Per-lab evidence JSON paths are under `docs/research/evidence/`.

### 3.1 iOS and iPadOS (required)

iPadOS is the same SDK and the same binary; `UIDeviceFamily` and the iPad layout live in the iOS lab. There is no separate iPadOS toolchain.

| Stage | Verdict | Evidence | Limits |
|---|---|---|---|
| compile | demonstrated | `inix-007-evidence.json`, `inix-029-evidence.json`; negatives: Xcode 26 SDK and 26.0 target fail for 27-only APIs | 27.0 SDK only; 27.1 gate fails as designed (5.INIX-028) |
| link | demonstrated | same; arm64e: `inix-159`, `inix-206`, `inix-235`; arm64e.x1 with `addpt`: `inix-494-evidence.json`, Apple Xcode 27 reads it (run 40679288539) | Swift arm64e needs the IR rewrite; `pauth-lr` returns now built (#505), c.o differs from Xcode 27 (7.INIX-510); the x1 slice was never executed |
| resources and assets | partial | `actool` stand-in equal to Xcode 26.0 for images, colours, legacy icon (33 of 33, `inix-018-evidence.json`); nibs 224 of 231 byte-equal (#474); xcstrings byte-equal on 39 files (`inix-086-evidence.json`); Core Data, Core ML, Metal as in 2.1 and 2.2; App Intents metadata equal on 22 probes (#405) | Icon Composer flattened 1024 px images not glass-rendered (4.INIX-509); Xcode 27 whole cars 6 of 9 (watchOS only); texture sets not byte-exact; storyboards only for covered shapes |
| sign | demonstrated | rcodesign; Apple `codesign --verify --deep --strict` accepts ad hoc (#216, run 39162342711) and the real Dynacom chain (#382, run 39903758141; #325); profile seal (#206) | Development and ad hoc profiles not creatable (0 devices). Identity chain with a throwaway root fails `CSSMERR_TP_NOT_TRUSTED` on the Mac, as expected |
| package | demonstrated | `.app`, `.ipa`, `.xcarchive`; Xcode archive equals ours in `oracle.py roundtrip` (#398, run 39919335560); signed outputs byte-reproducible (`inix-112-evidence.json`, 16 of 16) | Xcode-exported IPA members (`SwiftSupport/`, `Symbols/`) not compared: `-exportArchive` needs a signing identity |
| install | simulator demonstrated; device unverified | iPhone and iPad simulator install and launch (#382, run 39903758141; #186, run 39091364003) | No device (`Needs Hardware`). OTA verification pending (`docs/PARITY-INVARIANT.md`) |
| launch and run | simulator demonstrated; device unverified | iOS 26.0 (#179, run 39087657573; #305, run 39701451019); iOS 27.0 unpatched (`inix-258-evidence.json`, run 40652298765) | UI and hardware assertions not yet run (10.INIX-257, `Needs Hardware` — see `docs/PARITY-INVARIANT.md`); x86 Linux simulator is a negative result |
| test | partial | XCTest and XCUITest bundles built on Linux; XCTest, UI test with the Linux-assembled runner pass on iOS 26.0 (#281 runs 39650868057, 39657386001; #293 runs 39688417115, 39689275466); Xcode 27 iOS 27.0: runner works (`inix-386-evidence.json`, runs 40652077019, 40653129900) | Swift Testing `@Test` executes on macOS and the iOS 27.0 simulator, hosted and hostless (#509, 2.INIX-500); VoiceOver `moveForward` and `currentSpeech` work, `moveIn`, `moveOut` open (2.INIX-506) |
| distribute | demonstrated to ASC processing | Linux-built, Linux-signed IPA VALID, build 417760 (#185, `inix-273-results.json`); `altool --validate-app` on the real-identity IPA (#325); iOS extensions VALID (#344, `inix-286-results.json`) | Stops at processing. No TestFlight, review or release |

### 3.2 macOS (required)

| Stage | Verdict | Evidence | Limits |
|---|---|---|---|
| compile | demonstrated | arm64 and x86_64 C, ObjC, Swift, AppKit (`inix-008-evidence.json`); lab `inix-032-evidence.json`; CLI `inix-033-evidence.json` (dSYM verified) | Catalyst: link only (macabi), no `.app`, no signing, no run |
| link | demonstrated | same; universal binary; Swift Build build of the lab (#164, #193) | `ld64.lld` writes ptrauth ABI v1 for arm64e executables (#381) |
| resources and assets | partial | as 3.1; AppKit nib loads (#474); `.mom` 110 of 110 byte-equal, `.omo` 124 of 124 (#510), `mapc` (#447, #448, #504) | `.omo` refuses non-ASCII names and entities with 1366 or more SQL keys |
| sign | demonstrated | Developer ID with Apple timestamp (#196, `inix-269-results.json`); hardened runtime and entitlements; nested XPC, login item, plug-in, helper (`inix-040-results.json`); Apple `codesign --verify` valid (#216; `inix-270-results.json`) | the 8.INIX-270 `spctl` pass was with assessments off; 8.INIX-297 #512 repeats it with assessments enabled |
| package | demonstrated | `.app`, zip, pure HFS+ dmg (`hdiutil verify` VALID, mounts, fsck_hfs OK: #268, run 39639408468), App Store `.pkg` | Developer ID Installer `.pkg` in scope (un-dropped under `mo-03tg72`; see `docs/PARITY-INVARIANT.md`) |
| install | partial | App mounted from the dmg on the VM; stapled app passes `codesign` and `stapler validate` (`inix-270-results.json`) | No real macOS 27 host (8.INIX-297 #512) |
| launch and run | partial | macOS 26.0 native lifecycle cell: launch, stay alive, terminate (#305, run 39701451019); Linux-built ASan, UBSan, coverage binaries (#165, run 39076750083) | Notarised, stapled Linux-built MacLab passes Gatekeeper with assessments enabled on both VM images, macOS 26.5 arm64; unnotarised copy rejected (#512). x86_64 slice and Rosetta runs unverified |
| test | partial | XCTest bundle loads on macOS 26.0 (#281) | macOS XCUITest runner blocked on the VM session (10.INIX-507, #506); Swift Testing `@Test` runs on macOS (#509) |
| distribute | demonstrated | Notary service Accepted for zip and dmg, ticket stapled and validated (#196, `inix-269-results.json`; `inix-270-results.json`); Mac App Store `.pkg` VALID, build 417801 (#185); XPC service, login item, helper VALID (#344) | Stops at processing. Gatekeeper passes on macOS 26.5; real macOS 27 host open |

### 3.3 tvOS (required)

| Stage | Verdict | Evidence | Limits |
|---|---|---|---|
| compile | demonstrated | `inix-009-evidence.json`, `inix-031-evidence.json` (device, simulator arm64 and x86_64) | Not via xtool |
| link | demonstrated | same; Swift Build route after #274 (`default.metallib` OS byte 0x83) | SwiftPM legs skipped there |
| resources and assets | partial | brand assets, image stacks, Top Shelf (#167); 415 of 475 renditions byte-equal (#457); valid stacks 17 of 28 catalogues match; CoreUI loads all 12 cars on the tvOS 26.0 simulator (#440); radiosity exact (#354) | 473 of 475 renditions (#484, #495); last 2 open (7.INIX-493, PR #500); Xcode 27 `tvos-whole` writer 19 of 26 (4.INIX-504 open) |
| sign | demonstrated | `inix-040-results.json`; Apple `codesign` valid (#216); Top Shelf extension VALID (#344) | |
| package | demonstrated | IPA with checker, ASC accepted (#185) | |
| install | simulator demonstrated; device unverified | install and launch on the Apple TV simulator (#382, run 39903758141) | No Apple TV device |
| launch and run | simulator demonstrated | tvOS 26.0 (#305, run 39701451019); tvOS 27.0 unpatched (`inix-258-evidence.json`, run 40652298765) | UI and hardware assertions not run |
| test | demonstrated on the 27.0 simulator | UI tests pass from a Linux-assembled runner with Linux (rcodesign) signatures on the host app and test bundle (10.INIX-495 #506) | Simulator only; tvOS Swift Testing not run |
| distribute | demonstrated to ASC processing | tvOS build VALID (#185, `inix-273-results.json`); Top Shelf VALID (#344) | Icons had to be added first (90513, 90970) |

### 3.4 watchOS (wider scope)

| Stage | Verdict | Evidence | Limits |
|---|---|---|---|
| compile | demonstrated | arm64_32, arm64, simulator (`inix-010-evidence.json`, `inix-035-evidence.json`, `inix-215-evidence.json`) | arm64_32 ObjC needs `-fno-objc-msgsend-selector-stubs` (7.INIX-140); ASan unsupported on ILP32 |
| link | demonstrated | same; arm64_32 `LazyPointerSection::writeTo` fixed in `ld64.lld` (4.INIX-418), evidence regenerated (`inix-464`); profile runtime arm64_32 (`inix-152-evidence.json`) | Patched lld and compiler-rt carry local patches |
| resources and assets | partial | app icon, complication, atlas packing (7.INIX-141, #243, #249); `inix-141-evidence.json`; six watchOS whole cars byte-equal under Xcode 27 (4.INIX-502 #503) | `longLook`, `quickLook`, `notificationCenter` slots: negative result, actool places none (4.INIX-379 #488) |
| sign | demonstrated | Apple `codesign` valid (#216); Apple writes a SHA-1 primary CodeDirectory only below minos 12; stand-in matches (#394) | |
| package | demonstrated | companion, independent and watchOS-only layouts (#182, `inix-044-results.json`); keys equal Xcode except a `UIRequiredDeviceCapabilities` and a `MinimumOSVersion` difference (#394, run 39911934513) | App Store watch profiles carry Platform iOS |
| install | simulator demonstrated | paired install; watchOS-only; companion and independent (#394, run 39904957215; #349) | `simctl install` does not push the `Watch/` app. No device |
| launch and run | simulator partial | launch fixed by dropping entitlements from simulator signatures (#349); `sendMessage` and `updateApplicationContext` 6 of 6 (#393); watchOS 27.0 cell (`inix-258-evidence.json`) | `transferUserInfo`, `transferFile` 0 of 6 (simulator limit). `arm64_32` on hardware pending (`Needs Hardware` — see `docs/PARITY-INVARIANT.md`) |
| test | demonstrated on the 27.0 simulator | watch test bundles built (#237, `inix-196-evidence.json`); UI tests pass from a Linux-assembled runner (10.INIX-495 #506) | Simulator only |
| distribute | partial | companion IPA VALID (#344, `inix-286-results.json`); legacy iPhone placeholder with watch-only app VALID | Standalone watchOS-only IPA has no validation path (negative result); profile device lists need registered devices (8.INIX-435) |

### 3.5 visionOS (wider scope)

| Stage | Verdict | Evidence | Limits |
|---|---|---|---|
| compile | demonstrated | `inix-010-evidence.json`, `inix-037-evidence.json`, `inix-216-evidence.json`; sanitizers xros, xrossim (#355) | `reality-assets` compile still `not run` in the generated matrix |
| link | demonstrated | same; Swift Build route (#274, OS byte 0x8b); Linux ASan, UBSan, coverage binaries run on the visionOS 26.0 simulator (#355, run 39905788087) | Swift sanitizer binaries, TSan, LSan on xros not run |
| resources and assets | partial | solid image stack icon (7.INIX-149), textures (7.INIX-237), grey sheets (7.INIX-238), `inix-289`, atlas (`inix-311`); normal field exact on 71 layers (#392); `.rkassets` to USDZ packer; `realitytool` run on the Mac (7.INIX-249) | `.reality` is `partial` on Linux (native CoreRE binary writer missing Linux implementation work; see `docs/PARITY-INVARIANT.md`, PR #63, PR #68); one 1008 rendition differs by 147 bytes; 1024 px layers only; Xcode 26 actool for textures |
| sign | demonstrated | Apple `codesign` valid (#216) | |
| package | demonstrated | IPA (#182); ASC accepts (#185) | Uses an iOS-type App Store profile |
| install | simulator demonstrated | install and bundle id (#305, #394) | No device |
| launch and run | partial | On Linux under `dxrun` (`mo-4zvmmv`), SurfBoard opens a SwiftUI app and captures its window (aligned with `inix-038-capability-matrix.md:79`). On the Mac VM, SurfBoard crashes for every app, including Preferences (#305, #345, #443; audio server in the VM, `inix-435-vm-simulator-limits.md`; not fixed #464) | Mac VM capture awaits 10.INIX-485 (host SIP off). Per-API probes that pass are command-line cells |
| test | unverified | visionOS test bundles built (`inix-196-evidence.json`) | Never executed |
| distribute | demonstrated to ASC processing | visionOS IPA VALID, build 417776 (#185); `altool --validate-app` VALID (#344) | |

### 3.6 App extensions

| Kind | compile and link | sign and package | install, run | distribute |
|---|---|---|---|---|
| iOS: share, WidgetKit with Live Activity, notification service and content, SiriKit intents, App Intents | demonstrated (`inix-030-evidence.json`; Swift Build embed and `-fapplication-extension`: #162, #267) | demonstrated; six extensions embedded and signed extension-first, 240 and 254 assertions | App Intents extension discovered by Apple on macOS and iOS/visionOS simulators (#317). Other extension kinds: install with the app only, no run | Share, Widget, NotificationService VALID (#344) |
| tvOS Top Shelf | demonstrated (`inix-031-evidence.json`) | demonstrated | unverified | VALID (#344) |
| macOS XPC service, login item, plug-in, helper | demonstrated (`inix-032-evidence.json`; kinds in the bundle assembler: 7.INIX-165, 6.INIX-192) | demonstrated; plug-in DER blob written (#231, #277) | lab app and helpers load only in the 26.0 lifecycle cell; helper run unverified | VALID (#344) |
| watchOS app inside iPhone app; complication | demonstrated (`inix-035-evidence.json`) | demonstrated | see 3.4 | companion VALID (#344) |
| visionOS | no extension fixture | | | |

## 4. Xcode 26 versus Xcode 27

| Item | Xcode 26 | Xcode 27 |
|---|---|---|
| Linux build SDK | Control only: an Xcode 26 SDK fails for 27-only API in negative tests (`inix-008-evidence.json`) | All demonstrated compile and link results use the 27.0 SDK (27A266a). 27.1 inventory only (#429) |
| Linux toolchain pieces | `toolchains/` (clang headers, Swift 5.x back-deployment libraries) taken from the 26.0 extraction (3.INIX-442 #380) | none separate |
| Mac oracle | `[legacy-mac-runner]`, Xcode 26.0 17A324, macOS 26.0, actool 24127: most oracle runs in this report | `[apple-builder, apple-xcode27]`, Xcode 27.0 27A266a, macOS 26.5, actool 25098; proved on 2026-10-26 (run 40348400258) |
| actool | Linux writers compared to 24127 | 4.INIX-106 compiled 20 cars (`examples/asset-oracle-xcode27`); selectable 27 mode: 1 of 9 whole cars, 127 of 136 renditions byte-equal (#501) |
| Simulator runtimes | iOS, tvOS, watchOS, visionOS 26.0 | iOS, tvOS, watchOS 27.0 pass unpatched Linux artefacts (10.INIX-258 #491, run 40657526030); visionOS 27.0 parked (10.INIX-485) |
| XCTest | XCTest and XCUITest pass; Swift Testing cannot load (needs Testing 2084) | Swift Testing loads and `@Test` executes (#486, #509); XCUITest runners pass on iOS, tvOS, watchOS 27.0 (#506); macOS blocked (10.INIX-507) |
| arm64e.x1 | not available | clang and swiftc accept `arm64e.x1`; Linux slice equals header, fixups and `addpt` code (7.INIX-419 #485, run 40652091839; 7.INIX-494 #498, run 40679288539); never executed; PAuthLR built (7.INIX-501 #505) |
| App Intents | metadata equal on probes (#405) | union and entity probes (#496, #502); App Shortcuts training byte-identical to the stand-in on Xcode 27 (5.INIX-340 #492, runs 40652437905, 40659345789) |
| macOS 27 host | none | none; Gatekeeper-enabled launch shown on macOS 26.5 arm64 (8.INIX-297 #512) |

## 5. Summary

- Demonstrated from Linux with Apple acceptance on the Mac: compile and link for all six platforms; ad hoc and real-identity signing for all six; packaging for all six; Store-side processing (VALID) for iOS, tvOS, visionOS, macOS and the iPhone and watch companion, nested bundles included; macOS notarisation, stapling and Apple tool checks.
- Partial: assets and resources (byte-equality is incomplete, texture sets, Icon Composer, whole cars on Xcode 27), test (bundles run on iOS and macOS 26.0 only for XCTest; the Xcode 27 run is partial), watch and macOS launch details.
- Negative results (non-product host limits): x86 Linux simulators, Linux-only macOS guest, Darling. Current status per item (see `docs/PARITY-INVARIANT.md`): `.reality` is `partial` (native CoreRE binary writer missing Linux implementation), general MSL front end is `partial` (Apple's Windows `metal.exe` under Wine used in the interim), and bare watchOS-only IPA validation is `refusal` (Apple StoreConnect refusal rule).
- Unverified: every physical device stage, visionOS app launch, real macOS 27 host, x86_64 slice runs, tvOS/watchOS/visionOS test execution, old-OS back-deployment, Xcode 27.1 compile.
- Every Mac result here is evidence for the Linux path, not a build input. No stage in this report needed a Mac to produce its artefact.

## 6. How to read the rest

Run ids are GitHub Actions run ids in DynacomSolutions/iNIX. `#nnn` is a merged pull request in that repository unless marked open. Evidence JSON files are under `docs/research/evidence/` (`evidence-v1`); result JSONs sit next to the research notes (`inix-040`, `041`, `042`, `044`, `132`, `178`, `179`, `207`, `220`, `253-255`, `263`, `267`, `268`, `269`, `270`, `273`, `286`, `424`).
