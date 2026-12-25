import Foundation
import PackagePlugin

@main
struct CodegenPlugin: BuildToolPlugin {
    func createBuildCommands(context: PluginContext, target: Target) throws -> [Command] {
        let out = context.pluginWorkDirectoryURL.appending(path: "Generated.swift")
        return [
            .buildCommand(
                displayName: "Codegen \(target.name)",
                executable: try context.tool(named: "Codegen").url,
                arguments: [out.path],
                inputFiles: [],
                outputFiles: [out]
            )
        ]
    }
}
