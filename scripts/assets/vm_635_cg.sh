#!/bin/bash
# 4.INIX-635: CoreGraphics kCGInterpolationHigh (actool's scaler of the loose iOS icons) on probe images: cgscale.c with the spec of cg635/probes.py SET (INIX_CG_SET, default A).
# Prints one gzip tarball of the raw outputs, base64, between markers. Run by xctest-oracle.yml (script=this file, runner=xcode26|xcode27). Always exits 0.
set +e
cd "$(dirname "$0")/../.." || exit 0
W="${RUNNER_TEMP:-/tmp}/inix635cg"; rm -rf "$W"; mkdir -p "$W/in" "$W/out"
echo "=== INIX-635 CG HOST"; sw_vers; xcodebuild -version
xcrun clang -O1 -framework CoreGraphics -framework ImageIO -framework CoreFoundation -o $W/cgscale scripts/assets/cg635/cgscale.c 2>&1 | head
for S in ${INIX_CG_SET:-A}; do
  python3 -I scripts/assets/cg635/probes.py $S $W/in > $W/spec-$S.txt; wc -l < $W/spec-$S.txt
  for cs in srgb; do mkdir -p $W/out/$S-$cs; CG635_CS=$cs $W/cgscale $W/spec-$S.txt $W/out/$S-$cs | tail -3; done
done
( cd $W/out && tar czf $W/out.tgz . ); echo "=====BEGIN-FILE cg635.tgz $(shasum -a 256 $W/out.tgz | cut -c1-64) $(stat -f %z $W/out.tgz)====="; base64 -b 100 < $W/out.tgz; echo "=====END-FILE cg635.tgz====="
echo "=== INIX-635 CG END"
