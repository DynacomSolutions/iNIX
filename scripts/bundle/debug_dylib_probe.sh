#!/bin/bash
# Find what makes Xcode emit a Debug debug-dylib stub (4.INIX-343). Usage: debug_dylib_probe.sh OUT_DIR
# Builds the INIX-247 projects Debug-only in variants and prints, per product, the file tree and the bundle (base64 tar.gz) between markers.
set +e  # the manifest loops end on a failed grep
out=$1; mkdir -p "$out/proj"; python3 scripts/bundle/xcode_projects.py "$out/proj" >/dev/null
# First available simulator UDID per platform, from simctl.
udid() { xcrun simctl list devices available -j | python3 -c '
import json,sys
want=sys.argv[1]; d=json.load(sys.stdin)["devices"]
for rt in sorted(d):
    if rt.split(".")[-1].startswith(want + "-") and d[rt]: print(d[rt][0]["udid"]); break' "$1"; }
xcrun simctl list runtimes; xcrun simctl list devices available | head -40
ONONE="SWIFT_OPTIMIZATION_LEVEL=-Onone ENABLE_TESTABILITY=YES"
SIGN="CODE_SIGNING_ALLOWED=YES CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY=-"
for pair in ExtensionHost:iOS:iOS TvProbe:tvOS:tvOS VisionProbe:xrOS:visionOS WatchIndependent:watchOS:watchOS; do
  IFS=: read -r p rt plat <<<"$pair"
  u=$(udid "$rt"); echo "sim udid $plat: ${u:-none}"
  sim="generic/platform=$plat Simulator"; dev="generic/platform=$plat"; conc="id=$u"
  # name|destination|extra settings
  while IFS='|' read -r v d x; do
    [ -n "$v" ] || continue
    n="$p-$v"
    if xcodebuild -project "$out/proj/$p/$p.xcodeproj" -scheme "$p" -configuration Debug -destination "$d" -derivedDataPath "$out/dd/$n" $x build > "$out/build-$n.log" 2>&1; then
      echo "built $n"
    else echo "FAILED $n"; tail -n 8 "$out/build-$n.log"; fi
  done <<LIST
v1-onone-unsigned-sim|$sim|$ONONE CODE_SIGNING_ALLOWED=NO
v2-onone-adhoc-sim|$sim|$ONONE $SIGN
v4-onone-adhoc-concrete|$conc|$ONONE $SIGN
v5-onone-previews-sim|$sim|$ONONE CODE_SIGNING_ALLOWED=NO ENABLE_PREVIEWS=YES
v6-onlyonone-sim|$sim|SWIFT_OPTIMIZATION_LEVEL=-Onone CODE_SIGNING_ALLOWED=NO
v7-onlytestable-sim|$sim|ENABLE_TESTABILITY=YES CODE_SIGNING_ALLOWED=NO
v8-default-sim|$sim|CODE_SIGNING_ALLOWED=NO
LIST
done
for app in $(find "$out/dd" -path '*/Build/Products/*' -name '*.app' -not -path '*.app/*' | sort); do
  tag=${app#$out/dd/}; tag=${tag%%/*}-$(basename "$app")
  printf '=====BEGIN manifest %s=====\n' "$tag"
  (cd "$app" && find . | sort | while read -r f; do printf '%s %s %s\n' "$(stat -f '%HT' "$f")" "$(stat -f '%z' "$f")" "$f"; done)
  find "$app" -type f | sort | while read -r f; do file "$f" | grep -q Mach-O && { echo "[$f]"; otool -l "$f" | grep -E 'LC_ID_DYLIB|LC_LOAD_DYLIB|LC_RPATH|platform|name |path ' ; }; done
  printf '=====END manifest %s=====\n' "$tag"
done
for app in $(find "$out/dd" -path '*/Build/Products/*' -name '*.app' -not -path '*.app/*' | sort); do
  tag=${app#$out/dd/}; tag=${tag%%/*}-$(basename "$app")
  case $tag in *-v1-*|*-v4-*|*-v6-*|*-v7-*|*-v8-*) ;; *) continue;; esac
  find "$app" -name '*.dylib' | grep -q . || continue
  printf '=====BEGIN bundle %s=====\n' "$tag"; tar -C "$(dirname "$app")" -czf - "$(basename "$app")" | base64 | fold -w 200; printf '=====END bundle %s=====\n' "$tag"
done
for f in "$out"/build-*.log; do grep -il 'debug.dylib\|DEBUG_DYLIB' "$f" >/dev/null && { printf '=====BEGIN log %s=====\n' "$f"; grep -i 'debug.dylib\|DEBUG_DYLIB\|__preview' "$f" | head -20; printf '=====END log=====\n'; }; done
true
