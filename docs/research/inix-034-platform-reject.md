# INIX-034: platform-specific resource and API rejection

Row 6.INIX-034. Date 2026-10-18. Result: **pass for the five kinds on the five lab families; Linux cross-build only, nothing executed.** One consolidated negative suite over the 6.INIX-029 to 033 labs: a wrong SDK, a wrong target triple, an unavailable symbol, an extension-unsafe API and a missing resource each fail with a specific diagnostic that the suite asserts by substring. Exit status alone never counts.

## 1. Method

- `scripts/platform-reject/matrix.py` classifies the negatives already recorded in the lab evidence (`docs/research/evidence/inix-029..033-evidence.json`) into the five kinds and counts a cell as covered only when the lab negative passed and recorded a non-empty `expected_failure`. Those negatives are reused, not repeated.
- The same file lists the probes that add what the labs lacked (`PROBES`). `scripts/platform-reject/run.py` runs them against the Xcode 27.0 SDKs with the pinned `swiftc` 6.4.1, `clang` and `ld64.lld` 23.1.3, asserts every expected substring in the output, and runs a control (same input, fault removed, exit 0) beside the extension-unsafe, link and resource probes so a rejection cannot be a broken harness.
- `scripts/platform-reject/selftest.py` is the offline cell: it re-derives the coverage from the committed evidence, shows that a hole is reported, runs the Python resource-compiler probes (`ibtool` and `actool` stand-ins) and rejects synthetic tvOS bundles that miss the privacy manifest or the Top Shelf extension or that carry iOS binaries.

## 2. Coverage

Cells show lab negatives reused plus new probes. `n/a` is argued below.

| Family | wrong SDK | wrong triple | unavailable symbol | extension-unsafe API | missing resource |
|---|---|---|---|---|---|
| ios | 2 lab + 1 new | 3 lab + 1 new | 3 lab + 0 new | n/a | 3 lab + 0 new |
| ios-extensions | 2 lab + 0 new | 3 lab + 0 new | 1 lab + 0 new | 1 lab + 0 new | 2 lab + 0 new |
| tvos | 2 lab + 3 new | 2 lab + 4 new | 2 lab + 3 new | 0 lab + 1 new | 1 lab + 3 new |
| macos | 1 lab + 1 new | 2 lab + 1 new | 2 lab + 1 new | n/a | 0 lab + 3 new |
| catalyst | 0 lab + 1 new | 2 lab + 0 new | 1 lab + 0 new | 0 lab + 1 new | 1 lab + 0 new |

Cells that cannot exist: the iOS app has no extension (the iOS extensions lab holds that kind); the Xcode 27.0 MacOSX SDK has no AppKit header with `EXTENSION_UNAVAILABLE`, which `run.py` re-checks (`check-macos-appkit-extension-unavailable`, grep exit 1), so a macOS extension-unsafe negative is not possible and the cell turns into a gap if a later SDK adds one.

## 3. New probes and their diagnostics

| Kind | Probe | Diagnostic asserted |
|---|---|---|
| wrong SDK | tvOS, iOS, macOS and Mac Catalyst triple against another platform's SDK (compile) | `using sysroot for 'iOS 27.0' but targeting 'arm64-apple-tvos27.0.0'` and `unable to load standard library for target ...` |
| wrong SDK | tvOS link against the iPhoneOS SDK | `is incompatible with arm64 (tvOS27.0.0)` |
| wrong SDK | tvOS SDK path absent | `no such SDK: /nonexistent/AppleTVOS26.0.sdk`, then `unable to load standard library` |
| wrong triple | tvOS, iOS and macOS objects linked as another platform | `tv.o has platform tvOS, which is different from target platform iOS` (and the other pairs) |
| wrong triple | `x86_64-apple-tvos27.0` (device) | `inferring simulator environment ...` then `unable to load standard library for target 'x86_64-apple-tvos27.0-simulator'` |
| wrong triple | unknown OS `tvosx27.0` | `unable to load standard library for target 'arm64-apple-tvosx27.0'` |
| unavailable symbol | `@available(tvOS 99, *)` and `@available(macOS 99, *)`; absent member; iOS-only header on tvOS | `is only available in tvOS 99 or newer`, `has no member`, `'CoreMotion/CoreMotion.h' file not found` |
| extension-unsafe API | `UIApplication.shared` with `-application-extension` on tvOS and Mac Catalyst | `'shared' is unavailable in application extensions for tvOS` / `for Mac Catalyst`; the build without the flag succeeds |
| missing resource | `ibtool` stand-in for `appletvos` and `macosx`; `actool` stand-in with an absent catalogue (tvOS, macOS); `-framework CoreMotion` on tvOS; `-framework UIKit` on macOS | `unsupported platform 'appletvos'`, `asset catalogue not found`, `framework not found for -framework CoreMotion` |

## 4. Findings

- No silent iOS fallback was found. A tvOS, macOS or Catalyst triple with an iOS SDK, an iOS triple with a tvOS SDK and an absent SDK all stop with a diagnostic naming both platforms; a tvOS bundle built from iOS binaries fails the `LC_BUILD_VERSION platform appletvos` check.
- Swift reports a wrong or absent SDK as `unable to load standard library`, preceded by a warning that names the mismatch. The warning is the actionable part; the suite asserts both lines.
- `swiftc` rewrites `x86_64-apple-tvos27.0` to the simulator environment with a warning and then fails because the device SDK has no x86_64 stdlib. The failure is clear, but the rewrite means a typo does not fail at the triple.
- The absent-SDK probe fails because the standard library cannot be loaded, not because of the missing path; `swiftc` itself only warns about the path.

## 5. Not covered

Nothing ran on Apple hardware. watchOS and visionOS labs (6.INIX-035, 6.INIX-037) are not part of this matrix. Bundle-level checks (usage strings, extension points, layout) are those of the labs and are reused as recorded; this suite adds no new bundle assembly beyond the synthetic tvOS cases.

Evidence: `docs/research/evidence/inix-034-evidence.json`. Cells: `platform-reject-selftest` (offline) and `platform-reject-run` (toolchain) in `scripts/runner/manifest.json`.
