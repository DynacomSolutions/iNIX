# 12.INIX-677: the live Gatekeeper decision on Linux

Row 677 is the second half of moving `.github/workflows/gatekeeper.yml` off Mac runners. 10.INIX-591 covered the static inputs:
`scripts/gatekeeper/static_inputs.py` reads signatures, tickets and the notary log itself. This row runs Apple's own Gatekeeper on Linux.
`syspolicyd`, `trustd` and `securityd` run as daemons under dxrun (scripts/darwinuser, arm64 Darwin user space on x86_64 Linux through
qemu-user). `codesign` and `spctl` run as their clients. The results are compared with the verdicts the Mac gave.

Everything here is black-box. No Apple binary was disassembled, decompiled or patched. dxrun only answers the system calls and Mach
messages the programs send, as the kernel and launchd would.

## Result

`python3 -I scripts/gatekeeper/live677.py run ROOT OUT` runs two steps on each of the five Catalyst zips in `examples/runtime-artefacts`:

- `codesign --verify --deep --strict --verbose=2`
- `spctl --assess --type execute -vv`

It compares each step with the 10.INIX-526 Mac logs (`docs/research/artifacts/inix-526-check-{xcode26,xcode27,xcode26-repeat}.txt`). All
three logs agree on every step.

| app | step | Mac (INIX-526) | Linux, dxrun | |
|---|---|---|---|---|
| adhoc | codesign | valid on disk, satisfies its DR, exit 0 | same | EQ |
| adhoc | spctl | rejected, exit 3 | same | EQ |
| adhoc-min26 | codesign | valid, satisfies DR, 0 | same | EQ |
| adhoc-min26 | spctl | rejected, 3 | same | EQ |
| adhoc-min26-idiom-mac | codesign | valid, satisfies DR, 0 | same | EQ |
| adhoc-min26-idiom-mac | spctl | rejected, 3 | same | EQ |
| devid-notarised | codesign | valid, satisfies DR, 0 | same | EQ |
| devid-notarised | spctl | accepted, source=Notarized Developer ID, 0 | rejected, source=Unnotarized Developer ID, 3 | **GAP** |
| devid-notarised-min26 | codesign | valid, satisfies DR, 0 | same | EQ |
| devid-notarised-min26 | spctl | accepted, source=Notarized Developer ID, 0 | rejected, source=Unnotarized Developer ID, 3 | **GAP** |

8 EQ, 2 known gaps. The rejection of an ad hoc signature is Apple's live decision, made by syspolicyd. The accepted verdict on the notarised
apps is not reproduced yet.

Evidence:

- `docs/research/artifacts/inix-677/transcript.txt`: the client output, the temporary path written as `$TMP`.
- `docs/research/artifacts/inix-677/lshost.log`: the whole run, including every look-up and check-in, the spawns and the exit statuses.

The offline cells check the comparison on every push:

- `gatekeeper-live-compare` compares the committed transcript with the Mac logs.
- `gatekeeper-live-selftest` checks the parser and the rules. A transcript that equals the Mac makes the known gaps fail, so a fixed gap
  must be removed from `KNOWN_GAPS`. An accepted ad hoc app, a wrong exit code or a missing step each fails.

## The gap: the stapled ticket is not registered

On the Mac, `spctl` accepts a notarised app because the notarisation requirement holds. Security finds the stapled ticket in
`Contents/CodeResources` and hands it to syspolicyd (`SecAssessmentTicketRegister`). syspolicyd checks it, stores it, and then answers the
look-up of the code directory hash.

Under dxrun:

1. trustd accepts the ticket's chain:
   - `scripts/darwinuser/fixtures/gk_trust.c` evaluates "Software Ticket Signing" ← "Apple System Integration CA 4" ← Apple Root CA - G3
     with network fetch off, and gets result OK.
   - At `DXRUN_TRACE=3`, syspolicyd itself sends trustd the ticket policy (OID 1.2.840.113635.100.1.90, leaf marker
     1.2.840.113635.100.6.1.30, intermediate marker 1.2.840.113635.100.6.2.17) and gets back result 4 (OK).
2. The registration then still fails. `scripts/darwinuser/fixtures/gk_ticket.c` registers the ticket of the notarised app and looks up its
   CDHash, ec8bd11b…7ad8:
   - `SecAssessmentTicketRegister` returns NSOSStatusErrorDomain -1.
   - `SecAssessmentTicketLookup` returns ESRCH (code 3, no ticket).
   - Before securityd ran, syspolicyd's look-up of `com.apple.SecurityServer` was the last thing it did before the error. With securityd
     running (below), the error is the same.
3. With no ticket, the requirement `notarized` fails (`codesign -R=notarized` exits 3), and spctl reads the app as an unnotarised Developer ID
   app.

syspolicyd logs its reason through os_log, and there is no logd here. `OS_ACTIVITY_DT_MODE=1` did not bring the messages to stderr. The
next step is a log sink: answer `com.apple.logd`, or catch the firehose. With it, the -1 can be traced to the call that fails, without
reading the binary.

## What was added to dxrun and lshost

**dxrun** (`scripts/darwinuser/dxrun`):

- `fs.c`: `__mac_syscall("Quarantine", …)` answers ENOATTR, as for a file that has no quarantine information. At trace level 2 it logs the
  path.
- `bsd.c`, `csops` / `csops_audittoken` for another pid: ops 7 and 16 read the peer's own code signature. The peer's Darwin program comes from
  `/proc/PID/cmdline`. syspolicyd asks for its client's code directory and entitlements this way.
- `main.c` and `bsd.c`, `DXRUN_ROOT_PROGS=PROG,…`: the named programs see uid 0 from getuid and geteuid, as daemons that launchd starts as
  root. securityd stops at once otherwise, with "You are not allowed to run securityd".
  - Only securityd needs it. trustd as root takes the system role, and its files are not in this root.
  - syspolicyd as root gives the same verdict on the notarised app.
  - A user namespace (`unshare -r`) is not a substitute: it makes every process root, trustd included.
- `iokit.c`:
  - `io_registry_entry_from_path` (2809) finds an entry by its last path component.
  - `IOPMrootDomain` can be opened, but takes no methods.
  - `io_service_add_interest_notification_64` (2869) returns a notification that never fires.
  - Together they are enough for `IORegisterForSystemPower`. Without them securityd stops with `Security::UnixError` 22.
- `mach.c`: `drop_recv` stops when the port's entry is gone. Its no-senders request can be a send-once right for the same port
  (trustdFileHelper's listener), and that notification can free the entry; dxrun crashed there before.

**lshost** (`scripts/darwinuser/fixtures/lshost.c`), the launchd stand-in:

- Services:
  - `LSHOST_SERVICES=N` starts the first N `--`-separated programs as services.
  - Services are stopped at the end with SIGTERM, then SIGKILL after 5 s. syspolicyd ignores SIGTERM.
- Names and routines:
  - `LSHOST_NAMES` entries ending in `$` match exactly.
  - `LSHOST_ALIAS=A=B` answers a look-up of A with B's port. dxrun runs as a user, so the per-user `com.apple.trustd.agent` is the system
    trustd here.
  - Check-in routine 0x400000ce (`MachServices` with a domain port) is served, and so is its look-up, 0x400000cf. securityd checks
    `com.apple.SecurityServer` in that way, and trustd and syspolicyd look it up that way.
- Up to 32 programs per run, an error beyond that. Before, groups after the eighth were dropped without a word.

## The Darwin root

The root is a 4.INIX-641 root (dyld cache prebound by `mkroot.py`), with these additions taken by `scripts/darwinuser/sysvol.py many` from
the macOS system volume and, with `SYSVOL_NAME=Data`, the Data volume:

- the closures of `/usr/libexec/syspolicyd`, `/usr/libexec/trustd`, `/usr/sbin/securityd`, `/usr/sbin/spctl` and `/usr/bin/codesign`;
- the trees `/System/Library/Security`, `/System/Library/Keychains` and `/private/var/db/SystemPolicyConfiguration` (with the ticket store,
  ExecPolicy, SystemPolicy, gke.bundle and gkopaque.bundle);
- trustd's `/private/var/protected/trustd` and its `/var/folders/zz/…/com.apple.trustd` cache directory;
- an empty `/var/db/.GKRearmTimer`. syspolicyd opens it with O_CREAT. dxrun maps a path that is not in the root to the host, so without the
  file the open reaches the host `/var/db` and fails with EACCES, which spctl reports as "Permission denied".

spctl writes the SystemPolicy database. `live677.py run` copies `SystemPolicyConfiguration` before the run and restores it afterwards, so
each run starts from the same state.

Running it (about 20 minutes on <ci-node>, inside run.sh's IOWeight=10 scope):

    sh scripts/darwinuser/build.sh /var/tmp/inix-677/bin/dxrun
    clang --target=arm64-apple-macos15.0 -isysroot $SDK -fuse-ld=lld -O1 -o lshost scripts/darwinuser/fixtures/lshost.c
    DXRUN=/var/tmp/inix-677/bin/dxrun MACHBROKER=… LSHOST=…/lshost python3 -I scripts/gatekeeper/live677.py run ROOT docs/research/artifacts/inix-677

## Checks of gatekeeper.yml that stay on the Mac

`scripts/ci/no_mac_runners.py` (10.INIX-595, PR #743, not on main yet) keeps `gatekeeper.yml` in RETAINED. This row does not change that,
because these checks have no Linux cell yet:

| check (script) | why not on Linux yet |
|---|---|
| spctl accepts a notarised app (vm_check, rosetta) | the stapled ticket is not registered (above) |
| `xcrun stapler validate` app and dmg (vm_check, rosetta) | stapler is not in the root. The static check of 591 reads the same ticket, but the tool is not run |
| quarantine xattr, then spctl (vm_check) | dxrun answers "no quarantine information" for every file. Setting `com.apple.quarantine` and having syspolicyd read it back through the Quarantine policy is not implemented |
| `spctl --type open` and `hdiutil verify` / `attach` on the dmg, codesign of the mounted app (vm_check) | no disk images in dxrun: there is no DiskImages driver or diskarbitrationd |
| `open`, translocation, the first-launch prompt (System Events), `log show` (vm_check) | needs LaunchServices with a window server, CoreServicesUIAgent, and logd |
| `arch -x86_64`, `P_TRANSLATED`, `open --arch x86_64` (rosetta) | dxrun runs arm64 code only. There is no x86_64 translation |
| `enforce.sh` (spctl --global-enable with sudo) | concerns the Mac runner's own Gatekeeper setting. On Linux the policy is whatever the root's SystemPolicy database says |
| online ticket look-up (Gatekeeper asks Apple for an unstapled app) | no network look-up here. 591 uses the notary log instead |

`trustdFileHelper` is not started. Under qemu-user it gets SIGSEGV after it maps `icudt78l.dat`. trustd works without it for these checks.
