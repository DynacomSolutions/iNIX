#!/bin/sh
# 10.INIX-753: the macOS login session of a CI job for programs run with darwin-run (scripts/darwinuser/run.sh): Apple's securityd under dxrun,
# so the Security framework's keychain calls (SecKeychain*, the `security` tool, keyring crates) work as on the Mac runner, whose job session
# is a "Background" one with no window server (Mac oracle scripts/darwinuser/oracle753.sh).
#   session.sh ensure DIR    start the session in DIR unless it runs (flock), wait until securityd has checked in; idempotent
#   session.sh env DIR       print the settings a dxrun needs to join it (DXRUN_BROKER, DXRUN_BOOTSTRAP, DXRUN_NOGUI)
#   session.sh stop DIR      end it (the programs of DIR's pid file, by pid)
#   session.sh check ROOT    exit 1 unless the Darwin root ROOT holds every program the session runs, executable, and securityd's folder
#                            (scripts/ci/dxroot-inputs.sh runs it after build and pull: a broken root fails there, not in a consumer's tests)
# A session is: machbroker (cross-process Mach ports, 10.INIX-622), lshost (fixtures/lshost.c, the launchd bootstrap stand-in, built for
# macOS) serving com.apple.SecurityServer, and /usr/sbin/securityd as its service, run as root (DXRUN_ROOT_PROGS, as launchd starts it).
# lshost's bootstrap port is published by dxrun (DXRUN_BOOTSTRAP_PUBLISH) as a broker gid, and every later darwin-run adopts it, so all the
# job's programs talk to the one securityd, as the processes of a Mac login session share launchd's services.
# The job's session has no graphic or console access (DXRUN_NOGUI=1, the Mac CI runner's): a locked keychain answers "User interaction is
# not allowed" (-25308) instead of asking for a password. Like the Mac runner's user, HOME gets a login keychain when it has no default keychain:
# ~/Library/Keychains/login.keychain-db with a random password, locked, the default and the search list (as `security` makes it).
# Needs DXRUN, DXROOT, QEMU (or an arm64 host), INIX_MACHBROKER and INIX_LSHOST_MACOS. DARWIN_SESSION_SECONDS bounds the session (default 6 h).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
# darwin-run: the setup action installs run.sh as bin/darwin-run (INIX_DARWIN_RUN) and this script as bin/darwin-session; in a checkout both
# are in scripts/darwinuser
run=$here/run.sh; [ -f "$run" ] || run=${INIX_DARWIN_RUN:?darwin session: INIX_DARWIN_RUN is not set and $here has no run.sh}
cmd=${1:-}; D=${2:-}
# the Darwin programs a session runs: securityd (lshost starts it, as root) and security (the login keychain set-up)
progs="/usr/sbin/securityd /usr/bin/security"
[ -n "$cmd" ] && [ -n "$D" ] || { echo "usage: session.sh ensure|env|stop DIR | check ROOT" >&2; exit 2; }
pids_alive() {
  [ -s "$D/pids" ] || return 1
  while read -r p; do [ -n "$p" ] && kill -0 "$p" 2>/dev/null || return 1; done < "$D/pids"
}
lshost_up() { [ -s "$1" ] && [ -S "$D/broker.sock" ] && pids_alive && grep -q 'check-in "com.apple.SecurityServer"' "$D/lshost.log" 2>/dev/null; }
up() { lshost_up "$D/bootstrap"; }
case "$cmd" in
check)
  bad=
  for p in $progs; do { [ -f "$D$p" ] && [ -x "$D$p" ]; } || bad="$bad $p"; done
  [ -d "$D/var/db/mds/messages" ] || bad="$bad /var/db/mds/messages/"
  [ -z "$bad" ] || { echo "darwin session: the root $D lacks, or cannot run:$bad" >&2; exit 1; }
  echo "darwin session: the root $D holds $progs (executable) and /var/db/mds/messages" >&2 ;;
env)
  up || { echo "darwin session: $D is not running" >&2; exit 1; }
  echo "DXRUN_BROKER=$D/broker.sock"; echo "DXRUN_BOOTSTRAP=$(cat "$D/bootstrap")"; echo "DXRUN_NOGUI=1"
  # 10.INIX-902: every dxrun of the session shares one Darwin /tmp (DXRUN_TMP), the one the session made (or its caller gave) at ensure
  [ -s "$D/dxrun-tmp.path" ] && echo "DXRUN_TMP=$(cat "$D/dxrun-tmp.path")" || true ;;
stop)
  # Linux /proc/PID/environ retains the initial environment. Re-exec without the
  # broker setting so the stop helper processes do not inherit it.
  if [ "${DXRUN_BROKER:-}" = "$D/broker.sock" ]; then
    unset DXRUN_BROKER
    exec sh "$0" "$@"
  fi
  # A caller can inherit the broker setting and run stop from its EXIT trap.
  ancestors=" $$ "
  p=$$
  while [ "$p" -gt 1 ]; do
    p=$(awk '$1 == "PPid:" { print $2; exit }' "/proc/$p/status" 2>/dev/null) || break
    [ -n "$p" ] && [ "$p" -gt 0 ] || break
    ancestors="$ancestors$p "
  done
  is_stop_ancestor() {
    case "$ancestors" in *" $1 "*) return 0 ;; *) return 1 ;; esac
  }
  # the started programs (pid file) and every program of the session: securityd runs in a process session of its own, outlives lshost and
  # keeps running on SIGTERM, so members are found by the session's broker socket in their environment; what is left after 2 s is killed
  members() {
    for e in /proc/[0-9]*/environ; do
      p=${e#/proc/}; p=${p%/environ}
      is_stop_ancestor "$p" && continue
      if grep -qzx "DXRUN_BROKER=$D/broker.sock" "$e" 2>/dev/null; then echo "$p"; fi
    done
  }
  ps=$(cat "$D/pids" 2>/dev/null || true)
  ps=$(
    for p in $ps; do
      if ! is_stop_ancestor "$p"; then echo "$p"; fi
    done
  )
  ms=$(members)
  for p in $ps $ms; do kill "$p" 2>/dev/null || true; done
  i=0; while [ -n "$(members)" ] && [ $i -lt 20 ]; do sleep 0.1; i=$((i + 1)); done
  for p in $(members); do kill -9 "$p" 2>/dev/null || true; done
  rm -f "$D/pids" "$D/bootstrap" "$D/lshost-bootstrap"
  # 10.INIX-902: the run folder the session made goes with it, after its programs; a DXRUN_TMP its caller gave stays
  if [ -f "$D/dxrun-tmp.own" ] && [ -s "$D/dxrun-tmp.path" ]; then t=$(cat "$D/dxrun-tmp.path"); rm -rf "$t"; fi
  rm -f "$D/dxrun-tmp.path" "$D/dxrun-tmp.own" ;;
ensure)
  mkdir -p "$D"
  up && exit 0
  # a start that failed once is not tried again by every later darwin-run of the job (each would wait for it); remove DIR/failed to retry
  failed() { [ -f "$D/failed" ] && { echo "darwin session: it did not start earlier in this job ($D/failed)" >&2; exit 1; }; return 0; }
  failed
  exec 9>"$D/.lock"; flock -w 600 9 || { echo "darwin session: $D/.lock held for 10 minutes" >&2; exit 1; }
  up && exit 0
  failed
  fail() { echo "darwin session: $*" >&2; echo "$*" > "$D/failed"; sh "$0" stop "$D"; exit 1; }
  : "${DXRUN:?}" "${DXROOT:?}" "${INIX_MACHBROKER:?}" "${INIX_LSHOST_MACOS:?}"
  sh "$0" check "$DXROOT" 2>/dev/null || { sh "$0" check "$DXROOT" || true; fail "the root $DXROOT cannot run the session (session.sh check)"; }
  [ -f "$D/pids" ] && sh "$0" stop "$D"
  rm -f "$D/broker.sock" "$D/bootstrap" "$D/lshost-bootstrap" "$D/lshost.log" "$D/wshost.log"
  # 10.INIX-902: one Darwin /tmp for the whole session, so that securityd, lshost and the later darwin-runs share files and sockets under /tmp. The caller's
  # DXRUN_TMP is used and never removed; else, with an absolute TMPDIR, $TMPDIR/dxrun-s.XXXXXX (removed by `stop`); else dxrun keeps the host's /tmp.
  if [ -n "${DXRUN_TMP:-}" ]; then echo "$DXRUN_TMP" > "$D/dxrun-tmp.path"
  else case ${TMPDIR:-} in /*) st=$(mktemp -d "${TMPDIR%/}/dxrun-s.XXXXXX") && { echo "$st" > "$D/dxrun-tmp.path"; : > "$D/dxrun-tmp.own"; } ;; esac; fi
  [ ! -s "$D/dxrun-tmp.path" ] || export DXRUN_TMP=$(cat "$D/dxrun-tmp.path")
  s=${DARWIN_SESSION_SECONDS:-21600}
  # 10.INIX-804: when INIX_WSHOST_MACOS is installed (and DXRUN_NO_WINDOWSERVER is unset), wshost sits in front of lshost so every darwin-run
  # gets com.apple.windowserver.active and com.apple.VirtualDisplay alongside com.apple.SecurityServer (forwarded via up_lookup to lshost).
  ws=; if [ -n "${INIX_WSHOST_MACOS:-}" ] && [ -x "$INIX_WSHOST_MACOS" ] && [ -z "${DXRUN_NO_WINDOWSERVER:-}" ]; then ws=$INIX_WSHOST_MACOS; fi
  ls_boot=$D/bootstrap; [ -z "$ws" ] || ls_boot=$D/lshost-bootstrap
  # both outlive this script (the job's later steps use them) and are bounded by timeout; their pids go to $D/pids for `stop`. Neither keeps
  # the lock's descriptor (9>&-): the lock is this start's, not the session's
  nohup timeout -k 5 "$s" "$INIX_MACHBROKER" -socket "$D/broker.sock" > "$D/machbroker.log" 2>&1 < /dev/null 9>&- &
  echo $! > "$D/pids"
  i=0; while [ ! -S "$D/broker.sock" ] && [ $i -lt 200 ]; do sleep 0.05; i=$((i + 1)); done
  [ -S "$D/broker.sock" ] || fail "machbroker did not start ($D/machbroker.log)"
  # run.sh starts lshost; DXRUN_SESSION is cleared so it does not try to join the session it starts
  DXRUN_SESSION= DXRUN_BROKER=$D/broker.sock DXRUN_LAUNCHD=$INIX_LSHOST_MACOS DXRUN_ROOT_PROGS=/usr/sbin/securityd DXRUN_BOOTSTRAP_PUBLISH=$ls_boot \
    DXRUN_NOGUI=1 LSHOST_QUIET=1 LSHOST_SERVICES=1 LSHOST_NAMES='com.apple.SecurityServer$' LSHOST_LOG=$D/lshost.log DXRUN_NO_SCOPE=1 \
    nohup sh "$run" "$s" "$INIX_LSHOST_MACOS" /usr/sbin/securityd -i > "$D/session.log" 2>&1 < /dev/null 9>&- &
  echo $! >> "$D/pids"
  i=0; while ! lshost_up "$ls_boot" && [ $i -lt 1200 ]; do kill -0 "$(sed -n 2p "$D/pids")" 2>/dev/null || break; sleep 0.25; i=$((i + 1)); done
  lshost_up "$ls_boot" || { cat "$D/session.log" "$D/lshost.log" >&2 2>/dev/null || true; fail "securityd did not check in ($D/session.log, $D/lshost.log)"; }
  if [ -n "$ws" ]; then
    DXRUN_SESSION= DXRUN_BROKER=$D/broker.sock DXRUN_BOOTSTRAP=$(cat "$ls_boot") DXRUN_LAUNCHD=$ws DXRUN_BOOTSTRAP_PUBLISH=$D/bootstrap \
      DXRUN_NOGUI=1 DXRUN_NO_SCOPE=1 \
      nohup sh "$run" "$s" "$ws" --serve > "$D/wshost.log" 2>&1 < /dev/null 9>&- &
    echo $! >> "$D/pids"
    i=0; while ! up && [ $i -lt 400 ]; do kill -0 "$(sed -n 3p "$D/pids")" 2>/dev/null || break; sleep 0.25; i=$((i + 1)); done
    up || { cat "$D/wshost.log" "$D/session.log" "$D/lshost.log" >&2 2>/dev/null || true; fail "wshost did not start ($D/wshost.log)"; }
  fi
  # the Mac runner's user has a login keychain: the default and only entry of the search list, locked (oracle753.sh BARE)
  eval "$(sh "$0" env "$D" | sed 's/^/export /')"
  if ! DXRUN_SESSION= sh "$run" 120 /usr/bin/security default-keychain -d user > /dev/null 2>&1; then
    k=$HOME/Library/Keychains/login.keychain-db
    mkdir -p "$HOME/Library/Keychains" "$HOME/Library/Preferences"
    if [ ! -f "$k" ]; then
      pw=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
      DXRUN_SESSION= sh "$run" 120 /usr/bin/security create-keychain -p "$pw" "$k" >&2
      DXRUN_SESSION= sh "$run" 120 /usr/bin/security lock-keychain "$k" >&2
    fi
    DXRUN_SESSION= sh "$run" 120 /usr/bin/security default-keychain -d user -s "$k" >&2
    DXRUN_SESSION= sh "$run" 120 /usr/bin/security list-keychains -d user -s "$k" >&2
  fi ;;
*) echo "usage: session.sh ensure|env|stop DIR | check ROOT" >&2; exit 2 ;;
esac
