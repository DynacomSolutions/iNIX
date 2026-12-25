# INIX-412: App Intents schema macros with a rebuilt plugin, and where SWIFT_DETERMINISTIC_HASHING matters

Task: 2.INIX-412, split from 2.INIX-395 (`docs/research/inix-395-repro-macro-swb.md`). Host: x86-64 Linux. Evidence: `docs/research/evidence/inix-412-evidence.json` (`evidence-v1`). Harness: `scripts/repro-signed/` (`macropkg`, `run.sh <S> <downloads> macro`, `hashprobe/`, `hashmacro/`, `swbplist/`, `make_evidence_412.py`).

## 1. Verdict

Both gaps of 2.INIX-395 are closed.

1. **Schema macros: reproducible.** The plugin rebuilt from `scripts/apple-macros` expands the App Intents schema macros, `Schemas.swift` is back in `macropkg`, and the `macro` passes give `macro-fixed`: 16 identical, 0 different (iOS `.app` in an `.xcarchive` with dSYM, `.ipa`, macOS `.app`, `.zip`, signed `.dmg`), with the signing time pinned. The controls behave as in 2.INIX-395 (`macro-default` 11/5, `macro-nomap` and `macro-nocache` differ, `macro-nohash` 16/0).
2. **A Swift input where `SWIFT_DETERMINISTIC_HASHING` matters: found, in Swift Build, not in the compiler.** An `.app` built by the patched `swbuild` from `examples/swiftpm-resources` (asset catalogue, string catalogues, a nib) differs between builds at one fixed path when the variable is unset (22 of 46 files across three runs, among them `Info.plist`, `Localizable.strings`, `Localizable.stringsdict`, `_CodeSignature/CodeResources` and the executable's signature) and is identical in three runs with `SWIFT_DETERMINISTIC_HASHING=1` (0 files differ). Details in section 3.

## 2. Rebuilt plugin

`swift build -c release -j 8` of `scripts/apple-macros` (host Swift 6.4.1, swift-syntax 604.0.0 at revision 050f1a34) in a `systemd-run` scope gave `AppleMacrosPlugin` sha256 `1ef7deea...`, which contains `AppIntentsMacros.ModelDelegationIntentMacro` (the symbol the old plugin lacked). Installed in `.data/DynacomSolutions/iNIX/toolchains/apple-macros-plugin/` with `SHA256SUMS` and a do-not-delete README (the link inputs `hashmacro/build.sh` needs sit beside it). `scratch/inix-085` is untouched; `run.sh` and the two `repro-signed-*-run` manifest cells now default to the new path.

`macropkg` is a copy of `examples/apple-macros` again (`Schemas.swift` and its use in `main.swift` restored). `strings` on the macOS executable of `macro-fixed-a` finds the schema types (`OpenPhotoIntent`, `DeletePhotosIntent`, ...). `build.py` passes `-j 8` to `swift build`.

## 3. Search for a hash-sensitive input

| Input | Result |
|---|---|
| `hashprobe/A.swift`, `B.swift`: Set and Dictionary iteration in a result builder, `#if os() && swift() && canImport()` constant folding, static `Set`/`Dictionary` constants, `Hashable`/`Codable` types, `@objc` class with a dictionary, `CaseIterable` | Compiled 6 times each at one path, variable unset and set, in WMO `-O` with every side output (`.swiftmodule`, `.swiftinterface`, `-Swift.h`, `.tbd`, loaded-module trace, const values, `.abi.json`, `.swiftdoc`: 12 files), in batch mode `-Onone -g` and as IR: **0 files differ**, with or without the variable. In this input no hashed collection of the compiler reached an output. |
| `-Xfrontend -enable-deterministic-check` | Passes for IR, assembly, bitcode and the module with its `.abi.json` and `.swiftdoc`. Fails for `-emit-sil` (`output file 'P.sil' is not deterministic`) with the variable set too: the printed SIL names every opened existential with a random UUID (`@opened("DD887DAA-...", any Encoder)`); with the UUIDs masked, six outputs are one hash. Textual SIL only, never in an object, so this is not hashing. `-c` cannot be checked this way (`output file 'P.o' is missing from second compilation`). |
| Module hash and interface hash | `__swift_modhash` and the module follow the paths and options (2.INIX-395 section 4), not the hash seed; identical in all runs above. |
| Macro plugin that emits code from `Dictionary` and `Set` order (`hashmacro/`) | Without help every compile gives a different string (the variable does not reach the plugin: `swift-frontend` starts it with an empty environment). **Fix found: make the plugin executable a script that sets the variable and execs the real plugin** (`hashmacro/wrap.sh`, loaded with `-load-plugin-executable wrap.sh#DictMacros`). Three compiles then give one object (`afde96f8...`) and one string for `Dictionary` and `Set` alike; three compiles of the plain plugin give three objects (`hashmacro/check.sh`). The real `AppleMacrosPlugin` needs no wrapper (`macro-nohash` 16/0): it does not iterate a hashed collection into its output. |
| **Swift Build app with resources** (`swbplist/run.sh`, `examples/swiftpm-resources` through `package_pif.py`, the 3.INIX-078 stand-in tools with viraptor `actool`, ad hoc signing) | **Matters.** Variable unset, three builds: 22 of 46 files differ between runs (all in both the iOS and the simulator app): `Info.plist`, the `.strings` and `.stringsdict` of four languages, `_CodeSignature/CodeResources`, and the signature block of the executable (the code before the signature is identical). Variable set to 1, three builds: 0 differ. |

Why: `Info.plist`, `Localizable.strings` and `Localizable.stringsdict` are binary property lists. The key order in the files changes from run to run and is fixed by `SWIFT_DETERMINISTIC_HASHING=1`, so it follows a hashed collection inside `swbuild` (a Swift program; the cause is inferred from this effect, not traced to a line); `CodeResources` and the executable's code-directory hash the changed files. `diff` of two `en.lproj/Localizable.strings` shows the same keys in a different order (`greeting`, `open_action`, ... permuted). The stand-in tools are Python and not affected by the variable. The writer inside Swift Build was not isolated (row INIX-420). The 2.INIX-395 `swb-nohash` pass saw nothing because its product is a bare executable without plist or resources.

This is also a limit: a Swift Build user without the variable gets a non-reproducible `.app`, unless the variable is set. `build.py` already sets it for every pass.

## 4. Not shown

- The Swift Build `.app` was signed ad hoc by the stand-in (Swift Build's own CodeSign step); the `rcodesign` pipeline of `scripts/bundle` (.xcarchive, .ipa, .dmg) was not run on it. The comparison is of the `.app` file trees. Done in INIX-420.
- The writer in Swift Build that orders the dictionary, and whether a patch can sort keys instead of relying on the variable. Done in INIX-420 (`docs/research/inix-420-plist-order.md`): patch 0013; the variable is no longer needed for a Swift Build `.app`.
- Apple tools, notarisation, runtime. Native-backend and Swift Build products with resource bundles inside signed containers.
- A shared global Darwin Swift SDK bundle (`~/.swiftpm/swift-sdks/darwin.artifactbundle`) was rewritten by another process while this task ran (`swift-sdk.json` was missing for a short time); two probe runs failed with `no such sysroot directory` and were repeated after it returned. The `macro` pass was unaffected (it ran from its own copy).

## 5. Reproduce

```
bash scripts/repro-signed/run.sh <S> <downloads> macro                 # 16/0 with Schemas.swift
bash scripts/repro-signed/hashmacro/check.sh <work>                     # plain plugin: 3 objects; wrapped: 1
bash scripts/repro-signed/swbplist/run.sh <work> <downloads> 3          # exit 0 = unset differs, set identical
SDKB=<bundle> bash scripts/repro-signed/hashprobe/probe.sh <work> 6     # compiler inputs: nothing differs but textual SIL
python3 -I scripts/repro-signed/swbplist/verdict.py --self-test
python3 -I scripts/repro-signed/make_evidence_412.py <S> <downloads> <logs> docs/research/evidence/inix-412-evidence.json
```

Manifest cells: `repro-signed-macro-run`, `repro-signed-swb-run` (new plugin path), `repro-signed-swbplist-run`, `repro-signed-swbplist-selftest`. Needs `toolchains/apple-macros-plugin` and `toolchains/viraptor-actool` (never delete `toolchains/`).
