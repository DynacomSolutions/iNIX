import Foundation

public enum EntitlementValue: Equatable, Sendable {
    case string(String)
    case bool(Bool)
    case int(Int)
    case stringArray([String])
    case other(String)

    public var displayString: String {
        switch self {
        case let .string(value): return value
        case let .bool(value): return value ? "true" : "false"
        case let .int(value): return String(value)
        case let .stringArray(values): return values.joined(separator: ", ")
        case let .other(description): return description
        }
    }
}

public struct ProvisioningProfile: Equatable, Sendable {
    public let uuid: String
    public let name: String
    public let teamIdentifiers: [String]
    public let creationDate: Date
    public let expirationDate: Date
    public let provisionedDevices: [String]
    public let entitlements: [String: EntitlementValue]

    public var primaryTeamIdentifier: String? {
        teamIdentifiers.first
    }

    public var applicationIdentifier: String? {
        if case let .string(value) = entitlements["application-identifier"] {
            return value
        }
        return nil
    }

    public init(
        uuid: String,
        name: String,
        teamIdentifiers: [String],
        creationDate: Date,
        expirationDate: Date,
        provisionedDevices: [String],
        entitlements: [String: EntitlementValue]
    ) {
        self.uuid = uuid
        self.name = name
        self.teamIdentifiers = teamIdentifiers
        self.creationDate = creationDate
        self.expirationDate = expirationDate
        self.provisionedDevices = provisionedDevices
        self.entitlements = entitlements
    }

    public func isExpired(at now: Date) -> Bool {
        expirationDate <= now
    }

    public func remainingTTL(at now: Date) -> TimeInterval {
        expirationDate.timeIntervalSince(now)
    }
}

public enum ProvisioningProfileParserError: Error, Equatable, Sendable {
    case emptyData
    case plistNotFound
    case malformedPlist(String)
    case missingRequiredField(String)
}

public enum ProvisioningProfileParser {
    private static let xmlHeaderToken = Data("<?xml".utf8)
    private static let plistStartToken = Data("<plist".utf8)
    private static let plistEndToken = Data("</plist>".utf8)

    public static func parse(fileURL: URL) throws -> ProvisioningProfile {
        let data = try Data(contentsOf: fileURL)
        return try parse(cmsData: data)
    }

    /// Safely extracts the embedded XML property list from a CMS-signed
    /// `.mobileprovision` envelope without invoking external tools.
    public static func extractPlistData(from cmsData: Data) throws -> Data {
        guard !cmsData.isEmpty else {
            throw ProvisioningProfileParserError.emptyData
        }

        let startIndex: Data.Index
        if let plistRange = cmsData.range(of: plistStartToken) {
            if let xmlRange = cmsData.range(of: xmlHeaderToken, in: cmsData.startIndex..<plistRange.lowerBound) {
                startIndex = xmlRange.lowerBound
            } else {
                startIndex = plistRange.lowerBound
            }
        } else {
            throw ProvisioningProfileParserError.plistNotFound
        }

        guard let endRange = cmsData.range(of: plistEndToken, in: startIndex..<cmsData.endIndex) else {
            throw ProvisioningProfileParserError.plistNotFound
        }

        return cmsData.subdata(in: startIndex..<endRange.upperBound)
    }

    public static func parse(cmsData: Data) throws -> ProvisioningProfile {
        let plistData = try extractPlistData(from: cmsData)

        let rawObject: Any
        do {
            rawObject = try PropertyListSerialization.propertyList(
                from: plistData,
                options: [],
                format: nil
            )
        } catch {
            throw ProvisioningProfileParserError.malformedPlist(error.localizedDescription)
        }

        guard let dictionary = rawObject as? [String: Any] else {
            throw ProvisioningProfileParserError.malformedPlist("Root plist object is not a dictionary")
        }

        guard let uuid = dictionary["UUID"] as? String, !uuid.isEmpty else {
            throw ProvisioningProfileParserError.missingRequiredField("UUID")
        }
        guard let name = dictionary["Name"] as? String, !name.isEmpty else {
            throw ProvisioningProfileParserError.missingRequiredField("Name")
        }
        guard let creationDate = dictionary["CreationDate"] as? Date else {
            throw ProvisioningProfileParserError.missingRequiredField("CreationDate")
        }
        guard let expirationDate = dictionary["ExpirationDate"] as? Date else {
            throw ProvisioningProfileParserError.missingRequiredField("ExpirationDate")
        }

        let teamIdentifiers = dictionary["TeamIdentifier"] as? [String] ?? []
        let provisionedDevices = dictionary["ProvisionedDevices"] as? [String] ?? []

        var entitlements: [String: EntitlementValue] = [:]
        if let rawEntitlements = dictionary["Entitlements"] as? [String: Any] {
            for (key, value) in rawEntitlements {
                entitlements[key] = convertEntitlementValue(value)
            }
        }

        return ProvisioningProfile(
            uuid: uuid,
            name: name,
            teamIdentifiers: teamIdentifiers,
            creationDate: creationDate,
            expirationDate: expirationDate,
            provisionedDevices: provisionedDevices,
            entitlements: entitlements
        )
    }

    private static func convertEntitlementValue(_ value: Any) -> EntitlementValue {
        if let boolValue = value as? Bool {
            return .bool(boolValue)
        }
        if let intValue = value as? Int {
            return .int(intValue)
        }
        if let stringValue = value as? String {
            return .string(stringValue)
        }
        if let arrayValue = value as? [String] {
            return .stringArray(arrayValue)
        }
        return .other(String(describing: value))
    }
}
