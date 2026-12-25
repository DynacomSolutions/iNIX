/* mo-jd0wzg: host unit test for dxrun/vm.c, the address space placement of a Darwin process.
 *
 * The real vm.c runs over a small model of the address space, so every result is the same on every host. The model has two kinds of
 * mapping: the program's own, which qemu-user lists in /proc/self/maps, and qemu's (thread stacks, translation buffers), which are
 * occupied but which qemu leaves out of that file. mmap without an address places top-down below a chosen base, as Linux does.
 *
 * The fault: vm.c cached every range the program freed, also those Linux had placed near 128 TiB (out-of-line Mach message data).
 * vm_allocate then went there, met qemu's hidden mappings and failed after 16 tries, and dyld aborted backboardd.
 */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DX_H
typedef uint8_t u8;
typedef uint32_t u32;
typedef uint64_t u64;
#define PROT_READ 1
#define PROT_WRITE 2
#define PROT_EXEC 4
#define L_AT_FDCWD (-100)
#define L_O_CLOEXEC 02000000
#define L_MAP_PRIVATE 2
#define L_MAP_ANON 0x20
#define L_MAP_FIXED_NOREPLACE 0x100000
enum { L_openat = 1, L_close, L_read, L_mmap, L_munmap, L_faccessat };
static struct { int qemu; } dx = { 1 };
static int dx_leader_gone;
typedef struct { int v; } dx_lock_t;
#define DX_LOCK(x) static dx_lock_t x
#define DX_LOCKREF(l, n) (void)(l)
static void dx_lock(dx_lock_t *l) { l->v++; }
static void dx_unlock(dx_lock_t *l) { l->v--; }
static size_t dx_strlcpy(char *d, const char *s, size_t n)
{
    size_t l = strlen(s), c = l < n ? l : n - 1;
    memcpy(d, s, c);
    d[c] = 0;
    return l;
}
static void dx_share_unmapped(u64 a, u64 n) { (void)a; (void)n; }
static void dx_dyld_altname_unmapped(u64 a, u64 n) { (void)a; (void)n; }

/* ---- the address space ---- */
#define PAGE 0x4000ul
struct seg { u64 a, e; int hidden; };
static struct seg seg[4096];
static int nseg, maps_reads;
static u64 top; /* Linux's mmap base: it places below this */

static int seg_cmp(const void *x, const void *y)
{
    const struct seg *p = x, *q = y;
    return p->a < q->a ? -1 : p->a > q->a;
}
static int taken(u64 a, u64 e)
{
    for (int i = 0; i < nseg; i++) if (seg[i].a < e && seg[i].e > a) return 1;
    return 0;
}
static void put(u64 a, u64 e, int hidden)
{
    if (nseg == 4096) { fprintf(stderr, "dxrun_vm_test: the model is full\n"); exit(2); }
    seg[nseg++] = (struct seg){ a, e, hidden };
}
static void cut(u64 a, u64 e)
{
    for (int i = 0; i < nseg; i++) {
        struct seg s = seg[i];
        if (s.e <= a || s.a >= e) continue;
        seg[i--] = seg[--nseg];
        if (s.a < a) put(s.a, a, s.hidden);
        if (s.e > e) put(e, s.e, s.hidden);
    }
}
static u64 linux_place(u64 size, int hidden)
{
    u64 a = top - size;
    while (taken(a, a + size)) a -= PAGE;
    put(a, a + size, hidden);
    return a;
}

/* ---- the system calls vm.c makes ---- */
static char maps_text[4096 * 64];
static size_t maps_len, maps_at;
static long lsys(int n, u64 a, u64 b, u64 c, u64 d)
{
    switch (n) {
    case L_mmap:
        if (!(d & L_MAP_FIXED_NOREPLACE)) return (long)linux_place(b, 0);
        if (taken(a, a + b)) return -EEXIST;
        put(a, a + b, 0);
        return (long)a;
    case L_munmap:
        cut(a, a + b);
        return 0;
    case L_faccessat:
        return 0;
    case L_openat:
        maps_reads++;
        qsort(seg, (size_t)nseg, sizeof *seg, seg_cmp);
        maps_len = maps_at = 0;
        for (int i = 0; i < nseg; i++)
            if (!seg[i].hidden) maps_len += (size_t)sprintf(maps_text + maps_len, "%lx-%lx rw-p 00000000 00:00 0 \n", (unsigned long)seg[i].a, (unsigned long)seg[i].e);
        return 3;
    case L_read: {
        size_t k = maps_len - maps_at < c ? maps_len - maps_at : (size_t)c;
        memcpy((void *)b, maps_text + maps_at, k);
        maps_at += k;
        return (long)k;
    }
    case L_close:
        return 0;
    }
    return -ENOSYS;
}
#define lsys1(n, a) lsys(n, (u64)(a), 0, 0, 0)
#define lsys2(n, a, b) lsys(n, (u64)(a), (u64)(b), 0, 0)
#define lsys3(n, a, b, c) lsys(n, (u64)(a), (u64)(b), (u64)(c), 0)
#define lsys4(n, a, b, c, d) lsys(n, (u64)(a), (u64)(b), (u64)(c), (u64)(d))
#define lsys6(n, a, b, c, d, e, f) ((void)(e), (void)(f), lsys(n, (u64)(a), (u64)(b), (u64)(c), (u64)(d)))
#include VM_C

/* ---- what the Darwin program does ---- */
static int failures;
static void check(int ok, const char *what)
{
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    if (!ok) failures++;
}
static void reset(u64 base)
{
    nseg = 0;
    maps_reads = 0;
    top = base;
    cursor = VA_LOW;
    va_nfree = 0;
}
static long allocate(u64 size) { return dx_va_map(0, size, PAGE, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0); } /* vm_allocate(ANYWHERE) */
static void deallocate(u64 a, u64 size) { lsys2(L_munmap, a, size); dx_va_unmapped(a, size); }
static long hinted(u64 hint, u64 size) { return dx_va_map(hint, size, PAGE, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0); } /* mmap(HINT) */
static int is_error(long r) { return r < 0 && r > -4096; }

#define BELOW 0x7f0000000000ul /* an mmap base below VA_HIGH, as in about 3 of 4 processes */
#define ABOVE 0x7ffff7ff0000ul /* and one above it */
#define HIGH 0x7e0000000000ul  /* no allocation of the program belongs up here */

/* the failure of the CI lanes, step by step: message data that Linux placed is freed, qemu takes those ranges for itself, the address at the
 * cursor is in use (malloc maps there with a hint), and the program allocates. The cached ranges sent vm_allocate up between qemu's mappings,
 * where the maps file shows free space that is not free: EEXIST after 16 tries */
static void test_foreign_ranges(void)
{
    enum { N = 6, SIZE = 4 * PAGE };
    u64 ool[N];
    reset(BELOW);
    for (int i = 0; i < N; i++) { linux_place(8 * PAGE, 1); ool[i] = linux_place(SIZE, 0); }
    linux_place(8 * PAGE, 1);
    for (int i = 0; i < N; i++) deallocate(ool[i], SIZE);
    check(va_nfree == 0, "freed ranges that Linux placed are not kept as gaps");
    for (int i = 0; i < N; i++) put(ool[i], ool[i] + SIZE, 1);
    hinted(cursor, PAGE);
    long r = allocate(SIZE);
    char what[120];
    snprintf(what, sizeof what, "vm_allocate succeeds after qemu took those ranges (errno %ld)", is_error(r) ? -r : 0);
    check(!is_error(r), what);
    check(!is_error(r) && (u64)r < HIGH, "and stays in low memory, as on a Mac");
}

/* 14.806: a range dxrun placed is a gap when it is freed, and is used again without a look at the maps file */
static void test_own_gap(void)
{
    reset(BELOW);
    u64 a = (u64)allocate(2 * PAGE), b = (u64)allocate(4 * PAGE), c = (u64)allocate(2 * PAGE);
    check(a == VA_LOW && b == a + 2 * PAGE && c == b + 4 * PAGE, "allocations follow each other from the low end");
    deallocate(b, 4 * PAGE);
    check((u64)allocate(4 * PAGE) == b && maps_reads == 0, "a freed gap is used again, without reading the maps file");
    deallocate(b, 4 * PAGE);
    deallocate(c, 2 * PAGE);
    check(cursor == b && va_nfree == 0, "the cursor comes back over the last allocation and the gap before it");
}

static u64 seed;
static u32 rnd(u32 n)
{
    seed = seed * 6364136223846793005ul + 1442695040888963407ul;
    return (u32)(seed >> 33) % n;
}

/* one process: messages with out-of-line data come and are freed, qemu maps memory of its own, the program allocates and frees */
enum { FINE, FAILED, WENT_HIGH };
static int process(u64 base, u32 number)
{
    struct seg ool[64], own[512];
    int nool = 0, nown = 0, result = FINE;
    reset(base);
    seed = number * 7919ul + 1;
    for (int step = 0; step < 700; step++) {
        u32 k = rnd(100);
        if (k < 30) {
            if (nool == 64) continue;
            u64 n = PAGE * (1 + rnd(4)), a = linux_place(n, 0);
            ool[nool++] = (struct seg){ a, a + n, 0 };
        } else if (k < 58) {
            if (!nool) continue;
            int i = (int)rnd((u32)nool);
            deallocate(ool[i].a, ool[i].e - ool[i].a);
            ool[i] = ool[--nool];
        } else if (k < 62) {
            linux_place(PAGE * (1 + rnd(8)), 1);
        } else if (k < 74) {
            hinted(cursor + PAGE * rnd(3), PAGE * (1 + rnd(16)));
        } else if (k < 92) {
            u64 n = PAGE * (1 + rnd(4));
            long r = allocate(n);
            if (is_error(r)) return FAILED;
            if ((u64)r >= HIGH) result = WENT_HIGH;
            if (nown < 512) own[nown++] = (struct seg){ (u64)r, (u64)r + n, 0 };
        } else if (nown) {
            int i = (int)rnd((u32)nown);
            deallocate(own[i].a, own[i].e - own[i].a);
            own[i] = own[--nown];
        }
    }
    return result;
}

static void test_processes(u64 base, const char *where)
{
    int n[3] = { 0 };
    for (u32 i = 1; i <= 200; i++) n[process(base, i)]++;
    char what[160];
    snprintf(what, sizeof what, "200 processes with an mmap base %s VA_HIGH: vm_allocate failed in %d, left low memory in %d more", where, n[FAILED], n[WENT_HIGH]);
    check(n[FINE] == 200, what);
}

int main(void)
{
    test_foreign_ranges();
    test_own_gap();
    test_processes(BELOW, "below");
    test_processes(ABOVE, "above");
    check(valock.v == 0, "every lock is released");
    if (failures) { fprintf(stderr, "dxrun_vm_test: %d check(s) FAILED\n", failures); return 1; }
    printf("dxrun_vm_test: all checks passed\n");
    return 0;
}
