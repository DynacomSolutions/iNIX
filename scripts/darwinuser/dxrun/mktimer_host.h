/* 10.INIX-949: host stand-ins for the dx.h names mktimer.c uses, so mktimer949_test.c can build it as a plain host program.
 * Never part of the dxrun build. */
#define _GNU_SOURCE
#include <errno.h>
#include <linux/futex.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

typedef unsigned int u32;
typedef unsigned long u64;
typedef long i64;
struct l_timespec { i64 tv_sec, tv_nsec; };
typedef struct { volatile int v; } dx_lock_t;
#define DX_LOCK(x) static dx_lock_t x

static inline void *dx_alloc(size_t n) { return malloc(n); }
static inline void dx_free(void *p) { free(p); }

static inline int dx_futex_wait(volatile int *addr, int val, const struct l_timespec *ts)
{
    struct timespec t;
    if (ts) { t.tv_sec = ts->tv_sec; t.tv_nsec = ts->tv_nsec; }
    long r = syscall(SYS_futex, addr, FUTEX_WAIT_PRIVATE, val, ts ? &t : NULL, 0, 0);
    return r < 0 ? -errno : 0;
}
static inline int dx_futex_wake(volatile int *addr, int n)
{
    return (int)syscall(SYS_futex, addr, FUTEX_WAKE_PRIVATE, n, 0, 0, 0);
}

static int (*mkt_host_monotonic_fn)(struct l_timespec *);
static void (*mkt_host_wait_until_fn)(const struct l_timespec *);

static inline int mkt_host_monotonic(struct l_timespec *ts)
{
    if (mkt_host_monotonic_fn) return mkt_host_monotonic_fn(ts);
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) < 0) return -1;
    *ts = (struct l_timespec){ now.tv_sec, now.tv_nsec };
    return 0;
}

static inline void mkt_host_wait_until(volatile int *addr, int val, const struct l_timespec *ts)
{
    if (mkt_host_wait_until_fn) {
        mkt_host_wait_until_fn(ts);
        return;
    }
    struct timespec deadline = { ts->tv_sec, ts->tv_nsec };
    syscall(SYS_futex, addr, FUTEX_WAIT_BITSET_PRIVATE, val, &deadline, 0, FUTEX_BITSET_MATCH_ANY);
}
static inline void dx_lock(dx_lock_t *l)
{
    int c = 0;
    if (__atomic_compare_exchange_n(&l->v, &c, 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
    if (c != 2) c = __atomic_exchange_n(&l->v, 2, __ATOMIC_ACQUIRE);
    while (c != 0) {
        syscall(SYS_futex, &l->v, FUTEX_WAIT_PRIVATE, 2, NULL, 0, 0);
        c = __atomic_exchange_n(&l->v, 2, __ATOMIC_ACQUIRE);
    }
}
static inline void dx_unlock(dx_lock_t *l)
{
    if (__atomic_exchange_n(&l->v, 0, __ATOMIC_RELEASE) == 2)
        syscall(SYS_futex, &l->v, FUTEX_WAKE_PRIVATE, 1, 0, 0, 0);
}

static u64 mkt_host_cntfrq = 1000000000ul;
static u64 (*mkt_host_clock_fn)(void);
static inline u64 dx_mach_absolute_time(void)
{
    if (mkt_host_clock_fn) return mkt_host_clock_fn();
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (u64)ts.tv_sec * 1000000000ul + (u64)ts.tv_nsec;
}
#define MKT_CNTFRQ() (mkt_host_cntfrq)

static volatile int mkt_host_spawns;
static volatile int mkt_host_stack_mmaps;
static pthread_t mkt_host_tid;
static int mkt_host_has_tid;
static void *mkt_host_stack_map;
static int (*mkt_host_entry)(void *);

static void *mkt_host_tramp(void *arg)
{
    (void)arg;
    mkt_host_entry(NULL);
    return NULL;
}

static int mkt_host_spawn(int (*fn)(void *), size_t stack_size)
{
    void *stk = mmap(NULL, stack_size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (stk == MAP_FAILED) return -1;
    __atomic_add_fetch(&mkt_host_stack_mmaps, 1, __ATOMIC_SEQ_CST);
    mkt_host_entry = fn;
    if (pthread_create(&mkt_host_tid, NULL, mkt_host_tramp, NULL) != 0) {
        munmap(stk, stack_size);
        return -1;
    }
    mkt_host_stack_map = stk;
    mkt_host_has_tid = 1;
    __atomic_add_fetch(&mkt_host_spawns, 1, __ATOMIC_SEQ_CST);
    return 0;
}
