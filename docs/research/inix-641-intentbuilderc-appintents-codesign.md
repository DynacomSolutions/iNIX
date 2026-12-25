# 4.INIX-641: intentbuilderc, App Intents metadata and codesign under dxrun, against a Mac oracle

Follow-up (b) of 4.INIX-616 (docs/research/inix-596-darwin-userland.md). That row made `intentbuilderc` start under dxrun but had no Mac
oracle; App Intents' metadata processor and `codesign` were not tried.

## Result

All 22 replayed steps are equal to one Mac capture (22 of 22):

| tool | steps | verdict |
|---|---|---|
| `intentbuilderc generate` | Swift and Objective-C, two fixtures (4) | byte-equal files, equal logs and exit codes |
| `intentbuilderc compile` | two fixtures, twice each (4) | `Soup`: byte-equal apart from `INIntentDefinitionSystemVersion` (EQ-SYSVER, see below). `Broken`: exit code 1 and the same three validation errors on both sides |
| `appintentsmetadataprocessor` | two runs (2) | `Metadata.appintents/{extract.actionsdata,version.json}` byte-equal, exit code 0, same log |
| `codesign` | ad hoc: plain, `-i`, `--options runtime`, `--entitlements`; each signed, then `-v --strict` and `-d -vvv` (12) | signed binaries byte-equal (same CDHash), verify exit 0, display output equal |

So the acceptance holds: one Mac capture of `generate` and `compile` for a fixture `.intentdefinition` is equal under dxrun, and the App
Intents metadata processor and `codesign` run under dxrun and match the Mac. Nothing was refused.

Evidence: docs/research/artifacts/inix-641/oracle (the Mac capture, run 41534057237), docs/research/artifacts/inix-641/dxrun (the replay
tree) and docs/research/artifacts/inix-641/replay-run.txt (the replay's exit codes and verdicts). The runner cell
`darwinuser-intents641-compare` repeats the comparison of the two committed trees offline; `darwinuser-intents641-selftest` checks the
comparison rules.

## Method

- **Fixtures** (own content, scripts/darwinuser/fixtures/intents): `Soup.intentdefinition` (namespace `Fx641`, an `OrderSoup` intent with
  object, integer, enum and string parameters, three response codes and a custom `Soup` type) and `Broken.intentdefinition` (the same
  without the voice-only prompt dialogs, so `compile` fails validation).
- **Mac side**: scripts/darwinuser/oracle641.sh, workflow apple-tools-oracle.yml, `mode=intents641 runner=xcode27` (Xcode 27.0 27A266a,
  macOS 26.5 25F71, Xcode at /Volumes/Xcode/Xcode.app). It records every step's exit code, log and argv in `cmds.txt`, builds the App
  Intents input (swiftc with `-emit-const-values`, linked unsigned) and the unsigned C program for codesign, and prints the output tree as a
  tarball in the log. Every step may fail; the exit code is the evidence.
- **Linux side**: `scripts/darwinuser/intents641.py run ORACLE ROOT` stages the fixtures and the Mac-built inputs at the Mac's paths inside
  the Darwin root, links the Mac's Xcode path to the root's Xcode_27.app, replays each `ib-*`, `ai-meta-*` and `cs-*` command line under
  dxrun with scripts/darwinuser/run.sh and compares step by step. swiftc, ld and clang are not replayed: the Mac builds those inputs,
  because the root's `ld64.lld` cannot read Xcode 27's `.tbd` files (`arm64e.x1`).
- **Comparison**: exit code, log and every output file byte for byte. Two normalisations, both tested by the self-test:
  - Logs are compared without the NSLog time stamp and process and thread IDs (`appintentsmetadataprocessor` prints them on each line).
  - **EQ-SYSVER**: a compiled `.intentdefinition` that differs only in `INIntentDefinitionSystemVersion`. intentbuilderc writes the
    ProductBuildVersion of the macOS that ran it: 25F71 on the Mac pool, 25G83 under dxrun (the Darwin root's SystemVersion.plist, macOS
    26.6.2 from the Cirrus image). Any other difference is still DIFF.
  - EQ-ORDER (resolvableInputTypes order, 5.INIX-252) is kept in the rules but was not needed: the processor's two outputs were
    byte-equal on the Mac and under dxrun.

## Findings

- **intentbuilderc is deterministic only when the fixture names its IDs.** `compile` adds `INIntentParameterUnsupportedReasons` with random
  IDs and an `INIntentHash` when the source lacks them, so two runs differ. Both fixtures give the integer parameter its three unsupported
  reasons with fixed IDs; then the Mac repeats itself (comp and comp2 equal) and so does dxrun.
- **Extended attributes.** On the Mac, intentbuilderc's generated files carry `com.apple.TextEncoding`; the macOS tar wrote them as
  AppleDouble `._*` members. They are not part of the comparison (removed from the committed oracle); oracle641.sh now tars with
  `COPYFILE_DISABLE=1 --no-xattrs`.
- **appintentsmetadataprocessor's closure.** Beyond `sysvol.py closure` of the binary (which brings `AppIntentsMetadataExtractor.framework`
  and its dependencies), it loads `@rpath/XcodeDefaultTools-6.4.0.34.1/../libSwiftDiagnostics.dylib` and the other swift-syntax host
  libraries. Those are read from the image's `usr/lib/swift/host/libSwift*.dylib`, and the directory `XcodeDefaultTools-6.4.0.34.1` must
  exist for the `..` to resolve (`tree` of it, one 31-byte header). With those it runs in about 8 s under qemu on <ci-node>.
- **Unknown options only warn.** `appintentsmetadataprocessor` prints `warning: Unknown argument` for an option it does not know and goes on,
  so a wrong flag would not fail the step; the oracle's log shows no such warning for the flags oracle641.sh passes.
- **codesign** needs only `closure` of `/usr/bin/codesign` from the system volume. Ad hoc signing writes the same bytes as the Mac, since
  `--timestamp=none` and the ad hoc identity leave nothing host-specific in the signature.

## Not covered

- Signing with a certificate identity (needs the keychain and `securityd`), notarisation and `--timestamp`: out of scope here.
- `intentbuilderc` for other platforms' deployment targets and `appintentsnltrainingprocessor` (App Shortcuts training) were not captured.

## Reproduce

```sh
R=/var/tmp/inix-641/root   # the 4.INIX-616 root, plus:
export INIX_PYDEPS=... INIX_LAYER_CACHE=... INIX_LIBLZFSE=...; S=scripts/darwinuser/sysvol.py
TC=/Applications/Xcode_27.app/Contents/Developer/Toolchains/XcodeDefault.xctoolchain; H=$TC/usr/lib/swift/host
printf 'closure\t/usr/bin/codesign\t%s\n' $R | python3 -I $S many
printf 'closure\t%s/usr/bin/appintentsmetadataprocessor\t%s\n' $TC $R | SYSVOL_NAME=Data python3 -I $S many
#   and `get` each $H/libSwift*.dylib missing from $R, then `tree` $H/XcodeDefaultTools-6.4.0.34.1 (SYSVOL_NAME=Data)
gh workflow run apple-tools-oracle.yml --ref inix-641 -f mode=intents641 -f runner=xcode27   # unpack the log's tarball to ORACLE
DXRUN=.../dxrun python3 -I scripts/darwinuser/intents641.py run ORACLE $R
python3 -I scripts/darwinuser/intents641.py compare docs/research/artifacts/inix-641/dxrun docs/research/artifacts/inix-641/oracle
```
