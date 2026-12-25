W=<data-dir>/scratch/20261206-metal-814
. $W/scripts/env.sh
E=$W/engine/UE_5.9-mac/Engine
cd $W/work; rm -f *.metalar *.metalpack *.strip.metallib
now() { date +%s%N; }
run() { n=$1; t=$2; shift 2; a=$(now); darwin-run $t "$@"; rc=$?; echo "STEP $n rc=$rc ms=$(( ($(now)-a)/1000000 ))"; }
MT=/Library/Developer/Toolchains/Metal.xctoolchain/usr/bin
run metal-ar-help 300 $MT/metal-ar --help 2>&1 | head -5
run metal-pack-help 300 $MT/metal-pack --help 2>&1 | head -8
run metallib-help 300 $MT/metallib --help 2>&1 | head -12
run metal-ar-create 300 $MT/metal-ar q tiny.metalar tiny.air
run metal-pack 300 $MT/metal-pack -o tiny.pack.metallib tiny.metalar
run metallib-strip 300 $MT/metallib -strip-reflect -o tiny.strip.metallib tiny.metallib
ls -l tiny*
run scw-start 180 $E/Binaries/Mac/ShaderCompileWorker
