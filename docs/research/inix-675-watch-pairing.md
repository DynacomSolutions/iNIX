# 10.INIX-675: paired iPhone and Apple Watch simulators on Linux (simctl pair, unpair, pair_activate, pair state)

This row follows 10.INIX-674 (`inix-674-watch-vision-runtime.md`) and 10.INIX-690 (`inix-690-watchos-swiftui-launch.md`). Its goal is
WatchConnectivity between a paired iOS and watchOS simulator on Linux, so that the Mac workflows `codesign-verify-inix-178.yml`,
`-179.yml` and `-435.yml` (held by `RETAINED` in `scripts/ci/no_mac_runners.py`) can go. WatchConnectivity needs a pair first, and
`simctl.py` had none. This row adds pairing to `simctl.py`, matching the Mac step by step. The traffic itself stays refused: it needs
the watch app to launch, which is 10.INIX-694's work.

The work is black-box. No Apple binary is disassembled, decompiled or patched. Every behaviour below is taken from what `xcrun simctl`
printed on the Mac and from the `device_set.plist` it wrote.

## Result

`python3 -I scripts/darwinuser/pair675_eq.py artifacts/inix-675/mac-oracle675.txt artifacts/inix-675/linux-pair675.txt` gives
**61 EQ, 4 refused, ok**.

The Mac oracle is `xctest-oracle.yml` run 42090078409 (runner xcode27, macOS 26.5, Xcode 27.0, `scripts/darwinuser/oracle675.sh`),
kept as `artifacts/inix-675/mac-oracle675.txt`. A first run, 42087004564 (`mac-oracle675-round1.txt`), had a lane bug: the phone-first
`pair` succeeded, so the step meant to make the pair found it already made, and the pair UUID was lost. That run showed that the Mac
pairs in either argument order and that `pair_activate` hangs with the phone booted. The lane was fixed and run again. Linux ran on
x86_64 (dxrun under qemu-aarch64) in a systemd user scope with `IOWeight=10`, with the iOS 27.0 (24A434) and watchOS 27.0 (24R362)
runtimes from the public Cirrus Xcode 27 image, fetched with `FETCHSIM_NO_PATCH=1` (shared cache as Apple ships it).

| Step | Mac | Linux |
|---|---|---|
| both runtimes in one device set, create two iPhone 17 Pro and two Apple Watch Series 11 | output | EQ |
| `pair` with an unknown device (either side) | `Invalid device: …`, 148 | EQ |
| `pair` of two phones, of two watches | SimError 403 / SimDevicePairingTest 2, "does not support pairing", 147 | EQ |
| `pair PHONE WATCH` (phone first) | pair UUID, 0 | EQ |
| `pair` again, watch first | SimDevicePairingTest 1, "already paired with each other", 147 | EQ |
| `pair` of the paired watch with another phone | SimDevicePairingTest 4, "maximum number of supported devices", 147 | EQ |
| second watch on the same phone | pair UUID, 0; the new pair is `(inactive, disconnected)` | EQ |
| `list pairs` and `list -j pairs` (15 points in the lane) | text blocks and JSON | EQ |
| `pair_activate` of an unknown UUID, of a device UUID | `Invalid device pair: …`, 148 | EQ |
| `pair_activate` of the active pair, phone shut down | POSIX 37 "This pair is already active.", 37 | EQ |
| pair state with the phone booted, then both booted and `bootstatus` done | `(active, disconnected)`, then `(active, connected)` | EQ |
| `pair_activate` with the phone booted (two steps) | no answer within 60 s | **Refused** (below) |
| state after it: booted phone shows both pairs inactive; after phone shutdown both stored active | as described | EQ |
| install WatchLab on the paired watch, `listapps` | 0, listed | EQ |
| **launch WatchLab** on the paired watch, terminate | `<PID>`, 0; 0 | **Refused** (10.INIX-694) |
| `boot` of a pair UUID (boots phone and watch); of an unknown UUID | 0; `Invalid device or device pair`, 148 | EQ |
| `unpair` of an unknown UUID, of a device UUID, of the pair, again | 148; 148; 0; 148 | EQ |
| `device_set.plist`: keys `DefaultDevices`, `DevicePairs`, `Version`; each pair `{active, companion, gizmo}` | records | EQ |
| delete of a paired watch, of a paired phone: their pairs go | | EQ |

## How the Mac behaves (and simctl.py now does)

- A pair is one iPhone and one Apple Watch, in either argument order. A phone can have several watches; a watch has one phone. The
  first pair of a phone is stored active, a later one inactive.
- With the phone shut down, `list pairs` shows the stored flag and always "disconnected".
- With the phone booted, `list pairs` shows the booted phone's own view. It starts from the stored flags. A pair turns "connected" once
  phone and watch have both finished booting while it is active. It stays connected until the phone shuts down: after the watch shuts
  down (`pairs-watch-shutdown`) and after the pair turns inactive (`pairs-activated-booted`). Right after `boot PAIR`, with no
  `bootstatus` yet, the Mac shows "disconnected". `simctl.py` uses `bootstatus` completion as the point the connection is made.
- `pair_activate` with the phone booted gave no answer on the Mac within 60 s, in both runs and for both pairs. It still changed state.
  The booted phone showed every one of its pairs inactive. After the phone shut down, both pairs were stored active
  (`device_set.plist`: `"active": true` on both). `simctl.py` makes these changes, then exits 1 with a message. It does not imitate
  the hang. One likely cause is that activation waits for the target watch (shut down here) to answer. That was not tested.
- An inactive pair activated with its phone shut down was not seen on the Mac. `simctl.py` makes it the phone's only active pair.
- `simctl list` without a subcommand now ends with `== Device Pairs ==`, as on the Mac.

## Refused

### The WatchLab launch and WatchConnectivity traffic (10.INIX-694)

`simctl launch` of WatchLab on the paired watch aborts as in 10.INIX-690: `Unexpected app type 0. Can't launch. currentBundleRecord:
(null)`. LaunchServices has no record of the app, because the simulator's `lsd` and `installd` registration do not run on Linux. That
is row 10.INIX-694 (worker on branch `inix-694`, not touched here). Terminate follows the launch.

WatchConnectivity traffic (`sim_pair.py`: `sendMessage`, `updateApplicationContext`, `transferUserInfo`, `transferFile`, and
`--order-test`) needs the iPhone app and the watch app running on the pair, and the simulators' `wcd`. With the watch app refused, no
transfer is attempted on Linux and none is claimed. The Mac result stays as recorded: `sendMessage` and `updateApplicationContext`
6 of 6 each way; `transferUserInfo` and `transferFile` sent 6, **received 0** on the Mac too, Xcode-built pair included
(`inix-178-watchconnectivity.md`, `inix-435-vm-simulator-limits.md` section 2). When the launch works, the Linux side must give the
same counts, including the queued transfers' 0 of 6. A Linux run that delivered them would differ from the Mac, not beat it.

An Xcode 27 run of the traffic (`codesign-verify-inix-435.yml`, runner xcode27, run 42087046610) was dispatched with this row. It had
not been given a runner when this was written, so the Xcode 26 runs above remain the record.

### The watch pair XCUITest (from 10.INIX-674)

XCUITest on the paired watch needs a running UI app, so it is refused with the launch (10.INIX-694).

### `pair_activate` with the phone booted

See above. The Mac gives no answer, so there is no exit code to match. The state changes it made are matched, and the listings after
it are compared.

### `bootstatus` stages

As in 10.INIX-663: the Mac's data-migration and "Waiting on System App" stages come from launchd_sim's boot, which Linux does not run.
Only the exit codes are compared.

## Mac jobs: none deleted

`codesign-verify-inix-178.yml`, `-179.yml` and `-435.yml` install the pair and send WatchConnectivity traffic between launched apps.
Linux now does the pairing, but not the launch or the traffic. So `RETAINED` is not shrunk; its reason now names what is still missing.

## Files

| File | Change |
|---|---|
| `scripts/darwinuser/simctl.py` | several runtimes in one device set (`INIX_SIMRUNTIMES`); `pair`, `unpair`, `pair_activate`, `list [-j] pairs`, `boot PAIR`; `device_set.plist` as the Mac writes it; delete drops a device's pairs |
| `scripts/darwinuser/coresim_errors.json` | `pair-unsupported`, `pair-already`, `pair-max`, `pair-active`, `bad-pair` from the oracle |
| `scripts/darwinuser/pair675.sh`, `oracle675.sh`, `pair675_eq.py` | the lane (Mac and Linux), the Mac oracle script, the comparison (`--self-test`) |
| `scripts/runner/manifest.json` | cells `darwinuser-pair675-selftest`, `darwinuser-pair675-compare` |
| `scripts/capability-matrix/stages.json`, `docs/research/inix-038-capability-matrix.*` | watchOS `run` and the `watchconnectivity` override cite this row |
| `scripts/ci/no_mac_runners.py` | the three WatchConnectivity entries' reason (no entry removed) |
| `docs/research/artifacts/inix-675/` | `mac-oracle675.txt` (run 42090078409), `mac-oracle675-round1.txt` (run 42087004564), `linux-pair675.txt` |

## Reproduce

```
sh scripts/darwinuser/build.sh /var/tmp/inix-675/bin/dxrun
SYSVOL_NAME=Data FETCHSIM_NO_PATCH=1 systemd-run --user --scope -p IOWeight=10 timeout 7200 sh scripts/darwinuser/fetchsim.sh WORK   # iOS 27.0
# watchOS 27.0 as in inix-674; both linked to paths without spaces
INIX_SIMRUNTIME_IOS=RT/ios.simruntime INIX_SIMRUNTIME_WATCHOS=RT/watchos.simruntime DXRUN=<dxrun> DXROOT=<root> MACHBROKER=<broker> \
  systemd-run --user --scope -p IOWeight=10 timeout 3600 bash scripts/darwinuser/pair675.sh > linux-pair675.txt
python3 -I scripts/darwinuser/pair675_eq.py docs/research/artifacts/inix-675/mac-oracle675.txt linux-pair675.txt
```

On the Mac: `xctest-oracle.yml` with `ref=<branch>`, `script=scripts/darwinuser/oracle675.sh`, `runner=xcode27`.
