import Foundation

// 7.INIX-290: custom-scheme and universal-link routing through NSUserActivity, from the 5.INIX-027 Links.swift shape. Compile and link only: nothing here has run.
// probe: universal-links
func route(_ url: URL) -> String? {
    guard url.scheme == "inixcaps" || (url.scheme == "https" && url.host == "caps.inix.example") else { return nil }
    return url.pathComponents.filter { $0 != "/" }.first ?? url.host
}

func runProbe() async {
    let activity = NSUserActivity(activityType: NSUserActivityTypeBrowsingWeb)
    activity.webpageURL = URL(string: "https://caps.inix.example/note/1")
    print(activity.webpageURL.flatMap(route) as Any, route(URL(string: "inixcaps://settings")!) as Any)
}
