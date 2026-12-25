// 
// GeneratedStringSymbols_a--b.swift
// Auto-Generated symbols for localized strings defined in “a--b.xcstrings”.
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
    /// Namespace for strings in file “a--b.xcstrings”.
    enum AB {
        /**
         Localized string for key “k” in table “a--b.xcstrings”.
         */
        static var k: LocalizedStringResource {
            LocalizedStringResource("k", table: "a--b", bundle: resourceBundleDescription)
        }
    }
}