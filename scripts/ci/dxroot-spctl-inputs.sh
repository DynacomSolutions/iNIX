#!/bin/sh
# 10.INIX-929: the spctl add-on of the consumer Darwin root, as its own small registry artefact (syspolicyd, spctl, the Security and Keychains trees and the
# SystemPolicyConfiguration folder). Only the Tauri lane tauri2run reads it (scripts/tauri-apple/spctl929.py run --addon DIR), as an overlay on its private root.
# The shared consumer root (dxroot-inputs.sh) does not change, so its key, its node caches and every other lane stay as they are.
# Usage: dxroot-spctl-inputs.sh key | exists | build | push | pull      (ROOT = $INIX_DXSPCTL_ROOT, default $CI_SCRATCH/dxroot-spctl-inputs, else /tmp/ci/dxroot-spctl-inputs)
#   key    a hash of this recipe, common.sh, the two lists (root/spctl929.txt for the system volume, root/spctl929-data.txt for the Data volume), sysvol.py, its
#          stall bound, the pinned Python packages and the image pin. It does not read the key of the Darwin root.
#   build  read the two lists from the pinned public Cirrus image into ROOT/out (the same reader and pins as dxroot-inputs.sh). NEVER fails the job: a failed
#          build is a WARNING and no artefact, and the lane then reports PENDING (or a failure, once the Mac record exists).
#   push   ROOT/out as one OCI artefact tagged with the key. Never fails.
#   pull   ROOT/out from the registry. Exits 1 when there is no artefact for the key.
# Apple's binaries stay in the private cluster registry; nothing Apple-made is committed (owner-accepted risk, docs/research/inix-596-darwin-userland.md).
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); DU=$REPO/scripts/darwinuser
ROOT=${INIX_DXSPCTL_ROOT:-${CI_SCRATCH:-/tmp/ci}/dxroot-spctl-inputs}; NAME=inix-dxroot-spctl-inputs
. "$HERE/common.sh"
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LZFSE_URL=https://github.com/lzfse/lzfse/archive/refs/tags/lzfse-1.0.tar.gz
LZFSE_SHA=cf85f373f09e9177c0b21dbfbb427efaedc02d035d2aade65eb58a3cbf9ad267
# the pin of dxroot-inputs.sh (the same image); a change there is a deliberate change here too
export DXROOT_PIN=xcode-27.1-cirrus DXROOT_APP=Xcode_27.1.app
key() {
  { echo "pin $DXROOT_PIN $DXROOT_APP"
    hash_recipe_files "$SELF" "$HERE/common.sh"
    cat "$HERE/pip-fsapfs.txt" "$DU/sysvol.py" "$DU/stallbound.py" "$DU/root/spctl929.txt" "$DU/root/spctl929-data.txt"; } | sha256sum | cut -c1-32
}
# one list through sysvol.py many: $ROOT of the list is ROOT/out, and a stall of DXROOT_STALL s (default 900) or a ceiling of 1800 s stops it
pass() {  # LIST [VOLUME]
  sed -e "s#\$ROOT#$ROOT/out#g" "$DU/root/$1" | SYSVOL_NAME=${2:-Macintosh HD} python3 -I "$DU/stallbound.py" --stall "${DXROOT_STALL:-900}" --ceiling 1800 -- python3 -I "$DU/sysvol.py" many
}
want() { [ -f "$ROOT/out/usr/libexec/syspolicyd" ] && [ -f "$ROOT/out/usr/sbin/spctl" ] && [ -d "$ROOT/out/var/db/SystemPolicyConfiguration" ] && [ -d "$ROOT/out/System/Library/Security" ]; }

case "${1:-}" in
key) key ;;
exists) exists ;;
build)
  rm -rf "$ROOT/out"; mkdir -p "$ROOT/out" "$ROOT/dl" "$ROOT/deps-src" "$ROOT/work"
  set +e  # a subshell in an `if` or `||` list ignores set -e, so the status is read on its own
  (
    set -eu
    oras version >/dev/null 2>&1 || true
    [ ! -x "$ROOT/bin/oras" ] || export INIX_SOURCE_CACHE_ORAS="$ROOT/bin/oras" INIX_SOURCE_CACHE_REF="$REG/ci/inix-source-cache" INIX_SOURCE_CACHE_TMP="$ROOT/source-cache"
    python3 -m pip --version >/dev/null 2>&1 || { get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
    ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-fsapfs.txt"
    export INIX_PYDEPS="$ROOT/pydeps"
    get "$LZFSE_URL" "$LZFSE_SHA" "$ROOT/dl/lzfse.tgz"; untar "$ROOT/dl/lzfse.tgz" "$ROOT/deps-src"; mkdir -p "$ROOT/lib"
    gcc -O2 -shared -fPIC -o "$ROOT/lib/liblzfse.so" $(ls "$ROOT"/deps-src/lzfse-lzfse-1.0/src/*.c | grep -v lzfse_main)
    export INIX_LIBLZFSE=$ROOT/lib/liblzfse.so INIX_LAYER_CACHE=$ROOT/layers
    pass spctl929.txt
    pass spctl929-data.txt Data
    want
    printf 'key %s\npin %s\napp %s\n' "$(key)" "$DXROOT_PIN" "$DXROOT_APP" > "$ROOT/out/BUILDINFO"
  )
  rc=$?; set -e
  if [ "$rc" -eq 0 ]; then
    du -sh "$ROOT/out"
  else
    echo "dxroot-spctl: WARNING the add-on was not built: the Tauri lane reports its spctl step as PENDING" >&2; rm -rf "$ROOT/out"
  fi
  rm -rf "$ROOT/dl" "$ROOT/deps-src" "$ROOT/layers" "$ROOT/work" "$ROOT/source-cache" "$ROOT/lib" "$ROOT/pydeps"
  exit 0 ;;
push)
  [ -f "$ROOT/out/BUILDINFO" ] && grep -qx "key $(key)" "$ROOT/out/BUILDINFO" || { echo "dxroot-spctl: nothing to push (no built add-on of key $(key))" >&2; exit 0; }
  # pack_push ends with rm, so its status says nothing: ask the registry instead
  pack_push application/vnd.inix.dxroot-spctl.v1.tar+gzip out || true
  exists 2>/dev/null || echo "dxroot-spctl: WARNING push failed, the next run builds it again" >&2
  exit 0 ;;
pull)
  rm -rf "$ROOT/out"
  pull_unpack >&2 && [ -f "$ROOT/out/BUILDINFO" ] && grep -qx "key $(key)" "$ROOT/out/BUILDINFO" || { rm -rf "$ROOT/out" "$ROOT/pull"; echo "dxroot-spctl: no add-on for key $(key) in the registry" >&2; exit 1; }
  echo "$ROOT/out" ;;
*) sed -n 2,13p "$0"; exit 2 ;;
esac
