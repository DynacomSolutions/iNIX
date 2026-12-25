/* Darwin address space placement. XNU places a mapping without a fixed address at the first free range at or
 * above the hint, growing upwards from low memory; Linux places it top-down near 128 TiB. Darwin code depends on
 * the XNU behaviour: xzone malloc keeps a page table for the first 64 GiB and expects its data allocations there.
 * dxrun therefore chooses the address itself and maps with MAP_FIXED_NOREPLACE. */
#include "dx.h"

#define VA_LOW 0x300000000ul        /* above the main executable and the shared cache */
#define VA_HIGH 0x7fc000000000ul
static u64 cursor = VA_LOW;
DX_LOCK(valock);
void dx_va_atfork(int take) { if (take) dx_lock(&valock); else dx_unlock(&valock); } /* 10.INIX-827 */

/* 14.806: small lock-protected cache of recently unmapped ranges (valock held) so repeated
 * mach_vm_allocate / mach_vm_deallocate cycles reuse freed gaps without parsing /proc/self/maps. */
#define VA_FREE_MAX 64
struct va_free { u64 start; u64 end; };
static struct va_free va_free[VA_FREE_MAX];
static int va_nfree;

static void va_free_retract_cursor(void)
{
    int progress = 1;
    while (progress) {
        progress = 0;
        for (int i = 0; i < va_nfree; i++) {
            if (va_free[i].end == cursor && va_free[i].start >= VA_LOW) {
                cursor = va_free[i].start;
                va_free[i] = va_free[--va_nfree];
                progress = 1;
                break;
            }
        }
    }
}

/* mo-jd0wzg: only a range below the cursor is a gap: dxrun handed it out. Linux places other memory itself (out-of-line data of a Mach
 * message, a thread's stack), top-down near 128 TiB, which is below VA_HIGH in about 3 of 4 processes. When the program freed such a range,
 * the cache kept it and later allocations went there, between qemu's own mappings. qemu hides those from /proc/self/maps, so first_gap
 * offered occupied addresses until dx_va_map gave up: vm_allocate failed, and dyld aborted backboardd ("(kr == KERN_SUCCESS)",
 * Diagnostics.cpp:147) in the vo789 and xcuitest787-tvos lanes */
static void va_free_add(u64 a, u64 size)
{
    if (!size || a < VA_LOW || a + size < a || a + size > cursor) return;
    u64 end = a + size;
    if (end == cursor) {
        cursor = a;
        va_free_retract_cursor();
        return;
    }
    int merged = -1;
    for (int i = 0; i < va_nfree; ) {
        if (va_free[i].end >= a && va_free[i].start <= end) {
            if (va_free[i].start < a) a = va_free[i].start;
            if (va_free[i].end > end) end = va_free[i].end;
            if (merged < 0) {
                va_free[i].start = a;
                va_free[i].end = end;
                merged = i;
                i++;
            } else {
                va_free[merged].start = a;
                va_free[merged].end = end;
                va_free[i] = va_free[--va_nfree];
            }
        } else {
            i++;
        }
    }
    if (merged >= 0) {
        if (va_free[merged].end == cursor) va_free_retract_cursor();
        return;
    }
    if (va_nfree < VA_FREE_MAX) {
        va_free[va_nfree].start = a;
        va_free[va_nfree].end = end;
        va_nfree++;
        return;
    }
    int small = 0;
    u64 small_sz = va_free[0].end - va_free[0].start;
    for (int i = 1; i < va_nfree; i++) {
        u64 sz = va_free[i].end - va_free[i].start;
        if (sz < small_sz) { small_sz = sz; small = i; }
    }
    if (end - a > small_sz) {
        va_free[small].start = a;
        va_free[small].end = end;
    }
}

static void va_free_consume(u64 lo, u64 hi)
{
    for (int i = 0; i < va_nfree; ) {
        if (va_free[i].end <= lo || va_free[i].start >= hi) { i++; continue; }
        u64 os = va_free[i].start, oe = va_free[i].end;
        if (os < lo && oe > hi) {
            va_free[i].end = lo;
            va_free_add(hi, oe - hi);
            i++;
        } else if (os < lo) {
            va_free[i].end = lo;
            i++;
        } else if (oe > hi) {
            va_free[i].start = hi;
            i++;
        } else {
            va_free[i] = va_free[--va_nfree];
        }
    }
}

static int va_free_find(u64 min_addr, u64 size, u64 align, u64 *out_addr)
{
    int best = -1;
    u64 best_addr = 0;
    for (int i = 0; i < va_nfree; i++) {
        u64 lo = va_free[i].start > min_addr ? va_free[i].start : min_addr;
        u64 cand = (lo + align - 1) & ~(align - 1);
        if (cand < lo || cand + size < cand || cand + size > va_free[i].end) continue;
        if (best < 0 || cand < best_addr) { best = i; best_addr = cand; }
    }
    if (best >= 0) *out_addr = best_addr;
    return best;
}

static long try_at(u64 a, u64 size, int prot, int lflags, int fd, u64 off)
{
    long r = lsys6(L_mmap, a, size, prot, lflags | L_MAP_FIXED_NOREPLACE, fd, off);
    if (r == (long)a) return r;
    if (r >= 0 || r < -4095) lsys2(L_munmap, r, size); /* an old kernel ignored the flag and put it elsewhere */
    return r == -17 /* EEXIST */ || (r >= 0 || r < -4095) ? -17 : r;
}

/* 10.INIX-688: the maps file to read. A daemon's main thread often ends (dispatch_main calls pthread_exit), and Linux then hides
 * /proc/self/fd and /proc/self/maps (the thread-group leader is a zombie with no memory map): readlink of an fd gave ENOENT, and qemu-user,
 * which builds /proc/self/maps itself from the real file, crashed ("QEMU internal SIGSEGV {code=MAPERR, addr=0x20}", seen in dirhelper,
 * secinitd and trustdFileHelper). /proc/thread-self names the calling thread and stays readable. qemu passes that path through, so it
 * shows the host's view, where qemu-user (guest base 0) has the guest's mappings at the same addresses, and some of its own. */
static const char *maps_path(void)
{
    /* 10.INIX-708: the faccessat test passes in a thread dxrun made itself (the task port server) after the main thread left, and qemu
     * then crashed reading /proc/self/maps as before; dxrun knows when the main thread left (dx_bsdthread_terminate). The default from
     * 10.INIX-711 (it was DXRUN_TASKTOKENS only). */
    if (dx_leader_gone) return "/proc/thread-self/maps";
    return lsys4(L_faccessat, L_AT_FDCWD, "/proc/self/fd", 0, 0) == 0 ? "/proc/self/maps" : "/proc/thread-self/maps";
}

/* the first free address >= a with room for size, aligned, from /proc/self/maps (lines are in address order); valock held */
static u64 first_gap(u64 a, u64 size, u64 align)
{
    static char b[65536];
    a = (a + align - 1) & ~(align - 1);
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, maps_path(), L_O_CLOEXEC, 0);
    if (fd < 0) return a + size;
    long n, have = 0;
    while ((n = lsys3(L_read, fd, b + have, sizeof b - 1 - have)) > 0) {
        have += n; b[have] = 0;
        char *l = b, *e;
        while ((e = strchr(l, '\n'))) {
            u64 lo = 0, hi = 0; char *p = l;
            for (; *p && *p != '-'; p++) lo = lo * 16 + (u64)(*p <= '9' ? *p - '0' : *p - 'a' + 10);
            for (p++; *p && *p != ' '; p++) hi = hi * 16 + (u64)(*p <= '9' ? *p - '0' : *p - 'a' + 10);
            if (lo >= a + size) { lsys1(L_close, fd); return a; }
            if (hi > a) a = (hi + align - 1) & ~(align - 1);
            l = e + 1;
        }
        have = (b + have) - l;
        memmove(b, l, (size_t)have); /* a partial last line */
    }
    lsys1(L_close, fd);
    return a;
}

/* map in the lowest cached gap >= min_addr with room; -17 when no cached gap is left to try; valock held. Mappings that other code places (qemu, the kernel for a received
 * message) fall into freed ranges too, so a cached gap can be in use again. Such an entry is stale and goes as a whole: the loop ends after VA_FREE_MAX rounds (mo-4zvmmv) */
static long map_cached(u64 min_addr, u64 size, u64 align, int prot, int lflags, int fd, u64 off)
{
    u64 cand = 0;
    for (int i; (i = va_free_find(min_addr, size, align, &cand)) >= 0; ) {
        long r = try_at(cand, size, prot, lflags, fd, off);
        if (r != -17) return r;
        va_free[i] = va_free[--va_nfree];
    }
    return -17;
}

/* map size bytes (a multiple of 16 KiB) at the first free address >= hint aligned to align; returns the address or -errno */
long dx_va_map(u64 hint, u64 size, u64 align, int prot, int lflags, int fd, u64 off)
{
    if (align < 0x4000) align = 0x4000;
    dx_lock(&valock);
    long r = map_cached((hint && hint >= VA_LOW) ? hint : VA_LOW, size, align, prot, lflags, fd, off);
    if (r != -17) {
        if (r >= 0 || r < -4095) va_free_consume((u64)r, (u64)r + size);
        dx_unlock(&valock);
        return r;
    }
    u64 start = hint ? hint : cursor;
    if (start < VA_LOW) start = cursor;
    u64 a = (start + align - 1) & ~(align - 1);
    r = -12;
    for (int tries = 0; tries < 16 && a + size >= a && a + size <= VA_HIGH; tries++) {
        r = try_at(a, size, prot, lflags, fd, off);
        if (r >= 0 || r < -4095 || r != -17) break;
        /* 12.INIX-693: under qemu-user the first look at /proc/self/maps is skipped and the next aligned range past this one is tried.
         * qemu 11.0.3 builds that file itself and failed inside it in trustdFileHelper ("QEMU internal SIGSEGV {code=MAPERR, addr=0x20}",
         * straight after an occupied first try for the 35 MB ICU data map). Later tries read the file as before. */
        if (dx.qemu && tries == 0) { a = (a + size + align - 1) & ~(align - 1); continue; }
        a = first_gap(a, size, align); /* occupied */
    }
    if (r >= 0 || r < -4095) {
        u64 end = (u64)r + size;
        va_free_consume((u64)r, end);
        if (!hint && end > cursor) cursor = end;
    }
    dx_unlock(&valock);
    return r;
}

/* a fixed mapping succeeded at [a, a + size): remove any overlapping cached free gaps */
void dx_va_mapped(u64 a, u64 size)
{
    if (!size || a + size < a) return;
    dx_lock(&valock);
    va_free_consume(a, a + size);
    dx_unlock(&valock);
    dx_share_unmapped(a, size); /* mo-4zvmmv: what was mapped here before is gone */
}

/* a range was unmapped: let the cursor come back down when it was the last allocation, else cache the gap */
void dx_va_unmapped(u64 a, u64 size)
{
    dx_lock(&valock);
    va_free_add(a, size);
    dx_unlock(&valock);
    dx_share_unmapped(a, size);
    dx_dyld_altname_unmapped(a, size);
}

/* the /proc/self/maps line of the mapping that holds a, from its first space on (" rwxp offset dev inode path"), in line[sz], and the
 * mapping's end in *end (end may be NULL); 0 when no mapping holds a */
static int maps_line(u64 a, char *line, int sz, u64 *end)
{
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, maps_path(), L_O_CLOEXEC, 0), found = 0;
    if (fd < 0) return -1;
    static char b[65536]; static dx_lock_t lock; DX_LOCKREF(lock, "dx_va_prot"); dx_lock(&lock);
    long n, have = 0;
    while (!found && (n = lsys3(L_read, fd, b + have, sizeof b - 1 - have)) > 0) {
        have += n; b[have] = 0;
        char *l = b, *e;
        while ((e = strchr(l, '\n'))) {
            *e = 0;
            char *p = l; u64 lo = 0, hi = 0;
            for (; *p && *p != '-'; p++) lo = lo * 16 + (u64)(*p <= '9' ? *p - '0' : *p - 'a' + 10);
            if (*p) p++;
            for (; *p && *p != ' '; p++) hi = hi * 16 + (u64)(*p <= '9' ? *p - '0' : *p - 'a' + 10);
            if (a >= lo && a < hi && *p) { dx_strlcpy(line, p, (u64)sz); if (end) *end = hi; found = 1; break; }
            l = e + 1;
        }
        have -= l - b; memmove(b, l, (size_t)have);
    }
    dx_unlock(&lock);
    lsys1(L_close, fd);
    return found;
}

/* mo-4zvmmv: the mapping that holds a: its end, its protection, and whether it is MAP_SHARED. 0 when nothing is mapped at a. Without a maps file: ordinary memory */
int dx_va_region(u64 a, u64 *end, int *prot, int *shared)
{
    char p[256];
    int r = maps_line(a, p, sizeof p, end);
    if (r < 0) { *end = ~0ul; *prot = PROT_READ | PROT_WRITE; *shared = 0; return 1; }
    if (!r) return 0;
    *prot = (p[1] == 'r' ? PROT_READ : 0) | (p[2] == 'w' ? PROT_WRITE : 0) | (p[3] == 'x' ? PROT_EXEC : 0); *shared = p[4] == 's';
    return 1;
}

/* the protection of the mapping that holds a, from /proc/self/maps; PROT_READ | PROT_WRITE when it is not found */
int dx_va_prot(u64 a)
{
    u64 end; int prot, shared;
    return dx_va_region(a, &end, &prot, &shared) ? prot : PROT_READ | PROT_WRITE;
}

/* 14.INIX-841: 1 when the mapping that holds a maps a file (an inode in /proc/self/maps), 0 for anonymous memory and for no mapping,
 * -1 when the maps file cannot be read */
int dx_va_file(u64 a)
{
    char p[256];
    int r = maps_line(a, p, sizeof p, NULL);
    if (r <= 0) return r;
    const char *q = p;
    for (int f = 0; f < 3; f++) { while (*q == ' ') q++; while (*q && *q != ' ') q++; } /* perms, offset, dev; then the inode */
    while (*q == ' ') q++;
    return *q && !(q[0] == '0' && (q[1] == ' ' || !q[1]));
}
