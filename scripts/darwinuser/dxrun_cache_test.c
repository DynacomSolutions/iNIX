/* 14.806: host unit test for dxrun/cache.c file-backed length clamping on non-16 KiB-aligned Mach-O mappings. */
#define _GNU_SOURCE
#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

/* Provide dx.h types and syscall shims so dxrun/cache.c can be compiled and executed directly on the host. */
#define DX_H
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int8_t i8;
typedef int16_t i16;
typedef int32_t i32;
typedef int64_t i64;

#define L_AT_FDCWD AT_FDCWD
#define L_O_WRONLY O_WRONLY
#define L_O_CREAT O_CREAT
#define L_O_EXCL O_EXCL
#define L_O_DIRECTORY O_DIRECTORY
#define L_O_CLOEXEC O_CLOEXEC
#define L_MAP_PRIVATE MAP_PRIVATE
#define L_MAP_FIXED MAP_FIXED

enum {
    L_openat = 1,
    L_close,
    L_fstat,
    L_newfstatat,
    L_pread64,
    L_pwrite64,
    L_mkdirat,
    L_renameat,
    L_unlinkat,
    L_utimensat,
    L_mmap,
    L_lseek,
    L_getdents64,
    L_clock_gettime,
    L_getpid,
};

struct l_timespec { int64_t tv_sec, tv_nsec; };
#include "dxrun/timebase.h"
struct l_stat {
    u64 st_dev, st_ino;
    u32 st_mode, st_nlink, st_uid, st_gid;
    u64 st_rdev;
    i64 st_size;
    struct l_timespec st_mtim, st_ctim;
};

static struct {
    int pac;
    int nopatch;
    int patch_check;
    u32 host_cntfrq;
} dx;

static void copy_stat(struct l_stat *dst, const struct stat *src)
{
    memset(dst, 0, sizeof *dst);
    dst->st_dev = (u64)src->st_dev;
    dst->st_ino = (u64)src->st_ino;
    dst->st_mode = (u32)src->st_mode;
    dst->st_nlink = (u32)src->st_nlink;
    dst->st_uid = (u32)src->st_uid;
    dst->st_gid = (u32)src->st_gid;
    dst->st_rdev = (u64)src->st_rdev;
    dst->st_size = (i64)src->st_size;
    dst->st_mtim.tv_sec = src->st_mtim.tv_sec;
    dst->st_mtim.tv_nsec = src->st_mtim.tv_nsec;
    dst->st_ctim.tv_sec = src->st_ctim.tv_sec;
    dst->st_ctim.tv_nsec = src->st_ctim.tv_nsec;
}

static __attribute__((noinline)) long lsys(long n, long a, long b, long c, long d, long e, long f)
{
    long r = -ENOSYS;
    switch (n) {
    case L_openat:
        r = openat((int)a, (const char *)b, (int)c, (mode_t)d);
        return r < 0 ? -errno : r;
    case L_close:
        r = close((int)a);
        return r < 0 ? -errno : r;
    case L_fstat: {
        struct stat st;
        if (fstat((int)a, &st) < 0) return -errno;
        copy_stat((struct l_stat *)b, &st);
        return 0;
    }
    case L_newfstatat: {
        struct stat st;
        if (fstatat((int)a, (const char *)b, &st, (int)d) < 0) return -errno;
        copy_stat((struct l_stat *)c, &st);
        return 0;
    }
    case L_pread64:
        r = pread((int)a, (void *)b, (size_t)c, (off_t)d);
        return r < 0 ? -errno : r;
    case L_pwrite64:
        r = pwrite((int)a, (const void *)b, (size_t)c, (off_t)d);
        return r < 0 ? -errno : r;
    case L_mkdirat:
        r = mkdirat((int)a, (const char *)b, (mode_t)c);
        return r < 0 ? -errno : r;
    case L_renameat:
        r = renameat((int)a, (const char *)b, (int)c, (const char *)d);
        return r < 0 ? -errno : r;
    case L_unlinkat:
        r = unlinkat((int)a, (const char *)b, (int)c);
        return r < 0 ? -errno : r;
    case L_utimensat:
        r = futimens((int)a, NULL);
        return r < 0 ? -errno : r;
    case L_mmap: {
        void *p = mmap((void *)a, (size_t)b, (int)c, (int)d, (int)e, (off_t)f);
        return p == MAP_FAILED ? -errno : (long)p;
    }
    case L_lseek:
        r = lseek((int)a, (off_t)b, (int)c);
        return r < 0 ? -errno : r;
    case L_getdents64:
        r = syscall(SYS_getdents64, (int)a, (void *)b, (size_t)c);
        return r < 0 ? -errno : r;
    case L_clock_gettime: {
        struct timespec ts;
        if (clock_gettime((clockid_t)a, &ts) < 0) return -errno;
        struct l_timespec *out = (struct l_timespec *)b;
        out->tv_sec = ts.tv_sec;
        out->tv_nsec = ts.tv_nsec;
        return 0;
    }
    case L_getpid:
        return (long)getpid();
    default:
        return -ENOSYS;
    }
}

#define lsys0(n) lsys(n, 0, 0, 0, 0, 0, 0)
#define lsys1(n, a) lsys(n, (long)(a), 0, 0, 0, 0, 0)
#define lsys2(n, a, b) lsys(n, (long)(a), (long)(b), 0, 0, 0, 0)
#define lsys3(n, a, b, c) lsys(n, (long)(a), (long)(b), (long)(c), 0, 0, 0)
#define lsys4(n, a, b, c, d) lsys(n, (long)(a), (long)(b), (long)(c), (long)(d), 0, 0)
#define lsys6(n, a, b, c, d, e, f) lsys(n, (long)(a), (long)(b), (long)(c), (long)(d), (long)(e), (long)(f))

static void *dx_alloc(size_t n) { void *p = calloc(1, n ? n : 1); assert(p != NULL); return p; }
static void dx_free(void *p) { free(p); }
static size_t dx_strlcpy(char *dst, const char *src, size_t n)
{
    size_t l = strlen(src);
    if (n) {
        size_t c = l < n - 1 ? l : n - 1;
        memcpy(dst, src, c);
        dst[c] = 0;
    }
    return l;
}
static int dx_snprintf(char *buf, size_t n, const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    int r = vsnprintf(buf, n, fmt, ap);
    va_end(ap);
    return r;
}
static u64 dx_strtoul(const char *s, int base) { return (u64)strtoull(s, NULL, base); }
const char *dx_getenv_host(char **envp, const char *k)
{
    size_t l = strlen(k);
    for (; *envp; envp++) if (!strncmp(*envp, k, l) && (*envp)[l] == '=') return *envp + l + 1;
    return NULL;
}

#include "dxrun/sha.c"
#include "dxrun/cache.c"

static int write_macho_file(const char *path, size_t size)
{
    int fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0644);
    assert(fd >= 0);
    u8 *buf = calloc(1, size);
    assert(buf != NULL);
    /* Put Mach-O 64 magic at offset 0 and deterministic bytes across the file. */
    u32 magic = 0xfeedfacfu;
    memcpy(buf, &magic, sizeof magic);
    for (size_t i = 4; i < size; i++) buf[i] = (u8)((i * 37u + 11u) & 0xffu);
    ssize_t w = pwrite(fd, buf, size, 0);
    assert(w == (ssize_t)size);
    free(buf);
    struct timespec ts[2] = { { 1700000000, 123456789 }, { 1700000000, 123456789 } };
    assert(futimens(fd, ts) == 0);
    return fd;
}

static void check_non_16k_aligned_file(const char *dir, const char *name, size_t fsize, size_t patch_off)
{
    char path[1024];
    snprintf(path, sizeof path, "%s/%s", dir, name);
    int fd = write_macho_file(path, fsize);

    /* Simulate do_mmap() rounding rlen up to 16 KiB and guarding tail pages [a4, rlen) with PROT_NONE. */
    size_t rlen = (fsize + 0x3ffful) & ~0x3ffful;
    size_t a4 = (fsize + 0xffful) & ~0xffful;
    assert(rlen > a4);

    void *m1 = mmap(NULL, rlen, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
    assert(m1 != MAP_FAILED);
    assert(mprotect((u8 *)m1 + a4, rlen - a4, PROT_NONE) == 0);

    /* First run: cache miss, patch two locations (page 0 and last page), then store. */
    u64 hits_before = dx_pcache_hits;
    assert(dx_pcache_map(fd, 0, rlen, (u64)m1) == 0);
    assert(dx_pcache_hits == hits_before);
    ((u8 *)m1)[0x100] ^= 0x5au;
    ((u8 *)m1)[patch_off] ^= 0xa5u;
    u8 want0 = ((u8 *)m1)[0x100];
    u8 want_last = ((u8 *)m1)[patch_off];
    dx_pcache_store(fd, 0, rlen, (u64)m1);

    /* Second run: fresh mapping with guarded tail pages must hit the cache and restore both patches. */
    void *m2 = mmap(NULL, rlen, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
    assert(m2 != MAP_FAILED);
    assert(mprotect((u8 *)m2 + a4, rlen - a4, PROT_NONE) == 0);
    assert(((u8 *)m2)[0x100] != want0);
    assert(((u8 *)m2)[patch_off] != want_last);
    /* The same segment can move between a 24 MHz host and a machine
     * that needs counter traps. Only equal patch modes share entries. */
    dx.host_cntfrq = DX_MACH_HZ;
    assert(dx_pcache_map(fd, 0, rlen, (u64)m2) == 0);
    dx.host_cntfrq = 62500000;
    assert(dx_pcache_map(fd, 0, rlen, (u64)m2) == 1);
    assert(dx_pcache_hits == hits_before + 1);
    assert(((u8 *)m2)[0x100] == want0);
    assert(((u8 *)m2)[patch_off] == want_last);
    /* Remainder of final partial 4 KiB page (if any) must stay zeroed. */
    for (size_t i = fsize; i < a4; i++) assert(((u8 *)m2)[i] == 0);

    assert(munmap(m2, rlen) == 0);
    assert(munmap(m1, rlen) == 0);
    close(fd);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    char cache_dir[1024], env_dir[1100];
    snprintf(cache_dir, sizeof cache_dir, "%s/cache", argv[1]);
    snprintf(env_dir, sizeof env_dir, "DXRUN_CACHE_DIR=%s", cache_dir);
    char *envp[] = { env_dir, "DXRUN_CACHE_MIN=262144", NULL };
    dx_pcache_env(envp);
    assert(pc_state == 1);

    /* 4 KiB-aligned but non-16 KiB-aligned dylib: 65 * 4 KiB = 266240 (rlen = 278528). */
    check_non_16k_aligned_file(argv[1], "dylib_4k.dylib", 65 * 4096, 64 * 4096 + 128);

    /* Unaligned dylib size: 65 * 4 KiB + 660 = 266900 (rlen = 278528), patch in final partial 4 KiB page. */
    check_non_16k_aligned_file(argv[1], "dylib_unaligned.dylib", 65 * 4096 + 660, 65 * 4096 + 64);

    /* File smaller than pc_min (262144) even though 16 KiB-rounded rlen == 262144: must not cache. */
    {
        char path[1024];
        snprintf(path, sizeof path, "%s/small.dylib", argv[1]);
        size_t fsize = 250000;
        size_t rlen = (fsize + 0x3ffful) & ~0x3ffful;
        assert(rlen == 262144);
        int fd = write_macho_file(path, fsize);
        void *m = mmap(NULL, rlen, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
        assert(m != MAP_FAILED);
        assert(dx_pcache_map(fd, 0, rlen, (u64)m) == 0);
        ((u8 *)m)[0x100] ^= 0xffu;
        dx_pcache_store(fd, 0, rlen, (u64)m);
        assert(dx_pcache_map(fd, 0, rlen, (u64)m) == 0);
        assert(munmap(m, rlen) == 0);
        close(fd);
    }

    printf("dxrun_cache_test: ok (non-16k aligned + unaligned + min-size clamp ok)\n");
    return 0;
}
