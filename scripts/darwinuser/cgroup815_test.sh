#!/bin/sh
# 15.815: host unit test for dxrun cgroup v2 CPU/memory limit parsing and DXRUN_NCPU override.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cc=${CC:-cc}
bin=$(mktemp "${TMPDIR:-/tmp}/cgroup815_test.XXXXXX")
trap 'rm -f "$bin"' EXIT INT TERM
"$cc" -std=gnu11 -O2 -Wall -Wextra -Werror -I"$here" -o "$bin" "$here/cgroup815_test.c"
"$bin"
