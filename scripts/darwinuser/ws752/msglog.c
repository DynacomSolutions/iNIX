// 10.INIX-752: Mach message log for OUR OWN probe process (inserted with DYLD_INSERT_LIBRARIES into wsprobe only; no Apple process is touched).
// Records what the unchanged SkyLight client sends and what the WindowServer answers, as the black-box source for the protocol stand-in:
// bootstrap look-ups (name -> port) and every mach_msg / mach_msg_overwrite / mach_msg2_internal (send header, id, size, first bytes;
// received message the same), with the descriptors of complex messages: port name and disposition, out-of-line address, size and first bytes.
// mach_msg2_internal and its packed arguments are from xnu's published source (libsyscall/mach/mach_msg.c, osfmk/mach/message.h).
// Output: WS752_LOG (default stderr), one line per event, "msglog:" prefix.
// WS752_SHMEM=1 (14.INIX-892): the memory entries that the reply 32139 (WindowServer routine 32039, the event system's shared memory) hands to the probe are
// mapped read-only once into the probe's own address space and logged: the size of each entry, and the bytes of its non-zero runs. It is data that the
// WindowServer wrote into memory it shared with our own process, not an Apple binary. The probe's own mapping of the entry is not touched.
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <servers/bootstrap.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <pthread.h>
#include <unistd.h>
#include <time.h>
static FILE *lf; static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static int full; // WS752_FULL=1 (14.INIX-820, W4): bodies of every message in full (up to 64 KB), and the real size of a vector send of mach_msg2_internal
static size_t cap = 512; // message bodies; out-of-line data is logged whole up to 64 KB
static void hex(const char *tag, const void *p, size_t n) {
    if (!lf) { full = getenv("WS752_FULL") != NULL; if (full) cap = 65536; const char *e = getenv("WS752_LOG"); lf = e ? fopen(e, "a") : stderr; if (!lf) lf = stderr; }
    const unsigned char *b = p; size_t m = n > cap ? cap : n;
    // One write(2) per line (14.INIX-820 W3): a child process of the probe writes to the same file, and a line that is written in pieces interleaves with its lines.
    char *line = malloc(strlen(tag) + 64 + m * 3);
    if (!line) return;
    int o = sprintf(line, "msglog: %s bytes %zu:", tag, n);
    for (size_t i = 0; i < m; i++) o += sprintf(line + o, "%s%02x", i % 4 ? "" : " ", b[i]);
    o += sprintf(line + o, "%s\n", m < n ? " ..." : "");
    fflush(lf); write(fileno(lf), line, (size_t)o); free(line);
}
// Complex message: mach_msg_body_t after the header, then descriptors. Every descriptor type has its type byte at offset 11 (osfmk/mach/message.h).
static int shmem_on(void) { static int v = -1; if (v < 0) v = getenv("WS752_SHMEM") != NULL; return v; }
static void shmem(mach_port_t p, unsigned i) {
    // the entry's size: the largest power of two that maps, then a search in 16 KiB steps (a map that is larger than the entry fails)
    mach_vm_address_t a = 0; mach_vm_size_t lo = 0, hi = 0, step;
    for (step = 0x4000; step <= (1ull << 30); step <<= 1) {
        a = 0; if (mach_vm_map(mach_task_self(), &a, step, 0, VM_FLAGS_ANYWHERE, p, 0, 0, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE)) { hi = step; break; }
        mach_vm_deallocate(mach_task_self(), a, step); lo = step;
    }
    if (!lo) { fprintf(lf, "msglog:   shmem %u: the first 16 KiB do not map\n", i); return; }
    if (!hi) hi = lo << 1;
    while (hi - lo > 0x4000) {
        mach_vm_size_t mid = lo + ((hi - lo) / 2 & ~0x3fffull); if (mid == lo) break;
        a = 0; if (mach_vm_map(mach_task_self(), &a, mid, 0, VM_FLAGS_ANYWHERE, p, 0, 0, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE)) hi = mid; else { mach_vm_deallocate(mach_task_self(), a, mid); lo = mid; }
    }
    a = 0; if (mach_vm_map(mach_task_self(), &a, lo, 0, VM_FLAGS_ANYWHERE, p, 0, 0, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE)) { fprintf(lf, "msglog:   shmem %u: map failed\n", i); return; }
    const unsigned char *b = (const void *)a; size_t nz = 0, runs = 0;
    for (size_t k = 0; k < lo; k++) nz += b[k] != 0;
    fprintf(lf, "msglog:   shmem %u size %llu non-zero bytes %zu\n", i, (unsigned long long)lo, nz);
    // a run is a stretch of 16-byte blocks with a non-zero byte, up to 32 runs, each logged with its first 128 bytes
    for (size_t k = 0; k < lo && runs < 32; ) {
        int z = 1; for (size_t j = 0; j < 16 && k + j < lo; j++) if (b[k + j]) z = 0;
        if (z) { k += 16; continue; }
        size_t e = k + 16; for (;;) { int zz = 1; for (size_t j = 0; j < 16 && e + j < lo; j++) if (b[e + j]) zz = 0; if (zz || e >= lo) break; e += 16; }
        char t[96]; snprintf(t, sizeof t, "  shmem %u run %zu offset %zu length %zu", i, runs, k, e - k);
        size_t save = cap; cap = 128; hex(t, b + k, e - k); cap = save; runs++; k = e;
    }
    mach_vm_deallocate(mach_task_self(), a, lo);
}
// WS899_PAGES=1 (10.INIX-899): the memory entries that the reply 34106 (routine 34006: the display state, the hardware displays and the virtual displays) hands to the
// probe are mapped read-only in the probe's own address space. A thread of the probe looks at them every 2 ms and logs each 32-bit word that changed
// ("msglog: page I offset O: OLD -> NEW", I is the descriptor index) between two logged messages, in the order of the message log. It is data that the WindowServer
// wrote into memory it shared with our own process. The probe's own mapping is not touched.
#define NPG 4
static struct { const unsigned *b, *snap; size_t n; int on; } pg[NPG];
static int pages_on(void) { static int v = -1; if (v < 0) v = getenv("WS899_PAGES") != NULL; return v; }
static void *pages_thread(void *x) {
    (void)x;
    for (;;) {
        struct timespec ts = { 0, 2000000 }; nanosleep(&ts, NULL);
        pthread_mutex_lock(&mu);
        for (int i = 0; i < NPG; i++) if (pg[i].on) for (size_t k = 0; k < pg[i].n / 4; k++) if (pg[i].b[k] != pg[i].snap[k]) {
            fprintf(lf, "msglog: page %d offset %zu: %08x -> %08x\n", i, k * 4, pg[i].snap[k], pg[i].b[k]); fflush(lf);
            ((unsigned *)pg[i].snap)[k] = pg[i].b[k];
        }
        pthread_mutex_unlock(&mu);
    }
    return NULL;
}
static void page_watch(mach_port_t p, unsigned i) {
    if (i >= NPG) return;
    mach_vm_address_t a = 0; mach_vm_size_t lo = 0, hi = 0, step;
    for (step = 0x4000; step <= (1ull << 24); step <<= 1) {
        a = 0; if (mach_vm_map(mach_task_self(), &a, step, 0, VM_FLAGS_ANYWHERE, p, 0, 0, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE)) { hi = step; break; }
        mach_vm_deallocate(mach_task_self(), a, step); lo = step;
    }
    if (!lo) { fprintf(lf, "msglog:   page %u: the first 16 KiB do not map\n", i); return; }
    if (!hi) hi = lo << 1;
    while (hi - lo > 0x4000) {
        mach_vm_size_t mid = lo + ((hi - lo) / 2 & ~0x3fffull); if (mid == lo) break;
        a = 0; if (mach_vm_map(mach_task_self(), &a, mid, 0, VM_FLAGS_ANYWHERE, p, 0, 0, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE)) hi = mid; else { mach_vm_deallocate(mach_task_self(), a, mid); lo = mid; }
    }
    a = 0; if (mach_vm_map(mach_task_self(), &a, lo, 0, VM_FLAGS_ANYWHERE, p, 0, 0, VM_PROT_READ, VM_PROT_READ, VM_INHERIT_NONE)) { fprintf(lf, "msglog:   page %u: map failed\n", i); return; }
    unsigned *snap = malloc(lo); if (!snap) return;
    memcpy(snap, (const void *)a, lo);
    size_t nz = 0; for (size_t k = 0; k < lo / 4; k++) nz += snap[k] != 0;
    fprintf(lf, "msglog:   page %u size %llu non-zero words %zu\n", i, (unsigned long long)lo, nz);
    for (size_t k = 0; k < lo / 4; k++) if (snap[k]) fprintf(lf, "msglog: page %u offset %zu: 00000000 -> %08x\n", i, k * 4, snap[k]);
    pg[i].b = (const void *)a; pg[i].snap = snap; pg[i].n = lo; pg[i].on = 1;
    static int started; if (!started) { started = 1; pthread_t t; pthread_create(&t, NULL, pages_thread, NULL); pthread_detach(t); }
}
static void descs(mach_msg_header_t *h, size_t size) {
    if (!(h->msgh_bits & MACH_MSGH_BITS_COMPLEX) || size < sizeof *h + 4) return;
    unsigned char *p = (unsigned char *)(h + 1), *e = (unsigned char *)h + size; unsigned n = *(uint32_t *)p; p += 4;
    for (unsigned i = 0; i < n && i < 64 && p + 12 <= e; i++) {
        unsigned ty = p[11]; char t[160];
        if (ty == MACH_MSG_PORT_DESCRIPTOR) {
            mach_msg_port_descriptor_t *d = (void *)p;
            fprintf(lf, "msglog:   desc %u port 0x%x disposition %u\n", i, d->name, d->disposition);
            if (shmem_on() && h->msgh_id == 32139) shmem(d->name, i);
            if (pages_on() && h->msgh_id == 34106) page_watch(d->name, i);
            p += sizeof *d;
        } else if (ty == MACH_MSG_OOL_DESCRIPTOR || ty == MACH_MSG_OOL_VOLATILE_DESCRIPTOR) {
            mach_msg_ool_descriptor_t *d = (void *)p;
            snprintf(t, sizeof t, "  desc %u ool type %u copy %u dealloc %u addr %p", i, ty, d->copy, d->deallocate, d->address);
            if (d->address && d->size) { cap = 65536; hex(t, d->address, d->size); cap = full ? 65536 : 512; } else fprintf(lf, "msglog: %s bytes %u\n", t, d->size);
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
    char t[200]; snprintf(t, sizeof t, "%s id %d bits 0x%x remote 0x%x local 0x%x voucher 0x%x", dir, h->msgh_id, h->msgh_bits, h->msgh_remote_port,
                          h->msgh_local_port, h->msgh_voucher_port);
    hex(t, h, size); descs(h, size);
}
static mach_msg_return_t my_mach_msg(mach_msg_header_t *m, mach_msg_option_t o, mach_msg_size_t ss, mach_msg_size_t rs, mach_port_name_t rn,
                                     mach_msg_timeout_t to, mach_port_name_t n) {
    pthread_mutex_lock(&mu); if (o & MACH_SEND_MSG) hdr("send", m, ss); pthread_mutex_unlock(&mu);
    mach_msg_return_t r = mach_msg(m, o, ss, rs, rn, to, n);
    pthread_mutex_lock(&mu);
    if ((o & MACH_RCV_MSG) && r == MACH_MSG_SUCCESS) hdr("recv", m, m->msgh_size); else if (r) fprintf(lf ? lf : stderr, "msglog: ret 0x%x\n", r);
    pthread_mutex_unlock(&mu); return r;
}
static mach_msg_return_t my_overwrite(mach_msg_header_t *m, mach_msg_option_t o, mach_msg_size_t ss, mach_msg_size_t rs, mach_port_name_t rn,
                                      mach_msg_timeout_t to, mach_port_name_t n, mach_msg_header_t *rm, mach_msg_size_t rl) {
    pthread_mutex_lock(&mu); if (o & MACH_SEND_MSG) hdr("send/ow", m, ss); pthread_mutex_unlock(&mu);
    mach_msg_return_t r = mach_msg_overwrite(m, o, ss, rs, rn, to, n, rm, rl);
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
    mach_msg_header_t *m = data, *r = data;
    if (o & WS_MACH64_MSG_VECTOR) { uint64_t *v = data; m = (void *)v[0]; r = v[1] ? (void *)v[1] : (void *)v[0]; }
    if (o & WS_MACH64_SEND_MSG) {
        pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
        char t[200]; snprintf(t, sizeof t, "send2 id %d bits 0x%x remote 0x%x local 0x%x voucher 0x%x", (int)(vi >> 32), (unsigned)bs,
                              (unsigned)rl, (unsigned)(rl >> 32), (unsigned)vi);
        mach_msg_size_t ss = (mach_msg_size_t)(bs >> 32);
        // a vector message's size is msgv_send_size of element 0 (mach_msg_vector_t, osfmk/mach/message.h); the packed word is not it
        if (full && (o & WS_MACH64_MSG_VECTOR)) { uint64_t *v = data; if ((uint32_t)v[2]) ss = (uint32_t)v[2]; }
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
    kern_return_t r = bootstrap_look_up(bp, name, sp);
    pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
    fprintf(lf, "msglog: look-up \"%s\" -> kr %d port 0x%x\n", name, r, r ? 0 : *sp); fflush(lf); pthread_mutex_unlock(&mu); return r;
}
extern kern_return_t bootstrap_look_up2(mach_port_t, const char *, mach_port_t *, pid_t, uint64_t);
static kern_return_t my_look_up2(mach_port_t bp, const char *name, mach_port_t *sp, pid_t pid, uint64_t fl) {
    kern_return_t r = bootstrap_look_up2(bp, name, sp, pid, fl);
    pthread_mutex_lock(&mu); if (!lf) hex("init", "", 0);
    fprintf(lf, "msglog: look-up2 \"%s\" flags 0x%llx -> kr %d port 0x%x\n", name, (unsigned long long)fl, r, r ? 0 : *sp); fflush(lf); pthread_mutex_unlock(&mu); return r;
}
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *r, *o; } ip[] = {
    { (const void *)my_mach_msg, (const void *)mach_msg }, { (const void *)my_overwrite, (const void *)mach_msg_overwrite },
    { (const void *)my_msg2, (const void *)mach_msg2_internal },
    { (const void *)my_look_up, (const void *)bootstrap_look_up }, { (const void *)my_look_up2, (const void *)bootstrap_look_up2 },
};
