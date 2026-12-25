# INIX-406: the watchOS device Widget links reproducibly

> Superseded by row 4.INIX-418 (`docs/research/inix-418-lld-arm64_32-wordsize.md`): lld now stores the slot at the word size, `--threads=1` and `scripts/lib/lld_arm64_32.py` are gone. The text below is the 406 record.

Result for row 4.INIX-406. Date 2026-10-22. Follows 5.INIX-252 (`docs/research/inix-252-appintents-extension.md`), which found that two builds of the arm64_32 Widget differed in `LC_UUID` and four more bytes.

## Finding

The four bytes are an lld bug, not an input order, timestamp or path. In ld64.lld 23.1.3, `LazyPointerSection::writeTo` stores every lazy pointer with `write64le`, but an arm64_32 slot is four bytes wide. The last slot of `__la_symbol_ptr` (ends at 0x14128 in the Widget) therefore writes four zero bytes over the first word of the section after it, `__data`. That word is the relative pointer of the metadata record `_$s9WidgetKit8TimelineVy0A010ProbeEntryVGMD` to its symbolic type string in `__swift5_typeref`. `Writer::writeSections` writes the output sections in parallel, so the zero spill and the correct value race for those four bytes:

| Variant | Word at file offset 0x10128 | Seen in 200 links of the same objects |
| --- | --- | --- |
| `__data` written last | `dc 78 ff ff` (0xffff78dc, the correct offset) | 147 |
| spill written last | `00 00 00 00` (a wrong metadata pointer) | 53 |

The variants differ in nothing else except `LC_UUID`. lld computes it as an xxh3 hash over the output bytes and the output file name (`Writer::writeUuid`), so it is stable once the bytes are. The diff of two outputs (`cmp -l`) shows eight bytes in the header area (the UUID) and four at 0x10128, as 5.INIX-252 reported. The bug does not need a thunk, alignment or sort order: the other six slices are 8-byte targets where the 8-byte store fits the slot.

The consequence is worse than a hash difference: the zero variant is a corrupt Swift metadata pointer, so a one-in-four build of the committed zip held a wrong Widget.

## Fix

`-Wl,--threads=1` for arm64_32 links. A serial link writes the sections in order, so `__data` is written after `__la_symbol_ptr` and always wins. The flag comes from one helper, `scripts/lib/lld_arm64_32.py` (`lld_arm64_32_flags(triple)`, empty for every other architecture), and every arm64_32 link site uses it: `scripts/appintents/ext_run.py`, `scripts/system-caps/run.py`, `scripts/watchos-lab/build.py`, `scripts/watch-companion/build.py`, `scripts/watch-vision-probes/run.py` and `scripts/xctest/run.py`. Only the App Intents extension bundles were rebuilt and re-recorded here; the outputs and evidence of the other sites were built before the flag existed and are not regenerated (row INIX-418).

The real fix is one line in lld (store the slot at `target->wordSize`) with a lit test; it needs a rebuilt lld and is row INIX-418, which also deletes the helper once a pinned lld carries it. It was not done here because the build uses the prebuilt LLVM 23.1.3 `ld64.lld` and the only patched lld on disk is the arm64e one.

The 5.INIX-252 evidence writer no longer tolerates a difference: `make_evidence_252.py` requires all seven rebuilt zips to equal the committed ones.

## Evidence

All runs on Linux x86-64, LLVM 23.1.3, Xcode 27.0 SDK. Working files are under the task's `.data` folder and deleted after the report.

- `scripts/appintents/relink_check.py` (relinks the Widget objects 200 times, always as `Widget`): stock flags gave 2 distinct outputs (147 and 53 links); with the helper's flags, 1 output (`bd98fbeb...`, 200 of 200).
- Two independent builds of `ext_run.py --only watchos` from different work directories (`.../c/w` and `.../d/deeper/still/w`, with different output directories) gave byte-identical Widget executables and zips (`cmp` clean; zip sha256 `97ccf2ac...`).
- A full seven-slice rebuild with `ext_run.py` equals the committed zips (see the evidence file, which now asserts it).
- macOS VM re-run for the new watchOS zip: https://github.com/DynacomSolutions/iNIX/actions/runs/39780206933 (scope `appintents-ext-watchos`, Xcode 26.0 17A324): Apple's processor accepts it, the watchOS verdict stays `discovered`. The result is merged into `docs/research/inix-252-discovery.json` (its watchOS entry carries its own `run_url`).
- Self-tests: `scripts/appintents/ext_selftest.py` (new: the helper's flags, and the first `__data` word of the committed watchOS Widget is not 0, with a mutant that zeroes it), `scripts/lib/selftest.py` (helper), and the self-tests of every changed site.
- `docs/research/evidence/inix-252-evidence.json` is regenerated from the rebuild; this row writes no evidence file of its own.

## Unverified

- The other arm64_32 outputs (see above) were not rebuilt; they may hold the zero word.
- Nothing ran on a device; the watchOS simulator check is the one from 5.INIX-252.
- Only the one Widget was shown to race. Other arm64_32 binaries race only if the word after `__la_symbol_ptr` is written by a relocation or data.

## Reproduce

    python3 -I scripts/appintents/ext_run.py --downloads DL --work WORK --out-dir OUT --only watchos
    python3 -I scripts/appintents/relink_check.py --downloads DL --obj-dir WORK/watchos -n 200            # one output
    python3 -I scripts/appintents/relink_check.py --downloads DL --obj-dir WORK/watchos -n 200 --stock    # several outputs
    python3 -I scripts/appintents/ext_selftest.py && python3 -I scripts/lib/selftest.py
