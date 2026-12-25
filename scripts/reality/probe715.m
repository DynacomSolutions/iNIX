/* 10.INIX-715: probe715, our own observer of what a Metal device answers, for the same program on the Mac and under dxrun.
 *
 * Loaded with DYLD_INSERT_LIBRARIES into scripts/reality/render710.swift (the Mac-built binary of 10.INIX-710), on the Mac alone and on
 * Linux after softmtl. It changes no answer: every wrapped method calls the original and prints what it returned. Black-box only:
 * the selectors come from the public Metal headers (the MTLDevice, MTLTexture, MTLResource and MTLHeap protocols of the SDK) and from the
 * list softmtl logged as sent to its own device ("softmtl: miss ..."). No Apple code is read; only the values the device returns.
 *
 * Output on stderr, one line each, first occurrence only (a key is the selector, its arguments and the answer):
 *   P715 DEV <selector> <answer>                    the device's answers at load, before the program runs
 *   P715 FMT <format> ok=<0|1> fmt=<f> usage=<u>    PROBE715_FORMATS=N,N,...: a 8x8 2D texture of each format, usage read|write
 *   P715 CALL <n> DEV|TEX|HEAP <selector> <args> -> <answer>     a call the program (RealityKit, CoreRE, MPS) made, in first-seen order
 *   P715 MPS <class> src=<fmt> dst=<fmt> dstusage=<u>  an MPSUnaryImageKernel / MPSImageScale encode (public API), before it runs
 * PROBE715_TEXFMTS=N,N,...: the texture formats whose getter calls are logged (default 71,81,500 and every format above 300).
 * PROBE715_QUIET=1: no CALL lines (the snapshot only). PROBE715_ALLENC=1: "P715 SEQ <encoder> ROLE <selector> (<args>)" for every encoder and command
 * buffer call, in order, instead of the first of each. */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#import <objc/message.h>
#include <dlfcn.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static NSMutableSet *seen;
static unsigned long seq;
static int quiet, allenc;
static long texfmts[64]; static int ntexfmts;

static BOOL emit_once_quiet(NSString *key)   /* first time KEY is seen */
{
    pthread_mutex_lock(&mu);
    BOOL fresh = ![seen containsObject:key]; if (fresh) [seen addObject:key];
    pthread_mutex_unlock(&mu);
    return fresh;
}
static void emit_once(NSString *key, NSString *line)
{
    pthread_mutex_lock(&mu);
    BOOL fresh = ![seen containsObject:key];
    if (fresh) { [seen addObject:key]; seq++; fprintf(stderr, "P715 %s\n", [[line stringByReplacingOccurrencesOfString:@"#" withString:[NSString stringWithFormat:@"%lu", seq]] UTF8String]); }
    pthread_mutex_unlock(&mu);
}

/* ---- describing values ---------------------------------------------------------------------------------------------------------- */

static IMP orig_pixfmt, orig_usage;
static NSString *desc_obj(id o)
{
    if (!o) return @"nil";
    if ([o isKindOfClass:[MTLTextureDescriptor class]]) {
        MTLTextureDescriptor *d = o;
        return [NSString stringWithFormat:@"desc(type=%lu fmt=%lu %lux%lux%lu mips=%lu arr=%lu samples=%lu usage=%lu storage=%lu)", (unsigned long)d.textureType,
                (unsigned long)d.pixelFormat, (unsigned long)d.width, (unsigned long)d.height, (unsigned long)d.depth, (unsigned long)d.mipmapLevelCount,
                (unsigned long)d.arrayLength, (unsigned long)d.sampleCount, (unsigned long)d.usage, (unsigned long)d.storageMode];
    }
    if ([o conformsToProtocol:@protocol(MTLTexture)]) {
        id<MTLTexture> t = o;
        return [NSString stringWithFormat:@"tex(type=%lu fmt=%lu %lux%lu usage=%lu)", (unsigned long)t.textureType, (unsigned long)t.pixelFormat,
                (unsigned long)t.width, (unsigned long)t.height, (unsigned long)t.usage];
    }
    if ([o conformsToProtocol:@protocol(MTLBuffer)]) return [NSString stringWithFormat:@"buf(len=%lu)", (unsigned long)[(id<MTLBuffer>)o length]];
    if ([o isKindOfClass:[NSString class]]) return [NSString stringWithFormat:@"\"%@\"", o];
    if ([o isKindOfClass:[NSNumber class]]) return [o stringValue];
    if ([o isKindOfClass:[NSArray class]]) return [NSString stringWithFormat:@"array(%lu)", (unsigned long)[o count]];
    return @"obj";
}

static char kind_of(const char *t)
{
    while (*t && strchr("rnNoORV", *t)) t++;   /* qualifiers */
    switch (*t) {
    case 'c': case 'C': case 'B': return 'b';
    case 's': case 'S': case 'i': case 'I': case 'l': case 'L': case 'q': case 'Q': return 'i';
    case '@': return t[1] == '?' ? 'p' : 'o';
    case '^': case '*': case ':': case '#': return 'p';
    case 'v': return 'v';
    default: return 0;   /* structs, floats, unions: not wrapped */
    }
}

/* ---- the wrapper: every argument and the answer in integer registers (arm64), so one function forwards them all ------------------ */

typedef uint64_t (*fn6)(id, SEL, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
struct wrapped { SEL sel; Class cls; IMP orig; const char *role; char ret, arg[6]; int nargs; };
static struct wrapped W[1024]; static int nW;

static struct wrapped *find(id self, SEL s, const char *role)
{
    for (Class c = object_getClass(self); c; c = class_getSuperclass(c))
        for (int i = 0; i < nW; i++) if (W[i].sel == s && W[i].cls == c && !strcmp(W[i].role, role)) return &W[i];
    return NULL;
}

static NSString *val(char k, uint64_t v)
{
    switch (k) {
    case 'b': return [NSString stringWithFormat:@"%u", (unsigned)(v & 0xff)];
    case 'i': return [NSString stringWithFormat:@"%lld", (long long)v];
    case 'o': return desc_obj((__bridge id)(void *)v);
    case 'p': return v ? @"ptr" : @"null";
    case 'v': return @"void";
    }
    return @"?";
}

static BOOL tex_watched(id self)
{
    if (!orig_pixfmt) return NO;
    long f = (long)((NSUInteger (*)(id, SEL))orig_pixfmt)(self, @selector(pixelFormat));
    for (int i = 0; i < ntexfmts; i++) if (texfmts[i] == f) return YES;
    return !ntexfmts && (f == 71 || f == 81 || f > 300);
}

/* call counts of encoders and command buffers, printed at exit: "P715 COUNT ROLE SELECTOR N" */
static NSMutableDictionary *counts;
static void count_call(const char *role, const char *sn)
{
    pthread_mutex_lock(&mu);
    NSString *k = [NSString stringWithFormat:@"%s %s", role, sn];
    counts[k] = @([counts[k] unsignedLongValue] + 1);
    pthread_mutex_unlock(&mu);
}
static void print_counts(void)
{
    pthread_mutex_lock(&mu);
    for (NSString *k in [[counts allKeys] sortedArrayUsingSelector:@selector(compare:)]) fprintf(stderr, "P715 COUNT %s %lu\n", k.UTF8String, [counts[k] unsignedLongValue]);
    pthread_mutex_unlock(&mu);
}

/* ---- pipeline reflection as the device gives it (public MTLBinding, MTLStructType, MTLArrayType API): "P715 REFL <pipeline> <stage> ..." ---- */
static void dump_struct(NSString *who, NSString *path, MTLStructType *st, int depth)
{
    if (!st || depth > 6) return;
    for (MTLStructMember *m in st.members) {
        NSString *p = path.length ? [NSString stringWithFormat:@"%@.%@", path, m.name] : m.name;
        NSMutableString *x = [NSMutableString stringWithFormat:@"P715 REFL %@ member %@ offset=%lu type=%lu", who, p, (unsigned long)m.offset, (unsigned long)m.dataType];
        MTLArrayType *a = m.dataType == MTLDataTypeArray ? m.arrayType : nil;
        if (a) [x appendFormat:@" array(len=%lu stride=%lu element=%lu)", (unsigned long)a.arrayLength, (unsigned long)a.stride, (unsigned long)a.elementType];
        if (m.dataType == MTLDataTypePointer && m.pointerType) [x appendFormat:@" pointer(element=%lu size=%lu)", (unsigned long)m.pointerType.elementType, (unsigned long)m.pointerType.dataSize];
        fprintf(stderr, "%s\n", x.UTF8String);
        if (m.dataType == MTLDataTypeStruct) dump_struct(who, p, m.structType, depth + 1);
        if (a && a.elementType == MTLDataTypeStruct) dump_struct(who, [p stringByAppendingString:@"[]"], a.elementStructType, depth + 1);
    }
}
static void dump_bindings(NSString *who, NSArray *bs)
{
    for (id<MTLBinding> b in bs) {
        NSMutableString *x = [NSMutableString stringWithFormat:@"P715 REFL %@ binding %@ type=%ld index=%lu access=%ld used=%d argument=%d", who, b.name, (long)b.type,
                              (unsigned long)b.index, (long)b.access, b.used, b.argument];
        if (b.type == MTLBindingTypeBuffer) {
            id<MTLBufferBinding> bb = (id<MTLBufferBinding>)b;
            [x appendFormat:@" size=%lu align=%lu datatype=%lu struct=%d pointer=%d", (unsigned long)bb.bufferDataSize, (unsigned long)bb.bufferAlignment, (unsigned long)bb.bufferDataType,
             bb.bufferStructType != nil, bb.bufferPointerType != nil];
            if ([(id)b respondsToSelector:@selector(isVertexDescriptorBuffer)]) [x appendFormat:@" vdbuffer=%d", ((BOOL (*)(id, SEL))objc_msgSend)(b, @selector(isVertexDescriptorBuffer))];
            fprintf(stderr, "%s\n", x.UTF8String);
            NSString *w = [NSString stringWithFormat:@"%@ %@", who, b.name];
            dump_struct(w, @"", bb.bufferStructType, 0);
            if (!bb.bufferStructType && bb.bufferPointerType) dump_struct(w, @"*", bb.bufferPointerType.elementStructType, 0);
        } else if (b.type == MTLBindingTypeTexture) {
            id<MTLTextureBinding> tb = (id<MTLTextureBinding>)b;
            [x appendFormat:@" texturetype=%lu datatype=%lu depth=%d arraylength=%lu", (unsigned long)tb.textureType, (unsigned long)tb.textureDataType, tb.depthTexture, (unsigned long)tb.arrayLength];
            fprintf(stderr, "%s\n", x.UTF8String);
        } else fprintf(stderr, "%s\n", x.UTF8String);
    }
}
static void dump_render_reflection(MTLRenderPipelineDescriptor *d, MTLRenderPipelineReflection *r)
{
    if (!r || ![d isKindOfClass:[MTLRenderPipelineDescriptor class]]) return;
    NSString *who = [NSString stringWithFormat:@"%@+%@", d.vertexFunction.name ?: @"-", d.fragmentFunction.name ?: @"-"];
    if (!emit_once_quiet([@"REFL " stringByAppendingString:who])) return;
    dump_bindings([who stringByAppendingString:@" vertex"], r.vertexBindings);
    dump_bindings([who stringByAppendingString:@" fragment"], r.fragmentBindings);
}

/* every render pipeline asked for: label, functions, linked functions; per function, once, the constants and vertex attributes the device answers */
static void dump_fn(id<MTLFunction> f)
{
    if (!f || !emit_once_quiet([NSString stringWithFormat:@"FN %p", (__bridge void *)f])) return;
    NSDictionary *cs = f.functionConstantsDictionary;
    fprintf(stderr, "P715 FN %s type=%lu constants=%lu vertexAttributes=%lu stageInputAttributes=%lu\n", f.name.UTF8String, (unsigned long)f.functionType,
            (unsigned long)cs.count, (unsigned long)f.vertexAttributes.count, (unsigned long)f.stageInputAttributes.count);
    for (NSString *k in [cs.allKeys sortedArrayUsingSelector:@selector(compare:)]) {
        MTLFunctionConstant *c = cs[k];
        fprintf(stderr, "P715 FNC %s %s index=%lu type=%lu required=%d\n", f.name.UTF8String, c.name.UTF8String, (unsigned long)c.index, (unsigned long)c.type, c.required);
    }
    for (MTLVertexAttribute *a in f.vertexAttributes)
        fprintf(stderr, "P715 FNA %s %s index=%lu type=%lu active=%d\n", f.name.UTF8String, a.name.UTF8String, (unsigned long)a.attributeIndex, (unsigned long)a.attributeType, a.active);
}
static void dump_pipe(const char *sn, MTLRenderPipelineDescriptor *d)
{
    if (![d isKindOfClass:[MTLRenderPipelineDescriptor class]]) return;
    NSMutableString *lv = [NSMutableString string], *lf = [NSMutableString string];
    for (id<MTLFunction> f in d.vertexLinkedFunctions.functions) [lv appendFormat:@"%@,", f.name];
    for (id<MTLFunction> f in d.fragmentLinkedFunctions.functions) [lf appendFormat:@"%@,", f.name];
    NSString *k = [NSString stringWithFormat:@"%@ %@+%@ [%@] [%@] %lu", d.label ?: @"-", d.vertexFunction.name ?: @"-", d.fragmentFunction.name ?: @"-", lv, lf,
                   (unsigned long)d.colorAttachments[0].pixelFormat];
    if (emit_once_quiet([@"PIPE " stringByAppendingString:k])) fprintf(stderr, "P715 PIPE %s %s\n", sn, k.UTF8String);
    dump_fn(d.vertexFunction); dump_fn(d.fragmentFunction);
}

/* the function reflection CoreRE asks for (reflectionWithOptions:, observed on softmtl's functions); its answer's public `bindings` */
static IMP orig_fnrefl;
static id fn_refl(id self, SEL c, NSUInteger o)
{
    id r = ((id (*)(id, SEL, NSUInteger))orig_fnrefl)(self, c, o);
    NSString *n = [(id<MTLFunction>)self name];
    if (r && [r respondsToSelector:@selector(bindings)] && emit_once_quiet([NSString stringWithFormat:@"FNREFL %@ %lu", n, (unsigned long)o]))
        dump_bindings([NSString stringWithFormat:@"fn:%@ opt=%lu", n, (unsigned long)o], [r bindings]);
    return r;
}

static uint64_t wrap(const char *role, id self, SEL _cmd, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5)
{
    struct wrapped *w = find(self, _cmd, role);
    if (!w) { fprintf(stderr, "P715 lost %s %s\n", role, sel_getName(_cmd)); return 0; }
    uint64_t r = ((fn6)w->orig)(self, _cmd, a0, a1, a2, a3, a4, a5);
    if (!strcmp(role, "DEV") && _cmd == @selector(newRenderPipelineStateWithDescriptor:options:reflection:error:) && a2 && r)
        dump_render_reflection((__bridge id)(void *)a0, *(__autoreleasing MTLRenderPipelineReflection **)(void *)a2);
    if (!strcmp(role, "DEV") && strstr(sel_getName(_cmd), "RenderPipelineState") && a0) dump_pipe(sel_getName(_cmd), (__bridge id)(void *)a0);
    if (quiet) return r;
    if (!strcmp(role, "TEX") && !tex_watched(self)) return r;
    uint64_t a[6] = { a0, a1, a2, a3, a4, a5 };
    NSMutableString *args = [NSMutableString string];
    for (int i = 0; i < w->nargs; i++) [args appendFormat:@"%s%@", i ? "," : "", val(w->arg[i], a[i])];
    NSString *who = @"";
    if (!strcmp(role, "TEX") && orig_pixfmt)
        who = [NSString stringWithFormat:@"[fmt=%lu usage=%lu] ", (unsigned long)((NSUInteger (*)(id, SEL))orig_pixfmt)(self, @selector(pixelFormat)),
               orig_usage ? (unsigned long)((NSUInteger (*)(id, SEL))orig_usage)(self, @selector(usage)) : 0ul];
    const char *sn = sel_getName(_cmd);
    BOOL enc = !strcmp(role, "ENC") || !strcmp(role, "CB");
    if (enc) {   /* encoders and command buffers: counted, and once per selector and small integer arguments (indexes) */
        count_call(role, sn);
        NSMutableString *k = [NSMutableString string];
        for (int i = 0; i < w->nargs; i++) {
            NSString *x = w->arg[i] == 'i' ? (a[i] < 64 ? [NSString stringWithFormat:@"%llu", (unsigned long long)a[i]] : @"*") : w->arg[i] == 'o' ? desc_obj((__bridge id)(void *)a[i]) : val(w->arg[i], a[i]);
            if (w->arg[i] == 'o' && [x hasPrefix:@"buf("]) x = @"buf";
            [k appendFormat:@"%s%@", i ? "," : "", x];
        }
        if (allenc) fprintf(stderr, "P715 SEQ %p %s %s (%s)\n", (__bridge void *)self, role, sn, args.UTF8String);   /* PROBE715_ALLENC=1: every call, in order */
        else emit_once([NSString stringWithFormat:@"%s %s(%@)", role, sn, k], [NSString stringWithFormat:@"CALL # %s %s (%@) first (%@)", role, sn, k, args]);
        return r;
    }
    /* buffers, queues, pipelines: once per selector; everything else once per arguments and answer */
    BOOL coarse = (!strncmp(sn, "new", 3) && !strstr(sn, "Texture")) || strstr(sn, "Pipeline") || strstr(sn, "Library");
    NSString *ans = val(w->ret, r);
    NSString *key = coarse ? [NSString stringWithFormat:@"%s %s", role, sn] : [NSString stringWithFormat:@"%s %@%s(%@) %@", role, who, sn, args, ans];
    emit_once(key, [NSString stringWithFormat:@"CALL # %s %@%s (%@) -> %@", role, who, sn, coarse ? @"..." : args, coarse ? @"..." : ans]);
    return r;
}
static uint64_t wrap_dev(id s, SEL c, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5) { return wrap("DEV", s, c, a0, a1, a2, a3, a4, a5); }
static uint64_t wrap_tex(id s, SEL c, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5) { return wrap("TEX", s, c, a0, a1, a2, a3, a4, a5); }
static uint64_t wrap_enc(id s, SEL c, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5) { return wrap("ENC", s, c, a0, a1, a2, a3, a4, a5); }
static uint64_t wrap_cb(id s, SEL c, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5) { return wrap("CB", s, c, a0, a1, a2, a3, a4, a5); }
static uint64_t wrap_heap(id s, SEL c, uint64_t a0, uint64_t a1, uint64_t a2, uint64_t a3, uint64_t a4, uint64_t a5) { return wrap("HEAP", s, c, a0, a1, a2, a3, a4, a5); }

static void wrap_sel(Class cls, SEL s, const char *role, IMP wrapper)
{
    Method m = class_getInstanceMethod(cls, s);
    if (!m || nW >= 1024) return;
    for (int i = 0; i < nW; i++) if (W[i].sel == s && W[i].cls == cls && !strcmp(W[i].role, role)) return;
    unsigned n = method_getNumberOfArguments(m);
    if (n < 2 || n > 8) return;
    struct wrapped w = { s, cls, method_getImplementation(m), role, 0, { 0 }, (int)n - 2 };
    char t[256];
    method_getReturnType(m, t, sizeof t); w.ret = kind_of(t);
    if (!w.ret) return;
    for (unsigned i = 2; i < n; i++) { method_getArgumentType(m, i, t, sizeof t); if (!(w.arg[i - 2] = kind_of(t))) return; }
    if (!strcmp(role, "TEX") && w.ret == 'v') return;   /* texture setters and encodes: not needed */
    W[nW++] = w;
    class_replaceMethod(cls, s, wrapper, method_getTypeEncoding(m));
}

static void wrap_protocol(Class cls, Protocol *p, const char *role, IMP wrapper)
{
    for (int req = 1; req >= 0; req--) {
        unsigned n = 0;
        struct objc_method_description *d = protocol_copyMethodDescriptionList(p, req, YES, &n);
        for (unsigned i = 0; i < n; i++) {
            const char *sn = sel_getName(d[i].name);
            if (!strcmp(sn, "pixelFormat") || !strcmp(sn, "usage") || !strcmp(sn, "retain") || !strcmp(sn, "release")) continue;
            wrap_sel(cls, d[i].name, role, wrapper);
        }
        free(d);
    }
}

/* Selectors softmtl logged as sent to its own device (10.INIX-692, 10.INIX-710 "softmtl: miss INXDevice ..."): not in the public headers. */
static const char *observed[] = {
    "supportsLayeredRendering", "supportsSeparateDepthStencil", "productName", "maxTextureLayers", "maxComputeThreadgroupMemory",
    "supportsArrayOfTextures", "supportsWritableArrayOfTextures", "supportsReadWriteTextureArgumentsTier2", "supportsSIMDReduction",
    "supportsSIMDShufflesAndBroadcast", "supportsQuadShufflesAndBroadcast", "supportsFloat16BCubicFiltering", "supportsNorm16BCubicFiltering",
    "supportsCommandBufferJump", "supportsBufferWithIOSurface", "targetDeviceArchitecture", "supportsTextureWriteRoundingMode:",
    "supportsComputeCompressedTextureWrite", "supportsTextureSwizzle", "supportsDynamicAttributeStride",
    "isFloat32FilteringSupported", "isMsaa32bSupported", "supportsAtomicFloat", "supportsAtomicWaitNotify", "supportsConditionalLoadStore", "supportsFP8",
    "supportsMXU", "supportsSIMDShuffleAndFill", NULL };

/* ---- MPS encodes (public API), to see which formats the Mac's MPS writes ----------------------------------------------------------- */

static IMP orig_mps_unary, orig_mps_scale;
static void log_mps(id self, id src, id dst)
{
    id<MTLTexture> s = src, d = dst;
    emit_once([NSString stringWithFormat:@"MPS %s %lu %lu %lu", class_getName(object_getClass(self)), (unsigned long)s.pixelFormat, (unsigned long)d.pixelFormat, (unsigned long)d.usage],
              [NSString stringWithFormat:@"MPS # %s src=%lu dst=%lu dstusage=%lu dsttype=%lu %lux%lu", class_getName(object_getClass(self)), (unsigned long)s.pixelFormat,
               (unsigned long)d.pixelFormat, (unsigned long)d.usage, (unsigned long)d.textureType, (unsigned long)d.width, (unsigned long)d.height]);
}
static void mps_unary(id self, SEL c, id cb, id src, id dst) { log_mps(self, src, dst); ((void (*)(id, SEL, id, id, id))orig_mps_unary)(self, c, cb, src, dst); }
static void mps_scale(id self, SEL c, id cb, id src, id dst) { log_mps(self, src, dst); ((void (*)(id, SEL, id, id, id))orig_mps_scale)(self, c, cb, src, dst); }
static void hook_mps(void)
{
    dlopen("/System/Library/Frameworks/MetalPerformanceShaders.framework/MetalPerformanceShaders", RTLD_LAZY);
    SEL s = @selector(encodeToCommandBuffer:sourceTexture:destinationTexture:);
    Class u = objc_getClass("MPSUnaryImageKernel"), sc = objc_getClass("MPSImageScale");
    Method m;
    if (u && (m = class_getInstanceMethod(u, s))) orig_mps_unary = method_setImplementation(m, (IMP)mps_unary);
    if (sc && (m = class_getInstanceMethod(sc, s)) && method_getImplementation(m) != (IMP)mps_unary) {
        orig_mps_scale = method_getImplementation(m); class_replaceMethod(sc, s, (IMP)mps_scale, method_getTypeEncoding(m));
    }
    fprintf(stderr, "P715 hooks mps unary=%d scale=%d\n", orig_mps_unary != NULL, orig_mps_scale != NULL);
}

/* ---- the snapshot ------------------------------------------------------------------------------------------------------------- */

static void snapshot(id<MTLDevice> dev)
{
    Class c = object_getClass(dev);
    fprintf(stderr, "P715 DEV name \"%s\"\n", dev.name.UTF8String);
    long fams[] = { 1001, 1002, 1003, 1004, 1005, 1006, 1007, 1008, 1009, 1010, 2001, 2002, 3001, 3002, 3003, 4001, 4002, 5001, 5002, 0 };
    fprintf(stderr, "P715 DEV families");
    for (int i = 0; fams[i]; i++) if ([dev supportsFamily:(MTLGPUFamily)fams[i]]) fprintf(stderr, " %ld", fams[i]);
    fputc('\n', stderr);
    /* every public no-argument getter of MTLDevice with an integer or BOOL answer, then the observed ones */
    for (int req = 1; req >= 0; req--) {
        unsigned n = 0;
        struct objc_method_description *d = protocol_copyMethodDescriptionList(@protocol(MTLDevice), req, YES, &n);
        NSMutableArray *names = [NSMutableArray array];
        for (unsigned i = 0; i < n; i++) [names addObject:@(sel_getName(d[i].name))];
        [names sortUsingSelector:@selector(compare:)];
        for (NSString *nm in names) {
            SEL s = sel_registerName(nm.UTF8String);
            Method m = class_getInstanceMethod(c, s);
            if (!m || method_getNumberOfArguments(m) != 2) continue;
            char t[64]; method_getReturnType(m, t, sizeof t); char k = kind_of(t);
            if (k != 'b' && k != 'i') continue;
            if (!strncmp(nm.UTF8String, "new", 3) || !strcmp(nm.UTF8String, "currentAllocatedSize")) continue;
            @try {   /* an inherited stub can throw (AppleParavirtDevice: supportsPlacementSparse, 42172720616) */
                uint64_t r = ((uint64_t (*)(id, SEL))method_getImplementation(m))(dev, s);
                fprintf(stderr, "P715 DEV %s %s\n", nm.UTF8String, val(k, r).UTF8String);
            } @catch (NSException *e) { fprintf(stderr, "P715 DEV %s throws %s\n", nm.UTF8String, e.name.UTF8String); }
        }
        free(d);
    }
    for (int i = 0; observed[i]; i++) {
        SEL s = sel_registerName(observed[i]);
        Method m = class_getInstanceMethod(c, s);
        if (!m) { fprintf(stderr, "P715 DEV %s absent\n", observed[i]); continue; }
        char t[64]; method_getReturnType(m, t, sizeof t); char k = kind_of(t);
        unsigned na = method_getNumberOfArguments(m);
        if (na == 2 && (k == 'b' || k == 'i')) {
            @try { fprintf(stderr, "P715 DEV %s %s\n", observed[i], val(k, ((uint64_t (*)(id, SEL))method_getImplementation(m))(dev, s)).UTF8String); }
            @catch (NSException *e) { fprintf(stderr, "P715 DEV %s throws %s\n", observed[i], e.name.UTF8String); }
        }
        else if (na == 2 && k == 'o') {
            id o = ((id (*)(id, SEL))method_getImplementation(m))(dev, s);
            NSString *ds = [[o description] stringByReplacingOccurrencesOfString:@"\n" withString:@" "];
            fprintf(stderr, "P715 DEV %s %s %s\n", observed[i], desc_obj(o).UTF8String, ds.length > 300 ? [ds substringToIndex:300].UTF8String : ds.UTF8String);
        }
        else if (na == 3 && k == 'b') {
            fprintf(stderr, "P715 DEV %s", observed[i]);
            for (uint64_t a = 0; a < 4; a++) fprintf(stderr, " %llu:%u", (unsigned long long)a, (unsigned)(((uint64_t (*)(id, SEL, uint64_t))method_getImplementation(m))(dev, s, a) & 0xff));
            fputc('\n', stderr);
        } else fprintf(stderr, "P715 DEV %s present (args %u, return %s)\n", observed[i], na - 2, t);
    }
    BOOL (*sup)(id) = (BOOL (*)(id))dlsym(dlopen("/System/Library/Frameworks/MetalPerformanceShaders.framework/MetalPerformanceShaders", RTLD_LAZY), "MPSSupportsMTLDevice");
    fprintf(stderr, "P715 DEV MPSSupportsMTLDevice %s\n", sup ? (sup(dev) ? "1" : "0") : "absent");
    if (dev.architecture) fprintf(stderr, "P715 DEV architecture.name \"%s\"\n", dev.architecture.name.UTF8String);
    fprintf(stderr, "P715 DEV readWriteTextureSupport %lu argumentBuffersSupport %lu\n", (unsigned long)dev.readWriteTextureSupport, (unsigned long)dev.argumentBuffersSupport);
    for (NSUInteger s = 1; s <= 8; s *= 2) fprintf(stderr, "P715 DEV supportsTextureSampleCount:%lu %d\n", (unsigned long)s, [dev supportsTextureSampleCount:s]);
    MTLPixelFormat pf[] = { 10, 25, 55, 70, 71, 80, 81, 105, 115, 125, 0 };   /* colour formats only: a depth or stencil format is a Metal assertion (42182926627) */
    for (int i = 0; pf[i]; i++)
        fprintf(stderr, "P715 DEV minimumLinearTextureAlignmentForPixelFormat:%lu %lu\n", (unsigned long)pf[i], (unsigned long)[dev minimumLinearTextureAlignmentForPixelFormat:pf[i]]);
}

static void formats(id<MTLDevice> dev, const char *list)
{
    for (const char *q = list; *q; ) {
        long f = strtol(q, (char **)&q, 10);
        while (*q && (*q < '0' || *q > '9')) q++;
        MTLTextureDescriptor *d = [MTLTextureDescriptor new];
        d.textureType = MTLTextureType2D; d.pixelFormat = (MTLPixelFormat)f; d.width = d.height = 8; d.usage = MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite;
        d.storageMode = MTLStorageModePrivate;
        id<MTLTexture> t = [dev newTextureWithDescriptor:d];
        fprintf(stderr, "P715 FMT %ld ok=%d fmt=%lu usage=%lu\n", f, t != nil, (unsigned long)t.pixelFormat, (unsigned long)t.usage);
    }
}

__attribute__((constructor)) static void probe715(void)
{
    seen = [NSMutableSet set];
    quiet = getenv("PROBE715_QUIET") && *getenv("PROBE715_QUIET") == '1';
    allenc = getenv("PROBE715_ALLENC") && *getenv("PROBE715_ALLENC") == '1';
    const char *tf = getenv("PROBE715_TEXFMTS");
    for (const char *q = tf ? tf : ""; *q && ntexfmts < 64; ) { texfmts[ntexfmts++] = strtol(q, (char **)&q, 10); while (*q && (*q < '0' || *q > '9')) q++; }
    id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
    if (!dev) { fprintf(stderr, "P715 no device\n"); return; }
    snapshot(dev);
    const char *fl = getenv("PROBE715_FORMATS");
    if (fl) { formats(dev, fl); fflush(stderr); _exit(0); }
    Class dc = object_getClass(dev);
    wrap_protocol(dc, @protocol(MTLDevice), "DEV", (IMP)wrap_dev);
    for (int i = 0; observed[i]; i++) wrap_sel(dc, sel_registerName(observed[i]), "DEV", (IMP)wrap_dev);
    /* the texture and heap classes this device hands out */
    MTLTextureDescriptor *td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm width:8 height:8 mipmapped:NO];
    td.usage = MTLTextureUsageShaderRead | MTLTextureUsageShaderWrite; td.storageMode = MTLStorageModePrivate;
    id<MTLTexture> t = [dev newTextureWithDescriptor:td];
    if (t) {
        Class tc = object_getClass(t);
        Method m = class_getInstanceMethod(tc, @selector(pixelFormat)); orig_pixfmt = m ? method_getImplementation(m) : NULL;
        m = class_getInstanceMethod(tc, @selector(usage)); orig_usage = m ? method_getImplementation(m) : NULL;
        wrap_protocol(tc, @protocol(MTLTexture), "TEX", (IMP)wrap_tex);
        wrap_protocol(tc, @protocol(MTLResource), "TEX", (IMP)wrap_tex);
        td.storageMode = MTLStorageModeShared;
        id<MTLTexture> t2 = [dev newTextureWithDescriptor:td];
        if (t2 && object_getClass(t2) != tc) { wrap_protocol(object_getClass(t2), @protocol(MTLTexture), "TEX", (IMP)wrap_tex); }
    }
    MTLHeapDescriptor *hd = [MTLHeapDescriptor new]; hd.size = 1 << 20; hd.storageMode = MTLStorageModePrivate;
    id<MTLHeap> h = [dev newHeapWithDescriptor:hd];
    if (h) wrap_protocol(object_getClass(h), @protocol(MTLHeap), "HEAP", (IMP)wrap_heap);
    /* 10.INIX-715: the command buffer and encoder classes, to see how the program binds its resources */
    counts = [NSMutableDictionary dictionary];
    id<MTLCommandQueue> q = [dev newCommandQueue];
    id<MTLCommandBuffer> cb = [q commandBuffer];
    if (cb && t) {
        wrap_protocol(object_getClass(cb), @protocol(MTLCommandBuffer), "CB", (IMP)wrap_cb);
        MTLTextureDescriptor *rd = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatBGRA8Unorm width:8 height:8 mipmapped:NO];
        rd.usage = MTLTextureUsageRenderTarget; rd.storageMode = MTLStorageModePrivate;
        MTLRenderPassDescriptor *rp = [MTLRenderPassDescriptor renderPassDescriptor];
        rp.colorAttachments[0].texture = [dev newTextureWithDescriptor:rd]; rp.colorAttachments[0].loadAction = MTLLoadActionClear;
        id<MTLRenderCommandEncoder> re = [cb renderCommandEncoderWithDescriptor:rp];
        if (re) { wrap_protocol(object_getClass(re), @protocol(MTLRenderCommandEncoder), "ENC", (IMP)wrap_enc); [re endEncoding]; }
        id<MTLComputeCommandEncoder> ce = [cb computeCommandEncoder];
        if (ce) { wrap_protocol(object_getClass(ce), @protocol(MTLComputeCommandEncoder), "ENC", (IMP)wrap_enc); [ce endEncoding]; }
        atexit(print_counts);
    }
    {   /* a function of this device, to reach its class's reflectionWithOptions: (none under softmtl: it has no compiler) */
        NSError *e = nil;
        id<MTLLibrary> lib = [dev newLibraryWithSource:@"kernel void k715(device float *a [[buffer(0)]]) { a[0] = 1; }" options:nil error:&e];
        id<MTLFunction> fn = [lib newFunctionWithName:@"k715"];
        Method m = fn ? class_getInstanceMethod(object_getClass(fn), sel_registerName("reflectionWithOptions:")) : NULL;
        if (m) orig_fnrefl = method_setImplementation(m, (IMP)fn_refl);
        fprintf(stderr, "P715 hooks function reflection=%d\n", orig_fnrefl != NULL);
    }
    hook_mps();
    fprintf(stderr, "P715 hooks %d methods (device %s)\n", nW, t ? "and textures" : "only");
}
