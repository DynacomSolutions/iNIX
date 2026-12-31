# Parity Invariant: Zero Gaps and Performance Parity

This document defines the binding engineering invariants for `DynacomSolutions/iNIX`. Every pull request, issue, matrix update, and implementation task must follow these rules.

## 1. Zero Parity Gaps and Zero Silent Downgrades

Do not mark any Apple ARM capability as `Dropped`, `Gap`, `Unsupported`, or `Deferred`.

This rule applies to every Apple Silicon and ARM platform:

- iOS (`arm64`)
- iPadOS (`arm64`)
- tvOS (`arm64`)
- macOS (`arm64`)
- watchOS (`arm64`)
- visionOS (`arm64`)

This rule covers every capability layer:

- Build graphs, SwiftPM, Cargo, Clang, and `xcodebuild` compatibility
- Linking and slice generation (`arm64`, `arm64e`, and device slices)
- Resource compilers (`actool`, `ibtool`, `momc`, Metal, Core ML, `.xcstrings`, and Icon Composer)
- Code signing, entitlements, provisioning, and packaging (`.app`, `.ipa`, `.pkg`, `.dmg`, `.xcarchive`)
- Notarisation, stapling, and Gatekeeper verification
- Simulator runtimes, device launch, and headless rendering
- Unit tests, UI tests, XCUITest, Swift Testing, previews, and GUI automation

Do not silently reduce scope, downgrade a requirement, weaken an invariant test, or replace real execution with a stub to make a check pass.

## 2. Only `x86_64` Is Deferred

Intel `macOS x86_64` and Rosetta are the only deferred targets.

Every Apple Silicon and ARM capability stays in scope for full `Verified` parity. Do not defer an ARM platform, toolchain step, runtime feature, or test category because it is hard or requires additional infrastructure.

## 3. Yellow `Needs Hardware`, Never Red `Dropped / Gap`

This rule is absolute across all status reports, matrices, dashboards, and CI summaries.

- Any capability implemented or in progress on Linux that waits for physical Apple hardware verification (MacBook, iPhone, iPad, Apple TV, Apple Watch, Vision Pro, or hardware parity runner sign-off) must be **yellow (`Needs Hardware` / warning)**.
- Never mark a capability waiting on hardware verification as **red (`Dropped / Gap` / `fail` / `Unsupported`)**.
- Never place any non-`x86_64` capability in a red `Dropped`, `Gap`, `Unsupported`, or `Deferred` state.
- Reserve red exclusively for actual broken checks or regressions that require code or environment fixes.

## 4. Performance Parity Bar (`>= 1:1`)

Every Apple ARM capability must meet or beat `1:1` native macOS / Apple Silicon performance.

- Track performance parity alongside functional parity for every capability.
- Measure against a native macOS / Apple Silicon baseline where applicable.
- A regression below `1:1` native performance blocks completion of the capability.
- Do not trade away correctness or determinism to hit performance numbers.

## 5. `Partial` Is Temporary

A `Partial` status is strictly temporary while remaining implementation or verification work is in progress.

- Drive every `Partial` capability to green `Verified` full parity at `>= 1:1` native Apple Silicon performance.
- Never treat `Partial` as a final or accepted steady state.
- When you record a `Partial` item, name the exact missing implementation or verification work required to reach `Verified`.

## 6. Enforcement in Pull Requests and Reviews

- Reject any change that introduces `Dropped`, `Gap`, `Unsupported`, or `Deferred` for a non-`x86_64` capability.
- Reject any matrix, report, or UI that renders a `Needs Hardware` item in red instead of yellow.
- Reject any change that removes or weakens parity, regression, or performance checks.
- Verify public repository hygiene with `python3 -I scripts/ci/check_oss_hygiene.py --tree --strict --public-ci`.
- See [Full Apple ARM Regression Suite](arm-regression-suite.md) for the on-demand regression workflow covering these targets.
