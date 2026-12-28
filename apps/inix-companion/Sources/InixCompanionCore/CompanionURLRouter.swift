import Foundation

public struct ProbeStatusReport: Codable, Equatable, Sendable {
    public let bundleIdentifier: String
    public let profileUUID: String
    public let teamIdentifier: String?
    public let creationDate: Date
    public let expirationDate: Date
    public let recordedAt: Date
    public let dataMarker: String
    public let untrustedExternalInput: Bool

    public init(
        bundleIdentifier: String,
        profileUUID: String,
        teamIdentifier: String?,
        creationDate: Date,
        expirationDate: Date,
        recordedAt: Date,
        dataMarker: String,
        untrustedExternalInput: Bool = false
    ) {
        self.bundleIdentifier = bundleIdentifier
        self.profileUUID = profileUUID
        self.teamIdentifier = teamIdentifier
        self.creationDate = creationDate
        self.expirationDate = expirationDate
        self.recordedAt = recordedAt
        self.dataMarker = dataMarker
        self.untrustedExternalInput = untrustedExternalInput
    }
}

public enum CompanionRoute: Equatable, Sendable {
    case refreshAll
    case refresh(bundleIdentifier: String)
    case status
    case probeReport(ProbeStatusReport)
}

public enum CompanionURLRouterError: Error, Equatable, Sendable {
    case unsupportedScheme(String?)
    case unknownHost(String?)
    case missingQueryItem(String)
    case invalidBundleIdentifier(String)
    case invalidDate(String)
}

public enum CompanionURLRouter {
    public static let scheme = "inix"
    public static let maxBundleIdentifierLength = 255

    /// Strictly validates reverse-DNS bundle identifiers:
    /// `^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$`, max length 255, ASCII only.
    public static func isValidBundleIdentifier(_ value: String) -> Bool {
        guard !value.isEmpty, value.utf8.count <= maxBundleIdentifierLength else {
            return false
        }
        // Reject any non-ASCII, control, bidi, whitespace, or path characters outright.
        for scalar in value.unicodeScalars {
            let v = scalar.value
            let isAlphaNum = (v >= 0x30 && v <= 0x39) || (v >= 0x41 && v <= 0x5A) || (v >= 0x61 && v <= 0x7A)
            let isAllowedPunct = (v == 0x2D || v == 0x2E) // '-' or '.'
            if !isAlphaNum && !isAllowedPunct {
                return false
            }
        }
        let labels = value.split(separator: ".", omittingEmptySubsequences: false)
        guard labels.count >= 2 else {
            return false
        }
        for label in labels where label.isEmpty {
            return false
        }
        return true
    }

    public static func parse(_ url: URL) throws -> CompanionRoute {
        guard let components = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            throw CompanionURLRouterError.unknownHost(nil)
        }
        guard let urlScheme = components.scheme?.lowercased(), urlScheme == scheme else {
            throw CompanionURLRouterError.unsupportedScheme(components.scheme)
        }

        let host = components.host?.lowercased()
        switch host {
        case "refresh-all":
            return .refreshAll

        case "refresh":
            guard let bundleID = queryValue("bundleId", in: components), !bundleID.isEmpty else {
                throw CompanionURLRouterError.missingQueryItem("bundleId")
            }
            guard isValidBundleIdentifier(bundleID) else {
                throw CompanionURLRouterError.invalidBundleIdentifier(bundleID)
            }
            return .refresh(bundleIdentifier: bundleID)

        case "status":
            return .status

        case "probe-status":
            guard let bundleID = queryValue("bundleId", in: components), !bundleID.isEmpty else {
                throw CompanionURLRouterError.missingQueryItem("bundleId")
            }
            guard isValidBundleIdentifier(bundleID) else {
                throw CompanionURLRouterError.invalidBundleIdentifier(bundleID)
            }
            guard let uuid = queryValue("uuid", in: components), !uuid.isEmpty else {
                throw CompanionURLRouterError.missingQueryItem("uuid")
            }
            guard let creationText = queryValue("creation", in: components), !creationText.isEmpty else {
                throw CompanionURLRouterError.missingQueryItem("creation")
            }
            guard let expirationText = queryValue("expiration", in: components), !expirationText.isEmpty else {
                throw CompanionURLRouterError.missingQueryItem("expiration")
            }
            guard let creationDate = parseISODate(creationText) else {
                throw CompanionURLRouterError.invalidDate(creationText)
            }
            guard let expirationDate = parseISODate(expirationText) else {
                throw CompanionURLRouterError.invalidDate(expirationText)
            }
            let recordedText = queryValue("recordedAt", in: components)
            let recordedDate = recordedText.flatMap(parseISODate) ?? Date()
            let report = ProbeStatusReport(
                bundleIdentifier: bundleID,
                profileUUID: uuid,
                teamIdentifier: queryValue("teamId", in: components),
                creationDate: creationDate,
                expirationDate: expirationDate,
                recordedAt: recordedDate,
                dataMarker: queryValue("marker", in: components) ?? "",
                untrustedExternalInput: true
            )
            return .probeReport(report)

        default:
            throw CompanionURLRouterError.unknownHost(components.host)
        }
    }

    public static func url(for route: CompanionRoute) -> URL {
        var components = URLComponents()
        components.scheme = scheme

        switch route {
        case .refreshAll:
            components.host = "refresh-all"

        case let .refresh(bundleIdentifier):
            components.host = "refresh"
            components.queryItems = [URLQueryItem(name: "bundleId", value: bundleIdentifier)]

        case .status:
            components.host = "status"

        case let .probeReport(report):
            components.host = "probe-status"
            var items = [
                URLQueryItem(name: "bundleId", value: report.bundleIdentifier),
                URLQueryItem(name: "uuid", value: report.profileUUID),
                URLQueryItem(name: "creation", value: formatISODate(report.creationDate)),
                URLQueryItem(name: "expiration", value: formatISODate(report.expirationDate)),
                URLQueryItem(name: "recordedAt", value: formatISODate(report.recordedAt)),
                URLQueryItem(name: "marker", value: report.dataMarker),
            ]
            if let teamID = report.teamIdentifier, !teamID.isEmpty {
                items.append(URLQueryItem(name: "teamId", value: teamID))
            }
            components.queryItems = items
        }

        return components.url!
    }

    private static func queryValue(_ name: String, in components: URLComponents) -> String? {
        components.queryItems?.first(where: { $0.name == name })?.value
    }

    private static func parseISODate(_ value: String) -> Date? {
        let fractional = ISO8601DateFormatter()
        fractional.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = fractional.date(from: value) {
            return date
        }
        let standard = ISO8601DateFormatter()
        standard.formatOptions = [.withInternetDateTime]
        return standard.date(from: value)
    }

    private static func formatISODate(_ date: Date) -> String {
        let formatter = ISO8601DateFormatter()
        formatter.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return formatter.string(from: date)
    }
}
