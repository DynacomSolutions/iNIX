#!/bin/bash
# inix-883: lnx788 (no dxrun, no libc) under the stock pinned qemu and the diagnostic build; mmap_lock stats per run.
set -u
S=${S:?}; W=$(pwd); A=$W/docs/research/artifacts/inix-788; D=$S/d788; mkdir -p $D
cp $A/lnx788.c $D/; python3 -I $A/gen788.py $D >/dev/null
$INIX_CLANG --target=aarch64-linux-gnu -O1 -ffreestanding -fno-builtin -nostdlib -static -fno-stack-protector -fuse-ld=lld -Wl,-e,_start -o $D/lnx788 $D/lnx788.c $D/gen788.c || exit 1
DQ=$S/bld/prefix/bin/qemu-aarch64
echo "host $(uname -m) cpus $(nproc) quota $(cat /sys/fs/cgroup/cpu.max) date $(date -u +%FT%TZ)"
echo "stock $(sha256sum $QEMU | cut -c1-16) diag $(sha256sum $DQ | cut -c1-16)"
for q in stock diag; do QQ=$QEMU; [ $q = diag ] && QQ=$DQ
  for m in 6 3; do for n in 1 2 4 8; do for k in 1 2 3; do
    r=$(QEMU_INIX_LOCKSTAT=1 timeout 20 $QQ -cpu neoverse-n2,pauth-impdef=on $D/lnx788 $n $m 2>&1 | tr '\n' ' ')
    echo "$q mode=$m n=$n k=$k $r"
  done; done; done
done
