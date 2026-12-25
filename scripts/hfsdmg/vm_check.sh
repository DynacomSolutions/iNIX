#!/bin/bash
# 4.INIX-207: run hdiutil verify/imageinfo/pmap/attach and fsck_hfs on the Linux-built pure HFS+ UDIFs.
# Usage: vm_check.sh DIR   (DIR holds pure.dmg and pure-hfsx-label.dmg). One "== name ==" block per step; never exits early.
D=$(cd "$1" && pwd); W=$(mktemp -d); cd "$W" || exit 1
step() { printf '\n== %s ==\n' "$1"; shift; "$@" 2>&1; echo "exit: $?"; }
step host sh -c 'sw_vers; uname -m; xcodebuild -version'
for n in pure pure-hfsx-label; do
  cp "$D/$n.dmg" . ; shasum -a 256 "$n.dmg"
  step "$n verify" hdiutil verify "$n.dmg"
  step "$n imageinfo" hdiutil imageinfo "$n.dmg"
  step "$n pmap" hdiutil pmap "$n.dmg"
  step "$n attach -nomount" hdiutil attach -nomount -readonly "$n.dmg"
  DEV=$(hdiutil info | awk -v f="$W/$n.dmg" '$0 ~ "image-path" && index($0, f) {g=1} g && /^\/dev\/disk[0-9]+/ {print $1} /^====/ {if (g) exit}' | head -1)
  echo "device: ${DEV:-none}"
  if [ -n "$DEV" ]; then
    step "$n partitions" diskutil list "$DEV"
    for s in $(diskutil list "$DEV" | awk '/Apple_HFS/ {print $NF}'); do step "$n fsck_hfs -n /dev/$s" fsck_hfs -n "/dev/$s"; done
    step "$n detach (unmounted)" hdiutil detach "$DEV"
  fi
  step "$n attach" hdiutil attach -nobrowse -readonly -mountpoint "$W/mnt-$n" "$n.dmg"
  step "$n mounted" ls -lR "$W/mnt-$n"
  step "$n fs type" sh -c "mount | grep mnt-$n; diskutil info '$W/mnt-$n' | grep -E 'File System|Type'"
  step "$n detach" hdiutil detach "$W/mnt-$n"
done
