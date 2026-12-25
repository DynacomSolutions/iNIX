/* 10.INIX-877: host stand-ins for the few dx.h names psynch.c uses, so psynch877_test.c can build it as a plain host program
 * (the lock and the futex calls are the same code as rt.c, on the C library's syscall). Never part of the dxrun build. */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <errno.h>
#include <unistd.h>
#include <linux/futex.h>
#include <sys/syscall.h>

typedef unsigned int u32;
typedef unsigned long u64;
typedef long i64;
struct l_timespec { i64 tv_sec, tv_nsec; };
typedef struct { volatile int v; } dx_lock_t;
#define DX_LOCK(x) static dx_lock_t x /* 10.INIX-827: dx.h also names the lock in the dx_locks section; the host test has no fork */

#define L_clock_gettime 113
#define lsys2(n, a, b) host_clock_gettime((int)(long)(a), (struct l_timespec *)(b))
static inline long host_clock_gettime(int clk, struct l_timespec *t)
{
    struct timespec ts; int r = clock_gettime(clk, &ts); t->tv_sec = ts.tv_sec; t->tv_nsec = ts.tv_nsec; return r;
}
static inline void *dx_alloc(size_t n) { return malloc(n); }
static inline void dx_free(void *p) { free(p); }
/* test hook (10.INIX-879): host_eintr makes the next futex wait return EINTR at once and a signal show as held, as a signal for the thread would */
static int host_eintr, host_sig;
static inline u32 dx_sig_held(void) { int h = host_sig; host_sig = 0; return (u32)h; }
static inline int dx_futex_wait_sig(volatile int *addr, int val, const struct l_timespec *ts)
{
    if (host_eintr) { host_eintr = 0; host_sig = 1; return -4; }
    struct timespec t; if (ts) { t.tv_sec = ts->tv_sec; t.tv_nsec = ts->tv_nsec; }
    long r = syscall(SYS_futex, addr, FUTEX_WAIT_PRIVATE, val, ts ? &t : NULL, 0, 0);
    return r < 0 ? -errno : 0;
}
static inline int dx_futex_wake(volatile int *addr, int n) { return (int)syscall(SYS_futex, addr, FUTEX_WAKE_PRIVATE, n, 0, 0, 0); }
static inline void dx_lock(dx_lock_t *l)
{
    int c = 0;
    if (__atomic_compare_exchange_n(&l->v, &c, 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
    if (c != 2) c = __atomic_exchange_n(&l->v, 2, __ATOMIC_ACQUIRE);
    while (c != 0) { syscall(SYS_futex, &l->v, FUTEX_WAIT_PRIVATE, 2, NULL, 0, 0); c = __atomic_exchange_n(&l->v, 2, __ATOMIC_ACQUIRE); }
}
static inline void dx_unlock(dx_lock_t *l)
{
    if (__atomic_exchange_n(&l->v, 0, __ATOMIC_RELEASE) == 2) syscall(SYS_futex, &l->v, FUTEX_WAKE_PRIVATE, 1, 0, 0, 0);
}

/* test hook: psynch.c calls PSY_HOOK() after a sleeper's timeout (or EINTR) and before it takes psy_l again, so a test can force a wake into that window */
static void (*psy_test_hook)(void);
#define PSY_HOOK() do { if (psy_test_hook) psy_test_hook(); } while (0)

/* test hook (10.INIX-879): the clock for the ks age of a slot; a test sets psy_test_clock to move time, 0 means CLOCK_MONOTONIC */
static u64 (*psy_test_clock)(void);
#define PSY_CLOCK() (psy_test_clock ? psy_test_clock() : mono_ns())
