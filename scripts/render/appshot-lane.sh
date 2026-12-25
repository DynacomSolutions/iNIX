#!/bin/bash
# 14.INIX-921 (render plan R4): the in-app snapshot lane. An app with no scene (fixtures/appsnap-probe.m: a classic window with the fixed test pattern of
# fixtures/screenprobe.m) runs under `sim-launch --screenshot PATH` with no SpringBoard. The library of scripts/darwinuser/appsnap draws the app's window
# on the CPU. The PNG must be 1206x2622 (the iPhone 17 Pro's screen) and equal the Mac's `simctl io screenshot` of ScreenProbe (the same pattern, the
# status bar and home indicator hidden; docs/research/artifacts/inix-865/mac-sim-44071759665.png, Mac oracle run 44071759665):
# 99% of the pixels within 8/255 (scripts/darwinuser/imgcmp.py).
# Needs the consumer environment (env.sh of .github/actions/setup): INIX_CLANG, INIX_SDK_IPHONESIMULATOR, INIX_RCODESIGN, INIX_SIM_LAUNCH. The lane builds the snapshot library itself (the setup action does not, so that no other lane pays for it).
# Usage: appshot-lane.sh WORKDIR. Exit 0 when the PNG matches; 1 otherwise.
set -u
here=$(cd "$(dirname "$0")" && pwd); R=$(cd "$here/../.." && pwd); W=${1:?usage: appshot-lane.sh WORKDIR}; mkdir -p "$W"
for v in INIX_CLANG INIX_SDK_IPHONESIMULATOR INIX_RCODESIGN INIX_SIM_LAUNCH; do
  [ -n "${!v:-}" ] || { echo "appshot-lane: $v is not set (source the consumer env.sh)" >&2; exit 2; }; done
fail() { echo "appshot: FAIL $*" >&2; exit 1; }
sh "$R/scripts/darwinuser/appsnap/build.sh" "$W/libinix_appsnap.dylib" || fail "clang libinix_appsnap.dylib"; export INIX_APPSNAP=$W/libinix_appsnap.dylib
P=$W/AppSnapProbe.app; rm -rf "$P" "$W"/shot.png*; mkdir -p "$P"; cp "$R/scripts/darwinuser/fixtures/appsnap-probe-Info.plist" "$P/Info.plist"
"$INIX_CLANG" --target=arm64-apple-ios16.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" -fuse-ld=lld -fobjc-arc -framework UIKit -framework Foundation \
  -framework CoreGraphics -o "$P/AppSnapProbe" "$R/scripts/darwinuser/fixtures/appsnap-probe.m" || fail "clang AppSnapProbe"
"$INIX_RCODESIGN" sign "$P" > "$W/sign.log" 2>&1 || { cat "$W/sign.log" >&2; fail "rcodesign sign AppSnapProbe.app"; }
t0=$(date +%s); rc=0
"$INIX_SIM_LAUNCH" --alive "${APPSHOT_ALIVE:-20}" --screenshot "$W/shot.png" --timeout "${APPSHOT_TIMEOUT:-600}" "$P" > "$W/sim-launch.out" 2>&1 || rc=$?
echo "appshot: sim-launch rc $rc, $(( $(date +%s) - t0 )) s"
if [ $rc -ne 0 ]; then tail -n 40 "$W/sim-launch.out" >&2; fail "sim-launch --screenshot rc $rc"; fi
grep -q "^screenshot $W/shot.png 1206x2622\$" "$W/sim-launch.out" && [ -s "$W/shot.png" ] || { tail -n 20 "$W/sim-launch.out" >&2; fail "sim-launch --screenshot wrote no 1206x2622 PNG"; }
grep -a '^appsnap: \|^appsnap-probe: ' "$W/sim-launch.out"
python3 -I "$R/scripts/darwinuser/imgcmp.py" "$W/shot.png" "$R/docs/research/artifacts/inix-865/mac-sim-44071759665.png" --diff "$W/diff.png" | tee "$W/imgcmp.txt"
[ "${PIPESTATUS[0]}" -eq 0 ] || fail "the in-app snapshot differs from the Mac's screenshot (see $W/imgcmp.txt, $W/diff.png)"
echo "appshot: ok the in-app snapshot equals the Mac's screenshot (99% within 8/255)"
