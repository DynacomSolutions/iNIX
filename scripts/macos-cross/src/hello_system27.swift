import Foundation
import System

// System.Stat is new in the macOS 27 SDK (INIX-003 row system-stat); the SDK 26 swiftinterface has no such type.
@available(macOS 27.0, *)
func rootSize() throws -> Int64 {
    let st = try Stat(FilePath("/"))
    return st.size
}

if #available(macOS 27.0, *) {
    print("stat size \(try rootSize())")
}
