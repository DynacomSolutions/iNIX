# 10.INIX-729: the notarised app's launch from the mounted dmg, on Linux

Row 10.INIX-729 follows 10.INIX-726 (`inix-726-gatekeeper-attach-launch-rosetta.md`, section 2) and 10.INIX-728
(`inix-728-dxrun-root-audit-token.md`). It closes the "launch from the mounted dmg" cell of `gatekeeper.yml` with a committed Linux lane,
compared step by step with the Mac record of 726 (run 42808374106, `artifacts/inix-726/mac-oracle.txt`).

Black box throughout. No Apple binary was disassembled, decompiled or patched. The sources are lshost's and dxrun's own lines, exit
statuses and the Mac record. The Mac record already has every step this lane needs (attach, launch, launch output, detach), so it was
not refreshed.

## Result

| step (oracle726.sh) | Mac | Linux (`live726.py launch`) | verdict |
|---|---|---|---|
| `hdiutil attach` of the quarantined notarised dmg | checksum lines, devices, mount point | `attach726.py`: the same lines | **EQ** |
| launch from dmg: `"$MNT/IOSLab.app/Contents/MacOS/IOSLab" &`, alive after 5 s?, SIGTERM | `ALIVE after 5 s`, `exit after SIGTERM 143` | `ALIVE after 5 s`, `exit after SIGTERM 143` | **EQ** |
| launch from dmg output | empty | no abort reason, no job died | **EQ** |
| `hdiutil detach` | `"diskN" ejected.` | `"diskN" ejected.` | **EQ** |

4 EQ of 4 (`artifacts/inix-729/launch-transcript.txt`, with the run's record in `launch-transcript.txt.json`).

With a 40 s window the result is the same: `ALIVE after 40 s`, 143. The negative control is the same lane with the `catalyst` job set,
which has no trustd. There the app stops at 4.5 s on a `brk` (wait status 0x85, shell code 133) and the launch step is **DIFF**
(`artifacts/inix-729/dxrun-runs.txt`). So the rule separates a working launch from the 726 failure.

## The lane

`scripts/gatekeeper/live726.py launch OUT [--alive S]` needs dxrun, a prepared Darwin root, machbroker and lshost (env `DXRUN`, `DXROOT`,
`MACHBROKER`, `LSHOST`, as for `mac688.py jobs`):

1. It copies the committed notarised dmg (`artifacts/inix-591/CatalystLab-notarised.dmg`), quarantines it, and attaches it with
   `attach726.py`, as the 726 attach lane does.
2. It runs `mac688.py jobs catalyst-trustd MNT/IOSLab.app WORK --alive S` with `DXRUN_TASKTOKENS=1`. The app runs where it is, on the
   read-only mount. The window S defaults to 5 s, the Mac's `alive` window. It counts from the app's spawn, as the Mac's `sleep 5`
   counts from the `&`.
3. It writes the Mac's `alive` lines from the record. lshost's wait status becomes the shell's code: 128 + n for signal n, so SIGTERM
   (0xf) is 143. A launch that ends before the window gives `EXITED, code C`, as on the Mac.
4. The output step lists the app's abort reasons and every job that died. lshost mixes the app's output with the daemons' output, so
   the app's own lines cannot be separated. The launch step is the decisive one: in the negative control the app stops on a `brk`
   that prints no abort reason, so only the launch step shows the failure.
5. It detaches.

`catalyst-trustd` is a new job set in `scripts/darwinuser/mac688.py`: 713's `catalyst` set plus trustd's daemon
(`com.apple.trustd.plist`, user `_trustd`, so not a root program) and its per-user agent (`com.apple.trustd.agent.plist`). A Developer ID
app checks its CMS signature through trustd at start-up (726: secinit -67061 without it). An ad hoc app has no CMS, so 713's set does
not need trustd. `scripts/darwinuser/root/system.txt` now fetches `/usr/libexec/trustd` and the two plists, so a fresh root has them.

Rules (`live726.py launch-compare LANE MAC`):

- `hdiutil attach` and `detach`: the 726 rules.
- `launch from dmg`: the same outcome on both. Either ALIVE on both, with the Linux window at least the Mac's 5 s and the same exit
  code after SIGTERM (143), or EXITED on both with the same code.
- `launch from dmg output`: empty on both.

Two offline cells check this on every push:

- `gatekeeper-729-launch-compare` compares the committed transcript with the Mac record: 4 EQ of 4.
- `gatekeeper-729-launch-selftest` runs `live726.py launch-selftest`, 11 checks. It checks that the committed transcript is EQ and
  that it follows from its record, that the record had trustd checked in, and the wait-status-to-code mapping. It then checks that
  each changed answer fails: a shorter window, another exit code, a launch that stopped, a dead job, a failed detach. A longer window
  stays EQ.

`mac688.py selftest` (cell `darwinuser-mac688-selftest`) checks the job set.

## Regression

dxrun was built from this branch, rebased on main after 10.INIX-724 (#877) and 10.INIX-731 (#876). The lanes ran on <ci-node>, each in run.sh's IOWeight=10 scope:

| lane | recorded (728) | now |
|---|---|---|
| live693 | 13 EQ, 1 gap, 3 refused, 0 DIFF | 13 EQ, 1 gap, 3 refused, 0 DIFF |
| live697 | 15 EQ, 4 refused | 15 EQ, 0 gaps, 4 refused, 0 DIFF |
| live698 (live CloudKit look-up) | 18 EQ, 1 refused | 18 EQ, 0 gaps, 1 refused, 0 DIFF |
| 713 Catalyst lifecycle (`mac688.py jobs catalyst`, task tokens) | pass: alive 40 s, SIGTERM | pass: alive 40 s, SIGTERM 0xf, no job died |
| 713 MacLab lifecycle | pass | pass: alive 40 s, SIGTERM 0xf, no job died |
| live726 attach | 6 EQ of 6 | 6 EQ of 6 |

No regression (`artifacts/inix-729/dxrun-runs.txt`, last section).

## What is left in gatekeeper.yml

| cell | state |
|---|---|
| `vm_check.sh` steps of 693, 697, 698 (codesign, spctl, quarantine, stapler, hdiutil verify, `arch`) | EQ |
| `hdiutil attach`, the volume, `detach` (726) | EQ |
| launch from the mounted dmg (this row) | EQ |
| `enforce.sh`: `spctl --status`, `sudo spctl --global-enable` (726, 728) | EQ |
| `open -n -a`, translocation (`SecTranslocateURLShouldRunTranslocated`), `lsappinfo` | 730: decision EQ; secure directory EQ (**10.INIX-734**); `open` launch and `lsappinfo` proposed Mac-only for 10.INIX-682 |
| `spctl --assess` of the notarised app in the 726 job set (syspolicyd beside 726's services) | EQ, offline and online (**10.INIX-733**, `live733.py`: offline both sides reject it, online both accept it) |
| `log show syspolicyd` (731) | EQ (`live731.py`, 2 of 2 shared line classes) |
| `log show launch`: the runningboardd lines and launchservicesd's CHECKIN of the app | EQ (10.INIX-730, `live730.py`: runningboardd and logd beside this launch) |
| `log show`: exec-time scan and Sandbox report lines (731) | Mac-only |
| the first-launch prompt answered (a GUI click) | Mac-only |
| `rosetta.sh` (translated x86_64) | Mac-only |
| `enforce.sh`: user, console user, sudo, MDM, Managed Preferences | Mac-only |

`gatekeeper.yml` stays RETAINED for 730 (733 is EQ since 10.INIX-733). Its `scripts/ci/no_mac_runners.py` reason now names those two and the Mac-only cells.

## Reproduce

About 1 minute per launch run on <ci-node>, plus the attach.

    sh scripts/darwinuser/build.sh $S/bin/dxrun
    # 726's runtime: a private root prepared by `mac688.py prepare` with system.txt's trustd entries; lshost and machbroker as in 713
    env DXRUN=$S/bin/dxrun DXROOT=ROOT MACHBROKER=machbroker LSHOST=lshost TMPDIR=/var/tmp/short \
        python3 -I scripts/gatekeeper/live726.py launch /tmp/launch.txt
    python3 -I scripts/gatekeeper/live726.py launch-compare /tmp/launch.txt docs/research/artifacts/inix-726/mac-oracle.txt

Keep TMPDIR short: machbroker's socket path must fit a unix socket address.
