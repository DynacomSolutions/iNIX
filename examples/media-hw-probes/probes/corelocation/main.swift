import CoreLocation

@main struct Probe {
    static func main() {
        let m = CLLocationManager()
        m.desiredAccuracy = kCLLocationAccuracyBest
        m.requestWhenInUseAuthorization()
        #if os(tvOS)
        m.requestLocation()
        #else
        m.startUpdatingLocation()
        #endif
    }
}
