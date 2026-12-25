#!/bin/bash
# 10.INIX-526: Xcode as the oracle for the Mac Catalyst lab. Builds examples/ios-ipados-lab (project from make_xcodeproj.py) for Mac Catalyst, arm64 only (10.INIX-939), in two device-family variants,
# and prints the layout, plists, load commands, assets, signature and the app itself (tar, gzip, base64) between markers. Runs via xctest-oracle.yml (script input) on Xcode 26 and 27.
# Always exits 0 so every step reports.
set +e
cd "$(dirname "$0")/../.." || exit 1
R="$PWD"; W="${RUNNER_TEMP:-/tmp}/inix526"; rm -rf "$W"; mkdir -p "$W"
echo "=== INIX-526 HOST"; sw_vers; uname -m; xcodebuild -version
XV=$(xcodebuild -version | sed -n 's/^Xcode \([0-9]*\).*/\1/p'); DEP0="${XV}.0"; echo "xcode major $XV, deployment target $DEP0"
# variants: family and deployment target. The VMs run macOS 26.5, so an app built for 27.0 cannot be launched there: the 26.0 variants are the ones to run.
# 10.INIX-544: the VM images carry no Metal Toolchain component; it is a public download, no Apple login (xcodebuild -downloadComponent MetalToolchain, as scripts/metal-wine/oracle525.sh)
if ! xcrun metal --version >/dev/null 2>&1; then echo "--- downloading the Metal Toolchain"; xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -15; fi
if xcrun metal --version >/dev/null 2>&1; then METAL=""; xcrun metal --version | head -2; xcrun --find metal; else METAL="--no-metal"; echo "no Metal Toolchain: the project leaves Lab.metal out"; fi
for VAR in 1,2:$DEP0 1,2,6:$DEP0 1,2:26.0; do
  FAM="${VAR%%:*}"; DEP="${VAR##*:}"
  T="$W/f${FAM//,/}d${DEP//./}"; [ -d "$T" ] && continue; mkdir -p "$T"
  echo "=== INIX-526 BUILD family $FAM deployment $DEP"
  python3 -I scripts/catalyst-lab/make_xcodeproj.py --repo "$R" --out "$T/p" --deploy "$DEP" --family "$FAM" $METAL || continue
  ( cd "$T/p" && xcodebuild -project Lab.xcodeproj -scheme IOSLab -configuration Release -destination 'generic/platform=macOS,variant=Mac Catalyst' ARCHS="arm64" ONLY_ACTIVE_ARCH=NO \
      CODE_SIGN_IDENTITY=- CODE_SIGNING_ALLOWED=YES SYMROOT="$T/b" OBJROOT="$T/o" build > "$T/build.log" 2>&1; echo "xcodebuild exit $?" )
  grep -E "actool|ibtool|/metal |metallib|CompileAssetCatalog|CompileXIB|CompileStringCatalog|ProcessInfoPlistFile|CodeSign|Ld /|error:" "$T/build.log" | cut -c1-1800 | head -60
  APP=$(find "$T/b" -name IOSLab.app -maxdepth 3 | head -1); echo "app: $APP"
  [ -d "$APP" ] || { tail -40 "$T/build.log"; continue; }
  echo "--- tree"; (cd "$APP" && find . | sort)
  echo "--- Info.plist"; plutil -p "$APP/Contents/Info.plist"
  EXE="$APP/Contents/MacOS/IOSLab"
  echo "--- lipo"; lipo -archs "$EXE"; file "$EXE"
  for A in arm64; do echo "--- otool $A"; otool -arch $A -l "$EXE" | grep -A5 -E "LC_BUILD_VERSION|LC_VERSION_MIN|LC_RPATH|LC_ID"; otool -arch $A -hv "$EXE" | tail -2; done
  echo "--- otool -L"; otool -L "$EXE" | head -40
  echo "--- codesign"; codesign -dvvv --entitlements - "$APP" 2>&1 | head -40; codesign --verify --strict --deep -vvv "$APP" 2>&1
  echo "--- Assets.car"; ls -la "$APP/Contents/Resources"; assetutil -I "$APP/Contents/Resources/Assets.car" 2>&1 | head -60
  echo "--- PkgInfo"; cat "$APP/Contents/PkgInfo" 2>&1; echo
  echo "--- CodeResources"; plutil -p "$APP/Contents/_CodeSignature/CodeResources" 2>&1 | head -80
  echo "--- run (direct exec, 6 s)"; ( "$EXE" > "$T/run.out" 2>&1 & P=$!; sleep 6; if kill -0 $P 2>/dev/null; then echo "alive after 6 s (pid $P)"; kill $P; else wait $P; echo "exited early: $?"; fi ); head -20 "$T/run.out"
  echo "=====BEGIN-APP f${FAM//,/}d${DEP//./}====="; tar -C "$(dirname "$APP")" -czf - IOSLab.app | base64 -b 100; echo "=====END-APP f${FAM//,/}d${DEP//./}====="
done
echo "=== INIX-526 END"
