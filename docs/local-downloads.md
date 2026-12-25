# Downloads for local runs (10.INIX-946)

The downloads folder holds Swift 6.4.1, LLVM 23.1.3, the Xcode 27 SDKs and other pinned inputs. It is about 40 GB.

The archive can be mirrored to a remote host (`<archive-host>:/srv/archive/inix-downloads`, configured via `INIX_DOWNLOADS_HOST` and `INIX_DOWNLOADS_REMOTE`).
The local downloads cache (`$INIX_DOWNLOADS` or `$INIX_DATA/downloads`) holds entries fetched on demand.

## CI is not affected

CI takes its downloads from the toolchain-cache bundle (`.github/actions/setup/toolchain-cache.sh`, `scripts/ci/xcode-inputs.sh`).
The helper never fetches when `CI` or `GITHUB_ACTIONS` is set.
In CI, `ensure` does nothing and never exits, so a script may name an entry that the CI bundle does not hold (for example `swift-6.4.1/usr/lib/x86_64-linux-gnu`).
In CI, `resolve` of a missing entry stops with an error, as before.

## Local runs

`scripts/lib/downloads.py` resolves one entry of the downloads folder:

```
python3 -I scripts/lib/downloads.py resolve REL [--sha256 HEX] [--root DIR]   # print the local path, fetch it when missing
python3 -I scripts/lib/downloads.py ensure  REL... [--root DIR]               # fetch each missing entry
```

- `REL` is relative to the downloads folder, for example `swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr` or `rcodesign-0.29.0/rcodesign`.
- A local entry is used as it is.
- A missing entry comes from `<archive-host>:/srv/archive/inix-downloads/REL` with `rsync` over `ssh`. It lands in the local downloads folder, so the next run finds it.
- The helper fetches only the entries that a script names. It never fetches the whole folder.
- `--sha256` checks a fetched file. A wrong checksum deletes the copy and stops the run. A folder entry with `--sha256` stops before the fetch starts.
- `REL` allows only letters, digits and `. _ + @ = ,` and `-` in a segment. A segment never starts with `-`. `rsync` runs with `-s`, so the remote shell never expands a path.
- A fetch ends with a rename and a marker file `DOWNLOADS/.complete/<encoded REL>`. A parent folder that exists only because a fetch of a child made it counts as missing.
  For example `ensure xcode-27-cirrus/sdks` fetches the whole folder after an earlier `ensure xcode-27-cirrus/sdks/MacOSX.platform`.
  Local entries with no marker below them (older data) stay trusted.
- If the archive host is not reachable, the helper stops with a message that names the host and the `rsync` exit code. Nothing is left half done.
- A cut fetch resumes from `DOWNLOADS/.fetch/<encoded REL>`. The stage rsync uses `--delete`, so nothing stale from an earlier fetch reaches the folder.

The local root is `--root`, else `$INIX_DOWNLOADS`, else `$INIX_DATA/downloads`, else the default `.data` folder of iNIX.
Other settings: `INIX_DOWNLOADS_HOST` (remote SSH host for on-demand fetch), `INIX_DOWNLOADS_REMOTE` (default `/srv/archive/inix-downloads`),
`INIX_DOWNLOADS_RSYNC` and `INIX_DOWNLOADS_SSH`.

These scripts call the helper for the entries they read:
`scripts/compilerrt/{build_compiler_rt.sh,prove.py,build_swift_compat.py}`, `scripts/metadata/run.py`, `scripts/watchos-lab/build.py`,
`scripts/watch-companion/build.py`, `scripts/xcodeproj-ingest/{e2e_pif.sh,e2e_real.sh}`, `scripts/offline-rebuild/{acquire.sh,inputs.py verify}`,
`examples/vm-runtime-fixtures/build.sh` and `examples/vm-runtime-sim-fixtures/build.sh`.
Scripts that take `--downloads DIR` read what is in `DIR`. Run `ensure` first for the entries they need.

Self-test (offline, a fake `rsync`): `python3 -I scripts/lib/downloads.py --self-test`.
