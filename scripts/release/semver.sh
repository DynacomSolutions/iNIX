#!/bin/sh
# mo-v3vqcw: succeed only when VERSION is one semantic version X.Y.Z[-PRERELEASE][+BUILD] without a leading v, so it is safe in a tag, a pattern and a path.
#   sh scripts/release/semver.sh VERSION
set -eu
[ $# -eq 1 ] || { sed -n 2,3p "$0" >&2; exit 2; }
semver='(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?'
[ "$(printf '%s\n' "$1" | wc -l)" -eq 1 ] && printf '%s\n' "$1" | LC_ALL=C grep -Eqx "$semver" || { echo "'$1' is not a semantic version X.Y.Z[-PRERELEASE][+BUILD]" >&2; exit 2; }
