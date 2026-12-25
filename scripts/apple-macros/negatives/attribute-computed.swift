// EXPECT: '@Attribute' can only be applied to a stored 'var' property
import SwiftData
@Model final class M {
    @Attribute(.unique) var a: Int { 1 }
    init() {}
}
