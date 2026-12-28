#!/bin/sh
# Host unit test for dxrun/lseek.h Darwin SEEK_HOLE (3) / SEEK_DATA (4) translation (mo-i5mkt6).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cc=${CC:-cc}
work_base=${INIX_TEST_TMP:-${INIX_DATA:-$HOME/.inix}}
if [ ! -d "$work_base" ]; then
    work_base=${HOME}/.cache/inix-test
fi
mkdir -p "$work_base"
work=$(mktemp -d "$work_base/dxrun-lseek-test.XXXXXX")
trap 'rm -rf "$work"' EXIT INT TERM
"$cc" -std=gnu11 -O2 -Wall -Wextra -Werror -I"$here" -o "$work/dxrun_lseek_test" "$here/dxrun_lseek_test.c"
"$work/dxrun_lseek_test" "$work"
