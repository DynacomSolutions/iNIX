#!/bin/sh
# 14.INIX-809: usage: simroot-layout.sh ROOT    put a simulator runtime root in the layout of a real .simruntime. Prints the real RuntimeRoot path.
# ROOT is a simroot root/ folder (RuntimeRoot/, Developer/, .inix-simroot). dyld_sim finds a file outside its shared cache (an accessibility
# bundle such as UIKit.axbundle) only when the path holds simruntime/Contents/Resources/RuntimeRoot. NSBundle resolves symlinks, so the real folder
# must have that name, and DYLD_ROOT_PATH, SIMULATOR_ROOT and IPHONE_SIMULATOR_ROOT must name the real path.
# Before: ROOT/RuntimeRoot is a folder.
# After:  ROOT/Runtime.simruntime/Contents/Resources/RuntimeRoot is the folder; ROOT/RuntimeRoot is a relative symlink to it, for old paths.
# Safe to run again (no change). Any other state is an error. One job at a time per ROOT (flock on the folder itself, no lock file).
# Not in any artefact key: the layers keep their member names (RuntimeRoot/...) and the move is done after the unpack, on the node.
# Test: scripts/ci/selftest_simroot_layout.py
set -eu
ROOT=${1:-}
[ -d "$ROOT" ] || { echo "simroot-layout: usage: simroot-layout.sh ROOT (a simroot root/ folder)" >&2; exit 2; }
REL=Runtime.simruntime/Contents/Resources/RuntimeRoot
exec 8<"$ROOT"
flock 8
if [ -L "$ROOT/RuntimeRoot" ]; then
  [ "$(readlink "$ROOT/RuntimeRoot")" = "$REL" ] && [ -d "$ROOT/$REL" ] && [ ! -L "$ROOT/$REL" ] ||
    { echo "simroot-layout: $ROOT/RuntimeRoot is a symlink, but not to a real $REL" >&2; exit 1; }
elif [ -d "$ROOT/RuntimeRoot" ]; then
  [ ! -e "$ROOT/Runtime.simruntime" ] || { echo "simroot-layout: $ROOT has both RuntimeRoot and Runtime.simruntime" >&2; exit 1; }
  [ -w "$ROOT" ] || chmod u+w "$ROOT"
  [ -w "$ROOT/RuntimeRoot" ] || chmod u+w "$ROOT/RuntimeRoot"   # a folder that changes parent must be writable
  mkdir -p "$ROOT/Runtime.simruntime/Contents/Resources"
  mv "$ROOT/RuntimeRoot" "$ROOT/$REL"
  ln -s "$REL" "$ROOT/RuntimeRoot"
elif [ -d "$ROOT/$REL" ] && [ ! -L "$ROOT/$REL" ] && [ ! -e "$ROOT/RuntimeRoot" ]; then
  ln -s "$REL" "$ROOT/RuntimeRoot"   # a move that stopped between the mv and the link
else
  echo "simroot-layout: $ROOT has no RuntimeRoot folder" >&2; exit 1
fi
echo "$ROOT/$REL"
