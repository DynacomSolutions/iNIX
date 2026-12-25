#!/bin/bash
# usage: cell.sh NAME BACKEND SDK CONFIG [extra env]
set -u
D=${INIX_DATA:-$HOME/.inix}; W=$D/scratch/inix-013
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
N=$1; B=$2; S=$3; C=$4; shift 4
cd $W/src
CMD="swift build --swift-sdk $S --scratch-path $W/b-$N --build-system $B -c $C -v"
echo "$CMD" > $W/logs/$N.cmd
systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M nice -n 10 ionice -c3 env "$@" $CMD > $W/logs/$N.log 2>&1
echo "$N rc=$?"
