import Foundation

// Command-line helper placed in Contents/Helpers. It inherits the app sandbox (com.apple.security.inherit), so it can only be spawned by the app.
FileHandle.standardOutput.write(Data("lab-helper \(CommandLine.arguments.dropFirst().joined(separator: " "))\n".utf8))
