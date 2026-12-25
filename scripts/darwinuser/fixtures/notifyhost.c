/* 10.INIX-734: a notifyd stand-in for lshost's jobs (com.apple.system.notification_center).
 *
 * Apple's notifyd (/usr/sbin/notifyd) runs under lshost and checks its name in, but it only starts serving once launchd's XPC
 * event publisher ("com.apple.notifyd.matching") has sent it the initial barrier (published Libnotify notifyd/notifyd.c:
 * dispatch_mach_connect of the server port happens in XPC_EVENT_PUBLISHER_ACTION_INITIAL_BARRIER). That launchd protocol is
 * private and lshost cannot answer it, so every libnotify client then waits forever on its check-in. diskarbitrationd needs
 * notify_register_mach_port (published DiskArbitration DAMain.c: it exits 70 when that fails), so this program serves the
 * notify_ipc MIG subsystem (1000) as published in Libnotify's notify_ipc.defs and as notify_client.c uses it. Nothing here is
 * read from Apple's binaries.
 *
 *   notifyhost [SERVICE]       checks SERVICE in (default com.apple.system.notification_center) and serves it until killed
 *
 * Registrations are kept per client (its audit pid) and token. A post marks plain and check registrations and sends the
 * registration's token as the message id to its Mach port (notify_register_mach_port, _2 and _3) or to the client's common port
 * (notify_register_dispatch); a signal registration gets kill(pid, sig); a file descriptor registration is accepted and never
 * written. There is no shared memory: register_check answers size -1, so clients ask notify_check here. State values are kept by
 * name. NOTIFYHOST_LOG=1 logs one line per request to stderr. It is also built for the simulator (14.INIX-809 A2), where sim-launch
 * serves it as com.apple.system.notification_center. */
#include <mach/mach.h>
#if __has_include(<servers/bootstrap.h>)
#include <servers/bootstrap.h>
#else
extern mach_port_t bootstrap_port;
extern kern_return_t bootstrap_check_in(mach_port_t, const char *, mach_port_t *);
#endif
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define NOTIFY_IPC_VERSION 3
enum { T_PLAIN, T_CHECK, T_SIGNAL, T_FD, T_PORT, T_COMMON };
struct name { char s[512]; uint64_t id, state; };
struct reg { int used, pid, token, type, sig, flag, suspended; uint64_t nid; mach_port_t port; };
struct client { int pid; mach_port_t common; };
static struct name names[4096]; static int nnames;
static struct reg regs[8192];
static struct client clients[512]; static int nclients;
static int logging;

static uint64_t name_id(const char *s, int create)
{
    for (int i = 0; i < nnames; i++) if (!strcmp(names[i].s, s)) return names[i].id;
    if (!create || nnames == (int)(sizeof names / sizeof *names)) return 0;
    struct name *n = &names[nnames++]; strncpy(n->s, s, sizeof n->s - 1); n->id = (uint64_t)nnames; n->state = 0;
    return n->id;
}
static struct name *name_of(uint64_t id) { return id >= 1 && id <= (uint64_t)nnames ? &names[id - 1] : NULL; }
static struct client *client_of(int pid)
{
    for (int i = 0; i < nclients; i++) if (clients[i].pid == pid) return &clients[i];
    if (nclients == (int)(sizeof clients / sizeof *clients)) return NULL;
    clients[nclients].pid = pid; clients[nclients].common = MACH_PORT_NULL; return &clients[nclients++];
}
static struct reg *reg_find(int pid, int token)
{
    for (int i = 0; i < (int)(sizeof regs / sizeof *regs); i++) if (regs[i].used && regs[i].pid == pid && regs[i].token == token) return &regs[i];
    return NULL;
}
static void reg_drop(struct reg *r)
{
    if (r->port && r->type == T_PORT) mach_port_deallocate(mach_task_self(), r->port);
    memset(r, 0, sizeof *r);
}
static struct reg *reg_new(int pid, int token, const char *name, int type)
{
    struct reg *r = reg_find(pid, token);
    if (r) reg_drop(r);
    for (int i = 0; i < (int)(sizeof regs / sizeof *regs); i++) if (!regs[i].used) {
        r = &regs[i]; r->used = 1; r->pid = pid; r->token = token; r->type = type; r->flag = 1; /* the first check says "posted" */
        r->nid = name_id(name, 1); return r;
    }
    return NULL;
}

static void deliver(mach_port_t port, int token)
{
    mach_msg_header_t h = { 0 };
    h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0); h.msgh_size = sizeof h; h.msgh_remote_port = port; h.msgh_id = token;
    mach_msg(&h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof h, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
}

static void post(uint64_t nid)
{
    for (int i = 0; i < (int)(sizeof regs / sizeof *regs); i++) {
        struct reg *r = &regs[i];
        if (!r->used || r->nid != nid) continue;
        r->flag = 1;
        if (r->suspended) continue;
        if (r->type == T_PORT && r->port) deliver(r->port, r->token);
        else if (r->type == T_COMMON) { struct client *c = client_of(r->pid); if (c && c->common) deliver(c->common, r->token); }
        else if (r->type == T_SIGNAL && r->sig) kill(r->pid, r->sig);
    }
}

/* ---- message layout (MIG, published notify_ipc.defs): header, [body, descriptors,] NDR, arguments ---- */
struct rd { const unsigned char *p, *end; };
static uint32_t r32(struct rd *r) { uint32_t v = 0; if (r->p + 4 <= r->end) memcpy(&v, r->p, 4); r->p += 4; return v; }
static uint64_t r64(struct rd *r) { uint64_t v = 0; if (r->p + 8 <= r->end) memcpy(&v, r->p, 8); r->p += 8; return v; }
static void rname(struct rd *r, char *out, size_t cap) /* c_string[*:512]: offset, count, bytes padded to 4 */
{
    r32(r); uint32_t n = r32(r);
    size_t k = n < cap ? n : cap - 1;
    if (r->p + k > r->end) k = r->p < r->end ? (size_t)(r->end - r->p) : 0;
    memcpy(out, r->p, k); out[k] = 0; r->p += (n + 3) & ~3u;
}

struct out { mach_msg_header_t h; NDR_record_t ndr; uint32_t w[16]; };
static void reply_words(mach_msg_header_t *in, const uint32_t *w, int n) /* RetCode 0 then w */
{
    struct out o; memset(&o, 0, sizeof o);
    o.h.msgh_bits = MACH_MSGH_BITS(MACH_MSGH_BITS_REMOTE(in->msgh_bits), 0); o.h.msgh_remote_port = in->msgh_remote_port;
    o.h.msgh_id = in->msgh_id + 100; o.ndr = NDR_record; o.w[0] = 0; memcpy(o.w + 1, w, (size_t)n * 4);
    o.h.msgh_size = (mach_msg_size_t)(sizeof o.h + sizeof o.ndr + 4 * (1 + n));
    mach_msg(&o.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, o.h.msgh_size, 0, MACH_PORT_NULL, 1000, MACH_PORT_NULL);
}
static void reply_rc(mach_msg_header_t *in, int rc)
{
    struct { mach_msg_header_t h; NDR_record_t ndr; int rc; } o; memset(&o, 0, sizeof o);
    o.h.msgh_bits = MACH_MSGH_BITS(MACH_MSGH_BITS_REMOTE(in->msgh_bits), 0); o.h.msgh_remote_port = in->msgh_remote_port;
    o.h.msgh_id = in->msgh_id + 100; o.ndr = NDR_record; o.rc = rc; o.h.msgh_size = sizeof o;
    mach_msg(&o.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof o, 0, MACH_PORT_NULL, 1000, MACH_PORT_NULL);
}
static void reply_port(mach_msg_header_t *in, mach_port_t port, uint32_t status) /* out status, out port (move receive) */
{
    struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t d; NDR_record_t ndr; uint32_t status; } o; memset(&o, 0, sizeof o);
    o.h.msgh_bits = MACH_MSGH_BITS(MACH_MSGH_BITS_REMOTE(in->msgh_bits), 0) | MACH_MSGH_BITS_COMPLEX; o.h.msgh_remote_port = in->msgh_remote_port;
    o.h.msgh_id = in->msgh_id + 100; o.b.msgh_descriptor_count = 1;
    o.d.name = port; o.d.disposition = MACH_MSG_TYPE_MOVE_RECEIVE; o.d.type = MACH_MSG_PORT_DESCRIPTOR;
    o.ndr = NDR_record; o.status = status; o.h.msgh_size = sizeof o;
    mach_msg(&o.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof o, 0, MACH_PORT_NULL, 1000, MACH_PORT_NULL);
}
static mach_port_t new_port(mach_port_t *send) /* a receive right for the client; this program keeps a send right */
{
    mach_port_t p = MACH_PORT_NULL;
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p);
    mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND);
    *send = p; return p;
}

static void serve(mach_msg_header_t *h, int pid)
{
    int id = h->msgh_id; char name[512] = ""; uint32_t w[8]; int complex = (h->msgh_bits & MACH_MSGH_BITS_COMPLEX) != 0;
    struct rd r = { (const unsigned char *)h + sizeof *h, (const unsigned char *)h + h->msgh_size };
    mach_port_t port = MACH_PORT_NULL;
    if (complex) { /* one port descriptor */
        uint32_t n = r32(&r);
        for (uint32_t i = 0; i < n; i++) { mach_msg_port_descriptor_t d; memcpy(&d, r.p, sizeof d); r.p += sizeof d; if (!i) port = d.name; }
    }
    r.p += sizeof(NDR_record_t);
    if (logging) fprintf(stderr, "notifyhost: id %d from pid %d\n", id, pid);
    switch (id) {
    case 1023: case 1028: /* checkin, filtered checkin -> version, server pid, status */
        w[0] = NOTIFY_IPC_VERSION; w[1] = (uint32_t)getpid(); w[2] = 0; reply_words(h, w, 3); return;
    case 1002: { /* check(token) -> check, status */
        int t = (int)r32(&r); struct reg *g = reg_find(pid, t);
        w[0] = g ? (uint32_t)g->flag : 0; w[1] = g ? 0 : 2; if (g) g->flag = 0; reply_words(h, w, 2); return;
    }
    case 1003: case 1018: { /* get_state(token) -> state, status; get_state_3(token) -> state, nid, status */
        int t = (int)r32(&r); struct reg *g = reg_find(pid, t); struct name *n = g ? name_of(g->nid) : NULL;
        uint64_t s = n ? n->state : 0, nid = g ? g->nid : 0;
        memcpy(w, &s, 8);
        if (id == 1003) { w[2] = g ? 0 : 2; reply_words(h, w, 3); }
        else { memcpy(w + 2, &nid, 8); w[4] = g ? 0 : 2; reply_words(h, w, 5); }
        return;
    }
    case 1004: case 1005: { /* suspend, resume (token) -> status */
        int t = (int)r32(&r); struct reg *g = reg_find(pid, t);
        if (g) { g->suspended = id == 1004; if (id == 1005 && g->flag) { /* deliver a post that came while suspended */ } }
        w[0] = g ? 0 : 2; reply_words(h, w, 1); return;
    }
    case 1006: case 1007: return; /* suspend_pid, resume_pid */
    case 1008: { /* post_2(name, claim_root_access) -> name_id, status */
        rname(&r, name, sizeof name); uint64_t nid = name_id(name, 1); post(nid);
        memcpy(w, &nid, 8); w[2] = 0; reply_words(h, w, 3); return;
    }
    case 1009: post(r64(&r)); return; /* post_3(name_id, claim) */
    case 1010: case 1029: rname(&r, name, sizeof name); post(name_id(name, 1)); return; /* post_4, filtered post */
    case 1011: case 1012: case 1013: case 1026: { /* register_plain_2, register_check_2, register_signal_2, register_common_port */
        rname(&r, name, sizeof name); int t = (int)r32(&r);
        int type = id == 1011 ? T_PLAIN : id == 1012 ? T_CHECK : id == 1013 ? T_SIGNAL : T_COMMON;
        struct reg *g = reg_new(pid, t, name, type);
        if (g && type == T_SIGNAL) g->sig = (int)r32(&r);
        if (id == 1012) { /* -> size, slot, name_id, status: no shared memory (size -1) */
            uint64_t nid = g ? g->nid : 0; w[0] = (uint32_t)-1; w[1] = (uint32_t)-1; memcpy(w + 2, &nid, 8); w[4] = g ? 0 : 1000000; reply_words(h, w, 5);
        }
        return;
    }
    case 1014: case 1015: { /* register_file_descriptor_2(name, token, fileport), register_mach_port_2(name, token, port) */
        rname(&r, name, sizeof name); int t = (int)r32(&r);
        struct reg *g = reg_new(pid, t, name, id == 1015 ? T_PORT : T_FD);
        if (g && id == 1015) g->port = port; else if (port) mach_port_deallocate(mach_task_self(), port);
        return;
    }
    case 1016: { int t = (int)r32(&r); struct reg *g = reg_find(pid, t); if (g) reg_drop(g); return; } /* cancel_2(token) */
    case 1017: { /* get_state_2(name_id) -> state, status */
        struct name *n = name_of(r64(&r)); uint64_t s = n ? n->state : 0;
        memcpy(w, &s, 8); w[2] = n ? 0 : 1; reply_words(h, w, 3); return;
    }
    case 1019: case 1031: { uint64_t nid = r64(&r), s = r64(&r); struct name *n = name_of(nid); if (n) n->state = s; return; } /* set_state_2 */
    case 1020: case 1032: { /* set_state_3(token, state, claim) -> nid, status */
        int t = (int)r32(&r); uint64_t s = r64(&r); struct reg *g = reg_find(pid, t); struct name *n = g ? name_of(g->nid) : NULL;
        if (n) n->state = s;
        uint64_t nid = g ? g->nid : 0; memcpy(w, &nid, 8); w[2] = g ? 0 : 2; reply_words(h, w, 3); return;
    }
    case 1021: return; /* monitor_file_2: no file is watched */
    case 1025: { /* generate_common_port -> status, port */
        struct client *c = client_of(pid); mach_port_t send, p = new_port(&send);
        if (c) { if (c->common) mach_port_deallocate(mach_task_self(), c->common); c->common = send; }
        reply_port(h, p, 0); return;
    }
    case 1027: { /* register_mach_port_3(name, token) -> status, port */
        rname(&r, name, sizeof name); int t = (int)r32(&r);
        mach_port_t send, p = new_port(&send); struct reg *g = reg_new(pid, t, name, T_PORT);
        if (g) g->port = send;
        reply_port(h, p, 0); return;
    }
    default: /* regenerate, dump and the filtered routines this stand-in does not serve */
        if (port) mach_port_deallocate(mach_task_self(), port);
        if (MACH_MSGH_BITS_REMOTE(h->msgh_bits)) reply_rc(h, MIG_BAD_ID);
        return;
    }
}

int main(int argc, char **argv)
{
    const char *svc = argc > 1 ? argv[1] : "com.apple.system.notification_center";
    logging = getenv("NOTIFYHOST_LOG") != NULL;
    mach_port_t sp = MACH_PORT_NULL;
    kern_return_t kr = bootstrap_check_in(bootstrap_port, svc, &sp);
    if (kr != KERN_SUCCESS) { fprintf(stderr, "notifyhost: bootstrap_check_in %s: %d\n", svc, kr); return 1; }
    signal(SIGPIPE, SIG_IGN);
    for (;;) {
        union { mach_msg_header_t h; unsigned char b[8192]; } m;
        kr = mach_msg(&m.h, MACH_RCV_MSG | MACH_RCV_TRAILER_TYPE(MACH_MSG_TRAILER_FORMAT_0) | MACH_RCV_TRAILER_ELEMENTS(MACH_RCV_TRAILER_AUDIT),
                      0, sizeof m, sp, 0, MACH_PORT_NULL);
        if (kr != KERN_SUCCESS) { if (kr == MACH_RCV_TOO_LARGE) continue; fprintf(stderr, "notifyhost: receive: %d\n", kr); return 1; }
        mach_msg_audit_trailer_t *t = (mach_msg_audit_trailer_t *)(m.b + ((m.h.msgh_size + 3) & ~3u));
        int pid = (int)t->msgh_audit.val[5];
        serve(&m.h, pid);
    }
}
