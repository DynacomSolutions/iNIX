import Foundation
@preconcurrency import TVServices

/// Top Shelf extension (extension point com.apple.tv-top-shelf). Sectioned content with remote image URLs and a deep-link action.
final class ContentProvider: TVTopShelfContentProvider {
    override func loadTopShelfContent() async -> (any TVTopShelfContent)? {
        let items = (0..<3).map { i -> TVTopShelfSectionedItem in
            let item = TVTopShelfSectionedItem(identifier: "item-\(i)")
            item.title = "Lab item \(i)"
            item.imageShape = .hdtv
            item.setImageURL(URL(string: "https://example.invalid/shelf/\(i)@2x.png"), for: .screenScale2x)
            item.playAction = TVTopShelfAction(url: URL(string: "inixtvlab://play/\(i)")!)
            item.displayAction = TVTopShelfAction(url: URL(string: "inixtvlab://show/\(i)")!)
            return item
        }
        let section = TVTopShelfItemCollection(items: items)
        section.title = "Lab"
        return TVTopShelfSectionedContent(sections: [section])
    }
}
