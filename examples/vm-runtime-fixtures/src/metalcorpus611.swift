import Foundation
import Metal

// 4.INIX-611: run the public-shader corpus (examples/metal-real-corpus, compiled by Xcode) from a plan made by scripts/metal-linux/plan611.py, and print every output
// buffer, texture and render target in full, so a Mac (Apple's Metal) and Linux (the iNIX Metal shim over Vulkan) can be compared byte for byte. The same source builds on both.
// Usage: metalcorpus611 PLAN LIBDIR [FIRST [COUNT]]
// Lines: `DEVICE ...`, `CASE <id>.<output> bytes=<n> fnv=<FNV-1a>`, `HEX <id>.<output> <hex>`, `ERROR <id> ...`, `SKIP <id> <reason>`, last `SUMMARY <cases> cases <errors> errors`.
// Inputs are synthetic and seeded from the case id, so both sides see the same bytes: see plan611.py for the fill kinds.
setlinebuf(stdout)
let args = CommandLine.arguments
guard args.count >= 3, let dev = MTLCreateSystemDefaultDevice() else { print("usage: metalcorpus611 PLAN LIBDIR [FIRST [COUNT]] (or no Metal device)"); exit(3) }
let libdir = args[2]
let first = args.count > 3 ? Int(args[3]) ?? 0 : 0, count = args.count > 4 ? Int(args[4]) ?? Int.max : Int.max
print("DEVICE name=\(dev.name) argumentBuffers=\(dev.argumentBuffersSupport.rawValue)")
let queue = dev.makeCommandQueue()!
var errors = 0, cases = 0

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

// xorshift32 seeded by the FNV of the case id and the resource, so a case does not depend on the others
struct Rng {
    var s: UInt32
    init(_ key: String) { var h: UInt32 = 2166136261; for b in key.utf8 { h = (h ^ UInt32(b)) &* 16777619 }; s = h == 0 ? 1 : h }
    mutating func next() -> UInt32 { s ^= s << 13; s ^= s >> 17; s ^= s << 5; return s }
    mutating func unit() -> Float { Float(next() >> 8) / 16777216 }    // [0, 1), 24 bits
}
func halfBits(_ f: Float) -> UInt16 {   // [0, 1) to half by truncation (only needs to be the same on both sides)
    if f == 0 { return 0 }
    let b = f.bitPattern, e = Int((b >> 23) & 0xFF) - 127 + 15
    if e <= 0 { return 0 }
    return UInt16(e << 10) | UInt16((b >> 13) & 0x3FF)
}
func halfOf(_ f: Float) -> UInt16 {     // any float to half: truncated, flushed below 2^-14, clamped to the largest finite half
    let b = f.bitPattern, sign = UInt16(b >> 31) << 15, e = Int((b >> 23) & 0xFF) - 127 + 15
    if e <= 0 { return sign }
    if e >= 31 { return sign | 0x7BFF }
    return sign | UInt16(e << 10) | UInt16((b >> 13) & 0x3FF)
}
// 4.INIX-648: `r<T>_<lo>_<hi>` fills with values of type T (u8 i8 b8 u16 i16 u32 i32 u64 i64 f16 bf16 f32) from lo to hi (integers: inclusive; floats: [lo, hi)), so a
// kernel sees values its host would give it: no zero divisors, shift counts within the width, casts that are defined.
func randomFill(_ p: UnsafeMutableRawPointer, _ len: Int, _ kind: String, _ rng: inout Rng) {
    let w = kind.split(separator: "_").map(String.init), t = String(w[0].dropFirst())
    let width = ["u8": 1, "i8": 1, "b8": 1, "u16": 2, "i16": 2, "f16": 2, "bf16": 2, "u32": 4, "i32": 4, "f32": 4, "u64": 8, "i64": 8][t] ?? 1
    let flo = Float(w[1]) ?? 0, fhi = Float(w[2]) ?? 1, ilo = Int64(w[1]) ?? 0, ihi = Int64(w[2]) ?? 1
    for k in 0..<(len / width) {
        let at = k * width
        switch t {
        case "f32": p.storeBytes(of: flo + (fhi - flo) * rng.unit(), toByteOffset: at, as: Float.self)
        case "f16": p.storeBytes(of: halfOf(flo + (fhi - flo) * rng.unit()), toByteOffset: at, as: UInt16.self)
        case "bf16": p.storeBytes(of: UInt16((flo + (fhi - flo) * rng.unit()).bitPattern >> 16), toByteOffset: at, as: UInt16.self)
        case "b8": p.storeBytes(of: UInt8(rng.next() & 1), toByteOffset: at, as: UInt8.self)
        default:
            let v = ilo + Int64(rng.next() % UInt32(truncatingIfNeeded: max(1, ihi - ilo + 1)))
            switch width {
            case 1: p.storeBytes(of: UInt8(truncatingIfNeeded: v), toByteOffset: at, as: UInt8.self)
            case 2: p.storeBytes(of: UInt16(truncatingIfNeeded: v), toByteOffset: at, as: UInt16.self)
            case 4: p.storeBytes(of: UInt32(truncatingIfNeeded: v), toByteOffset: at, as: UInt32.self)
            default: p.storeBytes(of: UInt64(bitPattern: v), toByteOffset: at, as: UInt64.self)
            }
        }
    }
}
let argValues: [Float] = [24, 12, 0.5, 3, 0.25, 2, 8, 1.5]
let layerInfo: [SIMD2<Float>] = [SIMD2(1.0 / 64, 0), SIMD2(0, 1.0 / 64), SIMD2(0, 0), SIMD2(0, 0), SIMD2(1, 1)]      // a SwiftUI::Layer that covers a 64x64 texture
let quadPos: [Float] = [-1, -1, 1, -1, -1, 1, 1, 1], quadUV: [Float] = [0, 1, 1, 1, 0, 0, 1, 0]

func fill(_ p: UnsafeMutableRawPointer, _ bytes: Int, _ stride: Int, _ segs: String, _ rng: inout Rng) {
    memset(p, 0, bytes)
    let parts = segs.split(separator: ",").map { $0.split(separator: ":").map(String.init) }
    for e in 0..<(bytes / stride) {
        for s in parts where s.count == 3 {
            guard let off = Int(s[0]), let len = Int(s[1]) else { continue }
            let at = e * stride + off, v = e % 4
            func f32(_ k: Int, _ x: Float) { if 4 * k + 4 <= len { p.storeBytes(of: x, toByteOffset: at + 4 * k, as: Float.self) } }
            switch s[2] {
            case "f32": for k in 0..<(len / 4) { f32(k, rng.unit()) }
            case "f16": for k in 0..<(len / 2) { p.storeBytes(of: halfBits(rng.unit()), toByteOffset: at + 2 * k, as: UInt16.self) }
            case "i32": for k in 0..<(len / 4) { p.storeBytes(of: rng.next() & 3, toByteOffset: at + 4 * k, as: UInt32.self) }
            case "i16": for k in 0..<(len / 2) { p.storeBytes(of: UInt16(rng.next() & 3), toByteOffset: at + 2 * k, as: UInt16.self) }
            case "i8": for k in 0..<len { p.storeBytes(of: UInt8(rng.next() & 3), toByteOffset: at + k, as: UInt8.self) }
            case "u8": for k in 0..<len { p.storeBytes(of: UInt8(truncatingIfNeeded: rng.next() >> 24), toByteOffset: at + k, as: UInt8.self) }
            case "qpos2": f32(0, quadPos[2 * v]); f32(1, quadPos[2 * v + 1])
            case "qpos4": f32(0, quadPos[2 * v]); f32(1, quadPos[2 * v + 1]); f32(2, 0); f32(3, 1)
            case "quv": f32(0, quadUV[2 * v]); f32(1, quadUV[2 * v + 1])
            case "args": f32(0, argValues[e % argValues.count])      // the arguments of a stitchable function
            case "layerinfo": if e < layerInfo.count { p.storeBytes(of: layerInfo[e], toByteOffset: at, as: SIMD2<Float>.self) }
            case let k where k.hasPrefix("x"):     // 4.INIX-648: literal bytes, as hex (a kernel's argument struct)
                let h = Array(k.utf8.dropFirst())
                func nib(_ c: UInt8) -> UInt8 { c >= 97 ? c - 87 : c - 48 }
                for i in 0..<min(len, h.count / 2) { p.storeBytes(of: nib(h[2 * i]) << 4 | nib(h[2 * i + 1]), toByteOffset: at + i, as: UInt8.self) }
            case let k where k.hasPrefix("r") && k.split(separator: "_").count == 3:
                randomFill(p + at, len, k, &rng)
            default: break
            }
        }
    }
}

struct Res { var stage: String; var slot: Int; var buf: MTLBuffer?; var tex: MTLTexture?; var smp: MTLSamplerState?; var out: Bool; var bytes: Int }
func texBytes(_ t: MTLTexture) -> [UInt8] {   // every slice (2D array) or every image (3D), in order
    let bpp = bytesPerPixel(t.pixelFormat), img = t.width * t.height * bpp
    if t.textureType == .type2D {
        var out = [UInt8](repeating: 0, count: img)
        out.withUnsafeMutableBytes { t.getBytes($0.baseAddress!, bytesPerRow: t.width * bpp, from: MTLRegionMake2D(0, 0, t.width, t.height), mipmapLevel: 0) }
        return out
    }
    let slices = t.textureType == .type2DArray ? t.arrayLength : 1, depth = t.textureType == .type3D ? t.depth : 1
    var out = [UInt8](repeating: 0, count: img * slices * depth)
    out.withUnsafeMutableBytes { p in
        for s in 0..<slices {
            t.getBytes(p.baseAddress! + s * img * depth, bytesPerRow: t.width * 4, bytesPerImage: img, from: MTLRegionMake3D(0, 0, 0, t.width, t.height, depth), mipmapLevel: 0, slice: s)
        }
    }
    return out
}
// 10.INIX-714: `tex STAGE SLOT W H FORMAT OUT TYPE DEPTH LAYERS MIPS`: any texture type (1D 0, 1D array 1, 2D 2, 2D array 3, cube 5, cube array 6, 3D 7) with MIPS levels,
// every level and slice filled with random bytes in order (level, then slice). Only an input: OUT prints level 0 of a 2D texture.
func bytesPerPixel(_ pf: MTLPixelFormat) -> Int {
    switch pf { case .rgba16Float, .rgba16Uint, .rgba16Sint, .rgba16Unorm: return 8; case .rgba32Float, .rgba32Uint, .rgba32Sint: return 16; default: return 4 }
}
func mipTexture(_ id: String, _ w: [String], _ slot: Int, _ tw: Int, _ th: Int, _ pf: MTLPixelFormat, _ mips: Int, _ rng: inout Rng) -> Res? {
    guard let tt = MTLTextureType(rawValue: UInt(w[7]) ?? 2) else { return nil }
    let depth = Int(w[8]) ?? 1, layers = Int(w[9]) ?? 1, bpp = bytesPerPixel(pf)
    let d = MTLTextureDescriptor(); d.textureType = tt; d.pixelFormat = pf; d.width = tw; d.height = (tt == .type1D || tt == .type1DArray) ? 1 : th
    d.depth = tt == .type3D ? depth : 1; d.arrayLength = (tt == .type2DArray || tt == .type1DArray || tt == .typeCubeArray) ? layers : 1; d.mipmapLevelCount = mips
    d.usage = [.shaderRead, .shaderWrite]; d.storageMode = .shared
    let isDepth = pf == .depth32Float
    if isDepth { d.usage = [.shaderRead]; d.storageMode = .private }   // 10.INIX-714: depth textures are private; filled by a blit with depths in [0, 1)
    guard let t = dev.makeTexture(descriptor: d) else { return nil }
    let slices = (tt == .typeCube ? 6 : tt == .typeCubeArray ? 6 * layers : d.arrayLength)
    if isDepth {
        let cb = queue.makeCommandBuffer()!, bl = cb.makeBlitCommandEncoder()!
        for level in 0..<mips {
            let lw = max(1, d.width >> level), lh = max(1, d.height >> level)
            for s in 0..<slices {
                var px = [Float](repeating: 0, count: lw * lh)
                for i in 0..<px.count { px[i] = rng.unit() }
                let b = dev.makeBuffer(bytes: px, length: px.count * 4, options: .storageModeShared)!
                bl.copy(from: b, sourceOffset: 0, sourceBytesPerRow: lw * 4, sourceBytesPerImage: lw * lh * 4, sourceSize: MTLSizeMake(lw, lh, 1),
                        to: t, destinationSlice: s, destinationLevel: level, destinationOrigin: MTLOriginMake(0, 0, 0))
            }
        }
        bl.endEncoding(); cb.commit(); cb.waitUntilCompleted()
        return Res(stage: w[1], slot: slot, buf: nil, tex: t, smp: nil, out: false, bytes: 0)
    }
    for level in 0..<mips {
        let lw = max(1, d.width >> level), lh = max(1, d.height >> level), ld = max(1, d.depth >> level)
        var px = [UInt8](repeating: 0, count: lw * lh * ld * bpp)
        for s in 0..<slices {
            for i in 0..<px.count { px[i] = UInt8(truncatingIfNeeded: rng.next() >> 24) }
            t.replace(region: MTLRegionMake3D(0, 0, 0, lw, lh, ld), mipmapLevel: level, slice: s, withBytes: &px, bytesPerRow: lw * bpp, bytesPerImage: lw * lh * bpp)
        }
    }
    return Res(stage: w[1], slot: slot, buf: nil, tex: t, smp: nil, out: w[6] == "1" && tt == .type2D, bytes: d.width * d.height * bpp)
}
func makeRes(_ id: String, _ w: [String]) -> Res? {
    guard w.count >= 3 else { return nil }
    var rng = Rng("\(id) \(w[0]) \(w[1]) \(w[2])")
    switch w[0] {
    case "buf":
        guard w.count >= 7, let slot = Int(w[2]), let bytes = Int(w[3]), let stride = Int(w[5]) else { return nil }
        let b = dev.makeBuffer(length: bytes, options: .storageModeShared)!
        fill(b.contents(), bytes, stride, w[6], &rng)
        return Res(stage: w[1], slot: slot, buf: b, tex: nil, smp: nil, out: w[4] == "1", bytes: bytes)
    case "tex":
        guard w.count >= 7, let slot = Int(w[2]), let tw = Int(w[3]), let th = Int(w[4]), let f = UInt(w[5]), let pf = MTLPixelFormat(rawValue: f) else { return nil }
        if w.count >= 11, let mips = Int(w[10]) { return mipTexture(id, w, slot, tw, th, pf, mips, &rng) }
        if pf == .depth32Float { return mipTexture(id, Array(w.prefix(7)) + ["2", "1", "1", "1"], slot, tw, th, pf, 1, &rng) }
        let ttype = w.count >= 10 ? MTLTextureType(rawValue: UInt(w[7]) ?? 2) ?? .type2D : .type2D
        let depth = w.count >= 10 ? Int(w[8]) ?? 1 : 1, layers = w.count >= 10 ? Int(w[9]) ?? 1 : 1
        let d = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: pf, width: tw, height: th, mipmapped: false)
        d.textureType = ttype; if ttype == .type3D { d.depth = depth }; if ttype == .type2DArray { d.arrayLength = layers }
        d.usage = [.shaderRead, .shaderWrite]; d.storageMode = .shared
        guard let t = dev.makeTexture(descriptor: d) else { return nil }
        let bpp = pf == .rgba16Float ? 8 : 4
        let img = tw * th * bpp, n = img * (ttype == .type3D ? depth : 1) * (ttype == .type2DArray ? layers : 1)
        var px = [UInt8](repeating: 0, count: n)
        for i in 0..<px.count { px[i] = UInt8(truncatingIfNeeded: rng.next() >> 24) }
        if w.count == 8 && w[7] == "impulse" && tw >= 9 && th >= 9 {
            // 10.INIX-719: `tex STAGE SLOT W H FORMAT OUT impulse`, zero but for one full channel per texel: red at (7, 7), green at (8, 7), blue at (7, 8), alpha at (8, 8),
            // so a filtered sample shows the filter's weight of each of those texels
            for i in 0..<px.count { px[i] = 0 }
            for (c, x, y) in [(0, 7, 7), (1, 8, 7), (2, 7, 8), (3, 8, 8)] {
                let at = (y * tw + x) * bpp + c * (bpp / 4)
                if bpp == 8 { px[at] = 0x00; px[at + 1] = 0x3C } else { px[at] = 0xFF }   // rgba16Float: half 1.0
            }
        }
        if ttype == .type2D { t.replace(region: MTLRegionMake2D(0, 0, tw, th), mipmapLevel: 0, withBytes: &px, bytesPerRow: tw * bpp) }
        else {
            let per = ttype == .type3D ? img * depth : img
            px.withUnsafeBytes { p in
                for s in 0..<(ttype == .type2DArray ? layers : 1) {
                    t.replace(region: MTLRegionMake3D(0, 0, 0, tw, th, ttype == .type3D ? depth : 1), mipmapLevel: 0, slice: s, withBytes: p.baseAddress! + s * per, bytesPerRow: tw * 4, bytesPerImage: img)
                }
            }
        }
        return Res(stage: w[1], slot: slot, buf: nil, tex: t, smp: nil, out: w[6] == "1", bytes: n)
    case "smp":
        guard w.count >= 3, let slot = Int(w[2]) else { return nil }
        let d = MTLSamplerDescriptor(); d.minFilter = .linear; d.magFilter = .linear; d.sAddressMode = .clampToEdge; d.tAddressMode = .clampToEdge
        if w.count >= 4 && w[3] == "mip" { d.mipFilter = .linear; d.rAddressMode = .clampToEdge }      // 10.INIX-714: `smp STAGE SLOT mip`, linear between levels
        return Res(stage: w[1], slot: slot, buf: nil, tex: nil, smp: dev.makeSamplerState(descriptor: d)!, out: false, bytes: 0)
    default: return nil
    }
}
func dump(_ id: String, _ res: [Res]) {
    for r in res where r.out {
        if let b = r.buf { emit("\(id).buf\(r.slot)", b.contents(), r.bytes) }
        if let t = r.tex { let px = texBytes(t); px.withUnsafeBytes { emit("\(id).tex\(r.slot)", $0.baseAddress!, px.count) } }
    }
}
func run(_ id: String, _ body: (MTLCommandBuffer) -> Void) -> Bool {
    let cb = queue.makeCommandBuffer()!
    body(cb); cb.commit(); cb.waitUntilCompleted()
    if cb.status != .completed { fail(id, "command buffer status=\(cb.status.rawValue) \(String(describing: cb.error))"); return false }
    return true
}
var libs: [String: MTLLibrary] = [:]
func lib(_ name: String) throws -> MTLLibrary {
    if let l = libs[name] { return l }
    // the Mac keeps kernels it linked around the corpus's stitchable functions in mac/ (scripts/metal-linux/capture617.sh); Linux translates the corpus library itself
    let mac = "\(libdir)/mac/\(name)", path = FileManager.default.fileExists(atPath: mac) ? mac : "\(libdir)/\(name)"
    let l = try dev.makeLibrary(URL: URL(fileURLWithPath: path)); libs[name] = l; return l
}
func fn(_ l: MTLLibrary, _ name: String, _ body: [[String]] = []) throws -> MTLFunction {
    let fcs = body.filter { $0[0] == "fc" && $0.count >= 4 }
    if !fcs.isEmpty {
        let cv = MTLFunctionConstantValues()
        for c in fcs {
            let ix = Int(c[1])!
            switch c[2] {
            case "bool": var v: UInt8 = c[3] == "1" ? 1 : 0; cv.setConstantValue(&v, type: .bool, index: ix)
            case "float": var v = Float(c[3])!; cv.setConstantValue(&v, type: .float, index: ix)
            case "half": var v: UInt16 = 0x3800; cv.setConstantValue(&v, type: .half, index: ix)    // 0.5
            case "int": var v = Int32(c[3])!; cv.setConstantValue(&v, type: .int, index: ix)
            case "uint": var v = UInt32(c[3])!; cv.setConstantValue(&v, type: .uint, index: ix)
            case "short": var v = Int16(c[3])!; cv.setConstantValue(&v, type: .short, index: ix)
            case "ushort": var v = UInt16(c[3])!; cv.setConstantValue(&v, type: .ushort, index: ix)
            case "ushort2": var v = SIMD2<UInt16>(repeating: UInt16(c[3])!); cv.setConstantValue(&v, type: .ushort2, index: ix)
            case "char": var v = Int8(c[3])!; cv.setConstantValue(&v, type: .char, index: ix)
            case "uchar": var v = UInt8(c[3])!; cv.setConstantValue(&v, type: .uchar, index: ix)
            default: break
            }
        }
        return try l.makeFunction(name: name, constantValues: cv)
    }
    guard let f = l.makeFunction(name: name + "_inix") ?? l.makeFunction(name: name) else { throw NSError(domain: "metalcorpus611", code: 1, userInfo: [NSLocalizedDescriptionKey: "no function \(name)"]) }
    return f
}

// 10.INIX-719: a case with an `indirect` line takes its dispatch or draw arguments from a buffer (MTLDispatchThreadgroupsIndirectArguments, MTLDrawPrimitivesIndirectArguments)
func indirectArgs(_ body: [[String]], _ words: [UInt32]) -> MTLBuffer? {
    guard body.contains(where: { $0[0] == "indirect" }) else { return nil }
    return words.withUnsafeBytes { dev.makeBuffer(bytes: $0.baseAddress!, length: $0.count, options: .storageModeShared) }
}

func runCase(_ head: [String], _ body: [[String]]) {
    let id = head[1]
    var res: [Res] = []
    for w in body { if let r = makeRes(id, w) { res.append(r) } else if w[0] == "buf" || w[0] == "tex" || w[0] == "smp" { fail(id, "bad plan line \(w.joined(separator: " "))"); return } }
    do {
        if head[2] == "blit" {
            // buf0 source; buf1 gets bytes 100..<3100 of buf0 at 500; buf2 is filled with 0x5A over 1024..<3072; tex0 gets buf0 at offset 0 (rows of 128 bytes) in a 20x24
            // region at (5, 3); buf3 gets tex1's 16x16 region at (8, 8), rows of 64 bytes; tex1's 12x10 region at (0, 0) goes to tex0 at (18, 20)
            guard let b0 = res.first(where: { $0.slot == 0 && $0.buf != nil })?.buf, let b1 = res.first(where: { $0.slot == 1 && $0.buf != nil })?.buf,
                  let b2 = res.first(where: { $0.slot == 2 && $0.buf != nil })?.buf, let b3 = res.first(where: { $0.slot == 3 && $0.buf != nil })?.buf,
                  let t0 = res.first(where: { $0.slot == 0 && $0.tex != nil })?.tex, let t1 = res.first(where: { $0.slot == 1 && $0.tex != nil })?.tex else { fail(id, "blit case needs buffers 0-3 and textures 0-1"); return }
            if run(id, { cb in
                let e = cb.makeBlitCommandEncoder()!
                e.copy(from: b0, sourceOffset: 100, to: b1, destinationOffset: 500, size: 3000)
                e.fill(buffer: b2, range: 1024..<3072, value: 0x5A)
                e.copy(from: b0, sourceOffset: 0, sourceBytesPerRow: 128, sourceBytesPerImage: 128 * 24, sourceSize: MTLSize(width: 20, height: 24, depth: 1), to: t0, destinationSlice: 0, destinationLevel: 0,
                       destinationOrigin: MTLOrigin(x: 5, y: 3, z: 0))
                e.copy(from: t1, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(x: 8, y: 8, z: 0), sourceSize: MTLSize(width: 16, height: 16, depth: 1), to: b3, destinationOffset: 0,
                       destinationBytesPerRow: 64, destinationBytesPerImage: 64 * 16)
                e.copy(from: t1, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(x: 0, y: 0, z: 0), sourceSize: MTLSize(width: 12, height: 10, depth: 1), to: t0, destinationSlice: 0, destinationLevel: 0,
                       destinationOrigin: MTLOrigin(x: 18, y: 20, z: 0))
                e.endEncoding()
            }) { dump(id, res) }
        } else if head[2] == "kernel" {
            // case ID kernel LIB FN grid X Y Z tg X Y Z [threads]
            let l = try lib(head[3]), f = try fn(l, head[4], body)
            var pso = try { () throws -> MTLComputePipelineState? in
#if os(macOS)
                // A stitchable function's wrapper calls it directly; it is [[visible]], so the pipeline links it.
                if f.name.hasSuffix("_inix"), let vf = l.makeFunction(name: head[4]) {
                    let d = MTLComputePipelineDescriptor(); d.computeFunction = f
                    let lf = MTLLinkedFunctions(); lf.functions = [vf]; d.linkedFunctions = lf
                    return try dev.makeComputePipelineState(descriptor: d, options: [], reflection: nil)
                }
#endif
                return nil
            }()
            if pso == nil { pso = try dev.makeComputePipelineState(function: f) }
            let g = head[6...8].map { Int($0)! }, t = head[10...12].map { Int($0)! }
            let tgm = body.filter { $0[0] == "tgm" }
            if run(id, { cb in
                let e = cb.makeComputeCommandEncoder()!
                e.setComputePipelineState(pso!)
                for r in res {
                    if let b = r.buf { e.setBuffer(b, offset: 0, index: r.slot) }
                    if let x = r.tex { e.setTexture(x, index: r.slot) }
                    if let s = r.smp { e.setSamplerState(s, index: r.slot) }
                }
                for m in tgm { e.setThreadgroupMemoryLength(Int(m[2])!, index: Int(m[1])!) }
                if let ib = indirectArgs(body, [UInt32(g[0] / t[0]), UInt32(g[1] / t[1]), UInt32(g[2] / t[2])]) {   // 10.INIX-719: `indirect`, the same grid from a buffer
                    e.dispatchThreadgroups(indirectBuffer: ib, indirectBufferOffset: 0, threadsPerThreadgroup: MTLSize(width: t[0], height: t[1], depth: t[2]))
                } else if head.count > 13 && head[13] == "threads" {      // 4.INIX-648: the host's dispatchThreads, grid in threads, non-uniform threadgroups (mlx)
                    e.dispatchThreads(MTLSize(width: g[0], height: g[1], depth: g[2]), threadsPerThreadgroup: MTLSize(width: t[0], height: t[1], depth: t[2]))
                } else {
                    e.dispatchThreadgroups(MTLSize(width: g[0] / t[0], height: g[1] / t[1], depth: g[2] / t[2]), threadsPerThreadgroup: MTLSize(width: t[0], height: t[1], depth: t[2]))
                }
                e.endEncoding()
            }) { dump(id, res) }
        } else if head[2] == "tess" {
            // 4.INIX-645: case ID tess KLIB KFN VLIB VFN FLIB FFN target W H FORMAT. A kernel writes the factors (buffer 0 the edge factor, 1 the inside factor, 2 the factors,
            // one patch per thread), then a render pass draws the patches with drawPatches. Lines: `tessfactors EDGE INSIDE PATCHES`, `cp X Y Z W` (one float4 control point
            // per line, vertex buffer 0, attribute 0, stepping per control point), `partition N` (MTLTessellationPartitionMode), `winding N`, `step N`
            // (MTLTessellationFactorStepFunction), `maxfactor N`, `clear R G B A`, `coverage` (print the target as a mask: every pixel the draw changed becomes ff ff ff ff,
            // since which vertex of a tessellated triangle provokes a flat varying is left to the tessellator). Prints the target and the factor buffer.
            let kf = try fn(try lib(head[3]), head[4]), vf = try fn(try lib(head[5]), head[6]), ff = try fn(try lib(head[7]), head[8])
            let w = Int(head[10])!, h = Int(head[11])!, pf = MTLPixelFormat(rawValue: UInt(head[12])!)!
            guard let tf = body.first(where: { $0[0] == "tessfactors" && $0.count >= 4 }) else { fail(id, "tess case without tessfactors"); return }
            var edge = Float(tf[1])!, inside = Float(tf[2])!; let patches = Int(tf[3])!
            let ncp = vf.patchControlPointCount, fsize = vf.patchType == .quad ? 12 : 8
            let cps = body.filter { $0[0] == "cp" && $0.count >= 5 }.flatMap { $0[1...4].map { Float($0)! } }
            guard ncp > 0, cps.count == 4 * ncp * patches else { fail(id, "tess case needs \(ncp) control points per patch for \(patches) patches, has \(cps.count / 4)"); return }
            let factors = dev.makeBuffer(length: fsize * patches, options: .storageModeShared)!
            let cpb = cps.withUnsafeBytes { dev.makeBuffer(bytes: $0.baseAddress!, length: $0.count, options: .storageModeShared)! }
            let num = { (k: String, d: Int) in body.first { $0[0] == k && $0.count >= 2 }.map { Int($0[1])! } ?? d }
            let clear = body.first { $0[0] == "clear" && $0.count >= 5 }.map { $0[1...4].map { Double($0)! } } ?? [0, 0, 0, 1]
            guard pf == .rgba8Unorm || !body.contains(where: { $0[0] == "coverage" }) else { fail(id, "tess coverage needs an rgba8Unorm target"); return }
            let kpso = try dev.makeComputePipelineState(function: kf)
            let pd = MTLRenderPipelineDescriptor(); pd.vertexFunction = vf; pd.fragmentFunction = ff; pd.colorAttachments[0].pixelFormat = pf
            let vd = MTLVertexDescriptor(); vd.attributes[0].format = .float4; vd.attributes[0].offset = 0; vd.attributes[0].bufferIndex = 0
            vd.layouts[0].stride = 16; vd.layouts[0].stepFunction = .perPatchControlPoint; pd.vertexDescriptor = vd
            pd.tessellationPartitionMode = MTLTessellationPartitionMode(rawValue: UInt(num("partition", 0)))!
            pd.tessellationOutputWindingOrder = MTLWinding(rawValue: UInt(num("winding", 0)))!
            pd.tessellationFactorStepFunction = MTLTessellationFactorStepFunction(rawValue: UInt(num("step", 1)))!
            pd.maxTessellationFactor = num("maxfactor", 16)
            let pso = try dev.makeRenderPipelineState(descriptor: pd)
            let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: pf, width: w, height: h, mipmapped: false); td.usage = [.renderTarget, .shaderRead]; td.storageMode = .shared
            let target = dev.makeTexture(descriptor: td)!
            let rp = MTLRenderPassDescriptor()
            rp.colorAttachments[0].texture = target; rp.colorAttachments[0].loadAction = .clear; rp.colorAttachments[0].storeAction = .store
            rp.colorAttachments[0].clearColor = MTLClearColor(red: clear[0], green: clear[1], blue: clear[2], alpha: clear[3])
            if run(id, { cb in
                let k = cb.makeComputeCommandEncoder()!
                k.setComputePipelineState(kpso)
                k.setBytes(&edge, length: 4, index: 0); k.setBytes(&inside, length: 4, index: 1); k.setBuffer(factors, offset: 0, index: 2)
                k.dispatchThreadgroups(MTLSize(width: patches, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: 1, height: 1, depth: 1))
                k.endEncoding()
                let e = cb.makeRenderCommandEncoder(descriptor: rp)!
                e.setRenderPipelineState(pso)
                e.setVertexBuffer(cpb, offset: 0, index: 0)
                e.setTessellationFactorBuffer(factors, offset: 0, instanceStride: 0)
                e.drawPatches(numberOfPatchControlPoints: ncp, patchStart: 0, patchCount: patches, patchIndexBuffer: nil, patchIndexBufferOffset: 0, instanceCount: 1, baseInstance: 0)
                e.endEncoding()
            }) {
                var px = texBytes(target)
                if body.contains(where: { $0[0] == "coverage" }) {
                    let bg = clear.map { UInt8(($0 * 255).rounded()) }   // rgba8Unorm (checked above)
                    for i in 0..<px.count / 4 where Array(px[4 * i..<4 * i + 4]) != bg { for j in 0..<4 { px[4 * i + j] = 0xff } }
                }
                px.withUnsafeBytes { emit("\(id).target", $0.baseAddress!, px.count) }
                emit("\(id).factors", factors.contents(), fsize * patches)
            }
        } else {
            // case ID render VLIB VFN FLIB FFN target W H FORMAT
            let vf = try fn(try lib(head[3]), head[4]), ff = try fn(try lib(head[5]), head[6], body)
            let w = Int(head[8])!, h = Int(head[9])!, pf = MTLPixelFormat(rawValue: UInt(head[10])!)!
            let pd = MTLRenderPipelineDescriptor(); pd.vertexFunction = vf; pd.fragmentFunction = ff; pd.colorAttachments[0].pixelFormat = pf
            // state lines: `blend SRC DST OP SRCA DSTA OPA MASK` (Metal raw values), `blendcolor R G B A`, `clear R G B A`, `depth COMPARE WRITE CLEAR` (a depth32Float attachment)
            let blend = body.first { $0[0] == "blend" && $0.count >= 8 }.map { $0[1...7].map { UInt($0)! } }
            let blendColor = body.first { $0[0] == "blendcolor" && $0.count >= 5 }.map { $0[1...4].map { Float($0)! } }
            let clear = body.first { $0[0] == "clear" && $0.count >= 5 }.map { $0[1...4].map { Double($0)! } } ?? [0, 0, 0, 0]
            let depth = body.first { $0[0] == "depth" && $0.count >= 4 }
            // `vattr LOCATION FORMAT OFFSET`, `vlayout BUFFER STRIDE`: a vertex descriptor; `prim N`: an MTLPrimitiveType other than a triangle strip
            if let l = body.first(where: { $0[0] == "vlayout" }) {
                let vd = MTLVertexDescriptor(), bi = Int(l[1])!
                vd.layouts[bi].stride = Int(l[2])!
                for a in body where a[0] == "vattr" {
                    let at = vd.attributes[Int(a[1])!]!
                    at.format = MTLVertexFormat(rawValue: UInt(a[2])!)!; at.offset = Int(a[3])!; at.bufferIndex = bi
                }
                pd.vertexDescriptor = vd
            }
            let prim = body.first { $0[0] == "prim" }.map { MTLPrimitiveType(rawValue: UInt($0[1])!)! } ?? .triangleStrip
            // 10.INIX-719: `msaa N`, the pass draws into an N-sample texture resolved into the target; with `depth` the depth attachment has N samples too, and `depthresolve F`
            // resolves it (MTLMultisampleDepthResolveFilter F) into a depth32Float texture printed as `.depth`
            let msaa = body.first { $0[0] == "msaa" && $0.count >= 2 }.map { Int($0[1])! } ?? 1
            let depthResolve = body.first { $0[0] == "depthresolve" && $0.count >= 2 }.map { UInt($0[1])! }
            if msaa > 1 { pd.rasterSampleCount = msaa }
            // 10.INIX-719: `mrt N`, colour attachments 1 to N-1 of the target's format, cleared as it is, printed as `.targetK`
            let mrt = body.first { $0[0] == "mrt" && $0.count >= 2 }.map { Int($0[1])! } ?? 1
            for k in 1..<max(mrt, 1) { pd.colorAttachments[k].pixelFormat = pf }
            if let b = blend {
                let a = pd.colorAttachments[0]!
                a.isBlendingEnabled = true; a.sourceRGBBlendFactor = MTLBlendFactor(rawValue: b[0])!; a.destinationRGBBlendFactor = MTLBlendFactor(rawValue: b[1])!
                a.rgbBlendOperation = MTLBlendOperation(rawValue: b[2])!; a.sourceAlphaBlendFactor = MTLBlendFactor(rawValue: b[3])!; a.destinationAlphaBlendFactor = MTLBlendFactor(rawValue: b[4])!
                a.alphaBlendOperation = MTLBlendOperation(rawValue: b[5])!; a.writeMask = MTLColorWriteMask(rawValue: b[6])
            }
            var ds: MTLDepthStencilState? = nil, depthTex: MTLTexture? = nil
            if let z = depth {
                pd.depthAttachmentPixelFormat = .depth32Float
                let dd = MTLDepthStencilDescriptor(); dd.depthCompareFunction = MTLCompareFunction(rawValue: UInt(z[1])!)!; dd.isDepthWriteEnabled = z[2] == "1"
                ds = dev.makeDepthStencilState(descriptor: dd)
                let zt = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .depth32Float, width: Int(head[8])!, height: Int(head[9])!, mipmapped: false)
                zt.usage = [.renderTarget]; zt.storageMode = .private
                if msaa > 1 { zt.textureType = .type2DMultisample; zt.sampleCount = msaa }
                depthTex = dev.makeTexture(descriptor: zt)
            }
            let pso = try dev.makeRenderPipelineState(descriptor: pd)
            let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: pf, width: w, height: h, mipmapped: false); td.usage = [.renderTarget, .shaderRead]; td.storageMode = .shared
            let target = dev.makeTexture(descriptor: td)!
            let rp = MTLRenderPassDescriptor()
            rp.colorAttachments[0].texture = target; rp.colorAttachments[0].loadAction = .clear; rp.colorAttachments[0].storeAction = .store
            rp.colorAttachments[0].clearColor = MTLClearColor(red: clear[0], green: clear[1], blue: clear[2], alpha: clear[3])
            if msaa > 1 {
                let md = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: pf, width: w, height: h, mipmapped: false)
                md.textureType = .type2DMultisample; md.sampleCount = msaa; md.usage = [.renderTarget]; md.storageMode = .private
                guard let mt = dev.makeTexture(descriptor: md) else { fail(id, "no \(msaa)-sample texture"); return }
                rp.colorAttachments[0].texture = mt; rp.colorAttachments[0].resolveTexture = target; rp.colorAttachments[0].storeAction = .multisampleResolve
            }
            var extra: [MTLTexture] = []
            for k in 1..<max(mrt, 1) {
                let x = dev.makeTexture(descriptor: td)!; extra.append(x)
                rp.colorAttachments[k].texture = x; rp.colorAttachments[k].loadAction = .clear; rp.colorAttachments[k].storeAction = .store
                rp.colorAttachments[k].clearColor = MTLClearColor(red: clear[0], green: clear[1], blue: clear[2], alpha: clear[3])
            }
            var depthOut: MTLTexture? = nil
            if let z = depth, let zt = depthTex {
                rp.depthAttachment.texture = zt; rp.depthAttachment.loadAction = .clear; rp.depthAttachment.storeAction = .dontCare; rp.depthAttachment.clearDepth = Double(z[3])!
                if let f = depthResolve, msaa > 1 {
                    let rd = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .depth32Float, width: w, height: h, mipmapped: false); rd.usage = [.renderTarget]; rd.storageMode = .private
                    depthOut = dev.makeTexture(descriptor: rd)
                    rp.depthAttachment.resolveTexture = depthOut; rp.depthAttachment.storeAction = .multisampleResolve
                    rp.depthAttachment.depthResolveFilter = MTLMultisampleDepthResolveFilter(rawValue: f)!
                }
            }
            if run(id, { cb in
                let e = cb.makeRenderCommandEncoder(descriptor: rp)!
                e.setRenderPipelineState(pso)
                if let s = ds { e.setDepthStencilState(s) }
                if let c = blendColor { e.setBlendColor(red: c[0], green: c[1], blue: c[2], alpha: c[3]) }
                for r in res {
                    if r.stage == "v" {
                        if let b = r.buf { e.setVertexBuffer(b, offset: 0, index: r.slot) }
                        if let x = r.tex { e.setVertexTexture(x, index: r.slot) }
                        if let s = r.smp { e.setVertexSamplerState(s, index: r.slot) }
                    } else {
                        if let b = r.buf { e.setFragmentBuffer(b, offset: 0, index: r.slot) }
                        if let x = r.tex { e.setFragmentTexture(x, index: r.slot) }
                        if let s = r.smp { e.setFragmentSamplerState(s, index: r.slot) }
                    }
                }
                if let ib = indirectArgs(body, [4, 1, 0, 0]) { e.drawPrimitives(type: prim, indirectBuffer: ib, indirectBufferOffset: 0) }
                else { e.drawPrimitives(type: prim, vertexStart: 0, vertexCount: 4) }
                e.endEncoding()
            }) {
                let px = texBytes(target); px.withUnsafeBytes { emit("\(id).target", $0.baseAddress!, px.count) }
                for (k, x) in extra.enumerated() { let q = texBytes(x); q.withUnsafeBytes { emit("\(id).target\(k + 1)", $0.baseAddress!, q.count) } }
                if let dz = depthOut {   // a private texture: through a blit
                    let b = dev.makeBuffer(length: w * h * 4, options: .storageModeShared)!
                    if run(id, { cb in
                        let e = cb.makeBlitCommandEncoder()!
                        e.copy(from: dz, sourceSlice: 0, sourceLevel: 0, sourceOrigin: MTLOrigin(x: 0, y: 0, z: 0), sourceSize: MTLSize(width: w, height: h, depth: 1), to: b,
                               destinationOffset: 0, destinationBytesPerRow: w * 4, destinationBytesPerImage: w * h * 4)
                        e.endEncoding()
                    }) { emit("\(id).depth", b.contents(), w * h * 4) }
                }
                dump(id, res)
            }
        }
    } catch { fail(id, "\(error)") }
}

let lines = (try? String(contentsOfFile: args[1], encoding: .utf8))?.split(separator: "\n").map(String.init) ?? []
var index = 0, head: [String]? = nil, body: [[String]] = []
for line in lines {
    let w = line.split(separator: " ", omittingEmptySubsequences: true).map { String($0).removingPercentEncoding ?? String($0) }   // the plan writes spaces in names as %20
    if w.isEmpty || w[0].hasPrefix("#") { continue }
    if w[0] == "skip" { if index >= first && index - first < count { print("SKIP \(w[1]) \(w.dropFirst(2).joined(separator: " "))") }; continue }
    if w[0] == "case" { head = w; body = []; continue }
    if w[0] == "end", let h = head {
        if index >= first && index - first < count { runCase(h, body) }
        index += 1; head = nil; continue
    }
    body.append(w)
}
print("SUMMARY \(cases) cases \(errors) errors")
