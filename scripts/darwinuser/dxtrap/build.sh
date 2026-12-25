#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# 10.INIX-686: build dxtrap, the qemu-user TCG plugin that serves dxrun's DXRUN_NOPATCH=1 mode (a host shared object).
#   sh scripts/darwinuser/dxtrap/build.sh [OUT]     default OUT: dxtrap.so next to this script
# Needs the host C compiler, qemu-plugin.h of qemu 11.0 or 11.1 (plugin API 6 or 7) and glib-2.0.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/dxtrap.so}
opt_flags="-O3"
if [ "$(uname -m)" = "x86_64" ]; then
  opt_flags="-O3 -march=x86-64-v3"
fi
# shellcheck disable=SC2086
${HOSTCC:-cc} -shared -fPIC $opt_flags -Wall -Wextra -Wno-unused-parameter $(pkg-config --cflags glib-2.0) -o "$out" "$here/dxtrap.c" $(pkg-config --libs glib-2.0)
echo "$out"
