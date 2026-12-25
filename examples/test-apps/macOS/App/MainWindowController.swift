import AppKit

/// The main window: a counter, a level, a greeting and an always-on-top switch.
/// Each control has an accessibility identifier, which the UI tests use to find it.
@MainActor
final class MainWindowController: NSWindowController, NSTextFieldDelegate {
    private var model = DesktopModel() { didSet { render() } }

    private let countLabel = NSTextField(labelWithString: "")
    private let levelSlider = NSSlider(value: 0, minValue: 0, maxValue: 100, target: nil, action: nil)
    private let levelLabel = NSTextField(labelWithString: "")
    private let nameField = NSTextField(string: "")
    private let greetingLabel = NSTextField(labelWithString: "")
    private let onTopSwitch = NSButton(checkboxWithTitle: "Keep this window on top", target: nil, action: nil)

    convenience init() {
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 460, height: 300),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "iNIX Desktop Test"
        window.isReleasedWhenClosed = false
        window.contentMinSize = NSSize(width: 420, height: 280)
        self.init(window: window)
        window.contentView = makeContent()
        window.center()
        render()
    }

    // MARK: Actions, sent by the buttons and by the Counter menu

    @objc func incrementCount(_ sender: Any?) { model.increment() }
    @objc func decrementCount(_ sender: Any?) { model.decrement() }

    @objc func resetAll(_ sender: Any?) {
        model.reset()
        nameField.stringValue = model.name
    }

    @objc private func levelChanged(_ sender: NSSlider) { model.setLevel(sender.integerValue) }

    @objc private func onTopChanged(_ sender: NSButton) {
        window?.level = sender.state == .on ? .floating : .normal
    }

    func controlTextDidChange(_ notification: Notification) { model.name = nameField.stringValue }

    // MARK: View

    private func render() {
        countLabel.stringValue = "\(model.count)"
        levelSlider.integerValue = model.level
        levelLabel.stringValue = "\(model.level)%"
        greetingLabel.stringValue = model.greeting
    }

    private func makeContent() -> NSView {
        countLabel.font = .monospacedDigitSystemFont(ofSize: 28, weight: .semibold)
        nameField.placeholderString = "Your name"
        nameField.delegate = self
        levelSlider.target = self
        levelSlider.action = #selector(levelChanged(_:))
        onTopSwitch.target = self
        onTopSwitch.action = #selector(onTopChanged(_:))

        countLabel.setAccessibilityIdentifier("count-label")
        levelSlider.setAccessibilityIdentifier("level-slider")
        levelLabel.setAccessibilityIdentifier("level-label")
        nameField.setAccessibilityIdentifier("name-field")
        greetingLabel.setAccessibilityIdentifier("greeting-label")
        onTopSwitch.setAccessibilityIdentifier("on-top-switch")

        let counter = NSStackView(views: [
            button("Decrease", "decrement-button", #selector(decrementCount(_:))),
            countLabel,
            button("Increase", "increment-button", #selector(incrementCount(_:))),
        ])
        counter.spacing = 12
        let level = NSStackView(views: [levelSlider, levelLabel])
        level.spacing = 12

        let grid = NSGridView(views: [
            [NSTextField(labelWithString: "Counter"), counter],
            [NSTextField(labelWithString: "Level"), level],
            [NSTextField(labelWithString: "Name"), nameField],
            [NSGridCell.emptyContentView, greetingLabel],
            [NSGridCell.emptyContentView, onTopSwitch],
            [NSGridCell.emptyContentView, button("Reset", "reset-button", #selector(resetAll(_:)))],
        ])
        grid.rowSpacing = 14
        grid.columnSpacing = 16
        grid.rowAlignment = .firstBaseline
        grid.column(at: 0).xPlacement = .trailing
        grid.translatesAutoresizingMaskIntoConstraints = false

        let content = NSView()
        content.addSubview(grid)
        NSLayoutConstraint.activate([
            grid.centerXAnchor.constraint(equalTo: content.centerXAnchor),
            grid.centerYAnchor.constraint(equalTo: content.centerYAnchor),
            grid.leadingAnchor.constraint(greaterThanOrEqualTo: content.leadingAnchor, constant: 24),
            grid.topAnchor.constraint(greaterThanOrEqualTo: content.topAnchor, constant: 24),
            levelSlider.widthAnchor.constraint(equalToConstant: 180),
            nameField.widthAnchor.constraint(equalToConstant: 240),
        ])
        return content
    }

    private func button(_ title: String, _ identifier: String, _ action: Selector) -> NSButton {
        let button = NSButton(title: title, target: self, action: action)
        button.setAccessibilityIdentifier(identifier)
        return button
    }
}
