# Run an ARM64 Mach-O program on Linux ARM64

The Linux ARM64 CLI, the Linux executable `dxrun` and the Darwin root serve different purposes.
The installer selects `inix-linux-arm64.tar.gz` on Linux `aarch64` and `arm64`. Choose a release that includes that asset or run `go build -o inix .` from source.
The CLI archive contains the CLI and its notices. Build `dxrun` from this checkout with Clang and LLD.
Dynamic programs also need a Darwin root that you supply.

## Run without an SDK or Darwin root

Install Python 3, Clang and LLD on a Linux ARM64 machine. From the repository root, run

```sh
python3 -I scripts/darwinuser/arm64_benchmark.py
```

The script builds a static Linux executable and a freestanding Mach-O program from the same assembly source.
It builds `dxrun` unless you set `DXRUN`. It checks the Mach timebase, both commpage clock flags, inline counter reads and monotonicity.
It measures a 100 ms `mach_wait_until` and 100 ms absolute and relative kqueue timers against Linux `CLOCK_MONOTONIC_RAW`.
Public CI also builds the native CLI and checks its dependency list with a fixture root.
A failure exits with a non-zero status.

The JSON includes the host counter frequency, Mach frequency, clock ratio, page size, individual loop and process times in nanoseconds, and a checksum.
The script discards a warm-up pair, reverses the order of alternate pairs and requires matching loop results.
`dxrun_over_linux` divides the median Mach-O loop time by the median Linux loop time.
The process times include launch and exit. A matched CPU loop does not measure an Xcode build or establish a speedup over a Mac.

Public CI runs this check on GitHub's `ubuntu-24.04-arm` runner for relevant changes.
To repeat it, select **Actions → Public CI → Run workflow**. The ARM64 job summary contains the JSON.
The job uses no Apple inputs or credentials. For a correctness check on x86-64, add `--qemu /path/to/qemu-aarch64`.
The output marks this mode as `qemu-control`.

## Run a dynamic program

Use a compatible Darwin root at `$INIX_ROOT/dxroot`. The local setup path can build the runtime and install the launcher.

```sh
export INIX_ROOT="$HOME/.inix"
export INIX_HOME="$PWD/.inix-tools"
INIX_COMPONENTS=dxrun INIX_SIMULATOR=false sh .github/actions/setup/setup.sh install
. "$INIX_HOME/env.sh"
inix doctor --mode native --component dxrun
"$INIX_DARWIN_RUN" 60 /bin/echo hello
```

To use the launcher directly, set `DXROOT` and `DXRUN` and run `sh scripts/darwinuser/run.sh 60 /bin/echo hello`.
On a worker without a systemd user manager, set `DXRUN_NO_SCOPE=1` inside an existing resource limit.
A full simulator or launchd session also needs a host `INIX_MACHBROKER`. QEMU-only features such as the `DXTRAP` plugin require an explicit plugin and QEMU installation.
A preinstalled `QEMU` or `INIX_DXTRAP` alone does not enable translation on ARM64.
The x86-64 launcher still requires `qemu-aarch64`.

Linux must provide 4 KiB or 16 KiB pages and a 64-byte `DC ZVA` block.
The processor must support the instructions in the selected Darwin program. Keeping pointer authentication with `DXRUN_PAC=1` also requires active keys.
These instructions cover the native Linux runtime. They do not change the architecture of container images or bundled host tools.

## Verify Swift waits

Use the Swift toolchain, LLVM and a Darwin Swift SDK from [consumer setup](consumer-ci.md).
Set `INIX_SWIFT_BIN`, `INIX_LLVM_BIN`, `INIX_SWIFT_SDKS_PATH`, `DXROOT` and `DXRUN`.
If the bundle lacks the SDK or Swift resources, supply `INIX_SDK_MACOSX` or `INIX_SWIFT_RESOURCES` respectively.
Run

```sh
python3 -I scripts/darwinuser/clock_parity.py
```

The test issues 16 consecutive `Task.sleep` requests, four `ContinuousClock.sleep` requests and four dispatch semaphore waits.
Linux brackets each 200 ms wait with `CLOCK_MONOTONIC_RAW` after Swift starts.
The test also checks Mach absolute and continuous time, Dispatch uptime and the Swift continuous clock.
On Linux x86-64, set `QEMU` to each test build in turn. Use `arm64_benchmark.py --qemu "$QEMU"` to confirm the actual counter rate.

## Clock behaviour

Darwin sees 24,000,000 ticks per second and `mach_timebase_info` returns 125/3 nanoseconds per tick.
At 24 MHz, the commpage permits direct counter reads.
At other rates, `dxrun` disables the two direct paths, serves the Mach time traps, and rewrites inline timer reads in the instruction sections it patches.
It scales absolute counters down to whole guest ticks and rounds relative waits up.
The patched segment cache distinguishes direct and scaled reads.
Code run with `DXRUN_NOPATCH` bypasses the instruction rewrite. Use a 24 MHz counter for that mode if the program reads the registers directly.
