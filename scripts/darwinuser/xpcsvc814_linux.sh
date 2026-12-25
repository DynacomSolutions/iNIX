#!/bin/bash
# 14.INIX-814 (G3): a bundled XPC service through launchd's routine 0x2c6 (fixtures/xpcsvc814.c). Builds a fixture app with an XPCServices
# bundle, runs the app under lshost and machbroker, and requires one "xpcsvc814: reply ok" and one "xpcsvc814: main thread ok" for each of the two services
# (their Info.plists, XML and binary, set RunLoopType NSRunLoop: the xpcservice-dict must carry it).
#   bash scripts/darwinuser/xpcsvc814_linux.sh OUT_DIR [LSHOST]    (the consumer entry's environment: env.sh of the setup action)
# LSHOST defaults to INIX_LSHOST_MACOS. A LSHOST built from a commit before 14.INIX-814 must FAIL here (no such service).
# Third argument "multi" runs the _MultipleInstances test instead: a service bundle (com.inix.xpcsvc814.mi) with XPCService _MultipleInstances true, and a
# client that connects with two instance UUIDs and with the first again: it needs two service pids, and the first pid for the first UUID
# ("xpcsvc814: instances ok"). A LSHOST from before the 14.INIX-814 instance keys must FAIL it (one job for the name).
# Needs INIX_CLANG, INIX_SDK_MACOSX, INIX_DARWIN_RUN (run.sh), INIX_MACHBROKER, DXRUN and DXROOT. Exit 0 when the reply came.
set -uo pipefail
OUT=${1:?out dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
HERE=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_MACOSX:?}" "${INIX_MACHBROKER:?}" "${DXRUN:?}" "${DXROOT:?}"
LS=${2:-${INIX_LSHOST_MACOS:?}}
MODE=${3:-single}
RUN=${INIX_DARWIN_RUN:-$HERE/run.sh}
APP=$OUT/X814.app; SVC=$APP/Contents/XPCServices/com.inix.xpcsvc814.xpc
FW=$APP/Contents/Frameworks/F814.framework/Versions/A/XPCServices/com.inix.xpcsvc814.fw.xpc
[ "$MODE" = multi ] && { SVC=$APP/Contents/XPCServices/com.inix.xpcsvc814.mi.xpc; }
rm -rf "$APP"; mkdir -p "$APP/Contents/MacOS" "$SVC/Contents/MacOS" "$FW/Contents/MacOS"
cc() { "$INIX_CLANG" --target=arm64-apple-macos14.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -fblocks "$@"; }
if [ "$MODE" = multi ]; then
  mkdir -p "$SVC/Contents/MacOS"
  cc -DXPCSVC814_MULTI -o "$APP/Contents/MacOS/xpcsvc814" "$HERE/fixtures/xpcsvc814.c" || exit 1
  cc -DXPCSVC814_SERVICE -framework Foundation -framework CoreFoundation -o "$SVC/Contents/MacOS/com.inix.xpcsvc814.mi" "$HERE/fixtures/xpcsvc814.c" || exit 1
  cat > "$SVC/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.inix.xpcsvc814.mi</string>
<key>CFBundleExecutable</key><string>com.inix.xpcsvc814.mi</string>
<key>CFBundlePackageType</key><string>XPC!</string>
<key>XPCService</key><dict><key>ServiceType</key><string>Application</string><key>RunLoopType</key><string>NSRunLoop</string><key>_MultipleInstances</key><true/></dict>
</dict></plist>
P
  cat > "$APP/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.inix.X814</string>
<key>CFBundleExecutable</key><string>xpcsvc814</string>
<key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>
P
else
cc -o "$APP/Contents/MacOS/xpcsvc814" "$HERE/fixtures/xpcsvc814.c" || exit 1
# RunLoopType NSRunLoop makes libxpc run the NSRunLoop class: the service links Foundation, as WebKit's do
cc -DXPCSVC814_SERVICE -framework Foundation -framework CoreFoundation -o "$SVC/Contents/MacOS/com.inix.xpcsvc814" "$HERE/fixtures/xpcsvc814.c" || exit 1
cat > "$SVC/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.inix.xpcsvc814</string>
<key>CFBundleExecutable</key><string>com.inix.xpcsvc814</string>
<key>CFBundlePackageType</key><string>XPC!</string>
<key>XPCService</key><dict><key>ServiceType</key><string>Application</string><key>RunLoopType</key><string>NSRunLoop</string><key>JoinExistingSession</key><true/><key>_Skipped</key><array><string>a,b</string></array></dict>
</dict></plist>
P
cp "$SVC/Contents/MacOS/com.inix.xpcsvc814" "$FW/Contents/MacOS/com.inix.xpcsvc814.fw" || exit 1
# the framework service's Info.plist is binary (bplist00, as the Apple frameworks ship it): lshost reads both
sed 's/com.inix.xpcsvc814</com.inix.xpcsvc814.fw</' "$SVC/Contents/Info.plist" | python3 -I -c 'import plistlib, sys
plistlib.dump(plistlib.loads(sys.stdin.buffer.read()), open(sys.argv[1], "wb"), fmt=plistlib.FMT_BINARY)' "$FW/Contents/Info.plist" || exit 1
head -c 8 "$FW/Contents/Info.plist" | grep -q '^bplist00$' || { echo "xpcsvc814: FAIL the framework service's plist is not binary"; exit 1; }
cat > "$APP/Contents/Info.plist" <<'P'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.inix.X814</string>
<key>CFBundleExecutable</key><string>xpcsvc814</string>
<key>CFBundlePackageType</key><string>APPL</string>
</dict></plist>
P
fi
TMPDIR=${TMPDIR:-$OUT} MACHBROKER=$INIX_MACHBROKER DXRUN_LAUNCHD=$LS LSHOST_QUIET=1 \
  timeout 280 sh "$HERE/broker.sh" sh "$RUN" 240 "$LS" "$APP/Contents/MacOS/xpcsvc814" > "$OUT/run.txt" 2>&1
echo "== rc $?" >> "$OUT/run.txt"
grep -E "^xpcsvc814:|lshost: (0x2c6|XPC service|unknown)" "$OUT/run.txt" | head -20
if [ "$MODE" = multi ]; then
  grep -q '^xpcsvc814: instances ok' "$OUT/run.txt" && ! grep -q '^xpcsvc814: FAIL' "$OUT/run.txt"
  exit
fi
[ "$(grep -c '^xpcsvc814: reply ok' "$OUT/run.txt")" = 2 ] && [ "$(grep -c '^xpcsvc814: main thread ok' "$OUT/run.txt")" = 2 ] && ! grep -q '^xpcsvc814: FAIL' "$OUT/run.txt"
