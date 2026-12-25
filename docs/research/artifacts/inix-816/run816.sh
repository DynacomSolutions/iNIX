#!/bin/sh
# 14.INIX-816: QuartzCore's metallib through metal2vulkan (m2v816) and air2spv (census611.py), joined per function.
#   sh run816.sh METALLIB WORK M2V_SRC
# METALLIB  <iOS 27.0 simulator runtime>/Contents/Resources/RuntimeRoot/System/Library/Frameworks/QuartzCore.framework/default.metallib
# WORK      empty folder for the build and the output (scratch, never in the repo)
# M2V_SRC   git checkout of metal2vulkan (github.com/steelbrain/metal2vulkan). The script checks out the pin itself.
# Needs cargo 1.98 or later, python3, llvm-dis, spirv-as and spirv-val. The build takes 4 minutes; the run takes 15 seconds.
set -eu
here=$(cd "$(dirname "$0")" && pwd); repo=$(cd "$here/../../../.." && pwd)
LIB=$1; W=$2; SRC=$3
PIN=219f01365dc4c8eb346816c405b5b17403793764
[ -e "$SRC/.git" ] || { echo "run816: M2V_SRC '$SRC' is not a git checkout of metal2vulkan" >&2; exit 1; }
git -C "$SRC" cat-file -e "$PIN^{commit}" 2>/dev/null || { echo "run816: commit $PIN is not in '$SRC' (run git fetch there)" >&2; exit 1; }
git -C "$SRC" checkout --quiet --detach "$PIN" || { echo "run816: checkout of $PIN failed in '$SRC'" >&2; exit 1; }
[ "$(git -C "$SRC" rev-parse HEAD)" = "$PIN" ] || { echo "run816: '$SRC' is not at $PIN" >&2; exit 1; }
mkdir -p "$W/lib" "$W/harness/src" "$W/out" "$W/cen"
cp "$LIB" "$W/lib/QuartzCore__sim@iphonesimulator.metallib"
cp "$here/m2v816/Cargo.toml" "$W/harness/"; cp "$here/m2v816/src/main.rs" "$W/harness/src/"
sed -i "s#path = \"../m2v/crates/metal2vulkan\"#path = \"$SRC/crates/metal2vulkan\"#" "$W/harness/Cargo.toml"
(cd "$W/harness" && CARGO_TARGET_DIR="$W/cargo-target" cargo build --release)
"$W/cargo-target/release/m2v816" "$W/lib/QuartzCore__sim@iphonesimulator.metallib" "$SRC/crates/metal2vulkan-validation/profiles/gate-lavapipe.json" "$W/out/spv" > "$W/out/m2v.tsv"
python3 -I "$repo/scripts/metal-linux/census611.py" "$W/lib" "$W/cen/out" --json "$W/cen/census.json"
python3 -I "$here/compare816.py" "$W/out/m2v.tsv" "$W/out/spv" "$W/cen/out/QuartzCore__sim@iphonesimulator" "$W/cen/census.json" "$W/out/qc816"
