#!/bin/bash
# 10.INIX-912: Mac oracle for the drawn views of the PingApp fixture (examples/xcodegen-protobuf). It builds PingApp as oracle754.sh does (XcodeGen 2.46.0,
# SwiftProtobuf 1.28.2 with protoc 36.2, a consumer's xcodebuild flags), installs it on an iPhone 17 Pro, launches it with `simctl launch`, waits for the
# first rendered foreground frame, and takes `simctl io screenshot` (the PNG goes to the log as base64, because artifacts do not register on the Mac runners). Only Apple's
# command-line tools and XcodeGen run; nothing is disassembled.
# Run through mac-parity-regression.yml with xcode27 and pingapp_reference. Decode the PNG between the base64 markers and check its SHA-256.
# Record it as docs/research/artifacts/inix-912/mac-pingapp-RUNID.png for the Linux comparison.
set -euo pipefail
[ "$(uname -s)" = Darwin ] && [ -n "${GITHUB_ACTIONS:-}" ] && command -v xcrun >/dev/null 2>&1 || { echo "oracle912: runs on a Mac runner of mac-parity-regression.yml only" >&2; exit 2; }
cd "$(dirname "$0")/../.."
W=$(mktemp -d)
U=""
LP=""
cleanup() {
  if [ -n "$LP" ]; then
    kill "$LP" 2>/dev/null || true
    wait "$LP" 2>/dev/null || true
  fi
  if [ -n "$U" ]; then
    xcrun simctl shutdown "$U" >/dev/null 2>&1 || true
    xcrun simctl delete "$U" >/dev/null 2>&1 || true
  fi
  rm -rf "${W:?}"
}
trap cleanup EXIT

echo "=== INIX-912 HOST"
sw_vers
xcodebuild -version
F=$W/fx
cp -R examples/xcodegen-protobuf "$F"
curl -fsSL -o "$W/xcodegen.zip" https://github.com/yonaskolb/XcodeGen/releases/download/2.46.0/xcodegen.zip
curl -fsSL -o "$W/protoc.zip" https://github.com/protocolbuffers/protobuf/releases/download/v36.2/protoc-36.2-osx-aarch_64.zip
# Use the archive hashes measured by oracle754.sh.
(cd "$W" && shasum -a 256 -c <<'HASHES'
4d9e34b62172d645eed6457cac13fc222569974098ef4ee9c3368bedf0196806  xcodegen.zip
9cd98a532c5c5e0c4161314de0225de27e4c8a323917b6ea7b1b714d3ae23466  protoc.zip
HASHES
)
unzip -q "$W/xcodegen.zip" -d "$W"
unzip -q "$W/protoc.zip" -d "$W/protoc"
XG=$(find "$W/xcodegen" -type f -name xcodegen)
"$XG" generate --spec "$F/generated/xcodegen.yml" --project "$F/generated"
R="$F/generated/PingApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm"; mkdir -p "$R"; cp "$F/Package.resolved" "$R/Package.resolved"
export PROTOC_PATH="$W/protoc/bin/protoc"
[ "$("$PROTOC_PATH" --version)" = "libprotoc 36.2" ]
xcodebuild -project "$F/generated/PingApp.xcodeproj" -scheme PingApp -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath "$W/dd" -skipPackagePluginValidation -skipMacroValidation -onlyUsePackageVersionsFromResolvedFile CODE_SIGNING_ALLOWED=NO build
A="$W/dd/Build/Products/Debug-iphonesimulator/PingApp.app"
[ -f "$A/PingApp" ]
U=$(xcrun simctl create inix-912 com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro com.apple.CoreSimulator.SimRuntime.iOS-27-0)
xcrun simctl boot "$U"
xcrun simctl bootstatus "$U" -b
xcrun simctl install "$U" "$A"
# Wait for PingApp to report a rendered foreground frame before capture.
xcrun simctl launch --console-pty "$U" dev.inix.pingapp > "$W/ping.out" 2>&1 &
LP=$!
rendered='PingApp: foreground frame rendered'
for ((attempt = 0; attempt < 30; attempt++)); do
  if grep -qF "$rendered" "$W/ping.out" || ! ps -p "$LP" >/dev/null; then
    break
  fi
  sleep 1
done
cat "$W/ping.out"
kill -0 "$LP"
grep -qF 'PingApp: started 9 bytes' "$W/ping.out"
grep -qF 'PingApp: env model iPhone18,1 mainscreen 1206x2622' "$W/ping.out"
if ! grep -qF "$rendered" "$W/ping.out"; then
  echo "oracle912: PingApp did not report a rendered foreground frame within 30 seconds" >&2
  exit 1
fi
xcrun simctl io "$U" screenshot --type=png "$W/ping.png"
PW=$(sips -g pixelWidth "$W/ping.png" | awk '/pixelWidth/ {print $2}')
PH=$(sips -g pixelHeight "$W/ping.png" | awk '/pixelHeight/ {print $2}')
PS=$(wc -c < "$W/ping.png")
if [ "$PW" != 1206 ] || [ "$PH" != 2622 ] || [ "$PS" -le 0 ] || [ "$PS" -gt 3145728 ]; then
  echo "oracle912: expected a 1206x2622 PNG of at most 3 MiB. Got ${PW}x${PH}, $PS bytes" >&2
  exit 1
fi
echo "--- ping.png sha256"
shasum -a 256 "$W/ping.png"
echo "--- ping.png base64"
base64 -b 76 < "$W/ping.png"
echo "--- end base64"
echo "=== INIX-912 END"
