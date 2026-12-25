#!/bin/sh
# 10.INIX-877: build and run the host test of dxrun's psynch emulation (a plain host program, no Darwin root needed).
#   sh scripts/darwinuser/psynch877_test.sh [PSYNCH_C]     default: dxrun/psynch.c next to this script
set -eu
here=$(cd "$(dirname "$0")" && pwd)
psy=${1:-$here/dxrun/psynch.c}
tmp=$(mktemp -d "${TMPDIR:-/tmp}/psynch877.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v $c >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "psynch877: no host C compiler (clang, gcc or cc)" >&2; exit 2; }
"$cc" -DDX_PSYNCH_HOST "-DPSYNCH_C=\"$psy\"" -std=gnu11 -O1 -g -Wall -Wno-unused-function -pthread -I"$here/dxrun" -o "$tmp/t" "$here/psynch877_test.c"
"$tmp/t"
