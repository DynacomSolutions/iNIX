#!/bin/sh
# INIX-433: the Xcode 27 SDK tree and the public tools every platform group (ios, tvos, macos, watchos, visionos) reads, as one registry-cached bundle.
# Usage: xcode-inputs.sh key | exists | build | push | pull | env      (ROOT = $INIX_XCODE_ROOT, default $CI_SCRATCH/xcode-inputs, else /tmp/ci/xcode-inputs)
#   build  SDKs + Contents/version.plist + inspect.json from the public Cirrus image (scripts/sdk/lazy_xcode.py, no Apple login, no disk reassembly),
#          LLVM 23.1.3 and Swift 6.4.1 (sha256 pinned, same as lld-inputs.sh) and rcodesign 0.29.0, laid out as an INIX_DOWNLOADS tree
#   pull   unpack the bundle, copy OpenAppleMacrosServer to ~/.swiftpm/swift-sdks/darwin.artifactbundle/ (the default of the macro cells) and assemble the Darwin Swift SDK bundle there (darwin_bundle.py)
#   env    exports INIX_DOWNLOADS, INIX_DATA (watchos and macos cells take DATA/downloads), INIX_RCODESIGN, INIX_WORK
# 5.INIX-518: the SDK tree is the stable pin, Xcode 27.1 (xcode_images.py STABLE); the build fails if the tree is not exactly that.
# One bundle for every group, built once by the `inputs` job. Same registry and credentials as lld-inputs.sh.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
ROOT=${INIX_XCODE_ROOT:-${CI_SCRATCH:-/tmp/ci}/xcode-inputs}; NAME=inix-xcode-inputs; DL=$ROOT/downloads
. "$HERE/common.sh"
PIP_URL=https://bootstrap.pypa.io/pip/zipapp/pip-26.2.2.pyz
PIP_SHA=e5ef64ef63ff89a746014ad81658b76c1940385fdcdbc4fcbfa6e3ef1887352d
LLVM_URL=https://github.com/llvm/llvm-project/releases/download/llvmorg-23.1.3/LLVM-23.1.3-Linux-X64.tar.xz
LLVM_SHA=ca9fe385a5d9e2d88132dc0e23a00e9f87f38fa75f67207b5e457d208e71d013
SWIFT_URL=https://download.swift.org/swift-6.4.1-release/ubuntu2404/swift-6.4.1-RELEASE/swift-6.4.1-RELEASE-ubuntu24.04.tar.gz
SWIFT_SHA=7d246c7114077ad01dba4ad897628446ada4c489d6c7dbcf39ae3f25cbe17e8b
# Debian's .deb carries data.tar.xz (Ubuntu's is zstd, which the pod's Python cannot read).
NCURSES_URL=http://deb.debian.org/debian/pool/main/n/ncurses/libncurses6_6.4-4_amd64.deb
NCURSES_SHA=72300f09f02669c06c99b641ea795d52300ec7eb65eaccddf7bc3b72934f0ef5
TINFO_URL=http://deb.debian.org/debian/pool/main/n/ncurses/libtinfo6_6.4-4_amd64.deb
TINFO_SHA=072d908f38f51090ca28ca5afa3b46b2957dc61fe35094c0b851426859a49a51
OAM_URL=https://github.com/xtool-org/OpenAppleMacros/releases/download/v1.3.0/OpenAppleMacrosServer-x86_64
OAM_SHA=bc804ac517a4f1df270bacb655c9f7f57635bb4484dd536740b2516ae7a7b441
OAM_HOME=${HOME:-/root}/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer   # where the cells look for the macro server by default
LZFSE_URL=https://github.com/lzfse/lzfse/archive/refs/tags/lzfse-1.0.tar.gz
LZFSE_SHA=cf85f373f09e9177c0b21dbfbb427efaedc02d035d2aade65eb58a3cbf9ad267
XORRISO_URL=https://ftp.gnu.org/gnu/xorriso/xorriso-1.5.8.pl02.tar.gz
XORRISO_SHA=b1455ecafbf0692ddafe1d71002a96f2ce2d77f4deae602678261ce033f97bc8
RCS_URL=https://github.com/indygreg/apple-platform-rs/releases/download/apple-codesign%2F0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl.tar.gz
RCS_SHA=dbe85cedd8ee4217b64e9a0e4c2aef92ab8bcaaa41f20bde99781ff02e600002

# 10.INIX-938: the key names the pushed bundle (downloads, pydeps, lazy-stats.json), so it hashes what the build reads and nothing else. Left out:
#   darwin_bundle.py and darwin-ld64-trampoline.sh run after the unpack (the pull arm below and setup.sh), and no byte of the bundle reads them;
#   the pull arm of this file, for the same reason (it reads the unpacked tree and writes outside it). selftest_xcode_key.py proves both.
# An edit to the build, push or env arm, to a pin, to common.sh or to a build script of scripts/sdk still changes the key. The sed drops every line from
# `pull)` up to (not including) the `*)` arm. If a marker is gone the self-test fails.
key() {
  { sed '/^pull)$/,/^\*)/{/^\*)/!d;}' "$SELF" | hash_recipe_files
    hash_recipe_files "$HERE/common.sh"
    cat "$HERE/pip-fsapfs.txt" "$HERE/../sdk/xcode_images.py" "$HERE/../sdk/lazy_sdks.py" "$HERE/../sdk/lazy_xcode.py" "$HERE/../sdk/sdkextract.py" \
      "$HERE/../sdk/apfs_extract.py" "$HERE/../sdk/tart_reassemble.py"; } | sha256sum | cut -c1-32
}

case "${1:-}" in
key) key ;;
exists) exists ;;
env) echo "export INIX_DOWNLOADS='$DL' INIX_DATA='$ROOT' INIX_RCODESIGN='$DL/rcodesign-0.29.0/rcodesign' INIX_WORK='$ROOT/work' PATH='$DL/xorriso/bin':\$PATH" ;;
build)
  mkdir -p "$DL/llvm-23.1.3" "$DL/swift-6.4.1" "$DL/xcode-27-cirrus" "$DL/rcodesign-0.29.0" "$ROOT/dl" "$ROOT/deps-src"
  python3 -m pip --version >/dev/null 2>&1 || { mkdir -p "$ROOT/dl"; get "$PIP_URL" "$PIP_SHA" "$ROOT/dl/pip.pyz"; PIPRUN="python3 $ROOT/dl/pip.pyz"; }
  ${PIPRUN:-python3 -m pip} install --quiet --break-system-packages --target "$ROOT/pydeps" --require-hashes -r "$HERE/pip-fsapfs.txt"
  export INIX_PYDEPS="$ROOT/pydeps"   # python3 -I ignores PYTHONPATH, so lazy_sdks.py reads INIX_PYDEPS
  [ -d "$DL/llvm-23.1.3/LLVM-23.1.3-Linux-X64" ] || { get "$LLVM_URL" "$LLVM_SHA" "$ROOT/dl/llvm.tar.xz"; untar "$ROOT/dl/llvm.tar.xz" "$DL/llvm-23.1.3"; }
  [ -d "$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04" ] || { get "$SWIFT_URL" "$SWIFT_SHA" "$ROOT/dl/swift.tgz"; untar "$ROOT/dl/swift.tgz" "$DL/swift-6.4.1"; }
  # swiftc wants libncurses.so.6 (and that wants libtinfo.so.6); the runner image lacks them and several cells drop LD_LIBRARY_PATH. Put both into lib/swift/linux,
  # which is on the RUNPATH of every Swift tool ($ORIGIN/../lib/swift/linux), so they load without any environment. The pod has no dpkg-deb: read the .deb in Python.
  SWL=$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/lib/swift/linux
  for lib in "ncurses $NCURSES_URL $NCURSES_SHA" "tinfo $TINFO_URL $TINFO_SHA"; do
    set -- $lib
    if [ ! -s "$SWL/lib$1.so.6" ]; then
      get "$2" "$3" "$ROOT/dl/$1.deb"
      python3 -I -c '
import io, sys, tarfile
d = open(sys.argv[1], "rb").read(); i = 8   # an ar archive: 8-byte magic, then 60-byte member headers
while i < len(d):
    n = d[i:i+16].decode().strip(); s = int(d[i+48:i+58]); i += 60
    if n.startswith("data.tar"):
        t = tarfile.open(fileobj=io.BytesIO(d[i:i+s]))
        m = [m for m in t if m.isfile() and "/" + sys.argv[3] + ".so.6." in m.name][0]
        open(sys.argv[2] + "/" + sys.argv[3] + ".so.6", "wb").write(t.extractfile(m).read())
    i += s + (s & 1)
' "$ROOT/dl/$1.deb" "$SWL" "lib$1"
      [ -s "$SWL/lib$1.so.6" ]
    fi
  done
  [ -f "$DL/openapplemacros/OpenAppleMacrosServer" ] || { mkdir -p "$DL/openapplemacros"; get "$OAM_URL" "$OAM_SHA" "$DL/openapplemacros/OpenAppleMacrosServer"; chmod +x "$DL/openapplemacros/OpenAppleMacrosServer"; }
  if [ ! -x "$DL/rcodesign-0.29.0/rcodesign" ]; then
    get "$RCS_URL" "$RCS_SHA" "$ROOT/dl/rcs.tgz"; untar "$ROOT/dl/rcs.tgz" "$ROOT/dl/rcs"; cp "$ROOT"/dl/rcs/*/rcodesign "$DL/rcodesign-0.29.0/rcodesign"
  fi
  # 10.INIX-474: the pod has no xorriso, which repro-signed packages the .dmg with; built static-ish from source (no readline, acl, xattr or zlib)
  if [ ! -x "$DL/xorriso/bin/xorriso" ]; then
    get "$XORRISO_URL" "$XORRISO_SHA" "$ROOT/dl/xorriso.tgz"; untar "$ROOT/dl/xorriso.tgz" "$ROOT/deps-src"
    (cd "$ROOT"/deps-src/xorriso-* && ./configure --prefix="$DL/xorriso" --disable-libreadline --disable-libacl --disable-xattr --disable-zlib >/dev/null && make -j4 >/dev/null && make install >/dev/null)
  fi
  if [ ! -f "$ROOT/lib/liblzfse.so" ]; then
    get "$LZFSE_URL" "$LZFSE_SHA" "$ROOT/dl/lzfse.tgz"; untar "$ROOT/dl/lzfse.tgz" "$ROOT/deps-src"; mkdir -p "$ROOT/lib"
    gcc -O2 -shared -fPIC -o "$ROOT/lib/liblzfse.so" $(ls "$ROOT"/deps-src/lzfse-lzfse-1.0/src/*.c | grep -v lzfse_main)
  fi
  export INIX_LIBLZFSE=$ROOT/lib/liblzfse.so
  X=$DL/xcode-27-cirrus
  # 5.INIX-518: the tree name stays xcode-27-cirrus (the Xcode 27 line), but it is built from the stable pin (STABLE in xcode_images.py: Xcode 27.1, macOS SDK 27.0)
  STABLE_ARGS=$(python3 -I "$REPO/scripts/sdk/xcode_images.py" stable-args)
  [ -f "$X/inspect.json" ] || INIX_LAYER_CACHE="$ROOT/layers" python3 -I "$REPO/scripts/sdk/lazy_xcode.py" extract --out "$X" $STABLE_ARGS --layers "${INIX_LAZY_LAYERS:-16}" --stats "$ROOT/lazy-stats.json"
  # the cells read manifest.json for the retrieval time; the registry manifest of the pinned image is its source
  [ -f "$X/manifest.json" ] || python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import lazy_sdks as L, json; L.PIN = L.xcode_images.PINS[L.xcode_images.STABLE["pin"]]; json.dump(L.Registry().manifest(), open(sys.argv[2], "w"))' "$REPO/scripts/sdk" "$X/manifest.json"
  python3 -I "$REPO/scripts/sdk/xcode_images.py" tree-check "$X"
  rm -rf "$ROOT/dl" "$ROOT/deps-src" "$ROOT/layers" ;;
push) pack_push application/vnd.inix.xcode-inputs.v1.tar+gzip downloads pydeps lazy-stats.json ;;
pull)
  pull_unpack
  # the macro cells read the server from the global Swift SDK bundle path; the pod is fresh, so nothing there is overwritten
  [ -e "$OAM_HOME" ] || { mkdir -p "$(dirname "$OAM_HOME")"; cp "$DL/openapplemacros/OpenAppleMacrosServer" "$OAM_HOME"; }
  # 10.INIX-474: the cells that read the Darwin Swift SDK bundle (perf spm-swiftbuild) get it assembled from the SDKs and toolchain subset above; the host's xtool bundle is not rebuilt
  BUNDLE=$(dirname "$OAM_HOME")
  [ -e "$BUNDLE/swift-sdk.json" ] || python3 -I "$HERE/darwin_bundle.py" --downloads "$DL" --out "$BUNDLE"
  # the host keeps rcodesign at rcodesign-0.29.0/<archive dir>/rcodesign (scripts/repro-signed/build.py globs it); the pod has it one level up
  [ -e "$DL"/rcodesign-0.29.0/*/rcodesign ] || { mkdir -p "$DL/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl"; ln -s ../rcodesign "$DL/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl/rcodesign"; } ;;
*) sed -n 2,9p "$0"; exit 2 ;;
esac
