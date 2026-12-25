import Testing

@Suite("Desktop model")
struct DesktopModelTests {
    @Test func countsUpAndDown() {
        var model = DesktopModel()
        model.increment()
        model.increment()
        model.decrement()
        #expect(model.count == 1)
    }

    @Test func countStopsAtZero() {
        var model = DesktopModel()
        model.decrement()
        #expect(model.count == 0)
    }

    @Test(arguments: [(-5, 0), (42, 42), (250, 100)])
    func levelStaysInRange(input: Int, expected: Int) {
        var model = DesktopModel()
        model.setLevel(input)
        #expect(model.level == expected)
    }

    @Test func greetingUsesTheTrimmedName() {
        var model = DesktopModel()
        #expect(model.greeting == "Type your name above.")
        model.name = "  Ada "
        #expect(model.greeting == "Hello, Ada.")
    }

    @Test func resetRestoresTheStart() {
        var model = DesktopModel()
        model.increment()
        model.setLevel(90)
        model.name = "Ada"
        model.reset()
        #expect(model == DesktopModel())
    }
}
