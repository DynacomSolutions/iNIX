# 10.INIX-695: the visionOS unit-test bundles under dxrun

This row follows 10.INIX-674 (`inix-674-watch-vision-runtime.md`) and 10.INIX-690 (`inix-690-watchos-swiftui-launch.md`). It owns the
capability matrix's visionOS `test` gap. 674 matched visionOS install, uninstall, spawn and the `Control.xctest` negative control. It
ran no visionOS UnitTests or SwiftTests, because `bundles-tvwatch.tar.gz` holds no visionOS bundle.

The work is black-box. No Apple binary is disassembled, decompiled or patched, the shared cache included (`FETCHSIM_NO_PATCH=1`, as in
674). Only Apple's command-line tools and the Linux-built bundles are run.

## Result: done (logic tests)

On Linux under dxrun, the Linux-built visionOS `UnitTests.xctest` and `SwiftTests.xctest` run through the XRSimulator `Agents/xctest`
and print what the Mac prints, with dates and durations masked. The Mac oracle is workflow `xctest-oracle.yml` run 42062326186
(dispatched from main with `ref=inix-695` at `21f0bd5f`, runner xcode27, `scripts/darwinuser/oracle674.sh`), kept as
`artifacts/inix-695/mac-oracle695.txt`: the job log with its job, step and timestamp columns removed, from the first `=== INIX-674`
marker to the last.

`python3 -I scripts/darwinuser/wv674_eq.py xros docs/research/artifacts/inix-695/mac-oracle695.txt docs/research/artifacts/inix-695/linux-xros.txt`
gives `xros: ok`, with **22 EQ and 3 refused** (`artifacts/inix-695/eq-xros.txt`). Under 674 it was 20 EQ and 3 refused, with no unit
tests:

| Step | Mac (run 42062326186) | Linux (695) |
|---|---|---|
| catalogue, create, boot, spawn, install, listapps, uninstall, container after uninstall, lab-alive, shutdown, delete | as 674 | EQ (19 steps) |
| XCTest `Control.xctest` (negative control) | `Executed 3 tests, with 1 failure`, exit 1 | EQ |
| **XCTest `UnitTests.xctest`** | `Executed 3 tests, with 0 failures`, exit 0 | **EQ** |
| **Swift Testing `SwiftTests.xctest`** | `Test run with 2 tests in 1 suite passed`, exit 0 | **EQ** (sorted lines, `Target Platform: arm64-apple-xros1.0-simulator` on both) |
| launch the probe, launch VisionLab, terminate | SurfBoard crashes (exit 5, terminate 64) | refused, no oracle (unchanged from 674, 10.INIX-485) |

The same run reran watchOS. `wv674_eq.py watchos` of that section against 690's capture (`artifacts/inix-690/linux-watchos.txt`)
still gives 22 EQ and 3 refused (`artifacts/inix-695/eq-watchos.txt`), as against run 41918693372. The manifest's watchOS cell keeps
the 674 oracle; the visionOS cell reads the 695 one.

The matrix's visionOS `test` moves from `partial` to `demonstrated` (basis simulator) for logic tests. Out of scope:

- XCUITest. It needs a running UI app, and on the Mac VM every visionOS launch fails (SurfBoard, 10.INIX-485), so there is no oracle.
- Devices. Simulators only.

### Steps with no Mac record

Before the oracle run, the two steps had no Mac record. For such a step `wv674_eq.py` prints `NO ORACLE`, sets the step beside the
same step of the other platform's Mac section (the Swift Testing `Target Platform` line left out), and does not count it. Against run
41918693372, both visionOS steps gave `same exit and lines` against the watchOS Mac. That check stays in the script for later lanes; it
is a proxy, never an oracle.

## The xros lane with 690's `memory_warning_simulation`

690 made `simctl.py create` write `data/var/run/memory_warning_simulation` and never ran the visionOS lane after that. This row's run is
that re-check. The file is there (`SIMULATOR_MEMORY_WARNINGS` in the probe's environment names it), every step 674 matched still matches,
and the three launch steps behave as in 674 (VisionLab starts, launch exit 0, terminate exit 0). Nothing regressed.

## Files

| File | Change |
|---|---|
| `examples/xctest-oracle/bundles-xr.tar.gz` | new: `xrsimulator/UIProbe.app` with `UnitTests`, `SwiftTests`, `UITests` and `LaunchUITests`, from `scripts/xctest/run.py --only xrsimulator` (197 checks, 0 failed; 3 negatives pass; `ALL OK`). Packed with sorted names, owner 0 and a fixed mtime, gzip `-n`. sha256 `7389b884e82d69ece21eb883896df2f6a982f864a6f2f0167d332bd9a9b4f6d1` |
| `scripts/darwinuser/wv674.sh` | runs `xctest-unittests` and `xctest-swifttests` on both platforms: watchOS from `bundles-tvwatch.tar.gz`, visionOS from `bundles-xr.tar.gz` |
| `scripts/darwinuser/wv674_eq.py` | `NO_ORACLE`: a Linux step the Mac capture lacks is printed `NO ORACLE` with the proxy result and not counted; the self-test checks that |
| `scripts/runner/manifest.json` | `darwinuser-wv674-xros-compare` reads the 695 capture and the 695 Mac oracle |
| `scripts/capability-matrix/stages.json` | visionOS `test`: `partial` to `demonstrated` (basis simulator, logic tests); cites run 42062326186 and the captures; the owner field (10.INIX-691 on main) is dropped as the gap closes |
| `docs/research/artifacts/inix-695/` | `linux-xros.txt` (the lane), `mac-oracle695.txt` (run 42062326186), `eq-xros.txt` and `eq-watchos.txt` (the comparisons) |

## The Mac oracle

The command used, for a rerun:

```
gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref main \
  -f ref=inix-695 -f script=scripts/darwinuser/oracle674.sh -f runner=xcode27
```

That is job `xctest-oracle27` on `[apple-builder, apple-xcode27]` (Xcode 27.0). The xros section ran from 16:17:13 to 16:18:52 UTC.

## Reproduce

```
python3 -I scripts/xctest/run.py --downloads DOWNLOADS --work W --repo . --out ev.json --only xrsimulator
sh scripts/darwinuser/build.sh /var/tmp/inix-695/bin/dxrun
# runtime and root as in inix-674 (FETCHSIM_NO_PATCH=1)
INIX_SIMRUNTIME=RT/xros.simruntime DXRUN=/var/tmp/inix-695/bin/dxrun DXROOT=<root> MACHBROKER=<broker> \
  systemd-run --user --scope -p IOWeight=10 timeout 10800 bash scripts/darwinuser/wv674.sh xros > linux-xros.txt
python3 -I scripts/darwinuser/wv674_eq.py xros docs/research/artifacts/inix-695/mac-oracle695.txt linux-xros.txt
```
