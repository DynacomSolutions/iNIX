#!/bin/sh
# Build and run the host tests of the spool guard and relay in lshost.c.
#   sh scripts/darwinuser/lshost_spool_guard_test.sh [LSHOST_C]     default: fixtures/lshost.c next to this script
#   Set GUARD_MODE=pages to skip ASan and use the guard-page build (the mode for a toolchain without the ASan runtime).
#   Set OUT to a build folder (default: a new folder under TMPDIR).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src=${1:-$here/fixtures/lshost.c}
if [ -n "${OUT:-}" ]; then tmp=$OUT; mkdir -p "$tmp"; else tmp=$(mktemp -d "${TMPDIR:-/tmp}/lshostguard.XXXXXX"); trap 'rm -rf "$tmp"' EXIT; fi
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v $c >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "lshost_spool_guard: no host C compiler (clang, gcc or cc)" >&2; exit 2; }
grep -F 'for (unsigned p = 8;' "$src" > "$tmp/guard_loop.inc"
[ "$(wc -l < "$tmp/guard_loop.inc")" -eq 1 ] || { echo "lshost_spool_guard: expected one stamping loop in $src" >&2; exit 2; }
sed -n '/^static void indigo_pump(void)$/,/^}/p' "$src" > "$tmp/indigo_pump.inc"
# Pick the build mode. The ASan runtime (compiler-rt) is not on every toolchain, so link a tiny program first.
cat > "$tmp/probe.c" <<'EOF2'
#include <stdlib.h>
int main(void) { volatile char *p = malloc(4); p[0] = 1; free((void *)p); return 0; }
EOF2
flags="-std=gnu11 -O1 -g -Wall"
if [ "${GUARD_MODE:-}" != pages ] && "$cc" $flags -fsanitize=address,undefined -o "$tmp/probe" "$tmp/probe.c" >/dev/null 2>&1 && "$tmp/probe"; then
    mode="asan+ubsan"; mflags="-fsanitize=address,undefined -fno-sanitize-recover=undefined"
else
    mode="guard-pages"; mflags="-DGUARD_PAGES"
    if "$cc" $flags -fsanitize=undefined -o "$tmp/probe" "$tmp/probe.c" >/dev/null 2>&1 && "$tmp/probe"; then
        mode="guard-pages+ubsan"; mflags="-DGUARD_PAGES -fsanitize=undefined -fno-sanitize-recover=undefined"
    fi
fi
echo "lshost_spool_guard: compiler $cc, mode $mode"
"$cc" $flags $mflags "-DGUARD_LOOP=\"$tmp/guard_loop.inc\"" "-DINDIGO_PUMP=\"$tmp/indigo_pump.inc\"" -o "$tmp/t" "$here/lshost_spool_guard_test.c"
spool="$tmp/scroll.spool"
: > "$spool"
python3 -I "$here/sim_input.py" scroll 0 -40 --units pixels --spool "$spool"
python3 -I "$here/sim_input.py" tap2 150 400 250 500 --duration 0 --spool "$spool"
LSHOST_INDIGO="$spool" "$tmp/t"
