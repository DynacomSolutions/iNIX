import CoreLocation

/// Only here so the usage-string and privacy-manifest checks have a protected API to bite on; the location row is 5.INIX-026.
public final class LocationProbe: NSObject, CLLocationManagerDelegate, @unchecked Sendable {
    private let manager = CLLocationManager()
    public func start() { manager.delegate = self; manager.requestWhenInUseAuthorization() }
    public func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {}
    public func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {}
}
