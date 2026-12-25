import CoreData
import CoreML
import Foundation
import Metal

// Loads the files named on the command line with Apple's frameworks and prints one ACCEPT or REJECT line per file (4.INIX-127).
// .metallib: makeLibrary + a pipeline per function. .mom: NSManagedObjectModel and its entity version hashes. .cdm: NSMappingModel.
// .mlmodelc and .mlpackage: MLModel (a package is compiled first). Anything else is a REJECT with "unknown extension".
struct Failed: Error, CustomStringConvertible { var description: String }
func hex(_ d: Data) -> String { d.map { String(format: "%02x", $0) }.joined() }

func load(_ path: String) throws -> String {
    let url = URL(fileURLWithPath: path)
    switch url.pathExtension {
    case "metallib":
        guard let dev = MTLCreateSystemDefaultDevice() else { throw Failed(description: "no Metal device") }
        let lib = try Data(contentsOf: url).withUnsafeBytes { try dev.makeLibrary(data: DispatchData(bytes: $0)) }
        var out: [String] = []
        for n in lib.functionNames.sorted() {
            guard let fn = lib.makeFunction(name: n) else { out.append("\(n) no function"); continue }
            out.append("\(n) threads=\(try dev.makeComputePipelineState(function: fn).maxTotalThreadsPerThreadgroup)")
        }
        return "device=\(dev.name) \(out)"
    case "mom":
        guard let m = NSManagedObjectModel(contentsOf: url) else { throw Failed(description: "NSManagedObjectModel(contentsOf:) returned nil") }
        let e = m.entitiesByName.keys.sorted().map { n -> String in
            let ent = m.entitiesByName[n]!
            return "\(n) abstract=\(ent.isAbstract) super=\(ent.superentity?.name ?? "-") props=\(ent.properties.map(\.name).sorted()) idx=\(ent.indexes.count) uniq=\(ent.uniquenessConstraints.count) hash=\(hex(ent.versionHash))"
        }
        return "versionIds=\(m.versionIdentifiers.map { "\($0)" }.sorted()) entities=\(e) fetchRequests=\(m.fetchRequestTemplatesByName.keys.sorted()) configs=\(m.configurations.sorted())"
    case "cdm":
        // mapc writes a compiled mapping model that NSMappingModel(contentsOf:) reads; the Swift API's archive of a model (as in the first oracle) is a plain keyed archive
        var how = "contentsOf"
        var model = NSMappingModel(contentsOf: url)
        if model == nil {
            let u = try NSKeyedUnarchiver(forReadingFrom: try Data(contentsOf: url)); u.requiresSecureCoding = false
            model = u.decodeObject(forKey: NSKeyedArchiveRootObjectKey) as? NSMappingModel; how = "keyed archive"
        }
        guard let m = model else { throw Failed(description: "neither NSMappingModel(contentsOf:) nor a keyed archive gave a mapping model") }
        let maps = m.entityMappings.map { e -> String in
            "\(e.name)[\(e.sourceEntityName ?? "-")->\(e.destinationEntityName ?? "-") type=\(e.mappingType.rawValue) attrs=\(e.attributeMappings?.count ?? 0) src=\(hex(e.sourceEntityVersionHash ?? Data())) dst=\(hex(e.destinationEntityVersionHash ?? Data()))]" as String
        }
        return "(\(how)) entityMappings=\(maps)"
    case "mlmodelc", "mlpackage":
        var u = url
        if url.pathExtension == "mlpackage" { u = try MLModel.compileModel(at: url) }
        let m = try MLModel(contentsOf: u)
        let d = m.modelDescription
        func f(_ x: [String: MLFeatureDescription]) -> [String] { x.keys.sorted().map { "\($0):\(x[$0]!.type.rawValue)" } }
        // a prediction proves the model runs, not just loads
        var pred = "no prediction"
        if let (name, desc) = d.inputDescriptionsByName.first, let c = desc.multiArrayConstraint {
            let arr = try MLMultiArray(shape: c.shape, dataType: c.dataType)
            for i in 0..<arr.count { arr[i] = NSNumber(value: Double(i + 1) / 4) }
            let o = try m.prediction(from: try MLDictionaryFeatureProvider(dictionary: [name: arr]))
            if let on = d.outputDescriptionsByName.keys.sorted().first, let oa = o.featureValue(for: on)?.multiArrayValue {
                pred = "\(on)=\((0..<oa.count).map { String(format: "%.4f", oa[$0].doubleValue) })"
            }
        }
        return "inputs=\(f(d.inputDescriptionsByName)) outputs=\(f(d.outputDescriptionsByName)) predict \(pred)"
    default:
        throw Failed(description: "unknown extension")
    }
}

for p in CommandLine.arguments.dropFirst() {
    do { print("LOAD \(p): ACCEPT \(try load(p))") } catch { print("LOAD \(p): REJECT \(error)") }
}
