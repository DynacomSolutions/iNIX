# 10.INIX-728: a root program's audit token under dxrun

Row 10.INIX-728 follows 10.INIX-726 (`inix-726-gatekeeper-attach-launch-rosetta.md`, section 2). There, four runs stopped on the same
`brk` at pc `0x18020d86c`, with x0 holding a pid that has bit 31 set. Bit 31 was 12.INIX-697's `DX_PIDVER_ROOT`: dxrun set it in the
pidversion of every `DXRUN_ROOT_PROGS` program, so the broker carried "this sender is root" with the sender's identity.

Black box throughout. No Apple binary was disassembled, decompiled or patched. The sources are exit statuses, signals, the programs'
own output under dxrun, and the public `audit_token_t` layout (`<bsm/audit.h>`, `<mach/message.h>`: eight 32-bit words, auid, euid,
egid, ruid, rgid, pid, asid, pidversion).

## Result

| program | before (main's dxrun) | after (this row) |
|---|---|---|
| `spctl --global-enable` as a root program (`enforce.sh`) | `brk` 0x18020d86c, x0 `0x80021b87`, exit 0x85 | exit 0, no output, as on the Mac (`sudo spctl --global-enable`, run 42808374106). `spctl --status` before and after: `assessments enabled` |
| syspolicyd as a root service | syspolicyd stops on the `brk` itself (x0 `0x801b2972`, its own pid with bit 31), exit 0x85 | stays up and answers clients. `spctl --assess` of 726's unpacked notarised app says `rejected`, exit 3. syspolicyd as a non-root service answers the same, so root is not the cause |
| securityd (root) with `DXRUN_TASKTOKENS=1`, logd beside it (726's run l1) | securityd stops on the `brk` (x0 `0x80253116`, its pid with bit 31), exit 0x85 | securityd stays up. Only logd stops, on its own `brk` at 0x1000160ac after `/dev/oslog` ENOENT and `kern.uuid` unknown (10.INIX-731) |
| launchservicesd beside trustd: the notarised IOSLab from the attach726 volume, `mac688.py jobs catalyst-trustd` | 726's run4: the `brk` (x0 `0x800b7360`), launchservicesd SIGSEGV (0x8b), app abort (0x86). Today on main, 3 runs of 3: the app stops on a `brk` with "Broken pipe" (0x85) | 2 runs of 2: app alive after 40 s, ends on SIGTERM (0xf), no service exits: lifecycle **pass**. The Mac: ALIVE after 5 s, exit 143 after SIGTERM (`artifacts/inix-726/mac-oracle.txt`) |

Regression lanes with the new dxrun, against their recorded counts:

| lane | recorded | now |
|---|---|---|
| live693 (707's fix) | 13 EQ, 1 gap, 3 refused, 0 DIFF | 13 EQ, 1 gap, 3 refused, 0 DIFF |
| live697 | 15 EQ, 4 refused | 15 EQ, 0 gaps, 4 refused, 0 DIFF |
| live698 (live CloudKit look-up) | 18 EQ, 1 refused | 18 EQ, 0 gaps, 1 refused, 0 DIFF |
| 713 Catalyst lifecycle (`mac688.py jobs catalyst`, task tokens) | pass: alive 40 s, SIGTERM | pass: alive 40 s, SIGTERM 0xf |
| 713 MacLab lifecycle | pass | pass: alive 40 s, SIGTERM 0xf |
| live726 attach | 6 EQ of 6 | 6 EQ of 6 |

## Why bit 31 could not stay

On a real kernel the pidversion of an audit token is the process's `p_idversion`. It is a counter that stays far below 2^31 in the
life of a system, and it goes with the pid. A peer that checks a message's sender takes the token's pid and pidversion, for example
to find the sending process again or to compare it with a process it already knows. When the check fails, the value it was given is
in x0 at the `brk`. In all four runs that value was the sender's Linux pid with bit 31 set: the low bits are the pid, so the high
bit is the only impossible part.

The token already has a place for "this sender is root": its euid and ruid words, and the auid. The security token in the trailer
carries the uid and gid as well. 697 had already set those to 0 for a root sender. So the flag in the pidversion was redundant for
Apple's code and harmful to any peer that checks the pid and pidversion.

## The change

`scripts/darwinuser/dxrun/dx.h`, `scripts/darwinuser/dxrun/mach.c`:

- `dx_pidversion()` is the Linux pid again, with no flag. It is the only value Darwin code sees: the receiver's audit trailer,
  `task_info(TASK_AUDIT_TOKEN)`, `proc_info` `PROC_PIDUNIQIDENTIFIERINFO` (`p_idversion`) and the bootstrap stand-in's `rec_execcnt`.
- `dx_sendver()` is dxrun's own sender word: the pidversion, plus `DX_SVER_ROOT` (bit 31) for a `DXRUN_ROOT_PROGS` program. It goes
  in a queued message's sender field and in the broker's `IDENTIFY`, so the flag still travels between dxruns with the identity, as
  in 697. Linux pids stay below 2^22, so the bit never collides with a pid.
- `msg_recv` reads the flag from the sender word to set uid 0 and gid 0 in the security token and the audit token (697's behaviour).
  It writes the pidversion with the flag cleared.

machbroker does not change: it passes the word through unread.

## What changes for the open rows

- **10.INIX-729** (notarised launch from the dmg): with trustd's daemon and agent added to the lifecycle job set, the notarised IOSLab
  from the attach726 volume is alive after 40 s and ends on SIGTERM. That is the Mac's ALIVE / 143. What remains is the lane itself:
  `catalyst-trustd` as a job set in `mac688.py`, a run from the attach726 mount, and the step rule against `mac-oracle.txt`.
- **10.INIX-731** (log show): securityd with task tokens no longer stops, so the firehose path 726 named (708's shared memory entries)
  can be tried. logd still stops on its own `brk`: `/dev/oslog` and `kern.uuid` are the remaining blockers.
- **10.INIX-730**: not affected. `open` still needs runningboardd.

## Reproduce

About 20 minutes on <ci-node> for the four programs, and 15 more for the lanes, each inside run.sh's IOWeight=10 scope.

    sh scripts/darwinuser/build.sh $S/bin/dxrun
    # 726's runtime: T=/var/tmp/inix-726 (bin/lshost, bin/machbroker, root), its svc.sh and jobs.sh pointed at this dxrun
    ROOTX=/usr/sbin/spctl sh svc.sh LOG 200 -- /usr/sbin/spctl --status -- /usr/sbin/spctl --global-enable -- /usr/sbin/spctl --status
    ROOTX=/usr/libexec/syspolicyd sh svc.sh LOG 200 -- /usr/sbin/spctl --status -- /usr/sbin/spctl --assess -vv APP
    NAMESX=com.apple.logd SVCX=/usr/libexec/logd SVCN=1 ROOTX=/usr/libexec/logd sh svc.sh LOG 120 -- /usr/bin/log show --last 5m
    MAC688PY=jobs728.py sh jobs.sh catalyst-trustd MNT/IOSLab.app WORK OUT     # jobs728.py adds the catalyst-trustd job set

Lanes: `live693.py`, `live697.py`, `live698.py` `run ROOT OUT` and `compare`, `mac688.py jobs catalyst|maclab` on 713's root,
`live726.py lane` and `compare`. Keep TMPDIR short (`/var/tmp/...`): machbroker's socket path must fit a unix socket address.

Artefact: `docs/research/artifacts/inix-728/dxrun-runs.txt` (excerpts of every run above).
