import Foundation
import CCompanion

/// A flat, uncompressed IPA, with a fixed allow-list of regular files.
/// Sizes and CRCs are known up front. No descriptors, ZIP64 or path extraction.
struct Archive {
    private var body = Data()
    private var directory = Data()
    private var count: UInt16 = 0

    mutating func add(_ file: String, _ bytes: Data, executable: Bool = false) throws {
        let name = Data(file.utf8)
        guard let length = UInt16(exactly: name.count), let size = UInt32(exactly: bytes.count),
              let offset = UInt32(exactly: body.count), count < UInt16.max else { throw DriverError.archive }
        var fields = Data()
        fields.appendLE(UInt16(20))         // ZIP 2.0
        fields.appendLE(UInt16(0x0800))     // UTF-8
        fields.appendLE(UInt16(0))          // stored
        fields.appendLE(UInt16(0))
        fields.appendLE(UInt16(0x21))       // DOS epoch
        fields.appendLE(bytes.borrowed(inix_crc32))
        fields.appendLE(size)
        fields.appendLE(size)
        fields.appendLE(length)
        fields.appendLE(UInt16(0))
        body.appendLE(UInt32(0x04034b50))
        body.append(fields)
        body.append(name)
        body.append(bytes)
        directory.appendLE(UInt32(0x02014b50))
        directory.appendLE(UInt16(0x0314))  // Unix, ZIP 2.0
        directory.append(fields)
        directory.appendLE(UInt32(0))
        directory.appendLE(UInt16(0))
        directory.appendLE(UInt32(executable ? 0o100755 : 0o100644) << 16)
        directory.appendLE(offset)
        directory.append(name)
        count += 1
    }

    mutating func finish() throws -> Data {
        guard let length = UInt32(exactly: directory.count), let offset = UInt32(exactly: body.count) else {
            throw DriverError.archive
        }
        body.append(directory)
        body.appendLE(UInt32(0x06054b50))
        body.appendLE(UInt32(0))
        body.appendLE(count)
        body.appendLE(count)
        body.appendLE(length)
        body.appendLE(offset)
        body.appendLE(UInt16(0))
        return body
    }
}

struct SignedBundle: Sendable {
    let executable: Data
    let resources: Data

    func archive(_ product: Product, profile: Data) throws -> Data {
        let root = "Payload/" + product.name + ".app/"
        var archive = Archive()
        try archive.add(root + product.name, executable, executable: true)
        try archive.add(root + "Info.plist", product.info)
        try archive.add(root + "embedded.mobileprovision", profile)
        for iconName in product.icons.keys.sorted() {
            if let iconData = product.icons[iconName] {
                try archive.add(root + iconName, iconData)
            }
        }
        try archive.add(root + "_CodeSignature/CodeResources", resources)
        return try archive.finish()
    }
}

protocol BundleSigner: Sendable {
    func sign(product: Product, profile: Data, entitlements: Data, pem: Data, certificate: Data) throws -> SignedBundle
}

#if os(iOS) || INIX_TEST_SIGNER
struct DeviceSigner: BundleSigner {
    func sign(product: Product, profile: Data, entitlements: Data, pem: Data, certificate: Data) throws -> SignedBundle {
        let files = FileManager.default
        let app = files.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".app", isDirectory: true)
        try files.createDirectory(at: app, withIntermediateDirectories: false,
                                  attributes: [.posixPermissions: 0o700])
        defer { try? files.removeItem(at: app) }
        let executable = app.appendingPathComponent(product.name)
        let info = app.appendingPathComponent("Info.plist")
        let mobileprovision = app.appendingPathComponent("embedded.mobileprovision")
        try product.executable.write(to: executable)
        try files.setAttributes([.posixPermissions: 0o755], ofItemAtPath: executable.path)
        try product.info.write(to: info)
        try profile.write(to: mobileprovision)
        for (iconName, iconData) in product.icons {
            guard Product.allowedIconFiles.contains(iconName) else { throw DriverError.signing }
            let iconURL = app.appendingPathComponent(iconName)
            try iconData.write(to: iconURL)
            try files.setAttributes([.posixPermissions: 0o644], ofItemAtPath: iconURL.path)
        }
        let ok = pem.borrowed { key in certificate.borrowed { cert in
            entitlements.borrowed { inix_sign_bundle(app.path, key, cert, $0) }
        } }
        guard ok == 1, try Data(contentsOf: info) == product.info,
              try Data(contentsOf: mobileprovision) == profile else { throw DriverError.signing }
        for (iconName, iconData) in product.icons {
            guard try Data(contentsOf: app.appendingPathComponent(iconName)) == iconData else {
                throw DriverError.signing
            }
        }
        return try SignedBundle(executable: Data(contentsOf: executable),
                                resources: Data(contentsOf: app.appendingPathComponent("_CodeSignature/CodeResources")))
    }
}
#endif
