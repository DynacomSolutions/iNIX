import CCore
import CxxKit
import Foundation
import ObjCKit
import ShareCore

// usage: inix-macos-cli [--name NAME] [--hex TEXT]
func cliReport(name: String, text: String) -> String {
    var counter = cxxkit.Counter()
    counter.bump(Int32(ccore_add(2, 3)))
    let hex = FoundationKit.hex(Data(text.utf8))
    return "\(OKGreeter.greeting(for: name)) \(String(counter.label())) hex=\(hex)"
}

func option(_ flag: String, default value: String) -> String {
    let args = CommandLine.arguments
    guard let i = args.firstIndex(of: flag), i + 1 < args.count else { return value }
    return args[i + 1]
}

print(cliReport(name: option("--name", default: "macos"), text: option("--hex", default: "inix")))
