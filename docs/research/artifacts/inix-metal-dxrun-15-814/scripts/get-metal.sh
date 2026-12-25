#!/bin/sh
# fetch the Metal toolchain asset dmg of the Cirrus Xcode 27.1 image and unpack Metal.xctoolchain
W=<data-dir>/scratch/20261206-metal-814
SRC=<worktree-root>/t3-h-20fa77de95f2/iNIX/scripts/darwinuser
export INIX_PYDEPS=$W/tools/pydeps INIX_LIBLZFSE=$W/tools/lib/liblzfse.so INIX_LAYER_CACHE=$W/layers DXROOT_PIN=xcode-27.1-cirrus DXROOT_APP=Xcode_27.1.app
A=/System/Library/AssetsV2/com_apple_MobileAsset_MetalToolchain/389a215aea89fda945178f9fb8bcdc6aa0e20570.asset
mkdir -p $W/mt
[ -s $W/mt.dmg ] || { s=$(date +%s); SYSVOL_NAME=Data timeout 5400 python3 -I $SRC/sysvol_stream.py $A/AssetData/Restore/022-20184-410.dmg $W/mt.dmg; echo "dmg rc=$? $(( $(date +%s)-s ))s"; }
ls -l $W/mt.dmg
[ -f $W/mt.xml ] || SYSVOL_NAME=Data python3 -I $SRC/sysvol_stream.py /System/Library/AssetsV2/com_apple_MobileAsset_MetalToolchain/com_apple_MobileAsset_MetalToolchain.xml $W/mt.xml 
s=$(date +%s); $W/tools/bin/7zz x -y -snl -o$W/mt $W/mt.dmg > $W/logs/7zz-mt.log 2>&1; echo "7zz rc=$? $(( $(date +%s)-s ))s"
tail -3 $W/logs/7zz-mt.log; ls $W/mt
