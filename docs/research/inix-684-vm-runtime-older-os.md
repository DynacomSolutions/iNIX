# 9.INIX-684: the VM runtime checks on older macOS roots (13 and 15) under dxrun

9.INIX-679 (`inix-679-vm-runtime-dxrun.md`) ran the checks of vm-runtime.yml under dxrun against one Darwin root, macOS 26.6.2, and left old OS runtimes as a gap. This row builds Darwin roots of macOS 13 and macOS 15 from public Cirrus tart images and runs the same checks (`scripts/darwinuser/vmrt684.py`, which wraps `vmrt679.py`) under each. No Mac, no Apple login, no full disk image: the layers are read lazily (`INIX_LAYER_CACHE`, 23 GB of compressed layers on disk, shared by both roots), all heavy jobs ran in `systemd-run --user --scope -p IOWeight=10` scopes with `timeout`.

## Result

| Root | macOS | Cirrus image | Sections EQ or METAL-ELSEWHERE | Not shown |
|---|---|---|---|---|
| 13 | 13.7.4 (22H420) | `macos-ventura-xcode:15.4` `sha256:54336183...1234` | 9 of 11 (signatures, asan, ubsan, coverage-c, coverage-swift, **backdeploy**, asan-from-other-directory EQ) | `load-linux-built`, `load-apple-built-control`: the loader did not run |
| 15 | 15.7.7 (24G720) | `macos-sequoia-xcode:16.4` `sha256:d25b1ba4...2f72` | **11 of 11**, including both loads, the negative control refused | none (Metal: METAL-ELSEWHERE, as in 679) |

Reference for both: the Mac log of 679 (run 39911729207, macOS 26.0), section by section, with the same comparison rules (`vmrt679.py compare`). Logs and verdicts: `docs/research/artifacts/inix-684/{dxrun-13,dxrun-15}.log`, `compare-{13,15}.txt`.

### Back-deploy (the row's point)

`backdeploy` (Swift, LC_BUILD_VERSION minos 11.0, force-loaded compatibility libraries) loads and runs on both older roots: the five LC_BUILD_VERSION lines, the 12 `otool -L` lines (weak flags included), the output `1 24` and exit 0 are equal to the Mac log. Swift concurrency and the pack features are in the OS libswiftCore of macOS 13 and 15, so on those systems the binary is back-deployed against a runtime that carries them natively, which is what the 26.0 Mac log could not show. The sanitiser (heap-buffer-overflow, WRITE of size 1, 1 byte after an 8-byte region, summary, exit 134), UBSan (report, `-2147483648`, exit 0), both coverage binaries (raw profiles of 224 and 616 bytes) and the dyld refusal of `@rpath/libclang_rt.asan_osx_dynamic.dylib` from another directory are also equal on both roots. The shadow-byte rows and heap addresses differ between roots (not compared, as in 679).

## Mac oracle: none exists for 13 or 15, and none can be made here

The Mac oracle evidence of the repo is macOS 26.0 only (vm-runtime.yml run 39911729207). No committed run is on macOS 13 or 15. A Mac run on those systems needs an old-OS guest on the Mac runner; `inix-106-427-xcode27-runner-old-os.md` records that guest as prepared but not live (a maintenance window on the Mac, and not verified to boot an older guest under the macOS 26.5 host). I did not start a Mac run: the existing workflow pattern runs on the 26.0 pool and would repeat 679's reference, not answer the old-OS question. So the comparison for 13 and 15 is against the 26.0 log, not against a Mac of the same macOS. That makes "EQ" mean "the same observable facts as the 26.0 Mac", and it is not proof that a real macOS 13 or 15 Mac prints the same. Refused: any claim of oracle equality on 13 or 15.

## What did not match, and why it is refused

**macOS 13: the Core Data and Core ML loads were not shown.**

1. The committed `bin/loader` is built for macOS 14.0. dyld on the 13.7.4 root refuses it, correctly (`diagnosis` section of `dxrun-13.log`): `Symbol not found: _swift_getTypeByMangledNameInContext2 ... (built for macOS 14.0 which is newer than running OS)`, exit 134. This is a faithful result for a binary built with minos 14, not a dxrun fault.
2. A loader built for macOS 13.0 (`src/loader13.swift`, `bin/loader13`, `build.sh`; Swift 6.4.1, no Metal import) gets past dyld and then dies in libobjc: `couldn't dlopen libobjc-trampolines.dylib ... (fat file, but missing compatible architecture (have 'x86_64,x86_64h,arm64e', need 'arm64'))`, exit 134. The root's `/usr/lib/libobjc-trampolines.dylib` (read from the image's sealed system volume) is arm64e only, and dyld 13 under dxrun does not accept the arm64e slice for an arm64 process. I do not know why; a Mac accepts it. With a tracing run, dyld calls `fcntl(F_GETSIGSINFO)` (105), which dxrun answers with EINVAL. I tried answering it (a file below the root reports a platform signature): the error went away and the refusal did not, so I reverted that change and left dxrun as it was. Under tracing the same run sometimes faults at address 0x8 inside the trampolines mapping instead of aborting. No instruction or binary of Apple was read to find this (black-box only).
3. A loader that links Metal faults on this root before `main` (`MTLRegisterDevices: IOServiceGetMatchingServices failed fffffed1`, then a null dereference): dxrun has no IOKit Metal registry entries, and macOS 13's Metal does not handle that (macOS 15 and 26 report "no Metal device"). This is why `loader13` has no Metal.

So the macOS 13 load result is a recorded refusal (`NOT-RUN-OS` for the 14.0 loader, `NOT-RUN-DXRUN` for the 13.0 loader). It is not "accepted" and not "rejected by Core Data/Core ML".

**macOS 13: LDRA.** `mkroot.py unpac` rewrote 19,784,963 words of the 13.7.4 cache and left 92 authenticated loads (LDRA) it cannot rewrite (1 on 15.7.7). Whether any of these runs in the checks is not known.

**Not done.** macOS 11, 12 and 14 (14 has no Cirrus image of its own; 11/12 would be monterey images, not fetched). Metal on the loader path (4.INIX-598). `prebind` of the older caches (slide info version other than 5 is refused by `mkroot.py prebind`; dyld rebases at start instead, so the roots work without it, only slower).

## Differences in the roots

- The 13 and 15 caches are two subcache files (+ `.map`, and `.atlas` on 15) of 1.6 + 1.9 GB and 2.7 + 2.2 GB, against 13 files on 26. Roots are 3.4 GB (13) and 4.8 GB (15), including the system files of `scripts/darwinuser/root/system-oldos.txt`.
- No Xcode, Data volume or fonts: `fetchroot.sh` with `DXROOT_LIST=system-oldos.txt` reads only the system volume (dyld, SystemVersion, FeatureFlags, ICU, bundle Info.plists, Foundation, CoreFoundation, CoreData, CoreServices, Security, CoreML resources).
- The Preboot cryptex id differs per image; `dyldcache.py os-dmg` now finds the one directory with `cryptex1/current/os.dmg` for the `macos13-cirrus` and `macos15-cirrus` pins (`scripts/sdk/xcode_images.py`). `lazy_sdks.py` reads the repository of the pin (ventura and sequoia are other repositories than tahoe).
- Downloaded for the roots: 4.7 GB (13) and 7.6 GB (15) through the system-volume reader, plus the 4.5 and 6.0 GB `os.dmg` streams (cryptex, written to scratch).

## Cells

`scripts/runner/manifest.json`:
- `darwinuser-vmrt684-selftest` (offline, 11 checks): the committed logs give the committed verdicts; negatives: a changed asan access, a missing diagnosis, a new failure on 13, 13's refusals presented as 15.
- `darwinuser-vmrt684-compare-15`, `-compare-13` (offline): the committed logs against the 679 Mac log. The exit code is 0 only when exactly the recorded sections fail (none on 15; the two loads on 13).
- `darwinuser-vmrt684-run-15`, `-run-13` (toolchain; need `INIX_DXRUN`, `INIX_DXROOT15` or `INIX_DXROOT13`, qemu-aarch64): the live run.
- The capability matrix (`scripts/capability-matrix/stages.json`; the stale macOS/resources owner 10.INIX-672, done, moved to its stated remainder row 10.INIX-683 so `matrix.py check` passes) records the macOS 13 load refusal under `negative_results` and the old-OS runs in the macOS `run` limits.

## Reproduce

```
export INIX_PYDEPS=... INIX_LAYER_CACHE=$W/layers             # scratch under /var/tmp/inix-684
for V in 13 15; do
  DXROOT_PIN=macos$V-cirrus python3 -I scripts/sdk/dyldcache.py os-dmg $W/os$V.dmg
  python3 -I scripts/darwinuser/mkroot.py extract $W/os$V.dmg $W/r$V 4
  python3 -I scripts/darwinuser/mkroot.py patch $W/r$V && python3 -I scripts/darwinuser/mkroot.py unpac $W/r$V
  DXROOT_PIN=macos$V-cirrus DXROOT_LIST=system-oldos.txt sh scripts/darwinuser/fetchroot.sh $W/r$V $W/w$V
  DXRUN=... DXROOT=$W/r$V python3 -I scripts/darwinuser/vmrt684.py run $V out-$V.log
done
```
Every step ran inside `systemd-run --user --scope -p IOWeight=10` and `timeout`. `mkroot.py prebind` is not run on these roots.
