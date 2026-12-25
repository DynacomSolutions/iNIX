/* dxrun freestanding runtime: string functions, formatted output, a small allocator and futex locks. */
#include "dx.h"
#include <stdarg.h>

void *memset(void *d, int c, size_t n)
{
    u8 *p = d; u8 b = (u8)c;
    if (n >= 16) {
        while ((uintptr_t)p & 7) { *p++ = b; n--; }
        u64 w = (u64)b * 0x0101010101010101ul;
        u64 *wp = (u64 *)p;
        while (n >= 32) { wp[0] = w; wp[1] = w; wp[2] = w; wp[3] = w; wp += 4; n -= 32; }
        while (n >= 8) { *wp++ = w; n -= 8; }
        p = (u8 *)wp;
    }
    while (n--) *p++ = b;
    return d;
}
void *memcpy(void *d, const void *s, size_t n)
{
    u8 *a = d; const u8 *b = s;
    if (n >= 16) {
        while ((uintptr_t)a & 7) { *a++ = *b++; n--; }
        if (!((uintptr_t)b & 7)) {
            u64 *x = (u64 *)a; const u64 *y = (const u64 *)b;
            while (n >= 32) { x[0] = y[0]; x[1] = y[1]; x[2] = y[2]; x[3] = y[3]; x += 4; y += 4; n -= 32; }
            while (n >= 8) { *x++ = *y++; n -= 8; }
            a = (u8 *)x; b = (const u8 *)y;
        } else {
            while (n >= 8) {
                u64 w = (u64)b[0] | ((u64)b[1] << 8) | ((u64)b[2] << 16) | ((u64)b[3] << 24)
                      | ((u64)b[4] << 32) | ((u64)b[5] << 40) | ((u64)b[6] << 48) | ((u64)b[7] << 56);
                *(u64 *)a = w;
                a += 8; b += 8; n -= 8;
            }
        }
    }
    while (n--) *a++ = *b++;
    return d;
}
void *memmove(void *d, const void *s, size_t n)
{
    u8 *a = d; const u8 *b = s;
    if (a < b) {
        if ((size_t)(b - a) >= n && n >= 16) return memcpy(d, s, n);
        while (n--) *a++ = *b++;
    } else if (a > b) {
        a += n; b += n;
        while (n--) *--a = *--b;
    }
    return d;
}
int memcmp(const void *x, const void *y, size_t n)
{
    const u8 *a = x, *b = y;
    if (n >= 8 && !(((uintptr_t)a | (uintptr_t)b) & 7)) {
        const u64 *wa = (const u64 *)a, *wb = (const u64 *)b;
        while (n >= 8 && *wa == *wb) { wa++; wb++; n -= 8; }
        a = (const u8 *)wa; b = (const u8 *)wb;
    } else if (n >= 8) {
        while (n >= 8) {
            u64 wa = (u64)a[0] | ((u64)a[1] << 8) | ((u64)a[2] << 16) | ((u64)a[3] << 24)
                   | ((u64)a[4] << 32) | ((u64)a[5] << 40) | ((u64)a[6] << 48) | ((u64)a[7] << 56);
            u64 wb = (u64)b[0] | ((u64)b[1] << 8) | ((u64)b[2] << 16) | ((u64)b[3] << 24)
                   | ((u64)b[4] << 32) | ((u64)b[5] << 40) | ((u64)b[6] << 48) | ((u64)b[7] << 56);
            if (wa != wb) break;
            a += 8; b += 8; n -= 8;
        }
    }
    for (; n; n--, a++, b++) if (*a != *b) return *a - *b;
    return 0;
}
/* 14.806: SWAR 64-bit word-at-a-time string helpers.
 * Safe against page faults because word loads are strictly 8-byte aligned
 * (so a word load can never cross a 4 KiB page boundary). */
static inline u64 swar_haszero(u64 v)
{
    return (v - 0x0101010101010101ull) & ~v & 0x8080808080808080ull;
}

size_t strlen(const char *s)
{
    const char *p = s;
    while ((uintptr_t)p & 7) {
        if (!*p) return (size_t)(p - s);
        p++;
    }
    const u64 *w = (const u64 *)p;
    while (!swar_haszero(*w)) w++;
    p = (const char *)w;
    while (*p) p++;
    return (size_t)(p - s);
}

int strcmp(const char *a, const char *b)
{
    if (!(((uintptr_t)a ^ (uintptr_t)b) & 7)) {
        while ((uintptr_t)a & 7) {
            if (*a != *b || !*a) return (u8)*a - (u8)*b;
            a++; b++;
        }
        const u64 *wa = (const u64 *)a, *wb = (const u64 *)b;
        for (;;) {
            u64 va = *wa, vb = *wb;
            if (va != vb || swar_haszero(va)) break;
            wa++; wb++;
        }
        a = (const char *)wa; b = (const char *)wb;
    }
    while (*a && *a == *b) a++, b++;
    return (u8)*a - (u8)*b;
}

int strncmp(const char *a, const char *b, size_t n)
{
    if (!n) return 0;
    if (n >= 8 && !(((uintptr_t)a ^ (uintptr_t)b) & 7)) {
        while (n && ((uintptr_t)a & 7)) {
            if (*a != *b) return (u8)*a - (u8)*b;
            if (!*a) return 0;
            a++; b++; n--;
        }
        const u64 *wa = (const u64 *)a, *wb = (const u64 *)b;
        while (n >= 8) {
            u64 va = *wa, vb = *wb;
            if (va != vb || swar_haszero(va)) break;
            wa++; wb++; n -= 8;
        }
        a = (const char *)wa; b = (const char *)wb;
    }
    for (; n; n--, a++, b++) { if (*a != *b) return (u8)*a - (u8)*b; if (!*a) return 0; }
    return 0;
}

char *strcpy(char *d, const char *s)
{
    char *r = d;
    if (!(((uintptr_t)d ^ (uintptr_t)s) & 7)) {
        while ((uintptr_t)s & 7) {
            if (!(*d++ = *s++)) return r;
        }
        u64 *wd = (u64 *)d;
        const u64 *ws = (const u64 *)s;
        for (;;) {
            u64 v = *ws;
            if (swar_haszero(v)) break;
            *wd++ = v;
            ws++;
        }
        d = (char *)wd; s = (const char *)ws;
    }
    while ((*d++ = *s++)) {}
    return r;
}
char *strchr(const char *s, int c) { for (; *s; s++) if (*s == (char)c) return (char *)s; return c ? NULL : (char *)s; }
char *strrchr(const char *s, int c) { const char *r = NULL; for (; *s; s++) if (*s == (char)c) r = s; return (char *)(c ? r : s); }
size_t dx_strlcpy(char *d, const char *s, size_t n)
{
    size_t l = strlen(s);
    if (n) { size_t c = l < n - 1 ? l : n - 1; memcpy(d, s, c); d[c] = 0; }
    return l;
}
char *dx_strdup(const char *s) { size_t l = strlen(s) + 1; char *d = dx_alloc(l); memcpy(d, s, l); return d; }
u64 dx_strtoul(const char *s, int base)
{
    u64 v = 0;
    if (base == 0) { base = 10; if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) { base = 16; s += 2; } }
    else if (base == 16 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) s += 2;
    for (;; s++) {
        int d;
        if (*s >= '0' && *s <= '9') d = *s - '0';
        else if (*s >= 'a' && *s <= 'f') d = *s - 'a' + 10;
        else if (*s >= 'A' && *s <= 'F') d = *s - 'A' + 10;
        else break;
        if (d >= base) break;
        v = v * base + d;
    }
    return v;
}
long dx_atol(const char *s) { int neg = *s == '-'; if (neg || *s == '+') s++; long v = (long)dx_strtoul(s, 10); return neg ? -v : v; }

/* ---- formatting: %s %c %d %i %u %x %X %p %o with l/ll/z, width and 0 flag ---- */
struct outbuf { char *b; size_t n, pos; };
static void put(struct outbuf *o, char c) { if (o->pos + 1 < o->n) o->b[o->pos] = c; o->pos++; }
static int vfmt(char *buf, size_t n, const char *f, va_list ap)
{
    struct outbuf o = { buf, n, 0 };
    for (; *f; f++) {
        if (*f != '%') { put(&o, *f); continue; }
        f++;
        int zero = 0, width = 0, lng = 0, left = 0;
        if (*f == '-') { left = 1; f++; }
        if (*f == '0') { zero = 1; f++; }
        while (*f >= '0' && *f <= '9') width = width * 10 + (*f++ - '0');
        if (*f == '.') { f++; while (*f >= '0' && *f <= '9') f++; }
        while (*f == 'l' || *f == 'z' || *f == 'h') { if (*f != 'h') lng = 1; f++; }
        char tmp[32]; int tl = 0; const char *s = tmp; int neg = 0;
        switch (*f) {
        case 's': s = va_arg(ap, const char *); if (!s) s = "(null)"; tl = (int)strlen(s); break;
        case 'c': tmp[0] = (char)va_arg(ap, int); tl = 1; break;
        case 'd': case 'i': {
            long v = lng ? va_arg(ap, long) : va_arg(ap, int);
            u64 u = v < 0 ? (neg = 1, (u64)-v) : (u64)v;
            do tmp[sizeof tmp - 1 - tl++] = '0' + u % 10; while (u /= 10);
            s = tmp + sizeof tmp - tl; break;
        }
        case 'u': case 'x': case 'X': case 'p': case 'o': {
            u64 u = (*f == 'p' || lng) ? va_arg(ap, u64) : va_arg(ap, unsigned);
            int base = *f == 'u' ? 10 : *f == 'o' ? 8 : 16;
            const char *dig = *f == 'X' ? "0123456789ABCDEF" : "0123456789abcdef";
            do tmp[sizeof tmp - 1 - tl++] = dig[u % base]; while (u /= base);
            if (*f == 'p') { tmp[sizeof tmp - 1 - tl++] = 'x'; tmp[sizeof tmp - 1 - tl++] = '0'; }
            s = tmp + sizeof tmp - tl; break;
        }
        case '%': tmp[0] = '%'; tl = 1; break;
        default: tmp[0] = '?'; tl = 1; break;
        }
        int pad = width - tl - neg;
        if (!left && !zero) while (pad-- > 0) put(&o, ' ');
        if (neg) put(&o, '-');
        if (!left && zero) while (pad-- > 0) put(&o, '0');
        for (int i = 0; i < tl; i++) put(&o, s[i]);
        if (left) while (pad-- > 0) put(&o, ' ');
    }
    if (n) buf[o.pos < n ? o.pos : n - 1] = 0;
    return (int)o.pos;
}
int dx_snprintf(char *buf, size_t n, const char *fmt, ...)
{
    va_list ap; va_start(ap, fmt); int r = vfmt(buf, n, fmt, ap); va_end(ap); return r;
}
void dx_fprintf(int fd, const char *fmt, ...)
{
    char buf[1024]; va_list ap; int o = 0;
    if (dx.trace_ts && fd == dx.logfd) { /* 10.INIX-952 */
        struct { long s, ns; } t; lsys2(L_clock_gettime, 1, &t);
        o = dx_snprintf(buf, 40, "%ld.%06ld ", t.s % 1000, t.ns / 1000);
    }
    va_start(ap, fmt); int r = vfmt(buf + o, sizeof buf - o, fmt, ap); va_end(ap);
    if (r > (int)sizeof buf - o - 1) r = sizeof buf - o - 1;
    lsys3(L_write, fd, buf, r + o);
}
void dx_printf(const char *fmt, ...)
{
    char buf[1024]; va_list ap; va_start(ap, fmt); int r = vfmt(buf, sizeof buf, fmt, ap); va_end(ap);
    if (r > (int)sizeof buf - 1) r = sizeof buf - 1;
    lsys3(L_write, 1, buf, r);
}
void dx_fatal(const char *fmt, ...)
{
    char buf[1024]; va_list ap; va_start(ap, fmt);
    int p = dx_snprintf(buf, sizeof buf, "dxrun: fatal: ");
    int r = vfmt(buf + p, sizeof buf - p, fmt, ap); va_end(ap);
    r += p; if (r > (int)sizeof buf - 2) r = sizeof buf - 2;
    buf[r++] = '\n';
    lsys3(L_write, 2, buf, r);
    dx_tmp_cleanup(); /* 10.INIX-902 */
    lsys1(L_exit_group, 127);
    for (;;) ;
}

/* ---- locks ---- */
int dx_futex_wait(volatile int *addr, int val, const struct l_timespec *ts)
{
    return (int)lsys6(L_futex, addr, L_FUTEX_WAIT | L_FUTEX_PRIVATE, val, ts, 0, 0);
}
/* 10.INIX-831: a host wait that ends for a signal held for this thread (dx_wsys), for the waits XNU interrupts */
long dx_lsys_sig(long n, long a, long b, long c, long d, long e, long f)
{
    extern long dx_wsys(volatile u32 *held, long nr, long a, long b, long c, long d, long e, long f);
    struct dx_thread *t = dx_cur_thread();
    if (!t) return lsys(n, a, b, c, d, e, f);
    if (dx.wsys_raise && !t->wsys_fired && (n == L_read || n == L_futex)) {
        /* 10.INIX-831 test knob: once per thread, on its first windowed read or futex wait, when the program catches the signal */
        extern int dx_sig_caught(int d);
        if (dx_sig_caught(dx.wsys_raise)) {
            t->wsys_fired = 1; t->wsys_raise = (u32)dx_sig_to_linux(dx.wsys_raise);
            DX_TRACE(1, "[%d] dxrun: test knob: signal %d inside the wait window of Linux call %ld\n", (int)lsys0(L_gettid), dx.wsys_raise, n);
        }
    }
    return dx_wsys(&t->held, n, a, b, c, d, e, f);
}
int dx_futex_wait_sig(volatile int *addr, int val, const struct l_timespec *ts)
{
    return (int)dx_lsys_sig(L_futex, (long)addr, L_FUTEX_WAIT | L_FUTEX_PRIVATE, val, (long)ts, 0, 0);
}
int dx_futex_wake(volatile int *addr, int n) { return (int)lsys6(L_futex, addr, L_FUTEX_WAKE | L_FUTEX_PRIVATE, n, 0, 0, 0); }
void dx_lock(dx_lock_t *l)
{
    int c = 0;
    if (__atomic_compare_exchange_n(&l->v, &c, 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
    if (c != 2) c = __atomic_exchange_n(&l->v, 2, __ATOMIC_ACQUIRE);
    while (c != 0) { dx_futex_wait(&l->v, 2, NULL); c = __atomic_exchange_n(&l->v, 2, __ATOMIC_ACQUIRE); }
}
/* 10.INIX-827: the backstop of fork_locks (spawn.c). In a fork child, right after the clone, a lock still held belongs to a thread the
 * child does not have: nobody would ever release it. Reset it and say so in the trace (it names a lock to add to fork_locks: the data it
 * guards may be half updated, which is why the locks the child is known to need are taken in the parent instead). */
extern const struct dx_lockref __start_dx_locks[], __stop_dx_locks[];
void dx_fork_reset_locks(void)
{
    for (const struct dx_lockref *r = __start_dx_locks; r < __stop_dx_locks; r++)
        if (r->l->v) { r->l->v = 0; DX_TRACE(1, "dxrun: fork: reset held lock %s\n", r->name); }
}
void dx_unlock(dx_lock_t *l)
{
    if (__atomic_exchange_n(&l->v, 0, __ATOMIC_RELEASE) == 2) dx_futex_wake(&l->v, 1);
}

/* ---- allocator: power-of-two size classes up to 64 KiB, mmap above ---- */
struct blk { size_t size; struct blk *next; };
static struct blk *freel[17];
DX_LOCK(alock);
void dx_alloc_atfork(int take) { if (take) dx_lock(&alock); else dx_unlock(&alock); } /* 10.INIX-827 */
static char *arena, *arena_end;

static void *lmmap(size_t n)
{
    void *p = (void *)lsys6(L_mmap, 0, n, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    if ((long)p < 0 && (long)p > -4096) dx_fatal("out of memory (%lu bytes)", n);
    return p;
}
void *dx_alloc(size_t n)
{
    n += 16;
    if (n > 65536) {
        size_t sz = (n + 4095) & ~4095ul;
        struct blk *b = lmmap(sz); b->size = sz; return (char *)b + 16;
    }
    int c = n <= 16 ? 4 : (int)(64 - __builtin_clzl(n - 1));
    dx_lock(&alock);
    struct blk *b = freel[c];
    if (b) freel[c] = b->next;
    else {
        size_t sz = 1ul << c;
        if (arena + sz > arena_end) { arena = lmmap(1 << 20); arena_end = arena + (1 << 20); }
        b = (struct blk *)arena; arena += sz;
    }
    dx_unlock(&alock);
    b->size = (size_t)c;
    return (char *)b + 16;
}
void *dx_calloc(size_t n) { void *p = dx_alloc(n); memset(p, 0, n); return p; }
void dx_free(void *p)
{
    if (!p) return;
    struct blk *b = (struct blk *)((char *)p - 16);
    if (b->size > 16) { lsys2(L_munmap, b, b->size); return; }
    int c = (int)b->size;
    dx_lock(&alock); b->next = freel[c]; freel[c] = b; dx_unlock(&alock);
}
void *dx_realloc(void *p, size_t n)
{
    if (!p) return dx_alloc(n);
    struct blk *b = (struct blk *)((char *)p - 16);
    size_t old = (b->size > 16 ? b->size : (1ul << b->size)) - 16;
    if (n <= old) return p;
    void *q = dx_alloc(n); memcpy(q, p, old); dx_free(p); return q;
}

/* instruction cache maintenance after code is rewritten (what compiler-rt's __clear_cache does on aarch64) */
void __clear_cache(void *start, void *end)
{
    u64 ctr; __asm__ volatile("mrs %0, ctr_el0" : "=r"(ctr));
    u64 dline = 4ul << ((ctr >> 16) & 15), iline = 4ul << (ctr & 15);
    u64 s = (u64)start, e = (u64)end;
    for (u64 a = s & ~(dline - 1); a < e; a += dline) __asm__ volatile("dc cvau, %0" : : "r"(a) : "memory");
    __asm__ volatile("dsb ish" : : : "memory");
    for (u64 a = s & ~(iline - 1); a < e; a += iline) __asm__ volatile("ic ivau, %0" : : "r"(a) : "memory");
    __asm__ volatile("dsb ish; isb" : : : "memory");
}
