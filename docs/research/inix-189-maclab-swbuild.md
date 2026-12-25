# INIX-189: the macOS lab through Swift Build's CodeSign tasks

Row 3.INIX-189. Date 2026-10-18. Result: **partial. `swbuild` (Swift Build 6.4.1 with patches 0001 to 0008) builds `examples/macos-lab` as a universal (arm64 and x86_64) app with an XPC service, a login item, a tool and a plug-in through the DEVELOPER_DIR stand-ins. Its CodeSign tasks run the `codesign` stand-in once per product, nested code first and the app last, and the result passes the 3.INIX-166 `print-signature-info` assertions and the 3.INIX-167 `adhoc.py` verifier. `verify.py` rejected 12 entitlement checks on that output (fixed by INIX-223) and `run.py` still built with direct `swiftc` (switched by INIX-224, see `inix-223-224-maclab-swbuild-run.md`).**

## 1. What was built

`scripts/macos-lab/swbuild_pif.py` writes a JSON PIF for six targets and the build-parameters file (the in-memory Darwin Swift SDK of `scripts/swiftbuild/standins/app_pif.py`):

| target | product type | notes |
|---|---|---|
| ShareCore | static library | `examples/shared-core`, linked into the app |
| LabXPCService | `xpc-service` | `XPCService.entitlements` |
| LabLoginItem | `application` | `LoginItem.entitlements` |
| lab-helper | `tool` | `Tool.entitlements` |
| LabPlugIn | `bundle` (`mh_bundle`) | no entitlements file |
| MacLab | `application` | the lab sources, `App.entitlements`; depends on all five, four copy-files phases embed the products at `Contents/XPCServices`, `Contents/Library/LoginItems`, `Contents/PlugIns` and `Contents/Helpers` |

All targets: macOS 27.0, `ARCHS = arm64 x86_64`, `ENABLE_HARDENED_RUNTIME = YES`, ad hoc identity `-`, manual signing, `COPY_PHASE_STRIP = NO` (the embed step otherwise runs `/usr/bin/strip`), `CODE_SIGN_INJECT_BASE_ENTITLEMENTS = NO`. The embed phases do not set code-sign-on-copy: a re-sign on copy would drop the per-target entitlements, so each nested product keeps the signature of its own CodeSign task.

`scripts/macos-lab/swbuild_sign.py` makes the DEVELOPER_DIR (`make_developer_dir.py --standins`), compiles the MainMenu nib, writes the PIF, runs `swbuild build --target MacLab`, reads the JSON message stream and asserts:

- `check_tasks`: exactly five `Sign` tasks (ShareCore is not signed); each runs `DEVELOPER_DIR/usr/bin/codesign --force --sign - --timestamp=none -o runtime --entitlements TARGET.xcent --generate-entitlement-der PATH`; the `.xcent` of each product holds the lab's entitlement keys of that product; the four nested products are signed and copied before the app, and the app is signed last; no task runs `/usr/bin/codesign`.
- `codesign_assert.py` (3.INIX-166) on the app, XPC service, login item, tool and plug-in executables inside the built app (the plug-in since 3.INIX-357): `ADHOC` and `RUNTIME` flags, the entitlements blob and the DER blob with the same keys.
- `adhoc.verify` (3.INIX-167) on the app: page hashes, special slots, both slices, nested cdhashes against `CodeResources`.
- `verify.py` (3.INIX-032, unchanged): 177 of 189 checks hold, every one of the 12 failures is an entitlement check.
- Negative: a DEVELOPER_DIR without `usr/bin/codesign` fails the CodeSign task with `unable to spawn process '.../usr/bin/codesign' (No such file or directory)`.

## 2. What Swift Build did that `run.py` does not

Real task order (one run): `Sign LabPlugIn.bundle`, `Sign lab-helper`, `Sign LabXPCService.xpc`, `Sign LabLoginItem.app`, then the four `Copy` tasks into the app, then `Sign MacLab.app`. Nested signing order between siblings varies with scheduling; only nested-before-parent is fixed by the dependencies.

- The entitlements passed are not the lab's files but `TARGET.xcent`, which Swift Build writes from them. The `swbuild` console (`PlanningOperationDelegate.provisioningTaskInputs`) adds `application-identifier = PRODUCT_BUNDLE_IDENTIFIER` to every ad hoc signature, so the plug-in, which has no entitlements in `run.py`, is signed with that key alone. The assertions therefore expect the lab's keys plus `application-identifier`.
- `--identifier` is not passed; `rcodesign` takes it from `CFBundleIdentifier`.
- Superseded by 3.INIX-292 and 3.INIX-357: `rcodesign` alone writes no DER entitlements blob for the plug-in (an `MH_BUNDLE`); the `codesign` stand-in now does, and `swbuild_sign.py` asserts it with `codesign_assert.py` (see `inix-357-der-standin-lab.md`).

## 3. Swift Build and stand-in changes

- Patch 0008 (`SWBTaskConstruction`): the `RegisterWithLaunchServices` task of a macOS app looked only at `/System/Library/.../lsregister`; it now asks the executable search path first. `standins/lsregister.py` (`lsregister -f -R -trusted PATH`) registers nothing and checks that `PATH` is a bundle folder.
- `standins/embeddedBinaryValidationUtility.py`: `ValidateEmbeddedBinary` runs after the login item `.app` is copied. The stand-in checks that the embedded bundle's `CFBundleIdentifier` is prefixed by the parent's and that `CFBundleVersion` and `CFBundleShortVersionString` equal the parent's; it refuses any identity but `-`. It does not check the signature or a team (Apple's tool does).
- `make_developer_dir.py --standins` installs both. `CreateUniversalBinary` needs `lipo`: the driver puts a symlink to `llvm-lipo` on `PATH` (no Xcode toolchain here).
- The patch number 0008 may collide with another open row; renumber on merge.

## 4. Run

```
systemd-run --user --scope -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n19 \
  python3 -I scripts/macos-lab/swbuild_sign.py --downloads DIR --work DIR --repo . --bundle DARWIN.artifactbundle \
    --swbuild SWBUILD --rcodesign BIN --viraptor BIN --json result.json
```

About 5 minutes (universal build of the lab plus the negative). Manifest cells: `macos-lab-swbuild-pif-selftest`, `macos-lab-swbuild-sign-selftest` (offline) and `macos-lab-swbuild-sign` (toolchain; needs `INIX_DOWNLOADS`, `INIX_SWBUILD`, `INIX_BUNDLE`, `INIX_RCODESIGN`, `INIX_VIRAPTOR`).

## 5. Not done

- `verify.py`'s signing map refuses `application-identifier` (no profile) (the plug-in's DER blob was fixed later, INIX-292): 12 of its 113 checks fail on the swbuild output. Decide whether to strip the key, accept it, or change the map: INIX-223.
- `run.py` still compiles with direct `swiftc` and `clang`, assembles with the INIX-022 assembler and calls the stand-in itself; the `.pkg` and `.dmg`, the 028 canary gate (needs the canary objects) and the 27 negatives run on that bundle, not on the swbuild one. Switching the lab to this build, and the embed stand-in's missing signature and team checks, are INIX-224.
- Debug configuration only, no archive or install action, no real identity; nothing ran on Apple hardware.
