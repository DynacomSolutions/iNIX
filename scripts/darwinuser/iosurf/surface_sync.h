#ifndef INIX_SURFACE_SYNC_H
#define INIX_SURFACE_SYNC_H

// Private methods on the file-backed IOSurface. Native IOSurfaces keep their usual lock calls.
@protocol INIXSurfaceSync <NSObject>
- (BOOL)inixBeginMetalWrite;
- (void)inixRebuildMetalSurface;
- (void)inixEndMetalWrite:(BOOL)complete;
- (kern_return_t)inixLockForCapture;
@end

#endif
