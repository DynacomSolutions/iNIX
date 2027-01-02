/* kqueue/kevent: knotes for READ, WRITE, TIMER, USER, MACHPORT and PROC, waited on with ppoll; and the workq kqueue,
 * whose fired events are handed to pthread workqueue threads (WQ_FLAG_THREAD_KEVENT) as libdispatch expects. */
#include "dx.h"

#define EVFILT_READ (-1)
#define EVFILT_WRITE (-2)
#define EVFILT_PROC (-5)
#define EVFILT_SIGNAL (-6)
#define EVFILT_TIMER (-7)
#define EVFILT_MACHPORT (-8)
#define EVFILT_USER (-10)
#define EVFILT_SOCK (-13) /* 12.INIX-698: socket events, from the host socket's state (net.c) */
#define EV_ADD 0x1
#define EV_DELETE 0x2
#define EV_ENABLE 0x4
#define EV_DISABLE 0x8
#define EV_ONESHOT 0x10
#define EV_CLEAR 0x20
#define EV_RECEIPT 0x40
#define EV_DISPATCH 0x80
#define EV_UDATA_SPECIFIC 0x100
#define EV_ERROR 0x4000
#define EV_EOF 0x8000
#define NOTE_TRIGGER 0x01000000u
#define KEVENT_FLAG_IMMEDIATE 0x1
#define KEVENT_FLAG_ERROR_EVENTS 0x2
#define KEVENT_FLAG_WORKQ 0x20

struct kn {
    struct kn *next;
    u64 ident; i16 filter; u16 flags; u32 fflags; i64 data; u64 udata; u64 ext[4]; i32 qos;
    int disabled, delivered;
    u64 deadline, interval; int periodic;
    int triggered; u32 ufflags;
    int pidfd; int exited; int status;
    int et, edge; /* 10.INIX-757: an EV_CLEAR READ/WRITE knote of a kqueue() descriptor (edge-triggered through the kqueue's epoll); a pending edge */
    u32 hook32, sockpend; /* EVFILT_SOCK: the level-triggered events already delivered (XNU's kn_hook32), and those being delivered */
};
struct kq {
    int fd; struct kn *kns;
    /* 10.INIX-757: a kqueue() descriptor: how many descriptors name it (dup, F_DUPFD), its own wake eventfd, its epoll (EV_CLEAR READ/WRITE),
     * and the list of all of them (a closed descriptor's knotes are removed, as XNU's knote_fdclose) */
    int refs, wfd, ep; struct kq *unext;
    /* a workloop (kevent_id): its own knotes, at most one thread request, an owner and a servicer */
    u64 wlid; struct kq *wlnext, *wl_hnext;
    struct kn *tr; int tr_active;
    u32 owner, servicer;      /* thread port names */
    int created;              /* 10.INIX-790: made by kqueue_workloop_ctl(KQ_WORKLOOP_CREATE); kept until KQ_WORKLOOP_DESTROY */
};

#define EVFILT_WORKLOOP (-17)
#define NOTE_WL_THREAD_REQUEST 0x1u
#define NOTE_WL_SYNC_WAIT 0x4u
#define NOTE_WL_SYNC_WAKE 0x8u
#define NOTE_WL_SYNC_IPC 0x80000000u
#define NOTE_WL_END_OWNERSHIP 0x20u
#define NOTE_WL_DISCOVER_OWNER 0x80u
#define NOTE_WL_IGNORE_ESTALE 0x100u

DX_LOCK(kql);
void dx_kq_atfork(int take) { if (take) dx_lock(&kql); else dx_unlock(&kql); } /* 10.INIX-827 */
static struct kq *wls;
static struct kq *wl_tab[256];
static volatile int wl_seq;
static struct kq *kqs[4096];
static struct kq *ukqs;
static struct kq workq_kq = { -1, NULL };
static int wakefd = -1;
static int mgr_started;

static void kq_wake(void) { u64 one = 1; if (wakefd >= 0) lsys3(L_write, wakefd, &one, 8); }
static void port_hook(u32 name) { (void)name; kq_wake(); }

static void ensure_wakefd(void)
{
    if (wakefd < 0) {
        int fd = (int)lsys2(L_eventfd2, 0, 0x800 | 0x80000 /* NONBLOCK|CLOEXEC */);
        /* keep it out of the low fd range Darwin code may assume free */
        int hi = (int)lsys3(L_fcntl, fd, 1030 /* F_DUPFD_CLOEXEC */, 900);
        if (hi >= 0) { lsys1(L_close, fd); fd = hi; }
        wakefd = fd;
    }
}

/* a private descriptor, kept out of the low fd range Darwin code may assume free */
static int high_fd(int fd)
{
    if (fd < 0) return fd;
    int hi = (int)lsys3(L_fcntl, fd, 1030 /* F_DUPFD_CLOEXEC */, 900);
    if (hi >= 0) { lsys1(L_close, fd); fd = hi; }
    return fd;
}

static int is_user(struct kq *q) { return q && q != &workq_kq && q->refs > 0; }

/* the epoll of a kqueue() descriptor's EV_CLEAR READ/WRITE knotes: one edge-triggered registration per watched descriptor */
static void et_ctl(struct kq *q, int fd, int add)
{
    struct { u32 events; u32 pad; u64 data; } /* aarch64 struct epoll_event: not packed */ ev = { 0x1 | 0x4 | 0x2000 | 0x80000000u /* IN OUT RDHUP ET */, 0, (u64)(u32)fd };
    if (add) {
        if (q->ep < 0) q->ep = high_fd((int)lsys1(L_epoll_create1, 0x80000));
        if (q->ep < 0) return;
        /* MOD of a registered descriptor re-arms it: the current readiness is reported again, as XNU checks a knote on EV_ADD */
        if (lsys4(L_epoll_ctl, q->ep, 1 /* ADD */, fd, &ev) < 0) lsys4(L_epoll_ctl, q->ep, 3 /* MOD */, fd, &ev);
    } else if (q->ep >= 0) {
        for (struct kn *k = q->kns; k; k = k->next) if (k->et && (int)k->ident == fd) return;
        lsys4(L_epoll_ctl, q->ep, 2 /* DEL */, fd, &ev);
    }
}

/* take the edges the epoll has seen into the knotes */
static void et_drain(struct kq *q)
{
    if (!is_user(q) || q->ep < 0) return;
    struct { u32 events; u32 pad; u64 data; } /* aarch64 struct epoll_event: not packed */ evs[64];
    for (;;) {
        long n = lsys6(L_epoll_pwait, q->ep, evs, 64, 0, 0, 8);
        if (n <= 0) return;
        for (long i = 0; i < n; i++) {
            u32 e = evs[i].events; int fd = (int)evs[i].data;
            for (struct kn *k = q->kns; k; k = k->next) {
                if (!k->et || (int)k->ident != fd) continue;
                if (k->filter == EVFILT_READ && (e & (0x1 | 0x2 | 0x2000 | 0x8 | 0x10))) k->edge = 1;
                if (k->filter == EVFILT_WRITE && (e & (0x4 | 0x8 | 0x10))) k->edge = 1;
            }
        }
        if (n < 64) return;
    }
}

static void free_kn(struct kn *k) { if (k->pidfd > 0) lsys1(L_close, k->pidfd); dx_free(k); }

long dx_kqueue(u64 *ret)
{
    (void)ret;
    ensure_wakefd();
    int fd = (int)lsys2(L_eventfd2, 0, 0x80000);
    if (fd < 0) return -dx_errno(fd);
    if (fd >= 4096) { lsys1(L_close, fd); return -24; }
    struct kq *q = dx_calloc(sizeof *q); q->fd = fd; q->refs = 1; q->ep = -1;
    q->wfd = high_fd((int)lsys2(L_eventfd2, 0, 0x800 | 0x80000 /* NONBLOCK|CLOEXEC */));
    dx_lock(&kql); kqs[fd] = q; q->unext = ukqs; ukqs = q; dx_unlock(&kql);
    return fd;
}

/* 10.INIX-757: a descriptor duplicated from a kqueue() descriptor names the same kqueue (mio's Waker and Registry::try_clone use
 * fcntl(kq, F_DUPFD_CLOEXEC); the copy was EBADF to kevent and tokio's driver could not be woken) */
void dx_kq_dup(int oldfd, int newfd)
{
    if (oldfd < 0 || oldfd >= 4096 || newfd < 0 || newfd >= 4096 || oldfd == newfd) return;
    dx_lock(&kql);
    struct kq *q = kqs[oldfd];
    if (q && !kqs[newfd]) { kqs[newfd] = q; q->refs++; }
    dx_unlock(&kql);
}

void dx_kq_close(int fd)
{
    if (fd < 0 || fd >= 4096) return;
    dx_lock(&kql);
    /* XNU's knote_fdclose: the READ, WRITE and SOCK knotes of a closed descriptor go away, in every kqueue() */
    for (struct kq *u = ukqs; u; u = u->unext) {
        int et = 0;
        for (struct kn **p = &u->kns; *p; ) {
            struct kn *k = *p;
            if ((int)k->ident == fd && (k->filter == EVFILT_READ || k->filter == EVFILT_WRITE || k->filter == EVFILT_SOCK)) { et |= k->et; *p = k->next; free_kn(k); }
            else p = &k->next;
        }
        if (et) et_ctl(u, fd, 0);
    }
    struct kq *q = kqs[fd]; kqs[fd] = NULL;
    if (q && --q->refs <= 0) {
        while (q->kns) { struct kn *k = q->kns; q->kns = k->next; free_kn(k); }
        for (struct kq **p = &ukqs; *p; p = &(*p)->unext) if (*p == q) { *p = q->unext; break; }
        if (q->wfd >= 0) lsys1(L_close, q->wfd);
        if (q->ep >= 0) lsys1(L_close, q->ep);
        dx_free(q);
    }
    dx_unlock(&kql);
}

static void kq_wake_one(struct kq *q) { u64 one = 1; if (is_user(q) && q->wfd >= 0) lsys3(L_write, q->wfd, &one, 8); }

/* NOTE_SECONDS, NOTE_USECONDS, NOTE_NSECONDS, or milliseconds by default. */
static u32 units_per_sec(u32 ff)
{
    return ff & 1 ? 1 : ff & 2 ? 1000000 : ff & 4 ? DX_NSEC_PER_SEC : 1000;
}

static u64 to_abs(u64 v, u32 ff)
{
    if (ff & 0x100) return v; /* NOTE_MACHTIME */
    u32 units = units_per_sec(ff);
    return units == DX_NSEC_PER_SEC ? dx_ns_to_ticks(v) : dx_time_scale(v, units, DX_MACH_HZ);
}

static void timer_arm(struct kn *k)
{
    u64 now = dx_mach_absolute_time();
    if (k->fflags & 0x8) { /* NOTE_ABSOLUTE */
        if (k->fflags & 0x100) k->deadline = (u64)k->data;
        else {
            /* absolute wall time in units: convert relative to now */
            struct l_timespec rt; lsys2(L_clock_gettime, 0, &rt);
            u64 nowns = (u64)rt.tv_sec * 1000000000ul + (u64)rt.tv_nsec;
            u64 v = (u64)k->data, ff = k->fflags;
            u64 ns = dx_time_scale(v, units_per_sec(ff), DX_NSEC_PER_SEC);
            k->deadline = ns > nowns ? dx_time_add(now, dx_ns_to_ticks(ns - nowns)) : now;
        }
        k->periodic = 0;
    } else {
        k->interval = to_abs((u64)k->data, k->fflags);
        k->deadline = dx_time_add(now, k->interval);
        k->periodic = !(k->flags & EV_ONESHOT) && k->interval;
    }
}

static struct kn *find(struct kq *q, u64 ident, i16 filter, u64 udata, int uspec)
{
    for (struct kn *k = q->kns; k; k = k->next)
        if (k->ident == ident && k->filter == filter && (!uspec || k->udata == udata)) return k;
    return NULL;
}

/* apply one change (kevent_qos_s layout); returns 0 or a Darwin errno */
static int apply1(struct kq *q, u64 ident, i16 filter, u16 flags, u32 fflags, i64 data, u64 udata, u64 *ext, i32 qos)
{
    struct kn *k = find(q, ident, filter, udata, flags & EV_UDATA_SPECIFIC);
    if (flags & EV_DELETE) {
        if (!k) return 2;
        for (struct kn **p = &q->kns; *p; p = &(*p)->next) if (*p == k) { *p = k->next; break; }
        int et = k->et, fd = (int)k->ident;
        free_kn(k);
        if (et) et_ctl(q, fd, 0);
        return 0;
    }
    DX_TRACE(1, "    kevent change ident 0x%lx filter %d flags 0x%x fflags 0x%x qos 0x%x udata 0x%lx\n", ident, filter, flags, fflags, (u32)qos, udata);
    int fresh = 0;
    if (!k) {
        if (!(flags & EV_ADD)) return 2;
        k = dx_calloc(sizeof *k); fresh = 1;
        k->ident = ident; k->filter = filter;
        if (filter == EVFILT_PROC) {
            k->pidfd = (int)lsys2(434 /* pidfd_open */, ident, 0);
            DX_TRACE(1, "    EVFILT_PROC pid %ld pidfd %d\n", (long)ident, k->pidfd);
            if (k->pidfd < 0) { dx_free(k); return 3; } /* ESRCH */
        }
        if (filter == EVFILT_MACHPORT) {
            extern int dx_port_set_hook(u32 name, void (*hook)(u32));
            dx_port_set_hook((u32)ident, port_hook);
        }
        k->next = q->kns; q->kns = k;
    }
    /* a later change keeps the knote's EV_CLEAR, EV_ONESHOT and EV_DISPATCH, as XNU's: mio wakes its EVFILT_USER knote with EV_ADD|EV_RECEIPT
     * and NOTE_TRIGGER, and a knote that lost EV_CLEAR stayed triggered (10.INIX-757) */
    if (fresh) k->flags = flags & ~(EV_ADD | EV_ENABLE | EV_DISABLE | EV_RECEIPT);
    else if (flags & EV_ADD) k->flags |= flags & (EV_ONESHOT | EV_CLEAR | EV_DISPATCH | EV_UDATA_SPECIFIC);
    k->udata = udata;
    if (flags & EV_ADD) k->qos = qos; /* 10.INIX-692: a later change (NOTE_TRIGGER, qos 0) keeps the knote's priority, as XNU's */
    if (filter == EVFILT_USER) {
        u32 op = fflags & 0xc0000000u, f = fflags & 0x00ffffffu;
        if (op == 0x40000000u) k->ufflags &= f; else if (op == 0x80000000u) k->ufflags |= f; else if (op == 0xc0000000u) k->ufflags = f;
        if (fflags & NOTE_TRIGGER) k->triggered = 1;
        if (flags & EV_ADD) k->fflags = fflags & 0x00ffffffu;
    } else {
        k->fflags = fflags; k->data = data;
        if (ext) { k->ext[0] = ext[0]; k->ext[1] = ext[1]; k->ext[2] = ext[2]; k->ext[3] = ext[3]; }
    }
    if (flags & EV_ADD) k->delivered = 0;
    if (flags & EV_DISABLE) k->disabled = 1;
    if (flags & (EV_ENABLE | EV_ADD)) { if (!(flags & EV_DISABLE)) k->disabled = 0; k->delivered = 0; }
    if (filter == EVFILT_TIMER && (flags & (EV_ADD | EV_ENABLE))) timer_arm(k);
    /* 10.INIX-757: EV_CLEAR READ/WRITE on a kqueue() descriptor fire on a change (new data, space freed, EOF), not on every kevent while
     * the level holds; tokio's driver spun on an always-writable socket. Added or enabled, the knote is checked once, as XNU's attach */
    if ((filter == EVFILT_READ || filter == EVFILT_WRITE) && is_user(q) && (k->flags & EV_CLEAR) && (flags & (EV_ADD | EV_ENABLE))) {
        k->et = 1; k->edge = 1; et_ctl(q, (int)ident, 1);
    }
    return 0;
}

static struct kq *getq(int fd, unsigned flags)
{
    if (flags & KEVENT_FLAG_WORKQ) return &workq_kq;
    if (fd < 0 || fd >= 4096) return NULL;
    return kqs[fd];
}

/* fill a kevent_qos_s (72 bytes) */
static void put_qos(u8 *o, struct kn *k, u16 flags, i64 data, u32 fflags)
{
    memset(o, 0, 72);
    *(u64 *)o = k->ident; *(i16 *)(o + 8) = k->filter; *(u16 *)(o + 10) = flags; *(i32 *)(o + 12) = k->qos;
    *(u64 *)(o + 16) = k->udata; *(u32 *)(o + 24) = fflags; *(i64 *)(o + 32) = data;
    memcpy(o + 40, k->ext, 32);
}

static int pollfd_ready(int fd, short ev, short *rev)
{
    struct { int fd; short events, revents; } p = { fd, ev, 0 };
    struct l_timespec z = { 0, 0 };
    long r = lsys5(L_ppoll, &p, 1, &z, 0, 8);
    *rev = p.revents;
    return r > 0;
}

/* is the knote ready? fills out data/fflags/flags additions */
static int ready(struct kn *k, i64 *data, u32 *fflags, u16 *xflags, u64 now)
{
    *xflags = 0; *fflags = 0; *data = 0;
    if (k->disabled || k->delivered) return 0;
    switch (k->filter) {
    case EVFILT_READ: case EVFILT_WRITE: {
        short rev;
        if (k->et && !k->edge) return 0;
        /* POLLRDHUP: a peer's shutdown is EV_EOF on the read side (XNU's filt_soread), with or without data left */
        if (!pollfd_ready((int)k->ident, k->filter == EVFILT_READ ? 0x1 | 0x2000 : 4, &rev) || (k->et && (rev & 0x20 /* POLLNVAL */))) { k->edge = 0; return 0; }
        if (rev & (0x10 | 0x8) || (k->filter == EVFILT_READ && (rev & 0x2000))) *xflags |= EV_EOF;
        if (k->filter == EVFILT_READ) { int n = 0; lsys3(L_ioctl, k->ident, 0x541b /* FIONREAD */, &n); *data = n; }
        else *data = 65536;
        return 1;
    }
    case EVFILT_SOCK: {
        if (!dx.net) return 0; /* without DXRUN_NET no socket connects: never fires, as before */
        /* XNU's filt_sockev_common: CONNECTED, DISCONNECTED, READCLOSED and WRITECLOSED are level-triggered and delivered once;
         * a socket error is delivered with EV_EOF and the errno in data, else data holds SOCKEV_CONNECTED/SOCKEV_DISCONNECTED */
        extern int dx_net_sock_state(int fd, int *err);
        int err = 0, st = dx_net_sock_state((int)k->ident, &err);
        DX_TRACE(2, "    sockev fd %d state 0x%x err %d hook 0x%x\n", (int)k->ident, st, err, k->hook32);
        u32 f = 0;
        if (st & 1) f |= 0x800;                  /* NOTE_CONNECTED */
        if (st & 2) f |= 0x1000;                 /* NOTE_DISCONNECTED */
        if (st & 4) f |= 0x2;                    /* NOTE_READCLOSED */
        if (st & 8) f |= 0x4;                    /* NOTE_WRITECLOSED */
        f |= 0x80;                               /* NOTE_RESUME: never suspended */
        if (err == 54) f |= 0x1;                 /* NOTE_CONNRESET */
        if (err == 60) f |= 0x8;                 /* NOTE_TIMEOUT */
        f &= k->fflags & 0xffff;
        u32 lvl = f & (0x2 | 0x4 | 0x40 | 0x80 | 0x800 | 0x1000) & k->hook32;
        if (!err && !(f & ~lvl)) return 0;
        k->sockpend = f & (0x2 | 0x4 | 0x40 | 0x80 | 0x800 | 0x1000); /* recorded in hook32 once delivered (after_delivery) */
        *fflags = f;
        if (err) { *data = err; *xflags |= EV_EOF; }
        else *data = (st & 1 ? 1 : 0) | (st & 2 ? 2 : 0);
        return 1;
    }
    case EVFILT_TIMER:
        if (now < k->deadline) return 0;
        if (k->periodic && k->interval) { u64 n = (now - k->deadline) / k->interval + 1; *data = (i64)n; }
        else *data = 1;
        return 1;
    case EVFILT_USER:
        if (!k->triggered) return 0;
        *fflags = k->ufflags; return 1;
    case EVFILT_MACHPORT: {
        extern int dx_port_has_msg(u32 name, u32 *size);
        u32 sz = 0;
        if (!dx_port_has_msg((u32)k->ident, &sz)) return 0;
        *data = sz; return 1;
    }
    case EVFILT_PROC: {
        short rev;
        if (k->exited || pollfd_ready(k->pidfd, 1, &rev)) {
            int dst;
            extern int dx_dbg_wait(int pid, int opts, int *st, long *ret);
            long dr = 0;
            if (!k->exited && dx.taskports && dx_dbg_wait((int)k->ident, 0, &dst, &dr) && dr > 0) { k->status = dst; k->exited = 1; } /* 10.INIX-705: not our child */
            if (!k->exited) {
                /* peek at the status without reaping: waitid(P_PIDFD, fd, info, WEXITED|WNOWAIT) */
                u32 info[32]; memset(info, 0, sizeof info);
                lsys5(L_waitid, 3, k->pidfd, info, 4 | 0x01000000, 0);
                int code = (int)info[2], st = (int)info[6];
                k->status = code == 1 ? (st & 0xff) << 8 : (st & 0x7f);
                k->exited = 1;
            }
            if (!(k->fflags & 0x80000000u)) return 0;
            *fflags = 0x80000000u; *xflags |= EV_EOF;
            if (k->fflags & 0x04000000u) { *fflags |= 0x04000000u; *data = k->status; }
            return 1;
        }
        return 0;
    }
    default: return 0;
    }
}

static void after_delivery(struct kq *q, struct kn *k, u64 now)
{
    if (k->filter == EVFILT_TIMER) {
        if (k->periodic && k->interval) k->deadline = dx_next_deadline(k->deadline, now, k->interval);
        else k->deadline = ~0ul;
    }
    if (k->filter == EVFILT_USER && (k->flags & EV_CLEAR)) k->triggered = 0;
    if (k->filter == EVFILT_SOCK) k->hook32 |= k->sockpend;
    if (k->et) k->edge = 0;
    if (k->flags & EV_ONESHOT) {
        for (struct kn **p = &q->kns; *p; p = &(*p)->next) if (*p == k) { *p = k->next; break; }
        int et = k->et, fd = (int)k->ident;
        free_kn(k);
        if (et) et_ctl(q, fd, 0);
        return;
    }
    if (k->flags & EV_DISPATCH) k->disabled = 1;
}

/* where an EVFILT_MACHPORT knote with MACH_RCV_MSG has its message received: the workq thread's kevent data area, or a kevent_qos data_out */
struct rcvbuf { u8 *p; u64 left; };
extern int dx_port_recv_now(u32 name, u8 *buf, u32 cap, u64 opt, u32 *size);

/* collect up to max events; out is kevent_qos_s[] or kevent64_s[] (fmt 1) or kevent[] (fmt 0) */
/* sel: -1 every knote; 1 only the event manager's (qos with _PTHREAD_PRIORITY_EVENT_MANAGER_FLAG); 0 only the others */
#define PRIO_MGR 0x02000000u
static int collect_sel(struct kq *q, u8 *out, int max, int fmt, struct rcvbuf *rb, int sel);
static int collect(struct kq *q, u8 *out, int max, int fmt, struct rcvbuf *rb) { return collect_sel(q, out, max, fmt, rb, -1); }
static int collect_sel(struct kq *q, u8 *out, int max, int fmt, struct rcvbuf *rb, int sel)
{
    int n = 0;
    u64 now = dx_mach_absolute_time();
    for (struct kn *k = q->kns, *nx; k && n < max; k = nx) {
        nx = k->next;
        i64 data; u32 ff; u16 xf;
        if (sel >= 0 && !!((u32)k->qos & PRIO_MGR) != sel) continue;
        if (!ready(k, &data, &ff, &xf, now)) continue;
        u16 fl = (u16)((k->flags & (EV_ONESHOT | EV_CLEAR | EV_DISPATCH | EV_UDATA_SPECIFIC)) | xf);
        /* XNU's filt_machportprocess: with MACH_RCV_MSG the kernel receives the message itself, into the knote's ext[0] buffer or the
         * caller's data area, and reports it in ext[0] (address), ext[1] (size) and fflags (the mach_msg return); libdispatch's mach
         * channels (XPC) drain only that, and an event without a message was dropped (an in-process XPC peer then never answered) */
        u64 maddr = 0, msize = 0; int rcv = 0;
        if (k->filter == EVFILT_MACHPORT && (k->fflags & 2) && fmt == 2) {
            u8 *buf = NULL; u32 cap = 0;
            if (k->ext[0]) { buf = (u8 *)k->ext[0]; cap = (u32)k->ext[1]; }
            else if (rb && rb->p) { buf = rb->p; cap = rb->left > 0x7fffffff ? 0x7fffffff : (u32)rb->left; }
            u32 sz = 0;
            int kr = buf ? dx_port_recv_now((u32)k->ident, buf, cap, k->fflags, &sz) : 0x10004004 /* MACH_RCV_TOO_LARGE */;
            if (!buf) sz = (u32)data + 68;
            if (kr == 0x10004003) continue; /* MACH_RCV_TIMED_OUT: another receiver took it */
            ff = (u32)kr; maddr = kr ? 0 : (u64)buf; msize = sz; rcv = 1;
            if (!kr && !k->ext[0] && rb) { u64 used = (sz + 7) & ~7ul; rb->p += used; rb->left = rb->left > used ? rb->left - used : 0; }
        }
        DX_TRACE(1, "    kevent deliver ident 0x%lx filter %d flags 0x%x fflags 0x%x data 0x%lx wl 0x%lx\n", k->ident, k->filter, fl, ff, data, q->wlid);
        if (fmt == 2) { put_qos(out + n * 72, k, fl, data, ff); if (rcv) { *(u64 *)(out + n * 72 + 40) = maddr; *(u64 *)(out + n * 72 + 48) = msize; } }
        else if (fmt == 1) {
            u8 *o = out + n * 48; memset(o, 0, 48);
            *(u64 *)o = k->ident; *(i16 *)(o + 8) = k->filter; *(u16 *)(o + 10) = fl; *(u32 *)(o + 12) = ff;
            *(i64 *)(o + 16) = data; *(u64 *)(o + 24) = k->udata; *(u64 *)(o + 32) = k->ext[0]; *(u64 *)(o + 40) = k->ext[1];
        } else {
            u8 *o = out + n * 32; memset(o, 0, 32);
            *(u64 *)o = k->ident; *(i16 *)(o + 8) = k->filter; *(u16 *)(o + 10) = fl; *(u32 *)(o + 12) = ff;
            *(i64 *)(o + 16) = data; *(u64 *)(o + 24) = k->udata;
        }
        n++;
        after_delivery(q, k, now);
    }
    return n;
}

static u64 next_deadline(struct kq *q)
{
    u64 d = ~0ul;
    for (struct kn *k = q->kns; k; k = k->next) if (k->filter == EVFILT_TIMER && !k->disabled && !k->delivered && k->deadline < d) d = k->deadline;
    return d;
}

/* wait until something may be ready or the deadline passes */
static void wait_some(struct kq *q, u64 until)
{
    struct { int fd; short events, revents; } pf[64];
    int np = 0;
    pf[np].fd = wakefd; pf[np].events = 1; pf[np].revents = 0; np++;
    int own = 0, epi = -1;
    if (is_user(q) && q->wfd >= 0) { own = np; pf[np].fd = q->wfd; pf[np].events = 1; pf[np].revents = 0; np++; }
    if (is_user(q) && q->ep >= 0) { epi = np; pf[np].fd = q->ep; pf[np].events = 1; pf[np].revents = 0; np++; }
    (void)epi;
    struct kq *wl = q == &workq_kq ? wls : NULL;
    for (struct kq *c = q; c; c = (c == q ? wl : c->wlnext)) {
        for (struct kn *k = c->kns; k && np < 64; k = k->next) {
            if (k->disabled || k->delivered || k->et) continue;
            if (k->filter == EVFILT_READ || k->filter == EVFILT_WRITE) { pf[np].fd = (int)k->ident; pf[np].events = k->filter == EVFILT_READ ? 0x1 | 0x2000 : 4; pf[np].revents = 0; np++; }
            else if (k->filter == EVFILT_PROC && !k->exited) { pf[np].fd = k->pidfd; pf[np].events = 1; pf[np].revents = 0; np++; }
            else if (k->filter == EVFILT_SOCK && dx.net && !(k->hook32 & 0x1000)) { /* until DISCONNECTED: connect completion, peer close, errors */
                pf[np].fd = (int)k->ident; pf[np].events = (short)((k->hook32 & 0x800 ? 0 : 0x4) | (k->hook32 & 0x2 ? 0 : 0x2000)); pf[np].revents = 0; np++; }
        }
        u64 td = next_deadline(c);
        if (td < until) until = td;
    }
    struct l_timespec ts, *tsp = NULL;
    u64 now = dx_mach_absolute_time();
    ts = dx_ticks_delay(until > now ? until - now : 0, DX_MACH_HZ);
    /* Re-evaluate Mach port and user knotes periodically. */
    if (ts.tv_sec || ts.tv_nsec > 200000000) ts = (struct l_timespec){ 0, 200000000 };
    tsp = &ts;
    dx_unlock(&kql);
    long r = wsys5(L_ppoll, pf, np, tsp, 0, 8);
    if (r > 0 && pf[0].revents) { u64 v; lsys3(L_read, wakefd, &v, 8); }
    if (r > 0 && own && pf[own].revents) { u64 v; lsys3(L_read, pf[own].fd, &v, 8); }
    dx_lock(&kql);
}

static int mgr_main(void *arg);
static void start_mgr(void);
extern long dx_clone(long flags, void *stack, void *ptid, void *tls, void *ctid, int (*fn)(void *), void *arg);
extern void dx_wq_kick(void);

long dx_kevent_apply(u8 *changes, int n)
{
    dx_lock(&kql);
    for (int i = 0; i < n; i++) {
        u8 *c = changes + i * 72;
        apply1(&workq_kq, *(u64 *)c, *(i16 *)(c + 8), *(u16 *)(c + 10), *(u32 *)(c + 24), *(i64 *)(c + 32), *(u64 *)(c + 16), (u64 *)(c + 40), *(i32 *)(c + 12));
    }
    dx_unlock(&kql);
    kq_wake();
    return 0;
}

static int wl_runnable(struct kq *q, u64 now);

/* ---- workloops (kevent_id): the protocol of XNU's filt_wl*, without priority inheritance ---- */
static void kick_all(void)
{
    kq_wake();
}

static inline u32 wl_hash(u64 id)
{
    return (u32)(((id >> 4) ^ (id >> 16)) * 2654435761u) & 255;
}

static struct kq *wl_get(u64 id, int create)
{
    u32 h = wl_hash(id);
    for (struct kq *q = wl_tab[h]; q; q = q->wl_hnext) if (q->wlid == id) return q;
    if (!create) return NULL;
    struct kq *q = dx_calloc(sizeof *q);
    q->fd = -1; q->wlid = id;
    q->wl_hnext = wl_tab[h]; wl_tab[h] = q;
    q->wlnext = wls; wls = q;
    return q;
}

static void wl_maybe_free(struct kq *q)
{
    if (q->kns || q->tr || q->servicer || q->owner || q->created) return;
    u32 h = wl_hash(q->wlid);
    for (struct kq **p = &wl_tab[h]; *p; p = &(*p)->wl_hnext) if (*p == q) { *p = q->wl_hnext; break; }
    for (struct kq **p = &wls; *p; p = &(*p)->wlnext) if (*p == q) { *p = q->wlnext; dx_free(q); return; }
}

static void wl_wake_sync(void)
{
    __atomic_add_fetch(&wl_seq, 1, __ATOMIC_SEQ_CST);
    dx_futex_wake(&wl_seq, 0x7fffffff);
}

/* one EVFILT_WORKLOOP change; returns 0 or a Darwin errno. May block (NOTE_WL_SYNC_WAIT), with kql released. */
static int wl_apply(struct kq *q, u64 ident, u16 flags, u32 fflags, u64 udata, u64 *ext, i32 qos)
{
    u32 cmd = fflags & 0x8000000fu;
    u32 self = dx_self() ? dx_self()->port : 0, owner = q->owner;
    if (ext[1]) {
        u64 v = *(volatile u64 *)ext[1], want = ext[3], mask = ext[2];
        ext[3] = v;
        if ((v & mask) != (want & mask)) return (fflags & NOTE_WL_IGNORE_ESTALE) ? 0 : 70; /* ESTALE */
        if (fflags & NOTE_WL_DISCOVER_OWNER) owner = ((u32)v & ~3u) ? (u32)v | 3u : 0; /* the lock word drops the low bits of the port name */
    }
    if ((fflags & NOTE_WL_END_OWNERSHIP) && owner == self) owner = 0;
    if (owner == q->servicer) owner = 0;
    int was_blocked = q->owner && !owner;
    q->owner = owner;
    if (cmd == NOTE_WL_THREAD_REQUEST) {
        if (flags & EV_DELETE) {
            if (q->tr) { dx_free(q->tr); q->tr = NULL; }
            q->tr_active = 0;
        } else {
            if (!q->tr) { q->tr = dx_calloc(sizeof *q->tr); q->tr->ident = ident; q->tr->filter = EVFILT_WORKLOOP; }
            struct kn *k = q->tr;
            k->flags = EV_CLEAR; k->fflags = fflags; k->udata = udata; k->qos = qos;
            memcpy(k->ext, ext, 32);
            q->tr_active = 1;
        }
    } else if (cmd == NOTE_WL_SYNC_WAIT || cmd == NOTE_WL_SYNC_WAKE) {
        struct kn *k = find(q, ident, EVFILT_WORKLOOP, 0, 0);
        if (flags & EV_DELETE) {
            if (!k) return 2; /* ENOENT */
            for (struct kn **p = &q->kns; *p; p = &(*p)->next) if (*p == k) { *p = k->next; break; }
            dx_free(k);
            wl_wake_sync();
        } else {
            if (!k) {
                k = dx_calloc(sizeof *k); k->ident = ident; k->filter = EVFILT_WORKLOOP; k->disabled = 1; k->udata = udata;
                k->next = q->kns; q->kns = k;
            }
            k->fflags |= fflags;
            if (cmd == NOTE_WL_SYNC_WAKE) wl_wake_sync();
            else while (!(k->fflags & NOTE_WL_SYNC_WAKE)) {
                int seq = wl_seq;
                u64 id = q->wlid;
                dx_unlock(&kql);
                if (was_blocked) { kick_all(); dx_wq_kick(); was_blocked = 0; }
                dx_futex_wait(&wl_seq, seq, NULL);
                dx_lock(&kql);
                q = wl_get(id, 0);
                if (!q || !(k = find(q, ident, EVFILT_WORKLOOP, 0, 0))) return 0; /* deleted: released by the owner */
            }
        }
    } else if (cmd == NOTE_WL_SYNC_IPC) {
        /* 10.INIX-730: libdispatch registers a thread that waits in a synchronous Mach send-with-reply (xpc_connection_send_message_with_reply_sync;
         * runningboardd answering launchservicesd) as a NOTE_WL_SYNC_IPC knote on the port, EV_ADD|EV_DISABLE, and deletes it when the
         * reply came. xnu uses it to push the waiter's priority through the port's turnstile only: the reply itself arrives by mach_msg.
         * dxrun has no priorities to push, so the knote is bookkeeping (EV_DELETE of a missing one: ENOENT, as for the other commands). */
        struct kn *k = find(q, ident, EVFILT_WORKLOOP, 0, 0);
        if (flags & EV_DELETE) {
            if (!k) return 2;
            for (struct kn **p = &q->kns; *p; p = &(*p)->next) if (*p == k) { *p = k->next; break; }
            dx_free(k);
        } else if (!k) {
            k = dx_calloc(sizeof *k); k->ident = ident; k->filter = EVFILT_WORKLOOP; k->disabled = 1; k->udata = udata; k->fflags = fflags;
            k->next = q->kns; q->kns = k;
        }
    } else if (cmd) return 22;
    return 0;
}

/* kevent_id(id, changes, nchanges, events, nevents, data_out, data_available, flags) */
long dx_kevent_id(u64 *a)
{
    u64 id = a[0]; u8 *ch = (u8 *)a[1]; int nch = (int)a[2]; u8 *ev = (u8 *)a[3]; int nev = (int)a[4];
    ensure_wakefd();
    dx_lock(&kql);
    struct kq *q = wl_get(id, 1);
    int nout = 0, need_mgr = 0, need_wq = 0;
    for (int i = 0; i < nch; i++) {
        u8 c[72]; memcpy(c, ch + i * 72, 72);
        u64 ident = *(u64 *)c; i16 filt = *(i16 *)(c + 8); u16 fl = *(u16 *)(c + 10);
        i32 qos = *(i32 *)(c + 12); u64 ud = *(u64 *)(c + 16); u32 ff = *(u32 *)(c + 24); i64 data = *(i64 *)(c + 32);
        u64 *ext = (u64 *)(c + 40);
        DX_TRACE(1, "    wl 0x%lx change ident 0x%lx filter %d flags 0x%x fflags 0x%x ext 0x%lx 0x%lx 0x%lx owner %u servicer %u\n", id, ident, filt, fl, ff, ext[1], ext[2], ext[3], q->owner, q->servicer);
        if (filt != EVFILT_WORKLOOP) need_mgr = 1;
        int err = filt == EVFILT_WORKLOOP ? wl_apply(q, ident, fl, ff, ud, ext, qos) : apply1(q, ident, filt, fl, ff, data, ud, ext, qos);
        DX_TRACE(1, "    wl 0x%lx ident 0x%lx -> %d\n", id, ident, err);
        if (filt == EVFILT_WORKLOOP && !(q = wl_get(id, 1))) break;
        if ((err || (fl & EV_RECEIPT)) && nout < nev) {
            u8 *o = ev + nout * 72;
            memcpy(o, c, 72);
            *(u16 *)(o + 10) = fl | EV_ERROR;
            *(i64 *)(o + 32) = err;
            nout++;
        }
    }
    if (q) {
        if (nch) need_wq = wl_runnable(q, dx_mach_absolute_time());
        wl_maybe_free(q);
    }
    dx_unlock(&kql);
    if (need_mgr) kick_all();
    if (need_wq) dx_wq_kick();
    start_mgr();
    return nout;
}

/* 10.INIX-790: nr 530 kqueue_workloop_ctl(cmd, options, params, size), as XNU's kqueue_workloop_ctl_internal. libpthread's
 * _pthread_workloop_create (KQ_WORKLOOP_CREATE) and _pthread_workloop_destroy (KQ_WORKLOOP_DESTROY) call it for a dispatch workloop with
 * a scheduler priority, policy or CPU limit (backboardd's; those an app with async XCTest cases gets). When it failed, libdispatch fell
 * back to serving the workloop from a pthread root queue (workloop_fallback), and its first timer source event crashed in
 * __dispatch_source_invoke: that path reads the workloop's timer heap through DISPATCH_WLH_ANON (fault address 0x2c). Created here, the
 * workloop is served by workloop threads like any other (dxrun has no thread priorities: the scheduler attributes are checked, not
 * applied). params: kqwlp_version (the size), kqwlp_flags, kqwlp_id, kqwlp_sched_pri, kqwlp_sched_pol, kqwlp_cpu_percent,
 * kqwlp_cpu_refillms. */
#define KQ_WORKLOOP_CREATE 0x01
#define KQ_WORKLOOP_DESTROY 0x02
#define KQ_WORKLOOP_CREATE_SCHED_PRI 0x01
#define KQ_WORKLOOP_CREATE_SCHED_POL 0x02
#define KQ_WORKLOOP_CREATE_CPU_PERCENT 0x04
long dx_kqueue_workloop_ctl(u64 *a)
{
    u64 cmd = a[0], options = a[1], sz = a[3]; u8 *pp = (u8 *)a[2];
    if (options || !pp || sz < 16) return -22; /* EINVAL */
    i32 version = *(i32 *)pp; u32 fl = *(u32 *)(pp + 4); u64 id = *(u64 *)(pp + 8);
    i32 pri = sz >= 20 ? *(i32 *)(pp + 16) : 0, pol = sz >= 24 ? *(i32 *)(pp + 20) : 0;
    i32 pct = sz >= 28 ? *(i32 *)(pp + 24) : 0, refill = sz >= 32 ? *(i32 *)(pp + 28) : 0;
    if (version < 16 || (u64)version > sz || !id) return -22;
    int err = 0;
    ensure_wakefd();
    dx_lock(&kql);
    struct kq *q = wl_get(id, 0);
    if (cmd == KQ_WORKLOOP_CREATE) {
        if (!fl || (fl & ~(u32)(KQ_WORKLOOP_CREATE_SCHED_PRI | KQ_WORKLOOP_CREATE_SCHED_POL | KQ_WORKLOOP_CREATE_CPU_PERCENT))) err = 22;
        else if ((fl & KQ_WORKLOOP_CREATE_SCHED_PRI) && (pri < 1 || pri > 63)) err = 22;
        else if ((fl & KQ_WORKLOOP_CREATE_SCHED_POL) && pol != 1 && pol != 2 && pol != 4) err = 22; /* SCHED_OTHER, SCHED_FIFO, SCHED_RR */
        else if ((fl & KQ_WORKLOOP_CREATE_CPU_PERCENT) && (pct <= 0 || pct > 100 || refill <= 0 || refill > 0x00ffffff)) err = 22;
        else if (q) err = 17; /* EEXIST: XNU's KEVENT_FLAG_DYNAMIC_KQ_MUST_NOT_EXIST */
        else { q = wl_get(id, 1); q->created = 1; }
    } else if (cmd == KQ_WORKLOOP_DESTROY) {
        if (!q || !q->created) err = 2; /* ENOENT */
        else { q->created = 0; wl_maybe_free(q); }
    } else err = 22;
    DX_TRACE(1, "    kqueue_workloop_ctl cmd %lu id 0x%lx flags 0x%x pri %d -> %d\n", cmd, id, fl, pri, err);
    dx_unlock(&kql);
    return err ? -err : 0;
}

/* WQOPS_THREAD_WORKLOOP_RETURN: the servicer applies its deferred changes and leaves; error events (ESTALE) go back to it */
int dx_wl_return(u64 id, u8 *ch, int nch, u8 *ev, int nev)
{
    dx_lock(&kql);
    struct kq *q = wl_get(id, 0);
    int nout = 0, need_mgr = 0;
    if (q) {
        for (int i = 0; i < nch; i++) {
            u8 c[72]; memcpy(c, ch + i * 72, 72);
            u64 ident = *(u64 *)c; i16 filt = *(i16 *)(c + 8); u16 fl = *(u16 *)(c + 10);
            i32 qos = *(i32 *)(c + 12); u64 ud = *(u64 *)(c + 16); u32 ff = *(u32 *)(c + 24); i64 data = *(i64 *)(c + 32);
            u64 *ext = (u64 *)(c + 40);
            DX_TRACE(1, "    wl 0x%lx return change ident 0x%lx filter %d flags 0x%x fflags 0x%x owner %u\n", id, ident, filt, fl, ff, q->owner);
            if (filt != EVFILT_WORKLOOP) need_mgr = 1;
            int err = filt == EVFILT_WORKLOOP ? wl_apply(q, ident, fl, ff, ud, ext, qos) : apply1(q, ident, filt, fl, ff, data, ud, ext, qos);
            if (!(q = wl_get(id, 0))) break;
            if (err && nout < nev) {
                u8 *o = ev + nout * 72;
                memcpy(o, c, 72);
                *(u16 *)(o + 10) = fl | EV_ERROR;
                *(i64 *)(o + 32) = err;
                nout++;
            }
        }
        if (q && !nout) { q->servicer = 0; wl_maybe_free(q); }
    }
    dx_unlock(&kql);
    if (need_mgr) kick_all();
    return nout;
}

static int wl_runnable(struct kq *q, u64 now)
{
    if (q->servicer) return 0;
    if (q->tr && q->tr_active && !q->owner) return 1;
    for (struct kn *k = q->kns; k; k = k->next) { i64 d; u32 f; u16 x; if (ready(k, &d, &f, &x, now)) return 1; }
    return 0;
}

/* mo-cbelct: whether any workq knote or workloop still has ready events for another workqueue thread.
 * Called under wqlock (obeys wqlock -> kql lock order, matching dx_kq_take_events). */
int dx_kq_has_events(int mgr_ok)
{
    dx_lock(&kql);
    u64 now = dx_mach_absolute_time();
    int any = 0;
    for (struct kq *q = wls; q; q = q->wlnext) {
        if (wl_runnable(q, now)) { any = 1; break; }
    }
    for (struct kn *k = workq_kq.kns; k && !any; k = k->next) {
        i64 d; u32 f; u16 x;
        if (!ready(k, &d, &f, &x, now)) continue;
        if (!mgr_ok && ((u32)k->qos & PRIO_MGR)) continue;
        any = 1;
    }
    dx_unlock(&kql);
    return any;
}

/* hand fired events to a workqueue thread: first the workq kqueue, then any workloop without a servicer.
 * *kqid is 0 for the former; *pp the priority of the thread request. */
int dx_kq_take_events(u8 *out, int max, u64 *kqid, u32 *pp, u8 *data, u32 datacap, int mgr_ok)
{
    struct rcvbuf rb = { data, datacap };
    dx_lock(&kql);
    /* 10.INIX-692: as XNU's kqworkq, the knotes registered with the event manager's priority (libdispatch's manager wakeup, EVFILT_USER
     * ident 1, and its timers) go to an event manager thread (*pp = PRIO_MGR: WQ_FLAG_THREAD_EVENT_MANAGER), which drains the manager
     * queue and programs the timers; delivered to a plain kevent thread they were dropped, and no dispatch timer ever fired */
    /* 10.INIX-716: only while no other thread is the event manager (mgr_ok, thread.c's wq_mgr): XNU runs one manager thread at a time,
     * and libdispatch's second manager stops on a brk when it finds _dispatch_mgr_q's drain lock held (lsd did, under launchd jobs). The
     * knotes wait, still fired, for the manager to park; it then takes them itself on its THREAD_RETURN / KEVENT_RETURN */
    *kqid = 0; *pp = 0;
    int n = mgr_ok ? collect_sel(&workq_kq, out, max, 2, &rb, 1) : 0;
    if (n) { dx_unlock(&kql); *pp = PRIO_MGR; return n; }
    n = collect_sel(&workq_kq, out, max, 2, &rb, 0);
    if (!n) {
        u64 now = dx_mach_absolute_time();
        for (struct kq *q = wls; q; q = q->wlnext) {
            if (!wl_runnable(q, now)) continue;
            n = collect(q, out, max, 2, &rb);
            if (q->tr && q->tr_active && !q->owner && n < max) {
                struct kn *k = q->tr;
                put_qos(out + n * 72, k, EV_CLEAR, 0, k->fflags);
                n++; *pp = (u32)k->qos; q->tr_active = 0;
            }
            if (n) { q->servicer = dx_self() ? dx_self()->port : 1; *kqid = q->wlid; break; }
        }
    }
    dx_unlock(&kql);
    return n;
}

extern int dx_wq_mgr_busy; /* thread.c: an event manager thread runs */

/* mo-cbelct: brief backoff that still wakes at once on wakefd instead of sleeping blindly in nanosleep */
static void mgr_wait_brief(i64 ns)
{
    struct { int fd; short events, revents; } pf = { wakefd, 1, 0 };
    struct l_timespec ts = { 0, ns };
    long r = lsys5(L_ppoll, &pf, 1, &ts, 0, 8);
    if (r > 0 && pf.revents) { u64 v; lsys3(L_read, wakefd, &v, 8); }
}

static int mgr_main(void *arg)
{
    (void)arg;
    dx_lock(&kql);
    for (;;) {
        u64 now = dx_mach_absolute_time();
        int any = 0, held = 0;
        /* 10.INIX-716: a fired manager knote while the manager runs is not work for another thread (dx_kq_take_events keeps it for the
         * manager); it is only polled for, without a kick, until the manager parks and takes it */
        int busy = __atomic_load_n(&dx_wq_mgr_busy, __ATOMIC_SEQ_CST);
        for (struct kn *k = workq_kq.kns; k; k = k->next) {
            i64 d; u32 f; u16 x;
            if (!ready(k, &d, &f, &x, now)) continue;
            if (busy && ((u32)k->qos & PRIO_MGR)) { held = 1; continue; }
            any = 1; break;
        }
        for (struct kq *q = wls; q && !any; q = q->wlnext) any = wl_runnable(q, now);
        if (!any && held) {
            dx_unlock(&kql);
            mgr_wait_brief(2000000);
            dx_lock(&kql);
            continue;
        }
        if (any) {
            dx_unlock(&kql);
            dx_wq_kick();
            mgr_wait_brief(2000000);
            dx_lock(&kql);
            continue;
        }
        wait_some(&workq_kq, ~0ul);
    }
    return 0;
}

static void start_mgr(void)
{
    if (__atomic_exchange_n(&mgr_started, 1, __ATOMIC_SEQ_CST)) return;
    void *stk = (void *)lsys6(L_mmap, 0, 131072, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    dx_clone(L_CLONE_VM | L_CLONE_FS | L_CLONE_FILES | L_CLONE_SIGHAND | L_CLONE_THREAD | L_CLONE_SYSVSEM, (char *)stk + 131072, 0, 0, 0, mgr_main, 0);
}

/* nr 363 kevent(fd, changes, nch, events, nev, timeout), 369 kevent64(fd, ch, nch, ev, nev, flags, timeout),
 * 374 kevent_qos(fd, ch, nch, ev, nev, data_out, data_avail, flags) */
long dx_kevent(int nr, u64 *a, u64 *ret, struct dx_regs *r)
{
    (void)ret; (void)r;
    int fd = (int)a[0];
    u8 *ch = (u8 *)a[1]; int nch = (int)a[2];
    u8 *ev = (u8 *)a[3]; int nev = (int)a[4];
    unsigned flags = nr == 369 ? (unsigned)a[5] : nr == 374 ? (unsigned)a[7] : 0;
    const struct l_timespec *tmo = nr == 363 ? (const struct l_timespec *)a[5] : nr == 369 ? (const struct l_timespec *)a[6] : NULL;
    int fmt = nr == 374 ? 2 : nr == 369 ? 1 : 0;
    int esz = fmt == 2 ? 72 : fmt == 1 ? 48 : 32;
    ensure_wakefd();
    dx_lock(&kql);
    struct kq *q = getq(fd, flags);
    if (!q) { dx_unlock(&kql); return -9; }
    int nout = 0;
    for (int i = 0; i < nch; i++) {
        u8 *c = ch + i * esz;
        u64 ident = *(u64 *)c; i16 filt = *(i16 *)(c + 8); u16 fl = *(u16 *)(c + 10);
        u32 ff; i64 data; u64 ud; u64 ext[4] = { 0, 0, 0, 0 }; i32 qos = 0;
        if (fmt == 2) { qos = *(i32 *)(c + 12); ud = *(u64 *)(c + 16); ff = *(u32 *)(c + 24); data = *(i64 *)(c + 32); memcpy(ext, c + 40, 32); }
        else if (fmt == 1) { ff = *(u32 *)(c + 12); data = *(i64 *)(c + 16); ud = *(u64 *)(c + 24); ext[0] = *(u64 *)(c + 32); ext[1] = *(u64 *)(c + 40); }
        else { ff = *(u32 *)(c + 12); data = *(i64 *)(c + 16); ud = *(u64 *)(c + 24); }
        int err = apply1(q, ident, filt, fl, ff, data, ud, ext, qos);
        if ((err || (fl & EV_RECEIPT)) && nout < nev) {
            u8 *o = ev + nout * esz;
            memcpy(o, c, esz);
            *(u16 *)(o + 10) = fl | EV_ERROR;
            *(i64 *)(o + (fmt == 2 ? 32 : 16)) = err;
            nout++;
        }
    }
    if (q == &workq_kq) {
        int kick_wq = 0;
        if (nch) {
            u64 now = dx_mach_absolute_time();
            int busy = __atomic_load_n(&dx_wq_mgr_busy, __ATOMIC_SEQ_CST);
            for (struct kn *k = workq_kq.kns; k; k = k->next) {
                i64 d; u32 f; u16 x;
                if (!ready(k, &d, &f, &x, now)) continue;
                if (busy && ((u32)k->qos & PRIO_MGR)) continue;
                kick_wq = 1; break;
            }
        }
        dx_unlock(&kql);
        if (nch) kq_wake();
        if (kick_wq) dx_wq_kick();
        start_mgr();
        return nout;
    }
    if (nch) { kq_wake(); kq_wake_one(q); }
    if ((flags & KEVENT_FLAG_ERROR_EVENTS) || nev - nout <= 0 || nout) { dx_unlock(&kql); return nout; }
    u64 until = ~0ul;
    int immediate = flags & KEVENT_FLAG_IMMEDIATE;
    if (tmo) {
        if (!tmo->tv_sec && !tmo->tv_nsec) immediate = 1;
        else {
            u64 ticks = dx_time_add(dx_time_scale(tmo->tv_sec, 1, DX_MACH_HZ), dx_ns_to_ticks(tmo->tv_nsec));
            until = dx_time_add(dx_mach_absolute_time(), ticks);
        }
    }
    struct rcvbuf rb = { NULL, 0 };
    if (fmt == 2 && a[5] && a[6]) { rb.p = (u8 *)a[5]; rb.left = *(u64 *)a[6]; }
    for (;;) {
        et_drain(q);
        int n = collect(q, ev + nout * esz, nev - nout, fmt, &rb);
        if (fmt == 2 && a[5] && a[6]) *(u64 *)a[6] = rb.left;
        if (n || immediate || dx_mach_absolute_time() >= until) { dx_unlock(&kql); return nout + n; }
        wait_some(q, until);
        /* 10.INIX-831: a signal for this thread ends the wait with EINTR, also under SA_RESTART (XNU, Mac run 43605150819) */
        if (dx_sig_held()) { dx_unlock(&kql); return -4; }
        q = getq(fd, flags);
        if (!q) { dx_unlock(&kql); return -9; }
    }
}
