# INIX-708: task identity tokens and travelling task ports in dxrun, for coreservicesd's session check-in

Row 10.INIX-708 follows 10.INIX-688 (section 8) and 10.INIX-705. 688 found the exact blocker for the MacLab and Catalyst
launches run with Apple's daemons as lshost jobs. After its 10019 request to coreservicesd, a CarbonCore client calls MIG 3457
on its own task port. That is `task_create_identity_token` in the SDK's `mach/task.defs`. dxrun did not implement it, so the
client aborted in `_CARBONCORE__ABORTING_BECAUSE_THIS_PROCESS_COULD_NOT_CHECKIN_WITH_CORESERVICESD`.

## Result

1. **coreservicesd's session check-in now passes under dxrun**, for lsd (MacLab) and secinitd (Catalyst). Each client goes
   through the steps the Mac oracle shows (run 42127545277):
   - 10019 (FindService);
   - 3457 on its own task port, which gives a token;
   - 10054 (SCSessionUniverseInitializeConnectionWithResult) with that token;
   - coreservicesd sends 3458 (`task_identity_token_get_task_port`) to the token and gets the client's task port;
   - coreservicesd sends four `mach_vm_map` requests with memory entries to that task port. The Mac logs the same mappings as
     `_SCMapSharedSegment(... for client PID) => address`. The client dxrun maps each one shared with coreservicesd;
   - 10052 and 10050 follow.
2. **MacLab: EQ with the Mac.** With `DXRUN_TASKTOKENS=1`, `mac688.py jobs maclab` runs coreservicesd, launchservicesd, lsd
   and dirhelper as jobs. All 8 MachServices names check in, lsd included, and no job dies. The AppKit/SwiftUI app is still
   alive after 40 s and ends on SIGTERM (wait status 0xf). The Mac keeps it alive for 5 s and it ends on SIGTERM with exit 143
   (run 41030117653). Three runs gave the same result (`artifacts/inix-708/lifecycle-maclab-tokens.json` is the second).
   Without the setting the same dxrun still refuses as 688 recorded: lsd dies on the check-in abort.
3. **Catalyst: still refused, with a new blocker after the check-in.** secinitd now checks in with coreservicesd and stays up.
   It then looks up `com.apple.containermanagerd` (served by the containermanagerd job) and answers the app's sandbox request
   with a failure. The app reads the reply and calls `exit(1)` after 3 to 5 s (wait status 0x100). The reason in secinitd's
   reply, read from the message body dxrun traced (`artifacts/inix-708/secinitd-reply.txt`):

   ```
   container_query: Error Domain=MCMErrorDomain Code=149 "Container query {class: 2, persona: (null)} failed with 0
   (149) INVALID_CONFIG_FILE; "
   ```

   So the next gap is containermanagerd's container query for the app (container class 2). It is not one of the blockers the row
   expected next (a diskarbitrationd or configd root look-up trap, or WindowServer): neither app got that far on that path.
4. **Opt-in.** Everything is behind `DXRUN_TASKTOKENS=1`. Without it dxrun's behaviour is unchanged, so the other lanes need no
   rerun. The MacLab run without the setting reproduces 688's refusal.

Black box: the daemons, CarbonCore and the apps run as Apple ships them. Nothing of Apple's was disassembled, decompiled or
patched, and no reply of a private launchd or XPC protocol was made up. secinitd, containermanagerd and coreservicesd talk to
each other with their own messages; dxrun only carries them. The design comes from xnu's public `mach/task.defs`,
`mach/mach_vm.defs`, `mach/memory_entry` semantics and `bsd/kern/kern_prot.c`, from the Mac oracle's log and from the MIG ids and
message bodies dxrun saw.

## The design (`scripts/darwinuser/dxrun/mach.c`)

- **Tokens.** 3457 on this task's port makes a port of a new kind, `P_IDTOKEN`. 3458 on a token answers with this task's port,
  whatever flavour is asked for.
- **Ports that travel.** When this task's port or a token leaves in a message, `bk_export` gives it a machbroker id instead of
  sending `MACH_PORT_NULL`. The broker routes requests on that id back to this process. There `bk_deliver` queues them for a
  server thread (`ksrv`), which runs the same MIG server a local request gets, so vm calls act on this address space. Replies to
  a reply port of another process go back through the broker (`kreply`).
- **The other side.** In the other process the right is an ordinary remote send right. Its vm and port traps return
  `MACH_SEND_INVALID_DEST`, so libsyscall sends the MIG request instead. `pid_for_task` asks the owning dxrun (`DXK_PID`).
- **Shared memory.** xnu shares a memory entry's VM object between tasks; dxrun's entries were copies. Under the setting, an
  entry made from this task's memory remembers its address. When another process maps it, that process asks the owner
  (`DXK_ENTRY`, on the entry's own port). The owner moves those pages into a memfd mapped `MAP_SHARED` at the same address with
  the same bytes, and replies with its pid, the fd and the offset. The mapping process maps `/proc/PID/fd/N` with the protection
  it asked for. `mach_vm_remap` from another process's task port works the same way (`DXK_SHARE`). The `DXK_*` requests pass
  only between two dxruns, like kernel work; Darwin code never sees them.
- **Two fixes the check-in needed, both behind the setting:**
  - `gettid` (`pthread_getugid_np`) answers ESRCH for a thread that never called `settid`, as xnu does. dxrun answered 0
    without writing the ids, so CarbonCore asked for uid 0's session universe (`requestedUID=0` in 10054). coreservicesd refused
    without using the token. The Mac's client sends its own uid (`requestedUID=501` in the oracle log).
  - A daemon's main thread leaves through `dispatch_main`. After that, a thread dxrun made itself (the server thread) passed the
    `/proc/self/fd` test and read `/proc/self/maps` through qemu. qemu-user then crashed ("QEMU internal SIGSEGV {code=MAPERR,
    addr=0x20}"). dxrun now records when the main thread leaves and reads `/proc/thread-self/maps` from then on.

## Commands

The private root is a hard-link copy of 688's prepared root, at `/var/tmp/inix-708`. Its user database names
`/var/tmp/inix-708/home`. The zips are the committed `examples/runtime-artefacts` builds. MacLab is the copy 688 re-signed
without entitlements, because rcodesign is not installed here.

```
DXRUN=.../dxrun DXROOT=/var/tmp/inix-708/root MACHBROKER=.../machbroker LSHOST=.../lshost DXRUN_TASKTOKENS=1 \
  python3 -I scripts/darwinuser/mac688.py jobs maclab MacLab-macos-universal.zip WORK --alive 40
... jobs catalyst CatalystLab-maccatalyst-adhoc-min26.zip WORK --alive 40
python3 -I scripts/darwinuser/mac688.py compare docs/research/artifacts/inix-708
```

`mac688.py jobs` now hands `DXRUN_TASKTOKENS` (and `DXRUN_TASKPORTS`, `DXRUN_TRACE`, `DXRUN_LOG`, `OS_ACTIVITY_DT_MODE`) to
dxrun when they are set. `MAC688_LOG=FILE` keeps the whole run's output. A record that passes has an empty `blocked_on`.

## Mac oracle

`oracle688.sh` was rerun with the `chmod +x` fix in run 42140592606 (xcode27, ref inix-708). The excerpt is
`artifacts/inix-708/mac-oracle708.txt`.

- **Catalyst:** alive after 5 s and ends on SIGTERM (exit 143), as before. The session messages run in the same order
  as under dxrun: 10019, 10054 ("received identityToken ..., upgrade to client task port ..."), three
  `_SCMapSharedSegment` mappings into the client, 10052, then 10050.
- **MacLab:** now runs, but the committed zip runs as signed, with its entitlements. It was killed with SIGKILL (exit 137)
  within the 5 s window. The capture names no source for the kill: its log predicate covers coreservicesd, CarbonCore,
  secinitd, lsd, diskarbitrationd and launchservicesd, and no line there has the app's pid.
- **Reference:** the MacLab lifecycle reference stays run 41030117653. There the app runs ad hoc with its entitlements dropped
  (`codesign -f -s -`), stays alive for 5 s and ends on SIGTERM (exit 143). The dxrun MacLab cell uses the same
  entitlement-free copy.

## Limits

- The server thread answers one request at a time.
- A shared range is fixed when it is first shared (at most 128 per process). Only memory that is readable when it is shared can
  be shared.
- A thread that writes the range while it is moved into the memfd could lose that write. coreservicesd waits in `mach_msg` for
  the map reply, so this was not seen.
- Thread calls through a travelled task port (`task_threads` and similar) are not served. Nothing asked for them.
- Catalyst: containermanagerd's `INVALID_CONFIG_FILE` for the app's container query (result 3).

## Files

- `scripts/darwinuser/dxrun/mach.c`: tokens, export, the server thread, `kreply`, traps, `DXK_*`, shared mappings.
- `bsd.c` (`gettid`), `vm.c` and `thread.c` (maps after the main thread leaves), `main.c` and `dx.h` (`DXRUN_TASKTOKENS`).
- `scripts/darwinuser/mac688.py`: settings handed on, `MAC688_LOG`, `blocked_on` for a pass and for an app that exits by itself,
  and `compare` of the 708 records.
- `docs/research/artifacts/inix-708/`: `lifecycle-maclab-tokens.json`, `lifecycle-catalyst-tokens.json`,
  `secinitd-reply.txt`, `mac-oracle708.txt`.
