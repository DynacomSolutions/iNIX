import Foundation
import Observation
import ShareCore

/// Shared state for the lab screens. Uses ShareCore's `@Observable` Counter, Ledger and date formatting.
@MainActor
@Observable
final class LabModel {
    let taps = Counter()
    let ledger = Ledger()
    var crown = 0.0
    var status = "idle"

    func recordTap() async {
        taps.increment()
        await ledger.deposit(1, to: "taps")
        status = "taps \(await ledger.balance(of: "taps")) at " + DateTools.format(Date(), pattern: "HH:mm", locale: Locale(identifier: "en_GB"), timeZone: TimeZone(identifier: "UTC")!)
    }
}
