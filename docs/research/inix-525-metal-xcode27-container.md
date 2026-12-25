# 4.INIX-525: Metal Wine route against Xcode 27 Metal, and in an unprivileged container

Closes gap G10 of `inix-059-architecture.md`. Evidence: `docs/research/artifacts/inix-525/`.

## Verdict

1. Windows Metal tools 6.2 (metal 32023.850, the only release available) compile every lab shader and the 56-case corpus under Wine 11.19 (27 positive cases compile and link, 6 negatives fail as required: 33 of 33 pass).
2. Xcode 27.0 (27A266a) pairs with Metal Toolchain 27A266a: `Apple metal version 32023.921 (metalfe-32023.921.6)`, `AIR-LLD 32023.921`. Windows 6.2 is 32023.850, so it is not the pairing; no Windows release for 27 was found (the download page needs an Apple sign-in and was not read). 6.2 matches Xcode 26.2.
3. No output is byte-equal to Xcode 27 (0 of 54 `.air` and `.metallib` in the wide set, 0 of 16 in the lab and corpus sample). Canonically equal: all macOS and all `-miphoneos-version-min=26.0` / `xros26` outputs. Not equal: every iOS 27 output, because Xcode 27's default for iOS 27 is Metal 4.1, AIR 2.9, `air64_v29`; Windows 6.2 rejects `-std=metal4.1` ("invalid value") and emits v28 / 4.0.
4. The Wine route runs in an unprivileged pod (not privileged, `hostUsers: false`, CapEff 0, no `/dev/kvm`). Under the default container seccomp profile `unshare(2)` is refused, so the per-run network namespace cannot be created; with `run.py --no-unshare` all 33 cases pass and the outputs are byte-equal to the host run (54 of 54 files).

## 1. Compile

`run.py` now takes `--cases` (`examples/metal-wine-corpus/cases.json`, the new `cases-labs.json`, and `cases-wide27.json`) and `--no-unshare`. Host run: verified cache `.data/.../toolchains/metal-wine-cache/f6f24c4b...`, no installer, IOWeight=10, per-run `unshare -U -n`.

`cases-labs.json`: `examples/macos-lab` and `examples/ios-ipados-lab` `Lab.metal`, `examples/metal-pipeline/Shaders.metal` (macOS and iOS), `examples/media-hw-probes/probes/metal/Probe.metal`: 5 of 5 compile and link. Corpus: 22 positive and 6 negative of 28 as in the table of 4.INIX-168.

## 2. Comparison with Xcode 27.0 on the Mac

Sources: (a) the coordinator's committed `docs/research/artifacts/inix-519/oracle-xcode27/appletools/wide/metal` (27 kernels, macosx and iphoneos; 108 files), compared by `scripts/metal-wine/compare525.py` (`compare-wide-xcode27.json`); (b) a new run of `scripts/metal-wine/oracle525.sh` through `xctest-oracle.yml` with `runner=xcode27` (run 40831463938; 40821610663 before it had no Metal Toolchain) for the lab, pipeline and corpus shaders (`compare-corpus-xcode27.json`; `hashes.json` has the SHA-256 of every Mac and Wine output; two runs on the Mac gave identical files).

| Set | Byte equal | Canonically equal (AIR) | Library header |
|---|---|---|---|
| wide kernels, macOS (`-mmacosx-version-min=26.0`) | 0 of 27 | 27 of 27 | 27 of 27 |
| wide kernels, iOS (`-miphoneos-version-min=27.0`) | 0 of 27 | 0 of 27 | 0 of 27 |
| lab, pipeline, corpus sample (8 shaders, macOS, iOS 26, visionOS 26) | 0 of 8 | 8 of 8 | 2 of 2 single-function (rest multi-function, not parsed) |

Differences for macOS, all known from 4.INIX-168: source path (`M:\x.metal`), compiler ident (850 against 921.6), the `SDK Version [27, 0]` flag, metadata order. Instructions, function metadata, triple and language version are equal. Xcode 27 on its macOS 26.5 host writes `macosx26.0.0` (the host OS) and `ios27.0.0`/`xros` for the SDK; the Wine cases pass the same target.

iOS 27 (the only real change): Xcode 27 writes `air64_v29`, `air.version` 2.9, `Metal 4.1`, and TBAA nodes with scalar type tags (`!"float"`), which the Windows front end does not produce. Windows 6.2 cannot be made to match: `-std=metal4.1` and `4.2` are refused. Xcode 26.0 and 27.0 outputs for the wide kernels also differ in bytes (0 of 54 equal) and are canonically equal only on macOS (27 of 54), so a 27-specific library is needed for iOS 27 targets.

Consequence: for macOS 26-or-lower deployment targets and iOS 26, the Windows route is semantically the same as Xcode 27's; for iOS 27 / Metal 4.1 the route (and 4.INIX-414's byte-equal writer, which targets Xcode 26.0) needs a newer Windows release or the Linux writer extended. Follow-up row: obtain Windows Metal Developer Tools for Xcode 27 (owner download only if Apple publishes it; the cache cannot be refreshed by an agent) and extend 4.INIX-414 to v29/4.1.

## 3. Unprivileged container

Pod `inix525-*` in `arc-runners`: the CI runner image (Ubuntu 24.04), `privileged: false`, `hostUsers: false` (user namespace; `uid_map` `0 1940520960 65536`), no volumes except the service account token, no KVM (`ls /dev/kvm`: absent), CapEff `0000000000000000`, user `runner` (uid 1001). Spec: `pod-spec.json`; logs: `rootless-unconfined.log`, `rootless-seccomp-default.log`.

| Seccomp profile | `unshare -U --map-user=UID -n` | Wine route |
|---|---|---|
| Unconfined (the runner's own setting) | works | passes after installing `libc6-i386` (the image lacks the 32-bit loader Wine 11.19 needs; `sudo apt-get` in the pod) |
| RuntimeDefault | "Operation not permitted" (`unshare -U` alone too; `bwrap --unshare-user` too) | passes with `--no-unshare`: 33 of 33, outputs byte-equal to the host run |

Result: no privileged mode and no KVM are needed. The flags that are needed: either the seccomp profile must allow `unshare(2)` (the CI runner has Unconfined) or the offline guarantee comes from the pod (no network policy was checked) with `--no-unshare`. Not run: a real `docker build` step; the CI pod is the container form of that, because no Docker daemon is available on this host.

## 4. Gaps

- The Windows tools for Xcode 27 are not available; cadence of Apple's releases is unverified (the page needs sign-in).
- Mesh, mac Catalyst, watchOS and Metal 4.1 features untested. Multi-function library headers are not parsed by `metal.parse`.
- `libc6-i386` must be added to the runner image for the Wine route in CI (follow-up).
- Nothing was loaded on a Metal device here.
