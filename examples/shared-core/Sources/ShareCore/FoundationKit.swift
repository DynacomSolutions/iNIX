import Foundation

/// URL, Data and JSON helpers (capability: foundation).
public enum FoundationKit {
    /// Builds an https URL from parts; query items are percent-encoded by URLComponents.
    public static func makeURL(host: String, path: String, query: [String: String] = [:]) -> URL? {
        var c = URLComponents()
        c.scheme = "https"
        c.host = host
        c.path = path.hasPrefix("/") ? path : "/" + path
        if !query.isEmpty {
            c.queryItems = query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
        }
        return c.url
    }

    /// Lower-case hexadecimal rendering of Data.
    public static func hex(_ data: Data) -> String {
        data.map { String(format: "%02x", $0) }.joined()
    }

    /// Parses hexadecimal text back to Data; nil on odd length or a non-hex digit.
    public static func data(hex: String) -> Data? {
        guard hex.utf8.count % 2 == 0 else { return nil }
        var out = Data()
        var idx = hex.startIndex
        while idx < hex.endIndex {
            let next = hex.index(idx, offsetBy: 2)
            guard let b = UInt8(hex[idx..<next], radix: 16) else { return nil }
            out.append(b)
            idx = next
        }
        return out
    }

    /// Writes then reads a file under `directory`, exercising FileManager and Data I/O.
    public static func fileRoundTrip(_ payload: Data, in directory: URL, name: String) throws -> Data {
        let fm = FileManager.default
        try fm.createDirectory(at: directory, withIntermediateDirectories: true)
        let file = directory.appendingPathComponent(name)
        try payload.write(to: file, options: .atomic)
        defer { try? fm.removeItem(at: file) }
        return try Data(contentsOf: file)
    }

    /// Parses JSON text to a Foundation object graph and returns the sorted top-level keys.
    public static func topLevelKeys(json: Data) throws -> [String] {
        guard let obj = try JSONSerialization.jsonObject(with: json) as? [String: Any] else {
            throw ShareError.invalidInput("top level is not an object")
        }
        return obj.keys.sorted()
    }
}
