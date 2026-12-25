#!/bin/sh
# 14.INIX-814 G2: cryptex_check.sh ROOT  exit 1 unless the Darwin root ROOT holds WebKit's XPC services, with their executables, where the link
# System/Library/Frameworks/WebKit.framework resolves to (the cryptex tree of mkroot.py cryptex). Like session.sh check; scripts/ci/dxroot-inputs.sh
# runs it after build and pull, so a root without them is not pushed and a node's older root fails in setup.
set -eu
D=${1:-}; [ -d "$D" ] || { echo "usage: cryptex_check.sh ROOT" >&2; exit 2; }
W=$D/System/Cryptexes/OS/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices
bad=
for s in GPU Networking WebContent WebContent.CaptivePortal WebContent.Development WebContent.EnhancedSecurity; do
  x=$W/com.apple.WebKit.$s.xpc; ok=
  [ -f "$x/Contents/Info.plist" ] && for e in "$x"/Contents/MacOS/*; do { [ -f "$e" ] && [ -x "$e" ] && [ -s "$e" ]; } && ok=1; done
  [ -n "$ok" ] || bad="$bad com.apple.WebKit.$s.xpc"
done
# the link must reach the tree
[ -d "$D/System/Library/Frameworks/WebKit.framework/Versions/A/XPCServices" ] || bad="$bad (System/Library/Frameworks/WebKit.framework link does not reach XPCServices)"
[ -z "$bad" ] || { echo "darwin cryptex: the root $D lacks, or cannot run:$bad" >&2; exit 1; }
echo "darwin cryptex: the root $D holds WebKit's 6 XPC services (Info.plist and executable)" >&2
