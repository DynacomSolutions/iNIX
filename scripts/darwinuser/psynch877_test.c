/* 10.INIX-877: host test of dxrun's psynch emulation (psynch.c) for the lost wake-up in psynch_cvbroad.
 *   sh scripts/darwinuser/psynch877_test.sh
 * Every case is ordered by the test itself (no timing luck). A wait that must return at once gets a 2 s timeout: -60 means it slept. */
#include <stdio.h>
#include <pthread.h>
#include PSYNCH_C

#define INC 0x100ul
static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL %s: ", __func__); printf(__VA_ARGS__); printf("\n"); } } while (0)

/* invariant of every libpthread-model step (wrap-safe): S <= L, and S plus the increment that the call returns is <= L too.
 * A call that breaks it would let libpthread's S pass L. */
static void inv(const char *what, u32 l, u32 s, u32 add)
{
    if ((int)(l - s) < 0 || (int)(l - (u32)(s + add)) < 0) {
        fails++; printf("FAIL invariant (%s): L 0x%x S 0x%x + 0x%x passes L\n", what, l, s, add);
    }
}
static long cvwait(u64 cv, u32 l, u32 s, u64 sec)
{
    u64 a[8] = { cv, (u64)s << 32 | l, 0, 0, 0, 0, sec, 0 };
    inv("cvwait", l, s, 0);
    return dx_psynch(305, a);
}
static long cvwait_ns(u64 cv, u32 l, u32 s, u64 ns)
{
    u64 a[8] = { cv, (u64)s << 32 | l, 0, 0, 0, 0, 0, ns };
    inv("cvwait", l, s, 0);
    return dx_psynch(305, a);
}
static long cvsignal(u64 cv, u32 l, u32 s)
{
    u64 a[8] = { cv, (u64)s << 32 | l, 0, 0, 0, 0, 0, 0 };
    long r = dx_psynch(304, a);
    inv("cvsignal", l, s, (u32)r);
    return r;
}
static long cvbroad(u64 cv, u32 l, u32 s)
{
    u64 a[8] = { cv, (u64)s << 32 | l, 0, 0, 0, 0, 0, 0 };
    long r = dx_psynch(303, a);
    inv("cvbroad", l, s, (u32)r);
    return r;
}
static long cvclr(u64 cv) { u64 a[8] = { cv }; return dx_psynch(312, a); }

/* the hang: the waiter has taken L = 1 * INC but is not in psynch_cvwait when the broadcast comes */
static void broadcast_before_wait(void)
{
    u64 cv = 0x1000;
    long n = cvbroad(cv, 1 * INC, 0);
    CHECK(n == 1 * INC, "cvbroad returned 0x%lx, want 0x100", n);
    long r = cvwait(cv, 1 * INC, 0, 2);
    CHECK(r == 0, "late waiter returned %ld (-60 = slept, lost wake-up)", r);
}

static void *waiter_thread(void *arg) { *(long *)arg = cvwait(0x3000, 1 * INC, 0, 5); return 0; }

/* the normal order still works: waiter inside, then broadcast */
static void broadcast_after_wait(void)
{
    long r = 99; pthread_t t; pthread_create(&t, 0, waiter_thread, &r);
    for (;;) { dx_lock(&psy_l); struct psy *p = psy_get(0x3000); int w = p->waiters; dx_unlock(&psy_l); if (w) break; usleep(1000); }
    long n = cvbroad(0x3000, 1 * INC, 0);
    pthread_join(t, 0);
    CHECK(n == 1 * INC && r == 0, "n 0x%lx r %ld", n, r);
    /* every counted waiter was inside, so no record: a waiter with a lower L than the broadcast's must sleep */
    CHECK(cvwait(0x3000, 1 * INC, 0, 1) == -60, "a broadcast with every waiter inside left a record");
}

/* a waiter that came after the broadcast (L above the recorded sequence) still sleeps; the counted one still passes afterwards */
static void newer_after_record(void)
{
    cvbroad(0x4000, 1 * INC, 0); /* counts one waiter, none inside: the record covers L 0x100 only */
    CHECK(cvwait(0x4000, 2 * INC, 0, 1) == -60, "a waiter with L 0x200 (not counted) did not sleep");
    CHECK(cvwait(0x4000, 1 * INC, 0, 2) == 0, "the counted late waiter slept");
}

/* the record ends: after its late waiter, at cvclrprepost, and by S; a record also pins its slot against takeover */
static void record_lifetime(void)
{
    u64 cv = 0x5000;
    cvbroad(cv, 1 * INC, 0);
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "late waiter slept");
    CHECK(cvwait(cv, 1 * INC, 0, 1) == -60, "the record was used twice (a second waiter with the same L)");

    cv = 0x5100; cvbroad(cv, 5 * INC, 0); cvclr(cv);
    CHECK(cvwait(cv, 1 * INC, 0, 1) == -60, "record survived cvclrprepost");

    cv = 0x5200; cvbroad(cv, 3 * INC, 0);
    CHECK(cvwait(cv, 4 * INC, 3 * INC, 1) == -60, "waiter after the broadcast did not sleep");
    /* a waiter whose S is at the broadcast does not end the record: S shows the broadcaster updated S, not that the counted late waiter arrived */
    CHECK(cvwait(cv, 2 * INC, 0, 2) == 0, "record dropped by a waiter whose S is at the broadcast");

    /* the slot of a recorded broadcast is not taken over: fill every slot with other addresses and check the record holds */
    cv = 0x5300; cvbroad(cv, 1 * INC, 0);
    for (u64 i = 1; i <= 600; i++) { u64 a[8] = { 0x900000 + i * 8, 0, 0, 0, 0 }; dx_psynch(302, a); }
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "record lost while other slots were taken");

    /* wrap: L = 0xffffff00 broadcast, late waiter with L 0xffffff00 covered, with L 0x100 (after the wrap) not covered */
    cv = 0x5400; cvbroad(cv, 0xffffff00u, 0xfffffe00u);
    CHECK(cvwait(cv, 0x100, 0xfffffe00u, 1) == -60, "L after the wrap counted as covered");
    CHECK(cvwait(cv, 0xffffff00u, 0xfffffe00u, 2) == 0, "wrapped late waiter slept");
}

/* the 705/750/831 behaviour the fix must keep */
static void keeps_old_behaviour(void)
{
    u64 m = 0x6000; u64 a[8] = { m, 0, 0, 0, 0 };
    dx_psynch(302, a); dx_psynch(302, a); /* two drops before two waiters: both pass (705) */
    u64 w[8] = { m, 0, 0, 0, 0 };
    CHECK(dx_psynch(301, w) == 0, "mutexwait 1");
    CHECK(dx_psynch(301, w) == 0, "mutexwait 2");
    /* cvsignal before cvwait preposts */
    cvsignal(0x7000, 1 * INC, 0); /* libpthread never signals with L 0: the waiter it signals for has counted itself in L */
    CHECK(cvwait(0x7000, 1 * INC, 0, 2) == 0, "cvsignal prepost lost");
    /* a timeout with nothing to wake still times out */
    CHECK(cvwait(0x7100, 1 * INC, 0, 1) == -60, "plain timeout");
    /* npmtx (a[3]) drop in cvwait: the mutex gets a prepost, so its next mutexwait passes */
    u64 c[8] = { 0x7200, 1 * INC, 0, 0x7300, 0, 0, 1, 0 };
    CHECK(dx_psynch(305, c) == -60, "cvwait with npmtx");
    u64 mw[8] = { 0x7300, 0, 0, 0, 0 };
    CHECK(dx_psynch(301, mw) == 0, "npmtx drop lost");
}

/* item 1: X counted (L 0x100) but not inside; the broadcast records it and libpthread sets S = 0x100; Y (L 0x200) waits with S 0x100.
 * Y must not drop the record: X comes in afterwards and must return at once */
static void s_word_keeps_record(void)
{
    u64 cv = 0x8000;
    cvbroad(cv, 1 * INC, 0);
    long y = cvwait(cv, 2 * INC, 1 * INC, 1);
    long x = cvwait(cv, 1 * INC, 0, 2);
    CHECK(x == 0, "Y=%ld X=%ld (want 0)", y, x);
}

/* item 2: X counted (L 0x100) is outside; B (L 0x200) is inside before the cvbroad syscall (which read L 0x100, S 0) takes the lock.
 * The broadcast must not wake B, and X must be covered by the record. 10.INIX-879: B is a node set up by the test (no thread, no 300 ms wait) */
static void fake_in(u64 cv, struct psy_node *nd)
{
    dx_lock(&psy_l); struct psy *p = psy_get(cv); nd->next = p->sleepers; p->sleepers = nd; p->waiters++; dx_unlock(&psy_l);
}
static void fake_out(u64 cv)
{
    dx_lock(&psy_l); struct psy *p = psy_get(cv); p->sleepers = 0; p->waiters = 0; dx_unlock(&psy_l);
}
static void sleeper_above_broadcast(void)
{
    u64 cv = 0x9000; struct psy_node b = { .own_l = 2 * INC, .has_l = 1 };
    fake_in(cv, &b);
    cvbroad(cv, 1 * INC, 0);
    CHECK(!b.woken, "B (L 0x200) was woken by a broadcast that read L 0x100");
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "X (counted, late) slept");
    cvbroad(cv, 2 * INC, 1 * INC); /* now B is counted: release it */
    CHECK(b.woken, "B was not woken by the broadcast that counted it");
    fake_out(cv);
}

/* item 3: a wake that arrives between the timeout and the waiter's return is consumed, not lost */
static void window_hook(void) { psy_test_hook = 0; cvbroad(0xa000, 1 * INC, 0); }
static void wake_in_timeout_window(void)
{
    psy_test_hook = window_hook;
    long r = cvwait(0xa000, 1 * INC, 0, 1);
    psy_test_hook = 0;
    CHECK(r == 0, "a wake in the timeout window was lost: returned %ld", r);
}

static int cpn_of(u64 cv) { dx_lock(&psy_l); struct psy *p = psy_get(cv); int m = p->cpn; dx_unlock(&psy_l); return m; }
static int slot_is_free(u64 cv) { dx_lock(&psy_l); struct psy *p = psy_get(cv); int m = psy_free(p); dx_unlock(&psy_l); return m; }

/* item 3: a timed-out sleeper that libpthread has not yet taken off L - S is not a late waiter */
static void timed_out_not_late(void)
{
    u64 cv = 0xb000;
    CHECK(cvwait(cv, 1 * INC, 0, 1) == -60, "plain timeout");
    cvbroad(cv, 1 * INC, 0); /* counts the timed-out sleeper, S not updated yet */
    /* 10.INIX-877 round 4: the broadcast always leaves an uncounted record, so a spurious return of 0 is allowed here */
    long r = cvwait(cv, 1 * INC, 0, 1);
    CHECK(r == -60 || r == 0, "phantom record from a timed-out sleeper: returned %ld", r);
    /* 10.INIX-879 round 5: both results leave a clean slot: S <= L (inv), no counted cpre, the slot free */
    CHECK(cpn_of(cv) == 0, "cpn %d left after the second wait (returned %ld)", cpn_of(cv), r);
    CHECK(slot_is_free(cv), "the slot is not free after the second wait (returned %ld)", r);
}

/* item 3: a record far behind a new waiter is dropped (ageing) and releases its slot */
static void record_ages_out(void)
{
    u64 cv = 0xc000;
    cvbroad(cv, 1 * INC, 0);
    CHECK(cvwait(cv, 0x50000000u, 0, 1) == -60, "far waiter slept wrongly");
    dx_lock(&psy_l); struct psy *p = psy_get(cv); int m = p->bmiss; dx_unlock(&psy_l);
    CHECK(m == 0, "stale record kept (bmiss %d)", m);
}

/* item 3: two broadcasts at once count a late waiter once (10.INIX-879: records add up, ks keeps the second from counting the first's waiter) */
static void concurrent_broadcasts(void)
{
    u64 cv = 0xd000;
    cvbroad(cv, 1 * INC, 0);
    cvbroad(cv, 2 * INC, 0); /* S not updated: L - S = 2 includes the first one's late waiter */
    dx_lock(&psy_l); struct psy *p = psy_get(cv); int m = p->bmiss; dx_unlock(&psy_l);
    CHECK(m == 2, "bmiss %d, want 2", m);
}

/* item 4: cvclrprepost creates no slot */
static void clrprepost_no_slot(void)
{
    dx_lock(&psy_l); int before = 0; for (int i = 0; i < 256; i++) before += psys[i].addr != 0; dx_unlock(&psy_l);
    for (u64 i = 0; i < 50; i++) cvclr(0xe00000 + i * 8);
    dx_lock(&psy_l); int after = 0; for (int i = 0; i < 256; i++) after += psys[i].addr != 0; dx_unlock(&psy_l);
    CHECK(before == after, "cvclrprepost made slots (%d -> %d)", before, after);
}

/* repro1 (10.INIX-879): A took L 0x100 and is not in cvwait yet. T took L 0x200, entered and timed out; libpthread then adds INC to S (0x100).
 * The broadcast reads L 0x200, S 0x100: n = 1, which is A. A must return at once. */
static void repro1_timeout_then_broadcast(void)
{
    u64 cv = 0xf100;
    CHECK(cvwait_ns(cv, 2 * INC, 0, 1000000) == -60, "T did not time out");
    long n = cvbroad(cv, 2 * INC, 1 * INC);
    CHECK(n == 1 * INC, "cvbroad returned 0x%lx, want 0x100", n);
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "A slept: lost wake-up after a timed-out waiter");
}

/* repro2: W and Y are inside, X (L 0x300) is late. cvsignal claims W (INC goes to S: S = 0x100 for the broadcast). The broadcast reads L 0x300, S 0x100:
 * n = 2 = Y and X. W is already claimed, so the broadcast must leave X a record. Second case: S is not updated yet (S 0): ks still counts W. */
static void repro2_signal_then_broadcast(void)
{
    for (int variant = 0; variant < 2; variant++) {
        u64 cv = 0xf200 + variant * 0x100; u32 s = variant ? 0 : 1 * INC;
        struct psy_node w = { .own_l = 1 * INC, .has_l = 1 }, y = { .own_l = 2 * INC, .has_l = 1 };
        fake_in(cv, &w); fake_in(cv, &y);
        cvsignal(cv, 3 * INC, 0);
        CHECK(w.woken && !y.woken, "v%d: cvsignal must claim exactly the lowest sleeper (W %d, Y %d)", variant, w.woken, y.woken);
        long n = cvbroad(cv, 3 * INC, s);
        CHECK(n == 2 * INC, "v%d: cvbroad returned 0x%lx, want 0x200", variant, n);
        CHECK(y.woken, "v%d: Y not woken", variant);
        CHECK(cvwait(cv, 3 * INC, s, 2) == 0, "v%d: X slept: the broadcast counted the signalled W as covered", variant);
        fake_out(cv);
    }
}

/* repro3: two broadcasts that read the same words must not count one waiter twice; the sum never passes the real waiters (L - S) */
static void repro3_concurrent_broadcasts(void)
{
    u64 cv = 0xf400;
    long a = cvbroad(cv, 1 * INC, 0), b = cvbroad(cv, 1 * INC, 0);
    CHECK(a + b == 1 * INC, "same words: returned 0x%lx + 0x%lx, want 0x100 in all", a, b);
    cv = 0xf500;
    a = cvbroad(cv, 1 * INC, 0); b = cvbroad(cv, 2 * INC, 0); long c = cvbroad(cv, 1 * INC, 0);
    CHECK(a + b + c == 2 * INC, "nested words: returned 0x%lx + 0x%lx + 0x%lx, want 0x200 in all", a, b, c);
    /* the other order: the newer broadcast comes first */
    cv = 0xf600;
    b = cvbroad(cv, 2 * INC, 0); a = cvbroad(cv, 1 * INC, 0);
    CHECK(a + b == 2 * INC, "newer first: returned 0x%lx + 0x%lx, want 0x200 in all", a, b);
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0 && cvwait(cv, 2 * INC, 0, 2) == 0, "a counted late waiter slept");
}

/* repro4: EINTR is a timeout for the accounting. T leaves with EINTR; S is not updated yet (S 0); the broadcast reads L 0x100: n = 0 */
static void repro4_eintr(void)
{
    u64 cv = 0xf700;
    host_eintr = 1;
    CHECK(cvwait(cv, 1 * INC, 0, 5) == -4, "EINTR was not returned");
    long n = cvbroad(cv, 1 * INC, 0);
    CHECK(n == 0, "cvbroad counted the EINTR waiter: returned 0x%lx, want 0", n);
    dx_lock(&psy_l); struct psy *p = psy_get(cv); int m = p->bmiss; dx_unlock(&psy_l);
    CHECK(m == 0, "phantom record from an EINTR waiter (bmiss %d)", m);
    /* the repro1 order with EINTR: T (L 0x200) leaves, S = 0x100, the broadcast counts A (L 0x100) */
    cv = 0xf800; host_eintr = 1;
    CHECK(cvwait(cv, 2 * INC, 0, 5) == -4, "EINTR was not returned");
    CHECK(cvbroad(cv, 2 * INC, 1 * INC) == 1 * INC, "wrong count after EINTR");
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "A slept after an EINTR waiter");
}

/* F1: a broadcast counted both sleepers (ks = L). A signal that read the same words afterwards must do nothing: S would pass L */
static void f1_signal_after_broadcast(void)
{
    u64 cv = 0x10000;
    struct psy_node w1 = { .own_l = 1 * INC, .has_l = 1 }, w2 = { .own_l = 2 * INC, .has_l = 1 };
    fake_in(cv, &w1); fake_in(cv, &w2);
    CHECK(cvbroad(cv, 2 * INC, 0) == 2 * INC, "cvbroad did not count both sleepers");
    long r = cvsignal(cv, 2 * INC, 0);
    CHECK(r == 0, "cvsignal after the broadcast returned 0x%lx, want 0 (S would pass L)", r);
    dx_lock(&psy_l); struct psy *p = psy_get(cv); u32 ks = p->ks; int pend = p->pending; dx_unlock(&psy_l);
    CHECK(ks == 2 * INC && pend == 0, "ks 0x%x pending %d, want 0x200 and 0", ks, pend);
    CHECK(cvwait(cv, 3 * INC, 2 * INC, 1) == -60, "a stray prepost let a new waiter through");
    fake_out(cv);
}

/* F2: two signals for two counted waiters that are not inside yet: both waiters pass; a third signal (nothing counted) does not prepost */
static void f2_two_presignals(void)
{
    u64 cv = 0x10100;
    CHECK(cvsignal(cv, 2 * INC, 0) == INC, "first cvsignal");
    CHECK(cvsignal(cv, 2 * INC, 0) == INC, "second cvsignal");
    CHECK(cvsignal(cv, 2 * INC, 0) == 0, "third cvsignal (all counted waiters released) did something");
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "W1 slept");
    CHECK(cvwait(cv, 2 * INC, 0, 2) == 0, "W2 slept: the prepost was capped at 1");
    CHECK(cvwait(cv, 3 * INC, 2 * INC, 1) == -60, "a third waiter got a prepost");
    /* one counted waiter, two signals (705): only one prepost */
    cv = 0x10200;
    CHECK(cvsignal(cv, 1 * INC, 0) == INC && cvsignal(cv, 1 * INC, 0) == 0, "second signal for one counted waiter");
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "W1 slept");
    CHECK(cvwait(cv, 2 * INC, 1 * INC, 1) == -60, "extra prepost");
}

/* F3: W1 (L 0x100) times out, so ks leads S (S not updated yet). Other objects then use 600 slots. The slot of cv must keep ks while it is
 * recent, so the broadcast (L 0x200, S 0) counts only W2. After the pin time the slot may be taken over (it never stays pinned). */
static u64 fake_now;
static u64 fake_clock(void) { return fake_now; }
static int slot_exists(u64 cv) { dx_lock(&psy_l); int e = psy_find(cv) != 0; dx_unlock(&psy_l); return e; }
static void churn(void)
{
    for (u64 i = 1; i <= 600; i++) { u64 a[8] = { 0xa00000 + i * 8, 0, 0, 0, 0 }; dx_psynch(302, a); dx_psynch(301, a); }
}
static void f3_takeover_keeps_ks(void)
{
    u64 cv = 0x10300; fake_now = 5000000000ul; psy_test_clock = fake_clock;
    CHECK(cvwait_ns(cv, 1 * INC, 0, 1000000) == -60, "W1 did not time out");
    fake_now += 100000000ul;
    churn();
    long n = cvbroad(cv, 2 * INC, 0);
    CHECK(n == 1 * INC, "cvbroad returned 0x%lx, want 0x100 (the slot lost ks and counted W1)", n);
    /* a second object: age past the pin time, then the idle slot is taken over */
    u64 cv2 = 0x10400;
    CHECK(cvwait_ns(cv2, 1 * INC, 0, 1000000) == -60, "W1 did not time out");
    fake_now += 11000000000ul; /* the pin is 10 s */
    churn();
    CHECK(!slot_exists(cv2), "an idle slot older than the pin time stayed pinned");
    psy_test_clock = 0;
}

/* F4: a broadcast with n == 0 still wakes a sleeper that its L covers (a spurious wake is allowed; a lost one is not) */
static void f4_broadcast_n0_wakes(void)
{
    u64 cv = 0x10500; struct psy_node w = { .own_l = 1 * INC, .has_l = 1 };
    fake_in(cv, &w);
    long n = cvbroad(cv, 1 * INC, 1 * INC); /* L - S = 0: nothing new counted */
    CHECK(n == 0, "cvbroad returned 0x%lx, want 0", n);
    CHECK(w.woken, "the covered sleeper was not woken by a broadcast with n 0");
    fake_out(cv);
}


/* ---- 10.INIX-879 review round 2 ---- */
static int waiters_of(u64 cv) { dx_lock(&psy_l); struct psy *p = psy_get(cv); int w = p->waiters; dx_unlock(&psy_l); return w; }
static void wait_inside(u64 cv, int n) { for (int i = 0; i < 1000 && waiters_of(cv) < n; i++) usleep(1000); } /* bounded: 1 s */
struct wt { u64 cv; u32 l, s; long r; };
static void *wt_run(void *arg) { struct wt *w = arg; w->r = cvwait(w->cv, w->l, w->s, 3); return 0; }
/* a cond var that ended at L = S = 0x500 and was destroyed with no kernel call: its slot keeps ks 0x500 and is idle */
static void stale_ks(u64 cv)
{
    cvsignal(cv, 5 * INC, 4 * INC);
    cvwait(cv, 5 * INC, 4 * INC, 2);
}

/* item 1 (i): reuse of the address with a sleeper inside; the signal (L 0x100) must wake it, and returns 0 (the gate is closed: spurious) */
static void r2_reuse_with_sleeper(void)
{
    u64 cv = 0x11000; struct psy_node w = { .own_l = 1 * INC, .has_l = 1 };
    fake_now = 10000000000ul; psy_test_clock = fake_clock;
    stale_ks(cv);
    fake_now += 60000000ul; /* 10.INIX-880: a reused address needs 50 ms since the last ks move */
    fake_in(cv, &w);
    long r = cvsignal(cv, 1 * INC, 0);
    CHECK(w.woken, "reuse with a sleeper: the signal woke nobody (lost wake, gate on a stale ks)");
    CHECK(r == 0, "reuse with a sleeper: gate closed, cvsignal returned 0x%lx, want 0", r);
    fake_out(cv);
    psy_test_clock = 0;
}
/* item 1 (ii): reuse on an idle slot, then a waiter; the signal must wake it and count it */
static void r2_reuse_idle_then_waiter(void)
{
    u64 cv = 0x11100; struct wt w = { cv, 1 * INC, 0, 99 }; pthread_t t;
    fake_now = 10000000000ul; psy_test_clock = fake_clock;
    stale_ks(cv);
    fake_now += 60000000ul;
    pthread_create(&t, 0, wt_run, &w);
    wait_inside(cv, 1);
    long r = cvsignal(cv, 1 * INC, 0);
    pthread_join(t, 0);
    CHECK(w.r == 0, "reuse on an idle slot: the waiter returned %ld (-60 = lost wake)", w.r);
    psy_test_clock = 0;
    CHECK(r == INC, "reuse on an idle slot: cvsignal returned 0x%lx, want 0x100", r);
}
/* item 1 (iii): reuse with the signal before the waiter arrives; idle slot (counted prepost), and a busy slot (uncounted prepost) */
static void r2_reuse_signal_first(void)
{
    u64 cv = 0x11200;
    fake_now = 10000000000ul; psy_test_clock = fake_clock;
    stale_ks(cv);
    fake_now += 60000000ul;
    long r = cvsignal(cv, 1 * INC, 0);
    CHECK(r == INC, "reuse, idle slot: cvsignal returned 0x%lx, want 0x100", r);
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "reuse, idle slot: the signal before the waiter was lost");
    /* busy slot: a sleeper above the signal's L is inside, so ks cannot be re-initialised; the gate is closed and nobody is eligible */
    cv = 0x11300; struct psy_node x = { .own_l = 3 * INC, .has_l = 1 };
    stale_ks(cv);
    fake_now += 60000000ul;
    fake_in(cv, &x);
    r = cvsignal(cv, 1 * INC, 0);
    CHECK(r == 0 && !x.woken, "reuse, busy slot: r 0x%lx, X woken %d", r, x.woken);
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "reuse, busy slot: the uncounted prepost was not stored");
    fake_out(cv);
    psy_test_clock = 0;
}

/* item 2: W1 (L 0x100) is counted and then signalled (the signal read L 0x100); W2 (L 0x200) enters first. W2 must not take W1's prepost */
static void r2_prepost_tag(void)
{
    u64 cv = 0x11400; struct wt w2 = { cv, 2 * INC, 0, 99 }; pthread_t t;
    CHECK(cvsignal(cv, 1 * INC, 0) == INC, "signal");
    pthread_create(&t, 0, wt_run, &w2);
    wait_inside(cv, 1);
    usleep(20000); /* W2 has had time to take a prepost if it wrongly could */
    CHECK(waiters_of(cv) == 1, "W2 took the prepost of W1's signal and left");
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "W1 slept: its prepost went to W2");
    cvbroad(cv, 2 * INC, 1 * INC); /* release W2 */
    pthread_join(t, 0);
    CHECK(w2.r == 0, "W2 returned %ld", w2.r);
    /* cvclrprepost drops cv preposts too */
    cv = 0x11500;
    cvsignal(cv, 1 * INC, 0); cvsignal(cv, 5 * INC, 1 * INC); cvclr(cv);
    CHECK(cvwait(cv, 1 * INC, 0, 1) == -60, "cvclrprepost kept a cv prepost");
    /* more tags than the store holds: no wake is lost */
    cv = 0x11600;
    for (u32 i = 1; i <= 12; i++) cvsignal(cv, i * INC, 0);
    int bad = 0;
    for (u32 i = 1; i <= 12; i++) if (cvwait(cv, i * INC, 0, 1) != 0) bad++;
    CHECK(bad == 0, "%d of 12 preposts lost with a full tag table", bad);
}

/* item 3: signal-and-wait pairs on distinct addresses make no overflow slots; timeouts do, but only up to the limit, then the oldest idle slot is taken over */
static void r2_overflow_bounded(void)
{
    int base = psy_test_more_count();
    for (u64 i = 0; i < 2000; i++) { u64 cv = 0x20000000 + i * 64; cvsignal(cv, 1 * INC, 0); cvwait(cv, 1 * INC, 0, 2); }
    int n = psy_test_more_count();
    CHECK(n - base <= 256, "2000 signal/wait pairs made %d overflow slots", n - base);
    /* 10.INIX-877: at the limit a slot is taken over by force only if its ks is older than 50 ms, so the clock moves 60 ms per timeout */
    fake_now = 90000000000ul; psy_test_clock = fake_clock;
    for (u64 i = 0; i < 2000; i++) { u64 cv = 0x30000000 + i * 64; fake_now += 60000000ul; cvwait_ns(cv, 1 * INC, 0, 20000); }
    n = psy_test_more_count();
    psy_test_clock = 0;
    CHECK(n <= 256, "2000 timeouts made %d overflow slots, limit 256", n);
}

/* item 5: a signal wakes a sleeper only if its own L is at or below the signal's L */
static void r2_signal_upto(void)
{
    u64 cv = 0x11700; struct psy_node a = { .own_l = 1 * INC, .has_l = 1 }, b = { .own_l = 2 * INC, .has_l = 1 };
    fake_in(cv, &a); fake_in(cv, &b);
    cvsignal(cv, 2 * INC, 0);
    CHECK(a.woken && !b.woken, "lowest sleeper not the one woken (A %d B %d)", a.woken, b.woken);
    fake_out(cv);
    cv = 0x11800; struct psy_node c = { .own_l = 2 * INC, .has_l = 1 };
    fake_in(cv, &c);
    cvsignal(cv, 1 * INC, 0); /* the signaller read L 0x100: C (L 0x200) is not its waiter */
    CHECK(!c.woken, "a signal that read L 0x100 woke a sleeper with L 0x200");
    fake_out(cv);
}

/* ---- 10.INIX-879 review round 3 (10.INIX-877) ---- */
static int bmiss_of(u64 cv) { dx_lock(&psy_l); struct psy *p = psy_get(cv); int m = p->bmiss; dx_unlock(&psy_l); return m; }

/* finding 1, timeouts in flight: A (L 0x100) is counted but late; T1 (L 0x200) and T2 (L 0x300) time out, libpthread has not added INC to S yet (S 0).
 * A comes in with its stale S 0. It must not take ks back to 0: the broadcast (L 0x300, S 0) would count T1 and T2 again, S would reach 0x500. */
static void r3_1a_timeouts(void)
{
    u64 cv = 0x40000; struct wt a = { cv, 1 * INC, 0, 99 }; pthread_t t;
    CHECK(cvwait_ns(cv, 2 * INC, 0, 1000000) == -60, "T1 did not time out");
    CHECK(cvwait_ns(cv, 3 * INC, 0, 1000000) == -60, "T2 did not time out");
    pthread_create(&t, 0, wt_run, &a);
    wait_inside(cv, 1);
    long n = cvbroad(cv, 3 * INC, 0);
    pthread_join(t, 0);
    u32 S = 2 * INC + (u32)n; /* the two timeouts, then the broadcast's result */
    CHECK((int)(3 * INC - S) >= 0, "S 0x%x passes L 0x300 (broadcast returned 0x%lx)", S, n);
    CHECK(a.r == 0, "A returned %ld", a.r);
    CHECK(bmiss_of(cv) == 0, "bmiss %d stays pinned", bmiss_of(cv));
}
/* finding 1, signals in flight: two signals released W1 and W2 (INC each, S not updated yet); A (L 0x100, S 0) comes in late */
static void r3_1b_signals(void)
{
    u64 cv = 0x40100; struct wt a = { cv, 1 * INC, 0, 99 }; pthread_t t;
    struct psy_node w1 = { .own_l = 2 * INC, .has_l = 1 }, w2 = { .own_l = 3 * INC, .has_l = 1 };
    fake_in(cv, &w1); fake_in(cv, &w2);
    long r1 = cvsignal(cv, 3 * INC, 0), r2 = cvsignal(cv, 3 * INC, 0);
    CHECK(w1.woken && w2.woken, "signals did not wake W1 and W2");
    fake_out(cv);
    pthread_create(&t, 0, wt_run, &a);
    wait_inside(cv, 1);
    long n = cvbroad(cv, 3 * INC, 0);
    pthread_join(t, 0);
    u32 S = (u32)(r1 + r2 + n);
    CHECK((int)(3 * INC - S) >= 0, "S 0x%x passes L 0x300 (broadcast returned 0x%lx)", S, n);
    CHECK(a.r == 0, "A returned %ld", a.r);
    CHECK(bmiss_of(cv) == 0, "bmiss %d stays pinned", bmiss_of(cv));
}

/* finding 2: an object ended at L = S = 0x100 and was destroyed; its address holds a new one. X took L 0x100 and is not inside when the
 * broadcast (L 0x100, S 0) comes: L equals the old ks, so n is 0, and X must still return at once. Control: a broadcast that counted nobody. */
static void r3_2_reuse_eq(void)
{
    u64 cv = 0x40200;
    cvsignal(cv, 1 * INC, 0); cvwait(cv, 1 * INC, 0, 2); /* the old object: ks 0x100, idle */
    long n = cvbroad(cv, 1 * INC, 0);
    CHECK(n == 0, "cvbroad returned 0x%lx", n);
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "X slept: lost wake on a reused address with new L == old ks");
    CHECK(cvwait(cv, 1 * INC, 0, 1) == -60, "the uncounted record was used twice");
    /* control: the broadcast counted nobody (L == S), so the next waiter sleeps */
    cv = 0x40300;
    cvsignal(cv, 1 * INC, 0); cvwait(cv, 1 * INC, 0, 2);
    cvbroad(cv, 1 * INC, 1 * INC);
    CHECK(cvwait(cv, 2 * INC, 1 * INC, 1) == -60, "control: a waiter returned with nothing counted");
}

/* finding 3: with a full tag table the old code merged the two lowest prepost tags into the higher one, which moved a wake to a tag that LATER
 * (higher-L) waiters can take, so the early waiter V lost it. The sequence is ordered by the test (no thread, no timing):
 * V (L 0x100) is counted and not inside. Signal a (L 0x100) is for V. W1 (L 0x200) and W2 (L 0x300) are counted; signal b (L 0x300) is for one of them.
 * "high" more signals at L 0x400, 0x500, ... each follow their counted waiter. With high 7 the table holds 9 tags (0x100 merges into 0x300 in the old
 * code); with high 6 it holds 8 (the control: no merge). Then every waiter but V enters in ascending order, V last. Each signal wakes at most one
 * waiter: the waiters outnumber the signals by one, and the one that sleeps (-60) is the highest, never V. */
static void merge_case(u64 cv, int high, const char *name)
{
    u32 top = (u32)(3 + high) * INC;                                 /* the highest L: 0x400 + (high - 1) * INC */
    CHECK(cvsignal(cv, 1 * INC, 0) == INC, "%s: signal a", name);    /* a: only V can take it */
    CHECK(cvsignal(cv, 3 * INC, 0) == INC, "%s: signal b", name);    /* b: W1 or W2 */
    for (int i = 4; i <= 3 + high; i++) CHECK(cvsignal(cv, (u32)i * INC, 0) == INC, "%s: signal at L 0x%lx", name, (u32)i * INC);
    int signals = 2 + high, zeros = 0, sleepers = 0; long res[16]; u32 ls[16]; int n = 0;
    for (u32 l = 2 * INC; l <= top; l += INC) {                       /* W1, W2, then 0x400 .. top, ascending */
        long r = cvwait(cv, l, 0, 1);
        ls[n] = l; res[n++] = r;
        if (r == 0) zeros++; else sleepers++;
    }
    long v = cvwait(cv, 1 * INC, 0, 1);                               /* V enters last */
    if (v == 0) zeros++; else sleepers++;
    char line[256]; int o = 0;
    for (int i = 0; i < n; i++) o += snprintf(line + o, sizeof line - o, " 0x%x:%ld", ls[i], res[i]);
    CHECK(v == 0, "%s: V (L 0x100) returned %ld, a moved prepost stole its wake; others:%s", name, v, line);
    CHECK(zeros == signals, "%s: %d waiters returned 0, want %d (one per signal); V %ld;%s", name, zeros, signals, v, line);
    CHECK(sleepers == 1, "%s: %d waiters slept, want 1", name, sleepers);
    CHECK(res[n - 1] == -60, "%s: the highest waiter (L 0x%x) returned %ld, want -60", name, top, res[n - 1]);
    dx_lock(&psy_l); struct psy *p = psy_get(cv); int left = p->cpn; dx_unlock(&psy_l);
    CHECK(left == 0, "%s: %d prepost entries left", name, left);
}
static void r3_3_merge_steals_early(void)
{
    merge_case(0x41000, 6, "8 tags (control)");
    merge_case(0x41100, 7, "9 tags");
}

/* finding 4: a forced takeover at the limit must not take a slot whose timeout is less than 50 ms old: its ks would be lost.
 * cv0 times out first; 100 more timeouts on other addresses follow, 10 us apart on the fake clock (1 ms in all). */
static void r3_4_forced_takeover(void)
{
    u64 cv0 = 0x50000000;
    fake_now = 500000000000ul; psy_test_clock = fake_clock;
    CHECK(cvwait_ns(cv0, 1 * INC, 0, 20000) == -60, "T did not time out");
    for (u64 i = 1; i <= 100; i++) { fake_now += 10000; /* 10.INIX-880: 1500 would pass the hard cap of 512 slots */ cvwait_ns(0x50000000 + i * 64, 1 * INC, 0, 20000); }
    int more = psy_test_more_count();
    CHECK(more >= 256, "the overflow limit was not reached (%d)", more);
    CHECK(slot_exists(cv0), "the slot of a timeout 1 ms old was taken over");
    long n = cvbroad(cv0, 2 * INC, 0); /* L 0x200: the timed-out T (INC) is in ks, one more waiter */
    CHECK(n == 1 * INC, "cvbroad returned 0x%lx, want 0x100 (ks of the in-flight timeout was lost)", n);
    /* after 50 ms the oldest idle slot is taken over again: the table stays bounded */
    fake_now += 100000000ul;
    for (u64 i = 1; i <= 600; i++) { fake_now += 60000000ul; cvwait_ns(0x60000000 + i * 64, 1 * INC, 0, 20000); }
    int after = psy_test_more_count();
    psy_test_clock = 0;
    CHECK(after <= more + 1, "slots kept growing with old idle slots to take (%d -> %d)", more, after);
}


/* ---- 10.INIX-877 review round 4 (10.INIX-879) ---- */
/* an idle slot of an old object that ended at L = S = 0x200 (two counted signals, both waiters taken): ks 0x200, kl 0x200, no sleeper, no record */
static void old_object_0x200(u64 cv)
{
    cvsignal(cv, 2 * INC, 0); cvsignal(cv, 2 * INC, 0);
    cvwait(cv, 1 * INC, 0, 2); cvwait(cv, 2 * INC, 0, 2);
}
/* finding 1: a reused address, L equals the old ks, so the broadcast (L 0x200, S 0) counts nobody in ks and leaves ub 2 for X1 (L 0x100) and X2 (L 0x200).
 * The re-sync of ks by the first waiter must keep ub, or the second gets -60. Both entry orders. */
static void r4_1_reuse_two_counted(void)
{
    for (int order = 0; order < 2; order++) {
        u64 cv = 0x42000 + order * 0x100;
        old_object_0x200(cv);
        CHECK(cvbroad(cv, 2 * INC, 0) == 0, "o%d: cvbroad counted something", order);
        u32 l1 = order ? 2 * INC : 1 * INC, l2 = order ? 1 * INC : 2 * INC;
        long r1 = cvwait(cv, l1, 0, 1), r2 = cvwait(cv, l2, 0, 1);
        CHECK(r1 == 0 && r2 == 0, "o%d: first (L 0x%x) returned %ld, second (L 0x%x) returned %ld, want 0 and 0", order, l1, r1, l2, r2);
    }
}
/* finding 2: the old timeout is less than 10 s old (fake clock), then the address is reused and broadcast at L == ks: X (L 0x100) must still return 0 */
static void r4_2_reuse_within_10s(void)
{
    u64 cv = 0x42200; fake_now = 700000000000ul; psy_test_clock = fake_clock;
    CHECK(cvwait_ns(cv, 1 * INC, 0, 1000000) == -60, "T did not time out");
    fake_now += 1000000000ul; /* 1 s later: well inside the 10 s pin */
    cvbroad(cv, 1 * INC, 0);
    long x = cvwait(cv, 1 * INC, 0, 1);
    psy_test_clock = 0;
    CHECK(x == 0, "X returned %ld: no uncounted record within 10 s of an old timeout", x);
}
/* finding 3: a signal (L 0x100) left a counted prepost for V (L 0x100); the broadcast (L 0x200, S 0x100) then counted one more waiter and left bmiss 1
 * (bseq 0x200). V comes in first: it must take the prepost, because W (L 0x200) can take only the record. */
static void r4_3_cpre_before_bmiss(void)
{
    u64 cv = 0x42300;
    CHECK(cvsignal(cv, 1 * INC, 0) == INC, "signal");
    CHECK(cvbroad(cv, 2 * INC, 1 * INC) == INC, "broadcast");
    CHECK(bmiss_of(cv) == 1, "bmiss %d, want 1", bmiss_of(cv));
    long v = cvwait(cv, 1 * INC, 0, 1);
    long w = cvwait(cv, 2 * INC, 1 * INC, 1);
    CHECK(v == 0 && w == 0, "V returned %ld, W returned %ld, want 0 and 0 (V took the record and W found no wake)", v, w);
}
/* finding 5: ks 0x100 (an old exit), the broadcast (L 0x200, S 0) counts one late waiter (bmiss 1) and also leaves ub 1. The late waiter X (L 0x200)
 * must use bmiss, not ub, so that bmiss does not stay pinned after every counted waiter has returned. */
static void r4_5_ub_after_bmiss(void)
{
    u64 cv = 0x42500;
    cvsignal(cv, 1 * INC, 0); cvwait(cv, 1 * INC, 0, 2); /* old object: ks 0x100, kl 0x100, idle */
    CHECK(cvbroad(cv, 2 * INC, 0) == INC, "broadcast");
    CHECK(bmiss_of(cv) == 1, "bmiss %d, want 1", bmiss_of(cv));
    long x = cvwait(cv, 2 * INC, 0, 1);
    CHECK(x == 0, "X returned %ld", x);
    CHECK(bmiss_of(cv) == 0, "bmiss %d stays pinned after the counted waiter returned", bmiss_of(cv));
}

/* round 5, finding 1: a waiter that both the ub record and a counted cpre cover must take the cpre first, or the cpre stays with nobody to take it (cpn 1 for ever).
 * A: T times out; signal (L 0x200) leaves a cpre; broadcast (L 0x300, S 0x100) leaves a record; Y (L 0x300) then X (L 0x200) wait. */
static void r5_A(void)
{
    u64 cv = 0x42600;
    CHECK(cvwait_ns(cv, 1 * INC, 0, 1000000) == -60, "T did not time out");
    cvsignal(cv, 2 * INC, 0);
    cvbroad(cv, 3 * INC, 1 * INC);
    long y = cvwait(cv, 3 * INC, 0, 1);
    long x = cvwait(cv, 2 * INC, 0, 1);
    CHECK(cpn_of(cv) == 0 && slot_is_free(cv), "Y %ld, X %ld: cpn %d, free %d, want cpn 0 and free 1", y, x, cpn_of(cv), slot_is_free(cv));
}
/* B: the r4_1 setup (reused address, broadcast L 0x200 S 0 leaves ub 2), X1 waits, a signal (L 0x200) leaves a cpre, X2 waits */
static void r5_B(void)
{
    u64 cv = 0x42700;
    old_object_0x200(cv);
    cvbroad(cv, 2 * INC, 0);
    long x1 = cvwait(cv, 1 * INC, 0, 1);
    cvsignal(cv, 2 * INC, 0);
    long x2 = cvwait(cv, 2 * INC, 0, 1);
    CHECK(cpn_of(cv) == 0 && slot_is_free(cv), "X1 %ld, X2 %ld: cpn %d, free %d, want cpn 0 and free 1", x1, x2, cpn_of(cv), slot_is_free(cv));
}

/* ---- 10.INIX-880 ---- */
static int ub_of(u64 cv) { dx_lock(&psy_l); struct psy *p = psy_get(cv); int m = p->ub; dx_unlock(&psy_l); return m; }

/* a cond var that ended at ks = kl = 0x200 after two counted signals and two taken waiters, idle; libpthread's S is 0x200 */
static void ended_at_0x200(u64 cv)
{
    CHECK(cvsignal(cv, 1 * INC, 0) == INC, "setup signal 1");
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "setup wait 1");
    CHECK(cvsignal(cv, 2 * INC, 1 * INC) == INC, "setup signal 2");
    CHECK(cvwait(cv, 2 * INC, 1 * INC, 2) == 0, "setup wait 2");
}
/* case 4: a stale signaller that read L 0x100, S 0 before all that must not re-sync ks to 0 (S would pass L). The clock does not move. */
static void r880_4_stale_signaller(void)
{
    fake_now = 800000000000ul; psy_test_clock = fake_clock;
    u64 cv = 0x43000;
    ended_at_0x200(cv);
    long r = cvsignal(cv, 1 * INC, 0);
    CHECK(r == 0, "a stale cvsignal returned 0x%lx, want 0 (ks was re-synced back)", r);
    cv = 0x43100;
    ended_at_0x200(cv);
    r = cvbroad(cv, 1 * INC, 0);
    CHECK(r == 0, "a stale cvbroad returned 0x%lx, want 0", r);
    /* control: 60 ms later the address is a new object */
    cv = 0x43200;
    ended_at_0x200(cv);
    fake_now += 60000000ul;
    r = cvsignal(cv, 1 * INC, 0);
    CHECK(r == INC, "reuse after 60 ms: cvsignal returned 0x%lx, want 0x100", r);
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "reuse after 60 ms: the waiter slept");
    psy_test_clock = 0;
}

/* case 6: on a frozen clock the 50 ms takeover floor never passes, so the overflow table must still stop at a hard cap */
static void r880_6_burst_bounded(void)
{
    fake_now = 2000000000000ul; psy_test_clock = fake_clock;
    for (u64 i = 0; i < 2000; i++) cvwait_ns(0x70000000 + i * 64, 1 * INC, 0, 20000);
    int n = psy_test_more_count();
    psy_test_clock = 0;
    CHECK(n <= 512, "2000 timeouts on a frozen clock made %d overflow slots, cap 512", n);
}

/* case 7: the uncounted record ages out. The old object ends at ks 0x100, idle; the address is reused 60 ms later and a broadcast (L 0x100, S 0) leaves ub 1. */
static void ub_setup(u64 cv)
{
    CHECK(cvsignal(cv, 1 * INC, 0) == INC, "setup signal");
    CHECK(cvwait(cv, 1 * INC, 0, 2) == 0, "setup wait");
    fake_now += 60000000ul;
    CHECK(cvbroad(cv, 1 * INC, 0) == 0, "setup broadcast");
}
static void r880_7_ub_ages(void)
{
    fake_now = 3000000000000ul; psy_test_clock = fake_clock;
    u64 cv = 0x44000;
    ub_setup(cv);
    CHECK(ub_of(cv) == 1, "ub %d, want 1", ub_of(cv));
    fake_now += 11000000000ul;
    long r = cvwait_ns(cv, 1 * INC, 0, 1000000);
    CHECK(r == -60, "a waiter took a record older than 10 s: returned %ld", r);
    CHECK(ub_of(cv) == 0, "ub %d, want 0 after 11 s", ub_of(cv));
    /* a waiter far past the record ends it */
    cv = 0x44100;
    ub_setup(cv);
    CHECK(ub_of(cv) == 1, "second cv: ub %d, want 1", ub_of(cv));
    u32 own_l = 1 * INC + (1u << 30) + INC;
    cvwait_ns(cv, own_l, own_l - INC, 1000000);
    CHECK(ub_of(cv) == 0, "a waiter far past the record left ub %d", ub_of(cv));
    psy_test_clock = 0;
}

int main(void)
{
    r2_reuse_with_sleeper();
    r2_reuse_idle_then_waiter();
    r2_reuse_signal_first();
    r2_prepost_tag();
    r2_overflow_bounded();
    r2_signal_upto();
    f1_signal_after_broadcast();
    f2_two_presignals();
    f3_takeover_keeps_ks();
    f4_broadcast_n0_wakes();
    s_word_keeps_record();
    sleeper_above_broadcast();
    wake_in_timeout_window();
    timed_out_not_late();
    record_ages_out();
    concurrent_broadcasts();
    clrprepost_no_slot();
    repro1_timeout_then_broadcast();
    repro2_signal_then_broadcast();
    repro3_concurrent_broadcasts();
    repro4_eintr();
    broadcast_before_wait();
    newer_after_record();
    broadcast_after_wait();
    record_lifetime();
    keeps_old_behaviour();
    r3_1a_timeouts();
    r3_1b_signals();
    r3_2_reuse_eq();
    r3_3_merge_steals_early();
    r3_4_forced_takeover();
    r4_1_reuse_two_counted();
    r4_2_reuse_within_10s();
    r4_3_cpre_before_bmiss();
    r4_5_ub_after_bmiss();
    r5_A();
    r5_B();
    r880_4_stale_signaller();
    r880_6_burst_bounded();
    r880_7_ub_ages();
    printf(fails ? "psynch877: %d FAILED\n" : "psynch877: all passed\n", fails);
    return fails != 0;
}
