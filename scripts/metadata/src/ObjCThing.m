#import "ObjCThing.h"
#import "Hello-Swift.h"

@implementation ObjCThing
+ (NSString *)greeting {
    return @"hello from Objective-C";
}
+ (NSString *)describeSwiftNamer {
    return [[[SwiftNamer alloc] initWithName:@"swift"] shout];
}
@end
