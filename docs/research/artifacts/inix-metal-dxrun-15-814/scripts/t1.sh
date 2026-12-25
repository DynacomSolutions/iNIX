W=<data-dir>/scratch/20261206-metal-814
. $W/scripts/env.sh
T=/Library/Developer/Toolchains/Metal.xctoolchain/usr/bin
cd $W/work
for c in "$T/metal --version" "$T/metallib --version"; do s=$(date +%s.%N); darwin-run 300 $c; echo "rc=$? cmd=$c t=$(echo "$(date +%s.%N)-$s"|bc)"; done
