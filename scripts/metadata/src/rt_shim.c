// Stand-in for compiler-rt's os_version_check.c: the Linux LLVM 23.1.3 archive ships no Darwin libclang_rt, so
// swiftc objects that use #available fail to link with "undefined symbol: __isPlatformVersionAtLeast". Same body as compiler-rt.
#include <stdint.h>
typedef struct { uint32_t platform; uint32_t version; } build_version_t;
extern int _availability_version_check(uint32_t count, build_version_t versions[]);
__attribute__((visibility("hidden")))
int32_t __isPlatformVersionAtLeast(uint32_t platform, uint32_t major, uint32_t minor, uint32_t subminor) {
    build_version_t v[] = {{platform, (major << 16) | (minor << 8) | subminor}};
    return _availability_version_check(1, v);
}
