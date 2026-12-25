// 7.INIX-429: step 6: Foundation and an Objective-C subclass.
import Foundation
final class O: NSObject { @objc dynamic func h() -> String { "obj" } }
print(O().h())
