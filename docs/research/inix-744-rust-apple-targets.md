# 10.INIX-744: Rust Apple targets on Linux (cargo build and cargo test, tests under dxrun)

`cargo build` and `cargo test` for `aarch64-apple-darwin`, `x86_64-apple-darwin`, `aarch64-apple-ios` and `aarch64-apple-ios-sim` on
Linux, with iNIX's Xcode 27.1 SDKs, clang and ld64.lld. Test binaries of `aarch64-apple-darwin` and `aarch64-apple-ios-sim` run under
dxrun through a Cargo runner. Users: consumer (35.1745), LayoutDemo, consumer app (epic 6), consumer app (11.157).

## Set-up

```sh
rustup target add aarch64-apple-darwin x86_64-apple-darwin aarch64-apple-ios aarch64-apple-ios-sim
eval "$(sh "$INIX/scripts/cargo-apple/env.sh")"        # in CI: sh "$INIX/scripts/cargo-apple/env.sh" --github
export DXRUN=... DXROOT=... [QEMU=...] [SIMROOT=<iOS runtime>/Contents/Resources/RuntimeRoot]   # only for test runs
cargo test --target aarch64-apple-darwin                 # runs under dxrun
cargo test --target aarch64-apple-ios-sim                # runs under dxrun with the iOS runtime (needs SIMROOT)
cargo test --target x86_64-apple-darwin --no-run         # build only: no Rosetta
cargo test --target aarch64-apple-ios --no-run           # build only: no device runtime
```

`env.sh` reads the 10.INIX-741 consumer contract (`.github/actions/setup`, `$INIX_HOME/env.sh`): `INIX_SDK_MACOSX`,
`INIX_SDK_IPHONEOS`, `INIX_SDK_IPHONESIMULATOR`, `INIX_CLANG`, `INIX_LD64_LLD`, and `DXRUN`, `DXROOT`, `QEMU` for runs. Without the
`INIX_SDK_*` names it looks under `$INIX_HOME/downloads` (or `$INIX_DOWNLOADS`) for `xcode-27-cirrus`, then `xcode-27.1-cirrus`. It sets,
for each triple:

| Variable | Value |
| --- | --- |
| `CARGO_TARGET_<TRIPLE>_LINKER` | `scripts/cargo-apple/bin/<triple>-cc`: clang `--target=<llvm triple> -isysroot <SDK> -fuse-ld=lld --ld-path=<ld64.lld>` |
| `CARGO_TARGET_<TRIPLE>_RUNNER` | `scripts/cargo-apple/runner.sh <triple>`: `scripts/darwinuser/run.sh` (darwin) or `simrun.sh` (ios-sim) |
| `CC_<triple>`, `CXX_<triple>`, `AR_<triple>` | the same clang wrapper (`-c++` for C++) and `llvm-ar`, for the cc crate |
| `PATH` | `scripts/cargo-apple/bin` first: an `xcrun` stand-in that answers `--show-sdk-path`, `--show-sdk-version`, `--find` for build scripts |

rustc passes `-arch` and the deployment target itself (`-mmacosx-version-min=` and the like, from `MACOSX_DEPLOYMENT_TARGET`); the cc crate
passes `--target`; the wrapper adds its own `--target` only when the call names none, and without an OS version when the call gives a
`-m<os>-version-min` (10.INIX-745: a versioned `--target` overrode it, so `x86_64-apple-darwin` binaries got minos 10.12 whatever the
deployment target). The runner falls back to `scripts/ci/shims/systemd-run` when there is no systemd user manager (a k3s pod).
`CARGO_APPLE_TIMEOUT` (seconds, default 900) bounds one test binary.

The same as a `.cargo/config.toml` (absolute paths of an iNIX checkout; the env route above is simpler because it carries the SDK paths):

```toml
[target.aarch64-apple-darwin]
linker = "/opt/inix/scripts/cargo-apple/bin/aarch64-apple-darwin-cc"
runner = ["/opt/inix/scripts/cargo-apple/runner.sh", "aarch64-apple-darwin"]
[target.aarch64-apple-ios-sim]
linker = "/opt/inix/scripts/cargo-apple/bin/aarch64-apple-ios-sim-cc"
runner = ["/opt/inix/scripts/cargo-apple/runner.sh", "aarch64-apple-ios-sim"]
[target.x86_64-apple-darwin]
linker = "/opt/inix/scripts/cargo-apple/bin/x86_64-apple-darwin-cc"
[target.aarch64-apple-ios]
linker = "/opt/inix/scripts/cargo-apple/bin/aarch64-apple-ios-cc"
[env]
CARGO_APPLE_SDK_MACOSX = "/path/MacOSX.sdk"
CARGO_APPLE_SDK_IPHONEOS = "/path/iPhoneOS.sdk"
CARGO_APPLE_SDK_IPHONESIMULATOR = "/path/iPhoneSimulator.sdk"
CARGO_APPLE_LD64_LLD = "/path/ld64.lld"
CC_aarch64_apple_darwin = "/opt/inix/scripts/cargo-apple/bin/aarch64-apple-darwin-cc"
CC_aarch64_apple_ios_sim = "/opt/inix/scripts/cargo-apple/bin/aarch64-apple-ios-sim-cc"
```

## CI lane

Runner cell `cargo-apple-run` (group `macos`, recipe `xcode-inputs`; `scripts/cargo-apple/ci.py`) builds `examples/cargo-apple-probe`
(tokio runtime, tasks, channels and timers; a C file through the cc crate; CFString/CFArray through core-foundation; NSString, NSArray,
NSNumber and NSProcessInfo through objc2) with `cargo test --locked --no-run` for the four triples and checks each test binary's
Mach-O platform (`macos`, `macos`, `ios`, `iossimulator`). Rust 1.99.0 comes from a pinned, checksum-checked rustup-init 1.29.3 when the
pod has none. With `DXRUN` and `DXROOT` (and `SIMROOT` for the simulator) it runs the tests under dxrun and requires the test names and
outcomes to equal the Mac's (`examples/cargo-apple-probe/mac-oracle.json`). CI pods have no Darwin root yet (registry-pulled root and qemu: 10.INIX-760), so in CI the runs report `skipped` and the build and platform checks gate; on <ci-node> the runs gate.

Mac side: `scripts/cargo-apple/mac_oracle.sh`, dispatched through `xctest-oracle.yml`
(`gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/cargo-apple/mac_oracle.sh`), runs the same crate natively on
macOS and in a booted iOS simulator (`xcrun simctl spawn` as runner) and prints the JSON committed as `mac-oracle.json`.

## Results

2026-11-11, Rust 1.99.0, Xcode 27.1 SDKs, LLVM clang and ld64.lld:

| Triple | Linux build (<ci-node>) | Mach-O platform | Linux run under dxrun (<ci-node>) | Mac (run 42911008669, macOS 26.5) |
| --- | --- | --- | --- | --- |
| aarch64-apple-darwin | ok | macos | 12/12 ok (dxrun 730, root 734) | 12/12 ok, EQ |
| aarch64-apple-ios-sim | ok | iossimulator | 12/12 ok (iOS 27.0 RuntimeRoot of 660) | 12/12 ok (iOS 26.0 simulator), EQ |
| x86_64-apple-darwin | ok | macos (LC_VERSION_MIN_MACOSX) | not run: no Rosetta | build ok; no Rosetta on the VM |
| aarch64-apple-ios | ok | ios (LC_VERSION_MIN_IPHONEOS) | not run: no device runtime | build ok |

The run without a systemd user manager (the `scripts/ci/shims/systemd-run` path a pod takes) also passes 12/12. One expectation in the
probe was wrong at first (UTF-16 length of "héllo 🦀" is 8, not 9); dxrun and the Mac agreed on 8.

## Limits

- `x86_64-apple-darwin` and `aarch64-apple-ios` build and link only: dxrun has no x86_64 translator (EBADARCH, as an Apple silicon Mac
  without Rosetta) and no iOS device runtime.
- tokio's I/O driver (kqueue waker) and loopback TCP fail under dxrun today (10.INIX-757); the probe enables the time driver only.
- a consumer app's IOPlatformUUID and KERN_PROCARGS2 gaps are fixed (10.INIX-758, below). Its CGEventSource gap needs the WindowServer
  stand-in: 10.INIX-804 after 10.INIX-752.

## Child processes and terminals (10.INIX-777, 10.INIX-775)

`tests/process.rs` of the probe (macOS only) covers what a consumer app's and a consumer's test binaries do with children: exit status, Darwin's
`/bin/sh` running a Mach-O child (the root now carries Darwin's `/bin`; a Darwin program that runs a host `sh`, `bash`, `dash`, `zsh`,
`ksh`, `csh` or `tcsh` from `/bin` or `/usr/bin` gets the root's shell instead, as a Mac has no `/usr/bin/sh`), argv[0] through exec,
umask through exec, SIGTERM, SIGKILL and handlers, process groups, `waitid` with `WNOWAIT`, Darwin signal numbers in wait statuses,
`proc_pidinfo(PROC_PIDTBSDINFO)` of another process (start time, parent, owner, `SZOMB`, `ESRCH`), `st_birthtime` (statx birth time, not
ctime), and `openpty` with a new session, `TIOCSCTTY`, the window size, `isatty` (`FIODTYPE`) and termios in Darwin's layout.
aarch64-apple-darwin: 27/27 ok under dxrun on <ci-node> and on the Mac (xctest-oracle run 43232031576, macOS 26.5, 33/33 with 10.INIX-757's tests); dxrun of main failed 7 of
the 12 new tests.

Every Darwin program start under qemu takes one to three seconds, so tests that bound a child's start-up by wall clock (a shell's `trap`
set within 300 ms, a step timeout of 1 s, an echo probe window of 1 s) still fail under dxrun although the behaviour they check works.


## Host identity and process arguments (10.INIX-758)

`tests/host.rs` of the probe (macOS only) covers what a consumer app's `platform-macos` tests read. The expected answers come from the Mac
(`scripts/darwinuser/oracle758.sh` builds `scripts/darwinuser/fixtures/probe758.c` and prints its output; xctest-oracle runs 43564273866
and 43564515078). The same probe under dxrun prints the same lines, except those that depend on the host: path lengths, environment
counts, and the apple-string keys dxrun puts on the stack.

- The IOKit registry has the platform expert: an `IOPlatformExpertDevice` named `VMA2MACOSAP`, a child of `Root`, with the 25 keys and
  value types of the Mac's VirtualMac2,1 (`ioreg -rd1 -c IOPlatformExpertDevice`). `IORegistryEntryCreateCFProperty`,
  `IORegistryEntryCreateCFProperties` (MIG 2889 and 2888, OSSerializeBinary into the caller's buffer, out of line when it does not fit),
  the parent and child iterators (2814, 2813) answer for it. A missing property is NULL.
- `IOPlatformUUID` is `DXRUN_PLATFORM_UUID` when set. Otherwise it is a keyed SHA-256 of the host's machine ID (`/etc/machine-id`, then
  `/var/lib/dbus/machine-id`, then the boot ID), written upper-case 8-4-4-4-12. The raw machine ID never leaves the host (machine-id(5)
  says it is confidential). `gethostuuid` returns the same bytes, as on the Mac. consumer app hashes this UUID into its licence hardware ID.
  In a pod with no machine ID the boot ID is used, so the ID changes when the node reboots.
- `sysctl(KERN_PROCARGS2)` is laid out as on the Mac: argc, the executable path padded with NULs to a multiple of 8 bytes (the argc word
  not counted), then the strings. For the calling process: its argv, environment and apple strings, from its own stack. For another
  process of the same user: its argv and environment, except that a platform binary shows its argv only (the Mac hides `/bin/sleep`'s
  environment but shows a test's own child's, run 43565172672). A dxrun child shows its Darwin program and arguments (also an argv[0]
  given with `-0`), and its environment unless the program is in the Darwin root. A host program shows its Linux command line only: it
  stands in for a system tool. The environment of a dxrun child is the one the program sees: no `DXRUN_*` setting, none of the variables that `DXRUN_GUEST_ENV` names,
  `PWD` as a Darwin path. The command line of another process is read as text: dxrun opens only regular files among its words (to find
  the dxrun word), never a FIFO or a device. An ended, missing or other user's process, and pid 1 (launchd on a Mac), give EINVAL.

aarch64-apple-darwin: the 8 tests pass under dxrun on <ci-node> and on the Mac (xctest-oracle run 43568175670, 41/41 with the earlier tests); under dxrun
of main all but the EINVAL test fail.
a consumer app's `platform-macos` under dxrun: 63 passed, 2 ignored, the 29 gesture tests skipped (was 60).

`Command::new("sleep")` with a Linux PATH finds the host's `/usr/bin/sleep` before the root's `/bin/sleep`, so the child is a Linux
process. a consumer app's test only reads that child's argv, so it passes.
