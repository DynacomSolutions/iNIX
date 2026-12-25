# INIX-212: Go toolchain and host-linked runtime in the input manifest

Task: 2.INIX-212 in `TASKS.md`. Run date: 2026-10-19, same x86-64 Linux host as 2.INIX-113 (Arch, glibc 2.44, gcc 16.1.1). Evidence: `docs/research/artifacts/inix-212-toolchain-libs.json`; manifest `docs/research/artifacts/inix-012-inputs.json`. Harness: `scripts/offline-rebuild/` (`inputs.py`, `cells.sh`, `host-tools.txt`, `scan_strace.py`).

## 1. Result

- The Go archive `go1.26.5.linux-amd64.tar.gz` is fetched and pinned in the manifest: `go-toolchain-archive` (file sha256 `5c2c3b16...c053`, equal to `GO_SHA256` in `.github/workflows/ci.yml`) and `go-toolchain-tree` (tree hash of the extracted `go/` directory, 15026 files). The old `declared` entry `go-toolchain-ci` is gone.
- `cells.sh` links `go` from the archive into the private host `PATH` directory (as it does for `dsymutil`) and sets `GOROOT` and `GOTOOLCHAIN=local`. `go` is removed from `host-tools.txt`, so the host `go` is no longer reachable. The go-cli cell ran with the archive: `compile`, `asm` and `link` all executed from the archive tree (traced), and the binary is bit-identical across two builds.
- Cells run (twice, empty directories, `MAP=1 CANON=1`): `go-cli`, `mac-arm64` (c, objc, swift), `spm-sample-mac-release`, `plugin-host`. All rc 0, 16 of 16 products identical, 0 non-loopback network calls, `flagged_host_executables` empty.
- Regenerating the manifest also refreshed the sha256 of `patch-0005` to `patch-0008`, whose files changed in the repository after 2.INIX-012 wrote the manifest.

## 2. Host libraries really loaded

`scan_strace.py` now reports `host_libraries_by_manifest_tool`: libraries and crt files opened from the host by processes whose executable is a manifest binary. Both runs give the same lists.

| Manifest tool | Host files opened | Notes |
|---|---|---|
| Go 1.26.5 | none | static binaries with `CGO_ENABLED=0` |
| LLVM 23.1.3 (`clang`, `ld64.lld`, `dsymutil`) | 5: `libc.so.6`, `libm.so.6`, `libgcc_s.so.1`, `libstdc++.so.6`, `libz.so.1` | |
| Swift 6.4.1 (`swiftc`, `swift-frontend`, `swift-build`, `swift-package`, lld) | 51 files | the five above plus `ld-linux-x86-64.so.2`, `libmvec`, `libresolv`, `libnss_systemd`, `libtinfo`, `libuuid`, `libxml2.so.2`, `liblzma`, `libzstd`, `libicuuc`/`libicudata` 78, `libsqlite3`, `libcurl` with `libssl`, `libcrypto`, `libnghttp2`, `libnghttp3`, `libngtcp2`, `libssh2`, `libidn2`, `libpsl`, `libunistring`, `libbrotli*`, `libgssapi_krb5`, `libkrb5`, `libk5crypto`, `libkrb5support`, `libcom_err`, `libkeyutils`; link inputs `Scrt1.o`, `crti.o`, `crtn.o`, `crtbeginS.o`, `crtendS.o`, `libgcc.a`, `libgcc_s.so`, `libc.so`, `libm.so`, `libc_nonshared.a`, `libdl.a`, `libpthread.a`, `libutil.a` (Linux host links by `swiftc`, for the macro plugin and SwiftPM manifests) |
| Swift SDK bundle tools | `libncursesw.so.6`, `libreadline.so.8` plus libc | |

Each file carries its sha256 in the evidence. The versions differ from the Ubuntu 24.04 originals (for example ICU 78 here), so the list is for the image of 2.INIX-211 to ship, not proof that the Ubuntu binaries are happy with other versions.

## 3. Gaps

- The xtool, OSXCross and SwiftBuild-backend cells were added by 2.INIX-322, see section 4.
- The pinned host tools (git, cmake, gcc and others) remain host executables; shipping them is 2.INIX-211.
- No rootless image run: INIX-211.

## 4. Addendum 2.INIX-322: xtool, OSXCross and SwiftBuild-backend cells

Cells `xtool-ios`, `osxcross-build` (with `osxcross-cc` for aarch64 and x86_64, C and Objective-C) and `swb-sample-ios-debug` ran twice from empty directories with `MAP=1 CANON=1` (`scripts/offline-rebuild/run.sh`, same host as above). All cells rc 0, 0 non-loopback network calls, `flagged_host_executables` empty, `~/.swiftpm` untouched. The evidence file `docs/research/artifacts/inix-212-toolchain-libs.json` now holds the union of both tasks.

| Manifest tool | Host files opened | Change |
|---|---|---|
| LLVM 23.1.3 | 5 | none new |
| Swift SDK bundle tools | 3 | none new |
| Swift 6.4.1 | 251 | 200 new, all libstdc++ headers under `/usr/include/c++/16`; the 51 libraries and link inputs are unchanged |
| patched swift-build | 33 | new class: libc, libcurl chain, ICU 78, krb5 and friends |
| xtool 1.22.2 | 8 | new class: `libc`, `libm`, `libgcc_s`, `libstdc++`, `libz`, `libgmp`, `libresolv`, `libcom_err` |

Notes:

- The OSXCross build runs host `gcc`, `cmake` and `make` (pinned host tools, 2.INIX-113); the manifest tool whose own binaries open host libraries there is Swift or LLVM, not OSXCross, because its products are built from source and counted as run-built.
- The libstdc++ headers are reached through the gcc include path, so `scan_strace.py` buckets them as libraries. They count as host input for the image of 2.INIX-211 all the same.
- The two runs agree on every list except 8 libstdc++ header files under Swift (for example `list`, `sstream`, `stack`), which only one run opened; the evidence keeps the union.
- Four directories were opened and are recorded under `directories_opened_not_listed`, not hashed.
- Swift Build still runs with the patched binary from 2.INIX-077; no rootless image run (INIX-211).
