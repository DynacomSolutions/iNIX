#!/bin/sh
# Standardised consumer CI remote/BuildKit & distributed Metal shader cache wrapper.
# Delegates to scripts/ci/remote_cache.py and scripts/ci/metal_cache_sync.py using python3 -I.
#
# Usage:
#   remote-cache.sh key --toolchain-digest D --target-triple T --sdk-version S [--input P | --manifest-hash H]
#   remote-cache.sh actions-cache --cache-root DIR --toolchain-digest D --target-triple T --sdk-version S [...]
#   remote-cache.sh buildkit-flags --registry-ref REF --target-triple T --sdk-version S --toolchain-digest D [...]
#   remote-cache.sh dirs --cache-root DIR [--create] [--format json|env]
#   remote-cache.sh pack --source-dir DIR --archive FILE.tar.gz --key KEY
#   remote-cache.sh unpack --archive FILE.tar.gz --dest-dir DIR (--expected-key KEY | --allow-any-key) [--strict]
#   remote-cache.sh metal-pack --cache-dir DIR --archive FILE.tar.gz [--evict-corrupt]
#   remote-cache.sh metal-unpack --archive FILE.tar.gz --dest-dir DIR [--strict]
#   remote-cache.sh metal-merge --dest-dir DIR --archive FILE.tar.gz [--strict]
set -eu

SELF=$(realpath "$0")
HERE=$(dirname "$SELF")
REPO=$(dirname "$(dirname "$(dirname "$HERE")")")
REMOTE_PY="$REPO/scripts/ci/remote_cache.py"
METAL_PY="$REPO/scripts/ci/metal_cache_sync.py"

sub="${1:-}"
if [ -z "$sub" ]; then
  sed -n '2,14p' "$0" >&2
  exit 2
fi
shift

case "$sub" in
  key|actions-cache|buildkit-flags|dirs|pack|unpack)
    exec python3 -I "$REMOTE_PY" "$sub" "$@"
    ;;
  metal-digest)
    exec python3 -I "$METAL_PY" digest "$@"
    ;;
  metal-pack)
    exec python3 -I "$METAL_PY" pack "$@"
    ;;
  metal-unpack)
    exec python3 -I "$METAL_PY" unpack "$@"
    ;;
  metal-merge)
    exec python3 -I "$METAL_PY" merge "$@"
    ;;
  *)
    echo "remote-cache.sh: unknown subcommand '$sub'" >&2
    exit 2
    ;;
esac
