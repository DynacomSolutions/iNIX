#!/bin/sh
# 7.INIX-501: clang for arm64e.x1 objects as Xcode 27 writes them: LLVM 23.1.3 (commit 0d261d1ca552, as scripts/lld-arm64e) plus x1.patch:
#  - AUTH_TCRETURN selects under FEAT_PAuth_LR without BTI (upstream main has no pattern either: "Cannot select AUTH_TC_RETURN" with pac-ret+pc),
#  - ptrauth-returns on a core with +pauth-lr returns with pacibsppc/retabsppc (Xcode 27's arm64e.x1 behaviour; no -mbranch-protection flag),
#  - -mcpu=apple-a20 with the feature set of Xcode 27's cc1 line,
#  - FEAT_CPA `addpt` (-aarch64-use-featcpa-codegen) on by default, lowered as Xcode 27 does (7.INIX-510, scripts/ios-lab/x1_probe/compare.py): a constant
#    offset is `add #imm`, a pointer addition that feeds a load or store folds into its register addressing mode, InstCombine does not split (gep p, x+y)
#    and LoopStrengthReduce leaves +cpa functions alone, so `a[i + 3]` is `lsl; add; ldr [x0, x8]` and every other pointer value is an `addpt`,
#  - no explicit LR check before authenticated tail calls on FEAT_FPAC cores, and no CFI for the pc-variant return signing on Mach-O (compact unwind only).
# Usage: build.sh SCRATCH_DIR LLVM_INSTALL_DIR INSTALL_DIR   (LLVM_INSTALL_DIR = the unpacked LLVM-23.1.3-Linux-X64, only used as the host compiler)
# Result: INSTALL_DIR/bin/clang and INSTALL_DIR/lib/clang. Needs git, cmake, ninja. Run under systemd-run -p IOWeight=10. About 3300 compile steps.
set -eu
S=$(realpath -m "$1"); L=$(realpath "$2"); I=$(realpath -m "$3"); HERE=$(dirname "$(realpath "$0")"); C=${LLVM_COMMIT:-0d261d1ca552c95a8f007e061c787ac7132fbcbc}  # LLVM_COMMIT: 10.INIX-521 intake builds on a newer tag
mkdir -p "$S" && cd "$S"
if [ ! -d src ]; then
  git clone -q --filter=blob:none --no-checkout --depth 1 https://github.com/llvm/llvm-project.git src
  git -C src fetch -q --depth 1 origin $C
  git -C src sparse-checkout set llvm clang cmake third-party libc runtimes
  git -C src checkout -q $C
  git -C src apply "$HERE/x1.patch"
fi
JOBS=${INIX_JOBS:-$(python3 -I "$HERE/../ci/parallel_jobs.py" --mode build)}
LINK_JOBS=${INIX_LINK_JOBS:-$(python3 -I "$HERE/../ci/parallel_jobs.py" --mode link)}
cmake -G Ninja -S src/llvm -B build -DCMAKE_BUILD_TYPE=Release -DLLVM_ENABLE_PROJECTS=clang -DLLVM_TARGETS_TO_BUILD=AArch64 -DLLVM_ENABLE_ASSERTIONS=OFF \
  -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF -DCLANG_INCLUDE_TESTS=OFF -DLLVM_ENABLE_ZSTD=OFF -DLLVM_ENABLE_LIBXML2=OFF \
  -DCMAKE_C_COMPILER="$L/bin/clang" -DCMAKE_CXX_COMPILER="$L/bin/clang++" -DLLVM_USE_LINKER=lld -DLLVM_PARALLEL_LINK_JOBS="$LINK_JOBS" >/dev/null
ninja -C build -j"$JOBS" clang clang-resource-headers
mkdir -p "$I/bin" "$I/lib"
cp build/bin/clang-23 "$I/bin/clang"
rm -rf "$I/lib/clang" && cp -a build/lib/clang "$I/lib/clang"
(cd "$I" && sha256sum bin/clang > SHA256SUMS)
"$I/bin/clang" --version | head -1
