#!/bin/sh
# 4.INIX-596: run one Darwin program under dxrun, bounded: a user scope with a run-time limit and low I/O weight, and no core file
# (qemu-user would dump the whole reserved address space, which looks like a hang).
#   scripts/darwinuser/run.sh SECONDS DARWIN_PROGRAM [ARGS...]
#   DXRUN=path of the dxrun build (default /var/tmp/inix-596/bin/dxrun), DXROOT=the Darwin root (default /var/tmp/inix-596/root)
# On an x86_64 host dxrun runs under qemu-aarch64 with a Neoverse N2 model: its DC ZVA block is 64 bytes like Apple's cores
# (QEMU's `max` CPU zeroes 512 bytes and corrupts dyld's memory). On an arm64 host dxrun runs natively.
set -eu
t=$1; shift
dx=${DXRUN:-${INIX_DXRUN:-/var/tmp/inix-596/bin/dxrun}}; root=${DXROOT:-/var/tmp/inix-596/root}
ulimit -c 0
# 4.INIX-616: there is no cfprefsd here. With __CFPREFERENCES_AVOID_DAEMON, CFPreferences reads and writes the plist files itself
# (through an in-process XPC listener); without it every preference read fails and returns nothing.
export __CFPREFERENCES_AVOID_DAEMON=1
# ibtool and actool hand their work to a long-lived ibtoold daemon by default. Here the daemon would live in the scope of the run that
# started it and be killed by its time limit while serving a later run, which then exits 255 or writes nothing. IBToolNeverDeque makes
# the client run ibtoold itself, once per run. DXRUN_IBTOOLD_REUSE=1 keeps the daemon.
if [ -z "${DXRUN_IBTOOLD_REUSE:-}" ]; then export IBToolNeverDeque=1; fi
# 10.INIX-686: DXTRAP=path of dxtrap.so (scripts/darwinuser/dxtrap/build.sh) loads the plugin that serves DXRUN_NOPATCH=1: Darwin code runs as
# Apple shipped it, with no svc, mrs or PAC instruction rewritten (DXRUN_NOPATCH=1, set with it, implies DXRUN_PAC=1).
# 10.INIX-701: DXRUN_NOPATCH=sud instead traps Darwin's svc with Linux syscall user dispatch, no plugin (qemu-user emulates the prctl;
# arm64 Linux kernels do not have it). mrs TPIDR* is not handled in that mode. DXTRAP wins on an arm64 host too: qemu then runs the plugin.
# 10.INIX-703: QEMU=path of the qemu-aarch64 to use (default qemu-aarch64 on PATH). The pinned build with the local
# PR_PAC_SET_ENABLED_KEYS patch (scripts/darwinuser/qemu/build.sh) lets DXRUN_NOPATCH run arm64 (non-arm64e) programs with the keys off.
native=
case "$(uname -s)/$(uname -m)" in
  Linux/aarch64|Linux/arm64) [ -n "${DXTRAP:-}" ] || native=1 ;;
esac
if [ -n "$native" ]; then
  # spawn.c uses DXRUN_QEMU for exec and posix_spawn. Do not let an
  # inherited emulator path turn native children back into QEMU processes.
  unset DXRUN_QEMU DXRUN_QEMU_PLUGIN
else
  q=$(command -v "${QEMU:-qemu-aarch64}") || {
    echo "darwin-run: qemu-aarch64 is required on this host or with DXTRAP set. Install it or set QEMU." >&2
    exit 127
  }
fi
# 10.INIX-724: DXRUN_QEMU_CPU=the -cpu of qemu (default neoverse-n2,pauth-impdef=on); dxrun passes it on to the qemu of each child.
# neoverse-n2,pauth-impdef=on,pauth-fpac-combined=off (pinned qemu with patch 0002) traps AUT* but not BRAA/RETAA, as the Mac's CPU does.
cpu=${DXRUN_QEMU_CPU:-neoverse-n2,pauth-impdef=on}
# 10.INIX-753: DXRUN_SESSION=DIR runs the program in the job's macOS session (scripts/darwinuser/session.sh; INIX_DARWIN_SESSION names it when
# this script is installed elsewhere): started on first use, then shared by every later darwin-run, so keychain calls reach the one securityd.
if [ -n "${DXRUN_SESSION:-}" ]; then
  sess=${INIX_DARWIN_SESSION:-$(dirname "$0")/session.sh}
  if sh "$sess" ensure "$DXRUN_SESSION" >&2; then eval "$(sh "$sess" env "$DXRUN_SESSION" | sed 's/^/export /')"
  else echo "darwin-run: the macOS session in $DXRUN_SESSION did not start; running without it (no securityd)" >&2; fi
fi
# 10.INIX-931: qemu-user takes a process-wide lock (util/path.c) in every openat, execve and other call that names an absolute path, to look the name up
# below its library prefix. A fork copies one thread: a lock another thread of the guest holds at that moment stays held in the child for ever, and the
# child waits on it before it reaches exec (forkrace, about once in 25000 forks). With the prefix "/" qemu never looks names up and never takes the lock.
# The default prefix (/usr/gnemul/qemu-aarch64) holds nothing here, so no name changes. dxrun hides this setting from the Darwin program.
# Any other value (a user's own) keeps the lock and so the hang; dxrun is static and needs no prefix.
if [ -z "$native" ]; then : "${QEMU_LD_PREFIX:=/}"; export QEMU_LD_PREFIX; fi
if [ -n "${DXTRAP:-}" ]; then
  set -- env DXRUN_QEMU="$q" DXRUN_QEMU_PLUGIN="$DXTRAP" DXRUN_NOPATCH=1 DXRUN_QEMU_CPU="$cpu" "$q" -cpu "$cpu" -plugin "$DXTRAP" "$dx" -r "$root" "$@"
elif [ -n "$native" ]; then set -- "$dx" -r "$root" "$@"
else set -- env DXRUN_QEMU="$q" DXRUN_QEMU_CPU="$cpu" "$q" -cpu "$cpu" "$dx" -r "$root" "$@"; fi
# 10.INIX-724: while the user manager is busy (another job's daemon-reload on the host) systemd-run can fail to start the scope ("Transport
# endpoint is not connected", "Failed to request invocation ID for unit: Connection timed out") before the program runs, and the call failed
# with systemd's message. A marker written inside the scope shows whether the program started; only a scope that never started is tried again
# (up to 5 times), so a program never runs twice. Its own exit code passes through.
# 10.INIX-751: SECONDS 0 is a long-lived service of the launchctl stand-in (scripts/darwinuser/launchctl.py): no time limit and no scope of its own (the
# stand-in's supervisor bounds and signals it), and the program keeps this process's pid, so launchctl print shows the pid that kill reaches.
if [ "$t" = 0 ]; then exec "$@"; fi
# 10.INIX-760: a k3s pod has no user manager. With DXRUN_NO_SCOPE=1 (the consumer entry's darwin-run sets it) or no systemd-run at all, the program runs
# under timeout alone; the pod's own limits replace the scope.
if [ -n "${DXRUN_NO_SCOPE:-}" ] || ! command -v systemd-run >/dev/null 2>&1; then
  exec timeout -k 5 "$t" "$@"
fi
m=$(mktemp "${TMPDIR:-/tmp}/dxrun-start.XXXXXX"); rm -f "$m"
n=0
while :; do
  # the program's stderr goes through fd 3; the shell's own stderr is /dev/null for this one command, so its notice of a child that died of a
  # signal ("line N: PID User defined signal 1 ...", Darwin's SIGBUS is Linux's 10) does not reach the program's output. The rc carries it.
  # A retry is silent: the program's output is the same as on a first try.
  rc=0   # set -e is on: the status is taken with ||, or a failing program would end this script before the retry and the re-raise
  # the program's stderr is fd 3 (inherited through the scope); systemd-run's own messages go to $m.err and are shown only when no try started
  { systemd-run --user --scope -q -p RuntimeMaxSec=$((t + 30)) -p IOWeight=10 -p CPUWeight=20 sh -c ': > "$0"; exec "$@" 2>&3 3>&-' "$m" timeout -k 5 "$t" "$@" 2>"$m.err"; } 3>&2 2>/dev/null || rc=$?
  if [ -e "$m" ] || [ $n -ge 5 ]; then
    [ -e "$m" ] || cat "$m.err" >&2
    rm -f "$m" "$m.err"
    # a program that died of a signal: die of it too, as the exec of before did, so callers see the same wait status (no core: ulimit -c 0)
    if [ $rc -gt 128 ] && [ $rc -lt 160 ]; then trap - $((rc - 128)) 2>/dev/null; kill -$((rc - 128)) $$; fi
    exit $rc
  fi
  n=$((n + 1)); sleep 3
done
