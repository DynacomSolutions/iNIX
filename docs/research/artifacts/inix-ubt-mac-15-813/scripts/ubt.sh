#!/bin/sh
# usage (inside an unreal-5.9 pod): ubt.sh TIMEOUT_S UBT_ARGS...   runs the Mac UBT of the Mac engine under dxrun
W=<data-dir>/scratch/20261206-ubt-mac
. <data-dir>/roots/inix-866-home/env.sh
unset DXRUN_SESSION
export DXRUN=${DXV:-$W/bin/dxrun} INIX_DXRUN=${DXV:-$W/bin/dxrun}
export DXROOT=${DXROOTX:-$W/root4}
E=$W/engine/UE_5.9-mac/Engine
export DOTNET_ROOT=$E/Binaries/ThirdParty/DotNet/10.0/mac-arm64 DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
export PATH=$W/standins:<data-dir>/roots/inix-866-home/bin:$PATH
t=$1; shift
s=$(date +%s)
darwin-run $t $DOTNET_ROOT/dotnet $E/Binaries/DotNET/UnrealBuildTool/UnrealBuildTool.dll "$@"
echo "ubt rc=$? elapsed=$(( $(date +%s)-s ))s"
