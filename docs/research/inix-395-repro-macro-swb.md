# INIX-395: signed-output reproducibility for a macro-plugin app and for Swift Build products

Task: 2.INIX-395, split from 2.INIX-217 (`docs/research/inix-217-repro-swift.md`). Host: x86-64 Linux, no Apple host, no network (every build ran in a network namespace with only loopback, inside a `systemd-run` scope). Evidence: `docs/research/evidence/inix-395-evidence.json` (`evidence-v1`), pass results `docs/research/artifacts/inix-395-repro.json`, harness `scripts/repro-signed/` (`build.py --lang macro|swb`, `run.sh <S> <downloads> macro|swb|all`, `make_evidence_395.py`).

## 1. Verdict

**Partial, with a clear positive result.** A signed app that uses Apple macros (SwiftData `@Model`, `@ModelActor`, `#Index`, `#Unique`, TipKit, App Intents `@AppIntent`-family and `@Query`, Foundation `#Predicate`, `#Expression`, `#bundle`) expanded by the prebuilt Linux plugin `AppleMacrosPlugin`, and a signed app built by the patched Swift Build backend, are each **byte-identical** across two builds from different directories, times and source mtimes: 16 of 16 files each (iOS `.app` inside an `.xcarchive` with dSYM, `.ipa`, macOS `.app`, `.zip`, signed `.dmg`). This needs the 2.INIX-217 conditions (`--signing-time`, `SOURCE_DATE_EPOCH`, `SWIFT_DETERMINISTIC_HASHING`, prefix maps, `-oso_prefix`) **plus one new condition: the package compiles at one fixed path** (section 4). Not shown: the App Intents schema macros (section 5), Apple tools, runtime.

## 2. What was built

- `macro` fixture (`scripts/repro-signed/macropkg`): `examples/apple-macros` without `Schemas.swift`. `swift build --build-system native`, thin arm64 for iOS and macOS, Swift SDK bundle copy that carries the plugin (`make_swift_sdk.py` then `make_macro_bundle.py`, as 3.INIX-098), plugin `scratch/inix-085/plugin-build/release/AppleMacrosPlugin` (3.INIX-085) reused as it is. The plugin is a Linux ELF; the compiler starts it for every module that imports a macro.
- `swb` fixture: the `scripts/repro-signed/pkg` package of 2.INIX-217 built with `toolchains/swift-build-patched/swift-build --build-system swiftbuild` (patches 0001 to 0010, 2.INIX-385) with `DEVELOPER_DIR` stubs from `make_developer_dir.py --stubs`. The product comes from `out/Products/Release-*/Demo`.
- Both are thin executables wrapped by `scripts/bundle` into the same app, `.xcarchive`, `.ipa`, `.zip` and `.dmg` as 2.INIX-217, signed by `rcodesign` with the throwaway identity.

| Pass | Setting | macro | swb |
|---|---|---|---|
| `*-default` | signing time now | 11 identical, 5 differ | 11 / 5 |
| `*-fixed` | signing time pinned | **16 / 0** | **16 / 0** |
| `*-nomap` (control) | no prefix maps | 10 / 6 | 10 / 6 |
| `*-nocache` (control) | compile inside the run directory, maps set | 10 / 6 | 10 / 6 |
| `*-nohash` (probe) | `SWIFT_DETERMINISTIC_HASHING` unset | 16 / 0 | 16 / 0 |

The objc (16/0), swift (30/0) and spm (16/0) passes were rerun in the same `run.sh all` and still give the 2.INIX-217 results.

## 3. Remaining differences (signing time pinned off)

Same as 2.INIX-217: the CMS `signingTime` attribute and the RSA value over it in every signed Mach-O, the CodeDirectory and CMS digest attributes that follow, and the CRC and compressed size of that executable inside the `.ipa`, `.zip` and `.dmg`. No `UNEXPLAINED` line in `macro-default` or `swb-default`.

## 4. The finding: nocache changes the output

`nocache` (module cache and build tree in the run directory, prefix maps set) changes the output of **both** new fixtures and not of the 2.INIX-217 ones. Cause, from `swiftc` runs of one file against the SDK:

- The Swift module hash (`__swift_modhash`, 16 bytes in every object) and the Clang module cache hash directory (`ModuleCache/<hash>/SwiftUI-....pcm`, recorded in the debug info as a module breadcrumb) follow from the literal text of the search paths and of the `-file-prefix-map` option. The map `RUN=/r` therefore hides the path in the DWARF strings but puts the run directory into the hash. With `-file-prefix-map /nonexistent=/r` in both runs the hash directory is identical; with the run directory in the map it differs. `-Xfrontend -no-clang-module-breadcrumbs` removes the breadcrumb but not the `__swift_modhash` difference.
- The Foundation-only fixtures of 2.INIX-217 do not show it (reason not isolated; they import no SwiftUI, AppIntents or SwiftData Clang modules).
- Fix used by `build.py` for `macro` and `swb`: copy the package to `--fixed/w` (same path in both runs, emptied per run), build there with the module cache beside it, and copy only the product back. Map text and search paths are then equal in both runs. `--no-fixed-cache` builds in the run directory and shows the difference; `--no-prefix-map` builds there without maps.
- Same-path builds are deterministic: three builds at one path differ only in `Modules/*.swiftsourceinfo` and `ModuleCache/*/modules.idx`, which are not in the app, and they differ also with the hash variable set, so the cause is not hashing.

This is a limit, not a free pass: a build that cannot be moved to a fixed path (an IDE, a CI checkout) keeps a run-dependent `__swift_modhash` and, for Clang modules, a run-dependent debug-info path. Not tried: `-Xcc -fmodules-strict-context-hash`, a path-independent module cache key.

## 5. nohash: no Swift input found where it changes a product

`SWIFT_DETERMINISTIC_HASHING` made no difference in `swift-nohash`, `macro-nohash` or `swb-nohash` (0 files differ; three same-path builds of the macro package differ in the same two non-app files with and without it). In these fixtures no dictionary order reached an object, a module or a bundle. One input shows the variable cannot help:

- `scripts/repro-signed/hashmacro` is a host macro plugin whose expansion lists `Dictionary` keys. Three compiles with the variable unset and three with it set gave six different strings (`hashmacro/build.sh`). The plugin printed `env unset` for `SWIFT_DETERMINISTIC_HASHING` in every run: **`swift-frontend` starts macro plugins with an empty environment**, so the variable never reaches a plugin and a macro that iterates a dictionary or set is non-reproducible whatever the caller sets. The same program compiled as a normal executable honours the variable (two runs with it set gave the same order, two without gave different orders).

So the answer to "find an input where nohash changes the output" is: none found among the compiler, SwiftPM native, Swift Build and the macro plugin; the nearest hit is the inverse (a plugin that the variable cannot reach). Not tried: a Swift Build target with asset, string or nib resources, which needs the stand-in resource tools and the viraptor `actool`, absent from this environment; a Swift tool that writes dictionary-ordered Info.plists (2.INIX-012 names such a case). Follow-up row 2.INIX-412 found one: a Swift Build `.app` with plist and string resources (`docs/research/inix-412-hash-search.md`).

## 6. Not shown

- **App Intents schema macros**: the prebuilt plugin predates them (`macro implementation type 'AppIntentsMacros.ModelDelegationIntentMacro' could not be found`), so `Schemas.swift` and its use in `main.swift` are left out of `macropkg`. The other App Intents macros in `Intents.swift` are in. Closed by 2.INIX-412 (rebuilt plugin, `macro-fixed` 16/0 with `Schemas.swift`).
- Apple tools, notarisation, `.pkg`, devices, runtime; `rcodesign`'s signing time pin has no `codesign` equivalent (as 2.INIX-217).
- The product of the `swb` pass is a SwiftPM executable; no PIF app target, no resource bundles.

## 7. Reproduce

```
bash scripts/repro-signed/run.sh <S> <downloads> macro      # or swb, or all; exit 0 = verdict ok
python3 -I scripts/repro-signed/compare.py --self-test
python3 -I scripts/repro-signed/make_evidence_395.py <S> <downloads> docs/research/evidence/inix-395-evidence.json
bash scripts/repro-signed/hashmacro/build.sh <work> [hash]  # the dictionary-order plugin probe
```

Manifest cells: `repro-signed-macro-run`, `repro-signed-swb-run`. Needs the global Darwin Swift SDK in `~/.swiftpm/swift-sdks`, the prebuilt plugin and the patched Swift Build in `.data` (never delete `toolchains/`).
