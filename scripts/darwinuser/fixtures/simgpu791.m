/* Run with run_simgpu791.sh to start lshost and both simulator processes. */
#import <Foundation/Foundation.h>
#import <IOSurface/IOSurfaceRef.h>
#import <Metal/Metal.h>
#import <PHASE/PHASE.h>
#include <dlfcn.h>
#include <math.h>
#include <mach/mach.h>
#include <malloc/malloc.h>
#include <spawn.h>
#include <string.h>
#include <sys/wait.h>
#include <xpc/xpc.h>

extern char **environ;
extern xpc_object_t IOSurfaceCreateXPCObject(IOSurfaceRef) NS_RETURNS_RETAINED;
extern IOSurfaceRef IOSurfaceLookupFromXPCObject(xpc_object_t) CF_RETURNS_RETAINED;

#define CHECK(test) do { if (!(test)) { fprintf(stderr, "simgpu791: line %d: %s\n", __LINE__, #test); exit(1); } } while (0)

struct surface_message {
    mach_msg_header_t header;
    mach_msg_body_t body;
    mach_msg_port_descriptor_t surface;
    IOSurfaceID id;
};

enum { chroma_offset = 512, chroma_stride = 256 };
static const uint8_t original_chroma[2][4] = {{29, 31, 33, 35}, {37, 39, 43, 45}};
static const uint8_t updated_chroma[2][4] = {{41, 47, 49, 51}, {53, 55, 57, 59}};

static IOSurfaceRef make_surface(void) CF_RETURNS_RETAINED {
    /* Three luma rows leave a gap before the requested chroma offset. */
    return IOSurfaceCreate((__bridge CFDictionaryRef)@{
        (__bridge NSString *)kIOSurfaceWidth: @4,
        (__bridge NSString *)kIOSurfaceHeight: @4,
        (__bridge NSString *)kIOSurfaceBytesPerElement: @1,
        (__bridge NSString *)kIOSurfacePlaneInfo: @[
            @{(__bridge NSString *)kIOSurfacePlaneWidth: @4,
              (__bridge NSString *)kIOSurfacePlaneHeight: @3},
            @{(__bridge NSString *)kIOSurfacePlaneWidth: @2,
              (__bridge NSString *)kIOSurfacePlaneHeight: @2,
              (__bridge NSString *)kIOSurfacePlaneBytesPerElement: @2,
              (__bridge NSString *)kIOSurfacePlaneBytesPerRow: @(chroma_stride),
              (__bridge NSString *)kIOSurfacePlaneOffset: @(chroma_offset)}
        ]
    });
}

static uint8_t *check_planes(IOSurfaceRef surface) {
    CHECK(IOSurfaceGetPlaneCount(surface) == 2);
    CHECK(IOSurfaceGetWidthOfPlane(surface, 0) == 4 && IOSurfaceGetHeightOfPlane(surface, 0) == 3);
    CHECK(IOSurfaceGetWidthOfPlane(surface, 1) == 2 && IOSurfaceGetHeightOfPlane(surface, 1) == 2);
    CHECK(IOSurfaceGetBytesPerElementOfPlane(surface, 0) == 1);
    CHECK(IOSurfaceGetBytesPerElementOfPlane(surface, 1) == 2);
    CHECK(IOSurfaceGetBytesPerRowOfPlane(surface, 1) == chroma_stride);
    CHECK(IOSurfaceGetAllocSize(surface) >= chroma_offset + 2 * chroma_stride);
    uint8_t *base = IOSurfaceGetBaseAddress(surface);
    CHECK(base && IOSurfaceGetBaseAddressOfPlane(surface, 1) == base + chroma_offset);
    CHECK(IOSurfaceGetBaseAddressOfPlane(surface, 2) == NULL);
    return base + chroma_offset;
}

/* mo-4zvmmv: Apple's functions take a NULL surface: zero, no object, or kIOReturnBadArgument for a lock. The render servers call them for a surface that they could not get. */
static void check_no_surface(void) {
    IOSurfaceRef none = NULL;
    CHECK(!IOSurfaceGetID(none) && !IOSurfaceGetWidth(none) && !IOSurfaceGetHeight(none) && !IOSurfaceGetPixelFormat(none) && !IOSurfaceGetAllocSize(none));
    CHECK(!IOSurfaceGetBytesPerElement(none) && !IOSurfaceGetBytesPerRow(none) && !IOSurfaceGetElementWidth(none) && !IOSurfaceGetElementHeight(none));
    CHECK(!IOSurfaceGetBaseAddress(none) && !IOSurfaceGetPlaneCount(none) && !IOSurfaceGetWidthOfPlane(none, 0) && !IOSurfaceGetBaseAddressOfPlane(none, 0));
    CHECK(!IOSurfaceGetSeed(none) && !IOSurfaceGetUseCount(none) && !IOSurfaceIsInUse(none));
    IOSurfaceIncrementUseCount(none);
    IOSurfaceDecrementUseCount(none);
    CHECK(IOSurfaceCreateMachPort(none) == MACH_PORT_NULL && !IOSurfaceCreateXPCObject(none) && !IOSurfaceCopyValue(none, kIOSurfaceName) && !IOSurfaceCopyAllValues(none));
    CHECK((uint32_t)IOSurfaceLock(none, 0, NULL) == 0xe00002c2 && (uint32_t)IOSurfaceUnlock(none, 0, NULL) == 0xe00002c2);
}

/* mo-4zvmmv: a shared Metal texture (two slices, two levels). The SDK of the visionOS simulator marks these public names unavailable, and none has the handle's port calls. */
@protocol shared_device <NSObject>
- (id<MTLTexture>)newSharedTextureWithDescriptor:(MTLTextureDescriptor *)descriptor;
- (id<MTLTexture>)newSharedTextureWithHandle:(id)handle;
@end
@protocol shared_handle <NSObject>
- (BOOL)isShareable;
- (id)newSharedTextureHandle;
- (id)initWithMachPort:(mach_port_t)port;
- (mach_port_t)createMachPort;
- (NSString *)label;
@end
static MTLTextureDescriptor *shared_descriptor(void) {
    MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:4 height:2 mipmapped:NO];
    d.textureType = MTLTextureType2DArray;
    d.arrayLength = 2;
    d.mipmapLevelCount = 2;
    d.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
    d.storageMode = MTLStorageModePrivate;
    return d;
}
/* the texels of one slice and level, as a function of who wrote them */
static void shared_texels(uint8_t *out, int writer, int slice, int level) {
    for (int i = 0; i < (level ? 8 : 32); i++) out[i] = (uint8_t)(writer * 100 + slice * 50 + level * 40 + i);
}
static BOOL shared_texture_is(id<MTLTexture> t, int writer) {
    for (int slice = 0; slice < 2; slice++)
        for (int level = 0; level < 2; level++) {
            uint8_t want[32], got[32] = {0};
            NSUInteger row = level ? 8 : 16, rows = level ? 1 : 2;
            shared_texels(want, writer, slice, level);
            [t getBytes:got bytesPerRow:row bytesPerImage:row * rows fromRegion:MTLRegionMake2D(0, 0, row / 4, rows) mipmapLevel:level slice:slice];
            if (memcmp(want, got, row * rows)) return NO;
        }
    return YES;
}
static void shared_texture_write(id<MTLTexture> t, int writer) {
    for (int slice = 0; slice < 2; slice++)
        for (int level = 0; level < 2; level++) {
            uint8_t b[32];
            NSUInteger row = level ? 8 : 16, rows = level ? 1 : 2;
            shared_texels(b, writer, slice, level);
            [t replaceRegion:MTLRegionMake2D(0, 0, row / 4, rows) mipmapLevel:level slice:slice withBytes:b bytesPerRow:row bytesPerImage:row * rows];
        }
}

/* mo-4zvmmv: a shared Metal event. The private calls carry its Mach port, which RealityKit's processes pass to each other. */
@protocol event_device <NSObject>
- (id<MTLSharedEvent>)newSharedEventWithMachPort:(mach_port_t)port;
@end
@protocol event_handle <NSObject>
- (mach_port_t)eventPort;
@end

/* The simulator exports the XPC pipe functions but its SDK omits them. */
typedef xpc_object_t (*pipe_create_fn)(mach_port_t, uint64_t);
typedef int (*pipe_routine_fn)(xpc_object_t, xpc_object_t, xpc_object_t __strong *);
typedef int (*pipe_receive_fn)(mach_port_t, xpc_object_t __strong *);
typedef int (*pipe_reply_fn)(xpc_object_t);

static void child(void) {
    IOSurfaceRef surface = make_surface();
    CHECK(surface);
    uint8_t *chroma = check_planes(surface);
    *(uint8_t *)IOSurfaceGetBaseAddressOfPlane(surface, 0) = 17;
    memcpy(chroma, original_chroma[0], sizeof original_chroma[0]);
    memcpy(chroma + chroma_stride, original_chroma[1], sizeof original_chroma[1]);
    mach_port_t port = IOSurfaceCreateMachPort(surface);
    CHECK(MACH_PORT_VALID(port));

    mach_port_t parent = MACH_PORT_NULL, reply = MACH_PORT_NULL;
    CHECK(task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &parent) == KERN_SUCCESS);
    CHECK(mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &reply) == KERN_SUCCESS);
    struct surface_message msg = {
        .header = {.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE) | MACH_MSGH_BITS_COMPLEX,
                   .msgh_size = sizeof msg, .msgh_remote_port = parent, .msgh_local_port = reply, .msgh_id = 791},
        .body = {.msgh_descriptor_count = 1},
        .surface = {.name = port, .disposition = MACH_MSG_TYPE_COPY_SEND, .type = MACH_MSG_PORT_DESCRIPTOR},
        .id = IOSurfaceGetID(surface),
    };
    CHECK(mach_msg(&msg.header, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof msg, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL) == KERN_SUCCESS);
    uint8_t response[256] __attribute__((aligned(8)));
    mach_msg_header_t *ack = (mach_msg_header_t *)response;
    CHECK(mach_msg(ack, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof response, reply, 10000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(ack->msgh_id == 792);
    CHECK(*(uint8_t *)IOSurfaceGetBaseAddressOfPlane(surface, 0) == 17);
    CHECK(memcmp(chroma, updated_chroma[0], sizeof updated_chroma[0]) == 0);
    CHECK(memcmp(chroma + chroma_stride, updated_chroma[1], sizeof updated_chroma[1]) == 0);
    CHECK(mach_port_deallocate(mach_task_self(), port) == KERN_SUCCESS);

    pipe_create_fn create = (pipe_create_fn)dlsym(RTLD_DEFAULT, "xpc_pipe_create_from_port");
    pipe_routine_fn routine = (pipe_routine_fn)dlsym(RTLD_DEFAULT, "xpc_pipe_routine");
    CHECK(create && routine);
    xpc_object_t pipe = create(parent, 0);
    IOSurfaceRef xpc_surface = make_surface();
    CHECK(xpc_surface && IOSurfaceGetID(xpc_surface) != msg.id);
    uint8_t *xpc_chroma = check_planes(xpc_surface);
    xpc_chroma[0] = 61;
    xpc_chroma[chroma_stride] = 67;
    xpc_object_t object = IOSurfaceCreateXPCObject(xpc_surface);
    xpc_object_t result = NULL;
    CHECK(pipe && object);
    xpc_dictionary_set_uint64(object, "expected_surface_id", IOSurfaceGetID(xpc_surface));
    CHECK(routine(pipe, object, &result) == 0);
    CHECK(result && xpc_dictionary_get_bool(result, "accepted"));
    CFRelease(xpc_surface);
    CFRelease(surface);

    /* mo-4zvmmv: the port alone holds the surface: the sender releases it before the receiver has the message */
    IOSurfaceRef lent = make_surface();
    CHECK(lent);
    uint8_t *lent_chroma = check_planes(lent);
    lent_chroma[0] = 71;
    lent_chroma[chroma_stride] = 73;
    msg.id = IOSurfaceGetID(lent);
    msg.surface.name = IOSurfaceCreateMachPort(lent);
    msg.surface.disposition = MACH_MSG_TYPE_MOVE_SEND;
    msg.header.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0) | MACH_MSGH_BITS_COMPLEX;
    msg.header.msgh_local_port = MACH_PORT_NULL;
    msg.header.msgh_id = 793;
    CHECK(MACH_PORT_VALID(msg.surface.name));
    CFRelease(lent);
    CHECK(mach_msg(&msg.header, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof msg, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL) == KERN_SUCCESS);

    /* mo-4zvmmv: a shared Metal texture: this process makes and fills it, the parent opens it from the handle's port, reads it and writes it again */
    id<shared_device> device = (id)MTLCreateSystemDefaultDevice();
    MTLTextureDescriptor *managed = shared_descriptor();
    managed.storageMode = MTLStorageModeShared;
    CHECK([device newSharedTextureWithDescriptor:managed] == nil);
    id<MTLTexture> texture = [device newSharedTextureWithDescriptor:shared_descriptor()];
    CHECK(texture && [(id<shared_handle>)texture isShareable] && !texture.iosurface);
    texture.label = @"shared by the child";
    shared_texture_write(texture, 1);
    id<shared_handle> handle = [(id<shared_handle>)texture newSharedTextureHandle];
    CHECK(handle && [NSStringFromClass([(id)handle class]) isEqual:@"MTLSharedTextureHandle"]);
    msg.id = 0;
    msg.surface.name = [handle createMachPort];
    msg.header.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE) | MACH_MSGH_BITS_COMPLEX;
    msg.header.msgh_local_port = reply;
    msg.header.msgh_id = 794;
    CHECK(MACH_PORT_VALID(msg.surface.name));
    CHECK(mach_msg(&msg.header, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof msg, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(mach_msg(ack, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof response, reply, 10000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(ack->msgh_id == 795 && shared_texture_is(texture, 0));

    /* mo-4zvmmv: a shared Metal event: the parent's command buffer waits for 4, which this process sets, and signals 5, which this process waits for */
    id<MTLSharedEvent> event = [(id<MTLDevice>)device newSharedEvent];
    CHECK(event);
    event.signaledValue = 3;
    MTLSharedEventHandle *event_port = [event newSharedEventHandle];
    CHECK(event_port && [NSStringFromClass([event_port class]) isEqual:@"MTLSharedEventHandle"] && event.signaledValue == 3);
    id<MTLSharedEvent> same = [(id<MTLDevice>)device newSharedEventWithHandle:event_port];
    CHECK(same && same.signaledValue == 3);
    msg.surface.name = [(id<event_handle>)event_port eventPort];
    msg.header.msgh_id = 796;
    CHECK(MACH_PORT_VALID(msg.surface.name));
    msg.surface.disposition = MACH_MSG_TYPE_COPY_SEND;
    CHECK(mach_msg(&msg.header, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof msg, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(mach_msg(ack, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof response, reply, 10000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(ack->msgh_id == 797 && event.signaledValue == 3);
    CHECK(![event waitUntilSignaledValue:5 timeoutMS:200]);
    event.signaledValue = 4;
    CHECK([event waitUntilSignaledValue:5 timeoutMS:10000] && same.signaledValue == 5);
}

static void check_service(void) {
    typedef int (*interface_routine_fn)(xpc_object_t, uint64_t, xpc_object_t, xpc_object_t __strong *, uint64_t);
    typedef mach_port_t (*copy_send_fn)(xpc_object_t, const char *);
    pipe_create_fn create = (pipe_create_fn)dlsym(RTLD_DEFAULT, "xpc_pipe_create_from_port");
    interface_routine_fn lookup = (interface_routine_fn)dlsym(RTLD_DEFAULT, "_xpc_pipe_interface_routine");
    copy_send_fn copy_send = (copy_send_fn)dlsym(RTLD_DEFAULT, "xpc_dictionary_copy_mach_send");
    CHECK(create && lookup && copy_send);

    mach_port_t bootstrap = MACH_PORT_NULL;
    CHECK(task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &bootstrap) == KERN_SUCCESS);
    xpc_object_t pipe = create(bootstrap, 0), result = NULL;
    xpc_object_t request = xpc_dictionary_create(NULL, NULL, 0);
    xpc_dictionary_set_uint64(request, "type", 1);
    xpc_dictionary_set_uint64(request, "handle", getpid());
    xpc_dictionary_set_string(request, "name", "com.apple.metal.simulator");
    CHECK(pipe && lookup(pipe, 0x324, request, &result, 0) == 0 && result);
    mach_port_t service = copy_send(result, "port");
    CHECK(MACH_PORT_VALID(service));
    CHECK(mach_port_deallocate(mach_task_self(), service) == KERN_SUCCESS);
    puts("PASS com.apple.metal.simulator bootstrap lookup");
}

static void parent(const char *self) {
    CHECK(IOSurfaceLookupFromMachPort(MACH_PORT_NULL) == NULL);
    CHECK(IOSurfaceLookupFromXPCObject(NULL) == NULL);
    check_service();
    check_no_surface();
    puts("PASS IOSurface functions with no surface");

    mach_port_t receive = MACH_PORT_NULL;
    CHECK(mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &receive) == KERN_SUCCESS);
    CHECK(mach_port_insert_right(mach_task_self(), receive, receive, MACH_MSG_TYPE_MAKE_SEND) == KERN_SUCCESS);
    CHECK(task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, receive) == KERN_SUCCESS);
    char *args[] = {(char *)self, "child", NULL};
    pid_t pid;
    CHECK(posix_spawn(&pid, self, NULL, NULL, args, environ) == 0);

    union { struct surface_message msg; uint8_t bytes[256]; } buffer;
    struct surface_message *msg = &buffer.msg;
    CHECK(mach_msg(&msg->header, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof buffer, receive, 15000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(msg->header.msgh_id == 791 && (msg->header.msgh_bits & MACH_MSGH_BITS_COMPLEX));
    CHECK(msg->body.msgh_descriptor_count == 1 && msg->surface.type == MACH_MSG_PORT_DESCRIPTOR);
    IOSurfaceRef surface = IOSurfaceLookupFromMachPort(msg->surface.name);
    CHECK(surface && IOSurfaceGetID(surface) == msg->id);
    check_planes(surface);
    CHECK(*(uint8_t *)IOSurfaceGetBaseAddressOfPlane(surface, 0) == 17);

    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    CHECK([device.name containsString:@"softmtl"]);
    MTLTextureDescriptor *desc = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRG8Unorm
                                                                                  width:2 height:2 mipmapped:NO];
    id<MTLTexture> texture = [device newTextureWithDescriptor:desc iosurface:surface plane:1];
    CHECK(texture && texture.iosurface == surface && texture.iosurfacePlane == 1);
    CHECK(![device newTextureWithDescriptor:desc iosurface:surface plane:2]);
    uint8_t pixels[2][4] = {{0}};
    MTLRegion chroma_region = MTLRegionMake2D(0, 0, 2, 2);
    [texture getBytes:pixels bytesPerRow:sizeof pixels[0] fromRegion:chroma_region mipmapLevel:0];
    CHECK(memcmp(pixels, original_chroma, sizeof pixels) == 0);
    desc.pixelFormat = MTLPixelFormatR8Unorm;
    desc.width = 4;
    desc.height = 3;
    id<MTLTexture> plane0 = [device newTextureWithDescriptor:desc iosurface:surface plane:0];
    CHECK(plane0 && plane0.iosurface == surface && plane0.iosurfacePlane == 0);
    uint8_t luma = 0;
    [plane0 getBytes:&luma bytesPerRow:sizeof luma fromRegion:MTLRegionMake2D(0, 0, 1, 1) mipmapLevel:0];
    CHECK(luma == 17);
    [texture replaceRegion:chroma_region mipmapLevel:0 withBytes:updated_chroma bytesPerRow:sizeof updated_chroma[0]];

    mach_msg_header_t ack = {.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0), .msgh_size = sizeof ack,
                             .msgh_remote_port = msg->header.msgh_remote_port, .msgh_id = 792};
    CHECK(mach_msg(&ack, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof ack, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL) == KERN_SUCCESS);
    puts("PASS IOSurface Mach port across simulator processes and Metal plane read/write");

    pipe_receive_fn recv = (pipe_receive_fn)dlsym(RTLD_DEFAULT, "xpc_pipe_receive");
    pipe_reply_fn reply = (pipe_reply_fn)dlsym(RTLD_DEFAULT, "xpc_pipe_routine_reply");
    CHECK(recv && reply);
    xpc_object_t object = NULL;
    CHECK(recv(receive, &object) == 0 && object);
    uint64_t expected_id = xpc_dictionary_get_uint64(object, "expected_surface_id");
    CHECK(expected_id && expected_id != msg->id);
    IOSurfaceRef reopened = IOSurfaceLookupFromXPCObject(object);
    CHECK(reopened && IOSurfaceGetID(reopened) == expected_id);
    const uint8_t *xpc_chroma = check_planes(reopened);
    CHECK(xpc_chroma[0] == 61 && xpc_chroma[chroma_stride] == 67);
    xpc_object_t result = xpc_dictionary_create_reply(object);
    CHECK(result);
    xpc_dictionary_set_bool(result, "accepted", true);
    CHECK(reply(result) == 0);

    CHECK(xpc_chroma[0] == 61 && xpc_chroma[chroma_stride] == 67);
    CFRelease(reopened);
    CFRelease(surface);
    puts("PASS IOSurface XPC object across simulator processes");

    CHECK(mach_msg(&msg->header, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof buffer, receive, 15000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(msg->header.msgh_id == 793 && msg->surface.type == MACH_MSG_PORT_DESCRIPTOR);
    IOSurfaceRef lent = IOSurfaceLookupFromMachPort(msg->surface.name);
    CHECK(lent && IOSurfaceGetID(lent) == msg->id);
    const uint8_t *lent_chroma = check_planes(lent);
    CHECK(lent_chroma[0] == 71 && lent_chroma[chroma_stride] == 73);
    CFRelease(lent);
    CHECK(IOSurfaceLookup(msg->id) == NULL);
    puts("PASS IOSurface Mach port of a surface its sender has released");

    CHECK(mach_msg(&msg->header, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof buffer, receive, 15000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(msg->header.msgh_id == 794 && msg->surface.type == MACH_MSG_PORT_DESCRIPTOR);
    id<shared_handle> handle = [(id<shared_handle>)[NSClassFromString(@"MTLSharedTextureHandle") alloc] initWithMachPort:msg->surface.name];
    CHECK(handle);
    id<MTLTexture> shared = [(id<shared_device>)device newSharedTextureWithHandle:handle];
    MTLTextureDescriptor *want = shared_descriptor();
    CHECK(shared && shared.textureType == want.textureType && shared.pixelFormat == want.pixelFormat && shared.width == 4 && shared.height == 2 &&
          shared.arrayLength == 2 && shared.mipmapLevelCount == 2 && shared.usage == want.usage && shared.storageMode == MTLStorageModePrivate);
    CHECK(shared_texture_is(shared, 1));
    shared_texture_write(shared, 0);
    ack.msgh_remote_port = msg->header.msgh_remote_port;
    ack.msgh_id = 795;
    CHECK(mach_msg(&ack, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof ack, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL) == KERN_SUCCESS);

    CHECK(mach_msg(&msg->header, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof buffer, receive, 15000, MACH_PORT_NULL) == KERN_SUCCESS);
    CHECK(msg->header.msgh_id == 796 && msg->surface.type == MACH_MSG_PORT_DESCRIPTOR);
    id<MTLSharedEvent> event = [(id<event_device>)device newSharedEventWithMachPort:msg->surface.name];
    CHECK(event && event.signaledValue == 3);
    __block _Atomic uint64_t heard = 0;
    dispatch_semaphore_t listened = dispatch_semaphore_create(0);
    MTLSharedEventListener *listener = [[MTLSharedEventListener alloc] initWithDispatchQueue:dispatch_queue_create("simgpu791.event", DISPATCH_QUEUE_SERIAL)];
    [event notifyListener:listener atValue:4 block:^(id<MTLSharedEvent> e, uint64_t v) { (void)e; heard = v; dispatch_semaphore_signal(listened); }];
    id<MTLCommandBuffer> turn = [[device newCommandQueue] commandBuffer];
    [turn encodeWaitForEvent:event value:4];
    [turn encodeSignalEvent:event value:5];
    [turn commit];
    ack.msgh_remote_port = msg->header.msgh_remote_port;
    ack.msgh_id = 797;
    CHECK(mach_msg(&ack, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof ack, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL) == KERN_SUCCESS);
    [turn waitUntilCompleted];
    CHECK(turn.status == MTLCommandBufferStatusCompleted && event.signaledValue == 5);
    CHECK(dispatch_semaphore_wait(listened, dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC)) == 0 && heard >= 4);
    int status;
    CHECK(waitpid(pid, &status, 0) == pid && WIFEXITED(status) && WEXITSTATUS(status) == 0);
    puts("PASS shared Metal texture across simulator processes");
    puts("PASS shared Metal event across simulator processes");
}

/* mo-4zvmmv: render passes with a stencil8 texture beside a depth32Float one, and face culling, through the shader executor (INIX_SOFTMTL_GPU). The library is the one of
 * metal-linux/runtime717.py: "v" is a triangle over half of the target, counter-clockwise on the screen, and "v_resolve" covers all of it. */
struct pass {
    id<MTLRenderPipelineState> pipeline;
    id<MTLTexture> depth, stencil;
    id<MTLDepthStencilState> state;
    MTLLoadAction load;
    uint32_t front, back;
    MTLCullMode cull;
    MTLWinding winding;
};

static NSData *draw(id<MTLCommandQueue> queue, struct pass p) {
    MTLTextureDescriptor *t = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:8 height:8 mipmapped:NO];
    t.usage = MTLTextureUsageRenderTarget;
    t.storageMode = MTLStorageModeShared;
    id<MTLTexture> colour = [queue.device newTextureWithDescriptor:t];
    MTLRenderPassDescriptor *d = [MTLRenderPassDescriptor renderPassDescriptor];
    d.colorAttachments[0].texture = colour;
    d.colorAttachments[0].loadAction = MTLLoadActionClear;
    d.colorAttachments[0].clearColor = MTLClearColorMake(0, 0, 0, 0);
    d.colorAttachments[0].storeAction = MTLStoreActionStore;
    d.depthAttachment.texture = p.depth;
    d.depthAttachment.loadAction = MTLLoadActionClear;
    d.depthAttachment.clearDepth = 1;
    d.depthAttachment.storeAction = MTLStoreActionDontCare;
    d.stencilAttachment.texture = p.stencil;
    d.stencilAttachment.loadAction = p.load;
    d.stencilAttachment.clearStencil = 0x10;
    d.stencilAttachment.storeAction = MTLStoreActionStore;
    id<MTLCommandBuffer> buffer = [queue commandBuffer];
    id<MTLRenderCommandEncoder> e = [buffer renderCommandEncoderWithDescriptor:d];
    CHECK(e);
    [e setRenderPipelineState:p.pipeline];
    [e setDepthStencilState:p.state];
    [e setStencilFrontReferenceValue:p.front backReferenceValue:p.back];
    [e setCullMode:p.cull];
    [e setFrontFacingWinding:p.winding];
    [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [e endEncoding];
    [buffer commit];
    [buffer waitUntilCompleted];
    CHECK(buffer.status == MTLCommandBufferStatusCompleted);
    NSMutableData *pixels = [NSMutableData dataWithLength:8 * 8 * 4];
    [colour getBytes:pixels.mutableBytes bytesPerRow:8 * 4 fromRegion:MTLRegionMake2D(0, 0, 8, 8) mipmapLevel:0];
    return pixels;
}

static id<MTLDepthStencilState> stencil_state(id<MTLDevice> device, MTLCompareFunction front, MTLCompareFunction back, MTLStencilOperation pass) {
    MTLDepthStencilDescriptor *d = [MTLDepthStencilDescriptor new];
    MTLStencilDescriptor *face[2] = {[MTLStencilDescriptor new], [MTLStencilDescriptor new]};
    for (int i = 0; i < 2; i++) {
        face[i].stencilCompareFunction = i ? back : front;
        face[i].depthStencilPassOperation = pass;
    }
    d.frontFaceStencil = face[0];
    d.backFaceStencil = face[1];
    return [device newDepthStencilStateWithDescriptor:d];
}

static id<MTLRenderPipelineState> pipeline(id<MTLLibrary> library, NSString *vertex) {
    MTLRenderPipelineDescriptor *d = [MTLRenderPipelineDescriptor new];
    d.vertexFunction = [library newFunctionWithName:vertex];
    d.fragmentFunction = [library newFunctionWithName:@"f_resolve"];
    d.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
    d.depthAttachmentPixelFormat = MTLPixelFormatDepth32Float;
    d.stencilAttachmentPixelFormat = MTLPixelFormatStencil8;
    NSError *error = nil;
    id<MTLRenderPipelineState> state = [library.device newRenderPipelineStateWithDescriptor:d error:&error];
    if (!state) fprintf(stderr, "simgpu791: %s\n", error.localizedDescription.UTF8String);
    CHECK(state);
    return state;
}

static void check_passes(const char *path) {
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    CHECK(device);
    NSError *error = nil;
    id<MTLLibrary> library = [device newLibraryWithURL:[NSURL fileURLWithPath:@(path)] error:&error];
    CHECK(library);
    id<MTLCommandQueue> queue = [device newCommandQueue];
    id<MTLRenderPipelineState> half = pipeline(library, @"v"), all = pipeline(library, @"v_resolve");
    MTLTextureDescriptor *t = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth32Float width:8 height:8 mipmapped:NO];
    t.usage = MTLTextureUsageRenderTarget;
    t.storageMode = MTLStorageModePrivate;
    id<MTLTexture> depth[2] = {[device newTextureWithDescriptor:t], [device newTextureWithDescriptor:t]};
    t.pixelFormat = MTLPixelFormatStencil8;
    id<MTLTexture> stencil = [device newTextureWithDescriptor:t];
    CHECK(depth[0] && depth[1] && stencil);
    id<MTLDepthStencilState> keep = [device newDepthStencilStateWithDescriptor:[MTLDepthStencilDescriptor new]];
    id<MTLDepthStencilState> write = stencil_state(device, MTLCompareFunctionAlways, MTLCompareFunctionAlways, MTLStencilOperationReplace);
    id<MTLDepthStencilState> front = stencil_state(device, MTLCompareFunctionAlways, MTLCompareFunctionNever, MTLStencilOperationReplace);
    id<MTLDepthStencilState> equal = stencil_state(device, MTLCompareFunctionEqual, MTLCompareFunctionEqual, MTLStencilOperationKeep);

    NSData *none = [NSMutableData dataWithLength:8 * 8 * 4];
    NSData *whole = draw(queue, (struct pass){all, depth[0], stencil, keep, MTLLoadActionClear, 0, 0, MTLCullModeNone, MTLWindingClockwise});
    NSData *triangle = draw(queue, (struct pass){half, depth[0], stencil, write, MTLLoadActionClear, 0x5A, 0x5A, MTLCullModeNone, MTLWindingClockwise});
    int covered = 0;
    for (int i = 0; i < 64; i++) covered += ((const uint8_t *)triangle.bytes)[i * 4 + 2] != 0;
    CHECK(covered > 20 && covered < 45 && ![whole isEqual:triangle]);
    /* the values stay in the stencil texture: the next pass has another depth texture */
    CHECK([draw(queue, (struct pass){all, depth[1], stencil, equal, MTLLoadActionLoad, 0x5A, 0x5A, MTLCullModeNone, MTLWindingClockwise}) isEqual:triangle]);
    CHECK([draw(queue, (struct pass){all, depth[1], stencil, equal, MTLLoadActionLoad, 0x5B, 0x5B, MTLCullModeNone, MTLWindingClockwise}) isEqual:none]);
    CHECK([draw(queue, (struct pass){all, depth[1], stencil, equal, MTLLoadActionClear, 0x10, 0x10, MTLCullModeNone, MTLWindingClockwise}) isEqual:whole]);
    for (int ccw = 0; ccw < 2; ccw++) {   /* the triangle shows its front with the counter-clockwise winding, its back with the clockwise one */
        MTLWinding w = ccw ? MTLWindingCounterClockwise : MTLWindingClockwise;
        CHECK([draw(queue, (struct pass){half, depth[0], stencil, front, MTLLoadActionClear, 1, 2, MTLCullModeNone, w}) isEqual:ccw ? triangle : none]);
        CHECK([draw(queue, (struct pass){half, depth[0], stencil, write, MTLLoadActionClear, 1, 2, MTLCullModeNone, w}) isEqual:triangle]);
        uint32_t written = ccw ? 1 : 2;
        CHECK([draw(queue, (struct pass){all, depth[1], stencil, equal, MTLLoadActionLoad, written, written, MTLCullModeNone, w}) isEqual:triangle]);
        CHECK([draw(queue, (struct pass){half, depth[0], stencil, keep, MTLLoadActionClear, 0, 0, MTLCullModeFront, w}) isEqual:ccw ? none : triangle]);
        CHECK([draw(queue, (struct pass){half, depth[0], stencil, keep, MTLLoadActionClear, 0, 0, MTLCullModeBack, w}) isEqual:ccw ? triangle : none]);
    }
    puts("PASS stencil8 and depth32Float textures in one render pass, and face culling");
}

/* mo-4zvmmv: a renderer reads from these results which objects are behind others. A blit after the pass must see them too. */
static void check_visibility(const char *path) {
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    NSError *error = nil;
    id<MTLLibrary> library = [device newLibraryWithURL:[NSURL fileURLWithPath:@(path)] error:&error];
    id<MTLCommandQueue> queue = [device newCommandQueue];
    CHECK(library && queue);
    id<MTLRenderPipelineState> half = pipeline(library, @"v"), all = pipeline(library, @"v_resolve");
    MTLTextureDescriptor *t = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatDepth32Float width:8 height:8 mipmapped:NO];
    t.usage = MTLTextureUsageRenderTarget;
    t.storageMode = MTLStorageModePrivate;
    id<MTLTexture> depth = [device newTextureWithDescriptor:t];
    t.pixelFormat = MTLPixelFormatStencil8;
    id<MTLTexture> stencil = [device newTextureWithDescriptor:t];
    t.pixelFormat = MTLPixelFormatRGBA8Unorm;
    id<MTLTexture> colour = [device newTextureWithDescriptor:t];
    uint64_t start[4] = {7, 7, 7, 7};
    id<MTLBuffer> results = [device newBufferWithBytes:start length:sizeof start options:MTLResourceStorageModeShared];
    id<MTLBuffer> copy = [device newBufferWithLength:sizeof start options:MTLResourceStorageModeShared];
    MTLDepthStencilDescriptor *less = [MTLDepthStencilDescriptor new];
    less.depthCompareFunction = MTLCompareFunctionLess;
    less.depthWriteEnabled = YES;
    MTLRenderPassDescriptor *d = [MTLRenderPassDescriptor renderPassDescriptor];
    d.colorAttachments[0].texture = colour;
    d.colorAttachments[0].loadAction = MTLLoadActionClear;
    d.colorAttachments[0].storeAction = MTLStoreActionStore;
    d.depthAttachment.texture = depth;
    d.depthAttachment.loadAction = MTLLoadActionClear;
    d.depthAttachment.clearDepth = 1;
    d.stencilAttachment.texture = stencil;
    d.stencilAttachment.loadAction = MTLLoadActionClear;
    d.visibilityResultBuffer = results;
    id<MTLCommandBuffer> buffer = [queue commandBuffer];
    id<MTLRenderCommandEncoder> e = [buffer renderCommandEncoderWithDescriptor:d];
    CHECK(e);
    [e setDepthStencilState:[device newDepthStencilStateWithDescriptor:less]];
    [e setRenderPipelineState:all];
    [e setVisibilityResultMode:MTLVisibilityResultModeCounting offset:0];
    [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [e setRenderPipelineState:half];   /* at the same depth as the first one: not less */
    [e setVisibilityResultMode:MTLVisibilityResultModeBoolean offset:8];
    [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [e setVisibilityResultMode:MTLVisibilityResultModeDisabled offset:0];
    [e setDepthStencilState:[device newDepthStencilStateWithDescriptor:[MTLDepthStencilDescriptor new]]];
    [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [e setVisibilityResultMode:MTLVisibilityResultModeBoolean offset:16];
    [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [e endEncoding];
    id<MTLBlitCommandEncoder> blit = [buffer blitCommandEncoder];
    [blit copyFromBuffer:results sourceOffset:0 toBuffer:copy destinationOffset:0 size:sizeof start];
    [blit endEncoding];
    [buffer commit];
    [buffer waitUntilCompleted];
    CHECK(buffer.status == MTLCommandBufferStatusCompleted);
    const uint64_t want[4] = {64, 0, 1, 7};
    const uint64_t *got = results.contents;
    printf("visibility results %llu %llu %llu %llu\n", got[0], got[1], got[2], got[3]);
    CHECK(!memcmp(got, want, sizeof want) && !memcmp(copy.contents, want, sizeof want));
    puts("PASS visibility results of a render pass");
}

/* mo-4zvmmv: command buffers that wait in one queue, as a renderer's do, must not keep the memory of the runs before them */
static size_t in_use(void) {
    malloc_statistics_t s;
    malloc_zone_statistics(NULL, &s);
    return s.size_in_use;
}
static void check_memory(const char *path) {
    enum { SIDE = 1024, RUNS = 16 };
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLLibrary> library = [device newLibraryWithURL:[NSURL fileURLWithPath:@(path)] error:NULL];
    id<MTLRenderPipelineState> all = pipeline(library, @"v_resolve");
    id<MTLCommandQueue> queue = [device newCommandQueue];
    MTLTextureDescriptor *t = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:SIDE height:SIDE mipmapped:NO];
    t.usage = MTLTextureUsageRenderTarget;
    id<MTLTexture> target = [device newTextureWithDescriptor:t];
    t.storageMode = MTLStorageModePrivate;
    t.pixelFormat = MTLPixelFormatDepth32Float;
    id<MTLTexture> depth = [device newTextureWithDescriptor:t];
    t.pixelFormat = MTLPixelFormatStencil8;
    id<MTLTexture> stencil = [device newTextureWithDescriptor:t];
    CHECK(queue && all && target && depth && stencil);
    size_t before = in_use();
    __block size_t after = 0;
    id<MTLCommandBuffer> last = nil;
    for (int i = 0; i < RUNS; i++) {
        MTLRenderPassDescriptor *d = [MTLRenderPassDescriptor renderPassDescriptor];
        d.colorAttachments[0].texture = target;
        d.colorAttachments[0].loadAction = MTLLoadActionClear;
        d.colorAttachments[0].storeAction = MTLStoreActionStore;
        d.depthAttachment.texture = depth;
        d.stencilAttachment.texture = stencil;
        last = [queue commandBuffer];
        id<MTLRenderCommandEncoder> e = [last renderCommandEncoderWithDescriptor:d];
        [e setRenderPipelineState:all];
        [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
        [e endEncoding];
        if (i == RUNS - 1) [last addCompletedHandler:^(id<MTLCommandBuffer> b) { (void)b; after = in_use(); }];
        [last commit];
    }
    [last waitUntilCompleted];
    CHECK(last.status == MTLCommandBufferStatusCompleted && after);
    size_t grown = after > before ? after - before : 0;
    if (grown >= (size_t)4 * SIDE * SIDE * 4) fprintf(stderr, "%d runs of a %d byte texture kept %zu bytes\n", RUNS, SIDE * SIDE * 4, grown);
    CHECK(grown < (size_t)4 * SIDE * SIDE * 4);
    puts("PASS memory of the runs that wait in one queue");
}

static MTLArgumentDescriptor *argument(MTLDataType type, NSUInteger index, NSUInteger length, NSUInteger alignment) {
    MTLArgumentDescriptor *a = [MTLArgumentDescriptor argumentDescriptor];
    a.dataType = type;
    a.index = index;
    a.arrayLength = length;
    a.constantBlockAlignment = alignment;
    return a;
}

/* mo-4zvmmv: an argument buffer that descriptors describe has the layout of the Metal struct
 *   { float a; float3 b; texture2d<float> c; device float *d[3]; uchar e; float3x3 f; half2 g; alignas(64) int h; } */
static void check_arguments(void) {
    enum { START = 256, LENGTH = 256 };
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLArgumentEncoder> e = [device newArgumentEncoderWithArguments:@[
        argument(MTLDataTypeHalf2, 8, 0, 0), argument(MTLDataTypeFloat, 0, 0, 0), argument(MTLDataTypeFloat3, 1, 0, 0), argument(MTLDataTypeTexture, 2, 0, 0),
        argument(MTLDataTypePointer, 3, 3, 0), argument(MTLDataTypeUChar, 6, 0, 0), argument(MTLDataTypeFloat3x3, 7, 0, 0), argument(MTLDataTypeInt, 9, 0, 64)]];
    CHECK(e && e.encodedLength == LENGTH && e.alignment >= 64);
    id<MTLBuffer> table = [device newBufferWithLength:START + LENGTH options:MTLResourceStorageModeShared];
    id<MTLBuffer> data = [device newBufferWithLength:64 options:MTLResourceStorageModeShared];
    id<MTLTexture> texture = [device newTextureWithDescriptor:[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:4 height:4 mipmapped:NO]];
    CHECK(table && data && texture);
    [e setArgumentBuffer:table offset:START];
    char *start = (char *)table.contents + START;
    static const struct { NSUInteger index, offset; } members[] = {{0, 0}, {1, 16}, {2, 32}, {3, 40}, {4, 48}, {5, 56}, {6, 64}, {7, 80}, {8, 128}, {9, 192}};
    for (size_t i = 0; i < sizeof members / sizeof *members; i++) CHECK((char *)[e constantDataAtIndex:members[i].index] == start + members[i].offset);
    CHECK(![e constantDataAtIndex:10]);
    [e setTexture:texture atIndex:2];
    [e setBuffer:data offset:16 atIndex:4];
    uint64_t handle, address[3];
    memcpy(&handle, start + 32, sizeof handle);
    memcpy(address, start + 40, sizeof address);
    CHECK(handle == texture.gpuResourceID._impl && address[1] == data.gpuAddress + 16 && !address[0] && !address[2]);
    CHECK(![device newArgumentEncoderWithArguments:@[argument(MTLDataTypeStruct, 0, 0, 0)]]);
    puts("PASS argument buffer from descriptors");
}

/* mo-4zvmmv: a texel of a mipmap is the mean of the area that it covers, in linear light for sRGB, and level 0 keeps its contents */
static void make_mipmaps(id<MTLCommandQueue> queue, id<MTLTexture> texture) {
    id<MTLCommandBuffer> buffer = [queue commandBuffer];
    id<MTLBlitCommandEncoder> blit = [buffer blitCommandEncoder];
    [blit generateMipmapsForTexture:texture];
    [blit endEncoding];
    [buffer commit];
    [buffer waitUntilCompleted];
    CHECK(buffer.status == MTLCommandBufferStatusCompleted);
}
static void check_mipmaps(void) {
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLCommandQueue> queue = [device newCommandQueue];
    /* 5 x 2 texels, 0 1 2 3 4 and 10 11 12 13 14: 2 x 1 texels of 2.5 x 2 (0 1 and half of 2, 5.8; half of 2, 3 and 4, 8.2), then their mean */
    MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRG32Float width:5 height:2 mipmapped:YES];
    d.textureType = MTLTextureType2DArray;
    d.arrayLength = 2;
    d.storageMode = MTLStorageModeShared;
    id<MTLTexture> t = [device newTextureWithDescriptor:d];
    CHECK(t && t.mipmapLevelCount == 3);
    float texels[2][5][2], level[2][2], top[2], kept[2][5][2];
    for (int slice = 0; slice < 2; slice++) {
        for (int y = 0; y < 2; y++) for (int x = 0; x < 5; x++) { texels[y][x][0] = x + 10 * y; texels[y][x][1] = 100 * slice; }
        [t replaceRegion:MTLRegionMake2D(0, 0, 5, 2) mipmapLevel:0 slice:slice withBytes:texels bytesPerRow:sizeof texels[0] bytesPerImage:0];
    }
    make_mipmaps(queue, t);
    for (int slice = 0; slice < 2; slice++) {
        [t getBytes:level bytesPerRow:sizeof level bytesPerImage:0 fromRegion:MTLRegionMake2D(0, 0, 2, 1) mipmapLevel:1 slice:slice];
        [t getBytes:top bytesPerRow:sizeof top bytesPerImage:0 fromRegion:MTLRegionMake2D(0, 0, 1, 1) mipmapLevel:2 slice:slice];
        CHECK(fabsf(level[0][0] - 5.8f) < 1e-4f && fabsf(level[1][0] - 8.2f) < 1e-4f && fabsf(top[0] - 7) < 1e-4f);
        CHECK(fabsf(level[0][1] - 100 * slice) < 1e-3f && fabsf(level[1][1] - 100 * slice) < 1e-3f && fabsf(top[1] - 100 * slice) < 1e-3f);
    }
    [t getBytes:kept bytesPerRow:sizeof kept[0] bytesPerImage:0 fromRegion:MTLRegionMake2D(0, 0, 5, 2) mipmapLevel:0 slice:1];
    CHECK(!memcmp(kept, texels, sizeof kept));
    /* black and white in sRGB: half the light is 188, half the alpha is 128 */
    static const struct { MTLPixelFormat format; uint8_t two[2][8], one[8]; NSUInteger size; } pairs[] = {
        {MTLPixelFormatBGRA8Unorm_sRGB, {{0, 0, 0, 0}, {255, 255, 255, 255}}, {188, 188, 188, 128}, 4},
        {MTLPixelFormatRGBA8Unorm, {{0, 10, 20, 0}, {200, 30, 20, 100}}, {100, 20, 20, 50}, 4},
        {MTLPixelFormatRGBA16Float, {{0, 0x3c, 0, 0xc0, 0, 0, 0, 0x3c}, {0, 0x42, 0, 0x40, 0, 0x38, 0, 0x3c}}, {0, 0x40, 0, 0, 0, 0x34, 0, 0x3c}, 8}, /* 1 and 3, -2 and 2, 0 and 0.5, 1 */
        {MTLPixelFormatRG11B10Float, {{0xc0, 0x03, 0x1e, 0x78}, {0x20, 0x04, 0x1e, 0x78}}, {0x00, 0x04, 0x1e, 0x78}, 4}, /* 1 and 3, then 1 1 */
        /* a visionOS app's layers: 0 and 1 are the codes 384 and 894 in the upper 10 of 16 bits, their mean is 639, and 759 for half the light */
        {MTLPixelFormatBGRA10_XR, {{0, 0x60, 0, 0x60, 0, 0x60, 0, 0x60}, {0x80, 0xdf, 0x80, 0xdf, 0x80, 0xdf, 0x80, 0xdf}}, {0xc0, 0x9f, 0xc0, 0x9f, 0xc0, 0x9f, 0xc0, 0x9f}, 8},
        {MTLPixelFormatBGRA10_XR_sRGB, {{0, 0x60, 0, 0x60, 0, 0x60, 0, 0x60}, {0x80, 0xdf, 0x80, 0xdf, 0x80, 0xdf, 0x80, 0xdf}}, {0xc0, 0xbd, 0xc0, 0xbd, 0xc0, 0xbd, 0xc0, 0x9f}, 8},
    };
    for (size_t i = 0; i < sizeof pairs / sizeof *pairs; i++) {
        d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:pairs[i].format width:2 height:1 mipmapped:YES];
        d.storageMode = MTLStorageModeShared;
        t = [device newTextureWithDescriptor:d];
        CHECK(t && t.mipmapLevelCount == 2);
        uint8_t two[16], one[8] = {0};
        for (int k = 0; k < 2; k++) memcpy(two + k * pairs[i].size, pairs[i].two[k], pairs[i].size);
        [t replaceRegion:MTLRegionMake2D(0, 0, 2, 1) mipmapLevel:0 withBytes:two bytesPerRow:2 * pairs[i].size];
        make_mipmaps(queue, t);
        [t getBytes:one bytesPerRow:pairs[i].size fromRegion:MTLRegionMake2D(0, 0, 1, 1) mipmapLevel:1];
        if (memcmp(one, pairs[i].one, pairs[i].size)) fprintf(stderr, "format %lu: %02x %02x %02x %02x %02x %02x %02x %02x\n", (unsigned long)pairs[i].format, one[0], one[1], one[2], one[3], one[4], one[5], one[6], one[7]);
        CHECK(!memcmp(one, pairs[i].one, pairs[i].size));
    }
    puts("PASS mipmaps");
}

/* mo-4zvmmv: a texture in BGRA10_XR_sRGB that is drawn into through a view in BGRA10_XR, as CoreAnimation draws the layers of a visionOS app: the same bits, but the view stores a
 * colour as it is. The codes are the colour x 510 + 384 in the upper 10 of 16 bits, after the sRGB curve in the sRGB format. */
static id<MTLRenderCommandEncoder> clear_pass(id<MTLCommandBuffer> buffer, id<MTLTexture> texture, NSUInteger level, NSUInteger slice, MTLClearColor colour, id<MTLTexture> second, NSUInteger second_slice) {
    MTLRenderPassDescriptor *d = [MTLRenderPassDescriptor renderPassDescriptor];
    for (int i = 0; i < (second ? 2 : 1); i++) {
        d.colorAttachments[i].texture = i ? second : texture;
        d.colorAttachments[i].level = level;
        d.colorAttachments[i].slice = i ? second_slice : slice;
        d.colorAttachments[i].loadAction = MTLLoadActionClear;
        d.colorAttachments[i].clearColor = colour;
        d.colorAttachments[i].storeAction = MTLStoreActionStore;
    }
    return [buffer renderCommandEncoderWithDescriptor:d];
}
static BOOL xr_texels(id<MTLTexture> t, NSUInteger level, NSUInteger slice, NSUInteger width, NSUInteger height, NSUInteger first, NSUInteger count, int b, int g, int r, int a) {
    uint16_t want[4] = {(uint16_t)(b << 6), (uint16_t)(g << 6), (uint16_t)(r << 6), (uint16_t)(a << 6)}, got[64][4];
    [t getBytes:got bytesPerRow:width * 8 bytesPerImage:0 fromRegion:MTLRegionMake2D(0, 0, width, height) mipmapLevel:level slice:slice];
    for (NSUInteger i = first; i < first + count; i++)
        if (memcmp(got[i], want, 8)) {
            fprintf(stderr, "texel %lu of level %lu slice %lu: %d %d %d %d, not %d %d %d %d\n", (unsigned long)i, (unsigned long)level, (unsigned long)slice,
                    got[i][0] >> 6, got[i][1] >> 6, got[i][2] >> 6, got[i][3] >> 6, b, g, r, a);
            return NO;
        }
    return YES;
}
static void check_xr_views(const char *path) {
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    NSError *error = nil;
    id<MTLLibrary> library = [device newLibraryWithURL:[NSURL fileURLWithPath:@(path)] error:&error];
    id<MTLCommandQueue> queue = [device newCommandQueue];
    MTLTextureDescriptor *d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA10_XR_sRGB width:8 height:8 mipmapped:YES];
    d.textureType = MTLTextureType2DArray;
    d.arrayLength = 2;
    d.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead | MTLTextureUsagePixelFormatView;
    d.storageMode = MTLStorageModeShared;
    id<MTLTexture> srgb = [device newTextureWithDescriptor:d], plain = [srgb newTextureViewWithPixelFormat:MTLPixelFormatBGRA10_XR];
    CHECK(library && srgb && plain);
    MTLRenderPipelineDescriptor *p = [MTLRenderPipelineDescriptor new];
    p.vertexFunction = [library newFunctionWithName:@"v"];
    p.fragmentFunction = [library newFunctionWithName:@"f_resolve"];
    p.colorAttachments[0].pixelFormat = MTLPixelFormatBGRA10_XR_sRGB;
    id<MTLRenderPipelineState> half = [device newRenderPipelineStateWithDescriptor:p error:&error];
    CHECK(half);
    uint16_t untouched[64][4];
    for (int i = 0; i < 64; i++) for (int k = 0; k < 4; k++) untouched[i][k] = (uint16_t)((500 + 100 * k) << 6);
    [srgb replaceRegion:MTLRegionMake2D(0, 0, 8, 8) mipmapLevel:0 slice:0 withBytes:untouched bytesPerRow:sizeof untouched[0] * 8 bytesPerImage:0];
    /* 0.5, 0.25, 1 and 0.5 are the codes 639, 512, 894 and 639, and 759, 658, 894 and 639 after the sRGB curve */
    MTLClearColor colour = MTLClearColorMake(1, 0.25, 0.5, 0.5);
    id<MTLCommandBuffer> buffer = [queue commandBuffer];
    [clear_pass(buffer, plain, 0, 1, colour, nil, 0) endEncoding];
    [clear_pass(buffer, srgb, 1, 1, colour, nil, 0) endEncoding];
    /* the next pass loads what the first one stored through the view, and draws over the lower left half */
    MTLRenderPassDescriptor *load = [MTLRenderPassDescriptor renderPassDescriptor];
    load.colorAttachments[0].texture = srgb;
    load.colorAttachments[0].slice = 1;
    load.colorAttachments[0].loadAction = MTLLoadActionLoad;
    load.colorAttachments[0].storeAction = MTLStoreActionStore;
    id<MTLRenderCommandEncoder> e = [buffer renderCommandEncoderWithDescriptor:load];
    [e setRenderPipelineState:half];
    [e drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3];
    [e endEncoding];
    [buffer commit];
    [buffer waitUntilCompleted];
    CHECK(buffer.status == MTLCommandBufferStatusCompleted);
    CHECK(xr_texels(srgb, 0, 1, 8, 8, 7, 1, 639, 512, 894, 639) && !xr_texels(srgb, 0, 1, 8, 8, 56, 1, 639, 512, 894, 639));
    CHECK(xr_texels(plain, 1, 1, 4, 4, 0, 16, 759, 658, 894, 639) && xr_texels(srgb, 0, 0, 8, 8, 0, 64, 500, 600, 700, 800));
    /* one pass that stores one slice in each format */
    buffer = [queue commandBuffer];
    [clear_pass(buffer, plain, 0, 0, colour, srgb, 1) endEncoding];
    [clear_pass(buffer, srgb, 1, 0, colour, plain, 1) endEncoding];
    [buffer commit];
    [buffer waitUntilCompleted];
    CHECK(xr_texels(srgb, 0, 0, 8, 8, 0, 64, 639, 512, 894, 639) && xr_texels(srgb, 0, 1, 8, 8, 0, 64, 759, 658, 894, 639));
    CHECK(xr_texels(srgb, 1, 0, 4, 4, 0, 16, 759, 658, 894, 639) && xr_texels(srgb, 1, 1, 4, 4, 0, 16, 639, 512, 894, 639));
    /* a new texture, whose zero bits are no alpha value of the format, is drawn in one format and only read in the other */
    d = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA10_XR_sRGB width:8 height:8 mipmapped:NO];
    d.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead | MTLTextureUsagePixelFormatView;
    d.storageMode = MTLStorageModeShared;
    id<MTLTexture> layer = [device newTextureWithDescriptor:d];
    buffer = [queue commandBuffer];
    e = clear_pass(buffer, [layer newTextureViewWithPixelFormat:MTLPixelFormatBGRA10_XR], 0, 0, colour, nil, 0);
    [e useResource:layer usage:MTLResourceUsageRead stages:MTLRenderStageFragment];
    [e endEncoding];
    [buffer commit];
    [buffer waitUntilCompleted];
    CHECK(xr_texels(layer, 0, 0, 8, 8, 0, 64, 639, 512, 894, 639));
    /* the memory of an IOSurface */
    IOSurfaceRef surface = IOSurfaceCreate((__bridge CFDictionaryRef)@{(__bridge NSString *)kIOSurfaceWidth: @8, (__bridge NSString *)kIOSurfaceHeight: @8,
        (__bridge NSString *)kIOSurfaceBytesPerElement: @8, (__bridge NSString *)kIOSurfacePixelFormat: @((uint32_t)'w40a')});
    layer = [device newTextureWithDescriptor:d iosurface:surface plane:0];
    buffer = [queue commandBuffer];
    [clear_pass(buffer, [layer newTextureViewWithPixelFormat:MTLPixelFormatBGRA10_XR], 0, 0, colour, nil, 0) endEncoding];
    [buffer commit];
    [buffer waitUntilCompleted];
    CHECK(IOSurfaceLock(surface, kIOSurfaceLockReadOnly, NULL) == KERN_SUCCESS);
    const uint16_t *texel = (const uint16_t *)((const char *)IOSurfaceGetBaseAddress(surface) + 7 * IOSurfaceGetBytesPerRow(surface)) + 7 * 4;
    CHECK(texel[0] >> 6 == 639 && texel[1] >> 6 == 512 && texel[2] >> 6 == 894 && texel[3] >> 6 == 639);
    CHECK(IOSurfaceUnlock(surface, kIOSurfaceLockReadOnly, NULL) == KERN_SUCCESS);
    CFRelease(surface);
    puts("PASS views of a BGRA10_XR texture in its other format");
}

/* mo-4zvmmv: there is no audio device, so PHASE makes no engine. It finds that out after seconds of work, and RealityKit asks after every frame: only the first request may try */
static void check_audio_engine(void) {
    if ([[PHASEEngine alloc] initWithUpdateMode:PHASEUpdateModeManual]) { puts("SKIP PHASE engine: it started, so this system has an audio device"); return; }
    PHASEEngine *again = [PHASEEngine alloc];
    CHECK(!again);
    CHECK(![again initWithUpdateMode:PHASEUpdateModeManual]);
    puts("PASS a PHASE engine that could not start is not tried again");
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc == 3 && !strcmp(argv[1], "--passes")) { check_passes(argv[2]); check_visibility(argv[2]); check_memory(argv[2]); check_arguments(); check_mipmaps(); check_xr_views(argv[2]); check_audio_engine(); }
        else if (argc > 1) child();
        else parent(argv[0]);
    }
    return 0;
}
