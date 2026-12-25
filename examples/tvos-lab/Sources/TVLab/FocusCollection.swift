import SwiftUI
import UIKit

/// Programmatic UIKit focus: a collection view with focusable cells, a UIFocusGuide, press and Siri Remote touch-surface handling.
/// No nib or storyboard: the tvOS ibtool oracle is blocked (INIX-114).
final class FocusCollectionController: UICollectionViewController {
    var report: (String) -> Void = { _ in }
    private let guide = UIFocusGuide()

    init() {
        let layout = UICollectionViewFlowLayout()
        layout.scrollDirection = .horizontal
        layout.itemSize = CGSize(width: 240, height: 180)
        layout.minimumLineSpacing = 40
        super.init(collectionViewLayout: layout)
    }

    required init?(coder: NSCoder) { fatalError("programmatic only") }

    override func viewDidLoad() {
        super.viewDidLoad()
        collectionView.register(CardCell.self, forCellWithReuseIdentifier: "card")
        collectionView.remembersLastFocusedIndexPath = true
        view.addLayoutGuide(guide)
        guide.preferredFocusEnvironments = [collectionView]
        // Siri Remote: select and play/pause presses, and the touch surface as an indirect pan.
        let tap = UITapGestureRecognizer(target: self, action: #selector(playPause))
        tap.allowedPressTypes = [NSNumber(value: UIPress.PressType.playPause.rawValue)]
        view.addGestureRecognizer(tap)
        let pan = UIPanGestureRecognizer(target: self, action: #selector(swiped(_:)))
        pan.allowedTouchTypes = [NSNumber(value: UITouch.TouchType.indirect.rawValue)]
        view.addGestureRecognizer(pan)
    }

    @objc private func playPause() { report("uikit play/pause") }
    @objc private func swiped(_ g: UIPanGestureRecognizer) { if g.state == .ended { report("uikit swipe \(g.velocity(in: view))") } }

    override func pressesBegan(_ presses: Set<UIPress>, with event: UIPressesEvent?) {
        for p in presses where p.type == .menu { report("uikit menu"); return }
        super.pressesBegan(presses, with: event)
    }

    override func collectionView(_ cv: UICollectionView, numberOfItemsInSection section: Int) -> Int { 12 }

    override func collectionView(_ cv: UICollectionView, cellForItemAt ip: IndexPath) -> UICollectionViewCell {
        let c = cv.dequeueReusableCell(withReuseIdentifier: "card", for: ip) as! CardCell
        c.label.text = "Item \(ip.item)"
        return c
    }

    override func collectionView(_ cv: UICollectionView, canFocusItemAt ip: IndexPath) -> Bool { ip.item % 5 != 4 }
    override func collectionView(_ cv: UICollectionView, didSelectItemAt ip: IndexPath) { report("uikit select \(ip.item)") }

    override func didUpdateFocus(in context: UIFocusUpdateContext, with coordinator: UIFocusAnimationCoordinator) {
        if let next = (context as? UICollectionViewFocusUpdateContext)?.nextFocusedIndexPath { report("uikit focus \(next.item)") }
    }
}

final class CardCell: UICollectionViewCell {
    let label = UILabel()

    override init(frame: CGRect) {
        super.init(frame: frame)
        contentView.backgroundColor = .darkGray
        label.frame = contentView.bounds
        label.textAlignment = .center
        label.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        contentView.addSubview(label)
    }

    required init?(coder: NSCoder) { fatalError("programmatic only") }

    override func didUpdateFocus(in context: UIFocusUpdateContext, with coordinator: UIFocusAnimationCoordinator) {
        coordinator.addCoordinatedAnimations { self.transform = self.isFocused ? CGAffineTransform(scaleX: 1.15, y: 1.15) : .identity }
    }
}

struct FocusCollection: UIViewControllerRepresentable {
    let report: (String) -> Void

    func makeUIViewController(context: Context) -> FocusCollectionController {
        let c = FocusCollectionController()
        c.report = report
        return c
    }

    func updateUIViewController(_ c: FocusCollectionController, context: Context) { c.report = report }
}
