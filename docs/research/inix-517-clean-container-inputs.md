# 10.INIX-517: public-input recipes for every toolchain group in a clean `docker build` (gap G2)

`Dockerfile.toolchains` builds and runs each toolchain group (ios, tvos, macos, watchos, visionos, shared) from public, pinned inputs. It needs no KVM, no `--privileged`, no Docker socket and no registry cache. Network is used only by the input stages; the cells of each group run in `RUN --network=none`. Build a group with:

```sh
docker buildx build --platform linux/amd64 -f Dockerfile.toolchains --target tvos --output type=local,dest=out/tvos .
```

The export holds `results.json` (the runner's result file, checked by `run.py check`). The build fails if a cell fails or is skipped (`--strict`).

## Inputs

| Input | Source | Pin |
|---|---|---|
| Xcode 27 SDKs, `version.plist`, `inspect.json` | public Cirrus tart image on ghcr.io, read lazily by `scripts/sdk/lazy_xcode.py` (no Apple login, no disk reassembly) | image digest in `scripts/sdk/xcode_images.py` |
| LLVM 23.1.3, Swift 6.4.1, rcodesign 0.29.0, xorriso 1.5.8, lzfse 1.0, OpenAppleMacrosServer 1.3.0, ncurses and tinfo debs | upstream releases | sha256 in `scripts/ci/xcode-inputs.sh` |
| patched `ld64.lld` (watchos, shared) | LLVM commit `0d261d1ca552` plus the in-repo patches | `scripts/ci/lld-inputs.sh` |
| native `actool` stand-in (ios) | in-repo `scripts/swiftbuild/standins/actool.py` (`scripts/assets/watchcar.py`, no `viraptor/actool` stage) | repository tree |
| Wine 11.19 (ios) | Kron4ek Wine-Builds release asset | sha256 `40068b38...ef3e` |
| Metal Developer Tools 6.2 for Windows unpack (ios) | **refused, see below** | installer sha256 `f6f24c4b1fecd69f9495d302837b0edc55b2c4a209ba072e53dd9b5d00c6327e` |

The recipes in `scripts/ci/*-inputs.sh` are reused unchanged (their content hash is the CI registry cache key, so editing them would force the 2.5 hour `xcode-inputs` rebuild in CI). `scripts/docker/toolchain-inputs.sh` only does what `xcode-inputs.sh pull` does after unpacking, without the registry.

## Metal (10.INIX-543: the refusal is gone)

`ios-lab-run` used to need Apple's `Metal_Developer_Tools6.2Windows.exe` (Apple sign-in, licence forbids redistribution, sha256 f6f24c4b...c6327e), so the first version of this target refused it. Since 4.INIX-534 `scripts/appletools/msl.py` writes the `.metallib` natively on Linux with no Apple installer and no Wine, and `scripts/ios-lab/run.py` uses it by default. The Wine route runs only when the owner supplies a Metal cache (`--metal-cache` or `INIX_METAL_CACHE`; in this Dockerfile `--build-context metal-cache=DIR`). The `ios` target therefore runs all five cells (`ios-lab-run`, `inix-build-ios`, `x1-objects-run`, `x1-addpt-compare`, `ios-ext-run`) from public inputs. Cluster CI still has the owner cache in its env and so still takes the Wine route.

Extra stages for the new ios cells: `x1` (`scripts/ci/x1-inputs.sh`, pinned LLVM commit plus `x1.patch`, built with `taskset -c 0-2` to stay inside the 6 GiB shared builder) and `go` (go1.26.5, sha256 as in ci.yml, `go mod download` verified by go.sum, then `GOPROXY=off`).

Pip packages: `scripts/ci/pip-fsapfs.txt` and `pip-build.txt` pin libfsapfs-python, cmake, ninja and lit by version and every release-file sha256 (`--require-hashes`); the pip zipapp is pinned by URL and sha256. These files are in the cache keys of xcode-inputs, lld-inputs and x1-inputs, so this changed all three (one-off rebuild).

## Proof (builder `inix-probes-20261016`, remote BuildKit pod, no privileged mode, no socket)

One clean `docker buildx build` per target, cells under `RUN --network=none`, all exit 0:

| Target | Cells that passed |
|---|---|
| ios | `ios-lab-run`, `inix-build-ios`, `x1-objects-run`, `x1-addpt-compare`, `ios-ext-run` (10.INIX-543, native Metal; the log line is `metal: no owner cache, native route (msl.py), no Apple installer and no Wine`) |
| tvos | `tvos-lab-run`, `tvos-run` |
| macos | `probes-run_probes` |
| visionos | `visionos-lab-run` |
| watchos | `watchos-lab-run` (build exported `results.json`, checked 10.INIX-543) |
| shared | `lld-arm64e-run`, `lld-arm64e-lit` |

The `xcode` stage took about 7 h on the shared 6 GiB builder pod with `INIX_LAZY_LAYERS=2` (the default 6 was OOM-killed); the `lld` stage about 3.7 h. Both are cached for later targets. A builder with more memory can drop the override and take about 2.5 h.

## Not proven or open

- `ios-lab-run` (Metal) and the Wine path were not run in a container: the Metal cache is owner-supplied (refused above). The `libc6-i386` and `INIX_METAL_NO_UNSHARE` additions below were added after the ios proof run and are checked only by `standin_selftest.py`.
- `libfsapfs-python`, `cmake`, `ninja` and `lit` are installed from PyPI without version or hash pins by the existing recipes (not edited, to keep the CI cache key); apt packages in the base stage are pinned only by the base image digest.
- `viraptor/actool` (which has no upstream licence file) was removed from `Dockerfile.toolchains`; the `ios` target compiles asset catalogues natively with `scripts/swiftbuild/standins/actool.py` (`watchcar.py`).

## Wine in a default container (from 4.INIX-525, #537)

Wine 11.19 needs `libc6-i386` (the `ios` target installs it; without it `wineboot` fails on `/lib/ld-linux.so.2`). The default seccomp profile of Docker and containerd refuses `unshare -U`, so the `ios` target sets `INIX_METAL_NO_UNSHARE=1`: `scripts/metal-wine/toolchain.py` and `run_tools.py` then skip the per-run namespace (the same idea as `run.py --no-unshare` in #537). The cell step is `RUN --network=none`, so the container is offline instead. The installer's licence ban on redistribution means this path is still only exercised when the owner supplies the Metal cache.
