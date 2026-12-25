// 3.INIX-190 fixture: embedded Swift framework. With -DASYNC `await Task` links libswift_Concurrency.dylib.
#if ASYNC
public func fwAnswer() -> Int { 42 }
public func fwAsync() async -> Int { await Task { 42 }.value }
#else
public func fwAnswer() -> Int { 42 }
#endif
