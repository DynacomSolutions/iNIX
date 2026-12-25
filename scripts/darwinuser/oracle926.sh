#!/bin/bash
# 10.INIX-926: Mac oracle for the five watchOS spawn probes that 10.INIX-771 left "cause not traced" (workflow xctest-oracle.yml, runner xcode27).
# Part 1 (STAT): the size, link count and mode of directories, to show that the size of a directory is a function of its entry count on APFS.
# Part 2 (REPEAT): each probe run PROBE_REPEAT times on one device, to show which lines change from run to run on the Mac itself.
# Only Apple's command-line tools are run; nothing is disassembled.
cd "$(dirname "$0")/../.." || exit 1
echo "=== INIX-926 STAT"
for d in / /usr /usr/lib /System /Library /Applications /private /private/var /tmp /etc; do
  echo "$d size=$(stat -f %z "$d") nlink=$(stat -f %l "$d") mode=$(stat -f %Mp%Lp "$d") entries=$(ls -A "$d" | wc -l | tr -d ' ') blocks=$(stat -f %b "$d")"
done
echo "=== INIX-926 REPEAT"
PROBE_ONLY="pn-filemanager pn-keychain pn-network pn-swiftdata ws-system-stat" PROBE_REPEAT=${PROBE_REPEAT:-12} bash scripts/darwinuser/spawn771.sh
exit 0
