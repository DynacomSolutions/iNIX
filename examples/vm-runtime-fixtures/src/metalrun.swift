import Foundation
import Metal

// 4.INIX-414: dispatch one float kernel from a metallib and read the result back.
// Usage: metalrun <file.metallib> <kernel> <op>   op: add | sub | scale. add and sub take buffers a, b, out (0, 1, 2); scale takes a, out (0, 1) and a constant k (2).
// Prints one line `RESULT <kernel> <op> n=1024 mismatches=<n> fnv=<hash of the output bits> first=<4 values>`; exit 0 only if the output equals the CPU result bit for bit.
guard CommandLine.arguments.count == 4, let dev = MTLCreateSystemDefaultDevice() else { print("usage or no Metal device"); exit(3) }
let path = CommandLine.arguments[1], name = CommandLine.arguments[2], op = CommandLine.arguments[3]
let n = 1024
let a = (0..<n).map { Float($0) * 0.5 + 1 }, b = (0..<n).map { Float($0 % 7) + 1 }, k: Float = 3
do {
    let lib = try dev.makeLibrary(URL: URL(fileURLWithPath: path))
    guard let fn = lib.makeFunction(name: name) else { print("RESULT \(name) no such function"); exit(4) }
    let pso = try dev.makeComputePipelineState(function: fn)
    func buf(_ v: [Float]) -> MTLBuffer { dev.makeBuffer(bytes: v, length: v.count * 4, options: .storageModeShared)! }
    let out = dev.makeBuffer(length: n * 4, options: .storageModeShared)!
    memset(out.contents(), 0xFF, n * 4)  // a kernel that writes nothing leaves NaN bits, not zeros
    let q = dev.makeCommandQueue()!, cb = q.makeCommandBuffer()!, enc = cb.makeComputeCommandEncoder()!
    enc.setComputePipelineState(pso)
    var kk = k
    switch op {
    case "scale": enc.setBuffer(buf(a), offset: 0, index: 0); enc.setBuffer(out, offset: 0, index: 1); enc.setBytes(&kk, length: 4, index: 2)
    default: enc.setBuffer(buf(a), offset: 0, index: 0); enc.setBuffer(buf(b), offset: 0, index: 1); enc.setBuffer(out, offset: 0, index: 2)
    }
    enc.dispatchThreads(MTLSize(width: n, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: min(n, pso.maxTotalThreadsPerThreadgroup), height: 1, depth: 1))
    enc.endEncoding(); cb.commit(); cb.waitUntilCompleted()
    if cb.status != .completed { print("RESULT \(name) command buffer status=\(cb.status.rawValue) error=\(String(describing: cb.error))"); exit(5) }
    let got = Array(UnsafeBufferPointer(start: out.contents().bindMemory(to: Float.self, capacity: n), count: n))
    let want: [Float] = (0..<n).map { op == "add" ? a[$0] + b[$0] : op == "sub" ? a[$0] - b[$0] : a[$0] * k }
    let bad = (0..<n).filter { got[$0].bitPattern != want[$0].bitPattern }.count
    var h: UInt64 = 0xcbf29ce484222325
    for v in got { for s in stride(from: 0, to: 32, by: 8) { h = (h ^ UInt64((v.bitPattern >> UInt32(s)) & 0xFF)) &* 0x100000001b3 } }
    print("RESULT \(name) \(op) n=\(n) mismatches=\(bad) fnv=\(String(h, radix: 16)) first=\(got.prefix(4).map { String($0) }.joined(separator: ","))")
    exit(bad == 0 ? 0 : 1)
} catch { print("RESULT \(name) error \(error)"); exit(2) }
