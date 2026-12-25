#!/bin/sh
# INIX-313: build, cache and restore the inputs of the lld-arm64e toolchain cells inside CI (no mounts, no sudo, no Docker).
# Usage: lld-inputs.sh key | exists | build | push | pull | env      (ROOT = $INIX_CI_ROOT, default $CI_SCRATCH/inputs, else /tmp/ci/inputs)
#   key     print the cache key: a hash of every file that decides the bundle, including the pinned versions below and the Xcode image digest
#   exists  exit 0 if the bundle for the key is in the cluster registry
#   build   fetch LLVM and Swift (sha256 pinned), build zstd, libxml2, the patched ld64.lld and FileCheck, extract the four device SDKs lazily from the Cirrus image
#   push    pack ROOT/{downloads,lld-work} as one OCI artefact tagged with the key
#   pull    restore it
#   env     print the INIX_* exports the cells need (eval "$(lld-inputs.sh env)")
# The registry is cluster-internal, plain HTTP, basic auth from REGISTRY_USER/REGISTRY_PASSWORD (infra/registry). Only a runner pool the NetworkPolicy admits can reach it.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
ROOT=${INIX_CI_ROOT:-${CI_SCRATCH:-/tmp/ci}/inputs}; REG=${INIX_CI_REGISTRY:-${CI_REGISTRY_CACHE:-}}; DL=$ROOT/downloads; LLD=$ROOT/lld-work
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LLVM_URL=https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.3/LLVM-23.1.3-Linux-X64.tar.xz
LLVM_SHA=ca9fe385a5d9e2d88132dc0e23a00e9f87f38fa75f67207b5e457d208e71d013
SWIFT_URL=https://download.swift.org/swift-6.4.1-release/ubuntu2404/swift-6.4.1-RELEASE/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz
SWIFT_SHA=7d246c7114077ad01dba4ad897628446ada4c489d6c7dbcf39ae3f25cbe17e8b
NCURSES_URL=http://archive.ubuntu.com/ubuntu/pool/main/n/ncurses/libncurses6_6.4+20240113-1ubuntu2_amd64.deb
NCURSES_SHA=f2b8efe3a3e2f622c5266d5a1301048306441885d2bbebc02685cb8c2d097537
ZSTD_URL=https://github.com/facebook/zstd/releases/download/v1.5.7/zstd-1.5.7.tar.gz
ZSTD_SHA=eb33e51f49a15e023950cd7825ca74a4a2b43db8354825ac24fc1b7ee09e6fa3
XML2_URL=https://download.gnome.org/sources/libxml2/2.14/libxml2-2.14.6.tar.xz
XML2_SHA=7ce458a0affeb83f0b55f1f4f9e0e55735dbfc1a9de124ee86fb4a66b597203a
LZFSE_URL=https://github.com/lzfse/lzfse/archive/refs/tags/lzfse-1.0.tar.gz
LZFSE_SHA=cf85f373f09e9177c0b21dbfbb427efaedc02d035d2aade65eb58a3cbf9ad267
. "$HERE/common.sh"  # 13.INIX-638: fetch(), get(), oras() and untar() are shared now (bounded curl retries); REF below stays this bundle's own

key() {
  { hash_recipe_files "$SELF" "$HERE/common.sh"
    cat "$HERE/pip-build.txt" "$HERE/pip-fsapfs.txt" "$HERE/../sdk/xcode_images.py" "$HERE/../sdk/lazy_sdks.py" "$HERE/../sdk/apfs_extract.py" "$HERE/../sdk/tart_reassemble.py" \
      "$HERE/../lld-arm64e/build.sh" "$HERE/../lld-arm64e/provision.sh" "$HERE/../lld-arm64e/lld-arm64e.patch" "$HERE/../lld-arm64e/lld-arm64_32.patch" "$HERE/../lld-arm64e/lld-reexport-order.patch"; } | sha256sum | cut -c1-32
}
REF() { need_reg; echo "$REG/ci/inix-lld-arm64e-inputs:$(key)"; }

case "${1:-}" in
key) key ;;
exists) oras manifest fetch --plain-http "$(REF)" >/dev/null ;;
env)
  echo "export INIX_DOWNLOADS='$DL' INIX_LLD_ARM64E='$LLD/build/bin/ld64.lld' INIX_LLVM_SRC='$LLD/src' INIX_WORK='$ROOT/work'"
  echo "export PATH='$LLD/build/bin':'$ROOT/pydeps/bin':\"\$PATH\" PYTHONPATH='$ROOT/pydeps' INIX_PYDEPS='$ROOT/pydeps'" ;;
build)
  mkdir -p "$DL/llvm-23.1.3" "$DL/swift-6.4.1" "$DL/xcode-27-cirrus" "$ROOT/dl" "$ROOT/deps-src"
  # the pod image has no pip: use the pypa zipapp
  python3 -m pip --version >/dev/null 2>&1 || { mkdir -p "$ROOT/dl"; get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-build.txt" -r "$HERE/pip-fsapfs.txt"
  export PATH="$ROOT/pydeps/bin:$PATH" INIX_PYDEPS="$ROOT/pydeps" PYTHONPATH="$ROOT/pydeps"   # python3 -I ignores PYTHONPATH, so lazy_sdks.py reads INIX_PYDEPS
  # 1. public toolchains, sha256 pinned
  [ -d "$DL/llvm-23.1.3/LLVM-23.1.3-Linux-X64" ] || { get "$LLVM_URL" "$LLVM_SHA" "$ROOT/dl/llvm.tar.xz"; untar "$ROOT/dl/llvm.tar.xz" "$DL/llvm-23.1.3"; }
  [ -d "$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04" ] || { get "$SWIFT_URL" "$SWIFT_SHA" "$ROOT/dl/swift.tgz"; untar "$ROOT/dl/swift.tgz" "$DL/swift-6.4.1"; }
  # the Swift compiler wants libncurses.so.6; unpack the pinned Ubuntu package where dpkg-deb exists (check.py puts it on LD_LIBRARY_PATH)
  if command -v dpkg-deb >/dev/null 2>&1; then get "$NCURSES_URL" "$NCURSES_SHA" "$ROOT/dl/ncurses.deb"; dpkg-deb -x "$ROOT/dl/ncurses.deb" "$DL/swift-6.4.1"; fi
  rm -f "$ROOT/dl/llvm.tar.xz" "$ROOT/dl/swift.tgz"
  # 2. static zstd and libxml2 for the lld link: the pod has no -dev packages
  P=$ROOT/deps
  if [ ! -f "$P/lib/libxml2.a" ]; then
    get "$ZSTD_URL" "$ZSTD_SHA" "$ROOT/dl/zstd.tgz"; get "$XML2_URL" "$XML2_SHA" "$ROOT/dl/xml2.txz"
    untar "$ROOT/dl/zstd.tgz" "$ROOT/deps-src"; untar "$ROOT/dl/xml2.txz" "$ROOT/deps-src"
    CC=$DL/llvm-23.1.3/LLVM-23.1.3-Linux-X64/bin/clang
    make -C "$ROOT/deps-src/zstd-1.5.7/lib" -j8 CC="$CC" libzstd.a PREFIX="$P" >/dev/null
    mkdir -p "$P/lib" "$P/include"; cp "$ROOT/deps-src/zstd-1.5.7/lib/libzstd.a" "$P/lib/"; cp "$ROOT/deps-src/zstd-1.5.7/lib/zstd.h" "$ROOT/deps-src/zstd-1.5.7/lib/zstd_errors.h" "$P/include/"
    cmake -G Ninja -S "$ROOT/deps-src/libxml2-2.14.6" -B "$ROOT/deps-src/xml2-build" -DCMAKE_C_COMPILER="$CC" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF \
      -DLIBXML2_WITH_PYTHON=OFF -DLIBXML2_WITH_ICONV=OFF -DLIBXML2_WITH_LZMA=OFF -DLIBXML2_WITH_ZLIB=OFF -DLIBXML2_WITH_TESTS=OFF -DLIBXML2_WITH_PROGRAMS=OFF \
      -DCMAKE_INSTALL_PREFIX="$P" >/dev/null
    ninja -C "$ROOT/deps-src/xml2-build" install >/dev/null
    [ -f "$P/lib/libxml2.a" ] || cp "$P"/lib*/libxml2.a "$P/lib/"
  fi
  # 3. patched ld64.lld and FileCheck (provision.sh stamps the build, so a restored bundle is not rebuilt)
  INIX_LLD_DEPS=$P sh "$REPO/scripts/lld-arm64e/provision.sh" "$LLD" "$DL" >/dev/null
  # liblzfse for the decmpfs files (pyliblzfse needs Python.h, which the pod lacks)
  if [ ! -f "$ROOT/lib/liblzfse.so" ]; then
    get "$LZFSE_URL" "$LZFSE_SHA" "$ROOT/dl/lzfse.tgz"; untar "$ROOT/dl/lzfse.tgz" "$ROOT/deps-src"; mkdir -p "$ROOT/lib"
    gcc -O2 -shared -fPIC -o "$ROOT/lib/liblzfse.so" $(ls "$ROOT"/deps-src/lzfse-lzfse-1.0/src/*.c | grep -v lzfse_main)
  fi
  export INIX_LIBLZFSE=$ROOT/lib/liblzfse.so
  # 4. the four device SDKs, read lazily from the Cirrus image (no disk reassembly); the stats go with the bundle
  [ -d "$DL/xcode-27-cirrus/sdks/XROS.platform" ] || INIX_LAYER_CACHE="$ROOT/layers" python3 -I "$REPO/scripts/sdk/lazy_sdks.py" extract --out "$DL/xcode-27-cirrus/sdks" $(python3 -I "$REPO/scripts/sdk/xcode_images.py" stable-args) --layers "${INIX_LAZY_LAYERS:-6}" --stats "$ROOT/lazy-stats.json"
  rm -rf "$ROOT/dl" "$ROOT/deps-src" "$ROOT/layers" ;;
push)
  tar -C "$ROOT" -cf - downloads lld-work pydeps lazy-stats.json | gzip -1 > "$ROOT/bundle.tgz"
  (cd "$ROOT" && oras push --plain-http "$(REF)" bundle.tgz:application/vnd.inix.lld-arm64e-inputs.v1.tar+gzip) ;;
pull)
  mkdir -p "$ROOT/pull"; oras pull --plain-http "$(REF)" -o "$ROOT/pull"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$ROOT"; rm -rf "$ROOT/pull" ;;
*) sed -n 2,11p "$0"; exit 2 ;;
esac
