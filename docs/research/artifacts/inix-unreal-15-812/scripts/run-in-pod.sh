#!/bin/sh
# usage: run-in-pod.sh LOGNAME MEM CMD...   runs CMD in an unreal-5.9 pod on <ci-node> (12 GiB max, 8 CPUs), saves the log under logs/
set -u
S=<data-dir>/scratch/20261205-unreal-measure
name=$1; mem=$2; shift 2
cd <worktree-root>/t3-h-a5402360e67f/iNIX
agent-run --exec --repo DynacomSolutions/iNIX --task thomas/docs/inix-unreal-measure-15-812 --toolset unreal-5.9 --node <ci-node> --memory-request 4Gi --memory "$mem" -- sh -c "$*" </dev/null > "$S/logs/$name.log" 2>&1
echo "agent-run exit $?" >> "$S/logs/$name.log"
