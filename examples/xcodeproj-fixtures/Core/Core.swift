public func coreGreeting() -> String {
    #if DEBUG
    return "core (debug)"
    #else
    return "core"
    #endif
}
