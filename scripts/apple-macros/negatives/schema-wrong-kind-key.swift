// EXPECT: has no member 'openAsset'
import AppIntents
@AppEntity(schema: .photos.openAsset) struct Wrong {}
