# INIX-607: launch-static, second pass

Task: INIX-607. Date 2026-10-31. Follows INIX-593 (`docs/research/inix-593-launch-static.md`, PR #617), whose follow-ups 1, 2 and 3 this is.

**Every result here is static.** `static-clean` means that the tool found no static cause. It is not a runtime pass. No Mac run was made for this row. Nothing was submitted, released or installed, and no device was registered. The only download is the Xcode 26.5 image, read through the existing lazy Cirrus path, as the task allowed.

## 1. Gaps first

- **The provisioned build has no observed launch.** The team has no registered device, so no development profile can exist (8.INIX-263), and the owner rule is simulators, not devices. All three provisioned gate rows are `not-run` with an asserted prediction. They show that the rules run on real profile and certificate data, not that Apple agrees on these builds. Apple's tool checks need a Mac (`altool`), so none ran.
- **`amfi.store-profile` has no Apple evidence in this repository.** It follows Apple's documented distribution behaviour, and nothing here has seen installd refuse such an app. Its severity is `verify`, a warning, because an App Store IPA is valid for its purpose and strict mode must not fail every such build. So the tool does not fail an App Store build that someone tries to install directly on a device.
- **`inix build` in strict mode was not run through to a build failure.** A real `inix build` ran in warn mode, and a real `inix sign` ran in both modes. Build-stage strict is covered by the Go contract tests and the code path of `build_project.py`.
- **`launch_check` covers only part of the `ios-ipados-lab` recipe.** That recipe has no build-stage check, because `run.py` does not report the product through `result.json`. Its chained sign stage does run the check.
- **No stage is named "verdict".** `internal/stages.go` has `sdk`, `ingest`, `build`, `package`, `sign` and `distribute`. This row took "the verdict stage" to mean `sign`, the last local stage before Apple's verdict and the first where profile, team and entitlements are final. If another stage was meant, the same `check.py verdict` call fits there.
- **`verdict` takes the SDK version as the host OS.** The result answers "would this launch on the OS of the SDK it was built with?". `check.py verdict --os V` asks about another host, but no request field passes it yet, so an app with a too-new `minos` for an older host is found only by a direct call.
- **The Swift SDK bundle of a build may not hold the platform.** The local bundle has iOS and macOS only. A tvOS, watchOS or visionOS build then gets verdict `unchecked`: a warning by default, a failure in strict mode.
- **`launch-static-sdkcheck` in CI covers one lane.** See section 5.
- **The macOS 26.5 tree holds stubs only.** `scripts/launch-static/macos_sdk.py` keeps `.tbd` files, SDK settings and links, so the tree cannot be used to compile.
- **`sdk`, `ingest`, `package` and `distribute` are unchanged.** The hook is only in `build` and `sign`.
- The other gaps of INIX-593 section 1 still apply, except the two closed here.

## 2. macOS 26.5 SDK

Cirrus publishes tag `26.5` of `ghcr.io/cirruslabs/macos-tahoe-xcode`. The image is `sha256:923c98d32e40ffadb6e6815a9722124b7a57bdf7d7763a708a2b28d1970831bd`, and it holds `Xcode_26.5.app`, build 17F42, with `MacOSX26.5.sdk` (Version 26.5).

`scripts/launch-static/macos_sdk.py` reads it with the lazy layer reader of `lazy_sdks.py`: no Apple login and no disk reassembly. It downloaded 14.3 GB (`bytes_downloaded` 14325112878, 40 layer loads, peak RSS 21 GB) and wrote 3262 files, 344 MB in all, to `downloads/xcode-26.5-cirrus`. The pin is in that script, not in `scripts/sdk/xcode_images.py`, because that file is hashed into the `xcode-inputs` key and a change would force a cold build of several hours.

The macOS lanes are now per host version: `macos-26.5` reads Xcode 26.5's SDK and `macos-26.0` reads Xcode 26.0's. The old `sdk/macos-26.json` is gone.

No gate row changed: `changed 0 of 50`. The stand-in still mattered, because the 26.5 SDK adds exports that the 26.0 SDK lacks:

| Library | 26.0 exports | 26.5 exports | New in 26.5 |
|---|---|---|---|
| AppKit | 11015 | 11057 | 46 |
| Foundation | 41865 | 41930 | 93 |
| SwiftUI | 19468 | 19571 | 126 |

`DiskImageKit` is absent from the 26.5 SDK too, so `macos_lab` still fails on `load.dylib` on the 26.5 host, now against the right SDK.

## 3. Provisioned build

`scripts/launch-static/provisioned.sh` makes three IPAs with no Apple call. It uses the Dynacom team's existing certificates and the existing App Store profile `Dynacom iNIX Throwaway App Store` for `dev.inix.throwaway` (8.INIX-220). Secrets are decoded under a 0700 folder outside the repository and removed at the end. The IPAs stay out of the repository; their facts files are committed and hold no key material.

| Case | Signed with | Static fail rules |
|---|---|---|
| `prov-store-ios` | Apple Distribution, entitlements from the profile | `lifecycle.no-runloop` |
| `prov-devcert-ios` | Apple Development, same profile | `amfi.profile`, `lifecycle.no-runloop` |
| `prov-wrongteam-ios` | Apple Distribution, entitlements naming team `ZZZZZZZZZZ` | `amfi.profile`, `amfi.team`, `lifecycle.no-runloop` |

All three also carry the warning `amfi.store-profile`.

`amfi.profile` and `amfi.team` find nothing on the correct build and fire on both broken ones, with real certificates and a real profile. The gate now asserts the exact rule set of a `not-run` case that carries `predict`.

`lifecycle.no-runloop` is a true finding here. `examples/xcodeproj-ios-app` is a resource fixture whose `main` prints and returns.

New rule `amfi.store-profile`: a device target with a profile that lists no device and does not provision all devices. It warns. See section 1.

## 4. `inix build` and `inix sign`

`check.py verdict APP|IPA --swift-sdks DIR [--strict] [--out JSON]` reads the bundle, takes the target kind from the main executable's `LC_BUILD_VERSION`, finds the SDK of that platform in the Darwin Swift SDK bundle, and uses that SDK's version as the host OS. It exits 0 unless `--strict` meets `static-fail` or `unchecked`.

- Request field `launch_check`: `warn` (default), `strict` or `off`, in `build-request-v1` and `sign-request-v1`. `sign-request-v1` also takes `swift_sdks`, default `$INIX_SWIFT_SDKS`.
- `build_project.py` step 7 runs the check in `sandbox.sh`, because the bundle is untrusted, and writes `WORK/launch-static.json` and `launch_static` in `result.json`.
- The `sign` stage adds a second step that writes `OUT.launch-static.json`. A chained sign stage inherits the build's `launch_check` and `swift_sdks`.
- Both stages report the file as output `launch_static`.

Runs on this host:

```
launch-static ok: MultiApp.app ios-sim 27.0: static-clean  (static, not a runtime pass)
```

That is `inix build` of `examples/xcodeproj-multi` MultiApp, rc 0. `inix sign` of an ad hoc re-signing, with `launch_check` warn, gave rc 0 and verdict `static-fail`. With `strict` it gave rc 1:

```
check.py exited 1: launch-static FAIL: adhoc-strict.ipa ios 27.0: static-fail ['amfi.adhoc-restricted', 'amfi.device-adhoc', 'lifecycle.no-runloop'] (static, not a runtime pass)
```

`build_project.py` now always creates `--pkgs`. Before, a project without packages and a default `packages_dir` failed with `bwrap: Can't find source path`.

## 5. `launch-static-sdkcheck` in CI

The whole check cannot come from the existing recipe. `xcode-inputs.sh` builds one tree, the Xcode 27.1 pin. The gate also needs the 26.0, 26.5 and 27.0 simulator and macOS SDKs. The `xcode-lanes-inputs` recipe on PR #622 is not merged, and it holds only the tvOS, watchOS and visionOS platforms of the 26 and 27.0 lanes, with no iPhoneSimulator or MacOSX.

So:

- `launch-static-sdkcheck-ci` (`ci`: `xcode-inputs`) runs `sdkcheck --present-only`. In CI that covers the `ios-27.1` lane, the three provisioned cases. It fails if no lane is left.
- `launch-static-sdkcheck` stays a local cell for all lanes. Run it after an SDK pin changes.

## 6. Results

```
launch-static self-test ok
gate: 53 cases, 22 failures explained by a static rule, 26 launched cases with no static fail, 5 not run (3 with an asserted prediction), 0 mismatches []
gate: documented failures without a committed app, covered by a self-test fixture: 10; not statically detectable: 6 ['inix-396-visionos', 'inix-533-mesh', 'inix-533-argument-buffers', 'inix-429-swift-arm64e', 'inix-258-harness', 'inix-495-macos-uitest']
sdkcheck: 53 cases, 0 differ between the SDK and the committed slices []
```

## 7. Reproduce

```
python3 -I scripts/launch-static/macos_sdk.py extract --pin xcode-26.5-cirrus --out "$INIX_DOWNLOADS/xcode-26.5-cirrus" --layers 64
bash scripts/launch-static/provisioned.sh OUT      # env as scripts/xcodeproj-ingest/e2e_real.sh
python3 -I scripts/launch-static/collect.py --work WORK --downloads "$INIX_DOWNLOADS" --logs LOGS --prov OUT --out docs/research/artifacts/inix-593
python3 -I scripts/launch-static/check.py gate docs/research/artifacts/inix-593/gate.json --out docs/research/artifacts/inix-593/gate-results.json
python3 -I scripts/launch-static/check.py sdkcheck docs/research/artifacts/inix-593/gate.json --downloads "$INIX_DOWNLOADS"
```

`collect.py` keeps the committed facts of an app that is no longer on disk, so `--work` may be empty.

## 8. Follow-up

- Add iPhoneSimulator and MacOSX to `xcode-lanes-inputs` once PR #622 merges, then give `launch-static-sdkcheck` its CI recipe.
- Add a `launch_host_os` request field, so that a build can ask about an older host.
- Report the product of the `ios-ipados-lab` recipe, so that it gets the build-stage check.
- Run `altool --validate-app` on `prov-store` on the last Mac oracle pass, if the owner wants Apple's answer on that build.
