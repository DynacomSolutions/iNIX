# 4.INIX-169: call the Wine Metal route from the build pipeline

Verdict: partial. A `metal` and a `metallib` stand-in now sit in the 3.INIX-078 stand-in `DEVELOPER_DIR` (`usr/bin`). They run Apple's `metal.exe` and `metallib.exe` (Metal Developer Tools 6.2 for Windows, metal 32023.850) under Wine 11.19 in a user and network namespace. Swift Build compiles the `.metal` sources of an app target (iOS, iOS simulator, macOS) and of a SwiftPM package into `default.metallib` inside the bundle; the direct harnesses reach the same launchers for all five platforms (iOS, iOS simulator, macOS, tvOS, visionOS). The 5.INIX-026 Metal probe and the iOS and macOS labs now ship a library built from their own shader. A shader syntax error fails the build with Apple's diagnostic, and a missing Wine, installer or stand-in is a clear error. Nothing was loaded by Metal on Apple hardware.

Evidence: `docs/research/evidence/inix-169-evidence.json` (generated from a clean commit by `scripts/metal-wine/make_evidence_169.py`, which re-runs the whole chain with a fresh cache). Built libraries from our own sources: `docs/research/artifacts/inix-169/`. No Apple binary, header or installer content is committed.

## 1. How the pipeline reaches `metal`

Swift Build's Metal rules (`MetalCompiler.xcspec`, `MetalLinker.xcspec`) run `metal -c -target air64-apple-ios17.0 ... X.metal -o X.air -MMD -MT dependencies -MF X.dat` per file and `metal -target air64-apple-ios17.0 -o BUNDLE/default.metallib X.air ...` once. Swift Build resolves the tool through `DEVELOPER_DIR/usr/bin`, the directory 3.INIX-078 already fills; `make_developer_dir.py --standins` now also writes `metal` and `metallib` launchers there (`--wine`, `--metal-installer`, `--metal-cache` and `--p7zip` are baked into them, because Swift Build does not pass its own environment on). Apple's `metal.exe` links `.air` files itself, so both Swift Build commands go to the same executable.

| Piece | File |
|---|---|
| launcher targets | `scripts/swiftbuild/standins/metal.py`, `metallib.py` (copied to `DEVELOPER_DIR/usr/libexec/inix/scripts` with the files below) |
| command line, `-isysroot` removal, dependency file and diagnostics rewritten to Unix paths | `scripts/metal-wine/standin.py` |
| installer lookup by pinned SHA-256, Authenticode check, unpack to a cache, Wine prefix, offline run | `scripts/metal-wine/toolchain.py` (reuses `authenticode.py` of 4.INIX-168) |
| the same two commands for the harnesses | `scripts/metal-wine/pipeline.py` (`build_library`, `stand_in_bin`) |
| library assertions | `scripts/metal-wine/pipeline_assert.py` |

`toolchain.py` does, once per cache: find `Metal_Developer_Tools*.exe` in `INIX_METAL_INSTALLER` (file or directory) or `~/Downloads`, accept it only when its SHA-256 is pinned (`PINNED`, 6.2 today), run the Authenticode check (digest, signer signature, Apple Inc. chain), unpack with 7-Zip into `<cache>/<sha256>/unpack` (the NSIS container is read, never run), and create the Wine prefix with `wineboot -i`. After that only `ok.json` is read. Every tool run is `unshare -U --map-user=UID -n timeout N wine X.exe ...` (no sudo; the same wrapper as 4.INIX-168), serialised per prefix with a lock, and optionally logged (`INIX_METAL_LOG`). Wine and 7-Zip are not fetched: `INIX_WINE` (or `wine` on `PATH`) and `INIX_7Z` (or `7zz`) must exist. Cache default: `$XDG_CACHE_HOME/inix/metal-wine`.

The deployment target needs no translation: Swift Build already passes `-target air64-apple-<os><version>` (4.INIX-168 showed that this works without an SDK). `-isysroot` is dropped, since a Windows install has no SDK. Everything else, including `-std=`, `-fmetal-math-*`, `-gline-tables-only`, `-frecord-sources`, `-index-store-path`, `-fmodules=*`, `-serialize-diagnostics` and `-MMD`, is passed to `metal.exe`, which accepted all of them.

## 2. What builds

All with the Xcode-free stack of 3.INIX-077, 078 and 121 (patched Swift Build 6.4.1, Darwin Swift SDK bundle with the Xcode 27.0 SDKs). `scripts/swiftbuild/standins/e2e_metal.sh` runs everything below; `examples/metal-pipeline/Shaders.metal` has a compute kernel (`scale_add`), a vertex and a fragment function.

| Build | Route | Asserted in the result |
|---|---|---|
| app target, iOS 17.0 | `swbuild build` on a generated PIF (`metal_pif.py`), `CompileMetalFile` and `MetalLink` tasks | `MetalApp.app/default.metallib`: valid MTLB, three functions with the right types, per-function hash, OS byte 0x82, version 17, AIR triple `air64_v26-apple-ios17.0.0` |
| app target, iOS simulator 17.0 | same | OS byte 0x87, triple `...-ios17.0.0-simulator` |
| app target, macOS 14.0 | same | `Contents/Resources/default.metallib`, OS byte 0x81. The build as a whole ends in one error: Swift Build's last task runs the absolute `/System/Library/.../lsregister`, which does not exist here (new row 4.INIX-198). The script allows exactly that one error on macOS and no other. |
| SwiftPM package (Swift Build backend), iOS | `swift build --build-system swiftbuild` on `examples/swiftpm-resources` plus `Shaders.metal` among the processed resources | `swiftpm-resources_ResApp.bundle/default.metallib`, as above |
| direct route, five platforms | `pipeline.py` (the two commands of Swift Build through the launchers) | iOS 17.0, iOS simulator 17.0, macOS 14.0, tvOS 17.0 (0x83), visionOS 26.0 (0x8b), same function list |
| 5.INIX-026 Metal probe | `scripts/media-hw/run.py`: `Probe.metal` (kernel `add_arrays`, fragment `fill_colour`) for iOS 17.0, iOS simulator 17.0 and macOS 14.0 | `assert_probe.py` reads the function list from `probes.json`, the OS byte from the platform and the version from the executable's `LC_BUILD_VERSION`. The simulator library is 0x87; the old template route shipped an iOS (0x82) library there and the checker could not tell. All 35 probe builds and all negatives pass. |
| 6.INIX-029 iOS lab | `scripts/ios-lab/run.py`: `Resources/Lab.metal` for iOS 27.0 and iOS simulator 27.0 (also the x86_64 simulator slice) | `verify.py` asserts the library (functions `lab_fill`, `lab_vertex`, OS byte, version 27) in each bundle |
| 6.INIX-032 macOS lab | `scripts/macos-lab/run.py`: `Resources/Lab.metal` for macOS 27.0 | `verify.py` as above; the ad hoc signature seals the library with the other resources |

The deployment target 27.0 is accepted by the 6.2 tools (which target Xcode 26.2). From 26 on the library records its own file name, so a byte comparison needs the same output name; the committed lab libraries are stored under the names the harnesses write, and the evidence run compares them byte for byte with a fresh build (they are equal). The probe libraries (17.0 and 14.0) have no name field and are equal too. The first call after an empty cache took about 100 s (Authenticode, unpack of 1.8 GB, prefix, one compile); a compile takes about 11 s, a link under 1 s, and the SwiftPM build of the package about 95 s.

The 4.INIX-021 template route (`scripts/appletools/metal.py`) is no longer called by any build harness. It stays for its own self-test and for the oracle comparison; the media-hw harness has no flag that selects it, because a silent or flagged fall-back would hide a missing Wine.

## 3. Checks

`pipeline_assert.py LIB --os ios|ios-simulator|macosx|tvos|xros --version V --functions name:type,... --exact` checks the MTLB container, function names and types (`kernel`, `vertex`, `fragment`, `mesh`), that each function hash matches its module, the OS byte, the OS major version, and that `llvm-dis` shows `target triple = "air64_vNN-apple-<os><major>..."` (with `-simulator` exactly for the simulator) in every function module. Its self-test, `--self-test`, uses the committed 4.INIX-168 libraries and needs no Wine: it accepts four correct libraries and rejects a wrong OS, a device library as simulator, a wrong version, a missing, an extra and a wrongly typed function, a truncated file, a flipped bitcode byte and text.

Offline (in `scripts/runner/manifest.json`, so in `ci.yml`, no Wine): `standin_selftest.py`, `pipeline_assert.py --self-test`, `pipeline.py --self-test`, `metal_pif.py --self-test`, `make_developer_dir.py --self-test` and the three updated lab and probe self-tests. `standin_selftest.py` replaces Wine, 7-Zip and `unshare` with fakes that follow the real call shape and checks the `unshare -U --map-user=UID -n timeout N wine` wrapping, that `-isysroot` is dropped and all other arguments are passed on, the dependency file and diagnostics in Unix form, the output of `--version`, and every refusal below.

## 4. Negatives

| Case | Result |
|---|---|
| shader syntax error in the Swift Build app, in the SwiftPM package and in the direct route | the build fails with `Broken.metal:4:12: error: expected expression` (Apple's front end), and no `default.metallib` is written |
| no Wine (`INIX_WINE` unset, none on `PATH`) | `metal: error: wine not found: install it or set INIX_WINE`, exit 1, the build fails |
| no installer in `INIX_METAL_INSTALLER` | `metal: error: Apple Metal Developer Tools for Windows installer not found ... set INIX_METAL_INSTALLER` |
| an installer file whose SHA-256 is not pinned | `... installer not found (hash not pinned: NAME SHA256)` |
| failed Authenticode check, missing 7-Zip, failed unpack, missing `unshare` (self-test) | named `metal: error:` messages; nothing is unpacked after a failed signature |
| `DEVELOPER_DIR` without the stand-in | Swift Build fails with `unable to spawn process 'metal' (No such file or directory)`; it does not fall back to anything |
| probe or lab bundle with a library for the wrong OS, simulator against device, wrong version, wrong function list, truncated or missing | rejected by `assert_probe.py` and the lab `verify.py` (self-tests and harness runs) |

Every Wine run in the e2e logs is wrapped in `unshare -U --map-user=UID -n` (the script checks each logged command line).

## 5. Gaps

- tvOS and visionOS libraries are built and asserted by the direct route only. The Swift SDK bundle of 3.INIX-077 has no tvOS or visionOS platform, so Swift Build cannot build an app for them (new row 4.INIX-199).
- The macOS app build through Swift Build ends at `RegisterWithLaunchServices` (4.INIX-198); the library is in the bundle.
- Each compile started a Wine process for about 11 s and calls were serialised per prefix. Fixed by 4.INIX-200 (`docs/research/inix-200-metal-speed.md`): 0.7 s warm, parallel.
- No library was loaded by Metal (4.INIX-126). The tools are 6.2 for Xcode 26.2, targeting 27.0 SDK deployments; the `SDK Version` module flag is absent as noted in 4.INIX-168.
- Metal files that include Apple SDK headers outside `metal_stdlib` are untested (no SDK on the Windows side; `-isysroot` is dropped).
- Wine and 7-Zip are not downloaded by the pipeline; the owner's installer and its pinned hash are required, and only version 6.2 is pinned.
- Licensing for running the Windows tools under Wine is not decided here (see 4.INIX-168); redistribution or a hosted service needs review first.
- `TextureConverter.exe` and the other Windows Metal tools are 4.INIX-170.

## 6. How to run

```
python3 -I scripts/swiftbuild/make_developer_dir.py --bundle BUNDLE --out DEV --standins --viraptor V --rcodesign R \
  --wine WINE --metal-installer DIR_OR_EXE --metal-cache CACHE --p7zip 7ZZ
# Swift Build or SwiftPM with DEVELOPER_DIR=DEV; .metal files in the target become default.metallib
python3 -I scripts/metal-wine/pipeline.py --os ios --version 17.0 --out default.metallib --wine WINE --metal-installer DIR_OR_EXE --metal-cache CACHE --p7zip 7ZZ A.metal
bash scripts/swiftbuild/standins/e2e_metal.sh      # environment as in its header
```

The heavy steps run under `systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M`.
