import WatchConnectivity

// isPaired and isWatchAppInstalled exist on the iPhone only: this must compile for iOS and fail for watchOS (INIX-036 negative).
func watchAskedIfPaired() -> Bool {
    WCSession.default.isPaired && WCSession.default.isWatchAppInstalled
}
