#!/bin/bash
# 3.INIX-639 Mac oracle (xcodebuild-oracle workflow, suite plist639, Xcode 26 and Xcode 27 jobs): the generated Info.plist of the fixture App
# (examples/xcodeproj-fixtures, GENERATE_INFOPLIST_FILE = YES) for Debug and Release, simulator and device, arm64, and per cell the target's
# whole -showBuildSettings -json (for the INFOPLIST_* settings the project does not name). Unsigned (CODE_SIGNING_ALLOWED=NO), as in 3.INIX-639,
# when Core had no Info.plist and could not be signed (3.INIX-555). 3.INIX-656: the same for Core.framework (GENERATE_INFOPLIST_FILE = YES),
# which -target App builds as its dependency: Core's -showBuildSettings, the built framework's Info.plist and files, and the embedded copy's
# Info.plist; and one -scheme App build per SDK with a generic run destination (product validation of embedded frameworks runs only with a
# run destination), its exit status and diagnostics. Nothing runs. Only the fixture is built (it is ours); every result is printed between markers.
#   oracle639.sh OUT
set -u
out=$1; mkdir -p "$out"; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
cp -R examples/xcodeproj-fixtures "$w/f"; chmod +x "$w/f"/Scripts/*.sh
for sdk in iphonesimulator iphoneos; do
  for cfg in Debug Release; do
    c="$sdk-$cfg"; d="$w/f"
    xcodebuild -project "$d/App.xcodeproj" -target App -sdk $sdk -configuration $cfg -showBuildSettings -json > "$out/$c-settings.json" 2>/dev/null || true
    xcodebuild -project "$d/App.xcodeproj" -target Core -sdk $sdk -configuration $cfg -showBuildSettings -json > "$out/$c-Core-settings.json" 2>/dev/null || true
    xcodebuild -project "$d/App.xcodeproj" -target App -sdk $sdk -configuration $cfg -arch arm64 \
      CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY= SYMROOT="$d/build" OBJROOT="$d/obj" build > "$w/$c.log" 2>&1
    echo "rc=$?" > "$out/$c-rc.txt"
    app="$d/build/$cfg-$sdk/App.app"
    plutil -convert json -o "$out/$c-Info.json" "$app/Info.plist" 2>/dev/null || echo "no Info.plist" > "$out/$c-Info.missing"
    (cd "$app" 2>/dev/null && find . | sort) > "$out/$c-files.txt"
    fw="$d/build/$cfg-$sdk/Core.framework"
    plutil -convert json -o "$out/$c-Core-Info.json" "$fw/Info.plist" 2>/dev/null || echo "no Info.plist" > "$out/$c-Core-Info.missing"
    plutil -convert json -o "$out/$c-CoreEmbedded-Info.json" "$app/Frameworks/Core.framework/Info.plist" 2>/dev/null || echo "no Info.plist" > "$out/$c-CoreEmbedded-Info.missing"
    (cd "$fw" 2>/dev/null && find . | sort) > "$out/$c-Core-files.txt"
    grep -E 'warning:|error:' "$w/$c.log" | sort -u | head -40 > "$out/$c-diagnostics.txt"
    # the Info.plist task line: what Xcode passed to builtin-infoPlistUtility
    grep -E -A3 '^ProcessInfoPlistFile .*/App\.app/Info\.plist' "$w/$c.log" | cut -c1-3000 > "$out/$c-infoplist-task.txt" || true
    grep -E -A3 '^ProcessInfoPlistFile .*/Core\.framework/Info\.plist' "$w/$c.log" | cut -c1-3000 > "$out/$c-Core-infoplist-task.txt" || true
  done
done
for sdk in iphonesimulator iphoneos; do
  case $sdk in iphonesimulator) dest='generic/platform=iOS Simulator';; *) dest='generic/platform=iOS';; esac
  d="$w/f"
  xcodebuild -project "$d/App.xcodeproj" -scheme App -configuration Debug -destination "$dest" \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY= SYMROOT="$d/dbuild" OBJROOT="$d/dobj" build > "$w/dest-$sdk.log" 2>&1
  echo "rc=$?" > "$out/dest-$sdk-rc.txt"
  grep -E 'warning:|error:' "$w/dest-$sdk.log" | sort -u | head -40 > "$out/dest-$sdk-diagnostics.txt"
  grep -E '^ValidateEmbeddedBinary|^Validate ' "$w/dest-$sdk.log" | cut -c1-500 | sort -u > "$out/dest-$sdk-validate.txt" || true
done
rm -rf "$w"
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
