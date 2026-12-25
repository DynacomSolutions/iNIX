#!/bin/sh
# 13.INIX-893: build an input on a cache miss, but stop when another job pushes the same key first.
# Usage: build-unless-pushed.sh SCRIPT [NAME=value ...]     (SCRIPT is a scripts/ci/*-inputs.sh with the exists, build and push commands)
#   Runs `sh SCRIPT build` in its own process group and polls `sh SCRIPT exists` every INIX_DEDUP_POLL seconds (default 120).
#   Build ends first: its exit code is the result, and on success `sh SCRIPT push` runs.
#   The artefact appears first: the whole build group gets TERM, then KILL after INIX_DEDUP_GRACE seconds (default 30), and the exit code is 0 without a push.
#   A cache hit needs nothing local: the later steps (pack-toolchain, consumer pulls) use `pull`, never the built ROOT. Since 13.INIX-905 pack-simroot trims the
#   built simroot ROOT/root when it is there with the right key and is complete, and pulls in every other case.
#   Group signals use the external kill (`env kill -s SIG -- -PGID`): the dash builtin kill does not take that form.
#   NAME=value words are passed to build, exists and push as environment.
set -u
SCRIPT=${1:?usage: build-unless-pushed.sh SCRIPT [NAME=value ...]}; shift
POLL=${INIX_DEDUP_POLL:-120}; GRACE=${INIX_DEDUP_GRACE:-30}
now() { date +%s; }
# running PID: true while the process lives and is not a zombie (an unreaped child still answers kill -0)
running() {
  kill -0 "$1" 2>/dev/null || return 1
  st=$(sed 's/.*) //' "/proc/$1/stat" 2>/dev/null) || return 0
  [ "${st%% *}" != Z ]
}
# gsig SIG PID: signal the whole group with the external kill, never the shell builtin
gsig() { env kill -s "$1" -- "-$2" 2>/dev/null; }
# waitgone PID SECONDS: true when PID has ended within SECONDS
waitgone() {
  i=0
  while running "$1"; do
    [ "$i" -lt "$2" ] || return 1
    sleep 1; i=$((i + 1))
  done
}

t0=$(now)
env "$@" setsid sh "$SCRIPT" build &
pid=$!
last=$(now)
while running "$pid"; do
  sleep 1
  running "$pid" || break
  [ $(($(now) - last)) -ge "$POLL" ] || continue
  last=$(now)
  if env "$@" sh "$SCRIPT" exists >/dev/null 2>&1; then
    echo "cache appeared during the build (pushed by another job), build stopped"
    gsig TERM "$pid" || { echo "warning: group TERM failed, signalling pid $pid only" >&2; kill -TERM "$pid" 2>/dev/null || true; }
    waitgone "$pid" "$GRACE" || {
      echo "build still running after $GRACE s, sending KILL" >&2
      gsig KILL "$pid" || kill -KILL "$pid" 2>/dev/null || true
      waitgone "$pid" 5 || echo "warning: build pid $pid did not end" >&2
    }
    gsig KILL "$pid" || true # sweep any grandchild left in the group
    running "$pid" || wait "$pid" 2>/dev/null || true
    echo "build stopped after $(($(now) - t0)) s"
    exit 0
  fi
done
rc=0; wait "$pid" || rc=$?
echo "build took $(($(now) - t0)) s, exit $rc"
[ "$rc" -eq 0 ] || exit "$rc"
t1=$(now)
env "$@" sh "$SCRIPT" push || exit $?
echo "push took $(($(now) - t1)) s"
