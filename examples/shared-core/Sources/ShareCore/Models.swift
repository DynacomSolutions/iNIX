import Foundation

/// Codable model with custom keys, optionals, nested values and a raw-value enum (capability: swift-codable).
public struct Booking: Codable, Equatable, Sendable {
    public enum Status: String, Codable, Sendable { case pending, confirmed, cancelled }
    public struct Guest: Codable, Equatable, Sendable {
        public var name: String
        public var age: Int?
        public init(name: String, age: Int? = nil) { self.name = name; self.age = age }
    }

    public var id: Int
    public var starts: Date
    public var status: Status
    public var guests: [Guest]
    public var note: String?

    public init(id: Int, starts: Date, status: Status, guests: [Guest], note: String? = nil) {
        self.id = id; self.starts = starts; self.status = status; self.guests = guests; self.note = note
    }

    enum CodingKeys: String, CodingKey {
        case id, status, guests, note
        case starts = "starts_at"
    }
}

public enum JSONCoding {
    public static func encoder() -> JSONEncoder {
        let e = JSONEncoder()
        e.dateEncodingStrategy = .iso8601
        e.outputFormatting = [.sortedKeys]
        return e
    }

    public static func decoder() -> JSONDecoder {
        let d = JSONDecoder()
        d.dateDecodingStrategy = .iso8601
        return d
    }

    public static func roundTrip<T: Codable>(_ value: T) throws -> T {
        try decoder().decode(T.self, from: encoder().encode(value))
    }
}
