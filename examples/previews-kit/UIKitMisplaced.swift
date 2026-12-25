// 3.INIX-556: `#Preview` with a UIKit body outside file scope; the diagnostic is the evidence.
import UIKit

struct Holder {
    #Preview("In a type") {
        UIView()
    }
}

func holder() {
    #Preview("In a function") {
        UIView()
    }
}
