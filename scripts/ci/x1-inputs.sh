#!/bin/sh
# INIX-510: the patched clang of scripts/llvm-x1 (arm64e.x1 code as Xcode 27 writes it) as one registry-cached bundle, built once on a miss.
# Usage: x1-inputs.sh key | exists | build | push | pull | env      (ROOT = $INIX_X1_ROOT, default $CI_SCRATCH/x1-inputs, else /tmp/ci/x1-inputs)
#   key     hash of this script, common.sh and scripts/llvm-x1/{build.sh,x1.patch} (the LLVM commit is pinned inside build.sh)
#   build   LLVM 23.1.3 (sha256 pinned, only the host compiler), cmake and ninja from pip, then scripts/llvm-x1/build.sh: AArch64-only clang, no tests
#   pull    restore the bundle and check bin/clang against the SHA256SUMS written at build time
#   env     exports INIX_X1_CLANG (the cells take the SDKs, LLVM tools and Swift from xcode-inputs)
# The cells that use it: x1-objects-run (scripts/ios-lab/x1_objects.py --x1-clang). Same registry and credentials as lld-inputs.sh. No new runner pool.
set -eu
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
ROOT=${INIX_X1_ROOT:-${CI_SCRATCH:-/tmp/ci}/x1-inputs}; NAME=inix-x1-inputs
. "$HERE/common.sh"
LLVM_URL=https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.3/LLVM-23.1.3-Linux-X64.tar.xz
LLVM_SHA=ca9fe385a5d9e2d88132dc0e23a00e9f87f38fa75f67207b5e457d208e71d013
INST=$ROOT/llvm-x1

key() { { hash_recipe_files "$SELF" "$HERE/common.sh"; cat "$HERE/pip-build.txt" "$HERE/../llvm-x1/build.sh" "$HERE/../llvm-x1/x1.patch"; } | sha256sum | cut -c1-32; }

case "${1:-}" in
key) key ;;
exists) exists ;;
env) echo "export INIX_X1_CLANG='$INST/bin/clang'" ;;
build)
  mkdir -p "$ROOT/dl" "$ROOT/host"
  python3 -m pip --version >/dev/null 2>&1 || { mkdir -p "$ROOT/dl"; get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-build.txt"
  export PATH="$ROOT/pydeps/bin:$PATH" PYTHONPATH="$ROOT/pydeps"
  [ -d "$ROOT/host/LLVM-23.1.3-Linux-X64" ] || { get "$LLVM_URL" "$LLVM_SHA" "$ROOT/dl/llvm.tar.xz"; untar "$ROOT/dl/llvm.tar.xz" "$ROOT/host"; rm -f "$ROOT/dl/llvm.tar.xz"; }
  J=$(nproc); [ "$J" -le 16 ] || J=16   # a pod has the memory of its limit, not of the node
  INIX_JOBS=$J sh "$REPO/scripts/llvm-x1/build.sh" "$ROOT/work" "$ROOT/host/LLVM-23.1.3-Linux-X64" "$INST"
  rm -rf "$ROOT/work" "$ROOT/host" "$ROOT/dl" "$ROOT/pydeps" ;;
push) pack_push application/vnd.inix.x1-inputs.v1.tar+gzip llvm-x1 ;;
pull)
  pull_unpack
  (cd "$INST" && sha256sum -c SHA256SUMS) ;;
*) sed -n 2,9p "$0"; exit 2 ;;
esac
