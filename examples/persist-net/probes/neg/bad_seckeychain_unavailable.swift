import Security

// SecKeychain* is macOS only; the SDK marks it unavailable on iOS and tvOS.
func bad() {
    var keychain: SecKeychain?
    _ = SecKeychainCopyDefault(&keychain)
}
