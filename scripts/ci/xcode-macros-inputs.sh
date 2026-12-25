#!/bin/sh
# 10.INIX-893: the Apple macros plugin (scripts/apple-macros, apple-macros-expand556) as a registry-cached binary, so no CI run compiles swift-syntax 604.0.0 from source.
# Usage: xcode-macros-inputs.sh key | exists | build | push | pull | env      (ROOT = $INIX_MACROS_ROOT, default $CI_SCRATCH/xcode-macros-inputs, else /tmp/ci/xcode-macros-inputs)
#   key     a hash of every file the build reads (Package.swift, Package.resolved, Sources/**), the Swift toolchain pin below, this script and common.sh
#   exists  exit 0 if the binary for the key is in the cluster registry
#   build   `swift build -c release` with the Swift 6.4.1 of the xcode-inputs bundle (pulled first when the inputs job has not unpacked it). Never fails: see below
#   push    pack ROOT/out/AppleMacrosPlugin as one OCI artefact tagged with the key. Never fails
#   pull    restore it. Never fails
#   env     print the export of INIX_MACROS_PLUGIN, only when the binary is there
# The name sorts after xcode-inputs.sh, so the `inputs` job has built or found the Swift toolchain bundle before this recipe runs.
# A failed build, push or pull is a warning, not an error: ci556.sh builds the plugin itself when INIX_MACROS_PLUGIN is unset, so the cell still runs and shows a real compile error.
# The cell and the build use the same Swift tree path (xcode-inputs ROOT), so the rpath of the binary is the same in both.
set -u
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
ROOT=${INIX_MACROS_ROOT:-${CI_SCRATCH:-/tmp/ci}/xcode-macros-inputs}; NAME=inix-macros-plugin
SRC=${INIX_MACROS_SRC:-$REPO/scripts/apple-macros}   # INIX_MACROS_SRC exists for scripts/ci/selftest_macros_key.py only
XROOT=${INIX_XCODE_ROOT:-${CI_SCRATCH:-/tmp/ci}/xcode-inputs}
# the Swift toolchain identity: read from xcode-inputs.sh (its SWIFT_URL and SWIFT_SHA lines), never copied, so a Swift bump there changes this key and this path.
# INIX_XCODE_INPUTS_SH exists for scripts/ci/selftest_macros_key.py only.
XIN=${INIX_XCODE_INPUTS_SH:-$HERE/xcode-inputs.sh}
SWIFT_LINES=$(grep -E '^SWIFT_(URL|SHA)=' "$XIN")
SWIFT_URL=$(echo "$SWIFT_LINES" | sed -n 's/^SWIFT_URL=//p'); SWIFT_TAR=${SWIFT_URL##*/}; SWIFT_TREE=${SWIFT_TAR%.tar.gz}   # swift-6.4.1-RELEASE-ubuntu24.04
SWIFT_VER=$(echo "$SWIFT_TREE" | sed 's/^swift-\(.*\)-RELEASE.*/\1/')
[ -n "$SWIFT_LINES" ] && [ -n "$SWIFT_VER" ] || { echo "macros plugin: no SWIFT_URL and SWIFT_SHA in $XIN" >&2; exit 1; }
SW=$XROOT/downloads/swift-$SWIFT_VER/$SWIFT_TREE/usr
. "$HERE/common.sh"

key() {
  { echo "$SWIFT_LINES"; hash_recipe_files "$SELF" "$HERE/common.sh"
    (cd "$SRC" && find Package.swift Package.resolved Sources -type f -not -path '*/.build/*' | LC_ALL=C sort | while IFS= read -r f; do echo "$f"; cat "$f"; done); } | sha256sum | cut -c1-32
}

case "${1:-}" in
key) key ;;
exists) exists ;;
env) [ -x "$ROOT/out/AppleMacrosPlugin" ] && echo "export INIX_MACROS_PLUGIN='$ROOT/out/AppleMacrosPlugin'"; exit 0 ;;
build)
  if [ ! -x "$SW/bin/swift" ]; then sh "$HERE/xcode-inputs.sh" pull || { echo "macros plugin: no Swift toolchain, build skipped" >&2; exit 0; }; fi
  rm -rf "$ROOT/plugin" "$ROOT/out"; mkdir -p "$ROOT/out"
  if "$SW/bin/swift" build -c release --package-path "$SRC" --scratch-path "$ROOT/plugin" > "$ROOT/plugin.log" 2>&1 && cp "$ROOT/plugin/release/AppleMacrosPlugin" "$ROOT/out/AppleMacrosPlugin"; then
    echo "macros plugin built"
  else
    tail -30 "$ROOT/plugin.log" >&2; echo "macros plugin: build failed, the cell builds it again" >&2; rm -rf "$ROOT/out"
  fi
  rm -rf "$ROOT/plugin"; exit 0 ;;
push)
  [ -x "$ROOT/out/AppleMacrosPlugin" ] || { echo "macros plugin: nothing to push" >&2; exit 0; }
  # pack_push ends with rm, so its status says nothing: ask the registry instead
  pack_push application/vnd.inix.macros-plugin.v1.tar+gzip out
  exists 2>/dev/null || echo "macros plugin: WARNING push failed, the next run builds it again" >&2
  exit 0 ;;
pull)
  rm -rf "$ROOT/out"; pull_unpack
  [ -x "$ROOT/out/AppleMacrosPlugin" ] || echo "macros plugin: WARNING pull failed, the cell builds it" >&2
  exit 0 ;;
*) sed -n 2,9p "$0"; exit 2 ;;
esac
