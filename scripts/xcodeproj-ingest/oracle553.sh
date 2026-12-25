#!/bin/bash
# 3.INIX-553 Mac oracle (xcodebuild-oracle workflow, suite watch553, Xcode 26 and Xcode 27 runners): what Xcode makes of examples/xcodeproj-watch, a
# two-target WatchKit app whose executable is the SDK's WatchKit stub. Builds WatchApp for the watchOS simulator (arm64) and the device (arm64_32),
# each signed ad hoc and unsigned, and captures the bundle tree with a sha256 per file, the stub's slices, LC_BUILD_VERSION and LC_UUID, the SDK stub it
# came from, Swift Build's stub copy command lines and, for the unsigned builds, the stub bytes (gzip, base64). Only the fixture is built (it is ours).
#   oracle553.sh OUT
set -u
out=$1; mkdir -p "$out"; fx=examples/xcodeproj-watch; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
for sdk in watchsimulator watchos; do
  arch=arm64; [ $sdk = watchos ] && arch=arm64_32
  stub="$(xcrun --sdk $sdk --show-sdk-path)/Library/Application Support/WatchKit/WK"
  { shasum -a 256 "$stub"; lipo -detailed_info "$stub"; } > "$out/sdk-$sdk-WK.txt" 2>&1
  for sign in adhoc unsigned; do
    v=$sdk-$sign; args=(CODE_SIGN_IDENTITY=-); [ $sign = unsigned ] && args=(CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY=)
    xcodebuild -project "$fx/Watch.xcodeproj" -target WatchApp -sdk $sdk -configuration Debug -arch $arch "${args[@]}" \
      SYMROOT="$w/$v/build" OBJROOT="$w/$v/obj" build > "$w/$v.log" 2>&1; echo "rc=$?" > "$out/$v-rc.txt"
    grep -E 'warning:|error:' "$w/$v.log" | sort -u > "$out/$v-diagnostics.txt"
    grep -E -A3 '^(CopyAndPreserveArchs|ProcessProductPackaging|CodeSign|ValidateEmbeddedBinary) ' "$w/$v.log" | sed "s#$w#\$W#g; s#$PWD#\$SRC#g" > "$out/$v-commands.txt"
    app=$(ls -d "$w/$v"/build/Debug-$sdk/WatchApp.app 2>/dev/null | head -1)
    [ -n "$app" ] || { tail -n 40 "$w/$v.log" > "$out/$v-log-tail.txt"; continue; }
    (cd "$app" && find . -print | sort | while IFS= read -r f; do
       if [ -L "$f" ]; then echo "L $f -> $(readlink "$f")"; elif [ -d "$f" ]; then echo "D $f"; else echo "F $f $(shasum -a 256 "$f" | cut -c1-64) $(stat -f %z "$f")"; fi
     done) > "$out/$v-files.txt"
    plutil -convert json -o "$out/$v-Info.json" "$app/Info.plist" 2>/dev/null
    plutil -convert json -o "$out/$v-ext-Info.json" "$app/PlugIns/WatchExt.appex/Info.plist" 2>/dev/null
    for b in WatchApp _WatchKitStub/WK; do
      n=$(echo "$b" | tr / _)
      { lipo -detailed_info "$app/$b"; otool -l "$app/$b" | grep -E -A5 'cmd LC_(BUILD_VERSION|UUID)$'; } > "$out/$v-$n-macho.txt" 2>&1
      [ $sign = unsigned ] && gzip -9n < "$app/$b" | base64 > "$out/$v-$n.gz.b64"
    done
    codesign -dvvv "$app" > "$out/$v-codesign.txt" 2>&1
  done
done
# Apple lipo -extract with two and three architectures, straight from the SDK stubs: the slice order and alignment the Linux stand-in must reproduce.
for sdk in watchsimulator watchos; do
  stub="$(xcrun --sdk $sdk --show-sdk-path)/Library/Application Support/WatchKit/WK"
  sets="arm64,x86_64 x86_64,arm64"; [ $sdk = watchos ] && sets="arm64,arm64_32 arm64_32,arm64 arm64,arm64e,arm64_32 arm64_32,arm64e"
  for set in $sets; do
    o="$w/lipo-$sdk-$set"; lipo "$stub" -output "$o" $(echo "$set" | tr , '\n' | sed 's/^/-extract /') > "$out/lipo-$sdk-$set.txt" 2>&1
    { echo "rc=$?"; shasum -a 256 "$o"; lipo -detailed_info "$o"; } >> "$out/lipo-$sdk-$set.txt" 2>&1
  done
done
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
