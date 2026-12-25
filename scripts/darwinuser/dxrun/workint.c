/* 10.INIX-842: work_interval_ctl (BSD 499), as the Mac answers it (tests/work_interval.rs, Mac oracle runs on xcode27).
 * UIKitCore's _UIQOSProcessingBegin (SpringBoard's update cycle) aborts with NSInternalInconsistencyException 'Failed to create work
 * interval' when CREATE2 fails. dxrun has no scheduler: a work interval here is a record (id, flags, port, the threads that joined it) and
 * nothing more; no scheduler effect, results as on the Mac. Operation and flag names: XNU bsd/sys/work_interval.h. */
#include "dx.h"

#define OP_CREATE 1     /* deprecated: ENOTSUP */
#define OP_DESTROY 2
#define OP_NOTIFY 3
#define OP_CREATE2 4
#define OP_JOIN 5
#define OP_GET_FLAGS 9
#define OP_SET_NAME 0xa

#define F_JOINABLE 0x1
#define F_GROUP 0x2
#define F_UNRESTRICTED 0x4
#define F_AUTO_JOIN 0x8
#define F_KNOWN 0x1ffu
#define T_MASK 0xf0000000u
#define T_DEFAULT 0u
#define T_COREAUDIO (1u << 28)
#define T_CA_CLIENT (3u << 28)

#define EPERM_ 1
#define EINVAL_ 22
#define EALREADY_ 37
#define ENOTSUP_ 45

struct wi { u64 id; u32 flags; u32 port; int live; };
#define NWI 1024
static struct wi wis[NWI];
static u64 next_id = 1;
static int ca_client; /* XNU: one CA_CLIENT work interval per task */
static dx_lock_t lock; DX_LOCKREF(lock, "workint_lock"); /* 10.INIX-827 */

static int entitled(void)
{
    static int e = -1;
    if (e < 0) e = dx_cs_entitled("com.apple.private.kernel.work-interval");
    return e;
}

static struct wi *by_id(u64 id) { for (int i = 0; i < NWI; i++) if (wis[i].live && wis[i].id == id) return &wis[i]; return NULL; }

static long create2(u64 *a)
{
    if (!a[2] || a[3] != 16) return -EINVAL_;
    u8 *blk = (u8 *)a[2];
    u32 flags = *(u32 *)(blk + 12), type = flags & T_MASK;
    struct dx_thread *t = dx_self();
    DX_TRACE(1, "dxrun: work_interval_ctl CREATE2 flags 0x%x (type %u%s%s%s) id-in 0x%lx port-in 0x%x\n", flags, type >> 28,
             flags & F_JOINABLE ? ", joinable" : "", flags & F_GROUP ? ", group" : "", flags & F_UNRESTRICTED ? ", unrestricted" : "",
             *(u64 *)blk, *(u32 *)(blk + 8));
    if (!entitled()) {
        /* Mac: CA_CLIENT on its own (UIKit's and AppKit's interval; SpringBoard sends 0x30000000, R3 run 40) needs no entitlement */
        if (!(flags & F_UNRESTRICTED) && type != T_CA_CLIENT) return -EPERM_;
        if (flags & F_UNRESTRICTED)
            if ((type != T_DEFAULT && type != T_COREAUDIO && type != T_CA_CLIENT) || !(flags & F_GROUP)) return -EINVAL_;
    }
    if ((flags & ~(F_KNOWN | T_MASK)) || (flags & F_AUTO_JOIN)) return -EINVAL_;
    if (type == T_CA_CLIENT && ((flags & F_GROUP) || ca_client)) return -EALREADY_;
    if (!(flags & F_JOINABLE) && t && t->wi_id) return -EALREADY_; /* not joinable: the creating thread goes in, and it is in one already */
    dx_lock(&lock);
    int s = -1;
    for (int i = 0; i < NWI; i++) if (!wis[i].live) { s = i; break; }
    if (s < 0) { dx_unlock(&lock); return -EALREADY_; }
    struct wi *w = &wis[s];
    w->id = next_id++; w->flags = flags; w->port = 0; w->live = 1;
    if (type == T_CA_CLIENT) ca_client = 1;
    dx_unlock(&lock);
    if (flags & F_JOINABLE) w->port = dx_wi_port_new(s);
    else if (t) t->wi_id = w->id; /* the creating thread is in it */
    *(u64 *)blk = w->id; *(u32 *)(blk + 8) = w->port; *(u32 *)(blk + 12) = flags;
    DX_TRACE(1, "dxrun: work_interval_ctl CREATE2 -> id 0x%lx port 0x%x\n", w->id, w->port);
    return 0;
}

long dx_work_interval_ctl(u64 *a)
{
    u32 op = (u32)a[0];
    struct dx_thread *t = dx_self();
    switch (op) {
    case OP_CREATE2: return create2(a);
    case OP_NOTIFY: /* struct work_interval_notification, 40 bytes; only a thread in the interval notifies */
        if (a[3] != 40 || !a[2]) return -EINVAL_;
        return t && a[1] && t->wi_id == a[1] ? 0 : -EINVAL_;
    case OP_DESTROY: { /* the calling thread leaves the interval it is in; it must be the one named */
        if (!a[1] || !t || t->wi_id != a[1]) return -EINVAL_;
        t->wi_id = 0;
        dx_lock(&lock); struct wi *w = by_id(a[1]); if (w && !w->port) w->live = 0; dx_unlock(&lock);
        return 0; }
    case OP_JOIN: { /* arg: the interval's port name; MACH_PORT_NULL leaves */
        if (!a[1]) { if (t) t->wi_id = 0; return 0; }
        int s = dx_wi_port_slot((u32)a[1]);
        if (s < 0 || !wis[s].live) return -EINVAL_;
        if ((wis[s].flags & T_MASK) == T_COREAUDIO) return -EINVAL_; /* XNU: a COREAUDIO interval takes realtime threads only; dxrun has none */
        if (t) t->wi_id = wis[s].id;
        return 0; }
    case OP_GET_FLAGS: { /* the port name in the id argument; wicp_create_flags of the 16-byte create block out (Mac) */
        if (a[3] != 16 || !a[2]) return -EINVAL_;
        u8 *blk = (u8 *)a[2];
        int s = dx_wi_port_slot((u32)a[1]);
        if (s < 0 || !wis[s].live) return -EINVAL_;
        *(u32 *)(blk + 12) = wis[s].flags;
        return 0; }
    case OP_SET_NAME: return -EINVAL_; /* the Mac's answer to a 64-byte name, the only form on record */
    default: return -ENOTSUP_; /* OP_CREATE (deprecated) and the rest */
    }
}
