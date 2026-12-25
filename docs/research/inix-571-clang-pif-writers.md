# INIX-571: the remaining PIF writers link with clang; entitlements only for executables; Swift arguments on the package prelink

Task: 3.INIX-571. Date 2026-10-30. Follows 3.INIX-557 (`inix-557-clang-linker-driver.md`, follow-ups 1 to 3). No claim of complete Xcode compatibility is made here.

## 1. Gaps first

- The simulator app and app extension are still signed differently from Xcode. Xcode signs them with no `--entitlements` (the entitlements go only into the `__entitlements` and `__ents_der` sections). Swift Build on Linux passes `--entitlements <product>.xcent`, which holds `get-task-allow` (the console delegate adds it for a simulator SDK). The sections are the same on both. This row changes only the non-executables (frameworks, bundles, libraries). The executables are left as they are: the runtime artefacts and their gates were made this way.
- The device (`iphoneos`) builds of the fixture are not compared on the Mac. Xcode stops with `"MultiApp" requires a provisioning profile` (rc 65), and Apple team use here covers certificates and validation only. On Linux the device framework had no entitlements in its signature before this row either (section 4: A and B differ there only in the `CodeResources` hash).
- The Xcode 26 form of the package prelink is refused (section 5). Linux has one SwiftPM (6.4.1), whose package PIF gives Xcode 27's form.
- The installed `toolchains/swift-build-patched/swbuild` is now a build of every patch (0001, 0002, 0004 to 0016), because 10.INIX-564 had installed 0011 and 0012 (without 0015) earlier today and 3.INIX-567's 0015 is unmerged too. That build is not fully reproducible yet: WORK/b1 gave the same `swbuild` in two separate runs, but WORK/b2 differed both times (section 7). This row's own patch set (without 0011 and 0012) was reproducible. `scripts/ci/toolchains.lock` describes neither. CI's PR legs do not run `swbuild` (only the `perf` dispatch pulls it), so CI is not affected.
- `scripts/macos-lab/run.py` cannot finish its evidence step locally: it asserts the Xcode version plist build `27A9275` (27.1), and the local `downloads/xcode-27-cirrus/meta/version.plist` is `27A266a` (27.0). The 27.1 image is only a `.part` download here and is not reassembled. Every build and check step of the run passes. The MacLab zip was packed from that run with `scripts/runner/pack_artefact.py`, as `run.py` does (section 6).
- Patch 0015 (DeviceFamilies, 3.INIX-567) is copied unchanged from the unmerged `inix-567` branch, because the installed `swbuild` that the e2e baselines used already had it. Whichever of #567 and this row merges second takes the other's copy as is.

## 2. Change

- `scripts/swiftbuild/standins/app_pif.py`, `embed_pif.py`, `metal_pif.py` and `scripts/macos-lab/swbuild_pif.py`: no `LINKER_DRIVER = swiftc` override, so Swift Build's default (clang) links, as in Xcode and in `to_pif.py` since 3.INIX-557. `package_pif.py` inherits from `app_pif.py`. Each self-test asserts that the setting is gone.
- `scripts/swiftbuild/patches/0016-SwiftBuild-entitlements-only-for-executables-and-Swi.patch` (Swift Build 6.4.1):
  - `SWBServiceConsoleBuildCommand.swift`: the console provisioning delegate ignored `supportsEntitlements`, which Swift Build sets to `MACH_O_TYPE == mh_execute`. So it gave a framework simulated entitlements (`<product>-Simulated.xcent` and the `-sectcreate __TEXT __entitlements/__ents_der` link flags). For an ad hoc identity and a product that does not support entitlements, it now returns empty signed and simulated entitlements. Swift Build then writes no `.xcent` and no `-sectcreate`, as Xcode does.
  - `LinkerTools.swift`: for an `mh_object` link (`-r`, the package prelink) Swift Build kept the extra linker arguments of the tools used (the Swift `-fobjc-link-runtime`, the Swift library `-L` paths, `-add_ast_path`) only when the linker was `ld64`. Linux discovers `ld64.lld` as `lld` (`ALTERNATE_LINKER = lld`). For an Apple platform `lld` now keeps them too: `ld64.lld` reads the same arguments.
- `scripts/swiftbuild/build_swbuild.sh`: default patches 0001, 0002, 0004 to 0010, 0013 to 0016.
- `scripts/swiftbuild/standins/e2e_embed_assert.py`: the extension's link must now have `-fapplication-extension` (Xcode's form). Patch 0009 removes it only from a swiftc link. The report key is now `ext_link_fapplication_extension`.
- `scripts/macos-lab/swbuild_sign.py`: the plug-in (`LabPlugIn.bundle`, an `MH_BUNDLE`) is signed without `--entitlements`, and its signature must carry no entitlements blob (`codesign_assert.py ...=none`). `W/bin` (`llvm-lipo` as `lipo`) is now before the DEVELOPER_DIR in `PATH`. The 3.INIX-553 `lipo` stand-in refuses `-create`, which stopped the macOS lab at the plug-in's universal binary on main.
- `examples/runtime-artefacts/MacLab-macos-universal.zip` re-pinned (`scripts/runner/manifest.json`, `docs/research/evidence/inix-259-evidence.json`, matrix regenerated).
- `scripts/xcodeproj-ingest/oracle571.sh`: Mac oracle, `xcodebuild-oracle` suite `ent571` (Xcode 26 and 27 jobs).

## 3. Mac oracle (Xcode 26.0 17A324, Xcode 27.0 27A266a), run 41022546858

`examples/xcodeproj-multi`, `iphonesimulator`, ad hoc (`CODE_SIGN_IDENTITY=-`). Xcode 26 and Xcode 27 give the same products, `.xcent` files, sections and `CodeSign` commands:

| Product | `MACH_O_TYPE` | Xcode: `.xcent` | Xcode: `__entitlements`/`__ents_der` | Linux before | Linux now |
|---|---|---|---|---|---|
| MultiApp.app | mh_execute | `MultiApp.app-Simulated.xcent` | yes | yes | yes |
| MultiExt.appex | mh_execute | `MultiExt.appex-Simulated.xcent` | yes | yes | yes |
| MultiPkgApp.app | mh_execute | `MultiPkgApp.app-Simulated.xcent` | yes | yes | yes |
| MultiKit.framework | mh_dylib | none | no | yes (`MultiKit.framework-Simulated.xcent`, `-sectcreate`) | no |

`MultiKit` has `ENTITLEMENTS_DESTINATION = __entitlements` in Xcode too, so the destination does not decide it: `supportsEntitlements` does. The Xcode `CodeSign` of `MultiKit.framework` is `codesign --force --sign - --timestamp=none --generate-entitlement-der`. The Linux one is now the same command (the stand-in path aside), before and after embedding (`--preserve-metadata=identifier,entitlements,flags`).

## 4. Linux: what changed in the binaries

The e2e suites (`e2e_sign.sh`, `e2e_package.sh`, `e2e_embed.sh`, `e2e_metal.sh`, `swbuild_sign.py`) were run three ways from one tree path. A: main's writers (swiftc) with the installed `swbuild`. B: main's writers with this row's `swbuild` (patch 0016). C: this branch's writers (clang) with this row's `swbuild`. 63 Mach-O files were compared byte for byte (`cmpres.py`, evidence `.data/.../inix-571`).

- A to B, patch 0016: the simulator `Fw.framework/Fw` (embed suite) loses its `__TEXT,__entitlements` and `__TEXT,__ents_der` sections (they held `application-identifier`; 3412 bytes differ, same size because of segment padding), and its dSYM follows. The app `EmbedApp` differs only in 32 bytes of its signature: the hash of `CodeResources`, which seals the embedded framework. The device `Fw.framework/Fw` differs only in 32 signature bytes: the `CodeResources` hash, because the framework's `Modules/.../*.swiftsourceinfo` differs. `swiftsourceinfo` records the source files' modification times, and each variant extracts its tree anew. Everything else is equal (55 of 63).
- B to C, the link driver: every app, extension, framework and Metal binary is byte-equal. 58 of 63 are equal; the 5 others are `Fw.framework/Fw` with 32 signature bytes (the `swiftsourceinfo` times above).
- The macOS lab (`swbuild_pif.py`), driver only: C against C with main's `swbuild_pif.py` (D). Only `MacLab.app/Contents/MacOS/MacLab` differs. In both slices clang orders `-framework UniformTypeIdentifiers` after `DiskImageKit`, where swiftc put it before. The `LC_UUID` and the signature follow from that. The symbol tables and the other `LC_LOAD_DYLIB` entries are equal. `lab-helper`, `LabLoginItem`, `LabPlugIn` and `LabXPCService` are byte-equal.
- Patch 0016 does not change the unsigned macOS zip: on macOS the entitlements go into the signature (`ENTITLEMENTS_DESTINATION = Signature`), and the zip is packed before signing. The signed lab built by `swbuild_sign.py` has a plug-in signature without entitlements.

The fixture (`examples/xcodeproj-multi`, `corpus_build.py` in the sandbox, before and after): `MultiKit` is linked with no `-sectcreate` and has no `.xcent` files. The apps and the extension are unchanged.

## 5. The package prelink (`Greeter.o`)

With patch 0016 the Linux prelink has Xcode 27's arguments, in Xcode 27's order: `-fobjc-link-runtime -L<dev>/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/iphonesimulator -L/usr/lib/swift -Xlinker -add_ast_path -Xlinker <obj>/.../Greeter.swiftmodule` (compared with run 41022546858, Xcode 27 job; the 3.INIX-557 Xcode 27 run gives the same). The remaining differences:

- Only in Xcode: `-Xlinker -reproducible` and `-Xlinker -no_warn_duplicate_libraries`. Both are ld-prime options, as in 3.INIX-557.
- Only on Linux: `-resource-dir` (the Swift SDK's clang resources) and `-fuse-ld=lld --ld-path=<toolset>/ld64.lld`.

The `ld64.lld` wrapper makes an `llvm-lib -static` archive of a `-r` link, so the new arguments do not change `Greeter.o`.

Xcode 26's prelink has a different form: `-target arm64-apple-ios12.0-simulator` (Xcode 27 and Linux: 15.0), `-L` for `EagerLinkingTBDs`, the products folder and the platform's `usr/lib`, `-rdynamic`, the folder `Greeter.build` (Xcode 27 and Linux: `Greeter-t.build`) and the `-add_ast_path` list in `Greeter-linker-args.resp`. Refused: these come from the package PIF that Xcode 26's SwiftPM writes and from Xcode 26's Swift Build, not from a build setting. Linux has one SwiftPM (6.4.1), and its PIF gives the Xcode 27 form. Matching Xcode 26 would need Xcode 26's SwiftPM PIF builder. The deployment target also changes the objects' code. In 26 mode (`INIX_PREVIEWS_MACROS_XCODE=26` and the Xcode 26 forms of the asset and App Intents tools) the package prelink stays in the Xcode 27 form.

## 6. MacLab zip

`examples/runtime-artefacts/MacLab-macos-universal.zip`: `12ee1905…` to `457b8d7e01792b79662c19964506306bb99e943e8204aa8dd2738c1db41c0106`. The old zip was older than several changes on main, so more than the driver differs from it:

- `LC_BUILD_VERSION` sdk `26.0` against `27.0` in every binary.
- Smaller string tables.
- `Info.plist` DT keys: `DTXcode 10989`/`99T999` before 3.INIX-388/390, now `2700`/`27A266a` from the local version plist (section 1).
- `MainMenu.nib`.

The new zip ran on the Mac: `runtime-sim`, cell `macos-native-lifecycle-api`, run 41030117653, macOS 26.5 (25F71), `lifecycle` pass and `api` pass, artefact sha256 `457b8d7e…`.

## 7. Swift Build

This row's `swbuild` (patches 0001, 0002, 0004 to 0010, 0013 to 0016, the default of `build_swbuild.sh`): two builds in two WORK folders were identical (`swbuild` `693e96242699abb44a2a8c185c258ebec7673bf0d910944bedd49c9db4bae2de`, `SWBBuildServiceBundle` `66bce38cd5c8353e023b096650b4f81c557f43e506b77f22ef2e33336fb4b062`, resource bundles unchanged). The e2e results of section 4 were made with it.

Installed (`toolchains/swift-build-patched`, README and SHA256SUMS updated, the 10.INIX-564 files kept as `*.prev-3f3475b8`, `*.prev-4542c940`, `*.prev-61d65da6`): every patch, `SWB_PATCHES="0001 0002 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0015 0016"`, so that 10.INIX-564, 3.INIX-567 and this row all find their patches until they merge. All patches apply together; 0012 (a real identity, `INIX_PROVISIONING_DIR`) and 0016 (an ad hoc identity) change separate branches of the same delegate. The build service is the same as above (`66bce38c`). `swbuild` is `1fa6582bda2310f3daab9de44dbbb958f5c910e2a9eaeb3b0380ca5fb33327b7`, from WORK/b1 in two separate runs; WORK/b2 gave `cc63359d` and `621320ab`. The cause is not known yet.
With this branch's writers, the installed `swbuild` gives the same bytes as the test build for every Mach-O of the embed suite and the macOS lab (`swbuild_sign.py`), and the same pass and fail lines.

## 8. Tests

The self-tests of the four writers and `package_pif.py`, `swbuild_sign.py --self-test`, `standins/selftest.py`, `scripts/runner/run.py run --mode offline` (the result is in `.data/DynacomSolutions/iNIX/inix-571/selftests.json`), and `python3 -I scripts/capability-matrix/matrix.py check`. `scripts/intake/rebase.py` now expects 15 Swift Build patches (0003 is left out): 0015, copied from 3.INIX-567, and 0016 of this row. If #567 merges first, its own count change and this one meet at the same line.

## 9. Follow-ups

1. Sign simulator executables without `--entitlements` as Xcode does (section 1), and rebuild the simulator runtime artefacts with it.
2. Find why the WORK/b2 build of every patch differs, rebuild once #564, #567 and this row are merged, and publish it with `toolchains.lock` (`scripts/ci/toolchains-inputs.sh lock` and `publish`).
3. Compare a device build of the fixture on the Mac once a development profile can be used.
