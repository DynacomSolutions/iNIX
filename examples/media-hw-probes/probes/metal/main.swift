import Metal

// Loads default.metallib from the bundle. The library is built from Probe.metal by Apple's metal.exe under Wine (4.INIX-169, scripts/metal-wine);
// the 4.INIX-021 template route is no longer used here.
@main struct Probe {
    static func main() {
        guard let dev = MTLCreateSystemDefaultDevice(), let url = Bundle.main.url(forResource: "default", withExtension: "metallib"),
              let lib = try? dev.makeLibrary(URL: url), let fn = lib.makeFunction(name: "add_arrays"),
              let pso = try? dev.makeComputePipelineState(function: fn), let q = dev.makeCommandQueue() else { return }
        _ = (pso.maxTotalThreadsPerThreadgroup, q.makeCommandBuffer())
    }
}
