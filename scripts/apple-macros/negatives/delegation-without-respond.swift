// EXPECT: '@_ModelDelegationIntent' requires 'func respond() async throws'
import AppIntents
@available(iOS 27, macOS 27, *)
@_ModelDelegationIntent() struct D {
    static var supportedFeatures: _ModelDelegationFeatures { [.systemAssistant] }
}
