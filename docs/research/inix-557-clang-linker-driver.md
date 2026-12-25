# INIX-557: Apple clang as the linker driver on Linux

Task: 3.INIX-557. Date 2026-10-30. Follows 3.INIX-537 (`inix-537-corpus-builds.md`, #556), follow-up 8. No claim of complete Xcode compatibility is made here.

## 1. Gaps first

- Only `to_pif.py` (the `.xcodeproj` path) now links with clang. The other PIF writers still set `LINKER_DRIVER = swiftc`: `scripts/swiftbuild/standins/app_pif.py`, `embed_pif.py`, `metal_pif.py` and `scripts/macos-lab/swbuild_pif.py`. Their committed artefacts and hash gates were made with swiftc, so moving them is a separate row (follow-up 1).
- Linked binaries are not all byte-equal to the swiftc-driver builds. Section 4 explains every difference: the Swift compatibility libraries are placed differently, and the two drivers order `-l`/`-framework` inputs differently. Symbol sets are equal in all of them.
- Xcode itself links with ld-prime and the Linux build with ld64.lld, so the Mac binaries are not compared byte for byte with the Linux ones. The Mac oracle compares link commands (section 5). In Xcode the swiftc driver cannot link the fixture's extension at all (`unknown argument: '-fapplication-extension'`), so there is no Xcode swiftc binary for it.
- stats `Stats` still stops at `/usr/libexec/PlistBuddy` (3.INIX-537 follow-up 7), with both drivers. Its 13 linked frameworks and helpers are in section 4.

## 2. Why clang failed

The Swift object files ask for the compatibility libraries with autolink entries (`LC_LINKER_OPTION -lswiftCompatibility56`, `-lswiftCompatibilityPacks`) and refer to `_swift_FORCE_LOAD_$_swiftCompatibility56`. The swiftc driver also passes them itself (`-force_load <resource-dir>/<platform>/libswiftCompatibility56.a` and `libswiftCompatibilityPacks.a`, from `swiftc -print-target-info`, `compatibilityLibraries`). Apple clang knows nothing about Swift. It finds them only through the `-L` path that Swift Build adds for Swift (`SwiftCompilerSpec.computeAdditionalLinkerArgs`): `SWIFT_LIBRARY_PATH`, or else the first toolchain folder that has `swift/<platform>` or `swift/`.

In Xcode that folder is `XcodeDefault.xctoolchain/usr/lib/swift/<platform>`, which has the `.a` files. On Linux the first toolchain is the host Swift 6.4.1, which only has `usr/lib/swift` (no Apple platform folders). The link line was `-L<host>/usr/lib/swift -L/usr/lib/swift`, so ld64.lld stopped with `undefined symbol: _swift_FORCE_LOAD_$_swiftCompatibility56` and `auto-linked library not found for -lswiftCompatibility56`.

Everything else clang needs is already there:

- `-fobjc-link-runtime` adds `-framework Foundation -lobjc` (the SDK's `.tbd` files). It adds no `libarclite`: the deployment targets are above iOS 9 / macOS 10.11, and clang 17 dropped arclite.
- The clang runtime `libclang_rt.<os>.a` comes from `-resource-dir`, which is `CLANG_RESOURCE_DIR` (`<swift resource dir>/clang`). That is the Apple `clang/17/lib/darwin` of the Swift SDK, the same one swiftc gives clang.

## 3. Change

- `scripts/swiftbuild/make_developer_dir.py`: each platform whose Info.plist has `SWIFT_RESOURCE_DIR` gets `SWIFT_LIBRARY_PATH = $(SWIFT_RESOURCE_DIR)/$(PLATFORM_NAME)`. That is the folder of the Swift SDK's toolchain, the one Xcode's link line names. The clang link now has `-L<dev>/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/iphonesimulator -L/usr/lib/swift`, as in Xcode.
- `scripts/xcodeproj-ingest/to_pif.py`: no `LINKER_DRIVER` override, so Swift Build's default (clang) is used. The `LD_ONLY` table, `ldflags_for_swiftc` (`-Xlinker` wrapping, `-w` to `-suppress-warnings`) and `CLANG_CXX_LIBRARY = compiler-default` are removed. OTHER_LDFLAGS reach clang unchanged, and a C++ target links with `clang++ -stdlib=libc++`, as in Xcode (stats `Kit`).
- The swiftc-driver builds do not change: the fixture built with the swiftc driver and the developer directory of origin/inix-537 gives byte-equal binaries to the same build with the new developer directory (6 of 6). The other PIF writers are therefore unaffected.
- `scripts/xcodeproj-ingest/cmp_link_drivers.py` compares two runs (section 4). `scripts/xcodeproj-ingest/oracle557.sh` is the Mac oracle (`xcodebuild-oracle`, suite `link557`).

## 4. Linux: swiftc driver against clang driver

Each build ran twice at the same paths, in the sandbox of 3.INIX-537 (`sandbox.sh`, no network, unprivileged): once with the origin/inix-537 `to_pif.py` (swiftc, `LD_ONLY`) and once with this branch (clang). Both used the new developer directory. Evidence: `docs/research/artifacts/inix-557-link-drivers.json`.

| Build | Result with clang | Binaries | Byte-equal | Differ |
|---|---|---|---|---|
| `examples/xcodeproj-multi` MultiApp (app, framework, extension; iOS 15.0 simulator, no compatibility library needed) | built | 5 | 5 | 0 |
| `examples/xcodeproj-multi` MultiPkgApp (local package, iOS 15.0) | built (failed before this row) | 1 | 0 | 1 |
| stats LaunchAtLogin (macOS 12.0) | built | 1 | 0 | 1 |
| stats Stats (macOS 12.0, 17 targets) | all targets link; stops at PlistBuddy as before | 13 | 0 | 13 |

For each binary that differs, `cmp_link_drivers.py` runs the ld64.lld argv of both drivers again (from their `-###`), and the swiftc argv once more without the two compatibility inputs that only swiftc adds.

- 12 of 15: the swiftc argv without `-force_load libswiftCompatibility56.a` and `libswiftCompatibilityPacks.a` gives a binary byte-equal to clang's. swiftc puts these archives first and after the objects; with clang they come in through autolink, after all inputs. The members are the same, only their place in the output changes, for example the order of strings in `__cstring` and the padding (`__cstring` 0xef against 0xe9 bytes in MultiPkgApp).
- 3 of 15 have one more difference, the order of `LC_LOAD_DYLIB`, with the same set of libraries and the same symbols:
  - stats CPU and GPU: swiftc puts its `-framework Kit` (Frameworks phase) before `-lIOReport` (OTHER_LDFLAGS); clang keeps Swift Build's command-line order, so `libIOReport.dylib` comes first.
  - stats Kit: `clang++` passes `-lc++` explicitly, so `libc++.1.dylib` comes before `libSystem.B.dylib`; with swiftc, libc++ comes in through autolink.

The clang order is Swift Build's order, which is what Xcode hands to its clang driver.

## 5. Mac oracle (link commands)

Suite `link557` of `xcodebuild-oracle`, jobs for Xcode 26 (`mac-vm-apple`) and Xcode 27 (`[apple-builder, apple-xcode27]`): our fixture is built with `LINKER_DRIVER=clang` and with `LINKER_DRIVER=swiftc`, at the same paths, and the Ld commands, linker argv (`-###`), load commands, symbols and `cmp` of each binary are recorded.

Runs: `xcodebuild-oracle` run 40972040872 (Xcode 26.0 17A324 job 123790886064, Xcode 27.0 27A266a job 123790886404; first version of the script, without `DEAD_CODE_STRIPPING=NO` and with an empty `-###` for the app links) and run 40983244515 (Xcode 26 job 123828098848, Xcode 27 job 123828098574). Run 40979440712 was my own and was cancelled (a bash 3.2 `set -u` error in the script). Evidence: `.data/DynacomSolutions/iNIX/inix-557/x26-run3` and `x27-run2` (one file per record), and the raw job logs beside them.

Xcode's clang link against the Linux clang link, after replacing machine paths (`$DEV`, `$OBJ`, `$PROD`, `$SRC`):

- The Swift parts are the same: `-L<toolchain>/usr/lib/swift/iphonesimulator -L/usr/lib/swift`, `-Xlinker -rpath -Xlinker /usr/lib/swift`, `-fobjc-link-runtime`, and no explicit compatibility library. In the `-###` output both clangs end with `-lobjc -lSystem <clang>/lib/darwin/libclang_rt.iossim.a` (Xcode 26: clang 17; Xcode 27: clang 21; Linux: the Swift SDK's clang 17). The compatibility libraries come in through autolink in Xcode as on Linux.
- Only in Xcode: `-Xlinker -reproducible` (Xcode 26 and 27) and `-Xlinker -no_warn_duplicate_libraries` (Xcode 27, and Xcode 26 as `-Wl,` for the package). Both are ld-prime options that Swift Build adds for Apple's linker. Xcode 26 also puts the `-add_ast_path` list into `<target>-linker-args.resp`; Xcode 27 passes it on the command line, as Linux does.
- Only on Linux: `-resource-dir <swift resource dir>/clang`, `-fuse-ld=lld` and `--ld-path=<toolset>/ld64.lld`. These are the toolset (3.INIX-079) and the clang runtime path of section 2.
- Only on Linux, outside this row: the MultiKit framework link gets `-sectcreate __TEXT __entitlements` and `__ents_der` (`MultiKit.framework-Simulated.xcent`). Xcode signs no entitlements into a simulator framework (follow-up 2).
- The package prelink (`Greeter.o`, `-r`) in Xcode 27 also has `-fobjc-link-runtime`, `-L<toolchain>/usr/lib/swift/iphonesimulator -L/usr/lib/swift` and `-add_ast_path Greeter.swiftmodule`, and is built in a `Greeter-t.build` folder. The Linux prelink has none of these (follow-up 3). A `-r` link resolves no libraries, so the inputs are the same objects.
- The Xcode 26 and Xcode 27 clang Ld commands of run 40983244515 are the same as those of run 40972040872 for each Xcode (0 differing elements).

The swiftc driver in Xcode (variant `swiftc-nds`, `LINKER_DRIVER=swiftc DEAD_CODE_STRIPPING=NO`):

- Xcode cannot link the fixture with the swiftc driver: the extension link stops with `error: unknown argument: '-fapplication-extension'` (Xcode 26 and 27), and the Xcode 26 package prelink with `error: unknown argument: '-nostdlib'` (exit 65). So Xcode's own builds give no swiftc binary to compare for these targets, and the clang driver is the only one Xcode can use for this fixture.
- Xcode 27 links MultiPkgApp with both drivers. The binaries differ for the reason of section 4: swiftc passes `-force_load .../iphonesimulator/libswiftCompatibility56.a` and `libswiftCompatibilityPacks.a`, and without dead stripping all the force-loaded members stay in (`__swift_FORCE_LOAD_$_swiftCompatibility56`, `_Swift56ConcurrencyOverrides`, the `TaskLocal` and voucher code; `__text` 0x40b8 against 0x149c bytes). The clang binary has only the members that autolink pulls in.

## 6. Follow-ups

1. Move `app_pif.py`, `embed_pif.py`, `metal_pif.py` and `macos-lab/swbuild_pif.py` to the clang driver and re-pin their hash gates.
2. The Linux build signs `__entitlements`/`__ents_der` into a simulator framework (`MultiKit.framework-Simulated.xcent`); Xcode does not.
3. The package prelink (`-r`) lacks Xcode 27's `-fobjc-link-runtime`, the Swift `-L` paths and `-add_ast_path` (the package target settings of the PIF).

## 7. Reproduce

1. `make_swift_sdk.py`, then `make_developer_dir.py --standins` (as in 3.INIX-537 section 7).
2. Run `corpus_build.py` for `examples/xcodeproj-multi/pins.json` and for the stats pin (`--only stats`), once with the origin/inix-537 `to_pif.py` and once with this one, each time copying `<OUT>/<slug>/<target>/{dd/Products,build.log}` aside.
3. `python3 -I scripts/xcodeproj-ingest/cmp_link_drivers.py SWIFTC_RES CLANG_RES OUT SCRATCH out.json` while the clang run's objects are in place.
4. Mac: dispatch `xcodebuild-oracle` with `suite=link557`.
