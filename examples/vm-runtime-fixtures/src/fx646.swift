// 4.INIX-646: run examples/vm-runtime-fixtures/src/fx646.metal over every float input and measure each function against the correctly rounded value.
//   fx646 LIB [chunks [refEvery [start]]]   chunks of 2^22 inputs (default 1024, the whole range; fewer for a quick look; start: a contiguous slice)
// Built on the Mac against Apple's Metal (scripts/metal-linux/capture646.sh) and on Linux against the shim (scripts/metal-linux/runtime/build.sh), so both sides print the same lines:
//   HOST, STAT (counts by distance from the correctly rounded result), BINADE (the same by input binade, where not equal), EXACT (largest error in ULP of the exact value),
//   SAME (a candidate lowering against its function, bit for bit), PRED (a mantissa-table model against the function), HASH (the raw output bits per 2^26 inputs) and,
//   on the Mac, DUMP (the difference from the correctly rounded result over a few binades, as zlib-compressed signed bytes in base64).
import Foundation
import Metal
#if canImport(Compression)
import Compression
#endif

setvbuf(stdout, nil, _IOLBF, 0)
let args = CommandLine.arguments
guard args.count >= 2, let dev = MTLCreateSystemDefaultDevice(), let queue = dev.makeCommandQueue() else { print("usage: fx646 LIB [chunks]"); exit(0) }
let lib: MTLLibrary
do { lib = try dev.makeLibrary(URL: URL(fileURLWithPath: args[1])) } catch { print("ERROR library \(error)"); exit(0) }
let nChunks = args.count > 2 ? Int(args[2])! : 1024
let refEvery = args.count > 3 ? Int(args[3])! : 1   // measure against the correctly rounded value on every refEvery-th chunk only (the rest: hashes, SAME and PRED)
let start = args.count > 4 ? Int(args[4]) : nil   // run chunks start ..< start + chunks of the range, so several Mac jobs can share it
let CH = 1 << 22
print("HOST \(dev.name) chunks=\(nChunks) cpus=\(ProcessInfo.processInfo.activeProcessorCount)")

var pipes: [String: MTLComputePipelineState] = [:]
func tryPipe(_ n: String) -> MTLComputePipelineState? {
    if let p = pipes[n] { return p }
    guard let f = lib.makeFunction(name: n) else { print("MISSING \(n) not in the library"); return nil }
    do { let p = try dev.makeComputePipelineState(function: f); pipes[n] = p; return p } catch { print("MISSING \(n) \(error)"); return nil }
}
func pipe(_ n: String) -> MTLComputePipelineState { tryPipe(n)! }

// sinpi and cospi in double: the reduction to [-1, 1] is exact for a float argument
func rsinpi(_ x: Double) -> Double { if !x.isFinite { return .nan }; let r = x - 2 * (x / 2).rounded(); return r == 0 ? x * 0 : sin(Double.pi * r) }
func rcospi(_ x: Double) -> Double { if !x.isFinite { return .nan }; let r = x - 2 * (x / 2).rounded(); return abs(r) == 0.5 ? 0 : cos(Double.pi * r) }

// The correctly rounded references, by code (the order of refNames)
let refNames = ["u_rcp", "u_divk", "u_exp", "u_exp2", "u_log", "u_log2", "u_sqrt", "u_rsqrt", "u_sin", "u_cos", "u_tan", "u_sinpi", "u_cospi"]
@inline(__always) func refEval(_ c: Int, _ x: Double) -> Double {
    switch c {
    case 0, 1: return 1 / x
    case 2: return exp(x)
    case 3: return exp2(x)
    case 4: return log(x)
    case 5: return log2(x)
    case 6: return sqrt(x)
    case 7: return 1 / sqrt(x)
    case 8: return sin(x)
    case 9: return cos(x)
    case 10: return tan(x)
    case 11: return rsinpi(x)
    default: return rcospi(x)
    }
}
struct Fn { let name: String; let k: SIMD4<Float>; let ref: ((Double) -> Double)? }
let LOG2E = Float(1.4426950408889634), LOG2E_LO = Float(1.4426950408889634 - Double(Float(1.4426950408889634)))
let allUnary: [Fn] = [
    Fn(name: "u_rcp", k: .zero, ref: { 1 / $0 }), Fn(name: "u_divk", k: SIMD4(1, 0, 0, 0), ref: { 1 / $0 }),
    Fn(name: "u_exp", k: .zero, ref: { exp($0) }), Fn(name: "u_exp2", k: .zero, ref: { exp2($0) }),
    Fn(name: "u_log", k: .zero, ref: { log($0) }), Fn(name: "u_log2", k: .zero, ref: { log2($0) }),
    Fn(name: "u_sqrt", k: .zero, ref: { sqrt($0) }), Fn(name: "u_rsqrt", k: .zero, ref: { 1 / sqrt($0) }),
    Fn(name: "u_sin", k: .zero, ref: { sin($0) }), Fn(name: "u_cos", k: .zero, ref: { cos($0) }), Fn(name: "u_tan", k: .zero, ref: { tan($0) }),
    Fn(name: "u_sinpi", k: .zero, ref: rsinpi), Fn(name: "u_cospi", k: .zero, ref: rcospi),
    Fn(name: "c_exp_a", k: SIMD4(LOG2E, 0, 0, 0), ref: nil), Fn(name: "c_exp_b", k: SIMD4(LOG2E, LOG2E_LO, 0, 0), ref: nil),
    Fn(name: "c_log_a", k: SIMD4(Float(0.6931471805599453), 0, 0, 0), ref: nil), Fn(name: "c_sqrt_a", k: .zero, ref: nil),
    Fn(name: "c_sin_a", k: SIMD4(Float(1 / Double.pi), 0, 0, 0), ref: nil), Fn(name: "c_cos_a", k: SIMD4(Float(1 / Double.pi), 0, 0, 0), ref: nil),
    Fn(name: "c_tan_a", k: SIMD4(0, 1, 0, 0), ref: nil),
]
let unary = allUnary.filter { tryPipe($0.name) != nil }
let idx = Dictionary(uniqueKeysWithValues: unary.enumerated().map { ($1.name, $0) })
let same: [(String, String)] = [(String, String)]([("u_rcp", "u_divk"), ("u_exp", "c_exp_a"), ("u_exp", "c_exp_b"), ("u_log", "c_log_a"), ("u_sqrt", "c_sqrt_a"),
                                ("u_sin", "c_sin_a"), ("u_cos", "c_cos_a"), ("u_tan", "c_tan_a")]).filter { idx[$0.0] != nil && idx[$0.1] != nil }

func run(_ name: String, _ k: SIMD4<Float>, base: UInt32, count: Int, into buf: MTLBuffer, cb: MTLCommandBuffer) {
    let e = cb.makeComputeCommandEncoder()!
    e.setComputePipelineState(pipe(name)); e.setBuffer(buf, offset: 0, index: 0)
    var b = base, kk = k
    e.setBytes(&b, length: 4, index: 1); e.setBytes(&kk, length: 16, index: 2)
    e.dispatchThreads(MTLSize(width: count, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: 256, height: 1, depth: 1))
    e.endEncoding()
}
func runOne(_ name: String, _ k: SIMD4<Float>, base: UInt32, count: Int) -> [UInt32] {
    let buf = dev.makeBuffer(length: count * 4, options: .storageModeShared)!
    let cb = queue.makeCommandBuffer()!; run(name, k, base: base, count: count, into: buf, cb: cb); cb.commit(); cb.waitUntilCompleted()
    let p = buf.contents().bindMemory(to: UInt32.self, capacity: count)
    return Array(UnsafeBufferPointer(start: p, count: count))
}

// Distance categories. 0 equal bits, 1 +1 ULP, 2 -1, 3 +2, 4 -2, 5 3..15, 6 16 or more, 7 a subnormal input or result is involved, 8 both NaN with other bits,
// 9 other special (NaN, infinity or zero against something else, or the sign).
let NC = 10
func category(_ g: UInt32, _ r: UInt32, _ x: Float, _ exact: Double) -> (Int, Int64) {
    if g == r { return (0, 0) }
    let gf = Float(bitPattern: g), rf = Float(bitPattern: r)
    if gf.isNaN && rf.isNaN { return (8, 0) }
    if x.isSubnormal || rf.isSubnormal || gf.isSubnormal || (exact != 0 && abs(exact) < Double(Float.leastNormalMagnitude)) { return (7, 0) }
    if gf.isNaN || rf.isNaN || gf.isInfinite != rf.isInfinite || (g >> 31) != (r >> 31) { return (9, 0) }
    let d = Int64(g & 0x7FFF_FFFF) - Int64(r & 0x7FFF_FFFF)
    switch d { case 1: return (1, d); case -1: return (2, d); case 2: return (3, d); case -2: return (4, d); case -15...15: return (5, d); default: return (6, d) }
}
func refBits(_ f: (Double) -> Double, _ x: Float) -> (UInt32, Double) {
    let e = f(Double(x)); return (Float(e).bitPattern, e)
}
@inline(__always) func mix(_ h: UInt64, _ v: UInt64) -> UInt64 { (h ^ v) &* 0x100000001B3 }

final class Stat {
    var cat = [Int](repeating: 0, count: NC), bin = [Int](repeating: 0, count: 512 * NC), maxd: Int64 = 0
    var maxExact = 0.0, maxExactX: UInt32 = 0
    func merge(_ o: Stat) {
        for i in 0..<NC { cat[i] += o.cat[i] }; for i in 0..<(512 * NC) { bin[i] += o.bin[i] }
        maxd = max(maxd, o.maxd); if o.maxExact > maxExact { maxExact = o.maxExact; maxExactX = o.maxExactX }
    }
}
final class Mis { var n = 0, ex: [String] = [], bin = [Int](repeating: 0, count: 512)
    func merge(_ o: Mis) { n += o.n; for e in o.ex where ex.count < 8 { ex.append(e) }; for i in 0..<512 { bin[i] += o.bin[i] } }
}
func hex(_ v: UInt32) -> String { String(format: "%08x", v) }

// Mantissa tables over one or two input binades, and the models they give. x = 2^e * 1.m.
let T_rcp = runOne("u_rcp", .zero, base: 0x3F80_0000, count: 1 << 23)
let T_rsqrt = runOne("u_rsqrt", .zero, base: 0x3F80_0000, count: 1 << 24)
let T_sqrt = runOne("u_sqrt", .zero, base: 0x3F80_0000, count: 1 << 24)
let T_exp2 = runOne("u_exp2", .zero, base: 0x3F80_0000, count: 1 << 23)
func adjust(_ t: UInt32, _ de: Int) -> UInt32? { let e = Int((t >> 23) & 0xFF) + de; return (1...254).contains(e) ? (t & 0x807F_FFFF) | (UInt32(e) << 23) : nil }
func normalIn(_ b: UInt32) -> Bool { let e = (b >> 23) & 0xFF; return e != 0 && e != 255 }
let models: [(String, String, (UInt32) -> UInt32?)] = [(String, String, (UInt32) -> UInt32?)]([
    ("rcp", "u_rcp", { b in guard normalIn(b) else { return nil }; let e = Int((b >> 23) & 0xFF) - 127
        return adjust(T_rcp[Int(b & 0x7F_FFFF)], -e).map { $0 | (b & 0x8000_0000) } }),
    ("rsqrt", "u_rsqrt", { b in guard normalIn(b), b >> 31 == 0 else { return nil }; let e = Int((b >> 23) & 0xFF) - 127, p = e & 1
        return adjust(T_rsqrt[(p << 23) | Int(b & 0x7F_FFFF)], -((e - p) >> 1)) }),
    ("sqrt", "u_sqrt", { b in guard normalIn(b), b >> 31 == 0 else { return nil }; let e = Int((b >> 23) & 0xFF) - 127, p = e & 1
        return adjust(T_sqrt[(p << 23) | Int(b & 0x7F_FFFF)], (e - p) >> 1) }),
    ("exp2", "u_exp2", { b in let x = Float(bitPattern: b); guard x.isFinite, abs(x) >= 1, abs(x) < 128 else { return nil }
        let n = x.rounded(.down), f = x - n, k = Int(f * 8388608); guard Float(k) == f * 8388608 else { return nil }
        return adjust(T_exp2[k], Int(n) - 1) }),
]).filter { idx[$0.1] != nil }

// Dumps: (function, first input bits, count)
let dumps: [(String, UInt32, Int)] = [
    ("u_rcp", 0x3F80_0000, 1 << 23), ("u_rsqrt", 0x3F80_0000, 1 << 24), ("u_sqrt", 0x3F80_0000, 1 << 24),
    ("u_exp2", 0x3F80_0000, 1 << 23), ("u_exp2", 0x3F00_0000, 1 << 23), ("u_exp2", 0x3E80_0000, 1 << 23), ("u_exp2", 0x3C00_0000, 1 << 23),
    ("u_exp2", 0xBF00_0000, 1 << 23), ("u_exp2", 0xBF80_0000, 1 << 23),
    ("u_log2", 0x3F80_0000, 1 << 23), ("u_log2", 0x4000_0000, 1 << 23), ("u_log2", 0x3F00_0000, 1 << 23), ("u_log2", 0x4B00_0000, 1 << 23),
    ("u_log2", 0x3E80_0000, 1 << 23), ("u_log2", 0x3E00_0000, 1 << 23), ("u_log2", 0x0400_0000, 1 << 23), ("u_log2", 0x0080_0000, 1 << 23),
    ("u_sinpi", 0x3E80_0000, 1 << 23), ("u_sinpi", 0x3E00_0000, 1 << 23), ("u_cospi", 0x3E80_0000, 1 << 23),
    ("u_sin", 0x3E80_0000, 1 << 23), ("u_sin", 0x3F80_0000, 1 << 23), ("u_sin", 0x4080_0000, 1 << 23),
]
let rawDir = ProcessInfo.processInfo.environment["INIX_646_RAW"]   // also write each dump uncompressed, as DIR/<function>-<first input>.i8
// FX646_DUMP_STRIDE (default 64): every n-th input of each dump, so the log stays small; FX646_DUMP_ONLY: a comma-separated list of functions to dump (stride 1 gives a whole table).
let env = ProcessInfo.processInfo.environment
let dStride = max(1, Int(env["FX646_DUMP_STRIDE"] ?? "") ?? 64), dOnly = env["FX646_DUMP_ONLY"].map { Set($0.split(separator: ",").map(String.init)) }
for (n, base, full) in dumps where idx[n] != nil && (dOnly == nil || dOnly!.contains(n)) && (start ?? 0) == 0 {
    let g = runOne(n, unary[idx[n]!].k, base: base, count: full); let f = unary[idx[n]!].ref!
    let count = full / dStride
    var d = [Int8](repeating: 0, count: count)
    for i in 0..<count { let (r, _) = refBits(f, Float(bitPattern: base &+ UInt32(i * dStride))); let v = Int64(g[i * dStride]) - Int64(r); d[i] = Int8(clamping: v) }
    if let dir = rawDir { d.withUnsafeBytes { try? Data($0).write(to: URL(fileURLWithPath: "\(dir)/\(n)-\(hex(base)).i8")) } }
#if canImport(Compression)
    let cap = count + 4096; let dst = UnsafeMutablePointer<UInt8>.allocate(capacity: cap)
    let m = d.withUnsafeBytes { compression_encode_buffer(dst, cap, $0.bindMemory(to: UInt8.self).baseAddress!, count, nil, COMPRESSION_ZLIB) }
    let s = Data(bytes: dst, count: m).base64EncodedString(); dst.deallocate()
    let parts = (s.count + 3999) / 4000; var at = s.startIndex
    for p in 0..<parts { let to = s.index(at, offsetBy: 4000, limitedBy: s.endIndex) ?? s.endIndex; print("DUMP \(n) \(hex(base)) \(count) \(dStride) \(p)/\(parts) \(s[at..<to])"); at = to }
#endif
}

var stats = unary.map { _ in Stat() }
var mis = same.map { _ in Mis() }, pmis = models.map { _ in Mis() }, ptested = [Int](repeating: 0, count: models.count)
var hashes = unary.map { _ in [UInt64]() }, ghash = unary.map { _ in UInt64(0xcbf29ce484222325) }
let refCode = unary.map { f in refNames.firstIndex(of: f.name) ?? -1 }
let sameIdx = same.map { (idx[$0.0]!, idx[$0.1]!) }, modelIdx = models.map { idx[$0.1]! }, refs = unary.map { $0.ref }
let bufs = unary.map { _ in dev.makeBuffer(length: CH * 4, options: .storageModeShared)! }
let lock = NSLock()
let t0 = Date(); var gpuTime = 0.0
for c in 0..<nChunks {
    let base = UInt32(truncatingIfNeeded: (start.map { $0 + c } ?? c * 1024 / nChunks) * CH)   // without start, a quick run samples chunks spread over the range
    let cb = queue.makeCommandBuffer()!
    for (j, f) in unary.enumerated() { run(f.name, f.k, base: base, count: CH, into: bufs[j], cb: cb) }
    let tg = Date(); cb.commit(); cb.waitUntilCompleted(); gpuTime += Date().timeIntervalSince(tg)
    let out = bufs.map { UnsafePointer($0.contents().bindMemory(to: UInt32.self, capacity: CH)) }
    let NB = 64, BS = CH / NB
    var bh = [[UInt64]](repeating: [UInt64](repeating: 0, count: NB), count: unary.count)
    let doRef = c % refEvery == 0
    DispatchQueue.concurrentPerform(iterations: NB) { blk in
        let lo = blk * BS, hi = lo + BS
        let cnt = UnsafeMutablePointer<Int>.allocate(capacity: unary.count * 512 * NC); cnt.initialize(repeating: 0, count: unary.count * 512 * NC)
        defer { cnt.deallocate() }
        var lmaxd = [Int64](repeating: 0, count: unary.count), lex = [Double](repeating: 0, count: unary.count), lexx = [UInt32](repeating: 0, count: unary.count)
        let lm = same.map { _ in Mis() }, lp = models.map { _ in Mis() }; var lt = [Int](repeating: 0, count: models.count)
        var lh = [UInt64](repeating: 0xcbf29ce484222325, count: unary.count)
        for j in 0..<unary.count {
            let o = out[j]; var h = UInt64(0xcbf29ce484222325)
            for i in lo..<hi { h = mix(h, UInt64(o[i])) }
            lh[j] = h
            let code = refCode[j]; if code < 0 || !doRef { continue }
            let cj = cnt + j * 512 * NC; var md: Int64 = 0, mx = 0.0, mxx: UInt32 = 0
            for i in lo..<hi {
                let xb = base &+ UInt32(i), x = Float(bitPattern: xb), g = o[i]
                let e = refEval(code, Double(x)), r = Float(e).bitPattern
                if g == r { cj[Int(xb >> 23) * NC] += 1; continue }
                let (k, d) = category(g, r, x, e)
                cj[Int(xb >> 23) * NC + k] += 1; if abs(d) > md { md = abs(d) }
                let gf = Float(bitPattern: g), ae = abs(e)
                if gf.isNormal && ae >= Double(Float.leastNormalMagnitude) && ae <= Double(Float.greatestFiniteMagnitude) {
                    let err = abs(Double(gf) - e) / Double(Float(e).ulp)
                    if err > mx { mx = err; mxx = xb }
                }
            }
            lmaxd[j] = md; lex[j] = mx; lexx[j] = mxx
        }
        let mb = UnsafeMutablePointer<Int>.allocate(capacity: 512); defer { mb.deallocate() }
        for (s, (a, b)) in sameIdx.enumerated() {
            let oa = out[a], ob = out[b]; var n = 0; var ex: [String] = []; mb.initialize(repeating: 0, count: 512)
            for i in lo..<hi {
                let ga = oa[i], gb = ob[i]
                if ga != gb && !((ga & 0x7FFF_FFFF) > 0x7F80_0000 && (gb & 0x7FFF_FFFF) > 0x7F80_0000) {
                    let xb = base &+ UInt32(i); n += 1; mb[Int(xb >> 23)] += 1; if ex.count < 8 { ex.append("\(hex(xb)):\(hex(ga)):\(hex(gb))") }
                }
            }
            lm[s].n = n; lm[s].ex = ex; for q in 0..<512 { lm[s].bin[q] = mb[q] }
        }
        for (s, (_, _, model)) in models.enumerated() {
            let o = out[modelIdx[s]]; var n = 0, t = 0; var ex: [String] = []; mb.initialize(repeating: 0, count: 512)
            for i in lo..<hi {
                let xb = base &+ UInt32(i)
                guard let p = model(xb) else { continue }
                let g = o[i]; guard normalIn(g) else { continue }
                t += 1
                if p != g { n += 1; mb[Int(xb >> 23)] += 1; if ex.count < 8 { ex.append("\(hex(xb)):\(hex(g)):\(hex(p))") } }
            }
            lp[s].n = n; lp[s].ex = ex; lt[s] = t; for q in 0..<512 { lp[s].bin[q] = mb[q] }
        }
        lock.lock()
        for j in 0..<unary.count {
            let st = stats[j], cj = cnt + j * 512 * NC
            for b in 0..<512 { for k in 0..<NC { let v = cj[b * NC + k]; if v != 0 { st.cat[k] += v; if k != 0 { st.bin[b * NC + k] += v } } } }
            st.maxd = max(st.maxd, lmaxd[j]); if lex[j] > st.maxExact { st.maxExact = lex[j]; st.maxExactX = lexx[j] }
            bh[j][blk] = lh[j]
        }
        for s in 0..<same.count { mis[s].merge(lm[s]) }
        for s in 0..<models.count { pmis[s].merge(lp[s]); ptested[s] += lt[s] }
        lock.unlock()
    }
    for j in 0..<unary.count { var h = UInt64(0xcbf29ce484222325); for v in bh[j] { h = mix(h, v) }; ghash[j] = mix(ghash[j], h)
        if c % 16 == 15 || c == nChunks - 1 { hashes[j].append(ghash[j]); ghash[j] = 0xcbf29ce484222325 } }
    if c % 64 == 63 || c == 7 { print("PROGRESS chunk \(c + 1)/\(nChunks) \(Int(Date().timeIntervalSince(t0)))s gpu \(Int(gpuTime))s") }
}

for (j, f) in unary.enumerated() {
    let s = stats[j]
    if f.ref != nil {
        let tot = s.cat.reduce(0, +)
        print("STAT \(f.name) chunks=\((nChunks + refEvery - 1) / refEvery) n=\(tot) eq=\(s.cat[0]) p1=\(s.cat[1]) m1=\(s.cat[2]) p2=\(s.cat[3]) m2=\(s.cat[4]) d3_15=\(s.cat[5]) d16=\(s.cat[6]) sub=\(s.cat[7]) nan=\(s.cat[8]) special=\(s.cat[9]) maxd=\(s.maxd)")
        print("EXACT \(f.name) max=\(String(format: "%.4f", s.maxExact)) at=\(hex(s.maxExactX))")
        var parts: [String] = []
        for b in 0..<512 { let v = (1..<NC).map { s.bin[b * NC + $0] }; if v.contains(where: { $0 != 0 }) { parts.append("\(b):" + v.map(String.init).joined(separator: ",")) } }
        print("BINADE \(f.name) " + parts.joined(separator: " "))
    }
    print("HASH \(f.name) " + hashes[j].map { String(format: "%016llx", $0) }.joined(separator: " "))
}
func bins(_ b: [Int]) -> String { (0..<512).filter { b[$0] != 0 }.map { "\($0):\(b[$0])" }.joined(separator: " ") }
for (s, (a, b)) in same.enumerated() { print("SAME \(a) \(b) mismatches=\(mis[s].n) ex=\(mis[s].ex.joined(separator: ",")) bins=\(bins(mis[s].bin))") }
for (s, (n, _, _)) in models.enumerated() { print("PRED \(n) tested=\(ptested[s]) mismatches=\(pmis[s].n) ex=\(pmis[s].ex.joined(separator: ",")) bins=\(bins(pmis[s].bin))") }

// Binary functions on sampled pairs: bit-uniform, then log-uniform magnitudes in [2^-8, 2^8), then pow's usual range (x in (0, 4), y in (-8, 8)).
var rng: UInt64 = 0x646
func next() -> UInt64 { rng &+= 0x9E3779B97F4A7C15; var z = rng; z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9; z = (z ^ (z >> 27)) &* 0x94D049BB133111EB; return z ^ (z >> 31) }
func unit() -> Double { Double(next() >> 11) / 9007199254740992.0 }
let NP = 1 << 22
let sets: [(String, () -> (Float, Float))] = [
    ("bits", { (Float(bitPattern: UInt32(truncatingIfNeeded: next())), Float(bitPattern: UInt32(truncatingIfNeeded: next()))) }),
    ("log8", { (Float(exp2(unit() * 16 - 8) * (next() & 1 == 0 ? 1 : -1)), Float(exp2(unit() * 16 - 8) * (next() & 1 == 0 ? 1 : -1))) }),
    ("pow", { (Float(unit() * 4), Float(unit() * 16 - 8)) }),
]
func runB(_ name: String, _ a: MTLBuffer, _ b: MTLBuffer) -> [UInt32] {
    let o = dev.makeBuffer(length: NP * 4, options: .storageModeShared)!
    let cb = queue.makeCommandBuffer()!; let e = cb.makeComputeCommandEncoder()!
    e.setComputePipelineState(pipe(name)); e.setBuffer(o, offset: 0, index: 0); e.setBuffer(a, offset: 0, index: 1); e.setBuffer(b, offset: 0, index: 2)
    var k = SIMD4<Float>.zero; e.setBytes(&k, length: 16, index: 3)
    e.dispatchThreads(MTLSize(width: NP, height: 1, depth: 1), threadsPerThreadgroup: MTLSize(width: 256, height: 1, depth: 1)); e.endEncoding()
    cb.commit(); cb.waitUntilCompleted()
    return Array(UnsafeBufferPointer(start: o.contents().bindMemory(to: UInt32.self, capacity: NP), count: NP))
}
for (sn, gen) in sets {
    var xa = [Float](repeating: 0, count: NP), ya = [Float](repeating: 0, count: NP)
    for i in 0..<NP { (xa[i], ya[i]) = gen() }
    let ba = dev.makeBuffer(bytes: xa, length: NP * 4, options: .storageModeShared)!, bb = dev.makeBuffer(bytes: ya, length: NP * 4, options: .storageModeShared)!
    var r: [String: [UInt32]] = [:]
    for n in ["b_div", "b_rcp", "b_pow", "b_powr", "b_fmod", "c_pow_a", "c_fmod_a", "c_fmod_b"] where tryPipe(n) != nil { r[n] = runB(n, ba, bb) }
    guard r["b_rcp"] != nil, tryPipe("b_mul") != nil else { continue }
    let br = dev.makeBuffer(bytes: r["b_rcp"]!, length: NP * 4, options: .storageModeShared)!
    r["b_mul"] = runB("b_mul", ba, br)
    let refs: [(String, (Double, Double) -> Double)] = [("b_div", { $0 / $1 }), ("b_pow", { pow($0, $1) }), ("b_powr", { pow($0, $1) }), ("b_fmod", { fmod($0, $1) }), ("b_mul", { $0 / $1 })]
    for (n, f) in refs where r[n] != nil {
        var cat = [Int](repeating: 0, count: NC); var mx = 0.0
        for i in 0..<NP {
            let e = f(Double(xa[i]), Double(ya[i])); let rb = Float(e).bitPattern; let g = r[n]![i]
            cat[category(g, rb, xa[i].isSubnormal ? xa[i] : ya[i], e).0] += 1
            let gf = Float(bitPattern: g)
            if gf.isNormal && e.isFinite && abs(e) >= Double(Float.leastNormalMagnitude) && abs(e) <= Double(Float.greatestFiniteMagnitude) { mx = max(mx, abs(Double(gf) - e) / Double(Float(e).ulp)) }
        }
        print("BSTAT \(sn) \(n) " + cat.map(String.init).joined(separator: ",") + " exact_max=\(String(format: "%.4f", mx))")
    }
    for (a, b) in [("b_div", "b_mul"), ("b_pow", "c_pow_a"), ("b_pow", "b_powr"), ("b_fmod", "c_fmod_a"), ("b_fmod", "c_fmod_b")] where r[a] != nil && r[b] != nil {
        var n = 0; var ex: [String] = []
        for i in 0..<NP { let ga = r[a]![i], gb = r[b]![i]
            if ga != gb && !(Float(bitPattern: ga).isNaN && Float(bitPattern: gb).isNaN) { n += 1; if ex.count < 8 { ex.append("\(hex(xa[i].bitPattern)),\(hex(ya[i].bitPattern)):\(hex(ga)):\(hex(gb))") } } }
        print("BSAME \(sn) \(a) \(b) mismatches=\(n) ex=\(ex.joined(separator: " "))")
    }
    if let d = rawDir {   // the sampled pairs and every binary result, uncompressed, as DIR/b-<set>-<name>.u32
        xa.withUnsafeBytes { try? Data($0).write(to: URL(fileURLWithPath: "\(d)/b-\(sn)-x.u32")) }; ya.withUnsafeBytes { try? Data($0).write(to: URL(fileURLWithPath: "\(d)/b-\(sn)-y.u32")) }
        for (n, v) in r { v.withUnsafeBytes { try? Data($0).write(to: URL(fileURLWithPath: "\(d)/b-\(sn)-\(n).u32")) } }
    }
    for n in r.keys.sorted() { var h = UInt64(0xcbf29ce484222325); for v in r[n]! { h = mix(h, UInt64(v)) }; print("BHASH \(sn) \(n) \(String(format: "%016llx", h))") }
}
print("DONE \(Int(Date().timeIntervalSince(t0)))s")
