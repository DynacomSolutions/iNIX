import CoreBluetooth

final class Delegate: NSObject, CBCentralManagerDelegate {
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        if central.state == .poweredOn { central.scanForPeripherals(withServices: nil) }
    }
}

@main struct Probe {
    static func main() {
        let d = Delegate()
        let c = CBCentralManager(delegate: d, queue: nil)
        _ = (c.isScanning, d)
    }
}
