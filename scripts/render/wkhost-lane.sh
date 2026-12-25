#!/bin/bash
# 10.INIX-830 (iOS WKWebView host probe): a UIWindow with a WKWebView in the iOS simulator under dxrun. fixtures/wkhost-probe.m (an app with a classic
# window and no scene) loads an HTML string, waits for didFinish, runs a script and writes a WKWebView snapshot to the PNG named by WKHOST_PNG.
# Runs under `sim-launch --until-exit` with no SpringBoard. Required lines: `wkhost: created`, `start`, `commit`, `finish`, `js iNIX page 42 320`,
# `snap 320x240` (any scale) and `png written`; the PNG must have a red centre. WKHOST_REQUIRE=0 prints the lines and passes whatever came.
# Needs the consumer environment (env.sh of .github/actions/setup): INIX_CLANG, INIX_SDK_IPHONESIMULATOR, INIX_RCODESIGN, INIX_SIM_LAUNCH.
# Usage: wkhost-lane.sh WORKDIR. Exit 0 when every required line came; 1 otherwise.
set -u
here=$(cd "$(dirname "$0")" && pwd); R=$(cd "$here/../.." && pwd); W=${1:?usage: wkhost-lane.sh WORKDIR}; mkdir -p "$W"
for v in INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN INIX_SIM_LAUNCH; do
  [ -n "${!v:-}" ] || { echo "wkhost-lane: $v is not set (source the consumer env.sh)" >&2; exit 2; }; done
fail() { echo "wkhost: FAIL $*" >&2; exit 1; }
P=$W/WkHostProbe.app; rm -rf "$P" "$W"/wk.png; mkdir -p "$P"; cp "$R/scripts/darwinuser/fixtures/wkhost-probe-Info.plist" "$P/Info.plist"
"$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -framework UIKit -framework WebKit \
  -framework Foundation -framework CoreGraphics -o "$P/WkHostProbe" "$R/scripts/darwinuser/fixtures/wkhost-probe.m" || fail "clang WkHostProbe"
"$INIX_RCODESIGN" sign "$P" > "$W/sign.log" 2>&1 || { cat "$W/sign.log" >&2; fail "rcodesign sign WkHostProbe.app"; }
# On failure, compare the same app without WebKit under --until-exit and under --alive with appsnap.
# This shows whether the launch mode or the library affects the stall.
plain_run() {  # name, then sim-launch arguments
  local n=$1; shift; local t=$(date +%s) r=0
  local stay=; [ "$n" = alive ] && stay=SIMCTL_CHILD_WKHOST_STAY=1
  rm -f "$W/log-$n.txt"; env SIMCTL_CHILD_WKHOST_LOG="$W/log-$n.txt" SIMCTL_CHILD_WKHOST_PLAIN=1 $stay "$@" > "$W/plain-$n.out" 2>&1 || r=$?
  echo "wkhost-plain-$n: rc $r, $(( $(date +%s) - t )) s"; grep -a '^wkhost: ' "$W/plain-$n.out" | sed "s/^/wkhost-plain-$n  /"
  echo "wkhost-plain-$n file log:"; cat "$W/log-$n.txt" 2>/dev/null || echo "(none)"
  [ "$r" -ne 0 ] && tail -n 8 "$W/plain-$n.out"
}
plain_diagnostics() {
  plain_run untilexit "$INIX_SIM_LAUNCH" --until-exit --timeout 120 "$P"
  if sh "$R/scripts/darwinuser/appsnap/build.sh" "$W/libinix_appsnap.dylib" > "$W/appsnap-build.log" 2>&1; then
    INIX_APPSNAP=$W/libinix_appsnap.dylib plain_run alive "$INIX_SIM_LAUNCH" --alive 10 --wait-for "wkhost: started" --timeout 120 "$P"
  else echo "wkhost-plain-alive: appsnap library did not build"; tail -n 5 "$W/appsnap-build.log"; fi
}
# 10.INIX-830: the WKWebView app under INIX_SIM_JOBSET=wkhost (LaunchServices daemons, backboardd and WebKit XPCServices paths).
# These diagnostics keep passing logs short and show the launch state when the snapshot fails.
wk_diag() {  # name
  local n=$1 f app_pid rb_pid
  echo "wkhost[$n] file log:"; cat "$W/log-$n.txt" 2>/dev/null || echo "(none)"
  echo "wkhost[$n] app output other than wkhost lines (first 30):"; grep -av '^wkhost: ' "$W/sim-launch-$n.out" | grep -a 'dxrun:\|crash\|signal\|qemu:\|WebKit\|WebContent\|error\|Error' | head -30
  for f in "${INIX_HOME:-/nonexistent}"/sim-launch/*/Logs/launch-*wkhostprobe.log "$HOME"/.inix/sim-launch/*/Logs/launch-*wkhostprobe.log; do
    [ -f "$f" ] && [ "$f" -nt "$W/mark-$n" ] || continue
    app_pid=$(grep -a 'lshost: spawned .*WkHostProbe pid ' "$f" | tail -n 1 | sed 's/.* pid \([0-9]*\).*/\1/')
    rb_pid=$(grep -a 'lshost: spawned .*/runningboardd pid ' "$f" | tail -n 1 | sed 's/.* pid \([0-9]*\).*/\1/')
    if [ -n "$app_pid" ]; then
      echo "wkhost[$n] all mach names looked up by WkHostProbe (pid $app_pid) in $f:"
      grep -a "from pid $app_pid " "$f" | grep -a ' name "' | sed 's/.*msg id \(0x[0-9a-f]*\).* name "\([^"]*\)".*/\1 \2/' | sort | uniq -c | sort -rn
      echo "wkhost[$n] WkHostProbe/WebKit/RunningBoard lshost lines (pid $app_pid, rb ${rb_pid:-none}):"
      grep -a -E "pid $app_pid\b|WebKit|bundle search|0x2c6|0x3e8|0x3ef|0x3f0|0x3f2|XPC service|unhandled routine" "$f" | grep -av 'diagnosticd\|coretelephony\|AXSpringBoardServer' | head -100
    fi
    if [ -n "$rb_pid" ]; then
      echo "wkhost[$n] all mach routines sent by runningboardd (pid $rb_pid) in $f:"
      grep -a "from pid $rb_pid " "$f" | grep -a ' name "' | sed 's/.*msg id \(0x[0-9a-f]*\).* name "\([^"]*\)".*/\1 \2/' | sort | uniq -c | sort -rn
    fi
    echo "wkhost[$n] every mach name looked up, with count, in $f:"
    grep -a ' name "' "$f" | sed 's/.* name "\([^"]*\)".*from pid \([0-9]*\).*/\1 (pid \2)/' | sort | uniq -c | sort -rn | head -60
    echo "wkhost[$n] last 30 look-ups in order (pid id name):"
    grep -a ' name "' "$f" | sed 's/.*msg id \(0x[0-9a-f]*\).* name "\([^"]*\)".*from pid \([0-9]*\).*/\3 \1 \2/' | grep -av 'diagnosticd\|coretelephony\|AXSpringBoardServer' | tail -n 30
    echo "wkhost[$n] lshost spawn and check-in lines:"; grep -a -i 'spawn\|check-in\|started\|XPC service\|0x2c6\|0x3e8\|0x3ef\|0x3f0\|0x3f2\|unhandled routine\|recorded\|launch:' "$f" | grep -av 'launch: note' | head -60
  done
}
# 10.INIX-830: the stack dump. dxrun prints where every thread of a process is when it gets SIGPWR (trap.c dump_entry). A watcher sends it to the
# dxrun processes at 100 s (early stall) and 320 s (after lsd's ~240 s cold boot), then wk_dump names the frames with simsym.py on failure.
wk_watch() {  # procs file: SIGPWR to every qemu-aarch64 of this user (the app and every daemon of the device: lsd, containermanagerd, backboardd), at 100 s, 320 s, then every 240 s
  ( sleep 100; k=0; while :; do
      for p in $(pgrep -u "$(id -u)" qemu-aarch64 2>/dev/null); do
        c=$(tr '\0' ' ' < /proc/$p/cmdline 2>/dev/null) || continue
        prog=${c##* -- }; [ "$prog" = "$c" ] && prog=$(echo "$c" | tr ' ' '\n' | grep -a '^/' | tail -n 1)
        echo "wkhost: SIGPWR to pid $p prog ${prog:0:150} tids $(ls /proc/$p/task 2>/dev/null | tr '\n' ' ')" >> "$1"; kill -PWR "$p" 2>/dev/null
      done; k=$((k+1)); [ $k = 1 ] && sleep 220 || sleep 240; done ) > /dev/null 2>&1 &
  WATCH_PID=$!
}
wk_dump() {  # dump file (the app's stderr, where dxrun writes the dump lines), procs file
  echo "wkhost[dump]: processes that got SIGPWR:"; cat "$2" 2>/dev/null | head -25
  echo "wkhost[dump]: dump lines found: $(grep -ac 'dxrun: dump tid' "$1" 2>/dev/null)"
  local cache; cache=$(find "${INIX_SIM_RUNTIME_ROOT:-/scratch/inix}" "$HOME" -maxdepth 14 -name dyld_sim_shared_cache_arm64 -not -name '*.map' 2>/dev/null | head -1)
  echo "wkhost[dump]: threads, last dump of each (cache: ${cache:-none}):"
  python3 -I "$R/scripts/render/wkhost-dumpsym.py" "$1" $cache 2>&1 | head -n 300
}
wk_run() {  # name, then env assignments for sim-launch
  local n=$1; shift; local t0=$(date +%s) rc=0 f
  rm -f "$W/log-$n.txt" "$W/procs-$n.txt"; : > "$W/mark-$n"
  wk_watch "$W/procs-$n.txt"
  env DXRUN_SHSEMA_SCALE="${DXRUN_SHSEMA_SCALE:-4}" SIMCTL_CHILD_WKHOST_APP_TIMEOUT="${WKHOST_APP_TIMEOUT:-480}" SIMCTL_CHILD_WKHOST_LOG="$W/log-$n.txt" SIMCTL_CHILD_WKHOST_PNG="$W/wk-$n.png" "$@" "$INIX_SIM_LAUNCH" --until-exit --timeout "${WKHOST_TIMEOUT:-300}" "$P" > "$W/sim-launch-$n.out" 2>&1 || rc=$?
  kill "$WATCH_PID" 2>/dev/null
  echo "wkhost[$n]: sim-launch rc $rc, $(( $(date +%s) - t0 )) s"; grep -a '^wkhost: ' "$W/sim-launch-$n.out" | sed "s/^/wkhost[$n]  /"
  if ! grep -aq '^wkhost: png written$' "$W/sim-launch-$n.out"; then
    { cat "$W/procs-$n.txt" "$W/sim-launch-$n.out" 2>/dev/null
      for f in "$HOME"/.inix/sim-launch/*/Logs/launch-*.log "${INIX_HOME:-/nonexistent}"/sim-launch/*/Logs/launch-*.log; do
        [ -f "$f" ] && [ "$f" -nt "$W/mark-$n" ] && cat "$f"
      done; } > "$W/dxlog-$n.txt" 2>/dev/null
    wk_dump "$W/dxlog-$n.txt" "$W/procs-$n.txt"
    local evdir="${INIX_EVIDENCE_DIR:-${INIX_SIM_EVIDENCE_DIR:-}}"
    if [ -n "$evdir" ]; then
      mkdir -p "$evdir" 2>/dev/null || true
      cp "$W/dxlog-$n.txt" "$evdir/" 2>/dev/null || true
    fi
    wk_diag "$n"
  fi
  eval "rc_$n=$rc"
}
WKHOST_TIMEOUT=${WKHOST_LS_TIMEOUT:-600} wk_run wkhost INIX_SIM_JOBSET=wkhost
cp "$W/sim-launch-wkhost.out" "$W/sim-launch.out"; rc=$rc_wkhost; [ -f "$W/wk-wkhost.png" ] && cp "$W/wk-wkhost.png" "$W/wk.png"
req=${WKHOST_REQUIRE:-1}
if [ "$rc" -ne 0 ] || ! grep -aq '^wkhost: png written$' "$W/sim-launch.out"; then
  echo "--- last lines of sim-launch.out"; tail -n 40 "$W/sim-launch.out"
  for f in "$HOME"/.inix/sim-launch/*/Logs/launch-*.log "${INIX_HOME:-/nonexistent}"/sim-launch/*/Logs/launch-*.log; do [ -f "$f" ] && { echo "--- tail $f"; tail -n 40 "$f"; }; done
  plain_diagnostics
  [ "$req" = 1 ] && fail "no WKWebView snapshot PNG (rc $rc)"; echo "wkhost: not required, passing"; exit 0
fi
for l in 'created' 'start' 'commit' 'finish' 'js iNIX page 42 320'; do grep -aq "^wkhost: $l\$" "$W/sim-launch.out" || { wk_diag wkhost; fail "missing line: wkhost: $l"; }; done
snapshot_failed() {
  wk_diag wkhost
  plain_diagnostics
  fail "$@"
}
grep -aq '^wkhost: snap [0-9]*x[0-9]*$' "$W/sim-launch.out" && [ -s "$W/wk.png" ] || snapshot_failed "no snapshot size line or empty PNG"
python3 -I - "$W/wk.png" <<'PY' || snapshot_failed "snapshot PNG is not red at the centre"
import struct, sys, zlib
d = open(sys.argv[1], "rb").read(); assert d[:8] == b"\x89PNG\r\n\x1a\n"
i, idat, w, h, bd, ct = 8, b"", 0, 0, 0, 0
while i < len(d):
    n, t = struct.unpack(">I4s", d[i:i+8]); b = d[i+8:i+8+n]; i += 12 + n
    if t == b"IHDR": w, h, bd, ct = struct.unpack(">IIBB", b[:10])
    if t == b"IDAT": idat += b
bpp = {2: 3, 6: 4}[ct]; assert bd == 8; raw = zlib.decompress(idat); stride = w * bpp; rows = []; prev = bytearray(stride); p = 0
for y in range(h):
    f = raw[p]; line = bytearray(raw[p+1:p+1+stride]); p += 1 + stride
    for x in range(stride):
        a = line[x-bpp] if x >= bpp else 0; b_ = prev[x]; c = prev[x-bpp] if x >= bpp else 0
        if f == 1: line[x] = (line[x] + a) & 255
        elif f == 2: line[x] = (line[x] + b_) & 255
        elif f == 3: line[x] = (line[x] + (a + b_) // 2) & 255
        elif f == 4:
            pa, pb, pc = abs(b_ - c), abs(a - c), abs(a + b_ - 2 * c); pr = a if pa <= pb and pa <= pc else (b_ if pb <= pc else c); line[x] = (line[x] + pr) & 255
    rows.append(line); prev = line
px = rows[h // 2][(w // 2) * bpp:(w // 2) * bpp + 3]; print("wkhost: png %dx%d centre %d %d %d" % (w, h, *px))
sys.exit(0 if px[0] > 200 and px[1] < 60 and px[2] < 60 else 1)
PY
echo "wkhost: ok a WKWebView in a UIWindow rendered a page and wrote its snapshot PNG under sim-launch"
