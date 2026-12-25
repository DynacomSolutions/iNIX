#!/bin/sh
# 10.INIX-949: build and run the host test of dxrun's mk_timer scheduler (a plain host program, no Darwin root needed).
#   sh scripts/darwinuser/mktimer949_test.sh [MKTIMER_C]     default: dxrun/mktimer.c next to this script
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src=${1:-$here/dxrun/mktimer.c}
tmp=$(mktemp -d "${TMPDIR:-/tmp}/mktimer949.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v $c >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "mktimer949: no host C compiler (clang, gcc or cc)" >&2; exit 2; }
"$cc" -DDX_MKTIMER_HOST "-DMKTIMER_C=\"$src\"" -std=gnu11 -O1 -g -Wall -Wno-unused-function -pthread -I"$here/dxrun" -o "$tmp/t" "$here/mktimer949_test.c"
"$tmp/t"
