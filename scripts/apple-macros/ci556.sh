#!/bin/bash
# 9.INIX-585: CI cell of 3.INIX-556. Builds the Apple macros plugin from this tree (the pinned toolchains copy predates PreviewsMacros.KitViewMacro), makes the macro
# bundle and the developer dir, then compares the Linux expansion of examples/previews-kit with Apple's committed text (expand556.sh). No Mac, nothing runs.
#   ci556.sh WORK DOWNLOADS
set -eu
W=$1 DL=$2; R=$(cd "$(dirname "$0")/../.." && pwd)
SW=$DL/swift-6.4.1/swift-6.4.1-RELEASE-ubuntu24.04/usr; BASE=$HOME/.swiftpm/swift-sdks/darwin.artifactbundle
rm -rf "$W/sdks077" "$W/sdks" "$W/dev" "$W/out" "$W/cache"; mkdir -p "$W"
# 10.INIX-893: xcode-macros-inputs.sh caches the built plugin in the registry (keyed by Package.swift, Package.resolved, Sources and the Swift pin). A hit skips the swift-syntax compile.
PLUGIN=${INIX_MACROS_PLUGIN:-}
if [ -x "$PLUGIN" ]; then echo "apple macros plugin: cached build $PLUGIN"; else
  PLUGIN=$W/plugin/release/AppleMacrosPlugin
  "$SW/bin/swift" build -c release --package-path "$R/scripts/apple-macros" --scratch-path "$W/plugin" > "$W/plugin.log" 2>&1 || { tail -30 "$W/plugin.log"; exit 1; }
fi
python3 -I "$R/scripts/swiftbuild/make_swift_sdk.py" --bundle "$BASE" --host-clang-resource-dir "$SW/lib/clang/21" --xcode-sdks "$DL/xcode-27-cirrus/sdks" --out "$W/sdks077/darwin.artifactbundle" > /dev/null
python3 -I "$R/scripts/macro-plugin-load/make_macro_bundle.py" --bundle "$W/sdks077/darwin.artifactbundle" --plugin "$PLUGIN" --out "$W/sdks/darwin.artifactbundle" --no-sdk-floor > /dev/null
for f in "$SW"/lib/swift/linux/*.so*; do case $f in */libncurses*|*/libtinfo*) ;; *) ln -sf "$f" "$W/sdks/darwin.artifactbundle/";; esac; done   # as scripts/repro-signed/run.sh: swift-frontend passes no LD_LIBRARY_PATH to the plugin
python3 -I "$R/scripts/swiftbuild/make_developer_dir.py" --bundle "$W/sdks/darwin.artifactbundle" --out "$W/dev" --stubs --xcode-sdks "$DL/xcode-27-cirrus/sdks" > /dev/null
# 10.INIX-885: the expansions get their own module cache. The default ~/.cache one is shared with the other cells of the pod.
# Only this step: the plugin build keeps its SwiftPM cache.
XDG_CACHE_HOME=$W/cache HOSTBIN=$SW/bin exec bash "$R/scripts/apple-macros/expand556.sh" "$W/sdks/darwin.artifactbundle" "$W/dev" "$W/out"
