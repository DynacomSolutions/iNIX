#!/bin/bash
# Acquisition phase (network allowed): fetch every dependency the offline harness needs into $S/deps.
#   acquire.sh [S]     S = scratch dir (default <iNIX .data>/scratch/inix-012)
# Produces $S/deps/{sample,plugin}/ (SwiftPM scratch skeleton: checkouts, repositories, workspace-state.json,
# Package.resolved) and $S/deps/gomod (Go module cache). The offline harness only reads these.
set -eu
D=${D:-${INIX_DATA:-$HOME/.inix}}; S=${1:-$D/scratch/inix-012}
R=$(cd "$(dirname "$0")/../.." && pwd)
python3 -I "$R/scripts/lib/downloads.py" ensure --root "$D/downloads" swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr || exit 1   # 10.INIX-946: fetch any missing entry from INIX_DOWNLOADS_HOST
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
mkdir -p "$S/deps/src"
resolve() { # NAME PKGDIR
  rm -rf "$S/deps/src/$1" "$S/deps/$1"; cp -a "$2" "$S/deps/src/$1"
  (cd "$S/deps/src/$1" && swift package resolve --scratch-path "$S/deps/$1" \
     --cache-path "$S/deps/cache-$1" --config-path "$S/deps/cfg-$1" --security-path "$S/deps/sec-$1")
  cp "$S/deps/src/$1/Package.resolved" "$S/deps/$1/Package.resolved"
}
resolve sample "$R/examples/swiftpm-sample"
resolve plugin "$R/scripts/apple-macros"
GOMODCACHE="$S/deps/gomod" GOPROXY=https://proxy.golang.org go mod download -C "$R"
echo acquired
