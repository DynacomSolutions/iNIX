import SwiftUI
import UIKit
import UniformTypeIdentifiers
import ShareCore

/// UIKit document picker wrapped for SwiftUI.
struct DocumentPicker: UIViewControllerRepresentable {
    var onPick: ([URL]) -> Void

    func makeUIViewController(context: Context) -> UIDocumentPickerViewController {
        let picker = UIDocumentPickerViewController(forOpeningContentTypes: [.pdf, .plainText, .json])
        picker.allowsMultipleSelection = true
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ controller: UIDocumentPickerViewController, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator(onPick) }

    final class Coordinator: NSObject, UIDocumentPickerDelegate {
        let onPick: ([URL]) -> Void
        init(_ onPick: @escaping ([URL]) -> Void) { self.onPick = onPick }
        func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) { onPick(urls) }
    }
}

struct DocumentsView: View {
    @State private var showPicker = false
    @State private var showImporter = false
    @State private var names: [String] = []

    var body: some View {
        List {
            Button("UIDocumentPickerViewController") { showPicker = true }
            Button("fileImporter") { showImporter = true }
            ForEach(names, id: \.self, content: Text.init)
        }
        .navigationTitle("Documents")
        .sheet(isPresented: $showPicker) { DocumentPicker { names = $0.map(\.lastPathComponent) } }
        .fileImporter(isPresented: $showImporter, allowedContentTypes: [.data], allowsMultipleSelection: true) { result in
            if case .success(let urls) = result { names = urls.map { FoundationKit.hex(Data($0.lastPathComponent.utf8)) } }
        }
    }
}
