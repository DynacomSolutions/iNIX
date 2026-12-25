#!/bin/bash
# 4.INIX-574 Mac oracle (xcodebuild-oracle workflow, suite strings574, Xcode 26 and Xcode 27 runners): what Xcode's builtin-copyStrings writes for
# the .strings files of examples/strings-fixtures (ours: ASCII, UTF-8 with and without a byte-order mark, UTF-16LE and UTF-16BE with one, empty,
# whitespace only, CRLF, a de variant). One cell per STRINGS_FILE_OUTPUT_ENCODING (unset, UTF-16, UTF-8, binary, UTF-32) for macosx, and the SDK
# default for iphonesimulator. Per cell: rc, the CopyStringsFile command lines and notes, and every file of the bundle's Resources as base64.
# Every result is printed between =====BEGIN/END name===== markers (decoded by watch553.py-style readers).
#   oracle574.sh OUT
set -u
out=$1; mkdir -p "$out"; fx=examples/strings-fixtures; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"; sw_vers >> "$out/xcodebuild-version.txt"
for cell in macosx-unset macosx-UTF-16 macosx-UTF-8 macosx-binary macosx-UTF-32 iphonesimulator-unset; do
  sdk=${cell%%-*}; enc=${cell#*-}; extra=(); [ "$enc" = unset ] || extra=(STRINGS_FILE_OUTPUT_ENCODING="$enc")
  rm -rf "$w/build" "$w/obj"; log="$w/$cell.log"
  xcodebuild -project "$fx/Strings.xcodeproj" -target Strings -sdk "$sdk" -configuration Debug CODE_SIGNING_ALLOWED=NO ${extra[@]+"${extra[@]}"} \
    SYMROOT="$w/build" OBJROOT="$w/obj" build > "$log" 2>&1; rc=$?
  b=$(find "$w/build" -name Strings.bundle -type d | head -n 1)
  {
    echo "rc=$rc"
    xcodebuild -project "$fx/Strings.xcodeproj" -target Strings -sdk "$sdk" ${extra[@]+"${extra[@]}"} -showBuildSettings 2>/dev/null | grep -E ' STRINGS_FILE_(OUTPUT_ENCODING|INPUT_ENCODING|INFOPLIST_RENAME) = '
    echo "# copy commands"; grep -E '^(CopyStringsFile|    builtin-copyStrings)' "$log" | sed "s#$w#\$W#g; s#$PWD#\$REPO#g"
    echo "# notes"; grep -E 'note:|warning:|error:' "$log" | sed "s#$w#\$W#g; s#$PWD#\$REPO#g" | sort -u
    echo "# files"
    [ -n "$b" ] && (cd "$b" && find . -type f | LC_ALL=C sort | while read -r f; do case "$f" in *.strings) printf '%s %s\n' "$f" "$(base64 < "$f" | tr -d '\n')";; *) printf '%s sha256=%s\n' "$f" "$(shasum -a 256 "$f" | cut -c1-64)";; esac; done)
  } > "$out/$cell.txt"
done
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
