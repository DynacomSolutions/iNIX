import Foundation
import Metal

// 4.INIX-246: load each metallib named on the command line the way an app does, and report what the Metal compiler service says.
// Usage: metalprobe <file.metallib>...   Per file: newLibraryWithURL, makeLibrary(data:), then a pipeline state for every kernel and every vertex+fragment pair.
guard let dev = MTLCreateSystemDefaultDevice() else {
    print("DEVICE nil: MTLCreateSystemDefaultDevice returned nil (no Metal device on this runner)")
    exit(3)
}
print("DEVICE name=\(dev.name) registryID=\(dev.registryID) lowPower=\(dev.isLowPower) headless=\(dev.isHeadless) argumentBuffers=\(dev.argumentBuffersSupport.rawValue)")
func err(_ e: Error) -> String {
    let n = e as NSError
    var s = "domain=\(n.domain) code=\(n.code) \(n.localizedDescription)"
    if let u = n.userInfo[NSUnderlyingErrorKey] as? NSError { s += " underlying=\(u.domain)/\(u.code)" }
    return s
}
func pipelines(_ lib: MTLLibrary) {
    var verts: [MTLFunction] = [], frags: [MTLFunction] = []
    for name in lib.functionNames.sorted() {
        guard let fn = lib.makeFunction(name: name) else { print("  function \(name): makeFunction returned nil"); continue }
        print("  function \(name) type=\(fn.functionType.rawValue)")
        switch fn.functionType {
        case .kernel:
            do { let p = try dev.makeComputePipelineState(function: fn); print("  PSO compute \(name): OK maxThreads=\(p.maxTotalThreadsPerThreadgroup) width=\(p.threadExecutionWidth)") }
            catch { print("  PSO compute \(name): FAIL \(err(error))") }
        case .vertex: verts.append(fn)
        case .fragment: frags.append(fn)
        default: break
        }
    }
    for v in verts {
        for f in frags {
            let d = MTLRenderPipelineDescriptor()
            d.vertexFunction = v; d.fragmentFunction = f; d.colorAttachments[0].pixelFormat = .bgra8Unorm
            do { _ = try dev.makeRenderPipelineState(descriptor: d); print("  PSO render \(v.name)+\(f.name): OK") }
            catch { print("  PSO render \(v.name)+\(f.name): FAIL \(err(error))") }
        }
    }
}
for path in CommandLine.arguments.dropFirst() {
    print("FILE \(path)")
    let t0 = Date()
    do {
        let lib = try dev.makeLibrary(URL: URL(fileURLWithPath: path))
        print("  newLibraryWithURL: ACCEPT (\(String(format: "%.2f", Date().timeIntervalSince(t0))) s) functions=\(lib.functionNames.sorted())")
        pipelines(lib)
    } catch { print("  newLibraryWithURL: REJECT (\(String(format: "%.2f", Date().timeIntervalSince(t0))) s) \(err(error))") }
    let t1 = Date()
    do {
        let data = try Data(contentsOf: URL(fileURLWithPath: path))
        let lib = try data.withUnsafeBytes { try dev.makeLibrary(data: DispatchData(bytes: $0)) }
        print("  makeLibrary(data:): ACCEPT (\(String(format: "%.2f", Date().timeIntervalSince(t1))) s) functions=\(lib.functionNames.sorted())")
    } catch { print("  makeLibrary(data:): REJECT (\(String(format: "%.2f", Date().timeIntervalSince(t1))) s) \(err(error))") }
}
