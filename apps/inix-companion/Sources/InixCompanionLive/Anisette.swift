import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
import InixCompanionCore

typealias Headers = [String: String]

protocol WebSocket: Sendable {
    func send(_ data: Data) async throws
    func receive() async throws -> Data
    func close()
}

protocol Transport: Sendable {
    func request(_ url: URL, headers: Headers, body: Data?) async throws -> Data
    func socket(_ url: URL) throws -> WebSocket
}

private struct ProvisioningSocket: WebSocket {
    let task: URLSessionWebSocketTask

    func send(_ data: Data) async throws {
        try await task.send(.string(String(decoding: data, as: UTF8.self)))
    }

    func receive() async throws -> Data {
        try await withTaskCancellationHandler {
            guard case let .string(message) = try await task.receive() else { throw DriverError.anisette }
            return Data(message.utf8)
        } onCancel: { close() }
    }

    func close() { task.cancel(with: .normalClosure, reason: nil) }
}

private final class RejectRedirects: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

final class DirectTransport: Transport {
    private let session: URLSession

    init() {
        let config = URLSessionConfiguration.ephemeral
        config.urlCache = nil
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.httpShouldSetCookies = false
        session = URLSession(configuration: config, delegate: RejectRedirects(), delegateQueue: nil)
    }

    deinit { session.invalidateAndCancel() }

    func request(_ url: URL, headers: Headers, body: Data?) async throws -> Data {
        var request = URLRequest(url: url)
        request.httpMethod = body == nil ? "GET" : "POST"
        request.allHTTPHeaderFields = headers
        request.httpBody = body
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse, response.url == url else { throw DriverError.invalidResponse }
        guard (200...299).contains(http.statusCode) else { throw DriverError.http(http.statusCode) }
        guard data.count <= Anisette.maxResponseBytes else { throw DriverError.anisette }
        return data
    }

    func socket(_ url: URL) throws -> WebSocket {
        let task = session.webSocketTask(with: url)
        task.resume()
        return ProvisioningSocket(task: task)
    }
}

struct AppleEndpoints: Sendable {
    let service: URL
    let start: URL
    let finish: URL
    let trusted: URL
    let validate: URL

    init(data: Data) throws {
        let urls = try data.plist().dict("urls")
        func endpoint(_ key: String) throws -> URL {
            guard let url = try URL(string: urls.string(key)), url.scheme == "https",
                  url.host?.lowercased().hasSuffix(".apple.com") == true, url.user == nil,
                  url.password == nil, url.fragment == nil, (url.port ?? 443) == 443 else {
                throw DriverError.invalidURL
            }
            return url
        }
        service = try endpoint("gsService")
        start = try endpoint("midStartProvisioning")
        finish = try endpoint("midFinishProvisioning")
        trusted = try endpoint("trustedDeviceSecondaryAuth")
        validate = try endpoint("validateCode")
    }
}

/// Omnisette v3. Keep a stable random device identifier and ADI blob for each
/// endpoint. Anisette never handles an Apple login, signing key or pairing record.
struct Anisette: Sendable {
    static let maxResponseBytes = 1 * 1024 * 1024
    static let maxWaitMessages = 32

    struct Provisioned: Codable, Sendable {
        let identifier: UUID
        let adi: Data
    }

    let base: URL
    let transport: Transport
    let endpoints: AppleEndpoints
    private let device: Provisioned
    private let common: Headers

    init(base: URL, transport: Transport, store: CredentialStore) async throws {
        guard RefreshConfiguration.validateAnisetteURL(base), base.query == nil, base.fragment == nil else {
            throw DriverError.invalidURL
        }
        self.base = base
        self.transport = transport
        let key = try "adi." + Data(base.absoluteString.utf8).sha256().hex
        let stored = store.read(Provisioned.self, from: key)
        let id = stored?.identifier ?? UUID()
        let info = try await transport.request(base.appendingPathComponent("v3/client_info"), headers: [:], body: nil)
        let client = try Self.json(info)
        let rawClientInfo = try client.string("client_info")
        let isWindows = rawClientInfo.contains("<Windows;")
        var headers: Headers = [
            "X-Mme-Device-Id": id.uuidString,
            "X-Apple-I-MD-LU": try Data(id.uuidString.utf8).sha256().hex.uppercased(),
            "X-Apple-I-Client-Time": ISO8601DateFormatter().string(from: Date()),
            "X-Apple-I-SRL-NO": "0", "X-Apple-I-TimeZone": "UTC", "X-Apple-Locale": "en_US",
            "X-Apple-I-Locale": "en_US",
            "X-Mme-Client-Info": isWindows ? rawClientInfo : rawClientInfo.replacingOccurrences(of: "<macOS;", with: "<Mac OS X;"),
            "User-Agent": try client.string("user_agent")
        ]
        if !isWindows {
            headers["X-Apple-Client-App-Name"] = "Xcode"
        }
        common = headers
        let lookup = URL(string: "https://gsa.apple.com/grandslam/GsService2/lookup")!
        endpoints = try await AppleEndpoints(data: transport.request(lookup, headers: headers, body: nil))
        if let stored {
            device = stored
        } else {
            headers["Content-Type"] = "text/x-xml-plist"
            headers["X-Apple-I-MD-RINFO"] = "17106176"
            let adi = try await Self.provision(base: base, transport: transport, endpoints: endpoints,
                                               identifier: id, headers: headers)
            device = Provisioned(identifier: id, adi: adi)
            try store.save(device, as: key)
        }
    }

    private static func json(_ data: Data) throws -> [String: Any] {
        guard data.count <= maxResponseBytes,
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
            throw DriverError.anisette
        }
        return object
    }

    private static func encoded(_ id: UUID) -> String {
        withUnsafeBytes(of: id.uuid) { Data($0).base64EncodedString() }
    }

    private static func provision(base: URL, transport: Transport, endpoints: AppleEndpoints,
                                  identifier: UUID, headers: Headers) async throws -> Data {
        var parts = URLComponents(url: base.appendingPathComponent("v3/provisioning_session"),
                                  resolvingAgainstBaseURL: false)
        parts?.scheme = base.scheme == "https" ? "wss" : "ws"
        guard let url = parts?.url else { throw DriverError.invalidURL }
        let socket = try transport.socket(url)
        defer { socket.close() }

        @discardableResult
        func expect(_ state: String) async throws -> [String: Any] {
            var waited = 0
            while true {
                try Task.checkCancellation()
                let event = try await json(socket.receive())
                let result = try event.string("result")
                if result == state { return event }
                guard ["Wait", "CurrentlyStartingProvisioning", "CurrentlyEndingProvisioning"].contains(result)
                else { throw DriverError.anisette }
                waited += 1
                guard waited <= maxWaitMessages else { throw DriverError.anisette }
            }
        }

        func exchange(_ url: URL, _ fields: Headers) async throws -> [String: Any] {
            let body = try Data.plist(["Header": Headers(), "Request": fields])
            let result = try await transport.request(url, headers: headers, body: body).plist().dict("Response")
            if let status = result["Status"] as? [String: Any], status["ec"] as? Int != 0 {
                throw DriverError.anisette
            }
            return result
        }

        try await expect("GiveIdentifier")
        try await socket.send(JSONEncoder().encode(["identifier": encoded(identifier)]))
        try await expect("GiveStartProvisioningData")
        let start = try await exchange(endpoints.start, [:])
        try await socket.send(JSONEncoder().encode(["spim": start.string("spim")]))
        let finish = try await expect("GiveEndProvisioningData")
        let apple = try await exchange(endpoints.finish, ["cpim": finish.string("cpim")])
        try await socket.send(JSONEncoder().encode(["ptm": apple.string("ptm"), "tk": apple.string("tk")]))
        let success = try await expect("ProvisioningSuccess")
        guard let adi = try Data(base64Encoded: success.string("adi_pb")), !adi.isEmpty else {
            throw DriverError.anisette
        }
        return adi
    }

    func headers() async throws -> Headers {
        let body = try JSONEncoder().encode(["identifier": Self.encoded(device.identifier),
                                             "adi_pb": device.adi.base64EncodedString()])
        let data = try await transport.request(base.appendingPathComponent("v3/get_headers"),
                                               headers: ["Content-Type": "application/json"], body: body)
        let reply = try Self.json(data)
        var result = common
        result["X-Apple-I-Client-Time"] = ISO8601DateFormatter().string(from: Date())
        for key in ["X-Apple-I-MD", "X-Apple-I-MD-M", "X-Apple-I-MD-RINFO"] {
            result[key] = try reply.string(key)
        }
        return result
    }
}
