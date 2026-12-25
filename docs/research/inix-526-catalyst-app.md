# INIX-526: Mac Catalyst `.app` built, signed, notarised and run (gap G11)

Row 10.INIX-526. Date 2026-10-29. The owner put Mac Catalyst in scope on 2026-10-29, which closes the scope question of G11 in `inix-059-architecture.md`. Result: **partial.** A universal (arm64, x86_64) Mac Catalyst `.app` of `examples/ios-ipados-lab` is built on x86-64 Linux from the MacOSX SDK's `System/iOSSupport`, laid out as a macOS bundle, signed ad hoc and with the Dynacom Developer ID, notarised by Apple (zip and dmg Accepted, app and dmg stapled), accepted by `spctl` as "Notarized Developer ID" on the Mac VM, and launched there (alive after 8 s, direct and through LaunchServices). Its Info.plist, load commands, bundle tree and seal rules match what Xcode 26.0 and 27.0 build from the same sources, except the items under "Gaps". Evidence: `docs/research/evidence/inix-526-evidence.json` (`evidence-v1`); runs in section 5.

## 0. Gaps first

| # | Gap | Where it shows | Follow-up |
|---|---|---|---|
| 1 | **No UI was driven.** "Alive after a few seconds" is all that is shown: the VM runner's session is Background (`launchctl managername`), no window server session, so a foreground window, scenes, the SwiftUI view tree and the permission prompts are not checked. | `vm_check.sh` log, "session: Background" | 10.INIX-507 (foreground) |
| 2 | **`Assets.car` is not Xcode's.** *Closed by 10.INIX-544: our own writer is byte-equal to Xcode 26.0 and 27.0 (`inix-544-catalyst-actool.md` section 1).* Facets and the Brand and Logo renditions match; the AppIcon differs. Xcode thins the catalogue for `--target-device ipad`: seven AppIcon renditions with idiom 2 and a packed asset for the Logo (CoreUI 969 on Xcode 26.0, 1010 on 27.0). The viraptor `actool` writes 14 AppIcon renditions (iPhone and iPad sizes) without idiom keys, CoreUI 972. The app runs; the file is not byte or key identical. | `compare.py` section "car_facets", `car.py compare` (`only_a` 14, `only_b` 7) | new row: Catalyst `Assets.car` writer (thinned icon set, idiom keys, packed asset), 4.INIX-018 method |
| 3 | **`AppIcon.icns` has no Apple icon template.** *10.INIX-544: template, encoders and source choice reproduced, byte-equal for one-colour icons; scaled content not (its gap 1).* Xcode's `actool` writes `Resources/AppIcon.icns` with types ic13, ic11, ic04 and ic07 and puts the iOS icon inside the macOS icon shape (rounded mask, shading); the viraptor `actool` lists the file and writes nothing. `scripts/catalyst-lab/icns.py` writes icp4, ic11, ic07 and ic13 PNGs scaled from the marketing image, without the template. Types, sizes and the CodeResources seal entry exist; pixels differ. | `icns.py` header | same new row |
| 4 | **`default.metallib` not compared with Xcode.** *10.INIX-544: compared; the native writer equals `metal -c` plus `metallib`, the reflection section of `metal -o` is missing (its gap 2).* The VM images carry no Metal Toolchain component (`error: cannot execute tool 'metal' due to missing Metal Toolchain`, run 40822492473), so the oracle project leaves `Lab.metal` out and the Linux app carries a metallib the Xcode app lacks. The Linux library is checked on its own (MTLB platform byte 0x86, OS 27 or 26, AIR triple `air64_v28-apple-ios27.0.0-macabi`, functions `lab_fill` and `lab_vertex`). | `verify.py` metallib checks | needs `xcodebuild -downloadComponent MetalToolchain` on a runner image; 4.INIX-414 compared iOS and macOS metallibs only |
| 5 | **Linker differences that do not change the result.** Xcode links `AppKit`, `DeveloperToolsSupport` (asset symbols) and `libswift_Builtin_float` that the Linux link does not; the Linux link adds `UniformTypeIdentifiers` and `libswiftDarwin`; Xcode writes `LC_SOURCE_VERSION`, ld64.lld does not. `lld` binds `_UIFontTextStyleBody` to the first dylib that re-exports it (SwiftUI, or the `UIKit.framework/UIKit` alias at deployment 26.0); Apple's linker binds it to AppKit on the 27.0 SDK (so an Xcode 27 app built for 27.0 aborts on macOS 26.5 with `Symbol not found: _UIFontTextStyleBody`, run 40822488218, while the Linux app runs). | `compare.py` section "arm64" | none; recorded |
| 6 | **Deployment 27.0 cannot be opened on the VMs.** They run macOS 26.5; LaunchServices refuses a `LSMinimumSystemVersion` 27.0 app (`_LSOpenURLs... error -10825`). The 27.0 artefacts are launched by direct execution only; the `-min26` artefacts (SDK 27.0, deployment 26.0, as Xcode builds them) are also launched through `open`. | `vm_check.sh` log | a macOS 27 runner (external, 8.INIX-297) |
| 7 | **Mac idiom ("Optimize for Mac", `UIDeviceFamily` [6]) is built and checked as a bundle, not run.** `--family mac` produces the bundle that Xcode builds for `TARGETED_DEVICE_FAMILY 1,2,6` (same files, only the plist key differs); it was launched once as an ad hoc app, see section 5. | | none |
| 8 | Not tried: Catalyst app extensions, XPC services and helpers inside a Catalyst app, Objective-C and C++ in the Catalyst target, arm64e, dSYM, `.pkg` and Mac App Store signing (the ad hoc and Developer ID routes are shown), a SwiftPM macabi build (the direct swiftc and clang route of 6.INIX-029 is used). | | per demand |

## 1. What was built

`scripts/catalyst-lab/run.py` builds `examples/ios-ipados-lab` plus `examples/shared-core` (no source change; one new file `Resources/Catalyst.entitlements`: app sandbox and `network.client`) with the patched toolchain of the other labs: Swift 6.4.1 `swiftc`, LLVM 23.1.3 `clang`, `ld64.lld`, `llvm-lipo`, `rcodesign` 0.29.0, the open SwiftUI macro server, the viraptor `actool`, Wine for Apple's `metal.exe`.

| Step | How |
|---|---|
| Compile | `swiftc -target <arm64\|x86_64>-apple-ios<ver>-macabi -sdk MacOSX27.0.sdk -Fsystem <sdk>/System/iOSSupport/System/Library/Frameworks`, `-swift-version 6 -parse-as-library -enable-cross-import-overlays` as the iOS lab. ShareCore is its own module. |
| Link | `clang -target <arch>-apple-ios<ver>-macabi -isysroot MacOSX27.0.sdk --ld-path=ld64.lld -F<iOSSupport frameworks> -L<sdk>/usr/lib/swift -L<iOSSupport>/usr/lib/swift -framework ...`, `-Wl,-rpath,@executable_path/../Frameworks`, `-Wl,-fixup_chains` (Xcode's binary has chained fixups; lld does not default to them for macabi). `llvm-lipo -create` merges the slices. |
| Resources | nib: `scripts/ib/xib2nib.py`. Strings: `scripts/l10n/l10n.py --encoding xml16` (a Catalyst bundle is a macOS bundle: UTF-16 XML, not the binary plists of an iOS bundle). `Assets.car`: the actool stand-in with `--platform macosx --ui-framework-family uikit --target-device ipad`, the command line Xcode runs. Metal: `scripts/metal-wine/pipeline.py --os maccatalyst` (target `air64-apple-ios<ver>-macabi`, new). `AppIcon.icns`: `icns.py`. |
| Bundle | `scripts/bundle/assemble.py` with the new spec key `catalyst` on platform `macosx`: `Contents/{MacOS,Resources,_CodeSignature,Info.plist,PkgInfo}`, XML Info.plist, `UIDeviceFamily` [2] (iPad idiom, `TARGETED_DEVICE_FAMILY` 1,2) or [6] (Mac idiom, 1,2,6), `LSMinimumSystemVersion`, no `LSRequiresIPhoneOS`, no `MinimumOSVersion`, the `DT*` keys of Xcode 27.0 and the SDK build 26A425, `NSSupportsAutomaticTermination` and `NSSupportsSuddenTermination`. |
| Sign | `rcodesign sign --code-signature-flags runtime --entitlements-xml-file Catalyst.entitlements` (ad hoc). Developer ID and notarisation: `scripts/asc-upload/owner_notarise.py --name CatalystLab` (new option; same flow as 8.INIX-269: Developer ID Application from the Dynacom team, hardened runtime, timestamp, `notary-submit` of zip and dmg, staple). Review and release were not touched. |
| Check | `scripts/catalyst-lab/verify.py`: 83 assertions on the signed app (69 unsigned), `scripts/signing/adhoc.py` for page hashes and sealed files. |

Actool and the stand-in. Xcode's `actool` call for Catalyst is `--platform macosx --ui-framework-family uikit --target-device ipad --app-icon AppIcon --minimum-deployment-target <ver>` (ibtool: `--platform macosx --target-device ipad`). The stand-in refused the iOS `.appiconset` on `macosx` ("only the legacy iOS .appiconset is supported"); it now takes the iOS catalogue rules when `--ui-framework-family uikit` is given.

## 2. Xcode as the oracle

`scripts/catalyst-lab/make_xcodeproj.py` writes an Xcode project for the same sources (ShareCore static framework, IOSLab app, `SUPPORTS_MACCATALYST`, `DERIVE_MACCATALYST_PRODUCT_BUNDLE_IDENTIFIER` NO, ad hoc signing with the hardened runtime, `MARKETING_VERSION` and `CURRENT_PROJECT_VERSION` unset in the Linux build and in the project's plist, asset symbols off). `vm_oracle.sh` builds it with `xcodebuild -destination 'generic/platform=macOS,variant=Mac Catalyst' ARCHS="arm64 x86_64"` in three variants (family 1,2 and 1,2,6 at the Xcode's own deployment target, and 1,2 at 26.0), and prints the tree, plist, load commands, `assetutil`, `codesign` and CodeResources, and runs the app for 6 s. Xcode 26.0 (17A324) and 27.0 (27A266a), both on macOS 26.5.

What Xcode does and the Linux build now matches (`compare.py`, Linux 26.0 variant against Xcode 26.0, same variant):

- Bundle tree: identical, except Linux has `default.metallib` (gap 4).
- Info.plist: identical keys and values, except `BuildMachineOSBuild` (host) and the SDK and Xcode versions, which differ by design.
- Slices x86_64 and arm64, `LC_BUILD_VERSION` platform 6 (macCatalyst) with minos and SDK as built, `LC_RPATH @executable_path/../Frameworks`, chained fixups, UIKit, SwiftUI and PhotosUI from `/System/iOSSupport/...`.
- CodeResources: same rules, same file list (plus the metallib), strings marked `optional`.
- Code signature of the ad hoc app: flags `0x10002 (adhoc,runtime)`, sandbox and `network.client` entitlements (Xcode adds `get-task-allow`).
- Family 1,2,6 gives `UIDeviceFamily` [6]; everything else is the same as 1,2 (Xcode 27.0, `compare.py`).
- Xcode 26.0 and 27.0 write identical `AppIcon.icns` (10479 bytes) and nibs of 2996 and 2898 bytes; the Linux nib has the same 42 objects and class set (2881 bytes).

Findings from the oracle that changed the Linux build: `UIDeviceFamily` for the Mac idiom is [6], not [2, 6]; Catalyst strings are UTF-16 XML; the app needs `AppIcon.icns`; the rpath; chained fixups; the `DT*`, `NSSupports*Termination` keys.

## 3. Signing and notarisation

| Artefact | Result |
|---|---|
| ad hoc (`CatalystLab-maccatalyst-adhoc*.zip`) | `codesign --verify --deep --strict`: valid, satisfies its Designated Requirement (a cdhash requirement); `spctl`: rejected (expected for ad hoc) |
| Developer ID (`CatalystLab-maccatalyst-devid-notarised*.zip`) | `Authority=Developer ID Application: Dynacom Solutions Ltd (EXAMPLE001)`, flags `0x10000(runtime)`, secure timestamp, `spctl --assess --type execute`: **accepted, source=Notarized Developer ID**; `xcrun stapler validate`: "The validate action worked!" |
| Notary service | zip and dmg: `Accepted`, "Ready for distribution", log without issues (`owner_notarise.py` results in the evidence record). Entitlements are the sandbox and `network.client`, like the macOS lab. |

## 4. Negative tests (`run.py`, 16, all as expected)

`LSRequiresIPhoneOS` present; `UIDeviceFamily` [1]; `DTPlatformName` iphoneos; iOS-style flat layout; `NSCameraUsageDescription` removed while `AVCaptureDevice` is used; `Assets.car` removed; nib removed; scene manifest removed; bundle asserted at minos 99.0; nib changed after signing (`sealed file changed`); signed without the runtime flag; UIKit linked without the iOSSupport framework path (`framework not found for -framework UIKit`), per architecture; a Catalyst object linked as native macOS (`has platform macCatalyst, which is different from target platform macOS`), per architecture; `UITextFormattingViewController` (`@available(macCatalyst, unavailable)`) in a macabi build (`is unavailable in Mac Catalyst`) with the iOS control compiling. The self-test (`scripts/catalyst-lab/selftest.py`, 29 assertions, offline) covers the layout, Mach-O, plist and icns checks with a synthetic bundle and one mutation per check.

## 5. Mac VM runs

All through `.github/workflows/xctest-oracle.yml` with `script=...`, no workflow change. `vm_check.sh` takes every `examples/runtime-artefacts/CatalystLab-*.zip`.

| Run | Xcode | Script | What | Log (sanitised, apps omitted) |
|---|---|---|---|---|
| 40839325777 | 26.0 (17A324), macOS 26.5 | `vm_oracle.sh` | Xcode builds the lab for Catalyst (three variants); direct exec of the Xcode app: alive after 6 s | `docs/research/artifacts/inix-526-oracle-xcode26.txt` |
| 40839333290 | 27.0 (27A266a), macOS 26.5 | `vm_oracle.sh` | same; the 27.0-deployment Xcode apps abort at launch on 26.5 (`Symbol not found: _UIFontTextStyleBody`, expected in AppKit), the 26.0-deployment one is alive | `docs/research/artifacts/inix-526-oracle-xcode27.txt` |
| 40849696821 | 26.0 | `vm_check.sh` | the five Linux artefacts (final commit `5060c89`): codesign, spctl, stapler, launch | `docs/research/artifacts/inix-526-check-xcode26.txt` (repeat 40854353433: `-check-xcode26-repeat.txt`) |
| 40849701061 | 27.0 | `vm_check.sh` | same five artefacts | `docs/research/artifacts/inix-526-check-xcode27.txt` |

Results of the two `vm_check.sh` runs, identical on both Xcode runners (rows are the five zips of `examples/runtime-artefacts`):

| Artefact | `codesign --verify --deep --strict` | `spctl --assess --type execute` | `stapler validate` | Direct exec, alive after 8 s | `open -g -j` |
|---|---|---|---|---|---|
| `-adhoc` (deployment 27.0) | valid, satisfies its DR | rejected (ad hoc, expected) | no ticket | yes | LaunchServices -10825 (needs macOS 27) |
| `-adhoc-min26` (deployment 26.0) | valid | rejected | no ticket | yes | alive |
| `-adhoc-min26-idiom-mac` (UIDeviceFamily 6) | valid | rejected | no ticket | yes | alive |
| `-devid-notarised` (27.0) | valid, Developer ID Application, Dynacom (EXAMPLE001), hardened runtime | **accepted, Notarized Developer ID** | The validate action worked | yes | LaunchServices -10825 |
| `-devid-notarised-min26` (26.0) | valid | **accepted, Notarized Developer ID** | The validate action worked | yes | alive |

The Linux runs (`run.py`, one per variant, results in `docs/research/artifacts/inix-526/linux-run-min27.json`, `-min26.json`, `-min26-idiom-mac.json`): `ALL OK`; 33 commands, 16 negative tests pass, 69 unsigned and 83 signed assertions hold. `owner_notarise.py` results: `notarise-results-min27.json`, `-min26.json` (zip and dmg Accepted, stapled). Oracle comparisons: `inix-526-compare-xcode26.json` and `-xcode27.json` (`compare.py`, Linux variant against the Xcode app of the same variant and deployment).

How the alive check works: the executable is started in the runner's Background session, the script waits 8 s and tests the pid. A crash in `dyld` or at start (like the Xcode 27 deployment-27.0 apps on macOS 26.5) shows as `EXITED early`. This shows that the image loads, fixups bind and the process does not abort in `UIApplicationMain` without a window server; it shows nothing about the UI.


## 6. Files

`scripts/catalyst-lab/{run.py, verify.py, selftest.py, icns.py, labfiles.py, make_xcodeproj.py, vm_oracle.sh, vm_check.sh, compare.py, make_evidence.py}`; `examples/ios-ipados-lab/Resources/Catalyst.entitlements`; `examples/runtime-artefacts/CatalystLab-*.zip` (five artefacts, 2 MB); changes to `scripts/bundle/assemble.py` (`catalyst`), `scripts/swiftbuild/standins/actool.py` (`--ui-framework-family uikit`), `scripts/metal-wine/pipeline.py` (`--os maccatalyst`), `scripts/asc-upload/owner_notarise.py` (`--name`); runner cells `catalyst-lab-selftest` (offline) and `catalyst-lab-run` (group macos).
