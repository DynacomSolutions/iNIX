#!/bin/sh
# 10.INIX-873: dxrun's on-disk cache of patched segments (scripts/darwinuser/dxrun/cache.c). For a Darwin PROGRAM (a copy is made, so
# its timestamps are its own), in a new cache directory WORK/cache:
#   1. a first run writes entries, and prints what a run without the cache prints;
#   2. a second run with DXRUN_PATCH_CHECK=1 maps the entries and finds them equal to a fresh scan ("N from the cache", N > 0);
#   3. after `touch` of the program (new ctime) a run writes new entries, and the old ones are not used;
#   4. DXRUN_CACHE=0 writes nothing; 5. DXRUN_CACHE_MAX=1 leaves at most one entry.
# DXRUN, DXROOT and QEMU as for scripts/darwinuser/run.sh. WORK must not be under /tmp.
#   sh scripts/darwinuser/cache873_check.sh WORK PROGRAM [ARGS...]
set -u
here=$(cd "$(dirname "$0")" && pwd)
work=$1; shift; prog=$1; shift
mkdir -p "$work"; rm -rf "$work/cache" "$work/prog"; mkdir -p "$work/prog"
p="$work/prog/$(basename "$prog")"; cp "$prog" "$p"
fail=0
ok() { echo "ok $*"; }
bad() { echo "FAIL $*"; fail=1; }
entries() { find "$work/cache" -name '*.pc' 2>/dev/null | wc -l; }
run() { sh "$here/run.sh" 300 "$p" "$@" 2>"$work/err.txt"; }

DXRUN_CACHE=0 DXRUN_CACHE_DIR="$work/cache" run "$@" > "$work/want.txt"; rc0=$?
[ "$(entries)" -eq 0 ] && ok "DXRUN_CACHE=0 writes nothing" || bad "DXRUN_CACHE=0 wrote $(entries) entries"
DXRUN_CACHE_DIR="$work/cache" run "$@" > "$work/got1.txt"; rc1=$?
n1=$(entries)
[ "$n1" -gt 0 ] && ok "first run wrote $n1 entries" || bad "first run wrote no entry"
[ $rc1 -eq $rc0 ] && cmp -s "$work/want.txt" "$work/got1.txt" && ok "first run: same output and rc ($rc1) as without the cache" || bad "first run: rc $rc1 (want $rc0) or output differs"
DXRUN_CACHE_DIR="$work/cache" DXRUN_PATCH_CHECK=1 run "$@" > "$work/got2.txt"; rc2=$?
c2=$(sed -n 's/.*patched identically, \([0-9]*\) from the cache.*/\1/p' "$work/err.txt" | tail -1); c=$c2
[ -n "$c" ] && [ "$c" -gt 0 ] && ok "second run: $c bytes from the cache, equal to a fresh scan" || bad "second run: no cached bytes checked ($(grep DXRUN_PATCH_CHECK "$work/err.txt" | tail -1))"
[ $rc2 -eq $rc0 ] && cmp -s "$work/want.txt" "$work/got2.txt" && ok "second run: same output and rc ($rc2)" || bad "second run: rc $rc2 (want $rc0) or output differs"
[ "$(entries)" -eq "$n1" ] && ok "second run wrote no entry" || bad "second run: $(entries) entries, was $n1"
touch "$p"
DXRUN_CACHE_DIR="$work/cache" DXRUN_PATCH_CHECK=1 run "$@" > /dev/null
c=$(sed -n 's/.*patched identically, \([0-9]*\) from the cache.*/\1/p' "$work/err.txt" | tail -1)
DXRUN_CACHE_DIR="$work/cache" run "$@" > /dev/null
n3=$(entries)
[ "$n3" -gt "$n1" ] && ok "after touch: $n3 entries (new key)" || bad "after touch: $n3 entries, was $n1"
# dyld's entries (from the root) still match, the program's do not: fewer cached bytes than the second run
[ -n "$c" ] && [ -n "$c2" ] && [ "$c" -lt "$c2" ] && ok "after touch: $c cached bytes, fewer than $c2" || bad "after touch: ${c:-no} cached bytes, second run had ${c2:-none}"
rm -rf "$work/cache"
DXRUN_CACHE_DIR="$work/cache" DXRUN_CACHE_MAX=1 run "$@" > /dev/null
[ "$(entries)" -le 1 ] && ok "DXRUN_CACHE_MAX=1: $(entries) entry" || bad "DXRUN_CACHE_MAX=1: $(entries) entries"
exit $fail
