import AppIntents
import EntLib

// INIX-457: defaults of dependency enums with more than one pair of cases that share a title.
public struct AppPackage: AppIntentsPackage {
    public static var includedPackages: [any AppIntentsPackage.Type] { [LibPackage.self] }
}
public struct PairsIntent: AppIntent {
    public static let title: LocalizedStringResource = "Pairs"
    @Parameter(title: "P one", default: .one) public var pOne: PairKind
    @Parameter(title: "P two", default: .two) public var pTwo: PairKind
    @Parameter(title: "P three", default: .three) public var pThree: PairKind
    @Parameter(title: "P four", default: .four) public var pFour: PairKind
    @Parameter(title: "P five", default: .five) public var pFive: PairKind
    @Parameter(title: "P six", default: .six) public var pSix: PairKind
    @Parameter(title: "P seven", default: .seven) public var pSeven: PairKind
    @Parameter(title: "P eight", default: .eight) public var pEight: PairKind
    @Parameter(title: "P nine", default: .nine) public var pNine: PairKind
    @Parameter(title: "P ten", default: .ten) public var pTen: PairKind
    @Parameter(title: "T a", default: .a) public var tA: TripleKind
    @Parameter(title: "T b", default: .b) public var tB: TripleKind
    @Parameter(title: "T c", default: .c) public var tC: TripleKind
    @Parameter(title: "T d", default: .d) public var tD: TripleKind
    @Parameter(title: "T e", default: .e) public var tE: TripleKind
    public init() {}
    public func perform() async throws -> some IntentResult { .result() }
}
