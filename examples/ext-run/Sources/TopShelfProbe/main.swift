import Foundation
@preconcurrency import TVServices

// 10.INIX-515: loads the Linux-built Top Shelf provider (arguments: candidate Mach-O paths, first loadable wins), calls loadTopShelfContent and prints one JSON record.
// shortcut: calls the provider in-process; the OS Top Shelf host (Home screen) is not driven, see docs/research/inix-515-extension-runs.md.
setvbuf(stdout, nil, _IOLBF, 0)
var rec: [String: Any] = [:]
var attempts: [[String: String]] = []
var provider: TVTopShelfContentProvider?
for path in CommandLine.arguments.dropFirst() {
    let h = dlopen(path, RTLD_NOW)
    attempts.append(["path": path, "dlopen": h == nil ? String(cString: dlerror()) : "ok"])
    if h != nil, let cls = NSClassFromString("TopShelf.ContentProvider") as? TVTopShelfContentProvider.Type {
        provider = cls.init(); rec["loaded_from"] = path; break
    }
}
rec["attempts"] = attempts
if let provider {
    let sem = DispatchSemaphore(value: 0)
    provider.loadTopShelfContent { content in
        rec["content_class"] = content.map { String(describing: type(of: $0)) } ?? "nil"
        if let c = content as? TVTopShelfSectionedContent {
            rec["sections"] = c.sections.map { s in ["title": s.title ?? "", "items": s.items.map { ["id": $0.identifier, "title": $0.title ?? "", "play": $0.playAction?.url.absoluteString ?? ""] } as [[String: String]]] as [String: Any] }
        }
        sem.signal()
    }
    if sem.wait(timeout: .now() + 20) == .timedOut { rec["error"] = "loadTopShelfContent gave no result in 20 s" }
} else { rec["error"] = "no loadable provider" }
let data = (try? JSONSerialization.data(withJSONObject: rec, options: [.sortedKeys])) ?? Data("{}".utf8)
print("INIX_EXT_RECORD " + String(decoding: data, as: UTF8.self))
exit(rec["sections"] == nil ? 1 : 0)
