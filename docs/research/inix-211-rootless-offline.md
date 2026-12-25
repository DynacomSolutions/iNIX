# INIX-211: offline rebuild in a rootless sandbox on an image built without Docker

Task: 2.INIX-211 in `TASKS.md`. Run date: 2026-10-21, same x86-64 Linux host as 2.INIX-113 (kernel 7.1.5, Arch, glibc 2.44, gcc 16.1.1). Evidence: `docs/research/artifacts/inix-211-rootless-offline.json`. Harness: `scripts/offline-rebuild/image.py`, `run.sh` (`IMG=DIR`), `scan_strace.py`.

## 1. Result

Verdict: **done, with one disclosed substitution** (section 4).

- **Image.** `image.py build` writes a root file system tar (10368 files, 110 symlinks, 691 MB, sha256 `aede4821d65385b66b47e1d5c3e5acc9dac38ac20fe56701f73b61f67080b6a2`) and an index with the sha256 of every file. No Docker, no root, no daemon. Content: every host file the 2.INIX-113 trace opened or executed, the 82 allow-listed host tools of `host-tools.txt` with their `ldd` libraries (glibc, libstdc++, libgcc, crt files; git, cmake, make, gcc, python), the gcc 16 tree, the cmake modules, the git templates, the Python 3.14 standard library, 656 files under `/usr/include`, and `strace`. `/etc/passwd` and `/etc/group` are synthetic; no host account data, `ld.so.cache` or `resolv.conf`. All 82 allow-listed tools are in the image with the sha256 pinned in `host-tools.json` (`dsymutil` and `go` come from the input manifest).
- **Sandbox.** `IMG=DIR run.sh` runs `cells.sh` under `strace` inside `unshare --net` and then `bwrap --unshare-user`: the extracted image is the only root file system (read-only), `/tmp` and `$HOME` are tmpfs, the downloads are read-only, the run directory is read-write, the network namespace has only `lo` (`preflight.json`: `isolated: true`, `ENETUNREACH` for v4 and v6). Only the launchers (`systemd-run`, `timeout`, `nice`, `unshare`, `ip`, `bwrap`) are host programs. The scope carries `MemoryHigh=8G MemoryMax=12G MemorySwapMax=512M IOWeight=10`.
- **Subset check.** `image.py verify` on the `host_reads` list of each run: 0 host reads outside the image in all four runs (KA, KB, KC, KD). Run KA reads 657 headers and 151 libraries (distinct paths), all present with equal sha256.
- **Bit identity.** Runs KA and KB (all 40 cells, `MAP=1 CANON=1`, from empty directories): `compare.py` reports `identical: 125`. The five `swb-sample-ios-debug` products are identical between two further runs (KC, KD). Total 130 of 130 products bit-identical. Negative controls fail as before (`neg-no-checkouts` rc 1, `neg-fetch` rc 128). Zero non-loopback network calls; no flagged host executables in KA and KB.

## 2. Unprivileged user namespaces

They exist and work without root on this host: `kernel.unprivileged_userns_clone = 1`, `user.max_user_namespaces = 1029361`, no AppArmor restriction file. `unshare -Urn` gives uid 0 with only a down `lo`; `bwrap --unshare-user` (bubblewrap 0.11.2) works. `podman` is not installed, so the rootless-podman route was not tried; bubblewrap with a tar root file system covers the task.

## 3. How it was run

```
image.py build --strace <2.INIX-113 run strace.log> --exe <each host tool> --exe /usr/bin/strace --tree /usr/share/cmake --tree /usr/share/git-core/templates --tree /usr/lib/python3.14 --tree /usr/lib/gcc/x86_64-pc-linux-gnu/16 --out image.tar --index index.json
tar -xf image.tar -C image
S=<scratch> IMG=<image dir> MAP=1 CANON=1 bash scripts/offline-rebuild/run.sh KA all    # and KB
scan_strace.py <run> --out scan.json ; image.py verify --index index.json --scan scan.json
compare.py KA KB
```

Every heavy step ran in its own `systemd-run --user --scope` with `IOWeight=10`; the image was built once. Fixes found on the way:

- `scan_strace.py` and `image.py` paired a split `openat` (`<unfinished ...>`) with the wrong resumed line when the interrupted call used a relative path or failed, so 182 failed probes (for example `/usr/include/stdbool.h`) showed as reads. Fixed in both and covered by their self-tests. Before the fix the same logs reported 182 reads outside the image; after it, 0 (the earlier 2.INIX-113 counts of 646 headers and 154 libraries come from the unfixed parser and include some failed probes).
- `verify` accepts a directory read when a file below it is in the image, and exempts the bind-mounted checkout and the tmpfs home.

## 4. Gaps

- Superseded by 2.INIX-385: the cell was rerun with the pinned, reproducibly rebuilt driver (`docs/research/inix-385-swift-build-driver.md`). Original gap: the patched `swift-build-0002` binary of 3.INIX-077 no longer exists on this host, so the `swb-sample-ios-debug` cell (rc 127 in KA and KB) was rerun separately (KC, KD) with a `swift-build` rebuilt from the same patched `swift-package-manager` and `swift-build` trees (`swift build -c release --product swift-build`). That binary is not pinned in the input manifest; `scan_strace.py` lists it as `host-other` in KC and KD. The five products are identical between KC and KD, but not compared against the old binary's output.
- The 130 products were not compared against the 2.INIX-113 host run (its product trees were removed).
- The image holds the files of the trace plus the allow-listed tools; it is a snapshot of this host, not rebuilt from sources. A different host builds a different image (the index records every sha256).
- The Swift and LLVM Ubuntu binaries still run against the image's glibc 2.44 and libstdc++, as before.
- `podman` was not tried (not installed).
