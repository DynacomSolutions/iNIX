/* 10.INIX-663: what an iOS simulator process sees of IOKit and IOSurface, through public API only (IOKitLib.h, IOSurfaceRef.h).
 * The same binary runs under `simctl spawn` on the Mac (the oracle) and under scripts/darwinuser/simctl.py spawn on Linux; the
 * output lines are compared after masking (scripts/darwinuser/coresim_eq.py). Host-specific values (registry root name, surface
 * IDs, addresses) are printed only as properties (non-zero, distinct, equal), never as values.
 *   iosurf            the probe
 *   iosurf lookup ID  look an IOSurface up by global ID in a second process and print its first word (cross-process check) */
#include <IOKit/IOKitLib.h>
#include <IOSurface/IOSurfaceRef.h>
#include <CoreFoundation/CoreFoundation.h>
#include <mach/mach.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <spawn.h>
#include <sys/wait.h>

extern char **environ;

static CFNumberRef num(long v) { return CFNumberCreate(NULL, kCFNumberLongType, &v); }

static IOSurfaceRef make(int w, int h, int bpe, unsigned fmt)
{
    CFMutableDictionaryRef d = CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    CFDictionarySetValue(d, kIOSurfaceWidth, num(w));
    CFDictionarySetValue(d, kIOSurfaceHeight, num(h));
    CFDictionarySetValue(d, kIOSurfaceBytesPerElement, num(bpe));
    CFDictionarySetValue(d, kIOSurfacePixelFormat, num(fmt));
    IOSurfaceRef s = IOSurfaceCreate(d);
    CFRelease(d);
    return s;
}

static void show(const char *tag, IOSurfaceRef s)
{
    if (!s) { printf("%s: create NULL\n", tag); return; }
    printf("%s: width %zu height %zu bpe %zu bpr %zu alloc %zu planes %zu fmt 0x%08x id-nonzero %d\n", tag,
           IOSurfaceGetWidth(s), IOSurfaceGetHeight(s), IOSurfaceGetBytesPerElement(s), IOSurfaceGetBytesPerRow(s),
           IOSurfaceGetAllocSize(s), IOSurfaceGetPlaneCount(s), (unsigned)IOSurfaceGetPixelFormat(s), IOSurfaceGetID(s) != 0);
}

static int lookup(unsigned id)
{
    IOSurfaceRef s = IOSurfaceLookup(id);
    if (!s) { printf("lookup: NULL\n"); return 1; }
    uint32_t seed;
    kern_return_t kr = IOSurfaceLock(s, kIOSurfaceLockReadOnly, &seed);
    printf("lookup: lock %d width %zu first-word 0x%08x\n", kr, IOSurfaceGetWidth(s), *(uint32_t *)IOSurfaceGetBaseAddress(s));
    IOSurfaceUnlock(s, kIOSurfaceLockReadOnly, &seed);
    CFRelease(s);
    return 0;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc == 3 && !strcmp(argv[1], "lookup")) return lookup((unsigned)strtoul(argv[2], NULL, 0));

    mach_port_t mp = MACH_PORT_NULL;
    kern_return_t kr = IOMainPort(MACH_PORT_NULL, &mp);
    printf("IOMainPort: kr 0x%x port-nonzero %d\n", kr, mp != MACH_PORT_NULL);

    io_registry_entry_t root = IORegistryGetRootEntry(kIOMainPortDefault);
    printf("root entry: nonzero %d\n", root != 0);
    if (root) {
        io_name_t n = "";
        kr = IORegistryEntryGetName(root, n);
        printf("root name: kr 0x%x nonempty %d\n", kr, n[0] != 0);
        IOObjectRelease(root);
    }

    const char *names[] = { "IOSurfaceRoot", "IOCoreSurfaceRoot", "IOMobileFramebuffer", "AppleM2ScalerCSCDriver", "IOPMrootDomain" };
    for (unsigned i = 0; i < sizeof names / sizeof *names; i++) {
        io_service_t sv = IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching(names[i]));
        io_name_t cls = "";
        if (sv) IOObjectGetClass(sv, cls);
        printf("service %s: found %d class %s\n", names[i], sv != 0, sv ? cls : "-");
        if (sv) IOObjectRelease(sv);
    }

    printf("bpr alignment %zu bpr max %zu width max %zu\n", IOSurfaceGetPropertyAlignment(kIOSurfaceBytesPerRow),
           IOSurfaceGetPropertyMaximum(kIOSurfaceBytesPerRow), IOSurfaceGetPropertyMaximum(kIOSurfaceWidth));

    IOSurfaceRef a = make(64, 32, 4, 'BGRA'), b = make(100, 7, 4, 'BGRA'), c = make(33, 5, 1, 'L008');
    show("surface 64x32 BGRA", a);
    show("surface 100x7 BGRA", b);
    show("surface 33x5 L008", c);
    if (!a) return 1;
    printf("ids distinct %d\n", IOSurfaceGetID(a) != IOSurfaceGetID(b) && IOSurfaceGetID(b) != IOSurfaceGetID(c));

    uint32_t seed0 = IOSurfaceGetSeed(a), seed = 0;
    kr = IOSurfaceLock(a, 0, &seed);
    printf("lock: kr 0x%x base-nonzero %d\n", kr, IOSurfaceGetBaseAddress(a) != NULL);
    uint32_t *px = IOSurfaceGetBaseAddress(a);
    for (size_t i = 0; i < IOSurfaceGetAllocSize(a) / 4; i++) px[i] = 0xC0DE0000u + (uint32_t)i;
    kr = IOSurfaceUnlock(a, 0, &seed);
    printf("unlock: kr 0x%x seed-changed %d\n", kr, IOSurfaceGetSeed(a) != seed0);

    IOSurfaceSetValue(a, CFSTR("inix.key"), CFSTR("inix-663"));
    CFTypeRef v = IOSurfaceCopyValue(a, CFSTR("inix.key"));
    printf("value roundtrip %d\n", v && CFGetTypeID(v) == CFStringGetTypeID() && CFEqual(v, CFSTR("inix-663")));
    if (v) CFRelease(v);

    printf("in use %d\n", IOSurfaceIsInUse(a));
    IOSurfaceIncrementUseCount(a);
    printf("in use after increment %d use count %d\n", IOSurfaceIsInUse(a), IOSurfaceGetUseCount(a));
    IOSurfaceDecrementUseCount(a);

    IOSurfaceRef same = IOSurfaceLookup(IOSurfaceGetID(a));
    printf("lookup same process: found %d same-base %d\n", same != NULL, same && IOSurfaceGetBaseAddress(same) == IOSurfaceGetBaseAddress(a));
    if (same) CFRelease(same);

    char ids[32]; snprintf(ids, sizeof ids, "%u", IOSurfaceGetID(a));
    char *cargv[] = { argv[0], "lookup", ids, NULL };
    pid_t pid; int st = 0;
    int e = posix_spawn(&pid, argv[0], NULL, NULL, cargv, environ);
    if (!e) waitpid(pid, &st, 0);
    printf("child lookup: spawn %d exit %d\n", e, WIFEXITED(st) ? WEXITSTATUS(st) : -1);

    CFRelease(a); if (b) CFRelease(b); if (c) CFRelease(c);
    printf("iosurf: done\n");
    return 0;
}
