// INIX-210: a library-evolution (resilient) Swift library; check.py links it as an arm64e dylib.
public struct InixEvo {
    public var count: Int
    public init(count: Int) { self.count = count }
    public func greeting() -> String { "hello from a resilient dylib, count \(count)" }
}
