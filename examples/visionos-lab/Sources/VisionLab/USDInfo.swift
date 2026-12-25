import USDKit

/// USDKit (new in 27.0) is only exercised as a symbol-level probe; no layer is read or written.
/// The lab also builds with a 26.0 deployment target (10.INIX-259), where the framework is weak linked and absent at run time.
func usdRootDepth() -> Int {
    guard #available(visionOS 27.0, *) else { return 0 }
    return USDLayer.Path.absoluteRoot.depth
}
