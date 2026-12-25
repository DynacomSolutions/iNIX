#!/bin/bash
# Build cells for the offline rebuild proof (2.INIX-012). Runs INSIDE the network-less namespace (see run.sh).
#   cells.sh OUT [CELLS]      OUT = fresh run directory; CELLS = space-separated subset (default: all)
# Env: MAP=1 adds path-prefix-map and deterministic flags; SOURCE_DATE_EPOCH is always set.
# Every product lands in OUT/products/<cell>/; logs in OUT/logs/<cell>.log; exit codes in OUT/rc.tsv.
set -u
OUT=$1; CELLS=${2:-all}
D=${D:-${INIX_DATA:-$HOME/.inix}}; DL=$D/downloads; S=${S:-$D/scratch/inix-012}
R=$(cd "$(dirname "$0")/../.." && pwd)
DL=${DL:-$D/downloads}
SWROOT=$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; LLVM=$DL/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin
GOROOT=$DL/go-1.26.5/tree/go; SDKS=$DL/xcode-27-cirrus/sdks; XTOOL=$DL/xtool-1.22.2/squashfs-root/usr/bin/xtool
BASE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle
SWB=${SWIFT_BUILD_BIN:-$D/toolchains/swift-build-patched/swift-build}  # 2.INIX-385: rebuilt by scripts/swiftbuild/build_driver.sh, kept out of scratch
PLUGIN_PREBUILT=$D/scratch/inix-085/plugin-build/release/AppleMacrosPlugin
export SOURCE_DATE_EPOCH=1700000000 TZ=UTC LC_ALL=C
# Host executables are confined (2.INIX-113): PATH holds the toolchain and ONE private directory of allow-listed host tools
# (host-tools.txt, each pinned by sha256 in $OUT/host-tools.json). nvcc, nvidia-modprobe, ld.gold, the host dsymutil and
# everything else are absent, so a cell that reaches for them fails closed. dsymutil comes from the pinned LLVM 23.1.3 and go from the pinned go1.26.5 archive.
HB=$OUT/hostbin; mkdir -p "$OUT"
python3 -I "$(dirname "$0")/hosttools.py" build --list "$(dirname "$0")/host-tools.txt" --out "$HB" --extra dsymutil="$LLVM/dsymutil" go="$GOROOT/bin/go" --pins "$OUT/host-tools.json" > /dev/null || exit 5
export PATH=$SWROOT/bin:$HB
# CMake probes the host CUDA toolkit (nvcc, nvidia-modprobe) in the OSXCross LLVM configure; the wrapper stops that.
ln -sf "$(readlink "$HB/cmake")" "$HB/cmake-real"; ln -sf "$(cd "$(dirname "$0")" && pwd)/cmake-nocuda.sh" "$HB/cmake"
# Swift Dictionary iteration order is seeded per process; this makes Info.plist key order and similar output reproducible.
[ -n "${MAP:-}" ] && export SWIFT_DETERMINISTIC_HASHING=1
export XDG_CACHE_HOME=$OUT/xdg-cache TMPDIR=$OUT/tmp
mkdir -p "$OUT"/{logs,products,src,tmp,xdg-cache}; : >> "$OUT/rc.tsv"
# Deterministic-flag sets. Prefix maps hide the run directory and the repository checkout.
CCMAP=(); SWMAP=(); LDMAP=(); XMAP=()
if [ -n "${MAP:-}" ]; then
  CCMAP=(-ffile-prefix-map="$HOME"=/h -ffile-prefix-map="$D"=/d -ffile-prefix-map="$R"=/r -ffile-prefix-map="$OUT"=/o)
  # swiftc applies the FIRST matching map, clang the LAST: narrow-first for Swift, broad-first for clang.
  SWMAP=(-file-prefix-map "$OUT=/o" -file-prefix-map "$R=/r" -file-prefix-map "$D=/d" -file-prefix-map "$HOME=/h")
  LDMAP=(${LDMAP_EXTRA:-})
fi
# Cells named x-* are experiments: only run when named explicitly.
want() { if [ "$CELLS" = all ]; then [[ $1 != x-* ]]; else [[ " $CELLS " == *" $1 "* ]]; fi; }
rc() { printf '%s\t%s\t%s\n' "$1" "$2" "$3" >> "$OUT/rc.tsv"; }
# run NAME cmd... : log and record rc
# `env INIX_CELL=... true` is an exec marker so scan_strace.py can attribute execs and network calls to the cell.
run() { local n=$1; shift; local t0=$SECONDS; /usr/bin/env INIX_CELL="$n" /usr/bin/true; "$@" > "$OUT/logs/$n.log" 2>&1; local e=$?; rc "$n" "$e" "$((SECONDS - t0))"; return $e; }

# Minimal Swift resource dir (as 2.INIX-008): Linux lib/swift minus modules that shadow the Darwin SDK headers.
# The resource directory and the Swift/clang module caches feed hash names into debug info (module cache hash directories and
# -swift_modhash), so the deterministic pass (MAP=1) places them at a fixed path outside the run directory, emptied per run.
FIX=$S/fixed; if [ -n "${MAP:-}" ]; then RESBASE=$FIX/swift-res; MCBASE=$FIX/mc; rm -rf "$MCBASE" "$RESBASE"; else RESBASE=$OUT/swift-res; MCBASE=$OUT; fi
RES=$RESBASE/lib/swift; mkdir -p "$RES" "$MCBASE"
for e in "$SWROOT"/lib/swift/*; do b=$(basename "$e"); case $b in CoreFoundation|Block|dispatch|os|_FoundationCShims|_foundation_unicode) ;; *) ln -s "$e" "$RES/$b";; esac; done
sed 's#header "#header "shims/#' "$SWROOT/lib/swift/shims/module.modulemap" > "$RES/module.modulemap"
# The clang module cache records input mtimes in its precompiled modules, and the Swift module hash follows from those; a fresh
# module.modulemap mtime per run changed swift.o. Pin it (and the symlinks) to the epoch.
[ -n "${MAP:-}" ] && touch -h -d "@$SOURCE_DATE_EPOCH" "$RES"/module.modulemap "$RES"/*

# direct NAME TRIPLE SDKDIR [SRCDIR]: C, Objective-C and Swift objects and executables with clang + swiftc + ld64.lld.
# MAP=1 also links with -oso_prefix (relative N_OSO paths) and fixes object mtimes, the two inputs of the ld64.lld LC_UUID hash.
direct() {
  local n=$1 t=$2 sdk=$3 src=${4:-$R/scripts/watch-vision/src} o=$OUT/products/$1; mkdir -p "$o"
  local cc=("$LLVM/clang" -target "$t" -isysroot "$sdk" -fobjc-arc -g -DEXPECT_PTR=$([[ $t == arm64_32* ]] && echo 4 || echo 8) "${CCMAP[@]}")
  local sw=("$SWROOT/bin/swiftc" -target "$t" -sdk "$sdk" -resource-dir "$RES" -Xcc -isystem -Xcc "$SWROOT/lib/swift/clang/include" -module-cache-path "$MCBASE/mc-$n" -Xcc -fmodules-cache-path="$MCBASE/cmc-$n" -g "${SWMAP[@]}")
  # 4.INIX-464: arm64_32 links use the patched ld64.lld (INIX_LLD_ARM64E, scripts/lib/lld_path.py); the variable must be set in the environment of run.sh.
  local lld; lld=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import lld_path; print(lld_path.ld64_lld(sys.argv[2], sys.argv[3]))' "$R/scripts/lib" "$LLVM" "$t") || return 1
  local ld=("$LLVM/clang" -target "$t" -isysroot "$sdk" --ld-path="$lld" -mlinker-version=1000)
  [ -n "${MAP:-}" ] && ld+=(-Wl,-oso_prefix,"$o/")
  fixt() { [ -z "${MAP:-}" ] || touch -d "@$SOURCE_DATE_EPOCH" "$@"; }
  cell_c() { "${cc[@]}" -c "$src/hello.c" -o "$o/c.o" && fixt "$o/c.o" && "${ld[@]}" "$o/c.o" -o "$o/c"; }
  cell_objc() { "${cc[@]}" -c "$src/hello_foundation.m" -o "$o/objc.o" && fixt "$o/objc.o" && "${ld[@]}" "$o/objc.o" -framework Foundation -o "$o/objc"; }
  cell_swift() { "${sw[@]}" -c "$src/hello_foundation.swift" -o "$o/swift.o" && fixt "$o/swift.o" && "${ld[@]}" "$o/swift.o" -L"$sdk/usr/lib/swift" -framework Foundation -o "$o/swift"; }
  run "$n-c" cell_c; run "$n-objc" cell_objc; run "$n-swift" cell_swift
}
SD() { echo "$SDKS/$1.platform/Developer/SDKs/$1.sdk"; }
want mac-arm64   && direct mac-arm64   arm64-apple-macos27.0 "$(SD MacOSX)" "$R/scripts/macos-cross/src"
want tvos        && direct tvos        arm64-apple-tvos27.0 "$(SD AppleTVOS)"
want tvos-sim    && direct tvos-sim    arm64-apple-tvos27.0-simulator "$(SD AppleTVSimulator)"
want watchos     && direct watchos     arm64_32-apple-watchos27.0 "$(SD WatchOS)"
want watchos-sim && direct watchos-sim arm64-apple-watchos27.0-simulator "$(SD WatchSimulator)"
want visionos    && direct visionos    arm64-apple-xros27.0 "$(SD XROS)"
want visionos-sim && direct visionos-sim arm64-apple-xros27.0-simulator "$(SD XRSimulator)"

# spm NAME PKGDIR(in OUT/src) DEPS-SKELETON|- BACKEND TRIPLE|- CONFIG PRODUCT [extra swift build args]
spm() {
  local n=$1 pkg=$2 deps=$3 be=$4 tr=$5 cfg=$6 prod=$7; shift 7; local sp=$OUT/b-$n
  mkdir -p "$sp"
  if [ "$deps" != - ]; then
    cp -a "$deps/checkouts" "$deps/repositories" "$sp/"
    sed "s#$S/deps/src/[a-z]*#$pkg#g" "$deps/workspace-state.json" > "$sp/workspace-state.json"
    cp "$deps/Package.resolved" "$pkg/Package.resolved"
  fi
  local bin=(swift build); [ "$be" = swiftbuild ] && bin=("$SWB")
  local sdk=(); [ "$tr" != - ] && sdk=(--swift-sdk "$tr")
  # ld.gold is a host linker: SwiftPM manifests, build tools and host ELF products link with the toolchain lld instead.
  local ex=(-Xbuild-tools-swiftc -use-ld=lld -Xmanifest -use-ld=lld); [ "$tr" = - ] && ex+=(-Xswiftc -use-ld=lld)
  [ -n "${MAP:-}" ] && ex+=(-Xswiftc -file-prefix-map -Xswiftc "$OUT=/o" -Xswiftc -file-prefix-map -Xswiftc "$R=/r" -Xswiftc -file-prefix-map -Xswiftc "$D=/d" -Xswiftc -file-prefix-map -Xswiftc "$HOME=/h" -Xcc -ffile-prefix-map="$HOME"=/h -Xcc -ffile-prefix-map="$D"=/d -Xcc -ffile-prefix-map="$R"=/r -Xcc -ffile-prefix-map="$OUT"=/o)
  # Darwin-only: ld64.lld N_OSO prefix; the ELF host link (tr "-") must not get it.
  [ -n "${MAP:-}" ] && [ "$tr" != - ] && ex+=(-Xlinker -oso_prefix -Xlinker "$OUT/")
  ( cd "$pkg" && run "$n" "${bin[@]}" "${sdk[@]}" --build-system "$be" --scratch-path "$sp" --cache-path "$OUT/cache/$n" --config-path "$OUT/cfg/$n" --security-path "$OUT/sec/$n" \
      --disable-automatic-resolution -c "$cfg" -j 8 -v "${ex[@]}" "$@" )
  mkdir -p "$OUT/products/$n"
  local f; for f in $(find -L "$sp" -maxdepth 4 \( -name "$prod" -type f -o -name "*.bundle" -type d \) -not -path "*/checkouts/*" -not -path "*.build/*" 2>/dev/null); do cp -a "$f" "$OUT/products/$n/"; done
}
if want spm-sample-ios-debug || want spm-sample-sim-debug || want spm-sample-mac-release || want swb-sample-ios-debug; then
  rm -rf "$OUT/src/sample"; cp -a "$R/examples/swiftpm-sample" "$OUT/src/sample"
fi
# ArgumentParser's #available needs __isPlatformVersionAtLeast, which the Linux toolchain lacks (2.INIX-090). The weak
# stand-in from 3.INIX-028 is linked in for the iOS cells only; the macOS cell needs none (libSystem supplies it).
RT=$OUT/rt; mkdir -p "$RT"; SHIM=$(ls "$R"/examples/apple-macros/Sources/CompilerRTShim/*.c | head -1)
if want spm-sample-ios-debug || want spm-sample-sim-debug || want swb-sample-ios-debug || want xtool-ios; then
  "$LLVM/clang" -target arm64-apple-ios17.0 -isysroot "$(SD iPhoneOS)" -c "$SHIM" -o "$RT/ios.o" > "$OUT/logs/rt-ios.log" 2>&1
  "$LLVM/clang" -target arm64-apple-ios17.0-simulator -isysroot "$(SD iPhoneSimulator)" -c "$SHIM" -o "$RT/sim.o" > "$OUT/logs/rt-sim.log" 2>&1
  touch -d "@$SOURCE_DATE_EPOCH" "$RT"/*.o
fi
want spm-sample-ios-debug   && spm spm-sample-ios-debug   "$OUT/src/sample" "$S/deps/sample" native arm64-apple-ios debug SampleCLI -Xlinker "$RT/ios.o"
want spm-sample-sim-debug   && spm spm-sample-sim-debug   "$OUT/src/sample" "$S/deps/sample" native arm64-apple-ios-simulator debug SampleCLI -Xlinker "$RT/sim.o"
want spm-sample-mac-release && spm spm-sample-mac-release "$OUT/src/sample" "$S/deps/sample" native arm64-apple-macosx release SampleCLI
if want swb-sample-ios-debug; then
  python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$BASE" --out "$OUT/dev-stubs" --stubs > "$OUT/logs/devdir.log" 2>&1
  DEVELOPER_DIR=$OUT/dev-stubs spm swb-sample-ios-debug "$OUT/src/sample" "$S/deps/sample" swiftbuild arm64-apple-ios debug SampleCLI -Xlinker "$RT/ios.o"
fi

# Host-side macro plugin (Linux ELF) from the pre-resolved swift-syntax 604.0.0 checkout, then the macro fixture
# built against a bundle copy that carries the plugin (3.INIX-098), with no per-build plugin flag.
if want plugin-host || want macro-fixture-ios || want macro-fixture-mac; then
  rm -rf "$OUT/src/plugin"; cp -a "$R/scripts/apple-macros" "$OUT/src/plugin"
  spm plugin-host "$OUT/src/plugin" "$S/deps/plugin" native - release AppleMacrosPlugin
fi
if want macro-fixture-ios || want macro-fixture-mac; then
  PLG=$(find "$OUT/products/plugin-host" -name AppleMacrosPlugin -type f | head -1)
  python3 -I "$R/scripts/swiftbuild/make_swift_sdk.py" --bundle "$BASE" --host-clang-resource-dir "$SWROOT/lib/clang/21" --out "$OUT/sdks077/darwin.artifactbundle" > "$OUT/logs/mkswsdk.log" 2>&1
  python3 -I "$R/scripts/macro-plugin-load/make_macro_bundle.py" --bundle "$OUT/sdks077/darwin.artifactbundle" --plugin "$PLG" --out "$OUT/sdks/darwin.artifactbundle" > "$OUT/logs/mkmacro.log" 2>&1
  rm -rf "$OUT/src/fixture"; cp -a "$R/examples/apple-macros" "$OUT/src/fixture"
  want macro-fixture-ios && spm macro-fixture-ios "$OUT/src/fixture" - native arm64-apple-ios debug FixtureApp --swift-sdks-path "$OUT/sdks"
  want macro-fixture-mac && spm macro-fixture-mac "$OUT/src/fixture" - native arm64-apple-macosx release FixtureApp --swift-sdks-path "$OUT/sdks"
fi

# iOS app with xtool (reads the installed global Swift SDK, never writes it).
if want xtool-ios; then
  rm -rf "$OUT/src/app"; cp -a "$R/scripts/ios-xtool/app" "$OUT/src/app"
  python3 - "$OUT/src/app/Package.swift" "$BASE" "$RT/ios.o" "${MAP:+$OUT/src/app/.build/}" <<'PY'
import sys, json
p, base, rt, osop = sys.argv[1:]; s = open(p).read(); old = '            name: "Hello"\n'
assert old in s
fl = json.dumps(["-Xclang-linker", "-isysroot", "-Xclang-linker", f"{base}/Developer/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS27.0.sdk", "-Xclang-linker", rt] + (["-Xclang-linker", "-Wl,-oso_prefix," + osop] if osop else []))
open(p, "w").write(s.replace(old, f'            name: "Hello",\n            linkerSettings: [.unsafeFlags({fl})]\n'))
PY
  ( cd "$OUT/src/app" && run xtool-ios "$XTOOL" dev build --triple arm64-apple-ios )
  mkdir -p "$OUT/products/xtool-ios"; [ -d "$OUT/src/app/xtool/Hello.app" ] && cp -a "$OUT/src/app/xtool/Hello.app" "$OUT/products/xtool-ios/"
fi

# Go CLI from the pre-fetched module cache (host-native ELF), built with the go1.26.5 archive from the input manifest (2.INIX-212).
if want go-cli; then
  mkdir -p "$OUT/products/go-cli" "$OUT/gotmp"
  ( cd "$R" && run go-cli env GOROOT="$GOROOT" CGO_ENABLED=0 GOTOOLCHAIN=local GOFLAGS=-mod=readonly GOPROXY=off GOMODCACHE="$S/deps/gomod" GOCACHE="$OUT/gocache" GOTMPDIR="$OUT/gotmp" \
      go build -trimpath -buildvcs=false -o "$OUT/products/go-cli/inix" . )
fi

# OSXCross at the pinned commit, built from the downloaded sources only: TP_OSXCROSS_DEV makes tools.sh copy the dependency
# repositories instead of `git clone/fetch/pull` (which would need the network), then cctools ld64 compiles Mach-O offline.
if want osxcross-build || want osxcross-cc; then
  OX=$OUT/src/osxcross; rm -rf "$OX"; cp -a "$DL/osxcross-27d21e4" "$OX"
  ( cd "$OX" && UNATTENDED=1 BUILD_FLAVOR=stable TARGET_DIR="$OUT/osxcross-target" TP_OSXCROSS_DEV="$DL/osxcross-27d21e4/build" run osxcross-build ./build.sh )
  mkdir -p "$OUT/products/osxcross-build"
  for f in "$OUT"/osxcross-target/bin/*; do [ -f "$f" ] && [ ! -L "$f" ] && cp -a "$f" "$OUT/products/osxcross-build/"; done
  for arch in aarch64; do   # 10.INIX-919: arm64 macOS only
    cl=$OUT/osxcross-target/bin/$arch-apple-darwin27-clang; o=$OUT/products/osxcross-cc-$arch; mkdir -p "$o"
    # cd into the output directory and use relative output names: the cctools ad-hoc signature identifier is the -o path as given.
    run osxcross-cc-$arch-c bash -c "export PATH='$OUT/osxcross-target/bin':\$PATH; cd '$o' && '$cl' -mmacosx-version-min=27.0 -g ${CCMAP[*]:-} -c '$R/scripts/macos-cross/src/hello.c' -o c.o && { [ -z '${MAP:-}' ] || touch -d @$SOURCE_DATE_EPOCH c.o; } && '$cl' -mmacosx-version-min=27.0 c.o ${MAP:+-Wl,-oso_prefix,$o/} -o c"
    run osxcross-cc-$arch-objc bash -c "export PATH='$OUT/osxcross-target/bin':\$PATH; cd '$o' && '$cl' -mmacosx-version-min=27.0 -g ${CCMAP[*]:-} -c '$R/scripts/macos-cross/src/hello_foundation.m' -o objc.o && { [ -z '${MAP:-}' ] || touch -d @$SOURCE_DATE_EPOCH objc.o; } && '$cl' -mmacosx-version-min=27.0 objc.o -framework Foundation ${MAP:+-Wl,-oso_prefix,$o/} -o objc"
  done
fi

# Negative controls: each must FAIL offline (fail closed instead of reaching for the network).
if want neg-no-checkouts; then  # pinned remote dependency but no pre-resolved checkout: SwiftPM must not fetch it
  rm -rf "$OUT/src/neg"; cp -a "$R/examples/swiftpm-sample" "$OUT/src/neg"; cp "$S/deps/sample/Package.resolved" "$OUT/src/neg/"
  ( cd "$OUT/src/neg" && run neg-no-checkouts swift build --disable-automatic-resolution --scratch-path "$OUT/b-neg" --cache-path "$OUT/cache/neg" --config-path "$OUT/cfg/neg" --security-path "$OUT/sec/neg" )
fi
if want neg-fetch; then  # an explicit fetch must fail with a network error
  run neg-fetch git ls-remote https://github.com/swiftlang/swift-syntax.git
fi

# Experiment: can the host ELF links (SwiftPM manifests, macro plugin host build) avoid /usr/bin/ld.gold by using the toolchain's lld?
if want x-no-gold; then
  rm -rf "$OUT/src/plugin"; cp -a "$R/scripts/apple-macros" "$OUT/src/plugin"
  spm x-no-gold "$OUT/src/plugin" "$S/deps/plugin" native - release AppleMacrosPlugin -Xswiftc -use-ld=lld -Xbuild-tools-swiftc -use-ld=lld -Xmanifest -use-ld=lld
fi
