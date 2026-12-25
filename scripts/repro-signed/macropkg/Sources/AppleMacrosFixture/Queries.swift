import Foundation
import SwiftData
import SwiftUI

public func tripsNamed(_ n: String) -> Predicate<Trip> {
    #Predicate<Trip> { $0.name == n && $0.notes.contains("x") }
}

public let increment = #Expression<Int, Int> { $0 + 1 }

public let resourceBundle: Bundle = #bundle

public struct TripList: View {
    @Query(filter: #Predicate<Trip> { $0.scratch >= 0 }, sort: \Trip.name, order: .reverse) var trips: [Trip]
    public init() {}
    public var body: some View {
        List(trips) { Text($0.name) }
    }
}
