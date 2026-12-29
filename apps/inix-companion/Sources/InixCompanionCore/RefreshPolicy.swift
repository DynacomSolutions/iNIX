import Foundation

public enum RefreshPolicyConstants {
    /// Default renewal window: 24 hours before profile expiry.
    public static let defaultRefreshBeforeExpiry: TimeInterval = 86_400

    /// Layer A short-cycle test override: 6d 23h 55m before expiry.
    /// With a 7-day Personal Team profile, renewal triggers at T0 + 5 minutes.
    public static let layerATestRefreshBeforeExpiry: TimeInterval = 604_500

    /// Standard free Apple ID Personal Team provisioning profile lifetime (7 days).
    public static let freeTeamProfileLifetime: TimeInterval = 604_800

    /// Default failure alert window: warn when renewal fails before day 6 (24h left).
    public static let defaultFailureAlertThreshold: TimeInterval = 86_400

    /// Free Personal Team simultaneous active app limit.
    public static let maxActiveFreeTeamApps: Int = 3

    /// Free Personal Team rolling 7-day App ID limit.
    public static let maxFreeTeamAppIDs: Int = 10

    /// Background refresh task identifier registered in Info.plist.
    public static let backgroundRefreshTaskIdentifier = "dev.dynacom.inix.companion.refresh"
}

public struct RefreshConfiguration: Codable, Equatable, Sendable {
    public var refreshBeforeExpiry: TimeInterval
    public var anisetteURL: URL
    public var failureAlertThreshold: TimeInterval
    public var liveContainerExportEnabled: Bool
    public var allowInsecureLocalhost: Bool

    public init(
        refreshBeforeExpiry: TimeInterval = RefreshPolicyConstants.defaultRefreshBeforeExpiry,
        anisetteURL: URL = URL(string: "https://anisette.example.invalid")!,
        failureAlertThreshold: TimeInterval = RefreshPolicyConstants.defaultFailureAlertThreshold,
        liveContainerExportEnabled: Bool = false,
        allowInsecureLocalhost: Bool = true
    ) {
        self.refreshBeforeExpiry = refreshBeforeExpiry
        self.anisetteURL = anisetteURL
        self.failureAlertThreshold = failureAlertThreshold
        self.liveContainerExportEnabled = liveContainerExportEnabled
        self.allowInsecureLocalhost = allowInsecureLocalhost
    }

    public static let defaultConfiguration = RefreshConfiguration()

    public func isAnisetteURLValid() -> Bool {
        Self.validateAnisetteURL(anisetteURL, allowInsecureLocalhost: allowInsecureLocalhost)
    }

    public static func validateAnisetteURL(_ url: URL, allowInsecureLocalhost: Bool = true) -> Bool {
        guard let scheme = url.scheme?.lowercased(), let host = url.host, !host.isEmpty else {
            return false
        }
        // Reject embedded credentials (e.g. https://user:pass@host).
        if url.user != nil || url.password != nil {
            return false
        }
        let lowerHost = host.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        // Reject RFC 2606 / placeholder .invalid hosts.
        if lowerHost == "invalid" || lowerHost.hasSuffix(".invalid") {
            return false
        }
        // Reject control characters or whitespace in host.
        if lowerHost.unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7F || CharacterSet.whitespaces.contains($0) }) {
            return false
        }
        if scheme == "https" {
            return true
        }
        if scheme == "http" && allowInsecureLocalhost {
            return lowerHost == "localhost" || lowerHost == "127.0.0.1" || lowerHost == "::1"
        }
        return false
    }

    /// Produces a safe, redacted, truncated representation of a URL string for
    /// error messages and notifications (strips credentials, query, and fragment).
    public static func redactedURLDescription(_ raw: String, maxLength: Int = 120) -> String {
        let sanitized: String
        if let components = URLComponents(string: raw) {
            var copy = components
            copy.user = nil
            copy.password = nil
            copy.query = nil
            copy.fragment = nil
            sanitized = copy.string ?? "<invalid-url>"
        } else {
            sanitized = "<invalid-url>"
        }
        let noControl = String(sanitized.unicodeScalars.map { scalar in
            (scalar.value < 0x20 || scalar.value == 0x7F) ? "?" : Character(scalar)
        })
        if noControl.count <= maxLength {
            return noControl
        }
        return String(noControl.prefix(maxLength)) + "..."
    }
}

public struct ManagedAppRecord: Codable, Equatable, Identifiable, Sendable {
    public var id: String { bundleIdentifier }
    public let bundleIdentifier: String
    public var displayName: String
    public var teamIdentifier: String
    public var profileUUID: String
    public var installedAt: Date
    public var expiresAt: Date
    public var isCompanion: Bool
    public var usesLiveContainer: Bool
    public var appIDsUsed: [String]
    public var lastRefreshAt: Date?
    public var lastRefreshError: String?
    public var lastRollbackVerified: Bool?

    public init(
        bundleIdentifier: String,
        displayName: String,
        teamIdentifier: String,
        profileUUID: String,
        installedAt: Date,
        expiresAt: Date,
        isCompanion: Bool = false,
        usesLiveContainer: Bool = false,
        appIDsUsed: [String]? = nil,
        lastRefreshAt: Date? = nil,
        lastRefreshError: String? = nil,
        lastRollbackVerified: Bool? = nil
    ) {
        self.bundleIdentifier = bundleIdentifier
        self.displayName = displayName
        self.teamIdentifier = teamIdentifier
        self.profileUUID = profileUUID
        self.installedAt = installedAt
        self.expiresAt = expiresAt
        self.isCompanion = isCompanion
        self.usesLiveContainer = usesLiveContainer
        self.appIDsUsed = appIDsUsed ?? [bundleIdentifier]
        self.lastRefreshAt = lastRefreshAt
        self.lastRefreshError = lastRefreshError
        self.lastRollbackVerified = lastRollbackVerified
    }

    public func remainingTTL(at now: Date) -> TimeInterval {
        expiresAt.timeIntervalSince(now)
    }

    public func isExpired(at now: Date) -> Bool {
        expiresAt <= now
    }
}

public struct SlotSummary: Equatable, Sendable {
    public let activeAppsUsed: Int
    public let activeAppsLimit: Int
    public let appIDsUsed: Int
    public let appIDsLimit: Int
    public let liveContainerApps: Int

    public var activeAppsRemaining: Int {
        max(0, activeAppsLimit - activeAppsUsed)
    }

    public var appIDsRemaining: Int {
        max(0, appIDsLimit - appIDsUsed)
    }

    public var canAddActiveApp: Bool {
        activeAppsUsed < activeAppsLimit
    }

    public var isAtAppIDCeiling: Bool {
        appIDsUsed >= appIDsLimit
    }

    public init(
        activeAppsUsed: Int,
        activeAppsLimit: Int = RefreshPolicyConstants.maxActiveFreeTeamApps,
        appIDsUsed: Int,
        appIDsLimit: Int = RefreshPolicyConstants.maxFreeTeamAppIDs,
        liveContainerApps: Int = 0
    ) {
        self.activeAppsUsed = activeAppsUsed
        self.activeAppsLimit = activeAppsLimit
        self.appIDsUsed = appIDsUsed
        self.appIDsLimit = appIDsLimit
        self.liveContainerApps = liveContainerApps
    }
}

public enum SlotAdmissionResult: Equatable, Sendable {
    case allowed
    case deniedAppLimit(used: Int, limit: Int)
    case deniedAppIDLimit(used: Int, limit: Int)
}

public enum SlotTracker {
    public static func summarise(
        apps: [ManagedAppRecord],
        activeAppsLimit: Int = RefreshPolicyConstants.maxActiveFreeTeamApps,
        appIDsLimit: Int = RefreshPolicyConstants.maxFreeTeamAppIDs
    ) -> SlotSummary {
        let activeCount = apps.filter { !$0.usesLiveContainer }.count
        let liveContainerCount = apps.filter(\.usesLiveContainer).count
        let uniqueAppIDs = Set(apps.flatMap(\.appIDsUsed))
        return SlotSummary(
            activeAppsUsed: activeCount,
            activeAppsLimit: activeAppsLimit,
            appIDsUsed: uniqueAppIDs.count,
            appIDsLimit: appIDsLimit,
            liveContainerApps: liveContainerCount
        )
    }

    public static func canInstall(
        app: ManagedAppRecord,
        existingApps: [ManagedAppRecord],
        activeAppsLimit: Int = RefreshPolicyConstants.maxActiveFreeTeamApps,
        appIDsLimit: Int = RefreshPolicyConstants.maxFreeTeamAppIDs
    ) -> SlotAdmissionResult {
        // Re-installing an existing app replaces it in place.
        let others = existingApps.filter { $0.bundleIdentifier != app.bundleIdentifier }
        let projectedActive = others.filter { !$0.usesLiveContainer }.count + (app.usesLiveContainer ? 0 : 1)
        if projectedActive > activeAppsLimit {
            return .deniedAppLimit(used: projectedActive, limit: activeAppsLimit)
        }

        let projectedAppIDs = Set(others.flatMap(\.appIDsUsed)).union(app.appIDsUsed)
        if projectedAppIDs.count > appIDsLimit {
            return .deniedAppIDLimit(used: projectedAppIDs.count, limit: appIDsLimit)
        }

        return .allowed
    }

    public static func formatRemainingTTL(_ seconds: TimeInterval) -> String {
        if seconds <= 0 {
            return "Expired"
        }
        let totalMinutes = Int(seconds / 60)
        let days = totalMinutes / (24 * 60)
        let hours = (totalMinutes % (24 * 60)) / 60
        let minutes = totalMinutes % 60
        if days > 0 {
            return "\(days)d \(hours)h \(minutes)m"
        }
        if hours > 0 {
            return "\(hours)h \(minutes)m"
        }
        return "\(max(1, minutes))m"
    }
}

public enum RefreshDecision: Equatable, Sendable {
    case skip(remaining: TimeInterval)
    case refreshDue(remaining: TimeInterval)
    case expired(overdue: TimeInterval)
}

public enum RefreshState: Equatable, Sendable {
    case idle
    case fetchingAnisette
    case renewingProfile
    case resigning
    case verifyingSignature
    case installing
    case succeeded(newExpiration: Date)
    case rolledBack(reason: String, preservedExpiration: Date)
    case unverifiedRollback(reason: String, preservedExpiration: Date)
}

public enum NotificationDecision: Equatable, Sendable {
    case none
    case scheduleExpiryWarning(fireAt: Date, title: String, body: String)
    case sendImmediateFailureAlert(title: String, body: String)
}

public enum RefreshPolicy {
    public static func evaluate(
        expiresAt: Date,
        now: Date,
        refreshBeforeExpiry: TimeInterval = RefreshPolicyConstants.defaultRefreshBeforeExpiry
    ) -> RefreshDecision {
        let remaining = expiresAt.timeIntervalSince(now)
        if remaining <= 0 {
            return .expired(overdue: -remaining)
        }
        if remaining <= max(0, refreshBeforeExpiry) {
            return .refreshDue(remaining: remaining)
        }
        return .skip(remaining: remaining)
    }

    public static func notificationForRefreshFailure(
        appName: String,
        bundleIdentifier: String,
        expiresAt: Date,
        now: Date,
        errorMessage: String,
        alertBeforeExpiry: TimeInterval = RefreshPolicyConstants.defaultFailureAlertThreshold,
        language: AppLanguage = .enGB
    ) -> NotificationDecision {
        let remaining = expiresAt.timeIntervalSince(now)
        if remaining <= alertBeforeExpiry {
            let ttlText = CompanionLocalizer.formatRemainingTTL(remaining, language: language)
            return .sendImmediateFailureAlert(
                title: CompanionLocalizer.format("notification.failure.title", language: language, appName),
                body: CompanionLocalizer.format(
                    "notification.failure.body",
                    language: language,
                    bundleIdentifier,
                    errorMessage,
                    ttlText
                )
            )
        }

        let fireAt = expiresAt.addingTimeInterval(-alertBeforeExpiry)
        return .scheduleExpiryWarning(
            fireAt: fireAt,
            title: CompanionLocalizer.format("notification.expiry_warning.title", language: language, appName),
            body: CompanionLocalizer.format(
                "notification.expiry_warning.body",
                language: language,
                bundleIdentifier,
                errorMessage
            )
        )
    }
}

public struct RefreshStateMachine: Equatable, Sendable {
    public private(set) var state: RefreshState = .idle
    public let preservedExpiration: Date
    public private(set) var signatureVerified: Bool = false

    public init(preservedExpiration: Date) {
        self.preservedExpiration = preservedExpiration
    }

    public mutating func beginAnisetteFetch() {
        state = .fetchingAnisette
        signatureVerified = false
    }

    public mutating func beginProfileRenewal() {
        state = .renewingProfile
    }

    public mutating func beginResign() {
        state = .resigning
    }

    public mutating func beginSignatureVerification() {
        state = .verifyingSignature
    }

    public mutating func markSignatureVerified() {
        signatureVerified = true
    }

    /// Atomic guard: installation cannot begin unless signature verification passed.
    public mutating func beginInstall() -> Bool {
        guard signatureVerified else {
            rollback(reason: "Signature verification did not pass before install")
            return false
        }
        state = .installing
        return true
    }

    public mutating func markSucceeded(newExpiration: Date) {
        state = .succeeded(newExpiration: newExpiration)
    }

    public mutating func rollback(reason: String) {
        signatureVerified = false
        state = .rolledBack(reason: reason, preservedExpiration: preservedExpiration)
    }

    public mutating func markUnverifiedRollback(reason: String) {
        signatureVerified = false
        state = .unverifiedRollback(reason: reason, preservedExpiration: preservedExpiration)
    }
}
