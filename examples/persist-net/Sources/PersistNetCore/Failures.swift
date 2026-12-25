import Foundation

// Raw codes are the public Apple values (NSURLError, NSCocoaError, Security errSec*), so the maps run without the Apple frameworks.

public enum NetFailure: Error, Equatable {
    case offline, timedOut, cancelled, tlsRejected, atsBlocked, cellularDenied, other(Int)
}

public func classify(urlErrorCode code: Int) -> NetFailure {
    switch code {
    case -1009, -1005: return .offline  // notConnectedToInternet, networkConnectionLost
    case -1001: return .timedOut
    case -999: return .cancelled
    case -1200, -1202, -1203: return .tlsRejected  // secureConnectionFailed, serverCertificateUntrusted, serverCertificateHasUnknownRoot
    case -1022: return .atsBlocked  // appTransportSecurityRequiresSecureConnection
    case -1020: return .cellularDenied  // dataNotAllowed
    default: return .other(code)
    }
}

public enum FileFailure: Error, Equatable {
    case denied, missing, diskFull, other(Int)
}

public func classify(cocoaCode code: Int) -> FileFailure {
    switch code {
    case 257, 513: return .denied  // fileReadNoPermission, fileWriteNoPermission
    case 4, 260: return .missing  // fileNoSuchFile, fileReadNoSuchFile
    case 640: return .diskFull  // fileWriteOutOfSpace
    default: return .other(code)
    }
}

public enum KeychainFailure: Error, Equatable {
    case notFound, duplicate, missingEntitlement, authFailed, userCancelled, interactionNotAllowed, other(Int32)
}

public func classify(osStatus status: Int32) -> KeychainFailure {
    switch status {
    case -25300: return .notFound
    case -25299: return .duplicate
    case -34018: return .missingEntitlement  // the signed app lacks keychain-access-groups
    case -25293: return .authFailed
    case -128: return .userCancelled
    case -25308: return .interactionNotAllowed  // device locked or UI not allowed
    default: return .other(status)
    }
}

public enum MigrationFailure: Error, Equatable {
    case downgrade(from: Int, to: Int)
    case noPath(from: Int, to: Int)
}

/// Schema versions (SQLite `user_version`, Core Data model versions) and the single step each version has.
public struct MigrationPlan: Sendable {
    public let steps: [Int: Int]
    public init(steps: [Int: Int]) { self.steps = steps }

    public func path(from: Int, to: Int) throws(MigrationFailure) -> [Int] {
        if to < from { throw .downgrade(from: from, to: to) }
        var out = [from], at = from
        while at < to {
            guard let next = steps[at], next > at, next <= to else { throw .noPath(from: from, to: to) }
            out.append(next); at = next
        }
        return out
    }
}

/// App Transport Security as the Info.plist describes it: https always, plain http only to listed exception domains or local networking.
public func atsAllows(_ url: URL, allowsLocalNetworking: Bool, exceptionDomains: Set<String>) -> Bool {
    guard let scheme = url.scheme?.lowercased(), let host = url.host?.lowercased() else { return false }
    if scheme == "https" { return true }
    guard scheme == "http" else { return false }
    let local = host == "localhost" || host.hasSuffix(".local") || host.range(of: #"^\d+\.\d+\.\d+\.\d+$"#, options: .regularExpression) != nil
    return exceptionDomains.contains(host) || (allowsLocalNetworking && local)
}

/// Compares two hex digests without an early exit on the first differing byte.
public func constantTimeEqual(_ a: String, _ b: String) -> Bool {
    let x = Array(a.utf8), y = Array(b.utf8)
    var diff = x.count ^ y.count
    for i in 0..<min(x.count, y.count) { diff |= Int(x[i] ^ y[i]) }
    return diff == 0
}
