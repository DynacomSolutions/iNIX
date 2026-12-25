// INIX-082 differential oracle: drives swift-build's real SWBMacro resolver.
// stdin: {"layers":[{"xcconfig":path}|{"settings":{k:v}}], "sdk":[names], "config":s, "target":s, "arch":s|null, "query":[names]}
// stdout: {"values":{name:string}, "diagnostics":[...]}
// Layer handling mirrors Settings.addProjectSettings/addTargetSettings: each layer table is sdk-bound
// (bindConditionParameter) and pushed over the previous layers; lookup uses MacroEvaluationScope.
import Foundation
import SWBMacro
import SWBUtil

final class Collector { var table: MacroValueAssignmentTable; var diags: [String] = []; var stack: [Path] = []
    init(_ t: MacroValueAssignmentTable) { table = t } }

struct Delegate: MacroConfigFileParserDelegate {
    let c: Collector; let base: Path
    func foundPreprocessorInclusion(_ fileName: String, optional: Bool, parser: MacroConfigFileParser) -> MacroConfigFileParser? {
        var p = base.join(Path(fileName))
        let fm = FileManager.default
        if !fm.fileExists(atPath: p.str), Path(fileName).fileExtension.isEmpty { p = base.join(Path(fileName + ".xcconfig")) }
        if c.stack.contains(p.normalize()) { c.diags.append("cycle skipped: \(p.str)"); return nil }
        guard let data = fm.contents(atPath: p.str) else {
            if !optional { c.diags.append("missing include: \(fileName)") }
            return nil
        }
        c.stack.append(p.normalize())
        return MacroConfigFileParser(byteString: ByteString([UInt8](data)), path: p, delegate: Delegate(c: c, base: p.dirname))
    }
    func endPreprocessorInclusion() { _ = c.stack.popLast() }
    mutating func foundMacroValueAssignment(_ macroName: String, conditions: [(param: String, pattern: String)], value: String, path: Path, pathRef: OrderedSet<Path>.Index, startLine: Int, endLine: Int, startColumn: Int, endColumn: Int, parser: MacroConfigFileParser) {
        let ns = c.table.namespace
        let macro = ns.lookupOrDeclareMacro(UserDefinedMacroDeclaration.self, macroName)
        let cs: MacroConditionSet? = conditions.isEmpty ? nil :
            MacroConditionSet(conditions: conditions.map { MacroCondition(parameter: ns.declareConditionParameter($0.param), valuePattern: $0.pattern) })
        c.table.push(macro, ns.parseForMacro(macro, value: value), conditions: cs)
    }
    func handleDiagnostic(_ d: MacroConfigFileDiagnostic, parser: MacroConfigFileParser) { c.diags.append("\(d.level): \(d.message)") }
}

let input = try JSONSerialization.jsonObject(with: FileHandle.standardInput.readDataToEndOfFile()) as! [String: Any]
let ns = MacroNamespace(debugDescription: "oracle")
var diags: [String] = []
var stack = MacroValueAssignmentTable(namespace: ns)
let sdkValues = input["sdk"] as! [String]
for layer in input["layers"] as! [[String: Any]] {
    var t: MacroValueAssignmentTable
    if let path = layer["xcconfig"] as? String {
        let c = Collector(MacroValueAssignmentTable(namespace: ns)); let p = Path(path)
        c.stack.append(p.normalize())
        guard let data = FileManager.default.contents(atPath: path) else { diags.append("unreadable: \(path)"); continue }
        MacroConfigFileParser(byteString: ByteString([UInt8](data)), path: p, delegate: Delegate(c: c, base: p.dirname)).parse()
        t = c.table; diags += c.diags
    } else {
        t = try ns.parseTable(layer["settings"] as! [String: String], allowUserDefined: true)
    }
    stack.pushContentsOf(t.bindConditionParameter(ns.declareConditionParameter("sdk"), sdkValues))
}
var params: [MacroConditionParameter: [String]] = [
    ns.declareConditionParameter("sdk"): sdkValues,
    ns.declareConditionParameter("config"): [input["config"] as! String],
    ns.declareConditionParameter("target"): [input["target"] as! String]]
if let a = input["arch"] as? String { params[ns.declareConditionParameter("arch")] = [a] }
let scope = MacroEvaluationScope(table: stack, conditionParameterValues: params)
var out: [String: String] = [:]
for q in input["query"] as! [String] {
    out[q] = scope.evaluateAsString(ns.lookupOrDeclareMacro(UserDefinedMacroDeclaration.self, q))
}
let data = try JSONSerialization.data(withJSONObject: ["values": out, "diagnostics": diags], options: [.sortedKeys])
FileHandle.standardOutput.write(data)
