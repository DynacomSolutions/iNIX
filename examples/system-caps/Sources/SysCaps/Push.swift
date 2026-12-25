// APNs registration needs the application object of each platform; the token arrives in the app delegate (not run).
#if os(macOS)
import AppKit
public enum PushProbe { @MainActor public static func register() { NSApplication.shared.registerForRemoteNotifications() } }
#elseif os(watchOS)
import WatchKit
public enum PushProbe { @MainActor public static func register() { WKApplication.shared().registerForRemoteNotifications() } }
#else
import UIKit
public enum PushProbe { @MainActor public static func register() { UIApplication.shared.registerForRemoteNotifications() } }
#endif
