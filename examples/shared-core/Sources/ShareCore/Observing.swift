import Observation

/// Observable macro model (capability: observation).
@Observable
public final class Counter {
    public var count = 0
    public init() {}
    public func increment() { count += 1 }
}
