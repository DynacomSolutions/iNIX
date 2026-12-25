#!/bin/bash
# 4.INIX-547: where `metal -o` gets the library UUID. usr/bin/metal and friends are 238 KB launchers; the tools are in usr/metal/current/bin. Prints the link command, the options of air-lld, and the
# imports and strings of the real binaries. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0.
set +e
cd "$(dirname "$0")/../.."
xcodebuild -version; xcrun metal --version >/dev/null 2>&1 || { xcodebuild -downloadComponent MetalToolchain 2>&1 | tail -3; }
u=$(dirname "$(xcrun -find metal)"); d="$u/../metal/current/bin"; echo "tools: $d"; ls -l "$d" | head -60
W=$(mktemp -d); cp examples/metal-wine-corpus/compute.metal $W/c.metal
xcrun -sdk macosx metal -mmacosx-version-min=26.0 -c $W/c.metal -o $W/c.air
echo "=== metal -### (link)"; xcrun -sdk macosx metal -mmacosx-version-min=26.0 -### -o $W/c-driver.metallib $W/c.air 2>&1 | tail -n +4 | tr ' ' '\n' | head -80
echo "=== air-lld --help (all)"; "$d/air-lld" --help 2>&1 | grep -i -B1 -A1 "uuid\|hash\|reflect\|compress\|pack\|deterministic\|link-options\|stats" | head -80
for t in air-lld air-pack air-package air-link; do
  [ -x "$d/$t" ] || continue
  echo "=== $t $(ls -l "$d/$t" | awk '{print $5}')"; otool -L "$d/$t" | head -12
  echo "--- imports"; nm -u "$d/$t" 2>/dev/null | grep -i "CC_\|SHA\|MD5\|xxh\|uuid\|hash\|Digest\|crc\|compress\|random\|arc4" | head -40
  echo "--- strings"; strings -a "$d/$t" | grep -i "UUID\|VATT\|VATY\|LAYR\|HDYN\|RLST\|RFLT\|RBUF\|heapallocsite\|library hash\|content hash\|MD5\|SHA" | sort -u | head -80
done
echo "=== INIX-547 BIN END"
