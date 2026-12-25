// EXPECT: cannot find 'FoundationEssentials' in scope
// MODULES: SwiftDataMacros,TipKitMacros,AppIntentsMacros
// Control: without the patched FoundationMacros the toolchain OSS macro is used and fails as in 3.INIX-016.
import Foundation
let p = #Predicate<Int> { $0 > 1 }
