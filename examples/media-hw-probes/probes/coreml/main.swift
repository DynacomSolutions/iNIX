import CoreML

// Loads Tiny.mlmodelc (compiled by scripts/appletools/coreml.py, 4.INIX-021) from the bundle.
@main struct Probe {
    static func main() {
        guard let url = Bundle.main.url(forResource: "Tiny", withExtension: "mlmodelc"), let m = try? MLModel(contentsOf: url) else { return }
        _ = m.modelDescription.inputDescriptionsByName.count
    }
}
