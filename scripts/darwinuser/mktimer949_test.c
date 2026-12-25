/* 10.INIX-949: host regression test for dxrun/mktimer.c.
 *   sh scripts/darwinuser/mktimer949_test.sh
 *
 * Verifies that repeated mk_timer arm, re-arm, cancel and fire calls reuse a single helper worker thread and a single
 * 64 KiB stack mapping instead of leaking a 64 KiB stack per arm, and checks timer correctness and concurrency. */
#ifndef MKTIMER_C
#define MKTIMER_C "dxrun/mktimer.c"
#endif

#include <stdio.h>
#include MKTIMER_C

static pthread_mutex_t fire_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t fire_cv = PTHREAD_COND_INITIALIZER;

struct fire_rec {
    u32 port;
    u64 deadline;
    int gen;
};

#define MAX_REC 4096
static struct fire_rec fire_log[MAX_REC];
static int fire_count;
static int total_fires;

void dx_mktimer_fire(u32 port, u64 deadline, int gen)
{
    pthread_mutex_lock(&fire_mu);
    if (fire_count < MAX_REC) {
        fire_log[fire_count].port = port;
        fire_log[fire_count].deadline = deadline;
        fire_log[fire_count].gen = gen;
        fire_count++;
    }
    total_fires++;
    pthread_cond_broadcast(&fire_cv);
    pthread_mutex_unlock(&fire_mu);
}

static void reset_fires(void)
{
    pthread_mutex_lock(&fire_mu);
    fire_count = 0;
    total_fires = 0;
    pthread_mutex_unlock(&fire_mu);
}

static int wait_for_fires(int want, int timeout_ms)
{
    struct timespec dl;
    clock_gettime(CLOCK_REALTIME, &dl);
    dl.tv_sec += timeout_ms / 1000;
    dl.tv_nsec += (long)(timeout_ms % 1000) * 1000000L;
    if (dl.tv_nsec >= 1000000000L) {
        dl.tv_sec++;
        dl.tv_nsec -= 1000000000L;
    }
    pthread_mutex_lock(&fire_mu);
    while (total_fires < want) {
        if (pthread_cond_timedwait(&fire_cv, &fire_mu, &dl) == ETIMEDOUT) break;
    }
    int got = total_fires;
    pthread_mutex_unlock(&fire_mu);
    return got;
}

static int count_proc_maps(void)
{
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return -1;
    int lines = 0;
    char buf[512];
    while (fgets(buf, sizeof buf, f)) lines++;
    fclose(f);
    return lines;
}

static void mkt_arm(u32 port, u64 dl, int gen)
{
    int wake = dx_mktimer_arm_locked(port, dl, gen);
    dx_mktimer_kick(wake);
}

static int fails;
#define CHECK(cond, msg, ...) do { \
    if (!(cond)) { fprintf(stderr, "FAIL: " msg "\n", ##__VA_ARGS__); fails++; } \
} while (0)

static void test_immediate_and_zero(void)
{
    reset_fires();
    u64 now = dx_mach_absolute_time();
    mkt_arm(0x101, 0, 1);
    mkt_arm(0x102, now > 1000 ? now - 1000 : 0, 2);
    int got = wait_for_fires(2, 1000);
    CHECK(got == 2, "immediate timers: got %d, want 2", got);
    CHECK(dx_mktimer_host_active_count() == 0, "immediate timers: active=%d", dx_mktimer_host_active_count());
    CHECK(mkt_host_spawns == 1, "immediate timers: spawns=%d", mkt_host_spawns);
}

static void test_rearm_earlier_wakes_promptly(void)
{
    reset_fires();
    u64 now = dx_mach_absolute_time();
    /* Arm a 10-second timer so the worker sleeps on a long deadline. */
    mkt_arm(0x201, now + 10000000000ul, 1);
    usleep(5000);
    /* Re-arm the same port for 5 ms from now; it must wake the worker immediately. */
    u64 t0 = dx_mach_absolute_time();
    u64 dl = t0 + 5000000ul;
    mkt_arm(0x201, dl, 2);
    int got = wait_for_fires(1, 500);
    u64 elapsed_ms = (dx_mach_absolute_time() - t0) / 1000000ul;
    CHECK(got == 1, "rearm earlier: got %d, want 1", got);
    CHECK(elapsed_ms < 250, "rearm earlier: took %lu ms, want < 250 ms", (unsigned long)elapsed_ms);
    if (got >= 1) {
        CHECK(fire_log[0].port == 0x201 && fire_log[0].gen == 2 && fire_log[0].deadline == dl,
              "rearm earlier: wrong record port=0x%x gen=%d", fire_log[0].port, fire_log[0].gen);
    }
}

static void test_cancel_prevents_fire(void)
{
    reset_fires();
    u64 now = dx_mach_absolute_time();
    mkt_arm(0x301, now + 25000000ul, 1);
    usleep(5000);
    dx_mktimer_cancel(0x301);
    int got = wait_for_fires(1, 60);
    CHECK(got == 0, "cancel: fired %d times, want 0", got);
    CHECK(dx_mktimer_host_active_count() == 0, "cancel: active=%d", dx_mktimer_host_active_count());
}

static void test_batch_and_far_future(void)
{
    reset_fires();
    u64 now = dx_mach_absolute_time();
    /* Far-future deadline must not overflow mkt_ticks_to_ts. */
    mkt_arm(0x400, ~0ul, 1);
    /* 40 simultaneous expired timers (> MKT_FIRE_BATCH=16). */
    for (u32 i = 0; i < 40; i++)
        mkt_arm(0x410 + i, now, (int)(i + 1));
    int got = wait_for_fires(40, 1000);
    CHECK(got == 40, "batch: got %d, want 40", got);
    CHECK(dx_mktimer_host_active_count() == 1, "batch+far: active=%d, want 1", dx_mktimer_host_active_count());
    dx_mktimer_cancel(0x400);
    CHECK(dx_mktimer_host_active_count() == 0, "batch+far after cancel: active=%d", dx_mktimer_host_active_count());
}

static void test_no_stack_leak_repeated_arms(void)
{
    reset_fires();
    int maps_before = count_proc_maps();
    u64 now = dx_mach_absolute_time();

    /* 5,000 arm+cancel cycles on one port (mirrors CA::Render::Server render cadence). */
    for (int i = 1; i <= 5000; i++) {
        mkt_arm(0x501, now + 5000000000ul, i);
        dx_mktimer_cancel(0x501);
    }
    /* 1,000 distinct port arm+cancel cycles. */
    for (u32 i = 0; i < 1000; i++) {
        mkt_arm(0x1000 + i, now + 5000000000ul, 1);
        dx_mktimer_cancel(0x1000 + i);
    }
    /* 200 real arm+fire cycles. */
    for (int i = 1; i <= 200; i++) {
        mkt_arm(0x502, dx_mach_absolute_time(), i);
        int got = wait_for_fires(i, 1000);
        if (got < i) {
            CHECK(0, "repeated fire: stuck at %d/%d", got, i);
            break;
        }
    }

    int maps_after = count_proc_maps();
    CHECK(mkt_host_spawns == 1, "repeated arms: spawns=%d, want 1", mkt_host_spawns);
    CHECK(mkt_host_stack_mmaps == 1, "repeated arms: stack_mmaps=%d, want 1", mkt_host_stack_mmaps);
    CHECK(dx_mktimer_host_active_count() == 0, "repeated arms: active=%d", dx_mktimer_host_active_count());
    if (maps_before > 0 && maps_after > 0) {
        int diff = maps_after - maps_before;
        CHECK(diff <= 8, "repeated arms: /proc/self/maps grew by %d (%d -> %d)", diff, maps_before, maps_after);
    }
}

struct stress_arg { int id; };
static void *stress_fn(void *arg)
{
    struct stress_arg *a = arg;
    u32 base = 0x2000u + (u32)a->id * 16u;
    for (int i = 1; i <= 500; i++) {
        u32 p = base + (u32)(i & 7);
        u64 now = dx_mach_absolute_time();
        mkt_arm(p, (i & 3) == 0 ? now : now + 2000000000ul, i);
        if ((i & 3) != 0) dx_mktimer_cancel(p);
    }
    for (u32 j = 0; j < 8; j++) dx_mktimer_cancel(base + j);
    return NULL;
}

static void test_concurrent_stress(void)
{
    reset_fires();
    pthread_t th[4];
    struct stress_arg args[4];
    for (int i = 0; i < 4; i++) {
        args[i].id = i;
        pthread_create(&th[i], NULL, stress_fn, &args[i]);
    }
    for (int i = 0; i < 4; i++) pthread_join(th[i], NULL);
    /* Wait briefly for any immediate timers still in flight to drain. */
    for (int i = 0; i < 50 && dx_mktimer_host_active_count() > 0; i++) usleep(1000);
    CHECK(mkt_host_spawns == 1, "concurrent stress: spawns=%d, want 1", mkt_host_spawns);
    CHECK(mkt_host_stack_mmaps == 1, "concurrent stress: stack_mmaps=%d, want 1", mkt_host_stack_mmaps);
    CHECK(dx_mktimer_host_active_count() == 0, "concurrent stress: active=%d", dx_mktimer_host_active_count());
}

static void test_atfork_reset(void)
{
    /* Stop the existing worker cleanly before simulating a fork child reset. */
    dx_mktimer_host_stop();
    mkt_host_spawns = 0;
    mkt_host_stack_mmaps = 0;
    reset_fires();

    dx_mktimer_atfork(1);
    dx_mktimer_atfork(0);
    dx_mktimer_forked();

    mkt_arm(0x601, dx_mach_absolute_time(), 1);
    int got = wait_for_fires(1, 1000);
    CHECK(got == 1, "post-fork arm: got %d, want 1", got);
    CHECK(mkt_host_spawns == 1, "post-fork arm: spawns=%d, want 1", mkt_host_spawns);
    CHECK(mkt_host_stack_mmaps == 1, "post-fork arm: stack_mmaps=%d, want 1", mkt_host_stack_mmaps);
}

static unsigned clock_samples, timed_waits;
static struct l_timespec observed_deadline;

static u64 delayed_mach_clock(void)
{
    // The timer is 20 ms ahead during the scan and 15 ms ahead before the wait.
    static const u64 samples[] = { 0, 5000000, 25000000 };
    if (clock_samples < 2) return samples[clock_samples++];
    return samples[2];
}

static int monotonic_before_wait(struct l_timespec *ts)
{
    *ts = (struct l_timespec){ 100, 990000000 };
    return 0;
}

static void record_absolute_wait(const struct l_timespec *ts)
{
    observed_deadline = *ts;
    timed_waits++;
}

static void test_absolute_wait_uses_current_deadline(void)
{
    dx_mktimer_host_stop();
    reset_fires();
    mkt_host_clock_fn = delayed_mach_clock;
    mkt_host_monotonic_fn = monotonic_before_wait;
    mkt_host_wait_until_fn = record_absolute_wait;
    mkt_arm(0x701, 20000000, 1);
    int got = wait_for_fires(1, 1000);
    dx_mktimer_host_stop();
    mkt_host_clock_fn = NULL;
    mkt_host_monotonic_fn = NULL;
    mkt_host_wait_until_fn = NULL;
    CHECK(got == 1, "absolute wait: got %d fires, want 1", got);
    CHECK(timed_waits == 1, "absolute wait: got %u timed waits, want 1", timed_waits);
    CHECK(observed_deadline.tv_sec == 101 && observed_deadline.tv_nsec == 5000000,
          "absolute wait: got %ld.%09ld, want 101.005000000",
          observed_deadline.tv_sec, observed_deadline.tv_nsec);
}

int main(void)
{
    test_immediate_and_zero();
    test_rearm_earlier_wakes_promptly();
    test_cancel_prevents_fire();
    test_batch_and_far_future();
    test_no_stack_leak_repeated_arms();
    test_concurrent_stress();
    test_atfork_reset();
    test_absolute_wait_uses_current_deadline();
    printf(fails ? "mktimer949: %d FAILED\n" : "mktimer949: all passed\n", fails);
    return fails ? 1 : 0;
}
