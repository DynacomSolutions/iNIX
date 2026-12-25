# 10.INIX-734: diskarbitrationd and configd as jobs, so lsd's translocation server starts (`SecTranslocateCreateSecureDirectoryForURL`)

Row 10.INIX-734 closes the last open `gatekeeper.yml` cell that 10.INIX-730 left blocked: `SecTranslocateCreateSecureDirectoryForURL`
(probe `tl726`) on a quarantined copy, a user-approved copy and the app on the attached quarantined volume. The Mac answers EPERM
(run 42862099611, `docs/research/artifacts/inix-730/mac-oracle.txt`). Under dxrun the answer was EINVAL, because lsd's translocation
server did not start.

Black-box only: Apple binaries ran unchanged under dxrun. The only Apple source read is Apple's published open source: Security's
`libsecurity_translocate`, DiskArbitration's `DAMain.c`, and Libnotify (`notify_ipc.defs`, `notify_client.c`, `notifyd/notifyd.c`). No new
Mac oracle run was needed: the Mac record of 730 is reused unchanged. Nothing was notarised.

## Result

| cell | Mac | Linux (`live730.py`, `docs/research/artifacts/inix-730/transcript.txt`) | verdict |
|---|---|---|---|
| `SecTranslocateCreateSecureDirectoryForURL`: quarantined copy, user-approved copy, the app on the volume (3 `tl726` steps) | EPERM (code 1) | EPERM (code 1): lsd's server starts and refuses the unentitled caller | **EQ** (3 steps) |

`live730.py run`: 9 EQ of 9, 1 Mac-only (the kernel's Sandbox reports, 731), 0 DIFF. The BLOCKED rule is removed. The rule is the existing
one: each step's lines and exit code must equal the Mac's. The offline cells `gatekeeper-730-selftest` and `gatekeeper-730-compare` read the
new transcript. The selftest now checks that the EPERM line is in each of the three steps on both sides, and that the old EINVAL
(server not started) is a DIFF.

On the Linux side, the mechanism matches the published source (`docs/research/artifacts/inix-734/dxrun-runs.txt`, section 6):
- lsd looks up `com.apple.DiskArbitration.diskarbitrationd`, logs `SecTranslocate: Server started`, and checks in
  `com.apple.security.translocation`.
- It logs the published fault `unentitled caller attempting to create app translocation` (`SecTranslocateXPCServer.cpp`: no
  `com.apple.private.app-translocation.create`, so EPERM).
- tl726 logs `TranslocatorClient, create, error received 1`.

## The chain, and what each step needed

1. **lsd's translocation server** opens a DiskArbitration session at start (`SecTranslocateDANotification.cpp`: `DASessionCreate`
   returns NULL, so ENOMEM, and lsd logs `Failed to start translocation service ... Code=12`). It needs `diskarbitrationd`.
2. **diskarbitrationd** (its LaunchDaemons plist, root) exited 70. With configd served, its own log names each stop in turn
   (sections 1-3):
   - **configd**: `SCDynamicStoreCreate`. configd runs as a job with `-d`, its foreground option in the published man page. Under
     launchd configd stays in the foreground. Under lshost the plist's plain `configd` daemonises, and its child aborts (10.INIX-688).
     The root look-up trap that 688 recorded no longer occurs: the configd look-up is served.
   - **IOKit**: `could not create "media disappeared" notification.` dxrun now answers `io_service_add_notification_bin_64` (iokit MIG
     2884, published `device.defs`). The notification is an iterator of the entries that match now. No IOMedia is shown, so it is
     empty, and it never fires.
   - **notifyd**: `could not create "file system mounted" notification.` (`notify_register_mach_port`).
3. **notifyd.** Apple's `/usr/sbin/notifyd` (fetched with `sysvol.py get`, with its plist) runs and checks its name in. But it connects
   its server port only on launchd's event-publisher `XPC_EVENT_PUBLISHER_ACTION_INITIAL_BARRIER` (published `notifyd.c`). It sends
   launchd routines 0x193 and 0x10000196, which lshost cannot answer: launchd is not open source, and its replies cannot be seen on the
   Mac (730: dtrace is refused under SIP). Every libnotify client then waits forever on `_notify_server_checkin` (id 1023, section 4).
   So `scripts/darwinuser/fixtures/notifyhost.c` stands in for it. It serves the `notify_ipc` subsystem as published in
   `notify_ipc.defs`:
   - check-in;
   - plain, check, signal, file descriptor, Mach port (`_2` and `_3`) and common-port registrations;
   - post;
   - check;
   - state;
   - cancel.

   A post goes to the registered ports. There is no shared memory (register_check answers size -1).

With these three jobs (notifyhost, configd, diskarbitrationd) beside 730's job set, diskarbitrationd logs `server has been started.`
(section 5) and the chain above completes.

## Regression

The following lanes were run with this dxrun and lshost: `live693`, `live697`, `live698`, `live726` (lane and `launch-compare`), `live730`,
`live731`, `live733`, and the 713 Catalyst / MacLab lifecycle lanes (from /var/tmp). The results are in
`docs/research/artifacts/inix-734/dxrun-runs.txt`, section 8. Only live730's job set gains the three jobs. The dxrun change adds one
iokit routine that answered MIG_BAD_ID before.

## gatekeeper.yml after this row

Every cell is now EQ on Linux, or is listed in 10.INIX-682's Notes as Mac-only or proposed Mac-only:
- Mac-only (726, 731): Rosetta translation, the answered first-launch prompt, enforce.sh's VM facts, and log show's exec-time scan
  and Sandbox report lines.
- Proposed Mac-only (730): the `open -n -a` launch through launchd, with the translocated run and `lsappinfo`.

The owner decides that list at 682. `gatekeeper.yml` stays in RETAINED until then.

## Files

- `scripts/darwinuser/dxrun/iokit.c`: `io_service_add_notification_bin_64`.
- `scripts/darwinuser/fixtures/notifyhost.c`: the notifyd stand-in. Build it for macOS like lshost:
  `clang --target=arm64-apple-macos15.0 -isysroot MacOSX.sdk -fuse-ld=lld -O1`.
- `scripts/gatekeeper/live730.py`: the jobs notifyhost (`NOTIFYHOST`), configd `-d` and diskarbitrationd. The translocation name is
  served. The BLOCKED rule is removed, and the selftest is updated.
- `docs/research/artifacts/inix-730/transcript.txt`: the new lane transcript.
- `docs/research/artifacts/inix-734/dxrun-runs.txt`: the runs above.
