/* 15.815: cgroup v2 CPU/memory limit parsing and DXRUN_NCPU override for dx.ncpu / dx.memsize.
 * Standalone header so host unit tests (cgroup815_test.c) can test every parser and clamp path. */
#ifndef DX_CGROUP_H
#define DX_CGROUP_H

#include <stddef.h>
#include <stdint.h>

static int dx_cg_parse_u64(const char *s, size_t len, size_t *pos, uint64_t *out) {
    size_t i = pos ? *pos : 0;
    while (i < len && (s[i] == ' ' || s[i] == '\t')) i++;
    if (i >= len || s[i] < '0' || s[i] > '9') return 0;
    uint64_t v = 0;
    while (i < len && s[i] >= '0' && s[i] <= '9') {
        uint64_t d = (uint64_t)(s[i] - '0');
        if (v > (UINT64_MAX - d) / 10) return 0;
        v = v * 10 + d;
        i++;
    }
    *out = v;
    if (pos) *pos = i;
    return 1;
}

/* Parse /sys/fs/cgroup/cpu.max ("<quota> <period>" or "max <period>").
 * Returns ceiling(quota / period) clamped to [1, 64], or 0 when uncapped or invalid. */
static int dx_parse_cpu_max(const char *buf, size_t len) {
    size_t pos = 0;
    while (pos < len && (buf[pos] == ' ' || buf[pos] == '\t')) pos++;
    if (pos + 3 <= len && buf[pos] == 'm' && buf[pos + 1] == 'a' && buf[pos + 2] == 'x') return 0;
    uint64_t quota = 0, period = 0;
    if (!dx_cg_parse_u64(buf, len, &pos, &quota) || quota == 0) return 0;
    if (!dx_cg_parse_u64(buf, len, &pos, &period) || period == 0) return 0;
    uint64_t n = (quota - 1) / period + 1;
    if (n < 1) n = 1;
    if (n > 64) n = 64;
    return (int)n;
}

/* Parse /sys/fs/cgroup/memory.max ("<bytes>" or "max").
 * Returns bytes when capped, or 0 when uncapped or invalid. */
static uint64_t dx_parse_mem_max(const char *buf, size_t len) {
    size_t pos = 0;
    while (pos < len && (buf[pos] == ' ' || buf[pos] == '\t')) pos++;
    if (pos + 3 <= len && buf[pos] == 'm' && buf[pos + 1] == 'a' && buf[pos + 2] == 'x') return 0;
    uint64_t bytes = 0;
    if (!dx_cg_parse_u64(buf, len, &pos, &bytes) || bytes == 0) return 0;
    while (pos < len && (buf[pos] == ' ' || buf[pos] == '\t' || buf[pos] == '\n' || buf[pos] == '\r')) pos++;
    if (pos != len) return 0;
    return bytes;
}

/* Parse DXRUN_NCPU env value. Returns [1, 64], or 0 when unset/invalid. */
static int dx_parse_ncpu_env(const char *s) {
    if (!s || !s[0]) return 0;
    size_t len = 0;
    while (s[len]) len++;
    size_t pos = 0;
    uint64_t v = 0;
    if (!dx_cg_parse_u64(s, len, &pos, &v) || v == 0) return 0;
    if (pos != len) return 0;
    if (v > 64) v = 64;
    return (int)v;
}

/* 14.806: Parse DXRUN_NICE env value. Returns [1, 19], or 0 when unset/invalid/non-positive. */
static int dx_parse_nice_env(const char *s) {
    if (!s || !s[0]) return 0;
    size_t len = 0;
    while (s[len]) len++;
    size_t pos = 0;
    uint64_t v = 0;
    if (!dx_cg_parse_u64(s, len, &pos, &v) || v == 0) return 0;
    if (pos != len) return 0;
    if (v > 19) v = 19;
    return (int)v;
}

/* 14.806 Pass 11: Pick a single CPU index from affinity mask `cpus[0..nwords-1]` for DXRUN_CPU_PIN.
 * Accepts "last" (highest set bit) or a non-negative decimal slot index N (N % popcount-th set bit).
 * Returns -1 on invalid/empty/single-CPU mask so single-CPU machines remain a no-op. */
static int dx_pick_cpu_pin(const uint64_t *cpus, size_t nwords, const char *spec) {
    if (!cpus || !nwords || !spec || !spec[0]) return -1;
    int pop = 0;
    for (size_t w = 0; w < nwords; w++) pop += __builtin_popcountll(cpus[w]);
    if (pop <= 1) return -1;
    if (spec[0] == 'l' && spec[1] == 'a' && spec[2] == 's' && spec[3] == 't' && spec[4] == '\0') {
        for (size_t w = nwords; w > 0; w--) {
            uint64_t bits = cpus[w - 1];
            if (bits) return (int)((w - 1) * 64 + (size_t)(63 - __builtin_clzll(bits)));
        }
        return -1;
    }
    size_t len = 0;
    while (spec[len]) len++;
    if (spec[0] < '0' || spec[0] > '9') return -1;
    size_t pos = 0;
    uint64_t slot = 0;
    if (!dx_cg_parse_u64(spec, len, &pos, &slot) || pos != len) return -1;
    uint64_t target = slot % (uint64_t)pop;
    uint64_t seen = 0;
    for (size_t w = 0; w < nwords; w++) {
        uint64_t bits = cpus[w];
        while (bits) {
            int b = __builtin_ctzll(bits);
            if (seen == target) return (int)(w * 64 + (size_t)b);
            seen++;
            bits &= bits - 1;
        }
    }
    return -1;
}

static int dx_effective_ncpu(int affinity_ncpu, int cgroup_ncpu, int env_ncpu) {
    if (env_ncpu > 0) {
        if (env_ncpu > 64) env_ncpu = 64;
        return env_ncpu;
    }
    int n = affinity_ncpu;
    if (n <= 0) n = 1;
    if (n > 64) n = 64;
    if (cgroup_ncpu > 0 && cgroup_ncpu < n) n = cgroup_ncpu;
    return n;
}

#define DX_MIN_MEMSIZE (64ULL << 20)

static uint64_t dx_effective_memsize(uint64_t host_mem, uint64_t cgroup_mem) {
    uint64_t m = host_mem ? host_mem : (8ull << 30);
    if (cgroup_mem > 0 && cgroup_mem < m) m = cgroup_mem;
    if (m < DX_MIN_MEMSIZE) m = DX_MIN_MEMSIZE;
    return m;
}

#endif
