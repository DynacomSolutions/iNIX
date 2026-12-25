#!/bin/bash
# 3.INIX-537 Mac oracle (xcodebuild-oracle workflow, suite multi537, Xcode 27 runner): what Xcode itself makes of examples/xcodeproj-multi, the fixture the
# Linux PIF path (to_pif.py, corpus_build.py) builds. Builds MultiApp (framework, app extension, synchronized folder, Run Script, template asset
# catalogue) and MultiPkgApp (local package product, deployment target 12.0 below the SDK's range) for the simulator, and runs actool on the template
# catalogue with and without --generate-swift-asset-symbol-extensions. Only the fixture is built (it is ours); every result is printed between markers.
#   oracle537.sh OUT
set -u
out=$1; mkdir -p "$out"; fx=examples/xcodeproj-multi; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
for t in MultiApp MultiPkgApp; do
  xcodebuild -project "$fx/Multi.xcodeproj" -target "$t" -sdk iphonesimulator -configuration Debug -arch arm64 CODE_SIGN_IDENTITY=- \
    SYMROOT="$w/build" OBJROOT="$w/obj" build > "$w/$t.log" 2>&1; echo "rc=$?" > "$out/$t-rc.txt"
  grep -E 'warning:|error:' "$w/$t.log" | sort -u > "$out/$t-diagnostics.txt"
  app="$w/build/Debug-iphonesimulator/$t.app"
  (cd "$app" 2>/dev/null && find . | sort) > "$out/$t-files.txt"
  plutil -convert json -o "$out/$t-Info.json" "$app/Info.plist" 2>/dev/null
  [ -f "$app/Assets.car" ] && xcrun assetutil --info "$app/Assets.car" > "$out/$t-assetutil.json" 2>&1
  xcrun otool -L "$app/$t" > "$out/$t-otool-L.txt" 2>&1; [ -d "$app/Frameworks/MultiKit.framework" ] && xcrun otool -D "$app/Frameworks/MultiKit.framework/MultiKit" >> "$out/$t-otool-L.txt" 2>&1
  tail -n 40 "$w/$t.log" > "$out/$t-log-tail.txt"
done
find "$w/obj" -name run-script.txt -exec cat {} \; > "$out/run-script.txt" 2>/dev/null
for ext in NO YES; do
  d="$w/actool-$ext"; mkdir -p "$d"
  xcrun actool "$fx/App/Assets.xcassets" --compile "$d" --platform iphonesimulator --minimum-deployment-target 17.0 --target-device iphone \
    --app-icon AppIcon --accent-color AccentColor --output-partial-info-plist "$d/partial.plist" --output-format human-readable-text \
    --generate-swift-asset-symbols "$d/GeneratedAssetSymbols.swift" --generate-swift-asset-symbol-extensions "$ext" > "$out/actool-$ext-stdout.txt" 2>&1
  echo "rc=$?" >> "$out/actool-$ext-stdout.txt"
  ls "$d" > "$out/actool-$ext-files.txt"; cp "$d/GeneratedAssetSymbols.swift" "$out/actool-$ext-GeneratedAssetSymbols.swift" 2>/dev/null
  plutil -convert json -o "$out/actool-$ext-partial.json" "$d/partial.plist" 2>/dev/null
  [ -f "$d/Assets.car" ] && xcrun assetutil --info "$d/Assets.car" > "$out/actool-$ext-assetutil.json" 2>&1
done
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
