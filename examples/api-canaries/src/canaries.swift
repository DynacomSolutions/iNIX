import System

// Compiler canary: Swift 6.4 module selectors (Module::name). The Xcode 27 swiftinterface files are written in this syntax.
@_cdecl("inix_canary_swift64_module_selector")
public func inixCanaryModuleSelector() -> Int32 {
    let value: Swift::Int = 42
    return value == 42 ? 0 : 1
}

// Compiler canary: the anyAppleOS availability domain, which the 27 SDK uses for System.Stat.
@_cdecl("inix_canary_swift64_any_apple_os")
public func inixCanaryAnyAppleOS() -> Int32 {
    if #available(anyAppleOS 27.0, *) { return 0 }
    return -1
}

// API canary (INIX-003 row system-stat): System.Stat is new in the 27 SDKs on every platform.
@available(anyAppleOS 27.0, *)
func rootStat() throws -> System::Stat { try System::Stat(FilePath("/")) }

@_cdecl("inix_canary_system_stat")
public func inixCanarySystemStat() -> Int32 {
    guard #available(anyAppleOS 27.0, *) else { return -1 }  // -1: older OS, guarded call skipped
    return (try? rootStat()) == nil ? 1 : 0
}
