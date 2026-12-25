#!/bin/sh
# 4.INIX-600: the pinned sources of the native TextureConverter (scripts/texture-native/PINS: NVTT, ISPC Texture Compressor, astcenc, etc2comp and the ISPC release) as one registry artefact keyed
# by a hash of PINS and fetch.sh, so the `texture-oracle` job builds tc27 without reaching github.com, gitlab or the ISPC mirror.
# Usage: texture-inputs.sh key | exists | build | push | pull | env      (ROOT = $INIX_TEXTURE_ROOT, default $CI_SCRATCH/texture-inputs, else /tmp/ci/texture-inputs)
#   build  scripts/texture-native/fetch.sh into ROOT/src (the one step that needs the network; run on a cache miss only)
#   pull   unpack the artefact into ROOT
#   env    exports INIX_TC27_SRC (ci_oracle.py then skips fetch.sh)
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
ROOT=${INIX_TEXTURE_ROOT:-${CI_SCRATCH:-/tmp/ci}/texture-inputs}; NAME=inix-texture-inputs
. "$HERE/common.sh"
key() { { hash_recipe_files "$SELF" "$HERE/common.sh"; cat "$REPO/scripts/texture-native/PINS" "$REPO/scripts/texture-native/fetch.sh"; } | sha256sum | cut -c1-32; }
case "${1:-}" in
key) key ;;
exists) exists ;;
build) rm -rf "$ROOT/src"; mkdir -p "$ROOT"; sh "$REPO/scripts/texture-native/fetch.sh" "$ROOT/src"; find "$ROOT/src" -name .git -prune -exec rm -rf {} + ;;
push) pack_push application/vnd.inix.texture-inputs.v1.tar+gzip src ;;
pull) pull_unpack ;;
env) echo "export INIX_TC27_SRC='$ROOT/src'" ;;
*) echo "usage: texture-inputs.sh key|exists|build|push|pull|env" >&2; exit 2 ;;
esac
