#include <stdint.h>

/* The Linux toolchain ships no Darwin compiler-rt, which normally supplies this symbol for Objective-C @available checks.
   A weak stand-in lets the canary link; the binary is never executed, and a real compiler-rt would override it. */
__attribute__((weak)) int32_t __isPlatformVersionAtLeast(uint32_t platform, uint32_t major, uint32_t minor, uint32_t subminor) {
    (void)platform; (void)major; (void)minor; (void)subminor;
    return 0;
}
