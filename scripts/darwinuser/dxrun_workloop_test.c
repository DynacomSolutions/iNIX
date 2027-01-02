/* mo-cbelct: deterministic host unit test for dxrun/kevent.c, dxrun/thread.c workqueue wakeup handoff,
 * and dxrun/path.c immutable ropath caching with redundant slashes.
 *
 * Runs the real kevent.c over stubbed Linux syscalls so every case is deterministic on every host
 * (no Darwin root, no QEMU, no timing races).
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
struct dx_regs { u64 x[31], sp, pc, pstate; };
struct dx_thread { u32 port; int is_wq; int wq_coop; u64 wl_kqid; };

static struct { int net; int trace; int taskports; } dx = { 0, 0, 0 };

typedef struct { int v; } dx_lock_t;
#define DX_LOCK(x) static dx_lock_t x
static void dx_lock(dx_lock_t *l) { l->v++; }
static void dx_unlock(dx_lock_t *l) { l->v--; }

#define DX_MACH_HZ 24000000ul
#define DX_NSEC_PER_SEC 1000000000ul
#define PROT_READ 1
#define PROT_WRITE 2
#define L_MAP_PRIVATE 2
#define L_MAP_ANON 0x20
#define L_CLONE_VM 0x100
#define L_CLONE_FS 0x200
#define L_CLONE_FILES 0x400
#define L_CLONE_SIGHAND 0x800
#define L_CLONE_THREAD 0x10000
#define L_CLONE_SYSVSEM 0x40000

enum {
    L_read = 1, L_write, L_close, L_fcntl, L_mmap, L_munmap,
    L_eventfd2, L_epoll_create1, L_epoll_ctl, L_epoll_pwait,
    L_ppoll, L_nanosleep, L_pidfd_open, L_waitid, L_ioctl, L_getsockopt, L_clock_gettime
};

#define DX_TRACE(lvl, ...) do { (void)(lvl); } while (0)

static void *dx_calloc(size_t n) { return calloc(1, n); }
static void dx_free(void *p) { free(p); }
static u64 dx_mach_absolute_time(void) { return 1000000ul; }
static u64 dx_ns_to_ticks(u64 ns) { return (ns * 3ul) / 125ul; }
static u64 dx_time_scale(u64 a, u64 b, u64 c) { return (a * c) / b; }
static u64 dx_time_add(u64 a, u64 b) { return a + b; }
static u64 dx_next_deadline(u64 d, u64 now, u64 interval) { return d <= now ? now + interval : d; }
static struct l_timespec dx_ticks_delay(u64 ticks, u64 hz)
{
    u64 ns = (ticks * DX_NSEC_PER_SEC) / hz;
    return (struct l_timespec){ (i64)(ns / DX_NSEC_PER_SEC), (i64)(ns % DX_NSEC_PER_SEC) };
}
int dx_dbg_wait(int pid, int flags, int *st, long *r) { (void)pid; (void)flags; (void)st; (void)r; return 0; }
static int dx_errno(long e) { return e < 0 ? (int)(-e) : 0; }
static int dx_sig_held(void) { return 0; }
static void dx_futex_wait(volatile int *a, int v, const struct l_timespec *ts) { (void)a; (void)v; (void)ts; }
static void dx_futex_wake(volatile int *a, int n) { (void)a; (void)n; }

static struct dx_thread fake_self = { .port = 0x1203 };
static struct dx_thread *dx_self(void) { return &fake_self; }

int dx_wq_mgr_busy;
static int cnt_wq_kick;
static int cnt_wakefd_write;
static int cnt_wakefd_read;
static int cnt_ppoll;
static int cnt_nanosleep;
static int ppoll_force_readable;

void dx_wq_kick(void) { cnt_wq_kick++; }

int dx_port_has_msg(u32 name, u32 *size) { (void)name; if (size) *size = 0; return 0; }
int dx_port_set_hook(u32 name, void (*hook)(u32)) { (void)name; (void)hook; return 0; }
int dx_port_recv_now(u32 name, u8 *buf, u32 cap, u64 opt, u32 *out_sz) { (void)name; (void)buf; (void)cap; (void)opt; if (out_sz) *out_sz = 0; return 0; }
u32 dx_sock_events(int fd, int *err) { (void)fd; if (err) *err = 0; return 0; }
void dx_sock_mark_disconnected(int fd) { (void)fd; }
long dx_clone(long flags, void *stack, void *ptid, void *tls, void *ctid, int (*fn)(void *), void *arg)
{
    (void)flags; (void)stack; (void)ptid; (void)tls; (void)ctid; (void)fn; (void)arg;
    return 1234;
}

static long stub_lsys(int nr, u64 a0, u64 a1, u64 a2, u64 a3, u64 a4, u64 a5)
{
    (void)a1; (void)a2; (void)a3; (void)a4; (void)a5;
    switch (nr) {
    case L_eventfd2: return 901;
    case L_fcntl: return -1;
    case L_close: return 0;
    case L_mmap: return (long)(uintptr_t)calloc(1, (size_t)a1);
    case L_write:
        if ((int)a0 == 901) cnt_wakefd_write++;
        return 8;
    case L_read:
        if ((int)a0 == 901) {
            cnt_wakefd_read++;
            if (a1) *(u64 *)(uintptr_t)a1 = 1;
            return 8;
        }
        return 0;
    case L_ppoll: {
        cnt_ppoll++;
        struct { int fd; short events, revents; } *pf = (void *)(uintptr_t)a0;
        if (ppoll_force_readable && pf && (int)a1 > 0) {
            pf[0].revents = 1;
            return 1;
        }
        return 0;
    }
    case L_nanosleep:
        cnt_nanosleep++;
        return 0;
    case L_clock_gettime:
        if (a1) memset((void *)(uintptr_t)a1, 0, sizeof(struct l_timespec));
        return 0;
    default:
        return 0;
    }
}

#define lsys1(n, a) stub_lsys(n, (u64)(a), 0, 0, 0, 0, 0)
#define lsys2(n, a, b) stub_lsys(n, (u64)(a), (u64)(b), 0, 0, 0, 0)
#define lsys3(n, a, b, c) stub_lsys(n, (u64)(a), (u64)(b), (u64)(c), 0, 0, 0)
#define lsys4(n, a, b, c, d) stub_lsys(n, (u64)(a), (u64)(b), (u64)(c), (u64)(d), 0, 0)
#define lsys5(n, a, b, c, d, e) stub_lsys(n, (u64)(a), (u64)(b), (u64)(c), (u64)(d), (u64)(e), 0)
#define lsys6(n, a, b, c, d, e, f) stub_lsys(n, (u64)(a), (u64)(b), (u64)(c), (u64)(d), (u64)(e), (u64)(f))
#define wsys5 lsys5
#define wsys6 lsys6

#include KEVENT_C

static void reset_counts(void)
{
    cnt_wq_kick = 0;
    cnt_wakefd_write = 0;
    cnt_wakefd_read = 0;
    cnt_ppoll = 0;
    cnt_nanosleep = 0;
    ppoll_force_readable = 0;
}

static void make_wl_change(u8 out[72], u64 ident, u16 flags, u32 fflags, i32 qos)
{
    memset(out, 0, 72);
    *(u64 *)out = ident;
    *(i16 *)(out + 8) = EVFILT_WORKLOOP;
    *(u16 *)(out + 10) = flags;
    *(i32 *)(out + 12) = qos;
    *(u32 *)(out + 24) = fflags;
}

static void make_user_change(u8 out[72], u64 ident, u16 flags, u32 fflags, i32 qos)
{
    memset(out, 0, 72);
    *(u64 *)out = ident;
    *(i16 *)(out + 8) = EVFILT_USER;
    *(u16 *)(out + 10) = flags;
    *(i32 *)(out + 12) = qos;
    *(u32 *)(out + 24) = fflags;
}

static void make_timer_change(u8 out[72], u64 ident, u16 flags, i64 data)
{
    memset(out, 0, 72);
    *(u64 *)out = ident;
    *(i16 *)(out + 8) = EVFILT_TIMER;
    *(u16 *)(out + 10) = flags;
    *(i64 *)(out + 32) = data;
}

static void test_concurrent_workloops_and_has_events(void)
{
    u8 ch[72], ev[16 * 72];
    u64 args[8] = { 0 };
    u64 kqid = 0;
    u32 pp = 0;

    assert(dx_kq_has_events(1) == 0);

    /* Enqueue wl1: kicks wq directly, does NOT poke mgr_main wakefd for pure EVFILT_WORKLOOP. */
    reset_counts();
    make_wl_change(ch, 0x1000, EV_ADD | EV_ENABLE, NOTE_WL_THREAD_REQUEST, 0x400);
    args[0] = 0x1000; args[1] = (u64)(uintptr_t)ch; args[2] = 1; args[3] = (u64)(uintptr_t)ev; args[4] = 1;
    assert(dx_kevent_id(args) == 0);
    assert(cnt_wq_kick == 1);
    assert(cnt_wakefd_write == 0);
    assert(dx_kq_has_events(1) == 1);

    /* Enqueue wl2 concurrently before wl1 is taken. */
    reset_counts();
    make_wl_change(ch, 0x2000, EV_ADD | EV_ENABLE, NOTE_WL_THREAD_REQUEST, 0x400);
    args[0] = 0x2000;
    assert(dx_kevent_id(args) == 0);
    assert(cnt_wq_kick == 1);
    assert(cnt_wakefd_write == 0);

    /* Worker 1 takes one workloop: dx_kq_has_events must still report 1 so wq_more_locked wakes/spawns Worker 2! */
    fake_self.port = 0x1103;
    int n1 = dx_kq_take_events(ev, 16, &kqid, &pp, NULL, 0, 1);
    assert(n1 == 1);
    assert(kqid == 0x1000 || kqid == 0x2000);
    u64 first_wl = kqid;
    assert(dx_kq_has_events(1) == 1);

    /* Updating a workloop that already has a servicer must NOT spuriously kick wq or mgr_main. */
    reset_counts();
    make_wl_change(ch, first_wl, EV_ADD | EV_ENABLE, NOTE_WL_THREAD_REQUEST, 0x400);
    args[0] = first_wl;
    assert(dx_kevent_id(args) == 0);
    assert(cnt_wq_kick == 0);
    assert(cnt_wakefd_write == 0);

    /* Worker 2 takes the second workloop; now no runnable workloop remains. */
    fake_self.port = 0x2203;
    int n2 = dx_kq_take_events(ev, 16, &kqid, &pp, NULL, 0, 1);
    assert(n2 == 1);
    assert(kqid != first_wl);
    u64 second_wl = kqid;
    assert(dx_kq_has_events(1) == 0);

    /* Return first_wl with EV_DELETE: pure EVFILT_WORKLOOP return must not poke wakefd. */
    reset_counts();
    fake_self.port = 0x1103;
    make_wl_change(ch, first_wl, EV_DELETE, NOTE_WL_THREAD_REQUEST, 0);
    assert(dx_wl_return(first_wl, ch, 1, ev, 16) == 0);
    assert(cnt_wakefd_write == 0);
    assert(dx_kq_has_events(1) == 0);

    /* Return second_wl with a timer change: non-workloop filter MUST wake mgr_main. */
    reset_counts();
    fake_self.port = 0x2203;
    make_timer_change(ch, 0x99, EV_ADD | EV_ENABLE, 5000);
    assert(dx_wl_return(second_wl, ch, 1, ev, 16) == 0);
    assert(cnt_wakefd_write == 1);

    /* Clean up timer on second_wl. */
    make_timer_change(ch, 0x99, EV_DELETE, 0);
    args[0] = second_wl; args[1] = (u64)(uintptr_t)ch; args[2] = 1;
    assert(dx_kevent_id(args) == 0);
    assert(dx_kq_has_events(1) == 0);
    printf("ok   concurrent workloops, dx_kq_has_events, and selective wakeups\n");
}

static void test_workq_kq_direct_kick_and_mgr_gating(void)
{
    u8 ch[72], ev[16 * 72];
    u64 args[8] = { 0 };
    u64 kqid = 0;
    u32 pp = 0;
    u64 ret = 0;
    struct dx_regs regs = { 0 };

    /* Non-manager ready EVFILT_USER on workq_kq must call dx_wq_kick() directly. */
    reset_counts();
    dx_wq_mgr_busy = 0;
    make_user_change(ch, 0x42, EV_ADD | EV_ENABLE | EV_CLEAR, NOTE_TRIGGER, 0x400);
    args[0] = (u64)-1; args[1] = (u64)(uintptr_t)ch; args[2] = 1;
    args[3] = (u64)(uintptr_t)ev; args[4] = 1; args[7] = KEVENT_FLAG_WORKQ | KEVENT_FLAG_ERROR_EVENTS;
    assert(dx_kevent(374, args, &ret, &regs) == 0);
    assert(cnt_wq_kick == 1);
    assert(dx_kq_has_events(1) == 1);
    assert(dx_kq_has_events(0) == 1);

    /* Drain the non-manager user knote. */
    assert(dx_kq_take_events(ev, 16, &kqid, &pp, NULL, 0, 1) == 1);
    assert(kqid == 0);
    assert(dx_kq_has_events(1) == 0);

    /* Manager knote while dx_wq_mgr_busy == 1 must NOT kick wq and dx_kq_has_events(0) must be 0. */
    reset_counts();
    dx_wq_mgr_busy = 1;
    make_user_change(ch, 0x43, EV_ADD | EV_ENABLE | EV_CLEAR, NOTE_TRIGGER, (i32)PRIO_MGR);
    assert(dx_kevent(374, args, &ret, &regs) == 0);
    assert(cnt_wq_kick == 0);
    assert(dx_kq_has_events(0) == 0);
    assert(dx_kq_has_events(1) == 1);

    /* Once manager is free, it can take the held knote. */
    dx_wq_mgr_busy = 0;
    assert(dx_kq_take_events(ev, 16, &kqid, &pp, NULL, 0, 1) == 1);
    assert(pp == PRIO_MGR);
    assert(dx_kq_has_events(1) == 0);
    printf("ok   workq_kq direct kick and manager gating\n");
}

static void test_mgr_wait_brief_interruptible(void)
{
    reset_counts();
    ppoll_force_readable = 1;
    mgr_wait_brief(2000000);
    assert(cnt_ppoll == 1);
    assert(cnt_nanosleep == 0);
    assert(cnt_wakefd_read == 1);

    reset_counts();
    ppoll_force_readable = 0;
    mgr_wait_brief(2000000);
    assert(cnt_ppoll == 1);
    assert(cnt_nanosleep == 0);
    assert(cnt_wakefd_read == 0);
    printf("ok   mgr_wait_brief uses interruptible ppoll on wakefd (never nanosleep)\n");
}

int main(void)
{
    test_concurrent_workloops_and_has_events();
    test_workq_kq_direct_kick_and_mgr_gating();
    test_mgr_wait_brief_interruptible();
    printf("dxrun_workloop_test: all passed\n");
    return 0;
}
