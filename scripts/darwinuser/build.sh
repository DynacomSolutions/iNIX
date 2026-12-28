#!/bin/sh
# 4.INIX-596: build dxrun, a static freestanding aarch64 Linux ELF (clang and lld; no aarch64 C library needed).
#   sh scripts/darwinuser/build.sh [OUT]       default OUT: dxrun next to this script's dxrun/ sources
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/dxrun/dxrun}
cc=${CC:-clang}
# The image sits far above Darwin's address range (main executable at 0x100000000, shared cache from 0x180000000).
# x18 is reserved on Darwin (the platform register); dxrun never uses it, nor the FP/SIMD registers (under DXRUN_NOPATCH=1 the dxtrap
# plugin passes a Darwin svc return address in it, and trap.c clears it again: 10.INIX-686).
# Native Linux Clang can default to outlined atomics. Emit ARMv8 load/store
# exclusives inline because this freestanding binary links no compiler runtime.
# 10.INIX-873: the build id keys dxrun's cache of patched segments (dxrun/cache.c), so a changed patch rule never reuses an entry
id=$(cd "$here/dxrun" && cat $(ls *.c *.h *.S | LC_ALL=C sort) | sha256sum | cut -c1-64)
$cc -DDX_BUILD_ID="\"$id\"" --target=aarch64-linux-gnu -std=gnu11 -O3 -g -Wall -Wno-unused-function -ffreestanding -fno-builtin -nostdlib -static \
    -fno-stack-protector -fno-pic -fno-pie -ffixed-x18 -mgeneral-regs-only -mno-outline-atomics -fno-asynchronous-unwind-tables \
    -fuse-ld=lld -Wl,--image-base=0x500000000000 -Wl,-z,norelro -Wl,--build-id=none -Wl,-e,_start \
    -o "$out" "$here"/dxrun/start.S "$here"/dxrun/*.c
echo "$out"
