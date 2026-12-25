// EXPECT: schema '.photos.openAsset' requires property 'target', which this type does not declare
import AppIntents
@AppIntent(schema: .photos.openAsset) struct NoTarget: OpenIntent {
    func perform() async throws -> some IntentResult { .result() }
}
