#!/bin/bash
# 3.INIX-556 Linux side of oracle556.sh: expand examples/previews-kit with the same swiftc commands, through a macro bundle
# (scripts/macro-plugin-load/make_macro_bundle.py) and a developer dir made from it (scripts/swiftbuild/make_developer_dir.py), then compare
# each file with Apple's text (examples/previews-kit/expected/xcode26, xcode27). Only our own fixture is compiled (-typecheck, nothing runs).
#   expand556.sh BUNDLE DEV OUT
#   expand556.sh --compare EXPECTED OUT
# BUNDLE: the macro bundle (its resources/swift is the resource dir); DEV: the developer dir; OUT: where the expansions go (OUT/xcode26, OUT/xcode27).
# The form is picked by the "env" entry of BUNDLE/macro-dispatch.json (make_macro_bundle.py --previews-xcode): the frontend starts the
# plugin server with an empty environment. This script sets that entry per form and puts the file back at the end.
# Superseded by expand572.sh (3.INIX-572), which runs these cases too and every platform; this keeps the 3.INIX-556 cases only.
# Prints one line per file and Xcode version (equal/differ) and exits 1 if any iOS or macOS file differs.
# 10.INIX-885: a differing file also prints the first 40 lines of the diff and the last rc= line of the actual file.
# --compare EXPECTED OUT runs only the compare step: EXPECTED replaces examples/previews-kit/expected, OUT holds the expansions.
# It expands nothing and does not touch macro-dispatch.json. The self-test selftest_expand556.py uses it.
set -u
R=$(cd "$(dirname "$0")/../.." && pwd); fx=$R/examples/previews-kit; exp=$fx/expected
if [ "${1:-}" = --compare ]; then exp=$2 out=$3; else
B=$1 DEV=$2 out=$3; mkdir -p "$out"
H=${HOSTBIN:-${INIX_DOWNLOADS:-${INIX_DATA:-$HOME/.inix}/downloads}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin}
cfg=$B/macro-dispatch.json; cp "$cfg" "$out/macro-dispatch.json.orig"; trap 'cp "$out/macro-dispatch.json.orig" "$cfg"' EXIT
form() { python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1])); c.pop("env",None)
if sys.argv[2]!="27": c["env"]={"INIX_PREVIEWS_MACROS_XCODE":sys.argv[2]}
json.dump(c,open(sys.argv[1],"w"),indent=1)' "$cfg" "$1"; }
tc() { # name platform target file; $x is the Xcode form (KitViewMacro.swift)
  local S; S=$(echo "$DEV/Platforms/$2.platform/Developer/SDKs/$2"[0-9]*.[0-9]*.sdk); mkdir -p "$out/$x"
  (cd "$R" && "$H/swiftc" -typecheck -target "$3" -sdk "$S" -resource-dir "$B/resources/swift" -module-name PreviewsKit \
    -Xfrontend -dump-macro-expansions "examples/previews-kit/$4" > "$out/$x/$1.txt" 2>&1; echo "rc=$?" >> "$out/$x/$1.txt")
}
for x in xcode26 xcode27; do
form "${x#xcode}"
tc uikit-iossim iPhoneSimulator arm64-apple-ios17.0-simulator UIKitPreviews.swift
tc uikit-iossim-26 iPhoneSimulator arm64-apple-ios26.0-simulator UIKitPreviews.swift
tc uikit-tvossim AppleTVSimulator arm64-apple-tvos17.0-simulator UIKitPreviews.swift
tc uikit-misplaced iPhoneSimulator arm64-apple-ios17.0-simulator UIKitMisplaced.swift
tc appkit-macos MacOSX arm64-apple-macos14.0 AppKitPreviews.swift
done
fi
# Trailing blank lines are dropped: the oracle's END marker adds one.
strip() { sed -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$1"; }
bad=0
for x in xcode26 xcode27; do
  [ -d "$exp/$x" ] || { echo "$x: no expected text"; continue; }
  for n in uikit-iossim.txt uikit-iossim-26.txt uikit-tvossim.txt uikit-misplaced.txt appkit-macos.txt; do  # 3.INIX-572: expand572.sh covers the rest
    f=$exp/$x/$n
    if diff -q <(strip "$f") <(strip "$out/$x/$n") > /dev/null; then echo "$x $n equal ($(grep -c '^@__swiftmacro' "$f") expansions)"
    else echo "$x $n differ"; diff <(strip "$f") <(strip "$out/$x/$n") | head -40
      grep '^rc=' "$out/$x/$n" | tail -1 | grep . || echo "rc= line missing"
      case $n in uikit-tvossim.txt) ;; *) bad=1;; esac; fi
  done
done
exit $bad
