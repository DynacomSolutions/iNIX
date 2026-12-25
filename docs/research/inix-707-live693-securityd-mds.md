# 12.INIX-707: live693 on main: securityd SIGSEGV after the fourth stapler step

On main 05d2aaff, `live693.py run` gave 3 EQ and 13 missing steps. securityd stopped on SIGSEGV (lshost: `exited status 0x8b`) while
the fourth client, `stapler validate` on the notarised app, was running. lshost starts no further client once a service has died.

Black-box only. No Apple binary was disassembled, decompiled or patched. The evidence is lshost's log, the exit statuses and
the 697 record.

## Bisect

dxrun was built with `scripts/darwinuser/build.sh` at each merge that touched dxrun. Each run used the same 693 root, lshost and machbroker
(`docs/research/artifacts/inix-707/crash.txt`):

| dxrun at | result |
|---|---|
| 7db27dbf (#779, 693) | 11 EQ, 5 gaps, 1 refused: the committed 693 counts |
| 986e831a (#783, 697) | 3 EQ, 13 missing, securityd SIGSEGV |
| main | the same |

The breaking merge is **986e831a, 12.INIX-697**. None of 676, 686, 688, 698, 699 or 702 is involved.

## Cause

697 changed dxrun so that a root daemon's replies are accepted:

- a `DXRUN_ROOT_PROGS` sender's messages carry uid 0;
- `task_name_for_pid` answers for another live pid.

With those, `stapler`'s ticket registration gets past securityd's validity check. securityd then sets up the client's session. As
`inix-697-gatekeeper-ticket-dmg-trustd.md` records, that session set-up:

- makes `/private/var/db/mds/messages/<uid>/se_SecurityMessages`;
- crashes with a SIGSEGV when the directory cannot be made. The 693 root has no `var/db/mds`, and the `mkdir` falls through to the host's `/var/db` (EACCES).

697 fixed this in `live697.py run` (fix 3), and 698 copied it, but `live693.py run` never got it. Before 697 the 693 lane never reached
the session set-up, so it passed.

## Fix

Root set-up (`scripts/gatekeeper/live693.py`):

- `prepare_root(root)` makes the files the services need:
  - `var/db/.GKRearmTimer`;
  - lsd's system store;
  - `var/db/mds/messages`.
- `live693.py`, `live697.py` and `live698.py` all call it, so the three lanes cannot drift apart again.
- The self-test checks that it makes the MDS directory.

## Result

With the directory in place, the 693 lane runs to the end. 697's fixes now show in the four steps that 693 recorded as ticket gaps,
so `live693.py`'s KNOWN now describes main (its rule: a closed gap must come out of KNOWN):

| step | 693 | now |
|---|---|---|
| `spctl` quarantined notarised app, `spctl --type open` dmg | GAP (Unnotarized) | EQ: accepted, Notarized Developer ID, with the `-vv` origin line of 297 |
| `stapler validate`, both notarised apps | GAP (exit 65) | REFUSED: online CloudKit look-up, exit 68 (as 697; 698 makes it with `DXRUN_NET=1`) |
| `stapler validate`, dmg | GAP | GAP: this root has no DiskImageMounter.app (697 adds it) |
| `hdiutil attach` | REFUSED | REFUSED |

Live runs on <ci-node> with dxrun built from main:

- `live693.py`: **13 EQ, 1 gap, 3 refused, 0 DIFF over 17 steps** (`artifacts/inix-707/transcript.txt`, `lshost.log`). securityd does not crash.
- `live697.py`: 15 EQ, 4 refused, 0 DIFF over 19 steps, as committed.
- `live698.py`: 18 EQ, 1 refused, 0 DIFF over 19 steps, as committed.

## CI

live693 already has two offline cells, `gatekeeper-remainder-selftest` and `gatekeeper-remainder-compare`:

- `gatekeeper-remainder-compare` now reads `artifacts/inix-707/transcript.txt`. The 693 transcript stays as the record of 693.
- A live run needs Apple's daemons in a root and about 30 minutes under qemu-user, so it cannot be an offline cell. The new self-test
  case, and the one shared `prepare_root`, guard the set-up that broke.
