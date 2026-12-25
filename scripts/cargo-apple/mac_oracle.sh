#!/bin/bash
# 10.INIX-744: the Mac side of the Rust Apple-targets lane. Runs `cargo test` of examples/cargo-apple-probe natively on a Mac for
# aarch64-apple-darwin and aarch64-apple-ios-sim (a booted simulator, `xcrun simctl spawn` as the Cargo runner) and builds aarch64-apple-ios, and prints the results as JSON between markers (artifacts do not register on
# mac-vm-apple). Dispatch: gh workflow run xctest-oracle.yml -f ref=<branch> -f script=scripts/cargo-apple/mac_oracle.sh
# The JSON between the markers is examples/cargo-apple-probe/mac-oracle.json.
set -euo pipefail
repo=$(cd "$(dirname "$0")/../.." && pwd)
work=${RUNNER_TEMP:-${TMPDIR:-/tmp}}/cargo-apple-oracle; mkdir -p "$work"
export RUSTUP_HOME=$work/rustup CARGO_HOME=$work/cargo CARGO_TARGET_DIR=$work/target PATH=$work/cargo/bin:$PATH
if ! command -v cargo >/dev/null || ! cargo --version | grep -q '^cargo 1\.99\.0'; then
  curl -fsSL -o "$work/rustup-init" https://static.rust-lang.org/rustup/archive/1.29.3/aarch64-apple-darwin/rustup-init
  echo "63752a1919a3a4793173ec70f8f212621a7ce38ba6a246095984482f4de20f9f  $work/rustup-init" | shasum -a 256 -c -
  chmod +x "$work/rustup-init"
  "$work/rustup-init" -y --no-modify-path --profile minimal --default-toolchain 1.99.0 \
    --target aarch64-apple-darwin --target aarch64-apple-ios --target aarch64-apple-ios-sim
fi
sw_vers; xcodebuild -version; cargo --version
cd "$repo/examples/cargo-apple-probe"
step() { echo "cargo-apple-oracle: $(date -u +%H:%M:%S) $*"; }   # 10.INIX-784: progress in the job log (two runs stalled unseen)
# 10.INIX-824: every simctl call is bounded. Runs 43571656659, 43572733864, 43565613194, 43502399732 and 43496678094 hung in `simctl boot` /
# `bootstatus` until the 30-minute job limit; the device trap was set after the boot, so each cancelled run left a booting cargo-apple-744 behind
# on the reused VM. Now: a device per run, deleted on EXIT (trap set before the boot), leftovers of earlier runs deleted first, boot bounded to
# 180 s with one retry after `shutdown all`, a CoreSimulatorService restart and `erase`, and a clear failure line instead of a hang.
to() { perl -e 'alarm shift; exec @ARGV' "$@"; }   # to SECONDS CMD...
sim_boot_failed() { step "simulator state"; to 60 xcrun simctl list devices booted 2>&1 | tail -n 20 || true
  echo "SIMULATOR BOOT FAILED: $udid ($rt) did not boot in 180 s, twice"; exit 3; }
# a simulator for the -ios-sim run: the newest iOS runtime, an iPhone
step "leftover simulators"
to 60 xcrun simctl list devices -j | python3 -c 'import json,sys; [print(d["udid"], d["state"], d["name"]) for v in json.load(sys.stdin)["devices"].values() for d in v if d["name"].startswith("cargo-apple-744")]' |
  while read -r old state name; do echo "  delete $old ($state, $name)"; to 60 xcrun simctl shutdown "$old" >/dev/null 2>&1 || true; to 60 xcrun simctl delete "$old" || true; done || true
step simulator runtime
rt=$(to 60 xcrun simctl list runtimes -j | python3 -c 'import json,sys; r=[x for x in json.load(sys.stdin)["runtimes"] if x["platform"]=="iOS" and x["isAvailable"]]; print(r[-1]["identifier"])')
name=cargo-apple-744-${GITHUB_RUN_ID:-local}-$$
udid=$(to 60 xcrun simctl create "$name" "iPhone 17 Pro" "$rt" 2>/dev/null || to 60 xcrun simctl create "$name" com.apple.CoreSimulator.SimDeviceType.iPhone-16 "$rt")
trap 'to 60 xcrun simctl shutdown "$udid" >/dev/null 2>&1 || true; to 60 xcrun simctl delete "$udid" || true' EXIT
step "boot $udid ($rt)"
t0=$SECONDS
if ! { to 180 xcrun simctl boot "$udid" && to 180 xcrun simctl bootstatus "$udid" -b >/dev/null; }; then
  step "boot did not finish in 180 s: shutdown all, restart CoreSimulatorService, erase, boot again"
  to 60 xcrun simctl shutdown all || true
  killall -9 com.apple.CoreSimulator.CoreSimulatorService 2>/dev/null || true
  to 60 xcrun simctl erase "$udid" || true
  t0=$SECONDS
  { to 180 xcrun simctl boot "$udid" && to 180 xcrun simctl bootstatus "$udid" -b >/dev/null; } || sim_boot_failed
fi
step "booted in $((SECONDS - t0)) s"
export CARGO_TARGET_AARCH64_APPLE_IOS_SIM_RUNNER="xcrun simctl spawn $udid"
out=$work/out; mkdir -p "$out"
for t in aarch64-apple-darwin aarch64-apple-ios aarch64-apple-ios-sim; do
  run=1; case "$t" in aarch64-apple-ios) run=0 ;; esac
  step "cargo test $t (run=$run)"
  if [ $run = 1 ]; then cargo test --locked --target "$t" -- --test-threads=1 > "$out/$t.txt" 2>&1 || true
  else cargo test --locked --target "$t" --no-run > "$out/$t.txt" 2>&1 && echo "build ok" >> "$out/$t.txt" || true; fi
done
step results; tail -n 3 "$out"/*.txt
python3 - "$out" "$rt" <<'EOF'
import json, os, re, subprocess, sys
out, rt = sys.argv[1], sys.argv[2]
res = {"source": "mac_oracle.sh (10.INIX-744)", "macos": subprocess.run(["sw_vers", "-productVersion"], capture_output=True, text=True).stdout.strip(),
       "sim_runtime": rt, "triples": {}}
for f in sorted(os.listdir(out)):
    t = f[:-4]; text = open(os.path.join(out, f)).read()
    tests = {m[1]: m[2] for m in re.finditer(r"^test (\S+) \.\.\. (ok|FAILED|ignored)\s*$", text, re.M)}
    res["triples"][t] = {"tests": tests} if tests else {"build": "ok" if "build ok" in text else "FAILED"}
    print(f"== {t}\n{text[-3000:]}")
print("===== CARGO-APPLE-ORACLE BEGIN =====")
print(json.dumps(res, indent=1, sort_keys=True))
print("===== CARGO-APPLE-ORACLE END =====")
EOF
