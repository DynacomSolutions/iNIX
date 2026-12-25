# INIX-023: shared-core package and API coverage manifest

Row 5.INIX-023. Result: **pass for host tests and compile; runtime on Apple platforms not run.**

## What was built

- `examples/shared-core/`: Swift package, library `ShareCore`, test target `ShareCoreTests` (23 XCTest cases). No dependencies.
  - `FoundationKit`: URL building and percent-encoding, Data and hex, FileManager file round trip, JSONSerialization.
  - `Models`: Codable struct with custom `CodingKeys`, optionals, nested values, raw-value enum, ISO 8601 dates, sorted-key encoding, `DecodingError` cases.
  - `Dates`: Calendar, DateFormatter, NumberFormatter and ISO8601DateFormatter. Every call takes an explicit locale and time zone, so results do not depend on the host.
  - `Concurrency`: an `actor` ledger, task groups, `Task.checkCancellation`, `withTaskCancellationHandler` and a timeout that races a task group.
  - `Errors`: typed throws (`throws(ShareError)`), `LocalizedError`, `Result` capture.
  - `Observing`: an `@Observable` class (macro expansion on every platform build).
- `examples/shared-core/coverage.json` (schema `schemas/coverage-v1.schema.json`): 24 capabilities. Each names the source symbol, the test (or build) that proves it, and a status per platform (`host-tested`, `cross-compiled`, `not-run`). All eight inventory rows owned by 5.INIX-023 (`docs/research/inix-003-api-inventory.csv`) are covered, including `swift-dep-scan` (new in 27), which is proved by the cross builds.
- `scripts/coverage/validate.py`: fails when a capability has no assertion or symbol, a named test or symbol does not exist or a test has no `XCT*` call, an owned inventory row has no capability, or a platform status claims more than the recorded builds and tests support. `--self-test` mutates the manifest seven ways and requires each to be rejected. `go test ./schemas/` checks the manifest against the schema and runs both validator modes; it also validates every committed evidence record.
- `scripts/coverage/cross_build.py` and `make_evidence.py` reproduce the builds and `docs/research/evidence/inix-023-evidence.json`.

## Results

| Platform | Method | Result |
|---|---|---|
| Linux x86-64 | `swift test` (Swift 6.4.1) | 23 tests, 0 failures |
| macOS arm64 | native SwiftPM, `--swift-sdk arm64-apple-macosx` | pass, 12 objects |
| iOS arm64 | native SwiftPM, `--swift-sdk arm64-apple-ios` | pass, 12 objects |
| iOS simulator arm64 | native SwiftPM, `--swift-sdk arm64-apple-ios-simulator` | pass, 12 objects |
| tvOS arm64 | direct swiftc, Xcode 27.0 SDK | pass, one object plus module |
| watchOS arm64_32 | direct swiftc, Xcode 27.0 SDK | pass, one object plus module |
| visionOS arm64 | direct swiftc, Xcode 27.0 SDK | pass, one object plus module |

Cross builds are compile-only for a library: nothing is linked, signed or run. The coverage manifest therefore marks every non-Linux status `cross-compiled`, never `host-tested`, and the evidence record keeps `runtime` as `unverified`.

## Findings

1. **The global Swift SDK bundle lost its Clang headers.** `~/.swiftpm/swift-sdks/darwin.artifactbundle/Developer/Toolchains/XcodeDefault.xctoolchain/usr/lib/clang/17/` has no `include` directory (directory mtime 2026-10-17 10:06 ICT, after the INIX-013 run). `lib/swift/clang` is a link into it. Any `import Foundation` for Darwin then fails with `module '_c_standard_library_obsolete' requires feature 'found_incompatible_headers__check_search_paths'`, even for a one-line file. This run did not touch the bundle. The workaround is a scratch resource directory built from the Linux toolchain (as in `scripts/tvos/run.py`), passed after the SDK's own with `-Xswiftc -resource-dir -Xswiftc DIR` (the last option wins). `-Xcc -isystem` alone and `-Xcc -resource-dir` did not help. Someone should restore the bundle's `include` directory.
2. Cold module caches are slow: each Darwin SDK compiles its `.swiftinterface` files once per scratch path. On a host with load above 100 a single platform took about five minutes.
3. The `@Observable` macro expands during Darwin cross builds with the Linux toolchain's plugins; no macro server was needed.
4. Corelibs Foundation differs from Apple Foundation in one tested place: `NumberFormatter` ignores `maximumFractionDigits` when the value has more digits (1234567.891 with two fraction digits gives three digits on Linux). The test uses a value that does not need rounding. Apple behaviour is untested.

## Linking platform apps to probes

Later app rows consume the same library. `coverage.json` lists them as `planned` consumers: 6.INIX-029 (iOS/iPadOS), 6.INIX-031 (tvOS), 6.INIX-032 (macOS), 7.INIX-035 (watchOS), 7.INIX-037 (visionOS). Flip a consumer to `linked` only once its package depends on `ShareCore`. This row does not create those apps.

## Not covered

Rows 5.INIX-024 to 5.INIX-028 (persistence, networking, UI, media, system services, canaries) are not duplicated. The Foundation URLSession, SQLite and Keychain surfaces belong to 5.INIX-024. Link and runtime assertions for the Darwin platforms are `not-run`; the 40 runtime rows in the evidence record are `not_run`.

## Reproduce

```sh
swift test --package-path examples/shared-core
python3 -I scripts/coverage/cross_build.py --downloads DL --work WORK --repo . --out results.json
python3 -I scripts/coverage/validate.py && python3 -I scripts/coverage/validate.py --self-test
go test ./schemas/
```
