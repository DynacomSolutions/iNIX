# INIX-771: watchOS spawn probes under dxrun, compared with a Mac oracle

Task: 10.INIX-771 in `TASKS.md`. Date: 2026-11-25. It follows 10.INIX-739, which dropped the watch launch checks (owner decision 10.INIX-737).

## Result

The spawn part of cell `watchos-sim-probes` (`scripts/watch-vision-probes/vm_run.py`) now has a Linux lane. It runs the 19 non-UI watchOS probe
bundles of `examples/runtime-artefacts/WatchVisionProbes-sim.zip` with `simctl spawn` on the watchOS 27.0 runtime. The two `ui-swiftui-*` launch
probes are dropped (10.INIX-737).

`python3 -I scripts/darwinuser/spawn771_eq.py docs/research/artifacts/inix-771/mac-oracle771.txt docs/research/artifacts/inix-771/linux-spawn771.txt`
prints `spawn771: 23 EQ, 0 differ`. That is 5 device steps (create, boot, bootstatus, shutdown, delete) and 18 probes EQ, and 1 probe REFUSED
(`mh-avfoundation`: the Mac VM has no audio hardware, so the Mac aborts with exit 134 and dxrun returns 0; there is no oracle to match).

10.INIX-771 matched 13 probes and left five as "cause not traced". 10.INIX-926 traced all five (Mac oracle `oracle926.sh`, run 45642995255: a
directory survey and 12 runs of each probe on one device; Linux runs with `PROBE_ONLY` and `PROBE_REPEAT`, `DXRUN_TRACE`):

| Probe | Cause | Result |
|---|---|---|
| `pn-swiftdata` | dxrun fault. A process of a Mac device has a bootstrap port and libnotify reaches notifyd. Under `simctl spawn` dxrun gave the process none, so CoreData wrote `unable to check registration for posting store changed notification`. | Fixed: `simctl.py` starts the program under lshost beside `notifyhost`. EQ |
| `pn-filemanager` | Two dxrun faults. `iopolicysys` answered 0 and kept nothing, so `NSFileCoordinator` read the policy back as not OFF and aborted (exit 133, assertion `materializationOffState == IOPOL_MATERIALIZE_DATALESS_FILES_OFF`). Then the coordination read block did not run because `filecoordinationd` was missing. | Fixed: `dxrun/bsd.c` stores and returns the policy (test: `sys814.c` mode `iopolicy`); the device serves the runtime's `com.apple.FileCoordination` job. EQ |
| `pn-keychain` | dxrun fault. `SecItemAdd` needs `securityd`. The Mac answers `errSecMissingEntitlement` for an ad hoc probe without `keychain-access-groups`. | Fixed: the device serves the runtime's `com.apple.securityd` job. EQ |
| `pn-network` | Racy on the Mac. The handlers print from dispatch queues while `main` returns. Mac, 12 runs on one device: 10 runs print four lines, 2 runs print only the first line. | Normalised in `spawn771_eq.py`: both Mac shapes are EQ, anything else differs. The original Linux probe returned the one-line shape. See "Original network probe results". |
| `ws-system-stat` | Host value. The probe stats `/`. dxrun serves `/` from the host (`dxrun/path.c`: a path outside the Darwin root is the host path), so size, mode, allocated size and device are the host file system's. On APFS a directory's size is 32 times its link count (`/` 704 = 32 x 22, `/usr` 352 = 32 x 11, `/usr/lib` 1088 = 32 x 34, `/System` 320 = 32 x 10, `/Library` 2112 = 32 x 66), allocated 0. The Linux host's `stat /` is `dr-xr-xr-x 4096`, which the probe printed. | Normalised: size, mode, allocated size and device are masked, the type tests are kept |

`spawn771_eq.py --evidence docs/research/artifacts/inix-926/mac926.txt` (cell `darwinuser-spawn926-evidence`) checks these claims against the Mac capture:
the directory sizes, the network shapes (both occur, no other), and that the other three probes give the same output in all 12 Mac runs.

## Original network probe results

The original `pn-network` on Linux printed the one-line shape in every run (12 of 12, 10.INIX-932) and never the four-line shape that the Mac prints in 10 of
12 runs (Mac run 45642995255). The normaliser accepts the one-line shape because the Mac prints it in 2 of 12 runs. `spawn771_eq.py
--network-repeats CAPTURE` is the gate for the four-line shape: it fails unless the capture has at least 6 runs, more than half of them are the
four-line shape (an exit code 0 and empty stderr) and none is a third shape. The Mac capture passes it (10 of 12). At this stage the Linux probe failed the gate even after 10.INIX-943 added the interface state.

10.INIX-932 corrected the cause that 10.INIX-926 noted. dxrun traces (watchOS 27.0 runtime, `DXRUN_TRACE=1`):

| Call of the probe | Result before | Now |
|---|---|---|
| `socket(AF_ROUTE = 17, SOCK_RAW, 17)`, twice, then `ioctl FIONBIO`, `write` of one `RTM_GET_SILENT` (type 0x11) message (IPv4 default route: 0.0.0.0 and the interface, then IPv6 `::`), `read`, `close` | Darwin's 17 is `AF_PACKET` on Linux: EPERM. It is not `AF_SYSTEM`. | Fixed: `dxrun/net.c` makes the socket (one end of a local datagram socketpair) and answers each `RTM_GET` and `RTM_GET_SILENT` on it with a reply, as XNU's `route_output` does for the addresses the probe asks (destination, gateway, netmask, interface; no `RTA_IFA`): `RTF_UP`, `RTF_GATEWAY`, `RTF_DONE`, the destination, a gateway, a zero-length netmask and a link-level address "en0", index 4 (as NECP names it). |
| `connect(/var/run/mDNSResponder)` | ENOSYS, as for every `/var/run` daemon socket (`net.c`, `daemon_path`) | Not changed. It comes after the first `waiting` update and does not decide the output. |
| `necp_open`, `necp_client_action` | Never called, with or without `DXRUN_NET=1` | Not changed. |

With the routing sockets served, the output is the same: one line in 12 of 12 runs, and the full watchOS lane stays at `23 EQ, 0 differ`. A
variant of the probe that sleeps 4 s before it exits (built for the watchOS simulator, not committed) shows that the handlers do run:
`NWPathMonitor` calls its handler once with `path false false false []` (not satisfied, no interfaces), where the Mac prints `true false false`.
The probe talks only to `logd` and notifyd (`lshost` log: no network service is looked up) and reads no kernel interface list (no
`sysctl NET_RT_IFLIST`, no `getifaddrs` ioctl). So Network.framework gets its interface list from somewhere dxrun does not serve: most
likely the SystemConfiguration network state that `configd_sim` publishes (notify keys, `nwi`). That is the open row 10.INIX-943.

### 10.INIX-943: what was tried (Linux, 12-run capture, dxrun traces)

Capture: `PROBE_ONLY=pn-network PROBE_REPEAT=12`, watchOS 27.0 runtime. `--network-repeats` gives `four-line shape in 0 of 12 runs, one-line shape in 12`, exit 1.
A probe variant (not committed) keeps the process alive for 5 s and prints the whole path. It prints one update: `unsatisfied`, no interfaces, `notAvailable`, no IPv4, IPv6 or DNS. The same holds for an iOS 27 runtime and for monitors with a required interface type.

| Question | Result |
|---|---|
| Does the process call NECP? | No. No `necp_open`, `necp_client_action` or channel call is traced, also with `DXRUN_NET=1`. |
| Does it list interfaces? | No. No `getifaddrs`, `NET_RT_IFLIST` or interface `ioctl` follows. |
| Does it ask for nwi state? | It registers the notify key `com.apple.system.SystemConfiguration.nwi`. It never looks up `com.apple.SystemConfiguration.NetworkInformation_sim`. This is also true when the runtime's `configd_sim` runs beside it (`INIX_SPAWN_DAEMONS`). So `configd_sim` is not the missing source. |
| Do the route replies matter? | No. Dropping the replies, or adding `RTA_IFA`, changes nothing in the output. |
| Do notify states matter? | No. States and posts for `com.apple.system.networkd.settings` and the nwi key changed nothing. |
| What else does it use? | Only notifyd and logd. |

An `NWConnection` to a literal address goes `waiting` (ENETDOWN), then `preparing`, with no input between the two states. So the connection falls back to a path without NECP. Only the monitor needs it.

Next step needed a Mac trace of the same probe. 10.INIX-947 made it, see the next section.

### 10.INIX-947: what the Mac reads (Mac oracle, run 46046920312)

Script `scripts/darwinuser/oracle947.sh` (workflow `xctest-oracle.yml`, runner xcode27, macOS 26.5, Xcode 27.0). `dtrace` is refused under SIP (`csrutil` enabled), so the
script inserts two libraries into the probe (`DYLD_INSERT_LIBRARIES`, as the 10.INIX-830 oracles do): `fixtures/msglog947.c` (bootstrap look-ups and Mach messages) and
`fixtures/netlog947.c` (socket, connect, sysctl, ioctl, notify, read and write on routing sockets, NECP and XPC calls). It also runs `fs_usage`, `lsof` and `lsmp`, and a path-printing probe
(`fixtures/pathprobe947.m`). The probe prints the same four lines as before (`true false false` among them) with and without the libraries. Evidence: `docs/research/artifacts/inix-947/`.

The monitor needs no daemon. Its path comes from calls inside the probe, in this order, once per `NWPathMonitor` (the path probe starts three monitors and sees the sequence three times):

| Step | Call | What the Mac returns |
|---|---|---|
| 1 | `notify_register_check` and `notify_get_state` on `com.apple.system.networkd.settings`, then `notify_register_dispatch` on the same key; `open /Library/Preferences/com.apple.networkd.plist` | state 0 |
| 2 | `notify_register_dispatch` on `com.apple.system.SystemConfiguration.nwi` (no `notify_get_state` on it) | status 0 |
| 3 | `socket(AF_ROUTE = 17, SOCK_RAW, 17)`, `ioctl FIONBIO`, `write` of one `RTM_GET_SILENT` message (128 bytes), `read` of the reply (164 bytes), `close` | see below |
| 4 | `sysctl` mib `4.17.0.0.3.0` (`CTL_NET, PF_ROUTE, 0, 0, NET_RT_IFLIST, 0`): a size query (2472 bytes), then the read | the list of the host interfaces: `RTM_IFINFO` (type 0x0e, 132 bytes each) and `RTM_NEWADDR` (type 0x0c) messages for lo0, gif0, stf0, anpi0, en1, en0, utun0 to utun3 and utun99 (hex in the artefact) |
| 5 | `socket(AF_INET, SOCK_DGRAM)`, then eight `ioctl` calls with `ifreq` name `en0` | `0xc0206933` (SIOCGIFMTU) 1500; `0xc0206911` (SIOCGIFFLAGS) 0x8863; `0xc02069ad` 2 (the interface type value that the path reports as wired); `0xc020698a` 100; `0xc02069a0`, `0xc02069cc`, `0xc02069da`, `0xc020699d` all 0 |

The `RTM_GET_SILENT` request (128 bytes): version 5, type 0x11, flags 0x807, addresses 0x11 (destination and interface), pid, a `sockaddr_in` 0.0.0.0 and a `sockaddr_dl` that asks for the interface.
The reply (164 bytes): type 4, index 6, flags 0x40010843, addresses 0x37 (destination, gateway, netmask, interface, interface address), MTU 1500; then `sockaddr_in` 0.0.0.0, `sockaddr_in` 192.168.64.1
(with 6, the interface index, in the first byte of `sin_zero`), a zero-length netmask, `sockaddr_dl` index 6, type 6 (IFT_ETHER), name `en0`, address `ae:96:bc:b0:16:cf`, and `sockaddr_in` 192.168.64.5 (the interface address, `RTA_IFA`). The bytes are in the artefact.

Result of the path probe on the Mac: default monitor `satisfied`, one interface `en0` of type wired, index 6, no gateway, `ipv4=0 ipv6=0 dns=0`. Monitor with `requiredInterfaceType = .wifi`: `unsatisfied (Interface type wifi is required by parameters)`, still with `en0`.

What the Mac does not use for the path:

| Item | Finding |
|---|---|
| NECP | No `necp_open`, `necp_client_action`, `necp_session_open` or `necp_session_action` call (hooked, weak imports) in the probe or in the path probe. |
| configd_sim, nwi | The path probe makes no look-up of configd_sim. `pn-network` looks up `com.apple.SystemConfiguration.configd_sim` once, late, and sends message ids 20000 and 20010 to it, after the monitor work. No process looks up `com.apple.SystemConfiguration.NetworkInformation_sim`. The nwi notify key is only registered. |
| mDNSResponder | `pn-network` connects to `/var/run/mDNSResponder` after the first path update (the Bonjour browser part of the probe). The path probe does not. |
| networkd, symptomsd | No look-up. The only look-ups of the path probe are `com.apple.logd` and `com.apple.system.notification_center` (notifyd). |

So the source of the Mac path is the routing socket and the kernel interface list, read in the probe itself: `RTM_GET_SILENT` (default route and its interface), `sysctl NET_RT_IFLIST` and the `SIOCGIF*` ioctls on `en0`.
The simulator shares the host network stack, so these are the host's values. The 10.INIX-932 trace shows the Linux probe doing steps 1 to 3 (it gets a reply) and none of steps 4 and 5.
The Mac does step 4 about 20 microseconds after the `read` of step 3, so the next input to serve is `sysctl NET_RT_IFLIST` in `dxrun/net.c` or `bsd.c`, with the `SIOCGIFFLAGS`, `SIOCGIFMTU` and the other ioctls above.
Why the Linux probe stops after step 3 is not known from the Mac trace: the first thing to check is whether the Linux reply differs from the 164 Mac bytes (the Linux reply has no `RTA_IFA` and a link-level address of index 4).
The artefact `fs-usage-network-run46046181066.txt` is an earlier run of the same script (the `fs_usage` filter gave one line in the last run).

### 10.INIX-943: interface state served (dxrun `netif.c`)

Why the Linux probe stopped after step 3: the reply to `RTM_GET_SILENT` was not the Mac's. It kept the request type 0x11 (the Mac answers type 4), gave only the addresses that the request named (0x11, the Mac gives 0x37), had no gateway, netmask or `RTA_IFA`, no MTU, no MAC address in the `sockaddr_dl`, and index 4. `dx_if_route_reply` now writes the Mac's 164 bytes (index 6, flags 0x40010843, MTU 1500, gateway 192.168.64.1, netmask of zero length, `en0` with address `ae:96:bc:b0:16:cf`, interface address 192.168.64.5). With it the Linux probe runs steps 4 and 5 (traced: `NET_RT_IFLIST`, then eight `SIOCGIF*` ioctls on `en0`).

| Part | What dxrun serves |
|---|---|
| `sysctl` mib `4.17.0.0.3.0` (also with an address family or an interface index) | `dx_if_list`: `RTM_IFINFO` (132 bytes) and `RTM_NEWADDR` messages of lo0, gif0, stf0, anpi0, en1, en0 and utun0 to utun3, laid out as the Mac's (struct sizes from the public XNU headers, bytes checked against the artefact). Counters are 0. The random IPv6 addresses of the Mac are fixed ones. The Mac's utun99 (a VPN) is left out. |
| `SIOCGIF*` on an Internet socket | `dx_if_ioctl`: the eight requests of the Mac with its values for `en0` (MTU 1500, flags 0x8863, functional type 2 (wired), 100, and four zero results). Another name gives ENXIO. |
| NECP | The interface index is 6 too (`NECP_IFINDEX` is `DX_EN0_INDEX`). It was 4. |

Unit test: `scripts/darwinuser/netif943_test.sh` (a host program, run in the build lane of `consumer-setup.yml`). It compares the reply with the Mac's 164 bytes, the `en0` and `lo0` address messages and the `ifreq` bytes with the artefact, and checks refused messages, IPv6, filters and sizes.

Result on Linux (dxrun of this change, watchOS 27.0 runtime, artefacts in `docs/research/artifacts/inix-943/`):

| Capture | Result |
|---|---|
| `linux-path-nowait.txt`: a probe that keeps the monitors alive (4 s) | All four monitors report `satisfied`, one interface `en0` of type wired, as on the Mac. The connection to a literal address goes `waiting` (ENETUNREACH), as on a Mac with no route. |
| `linux-delayed-3runs.txt`: the real probe code with a 300 ms wait before each `cancel()` (`delayed-probe-network.swift`) | 2 of 3 runs print exactly the four lines of the Mac (two `waiting`, the cancelled send, `true false false`). |
| `linux-natural-12runs.txt`: the real probe, `PROBE_ONLY=pn-network PROBE_REPEAT=12` | still the one-line shape in 12 of 12 runs: `--network-repeats` prints `0 of 12`, exit 1. |

So the state is right and the gate is not yet met. The probe calls `monitor.cancel()` right after `monitor.start()`. In a timed variant `start()` returns after 50 to 180 ms in dxrun and the path handler runs 20 to 50 ms after that, while `cancel()` follows within 10 ms (the Mac needs about 0.5 ms for the whole sequence). The handler is dropped after `cancel()`. What remains is the latency between `start()` and the first path update (the thread that evaluates the path, the first dispatch work) and the delay inside `start()`. It is not the interface state. Run 2 of the delayed capture also shows a run where the update never came within 330 ms: that is not understood yet. No cell runs `--network-repeats` yet: it would fail.

### Where the time goes (10.INIX-952)

Measured with `DXRUN_TRACE=2 DXRUN_TRACE_TS=1` (a time in front of each trace line) and a copy of the probe with a time stamp on each step (`docs/research/artifacts/inix-952/timed-probe-network.swift`, numbers in `measure952.txt`, script `stats952.py`).

| Finding | Number |
|---|---|
| `lshost` (the launchd stand-in) searched every system framework for each service name it does not serve (`diagnosticd`, `distributed_notifications`, `tccd`). The requester waits for the reply. | 170 ms for each name, 3 names in the probe, one of them while `NWPathMonitor.start()` runs |
| Fix: the host writes an index of the XPC bundles (`simctl.py xpc_index`, read by `lshost` as `LSHOST_XPC_INDEX`) | 0.3 ms for each name; `xpcindex952_test.py` |
| Of 55 ms in `start()` (traced) the dxrun call handlers use 7 ms (route reply, `NET_RT_IFLIST`, eight ioctls: about 3 ms); the rest is emulated Darwin code between the calls | handler time is not the delay |
| The spawn also starts `securityd` and `filecoordinationd`. Their start-up uses the same four CPUs. Without them a run takes 3 s, not 18 s | not needed by pn-network; not changed (pn-swiftdata needs them) |
| Quiet run, no daemons, real order of calls: the probe exits about 60 ms after `monitor.start()`. `start()` takes 53 ms. | the first update needs more than that |
| Quiet run, 300 ms wait (warm): `start()` 12 ms, first update 21 ms after `start()` (17 to 152) | the floor of the emulated path evaluation |

The gate is still not met (`--network-repeats`: 0 of 12 after the index). The delays that dxrun adds are gone. What remains is the speed of the emulated code in the process: the update must come before the process exits, and in the real order of calls the connection work still runs when `monitor.start()` starts.

Follow-up trace on `origin/main` (`05bdb3c2ee`, end-sleep probe with `usleep(300_000)` only after `listener.cancel()`):

- Calling `monitor.cancel()` 3 to 5 ms after `monitor.start()` does not drop `pathUpdateHandler`, and `conn.cancel()` does not drop the second `waiting` or `sent` callbacks. All five runs printed the full four-line shape (`true false false` arrived 144 ms after `monitor.cancel()`).
- Both `NWConnection` and `NWPathMonitor` run on one serial `libnetwork` workloop. `NWPathMonitor` queues behind `NWConnection` (`waiting` #1, `preparing`, `SystemConfiguration`, 192 `FeatureFlags` opens, `CFBundle`, `configd_sim`, `waiting` #2, `sent`, `cancelled`).
- With no daemons and no trace, `libnetwork`'s workloop takes 217 to 232 ms of single-threaded `qemu-aarch64` TCG execution (`dxrun` syscalls are under 5 ms), while `runProbe()` takes 128 to 144 ms. `exit(0)` terminates the process about 88 ms before the workloop finishes.
- `spawn_with_notifyd` now sets `LSHOST_SINK=com.apple.diagnosticd` (as `start_launchd` does) to stop 20+ repeated `com.apple.diagnosticd` look-ups per run. This removes unnecessary IPC but cannot close the 88 ms `qemu-aarch64` TCG cold-translation gap on x86_64. With the original probe, the process exits before QEMU can deliver the callbacks.

### Check the rebuilt network probe (10.610 and 10.613)

The source probe waits for the first path update, the send completion and the connection cancellation. It uses one two-second deadline for all three callbacks.
The timing starts just before `NWPathMonitor.start()` and ends on entry to the first path handler.

The default ZIP contains the rebuilt watchOS and visionOS simulator executables from the source in PR #1190.
The Linux build used Swift 6.4.1, LLVM 23.1.3 and the SDKs from Xcode 27.1 build 27A9275 in the Cirrus Labs image.
Build with `scripts/watch-vision-probes/run.py --only pn-network` and `INIX_DEPLOYMENT_TARGET=26.0` to retain visionOS 26.0 compatibility.
Replace the two `Probe` executables in the unpacked ZIP with the corresponding simulator builds.
Run `scripts/runner/pack_artefact.py` on the unpacked `probes` directory and update the runner manifest SHA-256 pins.

Use the default ZIP for the four-line check.

```sh
unset PROBE_ARCHIVE
PROBE_ONLY=pn-network PROBE_REPEAT=6 bash scripts/darwinuser/spawn771.sh > network.txt
python3 -I scripts/darwinuser/spawn771_eq.py --network-repeats network.txt

SIMCTL_CHILD_INIX_NETWORK_TIMING=1 PROBE_ONLY=pn-network PROBE_REPEAT=6 \
  bash scripts/darwinuser/spawn771.sh > network-timed.txt
python3 -I scripts/darwinuser/spawn771_eq.py --network-latency network-timed.txt
```

On x86-64 Linux with QEMU 11.1.3 and watchOS 27.0 (24R362), the default ZIP passed all six runs with the default spawn daemons.
The [capture](artifacts/inix-771/linux-network-610.txt) records four lines, empty stderr and exit 0 for each run.

The timing check requires the four output lines and a first-update time of at most 10 ms in every run. A missing callback or time fails the check.
On x86_64 QEMU with the optional spawn daemons disabled, the original probe gave 0/6 four-line runs. The rebuilt probe gave 6/6 with either daemon setting.
The six timed runs also gave the four-line shape. The first update took 180.354 to 491.212 ms, so all six failed the 10 ms check.

## Pieces

| Piece | What it does |
|---|---|
| `scripts/darwinuser/spawn771.sh` | The lane. One script for the Mac (`xcrun simctl`, ad hoc `codesign`) and for Linux (`simctl.py` under dxrun). It unpacks the artefact, makes and boots an Apple Watch Series 11 (46mm), spawns each probe with a time limit and prints stdout, stderr and the exit code of each step. `PROBE_ONLY="a b"` runs only those probes and `PROBE_REPEAT=N` runs each N times (steps `spawn-PROBE#I`). On Linux it builds `lshost` and `notifyhost` for the watch simulator with `clang` (the SDK is in `DXROOT`, or set `INIX_SIM_SDK`). |
| `scripts/darwinuser/oracle926.sh` | The Mac oracle of 10.INIX-926: a survey of directory sizes and 12 runs of the five probes. `oracle926b.sh` runs `sys814.c iopolicy` on the Mac. |
| `scripts/darwinuser/oracle947.sh` | The Mac oracle of 10.INIX-947 (what `NWPathMonitor` reads). |
| `scripts/darwinuser/oracle771.sh` | The Mac oracle for `xctest-oracle.yml` (runner xcode27). |
| `scripts/darwinuser/spawn771_eq.py` | Compares two captures step by step. It masks UUIDs, times, PIDs and host paths. Per probe, it masks the free space and file time (`pn-filemanager`), the Secure Enclave flag (`pn-cryptokit`) and the device number (`ws-system-stat`), and it sorts the racy lines of `pn-network`. `--self-test` checks that a wrong exit code, a changed line and a missing step are caught, and that a refused probe is not counted. |
| `docs/research/artifacts/inix-771/` | `mac-oracle771.txt` (workflow `xctest-oracle.yml` run 45605184167, Xcode 27.0, macOS 26.5) and `linux-spawn771.txt`. |
| `scripts/runner/manifest.json` | Cells `darwinuser-spawn771-selftest` and `darwinuser-spawn771-compare` (offline, as the 674 and 739 cells). |

## Mac cell removed

`watchos-sim-probes` is no longer in the default `only` of `runtime-sim.yml`. The cell stays in the runner manifest because the committed evidence
(10.INIX-258, 10.INIX-396) names it. `RETAINED` in `scripts/ci/no_mac_runners.py` no longer lists the watchOS spawn probes for `runtime-sim.yml`.

## Reproduce

```
# the runtime as in inix-674 (FETCHSIM_NO_PATCH=1; SYSVOL_KEEP=6 keeps a bounded unit under MemoryHigh=8G), then
INIX_SIMRUNTIME=RT/watchos.simruntime DXRUN=<dxrun> DXROOT=<root> MACHBROKER=<broker> \
  systemd-run --user --scope -p IOWeight=10 timeout 7000 bash scripts/darwinuser/spawn771.sh > linux-spawn771.txt
python3 -I scripts/darwinuser/spawn771_eq.py docs/research/artifacts/inix-771/mac-oracle771.txt linux-spawn771.txt
```

Two Linux runs of the first lane gave the same result (24 EQ, 0 differ). The Mac oracle of the lane ran once. Source of the watchOS runtime fetch: the public Cirrus image on ghcr.io (as 10.INIX-674). The runtime fetch took about 75 minutes on a loaded host.
