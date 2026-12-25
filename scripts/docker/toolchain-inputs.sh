#!/bin/sh
# INIX-517: glue for Dockerfile.toolchains (a clean, unprivileged `docker build` of each toolchain group; no registry, no cluster cache).
# Usage: toolchain-inputs.sh install-xcode | env GROUP | run GROUP
#   install-xcode  the steps `xcode-inputs.sh pull` does after unpacking the bundle (macro server, Darwin Swift SDK bundle, rcodesign path), without the registry
#   env GROUP      print the INIX_* exports of the recipes the group needs, in the same order as the CI leg (scripts/runner/run.py recipes)
#   run GROUP      run the group's cells like the CI `toolchain` job
# scripts/ci/*-inputs.sh are not edited here: their content hash is the CI registry cache key.
set -eu
HERE=$(dirname "$(realpath "$0")"); REPO=$(dirname "$(dirname "$HERE")"); CI=$REPO/scripts/ci
XR=${INIX_XCODE_ROOT:-/opt/inix/xcode-inputs}; DL=$XR/downloads; TC=${INIX_TOOLCHAINS_ROOT:-/opt/inix/toolchains}
OAM_HOME=${HOME:-/root}/.swiftpm/swift-sdks/darwin.artifactbundle/OpenAppleMacrosServer
case "${1:-}" in
install-xcode)
  mkdir -p "$(dirname "$OAM_HOME")"; cp "$DL/openapplemacros/OpenAppleMacrosServer" "$OAM_HOME"
  python3 -I "$CI/darwin_bundle.py" --downloads "$DL" --out "$(dirname "$OAM_HOME")"
  d=$DL/rcodesign-0.29.0/apple-codesign-0.29.0-x86_64-unknown-linux-musl; mkdir -p "$d"; ln -sf ../rcodesign "$d/rcodesign" ;;
env)
  for r in $(python3 -I "$REPO/scripts/runner/run.py" recipes "$2"); do
    case $r in
    xcode-inputs) INIX_XCODE_ROOT=$XR sh "$CI/xcode-inputs.sh" env ;;
    lld-inputs) INIX_CI_ROOT=${INIX_CI_ROOT:-/opt/inix/lld} sh "$CI/lld-inputs.sh" env ;;
    toolchains-inputs) INIX_TOOLCHAINS_ROOT=$TC sh "$CI/toolchains-inputs.sh" env ;;
    x1-inputs) INIX_X1_ROOT=${INIX_X1_ROOT:-/opt/inix/x1-inputs} sh "$CI/x1-inputs.sh" env ;;
    esac
  done ;;
run)
  g=$2; eval "$(sh "$0" env "$g")"; mkdir -p "$INIX_WORK" /out; PATH="$CI/shims:$PATH"
  [ -d /opt/inix/go/bin ] && { PATH=/opt/inix/go/bin:$PATH; export GOPROXY=off GOTOOLCHAIN=local GOMODCACHE=/opt/inix/gomod GOCACHE=/opt/inix/gocache; }
  python3 -I "$REPO/scripts/runner/run.py" run --mode all --strict --group "$g" --out /out/results.json
  python3 -I "$REPO/scripts/runner/run.py" check /out/results.json ;;
*) sed -n 2,6p "$0"; exit 2 ;;
esac
