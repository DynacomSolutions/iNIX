/* Build for arm64 macOS and link Foundation and Metal.
 * Run under dxrun with DYLD_INSERT_LIBRARIES=softmtl.dylib and INIX_SOFTMTL_GPU set to the mtlhost FIFO directory.
 * This probe needs no CoreRE resources. */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

#define CHECK(test) do { if (!(test)) { fprintf(stderr, "FAIL: %s\n", #test); return 1; } } while (0)

int main(void)
{
    @autoreleasepool {
        setenv("INIX_SOFTMTL_ACCEPT_FORMATS", "500", 1);
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        CHECK(device);
        MTLTextureDescriptor *desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm_sRGB
            width:8 height:8 mipmapped:NO];
        desc.usage = MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite | MTLTextureUsagePixelFormatView;
        id<MTLTexture> texture = [device newTextureWithDescriptor:desc];
        CHECK(texture);
        CHECK((texture.gpuResourceID._impl >> 32) == 2);
        id<MTLTexture> view = [texture newTextureViewWithPixelFormat:MTLPixelFormatBGRA8Unorm_sRGB];
        CHECK(view && (view.gpuResourceID._impl >> 32) == 2);
        CHECK(view.gpuResourceID._impl != texture.gpuResourceID._impl);
        desc.pixelFormat = MTLPixelFormatR32Float;
        CHECK([device newTextureWithDescriptor:desc]);

        desc.pixelFormat = (MTLPixelFormat)500;
        CHECK(![device newTextureWithDescriptor:desc]);
        MTLSizeAndAlign sizing = [device heapTextureSizeAndAlignWithDescriptor:desc];
        CHECK(sizing.size == 0 && sizing.align == 0);
        MTLHeapDescriptor *heapDesc = [MTLHeapDescriptor new];
        heapDesc.size = 65536;
        id<MTLHeap> heap = [device newHeapWithDescriptor:heapDesc];
        CHECK(heap);
        CHECK(![heap newTextureWithDescriptor:desc]);
        CHECK(![heap newTextureWithDescriptor:desc offset:0]);
        CHECK(heap.usedSize == 0);
        id<MTLBuffer> buffer = [device newBufferWithLength:4096 options:MTLResourceStorageModeShared];
        CHECK(buffer);
        CHECK(![buffer newTextureWithDescriptor:desc offset:0 bytesPerRow:256]);
        CHECK(![texture newTextureViewWithPixelFormat:desc.pixelFormat]);
        CHECK(![texture newTextureViewWithPixelFormat:desc.pixelFormat textureType:MTLTextureType2D
            levels:NSMakeRange(0, 1) slices:NSMakeRange(0, 1) swizzle:MTLTextureSwizzleChannelsDefault]);
        puts("PASS: sRGB handle and format 500 refusal");
    }
    return 0;
}
