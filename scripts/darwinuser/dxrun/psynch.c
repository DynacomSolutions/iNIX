/* psynch: the kernel half of libpthread mutexes and condition variables (split out of thread.c by 10.INIX-877 so a host test can build it). */
#ifdef DX_PSYNCH_HOST
#include "psynch_host.h"
#else
#include "dx.h"
#endif

/* ---- psynch: the kernel half of libpthread's mutexes and condition variables that do not use ulock ----
 * shortcut: a small emulation, not XNU's sequence-word bookkeeping (pthread kext kern_synch.c). A first-fit mutex only needs "wake one waiter" and
 * "sleep until woken", with a prepost count so that a drop before the wait is not lost: the waiter retries the lock itself. A condition variable
 * counts signals not yet consumed; cvsignal and cvbroad return the S-word increments of the waiters they released (PTHRW_INC each), which is what
 * _pthread_cond_updateval adds. 10.INIX-879: cvwait, cvsignal and cvbroad follow XNU's ksyn model (a kernel-side S word, ks, and "upto" wakes). Spurious wake-ups are allowed by POSIX and retried by libpthread. Fair-share mutexes (the kernel hands the lock over)
 * and a cvwait that asks the kernel to drop a fair-share mutex are not emulated. */
/* one sleeper, on its own stack while it sleeps in psy_wait (linked under psy_l). 10.INIX-877: own_l is the L word of a cvwait sleeper, so a
 * cvbroad can wake exactly the sleepers its L covers, as XNU's ksyn_queue "upto" does; has_l is 0 for mutex waits, which have no L. woken is
 * set under psy_l by the waker; the sleeper reads it under psy_l before every sleep, so a wake cannot fall between its check and its sleep. */
struct psy_node { struct psy_node *next; u32 own_l, own_s; int has_l, woken; };
/* one counted cv prepost: cnt wakes with the tag of the signal's L (dx_alloc, freed by dx_free when its last wake is taken or the slot is cleared) */
struct psy_cpre { struct psy_cpre *next; u32 tag; int cnt; };
#define PSY_INC 0x100u
struct psy {
    u64 addr; volatile int seq; int pending, waiters; struct psy *next;
    struct psy_node *sleepers;
    /* 10.INIX-879: ks is the kernel-side S word (XNU kw_sword): the S that libpthread will hold once every exit and wake already decided here is
     * added to it. It leads the S that a call passes in, because libpthread adds INC for a timeout or EINTR only after the syscall returns, and the
     * result of a cvsignal or cvbroad only after that returns. A broadcast counts n = L - max(ks, S), so it never counts a waiter that has left or
     * that another wake already claimed, and two broadcasts at once never count one waiter twice. ks_ok is 0 until a call has given an S.
     * INVARIANT: every waiter counted in L - S is woken or recorded (bmiss) exactly once; a spurious extra wake is allowed, a lost wake is not. */
    u32 ks; int ks_ok;
    /* 10.INIX-877: kl is the highest L the kernel has seen for the slot (XNU kw_lword), kl_ok is 0 until a call has given one. The slot
     * re-syncs ks to a call's S (address reuse) only when ks has not passed kl (see psy_cv_reuse). */
    u32 kl; int kl_ok;
    /* 10.INIX-877: the uncounted broadcast record: ub waiters at or below ubseq may have been counted by a broadcast that ks could not show (a reused
     * address whose new L equals the old ks). It does not pin the slot and it survives a re-sync of ks (psy_cv_reuse). A waiter with own_l <= ubseq takes
     * one at entry, but only after the bmiss check, and inside the ub branch a counted cpre with a tag below ubseq + INC goes before the record, so the pinning records go first. A spurious wake is allowed. */
    u32 ubseq; int ub;
    /* 10.INIX-880: ub_t is the time (PSY_CLOCK) of the last set or raise of ub. A record older than PSY_KS_PIN_NS ends, as does one that a waiter
     * is far past (2^30), like bmiss. Remaining risk: a late waiter delayed more than 10 s sleeps, as with XNU's 10 s pin. */
    u64 ub_t;
    /* 10.INIX-880: ks_mt is the time (PSY_CLOCK) of the last move of ks of any kind (a raise to an S, an exit, a signal, a broadcast, a re-sync); 0 if none.
     * An address is a new object only if ks has been still for PSY_RESYNC_NS (see psy_cv_reuse). */
    u64 ks_mt;
    u64 ks_t; /* time (PSY_CLOCK) of the last timeout or EINTR exit that made ks lead S; 0 if none. A signal or broadcast does not set it: its result reaches libpthread within one call pair, so it needs no pin */
    /* 10.INIX-879: cvsignal preposts, as XNU's ksyn prepost list: each carries the signal's L (the uptoseq tag), and only a waiter with own_l at or
     * below the tag takes it, so a waiter that was counted after the signal read L cannot steal the wake of an older one. cpre holds counted
     * preposts (the gate was open: ks moved): one list node per tag with a count, no limit and no merging, so a wake is never moved to another
     * tag. The total count is bounded by L - ks through the gate. u_ok/u_tag is one uncounted prepost (the gate was closed, no sleeper took the
     * signal): it does not move ks, one waiter below its tag may take it, and the highest tag is kept. */
    struct psy_cpre *cpre; int cpn; /* 10.INIX-877: a list that grows with the signals (see psy_cpre_add), cpn is its length */
    int u_ok; u32 u_tag;
    /* 10.INIX-877: the broadcast record (XNU keeps the broadcast sequence per condition variable, pthread kext kern_synch.c: ckwq->kw_lword
     * and the cvbroad "prepost" of waiters that arrive late). bmiss is how many counted waiters were not yet inside psy_wait; bseq is the
     * highest L of those broadcasts. A waiter that arrives later with its own L at or below bseq was counted, so it returns at once. */
    u32 bseq; int bmiss;
};
static struct psy psys[256];
static u64 mono_ns(void)
{
    struct l_timespec t; lsys2(L_clock_gettime, 1 /* CLOCK_MONOTONIC */, &t);
    return (u64)t.tv_sec * 1000000000ul + (u64)t.tv_nsec;
}
/* 10.INIX-879: the clock for the ks age of a slot; the host test replaces it (psynch_host.h) */
#ifndef PSY_CLOCK
#define PSY_CLOCK() mono_ns()
#endif
/* 10.INIX-879: XNU keeps a freed ksyn wait queue on its free list for 10 s (the deadline) before it reuses it; the pin copies that. Remaining
 * risk: a timeout or EINTR exit older than that, whose S update libpthread has not yet added, is lost on a takeover, and a later cvbroad may then
 * count that waiter once more (a spurious wake of a waiter that is not there, or a late waiter that gets a record it should not). The limit takeover
 * below ignores the pin for the oldest idle slot once its ks is older than PSY_TAKEOVER_NS, with the same risk. */
#define PSY_KS_PIN_NS 10000000000ul /* a slot whose ks led S less than this long ago is not taken over */
#define PSY_RESYNC_NS 50000000ul /* 10.INIX-880: psy_cv_reuse re-syncs ks only if ks has not moved for this long */
#define PSY_MORE_HARD 512 /* 10.INIX-880: from this many overflow slots on, the oldest idle slot is taken over whatever its ks age */
#define PSY_MORE_MAX 256 /* overflow slots at most; at the limit the oldest idle slot is taken over if its ks is older than PSY_TAKEOVER_NS */
#define PSY_TAKEOVER_NS 50000000ul /* at the limit the oldest idle slot is taken over by force only if its ks led S more than this long ago */
static struct psy *psy_more; /* overflow slots, never freed or moved: a sleeper waits on its slot's seq */
static int psy_more_n;
DX_LOCK(psy_l);
#ifndef PSY_HOOK
#define PSY_HOOK() ((void)0)
#endif

/* the slot of addr (psy_l held). 10.INIX-750: with the Mac's mutex policy (first-fit psynch mutexes, dx_bsdthread_register) every contended
 * mutex and condition variable comes here, and a program makes them by the thousand (Node's libuv). A slot holds only its sleepers (waiters, seq)
 * and wakes not yet taken (pending); every answer is built from the call's own sequence words. So a slot with neither is no longer tied to its
 * object, even one that still exists, and a lookup takes it over (the object gets a fresh slot when it is next contended). A slot with a sleeper
 * or a pending wake is never taken over: dxrun cannot rebuild that from libpthread's words. With no idle slot left, an overflow slot is added.
 * Slots keep their address until taken over, so the probe chain of other addresses stays whole.
 * 10.INIX-877: a slot with a live broadcast record (bmiss > 0) is not taken over either: the record covers a counted waiter that is still on
 * its way into cvwait, and a fresh slot would lose it. The record ends when its late waiters have all arrived, at cvclrprepost, or when a
 * waiter arrives far past it (psy_wait). The S word of a later waiter does not end it: S shows the broadcaster updated S, not that the
 * counted late waiters arrived.
 * 10.INIX-879: a slot whose ks led S less than PSY_KS_PIN_NS ago is not taken over either: a takeover resets ks, and a later cvbroad would
 * count a waiter that already left. An idle slot older than that may be taken over, so no slot stays pinned. If every slot is recent, the
 * table is full as before: an overflow slot is added (the same path as with no idle slot today). */
/* 1 if the slot may be taken over as far as ks goes: it never led S, or did so long enough ago (the clock is read at most once per lookup) */
static int psy_ks_old(struct psy *q, u64 *now, int *have)
{
    if (!q->ks_ok || !q->ks_t) return 1;
    if (!*have) { *now = PSY_CLOCK(); *have = 1; }
    return *now - q->ks_t >= PSY_KS_PIN_NS;
}

static void psy_cpre_clear(struct psy *p)
{
    while (p->cpre) { struct psy_cpre *c = p->cpre; p->cpre = c->next; dx_free(c); }
    p->cpn = 0;
}

/* 1 if nothing ties the slot to its object: no sleeper, mutex prepost, broadcast record or counted cv prepost (an uncounted prepost may go) */
static int psy_free(struct psy *q) { return !q->waiters && !q->pending && !q->bmiss && !q->cpn; }

static struct psy *psy_get(u64 addr)
{
    u32 h = (u32)((addr >> 3) * 2654435761u) & 255;
    struct psy *idle = 0, *oldest = 0;
    u64 now = 0; int have_now = 0;
    for (u32 i = 0; i < 256; i++) {
        struct psy *q = &psys[(h + i) & 255];
        if (q->addr == addr) return q;
        if (!q->addr) { if (!idle) idle = q; break; }
        if (psy_free(q)) { if (!oldest || q->ks_t < oldest->ks_t) oldest = q; if (!idle && psy_ks_old(q, &now, &have_now)) idle = q; }
    }
    for (struct psy *q = psy_more; q; q = q->next) {
        if (q->addr == addr) return q;
        if (psy_free(q)) { if (!oldest || q->ks_t < oldest->ks_t) oldest = q; if (!idle && psy_ks_old(q, &now, &have_now)) idle = q; }
    }
    /* 10.INIX-877: at the limit the oldest idle slot is taken over by force only if its ks is older than PSY_TAKEOVER_NS (a younger one may
     * still have a timeout in flight, whose S update would then be lost); else an overflow slot is added */
    if (!idle && psy_more_n >= PSY_MORE_MAX && oldest) {
        if (!have_now) { now = PSY_CLOCK(); have_now = 1; }
        if (!oldest->ks_ok || !oldest->ks_t || now - oldest->ks_t >= PSY_TAKEOVER_NS) idle = oldest;
    }
    /* 10.INIX-880: a hard cap. On a frozen or slow clock the 50 ms floor never passes and the table would grow without a limit. Past
     * PSY_MORE_HARD the floor gives way. Risk: the ks of that slot is lost, which gives at most a spurious wake. With no free slot at all
     * an overflow slot is still added (then every slot holds a sleeper or a record). */
    if (!idle && psy_more_n >= PSY_MORE_HARD && oldest) idle = oldest;
    if (!idle) { idle = dx_alloc(sizeof *idle); memset(idle, 0, sizeof *idle); idle->next = psy_more; psy_more = idle; psy_more_n++; }
    idle->addr = addr; idle->bseq = 0; idle->ks = 0; idle->ks_ok = 0; idle->ks_t = 0; idle->ks_mt = 0; psy_cpre_clear(idle); idle->u_ok = 0;
    idle->kl = 0; idle->kl_ok = 0; idle->ub = 0; idle->ubseq = 0; idle->ub_t = 0;
    return idle;
}

/* the existing slot of addr, or 0: never creates or takes over a slot (psy_l held) */
static struct psy *psy_find(u64 addr)
{
    u32 h = (u32)((addr >> 3) * 2654435761u) & 255;
    for (u32 i = 0; i < 256; i++) {
        struct psy *q = &psys[(h + i) & 255];
        if (q->addr == addr) return q;
        if (!q->addr) break;
    }
    for (struct psy *q = psy_more; q; q = q->next) if (q->addr == addr) return q;
    return 0;
}

/* take the sleeper off its slot (psy_l held) */
static void psy_unlink(struct psy *p, struct psy_node *nd)
{
    for (struct psy_node **pp = &p->sleepers; *pp; pp = &(*pp)->next) if (*pp == nd) { *pp = nd->next; break; }
    p->waiters--;
}

/* bring ks up to an S word that a call passed in (psy_l held); S never goes back, ks never goes below it (wrap-safe) */
static void psy_ks_sync(struct psy *p, u32 s)
{
    if (!p->ks_ok || (int)(s - p->ks) > 0) { p->ks = s; p->ks_ok = 1; p->ks_mt = PSY_CLOCK(); }
}

/* a new condition variable at the address of a destroyed one (libpthread tells the kernel nothing on destroy): its words restart low while ks kept
 * the old, higher S. On a slot that is idle, an L below ks cannot belong to the old object (a live L is never behind the released count), so ks
 * starts again from the S of the call. 10.INIX-877: only if ks has not passed kl, the highest L the kernel saw (XNU kw_lword): a ks ahead of
 * kl means exits or wakes of the live object are in flight (S not yet updated), and a late waiter with a stale S must not take ks back to it.
 * A slot that is not idle keeps ks; the gate in psy_cvsignal then only decides the return value. Every call records its L in kl.
 * 10.INIX-880: and only if ks has been still for PSY_RESYNC_NS (ks_mt): a signaller or broadcaster that read L and S just before the
 * last moves of ks is stale, not a new object, and a re-sync would take ks behind libpthread's S. A new object at a reused address needs
 * longer than that to be made. Remaining risk: a stale caller delayed more than 50 ms can still re-sync. */
static void psy_cv_reuse(struct psy *p, u32 l, u32 s)
{
    if (p->ks_ok && p->kl_ok && !p->sleepers && !p->bmiss && !p->cpn && !p->pending && (int)(l - p->ks) < 0 && (int)(p->ks - p->kl) >= 0
        && (!p->ks_mt || PSY_CLOCK() - p->ks_mt >= PSY_RESYNC_NS)) {
        p->ks = s; p->ks_mt = PSY_CLOCK(); p->u_ok = 0; p->kl = l; p->kl_ok = 1;
        return;
    }
    if (!p->kl_ok || (int)(l - p->kl) > 0) { p->kl = l; p->kl_ok = 1; }
}

/* add a counted cv prepost with the tag of the signal's L (psy_l held). 10.INIX-877: one list node per tag, no limit and no merging. Each counted
 * signal adds one wake and the gate lets at most L - ks of them through, so the total count is bounded by the counted waiters. */
static void psy_cpre_add(struct psy *p, u32 tag)
{
    for (struct psy_cpre *c = p->cpre; c; c = c->next) if (c->tag == tag) { c->cnt++; return; }
    struct psy_cpre *c = dx_alloc(sizeof *c);
    c->next = p->cpre; c->tag = tag; c->cnt = 1; p->cpre = c; p->cpn++;
}

/* a waiter with L own_l takes a cv prepost whose tag is at or above own_l: a counted one (lowest tag first), else the uncounted one (psy_l held) */
static int psy_cpre_take_counted(struct psy *p, u32 own_l, int limited, u32 limit)
{
    struct psy_cpre *b = 0, **bp = 0;
    for (struct psy_cpre **pp = &p->cpre; *pp; pp = &(*pp)->next)
        if ((int)(own_l - (*pp)->tag) <= 0 && (!b || (int)((*pp)->tag - b->tag) < 0)) { b = *pp; bp = pp; }
    if (b && limited && (int)(b->tag - limit) >= 0) b = 0; /* the lowest eligible tag is not below the limit */
    if (b) { if (--b->cnt == 0) { *bp = b->next; dx_free(b); p->cpn--; } return 1; }
    return 0;
}
static int psy_cpre_take(struct psy *p, u32 own_l)
{
    if (psy_cpre_take_counted(p, own_l, 0, 0)) return 1;
    if (p->u_ok && (int)(own_l - p->u_tag) <= 0) { p->u_ok = 0; return 1; }
    return 0;
}

/* a mutex prepost for a mutex waiter, a tagged cv prepost for a cv waiter (psy_l held) */
static int psy_pre_take(struct psy *p, struct psy_node *nd)
{
    if (nd->has_l) return psy_cpre_take(p, nd->own_l);
    if (p->pending > 0) { p->pending--; return 1; }
    return 0;
}

/* the sleeper leaves without a wake (psy_l held). 10.INIX-831/877: a wake that arrived in the window between the futex return and this lock
 * (its own flag, or a pending wake) is consumed and counts as a normal wake: returning an error with it would lose it.
 * 10.INIX-879: a cvwait sleeper that leaves by timeout or EINTR is added to ks at once, as XNU takes it off the queue: libpthread adds INC to S
 * only after this returns, and a cvbroad in between must not count the sleeper. Both errors are the same here. */
static long psy_leave(struct psy *p, struct psy_node *nd, long err)
{
    if (nd->woken || psy_pre_take(p, nd)) {
        psy_unlink(p, nd); dx_unlock(&psy_l); return 0;
    }
    if (nd->has_l) { psy_ks_sync(p, nd->own_s); p->ks += PSY_INC; p->ks_t = p->ks_mt = PSY_CLOCK(); }
    psy_unlink(p, nd); dx_unlock(&psy_l);
    return err;
}

/* wait for a wake on addr; ns 0 means no timeout. Returns 0, -60 (ETIMEDOUT) or -4 (EINTR) */
static long psy_wait(u64 addr, u64 ns, int cv, u32 own_l, u32 own_s)
{
    u64 end = ns ? mono_ns() + ns : 0;
    dx_lock(&psy_l);
    struct psy *p = psy_get(addr);
    /* 10.INIX-877 (psynch_cvwait only): own_l is the L word of the call's cvlsgen. libpthread has already added this waiter to L
     * (_pthread_cond_wait: lcntval += PTHRW_INC before the call), so own_l is the waiter's sequence, as XNU's ksyn_wait uses it. If a cvbroad
     * recorded a sequence at or past it, that broadcast counted and released this waiter before it came in: return 0 at once, never sleep.
     * The check and the link below share one psy_l hold, so a broadcast cannot fall between them. A spurious return is fine
     * (libpthread re-checks its predicate); a missed wake is not. */
    if (cv) { psy_cv_reuse(p, own_l, own_s); psy_ks_sync(p, own_s); }
    if (cv && p->bmiss) {
        int d = (int)(own_l - p->bseq);
        if (d <= 0) {
            /* a counted cv prepost with a lower tag than the record is the wake of an earlier signal for this waiter or an older one: take it
             * first, so a later waiter that only the record covers (its own_l is above that tag) still finds the record */
            if (psy_cpre_take_counted(p, own_l, 1, p->bseq)) { dx_unlock(&psy_l); return 0; }
            if (--p->bmiss == 0) p->bseq = 0;
            dx_unlock(&psy_l);
            return 0;
        }
        /* ageing: a waiter more than 2^30 past the record cannot be one the broadcast counted (counted L words are at or below bseq and
         * libpthread's words move by PTHRW_INC); the record is stale (its waiter timed out or left), so it must not pin the slot */
        if (d > (1 << 30)) { p->bmiss = 0; p->bseq = 0; }
    }
    /* 10.INIX-880: the uncounted record ages out: a waiter far past it, or a record older than the pin time, ends it (the clock is read only with a record) */
    if (cv && p->ub > 0 && ((int)(own_l - p->ubseq) > (1 << 30) || PSY_CLOCK() - p->ub_t >= PSY_KS_PIN_NS)) { p->ub = 0; p->ubseq = 0; p->ub_t = 0; }
    if (cv && p->ub > 0 && (int)(own_l - p->ubseq) <= 0) {
        /* 10.INIX-879 round 5: a counted cpre with a tag below ubseq + INC goes first: nobody could take it after this waiter took the record */
        if (psy_cpre_take_counted(p, own_l, 1, p->ubseq + PSY_INC)) { dx_unlock(&psy_l); return 0; }
        if (--p->ub == 0) { p->ubseq = 0; p->ub_t = 0; }
        dx_unlock(&psy_l);
        return 0;
    }
    struct psy_node nd = { p->sleepers, own_l, own_s, cv, 0 };
    p->sleepers = &nd;
    p->waiters++;
    for (;;) {
        if (nd.woken) { psy_unlink(p, &nd); dx_unlock(&psy_l); return 0; }
        if (psy_pre_take(p, &nd)) { psy_unlink(p, &nd); dx_unlock(&psy_l); return 0; }
        int seq = p->seq;
        dx_unlock(&psy_l);
        struct l_timespec ts = { 0, 0 };
        if (ns) {
            u64 now = mono_ns();
            if (now >= end) { PSY_HOOK(); dx_lock(&psy_l); return psy_leave(p, &nd, -60); }
            ts.tv_sec = (i64)((end - now) / 1000000000ul); ts.tv_nsec = (i64)((end - now) % 1000000000ul);
        }
        if (dx_futex_wait_sig(&p->seq, seq, ns ? &ts : NULL) == -4 && dx_sig_held()) {
            /* 10.INIX-831: a signal for this thread: XNU's psynch wait ends with EINTR, and libpthread waits again after the handler */
            PSY_HOOK(); dx_lock(&psy_l); return psy_leave(p, &nd, -4);
        }
        dx_lock(&psy_l);
    }
}

/* release one waiter of a mutex (psy_cvsignal does the same for a condition variable); returns how many were waiting */
static int psy_wake(u64 addr, int prepost)
{
    dx_lock(&psy_l);
    struct psy *p = psy_get(addr);
    int free_n = 0;
    for (struct psy_node *q = p->sleepers; q; q = q->next) if (!q->woken) free_n++;
    int w = free_n - p->pending;
    if (w < 0) w = 0;
    int k = w < 1 ? w : 1;
    if (k == 0 && prepost && p->pending < 1) k = 1; /* nobody inside yet: let the next waiter through */
    /* 10.INIX-705: a mutex drop always stands for one waiter the user-space unlock took off the count (ugen += PTHRW_INC), so preposts add up:
     * two drops before two late waiters arrive must let both through, or the second sleeps for ever with nobody left to drop for it */
    else if (k == 0 && prepost == 2) k = 1;
    p->pending += k;
    p->seq++;
    dx_unlock(&psy_l);
    if (k) dx_futex_wake(&p->seq, 0x7fffffff);
    return w;
}

/* psynch_cvsignal (10.INIX-879): one counted waiter is released and libpthread adds INC to S from our return, so ks moves by INC at once.
 * The sleeper is the one with the lowest own L at or below l (XNU uptoseq: a waiter above l came after the signaller read L). With none
 * inside, the wake is kept as a counted prepost tagged with l (the 705 rule: one per counted waiter not yet inside); only a waiter with own_l <= l
 * takes it. The gate (l - ks > 0, XNU's kw_lword != kw_sword) decides the return value only, never the wake: when ks is ahead of l (every
 * counted waiter is released, or ks is stale after address reuse) the call returns 0, so S never passes L, but an eligible sleeper is still woken
 * (a spurious wake is allowed) and with none inside an uncounted prepost is kept. Returns the S increment for libpthread: PSY_INC or 0. */
static u32 psy_cvsignal(u64 addr, u32 l, u32 s)
{
    dx_lock(&psy_l);
    struct psy *p = psy_get(addr);
    psy_cv_reuse(p, l, s);
    psy_ks_sync(p, s);
    int open = (int)(l - p->ks) > 0;
    struct psy_node *best = 0;
    for (struct psy_node *q = p->sleepers; q; q = q->next)
        if (q->has_l && !q->woken && (int)(q->own_l - l) <= 0 && (!best || (int)(q->own_l - best->own_l) < 0)) best = q;
    if (open) { p->ks += PSY_INC; p->ks_mt = PSY_CLOCK(); }
    if (best) best->woken = 1;
    else if (open) psy_cpre_add(p, l);
    else if (!p->u_ok || (int)(l - p->u_tag) > 0) { p->u_ok = 1; p->u_tag = l; }
    p->seq++;
    dx_unlock(&psy_l);
    dx_futex_wake(&p->seq, 0x7fffffff);
    return open ? PSY_INC : 0;
}

/* psynch_cvbroad: libpthread read L = l and S = s. n = l - max(ks, s) (in INC units) is how many waiters this broadcast must release that no
 * earlier exit or wake took off the count; the caller adds n to S, and ks moves with it. Every inside sleeper whose own L is at or below l is
 * woken (XNU "upto"; a sleeper above l came after the broadcaster read L). The counted waiters not inside yet (n - woken) incremented L and have
 * not entered psynch_cvwait; they go into the record, and each returns at once when it arrives. Returns n, the diffgen XNU hands back.
 * shortcut: XNU also reads U from cvudgen (diffgen = L - max(U, S)); dxrun ignores a[2] because its layout is not checked here. */
static int psy_cvbroad(u64 addr, u32 l, u32 s)
{
    dx_lock(&psy_l);
    struct psy *p = psy_find(addr);
    if (!p) {
        if ((int)(l - s) <= 0) { dx_unlock(&psy_l); return 0; }
        p = psy_get(addr);
    }
    psy_cv_reuse(p, l, s);
    psy_ks_sync(p, s);
    int n = (int)(l - p->ks) > 0 ? (int)((l - p->ks) >> 8) : 0;
    /* n == 0: nothing new is counted, but a sleeper that L covers may still be inside (a spurious wake is allowed), so the wake loop runs */
    if (n > 0) { p->ks = l; p->ks_mt = PSY_CLOCK(); }
    int covered = 0;
    for (struct psy_node *q = p->sleepers; q; q = q->next)
        if (q->has_l && !q->woken && (int)(q->own_l - l) <= 0) { q->woken = 1; covered++; }
    int miss = n - covered;
    if (miss > 0) {
        /* ageing: a record far behind this broadcast cannot cover a waiter that is still to come */
        if (p->bmiss && (int)(l - p->bseq) > (1 << 30)) p->bmiss = 0;
        if (!p->bmiss || (int)(l - p->bseq) > 0) p->bseq = l;
        p->bmiss += miss;
    }
    /* 10.INIX-877: the uncounted record. l - s waiters were counted by libpthread and not yet taken off S; n + covered of them are shown by ks.
     * The rest may be late waiters ks cannot show (a reused address whose new L equals the old ks gives n 0), or waiters that left by a timeout
     * whose S update is in flight. The two cannot be told apart, so the record is always made: it pins nothing, and a spurious wake is allowed. */
    if ((int)(l - s) > 0) {
        int u = (int)((l - s) >> 8) - (n > covered ? n : covered);
        if (u > 0) {
            u64 now = PSY_CLOCK();
            if (p->ub > 0 && ((int)(l - p->ubseq) > (1 << 30) || now - p->ub_t >= PSY_KS_PIN_NS)) { p->ub = 0; p->ubseq = 0; }
            p->ub_t = now;
            if (p->ub <= 0 || (int)(l - p->ubseq) > 0) p->ubseq = l;
            if (u > p->ub) p->ub = u;
        }
    }
    if (covered) p->seq++;
    dx_unlock(&psy_l);
    if (covered) dx_futex_wake(&p->seq, 0x7fffffff);
    return n;
}

/* psynch_cvclrprepost: libpthread resets the condition variable's L and S words (they may restart from 0), so a record or ks kept from the old
 * numbering would be wrong. Drop both and the cv preposts. Never creates a slot. */
static void psy_clrbroad(u64 addr)
{
    dx_lock(&psy_l);
    struct psy *p = psy_find(addr);
    if (p) { p->bmiss = 0; p->bseq = 0; p->ks_ok = 0; p->ks_mt = 0; psy_cpre_clear(p); p->u_ok = 0; p->kl_ok = 0; p->ub = 0; p->ubseq = 0; p->ub_t = 0; }
    dx_unlock(&psy_l);
}

long dx_psynch(int nr, u64 *a)
{
    switch (nr) {
    case 301: /* psynch_mutexwait(mutex, mgen, ugen, tid, flags) -> updated mgen */
        psy_wait(a[0], 0, 0, 0, 0);
        return (long)(u32)a[1];
    case 302: /* psynch_mutexdrop(mutex, mgen, ugen, tid, flags) */
        psy_wake(a[0], 2);
        return (long)(u32)a[1];
    case 303: { /* psynch_cvbroad(cv, cvlsgen (L | S << 32), cvudgen, flags, mutex, mugen, tid) */
        u32 l = (u32)a[1] & ~0xffu, s = (u32)(a[1] >> 32) & ~0xffu;
        int n = psy_cvbroad(a[0], l, s);
        return (long)((u32)n << 8);
    }
    case 304: { /* psynch_cvsignal(cv, cvlsgen, cvugen, thread_port, mutex, mugen, tid, flags) */
        return (long)psy_cvsignal(a[0], (u32)a[1] & ~0xffu, (u32)(a[1] >> 32) & ~0xffu);
    }
    case 305: { /* psynch_cvwait(cv, cvlsgen, cvugen, mutex, mugen, flags, sec, nsec) */
        u64 ns = a[6] || a[7] ? a[6] * 1000000000ul + (u32)a[7] : 0;
        /* 10.INIX-705: a mutex named here (pthread_cond_wait's npmtx: the user-space unlock saw waiters, _PTHREAD_MTX_OPT_NOTIFY) is the kernel's
         * to drop, as _psynch_cvwait does for it in XNU; without it a waiter of that mutex sleeps for ever (lldb's DWARF indexing pool) */
        if (a[3]) psy_wake(a[3], 2);
        long r = psy_wait(a[0], ns, 1, (u32)a[1] & ~0xffu, (u32)(a[1] >> 32) & ~0xffu);
        return r < 0 ? r : 0;
    }
    case 312: psy_clrbroad(a[0]); return 0; /* psynch_cvclrprepost(cv, cvgen, cvugen, cvsgen, prepocnt, preposeq, flags) */
    }
    return -78;
}


#ifdef DX_PSYNCH_HOST
/* test hook: how many overflow slots exist */
static int psy_test_more_count(void) { dx_lock(&psy_l); int n = psy_more_n; dx_unlock(&psy_l); return n; }
#endif
