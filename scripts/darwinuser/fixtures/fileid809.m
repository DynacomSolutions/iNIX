/* 14.INIX-809 (R3 57m2, UIScreen size): the file-ID look-up that makes lsd skip an app's executable. In 57m2, lsd's
 * -[FSNode initWithURL:flags:1 error:] on ScreenProbe's executable failed in -[FSNode checkResourceIsReachableAndReturnError:] ->
 * -[FSNode getFileIdentifier:error:] -> getResourceValue key _NSURLFileIDKey -> -10813, so LaunchServices never added
 * LSExecutableSDKVersion and the other executable keys. This tool, built for arm64-apple-ios-simulator, checks the same look-ups on
 * one file (argv[1], default its own executable) and prints:
 *   1. the raw getattrlist that CoreServicesInternal makes (common 0xd61f9e0d, dir 0x5, file 0x1, options 0x25): return, the returned
 *      attribute masks and the file ID it packed;
 *   2. NSURL getResourceValue for _NSURLFileIDKey, NSURLFileResourceIdentifierKey, NSURLVolumeIdentifierKey, NSURLIsRegularFileKey;
 *   3. [[FSNode alloc] initWithURL:flags:1 error:] and, if it works, -[FSNode getFileIdentifier:error:].
 * It ends with "fileid809: ok" when the FSNode is created and _NSURLFileIDKey has a value, else "fileid809: FAIL <reasons>"; exit 0 / 1. */
#import <Foundation/Foundation.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <string.h>
#include <sys/attr.h>
#include <unistd.h>
@interface NSObject (FileID809)
- (id)initWithURL:(NSURL *)url flags:(unsigned)flags error:(NSError **)error;
- (BOOL)getFileIdentifier:(unsigned long long *)fid error:(NSError **)error;
@end
int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    @autoreleasepool {
        char self_path[1024]; uint32_t sz = sizeof self_path;
        if (_NSGetExecutablePath(self_path, &sz)) strcpy(self_path, argv[0]);
        const char *p = argc > 1 ? argv[1] : self_path;
        printf("fileid809: file %s\n", p);
        NSMutableArray *bad = [NSMutableArray array];
        /* 1 */
        struct attrlist al = { ATTR_BIT_MAP_COUNT, 0, 0xd61f9e0d, 0, 0x5, 0x1, 0 };
        unsigned char buf[0x3ae]; memset(buf, 0xee, sizeof buf);
        int r = getattrlist(p, &al, buf, sizeof buf, 0x25);
        printf("fileid809: getattrlist -> %d (errno %d) length %u\n", r, r ? errno : 0, *(uint32_t *)buf);
        if (!r) {
            uint32_t *ra = (uint32_t *)(buf + 4);
            printf("fileid809: returned common 0x%x vol 0x%x dir 0x%x file 0x%x fork 0x%x\n", ra[0], ra[1], ra[2], ra[3], ra[4]);
            printf("fileid809: first 0x80 bytes:");
            for (int i = 0; i < 0x80; i++) printf("%s%02x", i % 16 ? "" : " | ", buf[i]);
            printf("\n");
        }
        /* 1b: the two volume look-ups CFURL makes on "/" around it (57m2 trace) */
        struct { const char *what; struct attrlist al; unsigned long opts; } vq[] = {
            { "vol INFO|ATTRIBUTES opts 0x20", { ATTR_BIT_MAP_COUNT, 0, 0, 0xc0000000, 0, 0, 0 }, 0x20 },
            { "common 0x80000200 vol 0xc0062000 opts 0x9", { ATTR_BIT_MAP_COUNT, 0, 0x80000200, 0xc0062000, 0, 0, 0 }, 0x9 },
        };
        for (unsigned q = 0; q < 2; q++) {
            unsigned char vb[0x388]; memset(vb, 0xee, sizeof vb);
            int vr = getattrlist("/", &vq[q].al, vb, sizeof vb, vq[q].opts);
            unsigned len = *(uint32_t *)vb; if (len > 0xc0) len = 0xc0;
            printf("fileid809: / %s -> %d (errno %d) length %u:", vq[q].what, vr, vr ? errno : 0, *(uint32_t *)vb);
            for (unsigned i = 0; !vr && i < len; i++) printf("%s%02x", i % 16 ? "" : " | ", vb[i]);
            printf("\n");
        }
        /* 2 */
        NSURL *u = [NSURL fileURLWithPath:@(p)];
        for (NSString *k in @[ @"_NSURLFileIDKey", NSURLFileResourceIdentifierKey, NSURLVolumeIdentifierKey, NSURLIsRegularFileKey ]) {
            id v = nil; NSError *e = nil;
            BOOL ok = [u getResourceValue:&v forKey:k error:&e];
            printf("fileid809: NSURL %s -> %d value %s error %s\n", k.UTF8String, ok, v ? [[v description] UTF8String] : "nil", e ? e.description.UTF8String : "(none)");
            if ([k isEqual:@"_NSURLFileIDKey"] && !v) [bad addObject:@"_NSURLFileIDKey"];
        }
        /* 3 */
        dlopen("/System/Library/Frameworks/CoreServices.framework/CoreServices", RTLD_LAZY);
        dlopen("/System/Library/Frameworks/MobileCoreServices.framework/MobileCoreServices", RTLD_LAZY);
        Class fs = objc_getClass("FSNode");
        if (!fs) { printf("fileid809: no FSNode class\n"); [bad addObject:@"FSNode-class"]; }
        else {
            NSError *e = nil;
            id n = [(id)[fs alloc] initWithURL:u flags:1 error:&e];
            printf("fileid809: FSNode initWithURL flags 1 -> %s error %s\n", n ? [[n description] UTF8String] : "nil", e ? e.description.UTF8String : "(none)");
            if (!n) [bad addObject:@"FSNode-init"];
            else {
                unsigned long long fid = 0; NSError *e2 = nil;
                BOOL ok = [n getFileIdentifier:&fid error:&e2];
                printf("fileid809: FSNode getFileIdentifier -> %d id %llu error %s\n", ok, fid, e2 ? e2.description.UTF8String : "(none)");
            }
        }
        if (bad.count) printf("fileid809: FAIL %s\n", [[bad componentsJoinedByString:@" "] UTF8String]);
        else printf("fileid809: ok\n");
        fflush(stdout);
        return bad.count ? 1 : 0;
    }
}
