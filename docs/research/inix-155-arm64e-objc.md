# INIX-155: arm64e Objective-C with ld64.lld

Task: INIX-155 in `TASKS.md`. Date: 2026-10-18. Everything ran on x86-64 Linux against the Xcode 27.0 SDKs; no linked binary was executed and nothing ran on Apple hardware.

## 1. Reproducer and root cause

`scripts/lld-arm64e/repro.m` (one `NSLog`, one autorelease pool):

```
clang -target arm64e-apple-ios27.0 -isysroot iPhoneOS.sdk -mlinker-version=1000 --ld-path=ld64.lld repro.m -framework Foundation
ld64.lld: error: INVALID relocation has invalid width of 8 bytes at offset 0 of __DATA,__cfstring
```

The compiler emits `ARM64_RELOC_AUTHENTICATED_POINTER` (type 11) for the `isa` word of each `__cfstring` entry (`___CFConstantStringClassReference`, signed with the DA key). Stock ld64.lld 23.1.3 (`0d261d1ca552`) has no arm64e target at all: its ARM64 relocation table does not know type 11, so the 8-byte width check rejects it. Plain C and Swift arm64e objects contain no such relocation, which is why they link, but the output is wrong (cpusubtype 0, legacy `LC_DYLD_INFO_ONLY` fixups; INIX-010). So the failure is not the arm64_32 selector-stub gap (INIX-140), and it is not specific to Objective-C: Objective-C only trips it first.

Upstream: pull request https://github.com/llvm/llvm-project/pull/188378 ("ARM64e linking support in lld's Mach-O backend", 22 commits, still open, last updated 2026-04-24) continues issue https://github.com/llvm/llvm-project/issues/79543. It adds the relocation, authenticated stubs, a separate `__auth_got`, `DYLD_CHAINED_PTR_ARM64E_USERLAND24` chained fixups and cpusubtype ARM64E (ptrauth ABI 0).

## 2. Decision

Options in the row: patched lld, the cctools ld64 fallback, or declare arm64e unsupported.

- **Patched lld (chosen, works).** The PR applies to the 23.1.3 sources with one file adapted, and a standalone lld build against the prebuilt LLVM takes about one minute with 8 jobs. `scripts/lld-arm64e/lld-arm64e.patch` is the PR diff at head `ac894343171b` for the changed Mach-O files, with two changes for the 23.1.3 base: `lld/MachO/ConcatOutputSection.cpp` uses `r.getAddend()` and `r.setAddend(0)` (the release thunk code predates the PR's base), and `ARM64Common::relocateOne` accepts `ARM64_RELOC_AUTHENTICATED_POINTER` like `ARM64_RELOC_UNSIGNED`. The second change fixes an `llvm_unreachable` abort the PR head hits on this base: cfstring ICF zeroes embedded addends through `relocateOne` (`ICF.cpp`, `foldIdenticalSections`) before the chained-fixup writer runs. Only a binary-free recipe is committed: `scripts/lld-arm64e/build.sh` clones LLVM at the pinned commit (sparse), applies the patch and builds `ld64.lld`.
- **cctools ld64 (OSXCross, INIX-008) stays a fallback.** It links arm64e correctly for the platforms its SDK stubs cover, but it lacks the xros platform and arm64_32 and cannot synthesise selector stubs (INIX-010), so it is no general replacement.
- **Unsupported:** rejected; the patched lld removes the need.

The patch is unreviewed upstream work. It is a carried local patch, not an upstream release: re-check when the PR merges and drop the patch then.

## 3. Results

`scripts/lld-arm64e/check.py --downloads DATA/downloads --lld PATCHED` (manifest cell `lld-arm64e-run`; needs `INIX_DOWNLOADS` and `INIX_LLD_ARM64E`), run from a fresh `build.sh` build:

- arm64e Objective-C (`repro.m`) links for iOS, tvOS, watchOS and visionOS device (27.0): cpusubtype ARM64E (2), `LC_DYLD_CHAINED_FIXUPS`, no `LC_DYLD_INFO`.
- arm64 control on the same four platforms: cpusubtype 0, chained fixups (no regression).
- Negative: stock ld64.lld 23.1.3 still fails with the message above.
- Cross-check against the cctools ld64 output for the same object (iOS arm64e): same `DYLD_CHAINED_PTR_ARM64E_USERLAND24` format, same `__auth_got` contents and the same signed `isa` words in `__cfstring` (`e16a15c0`, DA key, diversity 0x6ae1); only section layout and import order differ.

Offline cell `lld-arm64e-selftest` covers the Mach-O header parser and verdict logic with synthetic headers.

## 4. Gaps

- Not run: the PR's `lld/test/MachO/arm64e-*.s` lit tests (no lit/FileCheck build), arm64e dylibs and frameworks, Swift arm64e links through the patched lld, arm64e.x1 (INIX-159), and any execution on a device (pointer authentication correctness at run time is unverified).
- The PR is open and may change; the patch is pinned to head `ac894343171b`.
- The patched binary is not in the toolchain downloads; users must run `build.sh` and set `INIX_LLD_ARM64E`. (INIX-209 and INIX-210 below changed this.)

## 5. INIX-205 follow-up (2026-10-18)

- `INIX_LLD_ARM64E` now selects the patched linker for arm64e in `scripts/watch-vision/run.py` (INIX-010) and in the arm64e probe of `scripts/metadata/run.py` (INIX-011). Run of the INIX-010 harness for watchOS and visionOS device: all ten lld arm64e cells pass (C, Objective-C, Swift, WatchKit or UIKit, SwiftUI). The cctools ld64 cells for visionOS still fail, as before.
- `check.py` now also links dylibs, framework dylibs, an executable using the framework and a Swift executable (Swift 6.4.1, minimal resource directory) for iOS, tvOS, watchOS and visionOS, arm64e and arm64: 40 of 40 pass, stock lld still fails.
- `scripts/lld-arm64e/lit.py` cuts the ten `lld/test/MachO/arm64e-*.s` tests out of the patch and runs them with distro `lit` and `FileCheck` (22.1.8), the prebuilt LLVM 23.1.3 tools and a `split-file` shim: 10 of 10 pass with the patched linker, 10 of 10 fail with stock ld64.lld. `INIX_LLVM_SRC` is the `build.sh` source tree (it supplies `Inputs/MacOSX.sdk`).
- Still open: run time on a device (7.INIX-206).

## 6. INIX-209 and INIX-210 (2026-10-19)

- INIX-209: `scripts/watch-vision/run.py` (all four watch and vision platforms) and `scripts/metadata/run.py` rerun with `INIX_LLD_ARM64E` set. INIX-010: 45 of 45 lld cells pass (33 of 45 before), including all arm64e cells; ld64 stays 12 of 27. INIX-011: 20 of 20 cells and 36 of 36 negative tests pass; the arm64e Objective-C link probe now exits 0. Both evidence files list the patched linker as tool `ld64.lld-23.1.3-arm64e-patched`. Reports `inix-010-watchos-visionos.md` and `inix-011-compiler-linker-metadata.md` updated.
- INIX-210: `scripts/lld-arm64e/provision.sh WORK DOWNLOADS` builds the patched linker once (rebuilds only when the patch or `build.sh` changes) and prints the `INIX_LLD_ARM64E` and `INIX_LLVM_SRC` exports, so a toolchain host or CI job runs `eval "$(scripts/lld-arm64e/provision.sh WORK DOWNLOADS)"` before the runner and the cells `lld-arm64e-run` and `lld-arm64e-lit` no longer skip. No toolchain image in this repository carries LLVM 23.1.3 (the Dockerfiles use distro LLVM), so the script is the shipping route; wiring it into a hosted job needs a host that has the `INIX_DOWNLOADS` tree (not available to CI here). `check.py` now also builds a Swift `-enable-library-evolution` dylib (`evo.swift`, module InixEvo, install name `@rpath/libInixEvo.dylib`) and a client executable (`evo_client.swift`) for each platform and architecture: 57 of 57 checks pass (40 before), stock lld still fails. Drop the patch, `build.sh` and `provision.sh` when PR 188378 is in a pinned LLVM release.
