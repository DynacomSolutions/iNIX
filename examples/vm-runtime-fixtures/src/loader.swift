import CoreData
import CoreML
import Foundation
import Metal

// Loads Linux-built files and prints accept or reject with the error text (4.INIX-126). Usage: loader <metallib> <mom> <mlmodelc>
func report(_ what: String, _ body: () throws -> String) {
    do { print("LOAD \(what): ACCEPT \(try body())") } catch { print("LOAD \(what): REJECT \(error)") }
}
struct Failed: Error { var what = "no Metal device" }
let a = CommandLine.arguments
report("metallib") {
    guard let dev = MTLCreateSystemDefaultDevice() else { throw Failed() }
    let bytes = try Data(contentsOf: URL(fileURLWithPath: a[1]))
    let lib = try bytes.withUnsafeBytes { try dev.makeLibrary(data: DispatchData(bytes: $0)) }
    let names = lib.functionNames
    let fn = lib.makeFunction(name: names.first ?? "")
    var pso = "no pipeline"
    if let fn { pso = "pipeline threads \(try dev.makeComputePipelineState(function: fn).maxTotalThreadsPerThreadgroup)" }
    return "device=\(dev.name) functions=\(names) \(pso)"
}
report("mom") {
    guard let m = NSManagedObjectModel(contentsOf: URL(fileURLWithPath: a[2])) else { throw Failed(what: "NSManagedObjectModel(contentsOf:) returned nil") }
    return "entities=\(m.entitiesByName.keys.sorted())"
}
report("mlmodelc") {
    let m = try MLModel(contentsOf: URL(fileURLWithPath: a[3]))
    return "inputs=\(m.modelDescription.inputDescriptionsByName.keys.sorted()) outputs=\(m.modelDescription.outputDescriptionsByName.keys.sorted())"
}
