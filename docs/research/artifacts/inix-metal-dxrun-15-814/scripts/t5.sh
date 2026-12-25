W=<data-dir>/scratch/20261206-metal-814
. $W/scripts/env.sh
M=/Applications/x; MX=$W/engine/UE_5.9-mac/Engine/Binaries/ThirdParty/MaterialX/libraries
MT=/Library/Developer/Toolchains/Metal.xctoolchain/usr/bin
cd $W/work; rm -rf mx; mkdir mx; cd mx
now() { date +%s%N; }
run() { n=$1; shift; a=$(now); darwin-run 900 "$@"; rc=$?; echo "STEP $n rc=$rc ms=$(( ($(now)-a)/1000000 ))"; }
for f in stdlib/genmsl/lib/mx_math lib/mx_texture stdlib/genmsl/lib/mx_texture stdlib/genmsl/lib/mx_matscalaroperators lights/genmsl/mx_point_light lights/genmsl/mx_directional_light lights/genmsl/mx_spot_light; do
  [ -f $MX/$f.metal ] || continue; b=$(basename $f)
  run c-$b $MT/metal -c -std=metal3.2 -mmacosx-version-min=15.0 -I$MX/stdlib/genmsl/lib -I$MX/lights/genmsl -x metal $MX/$f.metal -o $b.air
done
ls -l *.air
# one library from every .air that compiled
run metallib-link $MT/metallib *.air -o mx.metallib
ls -l mx.metallib; run metal-nm $MT/metal-nm mx.metallib | head -20
