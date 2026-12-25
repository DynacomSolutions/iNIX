import UIKit

// 7.INIX-337: NSTextTable and NSTextTableBlock on watchOS and visionOS through the UIKit Swift module. Compile-only: nothing here has run.
// probe: uikit-nstexttable
func runProbe() async {
    let table = NSTextTable()
    table.numberOfColumns = 2
    table.layoutAlgorithm = .fixed
    let cell = NSTextTableBlock(table: table, startingRow: 0, rowSpan: 1, startingColumn: 0, columnSpan: 1)
    cell.setContentWidth(50, type: .percentage)
    cell.setWidth(2, type: .absolute, for: .border)
    let style = NSMutableParagraphStyle()
    style.textBlocks = [cell]
    let text = NSAttributedString(string: "cell", attributes: [.paragraphStyle: style])
    print(table.numberOfColumns, text.length)
}
