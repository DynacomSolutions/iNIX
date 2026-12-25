// Load the texture renditions of a visionOS app icon Assets.car through CoreUI and print what CoreUI makes of them (7.INIX-237). macOS only.
//   clang -fobjc-arc -framework Foundation -o coreui_texture scripts/assets/coreui_texture.m && ./coreui_texture CAR IDENTIFIER...
// For every layer identifier (the CoreUI name identifiers of AppIcon/Back/Content and so on) and dimension1 1 and 2 it builds the rendition key of the layout 1008 texture
// (element 41, part 181, scale 2, idiom 8) and asks CUIStructuredThemeStore for the rendition. Of the object it gets, every zero-argument method whose name looks like
// texture data, mip level, pixel format or size is called (guarded) and printed; NSData results as "NSData length sha256" and arrays one level deep. Private CoreUI API, so
// nothing about the method names is assumed: lines "M" list what exists, "V" what the calls returned, "E" every failure.
#import <Foundation/Foundation.h>
#import <CommonCrypto/CommonDigest.h>
#import <dlfcn.h>
#import <objc/message.h>
#import <objc/runtime.h>

@interface NSObject (CoreUIPrivate)
- (instancetype)initWithURL:(NSURL *)url error:(NSError **)error;
- (id)_themeStore;
- (id)renditionWithKey:(const void *)key;
@end

static NSString *Sha(NSData *d) {
    unsigned char h[CC_SHA256_DIGEST_LENGTH]; CC_SHA256(d.bytes, (CC_LONG)d.length, h);
    NSMutableString *s = [NSMutableString string]; for (int i = 0; i < CC_SHA256_DIGEST_LENGTH; i++) [s appendFormat:@"%02x", h[i]]; return s;
}

static NSString *Brief(id v) {
    if (!v) return @"nil";
    if ([v isKindOfClass:[NSData class]]) return [NSString stringWithFormat:@"NSData %lu %@", (unsigned long)[v length], Sha(v)];
    NSString *d = [v description]; if (d.length > 200) d = [d substringToIndex:200];
    return [NSString stringWithFormat:@"%@ %@", NSStringFromClass([v class]), [d stringByReplacingOccurrencesOfString:@"\n" withString:@" "]];
}

static BOOL Wanted(NSString *name) {
    NSString *l = name.lowercaseString;
    for (NSString *p in @[@"init", @"dealloc", @"release", @"retain", @"copy", @"finalize", @"set", @"autorelease", @"hash", @"description", @"debug", @"superclass", @"class", @"zone"]) if ([l hasPrefix:p] || [l hasPrefix:[@"_" stringByAppendingString:p]]) return NO;
    for (NSString *p in @[@"textur", @"mip", @"pixel", @"data", @"format", @"width", @"height", @"rowbytes", @"bytes", @"level", @"dimension", @"type", @"size", @"compress", @"encoding"]) if ([l containsString:p]) return YES;
    return NO;
}

static void CallAll(id obj, NSString *tag, int depth) {
    if (!obj) return;
    for (Class c = object_getClass(obj); c && c != [NSObject class]; c = class_getSuperclass(c)) {
        unsigned n = 0; Method *ms = class_copyMethodList(c, &n); NSMutableArray *names = [NSMutableArray array];
        for (unsigned i = 0; i < n; i++) [names addObject:NSStringFromSelector(method_getName(ms[i]))];
        printf("M %s %s: %s\n", tag.UTF8String, class_getName(c), [names componentsJoinedByString:@" "].UTF8String);
        for (unsigned i = 0; i < n; i++) {
            SEL sel = method_getName(ms[i]); NSString *name = NSStringFromSelector(sel);
            if (method_getNumberOfArguments(ms[i]) != 2 || [name containsString:@":"] || !Wanted(name)) continue;
            char *rt = method_copyReturnType(ms[i]); char t = rt[0]; free(rt);
            @try {
                if (t == '@') {
                    id r = ((id (*)(id, SEL))objc_msgSend)(obj, sel);
                    printf("V %s %s = %s\n", tag.UTF8String, name.UTF8String, Brief(r).UTF8String);
                    if (depth < 2 && [r isKindOfClass:[NSArray class]]) {
                        NSUInteger k = 0; for (id e in (NSArray *)r) { if (k++ >= 3) break; printf("V %s %s[%lu] = %s\n", tag.UTF8String, name.UTF8String, (unsigned long)k - 1, Brief(e).UTF8String); CallAll(e, [NSString stringWithFormat:@"%@.%@[%lu]", tag, name, (unsigned long)k - 1], depth + 1); }
                    } else if (depth < 2 && r && ![r isKindOfClass:[NSData class]] && ![r isKindOfClass:[NSString class]] && ![r isKindOfClass:[NSNumber class]] && [NSStringFromClass([r class]) hasPrefix:@"CUI"]) CallAll(r, [NSString stringWithFormat:@"%@.%@", tag, name], depth + 1);
                } else if (t && strchr("cCsSiIlLqQB", t)) {
                    long long r = ((long long (*)(id, SEL))objc_msgSend)(obj, sel); printf("V %s %s = %lld\n", tag.UTF8String, name.UTF8String, r);
                } else if (t == 'd') {
                    double r = ((double (*)(id, SEL))objc_msgSend)(obj, sel); printf("V %s %s = %g\n", tag.UTF8String, name.UTF8String, r);
                }
            } @catch (NSException *e) { printf("E %s %s %s\n", tag.UTF8String, name.UTF8String, e.reason.UTF8String); }
        }
        free(ms);
    }
}

int main(int argc, char **argv) {
    @autoreleasepool {
        void *h = dlopen("/System/Library/PrivateFrameworks/CoreUI.framework/CoreUI", RTLD_NOW); printf("CoreUI dlopen %s\n", h ? "ok" : dlerror());
        Class cls = NSClassFromString(@"CUICatalog"); if (!cls) { printf("E CUICatalog missing\n"); return 1; }
        if (argc < 3) { printf("usage: coreui_texture CAR IDENTIFIER...\n"); return 1; }
        NSError *err = nil; id cat = [[cls alloc] initWithURL:[NSURL fileURLWithPath:[NSString stringWithUTF8String:argv[1]]] error:&err];
        if (!cat) { printf("E catalog %s\n", err.localizedDescription.UTF8String); return 1; }
        id store = [cat _themeStore]; printf("store %s\n", NSStringFromClass([store class]).UTF8String);
        for (int a = 2; a < argc; a++) {
            unsigned short ident = (unsigned short)atoi(argv[a]);
            for (unsigned short dim = 1; dim <= 2; dim++) {
                // rendition key tokens (attribute, value) in attribute order: element 41, part 181, dimension1, scale 2, idiom 8, identifier; zero token ends the list
                unsigned short tok[14] = {1, 41, 2, 181, 8, dim, 12, 2, 15, 8, 17, ident, 0, 0};
                NSString *tag = [NSString stringWithFormat:@"%u/%u", ident, dim];
                @try {
                    id r = [store renditionWithKey:tok];
                    printf("R %s %s\n", tag.UTF8String, r ? NSStringFromClass([r class]).UTF8String : "nil");
                    CallAll(r, tag, 0);
                } @catch (NSException *e) { printf("E %s renditionWithKey %s\n", tag.UTF8String, e.reason.UTF8String); }
            }
        }
        printf("DONE\n");
    }
    return 0;
}
