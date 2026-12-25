#include "cshim.h"
#include <TargetConditionals.h>

int cshim_answer(void) {
#ifdef CSHIM_CUSTOM
    return 42;
#else
    return 0;
#endif
}

const char *cshim_platform(void) {
#if TARGET_OS_SIMULATOR
    return "ios-simulator";
#elif TARGET_OS_IOS
    return "ios";
#elif TARGET_OS_OSX
    return "macos";
#else
    return "other";
#endif
}
