# Offline rebuild proof (2.INIX-012)

Result: `docs/research/inix-012-offline-rebuild.md`. Manifest: `docs/research/artifacts/inix-012-inputs.json`.

1. `acquire.sh [S]`: the only step that uses the network. Resolves SwiftPM checkouts (swift-syntax 604.0.0, swift-argument-parser 1.5.0) and the Go module cache into `S/deps`.
2. `run.sh LABEL [CELLS]`: runs `cells.sh` inside `unshare --net --map-root-user` (no sudo), with `strace -f -e trace=execve,%network`, under a memory-limited scope. `MAP=1` adds prefix-map and deterministic flags; `CANON=1` also bind-mounts the run directory at one fixed path. `preflight.py` proves the namespace has no route.
3. `scan_strace.py RUN`: classifies every `execve` (manifest, harness, host) and every network syscall.
4. `compare.py RUN_A RUN_B`: byte comparison with per-region attribution of differing bytes (Mach-O load commands and sections, ELF sections).
5. `inputs.py generate|verify`: input manifest with sha256 (file) or tree hash (the `scripts/sdk` format).
6. `make_evidence.py`: evidence-v1 record and reproducibility artefact; run from committed HEAD.

The `swb-sample-ios-debug` cell runs the patched SwiftPM `swift-build` driver at `$D/toolchains/swift-build-patched/swift-build` (override with `SWIFT_BUILD_BIN`); rebuild it with `scripts/swiftbuild/build_driver.sh` (2.INIX-385). Re-acquired dependencies live in `$D/toolchains/offline-rebuild` (`acquire.sh` with that directory as `S`).

Self-tests (run in CI): `compare.py --self-test`, `scan_strace.py --self-test`, `inputs.py --self-test`.

2.INIX-113 additions: `host-tools.txt` + `hosttools.py` (allow-listed, sha256-pinned host `PATH`; `dsymutil` from the LLVM manifest entry), `cmake-nocuda.sh` (stops CMake probing the host CUDA toolkit), `scan_strace.py` now reports `host-pinned` execs and `host_reads` (traced `openat`). Result: `docs/research/inix-113-host-tools.md`. Self-test: `hosttools.py --self-test`.

2.INIX-212 additions: the Go 1.26.5 archive is a manifest input (`go-toolchain-archive`, `go-toolchain-tree`); `cells.sh` links its `go` into the host `PATH` directory and `go` left `host-tools.txt`. `scan_strace.py` reports `host_libraries_by_manifest_tool`. Result: `docs/research/inix-212-input-manifest.md`.

2.INIX-211 additions: `image.py` builds a root file system tarball (no Docker, no root) from the files a traced run opened or executed, plus the allow-listed tools with their libraries, the Python standard library and the gcc 16 tree; it writes an index with the sha256 of every file and checks that the `host_reads` of a sandbox run are all image contents (`verify`) and lists host paths the image lacks (`missing`). `run.sh` with `IMG=DIR` (the extracted tarball) runs `cells.sh` and `strace` inside bubblewrap on that root file system, network disabled, downloads read-only, and with `-p IOWeight=10` on the scope. Result: `docs/research/inix-211-rootless-offline.md`. Self-test: `image.py --self-test`.
