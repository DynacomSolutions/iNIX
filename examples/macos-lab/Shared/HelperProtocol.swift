import Foundation

/// The contract between the app and its embedded XPC service. Compiled into both products (separate fixture, no shared module).
@objc(LabHelperProtocol)
public protocol LabHelperProtocol {
    func reverse(_ text: String, reply: @escaping (String) -> Void)
}

public enum LabHelperIdentity {
    public static let xpcService = "uk.co.dynacom.inix.macoslab.xpc"
    public static let loginItem = "uk.co.dynacom.inix.macoslab.loginitem"
}
