#!/bin/bash
# 3.INIX-572 Mac oracle (apple-tools-oracle workflow, mode preview572, Xcode 26 and Xcode 27 runners): Apple's expansion of SwiftUI `#Preview`
# (PreviewsMacros.SwiftUIView, SwiftUIViewGroup_1 and @Previewable), of the labelled `body:` form (SwiftUIView and KitViewMacro), and of the
# UIKit `#Preview` on tvOS and visionOS, on every simulator platform and macOS, dumped by the compiler (-dump-macro-expansions). The Linux plugin
# (scripts/apple-macros) is compared with this text by expand572.sh. Only our fixture is compiled (-typecheck); results print between markers.
#   oracle572.sh OUT
set -u
out=$1; mkdir -p "$out"; fx=examples/previews-kit
xcodebuild -version > "$out/xcodebuild-version"
tc() { # name sdk target file
  xcrun -sdk "$2" swiftc -typecheck -target "$3" -module-name PreviewsKit -Xfrontend -dump-macro-expansions "$fx/$4" > "$out/$1.txt" 2>&1
  echo "rc=$?" >> "$out/$1.txt"
}
while read -r name sdk target file; do tc "$name" "$sdk" "$target" "$file"; done <<'L'
swiftui-iossim iphonesimulator arm64-apple-ios17.0-simulator SwiftUIPreviews.swift
swiftui-tvossim appletvsimulator arm64-apple-tvos17.0-simulator SwiftUIPreviews.swift
swiftui-watchossim watchsimulator arm64-apple-watchos10.0-simulator SwiftUIPreviews.swift
swiftui-xrossim xrsimulator arm64-apple-xros1.0-simulator SwiftUIPreviews.swift
swiftui-macos macosx arm64-apple-macos14.0 SwiftUIPreviews.swift
previewable-iossim iphonesimulator arm64-apple-ios17.0-simulator SwiftUIPreviewable.swift
arguments-iossim iphonesimulator arm64-apple-ios17.0-simulator SwiftUIArguments.swift
arguments-iossim-26 iphonesimulator arm64-apple-ios26.0-simulator SwiftUIArguments.swift
arguments-macos-26 macosx arm64-apple-macos26.0 SwiftUIArguments.swift
labelled-iossim iphonesimulator arm64-apple-ios17.0-simulator Labelled.swift
labelled-tvossim appletvsimulator arm64-apple-tvos17.0-simulator Labelled.swift
labelled-watchossim watchsimulator arm64-apple-watchos10.0-simulator Labelled.swift
labelled-xrossim xrsimulator arm64-apple-xros1.0-simulator Labelled.swift
labelled-macos macosx arm64-apple-macos14.0 Labelled.swift
uikit-tvossim appletvsimulator arm64-apple-tvos17.0-simulator UIKitPreviews.swift
uikit-xrossim xrsimulator arm64-apple-xros1.0-simulator UIKitPreviews.swift
availability-iossim iphonesimulator arm64-apple-ios17.0-simulator Availability.swift
availability-macos macosx arm64-apple-macos14.0 Availability.swift
availability-watchossim watchsimulator arm64-apple-watchos10.0-simulator Availability.swift
arguments-availability-iossim-26 iphonesimulator arm64-apple-ios26.0-simulator ArgumentsAvailability.swift
arguments-availability-iossim iphonesimulator arm64-apple-ios17.0-simulator ArgumentsAvailability.swift
availability-more-iossim iphonesimulator arm64-apple-ios17.0-simulator AvailabilityMore.swift
availability-more-macos macosx arm64-apple-macos14.0 AvailabilityMore.swift
L
for f in "$out"/*; do printf '=====BEGIN %s=====\n' "$(basename "$f")"; cat "$f"; printf '\n=====END %s=====\n' "$(basename "$f")"; done
