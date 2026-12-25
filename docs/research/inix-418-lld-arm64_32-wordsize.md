# INIX-418: ld64.lld stores arm64_32 pointers at the word size

Result for row 4.INIX-418. Date 2026-10-25. Follows 4.INIX-406 (`docs/research/inix-406-watch-widget-reproducible.md`), which worked around the bug with `-Wl,--threads=1`.

## Fix

In ld64.lld 23.1.3 (`lld/MachO/SyntheticSections.cpp`) three stores used `write64le` for a pointer-sized word: `LazyPointerSection::writeTo`, the non-chained-fixups branch of `NonLazyPointerSectionBase::writeTo` (local `__got` entries) and `ObjCSelRefsHelper::makeSelRef` (which allocates `wordSize` bytes and then writes 8). On arm64_32 `target->wordSize` is 4, so each store wrote four bytes past its slot. A static `writeWord()` now stores `wordSize` bytes and replaces the three calls.

- Local build: `scripts/lld-arm64e/lld-arm64_32.patch` (applied by `build.sh` after `lld-arm64e.patch`; `provision.sh` and `scripts/ci/lld-inputs.sh` hash it into the rebuild stamp and the CI cache key). The prebuilt LLVM 23.1.3 `ld64.lld` stays in use for every other target; arm64_32 links use `INIX_LLD_ARM64E` through `scripts/lib/lld_path.py` (`ld64_lld(llvm_bin, triple)`; it stops if the variable is unset). So the other slices keep their bytes.
- Lit test: `lld/test/MachO/arm64-32-lazy-ptr.s` (in the same patch; `scripts/lld-arm64e/lit.py` now runs it with 12 arm64e tests, 13 in all). It links an arm64_32 executable with two lazy symbols and checks that `__la_symbol_ptr` is 8 bytes and that the first `__data` word (0xdeadbeef) survives. Because the section writers race, the test fails on the unpatched linker only on some schedules: 4 of 8 lit runs, and 36 of 100 direct links. On the patched linker: 13 of 13 pass, 100 of 100 links correct.
- Upstream patch, not sent: `docs/research/artifacts/inix-418/lld-macho-arm64_32-word-size.patch` (against llvm-project `0d261d1ca552`, the 23.1.3 commit, without the arm64e patch; `git apply --check` is clean; commit message at the top). Sending it needs the owner's decision.
- Removed: `scripts/lib/lld_arm64_32.py`, `ld_flags` use in `scripts/appintents/ext_run.py` and every other caller (`system-caps/run.py`, `watchos-lab/build.py`, `watch-companion/build.py`, `watch-vision-probes/run.py`, `xctest/run.py`, `appintents/relink_check.py`, the two self-tests). `objc-stubs/prove.py` and `metadata/run.py` also link arm64_32 and now use the patched linker; the arm64_32 "no flag" negative of `objc-stubs/prove.py` stays on the prebuilt linker, because the patched one (it carries the arm64e stub code) links without the flag.
- `build.sh` skips its own FileCheck build when `FileCheck` is on PATH (`lit.py` only needs that; Arch has no static libzstd).

## Evidence

All on Linux x86-64, LLVM 23.1.3, Xcode 27.0 SDKs. Hashes: `docs/research/artifacts/inix-418/results.json`.

- 4.INIX-406 widget: `ext_run.py --only watchos` with the patched linker and no `--threads=1` gives `watchos.zip` sha256 `97ccf2ac...`, byte-identical (`cmp`) to the committed `examples/appintents-ext/watchos.zip` from 406.
- `relink_check.py`, 200 parallel links of the Widget objects: patched 1 output (`bd98fbeb...` x200, the same as 406); prebuilt linker 2 outputs (`bd98fbeb...` x160, `e087b786...` x40).
- Other link sites, each run twice from different work directories with the patched linker; the linked executables and bundles are identical across the two runs (objects differ because the work path is in them; they are inputs, not link outputs):

| Site | Run | Linked outputs identical |
| --- | --- | --- |
| 5.INIX-027 `system-caps/run.py --only watchos` | 2 | 4 of 4 |
| 2.INIX-196 `xctest/run.py --only watchos` | 2 | 10 of 10 |
| 7.INIX-035 `watchos-lab/build.py` (no `--rt`) | 2 | 25 of 25 |
| 7.INIX-036 `watch-companion/build.py` | 2 | 14 of 14 |
| 7.INIX-140 `objc-stubs/prove.py` | 2 | 5 of 5, equal to the committed evidence; result pass |
| 7.INIX-215 `watch-vision-probes/run.py --only watch-arm64_32` | 2 | 21 of 21 |

- The race shows in the 215 probes: three runs with the prebuilt linker gave 2 different executables for `pn-filemanager-watch-arm64_32` and 2 for `xs-storekit-watch-arm64_32`; the committed 215 evidence holds the `ce67f81a...` variant of the second (the prebuilt linker's run E), the patched linker gives `dc5bc5e3...` every time.
- Xctest with the prebuilt linker (3 runs) gave the same bytes as the patched linker; this layout does not hit the race.

## Not done

- The committed evidence of 027, 035, 036, 196, 215 and 216 is not regenerated. Their `outputs` hashes also differ from HEAD for reasons that have nothing to do with lld (compiler-rt `--rt` builds, newer probes, work paths in objects), and a full 215/216 run needs Wine and the Metal installer. Only 215 holds known racy arm64_32 executables (see above); regenerate it, and 035/036 with `--rt`, in a follow-up row.
- `scripts/compilerrt/prove.py` and `scripts/offline-rebuild/cells.sh` also link arm64_32 with the prebuilt linker (and `scripts/metadata/run.py` for its probe cells); `prove.py` and `cells.sh` are not switched (the first needs the compiler-rt install, the second runs in a cell without `INIX_LLD_ARM64E`). Same follow-up row.
- Nothing ran on a device or on the Mac VM; the 406 Mac run still stands because the watchOS zip is unchanged.

## Reproduce

    eval "$(scripts/lld-arm64e/provision.sh WORK DOWNLOADS)"       # INIX_LLD_ARM64E; builds with both patches
    python3 -I scripts/lld-arm64e/lit.py --lld "$INIX_LLD_ARM64E" --llvm-bin LLVM/bin --src "$INIX_LLVM_SRC" --work WORK/lit
    python3 -I scripts/appintents/ext_run.py --downloads DL --work WORK --out-dir OUT --only watchos
    python3 -I scripts/appintents/relink_check.py --downloads DL --obj-dir WORK/watchos -n 200            # one output
    python3 -I scripts/appintents/relink_check.py --downloads DL --obj-dir WORK/watchos -n 200 --stock    # two outputs
    python3 -I scripts/lib/selftest.py && python3 -I scripts/appintents/ext_selftest.py && python3 -I scripts/lld-arm64e/lit.py --self-test
