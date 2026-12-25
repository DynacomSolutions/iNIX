#!/bin/bash
# 4.INIX-598: build the Linux Metal shim and a Swift lab program against it.
#   scripts/metal-linux/runtime/build.sh OUTDIR [program.swift ...]
# OUTDIR gets libinixmtl.so (C, Vulkan), libMetal.so + Metal.swiftmodule (the Swift module `Metal`) and one executable per program (named after the file).
# Needs: a C compiler, Vulkan headers and loader (libvulkan), zlib (applef32.bin.z, the tables of Apple's float functions), swiftc (SWIFTC, default swiftc on PATH). Libraries are translated at run time by air2spv.py
# (python3, llvm-dis, spirv-as, spirv-val on PATH; INIX_AIR2SPV overrides the translator path).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../../.." && pwd)"
out="$(mkdir -p "$1" && cd "$1" && pwd)"; shift
SWIFTC="${SWIFTC:-swiftc}"; CC="${CC:-cc}"
"$CC" -std=c11 -O2 -g -fPIC -shared -Wall -Wno-missing-field-initializers -DINIX_AIR2SPV="\"$root/scripts/metal-linux/air2spv.py\"" -DINIX_MATH_TABLE="\"$here/applef32.bin.z\"" -o "$out/libinixmtl.so" "$here/inixmtl.c" -lvulkan -lz -lm
mkdir -p "$out/cmod"; cp "$here/inixmtl.h" "$here/module.modulemap" "$out/cmod/"
"$SWIFTC" -swift-version 5 -O -parse-as-library -emit-library -emit-module -module-name Metal -I "$out/cmod" -L "$out" -linixmtl \
  -emit-module-path "$out/Metal.swiftmodule" -o "$out/libMetal.so" "$here/Metal.swift" -Xlinker -rpath -Xlinker "$out"
for p in "$@"; do
  n="$(basename "$p" .swift)"
  "$SWIFTC" -swift-version 5 -O -I "$out" -I "$out/cmod" -L "$out" -lMetal -linixmtl -o "$out/$n" "$p" -Xlinker -rpath -Xlinker "$out"
done
ls -l "$out"
