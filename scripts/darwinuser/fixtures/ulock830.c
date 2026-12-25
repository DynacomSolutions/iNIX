/* 14.INIX-830 (for R3, 14.INIX-809): __ulock_wait on an os_unfair_lock (UL_UNFAIR_LOCK) whose value names no thread of the task.
 * XNU (bsd/kern/sys_ulock.c) reads the owner from the lock value (value | 3), and when that name is not a thread port of the task
 * (and not MACH_PORT_DEAD) it returns EOWNERDEAD at once; libplatform then aborts with "os_unfair_lock is corrupt". dxrun slept on it
 * for ever (R3 run 29: SpringBoard's thread in dx_ulock_wait on value 0xa6a32f4c for 60 s and more).
 *   ulock830            prints one line per case and "ulock830: ok", exit 0; a failed case prints "FAIL" and exit 1
 * Cases (each wait has a 1 s timeout, so a missing EOWNERDEAD shows as ETIMEDOUT and not as a hang):
 *   1 the value names no port (R3's 0xa6a32f4c):              EOWNERDEAD
 *   2 the value names a port that is not a thread (a receive right): EOWNERDEAD
 *   3 the owner is MACH_PORT_DEAD (anonymous owner, waiters bit clear): no EOWNERDEAD, ETIMEDOUT after the timeout
 *   4 the value has changed from the expected one:            0 at once, before any owner check
 *   5 the owner is a live thread that holds the lock:          ETIMEDOUT (it never unlocks in time)
 *   6 the owner is a live thread that unlocks after 200 ms (os_unfair_lock_lock): the lock is taken, no error
 *   7 the owner was a thread that has exited:                  EOWNERDEAD */
#include <errno.h>
#include <mach/mach.h>
#include <os/lock.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>

extern int __ulock_wait(uint32_t operation, void *addr, uint64_t value, uint32_t timeout_us);
#define UL_UNFAIR_LOCK 2
#define ULF_NO_ERRNO 0x01000000

static int fails;

static void expect(int n, const char *what, int got, int want)
{
    printf("ulock830: case %d %s: %d (want %d) %s\n", n, what, got, want, got == want ? "ok" : "FAIL");
    if (got != want) fails++;
}

static int wait1s(_Atomic uint32_t *w, uint32_t v) { return __ulock_wait(UL_UNFAIR_LOCK | ULF_NO_ERRNO, (void *)w, v, 1000000); }

static _Atomic uint32_t held;
static _Atomic int go, done;
static void *holder(void *arg)
{
    (void)arg;
    atomic_store(&held, (uint32_t)mach_thread_self() & ~1u); /* owner = this thread, waiters bit clear */
    atomic_store(&go, 1);
    while (!atomic_load(&done)) usleep(10000);
    return 0;
}

static os_unfair_lock lk = OS_UNFAIR_LOCK_INIT;
static void *locker(void *arg)
{
    (void)arg;
    os_unfair_lock_lock(&lk);
    atomic_store(&go, 1);
    usleep(200000);
    os_unfair_lock_unlock(&lk);
    return 0;
}

static _Atomic uint32_t gone;
static void *exiter(void *arg)
{
    (void)arg;
    atomic_store(&gone, (uint32_t)mach_thread_self() & ~1u);
    return 0;
}

int main(void)
{
    setvbuf(stdout, 0, _IOLBF, 0);
    _Atomic uint32_t w;

    atomic_store(&w, 0xa6a32f4cu);
    expect(1, "value names no port", wait1s(&w, 0xa6a32f4cu), -EOWNERDEAD);

    mach_port_t rcv = MACH_PORT_NULL;
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &rcv);
    atomic_store(&w, rcv & ~1u);
    expect(2, "value names a receive right", wait1s(&w, rcv & ~1u), -EOWNERDEAD);

    atomic_store(&w, 0xfffffffeu);
    expect(3, "owner MACH_PORT_DEAD", wait1s(&w, 0xfffffffeu), -ETIMEDOUT);

    atomic_store(&w, 0xa6a32f4cu);
    expect(4, "value changed", wait1s(&w, 0x12345678u), 0);

    pthread_t t;
    pthread_create(&t, 0, holder, 0);
    while (!atomic_load(&go)) usleep(1000);
    uint32_t hv = atomic_load(&held);
    expect(5, "owner a live thread", wait1s(&held, hv), -ETIMEDOUT);
    atomic_store(&done, 1);
    pthread_join(t, 0);

    atomic_store(&go, 0);
    pthread_create(&t, 0, locker, 0);
    while (!atomic_load(&go)) usleep(1000);
    struct timespec a, b;
    clock_gettime(CLOCK_MONOTONIC, &a);
    os_unfair_lock_lock(&lk);
    clock_gettime(CLOCK_MONOTONIC, &b);
    os_unfair_lock_unlock(&lk);
    pthread_join(t, 0);
    long ms = (b.tv_sec - a.tv_sec) * 1000 + (b.tv_nsec - a.tv_nsec) / 1000000;
    expect(6, "os_unfair_lock handed over (waited >= 100 ms)", ms >= 100, 1);

    pthread_create(&t, 0, exiter, 0);
    pthread_join(t, 0);
    usleep(100000);
    uint32_t gv = atomic_load(&gone);
    expect(7, "owner thread has exited", wait1s(&gone, gv), -EOWNERDEAD);

    if (fails) { printf("ulock830: %d failures\n", fails); return 1; }
    printf("ulock830: ok\n");
    return 0;
}
