// EXPECT: '@Query' currently supports properties of type [Model]
import SwiftData
import SwiftUI
@Model final class M { var a: Int = 0; init() {} }
struct V: View {
    @Query var one: M
    var body: some View { Text("x") }
}
