# 4.INIX-574: corpus blockers (copyStrings encoding, generated inputs, package cache per revision)

Gaps first:

- **The corpus build count is unchanged: 3 built, before and after.** The three are Alamofire `iOS Example`, lottie-ios `Example (Multiplatform)` and stats `LaunchAtLogin`. The corpus now has 26 rows, up from 24, because wikipedia-ios is no longer refused at ingest: its three app targets are built and fail later. The evidence is `docs/research/artifacts/inix-574-corpus-build.json`.
- **Four targets get past their old stop, and each now stops in work other rows own:**
  - Maccy stops in actool on the macOS app icon and on imagesets with `appearances` (the Linux CSI writer rows).
  - NetNewsWire-iOS stops in actool on a single-size, dark and tinted app icon and on PDF imagesets (the same rows). In a smoke run after merging the newer main (3.INIX-555 and the ibtool coverage of 4.INIX-551), it stops first at the ibtool stand-in on the share extension's `ShareFolderPickerAccountCell.xib` (`no top-level view`).
  - wikipedia-ios `Wikipedia` stops at the iMessage stub copy: `MessagesApplicationExtensionStub` is not in the developer directory.
  - wikipedia-ios `Alpha` and `Experimental` stop at Core Data code generation: the developer directory has no `momc` stand-in.
- **The Swift Build fix (patch 0017) is not in the shared toolchain.** The corpus "after" run used a private `swbuild`: the installed patches 0001, 0002, 0004 to 0014, plus 0017 (sha256 `4ea818f3…`, one build). `toolchains/swift-build-patched/swbuild` was being replaced by other rows during this run, so this row did not install over it:
  - At 13:04 it was `3f3475b8`, built with 0011 and 0012 (10.INIX-564).
  - The README still describes `15fb0927`, built with 0015 (3.INIX-567).
  - `build_swbuild.sh` here lists 0017 in its default set. The next rebuild of the shared `swbuild` should add it.
- **Patch number.** The patch was first numbered 0016, then renamed 0017 when 3.INIX-571's 0016 (entitlements) landed on main. The private build used for the evidence applied it after 0014, with no 0015 and no 571 0016. The full stack 0001 to 0017 applies cleanly to swift-build 6.4.1, but no `swbuild` has been built from it yet.
- **lottie-ios `CarthageTest` is refused.** Its `Carthage/Build/Lottie.xcframework` is built by `carthage build --use-xcframeworks` (Rakefile task `test:carthage`), which runs xcodebuild through Carthage. There is no Carthage on Linux.
- **ReactiveSwift is still refused at ingest.** Its xcconfigs are a git submodule (`Carthage/Checkouts/xcconfigs`), so this is a missing checkout, not a generated file, and the pin is cloned without submodules.
- **Left to other rows, as assigned:**
  - actool `.icon` (stats `Stats`): Icon Composer, 4.INIX-563 and 4.INIX-569.
  - Asset catalogue version 1.2 (NetNewsWire macOS): 4.INIX-569. Its cause was not looked at here.
  - watchOS asset symbols: 3.INIX-567.
- **Not caused by this row:** Kingfisher tvOS and watchOS now stop at `unable to resolve module dependency: 'Kingfisher'`. In the 4.INIX-554 run they stopped in actool. That move happened on main before this row, and the "before" run already shows it. Nuke stops at `Could not find macro 'KitViewMacro'` although 3.INIX-556 is merged; the developer directory and toolchain used here do not carry its macro plugin.

## 1. copyStrings writes UTF-16 on Linux (Swift Build patch 0017)

Every macOS `.strings` file failed in Swift Build's `builtin-copyStrings` with `failed to encode .strings file as UTF-16`.

- `STRINGS_FILE_OUTPUT_ENCODING` defaults to `UTF-16` for macOS. `CopyStringsFileTaskAction` turns the name into a `String.Encoding` through `FileTextEncoding.stringEncoding`.
- That property only had a Darwin branch, which uses CoreFoundation's IANA lookup, so on Linux it was always `nil`.
- Patch 0017 maps the Unicode names Swift Build declares, case-insensitively as CoreFoundation does: `utf-8`, `utf-16`, `utf-16be`, `utf-16le`, `utf-32`, `utf-32be`, `utf-32le`.
- On Linux, Foundation writes `.utf16` and `.utf32` with a byte-order mark in host order (`FF FE`, little-endian). That is what `NSUTF16StringEncoding` and `NSUTF32StringEncoding` give on an Apple host.

The oracle is the `xcodebuild-oracle` workflow, suite `strings574`, run 41036294194, with two jobs:

| Job | Runner | Xcode | macOS |
|---|---|---|---|
| 123997843319 | `mac-vm-apple` | 26.0 (17A324) | 26.5 |
| 123997842880 | `apple-builder`, `apple-xcode27` | 27.0 (27A266a) | 26.5 |

Both jobs build `examples/strings-fixtures` (`scripts/xcodeproj-ingest/oracle574.sh`). The fixture is our own. Its ten `.strings` files cover:

- ASCII;
- UTF-8, with and without a byte-order mark;
- UTF-16LE and UTF-16BE, each with a byte-order mark;
- an empty file;
- a file of whitespace only;
- CRLF line endings;
- `InfoPlist.strings`;
- a `de` variant.

The oracle builds six cells:

- macosx with `STRINGS_FILE_OUTPUT_ENCODING` unset, UTF-16, UTF-8, binary and UTF-32;
- iphonesimulator with the SDK default, which both Xcodes report as `binary`.

`scripts/xcodeproj-ingest/strings574.py build` builds the same cells on Linux, with `to_pif.py` on the host and `swbuild` in `sandbox.sh`. Then `compare` checks the result against both job logs:

- **12 of 12 cells are equal**: 6 cells × 2 Xcodes, each with the same rc and the same bytes in all 10 files.
- With the stock `swbuild` (no 0017), the macosx default cell fails 9 times with the error above.

The captures are committed:

- `docs/research/artifacts/inix-574-strings-oracle-xcode26.txt`
- `docs/research/artifacts/inix-574-strings-oracle-xcode27.txt`
- `docs/research/artifacts/inix-574-strings-linux/`

`strings574.py --self-test` compares them again offline.

**What is not covered:** input encodings other than UTF-8, UTF-16 and UTF-32. Detection on Linux (patch 0004) still knows only those three, and a file in any other encoding fails with `could not detect encoding`, as before. The detection notes are not compared, because Xcode reports the UTF-8 file with a byte-order mark as UTF-8 while patch 0004 strips the byte-order mark first. The output bytes are equal either way.

## 2. Generated inputs of corpus pins

A pin in `examples/xcodeproj-corpus/pins.json` can declare `generated_inputs`. Each entry names the project's own generator (`run`, an argv run from the pin root), where the project documents it (`documented`) and the files it writes (`outputs`).

`corpus_build.py` runs each generator once per corpus run, before ingest:

- The generator runs in `sandbox.sh`, with no network.
- The pin root gets a writable layer whose writes land in `OUT/gen/<pin>/<n>/upper`. This uses the new `sandbox.sh --overlay-into UPPER WORK DIR`, which is bwrap `--overlay`.
- Only the declared outputs are copied into the pin. Each must be a regular file inside the pin; nothing else the generator wrote is used.
- Each row records the path and sha256 of each copied file.

An entry with `refuse` refuses the pin with that reason, or only the xcodeproj paths listed in its `projects`.

| Pin | Generated input | Generator, as documented | Result |
|---|---|---|---|
| NetNewsWire | `Modules/Secrets/Sources/Secrets/SecretKey.swift` (gitignored) | `./buildscripts/updateSecrets.sh` (gyb over `SecretKey.swift.gyb`). The project's CI step "Generate Secrets Sources" runs it with no secrets set, so every key is the empty string. | NetNewsWire-iOS compiles past `SecretKey` and stops in actool |
| wikipedia-ios | `Configurations/OpenSourceDebug.xcconfig` (gitignored) | `scripts/setup_bundle_id ci`, from `ci_scripts/ci_pre_xcodebuild.sh` (Xcode Cloud) and `scripts/setup` | ingest passes; 3 app targets build to the stops above |
| lottie-ios, `script/test-carthage/CarthageTest.xcodeproj` | `Carthage/Build/Lottie.xcframework` | `carthage build --use-xcframeworks` (Rakefile `test:carthage`) | refused: no Carthage on Linux |

**Placeholders, not secrets.** The NetNewsWire file holds a random salt and empty keys, exactly as the project's own CI makes it. It is not compared with Xcode, because no build of it is reproducible: `os.urandom` makes a new salt every time. The wikipedia xcconfig sets the project's default team id and an empty disambiguator, which a simulator build does not use.

Two parser fixes were needed for wikipedia-ios to get through ingest:

- A `PBXBuildFile` with neither `fileRef` nor `productRef` is skipped. Xcode shows these as `(null)` and builds nothing for them; `to_pif.py` already skipped them.
- A scheme `BuildActionEntry` with no `BuildableReference` is skipped.

`corpus_build.py` now records any other ingest exception as that project's refusal instead of ending the run.

## 3. Package cache per pinned revision

Remote package pins are cloned into `PKGDIR/<revision>/<identity>`, no longer into `PKGDIR/<identity>`. The last path component stays the identity, which SwiftPM derives from a path dependency. A revision that is not a 40-hex commit is refused. Maccy (Sparkle `79bc9e87`, 2.10.0) and NetNewsWire (Sparkle `eef1a539`, 2.9.5) now keep separate checkouts, and both still fetch their binary artefacts from the checksum-keyed cache.

## 4. Corpus before and after

| Run | Code | Built |
|---|---|---|
| Before | head 8a0a5730: main with 3.INIX-551, 552, 556 and 557 and 4.INIX-563, plus 4.INIX-554; installed `swbuild` | 3 of 24 rows |
| After | the inix-574 head, with the developer directory rebuilt from it and `swbuild` with 0017 | 3 of 26 rows |

Rows whose stop moved:

| Target | Before | After |
|---|---|---|
| Maccy | `failed to encode .strings file as UTF-16` | actool: `unsupported app icon for platform macosx`, imagesets with `appearances` |
| NetNewsWire-iOS | `cannot find 'SecretKey' in scope` | actool: `single-size, dark and tinted app icons are not supported`. After merging the newer main, the ibtool XIB `ShareFolderPickerAccountCell.xib` (`no top-level view`) stops it first. |
| wikipedia-ios | refused at ingest: `OpenSourceDebug.xcconfig` missing | 3 targets. `Wikipedia`: `can't determine architectures of binary: …/MessagesApplicationExtensionStub` (not in the developer directory). `Alpha`, `Experimental`: Core Data code generation, no `momc` in the developer directory. |
| lottie-ios CarthageTest | `There is no XCFramework found at …/Lottie.xcframework` | refused with the reason in section 2 |

All other rows stop where they did. After merging the newer main, a smoke run of Maccy, NetNewsWire and CarthageTest gave the same stops, except the NetNewsWire-iOS ibtool stop noted above. It also confirmed that the binary artefacts, generated inputs and per-revision package checkouts still work now that they live in `sandboxed_build.py`. The table in `inix-574-corpus-build.json` gives every row.

## 5. Rerun

1. Clone the pins, then build the SDK bundle and the developer directory as in `inix-554-offline-inputs.md`.
2. Build `swbuild` with 0017: `SWB_PATCHES="0001 0002 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014 0017" scripts/swiftbuild/build_swbuild.sh WORK OUT`, under the `systemd-run` scope it documents.
3. Run `corpus_build.py` with `SWBUILD` set to that build and its directory added to `--ro`.
4. For the strings fixture, run `strings574.py build --work W --sdks SDKS --ro …` and then `strings574.py compare --linux W --oracle 26=LOG --oracle 27=LOG --out JSON`. The logs come from `gh run view --job <id> --log`.
