#import "ObjCKit.h"

@implementation OKGreeter
+ (NSString *)greetingFor:(NSString *)name { return [NSString stringWithFormat:@"hello %@", name]; }
@end
