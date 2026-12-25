# logd_sim and the NSLog gate; the early exit after csops 7 (10.INIX-661)

Follow-up to 10.INIX-622 (`inix-622-simulator-services.md`, PR #658). That row's "what remains" lists
`logd_sim` and the `NSLog` gate, and records the INIX-597 observation that `NSLog` "returns after `csops`
7 (entitlements) before it reaches any IPC". This row explains that observation, fixes the `csops`
behaviour it exposed, gets an `NSLog` line out of a simulator process on Linux, and measures how far
`logd_sim` gets, all black-box against a Mac oracle.

No Mac and no Apple hardware were used for the Linux runs. The runtime is the iOS 27.0 simulator from the
public Cirrus Xcode 27.0 image, unpacked as in INIX-660. Nothing is disassembled. The findings come from
`dxrun` syscall traces (`DXRUN_TRACE`), return values, the daemons' own log output, public xnu source and
the Mac oracle. Evidence is in `docs/research/artifacts/inix-661/`.

## Summary

| Item | Result |
| --- | --- |
| The early exit after `csops` 7 | Explained. `dxrun` returned `ENOENT` for `csops` 7 and 16, which xnu never does. Now xnu-faithful (empty 8-byte header, or `ERANGE` under 8 bytes). It was not what silenced the line. |
| `NSLog` on Linux | **Works** with `OS_ACTIVITY_DT_MODE` unset, as a plain `simctl spawn` runs: `before`, `<date> nslog[pid:tid] nslog-661: hello 42`, `after`, the same lines as the Mac oracle's default spawn. |
| `NSLog`/`os_log` with `OS_ACTIVITY_DT_MODE=1` | No line under `dxrun`; the Mac prints both in `os_log` format. See "Debug mode". |
| `logd_sim` standalone | Gets past `mach_host` routine 225 (now answered), then stops at its launchd check-in (`failed to checkin to com.apple.logd`) and exits 1. |
| A line delivered through `logd_sim` | Refused: needs `launchd_sim` to start `logd` as a job, the INIX-660 remainder. |

## The early exit after csops 7, explained

The fixture is `scripts/darwinuser/fixtures/nslog661.m`: `fprintf(stderr,"before")`, one `NSLog`, one
`os_log`, `fprintf(stderr,"after")`, built `arm64-apple-ios18.0-simulator`. Under
`scripts/darwinuser/simrun.sh` as INIX-597 left it, both markers print and the process exits 0, but
neither log line appears (`csops-nslog-trace.txt`).

After `"before"` the trace shows one `mach_msg2` (trap `-47`, send only), then libsystem_trace gathering
the process's metadata. It calls `proc_info` for the path, re-opens the executable to read its Mach-O
header and load commands, and calls `csops(pid, CS_OPS_ENTITLEMENTS_BLOB=7, buf, 0x408)`. This happens
once per log call. Before this row `dxrun`'s `do_csops` returned `-ENOENT` for every op except
`CS_OPS_STATUS`:

```
csops(169) ... 0x7 ... 0x408   -> errno 2   (ENOENT)
```

Public xnu never returns `ENOENT` here. `csops` / `csops_copy_token` (bsd/kern/kern_proc.c) behaves as
follows:

- If the process has an embedded entitlements blob (magic `0xfade7171`), it copies the blob out.
- If it has none, it copies out an all-zero 8-byte CS blob header (magic 0, length 0) and succeeds.
- For a valid process, the only error is `ERANGE`, when the user buffer is under 8 bytes.

`CS_OPS_DER_ENTITLEMENTS_BLOB=16` behaves the same for the DER blob (`0xfade7172`).

The fix is in `scripts/darwinuser/dxrun/bsd.c`. This row and 10.INIX-663 (#703) each wrote one; on merge,
663's version was kept as the single implementation because it also returns a real embedded blob:

- under 8 bytes: `ERANGE`;
- no blob: success;
- a short buffer: the 8-byte length header and `ERANGE`;
- otherwise: the blob itself.

The oracle shows the Mac-built fixture is ad hoc, linker-signed and has no entitlements (`codesign -d
--entitlements` is empty), so the no-blob success is the answer the Mac kernel gives this binary. With
that implementation the 661 results below are unchanged.

Correcting `csops` was necessary, but it is **not** what was silencing the line. The control flow is
identical with `ENOENT` and with the empty header. In both, the log `mach_msg2` is sent *before* the
`csops` call, and after it nothing touches stderr. "Returns after `csops` 7" was simply the last syscall
the logging path makes. The cause is the next section.

## Why no line appeared: OS_ACTIVITY_DT_MODE

`simrun.sh` hard-set `OS_ACTIVITY_DT_MODE=1` since INIX-597. A plain `simctl spawn` does not set it: the
oracle's default spawn has no such variable. Xcode test runs do set it (`OS_ACTIVITY_DT_MODE=YES` in the
xctestrun environment, see `scripts/xctest/oracle490.sh`).

With the variable unset, the same binary under the same `dxrun` prints the line
(`nslog-stderr-trace.txt`). Straight after the metadata reads, CoreFoundation calls `issetugid`, then
`fstat(2)`, then `writev(2, ...)` with the formatted line:

```
before
2026-11-03 13:28:12.931 nslog[554183:554183] nslog-661: hello 42
after
```

This is the Mac oracle's default spawn line for line: the oracle prints
`2026-11-02 22:11:57.292 nslog661[2433:13262] nslog-661: hello 42`, the `os_log` line does not reach
stderr, and `OS_ACTIVITY_MODE=disable` gives the same `NSLog` line. CF's stderr copy is client side and
needs no `logd`.

With `OS_ACTIVITY_DT_MODE=1`, CF makes none of those three calls. It leaves the terminal copy to
libsystem_trace's debug mode, and under `dxrun` libsystem_trace writes nothing either. That is the "early
return" INIX-597 saw. 597's note that `CFLOG_FORCE_STDERR`, `OS_ACTIVITY_MODE=debug` and a terminal on
stderr also failed was measured with `OS_ACTIVITY_DT_MODE=1` always set by `simrun.sh`, so it does not
stand on its own.

`simrun.sh` now takes `SIM_DT_MODE`. The default stays `1`, the XCTest environment. An empty value leaves
the variable unset, which is the `simctl spawn` environment.

## Debug mode (OS_ACTIVITY_DT_MODE=1)

On the Mac, `simctl spawn` with `SIMCTL_CHILD_OS_ACTIVITY_DT_MODE=1` prints both lines in `os_log` format
(`2026-11-02 22:30:33.331382-0800 nslog661[2380:12807] nslog-661: hello 42`, then the `oslog-661: world`
line). Oracle run 41589985030 split the host streams: both lines are on the spawn's **stderr**, in order
between the process's own `before` and `after` markers, and nothing is on stdout.

Under `dxrun` neither line appears, and the logging path makes no syscall after its metadata reads. It does
not touch fd 2, open anything else or send a second Mach message. So the debug-mode copy is decided inside
the client, from state the trace does not show.

That leaves two possibilities:

- On the Mac the process writes the lines to its own stderr. Then `dxrun` is missing an input the client
  checks.
- `simctl`/CoreSimulator relays the lines from the logging stream (`diagnosticd` runs in the booted
  device). Then a process with no attached streamer correctly prints nothing.

The oracle tried to separate the two by running the program inside the simulator with its own stderr sent
to a file. The runtime has no usable `/bin/sh` for `simctl spawn` (exit 111), so that check gave no result.
Settling it needs a native in-simulator helper that re-executes the fixture with fd 2 on a file. That is a
small oracle follow-up, and it is left open here.

## logd_sim on Linux: how far it gets

Apple's iOS 27.0 `/usr/libexec/logd` runs under `dxrun` (`logd-standalone.txt`, `logd-checkin.txt`). It
initialises, maps the simulator shared cache, reads its feature flags and resolves the timezone. It then
calls `mach_host` routine 225 on the host port.

From the public `osfmk/mach/mach_host.defs` routine order, 225 is `host_get_atm_diagnostic_flag(host, out
uint32 flag)`. xnu answers it with `KERN_SUCCESS` and the commpage ATM diagnostic value, which is 0 unless
`host_set_atm_diagnostic_flag` set it (osfmk/kern/host.c). Before this row `dxrun` replied "not
implemented". It now answers as xnu does (`scripts/darwinuser/dxrun/mach.c`).

With that answered, `logd` goes on to its launchd check-in for `com.apple.logd`, gets no service port, and
writes its own log line to `var/db/diagnostics/logd.0.log` in the device data directory:

```
2026-11-03 13:23:37+0700 logd[126723]: failed to checkin to com.apple.logd
```

It then calls `exit(1)`. The earlier first-pass note that called this write a "store header" was wrong:
the 0x4b-byte write is that line.

On the Mac the booted device's `launchd_sim` advertises `com.apple.logd`, `com.apple.logd.events`,
`com.apple.logd.realtime`, `com.apple.logd.admin`, `com.apple.logd.cachedelete` and
`com.apple.logd_helper`. `logd`, `diagnosticd`, `logd_helper` and `syslogd` all run as children of
`launchd_sim` (oracle run 41588036457). `logd`'s check-in therefore needs `launchd_sim` to start it as a
job, with those Mach services, through `/usr/libexec/xpcproxy_sim`. That is the same position as INIX-660,
where `launchd_sim` boots to its own service-port check-in and stops at `no child pid`.

## What is refused, and why

- **An `NSLog`/`os_log` line delivered through `logd_sim` on Linux, and visible in `log show`.** Refused in
  this row. On the Mac both lines reach the simulator's unified log (oracle run 41588036457). On Linux,
  `logd` stops at its launchd check-in. A check-in needs `launchd_sim` to own the bootstrap domain and start
  `logd` as a job. That is 10.INIX-660's open remainder: the holding-tank rendezvous, `xpcproxy_sim` and port
  notifications (`inix-660-launchd-sim.md`, "What remains").

  Faking the check-in with a `simhost`-style stand-in would not help. Apple's `libxpc` `bootstrap_check_in`
  is gated on a launchd XPC domain (INIX-660), and `logd`'s own service ports are the ones clients look up
  through that same domain. So it would prove nothing about the real path.
- **The debug-mode terminal copy (`OS_ACTIVITY_DT_MODE=1`).** See "Debug mode" for the oracle finding and
  what remains.
## Mac oracle (black-box)

`scripts/darwinuser/oracle661.sh` is dispatched through `xctest-oracle.yml` on the `xcode27` runner. It
builds `fixtures/nslog661.m` with `xcrun --sdk iphonesimulator clang`, boots an iOS 27.0 simulator, and
captures:

- the binary's signature and entitlements;
- `simctl spawn` output with and without the os_activity modes;
- who writes the debug-mode lines (split host streams, and the process's own stderr sent to a file inside
  the simulator);
- the `logd` jobs and Mach services;
- the unified-log entries.

Runs:

- 41587327212 (`oracle-41587327212.txt`): the `.c` fixture failed to compile. It still recorded the `logd`
  jobs and services.
- 41588036457 (`oracle-41588036457.txt`): the spawns, signature, unified log and services quoted above.
- 41589985030 (`oracle-41589985030.txt`): the same spawns again, plus split streams for the default and
  debug-mode spawns. The in-simulator stderr-to-file check failed: there is no `/bin/sh` in the runtime
  (exit 111).

## Reproduce

```sh
W=/var/tmp/inix-661
SIMROOT=".../iOS 27.0.simruntime/Contents/Resources/RuntimeRoot"   # the INIX-660 runtime.dmg unpack
sh scripts/darwinuser/build.sh $W/wt/dxrun
clang --target=arm64-apple-ios18.0-simulator -isysroot "$IPHONESIMULATOR_SDK" -framework Foundation \
  -fuse-ld=lld -O1 -o $W/t/nslog scripts/darwinuser/fixtures/nslog661.m

# NSLog without debug mode (the simctl spawn environment): before / the NSLog line / after
SIM_DT_MODE= DXRUN=$W/wt/dxrun DXROOT=$W/root SIMHOME=$W/device/data \
  sh scripts/darwinuser/simrun.sh 60 $W/t/nslog

# with debug mode (the default; the XCTest environment): before / after only under dxrun
DXRUN=$W/wt/dxrun DXROOT=$W/root SIMHOME=$W/device/data DXRUN_TRACE=2 DXRUN_LOG=$W/wt/nslog.log \
  sh scripts/darwinuser/simrun.sh 60 $W/t/nslog

# Apple's logd standalone: past mach_host 225, then "failed to checkin to com.apple.logd" and exit 1
mkdir -p $W/device/data/var/db/diagnostics $W/device/data/var/db/uuidtext
DXRUN=$W/wt/dxrun DXROOT=$W/root SIMHOME=$W/device/data DXRUN_TRACE=1 DXRUN_LOG=$W/wt/logd.log \
  sh scripts/darwinuser/simrun.sh 40 "$SIMROOT/usr/libexec/logd"
tail -1 $W/device/data/var/db/diagnostics/logd.0.log
```

A run takes about a minute under `qemu-user` on <ci-node>.
