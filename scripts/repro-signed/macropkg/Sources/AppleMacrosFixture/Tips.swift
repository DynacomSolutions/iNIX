import SwiftUI
import TipKit

public struct SyncTip: Tip {
    @Parameter public static var ready: Bool = false
    public static let visited = Tips.Event(id: "visited")
    public init() {}
    public var title: Text { Text("Sync") }
    public var rules: [Rule] {
        #Rule(Self.$ready) { $0 == true }
        #Rule(Self.visited) { $0.donations.count >= 3 }
    }
}
