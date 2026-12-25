public func at(_ p: UnsafeMutablePointer<UInt8>, _ i: Int) -> UInt8 { (p + i).pointee }
public func adv(_ p: UnsafeMutablePointer<UInt8>, _ i: Int) -> UnsafeMutablePointer<UInt8> { p + i }
@inline(never) public func both(_ f: () -> Void) { f(); f() }
