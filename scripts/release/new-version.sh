#!/bin/sh
# mo-v3vqcw: succeed only when the remote of this checkout answered that no version equal to VERSION is released. An error of git or the network is not "new".
#   sh scripts/release/new-version.sh VERSION
# Versions that differ only in +BUILD are equal (semver.org, 10), and they have the same image tag, which cannot hold a plus sign.
set -eu
[ $# -eq 1 ] || { sed -n 2,4p "$0" >&2; exit 2; }
sh "$(dirname "$0")/semver.sh" "$1"  # git ls-remote reads a pattern: "*" would match, or not match, any tag
v=${1%%+*}
rc=0; old=$(git ls-remote --exit-code --tags --refs origin "refs/tags/v$v" "refs/tags/v$v+*") || rc=$?
case $rc in
2) echo "v$1 is a new version" ;;  # git-ls-remote(1): 2 when no matching ref is found
0) echo "v$1 is released already: $(printf '%s\n' "$old" | sed 's|.*refs/tags/||' | tr '\n' ' ')" >&2; exit 1 ;;
*) echo "cannot read the tags of origin (git ls-remote: $rc), so v$1 may be released already" >&2; exit 1 ;;
esac
