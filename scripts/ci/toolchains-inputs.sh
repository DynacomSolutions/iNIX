#!/bin/sh
# INIX-433: the pinned toolchains that cannot be rebuilt in a pod, as one registry artefact per toolchain keyed by a content hash (toolchains.lock).
# Usage: toolchains-inputs.sh key | exists | build | pull [ITEM...] | env | lock DIR | publish DIR [ITEM...]      (ROOT = $INIX_TOOLCHAINS_ROOT, default $CI_SCRATCH/toolchains)
#   lock     host: hash every toolchain under DIR (.data/DynacomSolutions/iNIX/toolchains) into scripts/ci/toolchains.lock
#   publish  host: check DIR against the lock, then push each toolchain to the registry (needs REGISTRY_USER and REGISTRY_PASSWORD, and INIX_CI_REGISTRY if
#            the cluster name does not resolve). The host copies are only read, never moved or deleted.
#   build    CI, on a miss: fails. These toolchains were built on the host from pinned sources (their READMEs), so a pod does not rebuild them. Run `publish` on the host.
#   pull     restore ITEMs (default: viraptor-actool) under ROOT
#   env      exports INIX_VIRAPTOR_ACTOOL, INIX_VIRAPTOR, INIX_SWBUILD for the items present
# The registry is private and cluster-internal; nothing here leaves the private registry.
set -eu
SELF=$(realpath "$0"); HERE=$(dirname "$SELF")
ROOT=${INIX_TOOLCHAINS_ROOT:-${CI_SCRATCH:-/tmp/ci}/toolchains}; LOCK=$HERE/toolchains.lock; NAME=
. "$HERE/common.sh"
ITEMS="viraptor-actool wine-11.19-amd64 metal-wine-cache apple-macros-plugin swift-build-patched offline-rebuild swift-build-relocatable"
DEFAULT="viraptor-actool"
tree() { python3 -I "$HERE/toolchain_tree.py" "$@"; }
iref() { echo "$REG/ci/inix-toolchain-$1:$(tree get "$LOCK" "$1")"; }
key() { sha256sum "$LOCK" | cut -c1-32; }
each_exists() { for i in "$@"; do oras manifest fetch --plain-http "$(iref "$i")" >/dev/null || { echo "missing in registry: $i" >&2; return 1; }; done; }

case "${1:-}" in
key) key ;;
exists) each_exists $ITEMS ;;
build) echo "toolchains are not in the registry cache for lock $(key); run 'scripts/ci/toolchains-inputs.sh publish <toolchains dir>' on the host" >&2; exit 1 ;;
env)
  T=$ROOT
  [ -x "$T/viraptor-actool/actool" ] && echo "export INIX_VIRAPTOR_ACTOOL='$T/viraptor-actool/actool' INIX_VIRAPTOR='$T/viraptor-actool/actool'"
  [ -x "$T/wine-11.19-amd64/bin/wine" ] && echo "export INIX_WINE='$T/wine-11.19-amd64/bin/wine'"
  [ -d "$T/metal-wine-cache" ] && echo "export INIX_METAL_CACHE='$T/metal-wine-cache'"
  [ -x "$T/swift-build-patched/swbuild" ] && echo "export INIX_SWBUILD='$T/swift-build-patched/swbuild'"
  # INIX-653, INIX-658: the relocatable copies ($ORIGIN-relative RUNPATH, Swift runtime beside them) run without LD_LIBRARY_PATH; preferred when pulled
  [ -x "$T/swift-build-relocatable/swbuild" ] && echo "export INIX_SWBUILD='$T/swift-build-relocatable/swbuild'"
  true ;;
pull)
  shift; mkdir -p "$ROOT"
  for i in ${*:-$DEFAULT}; do
    mkdir -p "$ROOT/pull"; oras pull --plain-http "$(iref "$i")" -o "$ROOT/pull"; tar -xzf "$ROOT/pull/$i.tgz" -C "$ROOT"; rm -rf "$ROOT/pull"
    got=$(tree hash "$ROOT/$i" | cut -d' ' -f1 | cut -c1-32); [ "$got" = "$(tree get "$LOCK" "$i")" ] || { echo "$i: restored tree hash $got does not match the lock" >&2; exit 1; }
  done ;;
lock) shift; tree lock "$1" $ITEMS > "$LOCK"; cat "$LOCK" ;;
publish)
  src=$2; shift 2
  for i in ${*:-$ITEMS}; do
    got=$(tree hash "$src/$i" | cut -d' ' -f1 | cut -c1-32); [ "$got" = "$(tree get "$LOCK" "$i")" ] || { echo "$i: $src/$i does not match the lock" >&2; exit 1; }
    if oras manifest fetch --plain-http "$(iref "$i")" >/dev/null 2>&1; then echo "$i: already in the registry"; continue; fi
    mkdir -p "$ROOT"; tar -C "$src" --no-wildcards-match-slash --exclude="$i/*.lock" --exclude="$i/*/run.lock" --exclude="$i/*/prefix" --exclude="$i/*/prefix-*" -cf - "$i" | gzip -1 > "$ROOT/$i.tgz"
    (cd "$ROOT" && oras push --plain-http "$(iref "$i")" "$i.tgz:application/vnd.inix.toolchain.v1.tar+gzip"); rm -f "$ROOT/$i.tgz"
  done ;;
*) sed -n 2,12p "$0"; exit 2 ;;
esac
