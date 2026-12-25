# INIX-653: relocatable RUNPATH for the pinned swbuild, SWBBuildServiceBundle and swift-build

Task: INIX-653 (follows INIX-608). Date 2026-11-03. Also INIX-654 (stray `{tmp}/` files), section 6.

## 1. Gaps first

- **On CI pods since INIX-658.** The relocatable copies were first only on this host in `toolchains/swift-build-relocatable`. INIX-658 (section 7) put them in `ITEMS` and the lock and published them to the cluster registry; `toolchains-inputs.sh env` then points `INIX_SWBUILD` at them.
- **SHA256SUMS is not edited.** The owner keeps `toolchains/swift-build-patched/SHA256SUMS` (read-only). The new hashes are in section 4 and in the PR body. The new folder has no SHA256SUMS of its own yet.
- The rewrite was done with `scripts/swiftbuild/relocate_runpath.py`, not with patchelf: patchelf is not installed on this host, and fetching its release binary was refused by this session's permission check. The script does what `patchelf --set-rpath` does for a shorter value (section 2), and the three copies differ from the originals in exactly the 145 bytes of the old RUNPATH string.
- Only `swbuild build` of one app (the e2e_sign iOS device cell) was run with the old path absent (`ResApp`, 12 sealed files, 7 tamper negatives rejected). `swift-build` was only started (`--version`), and `SWBBuildServiceBundle` only through `swbuild`.

## 2. Change

- `scripts/swiftbuild/relocate_runpath.py make --src toolchains/swift-build-patched --swift-lib downloads/swift-6.4.1/.../usr/lib/swift/linux --out toolchains/swift-build-relocatable` writes a new folder and never touches `--src`:
  - copies of `swbuild`, `SWBBuildServiceBundle` and `swift-build` whose RUNPATH is `$ORIGIN/lib:$ORIGIN` (was `<data-dir>/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/lib/swift/linux:$ORIGIN`). The new string overwrites the old one in `.dynstr` and the rest is zero-filled, so no section moves. A longer value, or an old string whose bytes another dynamic string or a `.dynsym` name shares, is refused.
  - `lib/`: the 18 Swift 6.4.1 runtime libraries the three load, as the transitive `DT_NEEDED` closure inside the runtime folder (their own RUNPATH is `$ORIGIN`). `libncurses*` and `libtinfo*` are left out: `libncursesw.so.6` comes from the system, and a `libtinfo` beside the runtime replaces the system one and breaks the system `libncursesw` (`_nc_safe_fopen`), the reason #622 filtered them. RUNPATH is not inherited, so the system `libncursesw` still finds the system `libtinfo`.
  - copies of the `SwiftBuild_*` and `SwiftPM_*` resource folders (3.8 MB), which Swift Build looks for beside the executable.
  - The copy must not sit inside `swift-build-patched`: Swift Build 6.4.1 looks for `SWBBuildServiceBundle` first at `Bundle(for: SWBBuildServiceConnection.self).bundleURL.deletingLastPathComponent()` (`Sources/SwiftBuild/SWBBuildServiceConnection.swift`), which on Linux is the parent of the executable's folder. A first try at `swift-build-patched/relocatable/` started the original service (`/opt/swb/SWBBuildServiceBundle: error while loading shared libraries: libswiftCore.so`). `make` now refuses an `--out` whose parent holds an `SWBBuildServiceBundle`, and the folder is the sibling `toolchains/swift-build-relocatable`.
  - `check DIR` fails when any ELF file in DIR or DIR/lib has a RUNPATH entry not starting with `$ORIGIN`; `runpath FILE` prints it; `--self-test` (runner cell `swiftbuild-relocate-runpath-selftest`) checks the rewrite on synthetic ELF files, the refusals, the closure without system libraries and that the source is unchanged.
- `scripts/swiftbuild/prove_relocatable.sh OUT`: the proof run of section 3.
- `scripts/ci/toolchains-inputs.sh env` exports `INIX_SWBUILD` for `swift-build-relocatable/swbuild` when that folder has been pulled, else as before.

## 3. Proof with the old host path absent

`prove_relocatable.sh` runs inside bubblewrap: the data folder `.data/DynacomSolutions/iNIX` is an empty tmpfs; downloads come back read only (at `/opt/data/downloads`, and at their own path because some hold absolute symlinks) with the old RUNPATH folder masked by an empty tmpfs; only `swift-build-relocatable` and `viraptor-actool` are bound, at `/opt/data/toolchains`. `swift-build-patched` is not there at all.

| Run (same mask) | Result |
|---|---|
| original `swbuild`, `SWBBuildServiceBundle`, `swift-build` | rc 127, `libswiftCore.so: cannot open shared object file` |
| relocatable `swift-build --version` | rc 0, `Swift Package Manager - Swift 6.4.1` |
| relocatable `swbuild dumpPID` | prints the service pid (the relocatable `SWBBuildServiceBundle` started) |
| relocatable `swbuild build` of the e2e_sign iOS device app, then `e2e_stdlib_assert.py` and `e2e_sign_assert.py` | build rc 0, `buildCompleted ok`, no loader error in the log; both asserts pass (CopySwiftLibs success; ad hoc signature, 12 sealed resources, tamper negatives rejected) |

`ldd` inside the mask (an earlier run of the same mask with the folder at `/opt/swb/relocatable`) resolves every Swift library to its `lib/`. Artefacts: `docs/research/artifacts/inix-653/` (`run.log` without the two `realpath --inside` warning lines of the script before its fix, `stdlib.json`, `sign.json`, the assert logs).

## 4. New hashes (for the owner's SHA256SUMS)

`toolchains/swift-build-relocatable`, tree hash (`scripts/ci/toolchain_tree.py hash`) `8d48bb7a3b057e46b470c9bc3fa68b0eccad534e1b64ab8cf44f9b3920ce54d9`, 371 files, 598868504 bytes.

```
75bc191e8f3ad8176e2418ea4f97e89060340e7a785d358912d4f0e9bc36de77  ./swbuild
039dd0c5d00ab805a2b98703d2fd40c08c15629c631f1d6b2934d796170e936e  ./SWBBuildServiceBundle
9ed0f3863d074c46845dd3edecad29c77c718b6d8328702bc333c21eea888bb8  ./swift-build
```

They are the RUNPATH-only rewrites of `97b310e7…` (`swbuild`), `6e2859eb…` (`SWBBuildServiceBundle`) and `29f70fb9…` (`swift-build`), which are unchanged (`swift-build-patched` tree hash still `7a5b6369…`, 376 files). The 18 `lib/` hashes are byte copies of the Swift 6.4.1 release files; the PR body lists them.

## 5. Follow-ups

1. Publish: on the host with registry access, add `swift-build-relocatable` to `ITEMS` in `toolchains-inputs.sh`, run `scripts/ci/toolchains-inputs.sh lock <toolchains dir>` and `publish <toolchains dir> swift-build-relocatable`, and add it to the `pull` lists in `ci.yml`. Then `env` points `INIX_SWBUILD` at it.
2. Then drop the per-lane `swiftrt/` LD_LIBRARY_PATH of `ci553.sh` (#622) and the one in `ci_fixture_oracles.py` (#635).
3. The INIX-608 rebuild can pass `-Xlinker -rpath -Xlinker '$ORIGIN/lib'` instead of the host path and run `relocate_runpath.py make` on its output.

## 6. INIX-654: the 26 `{tmp}/` files

#637 added `{tmp}/parity141.json`, `{tmp}/parity141x27.json` and 24 files under `{tmp}/parity141/` and `{tmp}/parity141x27/`. They came in with the merge commit `1f78c49f2` on the `inix-608` branch: the argv of the runner cells `assets-parity141` and `assets-parity141-xcode27` had been run by hand from the repository root, outside `scripts/runner/run.py`, which is what replaces `{tmp}` (`subst` in `run_cell`). No script in the repository writes a literal `{tmp}`. Change:

- the 26 files are removed;
- `scripts/assets/parity141.py` refuses a `--work` or `--out` that still holds a `{name}` placeholder and says to use `run.py run --only ID`;
- `.gitignore` ignores `/{tmp}*`, `/{work}*` and `/{repo}*`;
- `scripts/runner/selftest.py` (cell `runner-selftest`) fails when a tracked path starts with `{name}`; on the parent of this change it would have listed the 26.

## 7. INIX-658: published

- `swift-build-relocatable` is in `ITEMS` of `scripts/ci/toolchains-inputs.sh` and in `scripts/ci/toolchains.lock`: tree `8d48bb7a3b057e46b470c9bc3fa68b0eccad534e1b64ab8cf44f9b3920ce54d9`, 371 files, 598868504 bytes. Only that entry was added; the other six are unchanged and were found in the registry by `exists`.
- Published on 2026-11-03 from this host with `publish <toolchains dir> swift-build-relocatable` (registry `<cluster-ip>:5000`, the `registry` service of namespace `infra`, with the host's stored registry login): `ci/inix-toolchain-swift-build-relocatable:8d48bb7a3b057e46b470c9bc3fa68b0e`, manifest `sha256:906df800c55a9b531a0ad2c326472ce5acc9ffe54d7299b0f6b49a7350ddd2d2`.
- Round trip: `pull swift-build-relocatable` into an empty root matched the lock, and the pulled `swbuild --help` ran under bwrap with only `/usr` bound, the folder at `/opt/sb` and no `LD_LIBRARY_PATH`. The three binaries hash as in section 4 (`75bc191e...`, `039dd0c5...`, `9ed0f386...`).
- `ci.yml`: the perf job pulls it. The toolchain legs pull only the default items, as before.
- Not on main: the `swiftrt/` LD_LIBRARY_PATH workaround is only in the open PRs #622 (`scripts/xcodeproj-ingest/ci553.sh`, `ci_fixture_oracles.py`) and #635 (the same two files). They must pull `swift-build-relocatable` instead of `swift-build-patched` in `scripts/ci/xcode-lanes-inputs.sh` and drop the `swiftrt` links and the `LD_LIBRARY_PATH` export in both files.
- The folder still has no SHA256SUMS (owner step of INIX-608/INIX-653). When the owner adds it, the tree hash changes: re-run `lock` and `publish` for this item then. The published artefact stays valid for the current lock.
