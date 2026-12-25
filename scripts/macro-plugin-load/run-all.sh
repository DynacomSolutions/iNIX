#!/bin/bash
# Clean rebuild of the bundle copies and every INIX-098 cell. Writes $S/rc-all.txt for make_evidence.py.
# Env: PLUGIN (AppleMacrosPlugin ELF, built by scripts/apple-macros; default: the 3.INIX-085 scratch build),
#      SWIFT_BUILD_BIN (patched swift-build from 3.INIX-077, needed for cells b-*).
set -u
D=${INIX_DATA:-$HOME/.inix}; S=$D/scratch/inix-098
H=$(cd "$(dirname "$0")" && pwd); R=$H/../..
export PLUGIN=${PLUGIN:-$D/scratch/inix-085/plugin-build/release/AppleMacrosPlugin}
export SWIFT_BUILD_BIN=${SWIFT_BUILD_BIN:-$D/scratch/inix-077/swift-build-0002}
export PATH=$D/downloads/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr/bin:$PATH
BASE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle
find "$S" -mindepth 1 -maxdepth 1 ! -name src -exec rm -rf {} +
mkdir -p "$S/sdks077" "$S/sdks" "$S/logs"; : > "$S/rc-all.txt"
python3 -I "$R/scripts/swiftbuild/make_swift_sdk.py" --bundle "$BASE" --host-clang-resource-dir "$(dirname "$(command -v swift)")/../lib/clang/21" --out "$S/sdks077/darwin.artifactbundle" > /dev/null || exit 1
python3 -I "$H/make_macro_bundle.py" --bundle "$S/sdks077/darwin.artifactbundle" --plugin "$PLUGIN" --out "$S/sdks/darwin.artifactbundle" > /dev/null || exit 1
python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$S/sdks/darwin.artifactbundle" --out "$S/dev-stubs" --stubs > /dev/null || exit 1
B=$S/sdks/darwin.artifactbundle
"$H/build-cell.sh" a-ios-debug native arm64-apple-ios debug "$S/sdks" | tee -a "$S/rc-all.txt"
"$H/build-cell.sh" a-mac-release native arm64-apple-macosx release "$S/sdks" | tee -a "$S/rc-all.txt"
export DEVELOPER_DIR=$S/dev-stubs
"$H/build-cell.sh" b-ios-debug swiftbuild arm64-apple-ios debug "$S/sdks" | tee -a "$S/rc-all.txt"
"$H/build-cell.sh" b-mac-release swiftbuild arm64-apple-macosx release "$S/sdks" | tee -a "$S/rc-all.txt"
unset DEVELOPER_DIR
SDKROOT_IOS=$B/Developer/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS27.0.sdk
LIM=(systemd-run --user --scope -q -p MemoryHigh=8G -p MemoryMax=12G -p MemorySwapMax=512M timeout 600 nice -n19)
"${LIM[@]}" python3 -I "$H/ingest_cell.py" --sdkroot "$SDKROOT_IOS" --resource-dir "$B/resources/swift" --work "$S/c" > "$S/logs/c-ingest.log" 2>&1
echo "c-ingest rc=$?" | tee -a "$S/rc-all.txt"
echo "python3 -I ingest_cell.py --sdkroot <bundle iPhoneOS27.0.sdk> --resource-dir <bundle>/resources/swift --work <scratch>/c" > "$S/logs/c-ingest.cmd"
"$H/negative.sh" "$S/sdks077" | tee -a "$S/rc-all.txt"
NB=$S/neg-no-markers/darwin.artifactbundle
"${LIM[@]}" python3 -I "$H/ingest_cell.py" --sdkroot "$NB/Developer/Platforms/iPhoneOS.platform/Developer/SDKs/iPhoneOS27.0.sdk" --resource-dir "$NB/resources/swift" --work "$S/c-neg" > "$S/logs/neg-c-ingest.log" 2>&1
echo "neg-c-ingest rc=$?" | tee -a "$S/rc-all.txt"
echo "python3 -I ingest_cell.py --sdkroot <no-markers bundle iPhoneOS27.0.sdk> --resource-dir <bundle>/resources/swift --work <scratch>/c-neg" > "$S/logs/neg-c-ingest.cmd"
