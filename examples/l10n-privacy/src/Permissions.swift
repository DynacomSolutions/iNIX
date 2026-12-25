import AVFoundation
import CoreLocation

// Never called: it exists so the usage-description check has real API uses to find.
func permissionProbes() {
    _ = AVCaptureDevice.default(for: .video)
    _ = CLLocationManager()
}
