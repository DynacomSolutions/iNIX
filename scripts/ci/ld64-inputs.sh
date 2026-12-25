#!/bin/sh
# 10.INIX-782: the patched ld64.lld of scripts/lld-arm64e, for the rust and tauri components of the setup action. Stock ld64.lld binds a symbol to an implicit
# public re-export (CFNetwork through ApplicationServices) and Apple ld does not. lld-reexport-order.patch fixes that. Built once in CI and pushed as a small registry artefact.
# Usage: ld64-inputs.sh key | exists | build | push | pull DEST     (ROOT = $INIX_LD64_ROOT, default $CI_SCRATCH/ld64-inputs, else $TMPDIR/ci/ld64-inputs, else /tmp/ci/ld64-inputs)
#   build  installs cmake and ninja from pip-build.txt, then provision.sh builds the patched lld from the pinned LLVM into ROOT/ld64/ld64.lld (one stripped file, only libc-level libraries)
#   pull   restore ld64.lld and BUILDINFO into DEST; exit 1 on a registry miss
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")"); LA=$REPO/scripts/lld-arm64e
ROOT=${INIX_LD64_ROOT:-${CI_SCRATCH:-${TMPDIR:-/tmp}/ci}/ld64-inputs}; NAME=inix-ld64-inputs
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LLVM_URL=https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.3/LLVM-23.1.3-Linux-X64.tar.xz
LLVM_SHA=ca9fe385a5d9e2d88132dc0e23a00e9f87f38fa75f67207b5e457d208e71d013
ZSTD_URL=https://github.com/facebook/zstd/releases/download/v1.5.7/zstd-1.5.7.tar.gz
ZSTD_SHA=eb33e51f49a15e023950cd7825ca74a4a2b43db8354825ac24fc1b7ee09e6fa3
XML2_URL=https://download.gnome.org/sources/libxml2/2.14/libxml2-2.14.6.tar.xz
XML2_SHA=7ce458a0affeb83f0b55f1f4f9e0e55735dbfc1a9de124ee86fb4a66b597203a
. "$HERE/common.sh"
key() { { hash_recipe_files "$SELF" "$HERE/common.sh"; cat "$HERE/pip-build.txt" "$LA/build.sh" "$LA/provision.sh" "$LA/lld-arm64e.patch" "$LA/lld-arm64_32.patch" "$LA/lld-reexport-order.patch"; } | sha256sum | cut -c1-32; }

case "${1:-}" in
key) key ;;
exists) exists ;;
build)
  DL=$ROOT/downloads; P=$ROOT/deps; B=$DL/llvm-23.1.3/LLVM-23.1.3-Linux-X64
  rm -rf "$ROOT/ld64" "$ROOT/work"; mkdir -p "$DL/llvm-23.1.3" "$ROOT/dl" "$ROOT/deps-src" "$ROOT/ld64"
  # 10.INIX-782: cmake and ninja from pip-build.txt, as lld-inputs.sh (the runner pod has no ninja)
  python3 -m pip --version >/dev/null 2>&1 || { get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-build.txt"
  export PATH="$ROOT/pydeps/bin:$PATH" PYTHONPATH="$ROOT/pydeps"
  [ -d "$B" ] || { get "$LLVM_URL" "$LLVM_SHA" "$ROOT/dl/llvm.tar.xz"; untar "$ROOT/dl/llvm.tar.xz" "$DL/llvm-23.1.3"; }
  # static zstd and libxml2 for the lld link: the pod has no -dev packages (same steps as lld-inputs.sh)
  if [ ! -f "$P/lib/libxml2.a" ]; then
    get "$ZSTD_URL" "$ZSTD_SHA" "$ROOT/dl/zstd.tgz"; get "$XML2_URL" "$XML2_SHA" "$ROOT/dl/xml2.txz"
    untar "$ROOT/dl/zstd.tgz" "$ROOT/deps-src"; untar "$ROOT/dl/xml2.txz" "$ROOT/deps-src"
    CC=$B/bin/clang
    make -C "$ROOT/deps-src/zstd-1.5.7/lib" -j8 CC="$CC" libzstd.a PREFIX="$P" >/dev/null
    mkdir -p "$P/lib" "$P/include"; cp "$ROOT/deps-src/zstd-1.5.7/lib/libzstd.a" "$P/lib/"; cp "$ROOT/deps-src/zstd-1.5.7/lib/zstd.h" "$ROOT/deps-src/zstd-1.5.7/lib/zstd_errors.h" "$P/include/"
    cmake -G Ninja -S "$ROOT/deps-src/libxml2-2.14.6" -B "$ROOT/deps-src/xml2-build" -DCMAKE_C_COMPILER="$CC" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
      -DLIBXML2_WITH_PYTHON=OFF -DLIBXML2_WITH_ICONV=OFF -DLIBXML2_WITH_LZMA=OFF -DLIBXML2_WITH_ZLIB=OFF -DLIBXML2_WITH_TESTS=OFF -DLIBXML2_WITH_PROGRAMS=OFF \
      -DCMAKE_INSTALL_PREFIX="$P" >/dev/null
    ninja -C "$ROOT/deps-src/xml2-build" install >/dev/null
    [ -f "$P/lib/libxml2.a" ] || cp "$P"/lib*/libxml2.a "$P/lib/"
  fi
  # 10.INIX-782: CMAKE_PREFIX_PATH makes Findzstd and FindLibXml2 take the static $P libraries, not a host libzstd.so
  INIX_LLD_DEPS="$P" CMAKE_PREFIX_PATH="$P" sh "$REPO/scripts/lld-arm64e/provision.sh" "$ROOT/work" "$DL" >/dev/null
  cp -L "$ROOT/work/build/bin/ld64.lld" "$ROOT/ld64/ld64.lld"   # -L: the build's ld64.lld is a symlink to lld
  [ -f "$ROOT/ld64/ld64.lld" ] && [ ! -L "$ROOT/ld64/ld64.lld" ] || { echo "ld64-inputs: ld64.lld is not a regular file" >&2; exit 1; }
  if [ -x "$B/bin/llvm-strip" ]; then "$B/bin/llvm-strip" "$ROOT/ld64/ld64.lld"; else strip "$ROOT/ld64/ld64.lld"; fi
  echo "sha256 $(sha256sum "$ROOT/ld64/ld64.lld" | cut -d' ' -f1)" > "$ROOT/ld64/BUILDINFO"; echo "key $(key)" >> "$ROOT/ld64/BUILDINFO"
  "$ROOT/ld64/ld64.lld" --version
  extra=$(ldd "$ROOT/ld64/ld64.lld" | grep -Ev 'libz\.|libm\.|libstdc\+\+\.|libgcc_s\.|libc\.|ld-linux|linux-vdso' || true)
  [ -z "$extra" ] || { echo "ld64-inputs: ld64.lld needs more libraries than libc level:" >&2; echo "$extra" >&2; exit 1; }
  rm -rf "$ROOT/downloads" "$ROOT/work" "$ROOT/deps" "$ROOT/deps-src" "$ROOT/dl" "$ROOT/pydeps" ;;
push) pack_push application/vnd.inix.ld64-inputs.v1.tar+gzip ld64 ;;
pull)
  D=${2:?usage: ld64-inputs.sh pull DEST}
  if [ -x "$D/ld64.lld" ] && grep -q "^key $(key)\$" "$D/BUILDINFO" 2>/dev/null; then exit 0; fi
  mkdir -p "$ROOT/pull"; oras pull --plain-http "$(REF)" -o "$ROOT/pull" >&2 || { rm -rf "$ROOT/pull"; exit 1; }
  rm -rf "$D.new"; mkdir -p "$D.new"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$D.new"; rm -rf "$ROOT/pull"
  [ "$(sha256sum "$D.new/ld64/ld64.lld" | cut -d' ' -f1)" = "$(sed -n 's/^sha256 //p' "$D.new/ld64/BUILDINFO")" ] || { echo "ld64: ld64.lld does not match BUILDINFO" >&2; rm -rf "$D.new"; exit 1; }
  "$D.new/ld64/ld64.lld" --version | grep -q LLD || { echo "ld64: the pulled ld64.lld does not run" >&2; rm -rf "$D.new"; exit 1; }
  mkdir -p "$D"; for f in ld64.lld BUILDINFO; do mv -f "$D.new/ld64/$f" "$D/$f"; done; rm -rf "$D.new" ;;
*) sed -n 2,6p "$0"; exit 2 ;;
esac
