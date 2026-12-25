#!/bin/bash
# 2.INIX-539: self-test of verdict.sh (no Apple tools). Prints "verdict selftest passed" or exits 1.
cd "$(dirname "$0")/../.." || exit 1
. scripts/xctest/verdict.sh
d=$(mktemp -d); trap 'rm -rf "$d"' EXIT
printf 'Executed 3 tests, with 0 failures\n** TEST EXECUTE SUCCEEDED **\n' >"$d/ok"
printf 'Test run with 2 tests in 1 suite passed\n** TEST EXECUTE SUCCEEDED **\n' >"$d/swift"
printf 'Executed 0 tests, with 0 failures\n** TEST EXECUTE SUCCEEDED **\n' >"$d/zero"
printf 'Executed 3 tests, with 1 failures\n** TEST EXECUTE FAILED **\n' >"$d/bad"
chk() { out=$(verdict x "$2" "$d/$1"); case "$out" in *"$3"*) ;; *) echo "FAIL: $1 exit $2 gave '$out', wanted $3"; exit 1;; esac; }
chk ok 0 PASS; chk swift 0 PASS; chk zero 0 FAIL; chk bad 65 FAIL; chk ok 142 FAIL
echo "verdict selftest passed"
