#!/bin/sh
# 13.INIX-905: restore one input recipe for a `toolchain` shard of ci.yml with fewer bytes than `<recipe>.sh pull`.
# Usage: toolchain-restore.sh pull RECIPE   restore RECIPE (lld-inputs and xcode-inputs take the short way, any other recipe runs `RECIPE.sh pull`)
#        toolchain-restore.sh pack RECIPE   (inputs job) push the short artefact of RECIPE unless it is there. Best effort: a failure is a warning, because pull falls back.
# Not hashed by any key(): the keys of lld-inputs.sh and xcode-inputs.sh stay as they are, so no bundle is rebuilt.
#   lld-inputs   A toolchain cell reads only lld-work and pydeps of the bundle. Its downloads folder (LLVM, Swift, four device SDKs, most of the 18 GB) is never read,
#                because every cell that lists lld-inputs also lists xcode-inputs, which sorts later and so sets INIX_DOWNLOADS, INIX_DATA and INIX_WORK.
#                The short artefact is ci/inix-lld-trim:0.0.0-KEY (one gzip layer of lld-work and pydeps). Without a usable one, pull runs lld-inputs.sh pull.
#   xcode-inputs The trimmed zstd tree that consumers read (ci/inix-xcode-trim, about 2 GB), unpacked into a node cache (.github/actions/setup/toolchain-cache.sh),
#                then the steps of xcode-inputs.sh pull that make the Darwin Swift SDK bundle. Without the zstd artefact, toolchain-cache.sh unpacks the full bundle with the
#                same trim. $ROOT/downloads is a folder of links into the node's tree, so nothing writes into the shared tree. xcode-inputs.sh env needs no change.
# 13.INIX-905: the restore of both bundles took 3 to 4.5 min (xcode-inputs) and 9 to 11 min (lld-inputs) in a toolchain job, eleven jobs pulling 5 GB bundles at once over one link.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF"); REPO=$(dirname "$(dirname "$HERE")")
CMD=${1:?usage: toolchain-restore.sh pull|pack RECIPE}; R=${2:?usage: toolchain-restore.sh pull|pack RECIPE}
case $CMD in pull | pack) ;; *) echo "usage: toolchain-restore.sh pull|pack RECIPE" >&2; exit 2 ;; esac
LLD_TYPE=application/vnd.inix.lld-trim.v1.tar+gzip

lld() {
  ROOT=${INIX_CI_ROOT:-${CI_SCRATCH:-/tmp/ci}/inputs}; NAME=inix-lld-trim
  . "$HERE/common.sh"
  T=$REG/ci/$NAME:0.0.0-$(sh "$HERE/lld-inputs.sh" key)
  # a whole tree: ld64.lld, the patch stamp (provision.sh writes it last, after the whole of build.sh) and the lit packages. build.sh builds build/bin/FileCheck only when
  # FileCheck is not on PATH, and the org runner image has it in /usr/local/bin, so a real bundle has no build/bin/FileCheck: one of the two must exist.
  ok() { [ -x "$ROOT/lld-work/build/bin/ld64.lld" ] && { [ -x "$ROOT/lld-work/build/bin/FileCheck" ] || command -v FileCheck >/dev/null 2>&1; } && [ -f "$ROOT/lld-work/patch.sha256" ] && [ -x "$ROOT/pydeps/bin/lit" ]; }
  case $CMD in
  pull)
    # any failure of the short artefact (not only a missing one) falls back to the full bundle
    if oras manifest fetch --plain-http "$T" >/dev/null 2>&1 && mkdir -p "$ROOT/pull" && oras pull --plain-http "$T" -o "$ROOT/pull" && tar -xzf "$ROOT/pull/lld-trim.tgz" -C "$ROOT" && ok; then
      rm -rf "$ROOT/pull"
    else
      echo "toolchain-restore: no usable $T, pulling the full lld-inputs bundle" >&2
      rm -rf "$ROOT/pull" "$ROOT/lld-work" "$ROOT/pydeps"
      sh "$HERE/lld-inputs.sh" pull
    fi ;;
  pack)
    if oras manifest fetch --plain-http "$T" >/dev/null 2>&1; then echo "toolchain-restore: $T already there"; exit 0; fi
    # a job that built the bundle holds it already, but build-unless-pushed.sh can kill a build part way: use a local tree only when it is whole, else take the full bundle
    ok || { rm -rf "$ROOT/lld-work" "$ROOT/pydeps"; sh "$HERE/lld-inputs.sh" pull; }
    ok || { echo "toolchain-restore: the lld-inputs tree is not whole, not pushing $T" >&2; exit 1; }
    W=${CI_SCRATCH:-${TMPDIR:-/tmp}}/lld-trim-pack; rm -rf "$W"; mkdir -p "$W"
    tar -C "$ROOT" -cf - lld-work pydeps | gzip -1 > "$W/lld-trim.tgz"; ls -l "$W/lld-trim.tgz"
    (cd "$W" && oras push --plain-http "$T" "lld-trim.tgz:$LLD_TYPE")
    rm -rf "$W" ;;
  esac
}

xcode() {
  ROOT=${INIX_XCODE_ROOT:-${CI_SCRATCH:-/tmp/ci}/xcode-inputs}; NAME=inix-xcode-inputs; DL=$ROOT/downloads
  . "$HERE/common.sh"
  KEY=$(sh "$HERE/xcode-inputs.sh" key); KEEP=0.0.0-$KEY; export ROOT REG NAME KEY KEEP
  [ "$CMD" = pull ] || { echo "toolchain-restore: xcode-inputs has no pack here (consumer-setup.yml packs ci/inix-xcode-trim)" >&2; exit 0; }
  TC=$(sh "$REPO/.github/actions/setup/toolchain-cache.sh" pull)
  # a folder of links, in the layout xcode-inputs.sh pull leaves: rcodesign sits one level lower, where scripts/repro-signed/build.py globs for it
  rm -rf "$DL"; mkdir -p "$DL"
  for e in "$TC"/downloads/*; do ln -s "$e" "$DL/$(basename "$e")"; done
  rm -f "$DL/rcodesign-0.29.0"; mkdir -p "$DL/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl"
  ln -s "$TC/downloads/rcodesign-0.29.0/rcodesign" "$DL/rcodesign-0.29.0/rcodesign"
  ln -s ../rcodesign "$DL/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl/rcodesign"
  # as xcode-inputs.sh pull: the macro server where the macro cells look for it, and the Darwin Swift SDK bundle
  OAM_HOME=${HOME:-/root}/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer
  [ -e "$OAM_HOME" ] || { mkdir -p "$(dirname "$OAM_HOME")"; cp "$DL/openapplemacros/OpenAppleMacrosServer" "$OAM_HOME"; }
  BUNDLE=$(dirname "$OAM_HOME")
  [ -e "$BUNDLE/swift-sdk.json" ] || python3 -I "$HERE/darwin_bundle.py" --downloads "$DL" --out "$BUNDLE"
}

case $R in
lld-inputs) lld ;;
xcode-inputs) xcode ;;
*) [ "$CMD" = pull ] || exit 0; sh "$HERE/$R.sh" pull ;;
esac
