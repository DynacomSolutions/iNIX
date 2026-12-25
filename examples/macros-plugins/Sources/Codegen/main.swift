import Foundation

// usage: Codegen <output.swift>; writes a Swift file recording the host it ran on.
let out = CommandLine.arguments[1]
#if os(Linux)
let host = "linux"
#else
let host = "other"
#endif
try "public let generatedByHost = \"\(host)\"\n".write(toFile: out, atomically: true, encoding: .utf8)
