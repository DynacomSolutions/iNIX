#!/bin/sh
# INIX-210: build the patched ld64.lld once per downloads tree and print the INIX_LLD_ARM64E and INIX_LLVM_SRC exports the toolchain cells need.
# Usage: eval "$(scripts/lld-arm64e/provision.sh WORK_DIR DOWNLOADS_DIR)"   (DOWNLOADS_DIR = INIX_DOWNLOADS, holding llvm-23.1.3; it is only read)
# INIX-418: the build also carries lld-arm64_32.patch (4-byte lazy pointers on arm64_32); arm64_32 link sites must use this binary.
# 10.INIX-782: the build also carries lld-reexport-order.patch (explicit dylibs before implicit public re-exports, as Apple ld64).
# Rebuilds only when the binary or the patch changed. Delete this script and the patch when llvm-project PR 188378 is in a pinned LLVM release.
set -eu
DL=$(realpath "$2"); HERE=$(dirname "$(realpath "$0")"); W=$(realpath -m "$1"); BIN="$W/build/bin/ld64.lld"; STAMP="$W/patch.sha256"
. "$HERE/../ci/linux-host.sh"
SUM=$({ echo "$linux_arch"; sha256sum "$HERE/lld-arm64e.patch" "$HERE/lld-arm64_32.patch" "$HERE/lld-reexport-order.patch" "$HERE/build.sh"; } | sha256sum | cut -d' ' -f1)
if [ ! -x "$BIN" ] || [ "$(cat "$STAMP" 2>/dev/null)" != "$SUM" ]; then
  rm -rf "$W/src" "$W/build" "$W/overlay"
  # INIX-313: a CI pod has no user systemd manager; run the build bare there.
  LIM=""; ! systemd-run --user --scope -q true 2>/dev/null || LIM="systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M"
  $LIM sh "$HERE/build.sh" "$W" "$DL/llvm-23.1.3/$llvm_tree" >&2
  echo "$SUM" > "$STAMP"
fi
echo "export INIX_LLD_ARM64E='$BIN' INIX_LLVM_SRC='$W/src'"
