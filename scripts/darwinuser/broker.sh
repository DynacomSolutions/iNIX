#!/bin/sh
# 10.INIX-622: run a command with a machbroker for its dxrun processes, so Darwin processes can pass Mach messages and port rights to each
# other. The broker is built on first use (Go), listens on a socket in a fresh directory and is killed by its PID when the command ends.
#   scripts/darwinuser/broker.sh COMMAND [ARGS...]     e.g. broker.sh sh scripts/darwinuser/run.sh 120 /path/to/ipcpair
#   MACHBROKER=a prebuilt broker; MACHBROKER_LOG=file for its log (-v)
set -eu
here=$(cd "$(dirname "$0")" && pwd)
dir=$(mktemp -d "${TMPDIR:-/tmp}/machbroker.XXXXXX")
bin=${MACHBROKER:-$dir/machbroker}
[ -x "$bin" ] || (cd "$here/../.." && go build -o "$bin" ./scripts/darwinuser/machbroker)
sock=$dir/broker.sock
start_broker() {
    if [ -n "${MACHBROKER_LOG:-}" ]; then
        exec "$bin" -socket "$1" -v 2>>"$MACHBROKER_LOG"
    else
        exec "$bin" -socket "$1"
    fi
}
# Linux limits filesystem socket addresses to 107 bytes. Open the directory
# only in the broker child so the wrapped command keeps its inherited FDs.
if [ "$(uname -s)" = Linux ] && [ "$(printf '%s' "$sock" | wc -c)" -gt 107 ]; then
    start_broker /proc/self/fd/8/broker.sock 8<"$dir" &
    bpid=$!
    sock=/proc/$bpid/fd/8/broker.sock
else
    start_broker "$sock" &
    bpid=$!
fi
# 10.INIX-902: the command may start several dxrun trees (run.sh twice, a client and a server): one Darwin /tmp for all of them. The caller's DXRUN_TMP is
# used and never removed; else, with an absolute TMPDIR, a folder made here and removed after the command (and its dxrun processes) ended.
dxt=
if [ -z "${DXRUN_TMP:-}" ]; then case ${TMPDIR:-} in /*) dxt=$(mktemp -d "${TMPDIR%/}/dxrun-s.XXXXXX") && export DXRUN_TMP=$dxt || dxt= ;; esac; fi
trap 'kill "$bpid" 2>/dev/null; wait "$bpid" 2>/dev/null; rm -rf "$dir"; [ -z "$dxt" ] || rm -rf "$dxt"' EXIT INT TERM
i=0; while [ ! -S "$sock" ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i + 1)); done
[ -S "$sock" ] || { echo "machbroker did not start" >&2; exit 1; }
rc=0; DXRUN_BROKER=$sock "$@" || rc=$?
exit $rc
