#!/bin/bash
# gate.sh WORKDIR: the INIX-598 gate on RADV, with this row's toolchain and each submit bounded.
T=/var/tmp/inix-613/swift-6.4.1-RELEASE-ubuntu24.04/usr
export SWIFTC=$T/bin/swiftc LD_LIBRARY_PATH=/var/tmp/inix-613/compat:$T/lib/swift/linux INIX_MTL_FENCE_TIMEOUT_MS=10000
cd <worktree-root>/inix-613/iNIX
exec scripts/metal-linux/run_gate.sh "$1"
