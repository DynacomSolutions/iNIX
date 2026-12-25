import Foundation
import Core

@_cdecl("hello_swift_entry")
public func helloSwiftEntry() -> Int32 {
    print(ObjCThing.greeting())          // ObjC class used from Swift
    print(ObjCThing.describeSwiftNamer()) // Swift @objc class used from ObjC
    print(CoreBox(label: "x").describe(), CorePoint(x: 1, y: 2))
    if #available(macOS 27.0, iOS 27.0, tvOS 27.0, watchOS 27.0, visionOS 27.0, *) { print((try? rootSize()) ?? -1) }
    return coreAnswer()
}
exit(helloSwiftEntry())
