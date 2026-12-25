#!/bin/bash
# 10.INIX-746: Mac oracle for what Apple's ibtool writes for the Main.storyboard that `safari-web-extension-converter` generates (Acorn Browser Connector).
#   gh workflow run xctest-oracle.yml -R DynacomSolutions/iNIX --ref BRANCH -f ref=BRANCH -f script=scripts/safari-ext/oracle746ib.sh -f runner=xcode27
# Why: scripts/ib/macnib.py (the Linux storyboard compiler behind the ibtool stand-in) stops on this document: `unsupported attribute ['restorable'] on <window>`,
# then `unsupported element <wkWebView>`. macnib.py writes only shapes that it compared byte for byte with real ibtool, so this run records the real bytes.
# Input: the TEXT section of the converter record (docs/research/artifacts/inix-746/converter-record.txt, the log of oracle746.sh), so the document is
# exactly Apple's converter output. Set ORACLE746IB_RECORD to read another file. The converter is not run for the variants.
# Flags: Swift Build's macOS storyboard steps (scripts/swiftbuild/standins/ibtool.py, IBCompiler and IBStoryboardLinker specs) and the earlier macOS records
# (the ib-oracle.yml of 4.INIX-618, still in git history: `ibtool --errors --warnings --output-format human-readable-text --compile OUT.storyboardc DOC
# --module M --minimum-deployment-target T`, then `--link`). The XCODE section at the end builds the converter project with xcodebuild and prints the
# command lines that Xcode itself ran for CompileStoryboard and LinkStoryboards, so the flags above can be checked against Xcode's own.
# Prints, between `=== INIX-746IB ...` markers: ENV, the input and its sha256, then for each variant the ibtool command lines, stdout and stderr, exit codes,
# and every file of the compiled and the linked .storyboardc (size, sha256, `plutil -p` for plists, the scripts/ib/nibarchive.py dump for nibs when python3
# exists, and the bytes as base64 between `=====BEGIN-B64 746ib/<variant>/<stage>/<file>=====` lines that scripts/ib/extract_oracle.py unpacks).
# Variants: BASE (as Apple wrote it), BASE_PLAIN (the same document with the plain flags of the 618 records), NOREST (no restorable="NO" on <window>),
# NOWEB (no <wkWebView> subtree), NOWEB_NOOUTLET (also no `webView` outlet, which would point at nothing), NOREST_NOWEB_NOOUTLET (both parts removed).
# Markers: ENV, INPUT, VARIANT <name>, COMPILE <name>, LINK <name>, FILE <name> <stage> <file>, XCODE, END.
# ORACLE746IB_PREPARE_ONLY=1 stops after the input and the variant documents are written (no Mac tool runs; scripts/safari-ext/selftest_oracle746ib.py uses it).
# ORACLE746IB_XCODE=0 leaves out the XCODE section (it runs the converter and a full unsigned Debug build, a few minutes).
set -u
R=$(cd "$(dirname "$0")/../.." && pwd); W=${RUNNER_TEMP:-${TMPDIR:?set RUNNER_TEMP or TMPDIR}}/oracle746ib; rm -rf "$W"; mkdir -p "$W"
REC=${ORACLE746IB_RECORD:-$R/docs/research/artifacts/inix-746/converter-record.txt}
APP="Acorn Browser Connector"; MODULE=Acorn_Browser_Connector; DT=26.5
SECTION="=== INIX-746 TEXT $APP/$APP/Base.lproj/Main.storyboard"
m() { echo; echo "=== INIX-746IB $*"; }
sha() { if command -v shasum > /dev/null 2>&1; then shasum -a 256 "$1" | cut -d' ' -f1; else sha256sum "$1" | cut -d' ' -f1; fi; }
b64() { if base64 -b 76 < /dev/null > /dev/null 2>&1; then base64 -b 76 < "$1"; else base64 -w 76 < "$1"; fi; }
cmdline() { printf '+'; printf ' %q' "$@"; echo; }

# the record section is the file plus the one blank line that the next `m` echo wrote: drop the last line
extract() {  # extract RECORD OUT
  awk -v m="$SECTION" '$0 == m { f = 1; next } /^=== INIX-746 / { f = 0 } f { if (have) print prev; prev = $0; have = 1 }' "$1" > "$2"
}

# one document per variant, each as <name>/Base.lproj/Main.storyboard
IN=$W/in; mkdir -p "$IN/BASE/Base.lproj"
[ -f "$REC" ] || { m ENV; echo "no record at $REC"; m END; exit 1; }
extract "$REC" "$IN/BASE/Base.lproj/Main.storyboard"
mk() {  # mk NAME BASE_NAME: the variant's folder, then the caller edits the file
  mkdir -p "$IN/$1/Base.lproj"; cp "$IN/$2/Base.lproj/Main.storyboard" "$IN/$1/Base.lproj/Main.storyboard"
}
drop_restorable() { sed 's/ restorable="NO"//' "$1" > "$1.new" && mv "$1.new" "$1"; }
drop_webview() { awk '/^ *<wkWebView /{ s = 1 } s == 0 { print } /^ *<\/wkWebView>/{ s = 0 }' "$1" > "$1.new" && mv "$1.new" "$1"; }
drop_outlet() { perl -0pe 's/\n[ \t]*<connections>\n[ \t]*<outlet property="webView"[^\n]*\n[ \t]*<\/connections>//' "$1" > "$1.new" && mv "$1.new" "$1"; }
mk BASE_PLAIN BASE
mk NOREST BASE; drop_restorable "$IN/NOREST/Base.lproj/Main.storyboard"
mk NOWEB BASE; drop_webview "$IN/NOWEB/Base.lproj/Main.storyboard"
mk NOWEB_NOOUTLET NOWEB; drop_outlet "$IN/NOWEB_NOOUTLET/Base.lproj/Main.storyboard"
mk NOREST_NOWEB_NOOUTLET NOWEB_NOOUTLET; drop_restorable "$IN/NOREST_NOWEB_NOOUTLET/Base.lproj/Main.storyboard"
VARIANTS="BASE BASE_PLAIN NOREST NOWEB NOWEB_NOOUTLET NOREST_NOWEB_NOOUTLET"

[ "${ORACLE746IB_PREPARE_ONLY:-0}" = 1 ] || {
m ENV; sw_vers; xcodebuild -version; xcrun --show-sdk-version
echo "xcrun --find ibtool: $(xcrun --find ibtool)"; echo "ibtool --version:"; ibtool --version 2>&1
echo "python3: $(command -v python3 || echo none)"; echo "MACOSX_DEPLOYMENT_TARGET $DT, module $MODULE"
}

m INPUT; echo "record $(basename "$REC") sha256 $(sha "$REC")"
for v in $VARIANTS; do
  f=$IN/$v/Base.lproj/Main.storyboard
  echo "$v $(wc -c < "$f" | tr -d ' ') bytes $(wc -l < "$f" | tr -d ' ') lines sha256 $(sha "$f")"
done
# every variant must differ from its source, or the edit did nothing
for p in "NOREST BASE" "NOWEB BASE" "NOWEB_NOOUTLET NOWEB" "NOREST_NOWEB_NOOUTLET NOWEB_NOOUTLET"; do
  set -- $p
  if cmp -s "$IN/$1/Base.lproj/Main.storyboard" "$IN/$2/Base.lproj/Main.storyboard"; then echo "ERROR variant $1 equals $2: the edit changed nothing"; m END; exit 1; fi
done
echo "--- diff BASE NOREST"; diff "$IN/BASE/Base.lproj/Main.storyboard" "$IN/NOREST/Base.lproj/Main.storyboard"
echo "--- diff BASE NOWEB"; diff "$IN/BASE/Base.lproj/Main.storyboard" "$IN/NOWEB/Base.lproj/Main.storyboard"
echo "--- diff NOWEB NOWEB_NOOUTLET"; diff "$IN/NOWEB/Base.lproj/Main.storyboard" "$IN/NOWEB_NOOUTLET/Base.lproj/Main.storyboard"
echo "--- xmllint"; for v in $VARIANTS; do xmllint --noout "$IN/$v/Base.lproj/Main.storyboard" && echo "$v well formed"; done
[ "${ORACLE746IB_PREPARE_ONLY:-0}" = 1 ] && { echo "prepared in $IN"; exit 0; }

# dump FILEROOT LABEL: every file of a .storyboardc in the format of the 618 records, preceded by size, sha256 and a decoder dump
dump() {
  local root=$1 label=$2 f rel
  [ -d "$root" ] || { echo "no folder $root for $label"; return; }
  (cd "$root" && find . -type f | sort) | while IFS= read -r f; do
    rel=${f#./}
    m "FILE $label $rel"
    echo "size $(wc -c < "$root/$rel" | tr -d ' ') sha256 $(sha "$root/$rel")"
    case "$rel" in
      *.plist) echo "- plutil -p"; plutil -p "$root/$rel" 2>&1 ;;
      *.nib) if command -v python3 > /dev/null 2>&1; then echo "- nibarchive.py"; python3 -I "$R/scripts/ib/nibarchive.py" "$root/$rel" 2>&1 | head -n 600; fi ;;
    esac
    printf '=====BEGIN-B64 746ib/%s/%s=====\n' "$label" "$rel"; b64 "$root/$rel"; printf '=====END-B64 746ib/%s/%s=====\n' "$label" "$rel"
  done
}
tree_of() { (cd "$1" && find . | sort) 2>&1; }

# the Xcode form of the two steps (CompileStoryboard, LinkStoryboards) for a macOS target: --compilation-directory, a partial Info.plist, --target-device mac
xcode_form() {  # xcode_form NAME
  local v=$1 d=$W/out/$1 src=$IN/$1/Base.lproj/Main.storyboard rc
  mkdir -p "$d/compiled" "$d/linked"
  m "COMPILE $v"
  set -- ibtool --errors --warnings --notices --module "$MODULE" --auto-activate-custom-fonts --target-device mac --minimum-deployment-target "$DT" \
    --output-partial-info-plist "$d/SBPartialInfo.plist" --output-format human-readable-text --compilation-directory "$d/compiled" "$src"
  cmdline "$@"; "$@" 2>&1 | sed "s|$W|W|g"; rc=${PIPESTATUS[0]}; echo "exit $rc"
  echo "- compiled tree"; tree_of "$d/compiled" | sed "s|$W|W|g"
  local c; c=$(find "$d/compiled" -name '*.storyboardc' -print -quit)
  [ -n "$c" ] || { echo "no .storyboardc written for $v"; return; }
  echo "- SBPartialInfo.plist"; [ -f "$d/SBPartialInfo.plist" ] && plutil -p "$d/SBPartialInfo.plist" || echo "none"
  dump "$c" "$v/compiled"
  m "LINK $v"
  set -- ibtool --errors --warnings --notices --module "$MODULE" --target-device mac --minimum-deployment-target "$DT" \
    --output-format human-readable-text --link "$d/linked" "$c"
  cmdline "$@"; "$@" 2>&1 | sed "s|$W|W|g"; rc=${PIPESTATUS[0]}; echo "exit $rc"
  echo "- linked tree"; tree_of "$d/linked" | sed "s|$W|W|g"
  local l; l=$(find "$d/linked" -name '*.storyboardc' -print -quit)
  [ -n "$l" ] && dump "$l" "$v/linked"
}
# the flags of the 618 records: --compile OUT.storyboardc DOC --module M --minimum-deployment-target T, then --link DIR compiled/*
plain_form() {  # plain_form NAME
  local v=$1 d=$W/out/$1 src=$IN/$1/Base.lproj/Main.storyboard rc
  mkdir -p "$d/compiled" "$d/linked"
  m "COMPILE $v"
  set -- ibtool --errors --warnings --output-format human-readable-text --compile "$d/compiled/Main.storyboardc" "$src" --module "$MODULE" --minimum-deployment-target "$DT"
  cmdline "$@"; "$@" 2>&1 | sed "s|$W|W|g"; rc=${PIPESTATUS[0]}; echo "exit $rc"
  [ -d "$d/compiled/Main.storyboardc" ] || { echo "no .storyboardc written for $v"; return; }
  dump "$d/compiled/Main.storyboardc" "$v/compiled"
  m "LINK $v"
  set -- ibtool --errors --warnings --output-format human-readable-text --link "$d/linked" "$d/compiled/Main.storyboardc" --minimum-deployment-target "$DT"
  cmdline "$@"; "$@" 2>&1 | sed "s|$W|W|g"; rc=${PIPESTATUS[0]}; echo "exit $rc"
  echo "- linked tree"; tree_of "$d/linked" | sed "s|$W|W|g"
  local l; l=$(find "$d/linked" -name '*.storyboardc' -print -quit)
  [ -n "$l" ] && dump "$l" "$v/linked"
}

for v in $VARIANTS; do
  m "VARIANT $v"
  if [ "$v" = BASE_PLAIN ]; then plain_form "$v"; else xcode_form "$v"; fi
done
echo; echo "--- compiled files equal between BASE (Xcode form) and BASE_PLAIN (plain form)?"
for f in $(cd "$W/out/BASE/compiled" 2>/dev/null && find . -name '*.nib' -o -name 'Info.plist' | sort); do
  a=$(find "$W/out/BASE/compiled" -path "*/${f#./}" -print -quit); b=$W/out/BASE_PLAIN/compiled/Main.storyboardc/${f#./}
  [ -f "$a" ] && [ -f "$b" ] && { cmp -s "$a" "$b" && echo "same ${f#./}" || echo "DIFFERENT ${f#./}"; } || echo "missing ${f#./}"
done

# the real thing: the converter project built by xcodebuild; Xcode's own command lines, and the storyboardc that it put into the app
if [ "${ORACLE746IB_XCODE:-1}" = 1 ]; then
  m XCODE
  SRC=$R/examples/safari-web-extension/web; O=$W/xc; mkdir -p "$O"
  xcrun safari-web-extension-converter "$SRC" --project-location "$O" --app-name "$APP" --bundle-identifier dev.acorn.Acorn-Browser-Connector \
    --macos-only --swift --no-open --no-prompt --copy-resources --force > "$W/xc-convert.log" 2>&1; echo "converter exit $?"
  echo "converter storyboard sha256 $(sha "$O/$APP/$APP/Base.lproj/Main.storyboard") (record input $(sha "$IN/BASE/Base.lproj/Main.storyboard"))"
  P=$(find "$O" -maxdepth 2 -name '*.xcodeproj' -print -quit)
  xcodebuild -project "$P" -scheme "$APP" -configuration Debug -destination 'platform=macOS' -derivedDataPath "$W/dd" \
    CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO build > "$W/build.log" 2>&1; echo "xcodebuild exit $?"
  echo "--- Xcode's CompileStoryboard and LinkStoryboards steps"
  awk '/^(CompileStoryboard|LinkStoryboards) /{ p = 1 } p { print } /^$/ { p = 0 }' "$W/build.log" | sed "s|$W|W|g"
  A=$W/dd/Build/Products/Debug/$APP.app
  S=$(find "$A" -name 'Main.storyboardc' -print -quit)
  echo "--- app storyboardc: ${S#"$W"/}"
  [ -n "$S" ] && dump "$S" XCODE/app
fi
m END
