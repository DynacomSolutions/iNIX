#!/bin/sh
# 10.INIX-791: the patched tauri-cli of the setup action's tauri component (scripts/tauri-apple/build.sh: crates.io tauri-cli with the macOS bundler enabled on
# Linux), built once and pushed as a registry artefact, so a consumer job pulls a ~20 MB binary instead of compiling it (5m23s a pod in #903's run).
# One artefact per version, keyed by a hash of this file, build.sh, patch.py and the version (INIX_TAURI_CLI, default 2.12.4). PREBUILT lists the versions
# CI builds and protects (2.12.4, the default; 3.0.0-alpha.4, a consumer's, 10.INIX-795); any other version is built on the pod as before.
# Usage: tauri-inputs.sh versions | key | exists | build | push | pull DEST     (ROOT = $INIX_TAURI_ROOT, default $CI_SCRATCH/tauri-inputs, else $TMPDIR/ci/tauri-inputs, else /tmp/ci/tauri-inputs; new in 10.INIX-791, never pushed under the old text)
#   build  scripts/tauri-apple/ci.py cli into ROOT/tauri (Rust from PATH, else the pinned Rust 1.99.0 of scripts/cargo-apple/ci.py)
#   pull   restore cargo-tauri and build.sh's stamp into DEST (INIX_HOME/tauri-V), so build.sh finds it built and does nothing; exit 1 on a registry miss
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); TA=$REPO/scripts/tauri-apple
ROOT=${INIX_TAURI_ROOT:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}/tauri-inputs}; NAME=inix-tauri-inputs
. "$HERE/common.sh"
. "$HERE/linux-host.sh"
PREBUILT="2.12.4 3.0.0-alpha.4"
V=${INIX_TAURI_CLI:-2.12.4}
key() { { echo "$linux_arch"; hash_recipe_files "$SELF" "$HERE/common.sh"; cat "$TA/build.sh" "$TA/patch.py"; echo "tauri-cli $V"; } | sha256sum | cut -c1-32; }

case "${1:-}" in
versions) echo "$PREBUILT" ;;
key) key ;;
exists) exists ;;
build)
  rm -rf "$ROOT/tauri" "$ROOT/home"; mkdir -p "$ROOT/home"
  python3 -I "$TA/ci.py" cli --version "$V" --home "$ROOT/home" >/dev/null
  mkdir -p "$ROOT/tauri"; cp "$ROOT/home/tauri-$V/cargo-tauri" "$ROOT/home/tauri-$V/stamp" "$ROOT/tauri/"
  strip "$ROOT/tauri/cargo-tauri" 2>/dev/null || true
  echo "sha256 $(sha256sum "$ROOT/tauri/cargo-tauri" | cut -d' ' -f1)" > "$ROOT/tauri/BUILDINFO"; echo "key $(key)" >> "$ROOT/tauri/BUILDINFO"
  "$ROOT/tauri/cargo-tauri" --version
  rm -rf "$ROOT/home" ;;
push) pack_push application/vnd.inix.tauri-inputs.v1.tar+gzip tauri ;;
pull)
  D=${2:?usage: tauri-inputs.sh pull DEST}
  if [ -x "$D/cargo-tauri" ] && grep -q "^key $(key)\$" "$D/BUILDINFO" 2>/dev/null; then exit 0; fi
  mkdir -p "$ROOT/pull"; oras pull --plain-http "$(REF)" -o "$ROOT/pull" >&2 || { rm -rf "$ROOT/pull"; exit 1; }
  rm -rf "$D.new"; mkdir -p "$D.new"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$D.new"; rm -rf "$ROOT/pull"
  [ "$(sha256sum "$D.new/tauri/cargo-tauri" | cut -d' ' -f1)" = "$(sed -n 's/^sha256 //p' "$D.new/tauri/BUILDINFO")" ] || { echo "tauri: cargo-tauri does not match BUILDINFO" >&2; rm -rf "$D.new"; exit 1; }
  mkdir -p "$D"; for f in cargo-tauri stamp BUILDINFO; do mv -f "$D.new/tauri/$f" "$D/$f"; done; rm -rf "$D.new" ;;
*) sed -n 2,9p "$0"; exit 2 ;;
esac
