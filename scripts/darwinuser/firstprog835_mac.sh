#!/bin/bash
# 10.INIX-835: the Mac record of consumer check step 5's first-program case: examples/consumer-ci/c/selftest.c built for macOS, then a 0755 copy, a
# 0644 copy and a missing path started the way a Linux job starts dxrun's first program: from a shell (bash, as darwin-run's caller) and with
# posix_spawn (python3's os.posix_spawn). Lines between "===== FIRSTPROG835 BEGIN =====" and "===== FIRSTPROG835 END =====":
#   shell NAME: rc RC, ok cases N, MESSAGE      spawn NAME: ok pid / errno E
# Dispatch: gh workflow run xctest-oracle.yml -f ref=<full sha> -f script=scripts/darwinuser/firstprog835_mac.sh -f runner=xcode27
set -u
here=$(cd "$(dirname "$0")" && pwd)
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT
sw_vers -productVersion; xcodebuild -version | head -1
xcrun --sdk macosx clang -framework CoreFoundation -o "$d/selftest" "$here/../../examples/consumer-ci/c/selftest.c" || exit 1
codesign -s - -f "$d/selftest" 2>/dev/null
cp "$d/selftest" "$d/selftest-0644"; chmod 0644 "$d/selftest-0644"
echo "===== FIRSTPROG835 BEGIN ====="
for p in selftest selftest-0644 selftest-missing; do
  rc=0; out=$(cd "$d" && bash -c "\"$d/$p\" \"$d\"" 2>&1) || rc=$?
  echo "shell $p: rc $rc, ok cases $(printf '%s\n' "$out" | grep -c ' \.\.\. ok$'), $(printf '%s\n' "$out" | grep -m1 -iE 'denied|no such' | sed "s#$d/##g")"
  python3 -c '
import os, sys
try:
    pid = os.posix_spawn(sys.argv[1], [sys.argv[1], sys.argv[2]], dict(os.environ), file_actions=[(os.POSIX_SPAWN_OPEN, 1, "/dev/null", os.O_WRONLY, 0)])
    os.waitpid(pid, 0); print("spawn %s: ok" % os.path.basename(sys.argv[1]))
except OSError as e:
    print("spawn %s: errno %d" % (os.path.basename(sys.argv[1]), e.errno))' "$d/$p" "$d"
done
echo "===== FIRSTPROG835 END ====="
