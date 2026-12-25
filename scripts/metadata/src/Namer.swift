import Foundation

@objc(SwiftNamer) public class SwiftNamer: NSObject {
    let name: String
    @objc public init(name: String) { self.name = name }
    @objc public func shout() -> String { name.uppercased() }
}
