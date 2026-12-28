import Foundation
import Dispatch
import InixCompanionCore
@testable import InixCompanionLive
import XCTest

/// Models the wire, including each service's independent TLS handshake, plist
/// length headers and the two writes that form an AFC data packet.
final class PairedDevice: @unchecked Sendable {
    enum Failure {
        case none, wrongDevice, noSessionTLS, noServiceTLS, badSequence, fullDisk, rejected, disconnected, wrongVersion
    }

    let udid: String
    let identifier: String
    let version: String
    let failure: Failure
    let profiles: [Data]
    private(set) var commands: [String] = []
    private(set) var uploaded = Data()
    private(set) var path = ""
    private(set) var removed = false
    private(set) var closed = false

    // Only the heartbeat has a concurrent reader. Its queue has its own lock.
    private(set) var heartbeat = HeartbeatChannel()

    init(udid: String = "device", identifier: String = "test.app", version: String = "7",
         failure: Failure = .none, profiles: [Data] = []) {
        self.udid = udid
        self.identifier = identifier
        self.version = version
        self.failure = failure
        self.profiles = profiles
    }

    private static let ports: [String: UInt16] = [
        "com.apple.mobile.installation_proxy": 1, "com.apple.afc": 2, "com.apple.misagent": 3,
        "com.apple.mobile.heartbeat": 4
    ]

    func dial(_ address: String, _ port: UInt16) throws -> DeviceChannel {
        XCTAssertEqual(address, "10.7.0.2")
        XCTAssertTrue(port == 62078 || Self.ports.values.contains(port))
        if port == Self.ports["com.apple.mobile.heartbeat"] {
            heartbeat = HeartbeatChannel()
            return heartbeat
        }
        return Channel(device: self, port: port)
    }

    final class HeartbeatChannel: DeviceChannel {
        private let available = NSCondition()
        private let reply = DispatchSemaphore(value: 0)
        private var queue = Data()
        private var tls = false
        private(set) var stopped = false
        private(set) var replies = 0

        func startTLS(using pairing: PairingRecord) throws {
            XCTAssertEqual(pairing.peer, Data("test peer".utf8))
            tls = true
        }

        func ping() throws {
            let request = try Data.plist(["Command": "Marco"])
            available.lock()
            queue.appendLE(UInt32(request.count).byteSwapped)
            queue.append(request)
            available.signal()
            available.unlock()
            guard reply.wait(timeout: .now() + 5) == .success else {
                XCTFail("No heartbeat during transfer")
                throw DriverError.channel
            }
        }

        func read(_ count: Int) throws -> Data {
            available.lock()
            defer { available.unlock() }
            while !stopped && queue.count < count { available.wait() }
            guard !stopped else { throw DriverError.channel }
            defer { queue.removeFirst(count) }
            return Data(queue.prefix(count))
        }

        func write(_ data: Data) throws {
            XCTAssertTrue(tls)
            XCTAssertEqual(Int(try data.little(0, as: UInt32.self).byteSwapped), data.count - 4)
            XCTAssertEqual(try Data(data.dropFirst(4)).plist().string("Command"), "Polo")
            replies += 1
            reply.signal()
        }

        func interrupt() {
            available.lock()
            stopped = true
            available.signal()
            available.unlock()
        }
    }

    private final class Channel: DeviceChannel {
        let device: PairedDevice
        let port: UInt16
        var tls = false
        var queue = Data()
        var payload = 0
        var sequence: UInt64 = 0

        init(device: PairedDevice, port: UInt16) {
            self.device = device
            self.port = port
        }

        func interrupt() { XCTFail("Only a heartbeat read can block") }

        func startTLS(using pairing: PairingRecord) throws {
            XCTAssertFalse(tls)
            XCTAssertEqual(pairing.hostID, "fixture")
            XCTAssertEqual(pairing.peer, Data("test peer".utf8))
            tls = true
        }

        func read(_ count: Int) throws -> Data {
            guard count > 0, queue.count >= count, payload == 0 else { throw DriverError.channel }
            defer { queue.removeFirst(count) }
            return Data(queue.prefix(count))
        }

        func reply(_ fields: [String: Any]) throws {
            let data = try Data.plist(fields, format: .binary)
            queue.appendLE(UInt32(data.count).byteSwapped)
            queue.append(data)
        }

        func write(_ data: Data) throws {
            if port == 2 {
                XCTAssertTrue(tls)
                return try afc(data)
            }
            XCTAssertEqual(Int(try data.little(0, as: UInt32.self).byteSwapped), data.count - 4)
            let message = try Data(data.dropFirst(4)).plist()
            let command = try message.string(port == 62078 ? "Request" : port == 1 ? "Command" : "MessageType")
            XCTAssertEqual(tls, command != "StartSession")
            device.commands.append(command)
            switch command {
            case "StartSession":
                XCTAssertEqual(try message.string("HostID"), "fixture")
                XCTAssertEqual(try message.string("SystemBUID"), "fixture-system")
                try reply(["SessionID": "session", "EnableSessionSSL": device.failure != .noSessionTLS])
            case "GetValue":
                XCTAssertEqual(try message.string("Key"), "UniqueDeviceID")
                try reply(["Value": device.failure == .wrongDevice ? "unpaired" : device.udid])
            case "StartService":
                let name = try message.string("Service")
                let port = try XCTUnwrap(PairedDevice.ports[name])
                try reply(["Port": Int(port), "Service": name, "EnableServiceSSL": device.failure != .noServiceTLS])
            case "Lookup":
                XCTAssertEqual(try message.dict("ClientOptions")["BundleIDs"] as? [String], [device.identifier])
                let app = ["CFBundleIdentifier": device.identifier, "Path": "/current.app",
                           "CFBundleVersion": device.failure == .wrongVersion ? "old" : device.version]
                try reply(["Status": "Complete", "LookupResult": [device.identifier: app]])
            case "CopyAll":
                XCTAssertEqual(try message.string("ProfileType"), "Provisioning")
                try reply(["Status": 0, "Payload": device.profiles])
            case "Upgrade":
                XCTAssertTrue(device.closed)
                try device.heartbeat.ping()
                XCTAssertEqual(try message.string("PackagePath"), device.path)
                try reply(["Status": "Installing", "PercentComplete": 100])
                if device.failure == .rejected {
                    try reply(["Error": "ApplicationVerificationFailed", "ErrorDescription": "private"])
                } else if device.failure != .disconnected {
                    try reply(["Status": "Complete"])
                }
            case "StopSession":
                XCTAssertEqual(try message.string("SessionID"), "session")
            default:
                XCTFail("Unexpected request \(command)")
                throw DriverError.badFrame
            }
        }

        func afc(_ data: Data) throws {
            if payload > 0 {
                XCTAssertEqual(data.count, payload)
                if device.uploaded.isEmpty { try device.heartbeat.ping() }
                device.uploaded.append(data)
                payload = 0
                return
            }
            XCTAssertEqual(data.prefix(8), Data("CFA6LPAA".utf8))
            let length = try data.little(8, as: UInt64.self)
            XCTAssertEqual(try data.little(16, as: UInt64.self), UInt64(data.count))
            XCTAssertEqual(try data.little(24, as: UInt64.self), sequence)
            let command = try data.little(32, as: UInt64.self)
            var status: UInt64 = 0
            switch command {
            case 9:
                XCTAssertEqual(data.dropFirst(40), Data("/PublicStaging\0".utf8))
                status = 16 // Directory already exists
            case 13:
                XCTAssertEqual(try data.little(40, as: UInt64.self), 3)
                XCTAssertEqual(data.last, 0)
                device.path = String(decoding: data.dropFirst(48).dropLast(), as: UTF8.self)
                XCTAssertTrue(device.path.hasPrefix("/PublicStaging/"))
                XCTAssertTrue(device.path.hasSuffix(".ipa"))
                status = 44
            case 16:
                XCTAssertEqual(try data.little(40, as: UInt64.self), 44)
                payload = Int(length) - data.count
                XCTAssertGreaterThan(payload, 0)
                if device.failure == .fullDisk { status = 18 }
            case 20:
                XCTAssertEqual(try data.little(40, as: UInt64.self), 44)
                device.closed = true
            case 8:
                if !device.path.isEmpty { XCTAssertEqual(data.dropFirst(40), Data((device.path + "\0").utf8)) }
                device.removed = true
            default:
                XCTFail("Unexpected AFC command")
            }
            queue.append(Data("CFA6LPAA".utf8))
            queue.appendLE(UInt64(48))
            queue.appendLE(UInt64(48))
            queue.appendLE(device.failure == .badSequence ? sequence + 1 : sequence)
            queue.appendLE(UInt64(command == 13 ? 14 : 1))
            queue.appendLE(status)
            sequence += 1
        }
    }
}

final class LiveLoopbackTests: XCTestCase {
    private func pair() throws -> PairingRecord {
        try PairingRecord(data: Data.plist([
            "HostID": "fixture", "SystemBUID": "fixture-system", "HostCertificate": Data([1]),
            "HostPrivateKey": Data([2]), "DeviceCertificate": Data("test peer".utf8)
        ]))
    }

    private func session(_ device: PairedDevice) throws -> Lockdown {
        try Lockdown(address: "10.7.0.2", pairing: pair(), udid: device.udid,
                     dial: { try device.dial($0, $1) })
    }

    private var artifact: SignedArtifact {
        SignedArtifact(bundleIdentifier: "test.app", teamIdentifier: "test", profileUUID: "uuid",
                       expirationDate: Date().addingTimeInterval(3600), ipaData: Data(repeating: 0xa5, count: 20_317))
    }

    func testPairedUpgradeAndProfileReadback() throws {
        let device = PairedDevice(profiles: [Data([1, 2])])
        let connection = try session(device)
        XCTAssertEqual(try connection.installedPath("test.app"), "/current.app")
        try connection.upgrade(artifact, version: "7")
        XCTAssertEqual(try connection.installedProfiles(), device.profiles)
        connection.stop()
        connection.stop()
        XCTAssertTrue(device.heartbeat.stopped)
        XCTAssertEqual(device.heartbeat.replies, 2)
        XCTAssertTrue(device.removed)
        XCTAssertEqual(device.uploaded, artifact.ipaData)
        XCTAssertEqual(device.commands.filter { $0 != "StartService" },
                       ["StartSession", "GetValue", "Lookup", "Upgrade", "Lookup", "CopyAll", "StopSession"])
    }

    func testSessionReleaseInterruptsBlockedHeartbeat() throws {
        let device = PairedDevice()
        var connection: Lockdown? = try session(device)
        try withExtendedLifetime(connection) { try device.heartbeat.ping() }
        connection = nil
        XCTAssertTrue(device.heartbeat.stopped)
        XCTAssertEqual(device.heartbeat.replies, 1)
    }

    func testUnpairedWrongDeviceAndPlaintextServiceDoNotUpload() throws {
        XCTAssertThrowsError(try PairingRecord(data: Data.plist(["HostID": "fixture"])))
        for failure in [PairedDevice.Failure.wrongDevice, .noSessionTLS, .noServiceTLS] {
            let device = PairedDevice(failure: failure)
            XCTAssertThrowsError(try session(device).upgrade(artifact, version: "7"))
            XCTAssertTrue(device.uploaded.isEmpty)
            XCTAssertFalse(device.commands.contains("Upgrade"))
        }
        for address in ["example.org", "203.0.113.1", "127.0.0.1\0suffix", ""] {
            XCTAssertThrowsError(try TunnelChannel(address: address, port: 62078))
        }
    }

    func testIncompleteTransferClosesHandleWithoutUpgrade() throws {
        for failure in [PairedDevice.Failure.fullDisk, .badSequence] {
            let device = PairedDevice(failure: failure)
            XCTAssertThrowsError(try session(device).upgrade(artifact, version: "7"))
            XCTAssertFalse(device.commands.contains("Upgrade"))
            if failure == .fullDisk {
                XCTAssertTrue(device.removed)
                XCTAssertTrue(device.closed)
            }
        }
    }

    func testPercentCompleteDoesNotReplaceFinalStatusAndVersionReadback() throws {
        for failure in [PairedDevice.Failure.rejected, .disconnected, .wrongVersion] {
            let device = PairedDevice(failure: failure)
            XCTAssertThrowsError(try session(device).upgrade(artifact, version: "7")) { error in
                XCTAssertFalse(error.localizedDescription.contains("private"))
            }
            XCTAssertTrue(device.removed)
            XCTAssertEqual(device.commands.filter { $0 == "Upgrade" }.count, 1)
        }
    }
}
