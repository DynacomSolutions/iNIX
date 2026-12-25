// 
// GeneratedStringSymbols_Names.swift
// Auto-Generated symbols for localized strings defined in “Names.xcstrings”.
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
    /// Namespace for strings in file “Names.xcstrings”.
    enum Names {
        /**
         Localized string for key “manual.key” in table “Names.xcstrings”.
         */
        static var manualKey: LocalizedStringResource {
            LocalizedStringResource("manual.key", table: "Names", bundle: resourceBundleDescription)
        }
    }
}