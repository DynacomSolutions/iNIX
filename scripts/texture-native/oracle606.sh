#!/bin/bash
# 4.INIX-606: the fixtures and all five labs through two TextureConverter binaries on one Mac: the installed one (the pool's Xcode) as the control, and the 27.1 binary read from the Cirrus image.
#   oracle606.sh TC_271 OUT      writes OUT/<installed|tc271>/<fixtures|gamma|mips|enc|hdr|curves>/ (texture_cases.sh layout). Always exits 0: a failing case is a result.
set -u
TC271=$1; OUT=$2; INST=$(xcrun --find TextureConverter); chmod +x "$TC271"
xcodebuild -version; sw_vers; shasum -a 256 "$INST" "$TC271"
otool -L "$TC271"; otool -l "$TC271" | grep -A4 LC_BUILD_VERSION; codesign -dv "$TC271" 2>&1 | head -6
"$INST" --version; "$TC271" --version
for pair in "installed:$INST" "tc271:$TC271"; do
  who=${pair%%:*}; tc=${pair#*:}
  bash scripts/metal-wine/texture_cases.sh "$tc" examples/texture-fixtures "$OUT/$who/fixtures"
  for l in gamma mips enc hdr curves; do
    bash scripts/metal-wine/texture_cases.sh "$tc" examples/texture-lab "$OUT/$who/$l" "examples/texture-lab/cases-$l.txt"
  done
done
