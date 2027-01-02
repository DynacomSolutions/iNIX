#!/bin/sh
# mo-cbelct: build and run the host unit tests for dxrun workloop/workqueue wakeup handoff
# (kevent.c, thread.c) and immutable ropath classification with redundant slashes (path.c).
#   sh scripts/darwinuser/dxrun_workloop_test.sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
tmp=$(mktemp -d "${TMPDIR:-/tmp}/dxrun-wl.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
cc=${CC:-}
[ -n "$cc" ] || for c in clang gcc cc; do command -v "$c" >/dev/null 2>&1 && { cc=$c; break; }; done
[ -n "$cc" ] || { echo "dxrun_workloop_test: no host C compiler (clang, gcc or cc)" >&2; exit 2; }

"$cc" -std=gnu11 -O2 -g -Wall -Wno-unused-function -I"$here/dxrun" \
    "-DKEVENT_C=\"$here/dxrun/kevent.c\"" -o "$tmp/t_kevent" "$here/dxrun_workloop_test.c"
"$tmp/t_kevent"

"$cc" -std=gnu11 -O2 -g -Wall -Wno-unused-function -I"$here/dxrun" \
    "-DTHREAD_C=\"$here/dxrun/thread.c\"" -o "$tmp/t_thread" "$here/dxrun_thread_wq_test.c"
"$tmp/t_thread"

# Also check path.c's ropath_in_immutable directly (handles redundant slashes like <simroot>//System/...,
# while still rejecting /usr//local and . / .. components).
cat > "$tmp/t_ropath.c" <<'EOF'
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef uint8_t u8;
static const char *simroot = "/opt/inix/simroot";
static size_t simrootlen = 17;
static int under_simroot(const char *p)
{
    return p && !strncmp(p, simroot, simrootlen) && (p[simrootlen] == '/' || !p[simrootlen]);
}
#include "ropath_extract.inc"
int main(void)
{
    assert(ropath_in_immutable("/opt/inix/simroot//System/Library/FeatureFlags/Domain/Network.plist") == 1);
    assert(ropath_in_immutable("/System//Library/FeatureFlags/Global.plist") == 1);
    assert(ropath_in_immutable("/usr/lib/libnetwork.dylib") == 1);
    assert(ropath_in_immutable("/usr//lib/libnetwork.dylib") == 1);
    assert(ropath_in_immutable("/usr/local/bin/foo") == 0);
    assert(ropath_in_immutable("/usr//local/bin/foo") == 0);
    assert(ropath_in_immutable("/System/Library/../PrivateFrameworks/Foo") == 0);
    assert(ropath_in_immutable("/System/Library/./FeatureFlags") == 0);
    printf("ok   path.c ropath_in_immutable caches redundant-slash immutable paths safely\n");
    return 0;
}
EOF
python3 - "$here/dxrun/path.c" "$tmp/ropath_extract.inc" <<'PY'
import re, sys
src = open(sys.argv[1]).read()
m = re.search(r"static int ropath_has_bad\(.*?static int ropath_in_immutable\(.*?\n\}", src, re.S)
assert m, "could not extract ropath helpers from path.c"
open(sys.argv[2], "w").write(m.group(0) + "\n")
PY
"$cc" -std=gnu11 -O2 -g -Wall -I"$tmp" -o "$tmp/t_ropath" "$tmp/t_ropath.c"
"$tmp/t_ropath"
