import Foundation
import ShareCore

/// Outbound HTTPS needs com.apple.security.network.client in the sandbox.
enum LabNetwork {
    static func statusCode(host: String, path: String) async throws -> Int {
        guard let url = FoundationKit.makeURL(host: host, path: path) else { throw URLError(.badURL) }
        let (_, response) = try await URLSession.shared.data(from: url)
        return (response as? HTTPURLResponse)?.statusCode ?? 0
    }
}
