/* 14.INIX-812 (R6, input): what backboardd does for the simulator's HID input on the Mac. Built for arm64-apple-ios-simulator, inserted with DYLD_INSERT_LIBRARIES
 * (launchctl debug on com.apple.backboardd, as msgtap809.m). Read only. Derived from msgtap809.m (14.INIX-809 R3 diagnostic 58m).
 *   1. bootstrap_look_up, _2 and _3: every service name asked for and the result; names with Indigo, HID, upstream or Simulator are watched.
 *   2. mach_msg, mach_msg_overwrite and mach_msg2_internal: every message sent to a watched port (and the reply port of that send), and every
 *      message sent or received while $INIX_TAP_DIR/window exists (the host tool creates it around its input; at most 400 each way), as the header,
 *      each descriptor and the inline body in hex (at most 512 bytes).
 * Lines go to $INIX_TAP_DIR/hidtap-<process>-<pid>.log. Only processes named in MSGTAP_PROCS (':' between, default backboardd) log. */
#import <Foundation/Foundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dispatch/dispatch.h>
#include <mach/mach.h>
#include <malloc/malloc.h>
#include <stdatomic.h>
#include <stdarg.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>
extern const char *getprogname(void);
extern int pid_for_task(mach_port_name_t t, int *pid);
extern mach_msg_return_t mach_msg2_internal(void *data, uint64_t option64, uint64_t bits_size, uint64_t ports, uint64_t voucher_id,
                                            uint64_t desc_rcvname, uint64_t rcvsize_prio, uint64_t timeout);

static int fd = -2;
static atomic_int ready;
static double t0;
static __thread int busy;
static double now(void) { struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts); return ts.tv_sec + ts.tv_nsec / 1e9; }
static int on(void)
{
    if (fd != -2) return fd >= 0;
    const char *want = getenv("MSGTAP_PROCS"), *me = getprogname();
    char w[512], m[300];
    snprintf(w, sizeof w, ":%s:", want && *want ? want : "backboardd");
    snprintf(m, sizeof m, ":%s:", me ? me : "?");
    if (!strstr(w, m)) { fd = -1; return 0; }
    const char *d = getenv("INIX_TAP_DIR");
    if (d && *d) { char p[1024]; snprintf(p, sizeof p, "%s/hidtap-%s-%d.log", d, me, (int)getpid()); fd = open(p, O_WRONLY | O_CREAT | O_APPEND, 0644); }
    if (fd < 0) fd = 2;
    return 1;
}
/* one log record is built in a buffer and written with one write(2), so records of different threads do not mix */
struct rec { char b[12000]; int n; };
static void ra(struct rec *r, const char *f, ...)
{
    if (r->n >= (int)sizeof r->b - 2) return;
    va_list a; va_start(a, f); int k = vsnprintf(r->b + r->n, sizeof r->b - r->n - 1, f, a); va_end(a);
    if (k > 0) r->n += k; if (r->n > (int)sizeof r->b - 2) r->n = sizeof r->b - 2;
}
static void rflush(struct rec *r) { if (r->n && r->b[r->n - 1] != '\n') r->b[r->n++] = '\n'; write(fd, r->b, r->n); r->n = 0; }
static void lg(const char *f, ...)
{
    struct rec r; r.n = 0;
    ra(&r, "msgtap: %8.3f ", now() - t0);
    va_list a; va_start(a, f); int k = vsnprintf(r.b + r.n, sizeof r.b - r.n - 2, f, a); va_end(a);
    if (k > 0) r.n += k; if (r.n > (int)sizeof r.b - 2) r.n = sizeof r.b - 2;
    rflush(&r);
}
static void hex(struct rec *r, const uint8_t *p, unsigned n, const char *ind)
{
    for (unsigned o = 0; o < n; o += 16) {
        ra(r, "%s%04x ", ind, o);
        for (unsigned i = 0; i < 16; i++) { if (o + i < n) ra(r, "%02x", p[o + i]); else ra(r, "  "); if (i % 4 == 3) ra(r, " "); }
        ra(r, " ");
        for (unsigned i = 0; i < 16 && o + i < n; i++) ra(r, "%c", p[o + i] >= 32 && p[o + i] < 127 ? p[o + i] : '.');
        ra(r, "\n");
    }
}

/* names of the Mach ports that bootstrap_look_up gave for a service whose name holds Indigo, HID, upstream or Simulator; a send to one of them is logged,
 * and so is the reply port of that send. While the file $INIX_TAP_DIR/window exists, every message sent or received is logged (at most 400 each way). */
#include <sys/stat.h>
#define NP 64
static atomic_uint kport[NP]; static atomic_int nk;
static atomic_uint cnt[2];
static int known(uint32_t p) { int n = atomic_load(&nk); for (int i = 0; i < n && i < NP; i++) if (atomic_load(&kport[i]) == p) return 1; return 0; }
static void learn(uint32_t p) { if (!p || known(p)) return; int k = atomic_fetch_add(&nk, 1); if (k < NP) atomic_store(&kport[k], p); }
static int inwin(void)
{
    static double last; static int v; double t = now();
    if (t - last > 0.1) {
        last = t; const char *d = getenv("INIX_TAP_DIR"); char p[1100]; struct stat st;
        snprintf(p, sizeof p, "%s/window", d ? d : "."); v = stat(p, &st) == 0;
    }
    return v;
}
static int gate(uint32_t remote) { return known(remote) || inwin(); }
static int want(int id) { (void)id; return 1; }
/* readable: the address is in a malloc zone or was given as OOL memory by the kernel; only the first 64 bytes are read, with a vm_read
 * check so that a wrong address does not fault */
static int readable(const void *p, unsigned n)
{
    if (!p) return 0;
    vm_offset_t data; mach_msg_type_number_t cnt_ = 0;
    if (vm_read(mach_task_self(), (vm_address_t)p, n, &data, &cnt_) != KERN_SUCCESS) return 0;
    vm_deallocate(mach_task_self(), data, cnt_);
    return 1;
}
static void dump(const char *dir, const mach_msg_header_t *h, unsigned size, int have_ret, int ret)
{
    int rcv = dir[0] == 'r';
    if (!(known(rcv ? h->msgh_local_port : h->msgh_remote_port) || inwin())) return;
    unsigned k = atomic_fetch_add(&cnt[rcv], 1);
    if (k >= 400 && !known(rcv ? h->msgh_local_port : h->msgh_remote_port)) return;  /* the window cap does not hide the Indigo port's own messages */
    if (!rcv && known(h->msgh_remote_port)) learn(h->msgh_local_port);
    struct rec r; r.n = 0;
    ra(&r, "msgtap: %8.3f %s #%u id %d bits 0x%x size %u remote 0x%x local 0x%x voucher 0x%x", now() - t0, dir, k + 1, h->msgh_id,
       h->msgh_bits, size, h->msgh_remote_port, h->msgh_local_port, h->msgh_voucher_port);
    if (have_ret) ra(&r, " ret 0x%x", ret);
    ra(&r, "\n");
    const uint8_t *p = (const uint8_t *)h, *end = p + (size > 4096 ? 4096 : size);
    const uint8_t *d = p + sizeof(mach_msg_header_t);
    if (h->msgh_bits & MACH_MSGH_BITS_COMPLEX) {
        uint32_t n = *(const uint32_t *)d; d += 4;
        ra(&r, "    descriptors %u\n", n);
        for (uint32_t i = 0; i < n && i < 16 && d + 12 <= end; i++) {
            uint8_t type = d[11];
            if (type == MACH_MSG_PORT_DESCRIPTOR) {
                ra(&r, "    [%u] port name 0x%x disposition %u\n", i, *(const uint32_t *)d, d[10]); d += 12;
            } else if (type == MACH_MSG_OOL_DESCRIPTOR || type == MACH_MSG_OOL_VOLATILE_DESCRIPTOR) {
                uint64_t a = *(const uint64_t *)d; uint32_t sz = *(const uint32_t *)(d + 12);
                ra(&r, "    [%u] ool%s addr 0x%llx deallocate %u copy %u size %u\n", i, type == 3 ? " volatile" : "", (unsigned long long)a, d[8], d[9], sz);
                unsigned m = sz < 64 ? sz : 64;
                if (m && readable((const void *)(uintptr_t)a, m)) hex(&r, (const uint8_t *)(uintptr_t)a, m, "        ");
                d += 16;
            } else if (type == MACH_MSG_OOL_PORTS_DESCRIPTOR) {
                uint64_t a = *(const uint64_t *)d; uint32_t c = *(const uint32_t *)(d + 12);
                ra(&r, "    [%u] ool ports addr 0x%llx count %u disposition %u:", i, (unsigned long long)a, c, d[10]);
                if (c && readable((const void *)(uintptr_t)a, 4 * (c < 8 ? c : 8)))
                    for (uint32_t j = 0; j < c && j < 8; j++) ra(&r, " 0x%x", ((const uint32_t *)(uintptr_t)a)[j]);
                ra(&r, "\n"); d += 16;
            } else if (type == MACH_MSG_GUARDED_PORT_DESCRIPTOR) {
                ra(&r, "    [%u] guarded port name 0x%x disposition %u flags 0x%x\n", i, *(const uint32_t *)(d + 12), d[10], *(const uint16_t *)(d + 8)); d += 16;
            } else { ra(&r, "    [%u] unknown type %u\n", i, type); break; }
        }
    }
    if (d < end) { unsigned n = (unsigned)(end - d); if (n > 2048) n = 2048; ra(&r, "    body %u bytes after descriptors:\n", (unsigned)(end - d)); hex(&r, d, n, "      "); }
    rflush(&r);
}
static void sent(const mach_msg_header_t *h, unsigned size, int ret) { if (atomic_load(&ready) && !busy && h) { busy = 1; dump("send", h, size, 1, ret); busy = 0; } }
static void recvd(const mach_msg_header_t *h) { if (atomic_load(&ready) && !busy && h) { busy = 1; dump("recv", h, h->msgh_size, 0, 0); busy = 0; } }

/* a send is dumped before the call: after it, the kernel has consumed the rights and OOL memory (deallocate) */
static mach_msg_return_t t_msg(mach_msg_header_t *m, mach_msg_option_t o, mach_msg_size_t ss, mach_msg_size_t rs, mach_port_name_t rn,
                               mach_msg_timeout_t to, mach_port_name_t nt)
{
    int id = m ? m->msgh_id : 0;
    if ((o & MACH_SEND_MSG) && m) sent(m, ss, -1);
    mach_msg_return_t r = mach_msg(m, o, ss, rs, rn, to, nt);
    if ((o & MACH_SEND_MSG) && gate(m ? m->msgh_remote_port : 0) && atomic_load(&ready) && r) lg("send id %d result 0x%x", id, r);
    if ((o & MACH_RCV_MSG) && r == MACH_MSG_SUCCESS) recvd(m);
    return r;
}
static mach_msg_return_t t_over(mach_msg_header_t *m, mach_msg_option_t o, mach_msg_size_t ss, mach_msg_size_t rs, mach_port_name_t rn,
                                mach_msg_timeout_t to, mach_port_name_t nt, mach_msg_header_t *rm, mach_msg_size_t rl)
{
    int id = m ? m->msgh_id : 0;
    if ((o & MACH_SEND_MSG) && m) sent(m, ss, -1);
    mach_msg_return_t r = mach_msg_overwrite(m, o, ss, rs, rn, to, nt, rm, rl);
    if ((o & MACH_SEND_MSG) && gate(m ? m->msgh_remote_port : 0) && atomic_load(&ready) && r) lg("send id %d result 0x%x", id, r);
    if ((o & MACH_RCV_MSG) && r == MACH_MSG_SUCCESS) recvd(rm ? rm : m);
    return r;
}
struct vec { uint64_t data, rcv_addr; uint32_t send_size, rcv_size; };
static mach_msg_return_t t_msg2(void *data, uint64_t o, uint64_t bs, uint64_t ports, uint64_t vid, uint64_t dr, uint64_t rp, uint64_t to)
{
    int isvec = (o & 0x100000000ull) != 0, id = (int)(vid >> 32);
    if ((o & 1) && data && atomic_load(&ready) && gate((uint32_t)ports)) {
        /* the header fields are passed in registers; the message buffer holds the rest (and, not vectored, a copy of the header) */
        const uint8_t *buf = isvec ? (const uint8_t *)(uintptr_t)((struct vec *)data)->data : data;
        unsigned size = (unsigned)(bs >> 32);
        if (buf && size >= sizeof(mach_msg_header_t) && size <= 65536) {
            uint8_t *cp = malloc(size);
            memcpy(cp, buf, size);
            mach_msg_header_t *h = (mach_msg_header_t *)cp;
            h->msgh_bits = (uint32_t)bs; h->msgh_size = size; h->msgh_remote_port = (uint32_t)ports; h->msgh_local_port = (uint32_t)(ports >> 32);
            h->msgh_voucher_port = (uint32_t)vid; h->msgh_id = id;
            sent(h, size, -1);
            free(cp);
        }
    }
    mach_msg_return_t r = mach_msg2_internal(data, o, bs, ports, vid, dr, rp, to);
    if ((o & 1) && gate((uint32_t)ports) && atomic_load(&ready) && r) lg("send id %d result 0x%x", id, r);
    if ((o & 2) && r == MACH_MSG_SUCCESS && data) {
        mach_msg_header_t *h = data;
        if (isvec) { struct vec *v = data; h = (mach_msg_header_t *)(uintptr_t)(v->rcv_addr ? v->rcv_addr : v->data); }
        if (h) recvd(h);
    }
    return r;
}
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *n, *o; } itp[] = {
    { (const void *)t_msg, (const void *)mach_msg },
    { (const void *)t_over, (const void *)mach_msg_overwrite },
    { (const void *)t_msg2, (const void *)mach_msg2_internal },
};


/* the look-ups: every name asked for, the result, and the port of the names above */
extern kern_return_t bootstrap_look_up(mach_port_t, const char *, mach_port_t *);
extern kern_return_t bootstrap_look_up2(mach_port_t, const char *, mach_port_t *, pid_t, uint64_t);
extern kern_return_t bootstrap_look_up3(mach_port_t, const char *, mach_port_t *, pid_t, const unsigned char *, uint64_t);
static void lk(const char *how, const char *s, kern_return_t r, mach_port_t *sp)
{
    if (!atomic_load(&ready) || busy || !s) return;
    busy = 1;
    int hid = strcasestr(s, "indigo") || strcasestr(s, "hid") || strcasestr(s, "upstream");
    if (hid && r == 0 && sp) learn(*sp);
    lg("%s %s -> 0x%x port 0x%x%s", how, s, r, sp ? *sp : 0, hid ? " (watched)" : "");
    busy = 0;
}
static kern_return_t t_bl(mach_port_t bp, const char *s, mach_port_t *sp) { kern_return_t r = bootstrap_look_up(bp, s, sp); lk("look_up", s, r, sp); return r; }
static kern_return_t t_bl2(mach_port_t bp, const char *s, mach_port_t *sp, pid_t pid, uint64_t f) { kern_return_t r = bootstrap_look_up2(bp, s, sp, pid, f); lk("look_up2", s, r, sp); return r; }
static kern_return_t t_bl3(mach_port_t bp, const char *s, mach_port_t *sp, pid_t pid, const unsigned char *u, uint64_t f) { kern_return_t r = bootstrap_look_up3(bp, s, sp, pid, u, f); lk("look_up3", s, r, sp); return r; }
/* the simple forms libsystem_kernel has (a call inside that library is not interposed, one from another image is) */
static mach_msg_return_t t_send(mach_msg_header_t *m) { sent(m, m ? m->msgh_size : 0, -1); return mach_msg_send(m); }
static mach_msg_return_t t_recv(mach_msg_header_t *m) { mach_msg_return_t r = mach_msg_receive(m); if (r == MACH_MSG_SUCCESS) recvd(m); return r; }
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *n, *o; } itp3[] = {
    { (const void *)t_send, (const void *)mach_msg_send }, { (const void *)t_recv, (const void *)mach_msg_receive },
};
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *n, *o; } itp2[] = {
    { (const void *)t_bl, (const void *)bootstrap_look_up }, { (const void *)t_bl2, (const void *)bootstrap_look_up2 }, { (const void *)t_bl3, (const void *)bootstrap_look_up3 },
};
/* 14.INIX-936: who destroys a receive right: the callers (image and symbol) of mach_port_destruct, mach_port_destroy and mach_port_mod_refs(RECEIVE, <0) (at most 80 lines) */
#include <dlfcn.h>
static atomic_int ndes;
static void why(const char *how, mach_port_t n)
{
    if (!atomic_load(&ready) || busy || atomic_fetch_add(&ndes, 1) >= 80) return;
    busy = 1;
    struct rec r; r.n = 0; ra(&r, "msgtap: %8.3f %s 0x%x by", now() - t0, how, n);
    void **fp = (void **)__builtin_frame_address(0);
    for (int k = 0; k < 8 && fp && !((uintptr_t)fp & 7) && (uintptr_t)fp > 0x10000; k++) {
        void *ra_ = fp[1]; Dl_info di;
        if (dladdr(ra_, &di) && di.dli_fname) ra(&r, " [%s:%s+%lu]", strrchr(di.dli_fname, '/') ? strrchr(di.dli_fname, '/') + 1 : di.dli_fname, di.dli_sname ?: "?", di.dli_sname ? (unsigned long)((char *)ra_ - (char *)di.dli_saddr) : 0UL);
        else ra(&r, " [%p]", ra_);
        fp = (void **)fp[0];
    }
    rflush(&r); busy = 0;
}
static kern_return_t t_destruct(mach_port_t t, mach_port_name_t n, mach_port_delta_t d, mach_port_context_t g) { why("mach_port_destruct", n); return mach_port_destruct(t, n, d, g); }
static kern_return_t t_destroy(mach_port_t t, mach_port_name_t n) { why("mach_port_destroy", n); return mach_port_destroy(t, n); }
static kern_return_t t_modrefs(mach_port_t t, mach_port_name_t n, mach_port_right_t r, mach_port_delta_t d) { if (r == MACH_PORT_RIGHT_RECEIVE && d < 0) why("mach_port_mod_refs(receive)", n); return mach_port_mod_refs(t, n, r, d); }
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *n, *o; } itp4[] = {
    { (const void *)t_destruct, (const void *)mach_port_destruct }, { (const void *)t_destroy, (const void *)mach_port_destroy }, { (const void *)t_modrefs, (const void *)mach_port_mod_refs },
};
__attribute__((constructor)) static void start(void)
{
    t0 = now();
    if (!on()) return;
    atomic_store(&ready, 1);
    lg("start %s pid %d", getprogname(), (int)getpid());
}
