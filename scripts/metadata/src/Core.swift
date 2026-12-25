import Foundation
import System

// Swift public API compiled with -enable-library-evolution; its .swiftinterface is the ABI-stable module description.
@objc(CoreBox) public final class CoreBox: NSObject {
    @objc public let label: String
    @objc public init(label: String) { self.label = label }
    @objc public func describe() -> String { "CoreBox(\(label))" }
}

@frozen public struct CorePoint { public var x: Int; public var y: Int; public init(x: Int, y: Int) { self.x = x; self.y = y } }

// System.Stat is new in the SDK 27 (INIX-003 row system-stat); the SDK 26 interfaces have no such type.
@available(macOS 27.0, iOS 27.0, tvOS 27.0, watchOS 27.0, visionOS 27.0, *)
public func rootSize() throws -> Int64 { try Stat(FilePath("/")).size }

// Real Foundation use, so the framework keeps its LC_LOAD_DYLIB for Foundation at every deployment target.
public func hostName() -> String { ProcessInfo.processInfo.hostName }

@_cdecl("core_answer")
public func coreAnswer() -> Int32 { 42 }
