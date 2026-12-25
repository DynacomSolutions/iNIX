# LaunchServices type resolution under the Darwin runtime (10.INIX-666)

`icrtool` (Icon Composer's rendition tool) opens an `AppIcon.icon` package by its type. The package's UTI,
`com.apple.iconcomposer.icon` (it conforms to `com.apple.package`), is **not** in CoreTypes; it is exported
only by `Icon Composer.app` (`Contents/Info.plist`, `UTExportedTypeDeclarations`). So `.icon` resolves only
if a LaunchServices database that has learned that app's exported type is reachable.

Under `dxrun` (`inix-596-darwin-userland.md`) there was no LaunchServices server at all: the bootstrap
special port is null, the client falls back to an **empty in-process database** (0 Type, 0 Bundle units),
and `icrtool` prints `The file "AppIcon.icon" couldn't be opened.` and exits 255 (~13 s per run). No message
reaches any `lsd`, because there is no `lsd` and no bootstrap to find it.

This row runs Apple's macOS `lsd` under `dxrun` + the Mach broker (`machbroker`, INIX-622/659) and makes the
clients reach it, entirely black-box: from syscall/Mach traces, the message shapes on the broker, and the
public UTI/Info.plist formats. No Apple binary was disassembled, decompiled or byte-patched.

This branch is cut from `inix-563` (not `main`): it needs `DXRUN_CHILD_ENV` from #716 (landed on `inix-563`)
to pass `RB_PRINT_TREE`/`RB_REDIRECT_OUTPUT` into a compile child when the render-tree test below becomes
reachable.

## What now runs

- **`lsd` boots and serves under `dxrun` + `machbroker`.** It initialises, maps the shared cache, reads its
  bootstrap plist, retrieves its service names, builds and seeds its local database
  (`createAndSeedLocalDatabase`), and **persists** it to
  `/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/0/com.apple.LaunchServices.dv/`
  (`com.apple.LaunchServices-20971545-v2(…).csstore`, 819200 bytes, and the `SystemDataOnly` store). It then
  serves its listeners (`com.apple.lsd.mapdb`, `modifydb`, `open`, `advertisingidentifiers`,
  `trustedsignatures`, `dissemination`). Evidence: `artifacts/inix-666/lsd-boot-lshost.txt`.
- **A LaunchServices client reaches `lsd`.** `lsregister` and `icrtool`, run under the same bootstrap and
  broker, look `com.apple.lsd.mapdb` up by name, receive a send right the broker forwards, and talk to `lsd`.
  `icrtool` therefore gets **past** the bootstrap-null state it died in before. Evidence:
  `artifacts/inix-666/icrtool-reaches-lsd.txt`.

### The bootstrap stand-in (`scripts/darwinuser/fixtures/lshost.c`)

In a full macOS the bootstrap server is `launchd`. Apple's `libxpc` `bootstrap_check_in`/`_look_up` are
`xpc_pipe` routines on the bootstrap port: a listener check-in is message id `0x40000325`, a client look-up
is `0x40000324`, both carrying a `"CPX@"` dictionary whose `name` key is the service name; the reply is a
`"CPX@"` dictionary on reply id `0x20000000` with one port descriptor. `lshost` is a minimal macOS stand-in
for that, built like the other fixtures (`--target=arm64-apple-macos…`), run under `dxrun` + the broker:

- it owns a receive right, sets it as `TASK_BOOTSTRAP_PORT` so the programs it spawns inherit it (the 659
  special-port inheritance), and logs every message that arrives;
- on a **check-in** of a served name it hands the caller the receive right (`MOVE_RECEIVE`, value type
  `0x15000`) and keeps a send right — so `lsd`'s listeners come up;
- on a **look-up** it replies with a send right (`COPY_SEND`, value type `0xd000`) to that name's port, so a
  client reaches the service; a port is created on first use, so a look-up before the service's check-in
  still returns a right whose messages wait until the receive right moves (the 659 right-move ordering);
- any other name is refused by destroying the request, as `launchd` does for an unknown domain.

It drives the demonstration as `lshost SERVICE … -- CLIENT …`: the service starts first, each client in turn
after `LSHOST_AFTER` check-ins and after the previous client exited. `LSHOST_NAMES` sets the served prefixes
(default the `com.apple.lsd.` services and `com.apple.security.translocation`); `LSHOST_QUIET` logs one line
per message instead of a hex dump.

### `dxrun` change `lsd` needs to boot (`scripts/darwinuser/dxrun/bsd.c`)

`lsd` sets `UF_DATAVAULT` (`0x80`) on its database directory with `fchflags`, re-opens it, and checks
`st_flags` before it trusts the directory; `dxrun` implemented neither `chflags`/`fchflags` nor `st_flags`,
so `lsd` aborted in `-[_LSDefaults systemContentDatabaseStoreFileURL…]`. Linux has no BSD file flags, so
`dxrun` now keeps them in the host file's `user.dxrun.bsdflags` extended attribute (`chflags`/`fchflags`
write it, `stat`/`fstat` report it at `st_flags`, offset 116). Where the host file system has no user xattrs
the flags read as 0, as before. Fixture `scripts/darwinuser/fixtures/flags666.c`
(`artifacts/inix-666/flags666.txt`: `flags666: ok`). The `/var/folders/zz/…/0` state directory must exist in
the Darwin root first (`lsd` does not create its parents), as must `…/T` and `…/C`.

### Observability (`scripts/darwinuser/dxrun/mach.c`)

`DXRUN_TRACE=3` now dumps each outgoing `mach_msg` body (hex + printable, after the 24-byte header). This is
how the `xpc_pipe` check-in/look-up shapes and the `"CPX@"` dictionaries were read — observed message bytes,
nothing disassembled.

## What still fails, and why

`icrtool` reaches `lsd` but `.icon` still does not resolve, for one reason with two faces:

**LaunchServices shares its database to clients through shared memory that the broker does not carry across
processes.** A client that looks `com.apple.lsd.mapdb` up and connects to `lsd` still shows the **empty
in-process seed** — store length `…/773532`, **0 Type units, 0 Bundle units** — not `lsd`'s populated
819200-byte store (`artifacts/inix-666/client-db-empty.txt`). The store is passed as a memory-entry
(shared-memory) **port**, not inline or out-of-line bytes; `dxrun` does not model memory entries
(`mach_make_memory_entry`, MIG `4822`, is unimplemented, and `mach_vm_map` with an object port returns
`KERN_INVALID_ARGUMENT`), and the broker carries a port as a right by gid, not its backing memory. So the
mapped store never crosses from `lsd` to the client, and the client falls back to the empty database.

The same gap blocks seeding by registration: `lsregister -f "Icon Composer.app"` fails with `-50` on the
scan, because the modify path depends on the same shared store. And `lsd`'s own boot seed does not help: it
scans `/Applications` and descends into `/Applications/Xcode_27.app/Contents`, but not into
`Contents/Applications/Icon Composer.app`, so it never reads that app's exported `com.apple.iconcomposer.icon`
declaration (grep of the seed trace: zero `Icon Composer` paths).

This is the case INIX-659 deliberately deferred ("Out-of-line memory through shared memory … no simulator
service so far moves enough out-of-line data to matter"). LaunchServices is the first service that does.

## Next step (designed, not yet built)

A **snapshot-copy memory entry** over the broker, read-only, sufficient for the mapdb read path:

1. `dxrun`: a new port kind recording a `(address, size)` region; implement `mach_make_memory_entry_64`
   (MIG `4822`) on the task port to return such a port.
2. When that port is sent in a message, snapshot its bytes and ship them to the broker keyed by gid (a new
   additive broker op, like the existing out-of-line-byte carry); the receiving `dxrun` attaches the snapshot
   to its imported port.
3. `mach_vm_map` with that object port maps a fresh anonymous region and copies the snapshot in.

A snapshot copy is correct for a read-only database reply (the client never writes back; `modifydb` is a
separate, writable path that would still need registration to work). This must stay strictly additive and
keep the INIX-659 broker fixtures (`brokerfeat`, `ipcpair`) green. Only once the client sees `lsd`'s real
database can the Icon Composer UTI be registered and `.icon` resolve, after which the acceptance test
(`DXRUN_CHILD_ENV=RB_PRINT_TREE=1;RB_REDIRECT_OUTPUT=…` through a full `actool` compile to a `car`) becomes
reachable.

## Reproduce

```sh
# dxrun with the chflags/st_flags fix; the macOS SDK comes from the Darwin root (Xcode_27.app)
sh scripts/darwinuser/build.sh $W/bin/dxrun
SDK=$DXROOT/Applications/Xcode_27.app/Contents/Developer/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk
clang --target=arm64-apple-macos15.0 -isysroot $SDK -fuse-ld=lld -O1 -o $W/t/lshost   scripts/darwinuser/fixtures/lshost.c
clang --target=arm64-apple-macos15.0 -isysroot $SDK -fuse-ld=lld -O1 -o $W/t/flags666 scripts/darwinuser/fixtures/flags666.c

# the chflags/st_flags fixture
DXRUN=$W/bin/dxrun DXROOT=$DXROOT sh scripts/darwinuser/run.sh 60 $W/t/flags666 /tmp   # "flags666: ok"

# lsd under the broker via lshost, then a client; needs /usr/libexec/lsd and the dv dirs in the root
#   mkdir -p $DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/{0,T,C}
#   python3 -I scripts/darwinuser/sysvol.py many < scripts/darwinuser/root/system.txt   # fetches /usr/libexec/lsd
LS=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
DXRUN=$W/bin/dxrun DXROOT=$DXROOT LSHOST_QUIET=1 LSHOST_AFTER=6 \
  sh scripts/darwinuser/broker.sh sh scripts/darwinuser/run.sh 300 \
    $W/t/lshost /usr/libexec/lsd -- "$LS" -dump            # lsd boots and serves; client shows 0 Type units
```
