// 2.INIX-412: inputs where compile-time Set/Dictionary use, a result builder, #if folding and many declarations could expose hash order in an object, module, header or interface.
import Foundation

@resultBuilder public enum Collect {
    public static func buildBlock(_ parts: [String: Int]...) -> [String: Int] { parts.reduce(into: [:]) { $0.merge($1) { a, _ in a } } }
    public static func buildExpression(_ s: Set<String>) -> [String: Int] { Dictionary(uniqueKeysWithValues: s.map { ($0, $0.count) }) }
    public static func buildExpression(_ d: [String: Int]) -> [String: Int] { d }
    public static func buildEither(first: [String: Int]) -> [String: Int] { first }
    public static func buildEither(second: [String: Int]) -> [String: Int] { second }
    public static func buildOptional(_ c: [String: Int]?) -> [String: Int] { c ?? [:] }
}

#if os(macOS) && swift(>=6.0) && canImport(Foundation) && !targetEnvironment(simulator)
public let folded = "macos"
#else
public let folded = "other"
#endif

@Collect public var built: [String: Int] {
    Set(["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel"])
    ["india": 9, "juliet": 10, "kilo": 11]
    if folded == "macos" { Set(["lima", "mike"]) } else { Set(["november"]) }
}

public let staticSet: Set<Int> = [1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144, 233]
public let staticDict: [String: [Int]] = ["one": [1], "two": [2, 2], "three": [3, 3, 3], "four": [4], "five": [5], "six": [6]]
public func ordered() -> String { (staticSet.map(String.init) + staticDict.keys + built.keys).joined(separator: ",") }   // runtime order, not stored in the object

public protocol Shape { var name: String { get } }
public struct Circle: Shape, Hashable, Codable, Sendable { public var name = "circle"; public var r = 1.0 }
public struct Square: Shape, Hashable, Codable, Sendable { public var name = "square"; public var s = 2.0 }
public enum Kind: String, CaseIterable, Codable, Sendable { case a, b, c, d, e, f, g, h, i, j, k, l, m }
public func shapes<T: Shape & Hashable>(_ x: [T]) -> [String] { Set(x).map(\.name).sorted() }
@objc public class Bridge: NSObject {
    @objc public var items: [String: NSNumber] = ["x": 1, "y": 2, "z": 3]
    @objc public func names() -> [String] { Array(items.keys) }
    @objc public static let shared = Bridge()
}
