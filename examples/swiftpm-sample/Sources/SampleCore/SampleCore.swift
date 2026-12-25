import Foundation
import CShim
import LocalDep

public enum SampleCore {
    public static var platform: String {
        #if os(macOS)
        "macOS"
        #elseif os(iOS)
        "iOS"
        #elseif os(Linux)
        "Linux"
        #else
        "other"
        #endif
    }

    public static var configuration: String {
        #if DEBUG
        "debug"
        #else
        "release"
        #endif
    }

    public static var customFlag: Bool {
        #if SAMPLE_FLAG
        true
        #else
        false
        #endif
    }

    public static func summary() -> String {
        let json = Bundle.module.url(forResource: "data", withExtension: "json")
            .flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
        let greeting = NSLocalizedString("greeting", bundle: .module, comment: "")
        return "\(platform)/\(configuration)/flag=\(customFlag)/c=\(cshim_answer())/\(String(cString: cshim_platform()))/\(localDepName())/json=\(json?["name"] ?? "none")/\(greeting)"
    }
}
