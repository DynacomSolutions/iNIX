#!/bin/sh
# Host unit test for dxrun/madvise.h and dxrun/rusage.h (mo-q05gah).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v "$c" >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "dxrun_madv_rusage_test: no host C compiler (clang, gcc or cc)" >&2; exit 2; }
work_base=${INIX_TEST_TMP:-${INIX_DATA:-$HOME/.inix}}
if [ ! -d "$work_base" ]; then
    work_base=${HOME}/.cache/inix-test
fi
mkdir -p "$work_base"
work=$(mktemp -d "$work_base/dxrun-madv-rusage-test.XXXXXX")
trap 'rm -rf "$work"' EXIT INT TERM
"$cc" -std=gnu11 -O2 -Wall -Wextra -Werror -I"$here" -o "$work/dxrun_madv_rusage_test" "$here/dxrun_madv_rusage_test.c"
"$work/dxrun_madv_rusage_test"

# Verify dxrun/bsd.c and the QEMU fast-brk patch actually wire up the fixes.
bsd="$here/dxrun/bsd.c"
patch="$here/qemu/patches/0003-linux-user-aarch64-fast-brk.patch"

grep -q '#include "madvise.h"' "$bsd"
grep -q '#include "rusage.h"' "$bsd"
grep -q 'dx_madvise_linux_advice(adv)' "$bsd"
grep -q 'dx_rusage_linux_to_darwin(lb)' "$bsd"
if grep -q 'adv == 4 || adv == 7 || adv == 5' "$bsd"; then
    echo "dxrun_madv_rusage_test: bsd.c still maps Darwin MADV_DONTNEED to Linux MADV_DONTNEED" >&2
    exit 1
fi
if grep -q 'DX_LINUX_MADV_COLD && rr == -22' "$bsd"; then
    echo "dxrun_madv_rusage_test: bsd.c still swallows EINVAL for MADV_COLD" >&2
    exit 1
fi

if grep -q 'QEMU_EINVAL' "$patch"; then
    echo "dxrun_madv_rusage_test: patch references undefined QEMU_EINVAL" >&2
    exit 1
fi
grep -q 'int ladv = (adv == 4) ? 20 /\* MADV_COLD \*/ : 4 /\* MADV_DONTNEED \*/;' "$patch"
grep -q 'maxrss \* 1024' "$patch"
grep -q 'put_user_s64(maxrss, (abi_ulong)bargs\[1\] + 32)' "$patch"

echo "dxrun_madv_rusage_test: wiring checks ok (bsd.c + 0003-linux-user-aarch64-fast-brk.patch)"
