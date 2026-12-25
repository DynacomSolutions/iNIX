// EXPECT: '@AppEntity(schema:)' declares an entity schema and cannot be applied to an enum
import AppIntents
@available(iOS 27, macOS 27, *)
@AppEntity(schema: .photos.asset) enum NotAnEntity { case a }
