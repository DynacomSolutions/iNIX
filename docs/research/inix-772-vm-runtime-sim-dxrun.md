# 10.INIX-772: vm-runtime-sim-run under dxrun on Linux

The runner cell `vm-runtime-sim-run` (`scripts/vm-runtime-sim/run.py`, 4.INIX-245) of `.github/workflows/runtime-sim.yml` runs the
Linux-built sanitizer, coverage and back-deployment binaries of `examples/vm-runtime-sim-fixtures` on the Mac's simulators. It runs
an Xcode 26 build of the same sources beside each one and compares the two. The Mac lane has no Linux twin. This row adds one for
the iOS simulator and records what is still open.

## Result

`python3 -I scripts/darwinuser/vmrtsim772.py run OUT.json ios --llvm DIR` runs the five fixtures of `iossim-arm64` through
`scripts/darwinuser/simrun.sh` (the way `simctl spawn` starts a program) with the iOS 27.0 (24A434) runtime of the public Cirrus Xcode 27
image. It compares the result with the Mac record of run 39728130146
(`docs/research/artifacts/inix-245/run-39728130146.json`: macOS 26.0, Xcode 26.0, iOS 26.0 runtime).

| Section | Compared | Verdict |
|---|---|---|
| asan | error class, access, region, summary function, exit code, frames outside dyld | EQ: `heap-buffer-overflow`, `WRITE of size 1`, `1 bytes after 8-byte region`, `main`, exit 134 |
| ubsan | report location, message, the program goes on, exit code | EQ: `ubsan.c:6:7`, signed integer overflow, `-2147483648`, exit 0 |
| cov-c | exit, output, raw profile header, `llvm-cov export` totals and files | EQ: `few`, version 10, 224 bytes, regions 4 of 3 |
| cov-swift | the same | EQ: `1 24`, version 10, 640 bytes, 7 of 7 lines, 5 of 5 functions |
| backdeploy | exit, output, libraries, compatibility symbols, `LC_BUILD_VERSION` | EQ: `1 24`, exit 0, 11 libraries, platform 7, minos 14.0 |

Record: `docs/research/artifacts/inix-772/dxrun-iossim-arm64.json`. Cells (`scripts/runner/manifest.json`):
`darwinuser-vmrtsim772-selftest` (offline, with negative cases for each section), `darwinuser-vmrtsim772-compare` (offline: the committed
dxrun record against the Mac record) and `darwinuser-vmrtsim772-run` (toolchain: the live run).

## dxrun change

AddressSanitizer on a simulator aborted under dxrun with "Shadow memory range interleaves with an existing memory mapping". The runtime
looks for a hole of 16 TB for its shadow with `mach_vm_region_recurse` on its own task (compiler-rt `FindAvailableMemoryRange`). dxrun
answered `KERN_INVALID_ADDRESS`, so the runtime saw an empty address space and put the shadow on top of the simulator's shared cache, which
`dyld_sim` maps at 0x1c0058000. A macOS program never showed it, because it has no shared cache. dxrun now answers the call for this task
from `/proc/self/maps` (qemu-user shows the guest's own mappings): the first mapping that ends above the address, with its protection and
share mode, in the 19-word and 12-word forms. The call on another task and `mach_vm_region` keep the old answer.
`scripts/darwinuser/dxrun/bsd.c` has the reader (`dx_vm_region_next`), `mach.c` the reply.
The run before the change aborted with exit 134 and the shadow message. After it, ASan reports the overflow.
The reply takes counts of 12 to 15 words as the short form and 16 or more as the full form cut at the count. It reports depth 0 and reads
up to 16 MiB of maps, and it drops a last line cut by the buffer. The macOS ASan lane (`vmrt679.py run`) ran again with the changed dxrun:
11 of 11 sections EQ or METAL-ELSEWHERE, as before. ASan under dxrun also prints `WARN: Invalid dyld module map detected` (dxrun gives no dyld
image info for the shared cache). The Mac does not print it, and the compare does not check it.

## Not covered

- **tvOS, watchOS and visionOS simulators.** The harness takes `tvos`, `watchos` and `xros` and the Mac record has their results. The
  runtimes are not in the CI inputs (only iOS is), so no live run exists yet. The back-deployment load commands of all four arm64 variants
  already equal the Mac's lines (`vmrtsim772.py static`, part of the selftest). Follow-up row 10.INIX-918 adds the runtimes and the CI job
  (`inix-918-vmrtsim-tv-watch-vision.md`).
- **macOS x86_64 under Rosetta.** 10.INIX-677 does not cover it. dxrun runs arm64 code only and has no x86_64 translation
  (`inix-677-gatekeeper-live.md`, `inix-693-gatekeeper-remainder.md` section 6, `inix-726-gatekeeper-attach-launch-rosetta.md` section 5).
  The x86_64 fixtures of `macos-x86_64` need Apple's translator. This is a gap, not a pass. It needs an owner decision at 10.INIX-682.
- **iOS simulator x86_64.** The Mac's dyld refuses both builds ("not a compatible arch", exit 134), so the Mac record holds no result to
  match. dxrun cannot run x86_64 code either. Nothing is lost, and the record shows it as GAP.
- **Xcode builds.** run.py built each source again with Xcode 26. No Xcode runs on Linux, so the Mac record of that build is the control.
  Sections where the Mac's own two builds differ (library lists on tvOS, watchOS and visionOS) stay a Mac fact.
- **Runtime version.** The Mac record used the 26.0 runtime, dxrun uses 27.0. Only values the runtime cannot change are compared.

## RETAINED

10.INIX-918 retired `vm-runtime-sim-run` from `.github/workflows/runtime-sim.yml` and `RETAINED["runtime-sim.yml"]` in `scripts/ci/no_mac_runners.py`: all four arm64 simulator variants run on Linux (`darwinuser-vmrtsim772-run` and `darwinuser-vmrtsim918-run`), and the x86_64 variants were dropped (10.INIX-919, 10.INIX-942). `runtime-sim.yml` stays in `RETAINED` only for its other Mac-only lanes.
