/* 10.INIX-690: thread-local variables in a simulator program, without SwiftUI. A `__thread` variable in this program is reached through
 * a TLV descriptor whose thunk dyld binds to libdyld's `_tlv_get_addr`, the same lookup WatchLab's first SwiftUI update makes. The probe
 * reads and writes one on the main thread and on a second pthread, and prints what it sees, so the Mac and dxrun can be compared on
 * what the program observes. With TLVPROBE_RAW=1 it also prints the thread registers as the CPU holds them (a two-instruction routine
 * it writes itself into anonymous memory, so no loader rewrites it); that part is for dxrun only. Exit code: the first argument. */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <libkern/OSCacheControl.h>

static __thread long tv = 42;
static __thread char tbuf[64];

static void tlv(const char *who)
{
    printf("tlvprobe: %s tv %ld\n", who, tv);
    tv += 1;
    snprintf(tbuf, sizeof tbuf, "%s", who);
    printf("tlvprobe: %s tv %ld tbuf %s\n", who, tv, tbuf);
}

static void *second(void *arg)
{
    (void)arg;
    tlv("second");
    return NULL;
}

typedef unsigned long (*rd_fn)(void);

static void raw(const char *who)
{
    static rd_fn ro, rw;
    if (!ro) {
        unsigned *p = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        if (p == MAP_FAILED) { printf("tlvprobe: raw mmap failed\n"); return; }
        p[0] = 0xd53bd060u; p[1] = 0xd65f03c0u; /* mrs x0, TPIDRRO_EL0; ret (my own two words) */
        p[2] = 0xd53bd040u; p[3] = 0xd65f03c0u; /* mrs x0, TPIDR_EL0; ret */
        if (mprotect(p, 4096, PROT_READ | PROT_EXEC)) { printf("tlvprobe: raw mprotect failed\n"); return; }
        sys_icache_invalidate(p, 16);
        ro = (rd_fn)(void *)p; rw = (rd_fn)(void *)(p + 2);
    }
    printf("tlvprobe: %s raw tpidrro 0x%lx tpidr 0x%lx pthread_self %p\n", who, ro(), rw(), (void *)pthread_self());
}

static void *second_raw(void *arg) { (void)arg; raw("second"); return NULL; }

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    const char *r = getenv("TLVPROBE_RAW");
    pthread_t t;
    if (r && *r == '1') { raw("main"); pthread_create(&t, NULL, second_raw, NULL); pthread_join(t, NULL); }
    pthread_key_t k;
    pthread_key_create(&k, NULL);
    pthread_setspecific(k, (void *)0x1234);
    printf("tlvprobe: pthread_getspecific %p\n", pthread_getspecific(k));
    tlv("main");
    pthread_create(&t, NULL, second, NULL);
    pthread_join(t, NULL);
    printf("tlvprobe: main again tv %ld tbuf %s\n", tv, tbuf);
    return argc > 1 ? atoi(argv[1]) : 0;
}
