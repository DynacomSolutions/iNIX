// 
// GeneratedStringSymbols_SourceFr.swift
// Auto-Generated symbols for localized strings defined in “SourceFr.xcstrings”.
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
    /// Namespace for strings in file “SourceFr.xcstrings”.
    enum SourceFr {
        /**
         Localized string for key “bonjour” in table “SourceFr.xcstrings”.
         */
        static func bonjour(_ arg1: String) -> LocalizedStringResource {
            LocalizedStringResource("bonjour", defaultValue: "\(arg1)", table: "SourceFr", bundle: resourceBundleDescription)
        }
    }
}