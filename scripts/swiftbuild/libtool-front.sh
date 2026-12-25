#!/bin/sh
# 10.INIX-794: libtool front for the Swift SDK copy make_swift_sdk.py writes (toolset-inix/bin/libtool). Swift Build runs `libtool -V` before it
# archives a static library or static framework for an Apple platform (a CocoaPods pod target, for example) and reads the version only from
# a line that matches ^Apple Inc\. version .*-N$. The bundle's libtool is llvm-libtool-darwin (10.INIX-798), which prints the LLVM banner, so
# Swift Build stopped with "Could not parse libtool version". Swift Build keeps that version but no setting depends on it. This answers -V in
# that form and names what it is; every other call goes to the bundle's libtool (xtool/libtool, next to this file) unchanged.
set -eu
here=$(CDPATH= cd -P "$(dirname "$0")" && pwd -P)
if [ "$#" -eq 1 ] && [ "$1" = -V ]; then
  echo "Apple Inc. version iNIX-llvm-libtool-darwin-1"
  exit 0
fi
exec "$here/xtool/libtool" "$@"
