// 10.INIX-715: runs srgb715.metal (built on the Mac into srgb715.metallib) on a 16x16 texture of each sRGB format and prints the bytes and
// the values read, so the Linux run of the same binary and metallib (dxrun, softmtl, mtlhost) can be compared byte for byte.
//   srgb715 METALLIB
// Output: "S715 <format> write <16*16*4 bytes as hex>", "S715 <format> read <256 float4 as hex words>", "S715 <format> rw <bytes>", "S715 END".
import Foundation
import Metal

setvbuf(stdout, nil, _IOLBF, 0)
guard let dev = MTLCreateSystemDefaultDevice(), let q = dev.makeCommandQueue() else { print("S715 ERROR no device"); exit(0) }
let lib: MTLLibrary
do { lib = try dev.makeLibrary(URL: URL(fileURLWithPath: CommandLine.arguments[1])) } catch { print("S715 ERROR library \(error)"); exit(0) }
let pw = try! dev.makeComputePipelineState(function: lib.makeFunction(name: "srgb_write")!)
let prw = try! dev.makeComputePipelineState(function: lib.makeFunction(name: "srgb_rw")!)
func hex(_ b: [UInt8]) -> String { b.map { String(format: "%02x", $0) }.joined() }
for fmt in [MTLPixelFormat.bgra8Unorm_srgb, .rgba8Unorm_srgb, .bgra8Unorm] {
    let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: fmt, width: 16, height: 16, mipmapped: false)
    td.usage = [.shaderRead, .shaderWrite]; td.storageMode = .shared
    guard let t = dev.makeTexture(descriptor: td) else { print("S715 \(fmt.rawValue) ERROR makeTexture"); continue }
    let out = dev.makeBuffer(length: 256 * 16, options: .storageModeShared)!
    func run(_ p: MTLComputePipelineState, _ buf: Bool) {
        let cb = q.makeCommandBuffer()!, e = cb.makeComputeCommandEncoder()!
        e.setComputePipelineState(p); e.setTexture(t, index: 0); if buf { e.setBuffer(out, offset: 0, index: 0) }
        e.dispatchThreadgroups(MTLSize(width: 2, height: 2, depth: 1), threadsPerThreadgroup: MTLSize(width: 8, height: 8, depth: 1))
        e.endEncoding(); cb.commit(); cb.waitUntilCompleted()
    }
    func bytes() -> [UInt8] {
        var b = [UInt8](repeating: 0, count: 16 * 16 * 4)
        b.withUnsafeMutableBytes { t.getBytes($0.baseAddress!, bytesPerRow: 64, from: MTLRegionMake2D(0, 0, 16, 16), mipmapLevel: 0) }
        return b
    }
    run(pw, false); print("S715 \(fmt.rawValue) write " + hex(bytes()))
    run(prw, true)
    let f = out.contents().bindMemory(to: UInt32.self, capacity: 1024)
    print("S715 \(fmt.rawValue) read " + (0..<1024).map { String(format: "%08x", f[$0]) }.joined())
    print("S715 \(fmt.rawValue) rw " + hex(bytes()))
}
print("S715 END")
