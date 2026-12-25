# Loopback TCP and tokio's kqueue driver under dxrun (10.INIX-757)

Consumer test binaries (consumer app, consumer, LayoutDemo) built for `aarch64-apple-darwin` on Linux skipped every test that binds
`127.0.0.1:0` or builds a tokio runtime with I/O: `TcpListener::bind` failed with `ENOSYS` (78), and tokio's driver failed with `EBADF`
or hung, with or without `DXRUN_NET=1`. Black-box only: behaviour learnt from `DXRUN_TRACE` traces, mio's and tokio's public sources and
XNU's published `bsd/kern/kern_event.c` / `bsd/kern/uipc_socket.c` as interface documentation.

## Causes and fixes (`scripts/darwinuser/dxrun/`)

| Symptom | Cause | Fix |
| --- | --- | --- |
| `bind`/`listen`/`accept` ENOSYS without `DXRUN_NET` | only `DXRUN_NET=1` routed socket calls to `net.c` | `net.c` serves Internet sockets always; without `DXRUN_NET` a connect or send to a non-loopback address is `ENETUNREACH` (51), as a Mac with no network. Bind to any address is allowed. AF_UNIX and NECP keep their old paths. |
| tokio driver `EBADF` | mio's `Waker` and `Registry::try_clone` use `fcntl(kq, F_DUPFD_CLOEXEC)`; the copy was not a kqueue to `kevent` | `kevent.c`: kqueues are reference-counted; `dup`, `dup2`, `F_DUPFD(_CLOEXEC)` name the same kqueue (`dx_kq_dup`) |
| waker stayed triggered | mio wakes its `EVFILT_USER` knote with `EV_ADD|EV_RECEIPT` + `NOTE_TRIGGER`; `EV_ADD` replaced the flags and dropped `EV_CLEAR` | a later `EV_ADD` keeps the knote's `EV_CLEAR`/`EV_ONESHOT`/`EV_DISPATCH`, as XNU |
| driver spun on writable sockets | `EV_CLEAR` READ/WRITE were level-triggered | on a `kqueue()` descriptor, `EV_CLEAR` READ/WRITE are edge-triggered through a per-kqueue epoll (`EPOLLET`); checked once on add/enable as XNU's attach. The libdispatch workq kqueue and workloops are unchanged |
| hang in a speculative read | BSD `accept` inherits the listener's `O_NONBLOCK`; Linux's does not, and mio only sets `FD_CLOEXEC` | `accept` passes `SOCK_NONBLOCK` when the listener is non-blocking |
| lost or late wakes between runtimes | one global wake eventfd shared by every waiter | each kqueue has its own wake eventfd; a closed descriptor's READ/WRITE/SOCK knotes are removed (XNU's `knote_fdclose`); `POLLRDHUP` gives `EV_EOF` on READ |

## Evidence

- Regression tests: `examples/cargo-apple-probe/tests/probe.rs` `net::*` (std echo, tokio 100 KB echo, 20 clients on a multi-thread
  runtime, driver woken from a thread, peer close and refused connect, UDP). Mac oracle run 43191296594: 18/18 ok on
  `aarch64-apple-darwin` and `aarch64-apple-ios-sim` (`mac-oracle.json`). Locally under dxrun: 18/18, 20 of 20 runs (alternating `DXRUN_NET`).
- Black-box tokio binary (scratch crate, 6 tests): before 0/6 without `DXRUN_NET` and 1/6 with it; after 6/6 both ways. Non-loopback connect
  and UDP send without `DXRUN_NET`: `ENETUNREACH` (51).
- consumer app `packaging/macos/linux/dxrun-gap-tests.txt` (44 entries, main f1fa419), built from its tree with `--features h264-decode` as
  its CI does, both test binaries: 42 entries are loopback/kqueue (10.INIX-757), 2 are `fs::copy` (`servers::tests::*corrupt*`,
  10.INIX-774). Before: 1 of 42 passes. After: 42 of 42 pass with `--test-threads` 1 to 4. With 8 or more test threads, 41 of 42 pass:
  `transport::tests::pending_websocket_send_is_bounded_by_decoder_health_deadline` needs two 10 ms sleeps inside a 60 ms window while
  15 network tests start at the same time under qemu. Steady-state timer latency for a 10 ms sleep, with 15 concurrent loopback
  runtimes, is 11.3 ms median and 12.2 ms max. Follow-up: 10.INIX-788.
- On main with 10.INIX-774 merged (#899), the same build of this branch passes all 44 gap entries with 4 test threads, and 43 of 44 with 16.

## Consumer runs (consumer, LayoutDemo) and a ulock crash they exposed

- consumer desktop crate: both 757 skips (`siwc_listener::tests::*`) pass (failed before with ENOSYS); 42 of 44 in the binary, the other 2 are 10.INIX-776.
- LayoutDemo, 106 test binaries: 4222 pass against 2916 before; the triage class "tokio kqueue driver" goes from 1751 tests to 0.
  `serve::*` 2 of 6 and `diagnostics_status::*` 4 of 6: the rest stop at `UnixListener::bind` / the local control socket, ENOSYS without
  `DXRUN_NET` (AF_UNIX listen is not served; 10.INIX-784).
- With runtimes now starting, a consumer app's `desktop` binary (handoff::, parallel) died with SIGSEGV in `dx_ulock_wait`: all 1024 ulock
  entries held sleeping waiters, `uw_get` returned NULL and was written through. `thread.c`: 16384 entries, and a full table leaves the
  wait untracked instead of crashing. After: no crash; its 18 failures are the same set as a serial run.
