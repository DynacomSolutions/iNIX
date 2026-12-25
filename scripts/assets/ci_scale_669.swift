// 4.INIX-669: black-box probe of the public Core Image filter CILanczosScaleTransform. actool's icns entries for a macOS icon set with missing
// sizes equal this filter's output (round 1, vm_669.sh), so this tool measures the filter's arithmetic from outside: it feeds crafted inputs and
// writes the outputs. Nothing here reads, traces or patches Apple code.
// ci_scale_669 JOBS.tsv, one job per line, tab separated, the first field naming the kind:
//   png  input.png target steps(direct|halve) ctx(gpu|sw) wf(h|f) clamp(0|1) out(rgba8|rgbaf) path
//   raw  input.bin w h infmt(h|f) target wf ctx out(rgba8|rgbaf) path      input: premultiplied linear RGBA, little-endian half or float
//   rawh as raw, but scaled in 2x stages as actool does (10.INIX-683)
//   rows input.bin n k target wf ctx path   each of the k rows of the n x k half image scaled alone as a 1-row image (cols: as a 1-column image); rgbaf
//   colsr input.bin n k target y0 h wf ctx path   as cols, but only the rows y0 ..< y0+h (Core Image y, 0 at the bottom) of the scaled column are rendered
//   mat  n_in n_out wf ctx path    row j of the n_in x n_out matrix: a 1-row image, 1.0 in all channels at column j, scaled to n_out; red channel, float
// target == input size skips the filter (an identity render). Output: rgba8 premultiplied sRGB; rgbaf premultiplied linear (extended linear sRGB).
import Foundation
import CoreImage
import ImageIO
import UniformTypeIdentifiers

let lin = CGColorSpace(name: CGColorSpace.extendedLinearSRGB)!, srgb = CGColorSpace(name: CGColorSpace.sRGB)!
var contexts: [String: CIContext] = [:]
func ctx(_ kind: String, _ wf: String) -> CIContext {
    if let c = contexts[kind + wf] { return c }
    var o: [CIContextOption: Any] = [.workingColorSpace: lin, .cacheIntermediates: false]
    if kind == "sw" { o[.useSoftwareRenderer] = true }
    o[.workingFormat] = (wf == "h" ? CIFormat.RGBAh : CIFormat.RGBAf).rawValue
    let c = CIContext(options: o); contexts[kind + wf] = c; return c
}
func lanczos(_ im: CIImage, _ s: Double) -> CIImage {
    let f = CIFilter(name: "CILanczosScaleTransform")!
    f.setValue(im, forKey: kCIInputImageKey); f.setValue(s, forKey: kCIInputScaleKey); f.setValue(1.0, forKey: kCIInputAspectRatioKey)
    return f.outputImage!
}
func scaled(_ src: CIImage, _ tw: Int, _ th: Int, _ steps: String, _ clamp: Bool) -> CIImage {
    var im = clamp ? src.clampedToExtent() : src
    var size = Double(src.extent.width)
    if steps == "halve" { while size / 2 >= Double(tw) { im = lanczos(im, 0.5); size /= 2 } }
    if size != Double(tw) { im = lanczos(im, Double(tw) / size) }
    return im.cropped(to: CGRect(x: 0, y: 0, width: tw, height: th))
}
func write(_ c: CIContext, _ im: CIImage, _ w: Int, _ h: Int, _ out: String, _ path: String) {
    let r = CGRect(x: 0, y: 0, width: w, height: h)
    if out == "rgba8" {
        var b = [UInt8](repeating: 0, count: w * h * 4)
        c.render(im, toBitmap: &b, rowBytes: w * 4, bounds: r, format: .RGBA8, colorSpace: srgb)
        FileManager.default.createFile(atPath: path, contents: Data(b))
    } else {
        var b = [Float](repeating: 0, count: w * h * 4)
        c.render(im, toBitmap: &b, rowBytes: w * 16, bounds: r, format: .RGBAf, colorSpace: lin)
        FileManager.default.createFile(atPath: path, contents: b.withUnsafeBufferPointer { Data(buffer: $0) })
    }
}

let lines = try! String(contentsOfFile: CommandLine.arguments[1], encoding: .utf8).split(separator: "\n")
var done = 0
for line in lines {
    let p = line.split(separator: "\t").map(String.init)
    switch p.first {
    case "png":
        guard let src = CIImage(contentsOf: URL(fileURLWithPath: p[1])) else { print("ERR read \(p[1])"); continue }
        let t = Int(p[2])!
        write(ctx(p[4], p[5]), scaled(src, t, t, p[3], p[6] == "1"), t, t, p[7], p[8])
    case "raw", "rawh":
        let d = FileManager.default.contents(atPath: p[1])!, w = Int(p[2])!, h = Int(p[3])!, half = p[4] == "h", t = Int(p[5])!
        let src = CIImage(bitmapData: d, bytesPerRow: w * (half ? 8 : 16), size: CGSize(width: w, height: h), format: half ? .RGBAh : .RGBAf, colorSpace: lin)
        let th = h == 1 ? 1 : t
        write(ctx(p[7], p[6]), t == w ? src : scaled(src, t, th, p[0] == "rawh" ? "halve" : "direct", true), t, th, p[8], p[9])
    case "colsr":
        let d = FileManager.default.contents(atPath: p[1])!, n = Int(p[2])!, k = Int(p[3])!, t = Int(p[4])!, y0 = Int(p[5])!, hh = Int(p[6])!, c = ctx(p[8], p[7])
        var all = Data()
        for r in 0..<k {
            let row = d.subdata(in: r * n * 8 ..< (r + 1) * n * 8)
            var im = CIImage(bitmapData: row, bytesPerRow: 8, size: CGSize(width: 1, height: n), format: .RGBAh, colorSpace: lin).clampedToExtent(); var size = Double(n)
            while size / 2 >= Double(t) { im = lanczos(im, 0.5); size /= 2 }
            let rect = CGRect(x: 0, y: y0, width: 1, height: hh)
            var b = [Float](repeating: 0, count: hh * 4)
            c.render(im.cropped(to: rect), toBitmap: &b, rowBytes: 16, bounds: rect, format: .RGBAf, colorSpace: lin)
            all.append(b.withUnsafeBufferPointer { Data(buffer: $0) })
        }
        FileManager.default.createFile(atPath: p[9], contents: all)
    case "rows", "cols":
        let d = FileManager.default.contents(atPath: p[1])!, n = Int(p[2])!, k = Int(p[3])!, t = Int(p[4])!, c = ctx(p[6], p[5]), col = p[0] == "cols"
        var all = Data()
        for r in 0..<k {
            let row = d.subdata(in: r * n * 8 ..< (r + 1) * n * 8)
            let src = CIImage(bitmapData: row, bytesPerRow: col ? 8 : n * 8, size: CGSize(width: col ? 1 : n, height: col ? n : 1), format: .RGBAh, colorSpace: lin)
            var im = src.clampedToExtent(); var size = Double(n)
            while size / 2 >= Double(t) { im = lanczos(im, 0.5); size /= 2 }
            if size != Double(t) { im = lanczos(im, Double(t) / size) }
            let w = col ? 1 : t, h = col ? t : 1, rect = CGRect(x: 0, y: 0, width: w, height: h)
            var b = [Float](repeating: 0, count: t * 4)
            c.render(im.cropped(to: rect), toBitmap: &b, rowBytes: w * 16, bounds: rect, format: .RGBAf, colorSpace: lin)
            all.append(b.withUnsafeBufferPointer { Data(buffer: $0) })
        }
        FileManager.default.createFile(atPath: p[7], contents: all)
    case "mat":
        let n = Int(p[1])!, m = Int(p[2])!, c = ctx(p[4], p[3])
        var all = [Float](); all.reserveCapacity(n * m)
        for j in 0..<n {
            var px = [Float](repeating: 0, count: n * 4); for k in 0..<4 { px[j * 4 + k] = 1 }
            let d = px.withUnsafeBufferPointer { Data(buffer: $0) }
            let src = CIImage(bitmapData: d, bytesPerRow: n * 16, size: CGSize(width: n, height: 1), format: .RGBAf, colorSpace: lin)
            var b = [Float](repeating: 0, count: m * 4)
            c.render(scaled(src, m, 1, "direct", true), toBitmap: &b, rowBytes: m * 16, bounds: CGRect(x: 0, y: 0, width: m, height: 1), format: .RGBAf, colorSpace: lin)
            for i in 0..<m { all.append(b[i * 4]) }
        }
        FileManager.default.createFile(atPath: p[5], contents: all.withUnsafeBufferPointer { Data(buffer: $0) })
    default: continue
    }
    done += 1
}
print("ci_scale done \(done)")
