// 4.INIX-618: widths of every printable ASCII character and ordered pair in the system font at 13 pt, one line per string in hex of the string then the
// width. ib-oracle.yml prints them; the Linux button width table (scripts/ib/font_widths_618.json) is made from them. Run on the Mac only.
import AppKit
let font = NSFont.systemFont(ofSize: 13)
func width(_ s: String) -> CGFloat { NSAttributedString(string: s, attributes: [.font: font]).size().width }
let cells = NSButtonCell(textCell: "x")
cells.font = font
let cs = (32..<127).map { String(UnicodeScalar($0)!) }
print("font \(font.fontName) \(font.pointSize)")
for a in cs { print("1", Array(a.utf8)[0], width(a)) }
for a in cs { for b in cs { print("2", Array(a.utf8)[0], Array(b.utf8)[0], width(a + b)) } }
