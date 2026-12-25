// iOS-only API: CoreTelephony has no watchOS module. Compiles for iOS (control), must fail for watchOS.
import CoreTelephony

public func carrierCount() -> Int { CTTelephonyNetworkInfo().serviceSubscriberCellularProviders?.count ?? 0 }
