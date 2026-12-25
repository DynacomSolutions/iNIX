import Foundation
import SwiftData

@Model
public final class Trip {
    #Index<Trip>([\.name], [\.start])
    #Unique<Trip>([\.name, \.start])
    @Attribute(.unique, originalName: "title") public var name: String
    public var start: Date = Date()
    public var notes: String = ""
    @Relationship(deleteRule: .cascade, inverse: \Stop.trip) public var stops: [Stop] = []
    @Transient public var scratch: Int = 0
    public init(name: String) { self.name = name }
}

@Model
public final class Stop {
    public var title: String = ""
    public var trip: Trip?
    public init(title: String) { self.title = title }
}

@ModelActor
public actor TripStore {
    public func count() throws -> Int { try modelContext.fetchCount(FetchDescriptor<Trip>()) }
}

public func makeContainer() throws -> ModelContainer {
    try ModelContainer(for: Trip.self, Stop.self, configurations: ModelConfiguration(isStoredInMemoryOnly: true))
}
