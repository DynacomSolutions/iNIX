// 10.INIX-947: copy of msglog830.c for the watchOS simulator SDK, which marks mach_msg and mach_msg_overwrite "unavailable on watchOS" in its headers
// (the symbols exist in the runtime's libsystem_kernel). They are declared again under other C names with the same linker symbol. Nothing else changed.
#include <mach/mach.h>
extern mach_msg_return_t real_mach_msg(mach_msg_header_t *, mach_msg_option_t, mach_msg_size_t, mach_msg_size_t, mach_port_name_t, mach_msg_timeout_t,
                                       mach_port_name_t) __asm("_mach_msg");
extern mach_msg_return_t real_mach_msg_overwrite(mach_msg_header_t *, mach_msg_option_t, mach_msg_size_t, mach_msg_size_t, mach_port_name_t,
                                                 mach_msg_timeout_t, mach_port_name_t, mach_msg_header_t *, mach_msg_size_t) __asm("_mach_msg_overwrite");
// 14.INIX-830: a copy of scripts/darwinuser/ws752/msglog.c (branch inix-752, 10.INIX-752) for the Mac oracle osservice830_rb.sh ONLY: inserted
// into the simulator's runningboardd on the throwaway Mac VM (DYLD_INSERT_LIBRARIES for one kickstart) to record launchd's answers to the
// requests runningboardd sends with its own entitlements (0x2cf by label, 0x2c8). Capture only: nothing of it ships, and Linux runs Apple's
// runningboardd unchanged. Changes from ws752: MSGLOG_CAP sets the logged body size (default 512), MSGLOG_PATH the log (else WS752_LOG).
// 10.INIX-752: Mach message log for OUR OWN probe process (inserted with DYLD_INSERT_LIBRARIES into wsprobe only; no Apple process is touched).
// Records what the unchanged SkyLight client sends and what the WindowServer answers, as the black-box source for the protocol stand-in:
// bootstrap look-ups (name -> port) and every mach_msg / mach_msg_overwrite / mach_msg2_internal (send header, id, size, first bytes;
// received message the same), with the descriptors of complex messages: port name and disposition, out-of-line address, size and first bytes.
// mach_msg2_internal and its packed arguments are from xnu's published source (libsyscall/mach/mach_msg.c, osfmk/mach/message.h).
// Output: WS752_LOG (default stderr), one line per event, "msglog:" prefix.
#include <mach/mach.h>
/* the iOS simulator SDK has no servers/bootstrap.h (a macOS header): the one routine used */
extern kern_return_t bootstrap_look_up(mach_port_t, const char *, mach_port_t *);
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <unistd.h>
static FILE *lf; static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
#include <time.h>
// 14.INIX-830: MSGLOG_NOPEEK, MSGLOG_NODMSG switch off the 1 ms peek and the libdispatch hook (run 43608697346: runningboardd restarted 6
// times in 8 s with both).
// 14.INIX-830: MSGLOG_PROCS "launchd_sim,runningboardd": log only in processes with one of these names (getprogname); in any other process,
// and when MSGLOG_PROCS is unset, the hooks only pass through and start no thread (Mac run 43605684078: inserted at boot, the logger reached
// every process of the device, logged in each and the launchctl calls were killed). The insert also stops at the first process: the
// constructor removes DYLD_INSERT_LIBRARIES from its environment, so launchd_sim's jobs do not inherit it.
extern const char *getprogname(void);
static int on(void) {
    static int v = -1;
    if (v < 0) {
        const char *l = getenv("MSGLOG_PROCS"), *n = getprogname();
        if (!l) v = 0;
        else { v = 0; size_t k = strlen(n); for (const char *q = l; *q; ) { const char *c = strchr(q, ','); size_t m = c ? (size_t)(c - q) : strlen(q);
               if (m == k && !strncmp(q, n, k)) v = 1; q += m + (c ? 1 : 0); } }
    }
    return v;
}
__attribute__((constructor)) static void msglog_init(void) {
    (void)on();  /* decided from this process's own MSGLOG_PROCS, before it is removed */
    unsetenv("DYLD_INSERT_LIBRARIES");
}
static unsigned long long tns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
static size_t cap = 512, cap0 = 0; // message bodies; out-of-line data is logged whole up to 64 KB
static void hex(const char *tag, const void *p, size_t n) {
    if (!cap0) { const char *c = getenv("MSGLOG_CAP"); cap0 = c ? strtoul(c, NULL, 0) : 512; if (!cap0) cap0 = 512; cap = cap0; }
    if (!lf) { const char *e = getenv("MSGLOG_PATH") ? getenv("MSGLOG_PATH") : getenv("WS752_LOG"); lf = e ? fopen(e, "a") : stderr; if (!lf) lf = stderr; }
    const unsigned char *b = p; size_t m = n > cap ? cap : n;
    fprintf(lf, "msglog: %s bytes %zu:", tag, n); for (size_t i = 0; i < m; i++) fprintf(lf, "%s%02x", i % 4 ? "" : " ", b[i]);
    fprintf(lf, "%s\n", m < n ? " ..." : ""); fflush(lf);
}
// Complex message: mach_msg_body_t after the header, then descriptors. Every descriptor type has its type byte at offset 11 (osfmk/mach/message.h).
// 14.INIX-830: every receive right that arrives in a message (disposition 16, MACH_MSG_TYPE_PORT_RECEIVE: launchd's 0x3e9 "monitor"),
// polled every 10 ms by a watcher (mach_port_get_attributes MACH_PORT_RECEIVE_STATUS): a change of its queued messages, sequence number or
// send rights is logged with its time, and the right's end. Called with mu held.
#include <time.h>
static struct { mach_port_name_t name; mach_port_status_t st; int live; } rr[4096]; static int nrr;
static void *rr_watch(void *a) {
    (void)a;
    for (;;) {
        pthread_mutex_lock(&mu);
        for (int i = 0; i < nrr; i++) {
            if (!rr[i].live) continue;
            mach_port_status_t st; mach_msg_type_number_t c = MACH_PORT_RECEIVE_STATUS_COUNT;
            kern_return_t r = mach_port_get_attributes(mach_task_self(), rr[i].name, MACH_PORT_RECEIVE_STATUS, (mach_port_info_t)&st, &c);
            if (r != KERN_SUCCESS) {
                rr[i].live = 0;
                fprintf(lf, "msglog: RECVRIGHT 0x%x gone (kr 0x%x) at %llu ns\n", rr[i].name, r, (unsigned long long)clock_gettime_nsec_np(CLOCK_UPTIME_RAW));
            } else if (st.mps_msgcount != rr[i].st.mps_msgcount || st.mps_seqno != rr[i].st.mps_seqno || st.mps_srights != rr[i].st.mps_srights ||
                       st.mps_nsrequest != rr[i].st.mps_nsrequest || st.mps_pdrequest != rr[i].st.mps_pdrequest) {
                fprintf(lf, "msglog: RECVRIGHT 0x%x msgs %u seqno %u srights %d mscount %u nsrequest %d pdrequest %d at %llu ns\n", rr[i].name,
                        st.mps_msgcount, st.mps_seqno, st.mps_srights, st.mps_mscount, st.mps_nsrequest, st.mps_pdrequest,
                        (unsigned long long)clock_gettime_nsec_np(CLOCK_UPTIME_RAW));
                rr[i].st = st;
            }
        }
        fflush(lf);
        pthread_mutex_unlock(&mu);
        usleep(10000);
    }
    return NULL;
}
static void *rr_peek(void *a) {
    (void)a;
    static mach_port_seqno_t last[64]; static mach_port_name_t lname[64];
    for (;;) {
        pthread_mutex_lock(&mu);
        int lo = nrr > 64 ? nrr - 64 : 0;
        for (int i = lo; i < nrr; i++) {
            if (!rr[i].live) continue;
            int s0 = i % 64; if (lname[s0] != rr[i].name) { lname[s0] = rr[i].name; last[s0] = (mach_port_seqno_t)-1; }
            mach_port_seqno_t sq = 0; mach_msg_size_t sz = 0; mach_msg_id_t id = 0; mach_msg_max_trailer_t tr; mach_msg_type_number_t tc = sizeof(mach_msg_audit_trailer_t);
            kern_return_t r = mach_port_peek(mach_task_self(), rr[i].name, MACH_RCV_TRAILER_ELEMENTS(MACH_RCV_TRAILER_AUDIT) | MACH_RCV_TRAILER_TYPE(MACH_MSG_TRAILER_FORMAT_0),
                                             &sq, &sz, &id, (mach_msg_trailer_info_t)&tr, &tc);
            if (r == KERN_SUCCESS && sq != last[s0]) {
                last[s0] = sq;
                fprintf(lf, "msglog: PEEK 0x%x seqno %u size %u id %d sender pid %d at %llu ns\n", rr[i].name, sq, sz, id,
                        (int)tr.msgh_audit.val[5], tns());
            }
        }
        fflush(lf);
        pthread_mutex_unlock(&mu);
        usleep(1000);
    }
    return NULL;
}
static void rr_add(mach_port_name_t name) {
    static int started;
    for (int i = 0; i < nrr; i++) if (rr[i].live && rr[i].name == name) return;
    if (nrr == 4096 || !name) return;
    rr[nrr].name = name; rr[nrr].live = 1; memset(&rr[nrr].st, 0xff, sizeof rr[nrr].st); nrr++;
    if (!started) { started = 1; pthread_t th; pthread_create(&th, NULL, rr_watch, NULL); if (!getenv("MSGLOG_NOPEEK")) { pthread_t tp; pthread_create(&tp, NULL, rr_peek, NULL); } }
}
static void descs(mach_msg_header_t *h, size_t size) {
    if (!(h->msgh_bits & MACH_MSGH_BITS_COMPLEX) || size < sizeof *h + 4) return;
    unsigned char *p = (unsigned char *)(h + 1), *e = (unsigned char *)h + size; unsigned n = *(uint32_t *)p; p += 4;
    for (unsigned i = 0; i < n && i < 64 && p + 12 <= e; i++) {
        unsigned ty = p[11]; char t[160];
        if (ty == MACH_MSG_PORT_DESCRIPTOR) {
            mach_msg_port_descriptor_t *d = (void *)p;
            fprintf(lf, "msglog:   desc %u port 0x%x disposition %u\n", i, d->name, d->disposition);
            if (d->disposition == MACH_MSG_TYPE_PORT_RECEIVE) rr_add(d->name);
            p += sizeof *d;
        } else if (ty == MACH_MSG_OOL_DESCRIPTOR || ty == MACH_MSG_OOL_VOLATILE_DESCRIPTOR) {
            mach_msg_ool_descriptor_t *d = (void *)p;
            snprintf(t, sizeof t, "  desc %u ool type %u copy %u dealloc %u addr %p", i, ty, d->copy, d->deallocate, d->address);
            if (d->address && d->size) { cap = 65536; hex(t, d->address, d->size); cap = cap0; } else fprintf(lf, "msglog: %s bytes %u\n", t, d->size);
            p += sizeof *d;
        } else if (ty == MACH_MSG_OOL_PORTS_DESCRIPTOR) {
            mach_msg_ool_ports_descriptor_t *d = (void *)p;
            fprintf(lf, "msglog:   desc %u ool-ports count %u disposition %u\n", i, d->count, d->disposition); p += sizeof *d;
        } else if (ty == MACH_MSG_GUARDED_PORT_DESCRIPTOR) {
            mach_msg_guarded_port_descriptor_t *d = (void *)p;
            fprintf(lf, "msglog:   desc %u guarded-port 0x%x disposition %u flags 0x%x\n", i, d->name, d->disposition, d->flags); p += sizeof *d;
        } else { fprintf(lf, "msglog:   desc %u unknown type %u (stop)\n", i, ty); break; }
    }
    fflush(lf);
}
static void hdr(const char *dir, mach_msg_header_t *h, size_t size) {
    char t[240]; snprintf(t, sizeof t, "%s id %d bits 0x%x remote 0x%x local 0x%x voucher 0x%x t %llu", dir, h->msgh_id, h->msgh_bits, h->msgh_remote_port,
                          h->msgh_local_port, h->msgh_voucher_port, tns());
    hex(t, h, size); descs(h, size);
}
static mach_msg_return_t my_mach_msg(mach_msg_header_t *m, mach_msg_option_t o, mach_msg_size_t ss, mach_msg_size_t rs, mach_port_name_t rn,
                                     mach_msg_timeout_t to, mach_port_name_t n) {
    if (!on()) return real_mach_msg(m, o, ss, rs, rn, to, n);
    pthread_mutex_lock(&mu); if (o & MACH_SEND_MSG) hdr("send", m, ss); pthread_mutex_unlock(&mu);
    mach_msg_return_t r = real_mach_msg(m, o, ss, rs, rn, to, n);
    pthread_mutex_lock(&mu);
    if ((o & MACH_RCV_MSG) && r == MACH_MSG_SUCCESS) hdr("recv", m, m->msgh_size); else if (r) fprintf(lf ? lf : stderr, "msglog: ret 0x%x\n", r);
    pthread_mutex_unlock(&mu); return r;
}
static mach_msg_return_t my_overwrite(mach_msg_header_t *m, mach_msg_option_t o, mach_msg_size_t ss, mach_msg_size_t rs, mach_port_name_t rn,
                                      mach_msg_timeout_t to, mach_port_name_t n, mach_msg_header_t *rm, mach_msg_size_t rl) {
    if (!on()) return real_mach_msg_overwrite(m, o, ss, rs, rn, to, n, rm, rl);
    pthread_mutex_lock(&mu); if (o & MACH_SEND_MSG) hdr("send/ow", m, ss); pthread_mutex_unlock(&mu);
    mach_msg_return_t r = real_mach_msg_overwrite(m, o, ss, rs, rn, to, n, rm, rl);
    pthread_mutex_lock(&mu); mach_msg_header_t *x = rm ? rm : m;
    if ((o & MACH_RCV_MSG) && r == MACH_MSG_SUCCESS) hdr("recv/ow", x, x->msgh_size); else if (r) fprintf(lf ? lf : stderr, "msglog: ret 0x%x\n", r);
    pthread_mutex_unlock(&mu); return r;
}
// mach_msg2_internal(data, option64, bits|send_size<<32, remote|local<<32, voucher|id<<32, desc_count|rcv_name<<32, rcv_size|priority<<32, timeout).
// With MACH64_MSG_VECTOR, data is an array of mach_msg_vector_t {msgv_data, msgv_rcv_addr, msgv_send_size, msgv_rcv_size}; element 0 is the message.
#define WS_MACH64_SEND_MSG 0x1ull
#define WS_MACH64_RCV_MSG 0x2ull
#define WS_MACH64_MSG_VECTOR 0x0000000100000000ull
extern mach_msg_return_t mach_msg2_internal(void *, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t, uint64_t);
static mach_msg_return_t my_msg2(void *data, uint64_t o, uint64_t bs, uint64_t rl, uint64_t vi, uint64_t dr, uint64_t rp, uint64_t to) {
    if (!on()) return mach_msg2_internal(data, o, bs, rl, vi, dr, rp, to);
    mach_msg_header_t *m = data, *r = data;
    if (o & WS_MACH64_MSG_VECTOR) { uint64_t *v = data; m = (void *)v[0]; r = v[1] ? (void *)v[1] : (void *)v[0]; }
    if (o & WS_MACH64_SEND_MSG) {
        pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
        char t[240]; snprintf(t, sizeof t, "send2 id %d bits 0x%x remote 0x%x local 0x%x voucher 0x%x t %llu", (int)(vi >> 32), (unsigned)bs,
                              (unsigned)rl, (unsigned)(rl >> 32), (unsigned)vi, tns());
        mach_msg_size_t ss = (mach_msg_size_t)(bs >> 32);
        if (o & WS_MACH64_MSG_VECTOR) { fprintf(lf, "msglog: %s (vector)\n", t); hex("  body", m, ss); }
        else { hex(t, m, ss); }
        if (bs & MACH_MSGH_BITS_COMPLEX) { mach_msg_header_t *h = m; if (!(o & WS_MACH64_MSG_VECTOR) && h->msgh_size >= sizeof *h) descs(h, ss); }
        pthread_mutex_unlock(&mu);
    }
    mach_msg_return_t x = mach_msg2_internal(data, o, bs, rl, vi, dr, rp, to);
    pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
    if ((o & WS_MACH64_RCV_MSG) && x == MACH_MSG_SUCCESS) hdr("recv2", r, r->msgh_size);
    else if (x) fprintf(lf, "msglog: ret2 0x%x\n", x);
    pthread_mutex_unlock(&mu); return x;
}
static kern_return_t my_look_up(mach_port_t bp, const char *name, mach_port_t *sp) {
    if (!on()) return bootstrap_look_up(bp, name, sp);
    kern_return_t r = bootstrap_look_up(bp, name, sp);
    pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
    fprintf(lf, "msglog: look-up \"%s\" -> kr %d port 0x%x\n", name, r, r ? 0 : *sp); fflush(lf); pthread_mutex_unlock(&mu); return r;
}
extern kern_return_t bootstrap_look_up2(mach_port_t, const char *, mach_port_t *, pid_t, uint64_t);
static kern_return_t my_look_up2(mach_port_t bp, const char *name, mach_port_t *sp, pid_t pid, uint64_t fl) {
    if (!on()) return bootstrap_look_up2(bp, name, sp, pid, fl);
    kern_return_t r = bootstrap_look_up2(bp, name, sp, pid, fl);
    pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
    fprintf(lf, "msglog: look-up2 \"%s\" flags 0x%llx -> kr %d port 0x%x\n", name, (unsigned long long)fl, r, r ? 0 : *sp); fflush(lf); pthread_mutex_unlock(&mu); return r;
}
// 14.INIX-830: how runningboardd learns that a job it launched has exited. mach_port_request_notification is a kernel trap on current XNU, so
// mach_msg never shows it: interposed here, each request is logged (name, notification id, notify port, time). A watcher thread polls the
// names of dead-name requests (MACH_NOTIFY_DEAD_NAME, 72) with mach_port_type and logs when each becomes a dead name, and when.
#include <time.h>
static struct { mach_port_name_t name; uint64_t t0; int dead; } dn[1024]; static int ndn;
static uint64_t now_ns(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
static void *dn_watch(void *a) {
    (void)a;
    for (;;) {
        pthread_mutex_lock(&mu);
        for (int i = 0; i < ndn; i++) {
            mach_port_type_t t = 0;
            if (dn[i].dead) continue;
            kern_return_t r = mach_port_type(mach_task_self(), dn[i].name, &t);
            if (r == KERN_SUCCESS && (t & MACH_PORT_TYPE_DEAD_NAME)) {
                dn[i].dead = 1; uint64_t n = now_ns();
                fprintf(lf, "msglog: DEADNAME name 0x%x at %llu ns (%llu ms after its request)\n", dn[i].name, (unsigned long long)n,
                        (unsigned long long)((n - dn[i].t0) / 1000000)); fflush(lf);
            } else if (r != KERN_SUCCESS) {
                dn[i].dead = 1;
                fprintf(lf, "msglog: GONE name 0x%x at %llu ns: mach_port_type kr 0x%x (the notification was taken and the name released)\n", dn[i].name,
                        (unsigned long long)now_ns(), r); fflush(lf);
            }
        }
        pthread_mutex_unlock(&mu);
        usleep(10000);
    }
    return NULL;
}
static kern_return_t my_req_notify(ipc_space_t task, mach_port_name_t name, mach_msg_id_t id, mach_port_mscount_t sync, mach_port_t notify,
                                   mach_msg_type_name_t poly, mach_port_t *prev) {
    if (!on()) return mach_port_request_notification(task, name, id, sync, notify, poly, prev);
    kern_return_t r = mach_port_request_notification(task, name, id, sync, notify, poly, prev);
    pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
    uint64_t n = now_ns();
    fprintf(lf, "msglog: NOTIFYREQ name 0x%x id %d sync %u notify 0x%x poly %u -> kr 0x%x at %llu ns\n", name, id, sync, notify, poly, r, (unsigned long long)n);
    fflush(lf);
    if (id == MACH_NOTIFY_DEAD_NAME && r == KERN_SUCCESS && task == mach_task_self() && ndn < 1024) {
        static int started; dn[ndn].name = name; dn[ndn].t0 = n; dn[ndn].dead = 0; ndn++;
        if (!started) { started = 1; pthread_t th; pthread_create(&th, NULL, dn_watch, NULL); }
    }
    pthread_mutex_unlock(&mu);
    return r;
}
// 14.INIX-830: EVFILT_PROC (-5) in kevents: each registration (ident = pid, flags, fflags) and each delivered event (NOTE_EXIT 0x80000000),
// with its time. libdispatch's sources go through kevent_id / kevent_qos (struct kevent_qos_s, 72 bytes, from xnu's published
// bsd/sys/event_private.h) and kevent64; mach_msg never shows them.
struct kq72 { uint64_t ident; int16_t filter; uint16_t flags; int32_t qos; uint64_t udata; uint32_t fflags, xflags; int64_t data; uint64_t ext[4]; };
struct kq64 { uint64_t ident; int16_t filter; uint16_t flags; uint32_t fflags; int64_t data; uint64_t udata; uint64_t ext[2]; };
extern int kevent_qos(int, const struct kq72 *, int, struct kq72 *, int, void *, size_t *, unsigned);
extern int kevent_id(uint64_t, const struct kq72 *, int, struct kq72 *, int, void *, size_t *, unsigned);
extern int kevent64(int, const struct kq64 *, int, struct kq64 *, int, unsigned, const struct timespec *);
static void kq_log(const char *what, uint64_t id, const void *v, int n, size_t sz) {
    for (int i = 0; i < n; i++) {
        const unsigned char *e = (const unsigned char *)v + i * sz;
        int16_t f = *(const int16_t *)(e + 8); if (f != -5) continue;
        uint16_t fl = *(const uint16_t *)(e + 10);
        uint32_t ff = sz == 72 ? *(const uint32_t *)(e + 24) : *(const uint32_t *)(e + 12);
        int64_t d = sz == 72 ? *(const int64_t *)(e + 32) : *(const int64_t *)(e + 16);
        pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
        fprintf(lf, "msglog: KQPROC %s kq 0x%llx pid %llu flags 0x%x fflags 0x%x data 0x%llx at %llu ns\n", what, (unsigned long long)id,
                (unsigned long long)*(const uint64_t *)e, fl, ff, (unsigned long long)d, (unsigned long long)now_ns());
        fflush(lf); pthread_mutex_unlock(&mu);
    }
}
static int my_kevent_qos(int kq, const struct kq72 *c, int nc, struct kq72 *ev, int ne, void *dout, size_t *da, unsigned fl) {
    if (!on()) return kevent_qos(kq, c, nc, ev, ne, dout, da, fl);
    kq_log("change", (uint64_t)kq, c, nc, 72);
    int r = kevent_qos(kq, c, nc, ev, ne, dout, da, fl);
    if (r > 0 && ev) kq_log("event", (uint64_t)kq, ev, r, 72);
    return r;
}
static int my_kevent_id(uint64_t id, const struct kq72 *c, int nc, struct kq72 *ev, int ne, void *dout, size_t *da, unsigned fl) {
    if (!on()) return kevent_id(id, c, nc, ev, ne, dout, da, fl);
    kq_log("change", id, c, nc, 72);
    int r = kevent_id(id, c, nc, ev, ne, dout, da, fl);
    if (r > 0 && ev) kq_log("event", id, ev, r, 72);
    return r;
}
static int my_kevent64(int kq, const struct kq64 *c, int nc, struct kq64 *ev, int ne, unsigned fl, const struct timespec *ts) {
    if (!on()) return kevent64(kq, c, nc, ev, ne, fl, ts);
    kq_log("change", (uint64_t)kq, c, nc, 48);
    int r = kevent64(kq, c, nc, ev, ne, fl, ts);
    if (r > 0 && ev) kq_log("event", (uint64_t)kq, ev, r, 48);
    return r;
}
extern mach_msg_header_t *dispatch_mach_msg_get_msg(void *msg, size_t *size);
static mach_msg_header_t *my_dmsg(void *msg, size_t *size) {
    size_t sz = 0;
    mach_msg_header_t *h = dispatch_mach_msg_get_msg(msg, &sz);
    if (size) *size = sz;
    static int nod = -1; if (nod < 0) nod = getenv("MSGLOG_NODMSG") != NULL;
    if (!nod && on() && h && sz >= sizeof *h) {
        static __thread void *seen;  /* one log per message object per thread in a row */
        if (seen != msg) { seen = msg; pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0); hdr("dmsg", h, sz); pthread_mutex_unlock(&mu); }
    }
    return h;
}
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *r, *o; } ip[] = {
    { (const void *)my_dmsg, (const void *)dispatch_mach_msg_get_msg },
    { (const void *)my_kevent_qos, (const void *)kevent_qos }, { (const void *)my_kevent_id, (const void *)kevent_id },
    { (const void *)my_kevent64, (const void *)kevent64 },
    { (const void *)my_req_notify, (const void *)mach_port_request_notification },
    { (const void *)my_mach_msg, (const void *)real_mach_msg }, { (const void *)my_overwrite, (const void *)real_mach_msg_overwrite },
    { (const void *)my_msg2, (const void *)mach_msg2_internal },
    { (const void *)my_look_up, (const void *)bootstrap_look_up }, { (const void *)my_look_up2, (const void *)bootstrap_look_up2 },
};
