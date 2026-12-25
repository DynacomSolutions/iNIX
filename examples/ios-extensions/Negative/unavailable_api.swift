@available(iOS 99, *)
func futureOnly() {}

// Deployment target is 27.0, so this call must not compile.
func useFuture() { futureOnly() }
