import Foundation

@main
enum SysCapsMain {
    // Never executed (nothing here runs on Apple hardware); it only references every probe so the linker keeps each framework.
    static func main() async throws {
        _ = try await NotifyProbe.requestAuthorisation()
        _ = try await StoreProbe.products()
        _ = try await CloudProbe.accountStatus()
        _ = GroupProbe.containerURL()
        _ = LinkProbe.route(URL(string: "inixcaps://settings")!)
        _ = OpenNoteIntent()
        let location = LocationProbe()
        location.start()
        withExtendedLifetime(location) {}
        await PushProbe.register()
        #if os(iOS) || os(tvOS) || os(visionOS)
        BackgroundProbe.register()
        #endif
    }
}
