import BinKit

public func sliceName() -> String { String(cString: binkit_slice()) }
