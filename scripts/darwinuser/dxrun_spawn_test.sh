#!/bin/sh
# mo-jd0wzg: build and run the host unit test of dxrun/spawn.c (a process that posix_spawn returned can be looked up at once) and of the
# look-up itself (threads that ask for different processes each get their own answer).
#   sh scripts/darwinuser/dxrun_spawn_test.sh [SPAWN_C [BSD_C]]     default: dxrun/spawn.c and dxrun/bsd.c next to this script
# The look-up code (cs_path_of, dx_procstat and what they call) is cut out of BSD_C and dxrun/dx.h, unchanged.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src=${1:-$here/dxrun/spawn.c}
src=$(cd "$(dirname "$src")" && pwd)/$(basename "$src")
bsd=${2:-$here/dxrun/bsd.c}
[ -r /proc/self/cmdline ] || { echo "dxrun_spawn_test: needs Linux's /proc" >&2; exit 2; }
tmp=$(mktemp -d "${TMPDIR:-/tmp}/dxrun-spawn.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v "$c" >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "dxrun_spawn_test: no host C compiler (clang, gcc or cc)" >&2; exit 2; }

# cut FILE START: the definition whose first line begins with START, up to its closing brace in the first column
cut_def() {
  awk -v start="$2" 'index($0, start) == 1 && $0 !~ /\);[ \t]*(\/\*.*)?$/ { on = 1 } on { print } on && /^}/ { exit }' "$1" > "$tmp/def"
  [ -s "$tmp/def" ] || { echo "dxrun_spawn_test: no definition of '$2' in $1" >&2; exit 2; }
  cat "$tmp/def" >> "$tmp/real.inc"
}
: > "$tmp/real.inc"
cut_def "$here/dxrun/dx.h" 'struct dx_pstat {'
grep '^static char cs_peer\[' "$bsd" >> "$tmp/real.inc" || true   # the shared buffer of older versions
for d in 'static const char *find(' 'static int dx_file_is_dxrun(' 'static long read_small(' 'static void status_ids(' 'static u64 boot_time(' 'int dx_procstat(' \
  'static long proc_cmdline(' 'static int dx_cmdline_prog(' 'static const char *cs_path_of('; do
  cut_def "$bsd" "$d"
done
"$cc" -std=gnu11 -O2 -g -Wall -Wno-unused-function -Wno-unused-variable -pthread -I"$here/dxrun" "-DREAL_INC=\"$tmp/real.inc\"" "-DSPAWN_C=\"$src\"" \
  -o "$tmp/t" "$here/dxrun_spawn_test.c"
"$tmp/t" "$tmp"
