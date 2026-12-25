#ifndef INIX_SURFACE_LOCK_H
#define INIX_SURFACE_LOCK_H

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <sys/sysctl.h>
#endif

_Static_assert(ATOMIC_LLONG_LOCK_FREE == 2, "surface locks must work across mappings");

typedef _Atomic unsigned long long inix_surface_lock_word;

// The lower 23 bits hold the PID. Darwin and dxrun PIDs fit this field.
#define INIX_SURFACE_WRITE (1u << 23)
#define INIX_SURFACE_PID_MASK (INIX_SURFACE_WRITE - 1)
#define INIX_SURFACE_GENERATION_SHIFT 24
#define INIX_SURFACE_INVALID 1  // Also the value left by an older abandoned lock.

enum inix_surface_lock_result {
    INIX_SURFACE_LOCKED,
    INIX_SURFACE_BUSY,
    INIX_SURFACE_INCOMPLETE,
};

static inline bool inix_surface_linux_identity(pid_t pid, uint64_t *ticks, bool *dead)
{
    char path[64], stat[2048];
    // Use the task entry because qemu-user can synthesise /proc/PID/stat.
    snprintf(path, sizeof path, "/proc/%d/task/%d/stat", (int)pid, (int)pid);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return false;
    ssize_t size = read(fd, stat, sizeof stat - 1);
    close(fd);
    if (size <= 0) return false;
    stat[size] = '\0';

    // The process name can contain spaces and closing parentheses.
    const char *name_end = strrchr(stat, ')');
    if (!name_end || name_end[1] != ' ' || !name_end[2]) return false;
    const char *field = name_end + 2;
    char state = *field;
    unsigned long threads = 0;
    for (int number = 3; number < 22; number++) {
        if (number == 20) threads = strtoul(field, NULL, 10);
        field = strchr(field, ' ');
        if (!field) return false;
        field++;
    }
    char *end;
    uint64_t start = strtoull(field, &end, 10);
    if (end == field || *end != ' ') return false;
    *ticks = start;
    // A leader that called pthread_exit can be a zombie while its threads still run.
    *dead = (state == 'Z' || state == 'X') && threads == 1;
    return true;
}

static inline uint64_t inix_surface_process_generation(pid_t pid, bool *dead)
{
    *dead = false;
    uint64_t ticks;
    if (inix_surface_linux_identity(pid, &ticks, dead)) {
        // Reserve zero for an unavailable generation. Boot time is not part of the identity.
        const uint64_t mask = (UINT64_C(1) << (64 - INIX_SURFACE_GENERATION_SHIFT)) - 1;
        return (ticks % mask) + 1;
    }
#ifdef __APPLE__
    int mib[] = {CTL_KERN, KERN_PROC, KERN_PROC_PID, pid};
    struct kinfo_proc process;
    size_t size = sizeof process;
    // Use kern.proc.pid for zombie status when procfs is unavailable.
    if (sysctl(mib, 4, &process, &size, NULL, 0) == 0 && size == sizeof process) {
        *dead = process.kp_proc.p_stat == SZOMB;
        return 0;
    }
#endif
    *dead = kill(pid, 0) == -1 && errno == ESRCH;
    return 0;
}

static inline unsigned long long inix_surface_owner(void)
{
    static _Atomic unsigned long long cached;
    unsigned pid = (unsigned)getpid();
    unsigned owner_pid = pid + 1;  // Reserve state 1 for an invalid surface.
    unsigned long long owner = atomic_load_explicit(&cached, memory_order_relaxed);
    if ((owner & INIX_SURFACE_PID_MASK) != owner_pid) {
        bool dead;
        owner = (inix_surface_process_generation((pid_t)pid, &dead) <<
                 INIX_SURFACE_GENERATION_SHIFT) | owner_pid;
        atomic_store_explicit(&cached, owner, memory_order_relaxed);
    }
    return owner;
}

static inline bool inix_surface_owner_exited(unsigned long long state, unsigned long long self)
{
    if ((state & ~((unsigned long long)INIX_SURFACE_WRITE)) == self) return false;
    bool dead;
    pid_t pid = (pid_t)(state & INIX_SURFACE_PID_MASK) - 1;
    uint64_t generation = inix_surface_process_generation(pid, &dead);
    uint64_t stored = state >> INIX_SURFACE_GENERATION_SHIFT;
    return dead || (generation && stored && generation != stored);
}

static inline enum inix_surface_lock_result inix_surface_lock(inix_surface_lock_word *lock,
                                                             bool read_only, bool avoid_wait,
                                                             void *pixels, size_t size)
{
    unsigned long long self = inix_surface_owner();
    unsigned long long owner = read_only ? self : self | INIX_SURFACE_WRITE;
    const struct timespec pause = { .tv_nsec = 1000000 };
    for (unsigned attempt = 0; attempt < 1000; attempt++) {
        unsigned long long state = atomic_load_explicit(lock, memory_order_acquire);
        bool invalid = state == INIX_SURFACE_INVALID;
        if (!state || invalid || inix_surface_owner_exited(state, self)) {
            invalid = invalid || (state & INIX_SURFACE_WRITE);
            // Capture keeps its previous frame until a writer completes a new one.
            if (invalid && read_only) return INIX_SURFACE_INCOMPLETE;
            if (atomic_compare_exchange_strong_explicit(lock, &state, owner,
                                                        memory_order_acq_rel, memory_order_acquire)) {
                // Remove partial pixels before the next writer starts.
                if (invalid && size) memset(pixels, 0, size);
                return INIX_SURFACE_LOCKED;
            }
        }
        if (avoid_wait) break;
        nanosleep(&pause, NULL);
    }
    return INIX_SURFACE_BUSY;
}

static inline void inix_surface_unlock(inix_surface_lock_word *lock)
{
    atomic_store_explicit(lock, 0, memory_order_release);
}

#endif
