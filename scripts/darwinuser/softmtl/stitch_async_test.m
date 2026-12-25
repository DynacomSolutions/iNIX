/* Run with softmtl.dylib loaded and INIX_SOFTMTL_GPU unset. */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#include <assert.h>
#include <pthread.h>

int main(void)
{
    @autoreleasepool {
        Class deviceClass = NSClassFromString(@"INXDevice");
        assert(deviceClass);
        id<MTLDevice> device = [[deviceClass alloc] init];
        pthread_t caller = pthread_self();
        dispatch_semaphore_t complete = dispatch_semaphore_create(0);
        dispatch_semaphore_t returned = dispatch_semaphore_create(0);
        SEL sync = @selector(newLibraryWithStitchedDescriptor:error:);
        Method method = class_getInstanceMethod(deviceClass, sync);
        assert(method);
        typedef id<MTLLibrary> (*Compile)(id, SEL, MTLStitchedLibraryDescriptor *, NSError **);
        Compile compile = (Compile)method_getImplementation(method);
        IMP gate = imp_implementationWithBlock(^id<MTLLibrary>(id receiver, MTLStitchedLibraryDescriptor *descriptor, NSError **error) {
            assert(dispatch_semaphore_wait(returned, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC)) == 0);
            return compile(receiver, sync, descriptor, error);
        });
        IMP original = method_setImplementation(method, gate);
        @autoreleasepool {
            MTLStitchedLibraryDescriptor *descriptor = [MTLStitchedLibraryDescriptor new];
            [device newLibraryWithStitchedDescriptor:descriptor completionHandler:^(id<MTLLibrary> library, NSError *error) {
                assert(!pthread_equal(pthread_self(), caller));
                assert(!library && [error.domain isEqualToString:MTLLibraryErrorDomain]);
                assert(error.code == MTLLibraryErrorCompileFailure);
                assert([error.localizedDescription isEqualToString:@"stitched libraries require the GPU bridge"]);
                dispatch_semaphore_signal(complete);
            }];
        }
        dispatch_semaphore_signal(returned);
        assert(dispatch_semaphore_wait(complete, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC)) == 0);
        method_setImplementation(method, original);
        puts("softmtl delivers the stitched library error on a worker thread.");
    }
}
