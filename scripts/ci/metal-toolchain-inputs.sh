#!/bin/sh
# mo-12zzrk: Apple Metal.xctoolchain (usr/bin/metal, usr/bin/metallib and support files) from the pinned public Cirrus Xcode 27.1 image,
# as one content-addressed OCI registry artefact keyed by a hash of the recipe and extractor scripts.
# Usage: metal-toolchain-inputs.sh key | exists | build | push | pull [DEST] | env [DEST]
#   (ROOT = $INIX_METAL_TOOLCHAIN_ROOT, default $CI_SCRATCH/metal-toolchain-inputs, else /tmp/ci/metal-toolchain-inputs)
#   build  stream the MetalToolchain Restore dmg from the Data volume (sysvol_stream.py + liblzfse.so + pinned 7zz) and extract Metal.xctoolchain
#          into ROOT/metal-toolchain with BUILDINFO recording SHA-256 of usr/bin/metal and usr/bin/metallib
#   push   pack ROOT/metal-toolchain and push to ci/inix-metal-toolchain:KEY
#   pull   restore metal-toolchain/ to DEST (default ROOT/metal-toolchain) and verify usr/bin/metal and usr/bin/metallib against BUILDINFO
#   env    exports INIX_METAL_TOOLCHAIN for DEST
# Apple's binaries stay in the private cluster registry; nothing Apple-made is committed.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); DU=$REPO/scripts/darwinuser; SDK=$REPO/scripts/sdk
ROOT=${INIX_METAL_TOOLCHAIN_ROOT:-${CI_SCRATCH:-/tmp/ci}/metal-toolchain-inputs}; NAME=inix-metal-toolchain
. "$HERE/common.sh"
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LZFSE_URL=https://github.com/lzfse/lzfse/archive/refs/tags/lzfse-1.0.tar.gz
LZFSE_SHA=cf85f373f09e9177c0b21dbfbb427efaedc02d035d2aade65eb58a3cbf9ad267
ZZ_URL=https://github.com/ip7z/7zip/releases/download/26.04/7z2604-linux-x64.tar.xz
ZZ_SHA=fc0327ba27e89bd086cf426dff17d77de582953cdbbc10a6576540a06853ffcd
export DXROOT_PIN=xcode-27.1-cirrus
ASSET_DMG=/System/Library/AssetsV2/com_apple_MobileAsset_MetalToolchain/389a215aea89fda945178f9fb8bcdc6aa0e20570.asset/AssetData/Restore/022-20184-410.dmg
key() {
  { hash_recipe_files "$SELF" "$HERE/common.sh"
    cat "$HERE/pip-fsapfs.txt" "$DU/sysvol.py" "$DU/sysvol_stream.py" \
      "$SDK/lazy_sdks.py" "$SDK/apfs_extract.py" "$SDK/tart_reassemble.py" "$SDK/xcode_images.py"; } | sha256sum | cut -c1-32
}
dest() { echo "${1:-$ROOT/metal-toolchain}"; }
# the tag a consumer reads: 0.0.0-KEY (kept by retention once main's run protects it) before KEY
tag() { need_reg; for t in "0.0.0-$(key)" "$(key)"; do oras manifest fetch --plain-http "$REG/ci/$NAME:$t" >/dev/null 2>&1 && { echo "$t"; return 0; }; done; return 1; }

case "${1:-}" in
key) key ;;
exists) tag >/dev/null ;;
env) D=$(dest "${2:-}"); echo "export INIX_METAL_TOOLCHAIN='$D'" ;;
build)
  mkdir -p "$ROOT/dl" "$ROOT/deps-src" "$ROOT/work" "$ROOT/lib" "$ROOT/bin"
  oras version >/dev/null 2>&1 || true
  [ ! -x "$ROOT/bin/oras" ] || export INIX_SOURCE_CACHE_ORAS="$ROOT/bin/oras" INIX_SOURCE_CACHE_REF="$REG/ci/inix-source-cache" INIX_SOURCE_CACHE_TMP="$ROOT/source-cache"
  python3 -m pip --version >/dev/null 2>&1 || { get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-fsapfs.txt"
  export INIX_PYDEPS="$ROOT/pydeps"
  if [ ! -f "$ROOT/lib/liblzfse.so" ]; then
    get "$LZFSE_URL" "$LZFSE_SHA" "$ROOT/dl/lzfse.tgz"; untar "$ROOT/dl/lzfse.tgz" "$ROOT/deps-src"
    gcc -O2 -shared -fPIC -o "$ROOT/lib/liblzfse.so" $(ls "$ROOT"/deps-src/lzfse-lzfse-1.0/src/*.c | grep -v lzfse_main)
  fi
  export INIX_LIBLZFSE=$ROOT/lib/liblzfse.so
  [ -x "$ROOT/bin/7zz" ] || { get "$ZZ_URL" "$ZZ_SHA" "$ROOT/dl/7zip.tar.xz"; untar "$ROOT/dl/7zip.tar.xz" "$ROOT/deps-src/7zip"; cp "$ROOT/deps-src/7zip/7zz" "$ROOT/bin/7zz"; chmod +x "$ROOT/bin/7zz"; }
  unset INIX_LAYER_CACHE
  export SYSVOL_KEEP=16
  dmg=$ROOT/work/mt.dmg
  [ -s "$dmg" ] || SYSVOL_NAME=Data timeout 7200 python3 -I "$DU/sysvol_stream.py" "$ASSET_DMG" "$dmg"
  rm -rf "$ROOT/work/mt"; mkdir -p "$ROOT/work/mt"
  log=$ROOT/work/7zz-mt.log
  rc=0
  timeout 7200 "$ROOT/bin/7zz" x -y -snl "-o$ROOT/work/mt" "$dmg" > "$log" 2>&1 || rc=$?
  if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then
    echo "metal-toolchain: 7zz timed out or was killed (rc=$rc)" >&2; tail -n 30 "$log" >&2 || true; exit "$rc"
  fi
  python3 -I - "$ROOT/work/mt" "$log" "$rc" <<'PY'
import os, re, sys
root = os.path.realpath(sys.argv[1])
rc = int(sys.argv[3])
n = 0
unexpected = []
for line in open(sys.argv[2], errors="replace"):
    s = line.rstrip("\n")
    m = re.match(r"ERROR: Dangerous link path was ignored : (.*) : (\S.*)$", s)
    if m:
        p = os.path.normpath(os.path.join(root, m.group(1)))
        parent = os.path.realpath(os.path.dirname(p))
        if os.path.commonpath([root, parent]) != root:
            sys.exit(f"metal-toolchain: refusing link outside unpack root: {m.group(1)!r}")
        if os.path.isfile(p) and not os.path.islink(p) and not os.path.getsize(p):
            os.unlink(p)
        if not os.path.lexists(p):
            os.symlink(m.group(2), p)
            n += 1
    elif re.match(r"(System )?ERRORS?:|Open Errors:", s):
        unexpected.append(s)
if unexpected or rc not in (0, 2) or (rc != 0 and n == 0):
    for line in unexpected[:20]:
        print(line, file=sys.stderr)
    sys.exit(f"metal-toolchain: 7zz failed (rc={rc}, unexpected_errors={len(unexpected)}, dangerous_links={n})")
print("metal-toolchain: restored links:", n)
PY
  src=$ROOT/work/mt/Metal.xctoolchain
  [ -d "$src" ] || src=$(find "$ROOT/work/mt" -maxdepth 3 -type d -name Metal.xctoolchain | head -n 1)
  [ -n "$src" ] && [ -d "$src" ] || { echo "metal-toolchain: Metal.xctoolchain not found in $ROOT/work/mt" >&2; tail -n 30 "$log" >&2 || true; exit 1; }
  D=$ROOT/metal-toolchain; rm -rf "$D"; mv "$src" "$D"
  for f in usr/bin/metal usr/bin/metallib; do
    [ -f "$D/$f" ] && [ -x "$D/$f" ] || { echo "metal-toolchain: $D/$f is missing or not executable" >&2; exit 1; }
  done
  {
    echo "bin usr/bin/metal $(sha256sum "$D/usr/bin/metal" | cut -d' ' -f1)"
    echo "bin usr/bin/metallib $(sha256sum "$D/usr/bin/metallib" | cut -d' ' -f1)"
    echo "key $(key)"
  } > "$D/BUILDINFO"
  du -sh "$D"
  rm -rf "$ROOT/work" "$ROOT/dl" "$ROOT/deps-src" "$ROOT/source-cache" ;;
push)
  D=$ROOT/metal-toolchain
  [ -f "$D/BUILDINFO" ] && grep -q "^key $(key)\$" "$D/BUILDINFO" || { echo "metal-toolchain: $D is not a built toolchain of key $(key)" >&2; exit 1; }
  pack_push application/vnd.inix.metal-toolchain.v1.tar+gzip metal-toolchain ;;
pull)
  D=$(dest "${2:-}")
  K=$(key)
  if [ -d "$D" ] && [ ! -f "$D/BUILDINFO" ] && [ -n "$(ls -A "$D" 2>/dev/null)" ]; then
    echo "metal-toolchain: refusing to overwrite non-empty $D without BUILDINFO" >&2; exit 1
  fi
  if [ ! -x "$D/usr/bin/metal" ] || [ ! -x "$D/usr/bin/metallib" ] || ! grep -q "^key $K\$" "$D/BUILDINFO" 2>/dev/null; then
    t=$(tag) || { echo "metal-toolchain: no ci/$NAME:0.0.0-$K or :$K in $REG" >&2; exit 1; }
    mkdir -p "$ROOT/pull"; oras pull --plain-http "$REG/ci/$NAME:$t" -o "$ROOT/pull" >&2
    rm -rf "$D.new"; mkdir -p "$D.new"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$D.new"; rm -rf "$ROOT/pull"
    if [ ! -f "$D.new/metal-toolchain/BUILDINFO" ] || ! grep -q "^key $K\$" "$D.new/metal-toolchain/BUILDINFO"; then
      rm -rf "$D.new"
      echo "metal-toolchain: unpacked bundle does not match key $K" >&2; exit 1
    fi
    rm -rf "$D"; mv "$D.new/metal-toolchain" "$D"; rm -rf "$D.new"
  fi
  for f in usr/bin/metal usr/bin/metallib; do
    want=$(awk -v n="$f" '$1 == "bin" && $2 == n {print $3}' "$D/BUILDINFO")
    [ -n "$want" ] && [ "$(sha256sum "$D/$f" | cut -d' ' -f1)" = "$want" ] || { echo "metal-toolchain: $f does not match BUILDINFO" >&2; exit 1; }
  done ;;
*) sed -n 2,10p "$0"; exit 2 ;;
esac
