#!/bin/sh
# 10.INIX-900: the root for lldb705 in DXRUN_NOPATCH mode (DXTRAP): an extract-only shared cache (as Apple shipped it) and Xcode 27.0's lldb,
# debugserver, LLDB.framework and Python3 library from the public Cirrus Xcode image, on top of a copy of an existing consumer root.
#   scripts/darwinuser/lldb705_root.sh SRC_ROOT ROOT WORK
# SRC_ROOT: a standard root (hard-linked, never written; its patched cache is replaced in ROOT, not in SRC_ROOT). ROOT and WORK must be on
# SRC_ROOT's file system and new. Needs INIX_PYDEPS (pyfsapfs, liblzfse); INIX_LAYER_CACHE keeps the downloaded layers (defaults to WORK/layers).
# The streamed os.dmg is 7 GB and is deleted at the end. Run it in a bounded unit (it took about 1 h on a busy host under heavy load).
# Then: DXTRAP=dxtrap.so DXROOT=ROOT QEMU=<pinned qemu> python3 -I scripts/darwinuser/lldb705.py run OUT 2   (24 of 24 equal to the Mac).
set -eu
here=$(cd "$(dirname "$0")" && pwd); SRC=$1; ROOT=$2; WORK=$3
[ ! -e "$ROOT" ] || { echo "lldb705_root: $ROOT exists" >&2; exit 1; }
mkdir -p "$WORK/layers" "$WORK/tmp" "$WORK/cache"; export TMPDIR=$WORK/tmp INIX_LAYER_CACHE=${INIX_LAYER_CACHE:-$WORK/layers} SYSVOL_KEEP=${SYSVOL_KEEP:-8}
: "${INIX_PYDEPS:?set INIX_PYDEPS to the directory with pyfsapfs and liblzfse}"
# 1. the cache as Apple shipped it (no patch, unpac, prebind or jitperm)
python3 -I "$here/../sdk/dyldcache.py" os-dmg "$WORK/os.dmg.part"; mv "$WORK/os.dmg.part" "$WORK/os.dmg"
python3 -I "$here/mkroot.py" extract "$WORK/os.dmg" "$WORK/cache" 8
rm -f "$WORK/os.dmg"
# 2. the copy of the consumer root, its cache swapped (the hard links of SRC are removed in ROOT only; the directories are new)
cp -al "$SRC" "$ROOT"; find "$ROOT" -type d -exec chmod u+w {} +
d=$ROOT/System/Library/dyld
for f in "$d"/* "$d"/.inix-jitperm; do rm -f "$f"; done
for f in "$WORK"/cache/System/Library/dyld/*; do mv "$f" "$d/"; done
# 3. Xcode 27.0's debugger
sed -e "s#\$ROOT#$ROOT#g" -e "s#\$WORK#$WORK#g" "$here/root/lldb705.txt" | DXROOT_PIN=xcode-27-cirrus SYSVOL_NAME=Data python3 -I "$here/sysvol.py" many
echo "lldb705_root: $ROOT"
