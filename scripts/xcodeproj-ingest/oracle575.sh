#!/bin/bash
# 4.INIX-575 Mac oracle (xcodebuild-oracle workflow, suite runpath575, Xcode 26 and Xcode 27 jobs): the run paths of the fixture App
# (examples/xcodeproj-fixtures, which uses the local package product LocalKit) for Debug and Release, simulator and device, so the run-path rules of
# ingest.py (linked_run_paths: swift-build's /usr/lib/swift, SwiftPM's imparted @loader_path and PackageFrameworks) can be checked beyond the
# Debug simulator capture of 3.INIX-301 and 4.INIX-546. Variants: main (App/main.swift), lib (an @main Entry.swift, as the run-path suite) and
# dt26 (main with IPHONEOS_DEPLOYMENT_TARGET=26.0, where the deployment target has Swift, concurrency and Span in the OS). Unsigned
# (CODE_SIGNING_ALLOWED=NO); nothing runs. Only the fixture is built (it is ours); every result is printed between markers.
#   oracle575.sh OUT
set -u
out=$1; mkdir -p "$out"; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
for v in main lib dt26; do
  cp -R examples/xcodeproj-fixtures "$w/$v"; chmod +x "$w/$v"/Scripts/*.sh
done
mv "$w/lib/App/main.swift" "$w/lib/App/Entry.swift"
printf 'import Core\nimport LocalKit\n\n@main struct Entry {\n    static func main() { print(coreGreeting(), localKitName()) }\n}\n' > "$w/lib/App/Entry.swift"
sed -i '' 's/main\.swift/Entry.swift/g' "$w/lib/App.xcodeproj/project.pbxproj"
for v in main lib dt26; do
  extra=(); [ "$v" = dt26 ] && extra=(IPHONEOS_DEPLOYMENT_TARGET=26.0)
  for sdk in iphonesimulator iphoneos; do
    for cfg in Debug Release; do
      c="$v-$sdk-$cfg"; d="$w/$v"
      xcodebuild -project "$d/App.xcodeproj" -target App -sdk $sdk -configuration $cfg -showBuildSettings ${extra[@]+"${extra[@]}"} 2>/dev/null \
        | grep -E '^\s+(LD_RUNPATH_SEARCH_PATHS|IPHONEOS_DEPLOYMENT_TARGET|BUILT_PRODUCTS_DIR|DISABLE_SWIFT_SPAN_COMPATIBILITY_RPATH|LINKER_DRIVER) ' > "$out/$c-settings.txt" || true
      xcodebuild -project "$d/App.xcodeproj" -target App -sdk $sdk -configuration $cfg -arch arm64 ${extra[@]+"${extra[@]}"} \
        CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY= SYMROOT="$d/build" OBJROOT="$d/obj" build > "$w/$c.log" 2>&1
      echo "rc=$?" > "$out/$c-rc.txt"
      bin="$d/build/$cfg-$sdk/App.app/App"
      if [ -f "$bin" ]; then xcrun otool -l "$bin" | grep -A2 LC_RPATH | grep -E '^ +path ' > "$out/$c-rpath.txt"; else echo "no binary" > "$out/$c-rpath.txt"; fi
      # the App link line (its object list is App's), the -rpath arguments only
      grep -E -- '-rpath' "$w/$c.log" | grep -E '/App\.build/' | grep -oE -- '-Xlinker -rpath -Xlinker [^ ]+' > "$out/$c-link-rpath.txt" || true
      grep -E 'error:' "$w/$c.log" | sort -u | head -20 > "$out/$c-errors.txt"
    done
  done
done
rm -rf "$w"
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
