import CloudKit

/// CloudKit private database. Needs an iCloud account and a provisioned container (not run).
public enum CloudProbe {
    public static let containerID = "iCloud.uk.co.dynacom.inix.syscaps"

    public static func accountStatus() async throws -> CKAccountStatus { try await CKContainer(identifier: containerID).accountStatus() }

    public static func save(title: String) async throws -> CKRecord.ID {
        let record = CKRecord(recordType: "Note")
        record["title"] = title as CKRecordValue
        return try await CKContainer(identifier: containerID).privateCloudDatabase.save(record).recordID
    }
}
