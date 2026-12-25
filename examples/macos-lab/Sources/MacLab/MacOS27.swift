import AppKit
import DiskImageKit

/// macOS 27.0 API probes. They compile against the 27.0 SDK and are only reached on macOS 27, hence the availability guards.
@available(macOS 27.0, *)
@MainActor
enum MacOS27 {
    /// NSScrollView.refreshController (new in 27.0).
    static func makeRefreshableScrollView(target: AnyObject, action: Selector) -> NSScrollView {
        let scroll = NSScrollView()
        let refresh = NSRefreshController()
        refresh.target = target
        refresh.action = action
        scroll.refreshController = refresh
        return scroll
    }

    /// NSTextSelectionManager for custom text views (new in 27.0).
    static func makeSelectionManager() -> NSTextSelectionManager {
        let manager = NSTextSelectionManager()
        manager.textSelectionMode = .selectable
        return manager
    }

    /// NSToolbarItemGroup.role = .tabs and the matching segmented control role (new in 27.0).
    static func makeTabsGroup() -> NSToolbarItemGroup {
        let group = NSToolbarItemGroup(itemIdentifier: NSToolbarItem.Identifier("lab.tabs"), titles: ["One", "Two"], selectionMode: .selectOne, labels: ["One", "Two"], target: nil, action: nil)
        group.role = .tabs
        return group
    }

    /// DiskImageKit: describes an ASIF image configuration without creating it.
    static func diskImageConfiguration(at url: URL) -> some DiskImage.CreationConfiguration {
        .asif(url: url, blockCount: 2048, blockSize: .bytes4096)
    }
}
