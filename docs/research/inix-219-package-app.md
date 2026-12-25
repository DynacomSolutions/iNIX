# INIX-219: a signed iOS app from a Swift package build

Task: 3.INIX-219. Date 2026-10-22. x86-64 Linux build, Apple's `codesign` on `mac-vm-apple`. Builds on 3.INIX-151 (`docs/research/inix-151-spm-sign.md`) and the pinned `swbuild` of 3.INIX-227 (sha256 `01d99b5b`, `docs/research/inix-227-swb-extensions.md`). Evidence: `docs/research/artifacts/inix-219-package-app.json`.

## 1. Verdict

**Pass, by generating the PIF.** `examples/swiftpm-resources` (product `ResApp`) builds to a signed `ResApp.app` for the iOS device and the iOS simulator, with the asset catalogue, string catalogue and xib compiled into the bundle. Apple's `codesign --verify --deep --strict` accepts both bundles on macOS 26.0.

## 2. Decision: generate the PIF, do not patch SwiftPM

| | SwiftPM patch | PIF from the package graph |
|---|---|---|
| What it needs | an application product type in `PackageDescription` (the manifest has only library and executable), a non-empty `CODE_SIGN_IDENTITY` and the product type changed from `com.apple.product-type.tool` in `PackagePIFBuilder`, a way to name the identity | `swift package dump-package` (host toolchain) and the app PIF writer that 3.INIX-121 and 3.INIX-151 already use |
| Tooling | the SwiftPM driver of 3.INIX-077 is gone; it must be rebuilt with patch 0003 | none new |
| Upstream | invents manifest API upstream does not have | none |

Chosen: the generator, `scripts/swiftbuild/standins/package_pif.py`. A SwiftPM patch stays a possible later step; nothing here blocks it. The 3.INIX-077 `swift-build` driver was not rebuilt.

## 3. What the generator does

`package_pif.py --package DIR --product NAME ...` reads the dump and writes `pif.json` and `params.json` for `swbuild build` (the app target shape of `app_pif.py`; `app_pif.pif` gained `sources` and a resource list for this).

- The executable product's single target becomes `com.apple.product-type.application`; its Swift files (recursive, `main.swift` first, `exclude` honoured) are the sources.
- `.process` resources go to the resources phase. A `.xcassets` directory counts as one file. Types: asset catalogue, string catalogue, xib (`app_pif.FILETYPES`).
- `Bundle.module`, which SwiftPM generates for a resource target, does not exist in an app. A generated `resource_bundle_accessor.swift` defines it as `Bundle.main`, where the app's resources are.
- Build settings: `IPHONEOS_DEPLOYMENT_TARGET` from the manifest `ios` platform (SwiftPM default 12.0), `SWIFT_VERSION` from `swiftLanguageVersions` or the tools version (here 6), bundle id `org.inix.<target lower case>` (`--bundle-id`, `--setting` override), ad hoc identity `-` (`--identity`).
- Refused with a reason: package or target dependencies, target settings, a `sources` list, `.copy` and `embedInCode` rules, resources without a compiler stand-in, C-family sources, a product with more than one target.

## 4. Results

| Check | Result |
|---|---|
| `python3 -I scripts/swiftbuild/standins/package_pif.py --self-test` | `self-test ok` (plan, build, seven refusals) |
| `app_pif.py`, `embed_pif.py`, `metal_pif.py`, `scripts/macos-lab/swbuild_pif.py`, `to_pif.py --self-test`; `scripts/runner/selftest.py` | ok |
| `scripts/swiftbuild/standins/e2e_package.sh`, device (`arm64-apple-ios`) | `swbuild build` rc 0; `Assets.car`, `en.lproj/Localizable.strings`, `BadgeView.nib` present; `e2e_stdlib_assert.py` ok; `e2e_sign_assert.py` ok (CodeSign through the stand-in, `adhoc.py`, seven tamper negatives rejected) |
| same, simulator (`arm64-apple-ios-simulator`) | same |
| `codesign-verify-inix-219.yml`, run 39680727401 on `mac-vm-apple` | both bundles: `valid on disk`, `satisfies its Designated Requirement`; `Signature=adhoc`, `Identifier=org.inix.resapp`, `Sealed Resources version=2 rules=10 files=12` |

The two bundles checked on the Mac are `docs/research/artifacts/inix-219-ResApp-iphoneos.zip` and `-iphonesimulator.zip` (the Linux build output, 20 KB each). They were rebuilt in 3.INIX-388: the first version carried a host path in `DTSDKName` and Swift Build's placeholder `DTXcode` 10989 and `DTXcodeBuild` 99T999, see `docs/research/inix-388-dt-keys.md`.

## 5. Limits and remaining

- Ad hoc only. Real identities and provisioning profiles: 8.INIX-220.
- One executable product, one target, no dependencies. Package dependencies, library targets and embedded frameworks are refused; 3.INIX-190 covers embedding in a hand-written PIF.
- The bundle id, app icon name (`AppIcon`), device family and launch-screen settings are the `app_pif.py` defaults unless overridden with `--setting`.
- Not run: install or launch on a simulator; nothing ran on a device. `Release` is not built.
- The Swift Build suite has no test for this; the proof is the end-to-end cells above.

## 6. Reproduce

```
SWBUILD=<swbuild> BUNDLE=<S>/sdks/darwin.artifactbundle INIX_RCODESIGN=<rcodesign> INIX_VIRAPTOR_ACTOOL=<viraptor> INIX_BITCODE_STRIP=<llvm-bitcode-strip> D=<.data> scripts/swiftbuild/standins/e2e_package.sh
gh workflow run codesign-verify-inix-219.yml --ref <branch> -f ref=<branch>
```
