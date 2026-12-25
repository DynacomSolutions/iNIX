import UIKit

// A symbol the deployment target does not have: must fail with "is only available in iOS 99".
@available(iOS 99, *) func futureOnly() {}
@MainActor func callsFuture() { futureOnly() }
