#include <stdint.h>

/* The Linux toolchain ships no Darwin compiler-rt, which normally supplies this symbol for Objective-C @available checks.
   A weak stand-in lets the canary link; the binary is never executed, and a real compiler-rt would override it. */
__attribute__((weak)) int32_t __isPlatformVersionAtLeast(uint32_t platform, uint32_t major, uint32_t minor, uint32_t subminor) {
    (void)platform; (void)major; (void)minor; (void)subminor;
#ifdef INIX_AVAIL_YES  /* 2.INIX-386: oracle bundles for a 27.0 OS, where every check this probe makes is true */
    return 1;
#else
    return 0;
#endif
}
