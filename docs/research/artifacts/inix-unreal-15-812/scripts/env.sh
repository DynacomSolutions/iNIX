# Source in a pod of an iNIX task on <ci-node>. Gives the dxrun inputs of roots/inix-866-home with the dxrun built from the PR 15.812 checkout.
R=<data-dir>/roots/inix-866-home
S=<data-dir>/scratch/20261205-unreal-measure
. $R/env.sh
unset DXRUN_SESSION
export DXRUN=$S/bin/dxrun INIX_DXRUN=$S/bin/dxrun
export PATH=$S/bin:$PATH
D=<data-dir>/downloads/20261205-dotnet-osx-arm64
export DOTNET_ROOT=$D/rt DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
E=/opt/unreal/5.9/Engine
# pick the dxrun build with DXV=name (default bin/dxrun)
if [ -n "${DXV:-}" ]; then export DXRUN=$S/bin/$DXV INIX_DXRUN=$S/bin/$DXV; fi
