import SwiftUI
import UIKit
import AVFoundation
import CoreLocation
import Photos
import PhotosUI

/// One flow per protected resource; each needs an NS*UsageDescription key in Info.plist.
@MainActor @Observable
final class PermissionModel: NSObject, CLLocationManagerDelegate {
    var camera = "not asked"
    var photos = "not asked"
    var location = "not asked"
    private let manager = CLLocationManager()

    override init() {
        super.init()
        manager.delegate = self
    }

    func askCamera() async {
        let granted = await AVCaptureDevice.requestAccess(for: .video)
        camera = granted ? "granted" : "denied (\(AVCaptureDevice.authorizationStatus(for: .video).rawValue))"
    }

    /// Builds a capture session once the user has allowed the camera; nothing is started.
    func makeCaptureSession() -> AVCaptureSession? {
        guard AVCaptureDevice.authorizationStatus(for: .video) == .authorized,
              let device = AVCaptureDevice.default(for: .video),
              let input = try? AVCaptureDeviceInput(device: device) else { return nil }
        let session = AVCaptureSession()
        guard session.canAddInput(input) else { return nil }
        session.addInput(input)
        return session
    }

    func askPhotos() async {
        let status = await PHPhotoLibrary.requestAuthorization(for: .readWrite)
        photos = switch status {
        case .authorized: "authorised"
        case .limited: "limited"
        case .denied, .restricted: "denied"
        case .notDetermined: "not determined"
        @unknown default: "unknown"
        }
    }

    func askLocation() {
        manager.requestWhenInUseAuthorization()
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        let status = manager.authorizationStatus
        Task { @MainActor in location = "status \(status.rawValue)" }
    }
}

struct PermissionsView: View {
    @State private var model = PermissionModel()
    @State private var picked: PhotosPickerItem?
    @State private var showUIKitPicker = false

    var body: some View {
        List {
            Button("Camera: \(model.camera)") { Task { await model.askCamera() } }
            Button("Photos: \(model.photos)") { Task { await model.askPhotos() } }
            Button("Location: \(model.location)") { model.askLocation() }
            // PhotosPicker runs out of process and needs no photo library permission.
            PhotosPicker("Pick a photo", selection: $picked, matching: .images)
            Button("PHPickerViewController") { showUIKitPicker = true }
        }
        .navigationTitle("Permissions")
        .sheet(isPresented: $showUIKitPicker) { PhotoPickerController() }
    }
}

/// UIKit photo picker (out of process, no library permission needed).
struct PhotoPickerController: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> PHPickerViewController {
        var config = PHPickerConfiguration(photoLibrary: .shared())
        config.filter = .images
        config.selectionLimit = 3
        return PHPickerViewController(configuration: config)
    }

    func updateUIViewController(_ controller: PHPickerViewController, context: Context) {}
}
