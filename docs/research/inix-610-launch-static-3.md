# INIX-610: launch-static, third pass

Task: INIX-610. Date 2026-10-31. Follows INIX-607 (`docs/research/inix-607-launch-static-2.md`, PR #624), whose follow-ups 1 to 3 this is.

The branch is `origin/inix-607` plus `origin/main`. It also merges `origin/inix-585b`, the branch of PR #622, because #622 is not merged and the change to `xcode-lanes-inputs` builds on it. Until #617, #622 and #624 merge, this PR carries their commits too.

**Every result here is static.** No Mac run, no Apple call and no new download were made. The Xcode 26.5 image was read again through the existing lazy path, as in INIX-607.

## 1. Gaps first

- **The new `xcode-lanes-inputs` bundle has not been built in CI.** Its key changes, so the first CI run on this branch does a cold build. That run reads three Cirrus images and holds the `inputs` job for hours. The 26.5 lane was run locally through the recipe's exact code path, `lazy_lanes.py` with `INIX_LAYER_CACHE` and 16 layers. The 26.0 and 27.0 stub passes were not run through `lazy_lanes.py`. Their CI-layout trees here were filtered from the local full trees with the same rule.
- **The stubs hold only what `sdkcheck` reads.** They are the `.tbd` files, SDK settings and links of iPhoneSimulator and MacOSX, so they cannot compile. If a later cell needs full iPhoneSimulator or MacOSX SDKs for the 26 or 27.0 lane, it needs `--platforms` instead, at several GB each.
- **The lab recipe checks the device product only.** `product.json` lists all three signed slices, but the request platform is `ios`, so `product` is the device app. Ad hoc on a device, it is always `static-fail` (`amfi.device-adhoc`). Strict mode on the lab recipe therefore always fails, unless an identity signature comes in through the sign stage.
- **`launch_host_os` does not pick another SDK.** It only changes the host version that `minos` and the version rules compare with. Symbols are still looked up in the build's SDK, so a symbol missing on the older host is not found. For that, run `sdkcheck`-style lanes or `check.py check --sdk`.
- **The memory limit of this pane.** A 48-layer extraction (24 GB) hit the pane's 20 GB soft limit, and one later run was killed partway. The recipe's 16 layers fit. A partial stub tree is caught: on one, `sdkcheck` reported `18 differ`.

## 2. Lane bundle: iPhoneSimulator and MacOSX

`scripts/sdk/lazy_lanes.py` takes `--stubs-out DIR --stub-platforms A,B`. In the same pass over an image, it also writes the stub tree of those platforms. `--platforms` may be empty. It holds the Xcode 26.5 pin, which `scripts/launch-static/macos_sdk.py` now imports.

`scripts/ci/xcode-lanes-inputs.sh` builds:

- `lanes/xcode-26-cirrus` and `lanes/xcode-27.0-cirrus`, as before;
- `stubs/xcode-26-cirrus` and `stubs/xcode-27.0-cirrus`, the iPhoneSimulator and MacOSX stubs;
- `stubs/xcode-26.5-cirrus`, the MacOSX 26.5 stubs.

`env` exports `INIX_XCODE_LANES_STUBS`, and `push` packs `stubs` with `lanes`.

Uncompressed stub sizes:

| Stub tree | Size |
|---|---|
| `xcode-26-cirrus` | 0.36 GB |
| `xcode-27.0-cirrus` | 0.51 GB |
| `xcode-26.5-cirrus` | 0.34 GB |

The 26.5 lane run downloaded 2.5 GB, with 298 layer loads, and wrote 3262 files. Its tree equals the INIX-607 tree (`diff -rq`: no difference).

## 3. Full `sdkcheck` in CI

`check.py sdkcheck` takes `--downloads` more than once and uses the first root that holds a lane's tree. The cell `launch-static-sdkcheck` now has `ci: xcode-inputs,xcode-lanes-inputs`, group `shared`, and roots `{downloads}`, `{xcode_lanes}` and `{xcode_lanes_stubs}`. The partial `launch-static-sdkcheck-ci` of INIX-607 is gone.

On a local copy of the CI layout, built from those three roots:

```
sdkcheck: 53 cases, 0 differ between the SDK and the committed slices []
PASS    launch-static-sdkcheck (246864 ms)
```

## 4. `launch_host_os`

The request field `launch_host_os` is in `build-request-v1` and `sign-request-v1`. It is a version such as `26.5`; any other value is refused with exit 2. It reaches:

- `build_project.py --launch-host-os`;
- `check.py verdict --os` in the build and sign stages;
- a chained sign stage.

## 5. `ios-ipados-lab` product

`scripts/ios-lab/run.py` writes `WORK/product.json` (`inix-product-v1`): `product` is the signed device app, and `products` lists every signed slice. The lab recipe of `inix build` adds the step `check.py verdict --product-json WORK/product.json --xcode-sdks DOWNLOADS/xcode-27-cirrus/sdks`. It reports `product` and `launch_static`.

A real `inix build` of `examples/ios-ipados-lab` gave rc 0, warn mode. The check gave `static-fail ['amfi.device-adhoc']` against iOS 27.1, a true finding for an ad hoc device app. The build needs `INIX_WINE` and `INIX_METAL_CACHE` for its Metal library. Without them `metal-iphoneos` fails with `wine not found`, as before this row.

## 6. Strict through `inix build`

Three real `inix build` runs of `examples/xcodeproj-multi` MultiApp for `ios-simulator`. MultiApp has `MinimumOSVersion` 17.0.

| Request | rc | Result |
|---|---|---|
| `launch_check` strict, `launch_host_os` 16.0 | 1 | `failed`, stage `launch-static` |
| `launch_check` warn, `launch_host_os` 16.0 | 0 | built, warning recorded |
| `launch_check` strict, `launch_host_os` 27.0 | 0 | built, `static-clean` |

The strict 16.0 run failed with:

```
launch-static FAIL: MultiApp.app ios-sim 16.0: static-fail ['amfi.sim-entitlements', 'load.minos', 'plist.minos'] (static, not a runtime pass)
```

`amfi.sim-entitlements` is expected below iOS 27 for a signature with `get-task-allow` (8.INIX-424).

## 7. Follow-up

- Watch the first cold build of `xcode-lanes-inputs` in CI, and record its time and bundle size.
- If an identity-signed lab build is wanted in strict mode, chain the sign stage with a real profile (INIX-607 `provisioned.sh`).
