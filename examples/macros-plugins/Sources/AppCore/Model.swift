import MacrosLib
import Observation

@Observable
public final class CounterModel {
    public var count = 0
    public init() {}
    public func bump() { count += 1 }
}

public let stringified = #stringify(1 + 2)
public func hostTag() -> String { generatedByHost }
