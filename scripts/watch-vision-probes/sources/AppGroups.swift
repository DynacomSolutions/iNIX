import Foundation

// 7.INIX-290: App Groups (shared container URL and shared UserDefaults) from the 5.INIX-027 Groups.swift shape. Compile and link only: nothing here has run.
// probe: app-groups
func runProbe() async {
    let id = "group.uk.co.dynacom.inix.syscaps"
    let url = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: id)
    UserDefaults(suiteName: id)?.set(url?.path, forKey: "container")
    print(url as Any)
}
