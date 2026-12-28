/* Compare the freestanding code with a 128-bit host oracle. No Apple inputs. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>

typedef uint32_t u32;
typedef uint64_t u64;
typedef int64_t i64;
struct l_timespec { i64 tv_sec, tv_nsec; };
#include "dxrun/timebase.h"

static void scale(u64 v, u32 from, u32 to)
{
    __uint128_t product = (__uint128_t)v * to;
    __uint128_t want = product / from;
    u64 got = dx_time_scale(v, from, to);
    assert(got == (want > UINT64_MAX ? UINT64_MAX : (u64)want));
}

static void test(u64 v, u32 hz)
{
    scale(v, hz, DX_MACH_HZ);
    scale(v, DX_MACH_HZ, hz);
    scale(v, DX_MACH_HZ, DX_NSEC_PER_SEC);
    scale(v, DX_TIMEBASE_DENOM, DX_TIMEBASE_NUMER);
    scale(v, DX_NSEC_PER_SEC, hz);
    scale(v, hz, DX_NSEC_PER_SEC);
    const __uint128_t n = (__uint128_t)v * DX_MACH_HZ;
    assert(dx_ns_to_ticks(v) == (n + DX_NSEC_PER_SEC - 1) / DX_NSEC_PER_SEC);
    struct l_timespec ts = dx_ticks_delay(v, hz);
    assert(ts.tv_nsec >= 0 && ts.tv_nsec < 1000000000);
    assert((__uint128_t)ts.tv_sec * DX_NSEC_PER_SEC + ts.tv_nsec ==
           ((__uint128_t)v * DX_NSEC_PER_SEC + hz - 1) / hz);
}

int main(void)
{
    const u32 rates[] = {24000000, 62500000, 100000000, 1000000000, 19200000, 32768, 123456789, UINT32_MAX};
    const u64 probes[] = {0, 1, 2, 3, 41, 42, 124, 125, 126, UINT32_MAX, UINT64_MAX / 1000000000,
                         UINT64_MAX / 125, UINT64_MAX / 3, INT64_MAX, UINT64_MAX - 1, UINT64_MAX};
    assert(DX_TIMEBASE_NUMER == 125 && DX_TIMEBASE_DENOM == 3);
    assert(dx_time_add(UINT64_MAX - 5, 5) == UINT64_MAX);
    assert(dx_time_add(UINT64_MAX - 5, 6) == UINT64_MAX);
    assert(dx_time_add(12, 34) == 46);
    assert(dx_next_deadline(10, 8, 4) == 10);
    assert(dx_next_deadline(10, 10, 4) == 14);
    assert(dx_next_deadline(10, 21, 4) == 22);
    assert(dx_next_deadline(10, 22, 4) == 26);
    assert(dx_next_deadline(10, UINT64_MAX - 3, 1) == UINT64_MAX - 2);
    assert(dx_next_deadline(UINT64_MAX - 2, UINT64_MAX - 1, 4) == UINT64_MAX);
    for (unsigned i = 0; i < sizeof rates / sizeof rates[0]; i++) {
        u32 hz = rates[i];
        for (unsigned j = 0; j < sizeof probes / sizeof probes[0]; j++) test(probes[j], hz);
        for (u64 sec = 1; sec <= UINT32_MAX; sec *= 2) {
            u64 raw = sec * hz;
            test(raw - 1, hz);
            test(raw, hz);
            test(raw + 1, hz);
            u64 ticks = dx_time_scale(raw, hz, DX_MACH_HZ);
            assert(ticks == sec * 24000000);
            assert(dx_time_scale(ticks, DX_TIMEBASE_DENOM, DX_TIMEBASE_NUMER) == sec * 1000000000);
        }
        printf("timebase: host %u Hz -> 24000000 Hz, 125/3 ns ok\n", hz);
    }
}
