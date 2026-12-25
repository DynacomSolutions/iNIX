# 10.INIX-753: keychain and session in CI under dxrun

## What the Mac runner has (oracle)

`scripts/darwinuser/oracle753.sh` on the mac-vm-apple runners (runs 43564006787 Xcode 26, 43564009671 Xcode 27, 43565023374, 43567326068,
43568325459; the same on both):

- `launchctl managername` = `Background`, `managerpid` 1, `manageruid` 501: a CI job's session has no window server and no console.
- The user's default keychain is `~/Library/Keychains/login.keychain-db`, locked (`unlocked=0 readable=1 writable=0`). It is the only entry of
  the user search list.
- The full `SecKeychain*` lifecycle and the exit codes of every `security` command that a consumer app's `tools/ci/macos-runtime-tests.sh` uses.
- `sysctl security.mac.sandbox.sentinel` = `.sb-` and 8 hex digits.

## dxrun on main

`scripts/darwinuser/fixtures/kc753.c`: `SecKeychainCopyDomainDefault` -25307 (no default keychain), empty search list, `SecKeychainCreate` -50.
Nothing answers `com.apple.SecurityServer`, and the consumer Darwin root has no `securityd` or `security`.

## The change

- `scripts/darwinuser/session.sh`: a job's macOS session. machbroker, lshost (`fixtures/lshost.c` built for macOS) serving
  `com.apple.SecurityServer`, and Apple's `/usr/sbin/securityd -i` as root (`DXRUN_ROOT_PROGS`), as 12.INIX-677/697 run it for Gatekeeper.
  lshost's bootstrap port is published as a broker gid (new `DXRUN_BOOTSTRAP_PUBLISH`); every later dxrun adopts it (`DXRUN_BROKER` +
  `DXRUN_BOOTSTRAP`), so all the job's programs share one securityd. `DXRUN_NOGUI=1` on all of them (the Mac job session is `Background`):
  without it securityd looks up `com.apple.security.agent` for an unlock dialog instead of refusing, which no Mac CI job does.
  `$HOME` gets a locked login keychain when it has no default keychain, as the Mac runner's user has.
- `scripts/darwinuser/run.sh` (`darwin-run`) joins the session named by `DXRUN_SESSION`, starting it on first use under a lock.
  The setup action sets `DXRUN_SESSION=$RUNNER_TEMP/darwin-session`.
- Darwin root (`scripts/darwinuser/root/system.txt`): `securityd`, `security`, `sw_vers` and their closures; the build step makes
  `var/db/mds/messages` (securityd's per-session files).
- dxrun:
  - `security.mac.sandbox.sentinel` sysctl. Without it the client unlinks the keychain file it has just created.
  - `getdirentries64` keeps the loaded listing per descriptor while a listing goes on (16 slots). Security lists the
    test binary's folder (Cargo's `deps/`, 22k entries) many times; each 8 KB call re-read and re-sorted the folder. a consumer app's bare keyring
    check went from 108 s to 3.5 s. `ls -laR` output is identical to main's.
- Peer processes are found by an argv entry ending in `dxrun`, so a renamed dxrun binary (for example `dxrun-test`) loses `proc_info` of its peers
  (securityd then fails a client's add with UNIX ESRCH, 100003). Keep the name.

## Results

- `examples/cargo-apple-probe/tests/keychain.rs` (3 tests): main's dxrun 0/3; this branch 3/3; the Mac 3/3 (runs 43574161254, 43574544433).
  A find on a locked keychain made with interaction off answers -25293 on the Mac, after the first lock and after a later one; it is
  -25308 only when the process turns interaction off later (kc753 `life`). dxrun gives the same in both orders.
- a consumer app's keyring section of `tools/ci/macos-runtime-tests.sh`, run through `darwin-run` with `DXRUN_SESSION` from a fresh `$HOME`:
  bare locked 1/1, every `security` step exit 0, usable 4/4, locked 1/1, 71 s; `session.sh stop` leaves no processes.

## The root build dropped the executable bits (CI runs 43587980914, 43596802292)

The first CI runs failed with `lshost: spawn /usr/sbin/securityd: 2`: `sysvol.py get` (the `get` lines of `root/system.txt`) wrote each file
with the default mode, so securityd, `security` and `sw_vers` (and older `get` programs such as trustd) were not executable in a root built
from the list. The hand-made root of the local runs had them executable. With securityd's bit set in a copy of the CI root, the session
started in 10 s. `get` now takes the executable bits from the image, as `tree` does (securityd and `security` 755, a plist 644).
`session.sh check ROOT` fails unless the root holds the session's programs, executable, and securityd's folder; `dxroot-inputs.sh` runs it
after `build` (a broken root is not pushed) and after `pull` (setup fails, not a consumer's tests).

Two fidelity gaps of dxrun that this showed (not changed here):
- A spawn of a file without the executable bits fails with ENOENT (2); on a Mac it is EACCES (13).
- The first program of a dxrun is loaded whatever its mode (`security` ran from the CI root although it was not executable); a Mac refuses it.

## Not in this row

- `launchctl managername`: "Could not get manager name." (a launchd private routine): 10.INIX-738. LayoutDemo only prints it.
- `CGSessionCopyCurrentDictionary` is NULL (no WindowServer): 10.INIX-752. a consumer app's test passes on NULL.
- authd (`com.apple.authd`, an XPC service) does not start outside launchd. The Mac answers the locked cases without it.
- a consumer app's 209 "keychain call (10.INIX-753)" skips: every "Function not implemented" failure under main's dxrun is a consumer app's
  `local gateway` (AF_UNIX), 10.INIX-784, not a keychain call.
