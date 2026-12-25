#!/bin/bash
# 14.INIX-809 (R3 57m2, UIScreen size): the Mac side of the file-ID test (fixtures/fileid809.m). On Linux, lsd's
# -[FSNode initWithURL:flags:1 error:] on an app's executable fails with -10813 because NSURL's _NSURLFileIDKey is nil, so LaunchServices
# records no SDK version and SpringBoard runs the app in classic mode (375x667). The tool prints the raw getattrlist CoreServicesInternal
# makes for the file, the two volume look-ups on "/", NSURL's _NSURLFileIDKey / NSURLFileResourceIdentifierKey / NSURLVolumeIdentifierKey,
# and FSNode initWithURL flags 1. Run here in an iPhone 17 Pro iOS 27.0 simulator on itself and on Preferences' executable.
# Expected on the Mac: "fileid809: ok". Started only through scratch/r3/oracle-dispatch.sh (branch inix-809, runner xcode27).
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 600 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -20 "$W/e"; echo "--- $n exit $rc"; }
echo "=== INIX-809FILEID HOST"; sw_vers; xcodebuild -version | head -1
SDK=$(xcrun --sdk iphonesimulator --show-sdk-path)
step fixture xcrun clang --target=arm64-apple-ios16.0-simulator -isysroot "$SDK" -fobjc-arc -framework Foundation \
  -o "$W/fileid809" scripts/darwinuser/fixtures/fileid809.m
step fixturesign codesign -s - -f "$W/fileid809"
RT=$(xcrun simctl list runtimes | grep -o 'com.apple.CoreSimulator.SimRuntime.iOS-27-0' | head -1); echo "runtime $RT"
U=$(xcrun simctl create inix-809fileid com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); echo "=== INIX-809FILEID DEVICE $U"
xcrun simctl bootstatus "$U" -b >/dev/null 2>&1
for i in 1 2; do step "self$i" xcrun simctl spawn "$U" "$W/fileid809"; done
SR=$(xcrun simctl getenv "$U" SIMULATOR_ROOT 2>/dev/null); echo "SIMULATOR_ROOT $SR"
step prefs xcrun simctl spawn "$U" "$W/fileid809" "$SR/Applications/Preferences.app/Preferences"
step prefs_simpath xcrun simctl spawn "$U" "$W/fileid809" /Applications/Preferences.app/Preferences
xcrun simctl shutdown "$U" >/dev/null 2>&1; xcrun simctl delete "$U"
rm -rf "$W"; echo "=== INIX-809FILEID END"; exit 0
