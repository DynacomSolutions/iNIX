#!/bin/bash
# 3.INIX-557 Mac oracle (xcodebuild-oracle workflow, suite link557, Xcode 26 and Xcode 27 runners): how Xcode links examples/xcodeproj-multi with
# LINKER_DRIVER=clang (Xcode's default) and with LINKER_DRIVER=swiftc, so the Linux clang-driver link (to_pif.py, make_developer_dir.py) can be
# compared with Xcode's. Per driver and target: the Ld command Swift Build wrote, the linker argv the driver runs (`-###`), the load commands
# with section order, the sorted symbol list and the sha256 of the binary. Also the toolchain folders the clang driver reads (the Swift
# compatibility libraries, the clang runtime, arclite). Only the fixture is built (it is ours); every result is printed between markers.
#   oracle557.sh OUT
set -u
out=$1; mkdir -p "$out"; fx=examples/xcodeproj-multi; w=$(mktemp -d)
xcodebuild -version > "$out/xcodebuild-version.txt"
tc=$(dirname "$(dirname "$(dirname "$(xcrun -f swiftc)")")")  # the .xctoolchain folder
{ echo "toolchain $tc"; for d in usr/lib/swift/iphonesimulator usr/lib/arc "usr/lib/clang/"*/lib/darwin; do echo "== $d"; ls "$tc/$d" 2>&1; done; } > "$out/toolchain-dirs.txt"
xcrun swiftc -print-target-info -target arm64-apple-ios15.0-simulator > "$out/swiftc-target-info.json" 2>&1
# clang: Xcode's default link. clang-nds and swiftc-nds: both drivers with DEAD_CODE_STRIPPING=NO, because Xcode's swiftc link rejects the bare
# `-dead_strip` that Swift Build passes (first run: `error: unknown argument: '-dead_strip'`), so only that pair can be compared byte for byte.
for drv in clang clang-nds swiftc-nds; do
  rm -rf "$w/build" "$w/obj"  # each variant builds at the same paths, so the binaries differ only by what the driver does
  extra=(); case $drv in *-nds) extra=(DEAD_CODE_STRIPPING=NO);; esac
  for t in MultiApp MultiPkgApp; do
    log="$w/$drv-$t.log"
    xcodebuild -project "$fx/Multi.xcodeproj" -target "$t" -sdk iphonesimulator -configuration Debug -arch arm64 CODE_SIGN_IDENTITY=- LINKER_DRIVER=${drv%-nds} ${extra[@]+"${extra[@]}"} \
      SYMROOT="$w/build" OBJROOT="$w/obj" build > "$log" 2>&1; echo "rc=$?" > "$out/$drv-$t-rc.txt"
    # Ld blocks: the "Ld <product> normal" line, then the indented cd and driver lines.
    awk '/^Ld /{on=1; print; next} on&&/^    /{print; next} {on=0}' "$log" > "$out/$drv-$t-ld.txt"
    : > "$out/$drv-$t-ld-argv.txt"
    # Each Ld block is "Ld ...", "    cd DIR", "    DRIVER ARGS"; the driver only prints its jobs with -### (for swiftc the last job is the
    # clang link, expanded once more), run from DIR through a script file so no quoting is lost.
    awk '/^    cd /{d=substr($0,8); next} /^    \/.*\/(clang|swiftc) /{print d; print substr($0,5)}' "$out/$drv-$t-ld.txt" | while IFS= read -r dir && IFS= read -r cmd; do
      echo "## $cmd" | cut -c1-200 >> "$out/$drv-$t-ld-argv.txt"
      printf 'cd %q || exit 1\n%s -###\n' "$dir" "$cmd" > "$w/hash.sh"; jobs=$(sh "$w/hash.sh" 2>&1)
      last=$(printf '%s\n' "$jobs" | grep -E '^ *"?/' | tail -n 1)
      case "$last" in *bin/clang\"*|*bin/clang\ *) printf 'cd %q || exit 1\n%s -###\n' "$dir" "$last" > "$w/hash.sh"; jobs=$(sh "$w/hash.sh" 2>&1); last=$(printf '%s\n' "$jobs" | grep -E '^ *"?/' | tail -n 1);; esac
      printf '%s\n' "${last:-$jobs}" >> "$out/$drv-$t-ld-argv.txt"
    done
    : > "$out/$drv-$t-macho.txt"
    for b in $(cd "$w/build/Debug-iphonesimulator" 2>/dev/null && find "$t.app" -type f -perm -u+x | sort); do
      f="$w/build/Debug-iphonesimulator/$b"
      { echo "## $b $(shasum -a 256 "$f" | cut -c1-64)"; xcrun otool -l "$f" | grep -E '^  *(cmd|sectname|segname|size|name|path) '; echo "# symbols"; xcrun nm -m "$f" | cut -c18- | sort; } >> "$out/$drv-$t-macho.txt"
    done
    grep -E 'warning:|error:' "$log" | sort -u > "$out/$drv-$t-diagnostics.txt"
  done
  mv "$w/build" "$w/build-$drv"
done
for t in MultiApp MultiPkgApp; do
  for b in $(cd "$w/build-clang-nds/Debug-iphonesimulator" 2>/dev/null && find "$t.app" -type f -perm -u+x | sort); do
    cmp -s "$w/build-clang-nds/Debug-iphonesimulator/$b" "$w/build-swiftc-nds/Debug-iphonesimulator/$b" && echo "equal $b" || echo "differ $b"
  done
done > "$out/clang-nds-vs-swiftc-nds.txt"
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
