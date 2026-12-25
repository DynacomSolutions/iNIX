#import <Foundation/Foundation.h>
#if TARGET_OS_OSX
#import <AppKit/AppKit.h>
#else
#import <UIKit/UIKit.h>
#endif

// Negative test: unguarded use of a 27 API with a deployment target below 27. Built with -Werror=unguarded-availability-new.
void inixBadUnguarded(NSTextBlock *block) {
    [block setWidth:2.0 type:NSTextBlockValueTypeAbsolute forLayer:NSTextBlockLayerBorder rectEdge:CGRectMinXEdge];
}
