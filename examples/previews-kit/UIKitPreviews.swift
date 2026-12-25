// 3.INIX-556: UIKit `#Preview` shapes (PreviewsMacros.KitViewMacro). The Mac oracle and the Linux plugin expand this same file.
import UIKit

#Preview {
    UIView()
}

#Preview("Named view") {
    UILabel()
}

#Preview("Controller") {
    UIViewController()
}

@available(iOS 17, *)
#Preview("Available controller") {
    UIViewController()
}

#Preview(traits: .landscapeLeft) {
    UIView()
}

#Preview("Two traits", traits: .sizeThatFitsLayout, .portrait) {
    let label = UILabel()
    label.text = "two traits"
    return label
}

#Preview("Statements") {
    let view = UIView(frame: CGRect(x: 0, y: 0, width: 10, height: 10))
    view.backgroundColor = .red
    // a comment inside the body
    return view
}

#Preview("Nested closure") {
    let controller = UIViewController()
    controller.loadViewIfNeeded()
    [1, 2].forEach { _ in controller.view.addSubview(UIView()) }
    return controller
}

#Preview("Quote \" and \\ in name") { UIView() }
