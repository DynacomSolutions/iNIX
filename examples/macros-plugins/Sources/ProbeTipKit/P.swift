import SwiftUI
import TipKit

struct ProbeTip: Tip {
    @Parameter static var ready: Bool = false
    var title: Text { Text("tip") }
    var rules: [Rule] { #Rule(Self.$ready) { $0 == true } }
}
