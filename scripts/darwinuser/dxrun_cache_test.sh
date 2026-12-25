#!/bin/sh
# 14.806: host unit test for dxrun/cache.c file-backed length clamping on non-16 KiB-aligned Mach-O files.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cc=${CC:-cc}
work_base=${INIX_TEST_TMP:-${INIX_DATA:-$HOME/.inix}}
if [ ! -d "$work_base" ]; then
    work_base=${HOME}/.cache/inix-test
fi
mkdir -p "$work_base"
work=$(mktemp -d "$work_base/dxrun-cache-test.XXXXXX")
trap 'rm -rf "$work"' EXIT INT TERM
"$cc" -std=gnu11 -O2 -Wall -Wextra -Wno-unused-function -I"$here" -o "$work/dxrun_cache_test" "$here/dxrun_cache_test.c"
"$work/dxrun_cache_test" "$work"
