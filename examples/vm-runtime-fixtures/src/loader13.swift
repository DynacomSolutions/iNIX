import CoreData
import CoreML
import Foundation

// 9.INIX-684: loader13 is loader.swift built for macOS 13.0 and without Metal: on the macOS 13 root under dxrun Metal's initialiser faults
// (MTLRegisterDevices: IOServiceGetMatchingServices fails and Metal 13 dereferences the empty result), so only the Core Data and Core ML loads run there.
// Loads Linux-built files and prints accept or reject with the error text (4.INIX-126). Usage: loader <metallib> <mom> <mlmodelc>
func report(_ what: String, _ body: () throws -> String) {
    do { print("LOAD \(what): ACCEPT \(try body())") } catch { print("LOAD \(what): REJECT \(error)") }
}
struct Failed: Error { var what = "no Metal device" }
let a = CommandLine.arguments
report("metallib") { throw Failed(what: "not loaded: loader13 does not link Metal") }
report("mom") {
    guard let m = NSManagedObjectModel(contentsOf: URL(fileURLWithPath: a[2])) else { throw Failed(what: "NSManagedObjectModel(contentsOf:) returned nil") }
    return "entities=\(m.entitiesByName.keys.sorted())"
}
report("mlmodelc") {
    let m = try MLModel(contentsOf: URL(fileURLWithPath: a[3]))
    return "inputs=\(m.modelDescription.inputDescriptionsByName.keys.sorted()) outputs=\(m.modelDescription.outputDescriptionsByName.keys.sorted())"
}
