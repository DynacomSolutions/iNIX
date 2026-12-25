# 10.INIX-690: the watchOS SwiftUI app launch (WatchLab) under dxrun

This row follows 10.INIX-674 (`inix-674-watch-vision-runtime.md`, PR #765). It looks at the three watchOS steps that still differed from
the Mac oracle (`xctest-oracle.yml` run 41918693372, `artifacts/inix-674/mac-oracle674.txt`): the WatchLab launch, its liveness check and
terminate, plus the probe launch's exit code.

The work is black-box. No Apple binary is disassembled, decompiled, dumped or patched, on disk or in memory. The shared cache stays
exactly as Apple ships it (`FETCHSIM_NO_PATCH=1`). The evidence is dxrun's own behaviour: register values at the fault, the thread
registers, syscalls and the data dyld writes. Names come from symbol tables (`simsym.py`). Semantics come from Apple's open-source dyld
(`libdyld/threadLocalHelpers.s`, `libdyld/ThreadLocalVariables.cpp`) and libdispatch (`src/event/event_kevent.c`), read as interface
documentation.

## Result: partial

`python3 -I scripts/darwinuser/wv674_eq.py watchos artifacts/inix-674/mac-oracle674.txt artifacts/inix-690/linux-watchos.txt` gives
`watchos: ok`, with **22 EQ and 3 refused**. Under 674 it was 21 EQ, one exit code refused and 3 steps refused.

| Step | Mac | Linux (674) | Linux (690) |
|---|---|---|---|
| launch the probe (`--console-pty`) | probe lines, exit 3 | lines EQ, exit 0 (refused) | **EQ** (lines and exit 3) |
| launch WatchLab | `<PID>`, exit 0 | SIGSEGV in `__tlv_get_addr` | past the thread-local reads; WatchKit aborts (refused, below) |
| WatchLab alive (`spawn launchctl list`) | 1 | refused | refused: follows the launch, and needs launchd_sim |
| terminate WatchLab | exit 0 | refused | refused: follows the launch |
| every other watchOS step | | EQ | EQ (unchanged) |

## Root cause: Darwin's thread pointer on Linux

Darwin keeps the thread's TSD base (`pthread_self() + 0xe0` here) in `TPIDRRO_EL0`, which user mode can read but not write. Linux gives
user mode no way to set it. The AArch64 kernel holds it at 0 for a 64-bit task, and qemu-user has no call for it either (only the
32-bit Arm TLS call writes it). dxrun keeps the TSD base in `TPIDR_EL0` instead. It has always rewritten each `mrs Xt, TPIDRRO_EL0` in
the code it maps (`dxrun/macho.c`, and `mkroot.py simpatch` for the earlier lanes' cache). 674 stopped patching the simulator cache, so
in that cache the read gives 0.

Most simulator libraries never read the register directly; they reach TSD through `pthread_getspecific`, and that works.
`_tlv_get_addr` in libdyld does read it. It is the hand-written lookup behind every `__thread` / Swift thread-local access. In the
open source (`threadLocalHelpers.s`, arm64), it takes x0 = the TLV descriptor (`TLV_Thunkv2`: thunk, u32 key at +8, u32 offset at +12).
It puts the key in x16 and the thread pointer in x17, then loads `[x17 + x16 * 8]`. With x17 = 0, that load faults at `key * 8`.

Three observations show this without SwiftUI (`artifacts/inix-690/tlvprobe.txt`). The fixture is `fixtures/tlvprobe.c`, a C program
with two `__thread` variables, spawned into a watchOS 27.0 device:

- The raw thread registers, read by two instruction words the probe writes into its own anonymous memory (so no loader rewrites
  them), show `tpidrro 0x0` and `tpidr` = `pthread_self + 0xe0`, on the main thread and on a second pthread.
- `pthread_getspecific` returns the value set, so pthread TSD itself is sound.
- The first `__thread` access then stops with signal 11 at `pc 0x1800a6ad4` (`libdyld.dylib`__tlv_get_addr+0xc`), fault address
  `0x810`, `x16=0x102`, `x17=0x0`, `x8=0x1800a6ac8` (the thunk the caller branched to). That is the same pc, key and fault as
  WatchLab's `__MovableLockLock` in 674 (`artifacts/inix-674/launch-segv-simsym.txt`).

## The fix (dxrun, `dxrun/signal.c`)

dxrun cannot load the register, so it supplies the value at the one place the cache reads it for TLVs. The SIGSEGV handler
(`tlv_fixup`) recognises the fault from the state alone:

- the fault address is `x16 * 8`, below 4096 (inside a TSD at base 0), and x17 is 0;
- x0 is a readable, 8-byte-aligned descriptor whose u32 at +8 equals x16;
- the pc lies in the first 32 bytes of the thunk that dyld wrote into that descriptor.

dxrun then sets x17 to this thread's TSD base (`TPIDR_EL0`) and resumes at the same pc. The load, the lazy allocation of a first access
(`ThreadLocalVariables::instantiateVariable`: malloc, template copy, `pthread_setspecific`) and the return all run as Apple shipped them.
No instruction is read or changed. Any other fault goes on to the program's handler or the crash report as before. Each TLV access in a
cache image costs one signal round trip. With `DXRUN_TRACE=1`, the first one is logged (`dxrun: TLV lookup at pc ..., key ...: thread
pointer supplied`).

After the fix, `tlvprobe` prints `tv 42`, `tv 43`, the buffer on both threads and the main thread's value again, and exits 7. Each
thread gets its own copy, as `__thread` requires. WatchLab passes its first SwiftUI update.

## Two smaller CoreSimulator gaps found on the way (`simctl.py`)

- **`data/var/run/memory_warning_simulation`.** CoreSimulator gives every process `SIMULATOR_MEMORY_WARNINGS` naming this file. The
  Mac's new device has it (oracle 41581646533, device tree). libdispatch's simulator memory-pressure source opens it and crashes the
  process when it cannot (`_dispatch_ios_simulator_memorypressure_init`: `DISPATCH_INTERNAL_CRASH`). WatchLab reached that through
  LaunchServices' session set-up (`_LSSessionInitMemoryWarningListener`, named by `simsym.py`). `create` now makes the empty file.
  dxrun's kevent then refuses the `EVFILT_VNODE` registration on it, and libdispatch logs `BUG in libdispatch ... 0xf` but goes on. That
  is not fatal and is left as found.
- **The probe launch's exit code.** With `--console-pty`, the watchOS Mac prints the probe's lines and then FrontBoard's code 3 ("did
  launch, but has since exited or crashed"), with no pid (run 41918693372). The iOS Mac prints the pid and exits 0 for the same probe
  (run 41581646533, `launch-console`). A catalogue key, `consoleExitedFails` (set in `coresim_catalogue_watchos.json` only), makes
  `simctl.py launch --console-pty` report `launch-exited` when the app has exited before the settle time. This is fitted to one Mac
  observation per platform.

## Refused: WatchKit finds no LaunchServices record of the app

With the thread-local reads and the memory-warnings file in place, WatchLab runs into `WKApplicationExtensionMain` and aborts
(`artifacts/inix-690/watchlab-launch-trace.txt`, and the `launch log` in `linux-watchos.txt`):

```
dxrun: abort_with_payload ns=22 code=0x1 reason=Condition failed:"NO". Unexpected app type 0. Can't launch.
       currentBundleRecord: (null) applicationDelegateClassName: SwiftUI.ExtensionDelegate
```

WatchKit asks `+[LSBundleRecord bundleRecordForCurrentProcess]` for the app's type. In this row's traced run (before the memory-warnings file existed) the call chain into
LaunchServices was named by `simsym.py`: `_LSCopyLocalDatabase`, `_LSGetSession`, `LaunchServices::Database::Context::_get`. On the Mac, that record
comes from the simulator's `lsd`, which `installd` told about the app at install, both under launchd_sim. On Linux, `simctl.py` installs
by copying the bundle and does not boot the runtime's launchd_sim, `lsd` or `installd` (`inix-663-coresimulator.md`, "Refused"). So
there is no database and the record is null. `lsd` itself does run under dxrun and the broker (10.INIX-666, macOS `lsd`), and
launchd_sim does too (10.INIX-660). What is missing is a simulator boot that starts the runtime's `lsd` (`usr/libexec/lsd`) and
`installd` and registers the installed app. That is new work, not a dxrun TLV matter. WatchLab alive and terminate follow the refused
launch. The liveness check also lists launchd_sim's jobs, so it needs that boot as well.

An earlier run in this row, before the memory-warnings file was added, showed launch, terminate and lab-alive matching apart from
lab-alive. Its launch log was empty and the same step crashed in libdispatch when traced. That result is not counted: the capture kept
here is the run with every change in place.

## Files

| File | Change |
|---|---|
| `scripts/darwinuser/dxrun/signal.c` | `tlv_fixup`: supplies the thread pointer for libdyld's TLV lookup in an image left as shipped |
| `scripts/darwinuser/simctl.py` | `create` makes `data/var/run/memory_warning_simulation`; `launch --console-pty` honours `consoleExitedFails` |
| `scripts/darwinuser/coresim_catalogue_watchos.json` | `consoleExitedFails: true` |
| `scripts/darwinuser/wv674_eq.py` | watchOS refusals restated (WatchKit and LaunchServices); the probe's exit code is compared; self-test checks it |
| `scripts/darwinuser/fixtures/tlvprobe.c` | the thread-local probe |
| `scripts/runner/manifest.json`, `scripts/capability-matrix/stages.json` | the watchOS comparison cell and the watch pair stage cite the 690 capture |
| `scripts/capability-matrix/stages.json` | two gaps whose owner rows were already done on main get open owners, so `matrix.py generate` runs: macOS `run` 10.INIX-678 to 10.INIX-688 (its remainder), visionOS `test` 10.INIX-674 to 10.INIX-691 |
| `docs/research/artifacts/inix-690/` | `linux-watchos.txt` (the lane), `tlvprobe.txt` (before and after), `watchlab-launch-trace.txt` |

## Reproduce

```
sh scripts/darwinuser/build.sh /var/tmp/inix-690/bin/dxrun
# the runtime as in inix-674 (FETCHSIM_NO_PATCH=1); then
INIX_SIMRUNTIME=RT/watchos.simruntime DXRUN=/var/tmp/inix-690/bin/dxrun DXROOT=<root> MACHBROKER=<broker> \
  systemd-run --user --scope -p IOWeight=10 timeout 10800 bash scripts/darwinuser/wv674.sh watchos > linux-watchos.txt
python3 -I scripts/darwinuser/wv674_eq.py watchos docs/research/artifacts/inix-674/mac-oracle674.txt linux-watchos.txt
```

`tlvprobe` is built with `clang --target=arm64-apple-watchos10.0-simulator -isysroot <WatchSimulator.sdk> -fuse-ld=lld` and run with
`simctl.py spawn UDID tlvprobe 7`, with `SIMCTL_CHILD_TLVPROBE_RAW=1` for the register line.

## Mac oracle

No new Mac run was needed: every claim above is compared with runs 41918693372 and 41581646533. A Mac run of `tlvprobe` would only
confirm the C semantics (`tv 42`, then `43`, on each thread). If one is wanted, add `step tlvprobe 120 $SIMCTL spawn "$U" "$F/tlvprobe" 7`
to `wv674.sh` (building `fixtures/tlvprobe.c` like `simprobe`), and dispatch `xctest-oracle.yml` with inputs `ref=inix-690`,
`script=scripts/darwinuser/oracle674.sh` and `runner=xcode27`, as 674 did.
