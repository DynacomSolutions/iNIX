#import <Foundation/Foundation.h>

// Loadable plug-in (MH_BUNDLE) for Contents/PlugIns/LabPlugIn.bundle. The host loads it with NSBundle and reads the principal class.
@interface LabPlugIn : NSObject
- (NSString *)title;
@end

@implementation LabPlugIn
- (NSString *)title { return @"Lab plug-in"; }
@end
