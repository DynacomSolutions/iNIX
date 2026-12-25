import Photos

@main struct Probe {
    static func main() {
        PHPhotoLibrary.requestAuthorization(for: .readWrite) { _ in }
        _ = PHAsset.fetchAssets(with: .image, options: nil).count
    }
}
