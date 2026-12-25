import System

// Negative test: unguarded use of a 27 API with a deployment target below 27. Must fail with "only available in".
public func inixBadUnguarded() -> Int64 {
    let st = try? System::Stat(FilePath("/"))
    return st?.size ?? 0
}
