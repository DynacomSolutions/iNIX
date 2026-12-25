// An API gated at an OS version nobody ships: the unguarded call must be diagnosed on every platform.
@available(watchOS 99.0, visionOS 99.0, *) func future() {}
future()
