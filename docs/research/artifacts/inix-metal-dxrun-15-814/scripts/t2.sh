W=<data-dir>/scratch/20261206-metal-814
. $W/scripts/env.sh
T=/Library/Developer/Toolchains/Metal.xctoolchain/usr/bin
S=$INIX_SDK_MACOSX
cd $W/work; rm -f tiny.air tiny.metallib
now() { date +%s%N; }
run() { n=$1; shift; a=$(now); darwin-run 600 "$@"; rc=$?; echo "STEP $n rc=$rc ms=$(( ($(now)-a)/1000000 ))"; }
run metal-c $T/metal -c -isysroot $S -mmacosx-version-min=15.0 -std=metal3.2 tiny.metal -o tiny.air
run metal-c-warm $T/metal -c -isysroot $S -mmacosx-version-min=15.0 -std=metal3.2 tiny.metal -o tiny2.air
run metallib $T/metallib tiny.air -o tiny.metallib
run metal-nm $T/metal-nm tiny.air
ls -l tiny.air tiny.metallib; sha256sum tiny.air tiny.metallib; head -c 8 tiny.metallib | od -c | head -2
