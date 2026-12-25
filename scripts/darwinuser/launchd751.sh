#!/bin/bash
# 10.INIX-751: the launchd user agent lane. The same script runs on a Mac (the oracle: Apple's launchctl and launchd) and on Linux (iNIX's
# launchctl stand-in, scripts/darwinuser/launchctl.py, with the job's Mach-O program run under dxrun). It does what a consumer's
# scripts/host-agent-service.sh does with a launchd service, and more of launchctl's surface, with the probe job fixtures/agent751.c:
# install a job plist, bootstrap it, wait until the job has reached the network (a TCP listener of this script on 127.0.0.1), read it with
# print and list, kill it and see KeepAlive start it again, kickstart -k, kill TERM, bootout, the error answers, legacy load/unload, and a
# job that exits with a code. Bash 3.2 (the Mac's /bin/bash).
#   bash scripts/darwinuser/launchd751.sh [OUT_DIR]     (Mac oracle: gh workflow run xctest-oracle.yml -f ref=BRANCH -f runner=xcode27 -f script=scripts/darwinuser/launchd751.sh)
#   AGENT=a built agent751 (default: built here with ${CC:-clang} for the host: the Mac's clang, or on Linux CC/CFLAGS set by the caller)
#   DOMAINS="gui system" (default: gui/<uid> when `launchctl print gui/<uid>` answers, system when `sudo -n true` works)
#   WAIT=seconds to wait for each job event (default 120: a job under qemu + dxrun starts in seconds, not milliseconds)
# Prints "== STEP name" records (rc and the output with the run's own paths, uid, labels and pids replaced by WORK, HOME, DOMAIN, LABEL, PID)
# and, between "== RAW name" and "== END", the full output of the print steps. launchd751_eq.py compares two such outputs.
set -u
OUT=${1:-${RUNNER_TEMP:-/tmp}/launchd751}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
WAIT=${WAIT:-120}
uid=$(id -u)
WORK=$OUT/work; rm -rf "$WORK"; mkdir -p "$WORK"
# the job's program sits in WORK on both sides, so its path compares equal
if [ -n "${AGENT:-}" ]; then cp "$AGENT" "$WORK/agent751"; else ${CC:-clang} ${CFLAGS:-} -O1 -o "$WORK/agent751" "$HERE/fixtures/agent751.c" || exit 1; fi
AGENT=$WORK/agent751

# the network the job reaches: one TCP listener on 127.0.0.1 that answers each "hello LABEL" line with "attested LABEL"
python3 -I - "$WORK/port" "$WORK/conns" <<'EOF' &
import socket, sys
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", 0)); s.listen(16)
open(sys.argv[1], "w").write(str(s.getsockname()[1]))
while True:
    c, _ = s.accept(); f = c.makefile("rb"); line = f.readline().decode().strip()
    with open(sys.argv[2], "a") as o: o.write(line + "\n")
    c.sendall(("attested " + line.split(" ", 1)[-1] + "\n").encode()); c.close()
EOF
lpid=$!
trap 'kill $lpid 2>/dev/null' EXIT
for _ in $(seq 50); do [ -s "$WORK/port" ] && break; sleep 0.2; done
PORT=$(cat "$WORK/port")

norm() {
  sed -e "s#$WORK#WORK#g" -e "s#domain for user gui: $uid\$#domain for user gui: UID#" -e "s#^\(		*\)$PORT\$#\1PORT#" -e "s#\"$PORT\";#\"PORT\";#" -e "s#$HOME#HOME#g" -e "s#$L#LABEL#g" -e "s#$X#XLABEL#g" -e "s#$D/#DOMAIN/#g" -e "s#$D\$#DOMAIN#g" -e "s#$D #DOMAIN #g" \
      -e 's/\(pid = \)[0-9][0-9]*/\1PID/' -e 's/\(start pid=\)[0-9]* ppid=[0-9]*/\1PID ppid=PPID/' -e 's/uid=[0-9]* euid=[0-9]*/uid=UID euid=EUID/' \
      -e "s/^[0-9][0-9]*\(	.*LABEL\)\$/PID\1/" -e 's/"PID" = [0-9]*;/"PID" = PID;/' -e 's/^[0-9][0-9]*$/PID/'
}
# step NAME CMD...: run, print rc and the normalised output
step() { local n=$1; shift; local o; o=$("$@" 2>&1); local rc=$?; echo "== STEP $n"; echo "rc=$rc"; printf '%s\n' "$o" | norm; }
raw() { echo "== RAW $1"; cat; echo "== END"; }
field() { sed -n "s/^	$1 = //p" | head -1; }
# wait_for SECONDS CMD...: until CMD succeeds
wait_for() { local t=$1; shift; local end=$(( $(date +%s) + t )); while ! "$@" >/dev/null 2>&1; do [ "$(date +%s)" -ge "$end" ] && return 1; sleep 1; done; }
logcount() { local n; n=$(grep -c "$2" "$1" 2>/dev/null); echo "${n:-0}"; }
svcpid() { $SUDO launchctl print "$D/$L" 2>/dev/null | field pid; }
newpid() { local p; p=$(svcpid); [ -n "$p" ] && [ "$p" != "$1" ] && [ "$(logcount "$LOG" 'attested and ready')" -ge "$2" ]; }

echo "== STEP host"
if [ "$(uname)" = Darwin ]; then echo "launchd: Apple"; sw_vers -productVersion | sed 's/^/macos /'; else echo "launchd: iNIX stand-in"; fi
domains=${DOMAINS:-}
if [ -z "$domains" ]; then
  launchctl print "gui/$uid" >/dev/null 2>&1 && domains="gui"
  sudo -n true 2>/dev/null && domains="$domains system"
fi
echo "domains:$domains" | sed 's/:  */: /'
for x in "gui/$uid" "user/$uid"; do
  o=$(launchctl print "$x" 2>&1); rc=$?
  echo "print ${x%%/*}/UID rc=$rc first=$(printf '%s\n' "$o" 2>/dev/null | head -1 | sed "s#$x#DOMAIN#")"
done
o=$(launchctl print "gui/$uid/dev.inix.none751" 2>&1); echo "print missing service rc=$? $(printf '%s' "$o" | sed -e "s#gui/$uid#DOMAIN#g" -e "s#gui: $uid\$#gui: UID#" | tr '\n' ' ')"
# error answers of the stand-in's other paths (10.INIX-751 second oracle)
o=$(launchctl print system 2>&1); echo "print system rc=$? first=$(printf '%s\n' "$o" 2>/dev/null | head -1)"
for a in "print gui/99999" "print user/99999" "print bogus" "bootout bogus" "bootout gui/$uid/dev.inix.none751" "kickstart gui/$uid/dev.inix.none751" \
         "kill TERM gui/$uid/dev.inix.none751" "bootstrap gui/$uid" "frobnicate" "list dev.inix.none751"; do
  o=$(launchctl $a 2>&1); rc=$?
  echo "== STEP err: $(echo "$a" | sed "s#/$uid#/UID#g")"; echo "rc=$rc"; printf '%s\n' "$o" | sed -e "s#gui/$uid#gui/UID#g" -e "s#: $uid\$#: UID#" | head -8
done

for dom in $domains; do
  if [ "$dom" = system ]; then D=system; SUDO="sudo -n"; PDIR=/Library/LaunchDaemons; USERKEY="<key>UserName</key><string>$(id -un)</string>"
  else D=gui/$uid; SUDO=""; PDIR=$WORK/LaunchAgents; USERKEY=""; fi
  L=dev.inix.agent751.$dom; X=dev.inix.exit751.$dom
  LOG=$WORK/$dom-agent.log; XLOG=$WORK/$dom-exit.log
  mkdir -p "$WORK/LaunchAgents"
  P=$PDIR/$L.plist; XP=$PDIR/$X.plist
  echo "== DOMAIN $dom"
  cat > "$WORK/$L.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$L</string>
  $USERKEY
  <key>ProgramArguments</key><array><string>$AGENT</string><string>serve</string><string>$PORT</string></array>
  <key>EnvironmentVariables</key><dict>
    <key>HOME</key><string>$HOME</string>
    <key>PROBE_VALUE</key><string>a value with spaces</string>
    <key>PATH</key><string>/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardErrorPath</key><string>$LOG</string>
  <key>StandardOutPath</key><string>$LOG</string>
</dict></plist>
PLIST
  cat > "$WORK/$X.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$X</string>
  $USERKEY
  <key>ProgramArguments</key><array><string>$AGENT</string><string>exit</string><string>3</string></array>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$XLOG</string>
</dict></plist>
PLIST
  printf '<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict><key>Label</key><string>%s</string></dict></plist>\n' "$L.bad" > "$WORK/bad.plist"
  if [ -n "$SUDO" ]; then $SUDO install -o root -g wheel -m 644 "$WORK/$L.plist" "$P"; $SUDO install -o root -g wheel -m 644 "$WORK/$X.plist" "$XP"
  else install -m 644 "$WORK/$L.plist" "$P"; install -m 644 "$WORK/$X.plist" "$XP"; fi

  step print-before $SUDO launchctl print "$D/$L"
  step bootstrap $SUDO launchctl bootstrap "$D" "$P"
  wait_for "$WAIT" grep -q 'attested and ready' "$LOG"; echo "== STEP attested"; echo "rc=$?"
  out=$($SUDO launchctl print "$D/$L" 2>&1); printf '%s\n' "$out" | norm | raw print-running
  echo "== STEP print-running"; printf '%s\n' "$out" | head -1 | norm
  for k in "active count" path type state program "stdout path" "stderr path" runs "last exit code" "last terminating signal"; do
    echo "$k = $(printf '%s\n' "$out" | field "$k")" | norm
  done
  echo "pid set = $([ -n "$(printf '%s\n' "$out" | field pid)" ] && echo yes || echo no)"
  printf '%s\n' "$out" | sed -n '/^	arguments = {/,/^	}/p' | norm
  echo "== STEP agent-start"; sed -n '1,/attested and ready/p' "$LOG" | norm
  echo "== STEP listener"; sort -u "$WORK/conns" | norm
  step bootstrap-again $SUDO launchctl bootstrap "$D" "$P"
  step list-label $SUDO launchctl list "$L"
  echo "== STEP list-line"; $SUDO launchctl list | grep "	$L\$" | norm

  p1=$(svcpid); kill -9 "$p1"
  wait_for "$WAIT" newpid "$p1" 2; echo "== STEP keepalive-after-kill9"; echo "rc=$?"
  out=$($SUDO launchctl print "$D/$L" 2>&1); printf '%s\n' "$out" | norm | raw print-after-kill9
  for k in state runs "last exit code" "last terminating signal"; do echo "$k = $(printf '%s\n' "$out" | field "$k")"; done

  p2=$(svcpid)
  step kickstart-k $SUDO launchctl kickstart -k "$D/$L"
  wait_for "$WAIT" newpid "$p2" 3; echo "== STEP kickstart-restarted"; echo "rc=$?"; echo "got SIGTERM lines = $(logcount "$LOG" 'got SIGTERM')"
  out=$($SUDO launchctl print "$D/$L" 2>&1)
  for k in state runs "last exit code" "last terminating signal"; do echo "$k = $(printf '%s\n' "$out" | field "$k")"; done

  p3=$(svcpid)
  step kill-bad-signal $SUDO launchctl kill BOGUS "$D/$L"
  step kill-term $SUDO launchctl kill TERM "$D/$L"
  wait_for "$WAIT" newpid "$p3" 4; echo "== STEP kill-term-restarted"; echo "rc=$?"; echo "got SIGTERM lines = $(logcount "$LOG" 'got SIGTERM')"
  out=$($SUDO launchctl print "$D/$L" 2>&1)
  for k in state runs "last exit code" "last terminating signal"; do echo "$k = $(printf '%s\n' "$out" | field "$k")"; done

  p4=$(svcpid)
  step bootout $SUDO launchctl bootout "$D/$L"
  wait_for 30 sh -c "! kill -0 $p4"; echo "== STEP bootout-stopped"; echo "rc=$?"; echo "got SIGTERM lines = $(logcount "$LOG" 'got SIGTERM')"
  step print-after-bootout $SUDO launchctl print "$D/$L"
  step bootout-again $SUDO launchctl bootout "$D/$L"
  step bootstrap-missing-file $SUDO launchctl bootstrap "$D" "$WORK/none.plist"
  step bootstrap-no-program $SUDO launchctl bootstrap "$D" "$WORK/bad.plist"

  step bootstrap-exit $SUDO launchctl bootstrap "$D" "$XP"
  wait_for "$WAIT" grep -q 'exiting 3' "$XLOG"; sleep 3
  out=$($SUDO launchctl print "$D/$X" 2>&1); printf '%s\n' "$out" | norm | raw print-exited
  echo "== STEP print-exited"
  for k in state runs "last exit code" "last terminating signal"; do echo "$k = $(printf '%s\n' "$out" | field "$k")"; done
  echo "pid set = $([ -n "$(printf '%s\n' "$out" | field pid)" ] && echo yes || echo no)"
  echo "== STEP list-line-exited"; $SUDO launchctl list | grep "	$X\$" | norm
  step kill-not-running $SUDO launchctl kill TERM "$D/$X"
  step kickstart-p-exited $SUDO launchctl kickstart -p "$D/$X"
  wait_for "$WAIT" sh -c "[ \$(grep -c 'exiting 3' '$XLOG') -ge 2 ]"; echo "== STEP kickstart-exited-ran"; echo "rc=$?"
  sleep 2; out=$($SUDO launchctl print "$D/$X" 2>&1); for k in state runs "last exit code"; do echo "$k = $(printf '%s\n' "$out" | field "$k")"; done
  step bootout-exited $SUDO launchctl bootout "$D/$X"

  if [ "$dom" = gui ]; then
    step load-w launchctl load -w "$P"
    wait_for "$WAIT" newpid "$p4" 5; echo "== STEP load-running"; echo "rc=$?"
    step load-again launchctl load "$P"
    step unload launchctl unload "$P"
    step print-after-unload launchctl print "$D/$L"
    step unload-not-loaded launchctl unload "$P"
    step bootstrap-system-nonroot launchctl bootstrap system "$P"
  fi
  $SUDO launchctl bootout "$D/$L" >/dev/null 2>&1; $SUDO launchctl bootout "$D/$X" >/dev/null 2>&1
  [ -n "$SUDO" ] && $SUDO rm -f "$P" "$XP"
done
echo "== DONE"
