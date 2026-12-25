#import <Foundation/Foundation.h>
#import <IOSurface/IOSurfaceRef.h>
#import <Metal/Metal.h>
#include <IOKit/IOReturn.h>
#include <assert.h>
#include <dispatch/dispatch.h>
#include <stdio.h>
#include <string.h>

extern kern_return_t IOSurfaceGetBulkAttachments(IOSurfaceRef surface, void *out, size_t *size);

@protocol INXSubmit <MTLCommandBuffer>
- (BOOL)commitAndWaitUntilSubmitted;
@end

static void check_submission(void)
{
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLCommandQueue> queue = [device newCommandQueue];
    id<INXSubmit> command = (id<INXSubmit>)[queue commandBuffer];
    assert([command respondsToSelector:@selector(commitAndWaitUntilSubmitted)]);

    const uint32_t input[] = {0x55aabbcc, 0x11223344, 0xdeadbeef, 0x12345678};
    id<MTLBuffer> source = [device newBufferWithBytes:input length:sizeof input options:0];
    id<MTLBuffer> destination = [device newBufferWithLength:sizeof input options:0];
    assert(source.contents && destination.contents);
    memset(destination.contents, 0, sizeof input);
    id<MTLBlitCommandEncoder> blit = [command blitCommandEncoder];
    [blit copyFromBuffer:source sourceOffset:0 toBuffer:destination destinationOffset:0 size:sizeof input];
    [blit endEncoding];
    dispatch_semaphore_t submitted = dispatch_semaphore_create(0);
    [command addScheduledHandler:^(id<MTLCommandBuffer> scheduled) {
        assert(scheduled.status == MTLCommandBufferStatusScheduled);
        assert(dispatch_semaphore_wait(submitted, dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC)) == 0);
    }];
    assert([command commitAndWaitUntilSubmitted]);
    assert(!memcmp(destination.contents, input, sizeof input));
    dispatch_semaphore_signal(submitted);
    [command waitUntilCompleted];
    assert(command.status == MTLCommandBufferStatusCompleted);
}

static void check_attachments(void)
{
    NSDictionary *properties = @{
        (__bridge NSString *)kIOSurfaceWidth: @1,
        (__bridge NSString *)kIOSurfaceHeight: @1,
        (__bridge NSString *)kIOSurfaceBytesPerElement: @4,
    };
    IOSurfaceRef surface = IOSurfaceCreate((__bridge CFDictionaryRef)properties);
    assert(surface);
    unsigned char out[133];
    memset(out, 0xff, sizeof out);
    size_t size = 132;
    assert(IOSurfaceGetBulkAttachments(surface, out, &size) == KERN_SUCCESS);
    assert(size == 132);
    for (size_t i = 0; i < size; ++i) assert(out[i] == 0);
    assert(out[size] == 0xff);

    memset(out, 0xff, sizeof out);
    size = sizeof out;
    assert(IOSurfaceGetBulkAttachments(surface, out, &size) == kIOReturnError);
    for (size_t i = 0; i < sizeof out; ++i) assert(out[i] == 0xff);
    assert(IOSurfaceGetBulkAttachments(surface, out, NULL) == kIOReturnBadArgument);
    assert(IOSurfaceGetBulkAttachments(surface, NULL, &size) == kIOReturnBadArgument);
    size = 1;
    assert(IOSurfaceGetBulkAttachments(surface, out, &size) == KERN_SUCCESS);
    assert(out[0] == 0 && out[1] == 0xff);
    CFRelease(surface);
}

static void check_constant_copies(void)
{
    // The test peer only needs the metallib function name and type table.
    uint8_t bytes[75] = {'M', 'T', 'L', 'B', [24] = 48, [48] = 1, [52] = 23,
        [56] = 'N', 'A', 'M', 'E', 2, 0, 'f', 0,
        'T', 'Y', 'P', 'E', 1, 0, 2, 'E', 'N', 'D', 'T'};
    dispatch_data_t data = dispatch_data_create(bytes, sizeof bytes, NULL, DISPATCH_DATA_DESTRUCTOR_DEFAULT);
    id<MTLLibrary> library = [MTLCreateSystemDefaultDevice() newLibraryWithData:data error:NULL];
    assert(library);

    const uint32_t vectors[2][4] = {{1, 2, 3, 4}, {5, 6, 7, 8}};
    const uint32_t named = 19, added = 42;
    MTLFunctionConstantValues *values = [MTLFunctionConstantValues new];
    [values setConstantValues:vectors type:MTLDataTypeUInt4 withRange:NSMakeRange(5, 2)];
    [values setConstantValue:&named type:MTLDataTypeUInt withName:@"named"];

    MTLFunctionDescriptor *descriptor = [MTLFunctionDescriptor new];
    descriptor.name = @"f";
    descriptor.constantValues = values;
    MTLFunctionConstantValues *copy = [values copy];
    [values reset];
    [copy setConstantValue:&added type:MTLDataTypeUInt atIndex:9];
    assert([library newFunctionWithDescriptor:descriptor error:NULL]);
    assert([library newFunctionWithName:@"f" constantValues:copy error:NULL]);
    assert([library newFunctionWithName:@"f" constantValues:values error:NULL]);
}

static void check_buffer_texture(void)
{
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    MTLTextureDescriptor *descriptor = [MTLTextureDescriptor
        texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:2 height:2 mipmapped:NO];
    descriptor.usage = MTLTextureUsageShaderRead | MTLTextureUsageRenderTarget | MTLTextureUsagePixelFormatView;
    id<MTLBuffer> buffer = [device newBufferWithLength:48 options:MTLResourceStorageModeShared];
    assert(buffer.contents);
    memset(buffer.contents, 0x7f, buffer.length);
    assert(![buffer newTextureWithDescriptor:descriptor offset:4 bytesPerRow:16]);
    assert(![buffer newTextureWithDescriptor:descriptor offset:16 bytesPerRow:12]);
    assert(![buffer newTextureWithDescriptor:descriptor offset:32 bytesPerRow:16]);
    void *nullStorage = NULL;
    assert(![device newBufferWithBytesNoCopy:nullStorage length:48 options:MTLResourceStorageModeShared deallocator:nil]);
    id<MTLTexture> texture = [buffer newTextureWithDescriptor:descriptor offset:16 bytesPerRow:16];
    assert(texture && texture.buffer == buffer && texture.bufferOffset == 16 && texture.bufferBytesPerRow == 16);
    id<MTLTexture> view = [texture newTextureViewWithPixelFormat:MTLPixelFormatRGBA8Unorm];
    assert(view);

    MTLTextureDescriptor *linear = [MTLTextureDescriptor
        textureBufferDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:2
        resourceOptions:MTLResourceStorageModeShared usage:MTLTextureUsageShaderRead];
    assert(![buffer newTextureWithDescriptor:linear offset:4 bytesPerRow:16]);
    assert(![buffer newTextureWithDescriptor:linear offset:16 bytesPerRow:12]);
    id<MTLTexture> textureBuffer = [buffer newTextureWithDescriptor:linear offset:16 bytesPerRow:16];
    assert(textureBuffer.textureType == MTLTextureTypeTextureBuffer && textureBuffer.buffer == buffer);

    uint8_t *bytes = buffer.contents;
    const uint8_t rows[2][8] = {{1, 2, 3, 4, 5, 6, 7, 8}, {9, 10, 11, 12, 13, 14, 15, 16}};
    memcpy(bytes + 16, rows[0], sizeof rows[0]);
    memcpy(bytes + 32, rows[1], sizeof rows[1]);
    uint8_t pixels[2][8];
    [view getBytes:pixels bytesPerRow:8 fromRegion:MTLRegionMake2D(0, 0, 2, 2) mipmapLevel:0];
    assert(!memcmp(pixels, rows, sizeof rows));
    [textureBuffer getBytes:pixels bytesPerRow:8 fromRegion:MTLRegionMake2D(0, 0, 2, 1) mipmapLevel:0];
    assert(!memcmp(pixels[0], rows[0], sizeof rows[0]));
    const uint8_t pixel[4] = {17, 18, 19, 20};
    [view replaceRegion:MTLRegionMake2D(1, 1, 1, 1) mipmapLevel:0 withBytes:pixel bytesPerRow:4];
    assert(!memcmp(bytes + 36, pixel, sizeof pixel));

    id<MTLCommandQueue> queue = [device newCommandQueue];
    id<MTLCommandBuffer> commands = [queue commandBuffer];
    MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
    pass.colorAttachments[0].texture = view;
    pass.colorAttachments[0].loadAction = MTLLoadActionLoad;
    pass.colorAttachments[0].storeAction = MTLStoreActionStore;
    id<MTLRenderCommandEncoder> encoder = [commands renderCommandEncoderWithDescriptor:pass];
    [encoder useResource:buffer usage:MTLResourceUsageWrite stages:MTLRenderStageFragment];
    [encoder endEncoding];
    [commands commit];
    [commands waitUntilCompleted];
    assert(commands.status == MTLCommandBufferStatusCompleted);
    // The test host writes the first texel through the texture and the second through the buffer.
    const uint8_t firstRow[8] = {255, 0, 0, 255, 21, 22, 23, 24};
    assert(!memcmp(bytes + 16, firstRow, sizeof firstRow));
    assert(!memcmp(bytes + 32, rows[1], sizeof pixel));
    assert(!memcmp(bytes + 36, pixel, sizeof pixel));
    for (size_t i = 0; i < 8; i++) {
        assert(bytes[i] == 0x7f);
        assert(bytes[i + 8] == 0x7f);
        assert(bytes[i + 24] == 0x7f);
        assert(bytes[i + 40] == 0x7f);
    }
}

int main(int argc, char **argv)
{
    @autoreleasepool {
        if (argc == 2 && !strcmp(argv[1], "--constant-copies")) {
            check_constant_copies();
            return 0;
        }
        if (argc == 2 && !strcmp(argv[1], "--buffer-texture")) {
            check_buffer_texture();
            return 0;
        }
        check_submission();
        check_attachments();
        puts("Icon submission and bounded IOSurface attachments passed");
    }
    return 0;
}
