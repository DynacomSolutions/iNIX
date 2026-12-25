#!/bin/sh
# 9.INIX-687: the pinned clones of the xcodeproj corpus (examples/xcodeproj-corpus/pins.json, with the submodules each pin lists) as one registry artefact keyed
# by a hash of pins.json and corpus_clone.py, so the xcodeproj-corpus-compare cell reads them offline instead of `git fetch`-ing each pin from github.com
# (run 41913150065: exit 128 on Nuke). A new pin or a changed clone recipe is a new key, built once by the `inputs` job.
# Usage: corpus-inputs.sh key | exists | build | push | pull | env      (ROOT = $INIX_CORPUS_ROOT, default $CI_SCRATCH/corpus-inputs, else /tmp/ci/corpus-inputs)
#   build  corpus_clone.py every pin into ROOT/src (the one step that needs the network, with its bounded retry; run on a cache miss only)
#   pull   unpack the artefact into ROOT
#   env    exports INIX_CORPUS_SRC (ci_corpus.py then keeps every clone that is at its pin and fetches nothing)
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
ROOT=${INIX_CORPUS_ROOT:-${CI_SCRATCH:-/tmp/ci}/corpus-inputs}; NAME=inix-corpus-inputs
. "$HERE/common.sh"
key() { { hash_recipe_files "$SELF" "$HERE/common.sh"; cat "$REPO/examples/xcodeproj-corpus/pins.json" "$REPO/scripts/xcodeproj-ingest/corpus_clone.py"; } | sha256sum | cut -c1-32; }
case "${1:-}" in
key) key ;;
exists) exists ;;
build) rm -rf "$ROOT/src"; mkdir -p "$ROOT"; timeout 3600 python3 -I "$REPO/scripts/xcodeproj-ingest/corpus_clone.py" "$REPO/examples/xcodeproj-corpus/pins.json" "$ROOT/src" ;;
push) pack_push application/vnd.inix.corpus-inputs.v1.tar+gzip src ;;
pull) rm -rf "$ROOT/src"; pull_unpack ;;
env) echo "export INIX_CORPUS_SRC='$ROOT/src'" ;;
*) echo "usage: corpus-inputs.sh key|exists|build|push|pull|env" >&2; exit 2 ;;
esac
