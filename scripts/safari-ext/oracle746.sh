#!/bin/bash
# 10.INIX-746: Mac oracle for Apple's `xcrun safari-web-extension-converter`, the tool that scripts/safari-ext/convert.py stands in for on Linux.
#   gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref BRANCH -f ref=BRANCH -f script=scripts/safari-ext/oracle746.sh -f runner=xcode27
# It runs the real converter on examples/safari-web-extension/web with the flags the consumer's apps/browser-extension/scripts/build-safari.sh passes:
#   xcrun safari-web-extension-converter SRC --project-location OUT --app-name "Acorn Browser Connector" \
#     --bundle-identifier dev.acorn.Acorn-Browser-Connector --macos-only --swift --no-open --no-prompt --copy-resources --force
# and prints, between `=== INIX-746 ...` markers: the host and Xcode versions, the converter's --help text, the generated file list, every generated
# text file in full (plists as XML through plutil), the sha256 of every binary file, a second run's `diff -r` (are Apple's pbxproj IDs random?), then
# the consumer's unsigned Debug build, its exit code and errors, the built .app tree, the app and extension Info.plist, `file`, LC_BUILD_VERSION, linked
# libraries and the codesign state of both executables. Save the log as docs/research/artifacts/inix-746/converter-record.txt:
# scripts/safari-ext/selftest_convert.py then compares convert.py's file list and text files with it.
# Markers: ENV, HELP, CONVERT, FILES, `TEXT <relative path>`, BINARY, DIFF2, BUILD, BUILD STEPS, PRODUCTS, APP INFO, APPEX INFO, MACHO, END.
set -u
R=$(cd "$(dirname "$0")/../.." && pwd); W=${RUNNER_TEMP:-${TMPDIR:?set RUNNER_TEMP or TMPDIR}}/oracle746; rm -rf "$W"; mkdir -p "$W"
SRC=$R/examples/safari-web-extension/web
APP="Acorn Browser Connector"; BID=dev.acorn.Acorn-Browser-Connector
m() { echo; echo "=== INIX-746 $*"; }
conv() {  # conv OUT: the consumer's exact converter call
  xcrun safari-web-extension-converter "$SRC" --project-location "$1" --app-name "$APP" --bundle-identifier "$BID" \
    --macos-only --swift --no-open --no-prompt --copy-resources --force
}

m ENV; sw_vers; xcodebuild -version; xcrun --show-sdk-version; xcrun --find safari-web-extension-converter
m HELP; xcrun safari-web-extension-converter --help 2>&1

m CONVERT; O1=$W/out1; conv "$O1" 2>&1; rc=$?; echo "exit $rc"
[ $rc -eq 0 ] || { m END; exit 1; }

m FILES; (cd "$O1" && find . -type f | sort)

# every text file in full, each under its own marker; plists as XML; a binary file is listed by hash further down
(cd "$O1" && find . -type f | sort) | while IFS= read -r f; do
  f=${f#./}
  if [ ! -s "$O1/$f" ] || [ "$(file -b --mime-encoding "$O1/$f")" != binary ]; then
    m "TEXT $f"
    case "$f" in
      *.plist|*.entitlements) plutil -convert xml1 -o - "$O1/$f" ;;
      *) cat "$O1/$f" ;;
    esac
  fi
done
m BINARY
(cd "$O1" && find . -type f | sort) | while IFS= read -r f; do
  f=${f#./}
  if [ -s "$O1/$f" ] && [ "$(file -b --mime-encoding "$O1/$f")" = binary ]; then (cd "$O1" && shasum -a 256 "$f"); fi
done

# a second run: does anything change (random pbxproj IDs, dates)?
m DIFF2; O2=$W/out2; conv "$O2" > "$W/conv2.log" 2>&1; echo "second run exit $?"
diff -rq "$O1" "$O2"; echo "diff -rq exit $?"
diff -r "$O1" "$O2" | head -n 150

# the consumer's build
P=$(find "$O1" -maxdepth 2 -name '*.xcodeproj' -print -quit)
m BUILD; echo "project ${P#"$O1"/}"
xcodebuild -project "$P" -scheme "$APP" -configuration Debug -destination 'platform=macOS' -derivedDataPath "$W/dd" \
  CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build > "$W/build.log" 2>&1; rc=$?
grep -E '^\*\* BUILD|error:|warning:' "$W/build.log" | sed "s|$W|W|g" | sort | uniq; echo "exit $rc"
[ $rc -eq 0 ] || tail -n 80 "$W/build.log" | sed "s|$W|W|g"
m "BUILD STEPS"
grep -E '^(CompileSwift|SwiftCompile|SwiftDriver|SwiftEmitModule|Ld|Libtool|CodeSign|ProcessInfoPlistFile|CompileAssetCatalog|CompileStoryboard|LinkStoryboards|CopySwiftLibs|CpResource|CpHeader|Copy|Touch|Validate|ValidateEmbeddedBinary|ProcessProductPackaging|ProcessProductPackagingDER|GenerateAssetSymbols|RegisterExecutionPolicyException|CreateBuildDirectory|WriteAuxiliaryFile|SetMode|SetOwnerAndGroup|Mkdir|PBXCp|GenerateDSYMFile|ExtractAppIntentsMetadata|AppIntentsSSUTraining|ConvertAppIntentsStringsFile) ' "$W/build.log" | sed "s|$W|W|g" | sort | uniq

D=$W/dd/Build/Products/Debug; A=$D/$APP.app; X="$A/Contents/PlugIns/$APP Extension.appex"
m PRODUCTS; (cd "$D" && find . -not -path '*/_CodeSignature/*' | sort)
m "APP INFO"; plutil -convert xml1 -o - "$A/Contents/Info.plist"
m "APPEX INFO"; plutil -convert xml1 -o - "$X/Contents/Info.plist"
m MACHO
for b in "$A/Contents/MacOS/$APP" "$X/Contents/MacOS/$APP Extension"; do
  echo "--- ${b#"$D"/}"; file "$b"
  echo "- LC_BUILD_VERSION"; otool -l "$b" | grep -A4 LC_BUILD_VERSION
  echo "- otool -L"; otool -L "$b" | tail -n +2
done
for b in "$A" "$X"; do echo "--- codesign -dv ${b#"$D"/}"; codesign -dv "$b" 2>&1; done
m END
