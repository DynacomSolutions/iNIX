// 4.INIX-626: loads each compiled view nib given on the command line in AppKit and prints, for every push button and text field, its font and
// intrinsic size and the width of its title as an attributed string in that font. Then, for every distinct font found, the advance of each
// character of the repertoire and every pair whose width is not the sum of the two advances. ib-oracle.yml variant metrics626 runs it; the Linux
// table (scripts/ib/font_metrics_626.json.gz) is made from its output by scripts/ib/make_metrics_626.py. Run on the Mac only.
// Lines (tab separated): C nib kind titlehex fontName pointSize iw ih tw   |   F key fontName pointSize ascender descender leading   |
// 1 key cp width   |   2 key cpa cpb (width(ab) - width(a) - width(b))   |   K key cp width (CJK single, system font only)   |   X key cpa cpb delta (CJK sample)
import AppKit

_ = NSApplication.shared
func hex(_ s: String) -> String { s.utf8.map { String(format: "%02x", $0) }.joined() }
func width(_ s: String, _ f: NSFont) -> CGFloat { NSAttributedString(string: s, attributes: [.font: f]).size().width }
func walk(_ v: NSView, _ out: inout [NSView]) { for s in v.subviews { out.append(s); walk(s, &out) } }

var fonts: [String: NSFont] = [:]
var order: [String] = []
for path in CommandLine.arguments.dropFirst() {
    guard let data = try? Data(contentsOf: URL(fileURLWithPath: path)) else { print("E\t\(path)\tunreadable"); continue }
    let nib = NSNib(nibData: data, bundle: nil)
    var top: NSArray?
    guard nib.instantiate(withOwner: nil, topLevelObjects: &top) else { print("E\t\(path)\tinstantiate"); continue }
    var views: [NSView] = []
    for o in (top as? [Any]) ?? [] { if let v = o as? NSView { walk(v, &views) } }
    for v in views {
        var kind = "", title = "", font: NSFont? = nil
        if let b = v as? NSButton { kind = "button"; title = b.title; font = b.font }
        else if let t = v as? NSTextField { kind = "field"; title = t.stringValue; font = t.font }
        guard let f = font else { continue }
        let key = "\(f.fontName)@\(f.pointSize)"
        if fonts[key] == nil { fonts[key] = f; order.append(key) }
        let s = v.intrinsicContentSize
        print("C\t\((path as NSString).lastPathComponent)\t\(kind)\t\(hex(title))\t\(f.fontName)\t\(f.pointSize)\t\(s.width)\t\(s.height)\t\(width(title, f))")
    }
}

func scalars(_ ranges: [ClosedRange<UInt32>]) -> [String] {
    var r: [String] = []
    for range in ranges { for c in range { if let u = UnicodeScalar(c), u.properties.generalCategory != .unassigned, u.properties.generalCategory != .nonspacingMark,
                                               u.properties.generalCategory != .enclosingMark, u.properties.generalCategory != .control { r.append(String(u)) } } }
    return r
}
let rep = scalars([0x20...0x7E, 0xA0...0x17F, 0x370...0x3FF, 0x400...0x45F, 0x2010...0x2027, 0x2030...0x203A, 0x20AC...0x20AC, 0x2122...0x2122])
let cjk = scalars([0x3000...0x30FF, 0x4E00...0x9FFF, 0xAC00...0xD7A3, 0xFF01...0xFF9F])
for key in order {
    let f = fonts[key]!
    print("F\t\(key)\t\(f.fontName)\t\(f.pointSize)\t\(f.ascender)\t\(f.descender)\t\(f.leading)")
    var adv: [String: CGFloat] = [:]
    for a in rep { adv[a] = width(a, f); print("1\t\(key)\t\(a.unicodeScalars.first!.value)\t\(adv[a]!)") }
    for a in rep { for b in rep { let d = width(a + b, f) - adv[a]! - adv[b]!; if abs(d) > 1e-6 { print("2\t\(key)\t\(a.unicodeScalars.first!.value)\t\(b.unicodeScalars.first!.value)\t\(d)") } } }
    if f.fontName == ".AppleSystemUIFont" && f.pointSize == 13 {
        var k: [String: CGFloat] = [:]
        for a in cjk { k[a] = width(a, f); print("K\t\(key)\t\(a.unicodeScalars.first!.value)\t\(k[a]!)") }
        // additivity sample: every CJK character next to each repertoire character, and a stride through CJK pairs
        let both = rep + cjk; var all = adv; for (c, w) in k { all[c] = w }
        for (i, a) in cjk.enumerated() where i % 31 == 0 { for b in rep { for (x, y) in [(a, b), (b, a)] { let d = width(x + y, f) - all[x]! - all[y]!; if abs(d) > 1e-6 { print("X\t\(key)\t\(x.unicodeScalars.first!.value)\t\(y.unicodeScalars.first!.value)\t\(d)") } } } }
        for (i, a) in both.enumerated() where i % 3 == 0 { let b = cjk[(i * 7919) % cjk.count]; let d = width(a + b, f) - all[a]! - all[b]!; if abs(d) > 1e-6 { print("X\t\(key)\t\(a.unicodeScalars.first!.value)\t\(b.unicodeScalars.first!.value)\t\(d)") } }
    }
}
print("done\t\(order.count) fonts")
