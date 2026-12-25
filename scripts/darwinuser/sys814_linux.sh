#!/bin/bash
# 14.INIX-814: system-call answers that macOS WebKit's helpers depend on, under dxrun (fixtures/sys814.c, one mode per fix):
#   open-null   open, openat and stat of a NULL path give EFAULT as xnu does (G9); dxrun crashed in strcmp
#   qtn-apply   qtn_proc_apply_to_self (Quarantine call 87) answers 0: no quarantine is enforced (G5a); WebKit's services exited 77
#   tempdir     confstr(_CS_DARWIN_USER_TEMP_DIR, _USER_DIR, _CACHE_DIR) name existing folders /var/folders/zz/NAME/{T,0,C} of the uid (G7); dxrun makes them
#   madv-zero   madvise(MADV_ZERO) zeroes the range, aligned or not (G8); dxrun answered 0 and left the bytes
#   iopolicy    setiopolicy_np stores the policy and getiopolicy_np reads it back, per thread or per process (10.INIX-926); dxrun answered 0 to both
#   fsgetpath-root  fsgetpath for object ID 2 (kFSRootDirectoryID) returns "/" (10.INIX-954); lsd needs it to scan CoreTypes.bundle
#   posix-sem   sem_open, sem_wait, sem_trywait, sem_post, sem_close and sem_unlink as xnu answers them (mo-4zvmmv); dxrun had none, and visionOS's
#               wakeboardd stopped. Run twice: with dxrun's run folder, and without one (no TMPDIR: the names are in /dev/shm)
#   vm-anywhere vm_allocate finds room after freed ranges came into use again (mo-4zvmmv); dxrun answered KERN_NO_SPACE, and dyld then stopped watchOS's backboardd
#   vm-read     mach_vm_read gives a copy out of line (mo-4zvmmv); dxrun answered MIG_BAD_ID, and the simulated devices then dropped the touches of a UI test
#   vm-remap    vm_remap without copy shows the same pages at both addresses (mo-4zvmmv); dxrun made a copy, so SwiftUI lost values when its table of nodes grew,
#               and visionOS's home app aborted at random
#   rpc-limit   a request's time limit for its answer is exact, and at least DXRUN_RPC_MIN_MS long with that setting (mo-4zvmmv): backboardd allows 32 ms for each
#               question to a UI test's touchscreen; a later answer lost the tap. Run twice: without the setting, and with it
#   ulock-shared os_sync_wait_on_address with its shared flag wakes a waiter in another process (mo-4zvmmv); dxrun looked in its own process only
#   coop-pool   the cooperative pool (Swift concurrency) has no more threads than CPUs, and one for a QoS that has none (mo-4zvmmv); dxrun started one for each
#               job, so watchOS's clock face ran 186 at once and opened no app for minutes
#   timebase    the counter runs at 24 MHz as on Apple's machines (mo-4zvmmv, qemu patch 0015): Swift's runtime has that built in, and each Task.sleep() ended at once
#   boot-time   processes that start at different moments agree on CLOCK_MONOTONIC (mo-4zvmmv); dxrun's processes were up to 1 s apart
#   token-path  proc_pidpath_audittoken names the program of a token's process (mo-4zvmmv); dxrun had no proc_info_extended_id, and visionOS's shell then
#               could make no scene
#   pair-names  getsockname and getpeername answer for a socketpair (mo-4zvmmv); without them Network.framework refuses a connected socket, and no visionOS app
#               could join the render server's scene
#   userfolders dxrun makes the per-user folders only when missing, and writes nothing into a read-only root (script check, with the tempdir and ro-probe modes of the fixture):
#               (a) two starts on a root of symlinks to DXROOT: the second changes nothing (inode and mtime of every folder), and a folder removed
#               in between (C) is made again; (b) a root whose var is not writable (chmod 555 in a root of our own, the shared DXROOT is never changed):
#               dxrun starts, the probe runs, and var stays empty
#   broker      two processes under machbroker (fixtures/brokerfeat.c, needs INIX_MACHBROKER): port rights and their notifications (10.INIX-659), a pending request's
#               send-once right, and sockets and files through fileports (mo-4zvmmv): dxrun could not pass a socket, and visionOS's render server hands one to each app
#   bash scripts/darwinuser/sys814_linux.sh OUT_DIR MODE...     (the consumer entry's environment: env.sh of the setup action)
# Needs INIX_CLANG, INIX_SDK_MACOSX, INIX_DARWIN_RUN (run.sh), DXRUN and DXROOT. Exit 0 when each mode printed "sys814: MODE ok".
set -uo pipefail
OUT=${1:?out dir}; shift; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${DXRUN:?}" "${DXROOT:?}"
RUN=${INIX_DARWIN_RUN:-$HERE/run.sh}
"$INIX_CLANG" --target=arm64-apple-macos14.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$OUT/sys814" "$HERE/fixtures/sys814.c" || exit 1
rc=0
# a small root of our own: symlinks to the shared root's trees, and a var of its own (the shared root is only read)
mkroot() {   # DIR: Darwin root with a var that has db only
  rm -rf "$1"; mkdir -p "$1/var"
  for d in Applications bin Library System usr; do [ -e "$DXROOT/$d" ] && ln -s "$DXROOT/$d" "$1/$d"; done
  [ -e "$DXROOT/var/db" ] && ln -s "$DXROOT/var/db" "$1/var/db"
}
snap() { (cd "$1/var" && find folders -printf '%p %i %T@ %m\n' | sort); }   # name, inode, mtime, mode of each folder
userfolders() {
  local R=$OUT/ufroot log=$OUT/userfolders.txt bad=0; : > "$log"
  mkroot "$R"
  DXROOT=$R sh "$RUN" 60 "$OUT/sys814" tempdir >> "$log" 2>&1; grep -q '^sys814: tempdir ok$' "$log" || { echo "sys814: userfolders FAIL first start made no folders"; bad=1; }
  snap "$R" > "$OUT/uf.1"; sleep 1
  DXROOT=$R sh "$RUN" 60 "$OUT/sys814" tempdir >> "$log" 2>&1; snap "$R" > "$OUT/uf.2"
  cmp -s "$OUT/uf.1" "$OUT/uf.2" || { echo "sys814: userfolders FAIL the second start changed the folders"; diff "$OUT/uf.1" "$OUT/uf.2" | head -5; bad=1; }
  [ "$(wc -l < "$OUT/uf.1")" -ge 8 ] || { echo "sys814: userfolders FAIL too few folders: $(wc -l < "$OUT/uf.1")"; bad=1; }
  local C; C=$(find "$R/var/folders" -name C | head -1); rmdir "$C"
  DXROOT=$R sh "$RUN" 60 "$OUT/sys814" tempdir > "$OUT/uf.c.txt" 2>&1; [ -d "$C" ] && grep -q '^sys814: tempdir ok$' "$OUT/uf.c.txt" || { echo "sys814: userfolders FAIL a missing C was not made again"; bad=1; }
  echo "sys814: userfolders writable root: $(wc -l < "$OUT/uf.1") entries, second start unchanged"
  # (b) a read-only var: nothing is made, the probe runs
  local RO=$OUT/uroot-ro; mkroot "$RO"; rm -f "$RO/var/db"; chmod 555 "$RO/var"
  DXROOT=$RO sh "$RUN" 60 "$OUT/sys814" ro-probe > "$OUT/uf.ro.txt" 2>&1; local rc=$?
  grep '^sys814:' "$OUT/uf.ro.txt"
  grep -q '^sys814: ro-probe ok$' "$OUT/uf.ro.txt" || { echo "sys814: userfolders FAIL the probe did not run in the read-only root (rc $rc)"; bad=1; }
  [ -z "$(ls -A "$RO/var")" ] || { echo "sys814: userfolders FAIL dxrun wrote into the read-only var: $(ls -A "$RO/var")"; bad=1; }
  chmod 755 "$RO/var"; rm -rf "$RO" "$R"
  [ $bad = 0 ] && echo "sys814: userfolders ok"
  return $bad
}
broker() {
  "$INIX_CLANG" --target=arm64-apple-macos14.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$OUT/brokerfeat" "$HERE/fixtures/brokerfeat.c" || return 1
  DXRUN_TASKTOKENS=1 MACHBROKER=${INIX_MACHBROKER:?} sh "$HERE/broker.sh" sh "$RUN" 120 "$OUT/brokerfeat" > "$OUT/broker.txt" 2>&1; echo "== rc $?" >> "$OUT/broker.txt"
  grep -E '^brokerfeat' "$OUT/broker.txt"
  grep -q '^brokerfeat: ok$' "$OUT/broker.txt" || { echo "sys814: broker FAILED (rc/log in $OUT/broker.txt)"; tail -n 5 "$OUT/broker.txt"; return 1; }
  echo "sys814: broker ok"
}
for m in "$@"; do
  if [ "$m" = userfolders ] || [ "$m" = broker ]; then "$m" || rc=1; continue; fi
  sh "$RUN" 60 "$OUT/sys814" "$m" > "$OUT/$m.txt" 2>&1; echo "== rc $?" >> "$OUT/$m.txt"
  if [ "$m" = posix-sem ] && grep -q '^sys814: posix-sem ok$' "$OUT/$m.txt"; then
    env -u TMPDIR -u DXRUN_TMP sh "$RUN" 60 "$OUT/sys814" "$m" > "$OUT/$m.txt" 2>&1; echo "== rc $? (no run folder)" >> "$OUT/$m.txt"
  fi
  if [ "$m" = rpc-limit ] && grep -q '^sys814: rpc-limit ok$' "$OUT/$m.txt"; then
    DXRUN_RPC_MIN_MS=3000 sh "$RUN" 60 "$OUT/sys814" "$m" long > "$OUT/$m.txt" 2>&1; echo "== rc $? (with the setting)" >> "$OUT/$m.txt"
  fi
  grep -E '^sys814:' "$OUT/$m.txt"
  grep -q "^sys814: $m ok\$" "$OUT/$m.txt" || { echo "sys814: $m FAILED (rc/log in $OUT/$m.txt)"; tail -n 5 "$OUT/$m.txt"; rc=1; }
done
exit $rc
