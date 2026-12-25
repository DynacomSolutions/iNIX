#include <stdio.h>
/* __builtin_available makes clang call __isPlatformVersionAtLeast from Darwin compiler-rt (INIX-090). */
int main(void) { return __builtin_available(watchOS 11.0, *) ? 0 : 1; }
