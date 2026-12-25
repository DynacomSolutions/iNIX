#!/bin/bash
# 10.INIX-754: Mac oracle for a consumer's XcodeGen iOS app build, on the fixture examples/xcodegen-protobuf (the same shape: an XcodeGen
# spec, a local package with SwiftProtobuf 1.28.2 and its build plugin, a committed Package.resolved). Records XcodeGen's generated project
# (for a byte comparison with Linux), `xcodebuild -list` exactly as printed, and the build with a consumer's flags (tools/ci/ios-build.sh).
# XcodeGen 2.46.0 at a consumer's pin (owner approval 10.INIX-829). Only Apple's command-line tools and XcodeGen run; nothing is disassembled.
set +e
cd "$(dirname "$0")/../.." || exit 1
W=$(mktemp -d)
step() { local n=$1; shift; perl -e 'alarm shift; exec @ARGV' 1200 "$@" >"$W/o" 2>"$W/e"; local rc=$?
  echo "--- $n"; cat "$W/o"; echo "--- $n stderr"; tail -30 "$W/e"; echo "--- $n exit $rc"; }
echo "=== INIX-754 HOST"; sw_vers; xcodebuild -version | head -2; which protoc; protoc --version 2>&1
F=$W/fx; cp -R examples/xcodegen-protobuf "$F"
curl -fsSL -o "$W/xcodegen.zip" https://github.com/yonaskolb/XcodeGen/releases/download/2.46.0/xcodegen.zip
echo "xcodegen sha256 $(shasum -a 256 "$W/xcodegen.zip" | cut -d' ' -f1)"
(cd "$W" && unzip -q xcodegen.zip); XG=$(find "$W/xcodegen" -type f -name xcodegen | head -1)
step xcodegen-version "$XG" --version
step xcodegen-generate "$XG" generate --spec "$F/generated/xcodegen.yml" --project "$F/generated"
echo "=== INIX-754 PROJECT"
(cd "$F/generated" && find PingApp.xcodeproj -type f | sort | while read f; do echo "FILE $f $(shasum -a 256 "$f" | cut -d' ' -f1)"; done)
echo "--- pbxproj"; cat "$F/generated/PingApp.xcodeproj/project.pbxproj"
echo "--- scheme"; cat "$F/generated/PingApp.xcodeproj/xcshareddata/xcschemes/PingApp.xcscheme"
echo "--- Info.plist"; cat "$F/generated/Info.plist"
R="$F/generated/PingApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm"; mkdir -p "$R"; cp "$F/Package.resolved" "$R/Package.resolved"
echo "=== INIX-754 LIST"
# SwiftProtobuf's plugin needs protoc; consumer app passes its pinned 36.2 as PROTOC_PATH (tools/ci/ios-build-linux.sh). Fetching on the Mac runner is allowed.
curl -fsSL -o "$W/protoc.zip" https://github.com/protocolbuffers/protobuf/releases/download/v36.2/protoc-36.2-osx-aarch_64.zip && (mkdir -p "$W/protoc" && cd "$W/protoc" && unzip -q ../protoc.zip)
echo "protoc zip sha256 $(shasum -a 256 "$W/protoc.zip" | cut -d' ' -f1)"; export PROTOC_PATH="$W/protoc/bin/protoc"; "$PROTOC_PATH" --version
step list xcodebuild -project "$F/generated/PingApp.xcodeproj" -list
echo "--- list raw (cat -v -e -t)"; cat -vet "$W/o" | head -60
echo "=== INIX-754 BUILD"
step build xcodebuild -project "$F/generated/PingApp.xcodeproj" -scheme PingApp -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath "$W/dd" -skipPackagePluginValidation -skipMacroValidation -onlyUsePackageVersionsFromResolvedFile CODE_SIGNING_ALLOWED=NO build
A=$(find "$W/dd" -type d -name PingApp.app | head -1); echo "app $A"
[ -n "$A" ] && (cd "$A" && find . -type f | sort | while read f; do echo "APPFILE $f $(stat -f %z "$f")"; done)
plutil -convert xml1 -o - "$A/Info.plist"
# the resource bundle's Info.plist too (10.INIX-754: 681 B on the Mac, 628 B on Linux; key by key, as the app's)
echo "--- bundle Info.plist"; plutil -convert xml1 -o - "$A/SwiftProtobuf_SwiftProtobuf.bundle/Info.plist"
# Xcode's own PIF of the packages (the resource bundle gets UIDeviceFamily [1, 2] on the Mac; SwiftPM's PIF on Linux sets the package
# projects' TARGETED_DEVICE_FAMILY to ''): every TARGETED_DEVICE_FAMILY and SUPPORTED_PLATFORMS value, per PIF file, with its context
echo "--- PIF device family"
find "$W/dd" -type d -name PIFCache | while read d; do echo "PIFCACHE $d"; find "$d" -type f | sort | sed 's/^/PIFFILE /'; done
find "$W/dd" -path '*PIFCache/*' -type f | sort | while read f; do
  /usr/bin/python3 - "$f" <<'PY'
import json, sys
f = sys.argv[1]; d = json.load(open(f))
def walk(o, ctx):
    if isinstance(o, dict):
        ctx = o.get("name") or o.get("projectName") or ctx
        for k, v in o.items():
            if k.startswith(("TARGETED_DEVICE_FAMILY", "SUPPORTED_PLATFORMS")) and not isinstance(v, (dict, list)) or k.startswith("TARGETED_DEVICE_FAMILY"):
                print("PIFSET", f.split("PIFCache/")[-1], ctx, k, json.dumps(v))
            walk(v, ctx)
    elif isinstance(o, list):
        for v in o: walk(v, ctx)
walk(d, "")
PY
done
echo "=== INIX-754 END"
