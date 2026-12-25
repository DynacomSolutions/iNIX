// EXPECT: #Predicate macro expansion requires a trailing closure
import Foundation
let p = #Predicate<Int>({ $0 > 1 })
