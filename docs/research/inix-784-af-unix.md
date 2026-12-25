# Local (AF_UNIX) sockets under dxrun without DXRUN_NET (10.INIX-784)

Consumer test binaries that run a local IPC server (LayoutDemo `serve`, `diagnostics_status`, `owner_records`) stopped at
`UnixListener::bind` or the control socket with `ENOSYS` (78) unless `DXRUN_NET=1` was set. Black-box only: behaviour learnt from
`DXRUN_TRACE` traces, the Mac oracle and XNU's published `bsd/sys/un.h` / `bsd/sys/ucred.h` as interface documentation.

## Causes and fixes (`scripts/darwinuser/dxrun/net.c`)

| Symptom | Cause | Fix |
| --- | --- | --- |
| bind/listen/accept/connect ENOSYS without `DXRUN_NET` | only Internet sockets were routed to `net.c` (10.INIX-757) | local sockets are served the same way, except an address under `/var/run`, `/private/var/run` or a simulator's `.../syslogsock`: those daemons do not run under dxrun and their clients keep `ENOSYS` |
| bind in the temp dir failed even with `DXRUN_NET=1` | the host path of `/var/folders/.../T/...` (root prefix added) is longer than Linux's 108-byte `sun_path`; it was cut back to the Darwin path | a path that does not fit is named through a short link `/tmp/.dxrun-sun-<uid>/<hash of its directory>`; addresses given back are turned into the Darwin path again |
| `peer_cred` / `getpeereid` failed | `SOL_LOCAL` options were not translated | `LOCAL_PEERCRED`, `LOCAL_PEERPID`, `LOCAL_PEEREPID`, `LOCAL_PEERTOKEN` from Linux `SO_PEERCRED` |
| unnamed socket address | Linux gives a 2-byte address | XNU's 16-byte `sun_noname` |

A socketpair (connected, both ends unnamed) keeps its old answers: lldb and debugserver use one (10.INIX-705). The first version served
it, and the lldb705 lane fell to 4/24; with the exclusion it is 24/24, as on main.

## Evidence

- Probe `examples/cargo-apple-probe/tests/probe.rs` `local::*` (std and tokio listener echo, peer credentials, not found / refused /
  in use, datagrams between bound paths). Mac oracle run 43226605670: 25/25 on `aarch64-apple-darwin` and `aarch64-apple-ios-sim`
  (`mac-oracle.json`). Under dxrun: before 21/25 on both triples, with and without `DXRUN_NET`; after 25/25.
  The simulator's temp dir on a Mac is too long for a socket path (run 43225709307: `SUN_LEN`), so the tests use `/tmp` there.
- LayoutDemo main 1975cfaa, whole workspace as its macOS job (`--exclude platform-linux --exclude platform-windows`), triage
  `tools/ci/macos_dxrun_triage.py`: 4464 passed before, 4660 after; `os error 78` lines 25 to 0. `serve` 2/6 to all but one
  (10.INIX-757 cli child), `diagnostics_status` 4/6 to 6/6, `owner_records` 2/89 to 89/89. Two failures seen only in the after run
  under load (`ddc::a_call_that_outlives_its_timeout_keeps_the_bus_until_it_returns`, `input_stream::a_refused_open_logs_only_its_reason`)
  pass 3 of 3 alone.
- Lanes (10.INIX-716 set, final build): xct pass; tvos673 ok; live693 13 EQ, 1 gap, 3 refused, 0 DIFF; live697 15 EQ, 4 refused;
  live698 18 EQ, 1 refused; mac688 maclab alive 40 s; catalyst the same refusal as main (app 0x85); lldb705 24/24; pac703 220/220, probe
  1 exact 2 known; reality 2 EQ; wv674 watchos and xros ok. pair675: 62 EQ / 3 refused, 62/3, 61/4; main's dxrun on the same day
  63/2, 61/4, 61/4 (committed 61 EQ, 4 refused): `terminate-lab` depends on whether the WatchLab app is still running. A logging build
  showed the only local-socket calls in that lane are the two syslog sockets, which keep `ENOSYS`.
