/* Run with softmtl.dylib loaded and INIX_SOFTMTL_GPU set to an mtlhost FIFO directory.
 * Pass a directory containing the fixtures from bridge717.visible_table_libraries(include_render=True). */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <assert.h>
#include <string.h>

static id<MTLFunction> load_function(id<MTLDevice> device, NSString *directory, NSString *name)
{
    NSString *path = [[directory stringByAppendingPathComponent:name] stringByAppendingPathExtension:@"metallib"];
    NSError *error = nil;
    id<MTLLibrary> library = [device newLibraryWithURL:[NSURL fileURLWithPath:path] error:&error];
    assert(library && !error);
    id<MTLFunction> function = [library newFunctionWithName:name];
    assert(function);
    return function;
}

static void encode(id<MTLComputeCommandEncoder> encoder, id<MTLBuffer> buffer)
{
    [encoder setBuffer:buffer offset:0 atIndex:0];
    [encoder dispatchThreadgroups:MTLSizeMake(1, 1, 1) threadsPerThreadgroup:MTLSizeMake(1, 1, 1)];
}

static void complete(id<MTLCommandBuffer> commands, id<MTLCommandEncoder> encoder)
{
    [encoder endEncoding];
    [commands commit];
    [commands waitUntilCompleted];
    assert(commands.status == MTLCommandBufferStatusCompleted && !commands.error);
}

static void check_render(id<MTLDevice> device, id<MTLCommandQueue> queue, NSString *directory,
                         id<MTLFunction> plus, id<MTLFunction> times)
{
    MTLRenderPipelineDescriptor *pipeline = [MTLRenderPipelineDescriptor new];
    pipeline.vertexFunction = load_function(device, directory, @"table_vertex");
    pipeline.fragmentFunction = load_function(device, directory, @"table_fragment");
    pipeline.vertexLinkedFunctions = [MTLLinkedFunctions new];
    pipeline.vertexLinkedFunctions.functions = @[plus, times];
    pipeline.fragmentLinkedFunctions = [MTLLinkedFunctions new];
    pipeline.fragmentLinkedFunctions.functions = @[plus, times];
    pipeline.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
    NSError *error = nil;
    id<MTLRenderPipelineState> state = [device newRenderPipelineStateWithDescriptor:pipeline error:&error];
    assert(state && !error);

    id<MTLFunctionHandle> vertexAdd = [state functionHandleWithFunction:plus stage:MTLRenderStageVertex];
    id<MTLFunctionHandle> vertexMultiply = [state functionHandleWithFunction:times stage:MTLRenderStageVertex];
    id<MTLFunctionHandle> fragmentAdd = [state functionHandleWithFunction:plus stage:MTLRenderStageFragment];
    id<MTLFunctionHandle> fragmentMultiply = [state functionHandleWithFunction:times stage:MTLRenderStageFragment];
    assert(vertexAdd && vertexMultiply && fragmentAdd && fragmentMultiply);

    MTLVisibleFunctionTableDescriptor *descriptor = [MTLVisibleFunctionTableDescriptor new];
    descriptor.functionCount = 1;
    id<MTLVisibleFunctionTable> vertex = [state newVisibleFunctionTableWithDescriptor:descriptor stage:MTLRenderStageVertex];
    id<MTLVisibleFunctionTable> fragment = [state newVisibleFunctionTableWithDescriptor:descriptor stage:MTLRenderStageFragment];
    assert(vertex && fragment);
    [vertex setFunction:vertexAdd atIndex:0];
    [fragment setFunction:fragmentMultiply atIndex:0];

    MTLTextureDescriptor *targetDescriptor = [MTLTextureDescriptor
        texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:8 height:8 mipmapped:NO];
    targetDescriptor.storageMode = MTLStorageModeShared;
    targetDescriptor.usage = MTLTextureUsageRenderTarget;
    id<MTLTexture> target = [device newTextureWithDescriptor:targetDescriptor];
    assert(target);
    MTLRenderPassDescriptor *pass = [MTLRenderPassDescriptor renderPassDescriptor];
    pass.colorAttachments[0].texture = target;
    pass.colorAttachments[0].loadAction = MTLLoadActionClear;
    pass.colorAttachments[0].storeAction = MTLStoreActionStore;
    pass.colorAttachments[0].clearColor = MTLClearColorMake(0, 0, 0, 1);
    id<MTLCommandBuffer> commands = [queue commandBuffer];
    id<MTLRenderCommandEncoder> encoder = [commands renderCommandEncoderWithDescriptor:pass];
    [encoder setRenderPipelineState:state];
    [encoder setVertexVisibleFunctionTable:vertex atBufferIndex:1];
    [encoder setFragmentVisibleFunctionTable:fragment atBufferIndex:1];
    [encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [vertex setFunction:vertexMultiply atIndex:0];
    [fragment setFunction:fragmentAdd atIndex:0];
    [encoder drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    complete(commands, encoder);

    // Sample one interior pixel from each draw. The vertex table selects the side and the fragment table selects the colour.
    uint8_t pixels[8][8][4];
    [target getBytes:pixels bytesPerRow:sizeof pixels[0] fromRegion:MTLRegionMake2D(0, 0, 8, 8) mipmapLevel:0];
    const uint8_t red[] = {255, 0, 0, 255};
    const uint8_t green[] = {0, 255, 0, 255};
    assert(memcmp(pixels[4][1], red, sizeof red) == 0);
    assert(memcmp(pixels[4][5], green, sizeof green) == 0);
}

int main(int argc, char **argv)
{
    @autoreleasepool {
        assert(argc == 2);
        NSString *directory = @(argv[1]);
        id<MTLDevice> device = [[NSClassFromString(@"INXDevice") alloc] init];
        assert(device.supportsFunctionPointers);
        id<MTLFunction> plus = load_function(device, directory, @"plus_two");
        id<MTLFunction> times = load_function(device, directory, @"times_three");
        MTLComputePipelineDescriptor *pipeline = [MTLComputePipelineDescriptor new];
        pipeline.computeFunction = load_function(device, directory, @"table_kernel");
        pipeline.linkedFunctions = [MTLLinkedFunctions new];
        pipeline.linkedFunctions.functions = @[plus, times];
        NSError *error = nil;
        id<MTLComputePipelineState> state = [device newComputePipelineStateWithDescriptor:pipeline
            options:0 reflection:NULL error:&error];
        assert(state && !error);
        id<MTLFunctionHandle> add = [state functionHandleWithFunction:plus];
        id<MTLFunctionHandle> multiply = [state functionHandleWithFunction:times];
        assert(add && multiply);

        MTLVisibleFunctionTableDescriptor *descriptor = [MTLVisibleFunctionTableDescriptor new];
        descriptor.functionCount = 1;
        id<MTLVisibleFunctionTable> table = [state newVisibleFunctionTableWithDescriptor:descriptor];
        assert(table);
        const uint32_t input[] = {0, 5, 0};
        id<MTLBuffer> first = [device newBufferWithBytes:input length:sizeof input options:MTLResourceStorageModeShared];
        id<MTLBuffer> second = [device newBufferWithBytes:input length:sizeof input options:MTLResourceStorageModeShared];
        id<MTLCommandQueue> queue = [device newCommandQueue];
        id<MTLCommandBuffer> commands = [queue commandBuffer];
        id<MTLComputeCommandEncoder> encoder = [commands computeCommandEncoder];
        [encoder setComputePipelineState:state];
        [table setFunction:add atIndex:0];
        [encoder setVisibleFunctionTable:table atBufferIndex:1];
        encode(encoder, first);
        [table setFunction:multiply atIndex:0];
        encode(encoder, second);
        complete(commands, encoder);
        assert(((const uint32_t *)first.contents)[2] == 7);
        assert(((const uint32_t *)second.contents)[2] == 15);

        commands = [queue commandBuffer];
        encoder = [commands computeCommandEncoder];
        [encoder setComputePipelineState:state];
        [encoder setVisibleFunctionTable:table atBufferIndex:1];
        [table setFunction:add atIndex:0];
        encode(encoder, second);
        complete(commands, encoder);
        assert(((const uint32_t *)second.contents)[2] == 7);
        puts("softmtl observes updates to a bound visible function table before the first and later dispatches.");

        check_render(device, queue, directory, plus, times);
        puts("softmtl observes vertex and fragment visible function table updates between draws.");
    }
}
