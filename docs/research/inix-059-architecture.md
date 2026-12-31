# 11.INIX-059: architecture selection and implementation gaps

Date 2026-10-29. Base: origin/main at 9f1fe321 (after #508). Nothing was run for this row; every claim is read from committed documents, `TASKS.md`, or the open PRs named below. Effort figures in section 3 are estimates, not measurements, and are marked as such.

Inputs read:

- 11.INIX-057 output: `docs/decisions/inix-057-backend-boundaries.md` (owner approved 2026-10-23, #351). It chooses the interface shape (Go orchestrator over six stage contracts), not the execution architecture.
- 11.INIX-058: `docs/research/inix-058-verdict.md` (#508). Cited below as "058 section N".
- Capability matrix: PR #515 (branch inix-511, open, not merged). Its tables agree with 058 sections 3.1 to 3.5; where the two could differ, 058 is cited.
- `TASKS.md` on origin/main plus board PR #519 (open): it marks 7.INIX-497 and 7.INIX-508 done and adds 7.INIX-512 and 7.INIX-513. Rows from #519 are cited as "(#519)".

## 0. The two hard requirements

Both are stated in `TASKS.md`, "Requirements and evidence".

- **R1, Linux container.** All compilation, resource generation, packaging and signing run inside a `linux/amd64` container on x86-64 Linux. The container build needs no KVM, no privileged mode and no Docker socket. No hosted Mac, remote Apple service, Apple hardware bootstrap job or cached Mac-generated intermediate may stand in. Copied vendor SDK inputs are allowed; generated intermediates are not.
- **R2, latest SDK.** Required targets are the latest stable iOS, iPadOS, macOS and tvOS (watchOS and visionOS reported separately). "Latest" means compiling against the current SDK and exercising its new APIs. Betas are tracked apart from stable.

The owner's binding negative results apply to every option (058 section 1.1): no simulator on x86 Linux (9.INIX-054 #366, 9.INIX-441 #415), Darling closed (9.INIX-046), ARM macOS under QEMU closed (9.INIX-047), no Linux-only macOS guest (9.INIX-048, 9.INIX-080, 9.INIX-081 #433, 9.INIX-050). Runtime and install therefore stay simulator-on-Mac evidence; the Mac is an oracle only.

## 1. The decision

**Select compatibility-assisted: native Linux reimplementation for everything, plus Apple's own Windows Metal tools under Wine for Metal only. No emulated guest.** The Go orchestrator and six stage contracts of 11.INIX-057 sit on top of it.

### 1.1 Options scored

| Option | R1 (container, no Mac, no KVM) | R2 (latest SDK, new APIs) | Verdict |
|---|---|---|---|
| A. Native-only | Meets for compile, link, sign, package: Linux-built iOS, tvOS and macOS packages came from `RUN --network=none` linux/amd64 builds with LLVM 23 and rcodesign 0.29.0, with Mach-O, CodeResources and CodeDirectory checks passing (INIX-064, INIX-066 in `TASKS.md`; manifest sha256 `582aa6654f28...`, `7c8bd5cbedd4...`, `2c409c183411...`). No Mac produced any stage artefact (058 section 5). | Compile and link meet R2 against the 27.0 SDK for all six platforms (058 sections 3.1 to 3.5, `inix-007-evidence.json`, `inix-008-evidence.json`). Resources are partial (section 2). **Metal fails:** no open MSL front end exists and general MSL to AIR on Linux is impossible (4.INIX-021, `inix-021-metal-coreml.md`; 058 section 1.1). A shader-bearing app cannot build. | Fails R2 for any app with `.metal` sources. |
| **B. Compatibility-assisted (A + Wine for Metal)** | Meets as A. Apple's `metal.exe` 32023.850 and `metallib.exe` run under portable Wine 11.19 in a rootless user and network namespace (`unshare -U --map-user ... -n`, `docs/research/inix-168-metal-wine.md`); 22 corpus cases compile and a second run is identical (`inix-050-compat-decision.md` section 2). **Not shown:** that `unshare -U` works inside an unprivileged Docker build container (gap J). | As A, plus Metal: 56 of 56 Linux-written metallibs byte-equal to Xcode 26.0 (4.INIX-414 #367); Core ML 10 of 10 byte-identical (4.INIX-127 #298). Not shown against Xcode 27 Metal. Owner accepted the licence risk (4.INIX-288), and licensing is outside this investigation. | **Selected.** Meets R1 and R2 for every stage that is demonstrated; remaining shortfalls are gaps G1 to G11. |
| C. Emulated guest (Darling, QEMU, macOS guest, Linux-only bootstrap) | No route exists. Darling ships x86_64 and i386 only and every Xcode tool is arm64 (63 of 63 Mach-O files; 9.INIX-046, 9.INIX-045). Upstream `vmapple` needs HVF and local QEMU 11.0.3 is TCG only (9.INIX-047). Apple TSS signed a Linux-built request (`evidence/inix-080-evidence.json`) but nothing runs VirtualMac2,1 on x86 and aux storage and AVPBooter are missing (9.INIX-048, `evidence/inix-048-evidence.json`, 9.INIX-050). 9.INIX-049 stays blocked. | Nothing to score: no guest booted, so no new-SDK result exists. | Closed. Fails R1 and R2 by absence, not by measurement. |

Reasons not to blend C in as a fallback: `inix-050-compat-decision.md` section 4 lists what would reopen it (a Darling release running arm64 Mach-O on x86-64, a TCG-bootable Apple Silicon macOS guest, or a Windows build of another Apple tool). None exists as of 058.

### 1.2 What the decision rules out and what it costs

- No acceptance gate may rely on a Mac. The Mac runner (`[legacy-mac-runner]`, `[apple-builder, apple-xcode27]`) produces oracle output and simulator results only (`inix-050-compat-decision.md` section 1).
- Native writers are reverse-engineered, so byte-equality with Apple cannot be checked on Linux. Every Xcode release needs Mac oracle runs to re-fit them (section 3). The Mac is therefore a permanent maintenance input but never a build input. The writers fail closed (`actool` prints `PATH: error:` and writes nothing; 058 section 2.3), which is what keeps this safe between oracle runs.
- Runtime on x86 Linux is impossible (negative results above). iNIX claims build, sign, package and distribute-to-processing, and reports install, launch and run as simulator-on-Mac evidence (058 section 0, owner 2026-10-21).
- Architecture 057 stands: Go orchestrator, six stages, `macos-ssh` frozen and deleted at 11.INIX-060. That orchestrator is not yet implemented (`grep -rn backend internal cmd main.go` finds nothing; `schemas/` holds only `coverage-v1`, `evidence-v1`, `runner-results-v1`). It is gap G1.

## 2. Where the selected architecture is short of the requirements

Mandatory means the stages of iOS, iPadOS, macOS and tvOS in 058 sections 3.1 to 3.3 plus R1 and R2 themselves. watchOS and visionOS gaps are listed separately.

### 2.1 Covered by an existing open row (no new row)

| Gap | Open row | Source |
|---|---|---|
| actool Xcode 27 writers: nonisolated symbol strings, watch texture keys, mip levels, hidden/fillsysdark counts, 6 of 9 whole cars | 7.INIX-513 (#519) | 058 section 1.3; `inix-106-actool-xcode27.md` |
| tvOS and visionOS whole cars byte-equal (tvOS 473 of 475 renditions; visionOS 1008 layer 147 bytes off) | 4.INIX-504, 7.INIX-493 | 058 section 3.3, 3.5 |
| Icon Composer flattened 1024 px images (glass lighting) | 4.INIX-509 | 058 section 1.3 |
| arm64e.x1 indexed-load lowering, CI cell for the x1 clang | 7.INIX-510 | 058 section 1.3; `inix-494-x1-from-linux.md` |
| VoiceOver `moveIn`, `moveOut` | 2.INIX-506 | 058 section 3.1 |
| macOS XCUITest needs a foreground session | 10.INIX-507 (blocked) | 058 section 3.2 |
| Old-OS back-deployment (needs a macOS 13.3 or older host) | 4.INIX-427 (blocked) | 058 section 1.2 |
| `att-expanded` needs a 27.2 SDK image | 5.INIX-453 (blocked) | 058 section 1.2 |
| runtime-sim without visionOS cells | 10.INIX-512 (#519) | `TASKS.md` |
| visionOS app launch (audio in the VM) | 10.INIX-485 (blocked on owner, parked) | 058 section 1.2 |

### 2.2 Not covered by any open row (new rows proposed in section 4)

| ID | Unmet capability | Requirement | Evidence that it is unmet |
|---|---|---|---|
| G1 | The 057 orchestrator is not built. The shipped CLI still drives a Mac over SSH; no `backend` field, no `inix sdk\|ingest\|build\|package\|sign\|distribute`, no stage schemas. A user cannot run the demonstrated stages as one product. | R1 (user path) | `docs/decisions/inix-057-backend-boundaries.md` "What implementing it changes"; repository search above |
| G2 | Only the shared (lld) toolchain group has a CI input recipe. The other groups' inputs (Wine, Metal cache, viraptor `actool`) are owner-held, so the clean-container build of the other groups is not reproducible in CI. | R1 | `docs/decisions/inix-056-ci-gates-and-sdk-upgrades.md` "Not checked"; 10.INIX-431 note (#360) |
| G3 | **Closed by 5.INIX-518** (`inix-518-sdk-27-1-stable.md`): the stable pin is the Xcode 27.1 image (27A9275); iOS and the iOS simulator compile and link against 27.1; tvOS, watchOS, visionOS and macOS are 27.0 SDKs even in that image. Was: "27.1 is inventory only; compile and link use the 27.0 SDK (27A266a)". | R2 | 058 section 1.2 and section 4 (5.INIX-335 #429; `inix-335-sdk-27-1-inventory.md`) |
| G4 | No Xcode 27 oracle for `ibtool`, `momc`, `mapc` or `coremlc`. Only `actool`, XCTest, App Shortcuts, codesign, Gatekeeper and runtime-sim have Xcode 27 workflows (`grep -l apple-xcode27 .github/workflows/*.yml`; `ib-oracle.yml` and `apple-tools-oracle.yml` do not). The 224 of 231 nib and 110/124 Core Data results are Xcode 26.0 comparisons. Also open from 4.INIX-475: the 440x230 `NSTableView` case and the 28-key controller table. | R2 | 058 section 3.1 (resources) and section 4; `.github/workflows/` |
| G5 | Real-project ingestion is unproven. `ingest.py` plus `to_pif.py` is shown on fixtures and the Capacitor template only; "whether it covers a real customer project is open". No row builds a corpus of real `.xcodeproj` projects. | R1, R2 (product) | `inix-057` "Not checked"; `inix-014-xcodeproj-ingestion.md`; 3.INIX-100 note |
| G6 | No per-release intake kit. The SDK pin bump runs every CI leg (056), but nothing produces a per-component drift report, dispatches all Mac oracles as one batch, or rebuilds the patched swift-build, lld, clang and compiler-rt against a newer upstream tag. The beta lane in 056 has no workflow; 10.INIX-431 shipped only an advisory `xcode-newer` warning. | R2 (sustained) | `inix-056` "What implementing it changes"; 10.INIX-431 note |
| G7 | Core Data refusals: non-ASCII names and entities with 1366 or more SQL keys. | R2 | 058 section 3.2 (4.INIX-505 #510) |
| G8 | macOS `x86_64` slice never run (no Rosetta run), so the universal macOS app is verified for arm64 only. | R2 (macOS) | 058 section 3.2 launch row, 8.INIX-297 #512 |
| G9 | tvOS Swift Testing never run; tvOS is a required target. | R2 (tvOS test) | 058 section 3.3 test row |
| G10 | Metal Wine route not compared with Xcode 27's Metal compiler, and not shown inside an unprivileged Docker build container. The Metal compiler service aborts on LLVM 22 attribute encodings (4.INIX-439 #388), so Apple-side version drift matters. | R1, R2 | `inix-168-metal-wine.md` (host-level `unshare`); 4.INIX-414 (Xcode 26.0 only) |
| G11 | Mac Catalyst: link only (macabi); no `.app`, signing or run. Catalyst is not named in the requirements, so this needs an owner scope decision before work. **Update 2026-10-29: the owner put Catalyst in scope; 10.INIX-526 builds, signs, notarises and launches the Catalyst `.app` (partial: no UI, `Assets.car` and icon template not Xcode's), `docs/research/inix-526-catalyst-app.md`.** | wider scope | 058 section 3.2 compile row |

### 2.3 Needs Hardware, partial, refusal, and non-product host limits

- Device-signed development and ad hoc IPAs: `partial`. Team development and ad hoc profiles cannot yet be created via App Store Connect because the team has 0 registered devices (`inix-058-verdict.md:38`, 8.INIX-143); Personal Team signing and real iPhone wireless lockdown exist (see `docs/PARITY-INVARIANT.md` section 5).
- Device install and run: `partial` / `Needs Hardware`. Wireless install runs via `scripts/device/cli.py`, and `inix debug` provides an LLDB bridge; missing a standalone `inix device launch` command and physical Apple hardware acceptance across targets (8.INIX-434, 7.INIX-436, `docs/PARITY-INVARIANT.md` sections 3 and 5).
- Developer ID Installer `.pkg`: `partial`. Awaiting Linux product-archive signing parity verification and macOS Gatekeeper/Installer acceptance check (8.INIX-296, `docs/PARITY-INVARIANT.md` section 5).
- Certificate issuance from a CSR: `partial`. App Store Connect `POST /certificates` is already implemented in `scripts/signing/mint_identity.py` and `scripts/asc-upload/owner_prepare.py` (live proof in `inix-220-real-identity.md` and `inix-273-asc-upload-all.md`); remaining gap is Developer ID certificates, which return HTTP 403 for non-Account-Holder API keys (`inix-270-271-gatekeeper.md`, 8.INIX-142, `docs/PARITY-INVARIANT.md` section 5).
- Device registration: `partial`. Linux Personal Team registration exists in `scripts/signing/personal_team/devservices.py`; missing Linux implementation is specifically the App Store Connect `POST /devices` route and credentialed live test (8.INIX-143, `docs/PARITY-INVARIANT.md` section 5).
- Simulator on x86 Linux, Linux-only macOS guest, and Darling: non-product host limits (058 section 1.1).
- Standalone watchOS-only IPA validation without an upload: `refusal` (Apple StoreConnect refusal rule; 058 section 5).
- `.reality` compilation and a general MSL front end: `partial`, active work with zero non-`x86_64` parity gaps (see `docs/PARITY-INVARIANT.md` and `docs/research/inix-058-verdict.md`).
- A real macOS 27 host is not available on the runner pool (macOS 26.5 is the newest; 8.INIX-297 #512). It is an external dependency, not a build task.
- Third-party SDK provenance: the SDKs come from the public Cirrus tart image (manifest sha256 `71d9dc1d...` for 27.0, `2e0dce09...` for 27.1), not from Apple. The requirements permit owner-authorised vendor SDK copies from a MacBook; use that only as a fallback if Cirrus stops publishing (see 3.1).

## 3. Continuing maintenance per new Xcode release

Method: lines of committed code under `scripts/` (counted with `wc -l`), the observed Xcode 27.0 intake on this board, and the analogy of earlier rows. Engineer-days are my estimates and are not measured; the Mac oracle run count has no cap (memory: Mac runs uncapped), so Mac time is not costed. "Major" is a new x.0 (CoreUI, formats and ABIs can change); "point" is an x.y.

Observed Xcode 27.0 intake (anchor, `git log`, `TASKS.md`): SDKs extracted 2026-10-17 (6.INIX-006 #28); Xcode 27 oracle runner proved 2026-10-26 (run 40348400258); actool oracle repeat 2026-10-28 (4.INIX-106) and the remaining scopes 2026-10-29 (4.INIX-497, about 20 runs); the Linux writers are still being ported (7.INIX-513 in progress, 6 of 9 whole cars byte-equal, #501). So after 12 calendar days the stable flow was not finished for resources, and 85 done rows plus 3 open rows on the board mention Xcode 27.

| Part | Size today | What changes per release | Major (est. engineer-days) | Point (est.) | Needs a Mac oracle | Evidence for the figure |
|---|---|---|---|---|---|---|
| SDK intake from the Cirrus images | `scripts/sdk/` 948 lines, 8 files | New digest pin, per-platform extraction, SDK tree hashes, availability reconcile (`inix-201`), inventory snapshot. The 27.0 image has 261 layers, 62 GB compressed; extraction reads layers without reassembling the disk. | 1 | 0.5 | No | 6.INIX-006; `inix-335-sdk-27-1-inventory.md` (27.1 image uploaded 2026-10-21, judged 2026-10-25). **Risk:** a third-party publisher sets the lag and the macOS SDK; there is no 27.2 tag as of 2026-10-25 (5.INIX-453 blocked). |
| `actool` | `scripts/assets/` 7,953 lines, 58 files | CoreUI header version (970/969 to 1010), new TLVs (1022), new Icon Composer pixels, string-symbol and texture-key changes, mip levels. Fitted parts (atlas cuts, palette ties, ASTC) stay valid only until Apple changes the encoder. | 8 to 15 | 1 to 3 | Yes, about 20 runs | `inix-106-actool-xcode27.md` "What changed" (items 1 to 5); 4.INIX-497; 7.INIX-513 open. Fit-based parts: 058 section 2.2. |
| `ibtool` | `scripts/ib/` 2,929 lines, 14 files | nib key tables, `NSTableView` tiling model, storyboard shapes. | 3 to 6 | 0.5 to 1 | Yes (not yet run on Xcode 27, G4) | Analogy only: 224 of 231 nibs byte-equal on Xcode 26.0 (4.INIX-475 #474). **Unverified for Xcode 27.** |
| `momc`, `mapc`, `coremlc` | `scripts/appletools/` 4,245 lines (includes Metal and Core ML) | Core Data version hash, `.omo` writers, `VersionInfo.plist`, Core ML container. Read from disassembly, so the code is reproducible, but a changed hash or new attribute type needs a re-read. | 2 to 5 | 0.5 | Yes (not yet run on Xcode 27, G4) | 4.INIX-391 #332, 4.INIX-402 #447, 4.INIX-505 #510; `.mom` 110 of 110, `.omo` 124 of 124 on Xcode 26.0. **Unverified for Xcode 27.** |
| App Intents (metadata, App Shortcuts training) | `scripts/appintents/` 6,369 lines, 141 files (many probes); vendored MIT stand-in `appintentsmeta.py`, commit 66a11a3 | New constructs and schema macros, availability units, entity types, `.swiftconstvalues` shape. Stand-in is third-party. | 2 to 4 | 0.5 to 1 | Yes (workflow `appshortcuts-ssu-oracle.yml` already has Xcode 27) | 5.INIX-139 #133; 5.INIX-340 #492 (training byte-identical on Xcode 27, runs 40652437905, 40659345789); #496, #502, 5.INIX-423, 5.INIX-457. |
| Signing (`rcodesign` 0.29.0 plus the `codesign` stand-in) | `scripts/signing/` 3,639 lines, 39 files | Launch and library constraints DER, entitlement rules (restricted keys under ad hoc), CodeDirectory flags by minos, notary requirements. | 2 to 4 | 0.5 to 1 | Yes (`codesign-verify.yml`, `gatekeeper.yml` have Xcode 27) | 3.INIX-166, 3.INIX-221, 3.INIX-222, 3.INIX-393, 3.INIX-394, 3.INIX-404; 8.INIX-508 (#513 in #519) found an AMFI rule only on 2026-10-29. |
| Patched Swift Build | `scripts/swiftbuild/patches/` 13 patches, 741 lines (0006 is 334 lines); plus `llvm-lipo-hidearm64.patch` 124 lines; `scripts/swiftbuild/` 6,496 lines in all | Pinned to `swift-6.4.1-RELEASE`, so a bump follows upstream tags, not Xcode. Rebase the 13 patches, rebuild the driver bit-identically (path-dependent hash was found in 3.INIX-407). Upstreaming was dropped (3.INIX-093), so the fork is permanent. | 1 (only if the Xcode build model changes) | 0 | No | 3.INIX-385 #312, 3.INIX-407, 3.INIX-227 #267. Per upstream tag bump: 2 to 4 (estimate). |
| Patched LLVM, lld and compiler-rt | `lld-arm64e.patch` 2,551 lines; `lld-arm64_32.patch` 93; `llvm-x1/x1.patch` 159; compiler-rt 3 patches, 140; `scripts/lld-arm64e/` 3,597 lines, 27 files | New CPU subtypes and ABI features (Xcode 27 added arm64e.x1 and PAuthLR), Swift ptrauth IR rewrite (`swift_ptrauth_ir.py`, until upstream fixes the metadata), sanitizer runtimes per platform. A Linux Swift 6.4.1 arm64e executable crashes without the rewrite (7.INIX-429 #381, 7.INIX-448 #463). | 3 to 8 | 0 to 1 | Yes for ABI checks | 7.INIX-419 #485, 7.INIX-494 #498, 7.INIX-501 #505, 7.INIX-510 open. Per LLVM bump (23.1.3 pinned): 3 to 6 (estimate). |
| Metal under Wine (extra row) | `scripts/metal-wine/` 3,533 lines; Windows tools 6.2 installer pinned (INIX-107) | Needs Apple to ship a matching Windows tools release; Apple's service aborts on newer LLVM attribute encodings (4.INIX-439). Cadence of the Windows release is not known. | 1 to 2 if a new installer ships | 0 to 1 | Yes | `inix-168-metal-wine.md`; 4.INIX-414 #367. **Unverified for Xcode 27.** |
| **Total per Xcode release** | | | **about 22 to 46** | **about 4 to 9** | | Sum of the rows above; one major plus two point releases a year is about 30 to 65 engineer-days (estimate, assuming Apple's cadence of one major and two point releases per year, which is not cited). |

Measured by 10.INIX-521 (`inix-521-xcode-intake.md`, `docs/research/evidence/inix-521/`): the machine time of an intake. 27.0 took 2 h 7 min and 27.1 took 3 h 25 min unattended, of which the image read is 2 h to 3 h 18 min; the Mac batch of 15 runs ran inside that time. The drift report found 27.1 changed 14 header, 63 TBD and 464 Swift interface units, only in the two iOS SDKs, and found a Swift Build patch (0007) that no longer applies to the current `6.4.x` snapshot. These figures replace nothing in the engineer-day columns above: human time is not measured yet.

Where the cost concentrates: `actool` and lld/arm64e are about half of a major release. Both are bound to Apple's binary formats and ABIs, which a Linux-only team cannot read without a Mac oracle. Signing and App Intents grow by accretion of new constructs rather than by release.

How to cut it (these become G6): one command that runs the per-component drift report and dispatches every Mac oracle in one batch; fail-closed writers (already the rule) so a missed change refuses output rather than writing a wrong archive; keep fitted parts marked (`shortcut:` comments, e.g. `ATLAS_BUDGET`); rebase checks for the 13 swift-build patches and the lld patch run as a manual-dispatch CI cell on each upstream tag (no `schedule:`, per 056).

## 4. Proposed TASKS.md rows

The coordinator adds these. IDs and ETAs are left for the coordinator. "Open row check" lists what was searched in `TASKS.md` (origin/main and #519) and why nothing already covers the gap. Epic is 11 unless noted. Depends lists IDs from `TASKS.md`; where a prefix is omitted the epic number is not known to this note.

| Proposed title | Depends | Notes | Open row check |
|---|---|---|---|
| G1. Implement the 057 stage contracts and `inix` stage subcommands | 11.INIX-059 | Add `schemas/{sdk-inputs,build-request,package-request,sign-request,distribute-request}-v1.schema.json` next to the existing `xcodeproj-plan-v1`; Go `inix sdk\|ingest\|build\|package\|sign\|distribute` that call the scripts; `backend` (`linux` or `macos-ssh`) and `platforms` in `internal/config.go`; failure JSON `{stage, code, message, input_sha256}`; exit codes 0/1/2 as in `scripts/runner/run.py`. Done when `inix build` produces a signed iOS `.ipa` from `examples/ios-ipados-lab` with no SSH and `backend: linux` is the default. Old `inix.json` files keep working. Hard-coded keychain passwords stay with 1.INIX-068 to 1.INIX-070. | No open row: 057 is done and only designed this (`grep` of "orchestrator", "backend" in TASKS.md). |
| G2. Public-input recipes for the ios, tvos, macos, watchos and visionos toolchain groups in an unprivileged linux/amd64 build | 10.INIX-431 | Each group's inputs from public or owner-authorised sources (replace owner-held Wine, Metal cache and viraptor `actool` with pinned, hashed downloads or an OCI artefact like 313). Prove one clean `docker build` per group with no KVM, no `--privileged`, no socket, and no network after the input stage. Record SDK provenance and hashes. | 10.INIX-431 is done and says only shared has a recipe. No open row. |
| G3. Compile and link the scaffolds against the iPhoneOS 27.1 SDK and move the stable pin | 5.INIX-335 | Extract 27.1 for the platforms the Cirrus image holds (macOS stays 27.0 in that image); rerun the compile/link cells and the current-API canaries (5.INIX-028) against 27.1; regenerate `inix-201-sdk-availability.json`; state which platforms remain on 27.0 and why. No change to the 27.0 evidence. | 5.INIX-335 done, inventory only. No open row compiles 27.1. |
| G4. Xcode 27 oracle for `ibtool`, `momc`, `mapc` and `coremlc`, plus the nib leftovers | 4.INIX-497 | Give `ib-oracle.yml` and `apple-tools-oracle.yml` Xcode 27 twin jobs on `[apple-builder, apple-xcode27]` (same anchor pattern as 4.INIX-497); compare Linux outputs with `compare` scripts; port or refuse differences. Also close the 440x230 `NSTableView` case and the 28-key controller table if 4.INIX-476 did not (check first). | `actool-oracle.yml` only has Xcode 27 twins (`grep apple-xcode27 .github/workflows/`). No open row for these tools. |
| G5. Real-project corpus for `.xcodeproj` ingestion | 3.INIX-014, 3.INIX-100 | Collect at least 10 public open-source Xcode projects that build for iOS or macOS (record URL, commit, licence). For each, run `ingest.py` plus `to_pif.py`, build with the patched Swift Build, and record pass, refused (with migration report) or wrong. Use one Mac `-showBuildSettings` batch per project as oracle for the settings resolver. Report the refusal list; no claim of complete Xcode compatibility. | No open row; 3.INIX-014 and 3.INIX-100 are done on fixtures. |
| G6. Xcode release intake kit | 11.INIX-059, 10.INIX-431 | One command: pin a new SDK image, emit a per-component drift report (CoreUI, tool bundle versions, `.tbd` diffs, SDK tree hashes), dispatch all Mac oracle workflows as one batch, and rebuild the patched swift-build, `ld64.lld`, clang and compiler-rt from a newer upstream tag in a manual-dispatch CI cell. Add the beta lane from 056 as a separate `workflow_dispatch` workflow with results labelled beta. Measure the actual engineer-days of the 27.1 or next intake and replace the estimates in `inix-059-architecture.md` section 3. | 10.INIX-431 shipped only the advisory warning. No open row. |
| G7. Core Data refusals: non-ASCII names and entities with 1366 or more SQL keys | 4.INIX-505 | Add Mac oracle models for both cases, extend `scripts/appletools/coredata.py` to byte-equal output or keep the refusal with a documented reason. Priority is low because the writer already fails closed. | No open row; 4.INIX-505 done, refusals listed in 058 section 3.2. |
| G8. Run the `x86_64` slice of the Linux-built macOS app under Rosetta | 8.INIX-297 | On the macOS 26.5 arm64 VM, launch the `x86_64` slice (`arch -x86_64`) of the notarised, stapled MacLab, signed by Linux; record launch, stay-alive and terminate as in the 26.0 lifecycle cell (#305). If the VM image lacks Rosetta, record that as the blocker. | No open row; 058 section 3.2 says never run. |
| G9. tvOS Swift Testing on the tvOS 27.0 simulator | 10.INIX-495 | Build a Swift Testing bundle for tvOS on Linux, run `@Test` through the Linux-assembled runner on `[apple-builder, apple-xcode27]`, record the result. Same mechanism as the iOS and macOS run in #509. | No open row; 058 section 3.3 "tvOS Swift Testing not run". |
| G10. Metal Wine route against Xcode 27 Metal, and inside an unprivileged container | 4.INIX-414, 4.INIX-168 | Compile the 56-case corpus with Xcode 27's `metal` on the Mac and compare with the Wine output; record the Windows tools release cadence from Apple's download page; run `scripts/metal-wine/run.py` inside a plain `docker build` step without `--privileged` and without a relaxed seccomp profile, or record which flag is required and ask the owner. | No open row; 4.INIX-414 compares Xcode 26.0 only. |
| G11. Mac Catalyst `.app`, signing and run (after a scope decision) | INIX-033 | Owner decides first whether Catalyst is in scope. If yes: link a Catalyst `.app` on Linux from the macabi SDK, sign it, run it on the Mac VM, and add a Catalyst table to the capability matrix. | No open row; 058 section 3.2 "Catalyst: link only". |

## 5. Prioritised gap list

Priority rule: P0 stops a hard requirement or the product from existing; P1 keeps R2 true as Apple releases and makes the product usable on real projects; P2 closes a stage cell on a required target; P3 needs a decision first. Existing rows are listed by their own owner and not re-prioritised, except to show order.

| Priority | Gap | Row |
|---|---|---|
| P0 | G1 orchestrator not built | new G1 |
| P0 | G2 clean-container inputs for all groups (R1) | new G2 |
| P1 | G3 compile against 27.1 (R2) | new G3 |
| P1 | actool Xcode 27 writers; tvOS, visionOS whole cars; Icon Composer glass | 7.INIX-513, 4.INIX-504, 7.INIX-493, 4.INIX-509 (existing) |
| P1 | G4 ibtool, momc, mapc, coremlc Xcode 27 oracle | new G4 |
| P1 | G5 real-project ingestion | new G5 |
| P1 | G6 release intake kit (cuts section 3 cost) | new G6 |
| P2 | G8 macOS `x86_64` slice | new G8 |
| P2 | G9 tvOS Swift Testing | new G9 |
| P2 | G10 Metal against Xcode 27 and in an unprivileged container | new G10 |
| P2 | macOS UI test, VoiceOver, x1 | 10.INIX-507, 2.INIX-506, 7.INIX-510 (existing) |
| P2 | G7 Core Data refusals | new G7 |
| P3 | G11 Catalyst (scope decision) | new G11 |
| Blocked, external | old-OS back-deployment, `att-expanded`, visionOS app launch, macOS 27 host | 4.INIX-427, 5.INIX-453, 10.INIX-485 (existing) |

## 6. Not checked

- No stage, oracle or build was run for this row. The effort estimates are mine and are not backed by a second intake; G6 replaces them with a measurement.
- PR #515 (capability matrix) and board PR #519 are open; their content was read from the PR branches and diff, not from main.
- Whether Wine's `unshare -U` works in an unprivileged container, whether Cirrus will publish 27.2 and later images on any schedule, and Apple's cadence for Windows Metal tools are all unverified (G10, G2, G6).
- Row 4.INIX-476 may have closed the two nib leftovers named in G4; the row's first step is to check.
