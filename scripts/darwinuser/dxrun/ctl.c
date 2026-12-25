/* 10.INIX-850: a process's suspend state, as another process asks for it: pid_suspend, pid_resume and task_info's suspend count.
 * On the Mac these are the task's counts (xnu task_pidsuspend, task_pidresume), not signals: the parent's waitpid sees no stop and the
 * program no SIGCONT. Mac record (tests/pid_resume.rs, scripts/darwinuser/pidresume850_mac.sh, root):
 * - POSIX_SPAWN_START_SUSPENDED: count 1; SIGCONT ends it (main.c); pid_resume does not: EPERM.
 * - pid_suspend: one level: count +1, a second one EPERM. pid_resume undoes only that: count -1, else EPERM.
 * dxrun follows the Mac's root (runningboardd): an ordinary user's darwin pid_suspend is EPERM on the Mac and allowed here.
 *
 * The state is one shared page, a memfd on descriptor CTL_FD that other processes open through /proc/PID/fd. No thread serves it: under
 * qemu-user the first thread a forked child makes takes the CPU index of a parent thread that the fork dropped, and qemu's plugin aborts
 * on the duplicate (plugins/core.c qemu_plugin_vcpu_init__async). A pid_suspend sets the page's flag and sends DX_SIG_CTL. The hold runs
 * only at a safe point (14.INIX-914, as 843's thread hold does). A thread that takes the signal in Darwin code, outside any system call,
 * holds every other thread (843's thread hold), answers, and waits with every signal blocked until pid_resume clears the flag. A thread
 * that takes it inside a system call, or in dxrun's own code, may hold a dxrun lock that another thread needs: the hold would wait for that
 * thread for ever. It only sets `pending` and returns, and the thread that next returns to Darwin code (dx_thread_trap_exit,
 * dx_thread_before_run) makes the hold. The asker sends the signal again every 10 ms until the answer. The page's futexes are shared
 * ones (another process wakes them). */
#include "dx.h"

#define CTL_FD 1013
#define DX_SIG_CTL 41 /* a Linux real-time signal, never in a guest's mask (signal.c maps Darwin signals 1-31 only) */
#define FUTEX_SHARED_WAIT 0
#define FUTEX_SHARED_WAKE 1

struct ctl_page {
    volatile int lock;    /* between requesters */
    volatile int held;    /* 1 while held by POSIX_SPAWN_START_SUSPENDED, before dyld (main.c) */
    volatile int pidsusp; /* 1 after pid_suspend, until pid_resume */
    volatile int ack;     /* the target's answer to a suspend: its threads are held */
    volatile int holding; /* 14.INIX-914: one thread makes the hold (the signal comes again every 10 ms; two holders would wait for each other) */
    volatile int pending; /* 14.INIX-914: the signal found no safe point (a system call, dxrun's code); the next return to Darwin code holds */
    volatile u64 rc;      /* 14.INIX-914: high 32 bits: the number of this pid_suspend (a thread found in a call stamps it, dx_thread.ctl_round); low 32 bits:
                           * the threads stamped in this round (blocked in a call, or a workqueue thread that has not run Darwin code). One word, so a stamp
                           * never lands in a round other than the one it read */
    volatile int nthreads; /* 14.INIX-914: the target's thread count, as it last published it (the asker cannot read the target's memory) */
};

static struct ctl_page *page;

extern char __ehdr_start[], _end[];
extern struct dx_thread **dx_threads_head;

static int rc_round(struct ctl_page *p) { return (int)(__atomic_load_n(&p->rc, __ATOMIC_ACQUIRE) >> 32); }
static int rc_count(struct ctl_page *p) { return (int)(u32)__atomic_load_n(&p->rc, __ATOMIC_ACQUIRE); }

static void fwait(volatile int *a, int v, long ms)
{
    struct l_timespec ts = { ms / 1000, (ms % 1000) * 1000000 };
    lsys6(L_futex, a, FUTEX_SHARED_WAIT, v, ms >= 0 ? &ts : 0, 0, 0);
}
static void fwake(volatile int *a) { lsys6(L_futex, a, FUTEX_SHARED_WAKE, 0x7fffffff, 0, 0, 0); }
static void plock(struct ctl_page *p)
{
    int c = 0;
    if (__atomic_compare_exchange_n(&p->lock, &c, 1, 0, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED)) return;
    if (c != 2) c = __atomic_exchange_n(&p->lock, 2, __ATOMIC_ACQUIRE);
    while (c != 0) { fwait(&p->lock, 2, -1); c = __atomic_exchange_n(&p->lock, 2, __ATOMIC_ACQUIRE); }
}
static void punlock(struct ctl_page *p) { if (__atomic_exchange_n(&p->lock, 0, __ATOMIC_RELEASE) == 2) fwake(&p->lock); }

/* 14.INIX-914: every other Darwin thread of this process held (843's thread hold). The list is read under its lock (dx_threads_snapshot), once
 * per round, and never while a thread is waited for (that thread may need the lock). A round holds the threads that it has not held yet, and
 * the rounds go on until one finds none, so a thread made meanwhile is held too. *HELD gets the threads held, for the release. */
static void hold_others(struct dx_thread ***held, int *nheld)
{
    int self = (int)lsys0(L_gettid), cap = 0, n = 0;
    struct dx_thread **h = 0;
    for (;;) { /* every round holds one thread at least, and no thread runs that is not held (or gated: dx_ctl_gate), so the rounds end */
        int m = 0, fresh = 0;
        struct dx_thread **s = dx_threads_snapshot(self, &m);
        for (int i = 0; i < m; i++) {
            int k = 0;
            while (k < n && h[k] != s[i]) k++;
            if (k < n) continue;
            if (dx_thread_suspend(s[i]) != 0) continue;
            if (n == cap) { cap = cap ? cap * 2 : 16; h = dx_realloc(h, (size_t)cap * sizeof *h); }
            h[n++] = s[i]; fresh++;
        }
        dx_free(s);
        if (!fresh) break;
    }
    *held = h; *nheld = n;
}

static void release_others(struct dx_thread **h, int n)
{
    for (int i = 0; i < n; i++) dx_thread_resume(h[i]);
    dx_free(h);
}

/* a pid_suspend, at a safe point (Darwin code, or the exit of a system call: no dxrun lock held). This thread holds the others, then itself
 * until pid_resume, with every signal blocked */
static int hold_process(struct ctl_page *p)
{
    int none = 0;
    if (!__atomic_compare_exchange_n(&p->holding, &none, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) return 0;
    u64 all = ~0ul, old = 0; lsys4(L_rt_sigprocmask, 0 /* SIG_BLOCK */, &all, &old, 8);
    struct dx_thread **h = 0; int n = 0;
    hold_others(&h, &n);
    __atomic_store_n(&p->ack, 1, __ATOMIC_RELEASE); fwake(&p->ack);
    for (;;) {
        while (p->pidsusp) fwait(&p->pidsusp, 1, -1);
        /* a pid_suspend right after the pid_resume finds `holding` and `ack` still set and leaves them (dx_ctl_ask): it is held already */
        plock(p);
        if (!p->pidsusp) { __atomic_store_n(&p->ack, 0, __ATOMIC_RELEASE); __atomic_store_n(&p->holding, 0, __ATOMIC_RELEASE); punlock(p); break; }
        punlock(p);
    }
    release_others(h, n);
    lsys4(L_rt_sigprocmask, 2 /* SIG_SETMASK */, &old, 0, 8);
    return 1;
}

/* a thread about to run Darwin code (thread.c: a new thread before dx_jump, a workqueue thread in dx_thread_before_run) while a pid_suspend is
 * in force: it holds the process itself if no thread does yet, else it waits, marked stopped as thread.c's park() does, so that the holder's
 * dx_thread_suspend of it ends. xnu gives a new thread the task's suspend count. */
void dx_ctl_gate(struct dx_thread *t)
{
    struct ctl_page *p = page;
    for (;;) {
        if (!p || !p->pidsusp || p->held) return;
        if (hold_process(p)) return;
        u64 all = ~0ul, old = 0; lsys4(L_rt_sigprocmask, 0 /* SIG_BLOCK */, &all, &old, 8);
        __atomic_store_n(&t->stopped, 1, __ATOMIC_RELEASE); dx_futex_wake(&t->stopped, 64);
        while (p->pidsusp && p->holding && !p->held) fwait(&p->pidsusp, 1, -1);
        /* a thread hold (843) that came while this thread waited is still in force: no Darwin code until it ends, as thread.c's park() has it */
        /* stopped goes to 0 first and the hold count is read after it (SEQ_CST, as dx_thread_suspend's add then read of stopped): a hold that lands
         * between the two sees stopped 0 and waits, or this loop sees its count and parks again */
        for (;;) {
            __atomic_store_n(&t->stopped, 0, __ATOMIC_SEQ_CST); dx_futex_wake(&t->stopped, 64);
            if (!dx_thread_park_gated(t)) break;
        }
        lsys4(L_rt_sigprocmask, 2 /* SIG_SETMASK */, &old, 0, 8);
    }
}

/* a thread made (GONE 0) or gone (1): the page's thread count, and the in-call count without a thread that left */
void dx_ctl_thread_event(struct dx_thread *t, int gone)
{
    struct ctl_page *p = page;
    if (!p) return;
    if (gone && t->ctl_round) {
        u64 v = __atomic_load_n(&p->rc, __ATOMIC_ACQUIRE);
        while ((int)(v >> 32) == t->ctl_round && (u32)v && !__atomic_compare_exchange_n(&p->rc, &v, v - 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) ;
        t->ctl_round = 0;
    }
    __atomic_store_n(&p->nthreads, dx_thread_count(), __ATOMIC_RELEASE);
}

/* whether a hold waits for a safe point (trap.c asks at each system call's exit) */
int dx_ctl_pending(void) { return page && page->pending; }

/* at a return to Darwin code (thread.c: dx_thread_trap_exit, dx_thread_before_run): the hold that DX_SIG_CTL found no safe point for */
void dx_ctl_hold_pending(void)
{
    struct ctl_page *p = page;
    if (!p || !__atomic_exchange_n(&p->pending, 0, __ATOMIC_ACQ_REL)) return;
    if (p->pidsusp && !p->held) hold_process(p);
}

/* stamp T for this round, once */
static void ctl_mark(struct ctl_page *p, struct dx_thread *t)
{
    u64 v = __atomic_load_n(&p->rc, __ATOMIC_ACQUIRE);
    for (;;) { /* the round and the count change together: a new round (pid_suspend) makes the CAS fail, and the stamp is read again */
        int r = (int)(v >> 32);
        if (t->ctl_round == r) return;
        if (__atomic_compare_exchange_n(&p->rc, &v, v + 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) { t->ctl_round = r; fwake(&p->ack); return; }
    }
}

/* DX_SIG_CTL: a pid_suspend. In Darwin code outside a system call this thread holds the others at once. Inside a system call, or in dxrun's
 * own code (it may hold a dxrun lock that another thread needs), it leaves the hold to the next thread that returns to Darwin code.
 * 14.INIX-914: xnu's pid_suspend returns when no thread runs user code, and a blocked thread does not. A thread in a call stamps the round
 * (the asker counts the stamps). The asker's kill goes to one thread only (Linux picks the main thread, often in mach_msg): that handler (si_code
 * not SI_TKILL) sends the signal on to every thread not stamped yet. The list is read without its lock: nodes are never freed. */
static void ctl_entry(int sig, struct l_siginfo *si, void *ucv)
{
    (void)sig;
    struct ctl_page *p = page;
    struct l_ucontext *uc = ucv;
    if (!p || !p->pidsusp || p->held || p->ack || p->holding) return;
    struct dx_thread *t = dx_uc_thread(uc);
    int incall = t && (t->trap_uc || t->noctx);
    if (incall || (uc && uc->uc_mcontext.pc >= (u64)__ehdr_start && uc->uc_mcontext.pc < (u64)_end)) {
        __atomic_store_n(&p->nthreads, dx_thread_count(), __ATOMIC_RELEASE);
        if (incall) ctl_mark(p, t);
        if (si && si->si_code != -6 /* SI_TKILL */) {
            int pid = (int)lsys0(L_getpid), self = (int)lsys0(L_gettid), r = rc_round(p);
            for (struct dx_thread *o = *dx_threads_head; o; o = o->next) {
                int tid = o->tid;
                if (tid && tid != self && o->ctl_round != r) lsys3(L_tgkill, pid, tid, DX_SIG_CTL);
            }
        }
        __atomic_store_n(&p->pending, 1, __ATOMIC_RELEASE);
        return;
    }
    hold_process(p);
}

static void make_page(int hold)
{
    int f = (int)lsys2(L_memfd_create, "dxrun-ctl", 1 /* MFD_CLOEXEC */);
    if (f < 0) return;
    lsys2(L_ftruncate, f, 4096);
    if (f != CTL_FD) { lsys3(L_dup3, f, CTL_FD, L_O_CLOEXEC); lsys1(L_close, f); }
    long r = lsys6(L_mmap, 0, 4096, PROT_READ | PROT_WRITE, L_MAP_SHARED, CTL_FD, 0);
    if (r < 0 && r >= -4095) { lsys1(L_close, CTL_FD); return; }
    page = (struct ctl_page *)r;
    page->held = hold;
}

/* at start, before dyld: HOLD for POSIX_SPAWN_START_SUSPENDED */
void dx_ctl_start(int hold)
{
    extern void dx_sigrestorer(void);
    struct l_sigaction sa = { ctl_entry, L_SA_SIGINFO | L_SA_ONSTACK | L_SA_RESTART | L_SA_RESTORER, (void *)dx_sigrestorer, ~0ul };
    lsys4(L_rt_sigaction, DX_SIG_CTL, &sa, 0, 8);
    make_page(hold);
}

/* the child of a Darwin fork: the parent's page is shared with it; a page of its own, not suspended */
void dx_ctl_forked(void)
{
    int round = page ? rc_round(page) : 0;
    if (page) { lsys2(L_munmap, (u64)page, 4096); page = 0; }
    lsys1(L_close, CTL_FD);
    dx_threads_forked();
    make_page(0);
    if (page) { page->rc = (u64)(u32)(round + 0x10000) << 32; page->nthreads = dx_thread_count(); } /* the surviving thread's stamp cannot match a round of the new page */
}

/* main.c: SIGCONT ended the POSIX_SPAWN_START_SUSPENDED hold; a pid_suspend made meanwhile holds on until pid_resume */
void dx_ctl_unhold(void)
{
    struct ctl_page *p = page;
    if (!p) return;
    plock(p); p->held = 0; punlock(p);
    while (p->pidsusp) fwait(&p->pidsusp, 1, -1);
}

static struct ctl_page *open_page(int pid)
{
    if (pid == (int)lsys0(L_getpid)) return page;
    char path[64], link[64];
    dx_snprintf(path, sizeof path, "/proc/%d/fd/%d", pid, CTL_FD);
    long n = lsys4(L_readlinkat, -100, path, link, sizeof link - 1);
    if (n <= 0) return 0;
    link[n] = 0;
    if (strncmp(link, "/memfd:dxrun-ctl", 16)) return 0;
    int f = (int)lsys4(L_openat, -100, path, 2 /* O_RDWR */ | L_O_CLOEXEC, 0);
    if (f < 0) return 0;
    long r = lsys6(L_mmap, 0, 4096, PROT_READ | PROT_WRITE, L_MAP_SHARED, f, 0);
    lsys1(L_close, f);
    return r < 0 && r >= -4095 ? 0 : (struct ctl_page *)r;
}

/* ask process PID: 'S', 'R' or 'C'. Returns its errno (0 on success), *COUNT its suspend count; -1 when PID is not a dxrun process */
int dx_ctl_ask(int pid, u8 req, int *count)
{
    struct ctl_page *p = open_page(pid);
    if (!p) return -1;
    int e = 0, self = p == page, signal = 0;
    plock(p);
    if (req == 'S') {
        if (p->pidsusp) e = 1; /* EPERM */
        else {
            p->pidsusp = 1;
            /* a hold that pid_resume has released but not left yet (holding, ack): it stays held, the holder sees pidsusp again (hold_process) */
            if (!p->held && !(p->holding && p->ack)) {
                __atomic_store_n(&p->rc, (u64)(u32)(rc_round(p) + 1) << 32, __ATOMIC_RELEASE);
                __atomic_store_n(&p->ack, 0, __ATOMIC_RELEASE); signal = 1;
            }
        }
    } else if (req == 'R') {
        if (!p->pidsusp) e = 1;
        else { p->pidsusp = 0; fwake(&p->pidsusp); }
    }
    if (count) *count = p->held + p->pidsusp;
    punlock(p);
    /* after the unlock: on itself the handler may run on this thread at once, and a pid_resume needs the lock.
     * 14.INIX-914: a handler that finds no safe point only sets `pending`, so the signal goes again every 10 ms until the answer; a
     * pid_resume meanwhile ends the wait too */
    if (signal) {
        if (lsys2(L_kill, pid, DX_SIG_CTL) < 0) { plock(p); p->pidsusp = 0; punlock(p); e = 3; /* ESRCH */ }
        else if (!self) {
            int done = 0, gone = 0;
            for (int k = 0; k < 500 && !done; k++) {
                int n = __atomic_load_n(&p->nthreads, __ATOMIC_ACQUIRE);
                done = __atomic_load_n(&p->ack, __ATOMIC_ACQUIRE) || !p->pidsusp || (n > 0 && rc_count(p) >= n);
                if (done) break;
                fwait(&p->ack, 0, 10);
                if (lsys2(L_kill, pid, DX_SIG_CTL) < 0) { gone = 1; break; }
            }
            if (gone) e = 3; /* ESRCH */
            if (!done && !gone) {
                /* xnu's pid_suspend never waits for blocked threads and never gives EAGAIN (it returns 0, EPERM, ESRCH or EINVAL). At the limit the
                 * suspend stays: `pidsusp` and `pending` stay set, the call returns 0, and a thread that is not held yet stops at the next
                 * exit of a system call, at the gate or in dx_thread_before_run (dx_ctl_hold_pending) */
                plock(p);
                if (!p->ack) __atomic_store_n(&p->pending, 1, __ATOMIC_RELEASE);
                int inc = rc_count(p), nt = p->nthreads;
                punlock(p);
                dx_fprintf(dx.logfd, "dxrun: pid_suspend(%d): no thread held after 5 s: %d of %d threads in a call; the others stop at their next call exit\n", pid, inc, nt);
            }
        }
    }
    if (!self) lsys2(L_munmap, (u64)p, 4096);
    return e;
}
