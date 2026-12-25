#ifndef INIX_SURFACE_COMPLETION_H
#define INIX_SURFACE_COMPLETION_H

#include "surface_lock.h"

// Use the top eight bits for the number of queued writes from the owner process.
// The rest holds the PID, 31 bits of process generation and two failure flags.
#define INIX_METAL_WRITE_COUNT_SHIFT 56
#define INIX_METAL_WRITE_COUNT (UINT64_C(1) << INIX_METAL_WRITE_COUNT_SHIFT)
#define INIX_METAL_WRITE_FAILED (INIX_METAL_WRITE_COUNT >> 1)
#define INIX_METAL_WRITE_TAINTED INIX_SURFACE_WRITE
#define INIX_METAL_WRITE_OWNER ((INIX_METAL_WRITE_FAILED - 1) & ~((uint64_t)INIX_METAL_WRITE_TAINTED))
#define INIX_METAL_WRITE_TIMEOUT_MS 1000

static inline bool inix_metal_writer_exited(uint64_t state, uint64_t self)
{
    state &= INIX_METAL_WRITE_OWNER;
    if (state == self) return false;
    bool dead;
    pid_t pid = (pid_t)(state & INIX_SURFACE_PID_MASK) - 1;
    uint32_t mask = INIX_METAL_WRITE_OWNER >> INIX_SURFACE_GENERATION_SHIFT;
    uint32_t generation = (uint32_t)inix_surface_process_generation(pid, &dead) & mask;
    uint32_t stored = (uint32_t)(state >> INIX_SURFACE_GENERATION_SHIFT);
    return dead || (generation && stored && generation != stored);
}

static inline uint64_t inix_surface_monotonic_ms(void)
{
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return UINT64_MAX;
    return (uint64_t)now.tv_sec * 1000 + (uint64_t)now.tv_nsec / 1000000;
}

static inline bool inix_surface_completion_pause(uint64_t start, unsigned timeout_ms)
{
    uint64_t now = inix_surface_monotonic_ms();
    if (now == UINT64_MAX || start == UINT64_MAX || now - start >= timeout_ms) return false;
    const struct timespec pause = { .tv_nsec = 1000000 };
    nanosleep(&pause, NULL);
    return true;
}

static inline bool inix_metal_write_begin(inix_surface_lock_word *completion)
{
    const uint64_t self = inix_surface_owner() & INIX_METAL_WRITE_OWNER;
    const uint64_t start = inix_surface_monotonic_ms();
    do {
        unsigned long long state = atomic_load_explicit(completion, memory_order_acquire);
        uint64_t next;
        if (state < INIX_METAL_WRITE_COUNT || inix_metal_writer_exited(state, self)) {
            next = self | INIX_METAL_WRITE_COUNT;
            if (state) next |= INIX_METAL_WRITE_TAINTED;
        } else {
            if ((state & INIX_METAL_WRITE_OWNER) != self ||
                state >> INIX_METAL_WRITE_COUNT_SHIFT == UINT8_MAX) continue;
            next = state + INIX_METAL_WRITE_COUNT;
        }
        if (atomic_compare_exchange_strong_explicit(completion, &state, next,
                                                    memory_order_acq_rel, memory_order_acquire))
            return true;
    } while (inix_surface_completion_pause(start, INIX_METAL_WRITE_TIMEOUT_MS));
    // A rejected submission must also leave the surface unavailable to capture.
    unsigned long long state = atomic_load_explicit(completion, memory_order_acquire);
    for (;;) {
        uint64_t next = state < INIX_METAL_WRITE_COUNT ? INIX_SURFACE_INVALID : state | INIX_METAL_WRITE_FAILED;
        if (atomic_compare_exchange_weak_explicit(completion, &state, next,
                                                  memory_order_acq_rel, memory_order_acquire))
            return false;
    }
}

static inline void inix_metal_write_end(inix_surface_lock_word *completion, bool complete)
{
    unsigned long long state = atomic_load_explicit(completion, memory_order_acquire);
    for (;;) {
        uint64_t next = state - INIX_METAL_WRITE_COUNT;
        if (!complete) next |= INIX_METAL_WRITE_FAILED;
        if (next < INIX_METAL_WRITE_COUNT)
            next = next & (INIX_METAL_WRITE_TAINTED | INIX_METAL_WRITE_FAILED) ? INIX_SURFACE_INVALID : 0;
        if (atomic_compare_exchange_weak_explicit(completion, &state, next,
                                                  memory_order_acq_rel, memory_order_acquire))
            return;
    }
}

// A full replacement can repair inherited damage. Keep failures from the
// current batch until all of its reservations have finished.
static inline void inix_metal_write_rebuilt(inix_surface_lock_word *completion)
{
    atomic_fetch_and_explicit(completion, ~((uint64_t)INIX_METAL_WRITE_TAINTED), memory_order_acq_rel);
}

static inline enum inix_surface_lock_result inix_metal_completion(inix_surface_lock_word *completion)
{
    uint64_t state = atomic_load_explicit(completion, memory_order_acquire);
    if (state == 0) return INIX_SURFACE_LOCKED;
    if (state == INIX_SURFACE_INVALID ||
        inix_metal_writer_exited(state, inix_surface_owner() & INIX_METAL_WRITE_OWNER))
        return INIX_SURFACE_INCOMPLETE;
    return INIX_SURFACE_BUSY;
}

static inline enum inix_surface_lock_result inix_surface_capture_lock(inix_surface_lock_word *pixels,
                                                                     inix_surface_lock_word *completion,
                                                                     unsigned timeout_ms)
{
    const uint64_t start = inix_surface_monotonic_ms();
    do {
        enum inix_surface_lock_result result = inix_metal_completion(completion);
        if (result == INIX_SURFACE_LOCKED) {
            enum inix_surface_lock_result pixel_result = inix_surface_lock(pixels, true, true, NULL, 0);
            if (pixel_result == INIX_SURFACE_INCOMPLETE) return pixel_result;
            // Check for commits that registered during the pixel lock attempt.
            result = inix_metal_completion(completion);
            if (result == INIX_SURFACE_LOCKED) return pixel_result;
            if (pixel_result == INIX_SURFACE_LOCKED) inix_surface_unlock(pixels);
        }
        if (result == INIX_SURFACE_INCOMPLETE) return result;
    } while (inix_surface_completion_pause(start, timeout_ms));
    return INIX_SURFACE_BUSY;
}

#endif
