#!/bin/sh
# Run in the consumer setup environment with lshost built from the checkout.
# Usage: sh scripts/darwinuser/launchd451_linux.sh OUT_DIR
set -eu
out=${1:?output directory}
mkdir -p "$out"
out=$(cd "$out" && pwd)
here=$(cd "$(dirname "$0")" && pwd)
: "${INIX_CLANG:?}" "${INIX_SDK_IPHONESIMULATOR:?}" "${INIX_LSHOST:?}" "${INIX_MACHBROKER:?}"
cat > "$out/rights.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict><key>com.apple.private.xpc.launchd.job-manager</key><true/></dict>
</plist>
PLIST
compile() {
    "$INIX_CLANG" --target=arm64-apple-ios18.0-simulator -isysroot "$INIX_SDK_IPHONESIMULATOR" \
        -fuse-ld=lld -O1 "$here/fixtures/launchd451.c" "$@"
}
compile -o "$out/unentitled"
compile -o "$out/entitled" "-Wl,-sectcreate,__TEXT,__entitlements,$out/rights.plist"

python3 -I - "$here/simlaunch.py" "$out/loaded" <<'PY'
import runpy
import sys

job_word = runpy.run_path(sys.argv[1])["lshost_job_word"]
with open(sys.argv[2], "w") as records:
    for label, job in (
        ("com.inix.managed", {"_ManagedBy": "com.apple.runningboard"}),
        ("com.inix.other", {"_ManagedBy": "com.inix.other-manager"}),
        ("com.inix.unmanaged", {}),
    ):
        program = "/usr/bin/true"
        word = job_word(f"/System/Library/LaunchAngels/{label}.plist", job)
        print(label, program, program, "", word.removeprefix("LSHOST_JOB="), "0", sep="\t", file=records)
PY
run() {
    SIMHOME="$out/device-$1" SIM_EXTRA_ENV="LSHOST_LOADED=$out/loaded LSHOST_QUIET=1" MACHBROKER="$INIX_MACHBROKER" \
        timeout 90 sh "$here/broker.sh" sh "$here/simrun.sh" 60 "$INIX_LSHOST" \
        "$out/$1" "$1" > "$out/$1.log" 2>&1 || { cat "$out/$1.log"; exit 1; }
    grep -Fx "$2" "$out/$1.log" || { cat "$out/$1.log"; exit 1; }
}
run entitled 'launchd451: loaded job, idle monitor and empty manager matched'
run unentitled 'launchd451: unentitled request refused'
