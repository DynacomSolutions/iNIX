import ConsumerKit
import Foundation

let args = Array(CommandLine.arguments.dropFirst())
if args.first == "locale", args.count >= 3 {
    // 10.INIX-825: `ConsumerHost locale KEY TABLE [-AppleLanguages "(fr)"]`: the string KEY of TABLE in Foundation.framework of the simulator runtime
    // for the preferred languages, as JSON. check.sh asks for French ("Redo" in table "Undo") and wants the English string back on either runtime:
    // with no localisations of its own the process gets Foundation's "en", as on the Mac (10.INIX-870, docs/research/artifacts/inix-870).
    let bundle = Bundle(for: UndoManager.self)
    let out: [String: [String]] = [
        "preferredLanguages": Locale.preferredLanguages,
        "localizations": bundle.localizations.sorted(),
        "preferredLocalizations": bundle.preferredLocalizations,
        "bundle": [bundle.bundlePath],
        "value": [bundle.localizedString(forKey: args[1], value: "(missing)", table: args[2])],
    ]
    let data = try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys])
    print(String(decoding: data, as: UTF8.self))
} else {
    print(ConsumerKit.greeting(args.first ?? "consumer"))
}
