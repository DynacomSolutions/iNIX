#!/bin/sh
# 10.INIX-756 Linux lane: the committed fixture dmg attached by scripts/gatekeeper/attach726.py (the hdiutil attach route of 10.INIX-726), then
# lane756/probe.c, built for arm64-apple-macos11, run under dxrun: lstat, readlink and follow of each link, as oracle756.sh does on the Mac.
#   env DXRUN=.. DXROOT=.. [QEMU=..] SDK=MacOSX.sdk sh scripts/distribute/lane756.sh WORK
# The /Applications link must follow into the Darwin root's /Applications (dxrun dx_hostpath_follow), the framework links stay relative.
set -eu
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../.." && pwd); w=$1; mnt="$w/mnt"
mkdir -p "$w"; [ ! -d "$mnt" ] || python3 -I "$repo/scripts/gatekeeper/attach726.py" detach "$mnt"
python3 -I "$repo/scripts/gatekeeper/attach726.py" attach "$here/fixtures/applink756.dmg" "$mnt" | tail -n 1
${CC:-clang} --target=arm64-apple-macos11 -isysroot "$SDK" -fuse-ld=lld -o "$w/probe" "$here/lane756/probe.c"
F="$mnt/A.app/Contents/Frameworks/F.framework"; rc=0
sh "$repo/scripts/darwinuser/run.sh" 300 "$w/probe" "$mnt/Applications" "$F/Versions/Current" "$F/F" "$mnt/A.app/Contents/MacOS/A" "$mnt/A.app/Contents/dangling" > "$w/raw.txt" || rc=$?
sed "s|$mnt||" "$w/raw.txt" > "$w/lane.txt"; cat "$w/lane.txt"
# the dangling link is the one expected failure (exit 1); every other link must follow
[ $rc -eq 1 ] && grep -q '^/Applications: symlink -> /Applications, follows: dir \[' "$w/lane.txt" && grep -q 'Versions/Current: symlink -> A, follows: dir \[F\]' "$w/lane.txt" \
  && grep -q 'F.framework/F: symlink -> Versions/Current/F, follows: file 4 bytes "lib"' "$w/lane.txt" && grep -q 'dangling: symlink -> nowhere, follows: unresolved' "$w/lane.txt" \
  || { echo "lane756: FAIL (probe exit $rc)"; exit 1; }
python3 -I "$repo/scripts/gatekeeper/attach726.py" detach "$mnt"
echo "lane756: ok"
