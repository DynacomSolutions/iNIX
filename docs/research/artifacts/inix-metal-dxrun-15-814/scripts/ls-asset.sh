#!/bin/sh
# list the Metal toolchain assets on the Data volume of the pinned Cirrus Xcode 27.1 image
W=<data-dir>/scratch/20261206-metal-814
SRC=<worktree-root>/t3-h-20fa77de95f2/iNIX/scripts/darwinuser
export INIX_PYDEPS=$W/tools/pydeps INIX_LIBLZFSE=$W/tools/lib/liblzfse.so INIX_LAYER_CACHE=$W/layers DXROOT_PIN=xcode-27.1-cirrus DXROOT_APP=Xcode_27.1.app
printf 'ls\t/System/Library/AssetsV2/com_apple_MobileAsset_MetalToolchain\n' | SYSVOL_NAME=Data timeout 3000 python3 -I $SRC/sysvol.py many
