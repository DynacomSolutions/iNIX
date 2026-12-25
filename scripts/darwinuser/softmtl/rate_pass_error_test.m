/* Run with softmtl.dylib loaded and INIX_SOFTMTL_GPU set to an mtlhost FIFO directory. */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <assert.h>
#include <stdio.h>

static void check_pass(id<MTLCommandQueue> queue, MTLRenderPassDescriptor *pass,
                       const MTLViewport *viewport, NSString *reason)
{
    id<MTLCommandBuffer> commands = [queue commandBuffer];
    id<MTLRenderCommandEncoder> encoder = [commands renderCommandEncoderWithDescriptor:pass];
    assert(encoder);
    if (viewport) [encoder setViewport:*viewport];
    [encoder endEncoding];
    [commands commit];
    [commands waitUntilCompleted];

    if (reason) {
        assert(commands.status == MTLCommandBufferStatusError && commands.error);
        assert([commands.error.domain isEqualToString:MTLCommandBufferErrorDomain]);
        assert([commands.error.localizedDescription containsString:reason]);
    } else {
        assert(commands.status == MTLCommandBufferStatusCompleted && !commands.error);
    }
}

int main(void)
{
    @autoreleasepool {
        id<MTLDevice> device = [[NSClassFromString(@"INXDevice") alloc] init];
        assert([device supportsRasterizationRateMapWithLayerCount:1]);
        id<MTLCommandQueue> queue = [device newCommandQueue];

        const float unity[] = {1};
        MTLRasterizationRateLayerDescriptor *layer = [[MTLRasterizationRateLayerDescriptor alloc]
            initWithSampleCount:MTLSizeMake(1, 1, 1) horizontal:unity vertical:unity];
        MTLRasterizationRateMapDescriptor *mapDescriptor =
            [MTLRasterizationRateMapDescriptor rasterizationRateMapDescriptorWithScreenSize:MTLSizeMake(8, 8, 1) layer:layer];
        id<MTLRasterizationRateMap> map = [device newRasterizationRateMapWithDescriptor:mapDescriptor];
        assert(map);

        MTLTextureDescriptor *targetDescriptor = [MTLTextureDescriptor
            texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:8 height:8 mipmapped:NO];
        targetDescriptor.usage = MTLTextureUsageRenderTarget;
        id<MTLTexture> target = [device newTextureWithDescriptor:targetDescriptor];
        assert(target);
        MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
        pass.colorAttachments[0].texture = target;
        pass.colorAttachments[0].loadAction = MTLLoadActionClear;
        pass.colorAttachments[0].storeAction = MTLStoreActionStore;

        pass.rasterizationRateMap = map;
        pass.renderTargetArrayLength = 2;
        check_pass(queue, pass, NULL, @"require a local map with enough layers");

        pass.renderTargetArrayLength = 1;
        const MTLViewport invalidViewport = {0, 0, 0, 8, 0, 1};
        check_pass(queue, pass, &invalidViewport, @"invalid render viewport");
        check_pass(queue, pass, NULL, nil);

        assert([device supportsRasterizationRateMapWithLayerCount:2]);
        const float halfRate[] = {0.5f};
        MTLRasterizationRateLayerDescriptor *halfLayer = [[MTLRasterizationRateLayerDescriptor alloc]
            initWithSampleCount:MTLSizeMake(1, 1, 1) horizontal:halfRate vertical:halfRate];
        [mapDescriptor setLayer:halfLayer atIndex:1];
        pass.rasterizationRateMap = [device newRasterizationRateMapWithDescriptor:mapDescriptor];
        assert(pass.rasterizationRateMap.layerCount == 2);
        pass.renderTargetArrayLength = 2;
        check_pass(queue, pass, NULL, @"attachment, layer count");

        targetDescriptor.textureType = MTLTextureType2DArray;
        targetDescriptor.arrayLength = 2;
        id<MTLTexture> array = [device newTextureWithDescriptor:targetDescriptor];
        assert(array);
        pass.colorAttachments[0].texture = array;
        check_pass(queue, pass, NULL, nil);

        pass.renderTargetArrayLength = 1;
        pass.colorAttachments[0].texture = target;
        pass.rasterizationRateMap = nil;
        check_pass(queue, pass, NULL, nil);
        puts("softmtl reports local and host rate-map rejections as Metal command-buffer errors.");
    }
}
