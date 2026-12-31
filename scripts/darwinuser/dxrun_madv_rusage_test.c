/* Regression test for mo-q05gah:
 * 1. Darwin MADV_DONTNEED (4) maps to Linux MADV_COLD (20) so anonymous memory
 *    keeps its exact bytes instead of being discarded/zeroed by Linux MADV_DONTNEED.
 * 2. getrusage ru_maxrss converts Linux kilobytes to Darwin bytes (x1024) with
 *    signed 64-bit overflow saturation. */
#define _GNU_SOURCE
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <unistd.h>

#include "dxrun/madvise.h"
#include "dxrun/rusage.h"

enum {
    D_MADV_NORMAL = 0,
    D_MADV_RANDOM = 1,
    D_MADV_SEQUENTIAL = 2,
    D_MADV_WILLNEED = 3,
    D_MADV_DONTNEED = 4,
    D_MADV_FREE = 5,
    D_MADV_FREE_REUSABLE = 7,
    D_MADV_FREE_REUSE = 8,
    D_MADV_CAN_REUSE = 9,
    D_MADV_ZERO = 11,
};

static int darwin_madvise_dontneed_compat(void *addr, size_t len)
{
    int ladv = dx_madvise_linux_advice(D_MADV_DONTNEED);
    assert(ladv == DX_LINUX_MADV_COLD);
    return madvise(addr, len, ladv);
}

static void test_madvise_mapping_and_preserve(void)
{
    assert(dx_madvise_linux_advice(D_MADV_DONTNEED) == DX_LINUX_MADV_COLD);
    assert(dx_madvise_linux_advice(D_MADV_FREE) == DX_LINUX_MADV_DONTNEED);
    assert(dx_madvise_linux_advice(D_MADV_FREE_REUSABLE) == DX_LINUX_MADV_DONTNEED);
    assert(dx_madvise_linux_advice(D_MADV_NORMAL) == 0);
    assert(dx_madvise_linux_advice(D_MADV_RANDOM) == 0);
    assert(dx_madvise_linux_advice(D_MADV_SEQUENTIAL) == 0);
    assert(dx_madvise_linux_advice(D_MADV_WILLNEED) == 0);
    assert(dx_madvise_linux_advice(D_MADV_FREE_REUSE) == 0);
    assert(dx_madvise_linux_advice(D_MADV_CAN_REUSE) == 0);
    assert(dx_madvise_linux_advice(D_MADV_ZERO) == 0);

    size_t page = (size_t)sysconf(_SC_PAGESIZE);
    size_t len = page * 4;
    unsigned char *buf = mmap(NULL, len, PROT_READ | PROT_WRITE,
                              MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    assert(buf != MAP_FAILED);

    for (size_t i = 0; i < len; i++) {
        buf[i] = (unsigned char)((i * 131u + 0x5au) & 0xffu);
    }

    assert(darwin_madvise_dontneed_compat(buf, len) == 0);

    for (size_t i = 0; i < len; i++) {
        unsigned char expected = (unsigned char)((i * 131u + 0x5au) & 0xffu);
        assert(buf[i] == expected);
    }

    /* Unaligned address must still return EINVAL rather than being swallowed. */
    errno = 0;
    assert(darwin_madvise_dontneed_compat(buf + 1, page) == -1 && errno == EINVAL);

    assert(munmap(buf, len) == 0);
}

static void test_rusage_conversion(void)
{
    assert(sizeof(struct rusage) == 144);
    assert(offsetof(struct rusage, ru_maxrss) == DX_RUSAGE_MAXRSS_OFFSET);

    const long long int64_max = 0x7fffffffffffffffLL;
    const long long max_kb = int64_max / 1024LL;

    assert(dx_rusage_kb_to_bytes(0) == 0);
    assert(dx_rusage_kb_to_bytes(-1) == -1);
    assert(dx_rusage_kb_to_bytes(1) == 1024LL);
    assert(dx_rusage_kb_to_bytes(12345) == 12345LL * 1024LL);
    assert(dx_rusage_kb_to_bytes(max_kb) == max_kb * 1024LL);
    assert(dx_rusage_kb_to_bytes(max_kb + 1) == int64_max);
    assert(dx_rusage_kb_to_bytes(int64_max) == int64_max);

    /* Verify surrounding bytes in struct rusage are untouched. */
    unsigned char raw[144];
    for (size_t i = 0; i < sizeof raw; i++) {
        raw[i] = (unsigned char)(i + 1u);
    }
    long long kb = 4096;
    memcpy(raw + DX_RUSAGE_MAXRSS_OFFSET, &kb, sizeof kb);
    dx_rusage_linux_to_darwin(raw);
    long long bytes = 0;
    memcpy(&bytes, raw + DX_RUSAGE_MAXRSS_OFFSET, sizeof bytes);
    assert(bytes == 4096LL * 1024LL);
    for (size_t i = 0; i < sizeof raw; i++) {
        if (i >= DX_RUSAGE_MAXRSS_OFFSET && i < DX_RUSAGE_MAXRSS_OFFSET + 8)
            continue;
        assert(raw[i] == (unsigned char)(i + 1u));
    }

    /* Live getrusage(RUSAGE_SELF) check. */
    struct rusage ru;
    memset(&ru, 0, sizeof ru);
    assert(getrusage(RUSAGE_SELF, &ru) == 0);
    long long orig_kb = (long long)ru.ru_maxrss;
    assert(orig_kb > 0);
    dx_rusage_linux_to_darwin(&ru);
    assert((long long)ru.ru_maxrss == dx_rusage_kb_to_bytes(orig_kb));
}

int main(void)
{
    test_madvise_mapping_and_preserve();
    test_rusage_conversion();
    puts("dxrun_madv_rusage_test: ok (MADV_DONTNEED->MADV_COLD preserves anon bytes, getrusage ru_maxrss KB->bytes)");
    return 0;
}
