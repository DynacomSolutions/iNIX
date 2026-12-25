# INIX-187 and INIX-188: remaining codesign stand-in options

Rows 3.INIX-187 and 3.INIX-188. Date 2026-10-18. Result: **partial. The Linux `codesign` stand-in (`scripts/swiftbuild/standins/codesign.py`) no longer accepts and ignores any option: each one is implemented or fails with exit 1 and a message. Nothing ran on Apple hardware, and no signature was checked by macOS.** Inputs: Swift Build `swift-6.4.1-RELEASE` with the patches of 3.INIX-121/150 (`CodeSign.swift`, `SwiftStdLibTool`), rcodesign 0.29.0.

## 1. What Swift Build really passes (3.INIX-187)

`CodesignToolSpec.constructCodesignTasks` builds `codesign --force --sign ID`, then in this order: `--keychain K` (only if `CODE_SIGN_KEYCHAIN` is set), `OTHER_CODE_SIGN_FLAGS` verbatim, one `-o a,b,c` from `ENABLE_LIBRARY_VALIDATION` (`library`), `CODE_SIGN_RESTRICT` (`restrict`) and `ENABLE_HARDENED_RUNTIME` (`runtime`; never on simulators), `--entitlements F`, `--requirements "=designated => ..."` only when the client supplies designated requirements (swbuild passes none), `--timestamp=none` (Debug), `--preserve-metadata=identifier,entitlements,flags` (re-sign tasks only), `--generate-entitlement-der`, `--launch-constraint-self|parent|responsible F`, `--library-constraint F`, then the path. `swift-stdlib-tool`, run by CopySwiftLibs, calls `codesign -r- --display PATH` (a probe) and `codesign --force --sign - --verbose PATH`. The `bd` case of `e2e_sign.sh` failed with `unsupported option --verbose` while this change rejected `--verbose`, which found the second call; `--verbose` and `-v` are therefore accepted (they only add logging).

| option | Swift Build passes it | stand-in now |
|---|---|---|
| `--keychain` | with `CODE_SIGN_KEYCHAIN` | fails: no key material is ever used |
| `-r`, `--requirements` | with client designated requirements; users via `OTHER_CODE_SIGN_FLAGS` | compiled requirement file (single `0xfade0c00` blob, or a `0xfade0c01` set with a designated entry) becomes `--code-requirements-file`; `=text` or a text file fails, because rcodesign has no requirement compiler |
| `--preserve-metadata=LIST` | re-sign tasks | `identifier`, `entitlements`, `requirements`, `flags` read from the existing signature (`rcodesign extract signature-raw`, parsed here); anything else, an empty list or a bare option fails |
| `-v`, `--verbose` | `swift-stdlib-tool` | accepted, no effect |
| `--generate-pre-encrypt-hashes` | no | fails |
| bare `--timestamp` | no (only `--timestamp=none`) | fails: it asks for a timestamp server |
| `--launch-constraint-*`, `--library-constraint` | with the `LAUNCH_CONSTRAINT_*`, `LIBRARY_LOAD_CONSTRAINT` settings | fail as unknown options; rcodesign has `--launch-constraints-*-file`, not mapped yet (INIX-222) |

`--preserve-metadata` detail: a file takes its identifier, flags, entitlements and designated requirement from its old signature unless the command line sets them; a bundle takes flags and entitlements from its main executable (`CFBundleExecutable`) and its identifier from `Info.plist`. An unsigned target keeps nothing. Flags `restrict` or `linker-signed` in the old signature fail (see 2). Re-signing: rcodesign keeps the entitlements, flags and identifier of an existing signature (checked: signing again with no `-e` or flags leaves slots 5 and 7 and the flags), where `codesign --force` starts from nothing. The stand-in therefore fails when the target (or a bundle's main executable) already carries entitlements and the call has no `--entitlements` or `--preserve-metadata=entitlements`, or already carries flags and the call has no `--options` or `--preserve-metadata=flags`; explicit values replace the old ones, and a file without `--identifier` takes its file name, as codesign does. A requirement is not inherited.

## 2. `--options` and `--deep` (3.INIX-188)

`--options` (also `-o`, comma list, repeated) takes `host`, `hard`, `kill`, `expires`, `library`, `runtime` and `adhoc` (implied by the identity, so no flag). Each becomes one `--code-signature-flags NAME` (rcodesign rejects a comma list). Checked with `rcodesign print-signature-info`: `host` gives `HOST`, `hard` `FORCE_HARD`, `kill` `FORCE_KILL`, `expires` `FORCE_EXPIRATION`, `library` `LIBRARY_VALIDATION`, `runtime` `RUNTIME`, each beside `ADHOC`. `restrict` (`CS_RESTRICT`, which Swift Build passes for `CODE_SIGN_RESTRICT`) makes rcodesign fail, and `linker-signed` is accepted by rcodesign but writes nothing, so both fail in the stand-in (INIX-221). `codesign_assert.py --flags LIST` asserts the exact flag set; `--requirement TEXT` asserts the designated requirement.

`--deep`: rcodesign 0.29.0 signs nested bundles but applies `--code-signature-flags`, `-e` and the requirements file to the top bundle only (checked: with `--code-signature-flags hard`, and with `main:hard`, the nested XPC service stays `ADHOC`). Codesign would apply them to the nested code. The stand-in therefore fails `--deep` together with `--entitlements`, `--options`, `--requirements` or `--preserve-metadata`, and accepts a plain `--deep`. Per-bundle entitlements stay the one-call-per-path contract of 3.INIX-166.

## 3. Results

- `python3 -I scripts/swiftbuild/standins/selftest166.py` offline (fake rcodesign): argument mapping, the loud failures (every rejected option above), assertion parser. With `INIX_RCODESIGN`: each option alone and all six together, a compiled requirement set, `--preserve-metadata` on a file and a bundle, explicit `--options` overriding preserved flags, plain `--deep`.
- `scripts/swiftbuild/standins/selftest.py` passes. `e2e_sign.sh` (Swift Build builds the iOS app for device, simulator and back-deployment through the stand-in) passes.
- `scripts/macos-lab/run.py` negative `neg-standin-bad-options` now uses `restrict`, since `kill` is valid. The lab was not re-run.

## 4. Not done

- `restrict` and `linker-signed` flags: INIX-221.
- Launch and library constraints, compiling requirement text: INIX-222.
- A re-sign that should drop old entitlements or flags fails instead of stripping the signature first; rcodesign has no strip command.
- `codesign --display` and `--verify`, used by the `-r- --display` probe, are not implemented (the probe's failure is tolerated by `swift-stdlib-tool`).
