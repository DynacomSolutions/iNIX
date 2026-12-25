#!/bin/bash
# 14.INIX-820 (W2 of 10.INIX-752): the Linux lane of the WindowServer protocol stand-in. Builds wsprobe.m, msglog.c and wshost.c with the
# macOS SDK, runs `wsprobe display-all` (CI lane, 14.INIX-892: every phase of the Mac's default run, the events phase and the virtual displays included. WS752_ARG=display-virtual
# runs the phases without the events phase (W5), WS752_ARG=display-events the events phase without the virtual displays (W4), WS752_ARG=display the phases of W3 without both,
# WS752_ARG=list or change a subset) under dxrun with wshost as the bootstrap server, once plain and once with msglog.dylib
# inserted into wsprobe (and its child) only. The counterpart of oracle752.sh (the Mac). ws752_eq.py compares the output with the Mac capture.
#   bash scripts/darwinuser/ws752/ws752_linux.sh OUT_DIR      (the consumer entry's environment: env.sh of the setup action)
# WS752_NO_SERVER=1 runs wsprobe with dxrun's own empty bootstrap (DXRUN_BOOTSTRAP_SELF) and no wshost: the base, 0 displays.
# Writes OUT_DIR/ws752.txt between "===== WS752 BEGIN =====" and "===== WS752 END =====".
# WS752_ARG=repeat-mode-changes requires both runs to complete 260 commits and exit successfully.
# For the capture lanes, ws752_eq.py checks the output.
# Needs INIX_CLANG, INIX_SDK_MACOSX, INIX_MACHBROKER, DXRUN and DXROOT (INIX_DARWIN_RUN, default scripts/darwinuser/run.sh).
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${INIX_MACHBROKER:?}" "${DXRUN:?}" "${DXROOT:?}"
RUN=${INIX_DARWIN_RUN:-$HERE/../run.sh}
W=$OUT/work; rm -rf "$W"; mkdir -p "$W"
cc() { "$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 "$@"; }
cc -fobjc-arc -framework Foundation -framework CoreGraphics -framework ApplicationServices -framework AppKit -o "$W/wsprobe" "$HERE/wsprobe.m" || exit 1
cc -dynamiclib -o "$W/msglog.dylib" "$HERE/msglog.c" || exit 1
if [ -z "${WS752_NO_SERVER:-}" ]; then cc -Wall -o "$W/wshost" "$HERE/wshost.c" || exit 1; fi
export TMPDIR=${TMPDIR:-$W}
mkdir -p "$W/home"
ARG=${WS752_ARG:-display-all}
# 14.INIX-892: the events phase needs Apple's LaunchServices and CoreServices daemons: the client checks in with them before it sends 30283 (a request that
# carries its application serial number). lshost (fixtures/lshost.c) is then the bootstrap server of wshost, with the daemons of the Darwin root as its jobs
# (lsjobs.py: coreservicesd, launchservicesd, lsd, dirhelper), and wshost (its client) serves wsprobe, forwarding the look-ups it does not own to lshost (up_lookup in
# wshost.c). The daemons answer the check-in as on a Mac: wshost writes none of it. The other arguments (no events phase) keep wshost alone.
case "$ARG" in display-all|display-events|events) LS=1 ;; *) LS= ;; esac
if [ -n "$LS" ] && [ -z "${WS752_NO_SERVER:-}" ]; then
  cc -o "$W/lshost" "$HERE/../fixtures/lshost.c" || exit 1
  eval "$(python3 -I "$HERE/lsjobs.py" "$DXROOT")" || exit 1
  # coreservicesd keeps a folder of its own in root's per-user folder (var/folders/zz/zyxvpxvq6csfxvn_n0000000000000/{0,T,C}); it stops at start-up when they are
  # missing. They are made new for each run, so that no state of an earlier run is read: only these literal paths are removed.
  RF=$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000
  [ -d "$DXROOT/var" ] || { echo "ws752: the root has no /var" >&2; exit 1; }
fi
run() {   # run LOGFILE [NAME=VALUE...]: wsprobe $ARG; the NAME=VALUE words reach wsprobe only
  local log=$1; shift
  if [ -n "${WS752_NO_SERVER:-}" ]; then
    env "$@" DXRUN_BOOTSTRAP_SELF=1 sh "$RUN" 120 "$W/wsprobe" $ARG > "$log" 2>&1
  elif [ -n "$LS" ]; then
    for d in 0 T C; do rm -rf "${RF:?}/$d/com.apple.coreservicesd"; mkdir -p -m 0700 "$RF/$d/com.apple.coreservicesd" || return 1; done
    # DXRUN_TASKTOKENS: the daemons' check-in with coreservicesd (10.INIX-708); DXRUN_LAUNCHD names both bootstrap servers (lshost and wshost: launchd to their clients)
    MACHBROKER=$INIX_MACHBROKER DXRUN_TASKTOKENS=1 DXRUN_LAUNCHD=$W/lshost,$W/wshost LSHOST_QUIET=1 LSHOST_LOG=$W/lshost.log HOME=$W/home TMPDIR=$W \
      sh "$HERE/../broker.sh" sh "$RUN" 240 "$W/lshost" "${JARGV[@]}" -- "$W/wshost" "$@" "$W/wsprobe" $ARG > "$log" 2>&1
  else
    MACHBROKER=$INIX_MACHBROKER DXRUN_LAUNCHD=$W/wshost \
      sh "$HERE/../broker.sh" sh "$RUN" 120 "$W/wshost" "$@" "$W/wsprobe" $ARG > "$log" 2>&1
  fi
}
# W5: the msglog run first, then the plain one, as the Mac's oracle ran them: the WindowServer counts the virtual display IDs up across its clients (2, then 3),
# and wshost keeps the next ID in this file between its two runs.
export WSHOST_IDFILE="$W/vdid"
run "$W/msglog.log" DYLD_INSERT_LIBRARIES="$W/msglog.dylib"; rc2=$?
run "$W/plain.log"; rc1=$?
{
  echo "===== WS752 BEGIN ====="
  echo "== arg $ARG"
  echo "== wsprobe rc $rc1"
  grep -a '^wsprobe: ' "$W/plain.log"
  echo "== msglog rc $rc2"
  grep -a -E '^(wsprobe|msglog): ' "$W/msglog.log"
  echo "== wshost"
  grep -a -h '^wshost: ' "$W/plain.log" "$W/msglog.log" 2>/dev/null | head -n 400
  echo "===== WS752 END ====="
} > "$OUT/ws752.txt"
echo "ws752: $OUT/ws752.txt wsprobe rc $rc1 msglog rc $rc2, $(grep -c -a '^wsprobe: ' "$W/plain.log") probe lines"
if [ "$ARG" = repeat-mode-changes ]; then
  if [ "$rc1" -ne 0 ] || [ "$rc2" -ne 0 ] ||
     ! grep -aFxq 'wsprobe: repeated mode changes completed 260' "$W/plain.log" ||
     ! grep -aFxq 'wsprobe: repeated mode changes completed 260' "$W/msglog.log"; then
    echo 'ws752: expected 260 completed mode changes and exit status 0 in each run' >&2
    grep -aH '^wsprobe: repeated mode changes completed ' "$W/plain.log" "$W/msglog.log" >&2
    exit 1
  fi
fi
exit 0
