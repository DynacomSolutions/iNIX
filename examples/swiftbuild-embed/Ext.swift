import Foundation

// 3.INIX-190 fixture: app extension. With -DASYNC it uses Swift concurrency too, so the library is reachable from two scanned folders.
@objc(ExtPrincipal) public final class ExtPrincipal: NSObject {
    @objc public func answer() -> Int { 7 }
#if ASYNC
    public func answerAsync() async -> Int { await Task { 7 }.value }
#endif
}
