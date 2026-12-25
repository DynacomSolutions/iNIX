import SwiftUI
import UniformTypeIdentifiers
import ShareCore

extension UTType {
    /// Exported in Info.plist (UTExportedTypeDeclarations); conforms to public.plain-text.
    static let labNote = UTType(exportedAs: "uk.co.dynacom.inix.macoslab.note", conformingTo: .plainText)
    static let labTable = UTType(exportedAs: "uk.co.dynacom.inix.macoslab.table", conformingTo: .json)
}

/// SwiftUI document (DocumentGroup).
struct NoteDocument: FileDocument {
    static let readableContentTypes: [UTType] = [.labNote, .plainText]
    static let writableContentTypes: [UTType] = [.labNote]
    var text: String

    init(text: String = "") { self.text = text }

    init(configuration: ReadConfiguration) throws {
        guard let data = configuration.file.regularFileContents, let text = String(data: data, encoding: .utf8) else {
            throw CocoaError(.fileReadCorruptFile)
        }
        self.text = text
    }

    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: Data(text.utf8))
    }
}

struct NoteEditor: View {
    @Binding var document: NoteDocument
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        TextEditor(text: $document.text)
            .frame(minWidth: 360, minHeight: 240)
            .toolbar {
                ToolbarItem { Button("Inspector") { openWindow(id: SceneID.inspector, value: "note") } }
            }
    }
}

/// AppKit document (NSDocument). The class name is the NSDocumentClass of the table type in Info.plist.
@objc(TableDocument)
final class TableDocument: NSDocument {
    // NSDocument reads and writes off the main actor only when canConcurrentlyReadDocuments is true (it is not); the lab keeps the default.
    nonisolated(unsafe) var rows: [String] = []

    override class var autosavesInPlace: Bool { true }
    override class var readableTypes: [String] { [UTType.labTable.identifier] }

    override func read(from data: Data, ofType typeName: String) throws {
        let keys = try FoundationKit.topLevelKeys(json: data)
        rows = keys
    }

    override func data(ofType typeName: String) throws -> Data {
        try JSONSerialization.data(withJSONObject: Dictionary(uniqueKeysWithValues: rows.map { ($0, true) }), options: [.sortedKeys])
    }

    override func makeWindowControllers() {
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 360, height: 240), styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.contentView = NSHostingView(rootView: List(rows, id: \.self) { Text($0) })
        addWindowController(NSWindowController(window: window))
    }
}
