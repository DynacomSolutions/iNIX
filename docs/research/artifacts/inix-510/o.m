#import <Foundation/Foundation.h>
@interface Thing : NSObject
- (NSInteger)at:(NSInteger *)p index:(NSInteger)i;
@end
@implementation Thing
- (NSInteger)at:(NSInteger *)p index:(NSInteger)i { NSLog(@"%ld", (long)i); return *(p + i + 3); }
@end
