# 10.INIX-733: `spctl --assess` of the notarised app on the dmg, in 726's job set

In 10.INIX-728 and 10.INIX-731, `spctl --assess -vv` of the notarised IOSLab on the attached volume said `rejected`,
`source=Unnotarized Developer ID` (wait status 0x300). It did so in 726's job set (lsd, trustd, securityd and syspolicyd under lshost),
whether syspolicyd ran as root or not. The Mac's record (run 42808374106, `artifacts/inix-726/mac-oracle.txt`) says `accepted`,
`source=Notarized Developer ID`. The 697 and 698 lanes still accept notarised apps.

Black box throughout. No Apple binary was disassembled, decompiled or patched. The sources are spctl's output, syspolicyd's Tickets
database (SQLite, read from a copy on Linux and with `sudo sqlite3` on the Mac), dnssdhost's resolver lines, and the code signatures and
stapled ticket of our own artefacts. Nothing was notarised. The only Apple service used is the public, read-only CloudKit ticket look-up that
syspolicyd makes on every Mac (698).

## Result

**The reject is right for 726's setup. The Mac gives the same answer under the same conditions.** The app on the dmg has no stapled ticket,
and 726's job set had no network path. Offline, the Mac also rejects it. Online, both accept it.

| step (oracle733.sh) | Mac offline (run 42853717584) | Linux offline | Mac online (run 42853725690) | Linux online (DXRUN_NET=1, dnssdhost) |
|---|---|---|---|---|
| spctl execute, the app read out of the dmg (no attach) | rejected, Unnotarized, 3 | same | accepted, Notarized, 0 | same |
| spctl execute, the app on the attached volume | rejected, Unnotarized, 3 | same | accepted, Notarized, 0 | same |
| spctl `--type open`, the quarantined dmg | accepted, Notarized, 0 | same | accepted, Notarized, 0 | same |
| spctl execute, the copy after the dmg's assessment | accepted, Notarized, 0 | same | accepted, Notarized, 0 | same |
| Tickets at the end (this row's hashes) | app ×2, dmg | same | app ×2 (twice each), dmg | same |

On both sides the origin line is `Developer ID Application: Dynacom Solutions Ltd (EXAMPLE001)`.
`live733: 11 EQ of 11, 0 DIFF`. The 11th rule checks that the online answer for the app on the volume also equals 726's Mac record.

## Why the 697/698 lanes accept and 726's set did not

The inputs differ. The job sets do not.

- **Stapled or not.** 697 and 698 assess the two notarised Catalyst apps from `examples/runtime-artefacts`. Each has its ticket stapled
  (`Contents/CodeResources`), and their `stapler validate` steps run first and register it. They also assess the stapled dmg itself. They
  never assess the app inside the dmg. That app is another build (other bytes and other cdhashes: `0243a616…` and `8e89191e…`, against the
  zip app's `ec8bd11b…`). It has no stapled ticket. Its two cdhashes are only in the **dmg's** stapled ticket (the `s8ch` blob at the end
  of the image, beside the dmg's own `2c045cf8…`). `live733.py selftest` checks this.
- **The network.** syspolicyd can find a ticket for an unstapled app online. In 698 it asked for `api.apple-cloudkit.com` while it
  assessed an app. 726's job set had no `DXRUN_NET` and no dnssdhost, so the look-up could not resolve. 731's log shows
  `Error checking with notarization daemon: 51` (ENETUNREACH).
- **Not the cause:** root or non-root syspolicyd (728 tried both), the quarantine (the volume has none on either side), and the mount (the
  copy read out of the image answers the same as the app on the volume).

## What the Mac does

`scripts/gatekeeper/oracle733.sh` ran twice on fresh `mac-vm-apple` VMs (macOS 26.5, 25F71), through `xctest-oracle.yml` with its script
input:

- **offline** (`MODE=offline`): `api.apple-cloudkit.com` goes to 0.0.0.0 in `/etc/hosts`, and a pf rule drops traffic to Apple's
  17.0.0.0/8 and 2403:300::/32. A direct HTTPS connection to 17.248.224.13 then fails (`000`). In that state:
  - the app is rejected as Unnotarized before the attach, on the volume, after the attach and after the detach;
  - `hdiutil attach` registers nothing (`tickets after attach`: 3, as at the start, none of this row's hashes);
  - `spctl --assess --type open` of the dmg registers the dmg's ticket (the dmg hash and both app hashes), and after that the app is
    accepted.
- **online** (`oracle733-online.sh`): the app is accepted at once. After the attach, the Tickets database holds the two app hashes and not
  the dmg's: syspolicyd's look-up was for the app's own ticket, not the image's.

So the Mac's `accepted` in 726's record came from the online look-up. A first offline run was not offline enough: with only the hosts
entry, syspolicyd still reached Apple and accepted the app (runs 42852731076 and 42852738016, not committed). Blocking Apple's address
range is what made the Mac reject.

The Mac record has no `spctl --assess --type open` of the dmg in 726's run, so that step is compared only against this row's records.

## The lane

`python3 -I scripts/gatekeeper/live733.py run ROOT OUT` (needs `DXRUN`, `MACHBROKER`, `LSHOST`, `DNSSDHOST`):

1. It copies the committed dmg and quarantines it. It reads the app out of it with `dmg_read.py` (the copy), and attaches it with
   `attach726.py`.
2. It runs 726's job set twice, each time from the root's own SystemPolicyConfiguration:
   - **offline**: lsd, trustd, securityd and syspolicyd;
   - **online**: the same services plus dnssdhost, with `DXRUN_NET=1` (698's network path).

   The clients are oracle733.sh's four spctl steps. The lane stops if the root's Tickets already hold one of this row's hashes.
3. After each run it reads the Tickets database from a copy (`tickets at end`).

Rules (`live733.py compare LANE MACOFF MACON`):

- spctl steps: the same verdict, source and origin lines, and the same exit code.
- `tickets at end`: the same subset of the app and dmg hashes. Counts are not compared, because the Mac VM starts with 3 other tickets.
- `726`: the online answer for the app on the volume equals oracle726.sh's `notarised spctl execute app on dmg`.

Two offline cells run on every push:

- `gatekeeper-733-compare`: the committed transcript against both Mac records, 11 EQ of 11.
- `gatekeeper-733-selftest`, 15 checks:
  - the committed result;
  - what the Mac records show: offline rejected, attach registers nothing, the dmg's assessment registers its three hashes, Apple
    unreachable offline, online accepted with the app hashes only;
  - the hashes are in the dmg's stapled ticket;
  - each changed answer fails: an offline accept, an online Unnotarized (which also fails the 726 rule), a lost ticket hash, a missing
    step;
  - the cutter;
  - that the steps are oracle733.sh's.

## The corrected rule for 731

`live731.py` compares only `log show` line classes. Its setup step's `rejected` is not a compared answer. Its doc said that spctl "says
`rejected` where the Mac says `accepted`". That is now explained: 731's job set is offline, so `rejected` is the Mac's offline answer.
The 731 rule is unchanged, and its LINUX_ONLY class "notarisation daemon error 51" is the same cause.

## Regression

This row changes no dxrun code and no existing lane script. It adds `live733.py`, `oracle733.sh`, `oracle733-online.sh`, two manifest cells
and the `no_mac_runners.py` reason. The offline cells of 697, 698, 726 (attach and selftest), 729 (launch), 731 and mac688 pass. The live726
attach lane still gives 6 EQ of 6. The live lanes 693/697/698, the 729 launch, 731 and 713 run the same code as on main, with the same dxrun.

## gatekeeper.yml

The spctl cell is EQ, so `scripts/ci/no_mac_runners.py` drops 733 from the RETAINED reason. `gatekeeper.yml` stays RETAINED for 10.INIX-730
(open, translocation, lsappinfo) and for the Mac-only cells.

## Reproduce

About 12 minutes on <ci-node>, inside run.sh's IOWeight=10 scope. The online half needs DNS and HTTPS to api.apple-cloudkit.com.

    sh scripts/darwinuser/build.sh $S/bin/dxrun
    # ROOT: 726's root (731's works), with no tickets of this row in var/db/SystemPolicyConfiguration/Tickets
    env DXRUN=$S/bin/dxrun MACHBROKER=.../machbroker LSHOST=.../lshost DNSSDHOST=.../dnssdhost TMPDIR=/var/tmp/short \
        python3 -I scripts/gatekeeper/live733.py run ROOT OUT
    python3 -I scripts/gatekeeper/live733.py compare OUT/transcript.txt docs/research/artifacts/inix-733/mac-offline.txt docs/research/artifacts/inix-733/mac-online.txt

The Mac (about 2 minutes each, on fresh VMs):

    gh workflow run xctest-oracle.yml -f ref=BRANCH -f script=scripts/gatekeeper/oracle733.sh
    gh workflow run xctest-oracle.yml -f ref=BRANCH -f script=scripts/gatekeeper/oracle733-online.sh

Artefacts in `docs/research/artifacts/inix-733/`: `mac-offline.txt`, `mac-online.txt`, `transcript.txt` and `lshost.log` (both runs).
