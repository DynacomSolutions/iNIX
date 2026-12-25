#!/bin/sh
# 10.INIX-710: build mtlhost (Linux), the host side of softmtl's GPU bridge, with the 4.INIX-598 runtime compiled in.
#   sh scripts/darwinuser/softmtl/hostbuild.sh [OUT]       default OUT: mtlhost next to this script
# Needs a C compiler, Vulkan headers and loader, and zlib. Translation uses python3, llvm-dis, spirv-as and spirv-val.
# Stitching AIR from separate modules also uses llvm-link.
set -eu
here=$(cd "$(dirname "$0")" && pwd); root=$(cd "$here/../../.." && pwd); rt=$root/scripts/metal-linux/runtime
out=${1:-$here/mtlhost}
set -- "$rt/inixmtl.c"
if [ "${INIX_MTLHOST_OWNERSHIP_TEST:-0}" = 1 ]; then
    set -- "$rt/../bridge717_ownership.c" -Wl,--wrap=im_stitch_stage,--wrap=im_link_visible_stage,--wrap=im_cmd_set_visible_table,--wrap=vkCreateDevice,--wrap=free
fi
${CC:-cc} -std=c11 -O2 -g -Wall -Wno-missing-field-initializers -I"$rt" -DINIX_AIR2SPV="\"$root/scripts/metal-linux/air2spv.py\"" -DINIX_MATH_TABLE="\"$rt/applef32.bin.z\"" \
    -o "$out" "$here/mtlhost.c" "$@" -lvulkan -lz -lm
echo "$out"
