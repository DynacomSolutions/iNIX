/* 10.INIX-949: mk_timer scheduler backed by one lazily-started worker thread.
 *
 * Before this change, every mk_timer_arm / mk_timer_arm_leeway mapped a fresh 64 KiB stack and cloned a new helper thread
 * whose stack was never unmapped. Under a steady render cadence (14.INIX-916) that leaked 64 KiB of virtual memory per arm.
 *
 * One reusable worker thread now owns all armed mk_timer ports in the process. It sleeps on a futex until the
 * earliest deadline (or indefinitely when no timer is armed) and wakes immediately when an earlier deadline is armed.
 * Expired entries are popped under mkt_lock and delivered outside mkt_lock via dx_mktimer_fire(), preserving lock order
 * (ipc -> mkt_lock -> alock).
 *
 * The host test scripts/darwinuser/mktimer949_test.sh builds this file as a plain host program (-DDX_MKTIMER_HOST). */
#ifdef DX_MKTIMER_HOST
#include "mktimer_host.h"
#else
#include "dx.h"
#include "../simfb/cadence.h"
#define MKT_CNTFRQ() (dx.cntfrq)
extern long dx_clone(long flags, void *stack, void *ptid, void *tls, void *ctid, int (*fn)(void *), void *arg);
#endif
#include "mktimer.h"

#define MKT_STACK_SIZE 65536
#define MKT_FIRE_BATCH 16

struct mkt_entry {
    u32 port;
    int gen;
    u64 deadline;
};

DX_LOCK(mkt_lock);
static struct mkt_entry *mkt_entries;
static int mkt_n, mkt_cap;
static volatile int mkt_seq;
static volatile int mkt_started;
static int mkt_sleeping;
static int mkt_has_dl;
static u64 mkt_sleep_dl;
static int mkt_stop;

#ifndef DX_MKTIMER_HOST
static struct sb_cadence *mkt_cadence;

void dx_mktimer_cadence(const char *dir, const char *start)
{
    if (!dir || !*dir || !start) return;
    uint64_t origin = dx_strtoul(start, 10);
    if (!origin) return;
    char path[1024];
    int n = dx_snprintf(path, sizeof path, "%s/timer-%ld.bin", dir, lsys0(L_getpid));
    if (n <= 0 || (size_t)n >= sizeof path) return;
    long fd = lsys4(L_openat, L_AT_FDCWD, path, 2 /* O_RDWR */ | L_O_CREAT | L_O_TRUNC | L_O_CLOEXEC, 0644);
    if (fd < 0) return;
    if (lsys2(L_ftruncate, fd, sizeof *mkt_cadence) == 0) {
        long map = lsys6(L_mmap, 0, sizeof *mkt_cadence, PROT_READ | PROT_WRITE, L_MAP_SHARED, fd, 0);
        if (map >= 0) {
            mkt_cadence = (void *)map;
            mkt_cadence->start_ns = origin;
        }
    }
    lsys1(L_close, fd);
}

static uint64_t mkt_cadence_now(int *finished)
{
    struct l_timespec ts;
    if (!mkt_cadence || *finished || lsys2(L_clock_gettime, 1 /* CLOCK_MONOTONIC */, &ts) < 0) return 0;
    uint64_t now = (uint64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
    if (sb_cadence_active(mkt_cadence->start_ns, now)) return now;
    if (now >= mkt_cadence->start_ns) *finished = 1;
    return 0;
}
#endif

static void mkt_ticks_to_ts(u64 delta, struct l_timespec *ts)
{
    u64 freq = MKT_CNTFRQ();
    if (!freq) freq = 1000000000ul;
    u64 sec = delta / freq;
    if (sec > 3600) {
        ts->tv_sec = 3600;
        ts->tv_nsec = 0;
        return;
    }
    u64 frac = delta % freq;
    u64 nsec = frac <= ~0ul / 1000000000ul
        ? (frac * 1000000000ul) / freq
        : frac / (freq / 1000000000ul);
    if (sec == 0 && nsec == 0) nsec = 1;
    ts->tv_sec = (i64)sec;
    ts->tv_nsec = (i64)nsec;
}

static void mkt_wait_until(int seq, u64 deadline)
{
    struct l_timespec monotonic, delay;
#ifdef DX_MKTIMER_HOST
    int clock_result = mkt_host_monotonic(&monotonic);
#else
    int clock_result = (int)lsys2(L_clock_gettime, 1 /* CLOCK_MONOTONIC */, &monotonic);
#endif
    u64 now = dx_mach_absolute_time();
    if (now >= deadline) return;
    mkt_ticks_to_ts(deadline - now, &delay);
    if (clock_result < 0) {
        dx_futex_wait(&mkt_seq, seq, &delay);
        return;
    }
    // An absolute timeout keeps a pause before the futex call from extending the wait.
    // Sample Linux time first so a pause between the clocks can only cause an early recheck.
    monotonic.tv_sec += delay.tv_sec;
    monotonic.tv_nsec += delay.tv_nsec;
    if (monotonic.tv_nsec >= 1000000000) {
        monotonic.tv_sec++;
        monotonic.tv_nsec -= 1000000000;
    }
#ifdef DX_MKTIMER_HOST
    mkt_host_wait_until(&mkt_seq, seq, &monotonic);
#else
    lsys6(L_futex, &mkt_seq, L_FUTEX_WAIT_BITSET | L_FUTEX_PRIVATE,
          seq, &monotonic, 0, L_FUTEX_BITSET_MATCH_ANY);
#endif
}

static int mkt_worker(void *arg)
{
    (void)arg;
    for (;;) {
        struct mkt_entry batch[MKT_FIRE_BATCH];
        int nb = 0;
        dx_lock(&mkt_lock);
        if (mkt_stop) {
            dx_unlock(&mkt_lock);
            return 0;
        }
        mkt_sleeping = 0;
        u64 now = dx_mach_absolute_time();
        for (int i = 0; i < mkt_n && nb < MKT_FIRE_BATCH; ) {
            if (mkt_entries[i].deadline <= now) {
                batch[nb++] = mkt_entries[i];
                mkt_entries[i] = mkt_entries[--mkt_n];
            } else {
                i++;
            }
        }
        if (nb > 0) {
            dx_unlock(&mkt_lock);
#ifndef DX_MKTIMER_HOST
            static int finished;
            uint64_t at = mkt_cadence_now(&finished);
            if (at) {
                for (int i = 0; i < nb; i++) {
                    struct l_timespec late = {0};
                    if (now > batch[i].deadline) mkt_ticks_to_ts(now - batch[i].deadline, &late);
                    sb_cadence_add(mkt_cadence, SB_WAKE, at,
                                   (uint64_t)late.tv_sec * 1000000000 + late.tv_nsec);
                }
            }
#endif
            for (int i = 0; i < nb; i++)
                dx_mktimer_fire(batch[i].port, batch[i].deadline, batch[i].gen);
            continue;
        }
        int has_dl = mkt_n > 0;
        u64 min_dl = ~0ul;
        for (int i = 0; i < mkt_n; i++) {
            if (mkt_entries[i].deadline < min_dl) min_dl = mkt_entries[i].deadline;
        }
        int seq = __atomic_load_n(&mkt_seq, __ATOMIC_RELAXED);
        mkt_has_dl = has_dl;
        mkt_sleep_dl = min_dl;
        mkt_sleeping = 1;
        dx_unlock(&mkt_lock);

        if (!has_dl) {
            dx_futex_wait(&mkt_seq, seq, NULL);
        } else {
            mkt_wait_until(seq, min_dl);
        }
    }
}

static int mkt_spawn_worker(void)
{
#ifdef DX_MKTIMER_HOST
    return mkt_host_spawn(mkt_worker, MKT_STACK_SIZE);
#else
    void *stk = (void *)lsys6(L_mmap, 0, MKT_STACK_SIZE, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    if ((long)stk < 0 && (long)stk > -4096) return -1;
    long r = dx_clone(L_CLONE_VM | L_CLONE_FS | L_CLONE_FILES | L_CLONE_SIGHAND | L_CLONE_THREAD | L_CLONE_SYSVSEM,
                      (char *)stk + MKT_STACK_SIZE, 0, 0, 0, mkt_worker, NULL);
    if (r < 0) {
        lsys2(L_munmap, (u64)stk, MKT_STACK_SIZE);
        return -1;
    }
    return 0;
#endif
}

int dx_mktimer_arm_locked(u32 port, u64 deadline, int gen)
{
    dx_lock(&mkt_lock);
    int found = 0;
    for (int i = 0; i < mkt_n; i++) {
        if (mkt_entries[i].port == port) {
            mkt_entries[i].deadline = deadline;
            mkt_entries[i].gen = gen;
            found = 1;
            break;
        }
    }
    if (!found) {
        if (mkt_n == mkt_cap) {
            int ncap = mkt_cap ? mkt_cap * 2 : 16;
            struct mkt_entry *ne = dx_alloc((size_t)ncap * sizeof *ne);
            if (mkt_n) memcpy(ne, mkt_entries, (size_t)mkt_n * sizeof *ne);
            if (mkt_entries) dx_free(mkt_entries);
            mkt_entries = ne;
            mkt_cap = ncap;
        }
        mkt_entries[mkt_n].port = port;
        mkt_entries[mkt_n].gen = gen;
        mkt_entries[mkt_n].deadline = deadline;
        mkt_n++;
    }
    int wake = mkt_sleeping && (!mkt_has_dl || deadline < mkt_sleep_dl);
#ifndef DX_MKTIMER_HOST
    static int finished;
    sb_cadence_add(mkt_cadence, SB_ARM, mkt_cadence_now(&finished), 0);
#endif
    if (wake) {
        mkt_sleeping = 0;
        __atomic_add_fetch(&mkt_seq, 1, __ATOMIC_SEQ_CST);
    }
    dx_unlock(&mkt_lock);
    return wake;
}

void dx_mktimer_kick(int wake)
{
    if (wake) dx_futex_wake(&mkt_seq, 1);
    if (!__atomic_load_n(&mkt_started, __ATOMIC_ACQUIRE)) {
        if (__atomic_exchange_n(&mkt_started, 1, __ATOMIC_SEQ_CST) == 0) {
            if (mkt_spawn_worker() < 0)
                __atomic_store_n(&mkt_started, 0, __ATOMIC_RELEASE);
        }
    }
}

void dx_mktimer_cancel(u32 port)
{
    dx_lock(&mkt_lock);
    for (int i = 0; i < mkt_n; i++) {
        if (mkt_entries[i].port == port) {
            mkt_entries[i] = mkt_entries[--mkt_n];
            break;
        }
    }
    dx_unlock(&mkt_lock);
}

void dx_mktimer_atfork(int take)
{
    if (take) dx_lock(&mkt_lock);
    else dx_unlock(&mkt_lock);
}

void dx_mktimer_forked(void)
{
#ifndef DX_MKTIMER_HOST
    mkt_cadence = NULL;
#endif
    mkt_n = 0;
    mkt_sleeping = 0;
    mkt_has_dl = 0;
    mkt_sleep_dl = 0;
    mkt_stop = 0;
    __atomic_store_n(&mkt_started, 0, __ATOMIC_RELEASE);
}

#ifdef DX_MKTIMER_HOST
static void dx_mktimer_host_stop(void)
{
    dx_lock(&mkt_lock);
    mkt_stop = 1;
    mkt_sleeping = 0;
    __atomic_add_fetch(&mkt_seq, 1, __ATOMIC_SEQ_CST);
    dx_unlock(&mkt_lock);
    dx_futex_wake(&mkt_seq, 1);
    if (mkt_host_has_tid) {
        pthread_join(mkt_host_tid, NULL);
        mkt_host_has_tid = 0;
    }
    if (mkt_host_stack_map) {
        munmap(mkt_host_stack_map, MKT_STACK_SIZE);
        mkt_host_stack_map = NULL;
    }
    if (mkt_entries) {
        dx_free(mkt_entries);
        mkt_entries = NULL;
    }
    mkt_n = 0;
    mkt_cap = 0;
    mkt_has_dl = 0;
    mkt_sleep_dl = 0;
    mkt_stop = 0;
    __atomic_store_n(&mkt_started, 0, __ATOMIC_RELEASE);
}

static int dx_mktimer_host_active_count(void)
{
    dx_lock(&mkt_lock);
    int n = mkt_n;
    dx_unlock(&mkt_lock);
    return n;
}
#endif
