# INIX-050: can compatibility execution fill the native gaps?

Task: 9.INIX-050 in `TASKS.md`. Date: **2026-10-18**. This is an evidence synthesis. Nothing was emulated or run beyond a check that every cited path exists (`docs/research/evidence/inix-050-evidence.json`). It does not satisfy any platform acceptance gate.

## 1. Decision

**No compatibility execution route on x86-64 Linux fills any Apple-host-only gap today, except the Wine route for the Windows-shipped Metal tools.** For every other tool class the answer is native reimplementation. Where a native reimplementation is partial, the gap is checked against a Mac oracle runner, which gives reference output only and is never a build step.

Why each route fails or holds:

| Route | Verdict | Evidence |
|---|---|---|
| Darling | Cannot run any tool. Every Xcode 26.0 tool is arm64 only (63 of 63 Mach-O files); Darling ships `x86_64` and `i386` and is not a CPU emulator. The frameworks the tools need (CoreUI, `IDE*`/`DVT*`, CoreML, Intents, RealityKit, CoreSimulator) are also missing. The runtime was not tried: the binary needs setuid root. | `docs/research/inix-045-apple-host-dependencies.md` section 2, `docs/research/inix-046-darling-evaluation.md` sections 1 and 5 |
| QEMU | Upstream `vmapple` is built only with HVF (macOS hosts). `qemu-user` loads ELF only. No Apple Silicon macOS guest under TCG was found on any host. TCG itself covers the Apple core features, so the CPU is not the blocker. | `docs/research/inix-047-qemu-arm-emulation.md` sections 1 to 3 and 5 |
| macOS guest on x86 Linux | Blocked. IPSW listing, AEA decryption, hardware model, machine identifier and blank disk work on Linux. Auxiliary storage, AVPBooter, Apple personalisation and the installer do not. 9.INIX-049 was not attempted for that reason and stays blocked. | `docs/research/inix-048-linux-guest-bootstrap.md`, `docs/research/evidence/inix-048-evidence.json` |
| Wine, Windows-shipped tools | Holds for Apple's Metal Developer Tools for Windows only. No other Apple host tool class ships a Windows build. | `docs/research/inix-168-metal-wine.md`, `inix-169-metal-pipeline.md`, `inix-170-wine-metal-tools.md` |

The Mac oracle runner (`mac-vm-apple`, workflow_dispatch only, workflows `actool-oracle.yml`, `ib-oracle.yml`, `apple-tools-oracle.yml`, `xcodebuild-oracle.yml`, `xcode-bundles-oracle.yml`) is not compatibility execution. It runs Apple's own tools on Apple hardware for comparison. A Linux user has no such runner, so it cannot close a build gap. evidence-v1 records its output in `oracles` and never as a build input (4.INIX-105).

## 2. Per tool class

| Tool class | Compatibility execution fills it now? | Answer | Evidence | Open gaps |
|---|---|---|---|---|
| `ibtool` | No. Darling: arm64 plus `IDEInterfaceBuilderKit`, `CoreUI`, `AppKit` missing. QEMU and guest: blocked. No Windows build. | Native reimplementation (partial) with Mac oracle for reference | `inix-046-darling-evaluation.md` section 3; `inix-019-ib.md`; `evidence/inix-019-evidence.json`; `inix-115-xib-compiler.md` | 4.INIX-114 (tvOS exit 255, blocked), 4.INIX-119 |
| `actool` | No. Same two blockers. | Native reimplementation (partial: viraptor/actool plus our writers) with Mac oracle | `inix-018-assets.md`; `evidence/inix-018-evidence.json`; `inix-045-apple-host-dependencies.md` section 3.2 | 4.INIX-106, 3.INIX-122, 4.INIX-233, 4.INIX-234, 7.INIX-238 |
| `momc`, `mapc` | No. `IDEModelFoundation`, `IDE*`, `DVT*` missing, arm64 only. | Native reimplementation (partial: object graph for String attributes and relationships; `mapc` only usage text) with Mac oracle | `inix-046-darling-evaluation.md` section 3; `inix-021-metal-coreml.md`; `evidence/inix-021-evidence.json` | 4.INIX-126, 4.INIX-127 |
| `coremlc` | No. `CoreML`, `MIL`, `VideoToolbox` missing, arm64 only. | Native reimplementation (partial: byte-identical for the one-layer fixture) with Mac oracle | same as `momc` | 4.INIX-126, 4.INIX-127 |
| Metal (`metal`, `metallib`, TextureConverter, `metal-*`) | **Yes, by the Wine route.** Apple's `metal.exe` 32023.850 and `metallib.exe` run under a portable Wine 11.19 in an offline namespace. 22 corpus cases compile and a second run is identical. The 4.INIX-021 fixtures equal the oracle after canonicalisation, not byte for byte. TextureConverter writes valid KTX2 in 22 formats. Swift Build calls it through `metal` and `metallib` stand-ins. | Windows build under Wine. A native Linux MSL front end does not exist (4.INIX-021), so there is no native alternative for general shaders. | `inix-168-metal-wine.md`; `evidence/inix-168-evidence.json`; `inix-169-metal-pipeline.md`; `inix-170-wine-metal-tools.md` | 4.INIX-126 (load on Apple hardware), 4.INIX-199, 4.INIX-200, 4.INIX-231, 4.INIX-232, and the licence review in 4.INIX-288 |
| `realitytool` | No. Darling: `RealityIO`, `RealityFoundation`, `CoreRE`, `CoreSimulator` missing. No Windows build. | Native reimplementation is not possible for `.reality`; fallback is a USDZ packer. Mac oracle run is the only way to see Apple output. | `inix-045-apple-host-dependencies.md` section 3.2 (irreducible); `inix-148-reality-assets.md` | 7.INIX-249, 7.INIX-250 |
| `codesign`, `notarytool`, `stapler` | Not needed. `rcodesign` (Rust, Linux) signs, verifies, submits and staples. | Native reimplementation (partial: the live Apple service step is untested) | `inix-045-apple-host-dependencies.md` section 3.3; `inix-042-macos-direct-dist.md` (`inix-042-results.json`); `inix-189-maclab-swbuild.md` | 8.INIX-269 (needs owner certificate), 8.INIX-270, 8.INIX-271 |
| Simulators (`simctl`, CoreSimulator) | No. `simctl` is a script that calls a private arm64 framework not in the image. Darling infeasible, QEMU and guest blocked. | Neither native nor Wine. Device-based validation stays the separate option. A Mac oracle runner can run the simulator. | `inix-046-darling-evaluation.md` section 3; `inix-047-qemu-arm-emulation.md` | 10.INIX-054, 10.INIX-258 |
| `xcodebuild` | Not needed and not possible: a 100 KB launcher over arm64 `DVTFoundation` and `IDEFoundation`. | Native reimplementation: Swift Build (the open engine inside `XCBBuildService`) plus patches and stand-ins | `inix-045-apple-host-dependencies.md` section 3.3; `inix-189-maclab-swbuild.md`; workflow `xcodebuild-oracle.yml` | None from this decision; project ingestion is covered by 3.INIX-014 and 3.INIX-082 |

## 3. Comparison asked for by the row

- **Fidelity.** Wine runs Apple's own compiler, so the output matches the oracle after canonicalisation, with source path, compiler ident and SDK flag differing. Native writers match byte for byte only on narrow fixtures (coremlc one layer, XIB and storyboard subset, asset images). Darling, QEMU and the guest have no output to compare.
- **Performance.** Not measured here. Wine compile times are in 4.INIX-200. TCG speed for a macOS guest is an estimate only in `inix-047-qemu-arm-emulation.md` section 6 and cannot be tested because no guest boots.
- **Maintenance.** Wine depends on one pinned installer, one pinned Wine build and a licence reading that is not yet reviewed. Native writers depend on reverse-engineered formats that change with each Xcode (Xcode 26.0 was the reference; 27.x is untested in most oracles). Darling and QEMU would need Apple arm64 support that nobody ships for x86-64.

## 4. What would reopen the question

- A Darling release that runs arm64 Mach-O on x86-64, plus the missing frameworks. Neither exists.
- A QEMU machine that boots an Apple Silicon macOS guest under TCG, or a Linux-only supply of aux storage and AVPBooter.
- A Windows build of any other Apple tool.

Until then, 9.INIX-049 stays blocked and no acceptance gate may rely on compatibility execution.

## 5. Not checked

Nothing was run under Darling, QEMU or a guest in this task. Xcode 27.x tool architectures are unknown (9.INIX-045 used the Xcode 26.0 image). Licence terms for Wine use are not reviewed (row 4.INIX-288).
