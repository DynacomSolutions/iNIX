import Foundation
import Metal
// 4.INIX-542: the weight of a bilinear sample on the GPU the runner exposes (hardware linear filtering).
guard let dev = MTLCreateSystemDefaultDevice() else { print("no metal device"); exit(2) }
print("device", dev.name, "lowPower", dev.isLowPower, "unified", dev.hasUnifiedMemory)
let src = """
#include <metal_stdlib>
using namespace metal;
kernel void kpix(texture2d<float, access::sample> t [[texture(0)]], device float4 *out [[buffer(0)]], constant float2 *xs [[buffer(1)]], uint i [[thread_position_in_grid]]) {
  constexpr sampler s(filter::linear, coord::pixel, address::clamp_to_edge);
  out[i] = t.sample(s, xs[i]);
}
kernel void knear(texture2d<float, access::sample> t [[texture(0)]], device float4 *out [[buffer(0)]], constant float2 *xs [[buffer(1)]], uint i [[thread_position_in_grid]]) {
  constexpr sampler s(filter::nearest, coord::pixel, address::clamp_to_edge);
  out[i] = t.sample(s, xs[i]);
}
"""
let lib = try dev.makeLibrary(source: src, options: nil)
let q = dev.makeCommandQueue()!
func run(_ name: String, _ tex: MTLTexture, _ pts: [SIMD2<Float>]) -> [SIMD4<Float>] {
    let pso = try! dev.makeComputePipelineState(function: lib.makeFunction(name: name)!)
    let n = pts.count
    let ob = dev.makeBuffer(length: n * 16, options: .storageModeShared)!
    let xb = dev.makeBuffer(bytes: pts, length: n * 8, options: .storageModeShared)!
    let cb = q.makeCommandBuffer()!; let e = cb.makeComputeCommandEncoder()!
    e.setComputePipelineState(pso); e.setTexture(tex, index: 0); e.setBuffer(ob, offset: 0, index: 0); e.setBuffer(xb, offset: 0, index: 1)
    e.dispatchThreads(MTLSize(width: n, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: min(n, 64), height: 1, depth: 1)); e.endEncoding(); cb.commit(); cb.waitUntilCompleted()
    let p = ob.contents().bindMemory(to: SIMD4<Float>.self, capacity: n); return (0..<n).map { p[$0] }
}
func tex(_ fmt: MTLPixelFormat, _ w: Int, _ h: Int, _ bytes: [UInt8], _ bpp: Int) -> MTLTexture {
    let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: fmt, width: w, height: h, mipmapped: false); d.usage = .shaderRead
    let t = dev.makeTexture(descriptor: d)!; t.replace(region: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0, withBytes: bytes, bytesPerRow: w * bpp); return t
}
// a 2x1 texture (0, 1): the sample at x = 0.5 + k / 8192 is the weight of the second texel
let N = 8192
let pts: [SIMD2<Float>] = (0..<N).map { SIMD2<Float>(0.5 + Float($0) / 8192.0, 0.5) }
func dump(_ label: String, _ v: [SIMD4<Float>]) {
    var last: Float = -1; var runs: [(Int, Float)] = []
    for (i, x) in v.enumerated() { if x.x != last { runs.append((i, x.x)); last = x.x } }
    print("WEIGHTS \(label) samples \(v.count) distinct \(runs.count)")
    print("RUNS \(label) " + runs.map { "\($0.0):\($0.1)" }.joined(separator: " "))
}
dump("r8unorm", run("kpix", tex(.r8Unorm, 2, 1, [0, 255], 1), pts))
dump("rgba8unorm", run("kpix", tex(.rgba8Unorm, 2, 1, [0, 0, 0, 255, 255, 255, 255, 255], 4), pts))
let h0: [UInt16] = [0, 0, 0, 0, 0x3C00, 0x3C00, 0x3C00, 0x3C00]
dump("rgba16float", run("kpix", tex(.rgba16Float, 2, 1, h0.flatMap { [UInt8($0 & 255), UInt8($0 >> 8)] }, 8), pts))
let pts2: [SIMD2<Float>] = (0..<N).map { SIMD2<Float>(2.5 + Float($0) / 8192.0, 0.5) }
dump("r8unorm-at-2", run("kpix", tex(.r8Unorm, 4, 1, [0, 0, 0, 255], 1), pts2))
var pts3: [SIMD2<Float>] = []; for b in 0..<64 { for a in 0..<64 { pts3.append(SIMD2<Float>(0.5 + Float(a) / 64.0 + 1.0 / 256.0, 0.5 + Float(b) / 64.0 + 1.0 / 512.0)) } }
let v3 = run("kpix", tex(.r8Unorm, 2, 2, [0, 255, 255, 0], 1), pts3)
print("GRID2D " + v3.map { String($0.x) }.joined(separator: " "))
print("NEAREST " + run("knear", tex(.r8Unorm, 2, 1, [0, 255], 1), [SIMD2<Float>(0.49, 0.5), SIMD2<Float>(1.49, 0.5)]).map { String($0.x) }.joined(separator: " "))
