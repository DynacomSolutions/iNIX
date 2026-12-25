#!/bin/bash
# 3.INIX-655 Mac oracle (xcodebuild-oracle workflow, suite strip655, Xcode 26 and Xcode 27 jobs): what PbxCp's strip does to the embedded
# Core.framework of the fixture App (examples/xcodeproj-fixtures) at the default PBXCP_STRIP_UNSIGNED_BINARIES, Debug and Release, simulator and
# device, arm64, unsigned (CODE_SIGNING_ALLOWED=NO, as oracle639.sh). Per cell: the build's exit status, Xcode's copy task line, Core before the
# copy (BUILT_PRODUCTS_DIR) and after it (App.app/Frameworks), base64, and Xcode's strip run by hand on that input with the flags of the task line,
# plus a few other strip forms on the App executable (more input/output pairs for scripts/swiftbuild/standins/strip.py). Nothing runs.
#   oracle655.sh OUT
set -u
out=$1; mkdir -p "$out"; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
S=$(xcrun --find strip); { echo "$S"; ls -l "$S"; strings -a "$S" | grep -iE 'cctools|PROJECT:' | head -5; } > "$out/strip-tool.txt" 2>&1
cp -R examples/xcodeproj-fixtures "$w/f"; chmod +x "$w/f"/Scripts/*.sh
b64() { base64 -i "$1" | fold -w 76; }
for sdk in iphonesimulator iphoneos; do
  for cfg in Debug Release; do
    c="$sdk-$cfg"; d="$w/f"
    xcodebuild -project "$d/App.xcodeproj" -target App -sdk $sdk -configuration $cfg -arch arm64 \
      CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY= SYMROOT="$d/build" OBJROOT="$d/obj" build > "$w/$c.log" 2>&1
    echo "rc=$?" > "$out/$c-rc.txt"
    bp="$d/build/$cfg-$sdk"; app="$bp/App.app"
    grep -E 'warning:|error:' "$w/$c.log" | sort -u | head -40 > "$out/$c-diagnostics.txt"
    grep -E -A6 '^(PBXCopy|Copy) .*Frameworks/Core\.framework' "$w/$c.log" | cut -c1-3000 > "$out/$c-copy-task.txt" || true
    in="$bp/Core.framework/Core"; o="$app/Frameworks/Core.framework/Core"
    [ -f "$in" ] && b64 "$in" > "$out/$c-core-in.b64"
    [ -f "$o" ] && b64 "$o" > "$out/$c-core-out.b64"
    { codesign -dvvv "$in"; echo ---; codesign -dvvv "$o"; } > "$out/$c-codesign.txt" 2>&1
    # Xcode's strip by hand, PbxCp's flags (-D for -strip-deterministic, then -S -no_atom_info), on the copy's input
    if [ -f "$in" ]; then "$S" -D -S -no_atom_info "$in" -o "$w/hand" > "$out/$c-hand.txt" 2>&1; echo "rc=$?" >> "$out/$c-hand.txt"
      cmp "$w/hand" "$o" >> "$out/$c-hand.txt" 2>&1 && echo "hand == copy" >> "$out/$c-hand.txt"; fi
    # other pairs: the App executable (built, not stripped) under the same flags and two other forms
    ae="$app/App"
    if [ -f "$ae" ]; then b64 "$ae" > "$out/$c-app-in.b64"
      k=0; for fl in "-D -S -no_atom_info" "-S" "-D -S"; do k=$((k+1)); cp "$ae" "$w/a"; "$S" $fl "$w/a" -o "$w/a.out" > "$out/$c-app-$k.txt" 2>&1
        echo "flags=$fl rc=$?" >> "$out/$c-app-$k.txt"; [ -f "$w/a.out" ] && b64 "$w/a.out" > "$out/$c-app-$k.b64"; rm -f "$w/a.out"; done; fi
  done
done
rm -rf "$w"
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
