#!/bin/bash
# 14.INIX-821 (windows slice of 10.INIX-752), Slice 2: AppKit window creation, order-front, app activation, and CPU window snapshot under the WindowServer stand-in.
# winprobe.m creates an NSApplication, sets activation policy, builds an NSWindow with drawn subviews, orders it front, activates the app, checks visible/key/active state,
# and writes a CPU window snapshot PNG via -[NSView cacheDisplayInRect:toBitmapImageRep:].
#   bash scripts/darwinuser/ws752/ws821_linux.sh OUT_DIR      (the consumer entry's environment: env.sh of the setup action)
# Gate (Slice 2): ws821_check.py verifies windowserver.active is served by wshost, NSWindow creation (number > 0), wshost bounds/order-front/activation tracking,
# winprobe visible=1 key=1 active=1, valid 320x200 CPU snapshot PNG with non-zero opaque and non-background pixels, and clean exit (rc 0).
# WS821_STANDIN=0 runs the same app under lshost alone, without wshost: the check must fail (lshost refuses com.apple.windowserver.active).
# WS821_ARG=webview puts a WKWebView in the window, as a Tauri app does.
# WS821_ARG=status-item checks the AppKit status item life cycle.
# Needs INIX_CLANG, INIX_SDK_MACOSX, INIX_MACHBROKER, DXRUN and DXROOT (INIX_DARWIN_RUN, default scripts/darwinuser/run.sh). Exit 0 when all Slice 2 gates pass.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${INIX_MACHBROKER:?}" "${DXRUN:?}" "${DXROOT:?}"
RUN=${INIX_DARWIN_RUN:-$HERE/../run.sh}
W=$OUT/work; rm -rf "$W" "$OUT/snap.png"; mkdir -p "$W/home"
# a Unix socket path is limited to 107 bytes: machbroker keeps its socket in $W
[ ${#W} -le 76 ] || { echo "ws821: FAIL the out dir is too long for machbroker's socket (${#W} bytes of work dir, 76 at most)"; exit 1; }
cc() { "$INIX_CLANG" --target=arm64-apple-macos13.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 "$@"; }
cc -fobjc-arc -framework AppKit -framework WebKit -framework Foundation -o "$W/winprobe" "$HERE/winprobe.m" || { echo "ws821: FAIL clang winprobe"; exit 1; }
cc -o "$W/lshost" "$HERE/../fixtures/lshost.c" || { echo "ws821: FAIL clang lshost"; exit 1; }
eval "$(python3 -I "$HERE/lsjobs.py" "$DXROOT")" || exit 1
RF=$DXROOT/var/folders/zz/zyxvpxvq6csfxvn_n0000000000000
[ -d "$DXROOT/var" ] || { echo "ws821: the root has no /var" >&2; exit 1; }
for d in 0 T C; do rm -rf "${RF:?}/$d/com.apple.coreservicesd"; mkdir -p -m 0700 "$RF/$d/com.apple.coreservicesd" || exit 1; done
LIMIT=${WS821_SECONDS:-240}
SNAP=$OUT/snap.png
args=()
if [ -n "${WS821_ARG:-}" ]; then args+=("$WS821_ARG"); fi
rc=0
if [ "${WS821_STANDIN:-1}" = 0 ]; then
  DXRUN_SESSION= MACHBROKER=$INIX_MACHBROKER DXRUN_TASKTOKENS=1 DXRUN_LAUNCHD=$W/lshost LSHOST_QUIET=1 HOME=$W/home TMPDIR=$W WINPROBE_SNAP=$SNAP \
    timeout -k 5 $((LIMIT + 20)) sh "$HERE/../broker.sh" sh "$RUN" "$LIMIT" "$W/lshost" "${JARGV[@]}" -- "$W/winprobe" "${args[@]}" > "$OUT/run.log" 2>&1 || rc=$?
else
  cc -Wall -Wextra -Werror -Wno-deprecated-declarations -o "$W/wshost" "$HERE/wshost.c" || { echo "ws821: FAIL clang wshost"; exit 1; }
  DXRUN_SESSION= MACHBROKER=$INIX_MACHBROKER DXRUN_TASKTOKENS=1 DXRUN_LAUNCHD=$W/lshost,$W/wshost LSHOST_QUIET=1 HOME=$W/home TMPDIR=$W WINPROBE_SNAP=$SNAP \
    timeout -k 5 $((LIMIT + 20)) sh "$HERE/../broker.sh" sh "$RUN" "$LIMIT" "$W/lshost" "${JARGV[@]}" -- "$W/wshost" "$W/winprobe" "${args[@]}" > "$OUT/run.log" 2>&1 || rc=$?
fi
echo "ws821: rc $rc"
grep -a '^winprobe: ' "$OUT/run.log" | head -n 16
grep -a -E '^wshost: (unknown|launchd)' "$OUT/run.log" | sort | uniq -c | sort -rn | head -n 8
echo "ws821: windowserver.active look-ups refused: $(grep -a -c '^lshost: unknown "com.apple.windowserver.active"' "$OUT/run.log"), served by wshost: $(grep -a -c '^wshost: look-up "com.apple.windowserver.active"' "$OUT/run.log")"
echo "ws821: window routines answered by wshost: $(grep -a -c '^wshost: window [0-9]* created' "$OUT/run.log") window(s) created, $(grep -a -c '^wshost: unknown routine' "$OUT/run.log") unknown routine(s)"
ok=1
if [ "$rc" -ne 0 ]; then echo "ws821: FAIL winprobe exited with status $rc"; ok=0; fi
if [ "${WS821_ARG:-}" = status-item ]; then
  python3 -I "$HERE/ws821_check.py" --status-item "$OUT/run.log" || ok=0
else
  python3 -I "$HERE/ws821_check.py" "$OUT/run.log" "$SNAP" || ok=0
fi
if [ "$ok" != 1 ]; then
  grep -a -E '^lshost: (spawned|check-in|look-up|reset|refused|service pid|pid )' "$OUT/run.log" | tail -n 12
  exit 1
fi
echo "ws821: ok"
