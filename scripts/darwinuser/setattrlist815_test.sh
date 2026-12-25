#!/bin/sh
# 15.815: build and run the deterministic host unit test for dxrun/setattrlist.h (no Darwin root needed).
#   sh scripts/darwinuser/setattrlist815_test.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/setattrlist815.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v "$c" >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "setattrlist815: no host C compiler (clang, gcc or cc)" >&2; exit 2; }
"$cc" -std=gnu11 -O2 -g -Wall -Wextra -Werror -Wno-unused-function -I"$here/dxrun" -o "$tmp/t" "$here/setattrlist815_test.c"
"$tmp/t" "$tmp"
