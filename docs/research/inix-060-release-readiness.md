# 11.INIX-060: final release readiness and the latest-SDK policy

Gaps first: the gate is red today in 21 of 37 cells (listed below). Two reasons are not yet fixable in this row: `xcode_images.STABLE` does not exist until 5.INIX-518 (#528) lands, so every canary cell and the stable-lane cell are red for want of a stated per-platform SDK; and most scaffold evidence records predate the signing work, so their `signing` stage reads `not_run` although the capability matrix shows signing demonstrated per platform. The gate does not hide either: a cell is green or red, never skipped.

## Policy

A release of iNIX is ready when all of these hold, each read from committed data (no cell is typed in by hand):

1. **Clean scaffold builds on x86 Linux** (`scaffold-build:<scaffold>`). Every scaffold in `examples/shared-core/coverage.json` that names an evidence record has `evidence-v1` records with a Linux x86_64 host, no Apple build execution, a clean source tree, `compile` and `link` pass, and every build of its coverage section `pass`.
2. **Current-API canaries pass** (`canary:<platform>`). The canaries of 5.INIX-028 compile, link and pass their gate (`inix-028-evidence.json`), and the canary floor of the platform (`examples/api-canaries/canaries.json`) is not above the SDK the stable lane pins. A floor the pin cannot reach is a red cell, so the policy cannot claim latest-API support from an older SDK.
3. **Complete resource and signing evidence.** Per platform (`resources-signing:<platform>`): the capability matrix (`scripts/capability-matrix`) says the `resources` and `sign` stages are *demonstrated*; `partial` with stated limits is red, because the release needs completeness, not a statement about the gap. Per scaffold (`resources-signing:<scaffold>`): a scaffold whose packaging passed has resource processing and signing `pass` or `not_applicable` in its evidence, not `not_run` or `fail`.
4. **Runtime and distribution results stated for each platform** (`runtime-distribution:<platform>`). The matrix has a `run` and a `distribute` cell with a known state (demonstrated, partial, unsupported or unverified) and citations; anything but demonstrated also carries its limits or an owner row. *Stated* is the requirement: an honest `partial` or `unsupported` is green here, a missing or uncited cell is red. (Demonstrated is required where item 3 asks for it.)
5. **Separate stable and beta lanes** (`sdk-lane:stable`, `sdk-lane:beta`).
   - The stable lane is `xcode_images.STABLE` (5.INIX-518; until it lands, the `xcode-27-cirrus` pin, which has no per-platform SDK table and is therefore red). The gate fails when the pin is older than the newest public stable Cirrus image (`ghcr.io/cirruslabs/macos-tahoe-xcode`, tags that are plain version numbers). A beta or rc tag in the stable pin is red.
   - The beta lane is reported on its own: beta and rc tags newer than the newest stable image are listed and never counted as stable support. No beta pin is required.
   - Nobody may pin an older SDK and call it latest: the stable-lane cell and the canary floors are the check.

The newest public image is read from the committed snapshot `docs/research/inix-060-cirrus-tags.json` (offline, deterministic, so CI never depends on GHCR); `readiness.py check --live` reads the registry instead, and a release job must use `--live`.

## The machine check

`python3 -I scripts/release/readiness.py check` exits 1 unless every cell is green (use it in the release job, with `--live`); `report` prints every cell and always exits 0; `--json OUT` writes the cells. `--self-test` flips each gate red with a mutated copy of the real inputs (a failed compile, an aarch64 host, Apple build execution, a dirty tree, a failing build, a floor above the SDK, a stale pin, a beta pin, a missing or uncited stage, a packaged scaffold with unsigned output) and shows that a newer beta never changes the stable lane and that a pin at the newest tag with a full SDK table turns the stable and canary cells green.

CI cells (`scripts/runner/manifest.json`, offline, in the `Python self-tests` step): `release-readiness-selftest` and `release-readiness-report`. The report cell passes while the gate is red, so CI shows the state without blocking; the release job is the one that runs `check`.

## Red today (2026-10-30, 16 green, 21 red)

| Cell | Why |
|---|---|
| `scaffold-build:ios_lab`, `scaffold-build:visionos_lab` | the evidence records (`inix-235`, `inix-037`) were produced from a dirty tree; rebuild from a clean tree to close |
| `canary:macOS`, `iOS`, `tvOS`, `watchOS`, `visionOS` | no per-platform SDK table until `xcode_images.STABLE` lands (5.INIX-518, #528); with it, iOS 27.1 and the others 27.0 meet the floors (the self-test shows this) |
| `resources-signing:iOS`, `iPadOS`, `tvOS`, `macOS`, `watchOS`, `visionOS` | `resources` is `partial` in the matrix on every platform (Icon Composer layered glass, tvOS 473 of 475 renditions, the Core Data `.omo` refusals, watchOS slots actool places none, `.reality` on Linux); `sign` is demonstrated |
| `resources-signing:ios_lab`, `media_hw_probes`, `persist_net`, `tvos_lab`, `ui_probes`, `visionos_lab`, `watch_companion` | the scaffold evidence records have signing `not_run` (visionos_lab also resource processing); signing is demonstrated in the matrix by later rows, the scaffold records were not regenerated |
| `sdk-lane:stable` | the stable pin is Xcode 27, the newest public Cirrus image is 27.1, and `STABLE` is absent (5.INIX-518) |

Green: `scaffold-build` for 7 of 9 scaffolds, `resources-signing` for `ios_extensions` and `macos_lab`, `runtime-distribution` for all six platforms (iOS, iPadOS, tvOS: demonstrated; macOS run partial; watchOS partial; visionOS run unsupported with its limits), and `sdk-lane:beta` (no beta newer than 27.1 exists; the Cirrus beta tags stop at 27-beta-6).

## Follow-ups (not done here)

- 5.INIX-518 (#528) closes the stable lane and the canary cells; re-run `report` after it merges.
- Regenerate the scaffold evidence records from a clean tree with the signing stage run, to close the scaffold cells.
- Per-platform `resources` stays partial until the listed actool/Core Data/RealityKit gaps are closed or the row decides the platform ships with stated limits (then item 3 needs an owner decision, not a code change).

## 11.INIX-548: the scaffold evidence regenerated

Seven scaffold records (`inix-024`, `025`, `026`, `031`, `036`, `037`, `235`) were rebuilt from a clean committed tree against the Xcode 27.1 stable tree, with resource processing and ad hoc signing run on Linux (`scripts/signing/stage.py` in each harness, every signature checked by `scripts/signing/adhoc.py`). `adhoc.py` now expects SHA-256 alone on watchOS device code from minimum OS 12, as the codesign stand-in writes it. Not regenerated: `inix-030` (ios_extensions, already clean and signed; rebuilt for the check only) and `inix-032` (macos_lab, already clean and signed; its Swift Build step failed in this environment, see the PR). Development-identity signing was not added: the scaffold harnesses sign ad hoc, and the identity route is `scripts/signing/sign_ipa.py` (11.INIX-516).

Readiness after: 31 green, 6 red (all `resources-signing:<platform>`: `resources` is `partial` in the capability matrix). Before: 22 green, 15 red with #528 merged (16 green, 21 red before it).
