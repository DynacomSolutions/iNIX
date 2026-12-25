import Foundation

public struct Registry<Key: Hashable & Sendable, Value: Sendable>: Sendable {
    var table: [Key: Value] = [:]
    public mutating func add(_ k: Key, _ v: Value) { table[k] = v }
    public func each(_ f: (Key, Value) -> Void) { for (k, v) in table { f(k, v) } }
}
public func use() -> Int {
    var r = Registry<Kind, Int>()
    for (i, k) in Kind.allCases.enumerated() { r.add(k, i) }
    var n = 0; r.each { _, v in n += v }
    return n + Set([Circle(), Circle(r: 2)]).count + ordered().count
}
@_cdecl("inix_probe_main") public func probeMain() -> Int32 { Int32(use()) }
