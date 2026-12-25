import RealityKit
import Foundation

@MainActor func dump(_ e: Entity, _ depth: Int) {
    let ext = e.visualBounds(relativeTo: nil).extents
    print(String(repeating: "  ", count: depth) + "\(e.name) [\(type(of: e))] model=\(e.components[ModelComponent.self] != nil) extents=\(ext)")
    for c in e.children { dump(c, depth + 1) }
}

Task { @MainActor in
    for p in CommandLine.arguments.dropFirst() {
        print("=== load \(p)")
        do {
            let e = try await Entity(contentsOf: URL(fileURLWithPath: p))
            dump(e, 0)
        } catch {
            print("LOAD ERROR: \(error)")
        }
    }
    exit(0)
}
RunLoop.main.run()
