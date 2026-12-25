import SwiftUI
import TVUIKit

/// TVUIKit poster: a focusable TVPosterView with a title and subtitle, hosted in SwiftUI.
struct Poster: UIViewRepresentable {
    let title: String

    func makeUIView(context: Context) -> TVPosterView {
        let v = TVPosterView(image: UIImage(systemName: "tv"))
        v.title = title
        v.subtitle = "TVUIKit"
        return v
    }

    func updateUIView(_ v: TVPosterView, context: Context) { v.title = title }
}
