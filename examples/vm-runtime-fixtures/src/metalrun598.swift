import Foundation
import Metal

// 4.INIX-598: run every kernel and draw of the corpus libraries with fixed inputs and print each output buffer and render target in full, so a Mac (Apple's Metal) and
// Linux (the iNIX Metal shim over Vulkan, scripts/metal-linux) can be compared byte for byte. The same source builds on both.
// Usage: metalrun598 <dir with <source>-macosx.metallib files> [<dir with the wide kernels, <name>-macosx.metallib>]     INIX_598_MESH=1 also runs the mesh and object draws (the macOS VM's paravirtual GPU crashes on them).
// Lines: `DEVICE ...`, `CASE <name> bytes=<n> fnv=<64-bit FNV-1a of the bytes>`, `HEX <name> <the bytes in hex>`, `ERROR <name> ...`, last `SUMMARY <cases> cases <errors> errors`.
setlinebuf(stdout)
guard CommandLine.arguments.count >= 2, let dev = MTLCreateSystemDefaultDevice() else { print("usage: metalrun598 DIR [WIDEDIR] (or no Metal device)"); exit(3) }
let dir = CommandLine.arguments[1]
print("DEVICE name=\(dev.name) argumentBuffers=\(dev.argumentBuffersSupport.rawValue)")
let queue = dev.makeCommandQueue()!
var errors = 0, cases = 0, skipped = 0

func fnv(_ p: UnsafeRawPointer, _ n: Int) -> UInt64 {
    var h: UInt64 = 0xcbf29ce484222325
    for i in 0..<n { h = (h ^ UInt64(p.load(fromByteOffset: i, as: UInt8.self))) &* 0x100000001b3 }
    return h
}
func emit(_ name: String, _ p: UnsafeRawPointer, _ n: Int) {
    cases += 1
    print("CASE \(name) bytes=\(n) fnv=\(String(fnv(p, n), radix: 16))")
    var s = ""; s.reserveCapacity(2 * n)
    let digits = Array("0123456789abcdef")
    for i in 0..<n { let b = p.load(fromByteOffset: i, as: UInt8.self); s.append(digits[Int(b >> 4)]); s.append(digits[Int(b & 15)]) }
    print("HEX \(name) \(s)")
}
func fail(_ name: String, _ why: String) { errors += 1; print("ERROR \(name) \(why)") }
func skip(_ name: String, _ why: String) { skipped += 1; print("SKIP \(name) \(why)") }

// Inputs. "A" is the set of 4.INIX-533 (exact in float); "R" is pseudo-random floats with full mantissas, made from integer bit patterns so both sides get the same bits.
var seed: UInt32 = 0x9E3779B9
func rnd() -> UInt32 { seed ^= seed << 13; seed ^= seed >> 17; seed ^= seed << 5; return seed }
func rf() -> Float { let r = rnd(); return Float(bitPattern: ((125 + (r & 3)) << 23) | (r >> 9) | ((r & 4) << 29)) }  // +-[0.25, 4)
let n = 1024
let aA = (0..<n).map { Float($0) * 0.5 + 1 }, bA = (0..<n).map { Float($0 % 7) + 1 }
let aR = (0..<n).map { _ in rf() }, bR = (0..<n).map { _ in rf() }
let kR = rf(), vR = rf(), gainR = rf()

func lib(_ source: String) -> MTLLibrary? {
    let path = "\(dir)/\(source)-macosx.metallib"
    do { return try dev.makeLibrary(URL: URL(fileURLWithPath: path)) } catch { fail(source, "makeLibrary \(error)"); return nil }
}
func fbuf(_ v: [Float]) -> MTLBuffer { dev.makeBuffer(bytes: v, length: v.count * 4, options: .storageModeShared)! }
func outbuf(_ count: Int) -> MTLBuffer { let b = dev.makeBuffer(length: count * 4, options: .storageModeShared)!; memset(b.contents(), 0xFF, count * 4); return b }
func run(_ name: String, _ body: (MTLCommandBuffer) -> Void) -> Bool {
    let cb = queue.makeCommandBuffer()!
    body(cb); cb.commit(); cb.waitUntilCompleted()
    if cb.status != .completed { fail(name, "command buffer status=\(cb.status.rawValue) \(String(describing: cb.error))"); return false }
    return true
}
func kernel(_ l: MTLLibrary, _ fn: String, _ name: String, groups: Int, width: Int, _ bind: (MTLComputeCommandEncoder) -> Void, out: MTLBuffer, count: Int, constants: MTLFunctionConstantValues? = nil) {
    do {
        let f = constants == nil ? l.makeFunction(name: fn)! : try l.makeFunction(name: fn, constantValues: constants!)
        let pso = try dev.makeComputePipelineState(function: f)
        if run(name, { cb in
            let e = cb.makeComputeCommandEncoder()!
            e.setComputePipelineState(pso); bind(e)
            e.dispatchThreadgroups(MTLSize(width: groups, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: width, height: 1, depth: 1)); e.endEncoding()
        }) { emit(name, out.contents(), count * 4) }
    } catch { fail(name, "\(error)") }
}

// Compute: every kernel of the corpus libraries.
for src in ["compute", "probe", "shader"] {
    guard let l = lib(src) else { continue }
    for (tag, a, b) in [("A", aA, bA), ("R", aR, bR)] {
        let o = outbuf(n)
        kernel(l, "add_arrays", "\(src).add_arrays.\(tag)", groups: 4, width: 256, { e in e.setBuffer(fbuf(a), offset: 0, index: 0); e.setBuffer(fbuf(b), offset: 0, index: 1); e.setBuffer(o, offset: 0, index: 2) }, out: o, count: n)
    }
}
if let l = lib("compute") {
    for (tag, inp) in [("A", (0..<n).map { Float($0 % 5) }), ("R", aR)] {
        let o = outbuf(4)
        kernel(l, "reduce_sum", "compute.reduce_sum.\(tag)", groups: 4, width: 256, { e in e.setBuffer(fbuf(inp), offset: 0, index: 0); e.setBuffer(o, offset: 0, index: 1); e.setThreadgroupMemoryLength(256 * 4, index: 0) }, out: o, count: 4)
    }
}
if let l = lib("fconst") {
    for (tag, bias, gain, inp) in [("A", true, Float(2.5), (0..<n).map { Float($0 % 9) }), ("R", false, gainR, aR), ("RB", true, gainR, bR)] {
        let cv = MTLFunctionConstantValues(); var useBias = bias, g = gain
        cv.setConstantValue(&useBias, type: .bool, index: 0); cv.setConstantValue(&g, type: .float, index: 1)
        let io = fbuf(inp)
        kernel(l, "scaled", "fconst.scaled.\(tag)", groups: 4, width: 256, { e in e.setBuffer(io, offset: 0, index: 0) }, out: io, count: n, constants: cv)
    }
}
for src in ["lab", "labios"] {
    guard let l = lib(src) else { continue }
    for (tag, v) in [("A", Float(7.25)), ("R", vR)] {
        let o = outbuf(n); var vv = v
        kernel(l, "lab_fill", "\(src).lab_fill.\(tag)", groups: 4, width: 256, { e in e.setBuffer(o, offset: 0, index: 0); e.setBytes(&vv, length: 4, index: 1) }, out: o, count: n)
    }
}
if let l = lib("pipeline") {
    for (tag, a, b, k) in [("A", aA, bA, Float(3)), ("R", aR, bR, kR)] {
        let o = outbuf(n); var kk = k
        kernel(l, "scale_add", "pipeline.scale_add.\(tag)", groups: 4, width: 256, { e in e.setBuffer(fbuf(a), offset: 0, index: 0); e.setBuffer(fbuf(b), offset: 0, index: 1); e.setBuffer(o, offset: 0, index: 2); e.setBytes(&kk, length: 4, index: 3) }, out: o, count: n)
    }
}
if let l = lib("argbuf"), let fn = l.makeFunction(name: "use_args") {
    // corpus/argbuf.metal: Args { device float *data [[id(0)]]; constant float &scale [[id(1)]]; texture2d<float, access::read> tex [[id(2)]]; }; 8 threads read texels (i, 0)
    for (tag, texels, scale) in [("A", (0..<8).map { Float($0) + 1 }, Float(4)), ("R", Array(aR[0..<8]), kR)] {
        let name = "argbuf.use_args.\(tag)"
        do {
            let pso = try dev.makeComputePipelineState(function: fn)
            let enc0 = fn.makeArgumentEncoder(bufferIndex: 0)
            let ab = dev.makeBuffer(length: enc0.encodedLength, options: .storageModeShared)!
            let data = outbuf(8), sc = fbuf([scale])
            let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .r32Float, width: 8, height: 1, mipmapped: false); td.usage = .shaderRead
            let tex = dev.makeTexture(descriptor: td)!
            var tx = texels
            tex.replace(region: MTLRegionMake2D(0, 0, 8, 1), mipmapLevel: 0, withBytes: &tx, bytesPerRow: 32)
            enc0.setArgumentBuffer(ab, offset: 0); enc0.setBuffer(data, offset: 0, index: 0); enc0.setBuffer(sc, offset: 0, index: 1); enc0.setTexture(tex, index: 2)
            if run(name, { cb in
                let e = cb.makeComputeCommandEncoder()!
                e.setComputePipelineState(pso); e.setBuffer(ab, offset: 0, index: 0)
                e.useResource(data, usage: .write); e.useResource(sc, usage: .read); e.useResource(tex, usage: .read)
                e.dispatchThreadgroups(MTLSize(width: 1, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: 8, height: 1, depth: 1)); e.endEncoding()
            }) { emit(name, data.contents(), 32) }
        } catch { fail(name, "\(error)") }
    }
}

// Render: 32x32 bgra8Unorm targets, read back whole.
let W = 32
func texture(_ w: Int, _ h: Int, _ bgra: [UInt8]) -> MTLTexture {
    let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: w, height: h, mipmapped: false); d.usage = .shaderRead
    let t = dev.makeTexture(descriptor: d)!
    var px = bgra; t.replace(region: MTLRegionMake2D(0, 0, w, h), mipmapLevel: 0, withBytes: &px, bytesPerRow: w * 4)
    return t
}
let nearest: MTLSamplerState = { let d = MTLSamplerDescriptor(); d.minFilter = .nearest; d.magFilter = .nearest; return dev.makeSamplerState(descriptor: d)! }()
let tex1 = texture(1, 1, [10, 20, 200, 255])
let tex4 = texture(4, 4, (0..<64).map { i in i % 4 == 3 ? 255 : UInt8(truncatingIfNeeded: rnd() >> 24) })
let white = texture(1, 1, [255, 255, 255, 255])
func draw(_ name: String, _ pso: MTLRenderPipelineState, clear: MTLClearColor, _ body: (MTLRenderCommandEncoder) -> Void) {
    let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: W, height: W, mipmapped: false); td.usage = [.renderTarget, .shaderRead]; td.storageMode = .shared
    let target = dev.makeTexture(descriptor: td)!
    let pass = MTLRenderPassDescriptor(); pass.colorAttachments[0].texture = target; pass.colorAttachments[0].loadAction = .clear; pass.colorAttachments[0].storeAction = .store
    pass.colorAttachments[0].clearColor = clear
    if run(name, { cb in let e = cb.makeRenderCommandEncoder(descriptor: pass)!; e.setRenderPipelineState(pso); body(e); e.endEncoding() }) {
        var px = [UInt8](repeating: 0, count: W * W * 4)
        target.getBytes(&px, bytesPerRow: W * 4, from: MTLRegionMake2D(0, 0, W, W), mipmapLevel: 0)
        px.withUnsafeBytes { emit(name, $0.baseAddress!, W * W * 4) }
    }
}
func pipeline(_ name: String, _ v: MTLFunction?, _ f: MTLFunction?) -> MTLRenderPipelineState? {
    guard let v = v, let f = f else { fail(name, "missing function"); return nil }
    let d = MTLRenderPipelineDescriptor(); d.vertexFunction = v; d.fragmentFunction = f; d.colorAttachments[0].pixelFormat = .bgra8Unorm
    do { return try dev.makeRenderPipelineState(descriptor: d) } catch { fail(name, "\(error)"); return nil }
}
let green = MTLClearColor(red: 0, green: 1, blue: 0, alpha: 1), black = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
if let l = lib("pipeline"), let pso = pipeline("pipeline.tri", l.makeFunction(name: "tri_vertex"), l.makeFunction(name: "tri_fragment")) {
    for (tag, t) in [("tex1", tex1), ("tex4", tex4)] {
        draw("pipeline.tri_vertex+tri_fragment.\(tag)", pso, clear: green) { e in e.setFragmentTexture(t, index: 0); e.setFragmentSamplerState(nearest, index: 0); e.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3) }
    }
}
// render.metal vtx reads float4 {x, y, u, v} per vertex
let flat: [Float] = [-1, -1, 0.5, 0.5, 3, -1, 0.5, 0.5, -1, 3, 0.5, 0.5]
let gradient: [Float] = [-1, -1, 0, 1, 3, -1, 2, 1, -1, 3, 0, -1]
let meshTri: [Float] = [-1, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0]   // the triangle corpus/mesh.metal and object.metal write: (-1,0) (0,1) (1,0)
if let l = lib("render"), let pso = pipeline("render.vtx+frag", l.makeFunction(name: "vtx"), l.makeFunction(name: "frag")) {
    for (tag, verts, t, clear) in [("flat", flat, tex1, green), ("gradient", gradient, tex4, green), ("meshtri", meshTri, white, black)] {
        draw("render.vtx+frag.\(tag)", pso, clear: clear) { e in
            e.setVertexBytes(verts, length: verts.count * 4, index: 0); e.setFragmentTexture(t, index: 0); e.setFragmentSamplerState(nearest, index: 0)
            e.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
        }
    }
}
if let lv = lib("lab"), let lp = lib("probe"), let pso = pipeline("lab_vertex+fill_colour", lv.makeFunction(name: "lab_vertex"), lp.makeFunction(name: "fill_colour")) {
    for (tag, c) in [("A", [Float(0.2), 0.4, 0.6, 1.0]), ("R", [abs(aR[0]) / 4, abs(aR[1]) / 4, abs(aR[2]) / 4, 1])] {
        draw("lab.lab_vertex+probe.fill_colour.\(tag)", pso, clear: green) { e in e.setFragmentBytes(c, length: 16, index: 0); e.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3) }
    }
}

// Mesh and object shaders: compare with render.vtx+frag.meshtri (the same triangle through a vertex pipeline).
if ProcessInfo.processInfo.environment["INIX_598_MESH"] == "1" {
    for (src, obj, mesh, frag) in [("mesh", nil, "tri_mesh", "mesh_frag"), ("object", "tri_object", "tri_mesh_obj", "obj_frag")] as [(String, String?, String, String)] {
        guard let l = lib(src) else { continue }
        let name = "\(src).\(obj.map { $0 + "+" } ?? "")\(mesh)+\(frag)"
        let d = MTLMeshRenderPipelineDescriptor()
        if let o = obj { d.objectFunction = l.makeFunction(name: o) }
        d.meshFunction = l.makeFunction(name: mesh); d.fragmentFunction = l.makeFunction(name: frag); d.colorAttachments[0].pixelFormat = .bgra8Unorm
        do {
            let (pso, _) = try dev.makeRenderPipelineState(descriptor: d, options: [])
            draw(name, pso, clear: black) { e in
                e.drawMeshThreadgroups(MTLSize(width: 1, height: 1, depth: 1), threadsPerObjectThreadgroup: MTLSize(width: 1, height: 1, depth: 1), threadsPerMeshThreadgroup: MTLSize(width: 3, height: 1, depth: 1))
            }
        } catch { fail(name, "\(error)") }
    }
}
// The wide kernels of 4.INIX-127 (examples/appletools-wide-fixtures/metal): random bytes in, whole output buffer out.
if CommandLine.arguments.count > 2 {
    let wide = CommandLine.arguments[2]
    let names = ["add_chars", "add_const", "add_float4s", "add_halves", "add_ints", "add_shorts", "add_uchars", "add_uints", "add_ushorts", "div_arrays", "div_halves", "div_ints", "div_uints", "mul_arrays",
                 "mul_halves", "mul_ints", "mul_shorts", "mul_swapped", "mul_uints", "scale_floats", "scale_ints", "sub_arrays", "sub_ints", "sub_shorts", "sub_swapped", "sub_uints"]
    func bytes(_ count: Int, _ size: Int, _ name: String, divisor: Bool) -> [UInt8] {
        var out = [UInt8](); out.reserveCapacity(count * size)
        let floaty = name.contains("arrays") || name.contains("floats") || name.contains("swapped") || name.contains("const") || name.contains("float4")
        for _ in 0..<((count * size + 3) / max(size, 4)) {
            if size >= 4 {
                for _ in 0..<(size / 4) {
                    var w: UInt32
                    if floaty { w = rf().bitPattern }
                    else if divisor { w = (rnd() & 0x7FFF) | 1 }
                    else { w = rnd() }
                    withUnsafeBytes(of: &w) { out.append(contentsOf: $0) }
                }
            } else {
                var w = rnd()
                if name.contains("halves") { let lo = UInt16(0x3C00 | (w & 0x3FF)) | UInt16((w >> 16) & 0x8000); w = UInt32(lo) | (UInt32(0x3C00 | ((w >> 10) & 0x3FF)) << 16) }
                withUnsafeBytes(of: &w) { out.append(contentsOf: $0) }
            }
        }
        return out
    }
    for name in names {
        let path = "\(wide)/\(name)-macosx.metallib"
        let size = name.hasSuffix("chars") ? 1 : (name.hasSuffix("shorts") || name.hasSuffix("halves")) ? 2 : name.hasSuffix("float4s") ? 16 : 4
        let count = n / (size == 16 ? 4 : 1), total = count * size
        let two = name.hasPrefix("scale") || name == "add_const"
        // Advance rnd() unconditionally so input vectors stay bit-identical to the Mac capture even when a precompiled metallib is absent.
        let a = bytes(count, size, name, divisor: false), b = bytes(count, size, name, divisor: name.hasPrefix("div"))
        if !FileManager.default.fileExists(atPath: path) {
            skip("wide.\(name)", "precompiled metallib absent")
            continue
        }
        do {
            let l = try dev.makeLibrary(URL: URL(fileURLWithPath: path))
            let oc = dev.makeBuffer(length: total, options: .storageModeShared)!; memset(oc.contents(), 0xFF, total)
            let ab = dev.makeBuffer(bytes: a, length: total, options: .storageModeShared)!, bb = dev.makeBuffer(bytes: b, length: total, options: .storageModeShared)!
            var k: UInt32 = name == "scale_ints" ? 7 : kR.bitPattern
            let pso = try dev.makeComputePipelineState(function: l.makeFunction(name: name)!)
            let tg = 256 / (size == 16 ? 4 : 1)
            if run(name, { cb in
                let e = cb.makeComputeCommandEncoder()!
                e.setComputePipelineState(pso); e.setBuffer(ab, offset: 0, index: 0)
                if two { e.setBuffer(oc, offset: 0, index: 1); e.setBytes(&k, length: 4, index: 2) } else { e.setBuffer(bb, offset: 0, index: 1); e.setBuffer(oc, offset: 0, index: 2) }
                e.dispatchThreadgroups(MTLSize(width: count / tg, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: tg, height: 1, depth: 1)); e.endEncoding()
            }) { emit("wide.\(name)", oc.contents(), total) }
        } catch { fail("wide.\(name)", "\(error)") }
    }
    let copyTexPath = "\(wide)/copy_texture-macosx.metallib"
    if !FileManager.default.fileExists(atPath: copyTexPath) {
        skip("wide.copy_texture", "precompiled metallib absent")
    } else {
        do {  // copy_texture: rgba32Float read into write, 8x8
            let l = try dev.makeLibrary(URL: URL(fileURLWithPath: copyTexPath))
            let pso = try dev.makeComputePipelineState(function: l.makeFunction(name: "copy_texture")!)
            let sd = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rgba32Float, width: 8, height: 8, mipmapped: false); sd.usage = .shaderRead
            let dd = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .rgba32Float, width: 8, height: 8, mipmapped: false); dd.usage = [.shaderWrite, .shaderRead]; dd.storageMode = .shared
            let src = dev.makeTexture(descriptor: sd)!, dst = dev.makeTexture(descriptor: dd)!
            var px = (0..<256).map { _ in rf() }
            src.replace(region: MTLRegionMake2D(0, 0, 8, 8), mipmapLevel: 0, withBytes: &px, bytesPerRow: 128)
            if run("copy_texture", { cb in
                let e = cb.makeComputeCommandEncoder()!
                e.setComputePipelineState(pso); e.setTexture(src, index: 0); e.setTexture(dst, index: 1)
                e.dispatchThreadgroups(MTLSize(width: 1, height: 8, depth: 1), threadsPerThreadgroup: MTLSize(width: 8, height: 1, depth: 1)); e.endEncoding()
            }) {
                var o = [Float](repeating: -1, count: 256)
                dst.getBytes(&o, bytesPerRow: 128, from: MTLRegionMake2D(0, 0, 8, 8), mipmapLevel: 0)
                o.withUnsafeBytes { emit("wide.copy_texture", $0.baseAddress!, 1024) }
            }
        } catch { fail("wide.copy_texture", "\(error)") }
    }
}
print("SUMMARY \(cases) cases \(errors) errors \(skipped) skipped")
exit(errors == 0 ? 0 : 1)
