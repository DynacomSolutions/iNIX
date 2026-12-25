#!/bin/bash
# 10.INIX-663: the order in which installd checks app extensions for CFBundleDisplayName (oracle663.sh, step install-device-build,
# reports only the first). Installs the device-build IOSExt.app again and again, each time giving the extension it reported a display
# name, until the install gets past the check. Only Apple's command-line tools are run; nothing is disassembled.
# Workflow xctest-oracle.yml (runner xcode27), script scripts/darwinuser/oracle663b.sh. Output is between "=== INIX-663" markers.
set +e
cd "$(dirname "$0")/../.." || exit 1
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }
W=$(mktemp -d)
echo "=== INIX-663 HOST"; sw_vers; xcodebuild -version
echo "=== INIX-663 APPEX-ORDER"
unzip -q examples/install-artefacts/iphoneos-development.ipa -d "$W/devipa"; DEVAPP=$(ls -d "$W"/devipa/Payload/*.app)
echo "readdir order: $(cd "$DEVAPP/PlugIns" && ls -f | grep appex | tr '\n' ' ')"
RT=$(xcrun simctl list -j runtimes | python3 -c 'import json,sys;print([x for x in json.load(sys.stdin)["runtimes"] if x["isAvailable"] and x["identifier"].endswith("iOS-27-0")][0]["identifier"])')
U=$(xcrun simctl create inix-663o com.apple.CoreSimulator.SimDeviceType.iPhone-17-Pro "$RT"); to 600 xcrun simctl boot "$U"; to 600 xcrun simctl bootstatus "$U" -b >/dev/null
for i in 1 2 3 4 5 6 7; do
  to 300 xcrun simctl install "$U" "$DEVAPP" >"$W/o" 2>"$W/e"; rc=$?
  x=$(grep -o 'PlugIns/[A-Za-z]*\.appex with ID [^ ]*' "$W/e" | head -1)
  echo "--- try $i exit $rc reported: ${x:-none}"
  if [ -z "$x" ]; then cat "$W/e"; break; fi
  n=$(echo "$x" | sed -E 's|PlugIns/([A-Za-z]*)\.appex.*|\1|')
  plutil -insert CFBundleDisplayName -string "$n" "$DEVAPP/PlugIns/$n.appex/Info.plist"
done
xcrun simctl shutdown "$U"; xcrun simctl delete "$U"; rm -rf "$W"
echo "=== INIX-663 END"
