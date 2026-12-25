import Foundation
import Metal

// 4.INIX-533: load Linux-written metallibs the way an app does (makeLibrary(data:)), make every pipeline state, and run the kernels whose result is known.
// Usage: metalload533 <file.metallib>...      Runs on a Mac and, built for a simulator SDK, inside a simulator (xcrun simctl spawn).
// Lines: DEVICE, FILE, LOAD, FUNC, PSO, RUN. `RUN <function> OK|MISMATCH|ERROR ...` is a dispatch compared with the CPU result; the exit status is 0 when nothing printed FAIL, MISMATCH or ERROR.
setlinebuf(stdout)   // a crash in the driver must not swallow the lines before it
guard let dev = MTLCreateSystemDefaultDevice() else { print("DEVICE nil: no Metal device"); exit(3) }
print("DEVICE name=\(dev.name) argumentBuffers=\(dev.argumentBuffersSupport.rawValue) family=\(dev.supportsFamily(.apple7) ? "apple7+" : "below apple7")")
var bad = 0
func err(_ e: Error) -> String {
    let n = e as NSError
    return "domain=\(n.domain) code=\(n.code) \(n.localizedDescription)"
}
func fail(_ s: String) { print(s); bad += 1 }
let queue = dev.makeCommandQueue()!
func fbuf(_ v: [Float]) -> MTLBuffer { dev.makeBuffer(bytes: v, length: v.count * 4, options: .storageModeShared)! }
func floats(_ b: MTLBuffer, _ n: Int) -> [Float] { Array(UnsafeBufferPointer(start: b.contents().bindMemory(to: Float.self, capacity: n), count: n)) }
func finish(_ cb: MTLCommandBuffer) -> Bool { cb.commit(); cb.waitUntilCompleted(); return cb.status == .completed }
func compare(_ name: String, _ got: [Float], _ want: [Float], tol: Float = 0) {
    let badN = (0..<want.count).filter { abs(got[$0] - want[$0]) > tol * max(1, abs(want[$0])) }.count
    if badN == 0 { print("RUN \(name) OK n=\(want.count) first=\(got.prefix(4).map { String($0) }.joined(separator: ","))") }
    else { fail("RUN \(name) MISMATCH \(badN) of \(want.count) first=\(got.prefix(4).map { String($0) }.joined(separator: ",")) want=\(want.prefix(4).map { String($0) }.joined(separator: ","))") }
}

let n = 1024
let a = (0..<n).map { Float($0) * 0.5 + 1 }, b = (0..<n).map { Float($0 % 7) + 1 }

func compute(_ lib: MTLLibrary, _ name: String, _ fn: MTLFunction) {
    let pso: MTLComputePipelineState
    do { pso = try dev.makeComputePipelineState(function: fn); print("PSO compute \(name): OK maxThreads=\(pso.maxTotalThreadsPerThreadgroup) width=\(pso.threadExecutionWidth)") }
    catch { fail("PSO compute \(name): FAIL \(err(error))"); return }
    guard ["add_arrays", "scale_add", "lab_fill", "reduce_sum"].contains(name) else { return }   // the others have their own test or no known result
    let out = dev.makeBuffer(length: n * 4, options: .storageModeShared)!
    memset(out.contents(), 0xFF, n * 4)   // a kernel that writes nothing leaves NaN bits, not zeros
    let cb = queue.makeCommandBuffer()!, enc = cb.makeComputeCommandEncoder()!
    enc.setComputePipelineState(pso)
    let tgw = min(n, pso.maxTotalThreadsPerThreadgroup)
    var want: [Float] = []
    switch name {
    case "add_arrays":
        enc.setBuffer(fbuf(a), offset: 0, index: 0); enc.setBuffer(fbuf(b), offset: 0, index: 1); enc.setBuffer(out, offset: 0, index: 2); want = (0..<n).map { a[$0] + b[$0] }
    case "scale_add":
        var k: Float = 3
        enc.setBuffer(fbuf(a), offset: 0, index: 0); enc.setBuffer(fbuf(b), offset: 0, index: 1); enc.setBuffer(out, offset: 0, index: 2); enc.setBytes(&k, length: 4, index: 3); want = (0..<n).map { a[$0] * 3 + b[$0] }
    case "lab_fill":
        var v: Float = 7.25
        enc.setBuffer(out, offset: 0, index: 0); enc.setBytes(&v, length: 4, index: 1); want = [Float](repeating: 7.25, count: n)
    case "reduce_sum":
        let inp = (0..<n).map { Float($0 % 5) }, groups = n / 256
        let o = dev.makeBuffer(length: groups * 4, options: .storageModeShared)!
        enc.setBuffer(fbuf(inp), offset: 0, index: 0); enc.setBuffer(o, offset: 0, index: 1); enc.setThreadgroupMemoryLength(256 * 4, index: 0)
        enc.dispatchThreadgroups(MTLSize(width: groups, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: 256, height: 1, depth: 1)); enc.endEncoding()
        if !finish(cb) { fail("RUN reduce_sum ERROR status=\(cb.status.rawValue) \(String(describing: cb.error))"); return }
        compare("reduce_sum", floats(o, groups), (0..<groups).map { g in (0..<256).map { Float(($0 + g * 256) % 5) }.reduce(0, +) }); return
    default: return
    }
    enc.dispatchThreads(MTLSize(width: n, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: tgw, height: 1, depth: 1)); enc.endEncoding()
    if !finish(cb) { fail("RUN \(name) ERROR status=\(cb.status.rawValue) \(String(describing: cb.error))"); return }
    compare(name, floats(out, n), want, tol: name == "scale_add" ? 1e-6 : 0)
}

func constants(_ lib: MTLLibrary) {
    // corpus/fconst.metal: useBias is function constant 0 (bool), gain is 1 (float)
    guard lib.functionNames.contains("scaled") else { return }
    // Metal accepts a function made without values; pipeline creation is where the missing constants are reported
    if let bare = try? lib.makeFunction(name: "scaled", constantValues: MTLFunctionConstantValues()) {
        do { _ = try dev.makeComputePipelineState(function: bare); print("FUNC scaled without constants: pipeline made (Metal does not require the values)") } catch { print("FUNC scaled without constants: pipeline refused (\(error.localizedDescription))") }
    }
    let cv = MTLFunctionConstantValues()
    var useBias = true, gain: Float = 2.5
    cv.setConstantValue(&useBias, type: .bool, index: 0); cv.setConstantValue(&gain, type: .float, index: 1)
    do {
        let fn = try lib.makeFunction(name: "scaled", constantValues: cv)
        let pso = try dev.makeComputePipelineState(function: fn); print("PSO compute scaled(useBias=true, gain=2.5): OK")
        let io = fbuf((0..<n).map { Float($0 % 9) })
        let cb = queue.makeCommandBuffer()!, enc = cb.makeComputeCommandEncoder()!
        enc.setComputePipelineState(pso); enc.setBuffer(io, offset: 0, index: 0)
        enc.dispatchThreads(MTLSize(width: n, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: min(n, pso.maxTotalThreadsPerThreadgroup), height: 1, depth: 1)); enc.endEncoding()
        if !finish(cb) { fail("RUN scaled ERROR status=\(cb.status.rawValue) \(String(describing: cb.error))"); return }
        compare("scaled(useBias=true, gain=2.5)", floats(io, n), (0..<n).map { Float($0 % 9) * 2.5 + 1 })
    } catch { fail("FUNC scaled with constants: FAIL \(err(error))") }
}

func argbuf(_ lib: MTLLibrary) {
    // corpus/argbuf.metal: struct Args { device float *data [[id(0)]]; constant float &scale [[id(1)]]; texture2d<float, access::read> tex [[id(2)]]; }
    guard lib.functionNames.contains("use_args"), let fn = lib.makeFunction(name: "use_args") else { return }
    do {
        let pso = try dev.makeComputePipelineState(function: fn); print("PSO compute use_args: OK")
        if dev.argumentBuffersSupport.rawValue == 0 { print("SKIP use_args dispatch: this GPU reports argumentBuffers=0 (makeArgumentEncoder traps)"); return }
        let enc0 = fn.makeArgumentEncoder(bufferIndex: 0)
        let ab = dev.makeBuffer(length: enc0.encodedLength, options: .storageModeShared)!
        let data = dev.makeBuffer(length: 8 * 4, options: .storageModeShared)!; memset(data.contents(), 0xFF, 32)
        let scale = fbuf([4])
        let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .r32Float, width: 8, height: 1, mipmapped: false); td.usage = .shaderRead
        let tex = dev.makeTexture(descriptor: td)!
        var texels = (0..<8).map { Float($0) + 1 }
        tex.replace(region: MTLRegionMake2D(0, 0, 8, 1), mipmapLevel: 0, withBytes: &texels, bytesPerRow: 32)
        enc0.setArgumentBuffer(ab, offset: 0)
        enc0.setBuffer(data, offset: 0, index: 0); enc0.setBuffer(scale, offset: 0, index: 1); enc0.setTexture(tex, index: 2)
        let cb = queue.makeCommandBuffer()!, enc = cb.makeComputeCommandEncoder()!
        enc.setComputePipelineState(pso); enc.setBuffer(ab, offset: 0, index: 0)
        enc.useResource(data, usage: .write); enc.useResource(scale, usage: .read); enc.useResource(tex, usage: .read)
        enc.dispatchThreads(MTLSize(width: 8, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: 8, height: 1, depth: 1)); enc.endEncoding()
        if !finish(cb) { fail("RUN use_args ERROR status=\(cb.status.rawValue) \(String(describing: cb.error))"); return }
        compare("use_args", floats(data, 8), (0..<8).map { (Float($0) + 1) * 4 })
    } catch { fail("PSO compute use_args: FAIL \(err(error))") }
}

func render(_ lib: MTLLibrary, _ verts: [MTLFunction], _ frags: [MTLFunction]) {
    for v in verts {
        for f in frags {
            let d = MTLRenderPipelineDescriptor()
            d.vertexFunction = v; d.fragmentFunction = f; d.colorAttachments[0].pixelFormat = .bgra8Unorm
            let pso: MTLRenderPipelineState
            do { pso = try dev.makeRenderPipelineState(descriptor: d); print("PSO render \(v.name)+\(f.name): OK") }
            catch { fail("PSO render \(v.name)+\(f.name): FAIL \(err(error))"); continue }
            // corpus pipeline: tri_vertex (full-screen triangle, uv) + tri_fragment (samples a 1x1 texture): every pixel is the texel
            if v.name == "tri_vertex" && f.name == "tri_fragment" {
                let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: 8, height: 8, mipmapped: false); td.usage = [.renderTarget, .shaderRead]; td.storageMode = .shared
                let target = dev.makeTexture(descriptor: td)!
                let sd = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: 1, height: 1, mipmapped: false); sd.usage = .shaderRead
                let src = dev.makeTexture(descriptor: sd)!
                var texel: [UInt8] = [10, 20, 200, 255]   // B G R A
                src.replace(region: MTLRegionMake2D(0, 0, 1, 1), mipmapLevel: 0, withBytes: &texel, bytesPerRow: 4)
                let sdesc = MTLSamplerDescriptor(); sdesc.minFilter = .nearest; sdesc.magFilter = .nearest
                let smp = dev.makeSamplerState(descriptor: sdesc)!
                let pass = MTLRenderPassDescriptor(); pass.colorAttachments[0].texture = target; pass.colorAttachments[0].loadAction = .clear; pass.colorAttachments[0].storeAction = .store
                pass.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 1, blue: 0, alpha: 1)
                let cb = queue.makeCommandBuffer()!, enc = cb.makeRenderCommandEncoder(descriptor: pass)!
                enc.setRenderPipelineState(pso); enc.setFragmentTexture(src, index: 0); enc.setFragmentSamplerState(smp, index: 0)
                enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3); enc.endEncoding()
                if !finish(cb) { fail("RUN tri_vertex+tri_fragment ERROR status=\(cb.status.rawValue) \(String(describing: cb.error))"); continue }
                var px = [UInt8](repeating: 0, count: 4)
                target.getBytes(&px, bytesPerRow: 4, from: MTLRegionMake2D(4, 4, 1, 1), mipmapLevel: 0)
                if px == texel { print("RUN tri_vertex+tri_fragment OK pixel(4,4)=\(px)") } else { fail("RUN tri_vertex+tri_fragment MISMATCH pixel(4,4)=\(px) want=\(texel)") }
            }
        }
    }
}

func vertexOnly(_ verts: [MTLFunction], _ frags: [MTLFunction]) {
    // a vertex function with no fragment partner in its library (lab_vertex): a pipeline with rasterisation off
    for v in verts where !(v.name == "tri_vertex" || v.name == "vtx") {
        let d = MTLRenderPipelineDescriptor(); d.vertexFunction = v; d.isRasterizationEnabled = false; d.colorAttachments[0].pixelFormat = .bgra8Unorm
        do { _ = try dev.makeRenderPipelineState(descriptor: d); print("PSO render \(v.name) alone (rasterisation off): OK") } catch { fail("PSO render \(v.name) alone: FAIL \(err(error))") }
    }
}

func drawVtx(_ v: MTLFunction, _ f: MTLFunction) {
    // corpus/render.metal: vtx reads float4 {x, y, u, v} per vertex from buffer 0; frag samples texture 0. One triangle over the whole target, uv = (0.5, 0.5).
    let d = MTLRenderPipelineDescriptor(); d.vertexFunction = v; d.fragmentFunction = f; d.colorAttachments[0].pixelFormat = .bgra8Unorm
    guard let pso = try? dev.makeRenderPipelineState(descriptor: d) else { return }
    let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: 8, height: 8, mipmapped: false); td.usage = [.renderTarget, .shaderRead]; td.storageMode = .shared
    let target = dev.makeTexture(descriptor: td)!
    let sd = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: 1, height: 1, mipmapped: false); sd.usage = .shaderRead
    let src = dev.makeTexture(descriptor: sd)!
    var texel: [UInt8] = [30, 60, 90, 255]
    src.replace(region: MTLRegionMake2D(0, 0, 1, 1), mipmapLevel: 0, withBytes: &texel, bytesPerRow: 4)
    let sdesc = MTLSamplerDescriptor(); sdesc.minFilter = .nearest; sdesc.magFilter = .nearest
    let verts: [Float] = [-1, -1, 0.5, 0.5, 3, -1, 0.5, 0.5, -1, 3, 0.5, 0.5]
    let pass = MTLRenderPassDescriptor(); pass.colorAttachments[0].texture = target; pass.colorAttachments[0].loadAction = .clear; pass.colorAttachments[0].storeAction = .store
    let cb = queue.makeCommandBuffer()!, enc = cb.makeRenderCommandEncoder(descriptor: pass)!
    enc.setRenderPipelineState(pso); enc.setVertexBytes(verts, length: verts.count * 4, index: 0)
    enc.setFragmentTexture(src, index: 0); enc.setFragmentSamplerState(dev.makeSamplerState(descriptor: sdesc)!, index: 0)
    enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3); enc.endEncoding()
    if !finish(cb) { fail("RUN vtx+frag ERROR status=\(cb.status.rawValue) \(String(describing: cb.error))"); return }
    var px = [UInt8](repeating: 0, count: 4)
    target.getBytes(&px, bytesPerRow: 4, from: MTLRegionMake2D(3, 3, 1, 1), mipmapLevel: 0)
    if px == texel { print("RUN vtx+frag OK pixel(3,3)=\(px)") } else { fail("RUN vtx+frag MISMATCH pixel(3,3)=\(px) want=\(texel)") }
}

func mesh(_ meshes: [MTLFunction], _ frags: [MTLFunction]) {
    if dev.name.contains("simulator") { print("SKIP mesh pipeline: the simulator asserts `not supported in the simulator`"); return }
    for m in meshes {
        for f in frags {
            let d = MTLMeshRenderPipelineDescriptor()
            d.meshFunction = m; d.fragmentFunction = f; d.colorAttachments[0].pixelFormat = .bgra8Unorm
            let pso: MTLRenderPipelineState
            do { (pso, _) = try dev.makeRenderPipelineState(descriptor: d, options: []); print("PSO mesh \(m.name)+\(f.name): OK") }
            catch { fail("PSO mesh \(m.name)+\(f.name): FAIL \(err(error))"); continue }
            if dev.name.contains("simulator") || ProcessInfo.processInfo.environment["INIX_533_MESHDRAW"] != "1" { print("SKIP mesh draw (set INIX_533_MESHDRAW=1; never on a simulator)"); continue }
            // corpus/mesh.metal: tri_mesh writes the triangle (-1,0) (0,1) (1,0), mesh_frag returns white
            let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: 8, height: 8, mipmapped: false); td.usage = .renderTarget; td.storageMode = .shared
            let target = dev.makeTexture(descriptor: td)!
            let pass = MTLRenderPassDescriptor(); pass.colorAttachments[0].texture = target; pass.colorAttachments[0].loadAction = .clear; pass.colorAttachments[0].storeAction = .store
            pass.colorAttachments[0].clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 0)   // 4.INIX-598: the check below wants transparent black; Metal's default clear alpha is 1
            let cb = queue.makeCommandBuffer()!, enc = cb.makeRenderCommandEncoder(descriptor: pass)!
            enc.setRenderPipelineState(pso)
            enc.drawMeshThreadgroups(MTLSize(width: 1, height: 1, depth: 1), threadsPerObjectThreadgroup: MTLSize(width: 1, height: 1, depth: 1), threadsPerMeshThreadgroup: MTLSize(width: 3, height: 1, depth: 1))
            enc.endEncoding()
            if !finish(cb) { fail("RUN \(m.name)+\(f.name) ERROR status=\(cb.status.rawValue) \(String(describing: cb.error))"); continue }
            var px = [UInt8](repeating: 0, count: 4), bg = [UInt8](repeating: 0, count: 4)
            target.getBytes(&px, bytesPerRow: 4, from: MTLRegionMake2D(4, 2, 1, 1), mipmapLevel: 0); target.getBytes(&bg, bytesPerRow: 4, from: MTLRegionMake2D(4, 6, 1, 1), mipmapLevel: 0)
            if px == [255, 255, 255, 255] && bg == [0, 0, 0, 0] { print("RUN \(m.name)+\(f.name) OK inside(4,2)=\(px) outside(4,6)=\(bg)") } else { fail("RUN \(m.name)+\(f.name) MISMATCH inside(4,2)=\(px) outside(4,6)=\(bg)") }
        }
    }
}

for path in CommandLine.arguments.dropFirst() {
    print("FILE \(path)")
    let t0 = Date()
    let lib: MTLLibrary
    do {
        let data = try Data(contentsOf: URL(fileURLWithPath: path))
        lib = try data.withUnsafeBytes { try dev.makeLibrary(data: DispatchData(bytes: $0)) }
        print("LOAD makeLibrary(data:): ACCEPT (\(String(format: "%.2f", Date().timeIntervalSince(t0))) s) functions=\(lib.functionNames.sorted())")
    } catch { fail("LOAD makeLibrary(data:): REJECT \(err(error))"); continue }
    var verts: [MTLFunction] = [], frags: [MTLFunction] = [], meshes: [MTLFunction] = []
    for name in lib.functionNames.sorted() {
        // the function-constant kernel cannot be made without its values: constants() does it
        guard let fn = lib.makeFunction(name: name) else { if name != "scaled" { fail("FUNC \(name): makeFunction returned nil") }; continue }
        print("FUNC \(name) type=\(fn.functionType.rawValue)")
        if !fn.functionConstantsDictionary.isEmpty { print("FUNC \(name) has function constants \(fn.functionConstantsDictionary.keys.sorted()): specialised below"); continue }
        switch fn.functionType {
        case .kernel: compute(lib, name, fn)
        case .vertex: verts.append(fn)
        case .fragment: frags.append(fn)
        default: meshes.append(fn)   // MTLFunctionType.mesh
        }
    }
    let skip = ProcessInfo.processInfo.environment["INIX_533_SKIP"] ?? ""
    constants(lib); argbuf(lib); render(lib, verts, frags); if !skip.contains("mesh") { mesh(meshes, frags) }
    if !skip.contains("vtx"), let v = verts.first(where: { $0.name == "vtx" }), let f = frags.first(where: { $0.name == "frag" }) { drawVtx(v, f) }
}
print(bad == 0 ? "SUMMARY ok" : "SUMMARY \(bad) failures")
exit(bad == 0 ? 0 : 1)
