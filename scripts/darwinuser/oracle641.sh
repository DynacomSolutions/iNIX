#!/bin/bash
# 4.INIX-641: the Mac oracle for intentbuilderc, appintentsmetadataprocessor and codesign on our own fixtures (Xcode 27 pool, workflow
# apple-tools-oracle.yml, mode intents641). Every step may fail: its exit code and log are the evidence.
#   scripts/darwinuser/oracle641.sh OUT
# OUT must be the same absolute path on the Mac and under dxrun (scripts/darwinuser/intents641.py replays the same command lines there),
# because intentbuilderc names its input in its messages and appintentsmetadataprocessor reads the paths in its file lists.
# Writes OUT/cmds.txt (one line per step: name, exit code, argv), the outputs and logs under OUT, and prints OUT as a tarball.
set -u
OUT=$1; rm -rf "$OUT"; mkdir -p "$OUT"
REPO=$(cd "$(dirname "$0")/../.." && pwd); FX=$REPO/scripts/darwinuser/fixtures
X=$(xcode-select -p); TC=$X/Toolchains/XcodeDefault.xctoolchain; SDK=$(xcrun --sdk macosx --show-sdk-path)
{ sw_vers; xcodebuild -version; echo "xcode-select $X"; echo "sdk $SDK"; } > "$OUT/versions.txt" 2>&1
cat "$OUT/versions.txt"

step() {  # step NAME ARGV...: run, keep stdout and stderr in OUT/NAME.log, record the exit code and argv in OUT/cmds.txt
    local n=$1; shift
    "$@" > "$OUT/$n.log" 2>&1; local rc=$?
    printf '%s\t%s' "$n" "$rc" >> "$OUT/cmds.txt"; printf '\t%s' "$@" >> "$OUT/cmds.txt"; printf '\n' >> "$OUT/cmds.txt"
    echo "$n rc=$rc"
}

# intentbuilderc: generate (Swift and Objective-C) and compile, for a valid fixture and one with validation errors.
# compile runs twice, to see whether the Mac repeats itself.
IB=$X/usr/bin/intentbuilderc
for n in Soup Broken; do
    in=$FX/intents/$n.intentdefinition; o=$OUT/ib/$n; mkdir -p "$o/swift" "$o/objc" "$o/comp" "$o/comp2"
    step "ib-$n-swift" "$IB" generate -input "$in" -output "$o/swift" -language Swift -swiftVersion 5.0 -visibility public -moduleName SoupKit
    step "ib-$n-objc" "$IB" generate -input "$in" -output "$o/objc" -language Objective-C -classPrefix FX
    step "ib-$n-comp" "$IB" compile -input "$in" -output "$o/comp"
    step "ib-$n-comp2" "$IB" compile -input "$in" -output "$o/comp2"
done

# App Intents: the scripts/appintents/fixtures/min app, compiled and linked here with the const values Xcode asks swiftc for, then
# Apple's metadata processor on it, twice.
A=$OUT/ai; mkdir -p "$A/out" "$A/out2"; M=IntentFixture; T=arm64-apple-macos14.0
cp "$REPO/scripts/appintents/fixtures/min/$M.swift" "$A/$M.swift"
printf '%s' '["AppIntent","AppShortcutsProvider","AppEntity","AppEnum","EntityQuery","AppIntentsPackage"]' > "$A/protocols.json"
step ai-swiftc xcrun swiftc -target $T -sdk "$SDK" -module-name $M -parse-as-library -wmo -emit-const-values \
    -const-gather-protocols-list "$A/protocols.json" -c "$A/$M.swift" -o "$A/$M.o"
step ai-link xcrun swiftc -target $T -sdk "$SDK" "$A/$M.o" -o "$A/$M" -Xlinker -no_adhoc_codesign
echo "$A/$M.swiftconstvalues" > "$A/$M.SwiftConstValuesFileList"; echo "$A/$M.swift" > "$A/$M.SwiftFileList"
for o in out out2; do
    step "ai-meta-$o" "$TC/usr/bin/appintentsmetadataprocessor" --toolchain-dir "$TC" --module-name $M --sdk-root "$SDK" \
        --xcode-version "$(xcodebuild -version | sed -n 's/^Build version //p')" --platform-family macOS --deployment-target 14.0 \
        --bundle-identifier org.example.IntentFixture --output "$A/$o" --target-triple $T --binary-file "$A/$M" \
        --source-file-list "$A/$M.SwiftFileList" --swift-const-vals-list "$A/$M.SwiftConstValuesFileList" \
        --compile-time-extraction --deployment-aware-processing --validate-assistant-intents --no-app-shortcuts-localization
done

# codesign: a C program linked without a signature, then signed ad hoc four ways; each output is checked with codesign -v.
C=$OUT/cs; mkdir -p "$C"
printf '#include <stdio.h>\nint main(void) { puts("inix-641"); return 0; }\n' > "$C/hello.c"
step cs-cc xcrun clang -target arm64-apple-macos14.0 -isysroot "$SDK" -O1 "$C/hello.c" -o "$C/unsigned" -Wl,-no_adhoc_codesign
cat > "$C/ent.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>com.apple.security.get-task-allow</key>
	<true/>
</dict>
</plist>
EOF
for v in plain ident runtime ent; do
    cp "$C/unsigned" "$C/$v"
    case $v in
        plain) set -- ;;
        ident) set -- -i org.example.fx641 ;;
        runtime) set -- --options runtime ;;
        ent) set -- --entitlements "$C/ent.plist" ;;
    esac
    step "cs-$v" /usr/bin/codesign -s - --timestamp=none "$@" "$C/$v"
    step "cs-$v-verify" /usr/bin/codesign -v --strict "$C/$v"
    step "cs-$v-show" /usr/bin/codesign -d -vvv "$C/$v"
done

cat "$OUT/cmds.txt" | cut -f1,2
COPYFILE_DISABLE=1 tar --no-xattrs -C "$(dirname "$OUT")" -czf "$OUT.tgz" "$(basename "$OUT")"
printf '=====BEGIN inix641.tgz.b64=====\n'; base64 < "$OUT.tgz" | fold -w 120; printf '=====END inix641.tgz.b64=====\n'
