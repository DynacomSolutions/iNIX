#!/bin/bash
set -u
D=${D:?set D to a scratch dir that holds the sources and gen788.c}
$INIX_CLANG --target=aarch64-linux-gnu -O1 -ffreestanding -fno-builtin -nostdlib -static -fno-stack-protector -fuse-ld=lld -Wl,-e,_start -o $D/lnx788 $D/lnx788.c $D/gen788.c || exit 1
timeout 10 $QEMU -cpu neoverse-n2,pauth-impdef=on $D/lnx788 1 6; echo rc=$?
[ -n "${QUICK:-}" ] && exit 0
for m in 6 3; do for n in 1 4 8 16; do for k in 1 2 3; do timeout 10 $QEMU -cpu neoverse-n2,pauth-impdef=on $D/lnx788 $n $m; done; done; done
