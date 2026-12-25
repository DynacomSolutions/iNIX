/* 10.INIX-671: the kernel half of libpthread's read-write locks: psynch_rw_rdlock (306), psynch_rw_wrlock (307) and
 * psynch_rw_unlock (308).
 *
 * libpthread keeps a lock's state in user memory as three sequence words, L (lock attempts, with state bits), S (grants)
 * and U (unlocks), each counting in units of PTHRW_INC (0x100). A thread enters the kernel only to block, after it has
 * already taken its L sequence number, or as the unlocker that must hand the lock on (U == S with a writer involved). The
 * kernel queues blocked readers and writers in sequence order, and on an unlock grants the lowest waiter: one writer, or
 * every reader below the lowest writer. Each woken thread returns the "update bits" (count granted << 8 | L bits), which
 * _pthread_rwlock_updateval folds into L and S. An unlock that arrives before all L - U waiters are in the kernel is kept
 * as a prepost and served by the last of them to arrive.
 *
 * This follows the public libpthread kernel source (apple-oss-distributions/libpthread, kern/kern_synch.c: __psynch_rw_lock,
 * _psynch_rw_unlock, kwq_handle_unlock, kwq_find_rw_lowest, _kwq_handle_overlap, _kwq_handle_preposted_wakeup, and
 * kern/synch_internal.h for the bit and sequence helpers) and the user half in src/pthread_rwlock.c.
 *
 * Differences from XNU: waits cannot be interrupted (a signal handler runs and the wait resumes; libpthread retries on
 * EINTR anyway), so the interrupted-wakeup bookkeeping is not kept; a process-shared lock is keyed by address in this
 * process only; queue state for an idle lock is recycled when the table is full (XNU frees idle queues too). The retired
 * calls (longrdlock, yieldwrlock, downgrade, upgrade, unlock2) are not used by libpthread and stay unimplemented. */
#include "dx.h"

#define PTHRW_COUNT_SHIFT 8
#define PTHRW_INC (1u << PTHRW_COUNT_SHIFT)
#define PTHRW_BIT_MASK (PTHRW_INC - 1)
#define PTHRW_COUNT_MASK (~PTHRW_BIT_MASK)
#define PTHRW_MAX_READERS PTHRW_COUNT_MASK

#define PTH_RWL_KBIT 0x01
#define PTH_RWL_EBIT 0x02
#define PTH_RWL_WBIT 0x04
#define PTH_RWL_MBIT 0x40
#define PTH_RWL_IBIT 0x80
#define PTHRW_RWL_INIT PTH_RWL_IBIT
#define PTH_RWS_SBIT 0x01
#define PTH_RWS_WSVBIT 0x04
#define PTHRW_RWS_SAVEMASK PTH_RWS_WSVBIT
#define PTHRW_RWS_INIT PTH_RWS_SBIT

#define TYPE_READ 0x01
#define TYPE_WRITE 0x04
#define TYPE_MASK 0xff
#define SHFT_READ 0x0100
#define SHFT_WRITE 0x0400
#define SHFT_MASK 0xff00

#define UNLOCK_PREPOST 0x01
#define UNLOCK_PREPOST_READLOCK 0x08
#define UNLOCK_PREPOST_WRLOCK 0x20

#define KF_INITCLEARED 0x1
#define KF_OVERLAP_GUARD 0x2

enum { QR = 0, QW = 1 };

static int is_seqlower(u32 x, u32 y)
{
    x &= PTHRW_COUNT_MASK; y &= PTHRW_COUNT_MASK;
    return x < y ? (y - x) < PTHRW_MAX_READERS / 2 : (x - y) > PTHRW_MAX_READERS / 2;
}
static int is_seqlower_eq(u32 x, u32 y) { return (x & PTHRW_COUNT_MASK) == (y & PTHRW_COUNT_MASK) || is_seqlower(x, y); }
static int is_seqhigher(u32 x, u32 y)
{
    x &= PTHRW_COUNT_MASK; y &= PTHRW_COUNT_MASK;
    return x > y ? (x - y) < PTHRW_MAX_READERS / 2 : (y - x) > PTHRW_MAX_READERS / 2;
}
static int is_seqhigher_eq(u32 x, u32 y) { return (x & PTHRW_COUNT_MASK) == (y & PTHRW_COUNT_MASK) || is_seqhigher(x, y); }
static u32 diff_genseq(u32 x, u32 y)
{
    x &= PTHRW_COUNT_MASK; y &= PTHRW_COUNT_MASK;
    if (x == y) return 0;
    return x > y ? x - y : (PTHRW_MAX_READERS - y) + x + PTHRW_INC;
}
static u32 find_diff(u32 upto, u32 lowest)
{
    if (upto == lowest) return 0;
    u32 d = is_seqlower(upto, lowest) ? diff_genseq(lowest, upto) : diff_genseq(upto, lowest);
    return d >> PTHRW_COUNT_SHIFT;
}

/* a blocked thread; lives on its own stack while it waits */
struct rwe { struct rwe *next; u32 seq; volatile int done; u32 ret; };
struct rwqueue { struct rwe *head; u32 count; };
struct rwq {
    u64 addr;
    struct rwqueue q[2];
    u32 kflags;
    u32 pp_count, pp_lseq, pp_sseq;         /* prepost: an unlock that arrived before its waiters */
    u32 lastunlockseq, lastseqword, nextseqword;
};

#define NRWQ 512
static struct rwq rwqs[NRWQ];
DX_LOCK(rw_l);

static void clear_prepost(struct rwq *k) { k->pp_count = 0; k->pp_lseq = 0; k->pp_sseq = PTHRW_RWS_INIT; }

static void reinit(struct rwq *k)
{
    k->nextseqword = PTHRW_RWS_INIT;
    k->kflags &= ~KF_OVERLAP_GUARD;
    clear_prepost(k);
    k->lastunlockseq = PTHRW_RWL_INIT;
    k->lastseqword = PTHRW_RWS_INIT;
}

static int rwq_idle(struct rwq *k) { return !k->q[QR].count && !k->q[QW].count && !k->pp_count; }

static struct rwq *rwq_find(u64 addr)
{
    struct rwq *fr = 0, *idle = 0;
    for (int i = 0; i < NRWQ; i++) {
        struct rwq *k = &rwqs[i];
        if (k->addr == addr) return k;
        if (!k->addr) { if (!fr) fr = k; }
        else if (!idle && rwq_idle(k)) idle = k;
    }
    struct rwq *k = fr ? fr : idle;
    if (!k) dx_fatal("psynch rwlock: more than %d contended read-write locks", NRWQ);
    for (u32 i = 0; i < sizeof *k; i++) ((u8 *)k)[i] = 0;
    k->addr = addr;
    reinit(k);
    return k;
}

/* the lock word carries the I bit until the first unlock after a (re)initialisation: forget stale preposts once */
static int check_init(struct rwq *k, u32 lgenval)
{
    int res = (lgenval & PTHRW_RWL_INIT) != 0;
    if (res && !(k->kflags & KF_INITCLEARED)) { reinit(k); k->kflags |= KF_INITCLEARED; }
    return res;
}

static u32 qfirst(struct rwqueue *q) { return q->head ? q->head->seq : 0; }

/* sequence-ordered insert (SEQFIT); a duplicate sequence number is refused as XNU does */
static int q_insert(struct rwqueue *q, struct rwe *e)
{
    struct rwe **pp = &q->head;
    while (*pp && !is_seqhigher((*pp)->seq, e->seq)) {
        if (((*pp)->seq & PTHRW_COUNT_MASK) == (e->seq & PTHRW_COUNT_MASK)) return -16; /* EBUSY */
        pp = &(*pp)->next;
    }
    e->next = *pp; *pp = e; q->count++;
    return 0;
}

static void q_remove(struct rwqueue *q, struct rwe *e)
{
    for (struct rwe **pp = &q->head; *pp; pp = &(*pp)->next)
        if (*pp == e) { *pp = e->next; q->count--; return; }
}

/* waiters in q whose sequence is at or below upto */
static u32 q_count_tolowest(struct rwqueue *q, u32 upto)
{
    u32 n = 0;
    for (struct rwe *e = q->head; e && !is_seqhigher(e->seq, upto); e = e->next) n++;
    return n;
}

/* wake the lowest waiter of a queue with the given update bits */
static void q_signal(struct rwqueue *q, u32 bits)
{
    struct rwe *e = q->head;
    if (!e) return;
    q->head = e->next; q->count--;
    e->ret = bits;
    __atomic_store_n(&e->done, 1, __ATOMIC_RELEASE);
    dx_futex_wake(&e->done, 1);
}

static void find_rw_lowest(struct rwq *k, int flags, u32 premgen, int *typep, u32 lowest[2])
{
    int type = 0, lowtype = 0, count = 0, typenum[2] = { 0 };
    u32 numbers[2] = { 0 };
    if (k->q[QR].count || (flags & UNLOCK_PREPOST_READLOCK)) {
        type |= SHFT_READ;
        u32 fr = premgen;
        if (k->q[QR].count) { fr = qfirst(&k->q[QR]); if ((flags & UNLOCK_PREPOST_READLOCK) && is_seqlower(premgen, fr)) fr = premgen; }
        lowest[QR] = fr; numbers[count] = fr; typenum[count++] = TYPE_READ;
    } else lowest[QR] = 0;
    if (k->q[QW].count || (flags & UNLOCK_PREPOST_WRLOCK)) {
        type |= SHFT_WRITE;
        u32 fw = premgen;
        if (k->q[QW].count) { fw = qfirst(&k->q[QW]); if ((flags & UNLOCK_PREPOST_WRLOCK) && is_seqlower(premgen, fw)) fw = premgen; }
        lowest[QW] = fw; numbers[count] = fw; typenum[count++] = TYPE_WRITE;
    } else lowest[QW] = 0;
    if (count == 0) dx_fatal("psynch rwlock: unlock with nothing queued");
    u32 low = numbers[0]; lowtype = typenum[0];
    for (int i = 1; i < count; i++) if (is_seqlower(numbers[i], low)) { low = numbers[i]; lowtype = typenum[i]; }
    *typep = type | lowtype;
}

/* grant the next set: one writer, or the readers below the lowest writer (all readers if none). With UNLOCK_PREPOST the
 * calling thread, whose sequence is premgen and which is not queued, is a candidate too; *blockp says whether it was not
 * granted and must wait. */
static void handle_unlock(struct rwq *k, u32 rw_wc, u32 *updatep, int flags, int *blockp, u32 premgen)
{
    u32 lowest[2], updatebits = 0;
    int rwtype, block = 1;
    k->lastseqword = rw_wc;
    k->lastunlockseq = rw_wc & PTHRW_COUNT_MASK;
    k->kflags &= ~KF_OVERLAP_GUARD;
    find_rw_lowest(k, flags, premgen, &rwtype, lowest);
    u32 low_writer = lowest[QW];

    if ((rwtype & TYPE_MASK) == TYPE_READ) {
        u32 numneeded = 0;
        int allreaders = 0;
        if (rwtype & SHFT_WRITE) updatebits |= PTH_RWL_WBIT | PTH_RWL_KBIT;
        if (rwtype & SHFT_WRITE) {
            numneeded = q_count_tolowest(&k->q[QR], low_writer);
            /* q_count_tolowest counts up to and including low_writer; readers never share a writer's sequence */
            if ((flags & UNLOCK_PREPOST_READLOCK) && is_seqlower(premgen, low_writer)) { block = 0; numneeded++; }
        } else {
            allreaders = 1;
            k->kflags |= KF_OVERLAP_GUARD;
            numneeded = k->q[QR].count;
            if (flags & UNLOCK_PREPOST_READLOCK) { block = 0; numneeded++; }
        }
        updatebits += numneeded << PTHRW_COUNT_SHIFT;
        k->nextseqword = (rw_wc & PTHRW_COUNT_MASK) + updatebits;
        while (k->q[QR].count && (allreaders || is_seqlower(qfirst(&k->q[QR]), low_writer))) q_signal(&k->q[QR], updatebits);
    } else {
        updatebits = PTHRW_INC | PTH_RWL_KBIT | PTH_RWL_EBIT;
        if ((flags & UNLOCK_PREPOST_WRLOCK) && low_writer == premgen) {
            block = 0;
            if (k->q[QW].count) updatebits |= PTH_RWL_WBIT;
        } else {
            if (k->q[QW].count > 1 || (flags & UNLOCK_PREPOST_WRLOCK)) updatebits |= PTH_RWL_WBIT;
            q_signal(&k->q[QW], updatebits);
        }
        k->nextseqword = (rw_wc & PTHRW_COUNT_MASK) + updatebits;
    }
    *updatep = updatebits;
    if (blockp) *blockp = block;
}

/* a reader arriving after an all-readers grant (it took its L sequence before the unlocker's) gets in at once */
static int handle_overlap(struct rwq *k, int type, u32 lgenval, u32 rw_wc, u32 *ret)
{
    if (type != TYPE_READ) return 0;
    if ((k->kflags & KF_OVERLAP_GUARD) && !(rw_wc & PTHRW_RWS_SAVEMASK) && !(lgenval & PTH_RWL_WBIT)) {
        if (is_seqlower_eq(rw_wc, k->nextseqword) || is_seqhigher_eq(k->lastseqword, rw_wc)) {
            k->nextseqword += PTHRW_INC;
            *ret = PTHRW_INC | (k->nextseqword & PTHRW_BIT_MASK) | PTH_RWL_MBIT;
            return 1;
        }
    }
    return 0;
}

static int handle_prepost(struct rwq *k, int pptype, u32 lseq, u32 *ret)
{
    if (k->pp_count == 0 || !is_seqlower_eq(lseq, k->pp_lseq)) return 0;
    if (--k->pp_count > 0) return 0;
    u32 pl = k->pp_lseq, ps = k->pp_sseq, bits = 0;
    int block = 1;
    (void)pl;
    clear_prepost(k);
    k->kflags &= ~KF_INITCLEARED;
    handle_unlock(k, ps, &bits, pptype | UNLOCK_PREPOST, &block, lseq);
    if (block) return 0;
    *ret = bits;
    return 1;
}

static long rw_lock(int type, u64 addr, u32 lgenval, u32 ugenval, u32 rw_wc)
{
    u32 lockseq = lgenval & PTHRW_COUNT_MASK, ret = 0;
    int qi = type == TYPE_READ ? QR : QW;
    int pptype = type == TYPE_READ ? UNLOCK_PREPOST_READLOCK : UNLOCK_PREPOST_WRLOCK;
    (void)ugenval;
    dx_lock(&rw_l);
    struct rwq *k = rwq_find(addr);
    check_init(k, lgenval);
    if (handle_overlap(k, type, lgenval, rw_wc, &ret) || handle_prepost(k, pptype, lockseq, &ret)) {
        dx_unlock(&rw_l);
        DX_TRACE(2, "dxrun: psynch_rw_%s 0x%lx L %x S %x -> %x (no wait)\n", type == TYPE_READ ? "rdlock" : "wrlock", addr, lgenval, rw_wc, ret);
        return ret;
    }
    struct rwe e = { 0, lockseq, 0, 0 };
    if (q_insert(&k->q[qi], &e)) { dx_unlock(&rw_l); return -16; }
    dx_unlock(&rw_l);
    DX_TRACE(2, "dxrun: psynch_rw_%s 0x%lx L %x U %x S %x waits\n", type == TYPE_READ ? "rdlock" : "wrlock", addr, lgenval, ugenval, rw_wc);
    while (!__atomic_load_n(&e.done, __ATOMIC_ACQUIRE)) dx_futex_wait(&e.done, 0, 0);
    DX_TRACE(2, "dxrun: psynch_rw_%s 0x%lx L %x granted %x\n", type == TYPE_READ ? "rdlock" : "wrlock", addr, lgenval, e.ret);
    return e.ret;
}

static long rw_unlock(u64 addr, u32 lgenval, u32 ugenval, u32 rw_wc)
{
    u32 updatebits = 0, count = 0, curgen = lgenval & PTHRW_COUNT_MASK;
    dx_lock(&rw_l);
    struct rwq *k = rwq_find(addr);
    int isinit = check_init(k, lgenval);
    if (k->lastunlockseq != PTHRW_RWL_INIT && is_seqlower(ugenval, k->lastunlockseq)) goto out; /* spurious: older than the last */
    u32 diff = find_diff(lgenval, ugenval);
    /* every thread between U and L must be queued before the grant; otherwise keep it for the last to arrive */
    count = q_count_tolowest(&k->q[QR], curgen);
    if (count < diff) count += q_count_tolowest(&k->q[QW], curgen);
    if (count == 0 || count < diff) {
        if ((k->pp_sseq & PTH_RWS_SBIT) || is_seqhigher_eq(rw_wc, k->pp_sseq)) {
            k->pp_count = diff - count; k->pp_lseq = curgen; k->pp_sseq = rw_wc;
            updatebits = lgenval;
        }
        goto out;
    }
    if (isinit && (k->kflags & KF_INITCLEARED)) k->kflags &= ~KF_INITCLEARED;
    clear_prepost(k);
    handle_unlock(k, rw_wc, &updatebits, 0, 0, 0);
out:
    dx_unlock(&rw_l);
    DX_TRACE(2, "dxrun: psynch_rw_unlock 0x%lx L %x U %x S %x -> %x\n", addr, lgenval, ugenval, rw_wc, updatebits);
    return updatebits;
}

long dx_psynch_rw(int nr, u64 *a)
{
    /* (rwlock, lgenval, ugenval, rw_wc, flags) */
    switch (nr) {
    case 306: return rw_lock(TYPE_READ, a[0], (u32)a[1], (u32)a[2], (u32)a[3]);
    case 307: return rw_lock(TYPE_WRITE, a[0], (u32)a[1], (u32)a[2], (u32)a[3]);
    case 308: return rw_unlock(a[0], (u32)a[1], (u32)a[2], (u32)a[3]);
    }
    return -78;
}
