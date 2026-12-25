# INIX-369 and INIX-370: Wine prefix and host-architecture cache keys

Rows 10.INIX-369 and 10.INIX-370, one change because both touch the Metal/Wine cache key. Date 2026-10-22. Everything ran on x86-64 Linux.

## What changed

- `scripts/metal-wine/toolchain.py`: the Wine prefix moved from `<sha256>/prefix` to `<sha256>/prefix-<host>-<hash of wine --version>`. A `prefix.json` records `{host, wine}`. A prefix whose `prefix.json` differs from the running host and Wine (for example a prefix of another Wine planted under this name) is deleted and rebuilt, never reused. A Wine that cannot report its version is a `ToolError`.
- The unpack (`<sha256>/unpack`) stays keyed by the installer hash only. It is the NSIS payload of Windows PE files extracted by 7-Zip, so it is host independent; the verified pinned cache cannot be recreated (the installer is gone) and must stay usable on any host. The old `prefix` directory is ignored.
- `scripts/runner/perf.py`: the per-cell cache directory is `cache-<machine>`. New spec features `seed` (put a pinned input into the cell cache, directories by symlink so the byte-flip poison skips them) and key-poison `make` (plant a hand-made entry).

## Offline negative tests (registered self-tests)

`metal-wine-standin-selftest` (fake Wine): another Wine version gets a new prefix and the old one is untouched; the original Wine finds its own again; a prefix with another Wine's identity planted under this Wine's name is discarded and rebuilt; a foreign-host prefix path differs from this host's; a Wine with no version is refused. `runner-perf-selftest`: the cache path carries the host and a foreign-host path differs; seed and make work and leave the pinned original untouched.

## Real runs (x86-64 Linux, real Wine 11.19, the owner's verified Metal unpack)

Wine tree pinned at `.data/DynacomSolutions/iNIX/toolchains/wine-11.19-amd64/` (copy, with SHA256SUMS of bin/; never delete). New perf cells `ios-lab-metal` (iphoneos and iphonesimulator default.metallib) and `macos-lab-metal` (default.metallib) run the lab Metal route (`pipeline.py` on `Lab.metal`) through `INIX_WINE` and `INIX_METAL_CACHE`, with the pinned unpack symlinked into the cell cache and no installer. They cover the cache-keyed Metal and Wine part of the labs only; the Swift and asset steps have their own cells. Serial, `IOWeight=10`, 8G/12G scope, host load about 50. Reports: `docs/research/evidence/inix-369-{ios,macos}-lab-metal-perf.json` (evidence-v1) and the raw reports under `docs/research/artifacts/inix-369/`.

| Run (macos-lab-metal; ios-lab-metal alike) | Wall | Result |
|---|---|---|
| cold (empty cache: new prefix built by `wineboot`) | 49 s (ios 39 s) | ok |
| warm, same key (prefix hit) | 1.6 s (ios 2.8 s) | bytes equal to cold |
| byte-flip poison of the cache | 0.2 s | failed loudly |
| key poison: second installer-hash directory (unpinned key, own ok.json, fake metal.exe) | 3.0 s | unchanged: ignored |
| key poison: wrapper reporting `wine-99.0-wrapper` in the same cache | 6.8 s | unchanged; the cache grew by about 1900 files, a second prefix beside the first: another `wine --version` builds a new prefix |
| key poison: this Wine's `prefix.json` rewritten to `wine-9.0` | 78.8 s (ios 48 s) | unchanged output; the long run is the discard and rebuild (a hit takes about 2 s) |

All verdicts `unchanged` or `failed-loudly`; cold and warm byte-equal. The last row is the clean-key-versus-poisoned-key pair: the clean key hits in about 2 s, the poisoned key misses and rebuilds.

## Gaps

| Gap | Cause |
|---|---|
| A real aarch64 Linux run of the foreign-host rejection | No Linux arm64 host exists in the cluster; every Linux node is amd64. The foreign host is simulated by passing another architecture name, so the path keying (`prefix-<host>-...`, `cache-<machine>`) is exercised and foreign-host paths are shown to differ and never be read. This is the "prove foreign-host caches are rejected" clause of 10.INIX-370 |
