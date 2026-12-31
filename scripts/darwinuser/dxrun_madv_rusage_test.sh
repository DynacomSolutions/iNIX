#!/bin/sh
# Host unit test for dxrun/madvise.h and dxrun/rusage.h (mo-q05gah).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v "$c" >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "dxrun_madv_rusage_test: no host C compiler (clang, gcc or cc)" >&2; exit 2; }
work_base=${INIX_TEST_TMP:-${INIX_DATA:-$HOME/.inix}}
if [ ! -d "$work_base" ]; then
    work_base=${HOME}/.cache/inix-test
fi
mkdir -p "$work_base"
work=$(mktemp -d "$work_base/dxrun-madv-rusage-test.XXXXXX")
trap 'rm -rf "$work"' EXIT INT TERM
"$cc" -std=gnu11 -O2 -Wall -Wextra -Werror -I"$here" -o "$work/dxrun_madv_rusage_test" "$here/dxrun_madv_rusage_test.c"
"$work/dxrun_madv_rusage_test"
