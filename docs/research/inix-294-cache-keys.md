# INIX-294: cache-key audit and key-specific cache poisoning

Task: 10.INIX-294 in `TASKS.md`. Date: 2026-10-19. Everything ran on x86-64 Linux; nothing ran on Apple hardware. Follows 10.INIX-055, whose poison flipped every cache byte and so proved corruption is detected, not that entries are keyed by host, target, SDK, compiler and sources.

Verdict: **done for the three caches the perf cells touch.** Each key-specific poison (valid bytes under the wrong key) either failed loudly or was ignored; none produced a false pass. One real weakness in the Metal cache was found and fixed.

## 1. Audit: what each cache is keyed by

| Cache | Location | Key | Host | Target / SDK | Compiler | Sources |
|---|---|---|---|---|---|---|
| Metal/Wine | `$INIX_METAL_CACHE/<sha256>/{ok.json,unpack,prefix}` (`scripts/metal-wine/toolchain.py`) | SHA-256 of the pinned installer | no | no (the tools are the SDK-independent Metal compiler) | the installer hash pins it | not applicable, it is a tool install |
| SwiftPM scratch | `--scratch-path`, `<scratch>/<triple>/release/*.build` | triple directory plus llbuild's own manifest | no | triple, SDK path in the build description | swiftc version in the manifest | file hashes and mtimes in `build.db` |
| SwiftPM cache | `--cache-path` (repository and manifest caches) | package URL | no | no | manifest cache keyed by tools version | repository state |
| Swift module cache | `-module-cache-path` (flat `Name-HASH.swiftmodule`, `HASH/Name-HASH.pcm`) | compiler-computed hash of target, SDK, resource dir and flags | no | yes, in the hash and in each file's validation block | yes | headers by mtime and hash |
| Clang module cache | `-Xcc -fmodules-cache-path` | same idea in `HASH/` directories | no | yes | yes | yes |

Findings from reading the code:

- The lab, xctest, tvOS, visionOS and probe scripts put the module caches in the work dir (`mc-<tag>`, `cmc-<tag>`), one per target tag, and delete them with it. Cross-target reuse is excluded by construction there. The shared-cache case is only reachable for a caller that passes one `-module-cache-path` for several targets; the new `module-cache` cell does exactly that.
- Nothing is keyed by host. Every cache holds x86-64 Linux products, and each CI host starts from its own cache dir, so this is acceptable here; a cache copied between hosts of different architecture would rely on the compiler's own validation.
- **Weakness found and fixed (Metal/Wine).** With no installer present, `ensure()` fell back to the last `*/ok.json` under the cache root and used its directory as the tool install. That directory name was never checked against the pinned hashes or against the `sha256` inside `ok.json`, so a valid-looking entry under any other key (a renamed directory, another installer version, a stale or planted entry) was trusted. `ensure()` now accepts a fallback entry only if its directory name is in `PINNED` and its `ok.json` records the same hash. With the installer present the key is its computed hash, and alien entries were already ignored.

## 2. Key-specific poison modes

`scripts/runner/perf.py` cells may list `key_poisons`. Each runs a donor variant (other `vars` such as the triple or SDK) once, then either copies its valid entries over the warm cache's entries (`plant`; with `pair: stem` a donor entry overwrites the victim entry of the same module name) or runs the variant inside the warm cache itself (`shared`). The original cell is then run on that cache and judged as before: same bytes or non-zero exit is good, exit 0 with other bytes is `FALSE-PASS`. A plant that matches nothing or copies identical bytes is a harness error, so a poison that poisons nothing cannot pass.

Measured (x86-64 Linux, host load high, serial, 8G/12G scope for SPM, `IOWeight=10`):

| Cell | Key poison | Planted | Result |
|---|---|---|---|
| spm-build (device `arm64-apple-ios`) | x86_64 iOS-simulator objects over the arm64 device objects | 7 files | exit 0, bytes unchanged: SwiftPM rebuilt, did not link the alien objects |
| spm-build | arm64 iOS-simulator objects (right arch, other SDK) | 7 files | exit 0, bytes unchanged |
| spm-build | x86_64 simulator build in the same scratch and cache, then the device build | shared | exit 0, bytes unchanged (a second triple directory is created beside it) |
| module-cache (`swiftc -c`, `import Foundation`, iPhoneOS arm64) | arm64 simulator Swift and Clang modules over the same-named device modules | 71 files | exit 1, failed loudly (the compiler rejects modules built for another target or SDK) |
| module-cache | x86_64 simulator modules over the device modules | 71 files | exit 1, failed loudly |
| module-cache | x86_64 simulator compile in the same module cache, then the device compile | shared | exit 0, bytes unchanged (separate hash entries) |

The byte-flip poison of 10.INIX-055 is unchanged and also ran: both cells still fail loudly. Cold vs warm output stays byte-equal.

Metal/Wine is tested offline instead (`scripts/metal-wine/standin_selftest.py`, cell `metal-wine-standin-selftest`), because the real cache needs the owner's installer: an alien-key entry is ignored when the installer is given, an `ok.json` whose hash differs from its directory and an unpinned key are refused when it is not, and the legitimate entry is still used.

## 3. Gaps

| Gap | Row |
|---|---|
| Key poison for the lab cells (`ios-lab`, `macos-lab`) needs the owner's Metal installer and Wine and about 45 minutes each; their caches are the Metal cache covered offline above, and the Wine prefix is not keyed by Wine version | 10.INIX-369 |
| The SwiftPM `swiftbuild` backend and watchOS/visionOS/tvOS triples were not key-poisoned (SDK installed for iOS only in the cells) | 10.INIX-295 |
| Cache dirs are not keyed by host architecture; only matters when a cache is shared between hosts of different architecture | 10.INIX-370 |

## 4. Reproduce

```sh
python3 -I scripts/runner/perf.py --self-test
python3 -I scripts/metal-wine/standin_selftest.py
python3 -I scripts/runner/perf.py run --downloads DL --work WORK --out report.json --cells spm-build,module-cache
```
