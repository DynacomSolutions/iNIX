import AVFoundation

// Capture (iOS, macOS), playback (all), audio engine (all) and recording (not tvOS). Compile and link only: nothing here is run.
@main struct Probe {
    static func main() {
        #if os(iOS) || os(macOS)
        let session = AVCaptureSession()
        if let cam = AVCaptureDevice.default(for: .video), let input = try? AVCaptureDeviceInput(device: cam), session.canAddInput(input) { session.addInput(input) }
        AVCaptureDevice.requestAccess(for: .video) { _ in }
        #endif
        let player = AVPlayer(url: URL(fileURLWithPath: "/dev/null"))
        player.play()
        let engine = AVAudioEngine()
        engine.mainMixerNode.outputVolume = 0.5
        #if !os(tvOS)
        _ = try? AVAudioRecorder(url: URL(fileURLWithPath: "/dev/null"), settings: [AVFormatIDKey: kAudioFormatMPEG4AAC])
        #endif
    }
}
