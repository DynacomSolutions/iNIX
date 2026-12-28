// A Swift XCUITest-compatible driver for the isolated dxrun WindowServer.
// Compiled into a macOS UI test target only. The app runs as a separate process.
import Darwin
import Foundation
import XCTest

@MainActor
final class XCUIApplication {
    enum State { case notRunning, runningForeground, runningBackground }
    var buttons: XCUIElementQuery { XCUIElementQuery(app: self, role: "AXButton") }
    var staticTexts: XCUIElementQuery { XCUIElementQuery(app: self, role: "AXStaticText") }
    var textFields: XCUIElementQuery { XCUIElementQuery(app: self, role: "AXTextField") }
    var sliders: XCUIElementQuery { XCUIElementQuery(app: self, role: "AXSlider") }
    var checkBoxes: XCUIElementQuery { XCUIElementQuery(app: self, role: "AXCheckBox") }
    var windows: XCUIElementQuery { XCUIElementQuery(app: self, role: "AXWindow") }
    var launchArguments: [String] = []
    var launchEnvironment: [String: String] = [:]
    private let identifier: String
    private var pid: pid_t = 0
    private var channel: UnsafeMutablePointer<FILE>?

    init(bundleIdentifier: String = ProcessInfo.processInfo.environment["INIX_TARGET_APP_ID"] ?? "") {
        identifier = bundleIdentifier
    }

    func launch() {
        terminate()
        let variables = ProcessInfo.processInfo.environment
        guard let executable = variables["INIX_APPKIT_EXECUTABLE"],
              let library = variables["INIX_APPKIT_AGENT"],
              !identifier.isEmpty, identifier == variables["INIX_TARGET_APP_ID"] else {
            XCTFail("Cannot launch \(identifier). The AppKit driver supports only the test target app.")
            return
        }
        var pair = [Int32](repeating: -1, count: 2)
        guard socketpair(AF_UNIX, SOCK_STREAM, 0, &pair) == 0 else {
            XCTFail("socketpair: \(String(cString: strerror(errno)))")
            return
        }
        var yes: Int32 = 1
        _ = setsockopt(pair[0], SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout.size(ofValue: yes)))
        guard fcntl(pair[0], F_SETFD, FD_CLOEXEC) == 0, let stream = fdopen(pair[0], "r") else {
            close(pair[0])
            close(pair[1])
            XCTFail("Could not open the AppKit channel")
            return
        }
        var environment = variables.merging(launchEnvironment) { _, new in new }
        environment["INIX_APPKIT_FD"] = String(pair[1])
        environment["DYLD_INSERT_LIBRARIES"] = library
        let argv = ([executable] + launchArguments).map { strdup($0) } + [nil]
        let envp = environment.map { strdup("\($0.key)=\($0.value)") } + [nil]
        defer { (argv + envp).forEach { free($0) } }
        let result = posix_spawn(&pid, executable, nil, nil, argv, envp)
        // Only the app can keep the peer open. If it exits before the first
        // reply, the state request must see EOF immediately.
        close(pair[1])
        guard result == 0 else {
            fclose(stream)
            pid = 0
            XCTFail("Could not launch \(executable): \(String(cString: strerror(result)))")
            return
        }
        channel = stream
        let reply = request("state")
        guard reply["bundle"] as? String == identifier, reply["pid"] as? Int32 == pid else {
            if !reply.isEmpty { XCTFail("Unexpected process on the AppKit channel") }
            terminate()
            return
        }
    }

    var state: State {
        guard pid > 0 else { return .notRunning }
        return request("state")["active"] as? Bool == true ? .runningForeground : .runningBackground
    }

    func terminate() {
        guard pid > 0 else { return }
        if let channel { fclose(channel) }
        channel = nil
        kill(pid, SIGTERM)
        var status: Int32 = 0
        while waitpid(pid, &status, 0) < 0 && errno == EINTR {}
        pid = 0
        if status != 0 && status != SIGTERM {
            XCTFail("The app exited with wait status \(status)")
        }
    }

    fileprivate func request(_ operation: String, role: String = "", key: String = "",
                             timeout: TimeInterval = 0) -> [String: Any] {
        guard let channel else { XCTFail("The app has not launched"); return [:] }
        do {
            var bytes = try JSONSerialization.data(withJSONObject: ["action": operation, "role": role,
                                                                      "key": key, "timeout": timeout])
            bytes.append(10)
            let sent = bytes.withUnsafeBytes { buffer -> Bool in
                var offset = 0
                while offset < buffer.count {
                    let n = write(fileno(channel), buffer.baseAddress! + offset, buffer.count - offset)
                    if n < 0 && errno == EINTR { continue }
                    guard n > 0 else { return false }
                    offset += n
                }
                return true
            }
            var line: UnsafeMutablePointer<CChar>?
            var capacity = 0
            defer { free(line) }
            guard sent, getline(&line, &capacity, channel) > 0, let line else {
                XCTFail("AppKit channel closed during \(operation)")
                return [:]
            }
            let data = Data(bytes: line, count: strlen(line))
            guard let result = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                XCTFail("Invalid AppKit reply")
                return [:]
            }
            if let message = result["error"] as? String { XCTFail(message) }
            return result
        } catch {
            XCTFail("AppKit \(operation): \(error)")
            return [:]
        }
    }
}

@MainActor
struct XCUIElementQuery {
    let app: XCUIApplication
    let role: String
    subscript(identifier: String) -> XCUIElement {
        XCUIElement(app: app, role: role, key: identifier)
    }
}

@MainActor
struct XCUIElement {
    let app: XCUIApplication
    let role: String
    let key: String

    private func resolve(_ operation: String = "query") -> [String: Any] {
        let result = app.request(operation, role: role, key: key)
        if result["exists"] as? Bool == false { XCTFail("No \(role) matching '\(key)'") }
        return result
    }

    var exists: Bool { waitForExistence(timeout: 0) }
    var label: String { resolve()["label"] as? String ?? "" }
    var value: Any? { resolve()["value"] }
    func waitForExistence(timeout: TimeInterval) -> Bool {
        app.request("query", role: role, key: key, timeout: timeout)["exists"] as? Bool == true
    }
    func click() { _ = resolve("click") }
}
