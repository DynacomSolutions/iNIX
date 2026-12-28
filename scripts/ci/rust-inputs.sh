#!/bin/sh
# 10.INIX-822: the pinned Rust of the tauri component (scripts/cargo-apple/ci.py rust: Rust 1.99.0, minimal profile, the three Apple targets), installed once
# by rustup in CI and pushed as a registry artefact, so a consumer job on a cold node pulls it in-cluster instead of downloading 7 components from
# static.rust-lang.org (19 s in #908's run, 190 s in #911's: the internet's speed, not ours). On a registry miss setup still runs rustup.
# Keyed by a hash of this file, common.sh and ci.py's pins (RUST, RUSTUP and the TRIPLES names; other ci.py edits do not rebuild it).
# Usage: rust-inputs.sh key | exists | build | push | pull DEST     (ROOT = $INIX_RUST_ROOT, default $CI_SCRATCH/rust-inputs, else $TMPDIR/ci/rust-inputs, else
#   /tmp/ci/rust-inputs; new in 10.INIX-822, never pushed under another default)
#   build  ci.py rust into ROOT/rust (rustup's download and tmp folders and rustup-init left out)
#   pull   restore the tree as DEST/rust and check that its cargo is 1.99.0; exit 1 on a registry miss or a bad tree
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); CA=$REPO/scripts/cargo-apple/ci.py
ROOT=${INIX_RUST_ROOT:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}/rust-inputs}; NAME=inix-rust-inputs
. "$HERE/common.sh"
. "$HERE/linux-host.sh"
ci() { "${PY:-python3}" -I -c 'import importlib.util, json, sys; s = importlib.util.spec_from_file_location("c", sys.argv[1]); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
if sys.argv[2] == "pins": print(m.RUST, m.RUSTUP, " ".join(sorted(m.TRIPLES)))
else: print(json.dumps(m.rust(sys.argv[3])))' "$CA" "$@"; }
key() { { echo "$linux_arch"; hash_recipe_files "$SELF" "$HERE/common.sh"; ci pins; } | sha256sum | cut -c1-32; }
# cargo --version from a tree at $1/rust (rustup proxies read RUSTUP_HOME and CARGO_HOME)
ver() { env -u RUSTUP_TOOLCHAIN RUSTUP_HOME="$1/rust/rustup" CARGO_HOME="$1/rust/cargo" "$1/rust/cargo/bin/cargo" --version; }
# PATH without any folder that holds a cargo, so ci.py rust installs its own instead of returning PATH's
nocargo() { o=; IFS=:; for d in $PATH; do [ -x "$d/cargo" ] || o=${o:+$o:}$d; done; unset IFS; echo "$o"; }

case "${1:-}" in
key) key ;;
exists) exists ;;
build)
  rm -rf "$ROOT/rust"; mkdir -p "$ROOT"
  PY=$(python3 -I -c 'import sys; print(sys.executable)'); PATH=$(nocargo) ci rust "$ROOT" >/dev/null
  rm -rf "$ROOT/rust/rustup-init" "$ROOT/rust/rustup/downloads" "$ROOT/rust/rustup/tmp" "$ROOT/rust/rustup/update-hashes"
  v=$(ver "$ROOT"); echo "$v"; case $v in "cargo $(ci pins | cut -d' ' -f1) "*) ;; *) echo "rust-inputs: built $v" >&2; exit 1 ;; esac
  du -sh "$ROOT/rust" ;;
push) pack_push application/vnd.inix.rust-inputs.v1.tar+gzip rust ;;
pull)
  D=${2:?usage: rust-inputs.sh pull DEST}
  mkdir -p "$ROOT/pull"; oras pull --plain-http "$(REF)" -o "$ROOT/pull" >&2 || { rm -rf "$ROOT/pull"; exit 1; }
  rm -rf "$D/rust.new"; mkdir -p "$D/rust.new"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$D/rust.new"; rm -rf "$ROOT/pull"
  v=$(ver "$D/rust.new" 2>/dev/null) || v=none
  case $v in "cargo $(ci pins | cut -d' ' -f1) "*) ;; *) echo "rust-inputs: the pulled tree gives '$v'" >&2; rm -rf "$D/rust.new"; exit 1 ;; esac
  rm -rf "$D/rust"; mv "$D/rust.new/rust" "$D/rust"; rm -rf "$D/rust.new"; echo "$v" >&2 ;;
*) sed -n 2,9p "$0"; exit 2 ;;
esac
