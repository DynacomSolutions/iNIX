import UIKit

// UIApplication.shared is NS_EXTENSION_UNAVAILABLE_IOS: compiling this with -application-extension must fail.
func openURLFromExtension(_ url: URL) {
    UIApplication.shared.open(url)
}
