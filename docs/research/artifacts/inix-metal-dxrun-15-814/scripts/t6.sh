W=<data-dir>/scratch/20261206-metal-814
. $W/scripts/env.sh
MX=$W/engine/UE_5.9-mac/Engine/Binaries/ThirdParty/MaterialX/libraries
MT=/Library/Developer/Toolchains/Metal.xctoolchain/usr/bin
cd $W/work; rm -f mxwrap.air mxwrap.metallib
now() { date +%s%N; }
run() { n=$1; shift; a=$(now); darwin-run 900 "$@"; rc=$?; echo "STEP $n rc=$rc ms=$(( ($(now)-a)/1000000 ))"; }
run metal-c $MT/metal -c -std=metal3.2 -mmacosx-version-min=15.0 -I$MX/stdlib/genmsl/lib -I$MX/lights/genmsl mxwrap.metal -o mxwrap.air
run metallib $MT/metallib mxwrap.air -o mxwrap.metallib
run metal-pack $MT/metal-pack -compress-modules -o mxwrap.pack.metallib mxwrap.metallib
run metal-nm $MT/metal-nm mxwrap.metallib
ls -l mxwrap.*; sha256sum mxwrap.air mxwrap.metallib
