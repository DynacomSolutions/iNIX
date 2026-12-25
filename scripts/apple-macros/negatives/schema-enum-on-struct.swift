// EXPECT: '@AppEnum(schema:)' can only be applied to an enum
import AppIntents
@AppEnum(schema: .photos.assetType) struct NotAnEnum {}
