# INIX-113: host-only tools out of the offline build

Task: 2.INIX-113 in `TASKS.md`. Run date: 2026-10-18, same x86-64 Linux host as 2.INIX-012. Evidence: `docs/research/artifacts/inix-113-host-tools.json`. Harness changes: `scripts/offline-rebuild/` (`hosttools.py`, `host-tools.txt`, `cmake-nocuda.sh`, `cells.sh`, `run.sh`, `scan_strace.py`).

## 1. Result

Verdict: **partial**. The host executable set of the offline build is now closed and pinned, and the remaining host reads are traced. The final proof still runs in a user namespace, not in a rootless sandbox built from an image (section 5).

- Every cell now runs with `PATH` set to the Swift toolchain plus one private directory, `hostbin`, built by `hosttools.py` from the allow-list `scripts/offline-rebuild/host-tools.txt` (84 tools, including the manifest `dsymutil`). Each entry records its resolved path and the sha256 of the real file in `host-tools.json` beside the run. A name that is not listed does not exist, so a cell that reaches for it fails closed.
- The 40 cells (38 positive including the OSXCross compile cells, 2 negative controls) were run twice from empty directories with the pass `canonical` flags (`MAP=1 CANON=1`). All 130 compared products are bit-identical (`compare.py`: `identical: 130`).
- Zero non-loopback network calls in the positive cells; the two negative controls fail with `ENETUNREACH` as before (run A: 15 attempts, all in `neg-*`).
- `scan_strace.py` finds no executable outside the manifest, the run, the harness list or the pinned list: `flagged_host_executables` is `{}` in both runs.

## 2. What was removed or pinned

| Item from 2.INIX-012 | Action | Evidence |
|---|---|---|
| `git` | Pinned (SwiftPM needs it). Version and sha256 recorded. | `pinned_host_tools.git` |
| `/usr/bin/ld.gold` | Removed: SwiftPM cells pass `-Xbuild-tools-swiftc -use-ld=lld -Xmanifest -use-ld=lld` (and `-Xswiftc -use-ld=lld` for host ELF products). `ld.gold` is not on `PATH`. | 0 `ld.gold` execs |
| cmake, make, gcc, g++, pkg-config, python, xml2-config, ar, ranlib, nm, objdump, as, ld | Pinned for the OSXCross build (a legitimate build-time need), each with sha256. | `pinned_host_tools` |
| cgo, host `gcc` for the Go CLI | Removed: `CGO_ENABLED=0`. The Go compile, assemble and link steps stay pinned (`go` is a host executable; see gaps). | go-cli rc 0 |
| `nvcc`, `nvidia-modprobe` (CMake CUDA probes) | Removed: LLVM's `clang/CMakeLists.txt` calls `find_package(CUDA)`, which finds `/opt/cuda` on its own. `cmake-nocuda.sh` fronts the pinned cmake for configure runs and passes `-DCMAKE_DISABLE_FIND_PACKAGE_CUDA=ON`. `CMAKE_CUDA_COMPILER=NOTFOUND` alone was not enough (tried, run T3). | 0 nvcc execs |
| Host `dsymutil`, symlinked into the OSXCross target | Replaced: `hostbin/dsymutil` is the LLVM 23.1.3 `dsymutil` from the input manifest. | `pinned_host_tools.dsymutil`, `source: manifest` |
| gunzip, patch, tar, gawk and other scripts' tools | Pinned in the same list (the first run failed with `Required dependency 'gunzip' is not installed`, which shows the closed set works). | `host-tools.txt` |

A reproducibility defect surfaced while closing the set. With `MAP=1` the fixed Swift resource directory is rebuilt per run, and the mtimes of its `module.modulemap` and symlinks entered the clang module cache; `swift.o` of every direct cell then differed between two builds (`__swift_modhash`, `__debug_info`, 8 files). `cells.sh` now pins those mtimes to `SOURCE_DATE_EPOCH`. Before: 122 of 130 identical (run F). After: 130 of 130 (run J). The cause was found by elimination (a build with the host `PATH` still differed; pinning the mtimes fixed it); why the 2.INIX-012 `canonical` pass did not show it was not investigated.

## 3. Trace of file opens

`run.sh` now traces `execve,openat,%network`. `scan_strace.py` reports `host_reads`: every successful `openat` of an absolute path outside the run, downloads, data and home trees and outside `/proc`, `/sys`, `/dev` and `/run`, bucketed as headers, libraries, config, tools_and_data and other. Headers and libraries carry a sha256 of the file as it was on the host. Run A distinct paths: 646 headers, 154 libraries (glibc, libstdc++, gcc `crt*.o`, `libLLVM`), 14 config, 2933 tools and data, 150 other. They come from the pinned host tools (gcc, cmake, git, Go, python) and from the Ubuntu-built Swift and LLVM tools running on glibc 2.44. Reading them is not yet a failure; the list is the input to the container image (section 5).

Apple and remote probes: `/usr/bin/xcrun` is still probed 18 times by SwiftPM and fails with `ENOENT`. No `ssh`, `curl`, `docker` or similar ran.

## 4. Self-test

`hosttools.py --self-test` (cell `offline-rebuild-hosttools-selftest` in `scripts/runner/manifest.json`) checks list parsing, the manifest override, missing-name reporting and the sha256 verify. `scan_strace.py --self-test` now also checks the `openat` buckets.

## 5. Gaps

- Not run in an image-based sandbox. Image builds do not use Docker; the rerun belongs in a rootless, daemonless sandbox (bubblewrap or rootless podman, image built without Docker), which is INIX-211. The namespace proof stands. The list in `host-reads` is what the image must carry.
- The pinned host tools are pinned by hash on this host (Arch, glibc 2.44, gcc 16.1.1), not rebuilt from sources. A hash mismatch is detected (`hosttools.py verify`) but a different host has different hashes. Removing them means shipping the same tools in the image.
- `go` (and its tool directory) is still a host executable. The CI archive checksum is declared, not fetched into the manifest.
- Run B lost its two negative controls to the 7200 s cell timeout under load 220 (all 38 positive cells finished, 130 products compared). The controls ran in run A.
- The Ubuntu 24.04 Swift and LLVM binaries still run against host glibc and libstdc++.
