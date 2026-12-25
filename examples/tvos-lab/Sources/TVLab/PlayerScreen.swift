import SwiftUI
import AVFoundation
import AVKit
import ShareCore

/// AVPlayer and AVPlayerViewController (the tvOS transport bar, info tabs and custom menu items).
struct PlayerScreen: UIViewControllerRepresentable {
    func makeUIViewController(context: Context) -> AVPlayerViewController {
        let url = FoundationKit.makeURL(host: "example.invalid", path: "/stream/master.m3u8") ?? URL(fileURLWithPath: "/dev/null")
        let item = AVPlayerItem(url: url)
        item.externalMetadata = [Self.title("tvOS lab stream")]
        let player = AVPlayer(playerItem: item)
        player.allowsExternalPlayback = true
        let vc = AVPlayerViewController()
        vc.player = player
        vc.transportBarCustomMenuItems = [UIAction(title: "Mark", image: UIImage(systemName: "flag")) { _ in }]
        vc.requiresLinearPlayback = false
        return vc
    }

    func updateUIViewController(_ vc: AVPlayerViewController, context: Context) {}

    private static func title(_ text: String) -> AVMetadataItem {
        let m = AVMutableMetadataItem()
        m.identifier = .commonIdentifierTitle
        m.value = text as NSString
        m.extendedLanguageTag = "und"
        return m
    }
}
