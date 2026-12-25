#!/bin/bash
# 2.INIX-412 self-test: check.sh WORK. Three compiles with the plugin as it is give three different expansions (dictionary and set order, caller has the variable set);
# three compiles with wrap.sh as the plugin give one. Exit 0 = both hold. Needs the plugin and SDK bundle of build.sh; run it in a systemd-run scope.
set -eu
H=$(cd "$(dirname "$0")" && pwd); W=$1
for m in hash wrap; do for i in 1 2 3; do bash "$H/build.sh" "$W" $m 2>&1 | tail -2 | head -1 > "$W/h-$m-$i" ; done; done   # first output line = sha256 of use.o
n() { cat "$W"/h-$1-? | sort -u | wc -l; }
[ "$(n hash)" -eq 3 ] || { echo "FAIL: plain plugin gave $(n hash) distinct objects, expected 3"; exit 1; }
[ "$(n wrap)" -eq 1 ] || { echo "FAIL: wrapped plugin gave $(n wrap) distinct objects, expected 1"; exit 1; }
echo "ok: plain plugin 3 distinct objects, wrapped plugin 1"
