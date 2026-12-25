#!/bin/bash
# 10.INIX-756 Mac oracle: the committed fixture dmg (dist.py dmg --applications-link, Linux-built pure HFS+ UDIF) read by Apple's tools.
# Run by xctest-oracle.yml (inputs: ref, script=scripts/distribute/oracle756.sh). Results are printed between markers (no artifacts there).
#   hdiutil verify, fsck_hfs -fn on the Apple_HFS slice, attach read-only, then lstat/readlink/follow of every link as lane756.sh does under dxrun.
set -u
here=$(cd "$(dirname "$0")" && pwd); img="$here/fixtures/applink756.dmg"; mnt=$(mktemp -d /tmp/o756.XXXXXX)
echo "=== ORACLE756 BEGIN"
sw_vers | sed 's/^/os: /'
hdiutil verify "$img" 2>&1 | tail -n 1 | sed 's/^/verify: /'; echo "verify exit: ${PIPESTATUS[0]}"
dev=$(hdiutil attach -nomount -readonly "$img" | awk '/Apple_HFS/ {print $1}')
fsck_hfs -fn "$dev" 2>&1 | sed 's/^/fsck: /'; echo "fsck exit: ${PIPESTATUS[0]}"
hdiutil detach "${dev%s*}" >/dev/null 2>&1
hdiutil attach -nobrowse -readonly -mountpoint "$mnt" "$img" >/dev/null; echo "attach exit: $?"
F="$mnt/A.app/Contents/Frameworks/F.framework"
for p in "$mnt/Applications" "$F/Versions/Current" "$F/F" "$mnt/A.app/Contents/MacOS/A" "$mnt/A.app/Contents/dangling"; do
  r=${p#"$mnt"}; kind=$(stat -f %HT "$p"); t=$(readlink "$p")
  if [ -d "$p" ]; then follow="dir [$(ls "$p" | head -n 3 | tr '\n' ' ' | sed 's/ $//')...]"
  elif [ -f "$p" ]; then follow="file $(stat -L -f %z "$p") bytes \"$(head -c 60 "$p")\" mode $(stat -L -f %Sp "$p")"
  else follow=unresolved; fi
  echo "link: $r: $kind${t:+ -> $t}, follows: $follow"
done
ls -l "$mnt" | sed 's/^/ls: /'
hdiutil detach "$mnt" >/dev/null; echo "detach exit: $?"
echo "=== ORACLE756 END"
