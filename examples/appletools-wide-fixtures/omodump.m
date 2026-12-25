// 4.INIX-402: dumps what is needed to disassemble CoreData and Foundation without a debugger (lldb may be refused on the runner):
// the code and string sections of the two images, gzip + base64 between markers, and the Objective-C methods with their offsets.
// Usage: omodump CoreData Foundation   (clang -fobjc-arc -framework Foundation -framework CoreData -lz)
#import <Foundation/Foundation.h>
#import <CoreData/CoreData.h>
#import <mach-o/dyld.h>
#import <mach-o/getsect.h>
#import <objc/runtime.h>
#import <zlib.h>
#include <string.h>
#include <dlfcn.h>
#include <stdint.h>

static void dump(const char *tag, const void *base, const struct mach_header_64 *hdr, const char *seg, const char *sect) {
    unsigned long size = 0;
    uint8_t *p = getsectiondata(hdr, seg, sect, &size);
    if (!p) { printf("SECTION %s %s,%s missing\n", tag, seg, sect); return; }
    uLongf cl = compressBound(size); uint8_t *c = malloc(cl);
    compress2(c, &cl, p, size, 9);
    NSData *d = [NSData dataWithBytesNoCopy:c length:cl freeWhenDone:YES];
    printf("=====BEGIN %s %s,%s off=0x%lx size=0x%lx\n%s\n=====END\n", tag, seg, sect, (unsigned long)((uintptr_t)p - (uintptr_t)base), size,
           [[d base64EncodedStringWithOptions:NSDataBase64Encoding76CharacterLineLength] UTF8String]);
}


static void stubnames(const char *tag, const struct mach_header_64 *hdr) {
    uintptr_t base = (uintptr_t)hdr & ((1ULL << 40) - 1); unsigned long size = 0;
    uint32_t *p = (uint32_t *)getsectiondata(hdr, "__TEXT", "__objc_stubs", &size);
    for (unsigned long i = 0; p && i + 32 <= size; i += 32) {  // adrp x1, page ; ldr x1, [x1, #off] -> selector reference
        uint32_t a = p[i / 4], b = p[i / 4 + 1]; uintptr_t pc = (uintptr_t)p + i;
        int64_t imm = (int64_t)((((a >> 5) & 0x7ffff) << 2) | ((a >> 29) & 3)); if (imm & (1 << 20)) imm -= 1 << 21;
        uintptr_t slot = (pc & ~0xfffUL) + (imm << 12) + (((b >> 10) & 0xfff) << 3);
        printf("OS %s 0x%lx %s\n", tag, (unsigned long)((pc & ((1ULL << 40) - 1)) - base), sel_getName(*(SEL *)slot));
    }
    const char *names[] = {"__auth_stubs", "__stubs"};
    for (int k = 0; k < 2; k++) {
        p = (uint32_t *)getsectiondata(hdr, "__TEXT", names[k], &size);
        for (unsigned long i = 0; p && i + 16 <= size; i += 16) {  // adrp x17, page ; add x17, x17, #off ; ldr x16, [x17] ...
            uint32_t a = p[i / 4], b = p[i / 4 + 1]; uintptr_t pc = (uintptr_t)p + i;
            int64_t imm = (int64_t)((((a >> 5) & 0x7ffff) << 2) | ((a >> 29) & 3)); if (imm & (1 << 20)) imm -= 1 << 21;
            uintptr_t slot = (pc & ~0xfffUL) + (imm << 12) + (((b >> 10) & 0xfff) << ((b & 0xff800000) == 0xf9400000 ? 3 : 0));
            void *fp = (void *)(*(uintptr_t *)slot & ((1ULL << 40) - 1)); Dl_info di;
            printf("AS %s 0x%lx %s\n", tag, (unsigned long)((pc & ((1ULL << 40) - 1)) - base), dladdr(fp, &di) && di.dli_sname ? di.dli_sname : "?");
        }
    }
}

int main(int argc, char **argv) {
    int only = argc > 1 && !strcmp(argv[1], "-n"); if (only) { argc--; argv++; }
    for (int a = 1; a < argc; a++) {
        const char *want = argv[a]; char suffix[256]; snprintf(suffix, sizeof suffix, "/%s.framework/Versions/A/%s", want, want);
        const struct mach_header_64 *hdr = NULL; const char *path = NULL;
        for (uint32_t i = 0; i < _dyld_image_count(); i++) {
            const char *n = _dyld_get_image_name(i);
            if (strlen(n) >= strlen(suffix) && !strcmp(n + strlen(n) - strlen(suffix), suffix)) { hdr = (const struct mach_header_64 *)_dyld_get_image_header(i); path = n; break; }
        }
        if (!hdr) { printf("IMAGE %s not found\n", want); continue; }
        printf("IMAGE %s %s base=%p\n", want, path, hdr);
        unsigned int nc = 0; const char **names = only ? NULL : objc_copyClassNamesForImage(path, &nc);
        for (unsigned int i = 0; i < nc; i++) {
            Class c = objc_getClass(names[i]);
            for (int meta = 0; meta < 2; meta++) {
                Class k = meta ? object_getClass(c) : c; unsigned int nm = 0; Method *ms = class_copyMethodList(k, &nm);
                for (unsigned int j = 0; j < nm; j++) {
                    uintptr_t imp = (uintptr_t)method_getImplementation(ms[j]) & ((1ULL << 40) - 1);
                    printf("M %s %c%s %s 0x%lx\n", want, meta ? '+' : '-', names[i], sel_getName(method_getName(ms[j])), (unsigned long)(imp - ((uintptr_t)hdr & ((1ULL << 40) - 1))));
                }
                free(ms);
            }
        }
        const char *secs[][2] = {{"__TEXT", "__text"}, {"__TEXT", "__cstring"}, {"__TEXT", "__objc_methname"}, {"__TEXT", "__objc_classname"}, {"__TEXT", "__objc_stubs"},
                                 {"__DATA_CONST", "__objc_selrefs"}, {"__DATA", "__objc_selrefs"}, {"__DATA", "__cfstring"}, {"__DATA_CONST", "__cfstring"}, {"__DATA_CONST", "__const"}, {"__DATA", "__const"}, {"__TEXT", "__stubs"}};
        stubnames(want, hdr);
        if (only) continue;
        for (int s = 0; s < 12; s++) dump(want, hdr, hdr, secs[s][0], secs[s][1]);
    }
    return 0;
}
