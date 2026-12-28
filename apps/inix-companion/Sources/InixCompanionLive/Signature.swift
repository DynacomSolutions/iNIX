import Foundation
import CCompanion

/// Verifies the thin arm64/SHA-256 format produced by our pinned signer. Reject
/// alternate code directories, extra signed components and ad hoc signatures.
struct MachOSignature {
    let executable: Data
    let codeLimit: Int
    let blobs: [Int: Data]

    private static func word(_ data: Data, _ offset: Int) throws -> Int {
        Int(try data.little(offset, as: UInt32.self).byteSwapped)
    }

    init(executable: Data) throws {
        self.executable = executable
        guard executable.count >= 32, try executable.little(0, as: UInt32.self) == 0xfeedfacf,
              try executable.little(4, as: UInt32.self) == 0x0100000c,
              try executable.little(12, as: UInt32.self) == 2 else { throw DriverError.signature }
        let end = 32 + Int(try executable.little(20, as: UInt32.self))
        guard end <= executable.count else { throw DriverError.signature }
        var index = 32
        var signature: Int?
        for _ in 0..<(try executable.little(16, as: UInt32.self)) {
            let cmd: UInt32 = try executable.little(index)
            let size = Int(try executable.little(index + 4, as: UInt32.self))
            guard size >= 8, index + size <= end else { throw DriverError.signature }
            if cmd == 0x1d { // LC_CODE_SIGNATURE
                let offset = Int(try executable.little(index + 8, as: UInt32.self))
                let length = Int(try executable.little(index + 12, as: UInt32.self))
                guard signature == nil, size == 16, offset >= end, offset + length == executable.count else {
                    throw DriverError.signature
                }
                signature = offset
            }
            index += size
        }
        guard index == end, let signature, try Self.word(executable, signature) == 0xfade0cc0 else {
            throw DriverError.signature
        }
        codeLimit = signature
        let limit = signature + (try Self.word(executable, signature + 4))
        let count = try Self.word(executable, signature + 8)
        let start = signature + 12 + count * 8
        guard start <= limit, limit <= executable.count else { throw DriverError.signature }
        var found = [Int: Data]()
        var ranges = [Range<Int>]()
        for i in 0..<count {
            let slot = try Self.word(executable, signature + 12 + i * 8)
            let offset = signature + (try Self.word(executable, signature + 16 + i * 8))
            guard [0, 2, 5, 7, 0x10000].contains(slot), found[slot] == nil,
                  offset >= start, offset + 8 <= limit else { throw DriverError.signature }
            let length = try Self.word(executable, offset + 4)
            let range = offset..<(offset + length)
            guard length >= 8, range.upperBound <= limit, !ranges.contains(where: { $0.overlaps(range) }) else {
                throw DriverError.signature
            }
            found[slot] = executable.subdata(in: range)
            ranges.append(range)
        }
        blobs = found
    }

    func verify(product: Product, team: String, resources: Data, profile: Data, certificate: Data) throws {
        guard let directory = blobs[0], let cms = blobs[0x10000], let entitlements = blobs[5],
              directory.count >= 52, try Self.word(directory, 0) == 0xfade0c02,
              try Self.word(cms, 0) == 0xfade0b01, try Self.word(entitlements, 0) == 0xfade7171,
              try Self.word(directory, 8) >= 0x20200, try Self.word(directory, 12) & 2 == 0,
              try Self.word(directory, 32) == codeLimit, directory[36] == 32, directory[37] == 2,
              (1...31).contains(directory[39]) else { throw DriverError.signature }
        let signature = Data(cms.dropFirst(8))
        let verified = directory.borrowed { data in signature.borrowed { message in
            certificate.borrowed { inix_verify_signature(data, message, $0) }
        } }
        guard verified == 1 else { throw DriverError.signature }
        let page = 1 << Int(directory[39])
        let hashes = try Self.word(directory, 16)
        let special = try Self.word(directory, 24)
        let pages = try Self.word(directory, 28)
        guard (5...7).contains(special), hashes >= 52 + special * 32, hashes + pages * 32 <= directory.count,
              pages == (codeLimit + page - 1) / page else { throw DriverError.signature }

        func match(_ name: String, at field: Int) throws {
            let position = try Self.word(directory, field)
            let value = Data((name + "\0").utf8)
            guard position >= 52, position + value.count <= hashes - special * 32,
                  directory[position..<(position + value.count)] == value else { throw DriverError.signature }
        }
        try match(product.identifier, at: 20)
        try match(team, at: 48)
        func verifySlot(_ slot: Int, _ data: Data?) throws {
            let position = hashes + slot * 32
            let digest = try data?.sha256() ?? Data(repeating: 0, count: 32)
            guard directory[position..<(position + 32)] == digest else { throw DriverError.signature }
        }
        for i in 0..<pages {
            try verifySlot(i, Data(executable[(i * page)..<min(codeLimit, (i + 1) * page)]))
        }
        let seals: [Int: Data] = [1: product.info, 3: resources]
        for i in 1...special { try verifySlot(-i, seals[i] ?? blobs[i]) }
        let actual = try Data(entitlements.dropFirst(8)).plist()
        let expected = try ProfileTrust.entitlements(team: team, identifier: product.identifier).plist()
        guard (actual as NSDictionary).isEqual(to: expected),
              try resources.plist().dict("files2").dict("embedded.mobileprovision").bytes("hash2") == profile.sha256()
        else { throw DriverError.signature }
    }
}
