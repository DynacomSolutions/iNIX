// 
// GeneratedStringSymbols_Self.swift
// Auto-Generated symbols for localized strings defined in “Self.xcstrings”.
// 

import Foundation

#if SWIFT_PACKAGE
private let resourceBundle = Foundation.Bundle.module
@available(macOS 13, iOS 16, tvOS 16, watchOS 9, *)
private let resourceBundleDescription = LocalizedStringResource.BundleDescription.atURL(resourceBundle.bundleURL)
#else

private class ResourceBundleClass {}
@available(macOS 13, iOS 16, tvOS 16, watchOS 9, *)
private let resourceBundleDescription = LocalizedStringResource.BundleDescription.forClass(ResourceBundleClass.self)
#endif

@available(macOS 13, iOS 16, tvOS 16, watchOS 9, *)
extension LocalizedStringResource {
    /// Namespace for strings in file “Self.xcstrings”.
    enum `Self` {
        /**
         Localized string for key “k” in table “Self.xcstrings”.
         */
        static var k: LocalizedStringResource {
            LocalizedStringResource("k", table: "Self", bundle: resourceBundleDescription)
        }
    }
}