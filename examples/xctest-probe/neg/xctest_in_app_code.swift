import XCTest

// Must not compile when XCTest is not on the module search path (app code never gets the platform developer folder).
final class Bad: XCTestCase {}
