# INIX-593: static launch readiness on Linux

Task: INIX-593. Date 2026-10-31. Plan: `docs/research/inix-583-mac-retirement.md` (branch `inix-583`, PR #604). Reference launch table: `docs/research/inix-573-identity-launch.md` (PR #594, not merged at the time of writing; run 41098822407).

`scripts/launch-static/check.py` reads a built app on Linux and names causes that would stop it launching. **Every result here is static.** `static-clean` means that the tool found no static cause. It is not a runtime pass, and nothing in this row runs an app. Running apps on Linux belongs to INIX-596, INIX-597 and INIX-598, which this row does not replace. No Mac run was made for this row, and nothing new was downloaded.

## 1. Gaps first

- **The macOS 26.5 host is proxied by the macOS 26.0 SDK.** The launch table's macOS host is 26.5, and no 26.5 SDK is held. A symbol added in 26.1 to 26.5 would be reported as missing. No gate case hits this, but the lane is a proxy. Closed by INIX-607 (`docs/research/inix-607-launch-static-2.md`).
- **No lane is older than 26.0.** No SDK below 26.0 is held, so "built against 26, run on an older OS" is checked only through `minos`, not through symbols.
- **Device launch is untested.** The device rows in the gate fail at install on a simulator (`load.platform`). No case shows an app launching on a device, so the device rules have no positive evidence. Devices remain the last resort.
- **Profile rules are exercised only by synthetic fixtures.** The scaffolds carry no embedded profile. `amfi.profile` and `amfi.team` have self-test coverage and no committed launch case. INIX-607 runs them on a real provisioned build, statically.
- **Some rules are documented Apple behaviour without committed launch evidence:** `amfi.library-validation`, `amfi.der-missing`, `amfi.device-adhoc`, `plist.id-prefix`. A failure of these rules is a prediction, not something the gate has seen.
- **`metal.os` has no runtime evidence.** It has `resource` severity, so it can only warn.
- **The display name rule is evidenced for `com.apple.share-services` only.** `DISPLAY_NAME_POINTS` lists that point alone. Widgets without a display name launched (MultiApp on iOS 27, the WatchLab complication), so the rule does not cover them. Other extension points are unknown.
- **`lifecycle.*` rules are heuristics.** They read imports for a run loop entry point. An app that blocks in `main` by another route would be flagged wrongly, and an app that imports `UIApplicationMain` and never calls it would not be flagged.
- **`application-groups` counts as restricted whatever its prefix.** This matches the observed refusals (`group.` identifiers in `persist_net` and `ios_extensions`), but it was not tested with other prefixes.
- **`CodeResources` contents are not verified.** `sig.seal` compares the hash of the file with the CodeDirectory slot. The content of the seal against the bundle stays with `scripts/signing/adhoc.py` and INIX-590.
- **Fat arm64e selection is assumed.** For a fat binary with arm64e v0 and arm64, the tool assumes that the kernel picks arm64. No launch case covers this.
- **Test bundles are out of scope.** The Swift Testing symbol failure (INIX-195) is in a test bundle, which this tool does not read.
- **The `launch-static-sdkcheck` cell is not in CI.** It needs the 26 and 27.0 SDK trees. The offline cells work from committed slices, so CI does not notice an SDK that changes. Run the cell by hand after a new SDK pin.
- **Historic failures whose apps are gone are covered by synthetic fixtures.** Section 5 lists ten. A fixture shows that the rule fires on the same shape, not that the historic app was re-read.
- **visionOS was not compared.** No visionOS simulator launches any app on the VMs (INIX-396), so the two rows are predictions.

## 2. Design

The tool runs in two steps so that the rules work without an SDK:

1. `facts`: reads a bundle once into JSON. It records Mach-O slices, `LC_BUILD_VERSION`, dylib load commands, `LC_RPATH`, imports (chained fixups and bind opcodes), the export trie, the signature superblob, entitlements in XML and DER, Info.plists, profiles and metallib headers. No SDK is needed.
2. `slice`: records what an SDK answers for those facts, namely which dylibs exist and which of the wanted symbols they export, including re-exports.

`check` and `gate` evaluate the rules from those two inputs. `check --sdk DIR` does the same straight from an SDK tree. `sdkcheck` proves that both routes give the same findings.

- `scripts/launch-static/macho.py`: Mach-O reader, standard library only.
- `scripts/launch-static/tbd.py`: TAPI v4 YAML and v5 JSON. An arm64 process binds to an `arm64e-macos` stub. dyld opens the path, not the install name, so `F.framework/F` resolves through `Versions/A`.
- `scripts/launch-static/check.py`: rules, CLI, gate and self-test.
- `scripts/launch-static/collect.py`: regenerates `docs/research/artifacts/inix-593/`.

## 3. Rules

Severities: `install`, `launch` and `exit` give `static-fail`. `nested`, `resource` and `verify` give `static-warn`.

| Group | Rule | Reads | Evidence |
|---|---|---|---|
| Load | `load.dylib` | each non-weak load command resolves in the bundle (`@rpath`, `@executable_path`, `@loader_path`) or in the host SDK `.tbd` | INIX-537, INIX-117, INIX-573 |
| Load | `load.symbol` | each non-weak import exists in its two-level library, with re-exports, in the `.tbd` or the bundled dylib's export trie | INIX-526 |
| Load | `load.platform`, `load.minos`, `load.arch` | `LC_BUILD_VERSION` and slices against the host | INIX-573, INIX-245 |
| Plist | `plist.minos`, `plist.family`, `plist.identifier`, `plist.executable`, `plist.version`, `plist.id-prefix`, `plist.appex-display-name` | Info.plist against host and bundle | INIX-573, INIX-526 |
| Signature | `sig.missing`, `sig.invalid`, `sig.pages`, `sig.slots`, `sig.seal` | CodeDirectory page and special slot hashes | self-test; `sig.seal` seen as a `verify` warning |
| AMFI | `amfi.sim-entitlements` | restricted entitlements in a simulator binary (163 on 26.0 and 27.0); other entitlements below 27 only (162) | INIX-424, INIX-573, INIX-537 |
| AMFI | `amfi.no-profile` | identity signature, restricted entitlements, no profile (-413) | INIX-573 |
| AMFI | `amfi.adhoc-restricted` | ad hoc signature with restricted entitlements (-424), only where the target has SIP on | INIX-508, INIX-408 |
| AMFI | `amfi.ent-mismatch`, `amfi.der-missing`, `amfi.profile`, `amfi.team`, `amfi.device-adhoc`, `amfi.library-validation` | entitlements against signature and profile | self-test |
| Metal | `metal.container`, `metal.platform`, `metal.os` | every metallib: MTLB header, platform byte, library OS | self-test |
| arm64e | `arm64e.abi`, `arm64e.fixups`, `arm64e.sim` | ptrauth ABI version (macOS `MH_EXECUTE` needs v1), chained fixups, simulator refusal | INIX-206, INIX-429 |
| Lifecycle | `lifecycle.no-runloop`, `lifecycle.no-scene` | import heuristics | INIX-573, INIX-537 |

The evidence narrowed several rules, because a stricter version gave false positives on apps that had launched:

- A macOS `exec` loads an image with a newer `minos`. Only LaunchServices refuses it (-10825, INIX-526), so `plist.minos` depends on `--mode`.
- `get-task-allow` is refused by a simulator only below 27 (162, INIX-424). MultiApp launched on 27.0 with it (INIX-537).
- SIP-disabled `mac-vm-apple` on macOS 26.0 ran ad hoc MacLab with restricted entitlements (INIX-408).
- `sig.seal` on macOS has `verify` severity. A direct `exec` does not check the seal.
- A watch app nested in a phone app is skipped in the phone lane and checked with `--component` against the watch SDK.

## 4. Gate

Inputs: the nine scaffolds, built identity-signed from `origin/inix-573` (07dfbb2b) to match the launch table; the committed apps in `examples/runtime-artefacts/`; and the launch records of run 41098822407, trimmed in `docs/research/artifacts/inix-593/launch-573-xcode2{6,7}.json`.

Host lanes: simulator 26.0 uses `xcode-26-cirrus`; simulator 27.0 uses `xcode-27.0-cirrus`; macOS uses the `xcode-26-cirrus` MacOSX SDK.

```
launch-static self-test ok
gate: 50 cases, 22 failures explained by a static rule, 26 launched cases with no static fail, 2 not run, 0 mismatches []
gate: documented failures without a committed app, covered by a self-test fixture: 10; not statically detectable: 6 ['inix-396-visionos', 'inix-533-mesh', 'inix-533-argument-buffers', 'inix-429-swift-arm64e', 'inix-258-harness', 'inix-495-macos-uitest']
sdkcheck: 50 cases, 0 differ between the SDK and the committed slices []
```

Every failure with a committed app has a static cause. A launched case with no static fail shows that the rules gave no false positive on it. The launch itself is evidence from the cited run, not from this tool.

The two causes that the task named:

- An app targeting 27.0 on a 26 host: `plist.minos` and `load.minos` (`ios_lab`, `ios_extensions`, `tvos_lab` in the Xcode 26 rows).
- A framework only in macOS 27: `load.dylib` on `DiskImageKit`, which is absent from the 26 SDK and present in 27.0 (`macos_lab`), with `load.symbol` as a consequence.

Rows from the INIX-573 table (`x26-` Xcode 26.0 lane, `x27-` Xcode 27.0 lane). The remaining 18 cases, from committed apps, are in `docs/research/artifacts/inix-593/gate-results.json`.

| Case | Observed | Static verdict | Static fail rules |
|---|---|---|---|
| x26-ios_lab-sim | install-refused | static-fail | `plist.minos`, `load.minos` |
| x26-ios_lab-device | install-refused | static-fail | `load.platform` |
| x26-ios_extensions-sim | install-refused | static-fail | `plist.minos`, `load.minos` |
| x26-ios_extensions-device | install-refused | static-fail | `load.platform` |
| x26-watch_companion-ios | launched | static-clean | none |
| x26-watch_companion-watch | launched | static-clean | none |
| x26-ui_probes-sim | launched | static-clean | none |
| x26-persist_net-sim | launch-failed | static-fail | `amfi.sim-entitlements` |
| x26-media_hw_probes-sim | exited | static-fail | `lifecycle.no-runloop` |
| x26-tvos_lab-sim | install-refused | static-fail | `plist.minos`, `load.minos` |
| x26-tvos_lab-device | install-refused | static-fail | `load.platform` |
| x26-macos_lab-mac | launch-failed | static-fail | `load.dylib` |
| x26-ui_probes-mac | launched | static-clean | none |
| x26-persist_net-mac | launch-failed | static-fail | `amfi.no-profile` |
| x26-media_hw_probes-mac | exited | static-fail | `lifecycle.no-runloop` |
| x26-visionos_lab | not-run | static-fail | prediction only: `load.dylib`, `load.minos`, `load.symbol`, `plist.minos` |
| x27-ios_lab-sim | launched | static-clean | none |
| x27-ios_lab-device | install-refused | static-fail | `load.platform` |
| x27-ios_extensions-sim | install-refused | static-fail | `plist.appex-display-name` |
| x27-ios_extensions-device | install-refused | static-fail | `load.platform`, `plist.appex-display-name` |
| x27-watch_companion-ios | launched | static-clean | none |
| x27-watch_companion-watch | launched | static-clean | none |
| x27-ui_probes-sim | launched | static-clean | none |
| x27-persist_net-sim | launch-failed | static-fail | `amfi.sim-entitlements` |
| x27-media_hw_probes-sim | exited | static-fail | `lifecycle.no-runloop` |
| x27-tvos_lab-sim | launched | static-clean | none |
| x27-tvos_lab-device | install-refused | static-fail | `load.platform` |
| x27-macos_lab-mac | launch-failed | static-fail | `load.dylib` |
| x27-ui_probes-mac | launched | static-clean | none |
| x27-persist_net-mac | launch-failed | static-fail | `amfi.no-profile` |
| x27-media_hw_probes-mac | exited | static-fail | `lifecycle.no-runloop` |
| x27-visionos_lab | not-run | static-clean | prediction only: none |

`ios_extensions` in the Xcode 27 simulator row fails for `Share.appex` without a display name. The app also carries `amfi.sim-entitlements`, on the app and on six extensions. The listed rule is the one that explains the install refusal, which comes first.

`a-maclab-26`, `a-catalyst-adhoc-exec` and `a-catalyst-devid-notarised-exec` are `static-warn` and launched. Their warnings are `sig.seal` (`verify`) and `metal.os` (`resource`), which do not predict a launch failure.

## 5. Documented failures without a committed app

These apps are gone, so a self-test fixture reproduces the shape of each one and asserts the rule.

| Failure | Observed | Rule | Evidence |
|---|---|---|---|
| `inix-206-pac-macos-v0` | killed, rc 137, arm64e macOS executable with ABI v0 | `arm64e.abi` | `docs/research/inix-206-arm64e-pac.md` |
| `inix-206-arm64e-sim` | `simctl spawn` of an arm64e executable, rc 111 | `arm64e.sim` | `docs/research/inix-206-arm64e-pac.md` |
| `inix-429-bind-opcode` | dyld: bad bind opcode 0x00 | `arm64e.fixups` | `docs/research/inix-429-ptrauth-abi-version.md` |
| `inix-245-x86-sim` | could not use `dyld_sim`, exit 134 | `load.arch` | `docs/research/inix-245-vm-runtime-sim.md` |
| `inix-508-adhoc-restricted` | AMFI -424, exit 137 | `amfi.adhoc-restricted` | `docs/research/inix-508-rcodesign-restricted-entitlements.md` |
| `inix-424-sim-entitlements` | `LaunchdSimError` 162 on iOS 26.0 | `amfi.sim-entitlements` | `docs/research/inix-424-launch-and-watchos.md` |
| `inix-537-multikit` | Library not loaded: `/Library/Frameworks/MultiKit.framework/MultiKit` | `load.dylib` | `docs/research/inix-537-corpus-builds.md` |
| `inix-537-no-scene` | exited at once on iOS 27.0 | `lifecycle.no-scene` | `docs/research/inix-537-corpus-builds.md` |
| `inix-526-xcode-27-on-26` | Symbol not found: `_UIFontTextStyleBody` | `load.symbol` | `docs/research/inix-526-catalyst-app.md` |
| `inix-117-asan-moved` | Library not loaded: `@rpath/libclang_rt.asan_osx_dynamic.dylib` | `load.dylib` | `docs/research/inix-117-vm-runtime.md` |

## 6. Not statically detectable

| Failure | Observed | Why static checks cannot see it |
|---|---|---|
| `inix-396-visionos` | no visionOS simulator launches an app on the VMs, a stock app included | a fault of the simulator host, not of the app |
| `inix-533-mesh` | segfault in `drawMeshThreadgroups` on the macOS VM, Xcode's own library too | a limit of the paravirtual GPU at draw time; the library is byte-equal to Xcode's |
| `inix-533-argument-buffers` | `makeArgumentEncoder` traps (argument buffers tier 1) | a GPU capability of the host, read only at run time |
| `inix-429-swift-arm64e` | Swift arm64e fixtures: bus error, rc 138 | wrong pointer authentication in generated code; only executing the code shows it |
| `inix-258-harness` | tvOS and watchOS 27.0 lifecycle fail | a harness bug; the same artefacts passed in run 40657526030 |
| `inix-495-macos-uitest` | the macOS XCUITest runner launches the app but activation never completes | a property of the runner's GUI session, not of the bundle |

## 7. Reproduce

Offline, from committed inputs:

```
python3 -I scripts/launch-static/check.py --self-test
python3 -I scripts/launch-static/check.py gate docs/research/artifacts/inix-593/gate.json --compare docs/research/artifacts/inix-593/gate-results.json
```

With the SDK trees (needs `xcode-26-cirrus` and `xcode-27.0-cirrus` under the downloads folder):

```
python3 -I scripts/launch-static/check.py sdkcheck docs/research/artifacts/inix-593/gate.json --downloads "$INIX_DOWNLOADS"
```

For one app:

```
python3 -I scripts/launch-static/check.py facts App.app --out app.json
python3 -I scripts/launch-static/check.py check app.json --sdk "$SDK" --target ios-sim --os 27.0
```

Runner cells: `launch-static-selftest` and `launch-static-gate` (offline), `launch-static-sdkcheck` (toolchain, not in CI).

## 8. Follow-up

- Hold a macOS 26.5 SDK slice, or a later Cirrus image, so that the macOS lane stops being a proxy.
- Add a real provisioned build to the gate, so that `amfi.profile` and `amfi.team` get a committed case.
- Connect the result to `inix build` or the verdict stage, so that a built app gets a static verdict by default.
- Cite the INIX-573 doc from `main` once PR #594 merges.
