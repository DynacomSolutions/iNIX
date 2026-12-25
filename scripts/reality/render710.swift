// 10.INIX-710: a minimal headless RealityKit render. RealityRenderer (public API, macOS 15+) draws into an offscreen 64x64 BGRA8 texture,
// the program reads the pixels back and prints them, so a Linux run (dxrun, softmtl, the 4.INIX-598 Vulkan path) can be compared with the Mac.
//
//   render710 [SCENE.usdz]     cases: "box" (a red unlit box, no lights, no tone mapping, no MSAA) and, with an argument, "scene" (the file,
//                              loaded with Entity(contentsOf:), same camera)
// Output, one block per case:
//   R710 DEVICE <MTLDevice name>
//   R710 CASE <name> frames=<n> stable=<0|1> fnv=<16 hex> nonbg=<pixels unlike the background>
//   R710 HEX <name> <y> <64*4 bytes as hex, BGRA>        one line per row
//   R710 ERROR <name> <text>                            when a case cannot run
//   R710 END
// Frames: up to R710_FRAMES (default 8) are rendered; the case stops early when two frames in a row are byte-equal (stable=1).
// Built on the Mac by scripts/reality/capture710.sh with `xcrun swiftc -target arm64-apple-macos15.0`.
import Foundation
import Metal
import RealityKit
import CoreGraphics

let W = 64, H = 64
let bg = CGColor(red: 0.1, green: 0.2, blue: 0.3, alpha: 1)

func fnv(_ b: [UInt8]) -> String {
    var h: UInt64 = 0xcbf29ce484222325
    for x in b { h ^= UInt64(x); h = h &* 0x100000001b3 }
    return String(format: "%016llx", h)
}

@MainActor func frame(_ r: RealityRenderer, _ out: RealityRenderer.CameraOutput) async throws {
    try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void, Error>) in
        do { try r.updateAndRender(deltaTime: 1.0 / 60.0, cameraOutput: out, onComplete: { _ in c.resume() }) } catch { c.resume(throwing: error) }
    }
}

@MainActor func render(_ name: String, _ dev: MTLDevice, _ content: Entity) async {
    do {
        let td = MTLTextureDescriptor.texture2DDescriptor(pixelFormat: .bgra8Unorm, width: W, height: H, mipmapped: false)
        td.usage = [.renderTarget, .shaderRead, .shaderWrite]; td.storageMode = .shared
        guard let tex = dev.makeTexture(descriptor: td) else { print("R710 ERROR \(name) makeTexture returned nil"); return }
        let r = try RealityRenderer()
        r.cameraSettings.colorBackground = .color(bg)
        r.cameraSettings.isToneMappingEnabled = false
        r.cameraSettings.antialiasing = .none
        let cam = PerspectiveCamera()
        cam.camera.fieldOfViewInDegrees = 60
        cam.look(at: [0, 0, 0], from: [0, 0, 1], relativeTo: nil)
        r.entities.append(contentsOf: [cam, content])
        r.activeCamera = cam
        let out = try RealityRenderer.CameraOutput(.singleProjection(colorTexture: tex))
        let maxFrames = Int(ProcessInfo.processInfo.environment["R710_FRAMES"] ?? "") ?? 8
        var last: [UInt8] = [], px = [UInt8](repeating: 0, count: W * H * 4), n = 0, stable = 0
        while n < maxFrames {
            try await frame(r, out); n += 1
            px.withUnsafeMutableBytes { tex.getBytes($0.baseAddress!, bytesPerRow: W * 4, from: MTLRegionMake2D(0, 0, W, H), mipmapLevel: 0) }
            if px == last { stable = 1; break }
            last = px
        }
        let b0 = px[0], g0 = px[1], r0 = px[2]
        var nonbg = 0
        for i in stride(from: 0, to: px.count, by: 4) where px[i] != b0 || px[i + 1] != g0 || px[i + 2] != r0 { nonbg += 1 }
        print("R710 CASE \(name) frames=\(n) stable=\(stable) fnv=\(fnv(px)) nonbg=\(nonbg)")
        for y in 0..<H { print("R710 HEX \(name) \(y) " + px[(y * W * 4)..<((y + 1) * W * 4)].map { String(format: "%02x", $0) }.joined()) }
    } catch {
        print("R710 ERROR \(name) \(error)")
    }
}

Task { @MainActor in
    setvbuf(stdout, nil, _IOLBF, 0)
    guard let dev = MTLCreateSystemDefaultDevice() else { print("R710 ERROR - no Metal device"); print("R710 END"); exit(0) }
    print("R710 DEVICE \(dev.name)")
    // the GPU families the device claims (MTLGPUFamily raw values), so a Linux run can claim the same (softmtl INIX_SOFTMTL_FAMILIES)
    let fams = [1001, 1002, 1003, 1004, 1005, 1006, 1007, 1008, 1009, 1010, 2001, 2002, 3001, 3002, 3003, 4001, 4002, 5001, 5002]
    print("R710 FAMILIES " + fams.filter { MTLGPUFamily(rawValue: $0).map { dev.supportsFamily($0) } ?? false }.map(String.init).joined(separator: ","))
    let box = ModelEntity(mesh: .generateBox(size: 0.4), materials: [UnlitMaterial(color: .red)])
    box.orientation = simd_quatf(angle: .pi / 6, axis: simd_normalize(SIMD3<Float>(1, 1, 0)))
    await render("box", dev, box)
    if CommandLine.arguments.count > 1 {
        do {
            let e = try await Entity(contentsOf: URL(fileURLWithPath: CommandLine.arguments[1]))
            await render("scene", dev, e)
        } catch { print("R710 ERROR scene load: \(error)") }
    }
    print("R710 END")
    exit(0)
}
RunLoop.main.run()
