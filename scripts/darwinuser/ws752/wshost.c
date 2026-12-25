/* 14.INIX-820 (W2 of 10.INIX-752): a black-box WindowServer protocol stand-in for dxrun. A macOS (arm64) program, run under dxrun and machbroker
 * as lshost is, that answers what Apple's unchanged SkyLight and CoreGraphics client sends. It is the bootstrap server of its client, as lshost
 * is (same libxpc look-up replies, DXRUN_LAUNCHD gives its messages launchd's audit identity), and the WindowServer itself: the service
 * com.apple.windowserver.active is a port it owns, and the connection ports it hands out are ports of its own. Every request on those ports is
 * answered from one display model.
 *   wshost [NAME=VALUE...] CLIENT [ARG...]
 * It starts CLIENT with its bootstrap port (the NAME=VALUE words are CLIENT's environment only), serves until CLIENT exits, and exits with
 * CLIENT's status. Log lines go to stderr with the "wshost:" prefix.
 *
 * Evidence: our own probe's messages (docs/research/artifacts/inix-752/mac-43583634466-wsprobe-msglog.txt, scripts/darwinuser/ws752/
 * msglog.c, no Apple code looked at). Message layout: a MIG request is the 24-byte header, an NDR record (8 bytes), then its arguments; a reply
 * has the id + 100 and carries port and out-of-line descriptors. Answered in W2:
 *   29010 {}              -> the connection port (a port descriptor, nothing else)
 *   29000 {}              -> the connection port, NDR, {0x258, 0, 1}
 *   29016 {...}           -> the session dictionary (binary plist, out-of-line), NDR, its size
 *   32006 {}              -> 2 memory entries (the event scoreboard and the event source memory)
 *   34006 {}              -> 3 memory entries (display state, hardware displays, virtual displays)
 *   34004 {n, 0}          -> the null port (the display's IO service port is 0 on the Mac VM)
 *   34003 {gen, 0}        -> the display record (out-of-line) when gen differs from the model's, else an empty out-of-line area
 * Answered in W3 (transactions; the capture is the app-only change and revert, the child's session change and the session revert):
 *   32000 {port, port}    -> the connection's request port, a memory entry (the packages session memory), and the connection word
 *   30378 {types}         -> {0}                 (the client's list of notification types: accepted, nothing is pushed)
 *   30553 {}              -> {0, 0}
 *   30456 {}              -> the HID device dictionary (binary plist, out-of-line, as captured)
 *   33009 {scope, n, n records of 7 words {display, kind, ...}} -> {0, changed}   (CGCompleteDisplayConfiguration: scope 0 app only, 1 session;
 *                         kind 0 is a mode (its IO id), kind 1 an origin (0, 0 only); changed is 0 for a transaction that changes nothing)
 *   30117 {}              -> the display notification log (out-of-line, empty when nothing is new for this connection)
 *   30213 {seq}           -> nothing (the client's acknowledgement carries no reply port)
 * Answered in W4 (the events phase of the capture, no posting): 29000 on the service port (the process's own connection port), 32039 {1} -> 2 memory
 * entries and {0}; and on the request port 30119 -> {-50}, 30379 {n, n words} -> {0}, 30272 -> {0, 1}, 30270 -> {0, 0}, 30283 (84 bytes, the process
 * name) -> {0}. The client sends 30283 only after a LaunchServices check-in returns an application serial number (14.INIX-892, O4 in
 * docs/research/inix-752-windowserver.md): the check-in goes to Apple's own lsd and coreservicesd (below), and 30283 follows.
 * Answered in 14.INIX-892: the look-ups that wshost does not own (com.apple.coreservices.launchservicesd, com.apple.lsd.*, com.apple.CoreServices.coreservicesd)
 * go on to its own bootstrap port when it was started by lshost with those daemons as jobs (ws752_linux.sh, lsjobs.py): up_lookup asks lshost and hands the client the
 * port it gets. The client then talks to the daemons directly. wshost writes none of their replies. The first memory entry of 32039 holds the Mac's page
 * (make_ports, records 45118817409 and 45119536050): without the words at byte 396 and 960 the client asks 32039 again, three times in the events phase where the Mac asks once.
 * Answered in W5 (the virtual-display phase of the capture, docs/research/artifacts/inix-752/mac-44984664586-wsprobe-msglog.txt): the service
 * com.apple.VirtualDisplay is a second port of ours, checked in like the WindowServer's. On it, 1000 {the descriptor archive (out-of-line, an
 * NSKeyedArchiver plist of 1111 bytes in the capture), the client's port} -> a new display port and {the display ID}; on that port, 2000 {the settings
 * archive (out-of-line, 858 bytes)} -> {0}. The release sends no message: the client drops its send right (a no-senders notification on the display port, 10.INIX-899) and
 * its own port dies with its process (a dead name, the way of W5), which the main loop sees (the log line "virtual display N released"). IDs count up from 2 and are not reused, as the Mac's (2 in its first run,
 * 3 in its next): WSHOST_IDFILE names a file that keeps the next ID between runs of wshost, as the WindowServer keeps it between clients.
 * 10.INIX-899, the join (Mac runs 45266771328 to 45276807983, an Aqua and a Background session): the display joins the online and active lists, with a second block of
 * 2003 bytes in the display record (the first block, 2039 bytes, then one block for each joined display), unless the process has itself completed a transaction that changed a display
 * before. Its mode list is empty and an origin change on it moves nothing. The first run of W5 (44984664586) was such a process, and so the lines of that capture show no join. The
 * release is the client's drop of its last send right to the display port (a no-senders notification, see vd_poll); the record's counters move with the join and the release.
 * The launchd routine 0xcc registers "com.apple.tsm.portname": answered with an empty dictionary, as the capture.
 * 14.INIX-821, step 2 (window creation; Mac run 46064841824, docs/research/artifacts/inix-821/mac-46064841824-window-msglog.txt): 30263 (NSWindow's new window: a port and the window
 * number, the connection word) and the routines AppKit sends after it (hit test 30404, the window's level, tags, frame and display look-ups, the activation data 30577, ...). The window is a
 * number and a port in a table: nothing is drawn. Each reply is the captured bytes, with the words that depend on the client taken from its request. Sizes are checked before any word is read.
 * mo-734w4v (input events): 32025 on a connection port is CGEventPost: {1, 0, 0, 0, the size of the entry} and one event entry (wstxn.h). wshost finds the window under the pointer (a key event:
 * the front window of the active app), fills in the words that the WindowServer owns, keeps the entry for the owner of the window and wakes that client. The client then reads the entry with 30117,
 * as it reads the activation event. Our own probe's message gives the layout. No Mac capture holds this routine: the reply {0} is MIG's plain success, and the window rules below are the public
 * behaviour of the WindowServer (a drag and a button release go to the window of the button press).
 * Any other routine is logged and answered with a MIG error (MIG_BAD_ID), so the client sees a failed call and carries on.
 * The display record (routine 34003) is built from the model below: the fields that vary between the 13 modes of the capture are patched into
 * the captured bytes (wsdata.h). A transaction (33009) changes the model: app-only scope for the one connection, session scope for all. Every
 * completed transaction (n of them) moves the record's two generation words to 9 + 4n and 9 + 5n (the capture: 9/9, 0xd/0xe, 0x11/0x13, 0x15/0x18,
 * 0x19/0x1d). The client learns of a change by asking the log (30117) when it completes its own transaction, and not by a push: the callbacks
 * (flags 0x1, then 0x1008) run in the client, after 30117 and 34003 (docs/research/inix-752-windowserver.md, W1 and W3 results). */
#include <errno.h>
#include <limits.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include "wsdata.h"
#include "wstxn.h"

extern char **environ;
static mach_port_t g_boot, g_set;
static mach_port_t g_up;   /* 14.INIX-892: the bootstrap port wshost itself was started with: a real launchd stand-in (lshost) when there is one, else the null port */
#define VD_NAME "com.apple.VirtualDisplay"
#define CA_NAME "com.apple.CARenderServer"

#define ROUTINE_LOOKUP 0x40000324
#define ROUTINE_LOOKUP_DOMAIN 0x400000cf
#define ROUTINE_REGISTER 0x400000cc  /* W4: {handle, flags, name, type 7, port, domain-port} with the client's port and the bootstrap port: the TSM port name of the events phase */
#define ROUTINE_SELF_GET 0x4000012d  /* {handle, outgsk: "self", type, get, domain-port}: launchd answers {"out": "Background"} here (msglog capture) */
#define REPLY_ID 0x20000000
#define WS_NAME "com.apple.windowserver.active"
#define MIG_BAD_ID_RC (-303)

/* ---- the display model (from the Mac capture, run 43582146560: one 1920x1200 display, 13 modes) ---- */
struct wmode { unsigned w, h, io, word3, ioflags, a, b; };   /* word3: the capture's mode flag word; a, b: two per-size words (about w and h over the panel size) */
static const struct wmode ws_modes[13] = {
    { 800, 500, 0, 1, 3, 0x21, 0x21 },   { 800, 600, 1, 1, 3, 0x21, 0x27 },   { 960, 600, 2, 1, 3, 0x27, 0x27 },
    { 1024, 640, 3, 1, 3, 0x2a, 0x2a },  { 1024, 768, 4, 1, 3, 0x2a, 0x32 },  { 1280, 800, 5, 1, 3, 0x34, 0x34 },
    { 1280, 960, 6, 1, 3, 0x34, 0x3f },  { 1344, 840, 7, 1, 3, 0x37, 0x37 },  { 1344, 1008, 8, 1, 3, 0x37, 0x42 },
    { 1600, 1000, 9, 1, 3, 0x42, 0x41 }, { 1600, 1200, 10, 1, 3, 0x42, 0x4e }, { 1920, 1200, 11, 0x2000007, 0x2000007, 0x4f, 0x4e },
    { 640, 480, 12, 0x40000000, 1, 0x1a, 0x1f },   /* 640x480 is not usable for the desktop */
};
static struct {
    unsigned id, w, h, serial, current, gen, gen2;
    unsigned char uuid[16];
} ws_display = { 1, 1920, 1200, 0x12345678, 11, 9, 9,
                 { 0x89, 0xe2, 0xe2, 0x32, 0xd0, 0x3d, 0x43, 0xa9, 0xa0, 0x7b, 0x50, 0xb1, 0x84, 0xa6, 0x03, 0x75 } };

/* a display change: g_n transactions are complete; g_mode is the session's mode (an IO mode ID, equal to the index) */
static unsigned g_n;
static int g_mode = 11;
/* 10.INIX-899: what the virtual displays add to the record's three counters (the words at byte 4, 12 and 16): the join adds 9, 7 and 2, the release of a joined display adds 6, 6 and 2
 * (Mac run 45276799905: 9 and 9 and 3, then 0x12, 0x10 and 5 with the display, then 0x18, 0x16 and 7 after its release). g_nj: the joined displays alive now. */
static unsigned g_x1, g_x2, g_x4, g_nj;
struct vdisp;
static struct vdisp *vd_joined(unsigned k);
static unsigned vd_joined_id(unsigned k);
#define GEN1() (9 + 4 * g_n + g_x1)
#define HDR_BYTES 256
#define MODE_BYTES 132
/* the display's record for MODE (an index into ws_modes) after g_n transactions */
static unsigned display_record(unsigned char *out, int mode)
{
    unsigned *h = (unsigned *)out;
    ws_display.gen = GEN1(); ws_display.gen2 = 9 + 5 * g_n + g_x2;
    ws_display.current = (unsigned)mode; ws_display.w = ws_modes[mode].w; ws_display.h = ws_modes[mode].h;
    memcpy(out, ws_hdr, HDR_BYTES);
    h[1] = ws_display.gen; h[3] = ws_display.gen2; h[4] += g_x4; h[8] += g_nj; h[23] = ws_display.serial;
    memcpy(out + 96, ws_display.uuid, 16);
    static const int dbl[3] = { 32, 40, 48 };   /* the display's size as two doubles, three times (bounds and sizes) */
    for (int i = 0; i < 3; i++) {
        double w = ws_display.w, hh = ws_display.h;
        memcpy(out + dbl[i] * 4, &w, 8); memcpy(out + dbl[i] * 4 + 8, &hh, 8);
    }
    unsigned n = HDR_BYTES;
    for (int i = 0; i < 13; i++, n += MODE_BYTES) {
        const struct wmode *m = &ws_modes[i];
        unsigned *r = (unsigned *)(out + n);
        memcpy(r, ws_mode0, MODE_BYTES);
        r[1] = (unsigned)i; r[2] = m->io; r[3] = m->word3; r[4] = m->ioflags;
        r[6] = m->w; r[7] = m->h; r[8] = m->w; r[9] = m->h; r[10] = m->w * 4; r[11] = m->a; r[12] = m->b;
    }
    memcpy(out + n, ws_tail, sizeof ws_tail);
    memcpy(out + n, &ws_display.current, 4);
    n += (unsigned)sizeof ws_tail;
    for (unsigned k = 0; k < g_nj; k++) {   /* 10.INIX-899: one block for each virtual display in the online list */
        memcpy(out + n, ws_vd, sizeof ws_vd);
        unsigned id = vd_joined_id(k); memcpy(out + n + 4, &id, 4);
        n += (unsigned)sizeof ws_vd;
    }
    return n;
}

/* ---- the XPC wire dictionary, as lshost writes and reads it ---- */
static char g_magic[4] = { 'C', 'P', 'X', '@' };
static const char *dict_string(const unsigned char *d, unsigned n, const char *key)
{
    if (n < 20 || (memcmp(d, "CPX@", 4) && memcmp(d, "?cpx", 4)) || *(const unsigned *)(d + 8) != 0xf000) return NULL;
    memcpy(g_magic, d, 4);
    unsigned cnt = *(const unsigned *)(d + 16), o = 20;
    for (unsigned i = 0; i < cnt && o < n; i++) {
        const char *k = (const char *)d + o; size_t kl = strnlen(k, n - o); o += (kl + 4) & ~3u;
        if (o + 4 > n) return NULL;
        unsigned t = *(const unsigned *)(d + o); o += 4;
        if (t == 0x9000) { unsigned sl = *(const unsigned *)(d + o); if (!strcmp(k, key)) return (const char *)d + o + 4; o += 4 + ((sl + 3) & ~3u); }
        else if (t == 0x2000) o += 4;
        else if (t == 0x3000 || t == 0x4000 || t == 0x5000 || t == 0x7000) o += 8;
        else if (t == 0xa000) o += 16;
        else if (t == 0xd000 || t == 0x15000) ;
        else return NULL;
    }
    return NULL;
}
struct wbuf { unsigned char b[1024]; unsigned n; };
static void w32(struct wbuf *w, unsigned v) { memcpy(w->b + w->n, &v, 4); w->n += 4; }
static void w64(struct wbuf *w, unsigned long long v) { memcpy(w->b + w->n, &v, 8); w->n += 8; }
static void wkey(struct wbuf *w, const char *k) { size_t l = strlen(k) + 1; memcpy(w->b + w->n, k, l); w->n += (unsigned)l; while (w->n & 3) w->b[w->n++] = 0; }
static void wstr(struct wbuf *w, const char *s) { size_t l = strlen(s) + 1; w32(w, 0x9000); w32(w, (unsigned)l); memcpy(w->b + w->n, s, l); w->n += (unsigned)l; while (w->n & 3) w->b[w->n++] = 0; }

/* launchd's reply to a look-up: a complex message with the service's port, {"rec_execcnt", "req_pid", "port"} (lshost.c reply_port) */
static void reply_lookup(mach_port_t reply, mach_port_t port, unsigned rpid, unsigned rver)
{
    struct { mach_msg_header_t h; mach_msg_body_t bd; mach_msg_port_descriptor_t d; unsigned char x[512]; } m;
    memset(&m, 0, sizeof m);
    struct wbuf w; w.n = 0;
    memcpy(w.b, g_magic, 4); w.n = 4; w32(&w, 5); w32(&w, 0xf000);
    unsigned lenat = w.n; w32(&w, 0); w32(&w, 3);
    wkey(&w, "rec_execcnt"); w32(&w, 0x4000); w64(&w, rver);
    wkey(&w, "req_pid"); w32(&w, 0x4000); w64(&w, rpid);
    wkey(&w, "port"); w32(&w, 0xd000);
    unsigned len = w.n - lenat - 4; memcpy(w.b + lenat, &len, 4);
    memcpy(m.x, w.b, w.n);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0) | MACH_MSGH_BITS_COMPLEX;
    m.h.msgh_size = (mach_msg_size_t)(sizeof m.h + sizeof m.bd + sizeof m.d + w.n);
    m.h.msgh_remote_port = reply; m.h.msgh_id = REPLY_ID;
    m.bd.msgh_descriptor_count = 1;
    m.d.name = port; m.d.disposition = MACH_MSG_TYPE_COPY_SEND; m.d.type = MACH_MSG_PORT_DESCRIPTOR;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, m.h.msgh_size, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "wshost: look-up reply failed 0x%x\n", kr);
}

/* a simple reply {rec_execcnt, req_pid, error: ERR}, or, with OUT, launchd's {"out": OUT} to the self-get routine (msglog capture) */
static void reply_simple(mach_port_t reply, unsigned rpid, unsigned rver, unsigned err, const char *out)
{
    struct { mach_msg_header_t h; unsigned char x[512]; } m;
    memset(&m, 0, sizeof m);
    struct wbuf w; w.n = 0;
    memcpy(w.b, g_magic, 4); w.n = 4; w32(&w, 5); w32(&w, 0xf000);
    unsigned lenat = w.n; w32(&w, 0);
    if (out) { w32(&w, 1); wkey(&w, "out"); wstr(&w, out); }
    else {
        w32(&w, 3);
        wkey(&w, "rec_execcnt"); w32(&w, 0x4000); w64(&w, rver);
        wkey(&w, "req_pid"); w32(&w, 0x4000); w64(&w, rpid);
        wkey(&w, "error"); w32(&w, 0x3000); w64(&w, err);
    }
    unsigned len = w.n - lenat - 4; memcpy(w.b + lenat, &len, 4);
    memcpy(m.x, w.b, w.n);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0);
    m.h.msgh_size = (mach_msg_size_t)(sizeof m.h + w.n);
    m.h.msgh_remote_port = reply; m.h.msgh_id = REPLY_ID;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, m.h.msgh_size, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "wshost: reply failed 0x%x\n", kr);
}

/* launchd's reply to a port registration (routine 0xcc, W4): an empty dictionary, 44 bytes, as the capture shows */
static void reply_empty(mach_port_t reply)
{
    struct { mach_msg_header_t h; unsigned char x[64]; } m;
    memset(&m, 0, sizeof m);
    struct wbuf w; w.n = 0;
    memcpy(w.b, g_magic, 4); w.n = 4; w32(&w, 5); w32(&w, 0xf000); w32(&w, 4); w32(&w, 0);
    memcpy(m.x, w.b, w.n);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0);
    m.h.msgh_size = (mach_msg_size_t)(sizeof m.h + w.n);
    m.h.msgh_remote_port = reply; m.h.msgh_id = REPLY_ID;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, m.h.msgh_size, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "wshost: register reply failed 0x%x\n", kr);
}

/* ---- the WindowServer's ports: one port set with the service port, the connection port and the ports the replies hand out ---- */
static mach_port_t g_svc, g_vdsvc, g_casvc, g_cacommit;   /* WindowServer, VirtualDisplay (W5), and CARenderServer (14.INIX-821 / 10.INIX-930) */
static unsigned g_canext = 0x51219600u;
/* the virtual displays alive now (W5): the display port that the create reply handed out, the client's port, the ID */
#define MAXVD 16
struct vdisp { int used, joined, settled; mach_port_t p, client, nsp; unsigned id, pid; };   /* 10.INIX-899: joined: the display is in the online list (the display record holds its block) */
static struct vdisp vds[MAXVD];
static unsigned g_vdnext = 2, g_vdcreated, g_vdreleased;
static struct vdisp *vd_joined(unsigned k)   /* the k-th joined display, in the order of the table */
{
    for (int i = 0; i < MAXVD; i++) if (vds[i].used && vds[i].joined && k-- == 0) return &vds[i];
    return NULL;
}
static unsigned vd_joined_id(unsigned k) { struct vdisp *v = vd_joined(k); return v ? v->id : 0; }
/* One connection per 29010 request: its connection port C (the 34003 requests, and 29000, 32006, 34006), and after its 32000 request the
 * request port R (30117, 30213, 30378, 30456, 30553, 33009). The second port of the 32000 reply is a memory entry, not a port of ours. */
#define MAXCONN 64   /* One bit per connection in txn.pending. */
struct conn { int used, changed, active, act_pending; mach_port_t c, r, np, evport; unsigned cid, pid, asn, w30119; int app; };   /* 14.INIX-821 / 10.INIX-930: asn from 30283, np from 29004, evport from 32000, active/act_pending from 30577 */   /* changed (10.INIX-899): this connection has completed a transaction that changed a display */   /* app: the connection's own (app-only) mode, -1 for none */
static struct conn cn[MAXCONN];
/* 14.INIX-821 step 2 / 10.INIX-930: the windows of the clients. 30263 makes one: a window number (the Mac's first number in its run, 56, and the next ones count up by 1), and a memory entry
 * port (mapped by SkyLight). The captured window routines name a window by its number. */
#define MAXWIN 32
struct wwin { int used, visible; mach_port_t p; mach_vm_address_t va; memory_object_size_t sz; unsigned num, conn_cid; double x, y, w, h; };
static struct wwin wins[MAXWIN];
static unsigned g_wnext = 0x38, g_wslot;
static struct wwin *win_of(unsigned num)
{
    for (int i = 0; i < MAXWIN; i++) if (wins[i].used && wins[i].num == num) return &wins[i];
    return NULL;
}
static void win_free(struct wwin *w)
{
    if (!w || !w->used) return;
    if (w->p != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), w->p);
    if (w->va) mach_vm_deallocate(mach_task_self(), w->va, w->sz);
    memset(w, 0, sizeof *w);
}
static struct wwin *win_front(unsigned cid)
{
    for (int i = 0; i < MAXWIN; i++) if (wins[i].used && wins[i].conn_cid == cid && wins[i].visible) return &wins[i];
    for (int i = 0; i < MAXWIN; i++) if (wins[i].used && wins[i].conn_cid == cid) return &wins[i];
    return NULL;
}
static void wake_client(struct conn *c)
{
    if (!c || c->evport == MACH_PORT_NULL) return;
    mach_msg_header_t w;
    memset(&w, 0, sizeof w);
    w.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0);
    w.msgh_size = (mach_msg_size_t)sizeof w;
    w.msgh_remote_port = c->evport;
    w.msgh_id = 0;
    kern_return_t kr = mach_msg(&w, MACH_SEND_MSG | MACH_SEND_TIMEOUT, w.msgh_size, 0, MACH_PORT_NULL, 1000, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "wshost: wake client 0x%x failed 0x%x\n", c->cid, kr);
}
/* mo-734w4v: input events (wstxn.h). g_active: the connection that was activated last. g_grab: the window that has the pressed button, or 0. */
static struct wse_queue g_events;
static unsigned g_active, g_grab;
static struct conn *conn_by_cid(unsigned cid)
{
    for (int i = 0; i < MAXCONN; i++) if (cn[i].used && cn[i].cid == cid) return &cn[i];
    return NULL;
}
/* the window under a point: the active app's windows are above the others, and a newer window is above an older one */
static struct wwin *win_at(double x, double y)
{
    struct wwin *best = NULL;
    for (int i = 0; i < MAXWIN; i++) {
        struct wwin *w = &wins[i];
        if (!w->used || !w->visible || x < w->x || y < w->y || x >= w->x + w->w || y >= w->y + w->h) continue;
        int up = w->conn_cid == g_active, best_up = best && best->conn_cid == g_active;
        if (!best || up > best_up || (up == best_up && w->num > best->num)) best = w;
    }
    return best;
}
/* E: one valid entry of N bytes. Returns 0 when no window takes the event: it is dropped, as a click on an empty desktop is. */
static int post_event(unsigned char *e, unsigned n)
{
    unsigned type = wse_u32(e, WSE_TYPE);
    unsigned char *at = wse_field(e, WSE_LOCATION, 8);
    double x = at ? wse_float(at) : 0, y = at ? wse_float(at + 4) : 0;
    struct wwin *w = wse_is_pointer(type) ? win_at(x, y) : win_front(g_active);
    if ((wse_is_drag(type) || wse_is_up(type)) && g_grab) w = win_of(g_grab);
    if (wse_is_down(type)) g_grab = w ? w->num : 0;
    if (wse_is_up(type)) g_grab = 0;
    struct conn *c = w ? conn_by_cid(w->conn_cid) : NULL;
    if (!c) { fprintf(stderr, "wshost: event type %u at %.0f,%.0f: no window\n", type, x, y); return 0; }
    struct wse_target t = { .window = w->num, .connection = c->cid, .pid = c->pid, .asn = c->asn, .x = w->x, .y = w->y, .time = clock_gettime_nsec_np(CLOCK_UPTIME_RAW) };
    wse_address(e, &t);
    wse_push(&g_events, c->cid, e, n);
    fprintf(stderr, "wshost: event type %u at %.0f,%.0f: window %u\n", type, x, y, w->num);
    wake_client(c);
    return 1;
}
static struct txn_log txns;
static unsigned g_seq = 0xc0;
/* The ports of the 32006 and 34006 replies are memory entries that the client maps: the event scoreboard and the event source memory (32006,
 * read-only), the display state (read and write), the hardware display and the virtual display information (34006, read-only). The client's
 * own assertions named them (CGSEventScoreboardShmemCreateFromMemoryEntry, CGSEventSourceShmemCreateFromMemoryEntry, initDisplayState with
 * displayStateShmemRef, hwDisplayShmemRef and virtDisplayShmemRef) when we sent plain ports. W2 hands out zeroed pages and the client reads
 * the model through routine 34003; W3 and W4 fill the pages where the client reads them. */
#define SHM_BYTES (1u << 20)
static mach_port_t g_shm[8];   /* 0 and 1: 32006; 2 to 4: 34006; 6 and 7: 32039 (W4); 5: the packages session memory of 32000 (W3: the client asserts in SLSPackagesSessionShmemCreateWithPort, in our probe's stderr, when it is a plain port) */

static mach_port_t new_port(void)
{
    mach_port_t p = MACH_PORT_NULL;
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p);
    mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND);   /* we keep a send right to copy into replies */
    mach_port_insert_member(mach_task_self(), p, g_set);
    return p;
}
static struct conn *conn_of(mach_port_t p)
{
    for (int i = 0; i < MAXCONN; i++) if (cn[i].used && (cn[i].c == p || cn[i].r == p)) return &cn[i];
    return NULL;
}
static void conn_reap(void)
{
    for (int i = 0; i < MAXCONN; i++) if (cn[i].used && cn[i].pid > 1 && kill((pid_t)cn[i].pid, 0) < 0 && errno == ESRCH) {
        for (int j = 0; j < MAXWIN; j++) if (wins[j].used && wins[j].conn_cid == cn[i].cid) win_free(&wins[j]);
        if (cn[i].c != MACH_PORT_NULL) mach_port_destruct(mach_task_self(), cn[i].c, -1, 0);
        if (cn[i].r != MACH_PORT_NULL) mach_port_destruct(mach_task_self(), cn[i].r, -1, 0);
        if (cn[i].np != MACH_PORT_NULL) mach_port_destruct(mach_task_self(), cn[i].np, -1, 0);
        if (cn[i].evport != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), cn[i].evport);
        txn_disconnect(&txns, UINT64_C(1) << i);
        wse_disconnect(&g_events, cn[i].cid);
        if (g_active == cn[i].cid) g_active = 0;
        memset(&cn[i], 0, sizeof cn[i]);
    }
}
static struct conn *conn_new(void)
{
    for (int pass = 0; pass < 2; pass++) {
        for (int i = 0; i < MAXCONN; i++) if (!cn[i].used) {
            struct conn *c = &cn[i];
            memset(c, 0, sizeof *c);
            c->used = 1; c->c = new_port(); c->cid = 0x21817 + 0x13574u * (unsigned)i; c->app = -1; c->w30119 = 0x10;
            return c;
        }
        conn_reap();
    }
    return NULL;
}
static void make_ports(void)
{
    for (int i = 0; i < 8; i++) {
        mach_vm_address_t a = 0; memory_object_size_t sz = SHM_BYTES;
        if (mach_vm_allocate(mach_task_self(), &a, sz, VM_FLAGS_ANYWHERE)) { fprintf(stderr, "wshost: no memory entry %d\n", i); continue; }
        /* 14.INIX-892: the first entry of 32039 holds the non-zero words of the Mac records 45118817409 and 45119536050 (docs/research/artifacts/inix-752/mac-45118817409-shmem.txt
         * and docs/research/artifacts/inix-752/mac-45119536050-shmem.txt): a 1 at byte 4, 260, 264, 396 and 960, and one 32-bit value at byte 0 and byte 256. That value
         * is per boot on the Mac: the two boots gave 0xea4f9d52 and 0xd490f8c6, and three processes of one boot gave the same. Its meaning is not known. wshost writes a random
         * non-zero value of the same kind, one for the life of the process (one boot), at both places. The lane gives the same message sequence without it (32039 once), so
         * the client does not read it as a check. The entry is made after the page is written, because dxrun copies the pages when the entry is made. */
        if (i == 6) {
            unsigned *u = (unsigned *)a, boot = 0;
            while (!boot) arc4random_buf(&boot, sizeof boot);
            u[0] = u[64] = boot; u[1] = 1; u[65] = 1; u[66] = 1; u[99] = 1; u[240] = 1;
        }
        if (mach_make_memory_entry_64(mach_task_self(), &sz, a, VM_PROT_READ | VM_PROT_WRITE, &g_shm[i], MACH_PORT_NULL)) fprintf(stderr, "wshost: no memory entry %d\n", i);
    }
    g_svc = new_port();
    g_vdsvc = new_port();
    g_casvc = new_port();
    g_cacommit = new_port();
    const char *f = getenv("WSHOST_IDFILE"); FILE *fp = f ? fopen(f, "r") : NULL;
    if (fp) { unsigned n; if (fscanf(fp, "%u", &n) == 1 && n >= 2) g_vdnext = n; fclose(fp); }
}
/* W5: the next virtual display ID, kept in WSHOST_IDFILE (when set) for the next run */
static unsigned vd_next_id(void)
{
    unsigned id = g_vdnext++;
    const char *f = getenv("WSHOST_IDFILE"); FILE *fp = f ? fopen(f, "w") : NULL;
    if (fp) { fprintf(fp, "%u\n", g_vdnext); fclose(fp); }
    return id;
}
static struct vdisp *vd_of(mach_port_t p)
{
    for (int i = 0; i < MAXVD; i++) if (vds[i].used && vds[i].p == p) return &vds[i];
    return NULL;
}
static const char *role_of(mach_port_t p)
{
    static char b[32];
    if (p == g_svc) return "service";
    if (p == g_vdsvc) return "virtual display service";
    if (p == g_casvc) return "CARenderServer";
    if (p == g_cacommit) return "CARenderServer commit";
    if (vd_of(p)) return "virtual display";
    for (int i = 0; i < MAXCONN; i++) if (cn[i].used) {
        const char *k = cn[i].c == p ? "connection" : cn[i].r == p ? "request" : NULL;
        if (k) { snprintf(b, sizeof b, "%s %d", k, i); return b; }
    }
    return "?";
}

static const unsigned char ndr[8] = { 0, 0, 0, 0, 1, 0, 0, 0 };

/* one MIG reply: id, then NPORTS port descriptors (a NULL name is the null port) or one out-of-line area (OOL, may be empty), then, with
 * PAY, the NDR record and PAYLEN bytes of payload */
static void mig_reply(mach_port_t reply, unsigned id, const mach_port_t *ports, int nports, int ool, const void *oolp, unsigned oolsz,
                      const void *pay, unsigned paylen)
{
    if (reply == MACH_PORT_NULL) return;
    union { mach_msg_header_t h; unsigned char b[512]; } m;
    memset(&m, 0, sizeof m);
    unsigned o = sizeof m.h;
    int complex = nports > 0 || ool;
    if (complex) {
        *(unsigned *)(m.b + o) = (unsigned)(ool ? 1 : nports); o += 4;
        for (int i = 0; i < nports; i++) {
            mach_msg_port_descriptor_t d; memset(&d, 0, sizeof d);
            d.name = ports[i]; d.disposition = MACH_MSG_TYPE_COPY_SEND; d.type = MACH_MSG_PORT_DESCRIPTOR;
            memcpy(m.b + o, &d, sizeof d); o += (unsigned)sizeof d;
        }
        if (ool) {
            mach_msg_ool_descriptor_t d; memset(&d, 0, sizeof d);
            d.address = (void *)oolp; d.size = oolsz; d.deallocate = 0; d.copy = MACH_MSG_VIRTUAL_COPY; d.type = MACH_MSG_OOL_DESCRIPTOR;
            memcpy(m.b + o, &d, sizeof d); o += (unsigned)sizeof d;
        }
    }
    if (pay) { memcpy(m.b + o, ndr, 8); o += 8; memcpy(m.b + o, pay, paylen); o += paylen; }
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0) | (complex ? MACH_MSGH_BITS_COMPLEX : 0);
    m.h.msgh_size = o; m.h.msgh_remote_port = reply; m.h.msgh_id = (mach_msg_id_t)id;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, o, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "wshost: reply %u failed 0x%x\n", id, kr);
}
/* a failed call: NDR and a MIG error code, as MIG's own dispatcher answers an id it does not know */
static void mig_error(mach_port_t reply, unsigned id, int rc) { mig_reply(reply, id, NULL, 0, 0, NULL, 0, &rc, 4); }

static unsigned rd32(const unsigned char *b, unsigned o) { unsigned v; memcpy(&v, b + o, 4); return v; }   /* the caller has checked that o + 4 is inside the message */
static unsigned char g_rec[40960];   /* the display record: 2039 bytes and 2003 for each joined virtual display (10.INIX-899) */
static unsigned long g_count[40000 - 29000 + 1];

static void vd_poll(void);
static void ws_request(mach_msg_header_t *h, unsigned pid)
{
    unsigned id = h->msgh_id, size = h->msgh_size;
    mach_port_t reply = h->msgh_remote_port;
    const unsigned char *b = (const unsigned char *)h;
    if (id >= 29000 && id < 40000) g_count[id - 29000]++;
    if (reply != MACH_PORT_NULL && MACH_MSGH_BITS_REMOTE(h->msgh_bits) != MACH_MSG_TYPE_MOVE_SEND_ONCE) reply = MACH_PORT_NULL;
    switch (id) {
    case 1000: {   /* W5, create: {descriptor archive (out-of-line), the client's port}: 68 bytes */
        if (h->msgh_local_port != g_vdsvc || size != 68 || !(h->msgh_bits & MACH_MSGH_BITS_COMPLEX)) goto bad;
        mach_msg_body_t *bd = (mach_msg_body_t *)(h + 1);
        mach_msg_ool_descriptor_t *od = (mach_msg_ool_descriptor_t *)(bd + 1);
        mach_msg_port_descriptor_t *pd = (mach_msg_port_descriptor_t *)(od + 1);
        if (bd->msgh_descriptor_count != 2 || od->type != MACH_MSG_OOL_DESCRIPTOR || pd->type != MACH_MSG_PORT_DESCRIPTOR) goto bad;
        struct vdisp *v = NULL;
        for (int i = 0; i < MAXVD && !v; i++) if (!vds[i].used) v = &vds[i];
        if (!v) goto bad;
        memset(v, 0, sizeof *v);
        v->used = 1; v->client = pd->name; v->pid = pid; pd->name = MACH_PORT_NULL;   /* ours now: mach_msg_destroy leaves it */
        v->id = vd_next_id();
        mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &v->p);
        mach_port_insert_right(mach_task_self(), v->p, v->p, MACH_MSG_TYPE_MAKE_SEND);   /* copied into the reply, then dropped */
        mach_port_insert_member(mach_task_self(), v->p, g_set);
        mach_port_t self = v->p;
        fprintf(stderr, "wshost: virtual display %u created (descriptor %u bytes)\n", v->id, od->size);
        mig_reply(reply, id + 100, &self, 1, 0, NULL, 0, &v->id, 4);
        mach_port_deallocate(mach_task_self(), v->p);   /* the client's right is the only send right now */
        /* 10.INIX-899: the release as the client's drop of its last send right: dxrun delivers a no-senders notification (its mach.c, N_NO_SENDERS) once the display port has had a send right
         * and has none left. The client's own port stays alive until the process exits, so the dead name alone comes too late for a release in the middle of a run. */
        if (!mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &v->nsp)) {
            mach_port_t prev = MACH_PORT_NULL;
            mach_port_request_notification(mach_task_self(), v->p, MACH_NOTIFY_NO_SENDERS, 0, v->nsp, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev);
        }
        g_vdcreated++; break;
    }
    case 2000: {   /* W5, apply settings, on a display port: {settings archive (out-of-line)}: 56 bytes */
        struct vdisp *v = vd_of(h->msgh_local_port);
        if (!v || size != 56 || !(h->msgh_bits & MACH_MSGH_BITS_COMPLEX)) goto bad;
        mach_msg_ool_descriptor_t *od = (mach_msg_ool_descriptor_t *)((mach_msg_body_t *)(h + 1) + 1);
        static const unsigned pay = 0;
        fprintf(stderr, "wshost: virtual display %u settings (%u bytes)\n", v->id, od->size);
        /* 10.INIX-899, the Mac's rule (Mac runs 45266771328 to 45276807983): the display joins the online and active lists, with its block in the display record, unless the
         * process has itself completed a transaction that changed a display before (a mode change, in any scope, and its revert). A change that another process made, a revert to
         * the mode the display has, and an origin change that moves nothing do not stop it. The first settings of the display decide. */
        if (!v->joined && !v->settled) {
            conn_reap();
            int blocked = 0;
            for (int i = 0; i < MAXCONN; i++) if (cn[i].used && cn[i].pid == v->pid && cn[i].changed) blocked = 1;
            v->settled = 1;
            if (!blocked) { v->joined = 1; g_nj++; g_x1 += 9; g_x2 += 7; g_x4 += 2; fprintf(stderr, "wshost: virtual display %u joined the online list\n", v->id); }
            else fprintf(stderr, "wshost: virtual display %u does not join: this process changed a display before\n", v->id);
        }
        mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, &pay, 4); break;
    }
    case 29010: { /* connection step 1: the service port answers with a new connection port */
        if (size != 24) goto bad;
        struct conn *c = conn_new();
        if (!c) goto bad;
        c->pid = pid;
        mig_reply(reply, id + 100, &c->c, 1, 0, NULL, 0, NULL, 0); break;
    }
    case 29000: { /* connection step 2: the connection port, and three words (0x258, 0, 1) */
        if (size != 24) goto bad;
        static const unsigned pay[3] = { 0x258, 0, 1 };
        struct conn *c = conn_of(h->msgh_local_port);
        if (!c && h->msgh_local_port == g_svc) {   /* W4: the events phase sends 29000 to the service port, and gets the process's existing connection port */
            conn_reap();
            for (int i = 0; i < MAXCONN && !c; i++) if (cn[i].used && cn[i].pid == pid) c = &cn[i];
            if (!c && (c = conn_new())) c->pid = pid;
        }
        if (!c) goto bad;
        mig_reply(reply, id + 100, &c->c, 1, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 29016: { /* the session dictionary */
        if (size != 44) goto bad;
        unsigned n = sizeof ws_session;
        mig_reply(reply, id + 100, NULL, 0, 1, ws_session, n, &n, 4); break;
    }
    case 32006:
        if (size != 24) goto bad;
        { mach_port_t p[2] = { g_shm[0], g_shm[1] }; mig_reply(reply, id + 100, p, 2, 0, NULL, 0, NULL, 0); } break;
    case 34006:
        if (size != 24) goto bad;
        { mach_port_t p[3] = { g_shm[2], g_shm[3], g_shm[4] }; mig_reply(reply, id + 100, p, 3, 0, NULL, 0, NULL, 0); } break;
    case 32039: { /* W4 {1}: two memory entries (the event source's), and a word 0 */
        if (size != 36 || !conn_of(h->msgh_local_port)) goto bad;
        static const unsigned pay = 0;
        mach_port_t p[2] = { g_shm[6], g_shm[7] }; mig_reply(reply, id + 100, p, 2, 0, NULL, 0, &pay, 4); break;
    }
    case 30119: { /* W4 {0, 0, 0x20d000, 0}: the capture's reply is the error -50, and the client goes on */
        if (size != 48) goto bad;
        /* 14.INIX-821 step 2 / 10.INIX-930: an app's request carries its ASN in the second word ({0, ASN, word, 0}, cap 30119/30219). The reply {0, w} keeps one word w per connection, which starts at 0x10 and takes the OR of request word 3 on each request: 0xd000 -> {0, 0xd010}; then 0x20d000 -> {0, 0x20d010}; then 0xc000 -> {0, 0x20d010} */
        if (rd32(b, 36) != 0) {
            struct conn *c = conn_of(h->msgh_local_port);
            unsigned none = 0x10, *wp = c ? &c->w30119 : &none;   /* no connection: the word of this request alone */
            *wp |= rd32(b, 40);
            unsigned ok2[2] = { 0, *wp }; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, ok2, sizeof ok2); break;
        }
        static const int err = -50; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, &err, 4); break;
    }
    case 30379: { /* W4 {n, n words}: the event types the client registers (the capture sends 1 to 6): {0} */
        unsigned n; if (size < 40 || size > 400) goto bad;   /* 14.INIX-821: AppKit registers up to 12 and more types */
        memcpy(&n, b + 32, 4);
        if ((size - 36) % 4 != 0 || n != (size - 36) / 4) goto bad;   /* no 4 * n: it wraps */
        static const unsigned pay = 0; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, &pay, 4); break;
    }
    case 30272: case 30270: { /* W4 {1}: {0, 1} (30272) and {0, 0} (30370, 30270) */
        if (size != 36) goto bad;
        unsigned pay[2] = { 0, id == 30272 }; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 30283: { /* W4 {0, pid, ..., the process name}: the client's registration, {0} */
        if (size < 84 || size > 120 || size % 4) goto bad;   /* 14.INIX-821: the record grows with the process name (84 for wsprobe, 88 for an app) */
        { struct conn *c = conn_of(h->msgh_local_port); if (c) c->asn = rd32(b, 36); }   /* 14.INIX-821 step 2: the ASN, answered by 30139 */
        static const unsigned pay = 0; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, &pay, 4); break;
    }
    /* 14.INIX-821, windows slice, step 1: the routines an AppKit app sends while NSApplication starts. They got the plain success {0} before the Mac capture of step 2 (oracle821.sh, run 46064841824) came;
     * the lane (ws821_linux.sh) gates on what the app does next, not on bytes. The size is what the client sent. */
    case 30208: case 30176: case 30247: case 30251: case 30209: case 30504: case 30564: case 30441: case 30573: case 32003: case 32054: {
        static const struct { unsigned id, size; } known[] = {
            { 30208, 36 }, { 30176, 24 }, { 30247, 24 }, { 30251, 40 }, { 30209, 48 }, { 30504, 36 }, { 30564, 40 }, { 30441, 24 }, { 30573, 24 }, { 32003, 24 }, { 32054, 36 } };
        int ok = 0;
        for (unsigned i = 0; i < sizeof known / sizeof *known; i++) if (known[i].id == id && known[i].size == size) ok = 1;
        if (!ok) goto bad;
        static const unsigned pay = 0; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, &pay, 4); break;
    }
    /* ---- 14.INIX-821, windows slice, step 2 / 10.INIX-930: the routines that follow 30263. Evidence: the Mac capture of winprobe, run 46064841824 (Xcode 27 runner, oracle821.sh), the Background
     * session of `winprobe-background-msglog` (docs/research/artifacts/inix-821/mac-46064841824-window-msglog.txt: the `msglog:` lines of the window routines; the capture
     * line of each routine is named below as "cap"). The reply of each is the captured bytes; a word that depends on the client is taken from its own request. The sizes are those
     * of the capture: a message of any other size is a MIG error, and no length is read from a message before the size is checked. ---- */
    case 30263: {   /* cap 30263/30363: NSWindow's CGSNewWindowWithOpaqueShape on the request port: {5, shape size, 0x10000, 0, first, 0} with one out-of-line descriptor (the shape: 12 bytes);
                     * 76 bytes. The reply (68 bytes) is a memory entry port (mapped by SkyLight via mach_vm_map) and {window number, the connection word, 0x30007, 1, 0xdf7d28d9}. The numbers count up by 1 in the capture
                     * (56, 57, ...). The last two words are the same in every run, Aqua and Background: not known, answered as captured. */
        struct conn *c = conn_of(h->msgh_local_port);
        if (size != 76 || !c || reply == MACH_PORT_NULL || !(h->msgh_bits & MACH_MSGH_BITS_COMPLEX)) goto bad;
        const mach_msg_ool_descriptor_t *od = (const mach_msg_ool_descriptor_t *)((const mach_msg_body_t *)(h + 1) + 1);
        if (((const mach_msg_body_t *)(h + 1))->msgh_descriptor_count != 1 || od->type != MACH_MSG_OOL_DESCRIPTOR || od->size != 12 || rd32(b, 56) != od->size) goto bad;
        mach_vm_address_t wa = 0; memory_object_size_t wsz = 65536, msz = wsz;
        mach_port_t wp = MACH_PORT_NULL;
        if (mach_vm_allocate(mach_task_self(), &wa, wsz, VM_FLAGS_ANYWHERE)) goto bad;
        if (mach_make_memory_entry_64(mach_task_self(), &msz, wa, VM_PROT_READ | VM_PROT_WRITE, &wp, MACH_PORT_NULL)) {
            mach_vm_deallocate(mach_task_self(), wa, wsz);
            goto bad;
        }
        struct wwin *w = NULL;
        for (int i = 0; i < MAXWIN && !w; i++) if (!wins[i].used) w = &wins[i];
        if (!w) { w = &wins[g_wslot++ % MAXWIN]; win_free(w); }
        w->used = 1; w->p = wp; w->va = wa; w->sz = wsz; w->num = g_wnext++; w->conn_cid = c->cid;
        fprintf(stderr, "wshost: window %u created\n", w->num);
        unsigned pay[5] = { w->num, c->cid, 0x30007, 1, 0xdf7d28d9 };
        mig_reply(reply, id + 100, &w->p, 1, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 30610: case 30311: case 30473: case 30373: {   /* a window's number, then: 30610 {n, 5} -> {0} (cap 30610/30710); 30311 {n} -> {0, 0} (cap 30311/30411); 30473 {9} -> {0, 1} (cap 30473/30573);
                                                         * 30373 {display UUID (16 bytes), n} -> {0, 1} (cap 30373/30473) */
        unsigned want = id == 30610 ? 40 : id == 30373 ? 52 : 36;
        if (size != want) goto bad;
        unsigned num = rd32(b, id == 30373 ? 48 : 32);
        if (id != 30473 && !win_of(num)) goto bad;   /* the word of 30473 is 9 in the capture, not a window number */
        if (id == 30610 && rd32(b, 36) != 5) goto bad;
        if (id == 30373 && memcmp(b + 32, ws_display.uuid, 16)) goto bad;
        unsigned pay[2] = { 0, id == 30473 || id == 30373 };
        mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, id == 30610 ? 4 : 8); break;
    }
    case 30182: case 30325: {   /* an empty out-of-line area and {0} (cap 30182/30282, 30325/30425). 30182 {connection word, 0, 0x17, "ConnectionDefaultSpace"} (68 bytes);
                                 * 30325: one out-of-line descriptor (the window number, 4 bytes), {0x40007, 1} (60 bytes) */
        static const unsigned z = 0;
        if (id == 30182) {
            if (size != 68 || rd32(b, 40) != 0x17 || memcmp(b + 44, "ConnectionDefaultSpace", 23)) goto bad;
        } else {
            if (size != 60 || !(h->msgh_bits & MACH_MSGH_BITS_COMPLEX)) goto bad;
            const mach_msg_ool_descriptor_t *od = (const mach_msg_ool_descriptor_t *)((const mach_msg_body_t *)(h + 1) + 1);
            if (((const mach_msg_body_t *)(h + 1))->msgh_descriptor_count != 1 || od->type != MACH_MSG_OOL_DESCRIPTOR || od->size != 4) goto bad;
        }
        mig_reply(reply, id + 100, NULL, 0, 1, NULL, 0, &z, 4); break;
    }
    case 30370: {   /* a frame (4 doubles: x, y, width, height; the capture's 100, 876, 320, 232) -> {0, the UUID of the display that holds it} (cap 30370/30470); 64 bytes */
        if (size != 64) goto bad;
        struct conn *c = conn_of(h->msgh_local_port);
        struct wwin *w = c ? win_front(c->cid) : NULL;
        if (w) {
            double f[4];
            memcpy(f, b + 32, sizeof f);
            w->x = f[0]; w->y = f[1]; w->w = f[2]; w->h = f[3];
            fprintf(stderr, "wshost: window %u bounds %.0f,%.0f %.0fx%.0f\n", w->num, w->x, w->y, w->w, w->h);
        }
        unsigned pay[5] = { 0 }; memcpy(pay + 1, ws_display.uuid, 16);
        mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 30445: {   /* {0x3e8, 0} -> {0, 0x36ce, 0} (cap 30445/30545: the number is then used by the client's 30393 and 30399; it differs between runs) */
        if (size != 40) goto bad;
        static const unsigned pay[3] = { 0, 0x36ce, 0 }; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 30577: {   /* {0, ASN, 0, 1, size} with one out-of-line descriptor (a plist of activation data, 268 bytes in the capture) -> {0} (cap 30577/30677); 72 bytes */
        if (size != 72 || !(h->msgh_bits & MACH_MSGH_BITS_COMPLEX)) goto bad;
        const mach_msg_ool_descriptor_t *od = (const mach_msg_ool_descriptor_t *)((const mach_msg_body_t *)(h + 1) + 1);
        if (((const mach_msg_body_t *)(h + 1))->msgh_descriptor_count != 1 || od->type != MACH_MSG_OOL_DESCRIPTOR || rd32(b, 68) != od->size) goto bad;
        struct conn *c = conn_of(h->msgh_local_port);
        if (c) {
            unsigned req_asn = rd32(b, 56);
            if (req_asn) c->asn = req_asn;
            c->active = 1;
            g_active = c->cid;
            c->act_pending = 1;
            struct wwin *w = win_front(c->cid);
            if (w && !w->visible) { w->visible = 1; fprintf(stderr, "wshost: window %u ordered front\n", w->num); }
            fprintf(stderr, "wshost: app activated (cid 0x%x asn 0x%x pid %u)\n", c->cid, c->asn, c->pid);
        }
        static const unsigned pay = 0; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, &pay, 4);
        if (c) wake_client(c);
        break;
    }
    case 30139: case 30561: case 30636: case 30129: {   /* cap 30139/30239: {} -> {0, ASN, 1}, the ASN of the client's own 30283 (the capture: 0x38038 in both); cap 30561/30661: {} -> {0, 0};
                                                         * cap 30636/30736: {1} -> {0, 0, 0}; cap 30129/30229: {0, 0x1d, "com.apple.coregraphics.Arrow"} (72 bytes) -> {0, 1} */
        struct conn *c = conn_of(h->msgh_local_port);
        unsigned want = id == 30129 ? 72 : id == 30636 ? 36 : 24;
        if (size != want || !c) goto bad;
        if (id == 30129 && (rd32(b, 36) != 0x1d || memcmp(b + 40, "com.apple.coregraphics.Arrow", 29))) goto bad;
        unsigned pay[3] = { 0, id == 30139 ? c->asn : id == 30129, id == 30139 };
        mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, id == 30139 || id == 30636 ? 12 : 8); break;
    }
    case 30404: {   /* a hit test, {10, 10} (cap 30404/30504; 40 bytes): the routing record, out-of-line, 157 bytes, and its size. The capture's Connection ID is the client's own */
        struct conn *c = conn_of(h->msgh_local_port);
        if (size != 40 || !c) goto bad;
        static unsigned char rec[sizeof ws_route];
        memcpy(rec, ws_route, sizeof rec);
        for (int i = 0; i < 4; i++) rec[WS_ROUTE_CID + i] = (unsigned char)(c->cid >> (24 - 8 * i));
        unsigned n = sizeof rec; mig_reply(reply, id + 100, NULL, 0, 1, rec, n, &n, 4); break;
    }
    case 29004: {   /* on a connection port, {} (24 bytes): a port and nothing else (cap 29004/29104, 40 bytes) */
        struct conn *c = conn_of(h->msgh_local_port);
        if (size != 24 || !c || h->msgh_local_port != c->c) goto bad;
        if (!c->np) c->np = new_port();
        mig_reply(reply, id + 100, &c->np, 1, 0, NULL, 0, NULL, 0); break;
    }
    case 32013: case 32014: {   /* on a connection port: cap 32013/32113 {0xa4} -> {0, 1} (36 bytes), cap 32014/32114 {0x9c, 0} -> {0} (40 bytes) */
        if (size != (id == 32013 ? 36u : 40u) || !conn_of(h->msgh_local_port)) goto bad;
        static const unsigned pay[2] = { 0, 1 }; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, id == 32013 ? 8 : 4); break;
    }
    /* the window routines that carry no reply (the capture's send has no reply port, `local 0x0`): the window's shape, title, level, tags, the notification ports. They change what the
     * WindowServer draws, which wshost does not do. The size is the capture's: cap 30025 (60), 30264 (40), 30048 (84), 30051 (40), 30393 (88), 30399 (44), 30429 (96, 112, 124), 30567 (56),
     * 30128 (72), 30181 (84), 30226 (56). A message that sends a port is destroyed with its rights by the receive loop. */
    case 30025: case 30264: case 30048: case 30051: case 30393: case 30399: case 30429: case 30567: case 30128: case 30181: case 30226: {
        static const struct { unsigned id, size; } nr[] = {
            { 30025, 60 }, { 30264, 40 }, { 30048, 84 }, { 30051, 40 }, { 30393, 88 }, { 30399, 44 }, { 30429, 96 }, { 30429, 112 }, { 30429, 124 }, { 30567, 56 },
            { 30128, 72 }, { 30181, 84 }, { 30226, 56 } };
        int ok = 0;
        for (unsigned i = 0; i < sizeof nr / sizeof *nr; i++) if (nr[i].id == id && nr[i].size == size) ok = 1;
        if (!ok) goto bad;
        break;
    }
    case 32025: {   /* mo-734w4v: CGEventPost, on a connection port: {1, 0, 0, 0, the size of the entry}, then the entry: {0} */
        unsigned n = size - 52;
        if (size < 52 || n > WSE_MAX || !conn_of(h->msgh_local_port) || rd32(b, 48) != n) goto bad;
        static unsigned char e[WSE_MAX];
        memcpy(e, b + 52, n);
        if (!wse_valid(e, n)) goto bad;
        post_event(e, n);
        static const unsigned pay = 0; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, &pay, 4); break;
    }
    case 34004: { /* {n, 0}: the null port (the capture shows the IO service port of the display as 0) */
        if (size != 40) goto bad;
        mach_port_t p = MACH_PORT_NULL; mig_reply(reply, id + 100, &p, 1, 0, NULL, 0, NULL, 0); break;
    }
    case 34003: { /* {gen, 0}: the display record when the client's generation is not the model's, else nothing */
        if (size != 40) goto bad;
        unsigned gen; memcpy(&gen, b + 32, 4);
        struct conn *c = conn_of(h->msgh_local_port);
        vd_poll();   /* 10.INIX-899: a display that the client released is gone before the record is read */
        unsigned n = gen == GEN1() ? 0 : display_record(g_rec, c && c->app >= 0 ? c->app : g_mode), z = n;
        mig_reply(reply, id + 100, NULL, 0, 1, n ? g_rec : NULL, n, &z, 4); break;
    }
    case 32000: { /* {the client's notification port, a port of the render server, ..., bundle identifier}: the connection's request port, the packages session memory, and the connection word */
        if (size < 84 || size > 360 || size % 4) goto bad;
        struct conn *c = conn_of(h->msgh_local_port);
        if (!c) goto bad;
        if (h->msgh_bits & MACH_MSGH_BITS_COMPLEX) {
            mach_msg_body_t *bd = (mach_msg_body_t *)(h + 1);
            if (bd->msgh_descriptor_count >= 1) {
                mach_msg_port_descriptor_t *pd = (mach_msg_port_descriptor_t *)(bd + 1);
                if (pd->type == MACH_MSG_PORT_DESCRIPTOR && pd->name != MACH_PORT_NULL) {
                    if (c->evport != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), c->evport);
                    c->evport = pd->name;
                    pd->name = MACH_PORT_NULL;   /* ours now: mach_msg_destroy leaves it */
                }
            }
        }
        if (!c->r) c->r = new_port();
        mach_port_t p[2] = { c->r, g_shm[5] };
        mig_reply(reply, id + 100, p, 2, 0, NULL, 0, &c->cid, 4); break;
    }
    case 30378: { /* the notification types the client wants: nothing to remember, nothing is pushed */
        /* 14.INIX-821: AppKit sends {kind, n, n types}: n is 19 to 23 for an app, 22 for wsprobe (size 40 + 4 n) */
        unsigned n; if (size < 40 || size > 400) goto bad;
        memcpy(&n, b + 36, 4);
        if ((size - 40) % 4 != 0 || n != (size - 40) / 4) goto bad;   /* no 4 * n: it wraps */
        static const unsigned pay = 0; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, &pay, 4); break;
    }
    case 30553: {
        if (size != 24) goto bad;
        static const unsigned pay[2] = { 0, 0 }; mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 30456: { /* the HID device dictionary, as captured */
        if (size != 24) goto bad;
        unsigned n = sizeof ws_hid; mig_reply(reply, id + 100, NULL, 0, 1, ws_hid, n, &n, 4); break;
    }
    case 33009: { /* a transaction: {scope, count, then count records of 7 words {display, kind, p0..p4}}: scope 0 app only, 1 session; kind 0 sets
                   * the mode (p0 is its IO mode ID), kind 1 sets the origin (p0, p1). The reply is {0, 1} when the transaction changed the display
                   * and {0, 0} when it changed nothing (the capture of 44984664586: origin 0,0 and the current mode). A no-op counts no transaction. */
        unsigned a[2 + 4 * 7], cnt;
        if (size < 40 || (size - 40) % 28 || (size - 40) / 28 > 4) goto bad;
        cnt = (size - 40) / 28;
        memcpy(a, b + 32, 8 + cnt * 28);
        struct conn *c = conn_of(h->msgh_local_port);
        static const unsigned fail[2] = { 5, 0 };
        int ok = c && a[0] <= 1 && a[1] == cnt && cnt >= 1, want = -1;
        for (unsigned i = 0; ok && i < cnt; i++) {
            const unsigned *r = a + 2 + 7 * i;
            int vj = 0;   /* 10.INIX-899: a joined virtual display: an origin change is accepted and moves nothing (Mac run 45276799905: reply {0, 0}, the bounds stay at 1920,0) */
            for (unsigned k = 0; k < g_nj; k++) vj |= r[0] == vd_joined_id(k);
            if (vj) ok = r[1] == 1;
            else if (r[0] != ws_display.id) ok = 0;
            else if (r[1] == 0 && r[2] <= 12) want = (int)r[2];
            else if (r[1] == 1 && r[2] == 0 && r[3] == 0) ;   /* the only origin the capture shows: 0, 0 (the display stays where it is) */
            else ok = 0;
        }
        if (!ok) { mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, fail, sizeof fail); break; }
        int view = c->app >= 0 ? c->app : g_mode;
        unsigned res[2] = { 0, want >= 0 && (a[0] ? want != g_mode : want != view) };
        if (res[1]) {
            if (g_n == UINT_MAX) {
                mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, fail, sizeof fail);
                break;
            }
            uint64_t recipients = UINT64_C(1) << (c - cn);
            if (a[0]) {
                g_mode = want;
                for (int i = 0; i < MAXCONN; i++) if (cn[i].used) {
                    recipients |= UINT64_C(1) << i;
                    if (cn[i].app == g_mode) cn[i].app = -1;
                }
            } else c->app = want == g_mode ? -1 : want;
            g_n++; c->changed = 1;
            txn_append(&txns, (struct txn){ .gen = GEN1(), .seq = g_seq, .pending = recipients });
            g_seq += 0x1c;
        }
        mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, res, sizeof res); break;
    }
    case 30117: { /* the notification log: the next transaction this connection has not seen (its own, or a session one), or pending activation event, or the input events that wait, else nothing */
        if (size != 24) goto bad;
        struct conn *c = conn_of(h->msgh_local_port);
        if (c && c->act_pending) {
            static unsigned act[WS_ACT_WORDS];
            memcpy(act, ws_act_ev, sizeof act);
            struct wwin *w = win_front(c->cid);
            unsigned wnum = w ? w->num : 0;
            act[23] = act[52] = act[67] = c->cid;
            act[47] = act[74] = act[77] = c->pid;
            act[49] = c->asn;
            act[118] = wnum;
            c->act_pending = 0;
            unsigned n = sizeof act, z = n;
            mig_reply(reply, id + 100, NULL, 0, 1, (void *)act, n, &z, 4); break;
        }
        static unsigned char in[16 * WSE_MAX];
        unsigned got = c ? wse_take(&g_events, c->cid, in, sizeof in) : 0;
        if (got) {   /* mo-734w4v: the input events that wait for this client */
            mig_reply(reply, id + 100, NULL, 0, 1, in, got, &got, 4);
            if (wse_waiting(&g_events, c->cid)) wake_client(c);
            break;
        }
        struct txn t;
        unsigned n = 0, z;
        static unsigned ev[WS_EV_WORDS];
        if (c && txn_read(&txns, UINT64_C(1) << (c - cn), &t)) {
            memcpy(ev, ws_ev, sizeof ev);
            for (int i = 0; i < 19; i++) ev[ws_ev_seq[i]] += t.seq - 0xc0;
            for (int i = 0; i < 5; i++) ev[ws_ev_gen[i]] += t.gen - 0xd;
            ev[WS_EV_CID] = c->cid;
            n = sizeof ev;
        }
        z = n; mig_reply(reply, id + 100, NULL, 0, 1, n ? (void *)ev : NULL, n, &z, 4); break;
    }
    case 30213:   /* the client's acknowledgement of a notification: {seq}, no reply port */
        if (size != 36) goto bad;
        break;
    /* ---- 14.INIX-821: minimal CARenderServer routines (Mac capture run 46064841824) so AppKit can create CAContext for NSWindow ---- */
    case 40202: {   /* register client / create CAContext: 108 bytes -> 2 ports + {ctx_id, 0xa3, 0, 37, UUID} (120 bytes) */
        if (h->msgh_local_port != g_casvc || size != 108 || !(h->msgh_bits & MACH_MSGH_BITS_COMPLEX)) goto bad;
        unsigned char pay[60];
        memset(pay, 0, sizeof pay);
        unsigned cid = ++g_canext, fl = 0xa3u, zero = 0, slen = 37u;
        memcpy(pay + 0, &cid, 4);
        memcpy(pay + 4, &fl, 4);
        memcpy(pay + 8, &zero, 4);
        memcpy(pay + 12, &slen, 4);
        memcpy(pay + 16, "C57B87A6-283C-3588-87EF-145BBEE8E257", 37);
        mach_port_t p[2] = { g_cacommit, g_cacommit };
        mig_reply(reply, id + 100, p, 2, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 40208: {   /* 24 bytes -> 1 port + {0x115, 0xa3} (56 bytes) */
        if (h->msgh_local_port != g_casvc || size != 24) goto bad;
        static const unsigned pay[2] = { 0x115u, 0xa3u };
        mig_reply(reply, id + 100, &g_cacommit, 1, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 40254: {   /* 24 bytes -> {0, 0x10} (40 bytes) */
        if (h->msgh_local_port != g_casvc || size != 24) goto bad;
        static const unsigned pay[2] = { 0, 0x10u };
        mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 40273: {   /* 24 bytes -> {0, 0x4000, 0x4000, 0x7fff} (48 bytes) */
        if (h->msgh_local_port != g_casvc || size != 24) goto bad;
        static const unsigned pay[4] = { 0, 0x4000u, 0x4000u, 0x7fffu };
        mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, pay, sizeof pay); break;
    }
    case 40002: case 40004: case 40005: {   /* fire-and-forget layer commits on g_cacommit (no reply port) */
        if (h->msgh_local_port != g_cacommit || size < 24) goto bad;
        break;
    }
    default:
    bad:
        fprintf(stderr, "wshost: unknown routine %u size %u on %s: MIG error\n", id, size, role_of(h->msgh_local_port));
        if (getenv("WSHOST_TRACE")) { fprintf(stderr, "wshost:   words"); for (unsigned k = 24; k + 4 <= size && k < 256; k += 4) { unsigned v; memcpy(&v, b + k, 4); fprintf(stderr, " %x", v); } fputc('\n', stderr); }
        /* 14.INIX-821: WSHOST_ANY=1 (a diagnosis run only) answers {0} to a routine that is not known, to see which routines come next; the lane never sets it */
        if (getenv("WSHOST_ANY") && size >= 24) { unsigned any[16] = { 0, 1, 2, 3, 4, 5, 6, 7 }; unsigned an = (unsigned)atoi(getenv("WSHOST_ANY")); mig_reply(reply, id + 100, NULL, 0, 0, NULL, 0, any, 4 * (an > 16 ? 16 : an ? an : 1)); }
        else mig_error(reply, id + 100, MIG_BAD_ID_RC);
    }
    if (getenv("WSHOST_TRACE")) fprintf(stderr, "wshost: routine %u size %u on %s\n", id, size, role_of(h->msgh_local_port));
    h->msgh_remote_port = MACH_PORT_NULL;   /* the reply right is spent */
}

/* W5: the release of a virtual display. The client drops its send right to the display port when it releases the display object, and its own port
 * (the one the create request carried) dies with it: the name of that port in our task becomes a dead name (the lane's run shows this: a send right, then
 * a dead name). dxrun does not deliver no-senders notifications (a request gets a send-once notification at once and no other), so the main loop looks. */
static void vd_poll(void)
{
    for (int i = 0; i < MAXVD; i++) if (vds[i].used) {
        mach_port_type_t t = 0;
        int gone = 0;
        if (vds[i].nsp != MACH_PORT_NULL) {
            struct { mach_msg_header_t h; unsigned char x[64]; mach_msg_trailer_t tr; } nm;
            gone = !mach_msg(&nm.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof nm, vds[i].nsp, 0, MACH_PORT_NULL) && nm.h.msgh_id == MACH_NOTIFY_NO_SENDERS;
        }
        if (!gone && (mach_port_type(mach_task_self(), vds[i].client, &t) || !(t & MACH_PORT_TYPE_DEAD_NAME))) continue;
        fprintf(stderr, "wshost: virtual display %u released\n", vds[i].id);
        if (vds[i].joined) { g_nj--; g_x1 += 6; g_x2 += 6; g_x4 += 2; }   /* 10.INIX-899: the display leaves the online list; the record's counters move */
        mach_port_mod_refs(mach_task_self(), vds[i].p, MACH_PORT_RIGHT_RECEIVE, -1);
        if (vds[i].nsp != MACH_PORT_NULL) mach_port_mod_refs(mach_task_self(), vds[i].nsp, MACH_PORT_RIGHT_RECEIVE, -1);
        mach_port_deallocate(mach_task_self(), vds[i].client);
        memset(&vds[i], 0, sizeof vds[i]); g_vdreleased++;
    }
}
/* 14.INIX-892: look NAME up in the upstream bootstrap (lshost, with Apple's LaunchServices and CoreServices daemons) and give the client the port. The
 * request is hand-built, as lshost reads it (the libxpc look-up routine and the dictionary {"name"}): libxpc itself cannot ask, because wshost's messages
 * carry launchd's audit identity (DXRUN_LAUNCHD), which libxpc rejects as the name of the requester in a reply. lshost's reply carries the service's port
 * (a complex message with one port descriptor) or "no such service" (a plain message). The client's check-in with LaunchServices and CoreServices then
 * goes straight to those daemons, which answer it as on a Mac: wshost writes none of their replies. Returns 0 when there is no upstream or it does not
 * serve NAME (the caller answers "no such service"). */
static int up_lookup(const char *name, unsigned rpid, unsigned rver, mach_port_t reply)
{
    if (g_up == MACH_PORT_NULL) return 0;
    mach_port_t rp = MACH_PORT_NULL;
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &rp)) return 0;
    struct { mach_msg_header_t h; unsigned char x[512]; } q;
    memset(&q, 0, sizeof q);
    struct wbuf w; w.n = 0;
    memcpy(w.b, g_magic, 4); w.n = 4; w32(&w, 5); w32(&w, 0xf000);
    unsigned lenat = w.n; w32(&w, 0); w32(&w, 1);
    wkey(&w, "name"); wstr(&w, name);
    unsigned len = w.n - lenat - 4; memcpy(w.b + lenat, &len, 4);
    memcpy(q.x, w.b, w.n);
    q.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
    q.h.msgh_size = (mach_msg_size_t)(sizeof q.h + w.n);
    q.h.msgh_remote_port = g_up; q.h.msgh_local_port = rp; q.h.msgh_id = ROUTINE_LOOKUP;
    union { mach_msg_header_t h; unsigned char b[4096]; } a;
    memset(&a, 0, sizeof a.h);
    kern_return_t kr = mach_msg(&q.h, MACH_SEND_MSG, q.h.msgh_size, 0, MACH_PORT_NULL, 5000, MACH_PORT_NULL);
    if (!kr) kr = mach_msg(&a.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof a, rp, 5000, MACH_PORT_NULL);
    mach_port_t p = MACH_PORT_NULL;
    if (!kr && (a.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) && ((mach_msg_body_t *)(&a.h + 1))->msgh_descriptor_count >= 1)
        p = ((mach_msg_port_descriptor_t *)((mach_msg_body_t *)(&a.h + 1) + 1))->name;
    if (getenv("WSHOST_TRACE")) fprintf(stderr, "wshost: upstream look-up \"%s\": kr 0x%x port 0x%x\n", name, kr, p);
    mach_port_mod_refs(mach_task_self(), rp, MACH_PORT_RIGHT_RECEIVE, -1);
    if (kr || p == MACH_PORT_NULL) return 0;
    fprintf(stderr, "wshost: look-up \"%s\": upstream\n", name);
    reply_lookup(reply, p, rpid, rver);
    mach_port_deallocate(mach_task_self(), p);
    return 1;
}
static void serve_one(int ms)
{
    union { mach_msg_header_t h; char b[65536]; } m;
    memset(&m, 0, sizeof m.h);
    kern_return_t kr = mach_msg(&m.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT | MACH_RCV_LARGE |
                                MACH_RCV_TRAILER_TYPE(MACH_MSG_TRAILER_FORMAT_0) | MACH_RCV_TRAILER_ELEMENTS(MACH_RCV_TRAILER_AUDIT), 0, sizeof m, g_set, ms, MACH_PORT_NULL);
    if (kr) { if (kr != MACH_RCV_TIMED_OUT) fprintf(stderr, "wshost: recv 0x%x\n", kr); return; }
    const mach_msg_audit_trailer_t *tr = (const mach_msg_audit_trailer_t *)(m.b + ((m.h.msgh_size + 3) & ~3u));
    if (m.h.msgh_local_port != g_boot) { ws_request(&m.h, (unsigned)tr->msgh_audit.val[5]); mach_msg_destroy(&m.h); return; }
    /* the bootstrap port: libxpc's launchd routines */
    unsigned id = m.h.msgh_id, off = sizeof m.h;
    const mach_msg_audit_trailer_t *at = (const mach_msg_audit_trailer_t *)(m.b + ((m.h.msgh_size + 3) & ~3u));
    unsigned rpid = at->msgh_audit.val[5], rver = at->msgh_audit.val[7];
    if (m.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) off += 4 + 12 * ((mach_msg_body_t *)(&m.h + 1))->msgh_descriptor_count;
    const char *name = off < m.h.msgh_size ? dict_string((unsigned char *)&m + off, m.h.msgh_size - off, "name") : NULL;
    int can_reply = MACH_MSGH_BITS_REMOTE(m.h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND_ONCE;
    if (name && (id == ROUTINE_LOOKUP || id == ROUTINE_LOOKUP_DOMAIN) && !strcmp(name, WS_NAME) && can_reply) {
        fprintf(stderr, "wshost: look-up \"%s\"\n", name);
        reply_lookup(m.h.msgh_remote_port, g_svc, rpid, rver);
    } else if (name && (id == ROUTINE_LOOKUP || id == ROUTINE_LOOKUP_DOMAIN) && !strcmp(name, VD_NAME) && can_reply) {
        fprintf(stderr, "wshost: look-up \"%s\"\n", name);
        reply_lookup(m.h.msgh_remote_port, g_vdsvc, rpid, rver);
    } else if (name && (id == ROUTINE_LOOKUP || id == ROUTINE_LOOKUP_DOMAIN) && !strcmp(name, CA_NAME) && can_reply) {
        fprintf(stderr, "wshost: look-up \"%s\"\n", name);
        reply_lookup(m.h.msgh_remote_port, g_casvc, rpid, rver);
    } else if (name && id == ROUTINE_REGISTER && !strcmp(name, "com.apple.tsm.portname") && can_reply) {
        fprintf(stderr, "wshost: register \"%s\": accepted\n", name);
        reply_empty(m.h.msgh_remote_port);
    } else if (id == ROUTINE_SELF_GET && can_reply) {
        fprintf(stderr, "wshost: launchd routine 0x%x (self get): out \"Background\"\n", id);
        reply_simple(m.h.msgh_remote_port, rpid, rver, 0, "Background");
    } else if (name && (id == ROUTINE_LOOKUP || id == ROUTINE_LOOKUP_DOMAIN) && can_reply && up_lookup(name, rpid, rver, m.h.msgh_remote_port)) {
        ;   /* 14.INIX-892: a service of the upstream bootstrap (lsd, coreservicesd: Apple's own daemons under lshost), looked up for the client */
    } else if (name && (id >> 24) == 0x40 && can_reply) {
        fprintf(stderr, "wshost: unknown \"%s\" (0x%x)\n", name, id);
        reply_simple(m.h.msgh_remote_port, rpid, rver, 3, NULL);
    } else if (can_reply && (id >> 24) == 0x40) {
        /* 14.INIX-821: a launchd routine that carries no name ({handle, type 7, port, domain-port}: 0x400000cb, sent by AppKit after the dock look-up fails): "no such service",
         * as for an unknown name, so that the client does not wait for a reply that never comes */
        fprintf(stderr, "wshost: unknown launchd routine 0x%x (size %u): error 3\n", id, m.h.msgh_size);
        reply_simple(m.h.msgh_remote_port, rpid, rver, 3, NULL);
    } else {
        fprintf(stderr, "wshost: launchd routine 0x%x refused (size %u, reply %d)\n", id, m.h.msgh_size, can_reply);
        if (getenv("WSHOST_TRACE")) { fprintf(stderr, "wshost:   bytes "); for (unsigned k = off; k < m.h.msgh_size && k < off + 200; k++) fprintf(stderr, "%02x", (unsigned char)m.b[k]); fputc('\n', stderr); }
    }
    m.h.msgh_remote_port = MACH_PORT_NULL;   /* a reply was sent, or the request is dropped: the client sees its reply right die */
    mach_msg_destroy(&m.h);
}

static volatile sig_atomic_t g_child_pid, g_stop_sig;
static void end_on_signal(int sig)
{
    g_stop_sig = sig;
    pid_t p = (pid_t)g_child_pid;
    if (p > 0) kill(p, sig);
}

int main(int argc, char **argv)
{
    signal(SIGTERM, end_on_signal); signal(SIGINT, end_on_signal);
    setvbuf(stdout, NULL, _IONBF, 0); setvbuf(stderr, NULL, _IONBF, 0);
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &g_boot);
    mach_port_insert_right(mach_task_self(), g_boot, g_boot, MACH_MSG_TYPE_MAKE_SEND);
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_PORT_SET, &g_set);
    mach_port_insert_member(mach_task_self(), g_boot, g_set);
    make_ports();
    task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &g_up);   /* before it is replaced below */
    kern_return_t kr = task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, g_boot);
    if (kr) { fprintf(stderr, "wshost: task_set_special_port 0x%x\n", kr); return 1; }
    /* 10.INIX-804: --serve runs as a long-lived session daemon (scripts/darwinuser/session.sh) with no spawned client,
     * publishing g_boot via DXRUN_BOOTSTRAP_PUBLISH and forwarding non-WindowServer look-ups to g_up (lshost). */
    if (argc == 2 && !strcmp(argv[1], "--serve")) {
        fprintf(stderr, "wshost: serving\n");
        while (!g_stop_sig) { serve_one(200); vd_poll(); conn_reap(); }
        for (int i = 0; i < MAXWIN; i++) win_free(&wins[i]);
        return 0;
    }
    char **av = argv + 1, *env[512]; int ne = 0;
    for (; *av && strchr(*av, '=') && **av != '/'; av++) if (ne < 255) env[ne++] = *av;   /* NAME=VALUE words: the client only */
    if (!*av) { fprintf(stderr, "usage: wshost [--serve | [NAME=VALUE...] CLIENT [ARG...]]\n"); return 2; }
    for (char **q = environ; *q && ne < 511; q++) {
        int dup = 0; size_t kl = strcspn(*q, "=");
        for (int k = 0; k < ne && !dup; k++) dup = !strncmp(env[k], *q, kl + 1);
        if (!dup) env[ne++] = *q;
    }
    env[ne] = NULL;
    pid_t pid;
    int e = posix_spawn(&pid, av[0], NULL, NULL, av, env);
    if (e) { fprintf(stderr, "wshost: spawn %s: %d\n", av[0], e); return 1; }
    g_child_pid = pid;
    fprintf(stderr, "wshost: spawned %s pid %d\n", av[0], pid);
    int st = 0;
    for (;;) {
        serve_one(200); vd_poll();
        if (waitpid(pid, &st, WNOHANG) == pid) break;
        if (g_stop_sig) {
            kill(pid, (int)g_stop_sig);
            for (int k = 0; k < 20; k++) {
                if (waitpid(pid, &st, WNOHANG) == pid) goto reaped;
                usleep(100000);
            }
            if (waitpid(pid, &st, WNOHANG) != pid) {
                fprintf(stderr, "wshost: pid %d still up after signal %d: SIGKILL\n", pid, (int)g_stop_sig);
                kill(pid, SIGKILL);
                waitpid(pid, &st, 0);
            }
            break;
        }
    }
reaped:
    g_child_pid = 0;
    for (int k = 0; k < 5; k++) serve_one(0);   /* what the client sent just before it exited */
    vd_poll();
    for (int i = 0; i < MAXWIN; i++) win_free(&wins[i]);
    unsigned long total = 0;
    for (unsigned i = 0; i < sizeof g_count / sizeof g_count[0]; i++) if (g_count[i]) { fprintf(stderr, "wshost: routine %u answered %lu times\n", 29000 + i, g_count[i]); total += g_count[i]; }
    if (g_vdcreated) fprintf(stderr, "wshost: virtual displays created %u released %u\n", g_vdcreated, g_vdreleased);
    fprintf(stderr, "wshost: client exited status 0x%x after %lu WindowServer requests\n", st, total);
    if (g_stop_sig) { signal((int)g_stop_sig, SIG_DFL); raise((int)g_stop_sig); }
    return WIFEXITED(st) ? WEXITSTATUS(st) : 1;
}
