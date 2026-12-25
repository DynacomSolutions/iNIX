/*
 * Freestanding compiler and linker smoke fixture.
 *
 * This intentionally uses no Apple headers, SDKs, frameworks, runtime, or
 * application packaging. It checks only that the installed compiler and
 * linker can emit a minimal Mach-O executable for a requested target.
 */
__attribute__((used, noreturn)) void _start(void) {
    for (;;) {
        __asm__ volatile("" ::: "memory");
    }
}
