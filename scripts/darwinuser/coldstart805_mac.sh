#!/bin/bash
# 10.INIX-805: the Mac target for Bun and Node cold start. Times `node -e 0`, `bun -e 0` and /usr/bin/true natively, the first run and
# five more, in ms. The binaries are the ones dxrun runs on Linux (sha256 checked): Node 22.21.1 darwin-arm64 from nodejs.org (10.INIX-829)
# and Bun 1.4.4 bun-darwin-aarch64 (the 10.INIX-829 cache). Dispatch:
#   gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/darwinuser/coldstart805_mac.sh -f runner=xcode27
set -eu
d=$(mktemp -d)
cd "$d"
curl -fsSLo node.tar.xz https://nodejs.org/dist/v22.21.1/node-v22.21.1-darwin-arm64.tar.xz
echo "39f53ffcf1604291e85974c8588bb290c14b358ac085e342920e703651d63c5e  node.tar.xz" | shasum -a 256 -c
tar xf node.tar.xz
node=$d/node-v22.21.1-darwin-arm64/bin/node
curl -fsSLo bun.zip https://github.com/oven-sh/bun/releases/download/bun-v1.4.4/bun-darwin-aarch64.zip
unzip -q bun.zip
bun=$d/bun-darwin-aarch64/bun
echo "0a2237cdcfa0d16ef501d9acca9f0026309ef348bea7393a64e8d1e3609565cc  $bun" | shasum -a 256 -c
ms() { python3 -c 'import time; print(int(time.time()*1000))'; }
t() { local s e rc=0; s=$(ms); "$@" >/dev/null 2>&1 || rc=$?; e=$(ms); echo "$((e - s))/rc$rc"; }
sw_vers -productVersion; sysctl -n machdep.cpu.brand_string hw.ncpu
for c in "true /usr/bin/true" "node $node -e 0" "bun $bun -e 0"; do
    set -- $c; n=$1; shift
    line="COLDSTART805 $n first $(t "$@") then"
    for i in 1 2 3 4 5; do line="$line $(t "$@")"; done
    echo "$line"
done
rm -rf "$d"
