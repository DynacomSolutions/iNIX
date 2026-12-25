import Foundation

@available(iOS 18, macOS 15, *)
func probePredicate() -> Predicate<Int> { #Predicate<Int> { $0 > 1 } }
@available(iOS 18, macOS 15, *)
func probeExpression() -> Expression<Int, Int> { #Expression<Int, Int> { $0 + 1 } }
