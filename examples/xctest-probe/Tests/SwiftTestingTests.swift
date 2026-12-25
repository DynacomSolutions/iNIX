import Testing

@Suite("Swift Testing probe")
struct SwiftTestingProbe {
    @Test func addition() {
        #expect(1 + 1 == 2)
    }

    @Test(arguments: [1, 2, 3])
    func positive(_ n: Int) throws {
        let m = try #require(Optional(n))
        #expect(m > 0)
    }
}
