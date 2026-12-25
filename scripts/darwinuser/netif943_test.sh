#!/bin/sh
# 10.INIX-943: build and run the host test of dxrun's interface state (a plain host program, no Darwin root needed).
#   sh scripts/darwinuser/netif943_test.sh [NETIF_C]     default: dxrun/netif.c next to this script
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src=${1:-$here/dxrun/netif.c}
tmp=$(mktemp -d "${TMPDIR:-/tmp}/netif943.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v $c >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "netif943: no host C compiler (clang, gcc or cc)" >&2; exit 2; }
"$cc" -DDX_NETIF_HOST "-DNETIF_C=\"$src\"" -std=gnu11 -O1 -g -Wall -Wno-unused-function -I"$here/dxrun" -o "$tmp/t" "$here/netif943_test.c"
"$tmp/t"
