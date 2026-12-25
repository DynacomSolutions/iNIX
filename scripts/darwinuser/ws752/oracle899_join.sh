# 10.INIX-899: the Mac capture of `wsprobe virtual-join` (the virtual display joins the online list): sourced by oracle899_join_aqua.sh and oracle899_join_background.sh,
# which set JOIN_SESSION. The first run in a fresh runner VM gives the first display ID (2) and the first generation (9), as the lane's stand-in has them.
# Steps (names as ws752_eq.py reads them): wsprobe-msglog (the Mach messages), wsprobe-nolog (what the client prints), then the msglog run again (does the second run repeat the first).
set +e
cd "$(dirname "$0")/../../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 300 "$@" >"$W/o" 2>&1; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n exit $rc"; }
U=$(id -u); UN=$(id -un)
echo "=== WS899 JOIN HOST ($JOIN_SESSION)"; sw_vers; uname -a; sysctl -n kern.hv_vmm_present hw.model; echo "uid $U user $UN"; echo "session: $(launchctl managername)"
AQ=""
if [ "$JOIN_SESSION" = aqua ]; then
  AQ="sudo -n launchctl asuser $U sudo -n -E -u $UN -H"
  if $AQ true; then echo "aqua wrapper: works"; else echo "aqua wrapper: refused"; AQ=""; fi
fi
echo "session of the probe: $($AQ launchctl managername)"
MAC=$(xcrun --sdk macosx --show-sdk-path)
step build-probe xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -fobjc-arc -framework Foundation -framework CoreGraphics \
  -framework ApplicationServices -framework AppKit -o "$W/wsprobe" scripts/darwinuser/ws752/wsprobe.m
step build-msglog xcrun clang --target=arm64-apple-macos13.0 -isysroot "$MAC" -dynamiclib -o "$W/msglog.dylib" scripts/darwinuser/ws752/msglog.c
step sign codesign -s - -f "$W/wsprobe" "$W/msglog.dylib"
echo "=== WS899 JOIN RUN"
step wsprobe-msglog $AQ env DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe" virtual-join
step wsprobe-nolog $AQ "$W/wsprobe" virtual-join
step wsprobe-msglog-2 $AQ env DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe" virtual-join
# the shared pages of 34106 (msglog WS899_PAGES): when does the WindowServer change a word, for the joining run and for the run that does not join (a mode change first)
step pages-join $AQ env WS899_PAGES=1 DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe" virtual-join
step pages-blocked $AQ env WS899_PAGES=1 DYLD_INSERT_LIBRARIES="$W/msglog.dylib" "$W/wsprobe" display-virtual
echo "=== WS899 JOIN END"
rm -rf "$W"; exit 0
