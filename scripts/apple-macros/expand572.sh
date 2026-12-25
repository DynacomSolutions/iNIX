#!/bin/bash
# 3.INIX-572 Linux side of oracle572.sh and oracle556.sh: expand examples/previews-kit with the same swiftc commands, through a macro bundle
# (scripts/macro-plugin-load/make_macro_bundle.py on top of make_swift_sdk.py --xcode-sdks, so tvOS, visionOS and watchOS have a plugin server)
# and a developer dir made from it (scripts/swiftbuild/make_developer_dir.py --xcode-sdks), then compare each file with Apple's text
# (examples/previews-kit/expected/xcode26, xcode27). Only our own fixture is compiled (-typecheck, nothing runs).
#   expand572.sh BUNDLE DEV OUT
# The Xcode form is picked by the "env" entry of BUNDLE/macro-dispatch.json (as in expand556.sh); the file is put back at the end.
# Prints one line per file and Xcode version (equal/differ, or "not run" for an expected file this script has no command for) and exits 1
# if any file differs.
set -u
mkdir -p "$3"; B=$(cd "$1" && pwd) DEV=$(cd "$2" && pwd) out=$(cd "$3" && pwd)
R=$(cd "$(dirname "$0")/../.." && pwd); fx=$R/examples/previews-kit
H=${HOSTBIN:-${INIX_DOWNLOADS:-${INIX_DATA:-$HOME/.inix}/downloads}/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin}
cfg=$B/macro-dispatch.json; cp "$cfg" "$out/macro-dispatch.json.orig"; trap 'cp "$out/macro-dispatch.json.orig" "$cfg"' EXIT
form() { python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1])); c.pop("env",None)
if sys.argv[2]!="27": c["env"]={"INIX_PREVIEWS_MACROS_XCODE":sys.argv[2]}
json.dump(c,open(sys.argv[1],"w"),indent=1)' "$cfg" "$1"; }
tc() { # name platform target file; $x is the Xcode form
  local S; S=$(echo "$DEV/Platforms/$2.platform/Developer/SDKs/$2"[0-9]*.[0-9]*.sdk); mkdir -p "$out/$x"
  (cd "$R" && "$H/swiftc" -typecheck -target "$3" -sdk "$S" -resource-dir "$B/resources/swift" -module-name PreviewsKit \
    -Xfrontend -dump-macro-expansions "examples/previews-kit/$4" > "$out/$x/$1.txt" 2>&1; echo "rc=$?" >> "$out/$x/$1.txt")
}
for x in xcode26 xcode27; do
form "${x#xcode}"
while read -r name plat target file; do tc "$name" "$plat" "$target" "$file"; done <<'L'
uikit-iossim iPhoneSimulator arm64-apple-ios17.0-simulator UIKitPreviews.swift
uikit-iossim-26 iPhoneSimulator arm64-apple-ios26.0-simulator UIKitPreviews.swift
uikit-tvossim AppleTVSimulator arm64-apple-tvos17.0-simulator UIKitPreviews.swift
uikit-xrossim XRSimulator arm64-apple-xros1.0-simulator UIKitPreviews.swift
uikit-misplaced iPhoneSimulator arm64-apple-ios17.0-simulator UIKitMisplaced.swift
appkit-macos MacOSX arm64-apple-macos14.0 AppKitPreviews.swift
swiftui-iossim iPhoneSimulator arm64-apple-ios17.0-simulator SwiftUIPreviews.swift
swiftui-tvossim AppleTVSimulator arm64-apple-tvos17.0-simulator SwiftUIPreviews.swift
swiftui-watchossim WatchSimulator arm64-apple-watchos10.0-simulator SwiftUIPreviews.swift
swiftui-xrossim XRSimulator arm64-apple-xros1.0-simulator SwiftUIPreviews.swift
swiftui-macos MacOSX arm64-apple-macos14.0 SwiftUIPreviews.swift
previewable-iossim iPhoneSimulator arm64-apple-ios17.0-simulator SwiftUIPreviewable.swift
arguments-iossim iPhoneSimulator arm64-apple-ios17.0-simulator SwiftUIArguments.swift
arguments-iossim-26 iPhoneSimulator arm64-apple-ios26.0-simulator SwiftUIArguments.swift
arguments-macos-26 MacOSX arm64-apple-macos26.0 SwiftUIArguments.swift
labelled-iossim iPhoneSimulator arm64-apple-ios17.0-simulator Labelled.swift
labelled-tvossim AppleTVSimulator arm64-apple-tvos17.0-simulator Labelled.swift
labelled-watchossim WatchSimulator arm64-apple-watchos10.0-simulator Labelled.swift
labelled-xrossim XRSimulator arm64-apple-xros1.0-simulator Labelled.swift
labelled-macos MacOSX arm64-apple-macos14.0 Labelled.swift
availability-iossim iPhoneSimulator arm64-apple-ios17.0-simulator Availability.swift
availability-macos MacOSX arm64-apple-macos14.0 Availability.swift
availability-watchossim WatchSimulator arm64-apple-watchos10.0-simulator Availability.swift
availability-more-iossim iPhoneSimulator arm64-apple-ios17.0-simulator AvailabilityMore.swift
availability-more-macos MacOSX arm64-apple-macos14.0 AvailabilityMore.swift
arguments-availability-iossim iPhoneSimulator arm64-apple-ios17.0-simulator ArgumentsAvailability.swift
arguments-availability-iossim-26 iPhoneSimulator arm64-apple-ios26.0-simulator ArgumentsAvailability.swift
L
done
# #Preview(arguments:) (SwiftUIViewGroup_1) is an Xcode 27 SDK macro: Xcode 26 has no such overload and expands nothing, so the arguments
# fixtures have expected text for xcode27 only (docs/research/inix-572-swiftui-preview-macro.md, section 1).
# Trailing blank lines are dropped: the oracle's END marker adds one.
strip() { sed -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$1"; }
# The Xcode 27 SDK that Linux builds against declares SwiftUI's @State as a macro (SwiftUICore); the Xcode 26 SDK has the property wrapper.
# So the @State inside the @Previewable wrapper also expands on Linux, and the Linux frontend dumps those nested expansions (the ones attached
# inside the registry type, `...PreviewRegistryfMu_V...`). Apple's text has none of them, with Xcode 26 and with Xcode 27 alike (Xcode 27's
# swiftc, run 41033052019, does not dump them for the same wrapper). They are left out of the Linux side for both forms: they come from the
# SDK's State macro, not from PreviewsMacros, and the PreviewsMacros expansions themselves are compared in full.
no_nested() { python3 -I -c 'import re,sys
t=open(sys.argv[1]).read(); sep="------------------------------\n"
parts=re.split(r"(?m)^(?=@__swiftmacro_)", t)
drop=lambda p: p.startswith("@__swiftmacro_") and "PreviewRegistryfMu_V" in p.split("\n",1)[0]
rc=re.search(r"(?m)^rc=\d+\n*$", parts[-1])  # the exit status line ends the last part
print("".join(p for p in parts if not drop(p)) + (rc.group(0) if rc and drop(parts[-1]) else ""), end="")' "$1"; }
bad=0
for x in xcode26 xcode27; do
  [ -d "$fx/expected/$x" ] || { echo "$x: no expected text"; bad=1; continue; }
  for f in "$fx/expected/$x"/*.txt; do  # xcodebuild-version (no .txt) records the Xcode build
    n=$(basename "$f")
    if [ ! -f "$out/$x/$n" ]; then echo "$x $n not run"; bad=1
    elif lin=$out/$x/$n.no-nested; no_nested "$out/$x/$n" > "$lin"; diff -q <(strip "$f") <(strip "$lin") > /dev/null; then echo "$x $n equal ($(grep -c '^@__swiftmacro' "$f") expansions)"
    else echo "$x $n differ"; bad=1; fi
  done
done
exit $bad
