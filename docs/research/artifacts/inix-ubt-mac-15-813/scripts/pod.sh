#!/bin/sh
# usage: pod.sh LOG MEM CMD...  runs CMD in an unreal-5.9 pod on <ci-node>, log under logs/
W=<data-dir>/scratch/20261206-ubt-mac
n=$1; m=$2; shift 2
cd <worktree-root>/t3-h-5d354a0a892f/iNIX
agent-run --exec --repo DynacomSolutions/iNIX --task thomas/docs/ubt-mac-dxrun-15-813 --toolset unreal-5.9 --node <ci-node> --memory-request 4Gi --memory $m -- sh -c "$*" </dev/null > $W/logs/$n.log 2>&1
echo "agent-run exit $?" >> $W/logs/$n.log
