import Foundation

/// The four WatchConnectivity paths (INIX-036). The codec is platform neutral so Linux unit tests cover it; WatchConnectivity itself is only in the lab.
public enum CompanionChannel: String, CaseIterable, Sendable {
    /// WCSession.sendMessage: interactive, both sides reachable, optional reply.
    case message
    /// WCSession.transferUserInfo: queued, delivered in order, survives relaunch.
    case userInfo
    /// WCSession.updateApplicationContext: latest value wins, older ones are dropped.
    case context
    /// WCSession.transferFile: file plus a metadata dictionary.
    case file
}

/// A message that crosses the iPhone and Apple Watch boundary. WCSession accepts property-list dictionaries only, so
/// `dictionary` holds nothing else (String, Int) and `init(dictionary:)` rejects any other shape.
public struct CompanionMessage: Equatable, Sendable {
    public static let version = 1
    public static let maxBodyBytes = 4096
    public static let maxIdLength = 64
    public enum Kind: String, CaseIterable, Sendable { case ping, state, command, fileMeta }

    public let kind: Kind
    public let id: String
    public let sequence: Int
    public let body: String

    public init(kind: Kind, id: String, sequence: Int, body: String = "") throws {
        guard !id.isEmpty, id.utf8.count <= Self.maxIdLength else { throw ShareError.invalidInput("id must be 1 to \(Self.maxIdLength) bytes") }
        guard sequence >= 0 else { throw ShareError.invalidInput("negative sequence: \(sequence)") }
        guard body.utf8.count <= Self.maxBodyBytes else { throw ShareError.invalidInput("body over \(Self.maxBodyBytes) bytes") }
        self.kind = kind; self.id = id; self.sequence = sequence; self.body = body
    }

    /// Property-list form for sendMessage, transferUserInfo, updateApplicationContext and file metadata.
    public var dictionary: [String: Any] { ["v": Self.version, "kind": kind.rawValue, "id": id, "seq": sequence, "body": body] }

    public init(dictionary d: [String: Any]) throws {
        guard let v = d["v"] as? Int else { throw ShareError.invalidInput("missing version") }
        guard v == Self.version else { throw ShareError.invalidInput("unsupported version \(v)") }
        guard let k = d["kind"] as? String, let kind = Kind(rawValue: k) else { throw ShareError.invalidInput("unknown kind") }
        guard let id = d["id"] as? String, let seq = d["seq"] as? Int, let body = d["body"] as? String else { throw ShareError.invalidInput("missing or mistyped field") }
        guard Set(d.keys) == ["v", "kind", "id", "seq", "body"] else { throw ShareError.invalidInput("unexpected field") }
        try self.init(kind: kind, id: id, sequence: seq, body: body)
    }

    /// Wire form for places that need bytes (a file next to its metadata, a test fixture): sorted-key JSON.
    public func encoded() throws -> Data { try JSONSerialization.data(withJSONObject: dictionary, options: [.sortedKeys]) }

    public init(data: Data) throws {
        guard let obj = try? JSONSerialization.jsonObject(with: data), let d = obj as? [String: Any] else { throw ShareError.invalidInput("not a JSON object") }
        try self.init(dictionary: d)
    }
}
