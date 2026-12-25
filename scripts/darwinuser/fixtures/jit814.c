/* 14.INIX-814 G10: fast JIT write-protect (scripts/darwinuser/jit814_linux.sh). JSC writes JIT code in place when the commpage says the
 * CPU has APRR/SPRR. Prints "jit814: ... ok" or "jit814: FAIL ...". */
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>

typedef int (*fn_t)(void);

static void put(void *p, int v)
{
    unsigned code[2] = { 0x52800000u | ((unsigned)v << 5), 0xd65f03c0u }; /* mov w0, #v; ret */
    pthread_jit_write_protect_np(0);
    memcpy(p, code, sizeof code);
    pthread_jit_write_protect_np(1);
    sys_icache_invalidate(p, sizeof code);
}

/* G12: XNU runs code that does not use pointer authentication with the keys off. The root's code is unpac'd and signs nothing, so code written at run
 * time (the JIT's own) must not fail authentication: `autiza x0; ret` on an unsigned pointer gives the same value back with the keys off, and an
 * FPAC fault (SIGILL) with them on. The region is RWX, so it is written in place whatever the commpage says about JIT permissions. */
static int pac(void)
{
    void *p = mmap(NULL, 16384, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
    if (p == MAP_FAILED) { perror("jit814: pac FAIL mmap"); return 1; }
    unsigned code[2] = { 0xdac123e0u /* autiza x0 */, 0xd65f03c0u /* ret */ };
    memcpy(p, code, sizeof code);
    sys_icache_invalidate(p, sizeof code);
    unsigned long v = 0x123456789abcul;
    unsigned long r = ((unsigned long (*)(unsigned long))p)(v);
    if (r != v) { printf("jit814: pac FAIL autiza gave 0x%lx for 0x%lx\n", r, v); return 1; }
    printf("jit814: pac, autiza of an unsigned pointer returns it (keys off) ok\n");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "pac")) return pac();
    if (argc > 1 && !strcmp(argv[1], "off")) { /* a root without the jitperm marker: the commpage byte stays 0 */
        int r = pthread_jit_write_protect_supported_np();
        if (r != 0) { printf("jit814: off FAIL supported is %d, want 0 for a root without .inix-jitperm\n", r); return 1; }
        printf("jit814: off, not supported without the root marker ok\n"); return 0;
    }
    if (pthread_jit_write_protect_supported_np() != 1) { printf("jit814: FAIL pthread_jit_write_protect_supported_np is %d\n", pthread_jit_write_protect_supported_np()); return 1; }
    void *p = mmap(NULL, 16384, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
    if (p == MAP_FAILED) { perror("jit814: FAIL mmap"); return 1; }
    put(p, 42);
    int a = ((fn_t)p)();
    if (a != 42) { printf("jit814: FAIL first call gave %d, want 42\n", a); return 1; }
    put(p, 7);
    int b = ((fn_t)p)();
    if (b != 7) { printf("jit814: FAIL call after in-place rewrite gave %d, want 7\n", b); return 1; }
    printf("jit814: supported, write 42 then rewrite 7 in place ok\n");
    return 0;
}
