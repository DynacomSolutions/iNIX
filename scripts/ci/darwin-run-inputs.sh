#!/bin/sh
# mo-12zzrk: prebuilt darwin-run bundle (bin/darwin-run, bin/dxrun, bin/darwin-session, lib/lshost-macos, lib/wshost-macos)
# as one content-addressed OCI registry artefact keyed by a hash of the recipe, dxrun/session/host sources and xcode-inputs key.
# Usage: darwin-run-inputs.sh key | exists | build | push | pull [DEST] | env [DEST]
#   (ROOT = $INIX_DARWIN_RUN_ROOT, default $CI_SCRATCH/darwin-run-inputs, else /tmp/ci/darwin-run-inputs)
#   build  compile dxrun, lshost-macos and wshost-macos using INIX_CLANG and INIX_SDK_MACOSX, copy run.sh and session.sh,
#          and write ROOT/darwin-run/BUILDINFO with SHA-256 of all 5 files and the key
#   push   pack ROOT/darwin-run and push to ci/inix-darwin-run:KEY
#   pull   restore darwin-run/ to DEST (default ROOT/darwin-run) and verify all 5 files against BUILDINFO
#   env    exports INIX_DARWIN_RUN, DXRUN, INIX_DXRUN, INIX_DARWIN_SESSION, INIX_LSHOST_MACOS, INIX_WSHOST_MACOS and DXRUN_NO_SCOPE=1
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); DU=$REPO/scripts/darwinuser
ROOT=${INIX_DARWIN_RUN_ROOT:-${CI_SCRATCH:-/tmp/ci}/darwin-run-inputs}; NAME=inix-darwin-run
. "$HERE/common.sh"
key() {
  { hash_recipe_files "$SELF" "$HERE/common.sh"
    sh "$HERE/xcode-inputs.sh" key
    cat "$DU/run.sh" "$DU/session.sh" "$DU/build.sh" "$DU/simfb/cadence.h" \
      "$DU/fixtures/lshost.c" "$DU/ws752/wshost.c" "$DU/ws752/wsdata.h" "$DU/ws752/wstxn.h" \
      "$DU/dxrun/start.S" $(ls "$DU"/dxrun/*.c "$DU"/dxrun/*.h | LC_ALL=C sort); } | sha256sum | cut -c1-32
}
dest() { echo "${1:-$ROOT/darwin-run}"; }
# the tag a consumer reads: 0.0.0-KEY (kept by retention once main's run protects it) before KEY
tag() { need_reg; for t in "0.0.0-$(key)" "$(key)"; do oras manifest fetch --plain-http "$REG/ci/$NAME:$t" >/dev/null 2>&1 && { echo "$t"; return 0; }; done; return 1; }

case "${1:-}" in
key) key ;;
exists) tag >/dev/null ;;
env)
  D=$(dest "${2:-}")
  echo "export INIX_DARWIN_RUN='$D/bin/darwin-run' DXRUN='$D/bin/dxrun' INIX_DXRUN='$D/bin/dxrun' INIX_DARWIN_SESSION='$D/bin/darwin-session' INIX_LSHOST_MACOS='$D/lib/lshost-macos' INIX_WSHOST_MACOS='$D/lib/wshost-macos' DXRUN_NO_SCOPE=1" ;;
build)
  : "${INIX_CLANG:?darwin-run-inputs: INIX_CLANG is not set}"
  : "${INIX_SDK_MACOSX:?darwin-run-inputs: INIX_SDK_MACOSX is not set}"
  D=$ROOT/darwin-run; rm -rf "$D"; mkdir -p "$D/bin" "$D/lib"
  cp "$DU/run.sh" "$D/bin/darwin-run"; chmod +x "$D/bin/darwin-run"
  CC="$INIX_CLANG" sh "$DU/build.sh" "$D/bin/dxrun"
  cp "$DU/session.sh" "$D/bin/darwin-session"; chmod +x "$D/bin/darwin-session"
  "$INIX_CLANG" --target=arm64-apple-macos15.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$D/lib/lshost-macos" "$DU/fixtures/lshost.c"
  "$INIX_CLANG" --target=arm64-apple-macos15.0 -isysroot "$INIX_SDK_MACOSX" -fuse-ld=lld -O1 -o "$D/lib/wshost-macos" "$DU/ws752/wshost.c"
  for f in bin/darwin-run bin/dxrun bin/darwin-session lib/lshost-macos lib/wshost-macos; do
    [ -f "$D/$f" ] && [ -x "$D/$f" ] || { echo "darwin-run-inputs: $D/$f is missing or not executable" >&2; exit 1; }
  done
  {
    for f in bin/darwin-run bin/dxrun bin/darwin-session lib/lshost-macos lib/wshost-macos; do
      echo "file $f $(sha256sum "$D/$f" | cut -d' ' -f1)"
    done
    echo "key $(key)"
  } > "$D/BUILDINFO" ;;
push)
  D=$ROOT/darwin-run
  [ -f "$D/BUILDINFO" ] && grep -q "^key $(key)\$" "$D/BUILDINFO" || { echo "darwin-run-inputs: $D is not a built bundle of key $(key)" >&2; exit 1; }
  pack_push application/vnd.inix.darwin-run.v1.tar+gzip darwin-run ;;
pull)
  D=$(dest "${2:-}")
  K=$(key)
  if [ -d "$D" ] && [ ! -f "$D/BUILDINFO" ] && [ -n "$(ls -A "$D" 2>/dev/null)" ]; then
    echo "darwin-run-inputs: refusing to overwrite non-empty $D without BUILDINFO" >&2; exit 1
  fi
  if [ ! -x "$D/bin/dxrun" ] || ! grep -q "^key $K\$" "$D/BUILDINFO" 2>/dev/null; then
    t=$(tag) || { echo "darwin-run-inputs: no ci/$NAME:0.0.0-$K or :$K in $REG" >&2; exit 1; }
    mkdir -p "$ROOT/pull"; oras pull --plain-http "$REG/ci/$NAME:$t" -o "$ROOT/pull" >&2
    rm -rf "$D.new"; mkdir -p "$D.new"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$D.new"; rm -rf "$ROOT/pull"
    if [ ! -f "$D.new/darwin-run/BUILDINFO" ] || ! grep -q "^key $K\$" "$D.new/darwin-run/BUILDINFO"; then
      rm -rf "$D.new"
      echo "darwin-run-inputs: unpacked bundle does not match key $K" >&2; exit 1
    fi
    rm -rf "$D"; mv "$D.new/darwin-run" "$D"; rm -rf "$D.new"
  fi
  for f in bin/darwin-run bin/dxrun bin/darwin-session lib/lshost-macos lib/wshost-macos; do
    want=$(awk -v n="$f" '$1 == "file" && $2 == n {print $3}' "$D/BUILDINFO")
    [ -n "$want" ] && [ "$(sha256sum "$D/$f" | cut -d' ' -f1)" = "$want" ] || { echo "darwin-run-inputs: $f does not match BUILDINFO" >&2; exit 1; }
  done ;;
*) sed -n 2,10p "$0"; exit 2 ;;
esac
