import Foundation
import PackagePlugin

@main
struct HostInfoPlugin: CommandPlugin {
    func performCommand(context: PluginContext, arguments: [String]) async throws {
        let tool = try context.tool(named: "Codegen").url
        let out = context.pluginWorkDirectoryURL.appending(path: "HostInfo.swift")
        let p = Process()
        p.executableURL = tool
        p.arguments = [out.path]
        try p.run()
        p.waitUntilExit()
        print("host-info: ran \(tool.path) exit \(p.terminationStatus)")
        print(try String(contentsOf: out, encoding: .utf8), terminator: "")
    }
}
