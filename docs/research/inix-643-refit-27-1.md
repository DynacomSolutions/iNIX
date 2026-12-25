# 9.INIX-643: Xcode 27.1 re-fit of the six refused components (INIX-586 part 2a)

Date: 2026-11-03. Part 1 is #623 (`inix-586-intake.md`). Part 2b (#653) removes the Mac dispatch of the intake.

Starting point: on the 27.1 image, 7 of 13 components carried over and 6 were REFUSED: actool, ibtool, llvm-lld, realitytool, signing and Swift Build. `refit.py diff` had found changed functions in each of them (`evidence/inix-586/refit-27.0-27.1/`).

Result: **13 of 13 components are carried on 27.1** (`evidence/inix-643/gate-27.1-after-review.md`, exit 0). 27.0 still carries 13 of 13.

No Mac was used. A Mac run could not answer this question anyway: the `apple-xcode27` pool runs Xcode 27.0 (27A266a). Run 41194576749 printed `Xcode 27.0` / `Build version 27A266a`, and no workflow installs 27.1. Two Linux checks stand in for it:

1. a review of every changed function;
2. Apple's own 27.1 binaries run under dxrun (INIX-596), compared with the committed 27.0 Mac captures that the writers are fitted to.

Everything came from the public Cirrus image `xcode-27.1-cirrus` (`sha256:2e0dce09...c9d7`).

## 1. Every changed function, reviewed

`scripts/sdk/refit_review.py REPORT OLD_DIR NEW_DIR --out REVIEW.json` takes a `refit.py diff` report. For each changed function it re-reads the normalised listing from both builds, the same listing `refit.py asm` prints. Two settings differ from `refit.py`:

- C strings are read in full, up to 4 KiB. `refit.py` cuts them at 200 bytes, and a build-root prefix alone is about 120 bytes.
- Two kinds of string are masked:
  - Apple's build-machine prefix `/AppleInternal/Library/BuildRoots/<id>/Library/Caches/com.apple.xbs/TemporaryDirectory.<id>/`, which Swift `#file`/`#filePath` strings in assertions, logging and `fatalError` carry;
  - a `__DATE__ __TIME__` stamp.

A function is `buildroot` when nothing else differs, and `code` otherwise.

| Component | Changed functions | buildroot | code | What differs |
|---|---|---|---|---|
| actool | 3 | 3 | 0 | `ACAssetSymbolGenerator.parseQualifiedNames` (AssetCatalogFoundation); `IBICCatalogNoticeProvider.orderedInternalNotices` and `payload(for:)` (AssetCatalogKit). The source path after the prefix is the same file. |
| ibtool | 3 | 3 | 0 | `IBNoticeProvider` (2) and `IBHybridPackageConverter.collectAndPrepareFileReference` (IDEInterfaceBuilderKit) |
| llvm-lld | 1 | 1 | 0 | `ld::Linker::run(LTOFileCache*)`: only the string `"BUILD 21:17:51 Aug 25 2026\n"` -> `"BUILD 12:05:32 Aug 17 2026\n"`, which `ld -v` prints. Both are `PROJECT:ld-27037.1`; the 27.1 binary is an earlier build of the same project. |
| realitytool | 52 | 52 | 0 | `FlockControllerObjC` (44), simulator tool proxy (8). The binary is stripped; the names are refit's nearest-symbol labels. |
| signing | 1,144 | 1,144 | 0 | all in notarytool, labelled `APITaskManager onRequestCompletion:error:+N` (stripped binary) |
| Swift Build | 661 | 661 | 0 | 17 in IDEXCBuildSupportCore (including the PIF writers), 644 in SwiftPM.framework 25123 -> 25124 |

So in all six components, no instruction, branch, call or other constant changed between 27.0 and 27.1. The functions moved only because Apple's build directory changed, plus one build-date string. Evidence: `evidence/inix-643/review/<component>.json`.

## 2. Apple's 27.1 tools under dxrun against the 27.0 Mac captures

The Darwin root was built from the 27.1 image with `DXROOT_PIN=xcode-27.1-cirrus DXROOT_APP=Xcode_27.1.app`. These are new options of `fetchroot.sh`, `sysvol.py` and `dyldcache.py os-dmg`; their defaults are unchanged. The 27.1 image ships the same macOS as 27.0 (cryptex `A19FE379-...`), so the system half of the root is the same. Under dxrun, `xcodebuild -version` prints `Xcode 27.1` / `Build version 27A9275`. actool reports bundle version 25098, short version 27.1: the same actool build as 27.0.

| Tool and corpus | Mac capture (Xcode 27.0) | Result on 27.1 |
|---|---|---|
| actool, asset symbols: 146 probes of `compare_symbols_569.py` (`scripts/darwinuser/sym643.py`) | `examples/asset-oracle-xcode27/symbols/sym` | **146 of 146** `GeneratedAssetSymbols.swift` byte-equal, and every exit code equal. Where the Mac job kept `.h` and `-Index.plist` (the `symbols` scope), they are byte-equal too. The `symbols122b` scope kept only the Swift file. One case timed out at 300 s under load and passed at 1,200 s (79 s). This corpus exercises `parseQualifiedNames` (namespaces, conflicts, the exotic names). |
| actool, inix-528 probe: 39 catalogues on 2 platforms (`acrun.sh` of INIX-616) | `docs/research/artifacts/inix-528/oracle-xcode27/probe/actool` | **78 of 78** logs and partial plists byte-equal. 24 write no car, as on the Mac. **54 of 54 cars are `EQ-RELEASE`**: see below. tvOS, watchOS and visionOS stop with SIGABRT as they did under 27.0 dxrun (they need the simulator, INIX-597). |
| actool, corpus552: Swift Build's `S` and `C` command lines (`scripts/darwinuser/c552dx.py`) | `examples/asset-oracle-xcode27/c552` | **22 of 24** runs equal, including every dependency file and partial plist. The 5 cars are `EQ-RELEASE`; `AppIcon.icns` and the launch image are byte-equal. `i_tvos S`: the Swift file is byte-equal. The `.h` and the index are equal as sets once Apple's per-run scratch catalogue path (`/var/folders/.../Large-AppIcon-Scratch-<UUID>.xcassets`) is masked, but the order differs. The order also changed between two 27.1 runs here, so it is not repeatable on any host. `i_tvos C`: SIGABRT (tvOS, INIX-597). |
| ibtool macOS: 118 documents | `docs/research/artifacts/inix-519/oracle-xcode27/macos` | **118 of 118**: 64 byte-equal and 54 equal up to the order of the connections, as with 27.0 under dxrun (61 and 57). That order also varies between runs on the Mac (INIX-616). |
| ibtool iOS: 46 documents; tvOS: 1 | `.../oracle-xcode27/ios`, `tvos` | **46 of 46** and **1 of 1** byte-equal |

Evidence: `evidence/inix-643/dxrun-27.1/*.txt`, plus two 27.1 cars (`dxrun-27.1/cars/`).

### The one byte actool changes: the release name

Every car that 27.1 writes is the 27.0 Mac capture with one string changed in the CARHEADER, at offset 148, the authoring tool:

    27.0  "Xcode 27.0 (27A266a) via AssetCatalogAgent-AssetRuntime"
    27.1  "Xcode 27.1 (27A9275) via AssetCatalogAgent-AssetRuntime"

The string is the same length, and nothing else in any block changes. The two bytes the INIX-596 comparer already knows are also there: `IR-120(sw)` under dxrun against `(hw)` on the Mac (no Metal device). `scripts/darwinuser/car271.py` names this verdict `EQ-RELEASE`. Its self-test refuses any other difference.

That string is the only thing that has to change in the writers to fit 27.1:

- `watchcar.py`: `X27_AUTHORS` holds both strings. `INIX_ACTOOL_XCODE_RELEASE=27.1`, or `set_release("27.1")`, picks the 27.1 string in mode 27. If it is unset, the string stays 27.0, the release the committed oracles were captured on. Any other release is refused with `CarError`, never stamped with a wrong name. Every car writer goes through `stamp()`, so all of them get it.
- The actool stand-in's `--version` prints `short-bundle-version` 27.1 under the same variable. With `INIX_ACTOOL_XCODE=27 INIX_ACTOOL_XCODE_RELEASE=27.1` the output is byte-equal to Apple's 27.1 actool under dxrun. 27.2 is refused.
- `make_developer_dir.py` exports `INIX_ACTOOL_XCODE_RELEASE` from the Xcode version plist when it is 27.0 or 27.1.
- Test: `scripts/assets/selftest.py Release643`. It applies `stamp()` in mode 27 / 27.1 to the 27.0 Mac cars of two probes and requires the result to be byte-equal to the cars that Apple's 27.1 actool wrote. It also checks the version output and the refusals.

The dependency file (`actool-25098` record), the symbol files and the partial plists do not name the release, and they are equal as they are.

## 3. Accepted

`gate.py accept` has a new option, `--review REVIEW.json`. It needs `--reviewed`, and the review must cover exactly the changed functions of the report, per binary, with none unread. Its path, sha256 and counts are stored with the fit. Negative tests are in `gate.py --self-test`: no `--reviewed`, too few or too many functions, another tool or release, and unread functions are all refused.

All six components were accepted for 27.1 with their review and a `--reviewed` note. `fits.json` now also lists `scripts/swiftbuild/standins/symbols.py` as an actool writer, because it writes the asset symbol files.

## 4. Limits

- The review shows that the machine code did not change. It cannot show that data files (plists, nibs, strings) inside the bundles did not change. Those are not gated (`inix-586-intake.md` section 1), but the dxrun runs above compare actual outputs.
- llvm-lld, realitytool, signing and Swift Build were not run under dxrun on a corpus here. Their acceptance rests on the review alone: no code changed. Swift Build on Linux is built from source and does not run Apple's binaries.
- actool for tvOS, watchOS and visionOS cannot run under dxrun until INIX-597. For those platforms the evidence is the review (no code changed) together with the same car writer path.

## 5. Reproduce

```sh
W=/var/tmp/inix-643
export INIX_PYDEPS=$W/pydeps INIX_LIBLZFSE=$W/lib/liblzfse.so INIX_LAYER_CACHE=$W/layers DXROOT_PIN=xcode-27.1-cirrus DXROOT_APP=Xcode_27.1.app
python3 -I scripts/sdk/dyldcache.py os-dmg $W/os.dmg            # then mkroot.py extract, patch, unpac as in inix-596-darwin-userland.md
sh scripts/darwinuser/fetchroot.sh $W/root $W                   # 27.1 frameworks; link the 27.1 SDKs and CoreGlyphs as in inix-596
python3 -I scripts/sdk/refit.py extract --release 27.0 --tool actool,ibtool,llvm-lld,realitytool,signing,swift-build --out $W/refit   # and 27.1
python3 -I scripts/sdk/refit_review.py docs/research/evidence/inix-586/refit-27.0-27.1/actool.json $W/refit/27.0 $W/refit/27.1 --out REVIEW.json
DXRUN=$W/bin/dxrun DXROOT=$W/root python3 -I scripts/darwinuser/sym643.py --app Xcode_27.1.app --work $W/res/sym
DXRUN=$W/bin/dxrun DXROOT=$W/root python3 -I scripts/darwinuser/c552dx.py --app Xcode_27.1.app --work $W/res/c552
```

The download came to about 32 GB of layers. The root was 9.3 GB, built in about 2 h. The dxrun batches took about 4 h in two lanes.
