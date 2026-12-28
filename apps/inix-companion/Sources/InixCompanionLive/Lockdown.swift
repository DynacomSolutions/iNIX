import CCompanion
import Dispatch
import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
import InixCompanionCore

struct PairingRecord: Sendable {
    let hostID: String
    let systemID: String
    let hostCertificate: Data
    let hostKey: Data
    let peer: Data

    init(data: Data) throws {
        do {
            let record = try data.plist()
            hostID = try record.string("HostID")
            systemID = try record.string("SystemBUID")
            hostCertificate = try record.bytes("HostCertificate")
            hostKey = try record.bytes("HostPrivateKey")
            peer = try record.bytes("DeviceCertificate")
        } catch {
            throw DriverError.pairing
        }
    }
}

protocol DeviceChannel: AnyObject {
    func startTLS(using pairing: PairingRecord) throws
    func write(_ data: Data) throws
    func read(_ count: Int) throws -> Data
    /// Wake a blocked reader without closing its descriptor or touching TLS.
    func interrupt()
}

typealias Dial = @Sendable (String, UInt16) throws -> DeviceChannel

final class TunnelChannel: DeviceChannel {
    private let channel: OpaquePointer

    init(address: String, port: UInt16) throws {
        // The user starts a local VPN. Never attempt public routing or a DNS lookup.
        let timeout = Int32(URLSessionConfiguration.ephemeral.timeoutIntervalForRequest)
        guard !address.utf8.contains(0), let channel = inix_channel_open(address, port, timeout) else {
            throw DriverError.tunnel
        }
        self.channel = channel
    }

    deinit { inix_channel_close(channel) }

    func interrupt() { inix_channel_interrupt(channel) }

    func startTLS(using pairing: PairingRecord) throws {
        let status = pairing.hostCertificate.borrowed { host in
            pairing.hostKey.borrowed { key in
                pairing.peer.borrowed { inix_channel_tls(channel, host, key, $0) }
            }
        }
        guard status == 1 else { throw DriverError.pairing }
    }

    func write(_ data: Data) throws {
        guard data.borrowed({ inix_channel_write(channel, $0) }) == 1 else { throw DriverError.channel }
    }

    func read(_ count: Int) throws -> Data {
        guard count > 0 else { throw DriverError.badFrame }
        // Grow as bytes arrive. A forged length must not allocate a multi-GB buffer.
        var result = Data()
        while result.count < count {
            var part = Data(count: min(count - result.count, Int(getpagesize())))
            let ok = part.withUnsafeMutableBytes { raw in
                inix_channel_read(channel, raw.bindMemory(to: UInt8.self).baseAddress, raw.count)
            }
            guard ok == 1 else { throw DriverError.channel }
            result.append(part)
        }
        return result
    }
}

extension DeviceChannel {
    func send(_ body: [String: Any]) throws {
        let raw = try Data.plist(body)
        guard let length = UInt32(exactly: raw.count) else { throw DriverError.badFrame }
        var data = Data()
        data.appendLE(length.byteSwapped)
        data.append(raw)
        try write(data)
    }

    func receive() throws -> [String: Any] {
        let length = try read(4).little(0, as: UInt32.self).byteSwapped
        guard length > 0 else { throw DriverError.badFrame }
        let response = try read(Int(length)).plist()
        guard response["Error"] == nil, response["ErrorDescription"] == nil else { throw DriverError.service }
        return response
    }
}

/// Wi-Fi lockdown drops the host's other services when the device stops
/// receiving replies. Only this worker reads or writes the heartbeat channel.
private final class Heartbeat: @unchecked Sendable {
    private let channel: DeviceChannel
    private let finished = DispatchGroup()

    init(_ channel: DeviceChannel) {
        self.channel = channel
        DispatchQueue.global(qos: .utility).async(group: finished) { [self] in
            do {
                while try self.channel.receive().string("Command") == "Marco" {
                    try self.channel.send(["Command": "Polo"])
                }
            } catch {
                // shutdown() interrupts receive. A device disconnect also
                // terminates its services, whose own errors reach the caller.
            }
        }
    }

    func stop() {
        channel.interrupt()
        finished.wait()
    }
}

final class Lockdown {
    private let channel: DeviceChannel
    private let address: String
    private let pairing: PairingRecord
    private let dial: Dial
    private let sessionID: String
    private var heartbeat: Heartbeat?

    init(address: String, pairing: PairingRecord, udid: String, dial: @escaping Dial) throws {
        self.address = address
        self.pairing = pairing
        self.dial = dial
        let control = try dial(address, 62078)
        channel = control
        try control.send(["Label": "iNIX", "Request": "StartSession",
                          "HostID": pairing.hostID, "SystemBUID": pairing.systemID])
        let session = try control.receive()
        guard session["EnableSessionSSL"] as? Bool == true else { throw DriverError.pairing }
        sessionID = try session.string("SessionID")
        try control.startTLS(using: pairing)
        try control.send(["Label": "iNIX", "Request": "GetValue", "Key": "UniqueDeviceID"])
        guard try control.receive().string("Value") == udid else { throw DriverError.setupMismatch }
        heartbeat = try Heartbeat(service("com.apple.mobile.heartbeat"))
    }

    deinit { heartbeat?.stop() }

    func stop() {
        guard let heartbeat else { return }
        try? channel.send(["Label": "iNIX", "Request": "StopSession", "SessionID": sessionID])
        heartbeat.stop()
        self.heartbeat = nil
    }

    private func service(_ name: String) throws -> DeviceChannel {
        try channel.send(["Label": "iNIX", "Request": "StartService", "Service": name])
        let response = try channel.receive()
        guard let value = response["Port"] as? Int, let port = UInt16(exactly: value), port != 0,
              response["Service"] as? String == name else { throw DriverError.service }
        // Wi-Fi lockdown services require paired TLS. Never send the IPA over plaintext.
        guard response["EnableServiceSSL"] as? Bool == true else { throw DriverError.pairing }
        let service = try dial(address, port)
        try service.startTLS(using: pairing)
        return service
    }

    private func lookup(_ identifier: String) throws -> [String: Any] {
        let proxy = try service("com.apple.mobile.installation_proxy")
        try proxy.send(["Command": "Lookup", "ClientOptions": [
            "BundleIDs": [identifier], "ReturnAttributes": ["CFBundleIdentifier", "CFBundleVersion", "Path"]
        ]])
        let response = try proxy.receive()
        let app = try response.dict("LookupResult").dict(identifier)
        guard response["Status"] as? String == "Complete", app["CFBundleIdentifier"] as? String == identifier
        else { throw DriverError.install }
        return app
    }

    func installedPath(_ identifier: String) throws -> String {
        try lookup(identifier).string("Path")
    }

    func installedProfiles() throws -> [Data] {
        let agent = try service("com.apple.misagent")
        try agent.send(["MessageType": "CopyAll", "ProfileType": "Provisioning"])
        let response = try agent.receive()
        guard response["Status"] as? Int == 0, let profiles = response["Payload"] as? [Data] else {
            throw DriverError.service
        }
        return profiles
    }

    func upgrade(_ artifact: SignedArtifact, version: String) throws {
        try Task.checkCancellation()
        let afc = FileConduit(channel: try service("com.apple.afc"))
        let path = "/PublicStaging/" + UUID().uuidString + ".ipa"
        defer { try? afc.remove(path) }
        try afc.upload(artifact.ipaData, to: path)
        let proxy = try service("com.apple.mobile.installation_proxy")
        try Task.checkCancellation()
        try proxy.send(["Command": "Upgrade", "PackagePath": path, "ClientOptions": [String: String]()])
        // Reaching 100% is not confirmation. The last response must be Complete.
        while true {
            let response = try proxy.receive()
            let stage = try response.string("Status")
            if stage == "Complete" { break }
            guard stage != "Error" && stage != "Failed" else { throw DriverError.install }
        }
        guard try lookup(artifact.bundleIdentifier).string("CFBundleVersion") == version else {
            throw DriverError.install
        }
    }
}

/// Apple File Conduit uses little-endian 64-bit fields, unlike the plist framing.
final class FileConduit {
    private let channel: DeviceChannel
    private var sequence: UInt64 = 0

    init(channel: DeviceChannel) { self.channel = channel }

    private enum Operation: UInt64 {
        case status = 1, remove = 8, mkdir = 9, open = 13, opened = 14, write = 16, close = 20
    }

    private static let magic = Data("CFA6LPAA".utf8)

    @discardableResult
    private func send(_ op: Operation, arguments: Data, payload: Data = Data()) throws -> UInt64 {
        let length = UInt64(40 + arguments.count)
        var request = Self.magic
        request.appendLE(length + UInt64(payload.count))
        request.appendLE(length)
        let number = sequence
        sequence += 1
        request.appendLE(number)
        request.appendLE(op.rawValue)
        request.append(arguments)
        try channel.write(request)
        if !payload.isEmpty { try channel.write(payload) }
        let reply = try channel.read(40)
        guard reply.prefix(8) == Self.magic,
              try reply.little(8, as: UInt64.self) == 48,
              try reply.little(16, as: UInt64.self) == 48,
              try reply.little(24, as: UInt64.self) == number else { throw DriverError.badFrame }
        let type = try reply.little(32, as: UInt64.self)
        let value = try channel.read(8).little(0, as: UInt64.self)
        if op == .open && type == Operation.opened.rawValue { return value }
        guard op != .open, type == Operation.status.rawValue,
              value == 0 || (op == .mkdir && value == 16) else { throw DriverError.service }
        return value
    }

    func upload(_ data: Data, to path: String) throws {
        try send(.mkdir, arguments: Data("/PublicStaging\0".utf8))
        var args = Data()
        args.appendLE(UInt64(3)) // AFC_FOPEN_WRONLY
        args.append(Data((path + "\0").utf8))
        var handle = Data()
        handle.appendLE(try send(.open, arguments: args))
        var closed = false
        defer { if !closed { _ = try? send(.close, arguments: handle) } }
        // Use the system's I/O block size for each streamed packet.
        for range in stride(from: 0, to: data.count, by: Int(BUFSIZ)) {
            try Task.checkCancellation()
            try send(.write, arguments: handle, payload: data[range..<min(data.count, range + Int(BUFSIZ))])
        }
        try send(.close, arguments: handle)
        closed = true
    }

    func remove(_ path: String) throws {
        try send(.remove, arguments: Data((path + "\0").utf8))
    }
}
