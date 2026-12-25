# psynch read-write locks in dxrun, and actool's `.icon` path after them (10.INIX-671)

INIX-670 (`inix-670-memory-entries.md`) got LaunchServices clients to see `lsd`'s store. `actool --compile` of an
`.icon` then died in `ibtoold` with SIGTRAP: `psynch_rw_rdlock` (306) returned `ENOTSUP` and libpthread aborts on
that. This row implements the kernel half of libpthread's read-write locks and re-runs the `.icon` path.

All of it is black-box. Behaviour was learnt from `DXRUN_TRACE` syscall traces, return values, and the public
libpthread source (apple-oss-distributions/libpthread: `kern/kern_synch.c`, `kern/synch_internal.h`,
`src/pthread_rwlock.c`, `src/internal.h`). No Apple binary was disassembled, decompiled, strings-dumped or patched.

## Results

| Step | Before (INIX-670) | Now |
| --- | --- | --- |
| `rwlock671` fixture (contended `pthread_rwlock`) | SIGTRAP at the first contended `rdlock` | `rwlock671: ok`, 300 and 2000 rounds |
| `actool --compile AppIcon.icon` (iOS, iPhone + iPad) | `ibtoold` SIGTRAP after 306 → `ENOTSUP`, no output | exit 0: `Assets.car` (1,429,624 bytes), `AppIcon60x60@2x.png` 120×120, `AppIcon76x76@2x~ipad.png` 152×152, partial Info.plist with `CFBundleIcons` / `CFBundleIcons~ipad` |
| Repeatable | – | traced (160 s) and untraced (149 s) runs both exit 0; PNGs byte-identical, `.car` same size (bytes differ) |

The PNGs carry the document's artwork: the `icon.json` solid fill (sRGB 0.118, 0.353, 0.627) with the glass-rendered
`sq.png` layer on it, rounded-square mask. Checked by eye against the source package, nothing more.

Path taken: `lshost` → `lsd`, `lsregister -f "Icon Composer.app"` (exit 0), `actool` → `ictool --export-build-intermediary`
(Icon Composer's exporter, exit 0) → `AssetCatalogAgent-AssetRuntime` → `Assets.car`. The icon render goes through the
CoreGraphics renderer (`RB_PRINT_TREE` prints `render-cg` display lists). AssetRuntime's Metal lookup fails
(`-[MTLIOAccelServiceGlobalContext init]: IOServiceAddMatchingNotification failed fffffed1`) and it carries on without
a device. **`icrtool` is not run on this path**, so its Metal-device assertion (the INIX-596..598 wall) is not hit
here; it remains a separate wall for anything that does spawn `icrtool`.

Evidence: `artifacts/inix-671/actool-a2-a3.txt`, `actool-rwlock-trace.txt`, `actool-a1-sigpipe.txt`, `regression.txt`.

## The lock protocol (from public libpthread)

libpthread keeps three 32-bit sequence words in the lock, counting in `PTHRW_INC` (0x100) with flag bits below:

- **L** (`lcntval`), lock attempts: `K` 0x01, `E` 0x02 (exclusive held), `W` 0x04 (writer waiting), `M` 0x40, `I` 0x80 (fresh).
- **S** (`rw_seq`), grants: `S` 0x01 (fresh), `WSV` 0x04 (writer save).
- **U** (`ucntval`), unlocks.

A thread takes its L number in user space and enters the kernel only to block (306 read, 307 write), or, as the
unlocker, when U catches up with S and someone is waiting (308). The kernel replies with update bits
(`count << 8 | L bits`); `_pthread_rwlock_updateval` folds them into L and S.

## Implementation (`scripts/darwinuser/dxrun/psynchrw.c`)

A direct port of the XNU logic, simplified to one process:

- **Queues.** One entry per lock address (table of 512, linear search, one global lock), with a read and a write queue
  sorted by masked L sequence. A waiter's element lives on its own stack; it futex-waits on a `done` word and returns
  the update bits the unlocker left there.
- **Lock (306/307)** — `__psynch_rw_lock`: `_ksyn_check_init` (a lock seen fresh again is reinitialised,
  `CLEAR_REINIT_BITS`), `_kwq_handle_overlap` for a read that can join readers already granted, then
  `_kwq_handle_preposted_wakeup` if an unlock arrived before all waiters did, otherwise enqueue and wait.
- **Unlock (308)** — `_psynch_rw_unlock`: `find_diff` / `find_seq_till` to tell whether every expected waiter
  is in the kernel; if so `kwq_handle_unlock` (`kwq_find_rw_lowest`: one writer, or every reader below the lowest
  writer), otherwise keep a prepost for the last arriver.
- **Wired in** `bsd.c` (`DS_psynch_rw_rdlock/wrlock/unlock`).

Differences from XNU: waits are not interruptible (a handler runs and the wait resumes; libpthread retries on `EINTR`
anyway), so the interrupted-wakeup bookkeeping is dropped; process-shared locks are keyed by address within one
process only; idle queue entries are recycled when the table fills. The retired calls (`longrdlock` 297,
`yieldwrlock` 298, `downgrade` 299, `upgrade` 300, `unlock2` 309) are unused by libpthread and stay unimplemented.

## Second bug: Linux `EAGAIN` reached Darwin as `EDEADLK`

With the lock fixed (run a1), `actool` got further and failed with `Icon export exited with status 0, signal 13`.
The trace showed `actool`'s nonblocking `read_nocancel` on the pipe from `ictool` returning errno **11**. That is
Linux `EAGAIN`, but Darwin 11 is `EDEADLK` (Darwin `EAGAIN` is 35). `dx_errno` passed every Linux errno ≤ 34 through
unchanged. libdispatch treated it as a hard error and closed both read ends; `ictool` then took SIGPIPE writing its
29-byte result. `trap.c` now maps 11 → 35. Evidence: `artifacts/inix-671/actool-a1-sigpipe.txt`.

## Still unimplemented on this path

Seen in the a2 traces; none of them stopped the run (counts in `actool-a2-a3.txt`):

- BSD 550 (most frequent), 38, 545, 242, 165, 268, 245, 229.
- Task MIG 4822 on the task port.
- IOKit MIG 2809 and 2884 (service matching; the Metal lookup above is one caller).
- `lshost` has no `com.apple.bsd.dirhelper`, `opendirectoryd.membership`/`libinfo` or `diskarbitrationd`; clients
  carry on.

## Fixture and regressions

`scripts/darwinuser/fixtures/rwlock671.c`, four phases: readers queued behind a writer are admitted together; a
writer queued behind a reader gets the lock when it leaves (and `tryrdlock` gives `EBUSY` meanwhile); writers queued
behind a writer are granted one at a time; then 4 readers and 2 writers stress two locks, with exclusion and
torn-read checks on every grant. Under the INIX-670 `dxrun` it traps (SIGTRAP) as `ibtoold` did.

Final build: `rwlock671` 300 and 2000 rounds ok (earlier builds also 5×3000 and 8×2000 ok), `brokerfeat` (the 659
fixture) ok, `ipcpair` ok, `flags666` ok, `go test -count=1 ./scripts/darwinuser/machbroker/` ok.
Evidence: `artifacts/inix-671/regression.txt`.

## Reproduce

```sh
sdk=/var/tmp/inix-666/sdk   # the DXROOT SDK's .tbd files carry arm64e.x1, which lld rejects
clang --target=arm64-apple-macos15.0 -isysroot $sdk -fuse-ld=lld -O1 -o rwlock671 scripts/darwinuser/fixtures/rwlock671.c
sh scripts/darwinuser/build.sh /var/tmp/dxrun   # prints the path
export DXRUN=/var/tmp/dxrun DXROOT=/var/tmp/inix-563/root
sh scripts/darwinuser/run.sh 240 ./rwlock671 2000          # rwlock671: ok
```

The `actool` run is INIX-670's `ac.sh` (lshost + broker: `lsd`, `lsregister -f "Icon Composer.app"`, then
`actool --compile … --platform iphoneos --minimum-deployment-target 26.0 --target-device iphone --target-device ipad
--app-icon AppIcon … AppIcon.icon`) with this row's `dxrun`.
