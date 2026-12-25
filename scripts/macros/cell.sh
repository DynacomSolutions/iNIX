#!/bin/bash
# usage: cell.sh NAME SDK|host BACKEND CONFIG [extra swift build args...]; run from anywhere.
set -u
D=${INIX_DATA:-$HOME/.inix}; W=$D/scratch/inix-016
R=$(cd "$(dirname "$0")/../.." && pwd)
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
N=$1; S=$2; B=$3; C=$4; shift 4
SDK=(); [ "$S" = host ] || SDK=(--swift-sdk "$S")
mkdir -p $W/logs
cd $R/examples/macros-plugins
[ -n "${STUB:-}" ] && export PATH=$W/stub:$PATH
CMD=(swift build --swift-sdks-path $W/sdks "${SDK[@]}" --scratch-path $W/${SCR:-b-$N} --build-system $B -c $C -v "$@")
echo "${CMD[*]}" > $W/logs/$N.cmd
systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n 10 ionice -c3 "${CMD[@]}" > $W/logs/$N.log 2>&1
echo "$N rc=$?"
