/* Darwin arm64 uses a 24 MHz counter. Some Swift runtimes use that rate
 * directly, even when mach_timebase_info reports a different one. Keep
 * guest timestamps, deadlines and the conversion to ns in the same units. */
#ifndef DX_TIMEBASE_H
#define DX_TIMEBASE_H

#define DX_MACH_HZ 24000000ul
#define DX_NSEC_PER_SEC 1000000000ul
#define DX_TIMEBASE_NUMER 125u
#define DX_TIMEBASE_DENOM 3u
_Static_assert(DX_MACH_HZ * DX_TIMEBASE_NUMER == DX_NSEC_PER_SEC * DX_TIMEBASE_DENOM,
               "mach_timebase_info must convert guest ticks to nanoseconds");

static inline u64 dx_time_add(u64 a, u64 b)
{
    return b > ~0ul - a ? ~0ul : a + b;
}

/* After delivery, keep the phase of a periodic timer across missed
 * expirations. Adding one interval per expiration can wrap or spin. */
static inline u64 dx_next_deadline(u64 deadline, u64 now, u64 interval)
{
    if (deadline > now) return deadline;
    return dx_time_add(now, interval - (now - deadline) % interval);
}

/* Floor(value * to / from) for nonzero 32-bit rates, including CNTFRQ_EL0.
 * The remainder product fits in 64 bits. Saturate only an unrepresentable
 * result. dxrun is freestanding and cannot use a compiler-rt 128-bit divide. */
static inline u64 dx_time_scale(u64 value, u32 from, u32 to)
{
    if (from == to) return value;
    u64 whole = value / from;
    u64 part = (value % from) * to / from;
    if (to > from && whole > (~0ul - part) / to) return ~0ul;
    return whole * to + part;
}

/* Round a relative interval up to a complete Mach tick. */
static inline u64 dx_ns_to_ticks(u64 ns)
{
    return dx_time_scale(ns, DX_TIMEBASE_NUMER, DX_TIMEBASE_DENOM)
         + ((ns % DX_TIMEBASE_NUMER) != 0);
}

/* A relative wait can span more than UINT64_MAX nanoseconds. Split it
 * before conversion and round a fractional nanosecond towards the future. */
static inline struct l_timespec dx_ticks_delay(u64 ticks, u32 hz)
{
    u64 ns = ((ticks % hz) * DX_NSEC_PER_SEC + hz - 1) / hz;
    return (struct l_timespec){ (i64)(ticks / hz + ns / DX_NSEC_PER_SEC), (i64)(ns % DX_NSEC_PER_SEC) };
}

#endif
