#ifndef INIX_SB_CADENCE_H
#define INIX_SB_CADENCE_H

#include <stdint.h>

// Shared layout for the dxrun timer worker, SimFramebuffer and sb865_phases.py.
// MAP_SHARED keeps the buckets readable even if the job stops mid-window.
enum sb_metric {
    SB_ARM, SB_WAKE, SB_BEGIN, SB_RENDER, SB_RESERVE, SB_LOCK,
    SB_STAGE, SB_STAGE_FAIL, SB_PUBLISH_QUEUE, SB_PUBLISH, SB_PUBLISH_FAIL,
    SB_METRICS
};
#define SB_WINDOWS 12
#define SB_WINDOW_NS UINT64_C(5000000000)

struct sb_stat {
    uint64_t count, total_ns, max_ns;
};

struct sb_cadence {
    uint64_t start_ns;
    struct sb_stat window[SB_WINDOWS][SB_METRICS];
};

_Static_assert(sizeof(struct sb_cadence) == (1 + 3 * SB_WINDOWS * SB_METRICS) * sizeof(uint64_t),
               "cadence file layout must match the phase reader");

static inline int sb_cadence_active(uint64_t start, uint64_t now) {
    return start && now >= start && now - start < SB_WINDOWS * SB_WINDOW_NS;
}

static inline void sb_cadence_add(struct sb_cadence *trace, enum sb_metric metric,
                                  uint64_t at, uint64_t duration) {
    if (!trace || !sb_cadence_active(trace->start_ns, at)) return;
    struct sb_stat *s = &trace->window[(at - trace->start_ns) / SB_WINDOW_NS][metric];
    // Keep the mapped fields as plain uint64_t for the file format.
    if (duration) {
        __atomic_fetch_add(&s->total_ns, duration, __ATOMIC_RELAXED);
        uint64_t max = __atomic_load_n(&s->max_ns, __ATOMIC_RELAXED);
        while (duration > max &&
               !__atomic_compare_exchange_n(&s->max_ns, &max, duration, 1,
                                            __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
    }
    __atomic_fetch_add(&s->count, 1, __ATOMIC_RELAXED);
}

#endif
