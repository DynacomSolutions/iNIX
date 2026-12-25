#!/bin/sh
# 4.INIX-640: start-up time of four short Darwin programs under dxrun, the original root (A) against the pre-bound root (B), interleaved
# so that the host's load falls on both alike. One line per run: NAME A|B runN rc=RC MSms.
#   scripts/darwinuser/startbench.sh OUT RUNS ROOT_A ROOT_B
#   DXRUN=path of the dxrun build (default /var/tmp/inix-596/bin/dxrun); each run is bounded by run.sh (a scope with a time limit)
set -u
out=$1; n=$2; ra=$3; rb=$4; here=$(cd "$(dirname "$0")" && pwd); : > "$out"
X=/Applications/Xcode_27.app/Contents/Developer; TC=$X/Toolchains/XcodeDefault.xctoolchain/usr/bin
i=0
while [ "$i" -lt "$n" ]; do
  i=$((i + 1))
  for prog in "lipo:$TC/lipo -info /usr/lib/dyld" "xcodebuild-version:$X/usr/bin/xcodebuild -version" \
              "xcstringstool-help:$X/usr/bin/xcstringstool --help" "swift-frontend-version:$TC/swift-frontend -version"; do
    name=${prog%%:*}; cmd=${prog#*:}
    for r in A B; do
      if [ "$r" = A ]; then root=$ra; else root=$rb; fi
      s=$(date +%s%N)
      # shellcheck disable=SC2086 # cmd is a program and its arguments
      DXROOT=$root sh "$here/run.sh" 200 $cmd > /dev/null 2>&1; rc=$?
      e=$(date +%s%N)
      echo "$name $r run$i rc=$rc $(( (e - s) / 1000000 ))ms" >> "$out"
    done
  done
done
echo DONE >> "$out"
