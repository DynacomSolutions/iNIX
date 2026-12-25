#!/bin/sh
# 10.INIX-760: the consumer Darwin root that dxrun serves to a Linux-built aarch64-apple-darwin program in a k3s pod (DXROOT), as one registry artefact of
# two zstd tar layers, keyed by a hash of every script and list that shapes it. Built only from the public Cirrus image, no Apple login, no disk reassembly.
# Usage: dxroot-inputs.sh key | exists | build | push | pull | env | size     (ROOT = $INIX_DXROOT_ROOT, default $CI_SCRATCH/dxroot-inputs, else /tmp/ci/dxroot-inputs)
#   build  (14.INIX-814: the cryptex trees of root/cryptex.txt, WebKit's XPC services, come from the same os.dmg through mkroot.py cryptex)
#   build  ROOT/root from the Xcode 27.1 Cirrus image (macOS 26.6 cryptex, the same as the 27.0 image's): the arm64e dyld shared cache of the cryptex
#          os.dmg (scripts/sdk/dyldcache.py os-dmg, streamed), decompressed, patched, PAC removed and pre-bound (scripts/darwinuser/mkroot.py extract, patch,
#          unpac, prebind), then dyld, the system resources and daemons of scripts/darwinuser/root/system.txt and the XCTest runtime part of Xcode
#          (root/consumer-data.txt) through fetchroot.sh. Xcode's tool frameworks (2.5 GB, the ibtool/actool lanes) are left out.
#   push   ROOT/root as two layers: dyld.tar.zst (System/Library/dyld, the 5.5 GB cache) and system.tar.zst (the rest)
#   pull   the root into a per-node cache, INIX_DXROOT_CACHE (default /var/cache/ci-pkg/inix-dxroot, the org pool's hostPath, else ROOT/cache): each
#          layer streamed from the registry through zstd into tar, its digest checked on the way, nothing compressed kept on disk. One unpack per node
#          and key (flock); later jobs on the node reuse it. Files are made read-only (several jobs share them). Prints the root's path.
#   env    exports DXROOT for the pulled root
#   size   (host) the two layers' compressed sizes of a built ROOT/root, without pushing
# Apple's binaries stay in the private cluster registry; nothing Apple-made is committed (owner-accepted risk, docs/research/inix-596-darwin-userland.md).
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); DU=$REPO/scripts/darwinuser; SDK=$REPO/scripts/sdk
ROOT=${INIX_DXROOT_ROOT:-${CI_SCRATCH:-/tmp/ci}/dxroot-inputs}; NAME=inix-dxroot-inputs; R=$ROOT/root
. "$HERE/common.sh"
# CPUs the pod may use: the cgroup quota (cpu.max), not nproc, which counts the node's
ncpu() { n=$(nproc); q=$(cat /sys/fs/cgroup/cpu.max 2>/dev/null || echo max); case $q in max*) ;; *) c=$(( (${q% *} + ${q#* } - 1) / ${q#* } )); [ "$c" -ge "$n" ] || n=$c ;; esac; echo "$n"; }
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LZFSE_URL=https://github.com/lzfse/lzfse/archive/refs/tags/lzfse-1.0.tar.gz
LZFSE_SHA=cf85f373f09e9177c0b21dbfbb427efaedc02d035d2aade65eb58a3cbf9ad267
export DXROOT_PIN=xcode-27.1-cirrus DXROOT_APP=Xcode_27.1.app
LT=application/vnd.inix.dxroot.layer.v1.tar+zstd
key() {
  { hash_recipe_files "$SELF" "$HERE/common.sh"
    cat "$HERE/pip-fsapfs.txt" "$HERE/numpy-requirements.txt" "$DU/fetchroot.sh" "$DU/mkroot.py" "$DU/sysvol.py" "$DU/cryptex_check.sh" "$DU/root/system.txt" "$DU/root/cryptex.txt" \
      "$DU/root/consumer-data.txt" "$SDK/dyldcache.py" "$SDK/lazy_sdks.py" "$SDK/apfs_extract.py" "$SDK/tart_reassemble.py" "$SDK/xcode_images.py"; } | sha256sum | cut -c1-32
}
# the tag a consumer reads: 0.0.0-KEY (kept by retention once main's run protects it) before KEY
tag() { for t in "0.0.0-$(key)" "$(key)"; do oras manifest fetch --plain-http "$REG/ci/$NAME:$t" >/dev/null 2>&1 && { echo "$t"; return 0; }; done; return 1; }
layers() { tar -C "$R" -cf - System/Library/dyld | zstd -q -T0 -3 > "$1/dyld.tar.zst"; tar -C "$R" --exclude=./System/Library/dyld -cf - . | zstd -q -T0 -3 > "$1/system.tar.zst"; }

case "${1:-}" in
key) key ;;
exists) tag >/dev/null ;;
env) echo "export DXROOT='$(sh "$SELF" pull)'" ;;
build)
  mkdir -p "$ROOT/dl" "$ROOT/deps-src" "$ROOT/work"
  # 13.INIX-905: registry cache of the pinned Cirrus image layers (scripts/sdk/source_cache.py). A cold build read 7.1 GB in 6.3 minutes from the public source.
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
    get "$LZFSE_URL" "$LZFSE_SHA" "$ROOT/dl/lzfse.tgz"; untar "$ROOT/dl/lzfse.tgz" "$ROOT/deps-src"; mkdir -p "$ROOT/lib"
    gcc -O2 -shared -fPIC -o "$ROOT/lib/liblzfse.so" $(ls "$ROOT"/deps-src/lzfse-lzfse-1.0/src/*.c | grep -v lzfse_main)
  fi
  export INIX_LIBLZFSE=$ROOT/lib/liblzfse.so
  J=$(ncpu); [ "$J" -le 16 ] || J=16
  # 14.INIX-814: the os.dmg of both steps below: streamed once, dropped after the last of them
  getdmg() { [ -f "$ROOT/work/os.dmg" ] || { timeout 7200 python3 -I "$SDK/dyldcache.py" os-dmg "$ROOT/work/os.dmg.part"; mv "$ROOT/work/os.dmg.part" "$ROOT/work/os.dmg"; }; }
  if [ ! -f "$ROOT/.cache-done" ]; then
    rm -rf "$R"
    # 1. the shared cache: the 7 GB os.dmg streamed to disk once, the arm64e cache files decompressed out of it
    getdmg
    timeout 7200 python3 -I "$DU/mkroot.py" extract "$ROOT/work/os.dmg" "$R" "$J"
    # 14.INIX-814 G2: the cryptex's real executables (WebKit's XPC services) from the same dmg, which is dropped after it
    timeout 7200 python3 -I "$DU/mkroot.py" cryptex "$ROOT/work/os.dmg" "$R" "$DU/root/cryptex.txt"
    : > "$R/.cryptex-done"; rm -f "$ROOT/work/os.dmg"
    # patch is not idempotent: it runs once on the fresh extract, which .cache-done records
    for s in patch unpac prebind jitperm; do echo "mkroot $s"; timeout 7200 python3 -I "$DU/mkroot.py" "$s" "$R"; done
    : > "$ROOT/.cache-done"
  fi
  # 14.INIX-814 G10: a root of an earlier run gets the JIT write-protect rewrite on its own (idempotent; the marker is written after the last hit)
  [ -f "$R/System/Library/dyld/.inix-jitperm" ] || timeout 7200 python3 -I "$DU/mkroot.py" jitperm "$R"
  # a root of an earlier run (.cache-done, no .cryptex-done) gets the cryptex tree on its own: the cache files are patched and stay as they are
  if [ ! -f "$R/.cryptex-done" ]; then
    getdmg
    timeout 7200 python3 -I "$DU/mkroot.py" cryptex "$ROOT/work/os.dmg" "$R" "$DU/root/cryptex.txt"
    : > "$R/.cryptex-done"; rm -f "$ROOT/work/os.dmg"
  fi
  # 2. dyld, system resources and daemons (system.txt), the XCTest runtime (consumer-data.txt); the layer cache keeps each image layer downloaded once
  INIX_LAYER_CACHE=$ROOT/layers DXROOT_DATA=consumer-data.txt sh "$DU/fetchroot.sh" "$R" "$ROOT/work"
  # mo-12zzrk: macOS sealed-volume relative symlinks for MobileDevice.framework and Mercury.framework
  mkdir -p "$R/System/Library/PrivateFrameworks"
  for fw in MobileDevice.framework Mercury.framework; do
    link="$R/System/Library/PrivateFrameworks/$fw"
    target="../../../Library/Apple/System/Library/PrivateFrameworks/$fw"
    if [ -L "$link" ] || [ -e "$link" ]; then rm -rf "$link"; fi
    ln -s "$target" "$link"
  done
  for p in \
    "$R/Library/Apple/System/Library/PrivateFrameworks/MobileDevice.framework/Versions/A/MobileDevice" \
    "$R/System/Library/PrivateFrameworks/MobileDevice.framework/Versions/A/MobileDevice" \
    "$R/Library/Apple/System/Library/PrivateFrameworks/Mercury.framework/Versions/A/Mercury" \
    "$R/System/Library/PrivateFrameworks/Mercury.framework/Versions/A/Mercury"; do
    [ -f "$p" ] && [ -s "$p" ] || { echo "dxroot: missing or empty $p" >&2; exit 1; }
  done
  # 10.INIX-753: securityd (darwin-run's session, scripts/darwinuser/session.sh) makes its per-session message files in /private/var/db/mds/messages;
  # without the folder its mkdir reaches the host's /var/db and it stops on a SIGSEGV (as 12.INIX-707 found). Writable by every job of the node.
  mkdir -p "$R/var/db/mds/messages"; chmod 1777 "$R/var/db/mds/messages"
  # 10.INIX-753: the root runs darwin-run's macOS session (securityd and security present and executable); a root that cannot is not pushed
  sh "$DU/session.sh" check "$R"
  # 14.INIX-814 G2: WebKit's XPC services are in the root; a root without them is not pushed
  sh "$DU/cryptex_check.sh" "$R"
  printf 'key %s\npin %s\napp %s\n' "$(key)" "$DXROOT_PIN" "$DXROOT_APP" > "$R/.inix-dxroot"
  du -sh "$R" "$R/System/Library/dyld"
  rm -rf "$ROOT/dl" "$ROOT/deps-src" "$ROOT/layers" "$ROOT/work" "$ROOT/source-cache" ;;
size)
  mkdir -p "$ROOT/size"; layers "$ROOT/size"; ls -l "$ROOT/size"; rm -rf "$ROOT/size" ;;
push)
  [ -f "$R/.inix-dxroot" ] && grep -q "^key $(key)\$" "$R/.inix-dxroot" || { echo "dxroot: $R is not a built root of key $(key)" >&2; exit 1; }
  mkdir -p "$ROOT/push"; layers "$ROOT/push"; ls -l "$ROOT/push"
  (cd "$ROOT/push" && oras push --plain-http "$(REF)" "dyld.tar.zst:$LT" "system.tar.zst:$LT")
  rm -rf "$ROOT/push" ;;
pull)
  K=$(key); C=${INIX_DXROOT_CACHE:-/var/cache/ci-pkg/inix-dxroot}
  { mkdir -p "$C" 2>/dev/null && [ -w "$C" ]; } || { C=$ROOT/cache; mkdir -p "$C"; }
  D=$C/$K
  if [ ! -f "$D/.ready" ]; then
    exec 9>"$C/.lock"
    flock -w 5400 9 || { echo "dxroot: $C/.lock held for 90 minutes" >&2; exit 1; }
    if [ ! -f "$D/.ready" ]; then
      t=$(tag) || { echo "dxroot: no ci/$NAME:0.0.0-$K or :$K in $REG; its CI build (consumer-setup.yml, job dxroot) has not run for this iNIX ref" >&2; exit 1; }
      echo "dxroot: unpacking ci/$NAME:$t into $D" >&2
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
          n=$((n + 1)); [ $n -lt 3 ] || { echo "dxroot: layer $l failed 3 times" >&2; exit 1; }
          echo "dxroot: layer $l short or corrupt, again" >&2
        done
      done
      rm -f "$C/.fifo" "$C/.sum" "$C/.manifest.json"
      grep -q "^key $K\$" "$D.tmp/root/.inix-dxroot" || { echo "dxroot: the unpacked root is not of key $K" >&2; exit 1; }
      find "$D.tmp/root" -type f -perm /222 -exec chmod a-w {} +
      : > "$D.tmp/.ready"; mv "$D.tmp" "$D"
      # keep the 2 newest other roots of this node; a root unused for 3 days goes
      for o in $(ls -dt "$C"/*/.ready 2>/dev/null | sed 's#/\.ready$##' | grep -v "^$D\$" | tail -n +3; find "$C" -mindepth 2 -maxdepth 2 -name .ready -mtime +3 | sed 's#/\.ready$##' | grep -v "^$D\$"); do
        echo "dxroot: pruning $o" >&2; chmod -R u+w "$o" 2>/dev/null || true; rm -rf "$o"
      done
    fi
    exec 9>&-
  fi
  # 10.INIX-753: as after build; a node's root unpacked by an older pull is checked too, so setup fails here, not a consumer's keychain tests
  sh "$DU/session.sh" check "$D/root" >&2
  sh "$DU/cryptex_check.sh" "$D/root"
  touch "$D/.ready"; echo "$D/root" ;;
*) sed -n 2,15p "$0"; exit 2 ;;
esac
