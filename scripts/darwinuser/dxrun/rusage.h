#ifndef DXRUN_RUSAGE_H
#define DXRUN_RUSAGE_H

/* Convert Linux struct rusage ru_maxrss (kilobytes) to Darwin struct rusage
 * ru_maxrss (bytes) with signed 64-bit overflow saturation. Both Linux and
 * Darwin arm64 LP64 place ru_maxrss (64-bit signed long) at byte offset 32. */
#define DX_RUSAGE_MAXRSS_OFFSET 32

static inline long long dx_rusage_kb_to_bytes(long long kb)
{
    const long long max_kb = 0x7fffffffffffffffLL / 1024LL;
    if (kb <= 0)
        return kb;
    if (kb > max_kb)
        return 0x7fffffffffffffffLL;
    return kb * 1024LL;
}

static inline void dx_rusage_linux_to_darwin(void *buf)
{
    long long maxrss = 0;
    unsigned char *p = (unsigned char *)buf + DX_RUSAGE_MAXRSS_OFFSET;
    __builtin_memcpy(&maxrss, p, sizeof maxrss);
    maxrss = dx_rusage_kb_to_bytes(maxrss);
    __builtin_memcpy(p, &maxrss, sizeof maxrss);
}

#endif
