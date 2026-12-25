#!/bin/sh
# 10.INIX-761: the iOS simulator runtime that dxrun hands a Linux-built aarch64-apple-ios-sim program to in a k3s pod (SIMROOT), with the
# iPhoneSimulator platform's test frameworks (XCTest, Swift Testing, the xctest agent), as one registry artefact of two zstd tar layers, keyed by a
# hash of every script and list that shapes it. Built only from the public Cirrus image, no Apple login, no disk reassembly. The DXROOT twin is
# scripts/ci/dxroot-inputs.sh (10.INIX-760); this file follows it step for step.
# Usage: simroot-inputs.sh key | exists | build | push | pull | env | size     (ROOT = $INIX_SIMROOT_ROOT, default $CI_SCRATCH/simroot-inputs, else /tmp/ci/simroot-inputs)
#   build  ROOT/root from the Xcode 27.1 Cirrus image: RuntimeRoot/ is the iOS 27.0 (24A434) simulator runtime of its Data volume (the asset's
#          Restore dmg, read by scripts/darwinuser/fetchsim.sh through the lazy layer reader, unpacked by a pinned 7-Zip, the runtime's
#          dyld_sim shared cache patched once by mkroot.py simpatch and simunpac, as on the build host for 4.INIX-597 and 10.INIX-744); Developer/ is the
#          iPhoneSimulator platform's Developer folder part of root/sim-developer.txt (XCTest, Testing and the other test frameworks with their
#          Swift modules, usr/lib, Library/Xcode/Agents/xctest): what `swift build --build-tests` compiles against and what xctest loads.
#   push   ROOT/root as two layers: cache.tar.zst (RuntimeRoot/System/Library/Caches/com.apple.dyld, the 3.6 GB dyld_sim cache) and runtime.tar.zst (the rest)
#   pull   the root into a per-node cache, INIX_SIMROOT_CACHE (default /var/cache/ci-pkg/inix-simroot, the org pool's hostPath, else ROOT/cache): each
#          layer streamed from the registry through zstd into tar, its digest checked on the way, nothing compressed kept on disk. One unpack per node
#          and key (flock); later jobs on the node reuse it. Files are made read-only (several jobs share them). Prints the root's path.
#   env    exports SIMROOT (the RuntimeRoot) and INIX_SIM_DEVELOPER for the pulled root
#   size   (host) the two layers' compressed sizes of a built ROOT/root, without pushing
# Apple's binaries stay in the private cluster registry; nothing Apple-made is committed (owner-accepted risk, docs/research/inix-596-darwin-userland.md).
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); DU=$REPO/scripts/darwinuser; SDK=$REPO/scripts/sdk
ROOT=${INIX_SIMROOT_ROOT:-${CI_SCRATCH:-/tmp/ci}/simroot-inputs}; NAME=inix-simroot-inputs; R=$ROOT/root
. "$HERE/common.sh"
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LZFSE_URL=https://github.com/lzfse/lzfse/archive/refs/tags/lzfse-1.0.tar.gz
LZFSE_SHA=cf85f373f09e9177c0b21dbfbb427efaedc02d035d2aade65eb58a3cbf9ad267
ZZ_URL=https://github.com/ip7z/7zip/releases/download/26.04/7z2604-linux-x64.tar.xz
ZZ_SHA=fc0327ba27e89bd086cf426dff17d77de582953cdbbc10a6576540a06853ffcd
export DXROOT_PIN=xcode-27.1-cirrus
APP=Xcode_27.1.app
# the iOS 27.0 runtime asset of the 27.1 image's Data volume (the same asset as the 27.0 image's; simrun.sh's SIM_VERSION and SIM_BUILD defaults)
ASSET=com_apple_MobileAsset_iOSSimulatorRuntime/3e800c38767f9f2c5fc86acdad7adf44565e051a.asset DMG=043-70362-657.dmg SIMVER=27.0 SIMBUILD=24A434
LT=application/vnd.inix.simroot.layer.v1.tar+zstd
CACHE=RuntimeRoot/System/Library/Caches/com.apple.dyld
key() {
  { hash_recipe_files "$SELF" "$HERE/common.sh"
    cat "$HERE/pip-fsapfs.txt" "$HERE/numpy-requirements.txt" "$DU/fetchsim.sh" "$DU/mkroot.py" "$DU/sysvol.py" "$DU/sysvol_stream.py" \
      "$DU/root/sim-developer.txt" "$SDK/dyldcache.py" "$SDK/lazy_sdks.py" "$SDK/apfs_extract.py" "$SDK/tart_reassemble.py" "$SDK/xcode_images.py"; } | sha256sum | cut -c1-32
}
# the tag a consumer reads: 0.0.0-KEY (kept by retention once main's run protects it) before KEY
tag() { for t in "0.0.0-$(key)" "$(key)"; do oras manifest fetch --plain-http "$REG/ci/$NAME:$t" >/dev/null 2>&1 && { echo "$t"; return 0; }; done; return 1; }
layers() { tar -C "$R" -cf - "$CACHE" | zstd -q -T0 -3 > "$1/cache.tar.zst"; tar -C "$R" --exclude="./$CACHE" -cf - . | zstd -q -T0 -3 > "$1/runtime.tar.zst"; }

case "${1:-}" in
key) key ;;
exists) tag >/dev/null ;;
env) r=$(sh "$SELF" pull); echo "export SIMROOT='$r/RuntimeRoot' INIX_SIM_DEVELOPER='$r/Developer'" ;;
build)
  mkdir -p "$ROOT/dl" "$ROOT/deps-src" "$ROOT/work" "$ROOT/lib" "$ROOT/bin"
  # 13.INIX-905: registry cache of the pinned Cirrus image layers (scripts/sdk/source_cache.py). A cold build read 8 GB in 14.7 minutes from the public source.
  # A layer that our registry holds is pulled from there and checked against the same pinned digest. A layer read from the public source is pushed
  # in the background. A push failure prints WARNING and the build goes on. The root has the same bytes, so its layout and BUILDINFO fields stay
  # the same. This adds no source, URL or host.
  oras version >/dev/null 2>&1 || true
  [ ! -x "$ROOT/bin/oras" ] || export INIX_SOURCE_CACHE_ORAS="$ROOT/bin/oras" INIX_SOURCE_CACHE_REF="$REG/ci/inix-source-cache" INIX_SOURCE_CACHE_TMP="$ROOT/source-cache"
  python3 -m pip --version >/dev/null 2>&1 || { get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-fsapfs.txt"
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes --only-binary=:all: -r "$HERE/numpy-requirements.txt"
  export INIX_PYDEPS="$ROOT/pydeps"
  if [ ! -f "$ROOT/lib/liblzfse.so" ]; then
    get "$LZFSE_URL" "$LZFSE_SHA" "$ROOT/dl/lzfse.tgz"; untar "$ROOT/dl/lzfse.tgz" "$ROOT/deps-src"
    gcc -O2 -shared -fPIC -o "$ROOT/lib/liblzfse.so" $(ls "$ROOT"/deps-src/lzfse-lzfse-1.0/src/*.c | grep -v lzfse_main)
  fi
  export INIX_LIBLZFSE=$ROOT/lib/liblzfse.so
  [ -x "$ROOT/bin/7zz" ] || { get "$ZZ_URL" "$ZZ_SHA" "$ROOT/dl/7zip.tar.xz"; untar "$ROOT/dl/7zip.tar.xz" "$ROOT/deps-src/7zip"; cp "$ROOT/deps-src/7zip/7zz" "$ROOT/bin/7zz"; }
  # no INIX_LAYER_CACHE: the pod's scratch is an 80 GiB emptyDir, and a disk cache of every Data-volume layer the reads touch, beside the dmg and its
  # unpack, overran it (the first CI build's pod was lost after 20 minutes). Layers are read into the reader's in-memory LRU; a layer may be fetched twice.
  unset INIX_LAYER_CACHE
  # 16 layers of 512 MiB in the reader's LRU (sysvol.py's default is 48, 24 GiB: the whole pod); the dmg is streamed to disk (sysvol_stream.py)
  export SYSVOL_KEEP=16
  dfs() { echo "simroot: $1: $(du -sh "$ROOT" 2>/dev/null | cut -f1) in ROOT; $(df -h "$ROOT" | awk 'NR==2 {print $4}') free"; }
  if [ ! -f "$ROOT/.runtime-done" ]; then
    rm -rf "$R" "$ROOT/work/sim"
    # 1. the runtime: its Restore dmg streamed to disk once, unpacked (SampleContent left out), the dmg dropped, the dyld_sim cache patched once
    dfs start
    ZZ=$ROOT/bin/7zz sh "$DU/fetchsim.sh" "$ROOT/work" "$ASSET" "$DMG"
    dfs "runtime unpacked and patched"
    rm -f "$ROOT/work/runtime-$DMG"
    rt=$(ls -d "$ROOT"/work/sim/Library/Developer/CoreSimulator/Profiles/Runtimes/*.simruntime/Contents/Resources/RuntimeRoot)
    [ "$(echo "$rt" | wc -l)" -eq 1 ] && [ -f "$rt/System/Library/CoreServices/SystemVersion.plist" ] || { echo "simroot: no single RuntimeRoot in $ROOT/work/sim" >&2; exit 1; }
    mkdir -p "$R"; mv "$rt" "$R/RuntimeRoot"; rm -rf "$ROOT/work/sim"
    : > "$ROOT/.runtime-done"
  fi
  # 2. the iPhoneSimulator platform's test frameworks of Xcode 27.1, with their Swift modules (sim-developer.txt)
  rm -rf "$R/Developer"
  sed -e "s#\$ROOT#$R#g" -e "s#/Applications/Xcode_27\.app/#/Applications/$APP/#g" "$DU/root/sim-developer.txt" | SYSVOL_NAME=Data timeout 21600 python3 -I "$DU/sysvol.py" many
  for f in Library/Frameworks/XCTest.framework Library/Frameworks/Testing.framework usr/lib/XCTest.swiftmodule Library/Xcode/Agents/xctest; do
    [ -e "$R/Developer/$f" ] || { echo "simroot: $f missing in $R/Developer" >&2; exit 1; }
  done
  dfs "test frameworks fetched"
  printf 'key %s\npin %s\napp %s\nruntime iOS %s (%s)\n' "$(key)" "$DXROOT_PIN" "$APP" "$SIMVER" "$SIMBUILD" > "$R/.inix-simroot"
  du -sh "$R" "$R/$CACHE" "$R/Developer"
  rm -rf "$ROOT/dl" "$ROOT/deps-src" "$ROOT/work" "$ROOT/source-cache" ;;
size)
  mkdir -p "$ROOT/size"; layers "$ROOT/size"; ls -l "$ROOT/size"; rm -rf "$ROOT/size" ;;
push)
  [ -f "$R/.inix-simroot" ] && grep -q "^key $(key)\$" "$R/.inix-simroot" || { echo "simroot: $R is not a built root of key $(key)" >&2; exit 1; }
  mkdir -p "$ROOT/push"; layers "$ROOT/push"; ls -l "$ROOT/push"
  (cd "$ROOT/push" && oras push --plain-http "$(REF)" "cache.tar.zst:$LT" "runtime.tar.zst:$LT")
  rm -rf "$ROOT/push" ;;
pull)
  K=$(key); C=${INIX_SIMROOT_CACHE:-/var/cache/ci-pkg/inix-simroot}
  { mkdir -p "$C" 2>/dev/null && [ -w "$C" ]; } || { C=$ROOT/cache; mkdir -p "$C"; }
  D=$C/$K
  if [ ! -f "$D/.ready" ]; then
    exec 9>"$C/.lock"
    flock -w 5400 9 || { echo "simroot: $C/.lock held for 90 minutes" >&2; exit 1; }
    if [ ! -f "$D/.ready" ]; then
      t=$(tag) || { echo "simroot: no ci/$NAME:0.0.0-$K or :$K in $REG; its CI build (consumer-setup.yml, job dxinputs) has not run for this iNIX ref" >&2; exit 1; }
      echo "simroot: unpacking ci/$NAME:$t into $D" >&2
      oras manifest fetch --plain-http "$REG/ci/$NAME:$t" > "$C/.manifest.json"
      rm -rf "$D.tmp"; mkdir -p "$D.tmp/root"
      for l in $(python3 -I -c 'import json, sys; print(" ".join(x["digest"] for x in json.load(open(sys.argv[1]))["layers"]))' "$C/.manifest.json"); do
        n=0
        while :; do
          # the stream is hashed beside the unpack (a fifo into sha256sum), so a short or mixed read (the replica shim falls back to the primary) is caught
          rm -f "$C/.fifo"; mkfifo "$C/.fifo"; sha256sum < "$C/.fifo" > "$C/.sum" &
          ok=1; oras blob fetch --plain-http --output - "$REG/ci/$NAME@$l" | tee "$C/.fifo" | zstd -dc | tar -xf - -C "$D.tmp/root" || ok=
          wait
          [ -n "$ok" ] && [ "sha256:$(cut -d' ' -f1 "$C/.sum")" = "$l" ] && break
          n=$((n + 1)); [ $n -lt 3 ] || { echo "simroot: layer $l failed 3 times" >&2; exit 1; }
          echo "simroot: layer $l short or corrupt, again" >&2
        done
      done
      rm -f "$C/.fifo" "$C/.sum" "$C/.manifest.json"
      grep -q "^key $K\$" "$D.tmp/root/.inix-simroot" || { echo "simroot: the unpacked root is not of key $K" >&2; exit 1; }
      find "$D.tmp/root" -type f -perm /222 -exec chmod a-w {} +
      : > "$D.tmp/.ready"; mv "$D.tmp" "$D"
      # keep the 2 newest other roots of this node; a root unused for 3 days goes
      for o in $(ls -dt "$C"/*/.ready 2>/dev/null | sed 's#/\.ready$##' | grep -v "^$D\$" | tail -n +3; find "$C" -mindepth 2 -maxdepth 2 -name .ready -mtime +3 | sed 's#/\.ready$##' | grep -v "^$D\$"); do
        echo "simroot: pruning $o" >&2; chmod -R u+w "$o" 2>/dev/null || true; rm -rf "$o"
      done
    fi
    exec 9>&-
  fi
  touch "$D/.ready"; echo "$D/root" ;;
*) sed -n 2,20p "$0"; exit 2 ;;
esac
