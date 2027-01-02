/* mo-cbelct: deterministic host unit test for dxrun/thread.c workqueue wakeup handoff (wq_more_locked)
 * and dx_wq_kick behavior.
 *
 * Includes the real thread.c over minimal host stubs so there is zero duplicated scheduling logic.
 */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DX_H
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int16_t i16;
typedef int32_t i32;
typedef int64_t i64;
typedef int64_t isize;

struct l_timespec { i64 tv_sec; i64 tv_nsec; };
struct l_stack { void *ss_sp; int ss_flags; size_t ss_size; };
struct l_sigaction { void *handler; u64 flags; void *restorer; u64 mask; };
struct l_siginfo { int si_signo, si_errno, si_code, pad; u64 addr; u64 rest[14]; };
struct l_sigcontext { u64 fault_address; u64 regs[31]; u64 sp, pc, pstate; u8 reserved[64]; };
struct l_ucontext { u64 uc_flags; void *uc_link; struct l_stack uc_stack; u64 uc_sigmask; u8 pad[120]; struct l_sigcontext uc_mcontext; };
struct dx_regs { u64 *x; u64 *sp; u64 *pc; u64 *pstate; struct l_ucontext *uc; };

struct dx_thread {
    int tid;
    u32 port;
    u32 reply_port;
    u64 pthread;
    void *altstack;
    struct dx_thread *next;
    volatile int wq_wait;
    int is_wq;
    u64 wq_stack;
    int wq_prio;
    int wq_coop;
    int kevent_flags;
    u64 wl_kqid;
    u64 sigmask;
    u64 dss_sp, dss_size; int dss_flags;
    volatile u32 held;
    volatile u32 wsys_raise;
    volatile u64 held_lmask;
    int wsys_fired;
    volatile int cur_nr;
    u64 *cur_x;
    volatile u64 cur_lr, cur_fp;
    volatile int iopol[32];
    volatile int cancel;
    struct l_ucontext *volatile trap_uc, *volatile stop_uc;
    volatile int suspend, stopped, stop_kind, retry, gone;
    volatile int ctl_round;
    volatile int noctx;
    volatile int last_call;
    volatile u64 retry_pc;
    u64 wi_id;
    u32 share_seen;
};

static struct {
    int ncpu;
    int nopatch;
    int trace;
    int pac;
    int trace_ts;
    int logfd;
} dx = { .ncpu = 4, .logfd = 2 };

typedef struct { int v; } dx_lock_t;
#define DX_LOCK(x) static dx_lock_t x
static void dx_lock(dx_lock_t *l) { l->v++; }
static void dx_unlock(dx_lock_t *l) { l->v--; }

#define PROT_READ 1
#define PROT_WRITE 2
#define PROT_NONE 0
#define L_MAP_PRIVATE 2
#define L_MAP_ANON 0x20
#define L_MAP_NORESERVE 0x4000
#define L_CLONE_VM 0x100
#define L_CLONE_FS 0x200
#define L_CLONE_FILES 0x400
#define L_CLONE_SIGHAND 0x800
#define L_CLONE_THREAD 0x10000
#define L_CLONE_SYSVSEM 0x40000
#define L_SA_SIGINFO 4
#define L_SA_ONSTACK 0x08000000
#define L_SA_RESTART 0x10000000
#define L_SA_RESTORER 0x04000000
#define L_FUTEX_WAIT 0
#define L_FUTEX_WAKE 1
#define DX_SIG_SUSP 40
#define DX_MACH_HZ 24000000ul
#define DX_NSEC_PER_SEC 1000000000ul
#define DX_RAW_NEG(e) ((long)(0x4000000000000000ul | (u32)(int)(e)))
#define DX_TRACE(lvl, ...) do { (void)(lvl); } while (0)

enum {
    L_gettid = 1, L_getpid, L_mmap, L_munmap, L_mprotect, L_rt_sigprocmask, L_rt_sigaction, L_sigaltstack,
    L_futex, L_exit, L_prctl, L_sched_yield, L_clock_gettime, L_nanosleep, L_tkill, L_tgkill
};

static void *dx_alloc(size_t n) { return malloc(n); }
static void *dx_calloc(size_t n) { return calloc(1, n); }
static void dx_free(void *p) { free(p); }
static void dx_fatal(const char *fmt, ...) { (void)fmt; abort(); }
static void dx_fprintf(int fd, const char *fmt, ...) { (void)fd; (void)fmt; }
static u64 rd_tpidr(void) { return 0; }
static void wr_tpidr(u64 v) { (void)v; }
static void dx_sigrestorer(void) {}
static long dx_mach(int n, u64 *a, struct dx_regs *r) { (void)n; (void)a; (void)r; return 0; }
void dx_thread_before_run(struct dx_thread *t);
static long dx_lsys_sig(int nr, u64 a0, u64 a1, u64 a2, u64 a3, u64 a4, u64 a5)
{
    (void)nr; (void)a0; (void)a1; (void)a2; (void)a3; (void)a4; (void)a5;
    return 0;
}
static int dx_futex_wait_sig(volatile int *a, int v, const struct l_timespec *ts) { (void)a; (void)v; (void)ts; return 0; }
static int dx_futex_wait(volatile int *a, int v, const struct l_timespec *ts) { (void)a; (void)v; (void)ts; return 0; }
static u32 dx_new_thread_port(void) { static u32 p = 0x1003; p += 0x100; return p; }
static void dx_thread_port_gone(u32 p) { (void)p; }
static void dx_sud_on(void) {}
static void dx_set_tpidrro(u64 v) { (void)v; }
static void dx_pac_apply(void) {}
static int dx_errno(long e) { return e < 0 ? (int)(-e) : 0; }
static u64 dx_mach_absolute_time(void) { return 1000000ul; }
static u64 dx_ns_to_ticks(u64 ns) { return (ns * 3ul) / 125ul; }
static u64 dx_ticks_to_ns(u64 t) { return (t * 125ul) / 3ul; }
static void dx_ctl_gate(struct dx_thread *t) { (void)t; }
static void dx_ctl_thread_event(struct dx_thread *t, int gone) { (void)t; (void)gone; }
static int dx_ctl_pending(void) { return 0; }
static void dx_ctl_hold_pending(void) {}
static int dx_sig_restart(u32 held) { (void)held; return 0; }
static void dx_va_mapped(u64 a, u64 s) { (void)a; (void)s; }
static void dx_va_unmapped(u64 a, u64 s) { (void)a; (void)s; }
static long dx_va_map(u64 h, u64 s, u64 a, int p, int f, int fd, u64 o)
{
    (void)h; (void)a; (void)p; (void)f; (void)fd; (void)o;
    return (long)(uintptr_t)calloc(1, (size_t)s);
}
static int dx_ulock_shared_wait(u64 a, u32 v, u64 ns) { (void)a; (void)v; (void)ns; return 0; }
static int dx_ulock_shared_wake(u64 a, int all) { (void)a; (void)all; return 0; }

static int cnt_futex_wake;
static int cnt_clone;
static int mock_kq_has_events;
static int mock_kq_mgr_ok_seen = -1;

static int dx_futex_wake(volatile int *a, int n) { (void)a; (void)n; cnt_futex_wake++; return 1; }

int dx_kq_take_events(u8 *out, int max, u64 *kqid, u32 *pp, u8 *data, u32 datacap, int mgr_ok)
{
    (void)out; (void)max; (void)kqid; (void)pp; (void)data; (void)datacap; (void)mgr_ok;
    return 0;
}
int dx_kq_has_events(int mgr_ok)
{
    mock_kq_mgr_ok_seen = mgr_ok;
    return mock_kq_has_events;
}
int dx_wl_return(u64 id, u8 *ch, int nch, u8 *ev, int nev)
{
    (void)id; (void)ch; (void)nch; (void)ev; (void)nev;
    return 0;
}
long dx_kevent_apply(u8 *changes, int n) { (void)changes; (void)n; return 0; }
long dx_clone(long flags, void *stack, void *ptid, void *tls, void *ctid, int (*fn)(void *), void *arg)
{
    (void)flags; (void)stack; (void)ptid; (void)tls; (void)ctid; (void)fn; (void)arg;
    cnt_clone++;
    return 2000 + cnt_clone;
}
void dx_enter(u64 entry, u64 sp, u64 x0, u64 x1, u64 x2, u64 x3, u64 x4, u64 x5)
{
    (void)entry; (void)sp; (void)x0; (void)x1; (void)x2; (void)x3; (void)x4; (void)x5;
    abort();
}
u64 dx_dqoff;
void dx_jump(u64 entry, u64 sp, u64 x0, u64 x1, u64 x2, u64 x3, u64 x4, u64 x5)
{
    (void)entry; (void)sp; (void)x0; (void)x1; (void)x2; (void)x3; (void)x4; (void)x5;
    abort();
}

static long stub_lsys(int nr, u64 a0, u64 a1, u64 a2, u64 a3, u64 a4, u64 a5)
{
    (void)a0; (void)a2; (void)a3; (void)a4; (void)a5;
    if (nr == L_gettid) return 1001;
    if (nr == L_getpid) return 1000;
    if (nr == L_mmap) return (long)(uintptr_t)calloc(1, (size_t)a1);
    if (nr == L_sigaltstack && a1) { memset((void *)(uintptr_t)a1, 0, sizeof(struct l_stack)); return -1; }
    return 0;
}

#define lsys0(n) stub_lsys(n, 0, 0, 0, 0, 0, 0)
#define lsys1(n, a) stub_lsys(n, (u64)(a), 0, 0, 0, 0, 0)
#define lsys2(n, a, b) stub_lsys(n, (u64)(a), (u64)(b), 0, 0, 0, 0)
#define lsys3(n, a, b, c) stub_lsys(n, (u64)(a), (u64)(b), (u64)(c), 0, 0, 0)
#define lsys4(n, a, b, c, d) stub_lsys(n, (u64)(a), (u64)(b), (u64)(c), (u64)(d), 0, 0)
#define lsys6(n, a, b, c, d, e, f) stub_lsys(n, (u64)(a), (u64)(b), (u64)(c), (u64)(d), (u64)(e), (u64)(f))

#include THREAD_C

static void test_wq_more_unstrands_workloops(void)
{
    wq_idle = 0;
    wq_starting = 0;
    wq_total = 1;
    wq_mgr = NULL;
    wq_pending_mgr = 0;
    memset(wq_pending, 0, sizeof wq_pending);
    mock_kq_has_events = 0;

    /* No pending work -> WQ_NOTHING. */
    assert(wq_more_locked() == WQ_NOTHING);

    /* Pending kevent/workloop with 0 idle threads and 0 starting -> must spawn a worker (WQ_START). */
    mock_kq_has_events = 1;
    assert(wq_more_locked() == WQ_START);
    assert(wq_starting == 1);
    assert(mock_kq_mgr_ok_seen == 1);

    /* While a worker is already starting, do not over-spawn. */
    assert(wq_more_locked() == WQ_NOTHING);
    wq_starting = 0;

    /* With an idle worker parked, must wake it (WQ_WAKE) even without leaving the cooperative pool! */
    wq_idle = 1;
    int seq0 = wq_seq;
    assert(wq_more_locked() == WQ_WAKE);
    assert(wq_seq == seq0 + 1);

    /* When wq_mgr is busy, dx_kq_has_events is queried with mgr_ok == 0. */
    struct dx_thread fake_mgr = { 0 };
    wq_mgr = &fake_mgr;
    mock_kq_mgr_ok_seen = -1;
    mock_kq_has_events = 0;
    assert(wq_more_locked() == WQ_NOTHING);
    assert(mock_kq_mgr_ok_seen == 0);
    wq_mgr = NULL;

    /* dx_wq_kick skips futex_wake when wq_idle == 0, and spawns when wq_starting == 0. */
    wq_idle = 0;
    wq_starting = 0;
    cnt_futex_wake = 0;
    cnt_clone = 0;
    dx_wq_kick();
    assert(cnt_futex_wake == 0);
    assert(cnt_clone == 1);
    assert(wq_starting == 1);

    /* dx_wq_kick wakes futex and skips clone when wq_idle > 0. */
    wq_idle = 1;
    wq_starting = 0;
    cnt_futex_wake = 0;
    cnt_clone = 0;
    dx_wq_kick();
    assert(cnt_futex_wake == 1);
    assert(cnt_clone == 0);

    printf("ok   thread.c wq_more_locked unstrands workloops and dx_wq_kick avoids idle-less futex_wake\n");
}

int main(void)
{
    test_wq_more_unstrands_workloops();
    printf("dxrun_thread_wq_test: all passed\n");
    return 0;
}
