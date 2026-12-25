#!/bin/sh
# 10.INIX-474: the pod's Darwin Swift SDK bundle (scripts/ci/darwin_bundle.py) lacks the xtool layout that scripts/macro-plugin-load/make_macro_bundle.py shadows:
# empty placeholders for Apple's own macro plugins and the macro server behind swift-plugin-server, per platform. Add them (idempotent; kept out of darwin_bundle.py
# because that file was part of the xcode-inputs cache key until 10.INIX-938). usage: perf-macro-stubs.sh [BUNDLE]
set -eu
B=${1:-$HOME/.swiftpm/swift-sdks/darwin.artifactbundle}
for p in "$B"/Developer/Platforms/*.platform/Developer; do
  mkdir -p "$p/usr/lib/swift/host/plugins" "$p/usr/bin"
  for m in FoundationModelsMacros PreviewsMacros SwiftUIMacros; do : > "$p/usr/lib/swift/host/plugins/lib$m.so"; done
  ln -sfn ../../../../../../OpenAppleMacrosServer "$p/usr/bin/swift-plugin-server"
done
# 10.INIX-484: darwin_bundle.py links toolset/bin/llvm-lib to LLVM's COFF llvm-lib, which ignores -static/-filelist (swb: "not a COFF object" on a Greeter.LinkFileList).
# xtool's llvm-lib is llvm-libtool-darwin. Repoint the pod's link (kept out of darwin_bundle.py for the same old cache-key reason).
L=$B/toolset/bin/llvm-lib
if [ -L "$L" ]; then t=$(dirname "$(readlink -f "$L")")/llvm-libtool-darwin; [ -x "$t" ] && ln -sfn "$t" "$L"; fi
