#!/bin/sh
# usage: mk.sh N   builds bin/dxrun-hackN with hacks 1..N
S=<data-dir>/scratch/20261205-unreal-measure
. $S/scripts/env.sh
python3 -I $S/scripts/hack.py <worktree-root>/t3-h-a5402360e67f/iNIX/scripts/darwinuser/dxrun $S/dxrun-hack/dxrun $1 || exit 1
CC=$INIX_CLANG sh $S/dxrun-hack/build.sh $S/bin/dxrun-hack$1
