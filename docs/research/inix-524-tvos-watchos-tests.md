# INIX-524: Swift Testing and XCTest on the tvOS and watchOS 27.0 simulators

Task: 2.INIX-524 (gap G9 of `inix-059-architecture.md`, follow-up of `inix-500-swift-testing-uiscene.md`). Run date 2026-10-29. Reference only. **Simulator, not device.** Logs: `docs/research/artifacts/inix-524-run.txt` (marker lines of the two runs). visionOS was not run (10.INIX-485 is parked).

## 1. Verdict

Done. The Linux-built `UnitTests.xctest` (XCTest) and `SwiftTests.xctest` (Swift Testing, `@Test`) run under `xcodebuild test-without-building` on the tvOS 27.0 and watchOS 27.0 simulators, hostless and hosted, Xcode 27.0, workflow `xctest-oracle.yml` job `xctest-oracle27`, script `scripts/xctest/oracle524.sh`. The bundles come from `run.py --only tvsimulator,watchsimulator` (`examples/xctest-oracle/bundles-tvwatch.tar.gz`). The tvOS result needed no `run.py` change; the watchOS hosted run needed a different host app (section 3).

## 2. Results

| Run | tvOS 27.0 (run 40821726359) | watchOS 27.0 (run 40857061722) |
|---|---|---|
| `UnitTests`, hostless `.xctestrun` (platform `xctest` agent) | 3 tests, 0 failures | 3 tests, 0 failures |
| `SwiftTests`, hostless | `Test run with 2 tests in 1 suite passed` | same |
| `UnitTests`, hosted by the Linux-built host (`libXCTestBundleInject` in `DYLD_INSERT_LIBRARIES`) | 3 tests, 0 failures | 3 tests, 0 failures |
| `SwiftTests`, hosted | `Test run with 2 tests in 1 suite passed` | same |

All four cells print `** TEST EXECUTE SUCCEEDED **`, `xcodebuild exit 0`. The XCTest side prints `Executed 0 tests` for the `SwiftTests` bundle, as on iOS (inix-500); the `@Test` functions run in the Swift Testing report. Both platform developer folders ship `libXCTestBundleInject.dylib`. `oracle524.sh` builds the `.xctestrun` the same way as `oracle500c.sh`, with the platform name changed.

## 3. What watchOS needed (run.py)

The hosted watchOS run failed three times before it passed (runs 40821726359, 40829849785, 40839954311, 40842702304 fail, 40857061722 passes; hosted exit 142 = 240 s timeout, no tests):

| Host | Result |
|---|---|
| Foundation-only `Host.swift` (prints and exits) | process exits at once, the injected bundles never load; the log only shows the launch parameters |
| SwiftUI host, `WKApplication` only | install fails: `InvalidCompanionAppBundleIdentifier` (a watch app needs a companion, `WKRunsIndependentlyOfCompanionApp` or `WKWatchOnly`) |
| SwiftUI host, `WKApplication` + `WKRunsIndependentlyOfCompanionApp` + `WKWatchOnly` | `WatchOnlyAndRunsIndependentlyNotAllowed` |
| SwiftUI host, `WKApplication` + `WKWatchOnly` | installs, launches, both bundles run (the working form, as the `WatchLab` app) |

So `run.py` now builds the watchOS host from `examples/xctest-probe/Host/Host.swift` as a SwiftUI `App` (links SwiftUI instead of Foundation only) and puts `WKWatchOnly` in its Info.plist. The 197 assembler checks per target still pass (0 failed), as do the negatives. Nothing else changed in `run.py`: the `SwiftTests` link (Testing, XCTest, `-lXCTestSwiftSupport`) from inix-500 and the UIScene manifest (UIKit targets only) already carried over to tvOS. The tvOS host is the UIKit scene host and needed nothing.

## 4. Not done

- `UITests`/`LaunchUITests` on tvOS and watchOS (that is 10.INIX-495, `inix-495-uitest-runners.md`).
- The tvOS run used the bundles built before the watchOS host change; the tvOS bundles are unchanged by it (rebuilt tarball differs only in the watchOS host).
- Not run on watchOS device or arm64_32 (simulator only); visionOS parked.

## 5. Reproduce

```
python3 -I scripts/xctest/run.py --downloads DIR --work DIR --repo . --out ev.json --only tvsimulator,watchsimulator
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref inix-524 -f ref=inix-524 -f script=scripts/xctest/oracle524.sh -f runner=xcode27
```
`INIX_524_TARGETS="tvos watchos"` selects the platforms (default both).
