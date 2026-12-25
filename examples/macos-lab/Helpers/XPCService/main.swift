import Foundation

final class Service: NSObject, LabHelperProtocol, NSXPCListenerDelegate {
    func reverse(_ text: String, reply: @escaping (String) -> Void) { reply(String(text.reversed())) }

    func listener(_ listener: NSXPCListener, shouldAcceptNewConnection connection: NSXPCConnection) -> Bool {
        connection.exportedInterface = NSXPCInterface(with: LabHelperProtocol.self)
        connection.exportedObject = self
        connection.resume()
        return true
    }
}

let delegate = Service()
let listener = NSXPCListener.service()
listener.delegate = delegate
listener.resume()
