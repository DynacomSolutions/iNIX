#!/bin/sh
# 10.INIX-840: the two inputs of the simulator build of examples/xcodegen-protobuf (SwiftProtobuf's build plugin) as one registry artefact:
#   swift-protobuf   the git checkout of tag 1.28.2 at commit ebc7251dd5b37f627c93698e4374084d98409633 (one commit deep), with its .git folder
#   protoc           protoc-36.2-linux-x86_64.zip, the compiler the plugin runs (PROTOC_PATH), SHA-256 121f6c7a...4278
# The owner approved both pins for CI runners on 25 Nov 2026 (10.INIX-913): only these two fetches, each checked (the commit, the SHA-256). As every input recipe does,
# the dxinputs job builds on a registry miss (one fetch, then `push`) and every lane job pulls from the registry and checks both pins again. The artefact key hashes
# this file alone, so a change of a pin or of the layout is a new build and push.
# Usage: protobuf-inputs.sh key | exists | build | push | pull DEST     (ROOT = $INIX_PROTOBUF_ROOT, default $CI_SCRATCH/protobuf-inputs, else /tmp/ci/protobuf-inputs)
#   build  fetch the commit with git and the zip with curl into ROOT/protobuf (the two approved fetches), check both pins
#   pull   restore the artefact into DEST: DEST/swift-protobuf (the checkout), DEST/protoc/bin/protoc; checks the commit, the SHA-256 and `libprotoc 36.2`
#          (exit 1 on a registry miss or a failed check). inix-xcodebuild reads PROTOC_PATH=DEST/protoc/bin/protoc; the checkout goes to DERIVED/build-PLATFORM/pkgs/COMMIT/swift-protobuf.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF")
ROOT=${INIX_PROTOBUF_ROOT:-${CI_SCRATCH:-/tmp/ci}/protobuf-inputs}; NAME=inix-protobuf-inputs
SP_URL=https://github.com/apple/swift-protobuf.git
SP_TAG=1.28.2
SP_COMMIT=ebc7251dd5b37f627c93698e4374084d98409633
PC_URL=https://github.com/protocolbuffers/protobuf/releases/download/v36.2/protoc-36.2-linux-x86_64.zip
PC_SHA=121f6c7afe1d4d0e3ea6aab9432038599250134cbf4474cb1167d2c7decd4278
. "$HERE/common.sh"
. "$HERE/linux-host.sh"
if [ "$linux_arch" = aarch64 ]; then
  PC_URL=https://github.com/protocolbuffers/protobuf/releases/download/v36.2/protoc-36.2-linux-aarch_64.zip
  PC_SHA=8b8f18bd2b30346efbc698dd5a73dd7c805f3ef8380f6dfc95c768f3f1852f6a
fi
PC_ZIP=${PC_URL##*/}
key() { { echo "$linux_arch"; hash_recipe_files "$SELF" "$HERE/common.sh"; } | sha256sum | cut -c1-32; }
check() {  # DIR (holds swift-protobuf/ and the zip): the commit and the SHA-256 are the pins
  [ "$(git -c core.hooksPath=/dev/null -C "$1/swift-protobuf" rev-parse HEAD)" = "$SP_COMMIT" ] || { echo "protobuf-inputs: swift-protobuf is not at commit $SP_COMMIT" >&2; return 1; }
  # the commit id covers its tree: fsck checks that every object hashes to its name, and status that the files are that tree (no change, no extra file)
  git -c core.hooksPath=/dev/null -C "$1/swift-protobuf" fsck --no-dangling >/dev/null 2>&1 || { echo "protobuf-inputs: swift-protobuf objects fail git fsck" >&2; return 1; }
  [ -z "$(git -c core.hooksPath=/dev/null -C "$1/swift-protobuf" status --porcelain --ignored 2>&1)" ] || { echo "protobuf-inputs: swift-protobuf files differ from commit $SP_COMMIT" >&2; return 1; }
  [ "$(sha256sum "$1/$PC_ZIP" | cut -d' ' -f1)" = "$PC_SHA" ] || { echo "protobuf-inputs: $PC_ZIP does not have SHA-256 $PC_SHA" >&2; return 1; }
}
case "${1:-}" in
key) key ;;
exists) exists ;;
build)
  rm -rf "$ROOT/protobuf"; mkdir -p "$ROOT/protobuf/swift-protobuf"
  g() { git -c core.hooksPath=/dev/null -C "$ROOT/protobuf/swift-protobuf" "$@"; }
  g init -q; g remote add origin "$SP_URL"
  g fetch -q --depth 1 --no-recurse-submodules origin "$SP_COMMIT"
  g -c advice.detachedHead=false checkout -q FETCH_HEAD
  g tag "$SP_TAG"
  get "$PC_URL" "$PC_SHA" "$ROOT/protobuf/$PC_ZIP"
  check "$ROOT/protobuf"
  printf 'swift-protobuf %s %s\nprotoc %s sha256 %s\n' "$SP_TAG" "$SP_COMMIT" "$PC_ZIP" "$PC_SHA" > "$ROOT/protobuf/BUILDINFO" ;;
push) pack_push application/vnd.inix.protobuf-inputs.v1.tar+gzip protobuf ;;
pull)
  D=${2:?usage: protobuf-inputs.sh pull DEST}
  mkdir -p "$ROOT/pull"; oras pull --plain-http "$(REF)" -o "$ROOT/pull" >&2 || { rm -rf "$ROOT/pull"; exit 1; }
  rm -rf "$D.new"; mkdir -p "$D.new"; tar -xzf "$ROOT/pull/bundle.tgz" -C "$D.new"; rm -rf "$ROOT/pull"
  check "$D.new/protobuf" || { rm -rf "$D.new"; exit 1; }
  # protoc: only bin/protoc and include/ of the zip, with Python's zipfile (no unzip on a runner); the mode bits of the zip are kept
  mkdir -p "$D.new/protobuf/protoc"
  python3 -I -c '
import os, sys, zipfile
z = zipfile.ZipFile(sys.argv[1]); out = sys.argv[2]
for i in z.infolist():
    p = os.path.normpath(os.path.join(out, i.filename))
    if p != out and not p.startswith(out + os.sep): sys.exit("protobuf-inputs: zip member outside the folder: " + i.filename)
    if i.is_dir(): os.makedirs(p, exist_ok=True); continue
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f: f.write(z.read(i))
    os.chmod(p, ((i.external_attr >> 16) & 0o777) or 0o644)
' "$D.new/protobuf/$PC_ZIP" "$D.new/protobuf/protoc"
  v=$("$D.new/protobuf/protoc/bin/protoc" --version) || v=
  [ "$v" = "libprotoc 36.2" ] || { echo "protobuf-inputs: protoc says '$v', want 'libprotoc 36.2'" >&2; rm -rf "$D.new"; exit 1; }
  rm -rf "$D"; mv "$D.new/protobuf" "$D"; rm -rf "$D.new" ;;
*) sed -n 2,13p "$0"; exit 2 ;;
esac
