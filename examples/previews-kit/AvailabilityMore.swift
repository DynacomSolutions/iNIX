// 3.INIX-572: more `@available` shapes before `#Preview` (see Availability.swift): a version at the floor next to one above it, a patch
// version, the `introduced:` form, one platform in two attributes, macCatalyst and an application-extension platform.
import SwiftUI

@available(iOS 17, macOS 15, *)
#Preview("At the floor and above") {
    Text("a")
}

@available(iOS 16, macOS 15, *)
#Preview("Below the floor and above") {
    Text("b")
}

@available(iOS 18.2.1, *)
#Preview("Patch version") {
    Text("c")
}

@available(iOS, introduced: 18.0)
#Preview("Introduced") {
    Text("d")
}

@available(iOS 18, *)
@available(iOS 19, *)
#Preview("One platform twice") {
    Text("e")
}

@available(macCatalyst 18, *)
#Preview("Mac Catalyst") {
    Text("f")
}

@available(iOSApplicationExtension 18, *)
#Preview("Application extension") {
    Text("g")
}

@available(iOS 18, macOS 15, *)
#Preview("Above the floor, one line") { Text("h") }
