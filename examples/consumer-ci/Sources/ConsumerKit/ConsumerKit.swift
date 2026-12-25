import Foundation
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

public enum ConsumerKit {
    /// A line naming the UI framework the target SDK provides, so a wrong SDK fails to compile rather than silently linking.
    public static func greeting(_ name: String) -> String {
        #if canImport(UIKit)
        let ui = String(describing: UIView.self)
        #elseif canImport(AppKit)
        let ui = String(describing: NSView.self)
        #else
        let ui = "none"
        #endif
        let data = try! JSONEncoder().encode(["name": name, "ui": ui])
        return String(decoding: data, as: UTF8.self)
    }
}
