// EXPECT: '@AppIntent(schema:)' needs a schema key path such as '.photos.openAsset'
import AppIntents
@AppIntent(schema: AppSchema.Intent.photos.openAsset) struct Spelled {}
