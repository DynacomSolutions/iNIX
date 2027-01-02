/* Darwin threads on Linux threads: bsdthread_*, the pthread workqueue, and __ulock_wait/__ulock_wake. */
#include "dx.h"

extern long dx_clone(long flags, void *stack, void *ptid, void *tls, void *ctid, int (*fn)(void *), void *arg);
extern void dx_jump(u64 pc, u64 sp, u64 x0, u64 x1, u64 x2, u64 x3, u64 x4, u64 x5) __attribute__((noreturn));

u64 dx_threadstart, dx_wqthread;
u32 dx_pthsize, dx_tsd_offset, dx_mts_offset;
static struct dx_thread *threads;
struct dx_thread **dx_threads_head = &threads; /* 10.INIX-705: read by a debugger's dxrun (dbg.c) */
DX_LOCK(tlock);
static volatile int nlive; /* 14.INIX-914: threads in the list (ctl.c's pid_suspend counts them) */
static int uwait_untracked; /* 14.806: set if utab ever overflowed so dx_ulock_wake cannot skip futex_wake */

#define ALTSZ (256 * 1024)
#define ALTMAGIC 0x4458414c54535441ul

struct althdr { u64 magic; struct dx_thread *t; };

static void *alloc_altstack(struct dx_thread *t)
{
    long r = lsys6(L_mmap, 0, ALTSZ * 2, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    u64 a = ((u64)r + ALTSZ - 1) & ~(u64)(ALTSZ - 1);
    if (a > (u64)r) lsys2(L_munmap, r, a - (u64)r);
    if ((u64)r + 2 * ALTSZ > a + ALTSZ) lsys2(L_munmap, a + ALTSZ, (u64)r + 2 * ALTSZ - (a + ALTSZ));
    struct althdr *h = (struct althdr *)a; h->magic = ALTMAGIC; h->t = t;
    return (void *)a;
}

#define ALT_SET_BITS 11
#define ALT_SET_SZ (1u << ALT_SET_BITS)
#define ALT_SET_MASK (ALT_SET_SZ - 1)
static volatile u64 alt_set[ALT_SET_SZ];

static inline u32 alt_hash(u64 base)
{
    u64 h = (base >> 18) * 0x9e3779b97f4a7c15ul;
    return (u32)(h >> (64 - ALT_SET_BITS));
}

static void alt_set_add(u64 base)
{
    u32 idx = alt_hash(base);
    for (u32 i = 0; i < 64; i++) {
        u32 s = (idx + i) & ALT_SET_MASK;
        u64 cur = __atomic_load_n(&alt_set[s], __ATOMIC_ACQUIRE);
        if (cur == base) return;
        if (cur == 0 && __atomic_compare_exchange_n(&alt_set[s], &cur, base, 0, __ATOMIC_RELEASE, __ATOMIC_RELAXED))
            return;
    }
}

static int alt_set_has(u64 base)
{
    u32 idx = alt_hash(base);
    for (u32 i = 0; i < 64; i++) {
        u64 cur = __atomic_load_n(&alt_set[(idx + i) & ALT_SET_MASK], __ATOMIC_ACQUIRE);
        if (cur == base) return 1;
        if (cur == 0) return 0;
    }
    return 0;
}

static void set_altstack(void *a)
{
    alt_set_add((u64)a);
    struct l_stack ss = { (char *)a + 64, 0, ALTSZ - 64 };
    lsys2(L_sigaltstack, &ss, 0);
}

/* 10.INIX-831: the thread whose dxrun altstack holds SP, when OTHER (another stack pointer, or SP itself) lies on the same altstack.
 * SP must be on an altstack (a handler's own sp): the altstacks are ALTSZ-aligned with the header at their base. No system call. */
struct dx_thread *dx_alt_thread(u64 sp, u64 other)
{
    u64 base = sp & ~(u64)(ALTSZ - 1);
    if ((other & ~(u64)(ALTSZ - 1)) != base) return NULL;
    struct althdr *h = (struct althdr *)base;
    return h->magic == ALTMAGIC ? h->t : NULL;
}

/* 10.INIX-831: the calling thread when it runs on its dxrun altstack (a call, a signal entry); else NULL */
struct dx_thread *dx_cur_thread(void)
{
    int probe;
    u64 sp = (u64)(uintptr_t)&probe;
    if (alt_set_has(sp & ~(u64)(ALTSZ - 1))) {
        struct dx_thread *t = dx_alt_thread(sp, sp);
        if (t) return t;
    }
    struct l_stack cur;
    if (lsys2(L_sigaltstack, 0, &cur) != 0 || (cur.ss_flags & 2) || sp - (u64)cur.ss_sp >= cur.ss_size) return NULL;
    struct althdr *h = (struct althdr *)((u64)cur.ss_sp - 64);
    return h->magic == ALTMAGIC ? h->t : NULL;
}

/* 10.INIX-831: the Darwin signals that arrived during the current call; a wait in a call stops for them, as XNU's waits are interruptible */
u32 dx_sig_held(void)
{
    struct dx_thread *t = dx_cur_thread();
    return t ? t->held : 0;
}

int dx_tid_is_wq(int tid)
{
    dx_lock(&tlock);
    struct dx_thread *t = threads;
    while (t && t->tid != tid) t = t->next;
    int r = t && t->is_wq;
    dx_unlock(&tlock);
    return r;
}

struct dx_thread *dx_self(void)
{
    /* Fast path: when running on the ALTSZ-aligned dxrun altstack, read the header directly with no syscall. */
    int probe;
    u64 sp = (u64)(uintptr_t)&probe;
    if (alt_set_has(sp & ~(u64)(ALTSZ - 1))) {
        struct dx_thread *t = dx_alt_thread(sp, sp);
        if (t) return t;
    }
    /* Elsewhere (thread start, main Linux stack): ask the kernel for the altstack, then fall back to gettid. */
    struct l_stack cur;
    if (lsys2(L_sigaltstack, 0, &cur) == 0 && !(cur.ss_flags & 2)) {
        struct althdr *h = (struct althdr *)((u64)cur.ss_sp - 64);
        if (h->magic == ALTMAGIC) return h->t;
    }
    int tid = (int)lsys0(L_gettid);
    dx_lock(&tlock);
    struct dx_thread *t = threads;
    while (t && t->tid != tid) t = t->next;
    dx_unlock(&tlock);
    return t;
}

struct dx_thread *dx_thread_new(int tid)
{
    struct dx_thread *t = dx_calloc(sizeof *t);
    t->tid = tid;
    t->dss_flags = 4; /* SS_DISABLE: a new thread has no Darwin alternate signal stack */
    dx_lock(&tlock); t->next = threads; threads = t; __atomic_add_fetch(&nlive, 1, __ATOMIC_ACQ_REL); dx_unlock(&tlock);
    dx_ctl_thread_event(t, 0);
    return t;
}

static void thread_remove(struct dx_thread *t)
{
    dx_lock(&tlock);
    int found = 0;
    for (struct dx_thread **p = &threads; *p; p = &(*p)->next) if (*p == t) { *p = t->next; found = 1; break; }
    if (found) __atomic_sub_fetch(&nlive, 1, __ATOMIC_ACQ_REL);
    dx_unlock(&tlock);
    __atomic_store_n(&t->gone, 1, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64);
    if (found) dx_ctl_thread_event(t, 1);
}

int dx_thread_count(void) { return __atomic_load_n(&nlive, __ATOMIC_ACQUIRE); }

/* the child of a Darwin fork has only the forking thread; the other nodes are the parent's, never run here */
void dx_threads_forked(void) { __atomic_store_n(&nlive, 1, __ATOMIC_RELEASE); }

void dx_thread_forked(int new_pid)
{
    uwait_untracked = 0;
    struct dx_thread *t = dx_self();
    if (t) __atomic_store_n(&t->tid, new_pid, __ATOMIC_RELEASE);
}

void dx_threads_init(void)
{
    struct dx_thread *t = dx_thread_new((int)lsys0(L_gettid));
    t->altstack = alloc_altstack(t);
}

/* override of trap.c's helper: the main thread's altstack is the aligned one made above */
void dx_thread_altstack(void)
{
    struct dx_thread *t = dx_self();
    if (!t) t = dx_thread_new((int)lsys0(L_gettid));
    if (!t->altstack) t->altstack = alloc_altstack(t);
    set_altstack(t->altstack);
}

int dx_thread_ports(u32 *out, int max)
{
    int n = 0;
    dx_lock(&tlock);
    for (struct dx_thread *t = threads; t && n < max; t = t->next) if (t->port) out[n++] = t->port;
    dx_unlock(&tlock);
    return n;
}

u64 dx_thread_id_for_port(u32 port, u64 *pthread)
{
    u64 r = 0;
    dx_lock(&tlock);
    for (struct dx_thread *t = threads; t; t = t->next) if (t->port == port) { r = (u64)t->tid; *pthread = t->pthread; break; }
    dx_unlock(&tlock);
    return r;
}

long dx_bsdthread_register(u64 *a, u64 *ret)
{
    /* bsdthread_register(threadstart, wqthread, pthsize, pthread_init_data, init_data_size, dispatchqueue_offset).
     * struct _pthread_registration_data (libpthread kern_internal.h, packed): version@0 dispatch_queue_offset@8
     * main_qos@16 tsd_offset@24 return_to_kernel_offset@28 mach_thread_self_offset@32 stack_addr_hint@36
     * mutex_default_policy@44 joinable_offset_bits@48 wq_quantum_expiry_offset@52; 56 bytes. */
    /* arm64e: the entry points arrive signed; strip the pointer authentication code (dxrun branches with br) */
    dx_threadstart = a[0] & 0x0000fffffffffffful; dx_wqthread = a[1] & 0x0000fffffffffffful; dx_pthsize = (u32)a[2];
    u8 *d = (u8 *)a[3];
    u64 sz = a[4];
    if (d && sz >= 32) {
        u8 data[56]; memset(data, 0, sizeof data); memcpy(data, d, sz < 56 ? sz : 56);
        dx_tsd_offset = *(u32 *)(data + 24);
        dx_mts_offset = sz >= 36 ? *(u32 *)(data + 32) : 0;
        { extern u64 dx_dqoff; dx_dqoff = *(u64 *)(data + 8); } /* 10.INIX-705: dispatch_queue_offset, for THREAD_IDENTIFIER_INFO's dispatch_qaddr */
        u64 ver = sz < 56 ? sz : 56;
        memcpy(data + 0, &ver, 8);
        u64 qos = 0x20ff;                   /* main_qos: QOS_CLASS_USER_INTERACTIVE, relative priority 0 */
        memcpy(data + 16, &qos, 8);
        if (ver >= 44) { u64 hint = 0x16f000000ul; memcpy(data + 36, &hint, 8); }
        /* mutex_default_policy: XNU sends its kern.pthread_mutex_default_policy, 0 unless the boot-arg sets it, so libpthread keeps first-fit
         * psynch mutexes (bit 0x100 would make default mutexes ulock ones). Errorcheck and recursive mutexes are always psynch, and libpthread
         * traps (brk 0xb001) when one condition variable sees both kinds: Node's libuv waits with errorcheck mutexes, then uv_cond_destroy does a
         * timed wait with a default mutex on the same condition variable */
        if (ver >= 48) { u32 pol = 0; memcpy(data + 44, &pol, 4); }
        memcpy(d, data, ver);
    }
    /* the main thread: the kernel writes mach_thread_self into its TSD slot */
    struct dx_thread *t = dx_self();
    if (t && dx_tsd_offset && dx_mts_offset && rd_tpidr()) *(u64 *)(rd_tpidr() + dx_mts_offset) = t->port;
    *ret = 0;
    DX_TRACE(1, "dxrun: bsdthread_register start=0x%lx wq=0x%lx pthsize=%u tsd=%u mts=%u\n", dx_threadstart, dx_wqthread, dx_pthsize, dx_tsd_offset, dx_mts_offset);
    return 0x01 | 0x02 | 0x04 | 0x08 | 0x10 | 0x40 | 0x80 | 0x40000000; /* DISPATCHFUNC FINEPRIO BSDTHREADCTL SETSELF QOS_MAINTENANCE KEVENT WORKLOOP QOS_DEFAULT */
}

struct newthr { struct dx_thread *t; u64 pc, sp, x[6]; u64 tsd; u64 lmask; };

static int thread_entry(void *arg)
{
    struct newthr *n = arg;
    struct dx_thread *t = n->t;
    __atomic_store_n(&t->tid, (int)lsys0(L_gettid), __ATOMIC_RELEASE);
    set_altstack(t->altstack);
    if (dx.nopatch == 2) dx_sud_on(); /* 10.INIX-701: syscall user dispatch is per thread */
    u64 pc = n->pc, sp = n->sp, x0 = n->x[0], x1 = n->x[1], x2 = n->x[2], x3 = n->x[3], x4 = n->x[4], x5 = n->x[5];
    if (n->tsd) wr_tpidr(n->tsd);
    /* 10.INIX-831: the creator's signal mask when it called bsdthread_create (as XNU gives a new thread), not the mask clone copied in
     * the middle of the call, which may hold a signal dxrun blocked until the call returns (sig_entry); this thread never returns there */
    u64 lmask = n->lmask;
    lsys4(L_rt_sigprocmask, 2 /* SIG_SETMASK */, &lmask, 0, 8);
    dx_free(n);
    dx_ctl_gate(t);  /* 14.INIX-914: a thread made during a pid_suspend hold starts held (xnu gives a new thread the task's suspend count) */
    dx_jump(pc, sp, x0, x1, x2, x3, x4, x5);
}

static int spawn(struct newthr *n)
{
    long sr = lsys6(L_mmap, 0, 65536, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    if (sr < 0 && sr >= -4095) return (int)sr;  /* 14.INIX-914: no stack, no thread: the caller takes its failed-clone path */
    void *stk = (void *)sr;
    struct dx_thread *t = n->t;
    long r = dx_clone(L_CLONE_VM | L_CLONE_FS | L_CLONE_FILES | L_CLONE_SIGHAND | L_CLONE_THREAD | L_CLONE_SYSVSEM,
                      (char *)stk + 65536, 0, 0, 0, thread_entry, n);
    if (r > 0) __atomic_compare_exchange_n(&t->tid, &(int){0}, (int)r, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);  /* 10.INIX-843: known at once */
    if (r < 0) lsys2(L_munmap, (u64)stk, 65536);
    return r < 0 ? (int)r : 0;
}

long dx_bsdthread_create(u64 *a, u64 *ret, u64 lmask)
{
    /* bsdthread_create(func, func_arg, stack, pthread, flags) */
    u64 func = a[0], farg = a[1], stack = a[2], pth = a[3];
    u32 flags = (u32)a[4];
    if (!(flags & 0x01000000)) return -22;
    struct dx_thread *t = dx_thread_new(0);
    t->port = dx_new_thread_port();
    t->pthread = pth;
    t->altstack = alloc_altstack(t);
    u64 tsd = dx_tsd_offset ? pth + dx_tsd_offset : 0;
    if (tsd) flags |= 0x10000000; /* PTHREAD_START_TSD_BASE_SET */
    if (tsd && dx_mts_offset) *(u64 *)(tsd + dx_mts_offset) = t->port;
    flags &= ~0x20000000u;
    struct newthr *n = dx_alloc(sizeof *n);
    n->t = t; n->pc = dx_threadstart; n->sp = stack & ~15ul; n->tsd = tsd; n->lmask = lmask;
    n->x[0] = pth; n->x[1] = t->port; n->x[2] = func; n->x[3] = farg; n->x[4] = stack; n->x[5] = flags;
    int r = spawn(n);
    if (r < 0) {
        /* 14.INIX-914: no thread came, so none may stay in the list or the count (ctl.c compares them: a tid 0 entry would never be in a call).
         * The node itself stays allocated: ctl.c reads the list without its lock */
        thread_remove(t);
        if (t->port) dx_thread_port_gone(t->port);
        lsys2(L_munmap, (u64)t->altstack, ALTSZ);
        dx_free(n);
        return -35;
    }
    *ret = 0;
    return (long)pth;
}

volatile int dx_leader_gone;
long dx_bsdthread_terminate(u64 *a)
{
    /* bsdthread_terminate(stackaddr, freesize, kport, joinsem) */
    u64 stackaddr = a[0], freesize = a[1];
    u32 kport = (u32)a[2], sem = (u32)a[3];
    if (sem) { u64 x[8] = { sem }; dx_mach(33, x, NULL); }
    if (freesize) lsys2(L_munmap, stackaddr, freesize);
    (void)kport;
    struct dx_thread *t = dx_self();
    if (t) thread_remove(t);
    if (t && t->port) dx_thread_port_gone(t->port); /* 10.INIX-945: after thread_remove, so task_threads never lists a name that is already gone */
    if (lsys0(L_gettid) == lsys0(L_getpid)) dx_leader_gone = 1; /* 10.INIX-708: the main thread leaves (dispatch_main) */
    lsys1(L_exit, 0);
    for (;;) ;
}

long dx_bsdthread_ctl(u64 *a, u64 *ret)
{
    u64 cmd = a[0];
    *ret = 0;
    if (cmd == 0x400) return dx.ncpu;              /* QOS_MAX_PARALLELISM */
    if (cmd == 0x800) return 0;                    /* WQ_QOS_THREAD_OVERRIDE / misc */
    return 0;
}

/* ---- workqueue ---- */
struct wqreq { u32 prio; int count; int flags; };
DX_LOCK(wqlock);
static volatile int wq_seq;
static struct { u32 pp; int n; } wq_pending[32]; /* requested thread runs not yet served, per pthread priority: each one drains the root queue of its own QoS and pool */
static int wq_idle;             /* parked threads */
static int wq_starting;         /* 14.806 Pass 11: newly kicked threads not yet inside wq_wait_work */
static int wq_pending_mgr;      /* an event manager request (one at most, as XNU's wq_event_manager_threadreq) */
/* 10.INIX-716: the thread running as the event manager, if any. XNU's workqueue runs at most one event manager thread at a time
 * (pthread_workqueue.c: the event manager bucket admits one scheduled thread), and libdispatch relies on it: the manager thread takes
 * _dispatch_mgr_q's drain lock in _dispatch_wlh_worker_thread_init, and a second manager finding it held stops on a brk ("Locking the
 * manager should not fail"). Manager knotes and requests wait until this thread parks again (THREAD_RETURN / KEVENT_RETURN). */
static struct dx_thread *wq_mgr;
int dx_wq_mgr_busy;             /* wq_mgr != NULL, read by kevent.c's mgr_main without wqlock */
static int wq_total;

struct kev_batch { u8 ev[16 * 72]; int n; };
extern int dx_kq_take_events(u8 *out, int max, u64 *kqid, u32 *pp, u8 *data, u32 datacap, int mgr_ok);   /* kevent.c: fired events, 72-byte kevent_qos_s each */
extern int dx_kq_has_events(int mgr_ok);                                                                /* kevent.c: mo-cbelct */
extern int dx_wl_return(u64 id, u8 *ch, int nch, u8 *ev, int nev);

static u64 wq_alloc_size(u64 *guard)
{
    *guard = 0x4000;
    return 0x4000 + 512 * 1024 + ((dx_pthsize + 12 * 1024 + 0x3fff) & ~0x3ffful);
}

/* start Darwin _pthread_wqthread on the current (wq) thread; never returns */
static void wq_run(struct dx_thread *t, u32 upcall, u8 *events, int nev) __attribute__((noreturn));
static void wq_run(struct dx_thread *t, u32 upcall, u8 *events, int nev)
{
    u64 guard, sz = wq_alloc_size(&guard);
    (void)sz;
    u64 self = t->wq_stack + 512 * 1024 + guard + 12 * 1024;
    u64 top = self & ~15ul;
    u64 klist = 0;
    if (nev > 0) {
        klist = self - 16 * 72;
        memcpy((void *)klist, events, (size_t)nev * 72);
        if (upcall & 0x00400000) *(u64 *)(klist - 8) = t->wl_kqid; /* WQ_FLAG_THREAD_WORKLOOP: the kqueue id sits below the list */
        top = (klist - 32 * 1024) & ~15ul;
    }
    if (!(upcall & 0x00020000)) { /* first use: TSD base */
        if (dx_tsd_offset) { wr_tpidr(self + dx_tsd_offset); upcall |= 0x00200000; }
        if (dx_tsd_offset && dx_mts_offset) *(u64 *)(self + dx_tsd_offset + dx_mts_offset) = t->port;
    } else upcall |= 0x00200000;
    t->pthread = self;
    dx_thread_before_run(t);  /* 10.INIX-843: held here if suspended; no stale call context once in Darwin code */
    dx_jump(dx_wqthread, top, self, t->port, t->wq_stack + guard, klist, upcall, (u64)nev);
}

#define PP_COOPERATIVE 0x08000000u /* the cooperative pool (Swift concurrency) */
static u32 prio_qos(u32 pp)
{
    /* pthread_priority_t -> thread_qos: QoS class bits 8..21 hold a one-hot QoS */
    u32 qosbits = (pp >> 8) & 0x3fff;
    u32 qos = 0;
    while (qosbits) { qos++; qosbits >>= 1; }
    return qos ? qos : 4; /* THREAD_QOS_LEGACY */
}

static u32 prio_flags(u32 pp)
{
    u32 f = 0x00004000 | prio_qos(pp);
    if (pp & 0x80000000u) f |= 0x00010000; /* overcommit */
    if (pp & PP_COOPERATIVE) f |= 0x01000000;
    return f;
}

static void wq_new_thread(void);

/* mo-4zvmmv: the threads that serve the cooperative pool now, by thread_qos. libdispatch asks for one more thread per job put on a cooperative
 * queue and leaves the limit to the kernel. XNU (pthread_workqueue.c, workq_cooperative_allowance) admits a request while the threads at its QoS and
 * above are fewer than the CPUs, and always one for a QoS that has none. Without the limit a process with many Swift tasks got hundreds of
 * running threads: 186 in watchOS's clock face, 155 of them asleep on one malloc lock, and it took all CPUs for minutes. The pool has room for two
 * at least: no device these programs were written for has one CPU, and DXRUN_NCPU=1 only makes a job small. */
static int wq_coop[16];

static int wq_admits_locked(u32 pp)
{
    if (!(pp & PP_COOPERATIVE)) return 1;
    u32 qos = prio_qos(pp); int n = 0;
    if (!wq_coop[qos]) return 1;
    for (u32 q = qos; q < 16; q++) n += wq_coop[q];
    return n < (dx.ncpu > 2 ? dx.ncpu : 2);
}

/* the request to serve next, or -1: the first one, and of those for the cooperative pool the one with the highest QoS */
static int wq_next_locked(void)
{
    int best = -1;
    for (int i = 0; i < 32; i++) {
        if (wq_pending[i].n <= 0 || !wq_admits_locked(wq_pending[i].pp)) continue;
        if (best < 0 || (wq_pending[i].pp & wq_pending[best].pp & PP_COOPERATIVE && prio_qos(wq_pending[i].pp) > prio_qos(wq_pending[best].pp))) best = i;
    }
    return best;
}

static int wq_has_pending_locked(void) { return (wq_pending_mgr > 0 && !wq_mgr) || wq_next_locked() >= 0 || dx_kq_has_events(!wq_mgr); }

/* mo-cbelct: a thread just took work; if another root-queue request, workloop or ready workq knote remains,
 * wake an idle thread or spawn one right away instead of stranding it until mgr_main polls again. */
enum { WQ_NOTHING, WQ_START, WQ_WAKE };
static int wq_more_locked(void)
{
    if (!wq_has_pending_locked()) return WQ_NOTHING;
    if (wq_idle > 0) { wq_seq++; return WQ_WAKE; }
    if (wq_starting || wq_total >= 512) return WQ_NOTHING;
    wq_starting++;
    return WQ_START;
}
static void wq_more(int what)
{
    if (what == WQ_START) wq_new_thread();
    else if (what == WQ_WAKE) dx_futex_wake(&wq_seq, 1);
}

/* park until there is work; returns the upcall flags for the next run */
static u32 wq_wait_work(struct dx_thread *t, u8 *events, int *nev, int first)
{
    dx_lock(&wqlock);
    for (;;) {
        if (first) { if (wq_starting > 0) wq_starting--; first = 0; }
        if (wq_mgr == t) { wq_mgr = NULL; __atomic_store_n(&dx_wq_mgr_busy, 0, __ATOMIC_SEQ_CST); } /* the manager parks: it is free again */
        if (t->wq_coop) { wq_coop[t->wq_coop]--; t->wq_coop = 0; }
        u64 kqid; u32 pp;
        /* Mach messages of the events land in the 32 KB below the event list, as XNU's WQ_KEVENT_DATA_SIZE (see wq_run) */
        u64 guard; wq_alloc_size(&guard);
        u64 klist = t->wq_stack + 512 * 1024 + guard + 12 * 1024 - 16 * 72;
        int n = dx_kq_take_events(events, 16, &kqid, &pp, (u8 *)(klist - 32 * 1024), 32 * 1024, !wq_mgr);
        if (n > 0) {
            int mgr = !kqid && (pp & 0x02000000u);
            /* this thread is now the one event manager; a pending manager request is served by it too (XNU binds the one request) */
            if (mgr) { wq_mgr = t; wq_pending_mgr = 0; __atomic_store_n(&dx_wq_mgr_busy, 1, __ATOMIC_SEQ_CST); }
            int more = wq_more_locked();
            *nev = n; t->wl_kqid = kqid; dx_unlock(&wqlock);
            wq_more(more);
            if (mgr) return 0x00040000 | 0x00100000 | 0x00080000 | 0x00004000 | 4; /* the event manager (10.INIX-692) */
            return kqid ? 0x00040000 | 0x00080000 | 0x00400000 | prio_flags(pp) : 0x00040000 | 0x00080000 | 0x00004000 | 4;
        }
        if (wq_pending_mgr > 0 && !wq_mgr) {
            wq_pending_mgr = 0; wq_mgr = t; __atomic_store_n(&dx_wq_mgr_busy, 1, __ATOMIC_SEQ_CST);
            int more = wq_more_locked();
            dx_unlock(&wqlock);
            wq_more(more);
            *nev = 0; return 0x00040000 | 0x00100000 | 0x00080000 | 0x00004000 | 4;
        }
        int i = wq_next_locked();
        if (i >= 0) {
            wq_pending[i].n--; u32 p = wq_pending[i].pp;
            if (p & PP_COOPERATIVE) { t->wq_coop = (int)prio_qos(p); wq_coop[t->wq_coop]++; }
            int more = wq_more_locked();
            dx_unlock(&wqlock);
            wq_more(more);
            *nev = 0; return 0x00040000 | prio_flags(p);
        }
        int seq = wq_seq;
        wq_idle++;
        dx_unlock(&wqlock);
        struct l_timespec ts = { 5, 0 };
        dx_futex_wait(&wq_seq, seq, &ts);
        dx_lock(&wqlock);
        wq_idle--;
        (void)t;
    }
}

static int wq_thread_main(void *arg)
{
    struct dx_thread *t = arg;
    __atomic_store_n(&t->tid, (int)lsys0(L_gettid), __ATOMIC_RELEASE);
    set_altstack(t->altstack);
    {   /* 10.INIX-831: XNU blocks every signal on a workqueue thread but the synchronous ones (workq_threadmask): a process signal goes
         * to another thread. Kept open here: SIGILL, SIGTRAP, SIGABRT, SIGBUS, SIGFPE, SIGKILL, SIGSEGV, SIGSTOP, SIGPWR (dump), SIGSYS */
        u64 m = 0xfffffffful & ~((1ul << 3) | (1ul << 4) | (1ul << 5) | (1ul << 6) | (1ul << 7) | (1ul << 8) | (1ul << 10) | (1ul << 18) | (1ul << 29) | (1ul << 30));
        lsys4(L_rt_sigprocmask, 0 /* SIG_BLOCK */, &m, 0, 8);
    }
    if (dx.nopatch == 2) dx_sud_on(); /* 10.INIX-701: Darwin code runs on this workqueue thread */
    u8 ev[16 * 72]; int nev = 0;
    u32 up = wq_wait_work(t, ev, &nev, 1);
    wq_run(t, up, ev, nev);
}

static void wq_new_thread(void)
{
    struct dx_thread *t = dx_thread_new(0);
    t->is_wq = 1;
    t->port = dx_new_thread_port();
    t->altstack = alloc_altstack(t);
    u64 guard, sz = wq_alloc_size(&guard);
    long r = lsys6(L_mmap, 0, sz, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_NORESERVE, -1, 0);
    int rfail = r < 0 && r >= -4095;
    t->wq_stack = rfail ? 0 : (u64)r;
    if (!rfail) lsys3(L_mprotect, r, guard, PROT_NONE);
    long sr = rfail ? r : lsys6(L_mmap, 0, 65536, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    int sfail = sr < 0 && sr >= -4095;  /* 14.INIX-914: a failed mmap takes the failed-clone path below */
    void *stk = sfail ? NULL : (void *)sr;
    __atomic_add_fetch(&wq_total, 1, __ATOMIC_SEQ_CST);
    t->noctx = 1;
    long cr = sfail ? sr : dx_clone(L_CLONE_VM | L_CLONE_FS | L_CLONE_FILES | L_CLONE_SIGHAND | L_CLONE_THREAD | L_CLONE_SYSVSEM, (char *)stk + 65536, 0, 0, 0, wq_thread_main, t);
    if (cr > 0) __atomic_compare_exchange_n(&t->tid, &(int){0}, (int)cr, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE);  /* 10.INIX-843 */
    else {
        /* 14.INIX-914: no thread came: not in the list or the count (a tid 0 entry would never be in a call), its stacks freed. The node stays
         * allocated: ctl.c reads the list without its lock */
        dx_lock(&wqlock);
        if (wq_starting > 0) wq_starting--;
        dx_unlock(&wqlock);
        thread_remove(t);
        __atomic_sub_fetch(&wq_total, 1, __ATOMIC_SEQ_CST);
        if (t->port) dx_thread_port_gone(t->port);
        if (stk) lsys2(L_munmap, (u64)stk, 65536);
        if (t->wq_stack) lsys2(L_munmap, t->wq_stack, sz);
        lsys2(L_munmap, (u64)t->altstack, ALTSZ);
    }
}

/* make sure someone will serve the pending work */
void dx_wq_kick(void)
{
    dx_lock(&wqlock);
    int wake = wq_idle > 0;
    int need = !wake && wq_starting == 0 && wq_total < 512; /* XNU's WORKQUEUE_MAXTHREADS */
    if (need) wq_starting++;
    wq_seq++;
    dx_unlock(&wqlock);
    if (wake) dx_futex_wake(&wq_seq, 1);
    if (need) wq_new_thread();
}

long dx_workq_open(void) { return 0; }

long dx_workq_kernreturn(u64 *a, u64 *ret, struct dx_regs *r)
{
    int op = (int)a[0];
    *ret = 0;
    switch (op) {
    case 0x10: return 0;                  /* QUEUE_NEWSPISUPP */
    case 0x80: return 0;                  /* SET_EVENT_MANAGER_PRIORITY */
    case 0x200: return 0;                 /* SHOULD_NARROW: no */
    case 0x400: return 0;                 /* SETUP_DISPATCH */
    case 0x20: case 0x30: {               /* QUEUE_REQTHREADS(n, priority) */
        int n = (int)a[2], room; u32 pp = (u32)a[3];
        dx_lock(&wqlock);
        if (pp & 0x02000000) { if (n > 0) wq_pending_mgr = 1; } /* coalesced: one manager request, as XNU's */
        else {
            int i, f = -1;
            for (i = 0; i < 32; i++) { if (wq_pending[i].pp == pp) break; if (f < 0 && wq_pending[i].n <= 0) f = i; }
            if (i == 32) { i = f < 0 ? 0 : f; wq_pending[i].pp = pp; if (f >= 0) wq_pending[i].n = 0; }
            wq_pending[i].n += n;
        }
        room = wq_admits_locked(pp);
        dx_unlock(&wqlock);
        if (!room) return 0;   /* a thread that leaves the cooperative pool takes it */
        for (int i = 0; i < (n > 4 ? 4 : n); i++) dx_wq_kick();
        if (n <= 0) dx_wq_kick();
        return 0;
    }
    case 0x04: case 0x40: case 0x100: {   /* THREAD_RETURN / KEVENT_RETURN / WORKLOOP_RETURN: park, then rerun */
        struct dx_thread *t = dx_self();
        if (!t || !t->is_wq) return -22;
        if (op == 0x40 && a[1] && (int)a[2] > 0) {
            extern long dx_kevent_apply(u8 *changes, int n);
            dx_kevent_apply((u8 *)a[1], (int)a[2]);
        }
        u8 ev[16 * 72]; int nev = 0;
        if (op == 0x100) {
            nev = dx_wl_return(t->wl_kqid, (u8 *)a[1], (int)a[2], ev, 16);
            if (nev > 0) wq_run(t, 0x00040000 | 0x00080000 | 0x00400000 | 0x00020000 | 0x00004000 | 4, ev, nev);
        }
        u32 up = wq_wait_work(t, ev, &nev, 0) | 0x00020000;
        (void)r;
        wq_run(t, up, ev, nev);
    }
    default:
        DX_TRACE(1, "dxrun: workq_kernreturn op 0x%x unsupported\n", op);
        return -22;
    }
}

/* ---- ulock ---- */
struct uwait { u64 addr; int waiters; };
/* 10.INIX-757: 16384 entries (was 1024). A test binary with many tokio runtimes keeps more than 1024 parked threads, each sleeping on its own
 * address; with every entry holding a waiter uw_get returned NULL and dx_ulock_wait stored through it (SIGSEGV, a consumer's desktop tests) */
#define UTAB 16384
static struct uwait utab[UTAB];
DX_LOCK(ulock_l);

/* 10.INIX-692: the entry of an address is looked for along the whole probe chain before a free or idle slot is taken. Taking the first
 * idle slot (an older address with no waiters left) gave one address two entries whose counts split; a waiter of an os_unfair_lock then
 * got 0 for "waiters remaining" while another thread still slept, so the next unlock skipped its wake and that thread slept for ever
 * (seen as a RealityKit load that never finished: background loaders parked in a std::shared_mutex). */
static struct uwait *uw_get(u64 addr, int create)
{
    /* 10.INIX-705: the whole probe chain is searched for addr before an idle slot is reused. Taking the first idle slot gave one address two
     * entries when its own entry sat further along the chain; a waiter then decremented the other one, ulock_wait returned -1 waiters, and
     * os_unfair_lock_lock took that for an error ("ulock_wait2 failure", a brk in lldb's thread pool) */
    u32 h = (u32)((addr >> 2) * 2654435761u) & (UTAB - 1);
    struct uwait *idle = NULL;
    for (int i = 0; i < UTAB; i++) {
        struct uwait *w = &utab[(h + i) & (UTAB - 1)];
        if (w->addr == addr) return w;
        if (!w->addr) { if (!idle) idle = w; break; }
        if (!w->waiters && !idle) idle = w;
    }
    if (!create || !idle) return NULL;
    idle->addr = addr; idle->waiters = 0;
    return idle;
}

static int port_is_live_thread(u32 name)
{
    int r = 0;
    dx_lock(&tlock);
    for (struct dx_thread *t = threads; t; t = t->next) if (t->port == name) { r = 1; break; }
    dx_unlock(&tlock);
    return r;
}

#define ULF_NO_ERRNO 0x01000000
#define ULF_WAKE_ALL 0x100
/* mo-4zvmmv: UL_COMPARE_AND_WAIT_SHARED (3), UL_UNFAIR_LOCK64_SHARED (4) and UL_COMPARE_AND_WAIT64_SHARED (6), which the public os_sync_*_on_address
 * calls use for a word in shared memory: xnu finds the waiters of every process that maps the page. With a private futex only this process's own. */
static int ul_shared(u32 op) { op &= 0xff; return op == 3 || op == 4 || op == 6; }

long dx_ulock_wait(u64 *a, u64 *ret, int v2)
{
    u32 op = (u32)a[0]; u64 addr = a[1], val = a[2];
    u64 timeout_ns = v2 ? a[3] : a[3] * 1000ul;
    int is64 = (op & 0xff) == 5 || (op & 0xff) == 6 || (op & 0xff) == 4;
    (void)ret;
    dx_lock(&ulock_l);
    struct uwait *w = uw_get(addr, 1);
    int tracked = w != NULL;
    if (w) w->waiters++; /* a full table: the wait is untracked and reports another waiter left (a spare wake is harmless, a lost one is not) */
    else uwait_untracked = 1;
    dx_unlock(&ulock_l);
    long rv = 0;
    u64 cur = is64 ? *(volatile u64 *)addr : *(volatile u32 *)addr;
    /* 14.INIX-830 (R3): UL_UNFAIR_LOCK carries its owner in the value: XNU (bsd/kern/sys_ulock.c) takes value | 3 for the owner's thread port
     * name and, when the value is still current and that name is not a live thread of the task (and not MACH_PORT_DEAD, the anonymous owner),
     * returns EOWNERDEAD at once; libplatform then aborts with "os_unfair_lock is corrupt". dxrun slept on such a lock for ever (R3 run 29:
     * a SpringBoard thread on value 0xa6a32f4c, which no dxrun thread port can be: they are index << 8 | 3). fixtures/ulock830.c */
    if ((op & 0xff) == 2 && cur == (u32)val) {
        u32 owner = (u32)val | 3;
        /* 10.INIX-907: and still current after the thread check. An owner that unlocks, then exits, between the read above and the check is
         * not a dead owner: its unlock changed the value before its port left the list (pid_resume.rs, four spawning threads that end at once:
         * "os_unfair_lock is corrupt" in libsystem_pthread). Then the futex below returns at once and libplatform tries again. */
        if (owner != 0xffffffffu && !port_is_live_thread(owner) && *(volatile u32 *)addr == (u32)val) {
            rv = -105; /* EOWNERDEAD */
            DX_TRACE(1, "dxrun: ulock_wait 0x%lx value 0x%x: owner 0x%x is not a thread of the task, EOWNERDEAD\n", addr, (u32)val, owner);
            cur = ~cur; /* no wait */
        }
    }
    if (dx.trace && (op & 0xff) == 2 && rv == 0) { /* 14.INIX-830 (R3): name the owner's thread */
        u32 owner = (u32)val | 3; int otid = 0;
        dx_lock(&tlock); for (struct dx_thread *o = threads; o; o = o->next) if (o->port == owner) { otid = o->tid; break; } dx_unlock(&tlock);
        dx_fprintf(dx.logfd, "dxrun: [%d] ulock_wait 0x%lx value 0x%x owner 0x%x tid %d\n", (int)lsys0(L_gettid), addr, (u32)val, owner, otid);
    }
    if (rv == 0 && cur == (is64 ? val : (u32)val)) {
        struct l_timespec ts = { (i64)(timeout_ns / 1000000000ul), (i64)(timeout_ns % 1000000000ul) };
        int fr = ul_shared(op) ? (int)dx_lsys_sig(L_futex, (long)addr, L_FUTEX_WAIT, (long)(int)(u32)val, (long)(timeout_ns ? &ts : NULL), 0, 0)
                               : dx_futex_wait_sig((volatile int *)addr, (int)(u32)val, timeout_ns ? &ts : NULL);
        if (fr == -110) rv = -60; /* ETIMEDOUT */
        else if (fr == -4) rv = -4;
    }
    dx_lock(&ulock_l);
    w = tracked ? uw_get(addr, 0) : NULL;
    int remaining = 1;
    if (w) { w->waiters--; remaining = w->waiters; }
    dx_unlock(&ulock_l);
    if (rv == 0) rv = remaining > 0 ? remaining : 0;
    if (rv < 0 && (op & ULF_NO_ERRNO)) return DX_RAW_NEG(rv);
    return rv;
}

long dx_ulock_wake(u64 *a, u64 *ret)
{
    u32 op = (u32)a[0]; u64 addr = a[1];
    (void)ret;
    if (ul_shared(op)) { /* the waiters can be in any process, so only the kernel can count them */
        if (lsys6(L_futex, addr, L_FUTEX_WAKE, (op & ULF_WAKE_ALL) ? 0x7fffffff : 1, 0, 0, 0) > 0) return 0;
        return (op & ULF_NO_ERRNO) ? DX_RAW_NEG(-2) : -2; /* ENOENT */
    }
    dx_lock(&ulock_l);
    struct uwait *w = uw_get(addr, 0);
    int waiters = w ? w->waiters : 0;
    int untracked = uwait_untracked;
    dx_unlock(&ulock_l);
    if (waiters == 0 && !untracked) {
        return (op & ULF_NO_ERRNO) ? DX_RAW_NEG(-2) : -2; /* ENOENT */
    }
    int n = dx_futex_wake((volatile int *)addr, (op & ULF_WAKE_ALL) ? 0x7fffffff : 1);
    if (n <= 0 && waiters == 0) {
        if (op & ULF_NO_ERRNO) return DX_RAW_NEG(-2);
        return -2; /* ENOENT */
    }
    if (n <= 0 && waiters > 0) dx_futex_wake((volatile int *)addr, (op & ULF_WAKE_ALL) ? 0x7fffffff : 1);
    return 0;
}

struct dx_thread *dx_thread_of_tid(int tid)
{
    dx_lock(&tlock);
    struct dx_thread *t = threads;
    while (t && t->tid != tid) t = t->next;
    dx_unlock(&tlock);
    return t;
}

int dx_port_tid(u32 port)
{
    int tid = 0;
    dx_lock(&tlock);
    for (struct dx_thread *t = threads; t; t = t->next) if (t->port == port) { tid = t->tid; break; }
    dx_unlock(&tlock);
    return tid;
}

/* 14.INIX-914: the threads of this process other than the one with tid SELF, copied under the list's lock into an array to free with dx_free.
 * The array is sized under the lock too: it is made for the count seen, and made again if a thread came meanwhile. */
struct dx_thread **dx_threads_snapshot(int self, int *n)
{
    int cap = 8;
    for (;;) {
        struct dx_thread **a = dx_alloc((size_t)cap * sizeof *a);
        int m = 0, more = 0;
        dx_lock(&tlock);
        for (struct dx_thread *t = threads; t; t = t->next)
            if (t->tid && t->tid != self) { if (m < cap) a[m++] = t; else more++; }
        dx_unlock(&tlock);
        if (!more) { *n = m; return a; }
        dx_free(a); cap = m + more + 8;
    }
}

/* pass a diagnostic signal on to every other thread of this process (the SIGPWR dump) */
void dx_signal_threads(int sig)
{
    int self = (int)lsys0(L_gettid), pid = (int)lsys0(L_getpid);
    for (struct dx_thread *t = threads; t; t = t->next) if (t->tid && t->tid != self) lsys3(L_tgkill, pid, t->tid, sig);
}

/* ---- 10.INIX-843: thread_suspend, thread_resume, and the stopped thread's context for thread_get_state ----
 * XNU (osfmk/kern/thread_act.c): thread_suspend raises the thread's suspend count and, for another thread, waits until it has stopped;
 * a thread stops at its return to user mode, so one blocked in a system call stays blocked, and its saved user state (the call's entry)
 * can be read. Here: the suspender sends DX_SIG_SUSP. In Darwin code the handler parks the thread (every signal blocked) until its count
 * is 0, and its interrupted context is the guest's registers. Inside a Darwin system call the handler only publishes the call's entry
 * context (trap_uc) and returns, and the call parks the thread at its exit (dx_thread_trap_exit) if it is still suspended. In dxrun's own
 * code outside a call (thread start, signal delivery) the suspender sends the signal again. */
extern char __ehdr_start[], _end[];

struct dx_thread *dx_uc_thread(struct l_ucontext *uc)
{
    /* the signal frame names the altstack the handler runs on (dxrun's: a guest's sigaltstack is only recorded, signal.c) */
    if (!uc || (uc->uc_stack.ss_flags & 2) || !uc->uc_stack.ss_sp) return NULL;
    struct althdr *h = (struct althdr *)((u64)uc->uc_stack.ss_sp - 64);
    return h->magic == ALTMAGIC ? h->t : NULL;
}

struct dx_thread *dx_thread_for_port(u32 port)
{
    struct dx_thread *r = NULL;
    dx_lock(&tlock);
    for (struct dx_thread *t = threads; t; t = t->next) if (t->port == port && t->tid) { r = t; break; }
    dx_unlock(&tlock);
    return r;
}

static void park(struct dx_thread *t, struct l_ucontext *uc, int kind)
{
    t->stop_uc = uc; t->stop_kind = kind;
    __atomic_store_n(&t->stopped, 1, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64);
    int c;
    while ((c = __atomic_load_n(&t->suspend, __ATOMIC_ACQUIRE)) > 0) dx_futex_wait(&t->suspend, c, NULL);
    t->stop_kind = 0; t->stop_uc = NULL;
    __atomic_store_n(&t->stopped, 0, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64);
}

/* ctl.c's gate, with every signal blocked: a thread hold that came while the thread waited at the gate keeps it parked (14.INIX-914) */
int dx_thread_park_gated(struct dx_thread *t)
{
    if (__atomic_load_n(&t->suspend, __ATOMIC_SEQ_CST) <= 0) return 0;
    park(t, NULL, 3);
    return 1;
}

static void susp_entry(int sig, struct l_siginfo *si, void *ucv)
{
    (void)sig; (void)si;
    struct l_ucontext *uc = ucv;
    struct dx_thread *t = dx_uc_thread(uc);
    if (!t) return;
    if (__atomic_load_n(&t->suspend, __ATOMIC_ACQUIRE) <= 0) {  /* resumed while in a call: no longer held */
        if (t->stop_kind == 2 || t->stop_kind == 3) { t->stop_kind = 0; t->stop_uc = NULL; __atomic_store_n(&t->stopped, 0, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64); }
        return;
    }
    if (t->stopped) return;
    if (t->trap_uc) {  /* in a Darwin system call: its entry context; the call parks the thread at its exit */
        t->stop_uc = t->trap_uc; t->stop_kind = 2;
        __atomic_store_n(&t->stopped, 1, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64);
        return;
    }
    if (t->noctx) {  /* a workqueue thread that has not run Darwin code: it cannot start without passing dx_thread_before_run */
        t->stop_uc = NULL; t->stop_kind = 3;
        __atomic_store_n(&t->stopped, 1, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64);
        return;
    }
    if (uc->uc_mcontext.pc >= (u64)__ehdr_start && uc->uc_mcontext.pc < (u64)_end) {  /* dxrun's own code, not a call: again later */
        t->retry_pc = uc->uc_mcontext.pc;
        __atomic_store_n(&t->retry, 1, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64);
        return;
    }
    park(t, uc, 1);
}

void dx_thread_trap_exit(struct dx_thread *t, struct l_ucontext *uc)
{
    /* at the return to Darwin code of a suspended thread: held here, every signal blocked, until resumed */
    u64 all = ~0ul, old = 0;
    lsys4(L_rt_sigprocmask, 0 /* SIG_BLOCK */, &all, &old, 8);
    if (__atomic_load_n(&t->suspend, __ATOMIC_ACQUIRE) > 0) park(t, uc, 1);
    else if (t->stop_kind == 2) { t->stop_kind = 0; t->stop_uc = NULL; __atomic_store_n(&t->stopped, 0, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64); }
    dx_ctl_hold_pending();  /* 14.INIX-914: a pid_suspend that the signal could not hold for (ctl.c): here no dxrun lock is held */
    lsys4(L_rt_sigprocmask, 2 /* SIG_SETMASK */, &old, 0, 8);
}

/* 10.INIX-843: a workqueue thread about to enter Darwin code from dxrun (wq_run): held here while suspended, with the context of the call it
 * leaves (workq_kernreturn), or none if it has not run Darwin code yet; then that call's context is no longer its own (dx_jump does not
 * return through trap.c) */
void dx_thread_before_run(struct dx_thread *t)
{
    u64 all = ~0ul, old = 0;
    lsys4(L_rt_sigprocmask, 0 /* SIG_BLOCK */, &all, &old, 8);
    if (__atomic_load_n(&t->suspend, __ATOMIC_ACQUIRE) > 0) park(t, t->trap_uc, t->trap_uc ? 1 : 3);
    else if (t->stop_kind) { t->stop_kind = 0; t->stop_uc = NULL; __atomic_store_n(&t->stopped, 0, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64); }
    t->trap_uc = NULL; t->noctx = 0;
    dx_ctl_hold_pending();  /* 14.INIX-914 */
    dx_ctl_gate(t);         /* 14.INIX-914: a workqueue thread made or woken during a hold waits for it */
    lsys4(L_rt_sigprocmask, 2 /* SIG_SETMASK */, &old, 0, 8);
}

static void susp_install(void)
{
    static int done;
    if (__atomic_exchange_n(&done, 1, __ATOMIC_ACQ_REL)) return;
    extern void dx_sigrestorer(void);
    struct l_sigaction sa = { susp_entry, L_SA_SIGINFO | L_SA_ONSTACK | L_SA_RESTART | L_SA_RESTORER, (void *)dx_sigrestorer, ~0ul };
    lsys4(L_rt_sigaction, DX_SIG_SUSP, &sa, 0, 8);
}

/* KERN_SUCCESS once the thread is held (or itself: it stops at the exit of this call); KERN_TERMINATED when it is gone. It waits until the
 * thread is held, however long: a success for a thread still running would hand moving state to a crash reporter or a stack scan. A wait
 * of more than 3 s logs one line every 3 s naming the thread, its last call and where the signal last found it. */
int dx_thread_suspend(struct dx_thread *t)
{
    susp_install();
    if (__atomic_load_n(&t->gone, __ATOMIC_ACQUIRE)) return 0x25 /* KERN_TERMINATED */;
    int pid = (int)lsys0(L_getpid), self = (int)lsys0(L_gettid);
    if (__atomic_fetch_add(&t->suspend, 1, __ATOMIC_SEQ_CST) > 0 || t->tid == self) return 0;
    for (long k = 0; !__atomic_load_n(&t->stopped, __ATOMIC_SEQ_CST); k++) {
        if (__atomic_load_n(&t->gone, __ATOMIC_ACQUIRE)) {
            __atomic_fetch_sub(&t->suspend, 1, __ATOMIC_ACQ_REL); return 0x25 /* KERN_TERMINATED */;
        }
        if (k && k % 1500 == 0)
            dx_fprintf(dx.logfd, "dxrun: thread_suspend: tid %d (port 0x%x) not stopped after %ld s; its last call %d; last in dxrun code at pc 0x%lx\n",
                       t->tid, t->port, k / 500, t->last_call, t->retry_pc);
        /* 14.INIX-914: re-send every 10 ms while not stopped: catches a thread whose first signal arrived before set_altstack (dx_uc_thread
         * returned NULL without setting retry) and a thread that exited after the first tgkill succeeded */
        if ((k == 0 || k % 5 == 0 || __atomic_exchange_n(&t->retry, 0, __ATOMIC_ACQ_REL)) && lsys3(L_tgkill, pid, t->tid, DX_SIG_SUSP) < 0) {
            __atomic_fetch_sub(&t->suspend, 1, __ATOMIC_ACQ_REL); return 0x25 /* KERN_TERMINATED */;
        }
        struct l_timespec ts = { 0, 2000000 };
        dx_futex_wait(&t->stopped, 0, &ts);
    }
    return 0;
}

/* KERN_FAILURE when its count is already 0 */
int dx_thread_resume(struct dx_thread *t)
{
    int c = __atomic_load_n(&t->suspend, __ATOMIC_ACQUIRE);
    do { if (c <= 0) return 5 /* KERN_FAILURE */; } while (!__atomic_compare_exchange_n(&t->suspend, &c, c - 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE));
    if (c == 1) {
        dx_futex_wake(&t->suspend, 64);
        if (t->stop_kind == 2 || t->stop_kind == 3) lsys3(L_tgkill, (int)lsys0(L_getpid), t->tid, DX_SIG_SUSP);  /* held in a call or never run: let it go */
    }
    return 0;
}
