/* 10.INIX-744: compiled by the cc crate with the triple's clang and SDK. */
#include <stdint.h>
#include <string.h>
#ifdef __APPLE__
#include <TargetConditionals.h>
#endif

uint64_t probe_fnv1a(const char *s) {
    uint64_t h = 14695981039346656037ULL;
    for (size_t i = 0, n = strlen(s); i < n; i++) { h ^= (unsigned char)s[i]; h *= 1099511628211ULL; }
    return h;
}

/* 1 macOS, 2 iOS device, 3 iOS simulator: what the SDK's TargetConditionals.h says for this compile */
int probe_platform(void) {
#if !defined(__APPLE__)
    return 0;
#elif TARGET_OS_SIMULATOR
    return 3;
#elif TARGET_OS_IPHONE
    return 2;
#elif TARGET_OS_OSX
    return 1;
#else
    return 0;
#endif
}
