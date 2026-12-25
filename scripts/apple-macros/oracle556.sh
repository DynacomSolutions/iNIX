#!/bin/bash
# 3.INIX-556 Mac oracle (apple-tools-oracle workflow, mode preview556, Xcode 26 and Xcode 27 runners): Apple's expansion of the UIKit and AppKit
# `#Preview` (PreviewsMacros.KitViewMacro) for examples/previews-kit, dumped by the compiler (-dump-macro-expansions), plus the diagnostics
# of the misplaced shapes. The Linux plugin (scripts/apple-macros, PreviewsMacros) is compared with this text. Results print between markers.
#   oracle556.sh OUT
set -u
out=$1; mkdir -p "$out"; fx=examples/previews-kit
xcodebuild -version > "$out/xcodebuild-version.txt"
tc() { # name sdk target file
  xcrun -sdk "$2" swiftc -typecheck -target "$3" -module-name PreviewsKit -Xfrontend -dump-macro-expansions "$fx/$4" > "$out/$1.txt" 2>&1
  echo "rc=$?" >> "$out/$1.txt"
}
tc uikit-iossim iphonesimulator arm64-apple-ios17.0-simulator UIKitPreviews.swift
tc uikit-iossim-26 iphonesimulator arm64-apple-ios26.0-simulator UIKitPreviews.swift
tc uikit-tvossim appletvsimulator arm64-apple-tvos17.0-simulator UIKitPreviews.swift
tc uikit-misplaced iphonesimulator arm64-apple-ios17.0-simulator UIKitMisplaced.swift
tc appkit-macos macosx arm64-apple-macos14.0 AppKitPreviews.swift
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
