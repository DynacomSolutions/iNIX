#!/bin/sh
# 10.INIX-761: run an XCTest bundle built for the iOS simulator (Swift `swift build --build-tests`, or Xcode's .xctest) in the simulator runtime under
# dxrun, as `simctl spawn DEVICE xctest BUNDLE` does on a Mac: the iPhoneSimulator platform's Agents/xctest loads the bundle, with XCTest and
# Testing found through DYLD_FRAMEWORK_PATH and DYLD_LIBRARY_PATH (scripts/darwinuser/xctest_oracle.py, scripts/xctest/oracle_run.sh).
#   sim-xctest SECONDS BUNDLE.xctest [XCTEST_ARGS...]      e.g. sim-xctest 600 .build/arm64-apple-ios-simulator/debug/MyPackageTests.xctest
# INIX_SIM_DEVELOPER=the platform's Developer folder (the consumer entry's dxrun component sets it, with SIMROOT, DXRUN, DXROOT and QEMU for sim-run).
# The exit code is xctest's: 0 when every test passed, 1 when one failed; output goes to stdout and stderr.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
D=${INIX_SIM_DEVELOPER:?INIX_SIM_DEVELOPER is not set (components: swift dxrun of DynacomSolutions/iNIX/.github/actions/setup)}
[ $# -ge 2 ] || { sed -n 5p "$0" >&2; exit 2; }
t=$1; shift
run=$here/simrun.sh; [ -f "$run" ] || run=$here/sim-run
SIM_EXTRA_ENV="DYLD_FRAMEWORK_PATH=$D/Library/Frameworks:$D/Library/PrivateFrameworks DYLD_LIBRARY_PATH=$D/usr/lib ${SIM_EXTRA_ENV:-}" \
  exec sh "$run" "$t" "$D/Library/Xcode/Agents/xctest" "$@"
