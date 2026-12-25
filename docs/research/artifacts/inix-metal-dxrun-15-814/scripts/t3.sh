W=<data-dir>/scratch/20261206-metal-814
. $W/scripts/env.sh
cd $W/work; rm -f x.air x.metallib
now() { date +%s%N; }
run() { n=$1; shift; a=$(now); darwin-run 600 "$@"; rc=$?; echo "STEP $n rc=$rc ms=$(( ($(now)-a)/1000000 ))"; }
run xcrun-find /bin/sh /usr/bin/xcrun -sdk macosx --find metal
run xcrun-sdkpath /bin/sh /usr/bin/xcrun -sdk macosx --show-sdk-path
run xcrun-metal-version /bin/sh /usr/bin/xcrun -sdk macosx metal --version
run xcrun-metal-c /bin/sh /usr/bin/xcrun -sdk macosx metal -c -std=metal3.2 -mmacosx-version-min=15.0 tiny.metal -o x.air
run xcrun-metallib /bin/sh /usr/bin/xcrun -sdk macosx metallib x.air -o x.metallib
cmp x.air tiny.air && cmp x.metallib tiny.metallib && echo SAME_AS_DIRECT
