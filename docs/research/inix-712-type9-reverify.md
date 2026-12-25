# INIX-712: the lanes re-verified after the decmpfs type-9 fix, with the shared roots refreshed

Row 10.INIX-712 follows 10.INIX-711. Before 711, `sysvol.py` decoded an inline decmpfs type-9 file as `d[:size]`, which kept the
marker byte `0xcc` and dropped the last byte. Every root fetched before the fix held those files in that broken form. This row lists
the type-9 files, fetches them again into every lane root on <ci-node>, and reruns the lanes that read them.

## Result

1. **170 files are type 9 on the image.** They are among the 27,085 paths the <ci-node> roots hold (`artifacts/inix-712/type9-files.txt`).
   That is 131 on the system volume and 39 on the Data volume (MobileDevice's `InfoPlist.strings`). They include 83 files under
   `/System/Library/PrivateFrameworks` (`CodeRequirements`, `PkgInfo`, `InfoPlist.loctable`, ContainerManagerCommon's plists), 19
   terminfo entries, 15 files under `/usr/lib/usd` and `icutzformat.txt`. Xcode's own trees (`Xcode_27.app`, `Xcode_27.1.app`,
   `Xcode_26.app`) hold none: no small file in them starts with `0xcc`.
2. **Every root built before 711 held all of its type-9 files in the old form, and nothing else.** No root held a third version (for
   example, a file a row had written itself). After the fix, all 28 roots hold the fixed bytes (`artifacts/inix-712/roots.txt`):

   | Root | Type-9 files rewritten |
   | --- | --- |
   | inix-616, 640, 641, 643, 662, 673, 674, 678, 680, 699 `root`; 686 `proot`; 701 `troot` and `proot`; 703, 705 `troot` | 51 each |
   | inix-677, 688b, 693, 708 `root` | 52 each |
   | inix-697, 698 `root`; inix-711 `root697` | 53 each |
   | inix-709 `troot` (terminfo) | 70 |
   | inix-692 `root` (CoreRE, `/usr/lib/usd`) | 146 |
   | inix-684 `r13`, `r15` | 7 each |
   | inix-711 `root`, inix-713 `root` (fetched with the fixed reader) | 0 (54 already right) |

   Each file was written new and renamed over the old one, so the roots that share a file through a hard link each got their own
   copy. `/var/tmp/inix-660` and `/var/tmp/inix-661` were not touched, and `type9check.py` refuses them.
3. **No lane count moved because of the fixed files.** Every lane listed in the row gives its committed counts on the fixed roots
   (`artifacts/inix-712/lanes.txt`). That includes pair675 61 EQ/4 refused, wv674 watchOS and xros 22 EQ/3 refused each, tvos673
   19 EQ, live693 13 EQ/1 gap/3 refused, live697 15 EQ/4 refused, live698 18 EQ/1 refused, mac678-xctest pass, mac688 MacLab EQ,
   Catalyst refused, lldb705 24/24, pac703 220/220 and 1 exact/2 known, and reality692 2 EQ, and the metal-dxrun710 gate 53/53 with render710's 2 cases refused. The files these lanes read
   (CodeRequirements, PkgInfo, the plists) were all broken before, and the lanes passed anyway. The one file 711 found that changed a
   result, `Container.User.Data.plist`, was already fixed in 711's private root. The metal-dxrun710 gate ran once 10.INIX-710 (#836) reached main: `run710.sh`
   on the fixed 692 root against 710's Mac capture.
4. **A regression on main, not caused by the roots: since #830 (10.INIX-692), lsd stops on a SIGTRAP under dxrun.** dxrun built from
   main 68d91312 breaks the launchd-job lanes. lsd stops on a `brk` (wait status 0x85) at the same address in every run. It does so
   after its look-ups of coreservicesd and diskarbitrationd, and before it checks in `com.apple.lsd.*`. As a result:
   - live693, live697 and live698 give no steps (17, 19 and 19 missing);
   - mac688 MacLab loses lsd in 4 of 4 runs, and the app itself ends 0x8b in 2 of them;
   - lldb705 gives 0/24 (lldb dumps core);
   - wv674's `xctest-unittests` exits 251 on both platforms.

   The cause is 692's event-manager split in `dx_kq_take_events` (`kevent.c`). Knotes registered with the event manager's priority
   go to an event-manager thread first. A dxrun from the same source with only that split taken out ("nomgr") keeps lsd alive in 4 of
   4 MacLab runs and gives every committed count above. 711's dxrun also keeps lsd alive, because it was built before #830 reached
   711's branch, so 711's regression table did not see this. The split is what makes libdispatch's timers fire for RealityKit:
   reality692 needs it, and under nomgr its load times out, while main's dxrun gives 2 EQ. So neither binary passes every lane today.
   Making the event-manager delivery right for both lsd and RealityKit needs its own row. This row changes no dxrun code.
5. **pac703 probe, one flaky run.** In one of 3 nomgr runs, the probe's `ldraa` step failed (0 exact). The other 2 nomgr runs and 3
   main runs gave the committed 1 exact, 2 known.

**Against the Mac:** no change from the committed counts on any lane. The roots now hold the Mac's bytes for all 170 type-9 files; the
711 oracle (run 42146518206) showed the Mac's `Container.User.Data.plist` is what the fixed reader gives.

## CI bundles

No CI bundle carries a Darwin root, so no bundle key changes. `scripts/ci/xcode-inputs.sh` and `xcode-lanes-inputs.sh` hash their
recipe scripts and pins, not the files. They extract SDK trees with `apfs_extract.py`, whose `decmpfs()` raises `unsupported decmpfs
type 9`, so a type-9 file can never reach a bundle in the old form. The pulled lanes bundle on <ci-node> (`/var/tmp/inix-lanes-pull/lanes`,
91,477 files, Xcode 26 and 27.0) has no small file that starts with `0xcc`. The dxrun cells that need a root (`INIX_DXROOT`) have no CI
recipe and are skipped in CI.

## Black box

Apple's binaries ran as shipped. Nothing was disassembled, decompiled, patched or symbolicated. The sources were:
- the decmpfs headers on the image;
- the bytes of the files;
- the lanes' own transcripts;
- the service exit statuses and dxrun's fault line.

The lsd stop is described only by its signal, its address and the messages around it.

## Commands

```
export INIX_PYDEPS=/var/tmp/inix-711/pydeps INIX_LAYER_CACHE=/var/tmp/inix-712/layers DXROOT_PIN=xcode-27-cirrus
python3 -I scripts/darwinuser/type9check.py scan /var/tmp/inix-712/c27.json ROOT...   # 27,085 paths, 0.75 GB fetched, about 40 min
python3 -I scripts/darwinuser/type9check.py check /var/tmp/inix-712/c27.json ROOT...  # before
python3 -I scripts/darwinuser/type9check.py fix /var/tmp/inix-712/c27.json ROOT...
python3 -I scripts/darwinuser/type9check.py check /var/tmp/inix-712/c27.json ROOT...  # after: old 0 everywhere
```

inix-643's root (Xcode 27.1) was checked against the 27.0 cache. Its system files are the same macOS, and only files whose bytes
equal the old decode of the 27.0 image were rewritten. The lanes ran from `/var/tmp/inix-712/reg/lanes.sh` (the commands of each
lane's row, with `DXRUN_LANES` choosing the dxrun).

## Files

- `scripts/darwinuser/type9check.py`: `scan`, `check`, `fix` and `--self-test`. The self-test runs `sysvol.Vol.get` on an in-memory
  volume and covers a hard-linked root, a file a row wrote itself, `--under` and the refused paths.
- `scripts/runner/manifest.json`: cell `darwinuser-type9check-selftest`.
- `docs/research/artifacts/inix-712/`: `type9-files.txt`, `roots.txt`, `lanes.txt`.
- `docs/research/inix-711-containermanagerd-query.md`: the Limits line about the shared roots now points here.
