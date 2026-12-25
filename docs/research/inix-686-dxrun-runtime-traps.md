# INIX-686: dxrun traps Darwin system calls at run time

Row 10.INIX-686 asks dxrun to handle Darwin's `svc #0x80` and its `mrs TPIDRRO_EL0` / `mrs TPIDR_EL0` reads at run time, with no Apple byte changed, so that `DXRUN_PAC=1` can run on a shared cache with PAC kept. 10.INIX-676 had stopped at exactly this point: a PAC-kept cache needed `mkroot.py patch`, which rewrites those instructions inside Apple's cache, and its safety rule forbade that.

Result: done on the qemu-aarch64 lane. A small qemu TCG plugin, `dxtrap`, gives dxrun the system calls and fixes the thread-pointer reads while the code runs. Apple's code is neither rewritten on disk nor in memory. On a shared cache that was only extracted (no `patch`, no `unpac`, no `prebind`), all 19 arm64e fixtures of 10.INIX-676 now agree with the Mac. That includes `swb-s2_final`, `swb-s3_vtable` and `swb-s6_objc`, the three that the PAC-stripped lane runs to rc 0 while the Mac kills them.

## How dxrun handled these instructions before

dxrun runs Darwin user code directly on an arm64 CPU (qemu-aarch64 on x86 hosts) and plays the Darwin kernel itself. Three instructions in Darwin code need its help:

- `svc #0x80` is a Darwin system call. Under qemu-user every `svc` becomes a Linux system call, so the Darwin call would go to Linux.
- `mrs Xt, TPIDRRO_EL0` reads the thread's TSD base (Darwin's thread pointer). Linux keeps that register at 0 for user programs, and qemu does not let user code set it.
- `mrs Xt, TPIDR_EL0` reads the CPU number on Darwin. On Linux it is the thread pointer, which dxrun uses for the TSD base.

Until now these were rewritten: `svc #0x80` to `brk #0x7dd` (served by dxrun's SIGTRAP handler), `TPIDRRO_EL0` reads to `TPIDR_EL0` reads, and `TPIDR_EL0` reads to `mov Xt, #0`. `mkroot.py patch` did this in the shared cache files, and `macho.c dx_patch_text` did it in memory for the program and dyld when they were loaded.

## The dxtrap plugin

`scripts/darwinuser/dxtrap/dxtrap.c` is a plugin for stock qemu 11.0 (`qemu-plugin.h`, plugin API version 6). `scripts/darwinuser/dxtrap/build.sh` builds it with the host C compiler and glib. With `DXRUN_NOPATCH=1`, dxrun rewrites nothing, and the plugin gives the unchanged instructions the same meaning the rewrite gave them.

**System calls.** dxrun registers with the plugin when it starts: a Linux call with an unused number (0x7dd0) and a magic value. It passes the address of its trampoline, the range of its own image and the range of the guest vDSO. Then, for every `svc` that qemu turns into a Linux call, the plugin's syscall filter looks at the return address only:

- inside dxrun's image or the vDSO: a real Linux call; qemu runs it as usual;
- anywhere else: a Darwin call. The plugin skips it as a Linux call and keeps x0 as it was. It puts the return address in x18 and moves pc to dxrun's trampoline, two `brk #0x7dd`. dxrun's SIGTRAP handler (`trap.c`) sees the trampoline, takes the return address from x18, clears x18 and serves the call exactly as it serves a rewritten one.

The plugin does not read or decode the `svc` instruction: the address decides. x18 is Darwin's platform register, which Darwin user code is not allowed to use, so using it to carry the address costs Darwin code nothing. dxrun clears it again before it resumes the caller.

**Thread pointer.** qemu's plugin API cannot write `TPIDRRO_EL0`. Instead, while qemu translates a block of Darwin code, the plugin compares each instruction word with the two `mrs` encodings (`0xd53bd060 | t` and `0xd53bd040 | t`). For a match, it adds a callback that fixes the destination register just after the instruction ran: `TPIDRRO_EL0` reads get `TPIDR_EL0` (the Darwin TSD base, set by dxrun's platform call 2), and `TPIDR_EL0` reads get 0. The callback runs before the next instruction of the same block. When the `mrs` is the last instruction of a block, a callback on the `mrs` itself sets the register and moves pc on by 4, so the instruction does not run.

**What the plugin does not do.** It changes no memory. It does not store, print or report any instruction it sees. It matches two fixed encodings while qemu translates them, which is how qemu itself executes them. It does nothing until dxrun registers, so other programs under the same qemu are not affected.

**Refusal without the plugin.** On stock qemu the registration call answers `-ENOSYS`. dxrun then stops with `DXRUN_NOPATCH=1 needs the dxtrap qemu plugin ... it answered -38` (rc 127). It does not fall back to the rewrite.

`DXRUN_NOPATCH=1` implies `DXRUN_PAC=1`: Apple's PAC instructions are no longer rewritten either. dxrun passes `-plugin` on to the qemu it starts for spawned Darwin processes (`DXRUN_QEMU_PLUGIN`), so child processes follow the same rules.

## Covered

1. **The probe (rewritten, dxtrap, dxtrap with one instruction per block).** `scripts/darwinuser/trap686/probe.s` is a static Darwin executable written for this row, with no Apple code in it. It checks five things: `getpid` returns its value with the carry flag clear and keeps x1 to x17 and x19 to x30; a failing `close(-1)` gives EBADF with carry set; the platform call sets the TSD base and `mrs TPIDRRO_EL0` reads it back (including straight into a branch); `mrs TPIDR_EL0` reads 0; and `syscall(2)` reaches `getpid`.

   `trap686.py run` runs it in three lanes. All three print the same five lines and `trap686 ok`:
   - `rewritten`: stock qemu, dxrun's default (rewrite in memory).
   - `dxtrap`: the plugin with `DXRUN_NOPATCH=1`. It reports 11 Darwin `svc` redirected and 3 `mrs` fixed after the instruction.
   - `dxtrap-1insn`: the same with `QEMU_ONE_INSN_PER_TB=1`, so every `mrs` ends its block. It reports the 3 `mrs` replaced at a block end.

   The counts match the probe exactly: 5 calls plus 6 writes, and 3 `mrs`. They show that the plugin, not a rewrite, did the work in the dxtrap lanes. The transcript is `docs/research/artifacts/inix-686/dxrun/transcript.txt`.

2. **The 676 PAC probe on the dxtrap lane.** `docs/research/artifacts/inix-676/dxrun/pac676-probe` passes all seven checks with the plugin and `DXRUN_PAC=1` (9 Darwin `svc` redirected). The tamper forms still die with SIGILL.

3. **The 19 fixtures on a PAC-kept shared cache.** The cache is a plain `mkroot.py extract` of the cryptex `os.dmg` streamed from the public tart image (`dyldcache.py os-dmg`, pin `xcode-27-cirrus`), so its bytes are Apple's. No `patch`, `unpac` or `prebind` was run on it. The rest of the root is hard links to `/var/tmp/inix-563/root` (dyld and the non-cache files, unchanged on disk; dxrun no longer rewrites them in memory).

   `pac676.py run-fixtures OUT nopatch` and then `compare OUT nopatch` give 19 of 19 agreeing with the Mac. The output is `docs/research/artifacts/inix-686/dxrun/fixtures-nopatch.txt`.
   - The 14 fixtures the Mac runs to rc 0 print the Mac's first line and exit 0. Each makes about 620 to 670 Darwin calls through the plugin. The plugin fixes about 22,000 to 23,000 `mrs` after the instruction and 28 to 31 at a block end, so both of its paths ran on Apple's code.
   - `swb-s2_final`, `swb-s3_vtable`, `swb-s6_objc` and `pacsw-macos.exe` (Mac: rc 138, bus error) and `swb-s5_closure` (Mac: rc 139) now die of a PAC failure: rc 132.

   The PAC-stripped lane runs the first three to rc 0. That was 676's false pass, and it is gone.

**About rc 132 against the Mac's 138.** qemu's Neoverse N2 model has FEAT_FPAC, so a failed authentication raises SIGILL (signal 4, code 2) at the instruction. Apple's cores let the poisoned pointer through and fault when it is used, so macOS reports `EXC_BAD_ACCESS` as SIGBUS (138) or SIGSEGV (139). 10.INIX-676 set the rule that these are the same verdict: the process dies of a pointer authentication failure. `compare nopatch` applies that rule. It also requires the three former false passes to end in 132, 138 or 139, never 0. So these fixtures match the Mac's verdict, not its exact exit code. Getting 138 itself would mean emulating a PAuth without FPAC (qemu has no switch for that), or telling a PAC failure apart from other SIGILLs. That would need decoding the faulting instruction, which is Apple's, so it was not done.

4. **The default lane is unchanged.** Without `DXRUN_NOPATCH`, dxrun still rewrites in memory and needs no plugin. `pac676.py run-fixtures` on the PAC-stripped root with the new dxrun build gives the same result as 676: 16 agree and 3 PAC false passes.

## Still refused

- **Native arm64 hosts.** On an arm64 Linux host dxrun runs without qemu, so there is no plugin, and `DXRUN_NOPATCH=1` is refused there (registration answers `-ENOSYS`). Trapping `svc` natively would need a kernel feature (for example syscall user dispatch, which Linux has only for x86) or ptrace. That is outside this row. The cluster has no arm64 Linux runner today (10.INIX-676, host table), so the Linux lane is qemu in practice.
- **A rewritten cache with `DXRUN_NOPATCH=1`.** The plugin assumes Apple's original encodings. On a cache that `mkroot.py patch` rewrote, its `TPIDR_EL0` rule would zero the reads that the patch had turned from `TPIDRRO_EL0`. Nothing marks a patched cache, and dxrun does not look inside the cache to find out. So `DXRUN_NOPATCH=1` is documented as needing an extract-only root. The roots under `/var/tmp/inix-563` are all patched.
- **The exact exit code of a PAC failure** (rc 132, not 138 or 139): see Covered, point 3.
- **The CI cells run only offline checks.** They check the committed transcripts and the checker logic. Building the plugin needs `qemu-plugin.h` and glib, which the CI image is not known to have, and the PAC-kept root is about 6 GB of Apple cache. So the live lanes are run by hand (Reproduce).
- **Retiring the Mac jobs.** `codesign-verify-inix-206.yml` and `codesign-verify-inix-448.yml` also run Apple's `dyld_info`, `otool`, `codesign`, lldb and Apple ld on the Mac. This row only covers the run step. Moving those tools to dxrun belongs to a separate row.

## Safety

No Apple binary was disassembled, decompiled or byte-patched, and `/var/tmp/inix-660` and `inix-661` were not read.

- The PAC-kept cache is `mkroot.py extract` output, copied unchanged out of Apple's disk image.
- With `DXRUN_NOPATCH=1`, `dx_patch_text` returns at once, so no Apple instruction is rewritten in memory either.
- The plugin classifies `svc` by address, and recognises two `mrs` encodings while qemu translates them. That is the same reading qemu itself does to run the code. It writes only registers and pc, never memory, and it records no instruction.
- dxrun's existing fault report prints the faulting pc and instruction word, as it did in 676. Those lines are quoted in the fixture transcript as dxrun printed them. They were not decoded or analysed.

## Offline CI cells

`scripts/runner/manifest.json`:

- `darwinuser-trap686-selftest` (`trap686.py selftest`): the transcript checker on a good transcript and eight bad ones, the probe source's `mrs` count, the committed probe and its transcript, and `compare nopatch` on the committed fixture run. It also checks that `compare nopatch` catches a PAC false pass coming back and a lost agreement.
- `darwinuser-trap686-check` (`trap686.py check docs/research/artifacts/inix-686/dxrun`).
- `darwinuser-pac676-compare-nopatch` (`pac676.py compare docs/research/artifacts/inix-686/dxrun nopatch`): 19 of 19 agree with the Mac.

## Reproduce

On an x86_64 host with qemu-aarch64 11.0 (`/usr/bin/qemu-aarch64`, `qemu-plugin.h`), clang, lld and llvm-mc:

```sh
W=/var/tmp/inix-686
sh scripts/darwinuser/build.sh $W/bin/dxrun
sh scripts/darwinuser/dxtrap/build.sh $W/bin/dxtrap.so
# the probe: any root, it reads nothing from it
python3 -I scripts/darwinuser/trap686.py build $W/probe
DXTRAP=$W/bin/dxtrap.so DXRUN=$W/bin/dxrun DXROOT=/var/tmp/inix-563/root \
  python3 -I scripts/darwinuser/trap686.py run $W/probe/trap686-probe $W/probe
python3 -I scripts/darwinuser/trap686.py check $W/probe
# a PAC-kept shared cache: extract only (heavy I/O, low I/O weight)
systemd-run --user --scope -p IOWeight=10 -p RuntimeMaxSec=7200 timeout 7000 sh -c \
  "python3 -I scripts/sdk/dyldcache.py os-dmg $W/os.dmg && python3 -I scripts/darwinuser/mkroot.py extract $W/os.dmg $W/root 8"
cp -al /var/tmp/inix-563/root $W/proot && rm -r $W/proot/System/Library/dyld && cp -al $W/root/System/Library/dyld $W/proot/System/Library/dyld
DXTRAP=$W/bin/dxtrap.so,verbose=on DXRUN=$W/bin/dxrun DXROOT=$W/proot \
  python3 -I scripts/darwinuser/pac676.py run-fixtures $W/fx nopatch
python3 -I scripts/darwinuser/pac676.py compare $W/fx nopatch
```

`dyldcache.py os-dmg` honours `INIX_LAYER_CACHE`, `INIX_PYDEPS` and `INIX_LIBLZFSE` as in 10.INIX-643. Do not run `mkroot.py patch`, `unpac` or `prebind` on `$W/root`: `prebind` stores authenticated pointers unsigned, and the other two rewrite Apple's instructions.
