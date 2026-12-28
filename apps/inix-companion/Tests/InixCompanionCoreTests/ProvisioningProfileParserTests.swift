import XCTest
@testable import InixCompanionCore

final class ProvisioningProfileParserTests: XCTestCase {
    private func makePlistString(
        uuid: String = "11111111-2222-3333-4444-555555555555",
        name: String = "iNIX Personal Team Profile",
        teamID: String = "ABCDE12345",
        creationISO: String = "2026-01-01T00:00:00Z",
        expirationISO: String = "2026-01-08T00:00:00Z"
    ) -> String {
        """
        <?xml version="1.0" encoding="UTF-8"?>
        <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
        <plist version="1.0">
        <dict>
            <key>UUID</key>
            <string>\(uuid)</string>
            <key>Name</key>
            <string>\(name)</string>
            <key>TeamIdentifier</key>
            <array>
                <string>\(teamID)</string>
            </array>
            <key>CreationDate</key>
            <date>\(creationISO)</date>
            <key>ExpirationDate</key>
            <date>\(expirationISO)</date>
            <key>ProvisionedDevices</key>
            <array>
                <string>00008110-0000000000000001</string>
            </array>
            <key>Entitlements</key>
            <dict>
                <key>application-identifier</key>
                <string>\(teamID).dev.dynacom.inix.probe</string>
                <key>get-task-allow</key>
                <true/>
                <key>custom-int-one</key>
                <integer>1</integer>
            </dict>
        </dict>
        </plist>
        """
    }

    private func makeCMSWrappedProfile(
        uuid: String = "11111111-2222-3333-4444-555555555555",
        name: String = "iNIX Personal Team Profile",
        teamID: String = "ABCDE12345",
        creationISO: String = "2026-01-01T00:00:00Z",
        expirationISO: String = "2026-01-08T00:00:00Z"
    ) -> Data {
        let prefix = Data([0x30, 0x82, 0x05, 0x00, 0x06, 0x09, 0x2A, 0x86])
        let plist = makePlistString(
            uuid: uuid,
            name: name,
            teamID: teamID,
            creationISO: creationISO,
            expirationISO: expirationISO
        )
        let suffix = Data([0xA0, 0x82, 0x01, 0x00, 0xDE, 0xAD, 0xBE, 0xEF])
        return prefix + Data(plist.utf8) + suffix
    }

    func testParsesValidCMSWrappedProfileAndDistinguishesBoolFromIntOne() throws {
        let data = makeCMSWrappedProfile()
        let profile = try ProvisioningProfileParser.parse(cmsData: data)

        XCTAssertEqual(profile.uuid, "11111111-2222-3333-4444-555555555555")
        XCTAssertEqual(profile.name, "iNIX Personal Team Profile")
        XCTAssertEqual(profile.primaryTeamIdentifier, "ABCDE12345")
        XCTAssertEqual(profile.provisionedDevices, ["00008110-0000000000000001"])
        XCTAssertEqual(profile.applicationIdentifier, "ABCDE12345.dev.dynacom.inix.probe")
        XCTAssertEqual(profile.entitlements["get-task-allow"], .bool(true))
        XCTAssertEqual(profile.entitlements["custom-int-one"], .int(1))
        XCTAssertEqual(profile.expirationDate.timeIntervalSince(profile.creationDate), 604_800, accuracy: 1.0)
    }

    func testRejectsBareUnsignedPlistByDefault() {
        let barePlist = Data(makePlistString().utf8)
        XCTAssertThrowsError(try ProvisioningProfileParser.parse(cmsData: barePlist)) { error in
            XCTAssertEqual(error as? ProvisioningProfileParserError, .unsignedPlistRejected)
        }
        XCTAssertNoThrow(try ProvisioningProfileParser.parse(cmsData: barePlist, allowUnsignedPlist: true))
    }

    func testRejectsEmptyDataAndTruncatedEnvelope() {
        XCTAssertThrowsError(try ProvisioningProfileParser.parse(cmsData: Data())) { error in
            XCTAssertEqual(error as? ProvisioningProfileParserError, .emptyData)
        }

        let truncated = Data("<?xml version=\"1.0\"?><plist><dict>".utf8)
        XCTAssertThrowsError(try ProvisioningProfileParser.parse(cmsData: truncated)) { error in
            XCTAssertEqual(error as? ProvisioningProfileParserError, .plistNotFound)
        }
    }

    func testRejectsMissingRequiredField() {
        let plist = """
        <?xml version="1.0" encoding="UTF-8"?>
        <plist version="1.0">
        <dict>
            <key>Name</key>
            <string>Missing UUID</string>
        </dict>
        </plist>
        """
        XCTAssertThrowsError(try ProvisioningProfileParser.parse(cmsData: Data(plist.utf8), allowUnsignedPlist: true)) { error in
            XCTAssertEqual(error as? ProvisioningProfileParserError, .missingRequiredField("UUID"))
        }
    }
}
