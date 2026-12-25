# INIX-900: lldb705 gives EQ with the Mac in DXRUN_NOPATCH mode

Row 10.INIX-900. Goal: lldb705 gives EQ with the Mac on Linux, on main.

## Result

- lldb705 under main's dxrun, `DXTRAP` set (`DXRUN_NOPATCH=1`), root with an extract-only cache: **24 of 24** outputs equal to the Mac's.
- Before: 6 of 24 in the default patch mode (10.INIX-901). The 18 others stop in dyld `task_self_trap` at dxrun's own `brk #0x7dd`.
- No dxrun change was needed to make NOPATCH work. dxrun now refuses the one root that cannot work (see Guard).

## Cause

The failures of 10.INIX-875 were not a regression of dxrun. NOPATCH runs Apple's code as shipped, and the root of that run was not as shipped.

- The shared roots (`dxroot-inputs.sh`) hold a patched cache: `mkroot.py patch`, `unpac`, `prebind` and `jitperm` rewrite `svc`, `mrs TPIDR*` and PAC instructions.
- The dxtrap plugin expects Apple's own encodings. Row 10.INIX-686 says so: `DXRUN_NOPATCH=1` needs an extract-only root.
- On a patched root, `lldb --version` dies at pc 0x1804bc600 (SIGSEGV, fault address 0x8), and `/bin/echo` dies of a PAC failure at insn 0xdac11a30. These are the faults of row 10.INIX-875.
- Proof: the same dxrun, plugin, pinned qemu and programs, with the cache swapped for `mkroot.py extract` output of the same image:
  - `/bin/echo hi` prints `hi`, rc 0.
  - `lldb --version` prints `lldb-2103.0.34.103`, rc 0.
  - Evidence: `artifacts/inix-900/patched-root-dxtrap.txt` (patched root, same pc and insn as row 10.INIX-875) and `guard-check.txt`.
- `pac701.py tools` (30 of 30 `codesign` calls) uses the same extract-only root. It never ran on the shared root.

## Guard

Under `DXRUN_NOPATCH`, dxrun now stops at start when `ROOT/System/Library/dyld/.inix-jitperm` exists. Only a root with a patched cache has that marker. The message names the cause and this note. Exit code 127, as for a missing plugin. The default patch mode is unchanged (`guard-check.txt`).

## Reproduce

1. `scripts/darwinuser/lldb705_root.sh SRC_ROOT ROOT WORK`: copy of a consumer root, extract-only cache, Xcode 27.0 lldb, debugserver, LLDB.framework and Python library from the public Cirrus image (source approved in row 10.INIX-901). About 1 h of root build on <ci-node> under load (the two parts ran in parallel here).
2. `DXTRAP=dxtrap.so DXROOT=ROOT QEMU=<pinned qemu> DXRUN=<main dxrun> python3 -I scripts/darwinuser/lldb705.py run OUT 2`.
3. `lldb705.py compare docs/research/artifacts/inix-705/mac-lldb705.txt OUT`: 24/24.

`lldb705.py selftest` checks the committed run (`artifacts/inix-900/dx-lldb705-nopatch.txt`) offline.

## Not done

- Patch mode stays at 6 of 24: hiding dxrun's own `brk #0x7dd` from the debugger would need dxrun to report the `svc` site as the stop. The NOPATCH path makes this unnecessary.
- CI does not run lldb705 live. The extract-only root is 6 GB more and needs the plugin build. The runs are by hand, as for rows 10.INIX-686 and 10.INIX-701.
