// EXPECT: '@Parameter' can only be applied to a static property
import SwiftUI
import TipKit
struct T: Tip {
    @Parameter var ready: Bool = false
    var title: Text { Text("t") }
}
