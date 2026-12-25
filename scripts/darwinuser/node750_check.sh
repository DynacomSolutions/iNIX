#!/bin/sh
# 10.INIX-750: Node 22 under dxrun, the cases that failed before this row's fixes. NODE: the darwin-arm64 node (10.INIX-829's
# node-v22.21.1-darwin-arm64/bin/node); DXRUN, DXROOT and QEMU as for scripts/darwinuser/run.sh. Prints ok or the first failure.
#   sh scripts/darwinuser/node750_check.sh NODE
# - `node -e 0`: libpthread's brk 0xb001 ("Mixed ulock and psych condvar use") before mutex_default_policy 0
# - `node -e 'console.log(1)' | cat`: "open ENOSYS" before setsockopt on a pipe gave ENOTSOCK
set -u
here=$(cd "$(dirname "$0")" && pwd)
node=$1
run() { sh "$here/run.sh" 120 "$node" "$@"; }
run -e 0 >/dev/null 2>&1 || { echo "FAIL node -e 0: exit $?"; exit 1; }
out=$(run -e 'console.log(1)' 2>&1 | cat)
[ "$out" = 1 ] || { echo "FAIL node -e 'console.log(1)' | cat: $out" | head -5; exit 1; }
echo ok
