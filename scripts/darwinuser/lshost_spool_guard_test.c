/* Host tests of the spool relay in lshost.c. The bounds test takes the real stamping loop from lshost.c
 * (the line that starts with "for (unsigned p = 8;"), so it needs no mach headers. GUARD_LOOP is that line, written by the shell script.
 * Each record is a block of exactly n bytes, so any write outside it is caught. Two modes:
 *   default:      heap blocks, and AddressSanitizer reports a write outside them.
 *   GUARD_PAGES:  for a toolchain without the ASan runtime. The block ends on the last byte before a PROT_NONE page and starts after one,
 *                 so a write just outside it faults and the test fails (a crash is a failure). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <stdint.h>
#include <unistd.h>

#ifdef GUARD_PAGES
#include <sys/mman.h>
static void *gp_base[2]; static size_t gp_len[2];
static unsigned char *gp_alloc(int slot, unsigned n)
{
    size_t pg = (size_t)sysconf(_SC_PAGESIZE), body = (n + pg - 1) / pg * pg, len = body + 2 * pg;
    unsigned char *m = mmap(0, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (m == MAP_FAILED) { perror("mmap"); exit(2); }
    if (mprotect(m, pg, PROT_NONE) || mprotect(m + pg + body, pg, PROT_NONE)) { perror("mprotect"); exit(2); }
    gp_base[slot] = m; gp_len[slot] = len;
    return m + pg + body - n;   /* the block ends where the guard page starts */
}
static void gp_free(int slot) { munmap(gp_base[slot], gp_len[slot]); }
#define BLOCK(slot, n) gp_alloc(slot, n)
#define UNBLOCK(slot, p) gp_free(slot)
#else
#define BLOCK(slot, n) malloc(n)
#define UNBLOCK(slot, p) free(p)
#endif

static void stamp(unsigned char *b, unsigned n, unsigned inner, unsigned long long ts)
{
#include GUARD_LOOP
}

static int fails;
static void check(int ok, const char *what, unsigned n, unsigned inner)
{
    if (!ok) { fails++; printf("FAIL: %s (n %u, inner 0x%x)\n", what, n, inner); }
}

/* a record of n bytes: head (innerSize word, event type), then filler 0xaa; the stamp is the u64 0x1122334455667788 */
static void one(unsigned n, unsigned inner, unsigned expect_stamps)
{
    unsigned char *b = BLOCK(0, n), *ref = BLOCK(1, n);
    memset(b, 0xaa, n); memcpy(b, &inner, 4); unsigned ty = 2; memcpy(b + 4, &ty, 4);
    memcpy(ref, b, n);
    stamp(b, n, inner, 0x1122334455667788ull);
    unsigned stamps = 0;
    for (unsigned p = 0; p + 8 <= n; p++) if (!memcmp(b + p, "\x88\x77\x66\x55\x44\x33\x22\x11", 8)) stamps++;
    check(!memcmp(b, ref, 8), "record head overwritten", n, inner);
    check(stamps == expect_stamps, "wrong number of stamps", n, inner);
    UNBLOCK(0, b); UNBLOCK(1, ref);
}

/* Run the real spool pump with a fixed clock and capture the bytes it sends. */
#define MACH_SEND_TIMED_OUT 1
static int g_ind_client = 1, g_ind_fd = -1;
static unsigned char g_ind_buf[16384];
static unsigned g_ind_len, relay_count;
static const unsigned long long relay_time = 0x1122334455667788ull;

static unsigned long long mach_absolute_time(void) { return relay_time; }
static unsigned long long indigo_now_ns(void) { return 2 * relay_time; }

static int indigo_send(const unsigned char *b, unsigned n)
{
    static const unsigned sizes[] = {112, 168, 488, 488};
    unsigned i = relay_count++;
    if (i >= sizeof sizes / sizeof sizes[0] || n != sizes[i]) {
        check(0, "unexpected relay record", n, i);
        return 0;
    }
    if (i == 0) {
        const uint32_t registration[28] = {
            0x68, 1, 0x7fff0001, (uint32_t)relay_time, 1, 0, 5, 0, 0, 0, 1
        };
        check(!memcmp(b, registration, sizeof registration), "mouse registration changed", n, i);
    } else if (i == 1) {
        uint64_t timestamp;
        uint32_t flags;
        memcpy(&timestamp, b + 12, sizeof timestamp);
        memcpy(&flags, b + 24, sizeof flags);
        check(timestamp == indigo_now_ns(), "wrong wheel timestamp", n, i);
        check(flags == 0x04, "wrong wheel pixel-units flags", n, i);
    } else {
        for (unsigned p = 0; p < 3; p++) {
            uint64_t timestamp;
            memcpy(&timestamp, b + 8 + p * 0xa0 + 4, sizeof timestamp);
            check(timestamp == indigo_now_ns(), "wrong two-finger payload timestamp", n, p);
        }
    }
    return 0;
}

#include INDIGO_PUMP

int main(void)
{
    one(8 + 3 * 0xa0, 0xa0, 3);      /* three payloads of 0xa0 (488-byte two-finger message) */
    one(8 + 0x40, 0x20, 2);          /* two payloads of 0x20 */
    one(8 + 0x20, 0x20, 1);
    one(8 + 0x1f, 0x20, 0);          /* the payload does not fit */
    one(8 + 0x20, 0x1f, 0);          /* below the minimum payload size */
    one(8 + 0x20, 0, 0);
    one(8 + 0x20, 0xffffffffu, 0);   /* each of these wraps in 32 bits */
    one(8 + 0x20, 0xfffffffcu, 0);
    one(8 + 0x20, 0xfffffff8u, 0);
    one(8 + 0x20, 0xfffffff0u, 0);
    one(8 + 0x40, 0xfffffffeu, 0);
    one(2000, 0xfffffff8u, 0);
    for (unsigned inner = 0xfffffff0u; inner; inner++) { one(8 + 0x40, inner, 0); one(16, inner, 0); }
    indigo_pump();
    check(relay_count == 4, "expected registration, wheel and two-finger tap", relay_count, 0);
    if (g_ind_fd >= 0) close(g_ind_fd);
    printf(fails ? "lshost spool guard: FAILED (%d)\n" : "lshost spool guard: ok\n", fails);
    return fails != 0;
}
