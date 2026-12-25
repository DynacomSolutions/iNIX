#!/bin/sh
# INIX-155: build a patched ld64.lld with arm64e support from LLVM 23.1.3 (commit 0d261d1ca552) without a full LLVM build.
# Usage: build.sh SCRATCH_DIR LLVM_INSTALL_DIR   (LLVM_INSTALL_DIR = the unpacked LLVM-23.1.3-Linux-X64)
# Result: SCRATCH_DIR/build/bin/ld64.lld and build/bin/FileCheck (the prebuilt LLVM ships neither FileCheck nor split-file). INIX_LLD_DEPS=PREFIX uses static zstd and libxml2 from PREFIX (INIX-313, no -dev packages in CI). Needs git, cmake, ninja, libzstd and libxml2 dev packages. Run under systemd-run limits.
set -eu
S=$(realpath "$1"); L=$(realpath "$2"); HERE=$(dirname "$(realpath "$0")"); C=0d261d1ca552c95a8f007e061c787ac7132fbcbc
mkdir -p "$S" && cd "$S"
if [ ! -d src ]; then
  git clone -q --filter=blob:none --no-checkout --depth 1 https://github.com/llvm/llvm-project.git src
  git -C src fetch -q --depth 1 origin $C
  git -C src sparse-checkout set lld cmake third-party llvm/include/llvm/BinaryFormat llvm/utils/FileCheck
  git -C src checkout -q $C
  git -C src apply "$HERE/lld-arm64e.patch"
  git -C src apply "$HERE/lld-arm64_32.patch"  # INIX-418: arm64_32 pointer stores at wordSize
  git -C src apply "$HERE/lld-reexport-order.patch"  # 10.INIX-782: explicit dylibs before implicit public re-exports in symbol lookup, as ld64
fi
# The prebuilt LLVM ships the unpatched MachO.h; force-include the patched one. Its static zstd and libxml2 targets are absent, so shim them to the system shared libraries.
mkdir -p overlay/llvm/BinaryFormat
cp src/llvm/include/llvm/BinaryFormat/MachO.h src/llvm/include/llvm/BinaryFormat/MachO.def overlay/llvm/BinaryFormat/
cat > shim.cmake <<'X'
add_library(zstd::libzstd_static INTERFACE IMPORTED)
add_library(LibXml2::LibXml2Static INTERFACE IMPORTED)
if(DEFINED ENV{INIX_LLD_DEPS})
  set(P "$ENV{INIX_LLD_DEPS}")
  set_target_properties(zstd::libzstd_static PROPERTIES INTERFACE_LINK_LIBRARIES "${P}/lib/libzstd.a" INTERFACE_INCLUDE_DIRECTORIES "${P}/include")
  set_target_properties(LibXml2::LibXml2Static PROPERTIES INTERFACE_LINK_LIBRARIES "${P}/lib/libxml2.a" INTERFACE_INCLUDE_DIRECTORIES "${P}/include/libxml2")
else()
  set_target_properties(zstd::libzstd_static PROPERTIES INTERFACE_LINK_LIBRARIES "zstd")
  set_target_properties(LibXml2::LibXml2Static PROPERTIES INTERFACE_LINK_LIBRARIES "xml2")
endif()
X
cmake -G Ninja -S src/lld -B build -DCMAKE_BUILD_TYPE=Release -DLLVM_DIR="$L/lib/cmake/llvm" \
  -DCMAKE_C_COMPILER="$L/bin/clang" -DCMAKE_CXX_COMPILER="$L/bin/clang++" -DCMAKE_PROJECT_TOP_LEVEL_INCLUDES="$S/shim.cmake" >/dev/null
cmake -DCMAKE_CXX_FLAGS="-include $S/overlay/llvm/BinaryFormat/MachO.h" build >/dev/null
ninja -C build -j8 lld
# FileCheck for the lit cell: one source file linked against the prebuilt LLVM libraries. A FileCheck on PATH is enough for lit.py (INIX-418: Arch has no static libzstd).
if ! command -v FileCheck >/dev/null; then
SYSL=$("$L/bin/llvm-config" --system-libs); [ -z "${INIX_LLD_DEPS:-}" ] || SYSL=$(echo "$SYSL" | sed -e "s|[^ ]*libzstd[^ ]*|$INIX_LLD_DEPS/lib/libzstd.a|" -e "s|-lxml2|$INIX_LLD_DEPS/lib/libxml2.a|")
"$L/bin/clang++" -O1 -std=c++17 -fno-exceptions -fno-rtti -D_GNU_SOURCE -I"$L/include" src/llvm/utils/FileCheck/FileCheck.cpp -o build/bin/FileCheck \
  $("$L/bin/llvm-config" --ldflags --libs support filecheck) $SYSL
fi
"$S/build/bin/ld64.lld" --version
