import AppIntents
import Foundation
import UniformTypeIdentifiers

// 3.INIX-097: schema macros from several domains (photos, mail, files, system). Shapes follow Apple's schema templates
// (https://developer.apple.com/documentation/appintents/app-schema-domains); nothing here ran on a device.

// MARK: photos

@AppEnum(schema: .photos.assetType)
public enum PhotoAssetType: String {
    case photo, video
    public static let caseDisplayRepresentations: [Self: DisplayRepresentation] = [.photo: "Photo", .video: "Video"]
}

@AppEnum(schema: .photos.filterType)
public enum PhotoFilterType: String {
    case original
    public static let caseDisplayRepresentations: [Self: DisplayRepresentation] = [.original: "Original"]
}

// No AppEntity conformance, no @Property: the macro supplies both (as in Apple's template).
@available(iOS 27, macOS 27, *)
@AppEntity(schema: .photos.asset)
public struct PhotoEntity {
    public static let defaultQuery = PhotoQuery()
    public let id: String
    public var creationDate: Date?
    public var location: String? { nil }
    public var assetType: PhotoAssetType?
    public var isFavorite: Bool
    public var isHidden: Bool
    public var hasSuggestedEdits: Bool { false }
    public var aperture: Double?
    public var exposure: Double?
    public var saturation: Double?
    public var warmth: Double?
    public var filter: PhotoFilterType?
    public var isPortraitModeEnabled: Bool?
    public var displayRepresentation: DisplayRepresentation { "photo" }
    public init(id: String) {
        self.id = id; isFavorite = false; isHidden = false
    }
}

@available(iOS 27, macOS 27, *)
public struct PhotoQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [PhotoEntity] { identifiers.map(PhotoEntity.init) }
}

@available(iOS 27, macOS 27, *)
@AppIntent(schema: .photos.openAsset)
public struct OpenPhotoIntent: OpenIntent {
    public var target: PhotoEntity
    public init() { target = PhotoEntity(id: "") }
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 27, macOS 27, *)
@AppIntent(schema: .photos.deleteAssets)
public struct DeletePhotosIntent: DeleteIntent {
    public var entities: [PhotoEntity]
    public init() { entities = [] }
    public func perform() async throws -> some IntentResult { .result() }
}

// MARK: mail

@AppEntity(schema: .mail.account)
public struct MailAccountEntity {
    public static let defaultQuery = MailAccountQuery()
    public let id: String
    public var name: String
    public var emailAddress: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(name)") }
    public init(id: String) { self.id = id; name = id; emailAddress = id }
}

public struct MailAccountQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [MailAccountEntity] { identifiers.map(MailAccountEntity.init) }
}

@AppEntity(schema: .mail.draft)
public struct MailDraftEntity {
    public static let defaultQuery = MailDraftQuery()
    public let id: String
    public var to: [IntentPerson]
    public var cc: [IntentPerson]
    public var bcc: [IntentPerson]
    public var subject: String?
    public var body: AttributedString?
    public var attachments: [IntentFile]
    public var account: MailAccountEntity
    public var displayRepresentation: DisplayRepresentation { "draft" }
    public init(id: String) {
        self.id = id; to = []; cc = []; bcc = []; attachments = []; account = MailAccountEntity(id: "a")
    }
}

public struct MailDraftQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [MailDraftEntity] { identifiers.map(MailDraftEntity.init) }
}

// No conformance written at all, as for Apple's mail.sendDraft template.
@AppIntent(schema: .mail.sendDraft)
public struct SendDraftIntent {
    public static let title: LocalizedStringResource = "Send draft"
    public var target: MailDraftEntity
    public var sendLaterDate: Date?
    public init() { target = MailDraftEntity(id: "") }
    public func perform() async throws -> some IntentResult { .result() }
}

// MARK: files / system

@AppEntity(schema: .files.file)
public struct FileItemEntity: FileEntity {
    public static let defaultQuery = FileItemQuery()
    public static var supportedContentTypes: [UTType] { [.data] }
    public let id: FileEntityIdentifier
    public var creationDate: Date?
    public var fileModificationDate: Date?
    public var displayRepresentation: DisplayRepresentation { "file" }
    public init(id: FileEntityIdentifier) { self.id = id }
}

public struct FileItemQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [FileEntityIdentifier]) async throws -> [FileItemEntity] { identifiers.map(FileItemEntity.init) }
}

@AppIntent(schema: .files.openFile)
public struct OpenFileIntent: OpenIntent {
    public var target: FileItemEntity
    public init() { target = FileItemEntity(id: .draft(identifier: "")) }
    public func perform() async throws -> some IntentResult { .result() }
}

@AppIntent(schema: .files.renameFile)
public struct RenameFileIntent {
    public static let title: LocalizedStringResource = "Rename file"
    public var target: FileItemEntity
    public var newName: String
    public init() { target = FileItemEntity(id: .draft(identifier: "")); newName = "" }
    public func perform() async throws -> some IntentResult { .result() }
}

@available(iOS 27, macOS 27, *)
@AppIntent(schema: .system.searchInApp)
public struct SearchInAppIntent: ShowInAppSearchResultsIntent {
    public static let searchScopes: [StringSearchScope] = [.general]
    public var criteria: StringSearchCriteria
    public init() { criteria = StringSearchCriteria(term: "") }
    public func perform() async throws -> some IntentResult { .result() }
}

// MARK: deprecated Assistant* spellings

@AssistantEnum(schema: .photos.assetType)
public enum LegacyAssetType: String {
    case photo
    public static let caseDisplayRepresentations: [Self: DisplayRepresentation] = [.photo: "Photo"]
}

@AssistantEntity(schema: .mail.account)
public struct LegacyAccountEntity {
    public static let defaultQuery = LegacyAccountQuery()
    public let id: String
    public var name: String
    public var emailAddress: String
    public var displayRepresentation: DisplayRepresentation { DisplayRepresentation(title: "\(name)") }
}

public struct LegacyAccountQuery: EntityQuery {
    public init() {}
    public func entities(for identifiers: [String]) async throws -> [LegacyAccountEntity] { [] }
}

@available(iOS 27, macOS 27, *)
@AssistantIntent(schema: .photos.openAsset)
public struct LegacyOpenPhotoIntent: OpenIntent {
    public var target: PhotoEntity
    public init() { target = PhotoEntity(id: "") }
    public func perform() async throws -> some IntentResult { .result() }
}

// MARK: model delegation (internal SDK macro)

@available(iOS 27, macOS 27, *)
@_ModelDelegationIntent()
public struct DelegateIntent {
    public static let title: LocalizedStringResource = "Delegate"
    public static var supportedFeatures: _ModelDelegationFeatures { [.systemAssistant] }
    public init() {}
    func respond() async throws {}
}
