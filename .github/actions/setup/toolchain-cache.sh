#!/bin/sh
# 10.INIX-785: the xcode-inputs bundle of this iNIX ref (Swift, LLVM, the Xcode SDKs, rcodesign) unpacked once per node and shared by every later job on
# it, as dxroot-inputs.sh and simroot-inputs.sh do for the Darwin root and the simulator runtime. Before this, every pod pulled the 5 GB bundle.tgz
# and unpacked all 18 GB of it into its own scratch (4 min a job, up to 9.5 min with several jobs on one node).
# Usage: toolchain-cache.sh pull     prints the folder that holds downloads/ (setup.sh links INIX_HOME/xcode-inputs/downloads to it)
#        toolchain-cache.sh pack     (iNIX CI, push account) push the trimmed tree as ci/inix-xcode-trim:0.0.0-KEY-HASH, one zstd tar layer, unless it is there,
#                                    then have the CI node's replica sync it. A consumer pull reads that (about 2 GB, zstd) and falls back to bundle.tgz.
#   Why: the trim saves disk writes, but bundle.tgz is still read whole through a one-core gunzip (18 GB of tar, about 220 s); zstd of the trimmed tree is
#   about a third of the bytes and decompresses several times faster.
# Environment: ROOT (a folder with bin/oras, the replica shim), REG, NAME, KEY, KEEP as setup.sh sets them; INIX_XCODE_CACHE (default
# inix-xcode in INIX_NODE_CACHE, else in the folder of the job).
#   One unpack per node, key and trim (flock); the layer is downloaded to a file by blob-fetch.sh (resumable, stall timeout, digest checked; 10.INIX-803),
#   unpacked, then deleted. Files are made read-only (several jobs share them). The 2 newest other trees of the node are kept, and none unused for 3 days.
#   Left out (TRIM; no Apple build uses them, about 11 GB of the 18): of LLVM Fortran, MLIR, lldb, BOLT, GPU offload, the clang tooling (clangd,
#   clang-tidy, ...), LLVM's compiler-developer tools (llc, opt, lli, tblgen, ...), the static libraries and CMake files; of Swift lldb, sourcekit-lsp,
#   docc, clangd, wasmkit and the Embedded Swift libraries; and the bundle's pydeps (iNIX's own build scripts read them, setup does not). INIX_LLVM_BIN keeps
#   clang, the lld family, llvm-ar/nm/objdump/objcopy/lipo/libtool-darwin/readobj/symbolizer/dwarfdump/cov/profdata, dsymutil, clang-scan-deps.
# Not hashed by xcode-inputs.sh key(): changing it never rebuilds the bundle. The trim artefact's tag and the cache folder carry a hash of TRIM (`tag`), so a
# changed TRIM packs and unpacks anew.
set -eu
SELF=$(realpath "$0")
. "$(dirname "$(dirname "$(dirname "$(dirname "$SELF")")")")/scripts/ci/common.sh"
L=downloads/llvm-23.1.3/LLVM-23.1.3-Linux-X64; S=downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr
# anchored, and * stops at /: lib/*.a must not reach lib/clang/23/lib/darwin/libclang_rt.*.a, which every Apple link needs
TRIM="pydeps lazy-stats.json
$L/bin/flang* $L/bin/f18-parse-demo $L/bin/bbc $L/bin/tco $L/bin/fir-* $L/bin/mlir-* $L/bin/tblgen-* $L/bin/lldb*
$L/bin/llvm-bolt* $L/bin/perf2bolt $L/bin/merge-fdata $L/bin/llvm-c-test $L/bin/llvm-reduce $L/bin/llvm-ir2vec $L/bin/llvm-exegesis
$L/bin/llvm-stress $L/bin/reduce-chunk-list $L/bin/clang-repl $L/bin/clang-nvlink-wrapper $L/bin/clang-sycl-linker $L/bin/clang-linker-wrapper
$L/bin/clang-offload-* $L/bin/amdgpu-arch $L/bin/nvptx-arch $L/bin/offload-arch $L/bin/llvm-gpu-loader $L/bin/llvm-offload-* $L/bin/llubi
$L/lib/*.a $L/lib/liblldb* $L/lib/libmlir* $L/lib/libMLIR* $L/lib/LLVMPolly.so $L/lib/cmake
$L/include/flang $L/include/flang-rt $L/include/lldb $L/include/mlir $L/include/mlir-c $L/include/polly
$L/bin/clangd $L/bin/clang-tidy $L/bin/clang-check $L/bin/clang-query $L/bin/clang-doc $L/bin/clang-move $L/bin/clang-include-* $L/bin/clang-change-namespace
$L/bin/clang-reorder-fields $L/bin/clang-apply-replacements $L/bin/find-all-symbols $L/bin/modularize $L/bin/pp-trace $L/bin/clang-extdef-mapping
$L/bin/clang-refactor $L/bin/c-index-test $L/bin/diagtool $L/bin/clang-ssaf-* $L/bin/*-tblgen $L/bin/llvm-lto $L/bin/llvm-lto2 $L/bin/llc $L/bin/opt $L/bin/lli
$L/bin/llvm-jitlink $L/bin/llvm-rtdyld $L/bin/llvm-mca $L/bin/llvm-split $L/bin/llvm-dwarfutil $L/bin/llvm-gsymutil $L/bin/llvm-cfi-verify $L/bin/llvm-sim
$L/bin/llvm-tli-checker $L/bin/llvm-debuginfo-analyzer $L/bin/llvm-pdbutil $L/bin/llvm-profgen $L/bin/sancov $L/bin/verify-uselistorder $L/bin/llvm-cgdata
$L/bin/llvm-cas $L/bin/llvm-ctxprof-util $L/bin/llvm-remarkutil $L/bin/llvm-xray $L/bin/llvm-opt-report $L/bin/llvm-diff $L/bin/llvm-cat
$S/bin/lldb* $S/lib/liblldb* $S/bin/sourcekit-lsp $S/lib/libsourcekitdInProc.so $S/bin/docc $S/share/docc $S/bin/clangd $S/bin/wasmkit $S/lib/swift/embedded"

# 10.INIX-803: the trim's hash covers only what decides the tree's content (TRIM and the pack format), so a change to how it is fetched repacks nothing
H=$(printf '%s\nzstd -3 tar of downloads\n' "$TRIM" | sha256sum | cut -c1-8); TN=inix-xcode-trim; TT=0.0.0-$KEY-$H
LT=application/vnd.inix.xcode-trim.v1.tar+zstd
case "${1:-}" in
tag) echo "$KEY-$H" ;;
pack)
  if oras manifest fetch --plain-http "$REG/ci/$TN:$TT" >/dev/null 2>&1; then echo "inix setup: ci/$TN:$TT already there"
  else
    D=$(sh "$SELF" pull); W=${CI_SCRATCH:-${TMPDIR:-/tmp}}/xcode-trim-pack; rm -rf "$W"; mkdir -p "$W"
    tar -C "$D" -cf - downloads | zstd -q -T0 -3 > "$W/toolchain.tar.zst"; ls -l "$W/toolchain.tar.zst"
    (cd "$W" && oras push --plain-http "$REG/ci/$TN:$TT" "toolchain.tar.zst:$LT")
    rm -rf "$W"
  fi
  # the pull-through replica syncs an image on its first manifest request; make that request now, not in a consumer's first job
  RP=${INIX_CI_REGISTRY_READ:-}
  if [ -n "$RP" ] && [ -x "$ROOT/bin/oras.real" ]; then
    printf %s "$REGISTRY_PASSWORD" | "$ROOT/bin/oras.real" login $(plain_flag "$RP") -u "$REGISTRY_USER" --password-stdin "$RP" >&2
    m=$(timeout 480 "$ROOT/bin/oras.real" manifest fetch $(plain_flag "$RP") "$RP/ci/$TN:$TT") && l=$(echo "$m" | python3 -I -c 'import json, sys; print(json.load(sys.stdin)["layers"][0]["digest"])') &&
      timeout 300 "$ROOT/bin/oras.real" blob fetch $(plain_flag "$RP") --descriptor "$RP/ci/$TN@$l" >/dev/null && echo "inix setup: replica $RP holds ci/$TN:$TT" ||
      echo "inix setup: replica $RP has not synced ci/$TN:$TT yet (consumers fall back to the primary)" >&2
  fi ;;
pull)
  C=$INIX_XCODE_CACHE
  { mkdir -p "$C" 2>/dev/null && [ -w "$C" ]; } || { C=$ROOT/cache; mkdir -p "$C"; }
  D=$C/$KEY-$H
  if [ ! -f "$D/.ready" ]; then
    exec 9>"$C/.lock"
    flock -w 1800 9 || { echo "inix setup: $C/.lock held for 30 minutes" >&2; exit 1; }
    if [ ! -f "$D/.ready" ]; then
      # the trimmed zstd tree (pack) when CI has pushed it, else the full bundle.tgz with TRIM applied on the way
      set -f; ex=
      if oras manifest fetch --plain-http "$REG/ci/$TN:$TT" > "$C/.manifest.json" 2>/dev/null; then
        src=ci/$TN:$TT; repo=$TN; dec="zstd -dc"
      else
        t=
        for c in "$KEEP" "$KEY"; do oras manifest fetch --plain-http "$REG/ci/$NAME:$c" > "$C/.manifest.json" 2>/dev/null && { t=$c; break; }; done
        [ -n "$t" ] || { echo "inix setup: no bundle ci/$NAME:$KEEP or :$KEY in $REG. Pin an iNIX ref from main whose CI run passed (docs/consumer-ci.md)." >&2; exit 1; }
        src=ci/$NAME:$t; repo=$NAME; dec="gzip -dc"; command -v pigz >/dev/null 2>&1 && dec="pigz -dc"
        for p in $TRIM; do ex="$ex --exclude=$p"; done
      fi
      echo "inix setup: unpacking $src into $D" >&2
      l=$(python3 -I -c 'import json, sys; print(json.load(open(sys.argv[1]))["layers"][0]["digest"])' "$C/.manifest.json")
      # 10.INIX-803: the layer to a file first (blob-fetch.sh: resumable, a stall timeout rather than a total cap, sha256 checked), then unpacked
      bf=$C/.blob-${l#sha256:}
      REG=$REG sh "$(dirname "$SELF")/blob-fetch.sh" "ci/$repo" "$l" "$bf" || { echo "inix setup: could not fetch layer $l of $src" >&2; exit 1; }
      rm -rf "$D.tmp"; mkdir -p "$D.tmp"
      $dec < "$bf" | tar -xf - -C "$D.tmp" --anchored --no-wildcards-match-slash $ex || { rm -f "$bf"; echo "inix setup: layer $l of $src does not unpack" >&2; exit 1; }
      rm -f "$bf"
      set +f
      rm -f "$C/.manifest.json"
      [ -x "$D.tmp/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin/swift" ] || { echo "inix setup: the unpacked bundle has no Swift toolchain" >&2; exit 1; }
      find "$D.tmp" -type f -perm /222 -exec chmod a-w {} +
      : > "$D.tmp/.ready"; mv "$D.tmp" "$D"
      for o in $(ls -dt "$C"/*/.ready 2>/dev/null | sed 's#/\.ready$##' | grep -v "^$D\$" | tail -n +3; find "$C" -mindepth 2 -maxdepth 2 -name .ready -mtime +3 | sed 's#/\.ready$##' | grep -v "^$D\$"); do
        echo "inix setup: pruning $o" >&2; chmod -R u+w "$o" 2>/dev/null || true; rm -rf "$o"
      done
    fi
    exec 9>&-
  fi
  touch "$D/.ready"; echo "$D" ;;
*) sed -n 2,17p "$0"; exit 2 ;;
esac
