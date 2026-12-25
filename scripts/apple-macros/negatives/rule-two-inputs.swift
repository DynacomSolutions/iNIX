// EXPECT: '#Rule' currently supports exactly one parameter or event
import SwiftUI
import TipKit
struct T: Tip {
    @Parameter static var a: Bool = false
    @Parameter static var b: Bool = false
    var title: Text { Text("t") }
    var rules: [Rule] { #Rule(Self.$a, Self.$b) { $0 && $1 } }
}
