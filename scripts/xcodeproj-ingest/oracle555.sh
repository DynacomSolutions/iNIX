#!/bin/bash
# 3.INIX-555 Mac oracle (xcodebuild-oracle workflow, suite fixtures555, runner xcode26 or xcode27): what Xcode builds from the fixtures that the Linux
# `inix build` generic recipe (build_project.py) builds, in the same form: a target of a project (-target) or a shared scheme (-scheme, the
# workspace of examples/xcodeproj-fixtures). Simulator, arm64, Debug, signed ad hoc. A -destination excludes -arch (run 40970423011), so a scheme
# build sets ARCHS=arm64. Only our fixtures are built. Per build: rc, sorted bundle paths,
# Info.plist as JSON, diagnostics; for multiws* (3.INIX-568, workspace-level schemes) what their pre and post actions recorded, and whether a failing
# pre- or post-action fails the build; every result is printed between markers (the runner's artifact service registers no artifact).
#   oracle555.sh OUT
set -u
out=$1; mkdir -p "$out"; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
# name | container flag | container | -target or -scheme | its name | product
while IFS='|' read -r n kind c sel s prod; do
  dd="$w/$n"
  if [ "$sel" = target ]; then
    xcodebuild "$kind" "$c" -target "$s" -sdk iphonesimulator -configuration Debug -arch arm64 CODE_SIGN_IDENTITY=- \
      SYMROOT="$dd/build" OBJROOT="$dd/obj" build > "$w/$n.log" 2>&1; echo "rc=$?" > "$out/$n-rc.txt"
    app="$dd/build/Debug-iphonesimulator/$prod"
  else
    xcodebuild "$kind" "$c" -scheme "$s" -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' ARCHS=arm64 CODE_SIGN_IDENTITY=- \
      -derivedDataPath "$dd" build > "$w/$n.log" 2>&1; echo "rc=$?" > "$out/$n-rc.txt"
    app="$dd/Build/Products/Debug-iphonesimulator/$prod"
  fi
  grep -E 'warning:|error:' "$w/$n.log" | sort -u > "$out/$n-diagnostics.txt"
  (cd "$app" 2>/dev/null && find . | sort) > "$out/$n-files.txt"
  plutil -convert json -o "$out/$n-Info.json" "$app/Info.plist" 2>/dev/null
  tail -n 30 "$w/$n.log" > "$out/$n-log-tail.txt"
  # 3.INIX-568: what the scheme pre and post actions recorded (variable names, chosen values, working directory, product present)
  find "$dd" -name 'scheme-*-env.txt' 2>/dev/null | while read -r f; do cp "$f" "$out/$n-$(basename "$f")"; done
done <<'L'
multiapp|-project|examples/xcodeproj-multi/Multi.xcodeproj|target|MultiApp|MultiApp.app
multipkgapp|-project|examples/xcodeproj-multi/Multi.xcodeproj|target|MultiPkgApp|MultiPkgApp.app
resapp|-project|examples/xcodeproj-ios-app/App.xcodeproj|target|ResApp|ResApp.app
fixture-ws|-workspace|examples/xcodeproj-fixtures/Fixture.xcworkspace|scheme|App|App.app
uiprobe|-project|examples/xctest-runner-ref/Ref.xcodeproj|scheme|UIProbe|UIProbe.app
multiws|-workspace|examples/xcodeproj-multi/Multi.xcworkspace|scheme|MultiAppActions|MultiApp.app
multiws-failpre|-workspace|examples/xcodeproj-multi/Multi.xcworkspace|scheme|MultiAppFailPre|MultiApp.app
multiws-failpost|-workspace|examples/xcodeproj-multi/Multi.xcworkspace|scheme|MultiAppFailPost|MultiApp.app
L
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
rm -rf "$w"
