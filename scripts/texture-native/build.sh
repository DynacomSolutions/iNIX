#!/bin/bash
# build.sh SRC_DIR BUILD_DIR OUT : SRC_DIR is the fetch.sh directory; builds NVTT, the ISPC kernels, astcenc and tc27 (OUT). Scratch only; run under
# systemd-run --user --scope -p IOWeight=10 -p MemoryMax=6G. Needs clang, cmake, make.
set -e
SRC=$(cd "$1" && pwd); BLD=$2; OUT=$3; HERE=$(cd "$(dirname "$0")" && pwd); mkdir -p "$BLD"; BLD=$(cd "$BLD" && pwd)
FL="-O2 -mfma -ffp-contract=on -DICBC_SIMD=0 -DSQUISH_USE_SSE=0 -DHAVE_STB -DNV_USE_SSE=0 -DSTB_DXT_IMPLEMENTATION -I$SRC/nvtt/extern"  # scalar squish (BC3 colour): the SSE path puts smooth blocks off (lab-smooth64-BC3, lab-smooth100-BC3)
# NVTT's OptimalCompress::compressDXT5A (BC3 alpha, BC4, BC5 at Production and up) reads dst->alpha0/1 before it assigns them (the first besterror), and dst is in the block buffer
# that BlockCompressor.cpp gets from `new uint8[size]`: uninitialised heap. Old blocks left there can win the endpoint search, so the output followed the heap layout (input path
# length, host CPU): lab-normal-BC5 differed on the Intel runners, equal on AMD (4.INIX-601). Both releases match a zeroed buffer (all labs and fixtures), so the patched copy zeroes it.
rm -rf "$BLD/nvtt_src" && cp -r "$SRC/nvtt" "$BLD/nvtt_src" && rm -rf "$BLD/nvtt_src/.git" && NSRC="$BLD/nvtt_src" python3 -I - <<'PY'
import os
q = os.environ["NSRC"] + "/src/nvtt/BlockCompressor.cpp"; t = open(q).read()
k1 = "    context.mem = new uint8[size];"
assert t.count(k1) == 2
t = t.replace(k1, "    context.mem = new uint8[size]();  // zeroed: compressDXT5A reads the block before it writes it")
k2 = "stb_compress_dxt_block((unsigned char *)output, (unsigned char *)rgba.colors(), 0, 0);"
assert k2 in t
open(q, "w").write(t.replace(k2, "stb_compress_dxt_block((unsigned char *)output, (unsigned char *)rgba.colors(), 0, 2);  // STB_DXT_HIGHQUAL, as Apple's compressor=STB"))
# 4.INIX-651: NVTT's cmake/OptimalOptions.cmake adds -march=native, so each CI pod compiled NVTT for its own CPU and the AVX-512 build of the Xeon W-2145 pods wrote other
# lab-q-BC1-Fastest blocks. One fixed target for every host: x86-64-v3 (AVX2, FMA), which every runner node has.
o = os.environ["NSRC"] + "/cmake/OptimalOptions.cmake"; u = open(o).read()
assert u.count("-march=native") == 1
open(o, "w").write(u.replace("-march=native", "-march=x86-64-v3"))
PY
mkdir -p "$BLD/nvtt" && (cd "$BLD/nvtt" && CC=clang CXX=clang++ cmake "$BLD/nvtt_src" -DCMAKE_CXX_FLAGS="$FL" -DCMAKE_C_FLAGS="-O2 -mfma -ffp-contract=on" -DNVTT_SHARED=0 -DCMAKE_BUILD_TYPE=Release -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_DISABLE_FIND_PACKAGE_CUDA=ON > cmake.log 2>&1 && make -j"${JOBS:-8}" nvtt > make.log 2>&1)
mkdir -p "$BLD/ispc" && python3 -I "$HERE/patch_kernel.py" "$SRC/ispctc/ispc_texcomp/kernel.ispc" "$BLD/ispc/kernel.ispc" && "$SRC/ispc/bin/ispc" -O2 --target=avx2-i32x8 --pic "$BLD/ispc/kernel.ispc" -o "$BLD/ispc/kernel_ispc.o" -h "$BLD/ispc/kernel_ispc.h" > "$BLD/ispc/ispc.log" 2>&1
# astcenc: contraction on (-ffp-contract=on) and FMA, like Apple's arm64 build; its CMake forces contraction off, so build a patched copy (this made the ASTC HDR lab and the odd-size chains equal)
rm -rf "$BLD/astc_src" && cp -r "$SRC/astc" "$BLD/astc_src" && sed -i 's/-ffp-contract=off>/-ffp-contract=on>/' "$BLD/astc_src/Source/cmake_core.cmake"
mkdir -p "$BLD/astc" && (cd "$BLD/astc" && CC=clang CXX=clang++ cmake "$BLD/astc_src" -DCMAKE_BUILD_TYPE=Release -DASTCENC_ISA_NONE=ON -DASTCENC_CLI=OFF -DASTCENC_WERROR=OFF -DCMAKE_CXX_FLAGS=-mfma > cmake.log 2>&1 && make -j"${JOBS:-8}" > make.log 2>&1)
B=$BLD/nvtt/src
# etc2comp: compiled with g++ -mfma -mavx2 (contraction on): clang's contraction rounds one ETC2 block differently (lab-smooth64-ETC2_RGB8)
mkdir -p "$BLD/etc" && for f in "$SRC"/etc2comp/EtcLib/Etc/*.cpp "$SRC"/etc2comp/EtcLib/EtcCodec/*.cpp; do g++ -O2 -mfma -mavx2 -std=c++11 -include cstdint -w -I"$SRC/etc2comp/EtcLib/Etc" -I"$SRC/etc2comp/EtcLib/EtcCodec" -c "$f" -o "$BLD/etc/$(basename $f).o"; done
clang++ -O1 -mfma -ffp-contract=on -std=c++17 -I"$SRC/nvtt/src" -I"$SRC/ispctc/ispc_texcomp" -I"$BLD/ispc" -I"$SRC/astc/Source" -I"$SRC/etc2comp/EtcLib/Etc" -I"$SRC/etc2comp/EtcLib/EtcCodec" -include cstdint "$HERE/tc27.cpp" "$SRC/ispctc/ispc_texcomp/ispc_texcomp.cpp" "$BLD/ispc/kernel_ispc.o" "$BLD"/etc/*.o -o "$OUT" \
  -Wl,--start-group $B/nvtt/libnvtt.a $B/nvimage/libnvimage.a $B/nvmath/libnvmath.a $B/nvthread/libnvthread.a $B/nvcore/libnvcore.a $B/nvtt/squish/libnvsquish.a $(ls $B/bc*/lib*.a) "$BLD/astc/Source/libastcenc-none-static.a" -Wl,--end-group -lpthread
