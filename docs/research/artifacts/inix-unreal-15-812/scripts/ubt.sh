#!/bin/sh
# usage: ubt.sh N TAG [ubt args]   runs UBT under dxrun-hackN in a pod; log logs/TAG.log, trace logs/TAG-trace.txt
S=<data-dir>/scratch/20261205-unreal-measure
n=$1; tag=$2; shift 2
rm -f $S/logs/$tag-trace.txt
$S/scripts/run-in-pod.sh $tag 12Gi ". $S/scripts/env.sh; DXV=dxrun-hack$n; . $S/scripts/env.sh; ${UBT_PRE:-:}; s=\$(date +%s); DXRUN_TRACE=2 DXRUN_LOG=$S/logs/$tag-trace.txt env ${UBT_ENV:-A=1} darwin-run 900 \$D/rt/dotnet \$E/Binaries/DotNET/UnrealBuildTool/UnrealBuildTool.dll $* 2>&1 | head -80; echo rc=\$?; echo elapsed=\$((\$(date +%s)-s))"
tail -25 $S/logs/$tag.log
