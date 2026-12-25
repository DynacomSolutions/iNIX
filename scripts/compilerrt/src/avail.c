#include <stdio.h>

// __builtin_available makes clang call __isPlatformVersionAtLeast (compiler-rt os_version_check.c) at run time.
int main(void) {
    if (__builtin_available(macOS 13, iOS 16, tvOS 16, watchOS 27, *)) puts("new");
    else puts("old");
    return 0;
}
