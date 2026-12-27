/* Mach IPC in user space: one port name space for the process, message queues, port sets, semaphores, and the
 * kernel objects (task, thread, host, clock) served by an in-process MIG server. Message formats and MIG ids are
 * those of the macOS SDK's generated headers (mach/task.h, mach/mach_host.h, ...). */
#include "dx.h"
#include "iokit.h"
#include "mktimer.h"

#define KERN_SUCCESS 0
#define KERN_INVALID_ADDRESS 1
#define KERN_PROTECTION_FAILURE 2
#define KERN_NO_SPACE 3
#define KERN_INVALID_ARGUMENT 4
#define KERN_FAILURE 5
#define KERN_RESOURCE_SHORTAGE 6
#define MIG_BAD_ARGUMENTS (-304)
#define KERN_NO_ACCESS 8
#define KERN_NAME_EXISTS 13
#define KERN_ABORTED 14
#define KERN_INVALID_NAME 15
#define KERN_INVALID_TASK 16
#define KERN_INVALID_RIGHT 17
#define KERN_INVALID_VALUE 18
#define KERN_UREFS_OVERFLOW 19
#define KERN_INVALID_CAPABILITY 20
#define KERN_NOT_SUPPORTED 46
#define KERN_OPERATION_TIMED_OUT 49
#define KERN_NOT_FOUND 56
#define MIG_BAD_ID (-303)
#define MACH_SEND_INVALID_DEST 0x10000003
#define MACH_SEND_TIMED_OUT 0x10000004
#define MACH_SEND_INVALID_REPLY 0x10000009
#define MACH_SEND_INVALID_RIGHT 0x1000000a
#define MACH_SEND_INVALID_HEADER 0x10000010
#define MACH_RCV_INVALID_NAME 0x10004002
#define MACH_RCV_TIMED_OUT 0x10004003
#define MACH_RCV_TOO_LARGE 0x10004004
#define MACH_RCV_INTERRUPTED 0x10004005
#define MACH_RCV_PORT_DIED 0x10004009
#define MACH_RCV_PORT_CHANGED 0x10004006

#define MT_PORT_NAME 15
#define MT_MOVE_RECEIVE 16
#define MT_MOVE_SEND 17
#define MT_MOVE_SEND_ONCE 18
#define MT_COPY_SEND 19
#define MT_MAKE_SEND 20
#define MT_MAKE_SEND_ONCE 21
#define MT_DISPOSE_RECEIVE 24
#define MT_DISPOSE_SEND 25
#define MT_DISPOSE_SEND_ONCE 26

#define MSGH_COMPLEX 0x80000000u
#define EXC_TYPES_COUNT 14
#define EXC_MASK_VALID ((1u << EXC_TYPES_COUNT) - 2)
#define EXCEPTION_DEFAULT 1
#define EXCEPTION_STATE 2
#define EXCEPTION_STATE_IDENTITY 3
#define MACH_EXCEPTION_CODES 0x80000000u
#define ARM_THREAD_STATE64 6
#define ARM_THREAD_STATE64_COUNT 68

struct exc_action { u32 port, behavior, flavor; };
struct exc_table { struct exc_action actions[EXC_TYPES_COUNT]; };

enum { P_FREE, P_NORMAL, P_SET, P_TASK, P_THREAD, P_HOST, P_CLOCK, P_SEMA, P_TIMER, P_DEAD, P_IOKIT, P_MEMENTRY /* 10.INIX-670 */, P_BOOTSTRAP /* 10.INIX-688 */,
       P_RTASK, P_RTHREAD, P_EXCREPLY /* 10.INIX-705: another process's task and thread ports, an exception's reply port (dbg.c) */,
       P_IDTOKEN /* 10.INIX-708: a task identity token of this task (task_create_identity_token) */,
       P_FILEPORT /* 10.INIX-731: a fileport of this task (fileport_makeport) */,
       P_WORKINTERVAL /* 10.INIX-842: a joinable work interval of this task (work_interval_ctl CREATE2); io: its slot in workint.c */,
       P_EVENTLINK /* 14.INIX-789: a mach_eventlink endpoint (mach_eventlink_create); shared via memfd across tasks */ };

/* spid, sver: the sender's audit pid and pidversion, for the receiver's trailer (10.INIX-670) */
int dx_kport_obj(u32 name, int k);
struct qmsg { struct qmsg *next; u32 size; u32 seqno; u32 spid, sver; u8 data[]; };
/* machbroker operations (machbroker/broker.go) */
enum {
    BK_HELLO = 1, BK_ATTACH = 2, BK_EXPORT = 3, BK_ADOPT = 4, BK_SEND = 5, BK_DESTROY = 6,
    BK_RELEASE = 7, BK_ARM = 8, BK_FORWARD = 9, BK_FLUSHED = 10, BK_GIFT = 11, /* 10.INIX-659 */
    BK_IDENTIFY = 12, BK_FORWARD_FROM = 13, BK_MEMPUT = 14, BK_MEMGET = 15, /* 10.INIX-670 */
    BK_PORT_DESTROYED = 16, /* mo-76p7c2 */
    BK_DELIVER = 64, BK_DEAD = 65, BK_MOVED = 66, BK_NOSENDERS = 67, BK_DELIVER_FROM = 68
};
struct dx_port {
    int kind;
    u32 srefs, sorefs; int recv; u32 mscount, seqno, qlimit; u64 context; u64 guard;
    struct qmsg *head, *tail; int qlen;
    volatile int seq;
    u32 psets[16]; int npsets; /* names of the port sets that hold this port: a port may be in several (CFRunLoop keeps its wake port in one set per mode) */
    u32 *members; int nmembers, capmembers;
    volatile int sema;
    struct dx_thread *thread;
    struct exc_table *exceptions; /* P_THREAD, allocated on first registration */
    u32 exc_refs; /* send rights held by exception actions, outside guest urefs */
    /* 10.INIX-659: notification requests, each the name of a send-once right this space holds for it (mach_port_request_notification).
     * dnreq is the entry's one request slot (dead-name, or send-possible when spreq); nsreq and pdreq belong to the receive right. */
    u32 nsreq, dnreq, pdreq; int spreq; u8 pd_bk; /* pd_bk: pdreq registered with machbroker (mo-76p7c2) */
    /* mo-4zvmmv: how many of sorefs belong to pending notification requests. xnu keeps such a right in the kernel, never in the space, so no call of
     * the program drops, moves or sees it. Without the count, two ports that watch each other for MACH_NOTIFY_DEAD_NAME (the ring buffer pairs of the
     * visionOS runtime's wakeboardd) lost their requests when the program gave back a send right with mach_port_deallocate: the request's right went
     * first, and each port got a false MACH_NOTIFY_SEND_ONCE. */
    u32 kso;
    u32 grants; /* remote entry: send rights the broker counts for this process (released when srefs reaches 0) */
    u64 timer_deadline; int timer_armed;
    void (*kq_hook)(u32 name);
    int flags;
    u64 gid;    /* 10.INIX-622: broker id once a right to this port left the process; 0: local only */
    int remote; /* the receive right lives in another dxrun (this entry holds send or send-once rights only) */
    int io;     /* P_IOKIT: index of the object in iokit.c (10.INIX-663) */
    /* 10.INIX-670: a memory entry's bytes (P_MEMENTRY: its own copy; a remote entry: the copy MEMGET fetched), mmap'd, and the data
     * offset of the first byte into the first page (MAP_MEM_USE_DATA_ADDR) */
    u8 *mem; u64 memsize, memoff;
    u64 srcaddr; /* 10.INIX-708: P_MEMENTRY made from this task's memory: the address it names (0: its own pages, p->mem) */
    u32 tpid;   /* 12.INIX-697: P_TASK: 0 for this task; else the pid of another process whose task name port this is (task_name_for_pid) */
    u8 gen, gstep; /* 10.INIX-853: the name's generation (bits 2-7 of the low byte) and the index of its step; kept when the entry is freed */
    int fpfd;   /* 10.INIX-731: P_FILEPORT: dxrun's own duplicate of the descriptor (above 900, close-on-exec) */
    /* 10.INIX-860: P_MEMENTRY with DXRUN_TASKTOKENS: the memfd that holds the entry's pages (dxrun's own descriptor, above 900), the offset
     * of its first page there and the VM_PROT_* of the pages; memfd 0: none. DXK_ENTRY answers with it, so the entry keeps its memory as
     * xnu's does: a plain entry shares the maker's pages from the moment it is made and outlives the range; a MAP_MEM_VM_COPY one owns its copy */
    int memfd; u64 memfdoff; u32 memfdprot; int memcopy;
    struct dx_shsema_ref *shsema; /* 10.INIX-951: shared futex page when a P_SEMA leaves the task (creator and remote holders) */
    struct dx_evlink_ref *evlink; /* 14.INIX-789: shared futex page for a mach_eventlink pair (side = evside: 0 or 1) */
    u8 evside;
};

#define MAXPORTS 65536
static struct dx_port *ports;
static int nports;
static u64 free_bm[MAXPORTS / 64];   /* 14.806: 2-level bitmap of P_FREE indices (lowest-index-first O(1) reuse) */
static u64 free_hi[MAXPORTS / 4096]; /* bit b of free_hi[w >> 6] is set iff free_bm[w] != 0 */
DX_LOCK(ipc);
/* 10.INIX-827: held across fork/posix_spawn clone (dx_fork_locks) */
void dx_ipc_atfork(int take)
{
    if (take) { dx_lock(&ipc); dx_mktimer_atfork(1); }
    else { dx_mktimer_atfork(0); dx_unlock(&ipc); }
}
static u32 task_name, host_name, clock_name;
static struct exc_table task_exceptions;
static u32 special[12];  /* task special ports by TASK_*_PORT number, 10.INIX-659 (4: TASK_BOOTSTRAP_PORT) */
static u32 registered[3]; /* mach_ports_register (TASK_PORT_REGISTER_MAX) */
#define boot_name special[4]
static void bk_init(void);
static int bk_destroy(struct dx_port *p);
static long bk_call(u32 op, const void *p1, u32 n1, const void *p2, u32 n2, void *resp, u32 rcap);
static int bk_send(u32 op, u32 *hdr, u8 *buf, u32 size, u32 dd, u32 rd);
static int bk_inline, bk_pump(i64 ns);
static int bk_export(u32 name, u32 disp, u64 *gid, u32 *flags);
static void publish_bootstrap(u32 name);
static void bk_flush(void);
static void defer_rel(struct dx_port *p, u32 ns, u32 nso);
static void defer_ns(u32 name, int firezero);
static void defer_so(u32 name);
static void defer_pd(u32 name);
static void bk_clear_pd(struct dx_port *p);
static void kdeliver(u32 to, u32 *m, u32 size);
static void qmsg_release(struct qmsg *m);
static void kreply(u32 rport, struct qmsg *q);
static void ksrv_start(void);
static int xtask_remote(u32 name);
static int xtask_call(u32 task, u32 id, const u32 *args, u32 words, u32 *out, u32 outwords);
static int xtask_share(u64 addr, u64 size, u32 *out);
static int remap_own(u64 src, u64 size, u64 *addrp, u64 mask, int fl, u32 *protp);
static int mementry_memfd(struct dx_port *p, u32 name, u64 base, int copy);
static int xtask_map_shared(u32 src_task, u64 *addrp, u64 size, u64 mask, int fl, u64 src, int copy, u32 *protp);
static int xtask_map_entry(u32 entry, u64 *addrp, u64 size, u64 mask, int fl, u64 off, int copy, u32 *protp, u32 want);
#define DXK_PID 0x44580001u   /* dxrun's own requests between the dxruns of two tasks (10.INIX-708): the pid behind a task port */
#define DXK_SHARE 0x44580002u /* make a range of this task shared (a memfd) and name it for another process */
#define DXK_ENTRY 0x44580003u /* the same for the memory a memory entry of this task names */
#define DXK_FILE 0x44580004u  /* 10.INIX-731: put the open file behind a fileport of this task into the caller's socket */
#define DXK_SEMA 0x44580005u  /* 10.INIX-951: the tid and memfd behind a semaphore of this task, shared via futex */
#define DXK_EVLINK 0x44580006u /* 14.INIX-789: the tid, memfd and side (0/1) behind a mach_eventlink port of this task */

/* 14.INIX-789: shared eventlink page mapped MAP_SHARED across tasks (creator and remote holders of either side).
 * Each side i in {0,1} has its own signal counter count[i] and futex word seq[i]; signaling side s increments
 * the opposite side (s^1) and wakes it, while waiting on side s blocks until count[s] > wait_count. */
struct dx_evlink {
    volatile u64 count[2];
    volatile int seq[2];
    volatile int dead;
};
struct dx_evlink_ref { struct dx_evlink *e; int refs; int memfd; };
static void evlink_put(struct dx_evlink_ref *r)
{
    if (!r) return;
    if (__atomic_sub_fetch(&r->refs, 1, __ATOMIC_ACQ_REL) == 0) {
        if (r->memfd > 0) lsys1(L_close, r->memfd);
        lsys2(L_munmap, (u64)r->e, 4096);
        dx_free(r);
    }
}
static void evlink_kill(struct dx_evlink_ref *r)
{
    __atomic_store_n(&r->e->dead, 1, __ATOMIC_RELEASE);
    for (int i = 0; i < 2; i++) {
        __atomic_add_fetch(&r->e->seq[i], 1, __ATOMIC_SEQ_CST);
        lsys6(L_futex, &r->e->seq[i], L_FUTEX_WAKE, 0x7fffffff, 0, 0, 0);
    }
}

/* 10.INIX-951: shared semaphore page mapped MAP_SHARED in both creator and receiver tasks */
struct dx_shsema { volatile int count, seq, dead, all_gen; };
struct dx_shsema_ref { struct dx_shsema *s; int refs; };
static void shsema_put(struct dx_shsema_ref *r)
{
    if (!r) return;
    if (__atomic_sub_fetch(&r->refs, 1, __ATOMIC_ACQ_REL) == 0) {
        lsys2(L_munmap, (u64)r->s, 4096);
        dx_free(r);
    }
}
static void shsema_kill(struct dx_shsema_ref *r)
{
    __atomic_store_n(&r->s->dead, 1, __ATOMIC_RELEASE);
    __atomic_add_fetch(&r->s->seq, 1, __ATOMIC_SEQ_CST);
    lsys6(L_futex, &r->s->seq, L_FUTEX_WAKE, 0x7fffffff, 0, 0, 0);
}
/* 14.806: open-addressed hash table mapping broker gid -> port index (under ipc lock). */
static struct { u64 gid; int idx; } *gid_tab;
static u32 gid_cap, gid_len, gid_used; /* gid_len = live entries, gid_used = live + tombstones (idx == -1) */
static inline u32 gid_hash(u64 g)
{
    g ^= g >> 33;
    g *= 0xff51afd7ed558ccdul;
    g ^= g >> 33;
    return (u32)g;
}
static void gid_rehash(u32 new_cap)
{
    typeof(gid_tab) nt = dx_calloc((size_t)new_cap * sizeof *nt);
    u32 mask = new_cap - 1;
    for (u32 i = 0; i < gid_cap; i++) {
        if (gid_tab[i].gid && gid_tab[i].idx > 0) {
            u32 s = gid_hash(gid_tab[i].gid) & mask;
            while (nt[s].gid) s = (s + 1) & mask;
            nt[s] = gid_tab[i];
        }
    }
    if (gid_tab) dx_free(gid_tab);
    gid_tab = nt;
    gid_cap = new_cap;
    gid_used = gid_len;
}
static void gid_tab_clear(void)
{
    if (gid_tab) memset(gid_tab, 0, (size_t)gid_cap * sizeof *gid_tab);
    gid_len = 0;
    gid_used = 0;
}
static void gid_tab_remove(u64 gid)
{
    if (!gid || !gid_cap) return;
    u32 mask = gid_cap - 1;
    u32 s = gid_hash(gid) & mask;
    for (u32 n = 0; n < gid_cap; n++) {
        u32 slot = (s + n) & mask;
        if (!gid_tab[slot].gid && gid_tab[slot].idx == 0) return;
        if (gid_tab[slot].gid == gid && gid_tab[slot].idx > 0) {
            gid_tab[slot].gid = 0;
            gid_tab[slot].idx = -1;
            gid_len--;
            return;
        }
    }
}
static void gid_tab_insert(u64 gid, int idx)
{
    if (!gid || idx <= 0) return;
    if (!gid_cap) gid_rehash(256);
    else if ((gid_used + 1) * 10 >= gid_cap * 7) gid_rehash(gid_len * 2 >= gid_cap ? gid_cap * 2 : gid_cap);
    u32 mask = gid_cap - 1;
    u32 s = gid_hash(gid) & mask;
    u32 tomb = gid_cap;
    for (u32 n = 0; n < gid_cap; n++) {
        u32 slot = (s + n) & mask;
        if (!gid_tab[slot].gid && gid_tab[slot].idx == 0) {
            u32 dst = tomb < gid_cap ? tomb : slot;
            if (dst == slot) gid_used++;
            gid_tab[dst].gid = gid;
            gid_tab[dst].idx = idx;
            gid_len++;
            return;
        }
        if (gid_tab[slot].idx == -1) {
            if (tomb == gid_cap) tomb = slot;
            continue;
        }
        if (gid_tab[slot].gid == gid) {
            gid_tab[slot].idx = idx;
            return;
        }
    }
}
static void port_set_gid(struct dx_port *p, u64 gid)
{
    if (!p) return;
    if (p->gid == gid) return;
    if (p->gid) gid_tab_remove(p->gid);
    p->gid = gid;
    if (gid) gid_tab_insert(gid, (int)(p - ports));
}

static void port_mark_free(struct dx_port *p)
{
    if (p->kind == P_FREE) return;
    p->kind = P_FREE;
    int idx = (int)(p - ports);
    if (idx <= 0 || idx >= nports) return;
    u32 w = (u32)idx >> 6;
    free_bm[w] |= 1ul << (idx & 63);
    free_hi[w >> 6] |= 1ul << (w & 63);
}

static void dead_free(struct dx_port *p)
{
    p->srefs = 0;
    if (p->exc_refs) return;
    if (p->gid) port_set_gid(p, 0);
    if (p->shsema) { shsema_put(p->shsema); p->shsema = NULL; }
    if (p->evlink) { evlink_put(p->evlink); p->evlink = NULL; }
    port_mark_free(p);
}

/* 10.INIX-853 (14.INIX-809 R3 run 49): port names with a generation, as on the Mac. SDK mach/port.h 189-191: MACH_PORT_INDEX(name) = name >> 8,
 * MACH_PORT_GEN(name) = (name & 0xff) << 24, MACH_PORT_MAKE(index, gen) = index << 8 | gen >> 24. The Mac record (oracle runs 43978718551
 * and 43979221428, fixtures/xpcsync809.c "names:" line, scratch/r3/sigtrap49/oracle/run43979221428.log): a freed entry comes back with the
 * same index and the next generation; the low two bits stay 3; the generation (bits 2-7) steps by a fixed amount until it would pass 0xfc,
 * then starts again at 0 with another step; steps seen 4, 8, 0xc and 0x10. The Mac picks the step at random; dxrun rotates through
 * 4, 8, 0xc, 0x10 in that order, so that runs give the same names every time. Without generations a stale right reached a newer port that
 * had the same name (SpringBoard: "BUG IN CLIENT OF LIBDISPATCH: Reply received on unexpected port"). */
static const u8 gen_steps[4] = { 4, 8, 0xc, 0x10 };
static u32 mkname(int idx) { return ((u32)idx << 8) | ports[idx].gen | 3; }
static struct dx_port *lookup_entry(u32 name)
{
    int idx = (int)(name >> 8);
    if ((name & 3) != 3 || idx <= 0 || idx >= nports || ports[idx].kind == P_FREE || (name & 0xfc) != ports[idx].gen) return NULL;
    return &ports[idx];
}

static struct dx_port *lookup(u32 name)
{
    struct dx_port *p = lookup_entry(name);
    /* An exception action can retain an entry after its guest name is gone. */
    return p && (p->kind != P_DEAD || p->srefs) ? p : NULL;
}
static u32 alloc_port(int kind)
{
    /* one fixed table, reserved but not committed: waiters keep futex words inside entries, so it never moves */
    if (!ports) {
        long r = lsys6(L_mmap, 0, MAXPORTS * sizeof *ports, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_NORESERVE, -1, 0);
        if (r < 0 && r > -4096) dx_fatal("cannot reserve the port table");
        ports = (struct dx_port *)r; nports = 1;
        memset(free_bm, 0, sizeof free_bm);
        memset(free_hi, 0, sizeof free_hi);
    }
    for (int g = 0; g < MAXPORTS / 4096; g++) {
        if (!free_hi[g]) continue;
        int wb = __builtin_ctzll(free_hi[g]);
        int w = (g << 6) + wb;
        int bit = __builtin_ctzll(free_bm[w]);
        int i = (w << 6) + bit;
        free_bm[w] &= ~(1ul << bit);
        if (!free_bm[w]) free_hi[g] &= ~(1ul << wb);
        int seq = ports[i].seq;
        u32 gen = ports[i].gen, st = ports[i].gstep;        /* reuse: the next generation; past 0xfc, generation 0 and the next step */
        gen += gen_steps[st];
        if (gen > 0xfc) { gen = 0; st = (st + 1) & 3; }
        memset(&ports[i], 0, sizeof ports[i]);
        __atomic_store_n(&ports[i].seq, seq + 1, __ATOMIC_RELEASE);
        ports[i].kind = kind; ports[i].qlimit = 5; ports[i].gen = (u8)gen; ports[i].gstep = (u8)st;
        return mkname(i);
    }
    if (nports >= MAXPORTS) dx_fatal("out of Mach port names");
    int i = nports++;
    memset(&ports[i], 0, sizeof ports[i]); ports[i].kind = kind; ports[i].qlimit = 5;
    return mkname(i);
}

u32 dx_task_port(void) { return task_name; }
u32 dx_host_port(void) { return host_name; }
u32 dx_new_thread_port(void)
{
    dx_lock(&ipc); u32 n = alloc_port(P_THREAD); lookup(n)->srefs = 1; dx_unlock(&ipc); return n;
}

void dx_mach_init(void)
{
    dx_lock(&ipc);
    task_name = alloc_port(P_TASK); lookup(task_name)->srefs = 1;
    host_name = alloc_port(P_HOST); lookup(host_name)->srefs = 1;
    clock_name = alloc_port(P_CLOCK); lookup(clock_name)->srefs = 1;
    /* 10.INIX-688: a host-side launchd bootstrap stand-in for a standalone macOS process (no broker, no inherited bootstrap).
     * dxrun owns the receive right and answers libxpc's pipe look-ups itself (bootstrap_server). It is opt-in
     * (DXRUN_BOOTSTRAP_SELF) so the byte-compared xctest cells and the simulator broker path are untouched. */
    if (dx.boot_self && !dx.broker && !dx.boot_gid) { special[4] = alloc_port(P_BOOTSTRAP); lookup(special[4])->srefs = 1; lookup(special[4])->recv = 1; }
    dx_unlock(&ipc);
    struct dx_thread *t = dx_self();
    if (t && !t->port) t->port = dx_new_thread_port();
    if (dx.broker) bk_init();
}

static void wake(struct dx_port *p)
{
    __atomic_add_fetch(&p->seq, 1, __ATOMIC_SEQ_CST);
    dx_futex_wake(&p->seq, 0x7fffffff);
    for (int i = 0; i < p->npsets; i++) { struct dx_port *s = lookup(p->psets[i]); if (s) { __atomic_add_fetch(&s->seq, 1, __ATOMIC_SEQ_CST); dx_futex_wake(&s->seq, 0x7fffffff); } }
}

static void destroy_port(u32 name);

static void leave_set(struct dx_port *m, u32 member, u32 set)
{
    struct dx_port *s = lookup(set);
    if (s) for (int i = 0; i < s->nmembers; i++) if (s->members[i] == member) { s->members[i] = s->members[--s->nmembers]; break; }
    for (int i = 0; i < m->npsets; i++) if (m->psets[i] == set) { m->psets[i] = m->psets[--m->npsets]; break; }
}

/* the send-once rights the program itself holds under this name (mo-4zvmmv) */
static u32 own_so(struct dx_port *p) { return p->sorefs > p->kso ? p->sorefs - p->kso : 0; }

/* ---- notifications (10.INIX-659) ----
 * Messages as osfmk/ipc/ipc_notify.c sends them, in the receiver's form: MACH_MSGH_BITS(0, MOVE_SEND_ONCE), the request's send-once right as
 * the destination, mach_msg_id MACH_NOTIFY_*; dead-name, port-deleted and send-possible carry NDR + the name, no-senders NDR + mscount. */
enum { N_PORT_DELETED = 65, N_SEND_POSSIBLE = 66, N_PORT_DESTROYED = 69, N_NO_SENDERS = 70, N_SEND_ONCE = 71, N_DEAD_NAME = 72 };
static void note_word(u32 to, u32 id, u32 val)
{
    u32 m[9] = { MT_MOVE_SEND_ONCE << 8, 36, 0, to, 0, id, 0, 1, val };
    kdeliver(to, m, 36);
}
static void note_sendonce(u32 to)
{
    u32 m[6] = { MT_MOVE_SEND_ONCE << 8, 24, 0, to, 0, N_SEND_ONCE };
    kdeliver(to, m, 24);
}

/* the entry's name became a dead name: its dead-name (or unfired send-possible) request fires and adds a user reference (ipc_port_destroy ->
 * ipc_port_dnnotify; ipc_right_dncancel) */
static void dead_fire(u32 name, struct dx_port *p)
{
    if (!p->dnreq) return;
    u32 n = p->dnreq; p->dnreq = 0; p->spreq = 0;
    p->srefs++;
    note_word(n, N_DEAD_NAME, name);
}

/* the entry has no rights left: a pending dead-name request becomes a port-deleted notification (ipc_right_destroy, ipc_right_dealloc) */
static void entry_free(u32 name, struct dx_port *p)
{
    if (p->exc_refs) return;
    if (p->dnreq && p->kind != P_DEAD) { u32 n = p->dnreq; p->dnreq = 0; note_word(n, N_PORT_DELETED, name); }
    p = lookup(name);
    if (p && p->kind != P_FREE && !p->recv && !p->srefs && !p->sorefs) destroy_port(name);
}

/* no-senders: the receive right is here, no send right is left in this space, and (for a global port) none elsewhere (ipc_port_release_send) */
static void ns_fire(u32 name, struct dx_port *p)
{
    if (!p->recv || !p->nsreq || p->srefs || p->exc_refs) return;
    u32 n = p->nsreq; p->nsreq = 0;
    note_word(n, N_NO_SENDERS, p->mscount);
    (void)name;
}

/* a send right of this space went away */
static void send_dropped(u32 name, struct dx_port *p)
{
    if (p->srefs || p->exc_refs) return;
    if (p->remote && p->kind == P_NORMAL) { if (p->grants) { defer_rel(p, p->grants, 0); p->grants = 0; } }
    else if (p->recv && p->nsreq) { if (p->gid) defer_ns(name, 1); else ns_fire(name, p); }
}
static void release_send(u32 name, struct dx_port *p)
{
    if (p->srefs) p->srefs--;
    send_dropped(name, p);
}

/* mo-4zvmmv: the last send right of a fileport went here (ipc held). One that other tasks can name keeps its file until their rights go too, as a memory entry its pages */
static void fileport_dropped(u32 name, struct dx_port *p) { if (p->gid) defer_ns(name, 1); else destroy_port(name); }

/* a send-once right destroyed unused: its port gets MACH_NOTIFY_SEND_ONCE (from the broker when the port is in another process) */
static void sendonce_dropped(u32 name, struct dx_port *p)
{
    if (!own_so(p)) return;
    if (p->remote && p->kind == P_NORMAL) { p->sorefs--; defer_rel(p, 0, 1); }
    else if (p->kind == P_DEAD) p->sorefs--;
    else { p->kso++; note_sendonce(name); } /* the right goes to the kernel, which sends the notification on it */
}

static void drain_queue(struct dx_port *p)
{
    while (p->head) {
        struct qmsg *m = p->head; p->head = m->next; if (!p->head) p->tail = NULL; p->qlen--;
        qmsg_release(m); dx_free(m);
    }
}

/* the receive right goes away (ipc_port_destroy): a port-destroyed request gets the right instead; otherwise the no-senders request is
 * destroyed with a send-once notification, queued messages are destroyed with their rights, other processes get dead names, and send
 * rights in this space become a dead name. Returns 1 when the right went to a port-destroyed notification. */
static const char *bk_why;  /* 14.INIX-936 diagnosis: what is destroying a receive right (DXRUN_TRACE 1) */
static int drop_recv(u32 name, struct dx_port *p)
{
    if (p->pdreq) {
        u32 n = p->pdreq; p->pdreq = 0;
        if (p->pd_bk && p->gid) bk_clear_pd(p);
        p->pd_bk = 0;
        struct dx_port *np = lookup(n);
        if (np && n != name && np->kind == P_NORMAL) {
            u32 m[10] = { MSGH_COMPLEX | (MT_MOVE_SEND_ONCE << 8), 40, 0, n, 0, N_PORT_DESTROYED, 1, name, 0, (u32)MT_MOVE_RECEIVE << 16 };
            kdeliver(n, m, 40);
            return 1;
        }
        if (np) note_sendonce(n);
    }
    p = lookup(name);
    if (!p) return 0;
    int preserved = bk_destroy(p);
    p->recv = 0;
    if (p->timer_armed) { p->timer_armed = 0; p->timer_deadline = 0; dx_mktimer_cancel(name); }
    /* 12.INIX-677: the no-senders request can be a send-once right for this same port (trustdFileHelper's listener), and its
     * notification can free the entry: then there is nothing left to drain */
    if (p->nsreq) { u32 n = p->nsreq; p->nsreq = 0; note_sendonce(n); p = lookup(name); if (!p) return 0; }
    drain_queue(p);
    while (p->npsets) leave_set(p, name, p->psets[0]);
    if (preserved) {
        if (p->srefs || p->sorefs || p->exc_refs) { p->remote = 1; p->grants = p->srefs || p->exc_refs ? 1 : 0; }
        else { port_set_gid(p, 0); entry_free(name, p); }
        return 0;
    }
    port_set_gid(p, 0);
    if (p->srefs || p->sorefs || p->exc_refs) { p->kind = P_DEAD; p->srefs += p->sorefs; p->sorefs = p->kso = 0; dead_fire(name, p); }
    else entry_free(name, p);
    return 0;
}

/* IPC holds these rights even after the guest deallocates its own send right. */
static void exc_put(u32 name)
{
    struct dx_port *p = lookup_entry(name);
    if (!p || !p->exc_refs || --p->exc_refs) return;
    if (p->kind == P_DEAD) {
        if (!p->srefs) dead_free(p);
        return;
    }
    send_dropped(name, p);
    if (!p->recv && !p->srefs && !p->sorefs) entry_free(name, p);
}

static void exc_clear(struct exc_table *table)
{
    for (int i = 1; i < EXC_TYPES_COUNT; i++) exc_put(table->actions[i].port);
    memset(table, 0, sizeof *table);
}

static void exc_thread_clear(struct dx_port *p)
{
    if (!p->exceptions) return;
    exc_clear(p->exceptions);
    dx_free(p->exceptions);
    p->exceptions = NULL;
}

static void destroy_port(u32 name)
{
    struct dx_port *p = lookup(name);
    if (!p) return;
    exc_thread_clear(p);
    if (!bk_why) bk_why = "destroy_port";
    bk_destroy(p);
    port_set_gid(p, 0);
    bk_why = NULL;
    if (p->recv && p->nsreq) { u32 n = p->nsreq; p->nsreq = 0; note_sendonce(n); p = lookup(name); if (!p) return; }
    if (p->timer_armed) { p->timer_armed = 0; p->timer_deadline = 0; dx_mktimer_cancel(name); }
    drain_queue(p);
    if (p->kind == P_SET && p->members) {
        for (int i = 0; i < p->nmembers; i++) { struct dx_port *m = lookup(p->members[i]); if (m) for (int j = 0; j < m->npsets; j++) if (m->psets[j] == name) { m->psets[j] = m->psets[--m->npsets]; break; } }
        dx_free(p->members);
    }
    while (p->npsets) leave_set(p, name, p->psets[0]);
    if (p->shsema) {
        if (p->kind == P_SEMA) shsema_kill(p->shsema);
        shsema_put(p->shsema); p->shsema = NULL;
    }
    if (p->evlink) {
        if (p->kind == P_EVENTLINK) evlink_kill(p->evlink);
        evlink_put(p->evlink); p->evlink = NULL;
    }
    if (p->mem) { lsys2(L_munmap, (u64)p->mem, p->memsize); p->mem = NULL; p->memsize = 0; }
    if (p->memfd > 0) { lsys1(L_close, p->memfd); p->memfd = 0; }
    if (p->kind == P_FILEPORT && p->fpfd > 0) { lsys1(L_close, p->fpfd); p->fpfd = 0; }
    int waiters = p->seq;
    if (p->gid) port_set_gid(p, 0);
    port_mark_free(p);
    (void)waiters;
    __atomic_add_fetch(&p->seq, 1, __ATOMIC_SEQ_CST);
    dx_futex_wake(&p->seq, 0x7fffffff);
}

/* 10.INIX-945: a thread ended (bsdthread_terminate). XNU deallocates the thread's kernel port name, the one in kport, from the task's space. Without
 * that, each thread kept its entry for the life of the process: 65536 threads (one forkrace run, an hour of pthread_create) filled the table and
 * the process died with "out of Mach port names". Another task that holds a send right sees a dead name; with none left the entry is free. */
void dx_thread_port_gone(u32 name)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    if (p && p->kind == P_THREAD) {
        exc_thread_clear(p);
        if (p->srefs) p->srefs--;
        if (p->srefs || p->sorefs) { p->kind = P_DEAD; p->srefs += p->sorefs; p->sorefs = p->kso = 0; dead_fire(name, p); }
        else destroy_port(name);
    }
    dx_unlock(&ipc);
}

static u32 port_type(struct dx_port *p)
{
    u32 t = 0;
    if (p->kind == P_SET) return 0x80000;
    if (p->kind == P_DEAD) return p->srefs ? 0x100000 : 0;
    if (p->srefs) t |= 0x10000;
    if (p->recv) t |= 0x20000;
    if (own_so(p)) t |= 0x40000;
    return t;
}

/* ---- port right operations (traps and MIG) ---- */
static int port_allocate(u32 right, u32 *name)
{
    dx_lock(&ipc);
    u32 n;
    if (right == 1) { n = alloc_port(P_NORMAL); lookup(n)->recv = 1; }
    else if (right == 3) { n = alloc_port(P_SET); }
    else if (right == 4) { n = alloc_port(P_DEAD); lookup_entry(n)->srefs = 1; }
    else { dx_unlock(&ipc); return KERN_INVALID_VALUE; }
    dx_unlock(&ipc);
    *name = n;
    return KERN_SUCCESS;
}

static int port_mod_refs(u32 name, u32 right, int delta)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    int r = KERN_SUCCESS;
    if (!p) { dx_unlock(&ipc); return name ? KERN_INVALID_NAME : KERN_SUCCESS; }
    switch (right) {
    case 0: /* send */
        if (p->kind == P_DEAD) { if (delta < 0) { if (p->srefs <= (u32)-delta) dead_free(p); else p->srefs += delta; } else p->srefs += delta; break; }
        if (delta < 0 && p->srefs < (u32)-delta) { r = KERN_INVALID_VALUE; break; }
        p->srefs += delta;
        if (delta < 0) send_dropped(name, p);
        break;
    case 1: /* receive */
        if (!p->recv) { r = KERN_INVALID_RIGHT; break; }
        if (delta < 0) { bk_why = "mach_port_mod_refs"; drop_recv(name, p); bk_why = NULL; }
        break;
    case 2: if (delta < 0) sendonce_dropped(name, p); else if (delta > 0) p->sorefs += delta; break;
    case 3: if (p->kind != P_SET) { r = KERN_INVALID_RIGHT; break; } if (delta < 0) destroy_port(name); break;
    case 4: if (p->kind != P_DEAD) { r = KERN_INVALID_RIGHT; break; } if (delta < 0) { if (p->srefs <= (u32)-delta) dead_free(p); else p->srefs += delta; } break;
    default: r = KERN_INVALID_VALUE;
    }
    p = lookup(name);
    if (p && p->kind == P_NORMAL && !p->recv && !p->srefs && !p->sorefs) entry_free(name, p);
    else if (p && p->kind == P_EVENTLINK && !p->srefs && !p->gid) destroy_port(name);
    else if (p && p->kind == P_FILEPORT && !p->srefs) fileport_dropped(name, p);
    bk_flush();
    dx_unlock(&ipc);
    return r;
}

/* the last send right of a memory entry went (ipc held). One that never left the process goes with its memory; one the broker knows keeps its
 * entry, so the gid still finds it, and its snapshot stays with the broker for the other processes that name it */
/* 10.INIX-860: a memory entry that left this task and has no send right anywhere now (ipc held): nothing can name it, so its pages go (its
 * memfd closes; a task that mapped it keeps its mapping), and so do the broker's record of the gid and the bytes MEMPUT gave it */
static void mementry_gone(u32 name) /* mo-4zvmmv: also a fileport */
{
    struct dx_port *p = lookup(name);
    if (!p || (p->kind != P_MEMENTRY && p->kind != P_FILEPORT) || p->srefs) return;
    DX_TRACE(1, "dxrun: %s 0x%x (gid %lu) has no senders: freed\n", p->kind == P_FILEPORT ? "fileport" : "memory entry", name, p->gid);
    u64 g = p->gid; port_set_gid(p, 0);
    if (g) bk_call(BK_DESTROY, &g, 8, NULL, 0, NULL, 0); /* the broker drops its record and the bytes MEMPUT gave it */
    destroy_port(name);
}

static void mementry_dropped(u32 name, struct dx_port *p)
{
    if (p->mem) { lsys2(L_munmap, (u64)p->mem, p->memsize); p->mem = NULL; }
    /* 10.INIX-860: a snapshot's copy is with the broker now; a shared or named-create entry keeps its pages until
     * no other task has a send right to it: ARM asks the broker for NOSENDERS (bk_flush, bk_event), and mementry_gone frees it then */
    if (p->memfd > 0 && (dx.memshare ? p->memcopy : !p->srcaddr)) { lsys1(L_close, p->memfd); p->memfd = 0; }
    if (!p->gid) destroy_port(name);
    else if (p->memfd > 0) defer_ns(name, 1);
}

static int port_deallocate(u32 name)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    if (!p) { dx_unlock(&ipc); return name ? KERN_INVALID_NAME : KERN_SUCCESS; }
    if (p->kind == P_DEAD) { if (p->srefs) p->srefs--; if (!p->srefs) dead_free(p); }
    else if (own_so(p)) sendonce_dropped(name, p);
    else if (p->srefs) release_send(name, p);
    else if (p->kind == P_TASK || p->kind == P_HOST || p->kind == P_THREAD || p->kind == P_CLOCK || p->kind == P_IOKIT || p->kind == P_IDTOKEN) { }
    else { dx_unlock(&ipc); return KERN_INVALID_RIGHT; }
    p = lookup(name);
    if (p && p->kind == P_NORMAL && !p->recv && !p->srefs && !p->sorefs) entry_free(name, p);
    else if (p && p->kind == P_MEMENTRY && !p->srefs) mementry_dropped(name, p);
    else if (p && p->kind == P_FILEPORT && !p->srefs) fileport_dropped(name, p);
    else if (p && p->kind == P_EVENTLINK && !p->srefs && !p->gid) destroy_port(name);
    else if (p && p->kind == P_WORKINTERVAL && !p->srefs) destroy_port(name);
    bk_flush();
    dx_unlock(&ipc);
    return KERN_SUCCESS;
}

static int port_insert_right(u32 name, u32 poly, u32 disp)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    int r = KERN_SUCCESS;
    if (!p || name != poly) r = KERN_INVALID_NAME;
    else if (disp == MT_MAKE_SEND) { p->srefs++; p->mscount++; }
    else if (disp == MT_COPY_SEND || disp == MT_MOVE_SEND) { if (disp == MT_COPY_SEND) p->srefs++; }
    else if (disp == MT_MAKE_SEND_ONCE) p->sorefs++;
    dx_unlock(&ipc);
    return r;
}

static int join_set(struct dx_port *m, u32 member, u32 set)
{
    struct dx_port *s = lookup(set);
    if (!s || s->kind != P_SET) return KERN_INVALID_RIGHT;
    for (int i = 0; i < m->npsets; i++) if (m->psets[i] == set) return KERN_SUCCESS;
    if (m->npsets == (int)(sizeof m->psets / sizeof m->psets[0])) return KERN_NO_SPACE;
    if (s->nmembers == s->capmembers) { s->capmembers = s->capmembers ? s->capmembers * 2 : 8; s->members = dx_realloc(s->members, s->capmembers * 4); }
    s->members[s->nmembers++] = member; m->psets[m->npsets++] = set;
    if (m->head) wake(m);
    return KERN_SUCCESS;
}

/* mach_port_move_member: out of every set, then into `after` (0: none) */
static int port_move_member(u32 member, u32 after)
{
    dx_lock(&ipc);
    struct dx_port *m = lookup(member);
    if (!m) { dx_unlock(&ipc); return KERN_INVALID_NAME; }
    while (m->npsets) leave_set(m, member, m->psets[0]);
    int r = after ? join_set(m, member, after) : KERN_SUCCESS;
    dx_unlock(&ipc);
    return r;
}

/* mach_port_insert_member and mach_port_extract_member leave the other sets alone */
static int port_set_member(u32 member, u32 set, int in)
{
    dx_lock(&ipc);
    struct dx_port *m = lookup(member);
    if (!m) { dx_unlock(&ipc); return KERN_INVALID_NAME; }
    int r = KERN_SUCCESS;
    if (in) r = join_set(m, member, set); else leave_set(m, member, set);
    dx_unlock(&ipc);
    return r;
}

static int port_construct(u64 *opts, u64 context, u32 *name)
{
    u32 flags = opts ? ((u32 *)opts)[0] : 0;
    u32 n; port_allocate(1, &n);
    dx_lock(&ipc);
    struct dx_port *p = lookup(n);
    p->context = context;
    if (flags & 0x10) { p->srefs++; p->mscount++; }
    if (flags & 0x2) p->qlimit = ((u32 *)opts)[1];
    if (flags & 0x1) p->guard = context;
    dx_unlock(&ipc);
    *name = n;
    return KERN_SUCCESS;
}

static int port_destruct(u32 name, int srdelta, u64 guard)
{
    (void)guard;
    if (srdelta) port_mod_refs(name, 0, srdelta);
    return port_mod_refs(name, 1, -1);
}

/* ---- message queueing ---- */
static u32 recv_disp(u32 d)
{
    switch (d) {
    case MT_MOVE_RECEIVE: return MT_MOVE_RECEIVE;
    case MT_MOVE_SEND: case MT_COPY_SEND: case MT_MAKE_SEND: return MT_MOVE_SEND;
    case MT_MOVE_SEND_ONCE: case MT_MAKE_SEND_ONCE: return MT_MOVE_SEND_ONCE;
    default: return d;
    }
}

/* apply a disposition to a right being carried by a message (same name space on both ends) */
static void carry_right(u32 name, u32 disp)
{
    struct dx_port *p = lookup(name);
    if (!p || p->kind == P_DEAD) return;
    switch (disp) {
    case MT_COPY_SEND: p->srefs++; break;
    case MT_MAKE_SEND: p->srefs++; p->mscount++; break;
    case MT_MAKE_SEND_ONCE: p->sorefs++; break;
    default: break; /* MOVE_*: the right moves to the receiver, which is us */
    }
}

/* 10.INIX-955: on a dead name, only COPY_SEND, MOVE_SEND and MOVE_SEND_ONCE are valid copyin dispositions;
 * MAKE_SEND, MAKE_SEND_ONCE and MOVE_RECEIVE fail with MACH_SEND_INVALID_RIGHT (Mac run 46033938621). */
static int dead_copyin_invalid(u32 name, u32 disp)
{
    if (!name || name == ~0u) return 0;
    struct dx_port *p = lookup(name);
    if (!p || p->kind != P_DEAD) return 0;
    return disp != MT_COPY_SEND && disp != MT_MOVE_SEND && disp != MT_MOVE_SEND_ONCE;
}

/* 10.INIX-917: a right a message carries, named by a dead name or by MACH_PORT_DEAD. xnu (ipc_right_copyin: copy_dead, move_dead) copies a
 * send or send-once right out of a dead name as the dead port, and the receiver gets MACH_PORT_DEAD (Mac run 46033938621: with disposition
 * MOVE_SEND for a COPY_SEND or MOVE_SEND, MOVE_SEND_ONCE for a MOVE_SEND_ONCE). COPY_SEND leaves the sender's dead name as it is. MOVE_SEND and
 * MOVE_SEND_ONCE (both go to move_dead) take one of its user references (the name is gone at the last). A reply port that is a dead name is
 * not such a case: the Mac refuses it, see msg_send. A name that is already
 * MACH_PORT_DEAD passes as it is, for any disposition. Returns 1 and sets *name to MACH_PORT_DEAD when it is such a right (ipc held);
 * every other right goes the usual way. */
static int dead_copyin(u32 *name, u32 disp)
{
    if (*name == ~0u) return 1;
    struct dx_port *p = lookup(*name);
    if (!p || p->kind != P_DEAD || (disp != MT_COPY_SEND && disp != MT_MOVE_SEND && disp != MT_MOVE_SEND_ONCE)) return 0;
    if (disp != MT_COPY_SEND && p->srefs && !--p->srefs) dead_free(p);
    *name = ~0u;
    return 1;
}

/* 10.INIX-955: pre-check complex message descriptors before mutating any urefs or OOL buffers, so a copyin refusal consumes nothing. */
static int validate_msg_rights(u32 *hdr, u8 *body, u32 size)
{
    if (!(hdr[0] & MSGH_COMPLEX) || size < 28) return KERN_SUCCESS;
    u32 n = *(u32 *)(body + 24);
    u8 *d = body + 28, *end = body + size;
    for (u32 i = 0; i < n && d + 12 <= end; i++) {
        u8 type = d[11];
        if (type == 0) {
            if (dead_copyin_invalid(*(u32 *)d, d[10])) return MACH_SEND_INVALID_RIGHT;
            d += 12;
        } else if (type == 1 || type == 3) {
            if (d + 16 > end) break;
            d += 16;
        } else if (type == 2) {
            if (d + 16 > end) break;
            u64 addr = *(u64 *)d; u32 cnt = *(u32 *)(d + 12); u8 disp = d[10];
            if (cnt && addr) {
                for (u32 k = 0; k < cnt; k++) {
                    if (dead_copyin_invalid(((u32 *)addr)[k], disp)) return MACH_SEND_INVALID_RIGHT;
                }
            }
            d += 16;
        } else if (type == 4) {
            if (d + 16 > end) break;
            if (dead_copyin_invalid(*(u32 *)(d + 12), d[10])) return MACH_SEND_INVALID_RIGHT;
            d += 16;
        } else break;
    }
    return KERN_SUCCESS;
}

static struct qmsg *build_qmsg(u32 *hdr, u8 *body, u32 size, u32 dest_disp, u32 reply_disp)
{
    struct qmsg *m = dx_alloc(sizeof *m + size);
    m->next = NULL; m->size = size; m->seqno = 0; m->spid = dx.host_pid; m->sver = dx_sendver(); /* sent by this process */
    memcpy(m->data, hdr, 24);
    memcpy(m->data + 24, body + 24, size - 24);
    u32 *h = (u32 *)m->data;
    u32 remote = hdr[2], local = hdr[3];
    u32 bits = hdr[0];
    int rdead = local && dead_copyin(&local, reply_disp); /* 10.INIX-917 */
    /* receiver's view: remote = reply port, local = destination */
    h[2] = local; h[3] = remote;
    u32 vbits = (bits >> 16) & 0x1f;
    h[0] = (bits & MSGH_COMPLEX) | (recv_disp(dest_disp) << 8) | (local ? recv_disp(reply_disp) : 0) | (vbits ? (MT_MOVE_SEND << 16) : 0);
    h[4] = vbits ? hdr[4] : 0;
    if (local && !rdead) carry_right(local, reply_disp);
    if (bits & MSGH_COMPLEX) {
        u32 n = *(u32 *)(m->data + 24);
        u8 *d = m->data + 28;
        for (u32 i = 0; i < n && d < m->data + size; i++) {
            u8 type = d[11];
            if (type == 0) { /* port descriptor: name, pad, pad2, disposition, type */
                u32 nm = *(u32 *)d; u8 disp = d[10];
                if (dead_copyin(&nm, disp)) *(u32 *)d = nm; else carry_right(nm, disp);
                d[10] = (u8)recv_disp(disp);
                d += 12;
            } else if (type == 1 || type == 3) { /* OOL memory: address, flags, size */
                u64 addr = *(u64 *)d; u32 sz = *(u32 *)(d + 12); u8 dealloc = d[8];
                u64 na = 0;
                if (sz) {
                    long r = lsys6(L_mmap, 0, (sz + 0x3fff) & ~0x3ffful, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
                    na = (u64)r; memcpy((void *)na, (void *)addr, sz);
                    if (dealloc) lsys2(L_munmap, addr & ~0xffful, ((addr & 0xfff) + sz + 0xfff) & ~0xffful);
                }
                *(u64 *)d = na; d[8] = 0; d[9] = 1; /* deallocate 0, copy = VIRTUAL */
                d += 16;
            } else if (type == 2) { /* OOL ports: address, dealloc, copy, disposition, type, count */
                u64 addr = *(u64 *)d; u32 cnt = *(u32 *)(d + 12); u8 disp = d[10], dealloc = d[8];
                u64 na = 0;
                if (cnt) {
                    na = (u64)lsys6(L_mmap, 0, (cnt * 4 + 0x3fff) & ~0x3ffful, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
                    memcpy((void *)na, (void *)addr, cnt * 4);
                    for (u32 k = 0; k < cnt; k++) if (!dead_copyin(&((u32 *)na)[k], disp)) carry_right(((u32 *)na)[k], disp);
                    if (dealloc) lsys2(L_munmap, addr & ~0xffful, ((addr & 0xfff) + cnt * 4 + 0xfff) & ~0xffful);
                }
                *(u64 *)d = na; d[8] = 0; d[10] = (u8)recv_disp(disp);
                d += 16;
            } else if (type == 4) { /* guarded port: context u64, flags u16, disposition u8, type u8, name u32 */
                u32 nm = *(u32 *)(d + 12); u8 disp = d[10];
                if (dead_copyin(&nm, disp)) *(u32 *)(d + 12) = nm; else carry_right(nm, disp);
                d[10] = (u8)recv_disp(disp);
                d += 16;
            } else break;
        }
    }
    return m;
}

static void enqueue(struct dx_port *p, struct qmsg *m)
{
    m->seqno = p->seqno++;
    if (p->tail) p->tail->next = m; else p->head = m;
    p->tail = m; p->qlen++;
    wake(p);
    if (p->kq_hook) p->kq_hook(mkname((int)(p - ports)));
}

/* destroy the rights a queued message holds (ipc_kmsg_destroy): it is in the receiver's form, names of this space, dispositions as received */
static void drop_right(u32 name, u32 disp)
{
    struct dx_port *p = lookup(name);
    if (!name || !p) return;
    if (disp == MT_MOVE_RECEIVE) { if (p->recv) { bk_why = "a queued message was destroyed"; drop_recv(name, p); bk_why = NULL; } }
    else if (disp == MT_MOVE_SEND_ONCE) sendonce_dropped(name, p);
    else if (disp == MT_MOVE_SEND) {
        if (p->kind == P_DEAD) { if (p->srefs && !--p->srefs) dead_free(p); return; }
        release_send(name, p);
    } else return;
    p = lookup(name);
    if (p && p->kind == P_NORMAL && !p->recv && !p->srefs && !p->sorefs) entry_free(name, p);
}
static void qmsg_release(struct qmsg *m)
{
    u32 *h = (u32 *)m->data;
    if (h[2]) drop_right(h[2], h[0] & 0x1f);
    if (!(h[0] & MSGH_COMPLEX) || m->size < 28) return;
    u32 n = *(u32 *)(m->data + 24);
    u8 *d = m->data + 28, *end = m->data + m->size;
    for (u32 i = 0; i < n && d + 12 <= end; i++) {
        u8 type = d[11];
        if (type == 0) { drop_right(*(u32 *)d, d[10]); d += 12; }
        else if (type == 4) { drop_right(*(u32 *)(d + 12), d[10]); d += 16; }
        else if (type == 1 || type == 3) {
            u64 a = *(u64 *)d; u32 sz = *(u32 *)(d + 12);
            if (a && sz) lsys2(L_munmap, a & ~0xffful, ((a & 0xfff) + sz + 0xfff) & ~0xffful);
            d += 16;
        } else if (type == 2) {
            u64 a = *(u64 *)d; u32 c = *(u32 *)(d + 12);
            if (a) { for (u32 k = 0; k < c; k++) drop_right(((u32 *)a)[k], d[10]); lsys2(L_munmap, a & ~0xffful, ((a & 0xfff) + c * 4 + 0xfff) & ~0xffful); }
            d += 16;
        } else break;
    }
}

/* send a kernel-made message (receiver's form, destination h[3]) on the send-once right `to` of this space, which it uses up (ipc held) */
/* a queued message with an empty header; its sender is this process until bk_deliver says otherwise */
static struct qmsg *qalloc(u32 size)
{
    struct qmsg *q = dx_alloc(sizeof *q + size);
    q->next = NULL; q->size = size; q->seqno = 0; q->spid = dx.host_pid; /* a message of this process: its own pid; remote senders come from the broker */ q->sver = dx_sendver();
    return q;
}

static void kdeliver(u32 to, u32 *m, u32 size)
{
    struct dx_port *p = lookup(to);
    if (!p) return;
    if (p->kind == P_DEAD) { if (p->srefs && !--p->srefs) dead_free(p); return; } /* a send-once right turned dead name: the message is destroyed */
    if (p->kso) p->kso--; /* the request's right is used up below, or by bk_send */
    if (p->remote) {
        u32 h[6] = { (m[0] & MSGH_COMPLEX) | MT_MOVE_SEND_ONCE, size, to, 0, 0, m[5] };
        bk_send(5 /* BK_SEND */, h, (u8 *)m, size, MT_MOVE_SEND_ONCE, 0);
        return;
    }
    if (p->sorefs) p->sorefs--;
    if (p->recv) {
        struct qmsg *q = qalloc(size);
        q->next = NULL; q->size = size; memcpy(q->data, m, size);
        ((u32 *)q->data)[3] = to;
        enqueue(p, q);
    } else if (p->kind == P_NORMAL && !p->srefs && !p->sorefs) entry_free(to, p);
}

/* the right of a request that is cancelled or replaced goes back to the program (`previous`) */
static u32 req_handback(u32 n)
{
    struct dx_port *p = n ? lookup(n) : NULL;
    if (p && p->kso) p->kso--;
    return n;
}

/* mach_port_request_notification (osfmk/ipc/mach_port.c, ipc_right_request_alloc). notify/poly: the send-once right for the
 * notification, made from a receive right (MAKE_SEND_ONCE) or moved (MOVE_SEND_ONCE); 0 cancels. previous: the send-once right of the
 * request this one replaces, or 0. */
static int req_notify(u32 name, u32 msgid, u32 sync, u32 notify, u32 poly, u32 *previous)
{
    *previous = 0;
    if (notify == ~0u) return KERN_INVALID_CAPABILITY;
    if (!name || name == ~0u) return KERN_INVALID_ARGUMENT;
    if (msgid != N_PORT_DESTROYED && msgid != N_NO_SENDERS && msgid != N_SEND_POSSIBLE && msgid != N_DEAD_NAME) return KERN_INVALID_VALUE;
    if (msgid == N_PORT_DESTROYED && sync) return KERN_INVALID_VALUE;
    dx_lock(&ipc);
    struct dx_port *p = lookup(name), *np = notify ? lookup(notify) : NULL;
    int r = KERN_SUCCESS;
    if (!p) { dx_unlock(&ipc); return KERN_INVALID_NAME; }
    if (notify && (!np || (poly == MT_MAKE_SEND_ONCE ? !np->recv : poly == MT_MOVE_SEND_ONCE ? !own_so(np) : 1))) { dx_unlock(&ipc); return KERN_INVALID_CAPABILITY; }
#define TAKE() do { if (notify) { if (poly == MT_MAKE_SEND_ONCE) np->sorefs++; np->kso++; } } while (0)
    if (msgid == N_PORT_DESTROYED || msgid == N_NO_SENDERS) {
        if (!p->recv) r = KERN_INVALID_RIGHT;
        else if (msgid == N_PORT_DESTROYED) {
            if (p->pdreq) r = KERN_FAILURE; /* ipc_allow_register_pd_notification: one registration */
            else { TAKE(); p->pdreq = notify; p->pd_bk = 0; if (p->gid) defer_pd(name); }
        } else {
            TAKE();
            *previous = req_handback(p->nsreq); p->nsreq = notify;
            /* fires at once when there are no send rights and sync <= mscount; otherwise when the send rights next reach 0 */
            if (notify && !p->srefs && !p->exc_refs) {
                if (p->gid) defer_ns(name, sync <= p->mscount);
                else if (sync <= p->mscount) ns_fire(name, p);
            }
        }
    } else {
        if (p->kind == P_SET) r = KERN_INVALID_RIGHT;
        else if (p->kind == P_DEAD) {
            /* SEND_POSSIBLE with sync (IPR_SOR_SPARM) on a dead name is immediate: a dead-name notification and one more user reference.
             * DEAD_NAME passes no options, so a dead name is KERN_INVALID_ARGUMENT. */
            if (msgid == N_SEND_POSSIBLE && sync && notify) { TAKE(); p->srefs++; note_word(notify, N_DEAD_NAME, name); }
            else r = KERN_INVALID_ARGUMENT;
        } else if (!p->srefs && !p->sorefs && !p->recv) r = KERN_INVALID_RIGHT;
        else {
            TAKE();
            *previous = req_handback(p->dnreq); p->dnreq = notify; p->spreq = msgid == N_SEND_POSSIBLE;
            /* armed send-possible fires when the queue is not full; dxrun queues have no limit, so at once */
            if (notify && msgid == N_SEND_POSSIBLE && sync) { p->dnreq = 0; p->spreq = 0; note_word(notify, N_SEND_POSSIBLE, name); }
        }
    }
#undef TAKE
    bk_flush();
    dx_unlock(&ipc);
    DX_TRACE(2, "dxrun: request_notification 0x%x id %u sync %u notify 0x%x -> %d prev 0x%x\n", name, msgid, sync, notify, r, *previous);
    return r;
}

static int mig_server(u32 dest, struct dx_port *dp, u32 *req, u32 size, u32 reply_port);

/* DXRUN_TRACE=3 (10.INIX-666): the body of every message sent, after the 24-byte header, as hex with a printable column, at most
 * 4096 bytes. XPC messages (ids 0x10000000, 0x20000000, 0x40000000) carry their serialised dictionary here, so the keys and string
 * values of a request are readable in the log; this is how the LaunchServices exchange of icrtool was looked at. */
static void trace_body(const u8 *buf, u32 size)
{
    u32 n = size > 24 ? size - 24 : 0; if (n > 4096) n = 4096;
    for (u32 o = 0; o < n; o += 16) {
        char line[96]; int k = dx_snprintf(line, sizeof line, "    %04x ", o);
        for (u32 i = 0; i < 16; i++) k += o + i < n ? dx_snprintf(line + k, sizeof line - k, "%02x", buf[24 + o + i]) : dx_snprintf(line + k, sizeof line - k, "  ");
        line[k++] = ' ';
        for (u32 i = 0; i < 16 && o + i < n; i++) { u8 c = buf[24 + o + i]; line[k++] = c >= 32 && c < 127 ? (char)c : '.'; }
        line[k] = 0;
        dx_fprintf(dx.logfd, "%s\n", line);
    }
}

/* 10.INIX-688: the host-side launchd bootstrap stand-in. libxpc talks to its bootstrap port with the xpc_pipe routines
 * (msgh_id 0x40xxxxxx) carrying a serialised "CPX@" dictionary and a MOVE_SEND_ONCE reply port; a reply comes back on
 * id 0x20000000. The wire format and the keys launchd must send are the ones scripts/darwinuser/fixtures/lshost.c
 * documents and uses: without "rec_execcnt" (the requester's audit pidversion) and "req_pid" (its pid) libxpc reports
 * "Connection invalid". dxrun answers every look-up and check-in with launchd's "no such service" (error 3), the state
 * a macOS session has for an absent per-user service. It serves no port: it is a stand-in for the lookup mechanism, not
 * for the daemons behind the names. */
struct bwbuf { u8 b[160]; u32 n; };
static void bw32(struct bwbuf *w, u32 v) { memcpy(w->b + w->n, &v, 4); w->n += 4; }
static void bw64(struct bwbuf *w, u64 v) { memcpy(w->b + w->n, &v, 8); w->n += 8; }
static void bwkey(struct bwbuf *w, const char *k) { u32 l = (u32)strlen(k) + 1; memcpy(w->b + w->n, k, l); w->n += l; while (w->n & 3) w->b[w->n++] = 0; }

/* launchd's answer to a look-up/check-in of a name it does not serve (macOS 26.5): a simple "CPX@" dictionary with
 * {"rec_execcnt": requester pidversion, "req_pid": requester pid, "error": int64 3}. Same shape as lshost.c reply_unknown. */
static u32 bootstrap_noservice(u8 *out, u32 rpid, u32 rver)
{
    struct bwbuf w; w.n = 0;
    memcpy(w.b, "CPX@", 4); w.n = 4; bw32(&w, 5); bw32(&w, 0xf000);
    u32 lenat = w.n; bw32(&w, 0); bw32(&w, 3);
    bwkey(&w, "rec_execcnt"); bw32(&w, 0x4000); bw64(&w, rver);
    bwkey(&w, "req_pid"); bw32(&w, 0x4000); bw64(&w, rpid);
    bwkey(&w, "error"); bw32(&w, 0x3000); bw64(&w, 3);
    u32 len = w.n - lenat - 4; memcpy(w.b + lenat, &len, 4);
    memcpy(out, w.b, w.n);
    return w.n;
}

/* enqueue a simple reply (no descriptors) carrying `body` on the send-once reply right `reply_port` of this space */
static void bootstrap_reply(u32 reply_port, u32 id, const u8 *body, u32 bodylen)
{
    if (!reply_port) return;
    u32 size = 24 + bodylen;
    struct qmsg *q = qalloc(size);
    u32 *m = (u32 *)q->data;
    q->next = NULL; q->size = size;
    m[0] = MT_MOVE_SEND_ONCE << 8; m[1] = size; m[2] = 0; m[3] = reply_port; m[4] = 0; m[5] = id;
    memcpy(q->data + 24, body, bodylen);
    dx_lock(&ipc);
    kreply(reply_port, q);
    dx_unlock(&ipc);
}

/* the "name" string of an xpc_pipe request's serialised "CPX@" dictionary, or NULL; the walk is the one
 * scripts/darwinuser/fixtures/lshost.c dict_string documents. For the trace only, so the log names each service. */
static const char *xpc_dict_name(const u8 *d, u32 n)
{
    if (n < 20 || memcmp(d, "CPX@", 4) || *(const u32 *)(d + 8) != 0xf000) return NULL;
    u32 cnt = *(const u32 *)(d + 16), o = 20;
    for (u32 i = 0; i < cnt && o < n; i++) {
        const char *k = (const char *)d + o; u32 kl = 0; while (o + kl < n && k[kl]) kl++; o += (kl + 4) & ~3u;
        if (o + 4 > n) return NULL;
        u32 t = *(const u32 *)(d + o); o += 4;
        if (t == 0x9000) { u32 sl = *(const u32 *)(d + o); if (!strcmp(k, "name")) return (const char *)d + o + 4; o += 4 + ((sl + 3) & ~3u); }
        else if (t == 0x2000) o += 4;
        else if (t == 0x3000 || t == 0x4000 || t == 0x5000 || t == 0x7000) o += 8;
        else if (t == 0xa000) o += 16;
        else if (t == 0xd000 || t == 0x15000) ;
        else return NULL;
    }
    return NULL;
}

/* a message arrived on the bootstrap port (req is the receiver's copy; reply is the send-once reply right, already counted
 * by the caller). Answer "no such service"; a request with no reply port (a fire-and-forget routine) is dropped. */
static int bootstrap_server(u32 *req, u32 size, u32 reply)
{
    u32 id = req[5], rpid = dx.host_pid, rver = dx_pidversion();
    {   /* one line per bootstrap message (there are only a handful), always logged so the stand-in's answers show in the
         * run log without the per-syscall trace that would slow start-up past the launch window */
        u32 off = 24; if ((req[0] & MSGH_COMPLEX) && size >= 28) off += 4 + 12 * *(u32 *)((u8 *)req + 24);
        const char *name = off < size ? xpc_dict_name((u8 *)req + off, size - off) : NULL;
        dx_fprintf(dx.logfd, "dxrun: bootstrap look-up \"%s\" routine 0x%x -> no such service (reply 0x%x)\n", name ? name : "", id, reply);
    }
    if (reply) { u8 d[160]; u32 n = bootstrap_noservice(d, rpid, rver); bootstrap_reply(reply, 0x20000000, d, n); }
    return KERN_SUCCESS;
}

/* send a message; hdr carries the header fields, buf the whole message (header area is ignored) */
static int msg_send(u32 *hdr, u8 *buf, u32 size, u64 opt, u32 timeout)
{
    (void)opt; (void)timeout;
    u32 dest = hdr[2];
    if (dx.trace >= 3) { dx_fprintf(dx.logfd, "dxrun: mach_msg body id 0x%x size %u to 0x%x reply 0x%x bits 0x%x\n", hdr[5], size, dest, hdr[3], hdr[0]); trace_body(buf, size); }
    u32 dd = hdr[0] & 0x1f, rd = (hdr[0] >> 8) & 0x1f;
    dx_lock(&ipc);
    struct dx_port *p = lookup(dest);
    if (!p || p->kind == P_DEAD || p->kind == P_SET) {
        dx_unlock(&ipc);
        DX_TRACE(2, "dxrun: mach_msg send to invalid port 0x%x (id %d)\n", dest, hdr[5]);
        return MACH_SEND_INVALID_DEST;
    }
    /* 10.INIX-917, 10.INIX-955: MOVE_RECEIVE is never a valid reply disposition (Mac run 46033938621: MACH_SEND_INVALID_HEADER);
     * a reply port that is a dead name is refused for every other disposition (MACH_SEND_INVALID_REPLY). */
    if (hdr[3] && rd == MT_MOVE_RECEIVE) { dx_unlock(&ipc); return MACH_SEND_INVALID_HEADER; }
    if (hdr[3] && hdr[3] != ~0u) { struct dx_port *rp = lookup(hdr[3]); if (rp && rp->kind == P_DEAD) { dx_unlock(&ipc); return MACH_SEND_INVALID_REPLY; } }
    int vkr = validate_msg_rights(hdr, buf, size);
    if (vkr) { dx_unlock(&ipc); return vkr; }
    if (p->kind == P_TASK || p->kind == P_HOST || p->kind == P_THREAD || p->kind == P_CLOCK || p->kind == P_SEMA || p->kind == P_TIMER || p->kind == P_IOKIT || p->kind == P_MEMENTRY || p->kind == P_BOOTSTRAP
        || p->kind == P_RTASK || p->kind == P_RTHREAD || p->kind == P_EXCREPLY || p->kind == P_IDTOKEN || p->kind == P_FILEPORT || p->kind == P_EVENTLINK) {
        u32 reply = hdr[3];
        if (reply && rd == MT_MAKE_SEND_ONCE) { struct dx_port *rp = lookup(reply); if (rp) rp->sorefs++; }
        dx_unlock(&ipc);
        u32 sreq[256] __attribute__((aligned(8)));
        u32 *req = size <= sizeof sreq ? sreq : dx_alloc(size);
        memcpy(req, hdr, 24); memcpy((u8 *)req + 24, buf + 24, size - 24);
        req[1] = size;
        extern int dx_dbg_server(int kind, int obj, u32 dest, u32 *req, u32 size, u32 reply);
        int r = p->kind == P_IOKIT ? dx_iokit_server(p->io, req, size, reply)
              : p->kind == P_BOOTSTRAP ? bootstrap_server(req, size, reply) /* 10.INIX-688 */
              : p->kind >= P_RTASK && p->kind <= P_EXCREPLY ? dx_dbg_server(p->kind - P_RTASK, p->io, dest, req, size, reply) /* 10.INIX-705 */
              : mig_server(dest, p, req, size, reply);
        if (req != sreq) dx_free(req);
        return r;
    }
    if (p->remote) { int kr = bk_send(5 /* BK_SEND */, hdr, buf, size, dd, rd); bk_flush(); dx_unlock(&ipc); return kr; }
    if (p->kind == P_NORMAL && !p->recv) { dx_unlock(&ipc); return MACH_SEND_INVALID_DEST; }
    if (dd == MT_MOVE_SEND_ONCE && own_so(p)) p->sorefs--;
    else if (dd == MT_MOVE_SEND && p->srefs) p->srefs--;
    u32 h2[6]; memcpy(h2, hdr, 24); h2[1] = size;
    struct qmsg *m = build_qmsg(h2, buf, size, dd, rd);
    ((u32 *)m->data)[1] = size;
    enqueue(lookup(dest), m);
    p = lookup(dest);
    if (dd == MT_MOVE_SEND && p) send_dropped(dest, p);
    bk_flush();
    dx_unlock(&ipc);
    DX_TRACE(2, "dxrun: mach_msg sent id %d size %u to 0x%x\n", hdr[5], size, dest);
    return KERN_SUCCESS;
}

static u32 trailer_size(u64 opt)
{
    u32 el = (u32)(opt >> 24) & 0xf;
    static const u32 sz[] = { 8, 12, 20, 52, 60, 68, 68, 68 };
    return el < 8 ? sz[el] : 68;
}

/* mo-4zvmmv: the receive limit in ms of a message call. A limit that suits a program at full speed is too short for one that an emulator runs beside a hundred others:
 * backboardd gives a virtual touchscreen 32 ms for each question about it, and one late answer makes it a device of no kind, whose touches are dropped. With
 * DXRUN_RPC_MIN_MS=N a call that sends a request and receives its answer waits N ms or longer. A limit of 0 (look, do not wait) and a receive alone (a timer) stay. */
static u32 rpc_limit(u64 opt, u32 ms) { return (opt & 3) == 3 && ms && ms < dx.rpc_min_ms ? dx.rpc_min_ms : ms; }

/* receive into buf (capacity cap); aux, if given, receives an empty aux header */
static int msg_recv(u32 name, u8 *buf, u32 cap, u64 opt, u32 timeout, u8 *aux, u32 auxcap)
{
    struct l_timespec ts, *tsp = NULL;
    u64 deadline = 0;
    if (opt & 0x100) { /* MACH_RCV_TIMEOUT */
        deadline = dx_mach_absolute_time() + (u64)timeout * (dx.cntfrq / 1000);
    }
    for (;;) {
        if (bk_inline) while (bk_pump(0) > 0) {}
        dx_lock(&ipc);
        struct dx_port *p = lookup(name);
        if (!p || (p->kind != P_NORMAL && p->kind != P_SET)) { dx_unlock(&ipc); return MACH_RCV_INVALID_NAME; }
        if (p->kind == P_NORMAL && !p->recv) { dx_unlock(&ipc); return MACH_RCV_INVALID_NAME; }
        struct dx_port *src = NULL;
        u32 srcname = name;
        if (p->kind == P_SET) {
            for (int i = 0; i < p->nmembers; i++) { struct dx_port *m = lookup(p->members[i]); if (m && m->head) { src = m; srcname = p->members[i]; break; } }
        } else if (p->head) src = p;
        if (src) {
            struct qmsg *m = src->head;
            u32 tsz = trailer_size(opt);
            if (m->size + tsz > cap) {
                if (opt & 0x4) { /* MACH_RCV_LARGE: leave it queued */
                    u32 *h = (u32 *)buf;
                    if (cap >= 24) { h[1] = m->size + tsz; if (opt & 0x8) h[3] = srcname; }
                    dx_unlock(&ipc);
                    return MACH_RCV_TOO_LARGE;
                }
                src->head = m->next; if (!src->head) src->tail = NULL; src->qlen--;
                dx_unlock(&ipc);
                if (cap >= 24) { memcpy(buf, m->data, 24); ((u32 *)buf)[1] = m->size; }
                dx_free(m);
                return MACH_RCV_TOO_LARGE;
            }
            u64 src_ctx = src->context;
            src->head = m->next; if (!src->head) src->tail = NULL; src->qlen--;
            dx_unlock(&ipc);
            memcpy(buf, m->data, m->size);
            u32 *t = (u32 *)(buf + m->size);
            memset(t, 0, tsz);
            t[0] = 0; t[1] = tsz;
            if (tsz >= 12) t[2] = m->seqno;
            if (tsz >= 20) { t[3] = dx.host_uid; t[4] = dx.host_gid; }
            /* 10.INIX-670: launchd's messages come from root, as libxpc's pipe checks want. Only when the trailer has the security token
             * (tsz >= 20): before, an 8-byte trailer also got these two words, 8 bytes past the receive size. That overwrote SpringBoard's
             * stack canary after lshost's 60-byte reply 73122 ("stack buffer overflow", 14.INIX-809 R3 run 48b; 10.INIX-852). */
            if (tsz >= 20 && m->spid == 1) { t[3] = 0; t[4] = 0; }
            /* 12.INIX-697: a root daemon's messages carry uid 0 (security token and audit token). Security's securityd client
             * (IPC_CHECK_VALIDITY) refuses a reply whose security token is not root: SecAssessmentTicketRegister failed -1 on that. */
            if (tsz >= 20 && (m->sver & DX_SVER_ROOT)) { t[3] = 0; t[4] = 0; }
            if (tsz >= 52) { /* audit token: auid euid egid ruid rgid pid asid pidversion */
                t[5] = m->spid == 1 ? 0xffffffffu : t[3]; t[6] = t[3]; t[7] = t[4]; t[8] = t[3]; t[9] = t[4]; t[10] = m->spid; t[11] = 100000; t[12] = m->sver & ~DX_SVER_ROOT; /* 10.INIX-728: a real pidversion */
            }
            if (tsz >= 60) *(u64 *)&t[13] = src_ctx;
            if (aux && auxcap >= 8) { ((u32 *)aux)[0] = 0; ((u32 *)aux)[1] = 0; }
            DX_TRACE(2, "dxrun: mach_msg received id %d size %u on 0x%x\n", ((u32 *)buf)[5], m->size, srcname);
            if (dx.trace >= 4) { dx_fprintf(dx.logfd, "dxrun: received bits 0x%x remote 0x%x local 0x%x from pid %u ver %u\n", ((u32 *)buf)[0], ((u32 *)buf)[2], ((u32 *)buf)[3], m->spid, m->sver); trace_body(buf, m->size); }
            dx_free(m);
            return KERN_SUCCESS;
        }
        int seq = p->seq;
        dx_unlock(&ipc);
        if (opt & 0x100) {
            u64 now = dx_mach_absolute_time();
            if (now >= deadline) return MACH_RCV_TIMED_OUT;
            u64 ns = (deadline - now) * 1000000000ul / dx.cntfrq;
            ts.tv_sec = (i64)(ns / 1000000000ul); ts.tv_nsec = (i64)(ns % 1000000000ul); tsp = &ts;
        }
        if (bk_inline) { /* wake for an event, or after 50 ms for a local sender in another thread */
            i64 ns = tsp ? tsp->tv_sec * 1000000000l + tsp->tv_nsec : -1;
            if (ns < 0 || ns > 50000000l) ns = 50000000l;
            if (bk_pump(ns) >= 0) continue;
        }
        /* 10.INIX-831: a signal for this thread ends the receive (XNU: MACH_RCV_INTERRUPTED; libsystem's mach_msg receives again
         * unless the caller set MACH_RCV_INTERRUPT) */
        if (dx_futex_wait_sig(&p->seq, seq, tsp) == -4 && dx_sig_held()) return 0x10004005;
    }
}

/* ---- MIG kernel object server ---- */
/* a kernel reply (receiver's form) on the send-once right rport of this space, which it uses up (ipc held). 10.INIX-708: under
 * DXRUN_TASKTOKENS the request may have come from another process (a task port or token of this task that travelled), so the reply port
 * can be that process's: the reply goes through machbroker. Without the setting such a reply is dropped, as before. */
static void kreply(u32 rport, struct qmsg *q)
{
    struct dx_port *rp = lookup(rport);
    if (dx.tasktokens && rp && rp->remote) {
        u32 *m = (u32 *)q->data, h[6] = { (m[0] & MSGH_COMPLEX) | MT_MOVE_SEND_ONCE, q->size, rport, 0, 0, m[5] };
        int kr = bk_send(BK_SEND, h, q->data, q->size, MT_MOVE_SEND_ONCE, 0);
        if (kr) DX_TRACE(1, "dxrun: reply id %u to another process failed 0x%x\n", m[5], kr);
        bk_flush(); dx_free(q); return;
    }
    if (rp && own_so(rp)) rp->sorefs--;
    if (rp && rp->recv) enqueue(rp, q); else dx_free(q);
}
static u32 exc_guard_behavior; /* task_set_exc_guard_behavior (9.INIX-679) */
static void reply_simple(u32 reply_port, u32 id, u32 *body, u32 bodywords)
{
    if (!reply_port) return;
    u32 size = 24 + bodywords * 4;
    struct qmsg *q = qalloc(size);
    u32 *m = (u32 *)q->data;
    m[0] = MT_MOVE_SEND_ONCE << 8; m[1] = size; m[2] = 0; m[3] = reply_port; m[4] = 0; m[5] = id + 100;
    if (bodywords) memcpy(m + 6, body, bodywords * 4);
    dx_lock(&ipc);
    kreply(reply_port, q);
    dx_unlock(&ipc);
}
static void reply_rc(u32 reply_port, u32 id, int rc)
{
    u32 b[3] = { 0, 0x1, (u32)rc }; /* NDR record (8 bytes: little endian int rep), RetCode */
    b[0] = 0; b[1] = 0x00000001; /* NDR_record: mig_vers 0, if_vers 0, reserved1 0, mig_encoding 0, int_rep 1, char_rep 0, float_rep 0, reserved2 0 */
    reply_simple(reply_port, id, b, 3);
}
/* reply carrying one port right: header(24) body(4) port descriptor(12) [NDR(8) + extra] */
static void reply_port1(u32 reply_port, u32 id, u32 name, u32 disp, u32 *extra, u32 nextra)
{
    if (!reply_port) return;
    u32 size = 24 + 4 + 12 + nextra * 4;
    struct qmsg *q = qalloc(size);
    u32 *m = (u32 *)q->data;
    q->next = NULL; q->size = size;
    m[0] = MSGH_COMPLEX | (MT_MOVE_SEND_ONCE << 8); m[1] = size; m[2] = 0; m[3] = reply_port; m[4] = 0; m[5] = id + 100;
    m[6] = 1;
    m[7] = name; m[8] = 0; ((u8 *)(m + 9))[0] = 0; ((u8 *)(m + 9))[1] = 0; ((u8 *)(m + 9))[2] = (u8)recv_disp(disp); ((u8 *)(m + 9))[3] = 0;
    for (u32 i = 0; i < nextra; i++) m[10 + i] = extra[i];
    dx_lock(&ipc);
    if (name) carry_right(name, disp);
    kreply(reply_port, q);
    dx_unlock(&ipc);
}
/* reply carrying two port rights (e.g. mach_eventlink_create eventlink_port_pair_t): header(24) body(4) 2*port descriptor(24) */
static void reply_port2(u32 reply_port, u32 id, u32 name0, u32 name1, u32 disp)
{
    if (!reply_port) return;
    u32 size = 24 + 4 + 24;
    struct qmsg *q = qalloc(size);
    u32 *m = (u32 *)q->data;
    q->next = NULL; q->size = size;
    m[0] = MSGH_COMPLEX | (MT_MOVE_SEND_ONCE << 8); m[1] = size; m[2] = 0; m[3] = reply_port; m[4] = 0; m[5] = id + 100;
    m[6] = 2;
    u8 rd = (u8)recv_disp(disp);
    m[7] = name0; m[8] = 0; ((u8 *)(m + 9))[0] = 0; ((u8 *)(m + 9))[1] = 0; ((u8 *)(m + 9))[2] = rd; ((u8 *)(m + 9))[3] = 0;
    m[10] = name1; m[11] = 0; ((u8 *)(m + 12))[0] = 0; ((u8 *)(m + 12))[1] = 0; ((u8 *)(m + 12))[2] = rd; ((u8 *)(m + 12))[3] = 0;
    dx_lock(&ipc);
    if (name0) carry_right(name0, disp);
    if (name1) carry_right(name1, disp);
    kreply(reply_port, q);
    dx_unlock(&ipc);
}
/* reply carrying an out-of-line array of port names */
static void reply_ool_ports(u32 reply_port, u32 id, u32 *names, u32 cnt)
{
    if (!reply_port) return;
    u32 size = 24 + 4 + 16 + 8 + 4;
    struct qmsg *q = qalloc(size);
    u32 *m = (u32 *)q->data;
    q->next = NULL; q->size = size;
    m[0] = MSGH_COMPLEX | (MT_MOVE_SEND_ONCE << 8); m[1] = size; m[2] = 0; m[3] = reply_port; m[4] = 0; m[5] = id + 100;
    m[6] = 1;
    u64 a = 0;
    if (cnt) { a = (u64)lsys6(L_mmap, 0, 0x4000, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0); memcpy((void *)a, names, cnt * 4); }
    *(u64 *)(m + 7) = a; ((u8 *)(m + 9))[0] = 0; ((u8 *)(m + 9))[1] = 0; ((u8 *)(m + 9))[2] = MT_MOVE_SEND; ((u8 *)(m + 9))[3] = 2; m[10] = cnt;
    m[11] = 0; m[12] = 1; m[13] = cnt;
    dx_lock(&ipc);
    for (u32 i = 0; i < cnt; i++) carry_right(names[i], MT_COPY_SEND);
    kreply(reply_port, q);
    dx_unlock(&ipc);
}

/* 10.INIX-663: entry points for the IOKit stand-in (iokit.c) */
u32 dx_kobject_port(int obj)
{
    dx_lock(&ipc); u32 n = alloc_port(P_IOKIT); struct dx_port *p = lookup(n); p->io = obj; p->srefs = 0; dx_unlock(&ipc); return n;
}
void dx_reply_simple(u32 reply, u32 id, u32 *body, u32 words) { reply_simple(reply, id, body, words); }
/* 10.INIX-705: entry points for dbg.c (another process's task: its task, thread and exception reply ports) */
u32 dx_kport_new(int k, int obj)
{
    dx_lock(&ipc); u32 n = alloc_port(P_RTASK + k); struct dx_port *p = lookup(n); p->io = obj; p->srefs = 1; dx_unlock(&ipc); return n;
}
int dx_kport_obj(u32 name, int k)
{
    dx_lock(&ipc); struct dx_port *p = lookup(name); int o = p && p->kind == P_RTASK + k ? p->io : -1; dx_unlock(&ipc); return o;
}
/* 10.INIX-842: the port of a joinable work interval (one send right), and the work interval slot a port name stands for (-1: none) */
u32 dx_wi_port_new(int slot)
{
    dx_lock(&ipc); u32 n = alloc_port(P_WORKINTERVAL); struct dx_port *p = lookup(n); p->io = slot; p->srefs = 1; dx_unlock(&ipc); return n;
}
int dx_wi_port_slot(u32 name)
{
    dx_lock(&ipc); struct dx_port *p = lookup(name); int o = p && p->kind == P_WORKINTERVAL ? p->io : -1; dx_unlock(&ipc); return o;
}
void dx_port_addref(u32 name) { dx_lock(&ipc); struct dx_port *p = lookup(name); if (p) p->srefs++; dx_unlock(&ipc); }
/* a send right a request carried in (disposition as the sender wrote it): this space keeps one */
void dx_port_take(u32 name, u32 disp) { dx_lock(&ipc); carry_right(name, disp); dx_unlock(&ipc); }
void dx_port_release(u32 name) { dx_lock(&ipc); struct dx_port *p = lookup(name); if (p && p->srefs) release_send(name, p); dx_unlock(&ipc); }
void dx_reply_ool_ports(u32 reply, u32 id, u32 *names, u32 cnt) { reply_ool_ports(reply, id, names, cnt); }
/* a whole reply built by the caller (m[0] bits are kept; size, dest and id are set here) */
void dx_reply_raw(u32 reply, u32 id, u32 *msg, u32 size)
{
    if (!reply) return;
    struct qmsg *q = qalloc(size);
    u32 *m = (u32 *)q->data;
    memcpy(m, msg, size);
    m[0] = (msg[0] & MSGH_COMPLEX) | (MT_MOVE_SEND_ONCE << 8); m[1] = size; m[2] = 0; m[3] = reply; m[4] = 0; m[5] = id + 100;
    dx_lock(&ipc);
    kreply(reply, q);
    dx_unlock(&ipc);
}
/* mo-4zvmmv: a copy of SZ bytes of this program at ADDR for an out-of-line reply, and a KERN_ code. The copy goes through a memory file: write(2) answers EFAULT for a
 * range that the program cannot read, where a plain copy would stop it. The caller frees the copy with vm_deallocate, which rounds to 4 KiB pages as this does. */
static int vm_read_copy(u64 addr, u64 sz, u64 *out)
{
    *out = 0;
    if (sz >> 32) return KERN_INVALID_ARGUMENT; /* the reply's count has 32 bits */
    if (!sz) return KERN_SUCCESS;
    int m = (int)lsys2(L_memfd_create, "dxrun-vm-read", 1 /* MFD_CLOEXEC */);
    if (m < 0) return KERN_RESOURCE_SHORTAGE;
    u64 n = 0; long r = 1;
    while (n < sz && (r = lsys3(L_write, m, addr + n, sz - n)) > 0) n += (u64)r;
    int kr = n == sz ? KERN_SUCCESS : r == -14 /* EFAULT */ ? KERN_INVALID_ADDRESS : KERN_RESOURCE_SHORTAGE;
    if (!kr) {
        r = lsys6(L_mmap, 0, (sz + 0xfff) & ~0xffful, PROT_READ | PROT_WRITE, L_MAP_PRIVATE, m, 0);
        if (r < 0 && r > -4096) kr = KERN_RESOURCE_SHORTAGE; else *out = (u64)r;
    }
    lsys1(L_close, m);
    return kr;
}
/* Enqueue a kernel-made exception in its receiver format (IPC locked). */
static void exception_enqueue(struct dx_port *p, const u32 *msg, u32 size)
{
    struct qmsg *q = qalloc(size);
    memcpy(q->data, msg, size);
    struct dx_port *reply = lookup(msg[2]);
    if (reply) reply->sorefs++;
    if (msg[0] & MSGH_COMPLEX) {
        for (u32 i = 0; i < msg[6]; i++) {
            struct dx_port *right = lookup(msg[7 + 3 * i]);
            if (right) right->srefs++;
        }
    }
    enqueue(p, q);
}

int dx_kmsg_send(u32 to, u32 *msg, u32 size)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(to);
    if (!p || p->kind != P_NORMAL || !p->recv) { dx_unlock(&ipc); return MACH_SEND_INVALID_DEST; }
    exception_enqueue(p, msg, size);
    dx_unlock(&ipc);
    return 0;
}
void dx_reply_rc(u32 reply, u32 id, int rc) { reply_rc(reply, id, rc); }
void dx_reply_port1(u32 reply, u32 id, u32 name, u32 disp, u32 *extra, u32 nextra) { reply_port1(reply, id, name, disp, extra, nextra); }

static u64 all_image_infos_addr, all_image_infos_size;
void dx_set_all_image_infos(u64 a, u64 s) { all_image_infos_addr = a; all_image_infos_size = s; }
void dx_all_image_infos(u64 *a, u64 *s) { *a = all_image_infos_addr; *s = all_image_infos_size; }

static void fill_time(u32 *o, u64 usec) { o[0] = (u32)(usec / 1000000); o[1] = (u32)(usec % 1000000); }

static int vm_map_anon(u64 *addrp, u64 size, u64 mask, int flags, int prot);
static int vmprot(u32 p);
/* ---- memory entries (10.INIX-670) ----
 * A memory entry is a copy: mach_make_memory_entry takes the bytes when it is made, as MAP_MEM_VM_COPY asks (what LaunchServices asks),
 * and mach_vm_map with an entry maps a fresh copy of them. MAP_MEM_NAMED_CREATE makes zeroed memory. A share (MAP_MEM_VM_SHARE, or no
 * flag) is also a copy: dxrun has no shared VM objects, so writes after the entry was made, or to a mapping of it, are not seen by the
 * other side. An entry that leaves the process takes its bytes to the broker (BK_MEMPUT), and a process that maps an entry it got from
 * elsewhere fetches them (BK_MEMGET). */
#define MAP_MEM_NAMED_CREATE 0x020000
#define MAP_MEM_ONLY 0x010000
#define MAP_MEM_USE_DATA_ADDR 0x100000
#define MAP_MEM_VM_COPY 0x200000 /* xnu memory_object_types.h: the entry holds a copy of the range as it is now */
#define MAP_MEM_4K_DATA_ADDR 0x800000
#define VM_FLAGS_RETURN_DATA_ADDR 0x100000
#define MEM_PAGE 0x4000ul
static u8 *mem_alloc(u64 n)
{
    long r = lsys6(L_mmap, 0, n ? n : MEM_PAGE, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    return r < 0 && r > -4096 ? NULL : (u8 *)r;
}
static int mementry_make(u32 parent, u64 sz, u64 off, u32 perm, u32 *name, u64 *osz)
{
    if (perm & MAP_MEM_ONLY) return KERN_INVALID_ARGUMENT; /* changing an existing entry's cache mode: nothing has asked for it */
    int data = (perm & (MAP_MEM_USE_DATA_ADDR | MAP_MEM_4K_DATA_ADDR)) != 0;
    u64 base, len, doff;
    const u8 *src = NULL;
    dx_lock(&ipc);
    struct dx_port *pp = parent ? lookup(parent) : NULL;
    if (parent && (!pp || pp->kind != P_MEMENTRY || (!pp->mem && pp->memfd <= 0))) { dx_unlock(&ipc); return KERN_INVALID_ARGUMENT; }
    int pfd = -1; u64 pfoff = 0; u32 pfprot = 0;
    if (perm & MAP_MEM_NAMED_CREATE) { base = 0; doff = 0; len = (sz + MEM_PAGE - 1) & ~(MEM_PAGE - 1); }
    else {
        doff = off & (MEM_PAGE - 1); base = off - doff; len = (doff + sz + MEM_PAGE - 1) & ~(MEM_PAGE - 1);
        if (pp) {
            base += pp->memoff; /* a parent made with a data address counts offsets from its data */
            doff = base & (MEM_PAGE - 1); base -= doff; len = (doff + sz + MEM_PAGE - 1) & ~(MEM_PAGE - 1);
            if (!sz) len = pp->memsize > base ? pp->memsize - base : 0;
            if (base + len > pp->memsize) { dx_unlock(&ipc); return KERN_INVALID_ARGUMENT; }
            if (dx.memshare && pp->memfd > 0 && !pp->memcopy) {
                pfd = pp->memfd; pfoff = pp->memfdoff + base; pfprot = (perm & 7) ? (perm & 7) : pp->memfdprot;
            } else if (pp->mem) {
                src = pp->mem + base;
            }
        } else {
            if (!sz) { dx_unlock(&ipc); return KERN_INVALID_ARGUMENT; }
            src = (const u8 *)base;
        }
    }
    /* 14.INIX-936: a parent that has a descriptor but no bytes here (DXRUN_MEMSHARE off, or a copy parent) has nothing to give: do not return a zero-filled sub-entry */
    if (pp && !(perm & MAP_MEM_NAMED_CREATE) && pfd <= 0 && !src) { dx_unlock(&ipc); return KERN_INVALID_ARGUMENT; }
    u8 *mem = mem_alloc(len);
    if (!mem) { dx_unlock(&ipc); return KERN_RESOURCE_SHORTAGE; }
    if (pfd > 0) {
        u64 done = 0;
        while (done < len) { long r = lsys4(L_pread64, pfd, (u64)mem + done, len - done, pfoff + done); if (r <= 0) break; done += (u64)r; }
    } else if (src) memcpy(mem, src, len);
    u32 n = alloc_port(P_MEMENTRY);
    struct dx_port *p = lookup(n);
    p->srefs = 1; p->mem = mem; p->memsize = len; p->memoff = data ? doff : 0;
    /* 10.INIX-708: shared with another task on request. 10.INIX-711: not for MAP_MEM_VM_COPY, whose entry is a snapshot: its maker may
     * free the range at once (libxpc does for a large data object, which secinitd sends containermanagerd); the mapping task takes the
     * copy from the broker (DXK_ENTRY answers KERN_NOT_SUPPORTED). */
    if (dx.tasktokens && !pp && !(perm & (MAP_MEM_NAMED_CREATE | MAP_MEM_VM_COPY))) p->srcaddr = base;
    p->memcopy = (perm & MAP_MEM_VM_COPY) != 0;
    if (dx.tasktokens && pfd > 0 && !p->memcopy) {
        int dfd = (int)lsys3(L_fcntl, pfd, 1030 /* F_DUPFD_CLOEXEC */, 900);
        if (dfd >= 0) { p->memfd = dfd; p->memfdoff = pfoff; p->memfdprot = pfprot; }
    }
    int own = dx.tasktokens && !pp && (dx.memshare || !(perm & MAP_MEM_NAMED_CREATE));
    dx_unlock(&ipc);
    if (own) mementry_memfd(p, n, base, (perm & (dx.memshare ? (MAP_MEM_VM_COPY | MAP_MEM_NAMED_CREATE) : MAP_MEM_VM_COPY)) != 0); /* 10.INIX-860, 14.INIX-936 */
    *name = n; *osz = data ? sz : len;
    return KERN_SUCCESS;
}
static long bk_fetch(u32 op, const void *p1, u32 n1, u8 **out, u64 *outn);
/* mach_vm_map with a memory entry: shared memfd mapping when available and !copy, else a new private copy */
static int mementry_map(u32 obj, u64 *addrp, u64 sz, u64 mask, int fl, u64 off, int copy, int prot)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(obj);
    if (!p || (p->kind != P_MEMENTRY && !(p->gid && (p->kind == P_NORMAL || p->kind == P_DEAD) && !p->recv))) { dx_unlock(&ipc); return KERN_INVALID_ARGUMENT; }
    if (!p->mem && p->gid) { /* an entry made elsewhere (or made here and dropped): its bytes are with the broker */
        u64 g = p->gid, n = 0; u8 *b = NULL;
        long st = bk_fetch(BK_MEMGET, &g, 8, &b, &n);
        p = lookup(obj);
        if (st != 0 || !p) { if (b) dx_free(b); dx_unlock(&ipc); DX_TRACE(1, "dxrun: no memory for entry 0x%x (gid %lu): %ld\n", obj, g, st); return st > 0 ? (int)st : KERN_INVALID_ARGUMENT; }
        DX_TRACE(2, "dxrun: entry 0x%x (gid %lu): 0x%lx bytes from the broker\n", obj, g, n);
        u8 *mem = mem_alloc(n);
        if (!mem) { dx_free(b); dx_unlock(&ipc); return KERN_RESOURCE_SHORTAGE; }
        memcpy(mem, b, n); dx_free(b);
        p->mem = mem; p->memsize = n; p->memoff = 0;
    }
    if (!p->mem && p->memfd <= 0) { dx_unlock(&ipc); return KERN_INVALID_ARGUMENT; }
    u64 start = p->memoff + off, have = start < p->memsize ? p->memsize - start : 0;
    u64 doff = start & (MEM_PAGE - 1);
    if (!sz) sz = have;
    if (sz > have) { dx_unlock(&ipc); return KERN_INVALID_ARGUMENT; }
    u64 addr = *addrp, len = (doff + sz + MEM_PAGE - 1) & ~(MEM_PAGE - 1);
    if (dx.memshare && p->memfd > 0 && !p->memcopy) {
        u64 foff = p->memfdoff + (start - doff);
        int mprot = prot ? prot : (PROT_READ | PROT_WRITE);
        int lfl = copy ? L_MAP_PRIVATE : L_MAP_SHARED;
        long r;
        if (fl & 1) r = dx_va_map(addr, len, mask + 1, mprot, lfl, p->memfd, foff);
        else {
            r = lsys6(L_mmap, addr, len, mprot, lfl | ((fl & 0x4000) ? L_MAP_FIXED : L_MAP_FIXED_NOREPLACE), p->memfd, foff);
            if (r != (long)addr) { if (r >= 0 || r < -4095) lsys2(L_munmap, r, len); dx_unlock(&ipc); return KERN_NO_SPACE; }
            dx_va_mapped((u64)r, len);
        }
        if (r < 0 && r > -4096) { dx_unlock(&ipc); return KERN_NO_SPACE; }
        *addrp = (u64)r + ((fl & VM_FLAGS_RETURN_DATA_ADDR) ? doff : 0);
        DX_TRACE(2, "dxrun: entry 0x%x: mapped local memfd %d at 0x%lx (%s)\n", obj, p->memfd, (u64)r, copy ? "copy" : "shared");
        dx_unlock(&ipc);
        if (!(fl & 1) && (fl & 0x4000)) dx_dyld_altname_unmapped((u64)r, len);
        return KERN_SUCCESS;
    }
    DX_TRACE(2, "dxrun: entry 0x%x: mapping 0x%lx at 0x%lx flags 0x%x\n", obj, len, addr, fl);
    int kr = vm_map_anon(&addr, len, mask, fl & ~VM_FLAGS_RETURN_DATA_ADDR, PROT_READ | PROT_WRITE);
    DX_TRACE(2, "dxrun: entry 0x%x: 0x%x at 0x%lx\n", obj, kr, addr);
    if (!kr) {
        u64 n = len < p->memsize - (start - doff) ? len : p->memsize - (start - doff);
        memcpy((void *)addr, p->mem + (start - doff), n);
        if (prot && prot != (PROT_READ | PROT_WRITE)) lsys3(L_mprotect, addr, len, prot);
        *addrp = (fl & VM_FLAGS_RETURN_DATA_ADDR) ? addr + doff : addr;
    }
    dx_unlock(&ipc);
    return kr;
}

/* 10.INIX-730: whether process PID is a DXRUN_ROOT_PROGS program: the Darwin program its dxrun runs (bsd.c dx_peer_program, from its Linux
 * command line) against the list every dxrun of the run inherits. 1 root, 0 not, -1 when PID is not a dxrun process. */
static int proc_is_root_prog(int pid)
{
    extern const char *dx_peer_program(int pid);
    const char *prog = dx_peer_program(pid);
    if (!prog) return -1;
    size_t al = strlen(prog);
    for (const char *q = dx.root_progs ? dx.root_progs : ""; *q; ) {
        const char *e = q; while (*e && *e != ',') e++;
        if ((size_t)(e - q) == al && !memcmp(q, prog, al)) return 1;
        q = *e ? e + 1 : e;
    }
    return 0;
}

/* ---- 10.INIX-783: the deferred reclamation ring (mach_vm 4822 allocate, 4823 flush, 4826 resize; trap -63) ----
 * libmalloc's xzm asks for a ring at start-up (mach_vm_reclaim_ring_allocate: 4822 with initial 0x3f8, max 0x4003f8 entries); with no
 * ring it printed "xzm: failed to initialize deferred reclamation buffer" on a terminal. The ring is shared with the kernel, laid out
 * as libsystem_kernel's mach_vm_reclaim_* (macOS 26.5) uses it: +16 u32 capacity, +20 max (the library writes both), +56 last
 * sample, +64 next accounting deadline, +72 reclaimable bytes, +80 their low mark (the library's), +88 head, +96 busy, +104 tail
 * (u64 indices; head and busy are the kernel's), +128 entries of 16 bytes {u64 address, u32 size, u32 action}; a cancelled entry is
 * zeroed. Replies (the MIG stubs): 4822 {kr, u64 ring, u64 next deadline}, 4823 and 4826 {kr, u64 bytes reclaimed, u64 next deadline}.
 * Mac oracle 43694676581 / 43695413030: the accounting trap on the task's own port with its ring is 0 with 0 bytes and a deadline set,
 * on another task's port MACH_SEND_INVALID_DEST, with no ring (an iOS simulator process: its libmalloc asks for none) KERN_NOT_FOUND;
 * a second 4822 from a task that has a ring kills it (SIGKILL), and so does any 4822 from an iOS simulator process (43696727286:
 * one with no ring, not forked); so does a 4822 on another task's port (the caller is killed; dxrun has no such port to give).
 * INFERRED, NOT OBSERVED: the kernel reserves the ring for its max capacity (resize returns no address); a 4822 with initial 0,
 * initial above max or max above 0x7ffff8 (the library refuses those before asking) is KERN_INVALID_ARGUMENT; action 1 drops the
 * contents and keeps the range (VM_RECLAIM_FREE), 2 deallocates it (VM_RECLAIM_DEALLOCATE); the sampling period is 1 s; the kernel
 * reclaims on its own only from the accounting trap, all pending entries once the ring counts more than 64 MiB reclaimable (XNU trims
 * under memory pressure, which dxrun does not see); resize reclaims every pending entry first. A ring is inherited across fork, as the
 * process's memory is. */
#define RR_HDR 128
static u64 rr_ring;
static u32 rr_cap, rr_max;
DX_LOCK(rr_lock);
static u64 rr_deadline(void)
{
    u64 f; __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(f));
    return dx_mach_absolute_time() + f;
}
/* reclaim up to n pending entries from head (the kernel's side of the head/busy/tail protocol); returns the bytes reclaimed */
static u64 rr_reclaim(u64 n)
{
    if (!rr_ring || !rr_cap) return 0;
    dx_lock(&rr_lock);
    volatile u64 *head = (u64 *)(rr_ring + 88), *busy = (u64 *)(rr_ring + 96), *tail = (u64 *)(rr_ring + 104);
    u64 h = __atomic_load_n(head, __ATOMIC_ACQUIRE), t = __atomic_load_n(tail, __ATOMIC_ACQUIRE);
    if (t <= h) { dx_unlock(&rr_lock); return 0; }
    u64 b = n < t - h ? h + n : t;
    __atomic_store_n(busy, b, __ATOMIC_SEQ_CST);
    t = __atomic_load_n(tail, __ATOMIC_SEQ_CST); /* the library moves tail back to an entry it is taking back: those stay */
    if (t < b) { b = t < h ? h : t; __atomic_store_n(busy, b, __ATOMIC_SEQ_CST); }
    u64 bytes = 0;
    for (u64 i = h; i < b; i++) {
        u64 *e = (u64 *)(rr_ring + RR_HDR + 16 * (i % rr_cap));
        u64 a = e[0], sz = (u32)e[1]; u32 act = (u32)(e[1] >> 32);
        if (!a || !sz) continue;
        u64 pa = a & ~0x3ffful, pl = ((a + sz + 0x3fff) & ~0x3ffful) - pa;
        if (act == 2) { if (lsys2(L_munmap, pa, pl) == 0) dx_va_unmapped(pa, pl); }
        else lsys3(L_madvise, pa, pl, 4 /* MADV_DONTNEED */);
        bytes += sz;
    }
    __atomic_store_n(head, b, __ATOMIC_RELEASE);
    dx_unlock(&rr_lock);
    DX_TRACE(1, "dxrun: reclaim ring entries %lu..%lu: %lu bytes\n", h, b, bytes);
    return bytes;
}
static int rr_call(u32 id, const u32 *a, u32 size, u32 *out)
{
    if (id == 4822) {
        if (size < 40) return MIG_BAD_ARGUMENTS;
        /* Mac oracle 43696727286: a 4822 from a task that has its ring, and any 4822 from an iOS simulator process (which has none:
         * its libmalloc asks for none), kills the task at once */
        if (rr_ring || dx.sim) { DX_TRACE(1, "dxrun: a reclamation ring %s: killed, as on a Mac\n", rr_ring ? "again" : "for a simulator process"); lsys2(L_kill, lsys0(L_getpid), 9); }
        u32 init = a[0], max = a[1];
        if (!init || init > max || max > 0x7ffff8) return KERN_INVALID_ARGUMENT;
        u64 sz = ((u64)RR_HDR + 16ull * max + 0x3fff) & ~0x3ffful, addr = 0;
        int kr = vm_map_anon(&addr, sz, 0, 1 /* VM_FLAGS_ANYWHERE */, PROT_READ | PROT_WRITE);
        if (kr) return kr;
        rr_ring = addr; rr_cap = init; rr_max = max;
        u64 dl = rr_deadline();
        *(u64 *)(out + 3) = addr; *(u64 *)(out + 5) = dl;
        DX_TRACE(1, "dxrun: reclamation ring 0x%lx: %u entries, at most %u\n", addr, init, max);
        return 0;
    }
    if (!rr_ring) return KERN_NOT_FOUND;
    if (size < 36) return MIG_BAD_ARGUMENTS;
    u64 bytes;
    if (id == 4823) bytes = rr_reclaim(a[0]);
    else { /* 4826 resize */
        if (!a[0] || a[0] > rr_max) return KERN_INVALID_ARGUMENT;
        bytes = rr_reclaim(~0ull);
        rr_cap = a[0];
    }
    *(u64 *)(out + 3) = bytes; *(u64 *)(out + 5) = rr_deadline();
    return 0;
}
/* mach_vm_reclaim_update_kernel_accounting_trap(task, *bytes_reclaimed, *next_deadline) */
static long rr_trap(u64 *x)
{
    if ((u32)x[0] != task_name) return MACH_SEND_INVALID_DEST;
    if (!rr_ring) return KERN_NOT_FOUND;
    u64 pending = __atomic_load_n((u64 *)(rr_ring + 72), __ATOMIC_RELAXED);
    u64 bytes = pending > (64ull << 20) ? rr_reclaim(~0ull) : 0;
    if (x[1]) *(u64 *)x[1] = bytes;
    if (x[2]) *(u64 *)x[2] = rr_deadline();
    return KERN_SUCCESS;
}

/* 10.INIX-843, Mac oracle 43690277165 (macOS 26.5 host and iOS 27.0 simulator): the flags word of ARM_THREAD_STATE64 is 0x1
 * (__DARWIN_ARM_THREAD_STATE64_FLAGS_NO_PTRAUTH, an arm64 process); cpsr has SSBS (bit 12) set besides NZCV, which Linux's pstate does not
 * show; a thread that has exited answers MACH_SEND_INVALID_DEST (its port is dead: the send fails on XNU, the MIG return code here) */
#define TS_FLAGS 0x1
#define TS_SSBS 0x1000
#define TS_GONE 0x10000003
static void arm64_get_state(const struct l_sigcontext *mc, u32 *state)
{
    memcpy(state, mc->regs, sizeof mc->regs);
    memcpy(state + 62, &mc->sp, sizeof mc->sp);
    memcpy(state + 64, &mc->pc, sizeof mc->pc);
    state[66] = (u32)mc->pstate | TS_SSBS;
    state[67] = TS_FLAGS;
}

static int exception_ports_rpc(u32 dest, const u32 *req, u32 size, u32 reply)
{
    u32 id = req[5];
    int thread = id >= 3600, op = (int)id - (thread ? 3613 : 3413);
    int get = op == 1, report = op != 0;
    if (get ? size != 36 || (req[0] & MSGH_COMPLEX) :
              size != 60 || !(req[0] & MSGH_COMPLEX) || req[6] != 1 || (req[9] >> 24)) {
        reply_rc(reply, id, MIG_BAD_ARGUMENTS);
        return 0;
    }

    u32 mask = req[get ? 8 : 12];
    struct exc_action new = {0};
    u32 disp = 0;
    if (!get) {
        new = (struct exc_action){ req[7], req[13], req[14] };
        disp = (req[9] >> 16) & 0xff;
    }

    struct exc_action old[EXC_TYPES_COUNT];
    u32 masks[EXC_TYPES_COUNT] = {0}, names[EXC_TYPES_COUNT] = {0}, count = 0;
    int rc = KERN_SUCCESS;
    dx_lock(&ipc);
    struct dx_port *target = lookup(dest), *handler = lookup(new.port), *rp = lookup(reply);
    int can_reply = rp && (rp->recv || (dx.tasktokens && rp->remote));
    u32 base = new.behavior & ~MACH_EXCEPTION_CODES;
    if (!target || target->kind != (thread ? P_THREAD : P_TASK) || (!thread && dest != task_name)) {
        rc = KERN_INVALID_ARGUMENT;
    } else if ((mask & ~EXC_MASK_VALID) ||
               (new.port && (!handler || handler->kind != P_NORMAL ||
                             base < EXCEPTION_DEFAULT || base > EXCEPTION_STATE_IDENTITY ||
                             (disp == MT_MAKE_SEND ? !handler->recv :
                              (disp != MT_MOVE_SEND && disp != MT_COPY_SEND) || !handler->srefs)))) {
        rc = KERN_INVALID_ARGUMENT;
    } else {
        struct exc_table *table = thread ? target->exceptions : &task_exceptions;
        if (!table && !get) table = target->exceptions = dx_calloc(sizeof *table);
        for (int i = 1; table && i < EXC_TYPES_COUNT; i++) {
            u32 bit = 1u << i;
            if (!(mask & bit)) continue;
            struct exc_action *action = &table->actions[i];
            if (report) {
                u32 j = 0;
                for (; j < count; j++)
                    if (old[j].port == action->port && old[j].behavior == action->behavior &&
                        old[j].flavor == action->flavor) break;
                if (j == count) {
                    old[count++] = *action;
                    struct dx_port *previous = lookup(action->port);
                    if (can_reply && previous && previous->kind != P_DEAD) {
                        previous->srefs++;
                        names[j] = action->port;
                    }
                }
                masks[j] |= bit;
            }
            if (!get) {
                if (handler) handler->exc_refs++;
                exc_put(action->port);
                *action = new;
            }
        }
        if (handler && disp == MT_MAKE_SEND) handler->mscount++;
        if (handler && disp == MT_MOVE_SEND) drop_right(new.port, MT_MOVE_SEND);
    }

    if (report && rc == KERN_SUCCESS && can_reply) {
        /* MIG uses 32 fixed descriptors, followed by three packed arrays. */
        u32 size = (106 + 3 * count) * 4;
        struct qmsg *q = qalloc(size);
        u32 *m = (u32 *)q->data;
        memset(m, 0, size);
        m[0] = MSGH_COMPLEX | (MT_MOVE_SEND_ONCE << 8);
        m[1] = size; m[3] = reply; m[5] = id + 100; m[6] = 32;
        for (u32 i = 0; i < 32; i++) m[9 + 3 * i] = MT_MOVE_SEND << 16;
        m[104] = 1; m[105] = count;
        for (u32 i = 0; i < count; i++) {
            m[7 + 3 * i] = names[i];
            m[106 + i] = masks[i];
            m[106 + count + i] = old[i].behavior;
            m[106 + 2 * count + i] = old[i].flavor;
        }
        kreply(reply, q);
    }
    bk_flush();
    dx_unlock(&ipc);
    if (!report || rc) reply_rc(reply, id, rc);
    return 0;
}

/* Cancel a request still queued on the destination. */
static void exception_cancel(struct dx_port *dest, u32 reply)
{
    if (!dest) return;
    struct qmsg *prev = NULL;
    for (struct qmsg *q = dest->head; q; prev = q, q = q->next) {
        if (((u32 *)q->data)[2] != reply) continue;
        if (prev) prev->next = q->next; else dest->head = q->next;
        if (dest->tail == q) dest->tail = prev;
        dest->qlen--;
        qmsg_release(q);
        dx_free(q);
        return;
    }
}

static int exception_wait(u32 to, u32 reply, u32 id, u32 *state)
{
    /* A server can discard the reply or be unable to receive while this thread
     * is stopped. Bound the wait and check for a destroyed destination. */
    u64 deadline = dx_mach_absolute_time() + dx.cntfrq * 5;
    for (;;) {
        dx_lock(&ipc);
        struct dx_port *rp = lookup(reply), *dest = lookup_entry(to);
        struct qmsg *q = rp ? rp->head : NULL;
        if (q || !rp || !dest || !dest->recv || dest->remote || dx_thread_count() <= 1 ||
            dx_mach_absolute_time() >= deadline) {
            int ok = 0;
            if (q && q->size >= 36) {
                const u32 *m = (const u32 *)q->data;
                ok = !(m[0] & MSGH_COMPLEX) && m[5] == id + 100 && !m[8];
                if (ok && state) {
                    ok = q->size == (11 + ARM_THREAD_STATE64_COUNT) * 4 &&
                         m[9] == ARM_THREAD_STATE64 && m[10] == ARM_THREAD_STATE64_COUNT;
                    if (ok) memcpy(state, m + 11, ARM_THREAD_STATE64_COUNT * sizeof *state);
                }
            }
            if (!q) exception_cancel(dest, reply);
            /* A listener can still hold the send-once right. Keep its dead name
             * until the listener drops it so a later fault cannot reuse the slot. */
            if (rp && rp->recv) drop_recv(reply, rp);
            exc_put(to);
            dx_unlock(&ipc);
            return ok ? (state ? EXCEPTION_STATE : EXCEPTION_DEFAULT) : 0;
        }
        int seq = rp->seq;
        dx_unlock(&ipc);
        struct l_timespec delay = { 0, 50000000 };
        dx_futex_wait(&rp->seq, seq, &delay);
    }
}

static int exception_raise(u32 thread, int task, u32 exc, const u64 *code, u32 count,
                           struct l_sigcontext *mc, u32 *new_state)
{
    dx_lock(&ipc);
    struct dx_port *tp = lookup(thread);
    struct exc_table *table = task ? &task_exceptions : tp ? tp->exceptions : NULL;
    struct exc_action action = table ? table->actions[exc] : (struct exc_action){0};
    struct dx_port *dest = lookup(action.port);
    u32 behavior = action.behavior & ~MACH_EXCEPTION_CODES;
    int state = behavior != EXCEPTION_DEFAULT, identity = behavior != EXCEPTION_STATE;
    if (!dest || dest->kind != P_NORMAL || !dest->recv || dest->remote ||
        (identity && !tp) ||
        (state && action.flavor != ARM_THREAD_STATE64)) {
        dx_unlock(&ipc);
        return 0;
    }

    int wide = (action.behavior & MACH_EXCEPTION_CODES) != 0;
    u32 id = (wide ? 2404 : 2400) + behavior;
    u32 reply = alloc_port(P_NORMAL);
    lookup(reply)->recv = 1;
    u32 m[7 + 6 + 4 + 4 + 2 + ARM_THREAD_STATE64_COUNT] = {
        (MT_MOVE_SEND << 8) | MT_MOVE_SEND_ONCE, 0, reply, action.port, 0, id
    };
    u32 n = 6;
    if (identity) {
        m[0] |= MSGH_COMPLEX;
        m[n++] = 2;
        m[n++] = thread;    m[n++] = 0; m[n++] = MT_MOVE_SEND << 16;
        m[n++] = task_name; m[n++] = 0; m[n++] = MT_MOVE_SEND << 16;
    }
    m[n++] = 0; m[n++] = 1; /* NDR */
    m[n++] = exc; m[n++] = count;
    for (u32 i = 0; i < count; i++) {
        m[n++] = (u32)code[i];
        if (wide) m[n++] = (u32)(code[i] >> 32);
    }
    if (state) {
        m[n++] = action.flavor; m[n++] = ARM_THREAD_STATE64_COUNT;
        arm64_get_state(mc, m + n);
        n += ARM_THREAD_STATE64_COUNT;
    }
    m[1] = n * 4;
    dest->exc_refs++; /* Keep the destination's name until this delivery ends. */
    exception_enqueue(dest, m, m[1]);
    dx_unlock(&ipc);
    return exception_wait(action.port, reply, id, state ? new_state : NULL);
}

int dx_raise_exception(struct l_ucontext *uc, u32 exc, const u64 *code, u32 count)
{
    struct dx_thread *t = dx_uc_thread(uc);
    if (!t || !t->port || dx_thread_count() <= 1) return 0;
    u32 state[ARM_THREAD_STATE64_COUNT];
    struct l_sigcontext *mc = &uc->uc_mcontext;
    struct l_ucontext *previous = t->trap_uc;
    t->trap_uc = uc; /* Allow the listener to inspect the faulting thread. */
    int handled = exception_raise(t->port, 0, exc, code, count, mc, state);
    if (!handled) handled = exception_raise(t->port, 1, exc, code, count, mc, state);
    /* A state reply may change NZCV. Keep Linux's privileged state bits. */
    if (handled == EXCEPTION_STATE) {
        memcpy(mc->regs, state, sizeof mc->regs);
        memcpy(&mc->sp, state + 62, sizeof mc->sp);
        memcpy(&mc->pc, state + 64, sizeof mc->pc);
        mc->pstate = (mc->pstate & ~0xf0000000ul) | (state[66] & 0xf0000000u);
    }
    t->trap_uc = previous;
    if (!previous && (__atomic_load_n(&t->suspend, __ATOMIC_ACQUIRE) > 0 ||
                      t->stop_kind == 2 || dx_ctl_pending())) dx_thread_trap_exit(t, uc);
    return handled;
}

static int mig_server(u32 dest, struct dx_port *dp, u32 *req, u32 size, u32 reply)
{
    u32 id = req[5];
    u32 *a = req + 8; /* after header + NDR */
    u32 out[512];
    int kind = dp->kind;
    DX_TRACE(1, "dxrun: MIG %d on %s port 0x%x args 0x%x 0x%x\n", id, kind == P_TASK ? "task" : kind == P_HOST ? "host" : kind == P_THREAD ? "thread" : kind == P_CLOCK ? "clock" : "kobject", dest, size > 32 ? a[0] : 0, size > 36 ? a[1] : 0);
    out[0] = 0; out[1] = 1; out[2] = 0;
    if (id != DXK_SEMA && id != DXK_EVLINK && kind == P_TASK && dp->tpid) { /* another task's name port (12.INIX-697) */
        /* 10.INIX-730: task_info(TASK_AUDIT_TOKEN) on it. runningboardd resolves each incoming connection's pid to a process and asks
         * for that task's audit token (task_name_for_pid, then task_info flavor 15); with KERN_INVALID_ARGUMENT it logs "Unable to obtain
         * an audit token for pid N", calls the client dead and cancels the connection, and LaunchServices' handshake fails (open: -10810).
         * xnu answers flavor 15 for a name port too. The token is the one that process's own messages carry (msg_recv): pid,
         * pidversion = the pid (10.INIX-728), uid 0 for a DXRUN_ROOT_PROGS program, else the user that runs dxrun */
        if (id == 3405 && size > 36 && a[0] == 15 && a[1] >= 8) {
            int r = proc_is_root_prog((int)dp->tpid);
            DX_TRACE(1, "dxrun: audit token of pid %u: root program %d\n", dp->tpid, r);
            if (r < 0) { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
            u32 uid = r ? 0 : dx.host_uid, gid = r ? 0 : dx.host_gid, *o = out + 4;
            o[0] = uid; o[1] = uid; o[2] = gid; o[3] = uid; o[4] = gid; o[5] = dp->tpid; o[6] = 100000; o[7] = dp->tpid;
            out[3] = 8; reply_simple(reply, id, out, 12); return 0;
        }
        /* 10.INIX-850: TASK_BASIC_INFO_64 on it: SpringBoard's elapsedCPUTimeForFrontBoard reads the app's CPU times so */
        if (id == 3405 && size > 36 && (a[0] == 18 || a[0] == 5)) {
            u32 n = a[1] < 10 ? a[1] : 10;
            dx_task_basic64((int)dp->tpid, out + 4);
            out[3] = n; reply_simple(reply, id, out, 4 + n); return 0;
        }
        DX_TRACE(1, "dxrun: MIG %d on the name port of pid %u: not implemented (KERN_INVALID_ARGUMENT)\n", id, dp->tpid);
        reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0;
    }
    switch (id) {
    case 200: { /* host_info(flavor, count) */
        u32 flavor = a[0], cnt = a[1];
        u32 *o = out + 4; u32 n = 0;
        memset(o, 0, 64 * 4);
        if (flavor == 1) { /* HOST_BASIC_INFO */
            o[0] = (u32)dx.ncpu; o[1] = (u32)dx.ncpu; o[2] = (u32)(dx.memsize > 0x80000000ul ? 0x80000000u : dx.memsize);
            o[3] = 0x0100000c; o[4] = 2; o[5] = 0; o[6] = (u32)dx.ncpu; o[7] = (u32)dx.ncpu; o[8] = (u32)dx.ncpu; o[9] = (u32)dx.ncpu;
            *(u64 *)(o + 10) = dx.memsize; n = 12;
        } else if (flavor == 3) { o[0] = 10; o[1] = 10; n = 2; }       /* HOST_SCHED_INFO: min_timeout, min_quantum (ms) */
        else if (flavor == 5) { o[0] = 0; o[1] = 0; o[2] = 31; o[3] = 31; o[4] = 47; o[5] = 63; o[6] = 0; o[7] = 127; n = 8; } /* HOST_PRIORITY_INFO */
        else if (flavor == 11) { n = cnt < 64 ? cnt : 64; }           /* HOST_PREFERRED_USER_ARCH etc. */
        else { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        if (n > cnt) n = cnt;
        out[3] = n;
        reply_simple(reply, id, out, 4 + n);
        return 0;
    }
    case 201: { /* host_kernel_version: kernel_version_t string[512] */
        const char *v = "Darwin Kernel Version 25.6.0: dxrun (iNIX); root:xnu/RELEASE_ARM64_T8103";
        out[3] = 0; out[4] = (u32)strlen(v) + 1; /* offset, count */
        memset(out + 5, 0, 512); memcpy(out + 5, v, strlen(v) + 1);
        reply_simple(reply, id, out, 5 + 128);
        return 0;
    }
    case 202: case 203: { out[3] = 16384; out[4] = 0; reply_simple(reply, id, out, 5); return 0; } /* host_page_size: vm_size_t */
    case 205: reply_port1(reply, id, dx_iokit_main_port(), MT_COPY_SEND, NULL, 0); return 0; /* host_get_io_main: the IOKit stand-in (iokit.c, 10.INIX-663) */
    case 206: reply_port1(reply, id, clock_name, MT_COPY_SEND, NULL, 0); return 0; /* host_get_clock_service */
    case 216: case 219: { /* host_statistics / host_statistics64 */
        u32 flavor = a[0], cnt = a[1];
        memset(out + 4, 0, 160 * 4);
        u32 n = cnt > 160 ? 160 : cnt;
        if (flavor == 2 || flavor == 4) { out[4] = (u32)(dx.memsize / 16384 / 2); } /* free pages */
        else if (flavor == 3) { /* HOST_CPU_LOAD_INFO */
            u64 t = dx_mach_absolute_time() / (dx.cntfrq / 100);
            out[4] = (u32)t; n = 4 < cnt ? 4 : cnt;
        }
        out[3] = n;
        reply_simple(reply, id, out, 4 + n);
        return 0;
    }
    case 217: reply_rc(reply, id, KERN_SUCCESS); return 0; /* host_request_notification */
    case 425: { /* kext_request(host_priv, user_log_flags, in request_data, out response_data, out log_data, out op_result)
                 * (mach/host_priv.defs). 10.INIX-730: diskarbitrationd reads the loaded kexts at start (OSKextCopyLoadedKextInfo) and
                 * exits 70 on MIG_BAD_ID ("Failed to read loaded kext info from kernel"); lsd's translocation server needs it running.
                 * No kext is loaded here: the answer is an empty XML dictionary, no log, op_result KERN_SUCCESS.
                 * Reply: header, body (2 descriptors), two OOL descriptors, NDR, response_dataCnt, log_dataCnt, op_result. */
        if (!reply) return 0;
        static const char empty[] = "<dict></dict>";
        u32 size = 24 + 4 + 16 * 2 + 8 + 4 * 3;
        struct qmsg *q = qalloc(size); u32 *m = (u32 *)q->data;
        q->next = NULL; q->size = size;
        m[0] = MSGH_COMPLEX | (MT_MOVE_SEND_ONCE << 8); m[1] = size; m[2] = 0; m[3] = reply; m[4] = 0; m[5] = id + 100;
        m[6] = 2;
        u64 buf = (u64)lsys6(L_mmap, 0, 0x4000, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
        memcpy((void *)buf, empty, sizeof empty);
        *(u64 *)(m + 7) = buf; m[9] = 1u << 24 | 1u << 8; m[10] = sizeof empty;   /* deallocate 0, copy VIRTUAL 1, type OOL 1 */
        *(u64 *)(m + 11) = 0; m[13] = 1u << 24 | 1u << 8; m[14] = 0;              /* no log */
        m[15] = 0; m[16] = 1;                                                     /* NDR */
        m[17] = sizeof empty; m[18] = 0; m[19] = KERN_SUCCESS;
        dx_lock(&ipc); kreply(reply, q); dx_unlock(&ipc);
        return 0;
    }
    case 225: { /* host_get_atm_diagnostic_flag(host, out uint32 flag): xnu returns KERN_SUCCESS with the commpage ATM diagnostic
                 * config, 0 unless set by host_set_atm_diagnostic_flag (osfmk/kern/host.c). logd_sim asks for it at start-up (INIX-661). */
        out[3] = 0; reply_simple(reply, id, out, 4); return 0; }
    case 412: /* host_get_special_port(node, which): HOST_PORT (1) is the host port itself (libdispatch's _dispatch_mach_host_port_init crashes
               * on 0); the other special ports (HOST_PRIV, the daemons') do not exist here */
        reply_port1(reply, id, a[1] == 1 ? host_name : 0, MT_COPY_SEND, NULL, 0); return 0;
    case 1000: { /* clock_get_time */
        struct l_timespec ts; lsys2(L_clock_gettime, 1, &ts);
        out[3] = (u32)ts.tv_sec; out[4] = (u32)ts.tv_nsec;
        reply_simple(reply, id, out, 5);
        return 0;
    }
    case 1001: { out[3] = 1; reply_simple(reply, id, out, 4); return 0; } /* clock_get_attributes */
    case 3402: { /* task_threads */
        u32 names[256]; u32 n = 0;
        extern int dx_thread_ports(u32 *out, int max);
        n = (u32)dx_thread_ports(names, 256);
        reply_ool_ports(reply, id, names, n);
        return 0;
    }
    case 3404: { /* _kernelrpc_mach_ports_lookup3 (libsyscall's mach_ports_lookup builds the array): the TASK_PORT_REGISTER_MAX
                  * registered ports as three port rights, NULL where none (osfmk/kern/ipc_tt.c) */
        if (!reply) return 0;
        u32 sz = 24 + 4 + 36;
        struct qmsg *q = qalloc(sz);
        u32 *m = (u32 *)q->data;
        q->next = NULL; q->size = sz; memset(m, 0, sz);
        m[0] = MSGH_COMPLEX | (MT_MOVE_SEND_ONCE << 8); m[1] = sz; m[3] = reply; m[5] = id + 100; m[6] = 3;
        dx_lock(&ipc);
        for (int i = 0; i < 3; i++) {
            struct dx_port *rp = lookup(registered[i]);
            u32 n = !rp ? 0 : rp->kind == P_DEAD ? ~0u : registered[i];
            m[7 + 3 * i] = n; ((u8 *)(m + 9 + 3 * i))[2] = MT_MOVE_SEND;
            if (n && n != ~0u) carry_right(n, MT_COPY_SEND);
        }
        struct dx_port *rq = lookup(reply);
        if (rq && own_so(rq)) rq->sorefs--;
        if (rq && rq->recv) enqueue(rq, q); else dx_free(q);
        dx_unlock(&ipc);
        return 0;
    }
    case 3403: { /* _kernelrpc_mach_ports_register3(port1, port2, port3): copied in, the old ones released (libsyscall's
                  * mach_ports_register refuses more than three with KERN_INVALID_ARGUMENT itself) */
        if (!(req[0] & MSGH_COMPLEX) || req[6] != 3 || size < 64) { reply_rc(reply, id, MIG_BAD_ID); return 0; }
        u32 nm[3], old[3];
        dx_lock(&ipc);
        for (int i = 0; i < 3; i++) {
            u32 n = req[7 + 3 * i]; u8 disp = ((u8 *)(req + 9 + 3 * i))[2];
            struct dx_port *rp = n && n != ~0u ? lookup(n) : NULL;
            if (rp && disp != MT_MOVE_SEND) carry_right(n, disp);
            nm[i] = rp ? n : 0;
            old[i] = registered[i]; registered[i] = nm[i];
        }
        dx_unlock(&ipc);
        DX_TRACE(1, "dxrun: mach_ports_register(0x%x, 0x%x, 0x%x)\n", nm[0], nm[1], nm[2]);
        for (int i = 0; i < 3; i++) if (old[i]) port_deallocate(old[i]);
        reply_rc(reply, id, KERN_SUCCESS); return 0;
    }
    case 3405: { /* task_info(flavor, count) */
        u32 flavor = a[0], cnt = a[1];
        u32 *o = out + 4; u32 n = 0;
        memset(o, 0, 128 * 4);
        if (flavor == 17) { /* TASK_DYLD_INFO */
            *(u64 *)o = all_image_infos_addr; *(u64 *)(o + 2) = all_image_infos_size; o[4] = 1; n = 5;
        } else if (flavor == 15) { /* TASK_AUDIT_TOKEN */
            u32 uid = dx.as_root ? 0 : dx.host_uid, gid = dx.as_root ? 0 : dx.host_gid;
            o[0] = uid; o[1] = uid; o[2] = gid; o[3] = uid; o[4] = gid; o[5] = dx.host_pid; o[6] = 100000; o[7] = dx_pidversion(); n = 8;
        } else if (flavor == 18 || flavor == 5) { /* TASK_BASIC_INFO_64 (10.INIX-850: its own layout, from /proc) */
            dx_task_basic64((int)dx.host_pid, o); n = 10;
        } else if (flavor == 20) { /* MACH_TASK_BASIC_INFO */
            u64 rss = 64ul << 20;
            *(u64 *)o = 0x400000000ul; *(u64 *)(o + 2) = rss; *(u64 *)(o + 4) = rss; n = flavor == 20 ? 12 : 10;
        } else if (flavor == 22) { /* TASK_VM_INFO */
            *(u64 *)o = 16384; *(u64 *)(o + 2) = 0x400000000ul; *(u64 *)(o + 4) = 64ul << 20; *(u64 *)(o + 18) = 64ul << 20; n = cnt < 93 ? cnt : 93;
        } else if (flavor == 3) { n = 4; } /* TASK_THREAD_TIMES_INFO */
        else if (flavor == 2) { n = 8; }   /* TASK_EVENTS_INFO */
        else if (flavor == 30 || flavor == 27 || flavor == 29) { n = cnt < 64 ? cnt : 64; }
        else { DX_TRACE(1, "dxrun: task_info flavor %u unsupported\n", flavor); reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        if (n > cnt) n = cnt;
        out[3] = n;
        reply_simple(reply, id, out, 4 + n);
        return 0;
    }
    case 3406: reply_rc(reply, id, KERN_SUCCESS); return 0; /* task_set_info */
    case 3409: { /* task_get_special_port(which) (osfmk/kern/ipc_tt.c task_get_special_port_internal; 10.INIX-622, 10.INIX-659) */
        u32 w = a[0], b = 0;
        if (w == 1 || w == 3 || w == 5 || w == 6) b = task_name; /* kernel, name, inspect, read: the one task port dxrun has */
        else if (w == 2 || w == 4 || w == 9 || w == 10 || w == 11) {
            dx_lock(&ipc);
            struct dx_port *sp = lookup(special[w]);
            b = !sp ? 0 : sp->kind == P_DEAD ? ~0u : special[w];
            if (w == 2 && !b) b = host_name;
            dx_unlock(&ipc);
        } else { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        reply_port1(reply, id, b == ~0u ? ~0u : b, MT_COPY_SEND, NULL, 0); return 0;
    }
    case 3410: { /* task_set_special_port: body count, port descriptor (name, disposition), NDR, which. The right is copied in and the old
                  * one released; TASK_ACCESS_PORT cannot be replaced once set and the kernel-made ports cannot be set (KERN_NO_ACCESS) */
        if (!(req[0] & MSGH_COMPLEX) || req[6] != 1 || size < 52) { reply_rc(reply, id, MIG_BAD_ID); return 0; }
        u32 nm = req[7], w = req[12]; u8 disp = ((u8 *)(req + 9))[2];
        int kr = KERN_SUCCESS; u32 old = 0;
        dx_lock(&ipc);
        struct dx_port *np = nm && nm != ~0u ? lookup(nm) : NULL;
        if (np && disp != MT_MOVE_SEND) carry_right(nm, disp);
        if (w == 1 || w == 3 || w == 5 || w == 6) kr = KERN_NO_ACCESS;
        else if (w != 2 && w != 4 && w != 9 && w != 10 && w != 11) kr = KERN_INVALID_ARGUMENT;
        else if (w == 9 && special[9]) kr = KERN_NO_ACCESS;
        else { old = special[w]; special[w] = np ? nm : 0; }
        dx_unlock(&ipc);
        DX_TRACE(1, "dxrun: task_set_special_port(%u, 0x%x) -> %d\n", w, nm, kr);
        if (!kr && np && w == 4 && dx.boot_publish && dx.broker) publish_bootstrap(nm);
        if (kr && np) port_deallocate(nm);
        if (old) port_deallocate(old);
        reply_rc(reply, id, kr); return 0;
    }
    case 3413: case 3414: case 3415:
    case 3613: case 3614: case 3615:
        return exception_ports_rpc(dest, req, size, reply);
    case 3412: case 3420: case 3426: reply_rc(reply, id, KERN_SUCCESS); return 0; /* policy set */
    case 3418: { /* semaphore_create(policy, value) */
        int value = (int)a[1];
        dx_lock(&ipc);
        u32 s = alloc_port(P_SEMA); struct dx_port *sp = lookup(s); sp->sema = value; sp->srefs = 0;
        dx_unlock(&ipc);
        reply_port1(reply, id, s, MT_MAKE_SEND, NULL, 0);
        return 0;
    }
    case 3419: { /* semaphore_destroy(semaphore port descriptor) */
        u32 s = req[7];
        dx_lock(&ipc); destroy_port(s); dx_unlock(&ipc);
        reply_rc(reply, id, KERN_SUCCESS);
        return 0;
    }
    case 3421: { /* task_policy_get(flavor, count, get_default) */
        u32 cnt = a[1]; if (cnt > 16) cnt = 16;
        out[3] = cnt; memset(out + 4, 0, cnt * 4); out[4 + cnt] = 0;
        reply_simple(reply, id, out, 5 + cnt);
        return 0;
    }
    case 3444: case 3445: case 3446: case 3447: case 3448: case 3449: case 3450: reply_rc(reply, id, KERN_SUCCESS); return 0; /* dyld image info registrations */
    /* 9.INIX-679: task_get_exc_guard_behavior and task_set_exc_guard_behavior (task.defs routines 52 and 53). The behaviour is kept and
       read back; nothing raises guard exceptions here. AddressSanitizer sets it at start and warned "returned -303" without this. */
    /* 10.INIX-708 (DXRUN_TASKTOKENS): task_create_identity_token and task_identity_token_get_task_port (mach/task.defs, osfmk/kern/
     * task_ident.c). A token names this task; any flavour of task port it is asked for is this task's port, which can then leave the
     * process (bk_export). CarbonCore's coreservicesd session check-in (10054) sends the token, and coreservicesd upgrades it to the
     * client's task port to map its shared segments into the client (Mac oracle run 42127545277). */
    case 3457:
        if (!dx.tasktokens || kind != P_TASK) goto unimplemented;
        { dx_lock(&ipc); u32 t = alloc_port(P_IDTOKEN); lookup(t)->srefs = 1; dx_unlock(&ipc);
          DX_TRACE(1, "dxrun: task identity token 0x%x\n", t);
          reply_port1(reply, id, t, MT_MOVE_SEND, NULL, 0); return 0; }
    case 3458:
        if (!dx.tasktokens || kind != P_IDTOKEN) goto unimplemented;
        DX_TRACE(1, "dxrun: identity token 0x%x: task port (flavour %u)\n", dest, size >= 36 ? a[0] : 0);
        reply_port1(reply, id, task_name, MT_COPY_SEND, NULL, 0); return 0;
    case DXK_PID:
        if (!dx.tasktokens) goto unimplemented;
        out[2] = 0; out[3] = dx.host_pid; reply_simple(reply, id, out, 4); return 0;
    case DXK_SHARE: { /* args: address, size (u64 each); reply: rc, pid, fd, offset of the address in the fd (u64), protection */
        if (!dx.tasktokens) goto unimplemented;
        u64 ad, sz; memcpy(&ad, a, 8); memcpy(&sz, a + 2, 8);
        out[2] = (u32)xtask_share(ad, sz, out + 3);
        reply_simple(reply, id, out, 8); return 0;
    }
    case DXK_ENTRY: { /* on a memory entry of this task: args offset, size (u64 each); reply as DXK_SHARE */
        if (!dx.tasktokens || kind != P_MEMENTRY) goto unimplemented;
        u64 off, sz; memcpy(&off, a, 8); memcpy(&sz, a + 2, 8);
        /* 10.INIX-711: an entry with neither a source range nor its own pages (a MAP_MEM_VM_COPY snapshot whose last right here left) is
         * not shared: its bytes went to the broker when it left, and the mapping task takes them from there (KERN_NOT_SUPPORTED tells it
         * so), as without the setting */
        if (dp->memfd > 0) { /* 10.INIX-860: the entry's own pages */
            dx_lock(&ipc); u64 start = dp->memoff + off, have = start < dp->memsize ? dp->memsize - start : 0, fo = dp->memfdoff + start; dx_unlock(&ipc);
            if (!sz) sz = have;
            out[2] = sz && sz <= have ? KERN_SUCCESS : KERN_INVALID_ARGUMENT;
            out[3] = (u32)lsys0(dx.memshare ? L_gettid : L_getpid); out[4] = (u32)dp->memfd; out[5] = (u32)fo; out[6] = (u32)(fo >> 32); out[7] = dp->memfdprot;
            reply_simple(reply, id, out, 8); return 0;
        }
        if (!dp->srcaddr && !dp->mem) { out[2] = KERN_NOT_SUPPORTED; reply_simple(reply, id, out, 8); return 0; }
        dx_lock(&ipc); u64 base = dp->srcaddr ? dp->srcaddr : (u64)dp->mem, start = dp->memoff + off, have = start < dp->memsize ? dp->memsize - start : 0; dx_unlock(&ipc);
        if (!sz) sz = have;
        out[2] = sz && sz <= have ? (u32)xtask_share(base + start, sz, out + 3) : KERN_INVALID_ARGUMENT;
        reply_simple(reply, id, out, 8); return 0;
    }
    case DXK_FILE: /* on a fileport of this task, args: the key of the caller's socket (dx_fdbox_open); reply: rc. The file is in that socket before the reply leaves */
        if (!dx.tasktokens || kind != P_FILEPORT || size < 64) goto unimplemented;
        dx_lock(&ipc); dp = lookup(dest); out[2] = dp && dp->kind == P_FILEPORT && !dx_fdbox_send(a, dp->fpfd) ? KERN_SUCCESS : KERN_INVALID_ARGUMENT; dx_unlock(&ipc);
        reply_simple(reply, id, out, 3); return 0;
    case DXK_SEMA: {
        if (!dx.tasktokens) goto unimplemented;
        dx_lock(&ipc);
        struct dx_port *sp = lookup(dest);
        int ok = sp && sp->kind == P_SEMA;
        int f = ok ? sp->memfd : 0;
        dx_unlock(&ipc);
        if (!ok) { reply_rc(reply, id, MACH_SEND_INVALID_DEST); return 0; }
        out[2] = f > 0 ? KERN_SUCCESS : KERN_INVALID_ARGUMENT; out[3] = (u32)lsys0(L_gettid); out[4] = (u32)f;
        reply_simple(reply, id, out, 5); return 0;
    }
    case DXK_EVLINK: {
        if (!dx.tasktokens) goto unimplemented;
        dx_lock(&ipc);
        struct dx_port *ep = lookup(dest);
        int ok = ep && ep->kind == P_EVENTLINK && ep->evlink;
        int f = ok ? ep->evlink->memfd : 0;
        u32 side = ok ? (u32)ep->evside : 0;
        dx_unlock(&ipc);
        if (!ok) { reply_rc(reply, id, MACH_SEND_INVALID_DEST); return 0; }
        out[2] = f > 0 ? KERN_SUCCESS : KERN_INVALID_ARGUMENT; out[3] = (u32)lsys0(L_gettid); out[4] = (u32)f; out[5] = side;
        reply_simple(reply, id, out, 6); return 0;
    }
    case 716200: { /* mach_eventlink_create(task, option, out eventlink_pair[2]) */
        if (!reply) return 0;
        if (kind != P_TASK) { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        u32 option = size >= 36 ? a[0] : 0;
        if (option != 0 /* MELC_OPTION_NONE */ && option != 1 /* MELC_OPTION_NO_COPYIN */) {
            DX_TRACE(1, "dxrun: mach_eventlink_create unsupported option 0x%x\n", option);
            reply_rc(reply, id, 46 /* KERN_NOT_SUPPORTED */);
            return 0;
        }
        int m = (int)lsys2(L_memfd_create, "dxrun-evlink", 1 /* MFD_CLOEXEC */);
        if (m < 0) { reply_rc(reply, id, KERN_RESOURCE_SHORTAGE); return 0; }
        if (lsys2(L_ftruncate, m, 4096) < 0) { lsys1(L_close, m); reply_rc(reply, id, KERN_RESOURCE_SHORTAGE); return 0; }
        long r = lsys6(L_mmap, 0, 4096, PROT_READ | PROT_WRITE, L_MAP_SHARED, m, 0);
        if (r < 0 && r > -4096) { lsys1(L_close, m); reply_rc(reply, id, KERN_RESOURCE_SHORTAGE); return 0; }
        int fd = (int)lsys3(L_fcntl, m, 1030 /* F_DUPFD_CLOEXEC */, 900);
        lsys1(L_close, m);
        if (fd < 0) {
            lsys2(L_munmap, (u64)r, 4096);
            reply_rc(reply, id, KERN_RESOURCE_SHORTAGE); return 0;
        }
        struct dx_evlink_ref *ref = dx_alloc(sizeof *ref);
        if (!ref) {
            lsys1(L_close, fd); lsys2(L_munmap, (u64)r, 4096);
            reply_rc(reply, id, KERN_RESOURCE_SHORTAGE); return 0;
        }
        struct dx_evlink *e = (struct dx_evlink *)r;
        e->count[0] = 0; e->count[1] = 0; e->seq[0] = 0; e->seq[1] = 0; e->dead = 0;
        ref->e = e; ref->refs = 2; ref->memfd = fd;
        dx_lock(&ipc);
        u32 n0 = alloc_port(P_EVENTLINK);
        u32 n1 = alloc_port(P_EVENTLINK);
        struct dx_port *p0 = lookup(n0), *p1 = lookup(n1);
        p0->evlink = ref; p0->evside = 0; p0->srefs = 0;
        p1->evlink = ref; p1->evside = 1; p1->srefs = 0;
        dx_unlock(&ipc);
        DX_TRACE(1, "dxrun: mach_eventlink_create -> 0x%x 0x%x\n", n0, n1);
        reply_port2(reply, id, n0, n1, MT_MAKE_SEND);
        return 0;
    }
    case 716201: { /* mach_eventlink_destroy(eventlink) */
        if (kind != P_EVENTLINK) { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        dx_lock(&ipc);
        struct dx_port *ep = lookup(dest);
        if (ep && ep->evlink) evlink_kill(ep->evlink);
        dx_unlock(&ipc);
        reply_rc(reply, id, KERN_SUCCESS);
        return 0;
    }
    case 716202: /* mach_eventlink_associate(eventlink, thread, ...) */
    case 716203: { /* mach_eventlink_disassociate(eventlink, option) */
        if (kind != P_EVENTLINK) { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        reply_rc(reply, id, KERN_SUCCESS);
        return 0;
    }
    case 3452: out[3] = exc_guard_behavior; reply_simple(reply, id, out, 4); return 0;
    case 3453: exc_guard_behavior = a[0]; reply_rc(reply, id, KERN_SUCCESS); return 0;
    case 3600: { /* thread_terminate */
        reply_rc(reply, id, KERN_SUCCESS);
        return 0;
    }
    case 3612: { /* thread_info(flavor, count) */
        u32 flavor = a[0], cnt = a[1];
        u32 *o = out + 4; u32 n;
        memset(o, 0, 32 * 4);
        if (flavor == 3) { o[5] = 1; n = 10; }                           /* THREAD_BASIC_INFO: policy TS, run_state RUNNING */
        else if (flavor == 4) {                                           /* THREAD_IDENTIFIER_INFO */
            extern u64 dx_thread_id_for_port(u32 port, u64 *pthread);
            u64 pt = 0; u64 tid = dx_thread_id_for_port(dest, &pt);
            *(u64 *)o = tid; *(u64 *)(o + 2) = pt; *(u64 *)(o + 4) = 0; n = 6;
        } else if (flavor == 5) { n = 28; }                               /* THREAD_EXTENDED_INFO */
        else { n = cnt < 32 ? cnt : 32; }
        if (n > cnt) n = cnt;
        out[3] = n;
        reply_simple(reply, id, out, 4 + n);
        return 0;
    }
    case 3617: case 3611: reply_rc(reply, id, KERN_SUCCESS); return 0;
    /* 10.INIX-843: thread_suspend, thread_resume, thread_get_state (Mac oracle docs/research/artifacts/inix-843/: fixtures/tstate843.c) */
    case 3605: case 3606: {
        struct dx_thread *t = dx_thread_for_port(dest);
        if (!t) { reply_rc(reply, id, TS_GONE); return 0; }
        reply_rc(reply, id, id == 3605 ? dx_thread_suspend(t) : dx_thread_resume(t));
        return 0;
    }
    case 3603: {
        u32 flavor = a[0], cnt = a[1] > 1296 ? 1296 : a[1];  /* MIG: at most THREAD_STATE_MAX words */
        struct dx_thread *t = dx_thread_for_port(dest);
        if (!t) { reply_rc(reply, id, TS_GONE); return 0; }
        u32 need = flavor == 6 ? 68 : flavor == 1 ? 70 : flavor == 7 ? 4 : flavor == 17 ? 132 : flavor == 15 ? 130 : 0;
        if (!need || cnt < need) { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        int self = t->tid == (int)lsys0(L_gettid), held = 0;
        if (!self && !__atomic_load_n(&t->stopped, __ATOMIC_ACQUIRE)) {  /* XNU stops a running thread for the read (thread_get_state) */
            if (dx_thread_suspend(t)) { reply_rc(reply, id, TS_GONE); return 0; }
            held = 1;
        }
        /* a workqueue thread that has not run Darwin code has no user context: all zero. INFERRED, NOT OBSERVED (XNU zeroes a new
         * thread's saved state; no Mac record of such a thread) */
        struct l_ucontext *uc = self ? t->trap_uc : t->stop_uc;
        u32 *o = out + 4; memset(o, 0, need * 4);
        if (uc && (flavor == 6 || flavor == 1)) {
            u32 *w = o;
            if (flavor == 1) { o[0] = 6; o[1] = 68; w = o + 2; }
            arm64_get_state(&uc->uc_mcontext, w);
        } else if (uc && flavor == 17) {
            extern void *dx_uc_fpsimd(struct l_ucontext *uc);
            u32 *f = dx_uc_fpsimd(uc);
            if (f) { memcpy(o, f + 4, 512); o[128] = f[2]; o[129] = f[3]; }
        }
        /* ARM_EXCEPTION_STATE64: the thread's last exception, a stale value. The Mac's host thread shows its last svc (esr 0x56000080: EC
         * 0x15 SVC64, imm 0x80), its simulator thread an instruction abort (a page-in dxrun does not see). INFERRED: dxrun gives the svc
         * of a thread that has made a Darwin call, else zeros. ARM_DEBUG_STATE64: zeros (no debug registers set: Mac oracle) */
        if (flavor == 7 && t->last_call) o[2] = 0x56000080;
        if (held) dx_thread_resume(t);
        out[3] = need;
        reply_simple(reply, id, out, 4 + need);
        return 0;
    }
    case 3618: { /* thread_policy_get */
        u32 cnt = a[1]; if (cnt > 16) cnt = 16;
        out[3] = cnt; memset(out + 4, 0, cnt * 4); out[4 + cnt] = 0;
        reply_simple(reply, id, out, 5 + cnt);
        return 0;
    }
    case 3200: { /* mach_port_names: two OOL arrays; answer empty */
        reply_ool_ports(reply, id, NULL, 0);
        return 0;
    }
    case 3201: { /* mach_port_type(name) */
        if (a[0] == 0xffffffffu) { out[3] = 0x100000; reply_simple(reply, id, out, 4); return 0; } /* 10.INIX-844: MACH_PORT_DEAD is a dead name (XNU) */
        dx_lock(&ipc); struct dx_port *p = lookup(a[0]); u32 t = p ? port_type(p) : 0; dx_unlock(&ipc);
        if (!p) { reply_rc(reply, id, KERN_INVALID_NAME); return 0; }
        out[3] = t; reply_simple(reply, id, out, 4); return 0;
    }
    case 3207: { /* mach_port_get_refs(name, right) -> urefs (10.INIX-659: checks dead-name references; ipc_right_info) */
        if (a[0] == 0xffffffffu) { /* 10.INIX-844: MACH_PORT_DEAD holds one send or send-once reference (XNU) */
            if (a[1] == 0 || a[1] == 2) { out[3] = 1; reply_simple(reply, id, out, 4); } else reply_rc(reply, id, KERN_INVALID_NAME);
            return 0;
        }
        dx_lock(&ipc); struct dx_port *p = lookup(a[0]); u32 r = 0;
        if (p) switch (a[1]) {
            case 0: r = p->kind == P_DEAD ? 0 : p->srefs; break;
            case 1: r = p->recv ? 1 : 0; break;
            case 2: r = own_so(p); break;
            case 3: r = p->kind == P_SET; break;
            case 4: r = p->kind == P_DEAD ? p->srefs : 0; break;
        }
        dx_unlock(&ipc);
        if (!p) { reply_rc(reply, id, KERN_INVALID_NAME); return 0; }
        if (a[1] > 4) { reply_rc(reply, id, KERN_INVALID_VALUE); return 0; }
        out[3] = r; reply_simple(reply, id, out, 4); return 0;
    }
    case 3204: { u32 n; int r = port_allocate(a[0], &n); out[2] = (u32)r; out[3] = n; reply_simple(reply, id, out, 4); return 0; }
    case 3217: { /* mach_port_get_attributes(name, flavor, count) */
        u32 nm = a[0], flavor = a[1], cnt = a[2];
        dx_lock(&ipc); struct dx_port *p = lookup(nm);
        memset(out + 4, 0, 32 * 4);
        u32 n = cnt < 10 ? cnt : 10;
        if (p && flavor == 2) { out[4] = p->npsets ? 1 : 0; out[5] = p->seqno; out[6] = p->mscount; out[7] = p->qlimit; out[8] = (u32)p->qlen; out[9] = p->sorefs; out[10] = p->srefs ? 1 : 0; }
        else if (p && flavor == 1) { out[4] = p->qlimit; n = 1; }
        dx_unlock(&ipc);
        if (!p) { reply_rc(reply, id, KERN_INVALID_NAME); return 0; }
        out[3] = n; reply_simple(reply, id, out, 4 + n); return 0;
    }
    case 3218: { /* mach_port_set_attributes(name, flavor, info[], count) */
        dx_lock(&ipc); struct dx_port *p = lookup(a[0]); if (p && a[1] == 1) p->qlimit = a[3]; dx_unlock(&ipc);
        reply_rc(reply, id, p ? KERN_SUCCESS : KERN_INVALID_NAME); return 0;
    }
    case 3229: { dx_lock(&ipc); struct dx_port *p = lookup(a[0]); if (p) p->context = *(u64 *)(a + 1); dx_unlock(&ipc); reply_rc(reply, id, p ? KERN_SUCCESS : KERN_INVALID_NAME); return 0; }
    case 3240: { /* mach_port_is_connection_for_service(connection, service) -> filter_policy_id (10.INIX-670): libxpc asks
                    * it of each new peer; dxrun keeps no service-port links, so answer as the kernel does for a port that
                    * was not made as a service port */
        reply_rc(reply, id, KERN_INVALID_CAPABILITY); return 0; }
    case 3228: { dx_lock(&ipc); struct dx_port *p = lookup(a[0]); u64 c = p ? p->context : 0; dx_unlock(&ipc); *(u64 *)(out + 3) = c; reply_simple(reply, id, out, 5); return 0; }
    case 3213: { /* mach_port_request_notification: body count, notify port descriptor, NDR, name, msgid, sync -> previous (10.INIX-659) */
        u32 prev = 0;
        if (!(req[0] & MSGH_COMPLEX) || req[6] != 1 || size < 60) { reply_rc(reply, id, MIG_BAD_ID); return 0; }
        int kr = req_notify(req[12], req[13], req[14], req[7], ((u8 *)(req + 9))[2], &prev);
        if (kr) reply_rc(reply, id, kr); else reply_port1(reply, id, prev, MT_MOVE_SEND_ONCE, NULL, 0);
        return 0;
    }
    case 3215: { /* 10.INIX-844: mach_port_extract_right(name, msgt_name) -> poly, polyPoly. The task is this task, so the right comes back in the
                  * reply to this name space: send rights merge under the name, as on the Mac (tests/extract_right.rs, Mac oracle). dxrun keeps
                  * send-once rights under the port's name, so MAKE_SEND_ONCE returns the name, where the Mac gives a new one; a receive right
                  * moved back (MOVE_RECEIVE) keeps its name, where the Mac frees it and gives a new one. */
        u32 nm = a[0], d = a[1], back = nm, rd = d;
        dx_lock(&ipc); struct dx_port *p = lookup(nm); int kr = KERN_SUCCESS;
        if (!p || p->kind == P_FREE) kr = KERN_INVALID_NAME;
        else if (p->kind == P_DEAD) { /* a dead name: send or send-once copy/move gives MACH_PORT_DEAD (10.INIX-955) */
            if (d == MT_COPY_SEND || d == MT_MOVE_SEND || d == MT_MOVE_SEND_ONCE) {
                back = 0xffffffffu;
                rd = recv_disp(d);
                if (d != MT_COPY_SEND && p->srefs && !--p->srefs) dead_free(p);
            } else if (d == MT_MAKE_SEND || d == MT_MAKE_SEND_ONCE || d == MT_MOVE_RECEIVE) kr = KERN_INVALID_RIGHT;
            else kr = KERN_INVALID_VALUE;
        } else switch (d) {
            case MT_MAKE_SEND: case MT_MAKE_SEND_ONCE: case MT_MOVE_RECEIVE:
                if (!p->recv || p->kind == P_SET) kr = KERN_INVALID_RIGHT;
                break;
            case MT_COPY_SEND: case MT_MOVE_SEND:
                if (!p->srefs) kr = KERN_INVALID_RIGHT;
                break;
            case MT_MOVE_SEND_ONCE:
                if (!own_so(p)) kr = KERN_INVALID_RIGHT;
                break;
            default: kr = KERN_INVALID_VALUE;
        }
        dx_unlock(&ipc);
        DX_TRACE(1, "dxrun: mach_port_extract_right name 0x%x msgt 0x%x -> kr %d name 0x%x\n", nm, d, kr, back);
        if (kr) { reply_rc(reply, id, kr); return 0; }
        reply_port1(reply, id, back, rd, NULL, 0);
        return 0;
    }
    case 3214: { /* the 10.INIX-622 stand-in, kept as it was */
        reply_port1(reply, id, 0, MT_MOVE_SEND_ONCE, NULL, 0);
        return 0;
    }
    case 4800: { /* mach_vm_allocate(address, size, flags) -> address */
        u64 addr = *(u64 *)a, sz = *(u64 *)(a + 2); int fl = (int)a[4];
        if (fl & 1) addr = 0; /* 10.INIX-731: VM_FLAGS_ANYWHERE ignores the address, as the trap above */
        int kr = vm_map_anon(&addr, sz, 0, fl, PROT_READ | PROT_WRITE);
        out[2] = (u32)kr; *(u64 *)(out + 3) = kr ? 0 : addr; reply_simple(reply, id, out, 5); return 0;
    }
    case 4801: { /* mach_vm_deallocate(address, size) */
        u64 addr = *(u64 *)a, sz = (*(u64 *)(a + 2) + 0xfff) & ~0xffful;
        if (sz) { lsys2(L_munmap, addr, sz); dx_share_unmapped(addr, sz); dx_dyld_altname_unmapped(addr, sz); }
        reply_rc(reply, id, KERN_SUCCESS); return 0;
    }
    case 4802: { /* mach_vm_protect(address, size, set_maximum, new_protection) */
        u64 addr = *(u64 *)a, sz = *(u64 *)(a + 2);
        long rr = lsys3(L_mprotect, addr & ~0xffful, ((addr & 0xfff) + sz + 0xfff) & ~0xffful, vmprot(a[5] & 7));
        reply_rc(reply, id, rr ? KERN_PROTECTION_FAILURE : KERN_SUCCESS); return 0;
    }
    case 4804: { /* mach_vm_read(address, size) -> out-of-line data (mo-4zvmmv); IOHIDEventSystemClient answers each property request of the event server with it */
        u64 ad, sz, buf = 0; memcpy(&ad, a, 8); memcpy(&sz, a + 2, 8);
        int kr = vm_read_copy(ad, sz, &buf);
        if (kr) { DX_TRACE(1, "dxrun: mach_vm_read 0x%lx size 0x%lx failed %d\n", ad, sz, kr); reply_rc(reply, id, kr); return 0; }
        u32 m[14]; memset(m, 0, sizeof m);
        m[0] = MSGH_COMPLEX; m[6] = 1; memcpy(m + 7, &buf, 8); m[9] = 1u << 8 | 1u << 24; m[10] = (u32)sz; /* out-of-line memory, virtual copy */
        m[12] = 1; m[13] = (u32)sz; /* NDR, count */
        dx_reply_raw(reply, id, m, sizeof m); return 0;
    }
    case 4807: { /* mach_vm_copy(source, size, dest); BOM storage grows its image with it */
        memmove((void *)*(u64 *)(a + 4), (void *)*(u64 *)a, *(u64 *)(a + 2));
        reply_rc(reply, id, KERN_SUCCESS); return 0;
    }
    case 4808: { /* mach_vm_read_overwrite(source, size, dest) -> outsize */
        u64 sz = *(u64 *)(a + 2);
        memmove((void *)*(u64 *)(a + 4), (void *)*(u64 *)a, sz);
        out[2] = KERN_SUCCESS; *(u64 *)(out + 3) = sz; reply_simple(reply, id, out, 5); return 0;
    }
    case 4803: case 4809: case 4810: reply_rc(reply, id, KERN_SUCCESS); return 0; /* inherit, msync, behavior_set */
    case 4817: { /* _mach_make_memory_entry(parent entry desc; NDR, size, offset, permission) -> entry, size (10.INIX-670) */
        if (!(req[0] & MSGH_COMPLEX) || size < 24 + 4 + 12 + 8 + 20) { reply_rc(reply, id, MIG_BAD_ARGUMENTS); return 0; }
        u32 *m = req + 7 + 3 * req[6] + 2, parent = req[7], name = 0;
        u64 sz, off, osz = 0; memcpy(&sz, m, 8); memcpy(&off, m + 2, 8);
        int kr = mementry_make(parent, sz, off, m[4], &name, &osz);
        if (kr) { DX_TRACE(1, "dxrun: mach_make_memory_entry size 0x%lx offset 0x%lx permission 0x%x failed %d\n", sz, off, m[4], kr); reply_rc(reply, id, kr); return 0; }
        DX_TRACE(1, "dxrun: memory entry 0x%x: size 0x%lx offset 0x%lx permission 0x%x\n", name, sz, off, m[4]);
        u32 extra[4] = { 0, 1 /* NDR */, (u32)osz, (u32)(osz >> 32) };
        reply_port1(reply, id, name, MT_MOVE_SEND, extra, 4);
        return 0;
    }
    case 4811: { /* mach_vm_map(object port desc; address, size, mask, flags, offset, copy, cur, max, inheritance) */
        u32 *m = (req[0] & MSGH_COMPLEX) ? req + 7 + 3 * req[6] + 2 : req + 8;
        u32 obj = (req[0] & MSGH_COMPLEX) ? req[7] : 0;
        u64 addr = *(u64 *)m, sz = *(u64 *)(m + 2), mask = *(u64 *)(m + 4), off; int fl = (int)m[6];
        memcpy(&off, m + 7, 8);
        int cur = (int)m[10];
        int kr;
        u32 vp = 0;
        int shared = obj && dx.tasktokens && xtask_remote(obj);
        if (shared) kr = xtask_map_entry(obj, &addr, sz, mask, fl, off, (int)m[9], &vp, (u32)cur & 7); /* 10.INIX-708 */
        if (shared && kr != KERN_NOT_SUPPORTED) ; /* mapped shared, or failed */
        else if (obj) kr = mementry_map(obj, &addr, sz, mask, fl, off, (int)m[9], vmprot((u32)cur & 7)); /* 10.INIX-711, 14.INIX-936 */
        else kr = vm_map_anon(&addr, sz, mask, fl, vmprot((u32)cur & 7) ? vmprot((u32)cur & 7) : PROT_READ | PROT_WRITE);
        if (kr) DX_TRACE(1, "dxrun: mach_vm_map obj 0x%x size 0x%lx flags 0x%x failed %d\n", obj, sz, fl, kr);
        out[2] = (u32)kr; *(u64 *)(out + 3) = kr ? 0 : addr; reply_simple(reply, id, out, 5); return 0;
    }
    case 4821: /* mach_vm_remap_new(src_task desc; target_address, size, mask, flags, src_address, copy, cur, max, inheritance) */
        if (!dx.taskports) goto unimplemented;
        /* fall through: the same request up to the protections, the same reply */
    case 4813: { /* mach_vm_remap(src_task desc; target_address, size, mask, flags, src_address, copy, inheritance) */
        u32 *m = req + 7 + 3 * req[6] + 2;
        u64 addr = *(u64 *)m, sz = *(u64 *)(m + 2), mask = *(u64 *)(m + 4), src; int fl = (int)m[6];
        memcpy(&src, m + 7, 8);
        if (dx.taskports && req[6] >= 1) { /* 10.INIX-705: from another process's task port (dbg.c): a copy through its debug stub */
            extern int dx_dbg_pid(u32 task); extern int dx_dbg_read(u32 task, u64 addr, void *buf, u64 n);
            u32 st = req[7];
            if (dx_dbg_pid(st)) {
                /* only ANYWHERE and OVERWRITE matter here; the copy starts at the returned address (VM_FLAGS_RETURN_DATA_ADDR or not) */
                int kr = vm_map_anon(&addr, sz, mask, fl & 0x4001, PROT_READ | PROT_WRITE);
                if (!kr && dx_dbg_read(st, src, (void *)addr, sz)) { lsys2(L_munmap, addr, (sz + 0x3fff) & ~0x3ffful); kr = KERN_INVALID_ADDRESS; }
                out[2] = (u32)kr; *(u64 *)(out + 3) = kr ? 0 : addr; out[5] = 3; out[6] = 7;
                reply_simple(reply, id, out, 7); return 0;
            }
        }
        if (dx.tasktokens && req[6] >= 1 && xtask_remote(req[7])) { /* 10.INIX-708: from another process's task port that travelled */
            u32 vp = 3; int copy = (int)(((u8 *)m)[36]);
            int kr = xtask_map_shared(req[7], &addr, sz, mask, fl, src, copy, &vp);
            DX_TRACE(1, "dxrun: mach_vm_remap from task 0x%x 0x%lx size 0x%lx -> 0x%x at 0x%lx\n", req[7], src, sz, kr, addr);
            out[2] = (u32)kr; *(u64 *)(out + 3) = kr ? 0 : addr; out[5] = vp; out[6] = 7;
            reply_simple(reply, id, out, 7); return 0;
        }
        if (!(int)m[9]) { /* mo-4zvmmv: no copy: both addresses show the same pages */
            u32 vp = 0; int kr = remap_own(src, sz, &addr, mask, fl, &vp);
            DX_TRACE(1, "dxrun: mach_vm_remap 0x%lx size 0x%lx flags 0x%x -> 0x%x at 0x%lx protection %u\n", src, sz, fl, kr, addr, vp);
            out[2] = (u32)kr; *(u64 *)(out + 3) = kr ? 0 : addr; out[5] = vp; out[6] = 7;
            reply_simple(reply, id, out, 7); return 0;
        }
        int prot = dx_va_prot(src), kr = vm_map_anon(&addr, sz, mask, fl, PROT_READ | PROT_WRITE);
        if (!kr) {
            memcpy((void *)addr, (void *)src, sz);
            lsys3(L_mprotect, addr, (sz + 0x3fff) & ~0x3ffful, prot);
            if (prot & PROT_EXEC) __clear_cache((void *)addr, (void *)(addr + sz));
        }
        u32 vp = (prot & PROT_READ ? 1 : 0) | (prot & PROT_WRITE ? 2 : 0) | (prot & PROT_EXEC ? 4 : 0);
        out[2] = (u32)kr; *(u64 *)(out + 3) = kr ? 0 : addr; out[5] = vp; out[6] = 7;
        reply_simple(reply, id, out, 7); return 0;
    }
    case 4822: case 4823: case 4826: { /* 10.INIX-783: the deferred reclamation ring */
        int kr = rr_call(id, a, size, out);
        out[2] = (u32)kr;
        if (kr) reply_rc(reply, id, kr); else reply_simple(reply, id, out, 7);
        return 0;
    }
    case 8000: case 8001: /* task_restartable_ranges_register, _synchronize */
        reply_rc(reply, id, KERN_SUCCESS); return 0;
    case 4815: { /* mach_vm_region_recurse(address, nesting_depth, infoCnt) of this task (10.INIX-772) */
        extern int dx_vm_region_next(u64 addr, u64 *lo, u64 *hi, u32 *prot, u32 *shared);
        u64 lo, hi; u32 prot, shr, cnt = a[3], n;
        if (kind != P_TASK || dp->tpid || size < 48 || dx_vm_region_next(*(u64 *)a, &lo, &hi, &prot, &shr)) { reply_rc(reply, id, KERN_INVALID_ADDRESS); return 0; }
        /* the info is vm_region_submap_info_64 (19 words) or its short form (12 words, VM_REGION_SUBMAP_SHORT_INFO_COUNT_64); both leave
         * is_submap 0, so the caller does not descend. share_mode: SM_SHARED 4, SM_PRIVATE 2 */
        /* xnu: 12 to 15 words give the short form, 16 or more the full one cut at the count (V0 16 words, V1 17, V2 19) */
        if (cnt < 12) { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        n = cnt < 16 ? 12 : cnt > 19 ? 19 : cnt;
        memset(out + 9, 0, 19 * 4);
        u32 *in = out + 9; in[0] = prot; in[1] = 7; in[2] = 1;
        if (cnt < 16) { in[6] = 1; in[7] = (shr ? 4u : 2u) << 24; } else { in[10] = 1; in[11] = (shr ? 4u : 2u) << 24; }
        /* the depth is the one reached: 0, as this entry is no submap */
        out[2] = KERN_SUCCESS; *(u64 *)(out + 3) = lo; *(u64 *)(out + 5) = hi - lo; out[7] = 0; out[8] = n;
        reply_simple(reply, id, out, 9 + n); return 0;
    }
    case 4816: /* mach_vm_region */
        reply_rc(reply, id, KERN_INVALID_ADDRESS); return 0;
    default:
    unimplemented:
        DX_TRACE(1, "dxrun: MIG id %u on kernel object 0x%x not implemented\n", id, dest);
        if (dx.strict) dx_fatal("MIG id %u not implemented", id);
        reply_rc(reply, id, MIG_BAD_ID);
        return 0;
    }
}

/* ---- semaphores ---- */
/* 10.INIX-951: back a local P_SEMA with a shared 4 KiB memfd page so other processes can wait/signal it via shared futex (ipc held) */
static int sema_make_shared(struct dx_port *p)
{
    if (p->shsema) return 0;
    int m = (int)lsys2(L_memfd_create, "dxrun-sema", 1 /* MFD_CLOEXEC */);
    if (m < 0) return -1;
    if (lsys2(L_ftruncate, m, 4096) < 0) { lsys1(L_close, m); return -1; }
    long r = lsys6(L_mmap, 0, 4096, PROT_READ | PROT_WRITE, L_MAP_SHARED, m, 0);
    if (r < 0 && r > -4096) { lsys1(L_close, m); return -1; }
    int fd = (int)lsys3(L_fcntl, m, 1030 /* F_DUPFD_CLOEXEC */, 900);
    lsys1(L_close, m);
    if (fd < 0) { lsys2(L_munmap, (u64)r, 4096); return -1; }
    struct dx_shsema_ref *ref = dx_alloc(sizeof *ref);
    if (!ref) { lsys1(L_close, fd); lsys2(L_munmap, (u64)r, 4096); return -1; }
    struct dx_shsema *s = (struct dx_shsema *)r;
    s->count = p->sema; s->seq = p->seq; s->dead = 0; s->all_gen = 0;
    ref->s = s; ref->refs = 1;
    p->shsema = ref; p->memfd = fd;
    __atomic_add_fetch(&p->seq, 1, __ATOMIC_SEQ_CST);
    dx_futex_wake(&p->seq, 0x7fffffff);
    return 0;
}
/* resolve a remote port to its creator's shared semaphore page via DXK_SEMA (ipc NOT held); returns +1 ref */
static struct dx_shsema_ref *sema_resolve_remote(u32 name)
{
    if (!dx.tasktokens || !xtask_remote(name)) return NULL;
    u32 o[3];
    if (xtask_call(name, DXK_SEMA, NULL, 0, o, 3) || o[0]) return NULL;
    char path[64]; dx_snprintf(path, sizeof path, "/proc/%u/fd/%u", o[1], o[2]);
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, path, 2 /* O_RDWR */ | L_O_CLOEXEC, 0);
    if (fd < 0) return NULL;
    long r = lsys6(L_mmap, 0, 4096, PROT_READ | PROT_WRITE, L_MAP_SHARED, fd, 0);
    lsys1(L_close, fd);
    if (r < 0 && r > -4096) return NULL;
    struct dx_shsema_ref *fresh = dx_alloc(sizeof *fresh);
    if (!fresh) { lsys2(L_munmap, (u64)r, 4096); return NULL; }
    fresh->s = (struct dx_shsema *)r; fresh->refs = 1;
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    struct dx_shsema_ref *out = NULL;
    if (p && p->kind == P_NORMAL && p->remote) {
        if (!p->shsema) { p->shsema = fresh; fresh = NULL; }
        out = p->shsema;
        __atomic_add_fetch(&out->refs, 1, __ATOMIC_RELAXED);
    }
    dx_unlock(&ipc);
    if (fresh) shsema_put(fresh);
    return out;
}
static int shsema_scale(void)
{
    static int cached;
    int s = __atomic_load_n(&cached, __ATOMIC_RELAXED);
    if (s) return s;
    s = 1;
    for (int i = 0; i < dx.nkeepenv; i++) {
        if (!strncmp(dx.keepenv[i], "DXRUN_SHSEMA_SCALE=", 19)) {
            long v = dx_atol(dx.keepenv[i] + 19);
            if (v >= 1 && v <= 10) s = (int)v;
            break;
        }
    }
    __atomic_store_n(&cached, s, __ATOMIC_RELAXED);
    return s;
}
static int shsema_wait(struct dx_shsema *s, u64 deadline_abs, int timed)
{
    if (timed) {
        int scale = shsema_scale();
        if (scale > 1) {
            u64 now = dx_mach_absolute_time();
            if (deadline_abs > now) {
                u64 rem = deadline_abs - now;
                u64 min_long = 5ul * dx.cntfrq;
                u64 max_cap = 60ul * dx.cntfrq;
                if (rem >= min_long && rem < max_cap) {
                    u64 scaled = rem > max_cap / (u64)scale ? max_cap : rem * (u64)scale;
                    deadline_abs = scaled > ~0ul - now ? ~0ul : now + scaled;
                }
            }
        }
    }
    int gen = __atomic_load_n(&s->all_gen, __ATOMIC_ACQUIRE);
    for (;;) {
        if (__atomic_load_n(&s->dead, __ATOMIC_ACQUIRE)) return 37 /* KERN_TERMINATED */;
        int c = __atomic_load_n(&s->count, __ATOMIC_ACQUIRE);
        while (c > 0) {
            if (__atomic_compare_exchange_n(&s->count, &c, c - 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return KERN_SUCCESS;
        }
        if (__atomic_load_n(&s->all_gen, __ATOMIC_ACQUIRE) != gen) return KERN_SUCCESS;
        int seq = __atomic_load_n(&s->seq, __ATOMIC_ACQUIRE);
        if (__atomic_load_n(&s->count, __ATOMIC_ACQUIRE) > 0 || __atomic_load_n(&s->dead, __ATOMIC_ACQUIRE)
            || __atomic_load_n(&s->all_gen, __ATOMIC_ACQUIRE) != gen) continue;
        struct l_timespec ts, *tsp = NULL;
        if (timed) {
            u64 now = dx_mach_absolute_time();
            if (now >= deadline_abs) return KERN_OPERATION_TIMED_OUT;
            u64 rem = deadline_abs - now;
            u64 frac = rem % dx.cntfrq;
            ts.tv_sec = (i64)(rem / dx.cntfrq);
            ts.tv_nsec = (i64)(frac <= ~0ul / 1000000000ul ? frac * 1000000000ul / dx.cntfrq : frac / (dx.cntfrq / 1000000000ul));
            tsp = &ts;
        }
        if (wsys6(L_futex, &s->seq, L_FUTEX_WAIT, seq, tsp, 0, 0) == -4 && dx_sig_held()) return 14 /* KERN_ABORTED */;
    }
}
static int sema_wait(u32 name, u64 deadline_abs, int timed)
{
    for (;;) {
        dx_lock(&ipc);
        struct dx_port *p = lookup(name);
        if (!p) { dx_unlock(&ipc); return KERN_INVALID_NAME; }
        struct dx_shsema_ref *ref = p->shsema;
        if (ref) {
            __atomic_add_fetch(&ref->refs, 1, __ATOMIC_RELAXED);
            dx_unlock(&ipc);
            int kr = shsema_wait(ref->s, deadline_abs, timed);
            shsema_put(ref);
            return kr;
        }
        if (p->kind != P_SEMA) {
            int rem = (p->kind == P_NORMAL && p->remote && p->gid && dx.tasktokens);
            dx_unlock(&ipc);
            if (!rem) return KERN_INVALID_NAME;
            ref = sema_resolve_remote(name);
            if (!ref) return KERN_INVALID_NAME;
            int kr = shsema_wait(ref->s, deadline_abs, timed);
            shsema_put(ref);
            return kr;
        }
        if (p->sema > 0) { p->sema--; dx_unlock(&ipc); return KERN_SUCCESS; }
        int seq = p->seq;
        dx_unlock(&ipc);
        struct l_timespec ts, *tsp = NULL;
        if (timed) {
            u64 now = dx_mach_absolute_time();
            if (now >= deadline_abs) return KERN_OPERATION_TIMED_OUT;
            u64 ns = (deadline_abs - now) * 1000000000ul / dx.cntfrq;
            ts.tv_sec = (i64)(ns / 1000000000ul); ts.tv_nsec = (i64)(ns % 1000000000ul); tsp = &ts;
        }
        /* 10.INIX-831: a signal for this thread ends the wait (XNU: KERN_ABORTED; libdispatch waits again) */
        if (dx_futex_wait_sig(&p->seq, seq, tsp) == -4 && dx_sig_held()) return 14 /* KERN_ABORTED */;
    }
}
static int sema_signal(u32 name, int all)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    if (!p) { dx_unlock(&ipc); return KERN_INVALID_NAME; }
    struct dx_shsema_ref *ref = p->shsema;
    if (ref) {
        __atomic_add_fetch(&ref->refs, 1, __ATOMIC_RELAXED);
        dx_unlock(&ipc);
    } else if (p->kind != P_SEMA) {
        int rem = (p->kind == P_NORMAL && p->remote && p->gid && dx.tasktokens);
        dx_unlock(&ipc);
        if (!rem) return KERN_INVALID_NAME;
        ref = sema_resolve_remote(name);
        if (!ref) return KERN_INVALID_NAME;
    }
    if (ref) {
        if (all) __atomic_add_fetch(&ref->s->all_gen, 1, __ATOMIC_SEQ_CST);
        else __atomic_add_fetch(&ref->s->count, 1, __ATOMIC_SEQ_CST);
        __atomic_add_fetch(&ref->s->seq, 1, __ATOMIC_SEQ_CST);
        lsys6(L_futex, &ref->s->seq, L_FUTEX_WAKE, all ? 0x7fffffff : 1, 0, 0, 0);
        shsema_put(ref);
        return KERN_SUCCESS;
    }
    if (all) { if (p->sema < 0) p->sema = 0; } else p->sema++;
    __atomic_add_fetch(&p->seq, 1, __ATOMIC_SEQ_CST);
    dx_futex_wake(&p->seq, all ? 0x7fffffff : 1);
    dx_unlock(&ipc);
    return KERN_SUCCESS;
}

/* ---- mach_eventlink (14.INIX-789) ---- */
static inline u64 evlink_encode(u64 count, int kr)
{
    return (count & 0x00fffffffffffffful) | (((u64)(u8)kr) << 56);
}

/* resolve a remote eventlink port to its creator's shared page and side via DXK_EVLINK (ipc NOT held); returns +1 ref */
static struct dx_evlink_ref *evlink_resolve_remote(u32 name, u8 *side_out)
{
    if (!dx.tasktokens || !xtask_remote(name)) return NULL;
    u32 o[4];
    if (xtask_call(name, DXK_EVLINK, NULL, 0, o, 4) || o[0]) return NULL;
    char path[64]; dx_snprintf(path, sizeof path, "/proc/%u/fd/%u", o[1], o[2]);
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, path, 2 /* O_RDWR */ | L_O_CLOEXEC, 0);
    if (fd < 0) return NULL;
    long r = lsys6(L_mmap, 0, 4096, PROT_READ | PROT_WRITE, L_MAP_SHARED, fd, 0);
    lsys1(L_close, fd);
    if (r < 0 && r > -4096) return NULL;
    struct dx_evlink_ref *fresh = dx_alloc(sizeof *fresh);
    if (!fresh) { lsys2(L_munmap, (u64)r, 4096); return NULL; }
    fresh->e = (struct dx_evlink *)r; fresh->refs = 1; fresh->memfd = 0;
    u8 side = (u8)(o[3] & 1);
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    struct dx_evlink_ref *out = NULL;
    if (p && p->kind == P_NORMAL && p->remote) {
        if (!p->evlink) { p->evlink = fresh; p->evside = side; fresh = NULL; }
        out = p->evlink;
        *side_out = p->evside;
        __atomic_add_fetch(&out->refs, 1, __ATOMIC_RELAXED);
    }
    dx_unlock(&ipc);
    if (fresh) evlink_put(fresh);
    return out;
}

static struct dx_evlink_ref *evlink_get(u32 name, u8 *side_out)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    if (!p) { dx_unlock(&ipc); return NULL; }
    struct dx_evlink_ref *ref = p->evlink;
    if (ref) {
        *side_out = p->evside;
        __atomic_add_fetch(&ref->refs, 1, __ATOMIC_RELAXED);
        dx_unlock(&ipc);
        return ref;
    }
    int rem = (p->kind == P_NORMAL && p->remote && p->gid && dx.tasktokens);
    dx_unlock(&ipc);
    if (!rem) return NULL;
    return evlink_resolve_remote(name, side_out);
}

static int evlink_do_signal(struct dx_evlink *e, u8 side, u64 signal_count)
{
    if (__atomic_load_n(&e->dead, __ATOMIC_ACQUIRE)) return 37 /* KERN_TERMINATED */;
    u8 peer = side ^ 1;
    if (signal_count) {
        u64 cur = __atomic_load_n(&e->count[peer], __ATOMIC_ACQUIRE);
        while (cur < signal_count && !__atomic_compare_exchange_n(&e->count[peer], &cur, signal_count, 0, __ATOMIC_SEQ_CST, __ATOMIC_ACQUIRE)) { }
    } else {
        __atomic_add_fetch(&e->count[peer], 1, __ATOMIC_SEQ_CST);
    }
    __atomic_add_fetch(&e->seq[peer], 1, __ATOMIC_SEQ_CST);
    lsys6(L_futex, &e->seq[peer], L_FUTEX_WAKE, 0x7fffffff, 0, 0, 0);
    return KERN_SUCCESS;
}

static int evlink_do_wait(struct dx_evlink *e, u8 side, u64 *countp, u64 deadline, u32 option)
{
    if (deadline) {
        int scale = shsema_scale();
        if (scale > 1) {
            u64 now = dx_mach_absolute_time();
            if (deadline > now) {
                u64 rem = deadline - now;
                u64 min_long = 5ul * dx.cntfrq;
                u64 max_cap = 60ul * dx.cntfrq;
                if (rem >= min_long && rem < max_cap) {
                    u64 scaled = rem > max_cap / (u64)scale ? max_cap : rem * (u64)scale;
                    deadline = scaled > ~0ul - now ? ~0ul : now + scaled;
                }
            }
        }
    }
    u64 want = *countp & 0x00fffffffffffffful;
    for (;;) {
        if (__atomic_load_n(&e->dead, __ATOMIC_ACQUIRE)) return 37 /* KERN_TERMINATED */;
        u64 cur = __atomic_load_n(&e->count[side], __ATOMIC_ACQUIRE);
        if (want < cur) { *countp = cur; return KERN_SUCCESS; }
        if (option & 1 /* MELSW_OPTION_NO_WAIT */) { *countp = cur; return KERN_OPERATION_TIMED_OUT; }
        int seq = __atomic_load_n(&e->seq[side], __ATOMIC_ACQUIRE);
        cur = __atomic_load_n(&e->count[side], __ATOMIC_ACQUIRE);
        if (want < cur) { *countp = cur; return KERN_SUCCESS; }
        if (__atomic_load_n(&e->dead, __ATOMIC_ACQUIRE)) return 37 /* KERN_TERMINATED */;
        struct l_timespec ts, *tsp = NULL;
        if (deadline) {
            u64 now = dx_mach_absolute_time();
            if (now >= deadline) { *countp = cur; return KERN_OPERATION_TIMED_OUT; }
            u64 rem = deadline - now;
            u64 frac = rem % dx.cntfrq;
            ts.tv_sec = (i64)(rem / dx.cntfrq);
            ts.tv_nsec = (i64)(frac <= ~0ul / 1000000000ul ? frac * 1000000000ul / dx.cntfrq : frac / (dx.cntfrq / 1000000000ul));
            tsp = &ts;
        }
        if (wsys6(L_futex, &e->seq[side], L_FUTEX_WAIT, seq, tsp, 0, 0) == -4 && dx_sig_held()) {
            *countp = __atomic_load_n(&e->count[side], __ATOMIC_ACQUIRE);
            return KERN_ABORTED;
        }
    }
}

u64 dx_mach_eventlink_signal(u32 port, u64 signal_count)
{
    u8 side = 0;
    struct dx_evlink_ref *ref = evlink_get(port, &side);
    if (!ref) return evlink_encode(0, KERN_INVALID_NAME);
    int kr = evlink_do_signal(ref->e, side, signal_count);
    evlink_put(ref);
    return evlink_encode(0, kr);
}

u64 dx_mach_eventlink_wait_until(u32 port, u64 wait_count, u64 deadline, u32 clock_id, u32 option)
{
    if (deadline && clock_id != 1 /* KERN_CLOCK_MACH_ABSOLUTE_TIME */)
        return evlink_encode(wait_count, KERN_INVALID_ARGUMENT);
    u8 side = 0;
    struct dx_evlink_ref *ref = evlink_get(port, &side);
    if (!ref) return evlink_encode(wait_count, KERN_INVALID_NAME);
    u64 c = wait_count;
    int kr = evlink_do_wait(ref->e, side, &c, deadline, option);
    evlink_put(ref);
    return evlink_encode(c, kr);
}

u64 dx_mach_eventlink_signal_wait_until(u32 port, u64 wait_count, u64 signal_count, u64 deadline, u32 clock_id, u32 option)
{
    if (deadline && clock_id != 1 /* KERN_CLOCK_MACH_ABSOLUTE_TIME */)
        return evlink_encode(wait_count, KERN_INVALID_ARGUMENT);
    u8 side = 0;
    struct dx_evlink_ref *ref = evlink_get(port, &side);
    if (!ref) return evlink_encode(wait_count, KERN_INVALID_NAME);
    int kr = evlink_do_signal(ref->e, side, signal_count);
    u64 c = wait_count;
    if (kr == KERN_SUCCESS) kr = evlink_do_wait(ref->e, side, &c, deadline, option);
    evlink_put(ref);
    return evlink_encode(c, kr);
}

/* ---- vm ---- */
static int vm_map_anon(u64 *addrp, u64 size, u64 mask, int flags, int prot)
{
    u64 align = mask + 1 > 0x4000 ? mask + 1 : 0x4000;
    size = (size + 0x3fff) & ~0x3ffful;
    if (!size) return KERN_INVALID_ARGUMENT;
    if (!(flags & 1)) { /* VM_FLAGS_FIXED */
        long r = lsys6(L_mmap, *addrp, size, prot, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_NORESERVE | ((flags & 0x4000) ? L_MAP_FIXED : L_MAP_FIXED_NOREPLACE), -1, 0);
        if (r != (long)*addrp) { if (r > 0) lsys2(L_munmap, r, size); return KERN_NO_SPACE; }
        dx_va_mapped((u64)r, size);
        if (flags & 0x4000) dx_dyld_altname_unmapped(*addrp, size);
        return KERN_SUCCESS;
    }
    long r = dx_va_map(*addrp, size, align, prot, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_NORESERVE, -1, 0);
    if (r < 0 && r > -4096) return KERN_NO_SPACE;
    *addrp = (u64)r;
    return KERN_SUCCESS;
}

static int vmprot(u32 p) { return (p & 1 ? PROT_READ : 0) | (p & 2 ? PROT_WRITE : 0) | (p & 4 ? PROT_EXEC : 0); }

/* ---- Mach traps ---- */
extern long dx_mk_timer(int nr, u64 *a);
long dx_mach(int n, u64 *x, struct dx_regs *r)
{
    (void)r;
    DX_TRACE(1, "[%d] mach trap -%d 0x%lx 0x%lx 0x%lx 0x%lx 0x%lx 0x%lx\n", (int)lsys0(L_gettid), n, x[0], x[1], x[2], x[3], x[4], x[5]);
    /* 10.INIX-705: a vm or port trap on another task's port: libsyscall falls back to the MIG routine on MACH_SEND_INVALID_DEST, and dbg.c
     * serves that against the other process */
    if (dx.taskports && ((n >= 10 && n <= 25) || n == 40) && dx_kport_obj((u32)x[0], 0) >= 0) return MACH_SEND_INVALID_DEST;
    /* 10.INIX-708: the same for a task port of another process that came through machbroker: the MIG request goes to that process */
    if (dx.tasktokens && ((n >= 10 && n <= 25) || n == 40) && (u32)x[0] != task_name && xtask_remote((u32)x[0])) return MACH_SEND_INVALID_DEST;
    switch (n) {
    case 3: case 4: return (long)dx_mach_absolute_time(); /* MACH_ARM_TRAP_ABSTIME / CONTTIME */
    case 63: return rr_trap(x); /* 10.INIX-783: mach_vm_reclaim_update_kernel_accounting_trap */
    /* 10.INIX-731: with VM_FLAGS_ANYWHERE, xnu's mach_vm_allocate ignores the address passed in and searches from the map's minimum
     * (osfmk/vm/vm_user.c mach_vm_allocate_kernel), so callers leave it unset. Used as a hint, a stale value there made the search start
     * above the free range: logd_helper's harvest of the shared cache's strings failed KERN_NO_SPACE on every request */
    case 10: { u64 a = ((int)x[3] & 1) ? 0 : *(u64 *)x[1]; int kr = vm_map_anon(&a, x[2], 0, (int)x[3], PROT_READ | PROT_WRITE);
               if (kr) DX_TRACE(1, "dxrun: mach_vm_allocate 0x%lx flags 0x%x (address 0x%lx) failed %d\n", x[2], (int)x[3], *(u64 *)x[1], kr);
               if (!kr) *(u64 *)x[1] = a; return kr; }
    case 11: { if (x[3]) *(int *)x[3] = 0; return KERN_SUCCESS; } /* purgable control: state nonvolatile */
    case 12: { u64 a = x[1], s = (x[2] + 0xfff) & ~0xffful; if (s && lsys2(L_munmap, a, s) == 0) dx_va_unmapped(a, s); return KERN_SUCCESS; }
    case 13: return KERN_NOT_SUPPORTED;
    case 14: { long rr = lsys3(L_mprotect, x[1] & ~0xffful, ((x[1] & 0xfff) + x[2] + 0xfff) & ~0xffful, vmprot((u32)x[4] & 7)); return rr ? KERN_PROTECTION_FAILURE : KERN_SUCCESS; }
    case 15: { /* mach_vm_map_trap(target, *addr, size, mask, flags, cur_prot) */
        u64 a = *(u64 *)x[1]; int kr = vm_map_anon(&a, x[2], x[3], (int)x[4], vmprot((u32)x[5]) ? vmprot((u32)x[5]) : PROT_READ | PROT_WRITE);
        DX_TRACE(1, "    vm_map hint 0x%lx -> kr %d addr 0x%lx\n", *(u64 *)x[1], kr, a);
        if (!kr) *(u64 *)x[1] = a; return kr;
    }
    case 16: { u32 nm; int kr = port_allocate((u32)x[1], &nm); if (!kr) *(u32 *)x[2] = nm; return kr; }
    case 18: return port_deallocate((u32)x[1]);
    case 19: return port_mod_refs((u32)x[1], (u32)x[2], (int)x[3]);
    case 20: return port_move_member((u32)x[1], (u32)x[2]);
    case 21: return port_insert_right((u32)x[1], (u32)x[2], (u32)x[3]);
    case 22: return port_set_member((u32)x[1], (u32)x[2], 1);
    case 23: return port_set_member((u32)x[1], (u32)x[2], 0);
    case 24: { u32 nm; int kr = port_construct((u64 *)x[1], x[2], &nm); if (!kr) *(u32 *)x[3] = nm; return kr; }
    case 25: return port_destruct((u32)x[1], (int)x[2], x[3]);
    case 26: { u32 nm; port_allocate(1, &nm); dx_lock(&ipc); lookup(nm)->sorefs = 0; dx_unlock(&ipc); return nm; } /* mach_reply_port */
    case 27: { struct dx_thread *t = dx_self(); if (!t->port) t->port = dx_new_thread_port(); else { dx_lock(&ipc); struct dx_port *p = lookup(t->port); if (p) p->srefs++; dx_unlock(&ipc); } return t->port; }
    case 28: { dx_lock(&ipc); lookup(task_name)->srefs++; dx_unlock(&ipc); return task_name; }
    case 29: { dx_lock(&ipc); lookup(host_name)->srefs++; dx_unlock(&ipc); return host_name; }
    case 31: case 32: { /* mach_msg_trap(msg, option, send_size, rcv_size, rcv_name, timeout, notify) */
        u32 *msg = (u32 *)x[0]; u64 opt = (u32)x[1];
        int kr = KERN_SUCCESS;
        if (opt & 1) kr = msg_send(msg, (u8 *)msg, (u32)x[2], opt, (u32)x[5]);
        if (kr == KERN_SUCCESS && (opt & 2)) {
            u8 *rb = n == 32 && x[7] ? (u8 *)x[7] : (u8 *)msg;
            kr = msg_recv((u32)x[4], rb, (u32)x[3], opt, rpc_limit(opt, (u32)x[5]), NULL, 0);
        }
        return kr;
    }
    case 47: { /* mach_msg2_trap(data, options, bits|send_size, remote|local, voucher|id, desc_count|rcv_name, rcv_size|priority, timeout) */
        u64 opt = x[1];
        u32 hdr[6] = { (u32)x[2], 0, (u32)x[3], (u32)(x[3] >> 32), (u32)x[4], (u32)(x[4] >> 32) };
        u8 *sbuf = (u8 *)x[0], *rbuf = (u8 *)x[0], *aux = NULL;
        u32 ssize = (u32)(x[2] >> 32), rsize = (u32)x[6], auxcap = 0;
        if (opt & 0x100000000ul) { /* MACH64_MSG_VECTOR: {data, rcv_addr, send_size, rcv_size} x2 */
            u64 *v = (u64 *)x[0];
            u32 nvec = (u32)(x[2] >> 32) > (u32)x[6] ? (u32)(x[2] >> 32) : (u32)x[6];
            sbuf = (u8 *)v[0]; ssize = (u32)v[2]; rbuf = v[1] ? (u8 *)v[1] : (u8 *)v[0]; rsize = (u32)(v[2] >> 32);
            if (nvec > 1) { aux = v[4] ? (u8 *)v[4] : (u8 *)v[3]; auxcap = (u32)(v[5] >> 32); }
        }
        int kr = KERN_SUCCESS;
        if (opt & 1) kr = msg_send(hdr, sbuf, ssize, opt, (u32)x[7]);
        if (kr == KERN_SUCCESS && (opt & 2)) kr = msg_recv((u32)(x[5] >> 32), rbuf, rsize, opt, rpc_limit(opt, (u32)x[7]), aux, auxcap);
        return kr;
    }
    case 33: return sema_signal((u32)x[0], 0);
    case 34: return sema_signal((u32)x[0], 1);
    case 35: return sema_signal((u32)x[0], 0);
    case 36: return sema_wait((u32)x[0], 0, 0);
    case 37: sema_signal((u32)x[1], 0); return sema_wait((u32)x[0], 0, 0);
    case 38: case 39: { /* timedwait(sem, sec, nsec) / timedwait_signal(wait, signal, sec, nsec) */
        u32 w = (u32)x[0]; u64 sec = n == 38 ? (u32)x[1] : (u32)x[2], ns = n == 38 ? (u32)x[2] : (u32)x[3];
        if (n == 39) sema_signal((u32)x[1], 0);
        u64 dl = dx_mach_absolute_time() + sec * dx.cntfrq + ns * dx.cntfrq / 1000000000ul;
        return sema_wait(w, dl, 1);
    }
    case 40: { /* _kernelrpc_mach_port_get_attributes_trap(task, name, flavor, info, count*) */
        u32 *cnt = (u32 *)x[4]; u32 *info = (u32 *)x[3];
        dx_lock(&ipc); struct dx_port *p = lookup((u32)x[1]);
        if (!p) { dx_unlock(&ipc); return KERN_INVALID_NAME; }
        if (x[2] == 2 && *cnt >= 10) { memset(info, 0, 40); info[0] = p->npsets ? 1 : 0; info[1] = p->seqno; info[2] = p->mscount; info[3] = p->qlimit; info[4] = (u32)p->qlen; info[5] = p->sorefs; info[6] = p->srefs ? 1 : 0; *cnt = 10; }
        else if (x[2] == 1 && *cnt >= 1) { info[0] = p->qlimit; *cnt = 1; }
        else if (x[2] == 3 && *cnt >= 1) { info[0] = 0; *cnt = 1; }
        else if (*cnt) { memset(info, 0, *cnt * 4); }
        dx_unlock(&ipc);
        return KERN_SUCCESS;
    }
    /* mach_port_guard / mach_port_unguard: XNU keeps the guard in the port's context (libdispatch reads its async reply record back with
     * mach_port_get_context; libxpc crashed on the 0 it got before) */
    case 41: { dx_lock(&ipc); struct dx_port *p = lookup((u32)x[1]); if (p) p->guard = p->context = x[2]; dx_unlock(&ipc); return p ? KERN_SUCCESS : KERN_INVALID_NAME; }
    case 42: { dx_lock(&ipc); struct dx_port *p = lookup((u32)x[1]); if (p) p->guard = p->context = 0; dx_unlock(&ipc); return p ? KERN_SUCCESS : KERN_INVALID_NAME; }
    case 43: { /* mach_generate_activity_id(target, count, *id) */
        static u64 next = 1; if (x[2]) *(u64 *)x[2] = __atomic_fetch_add(&next, x[1] ? x[1] : 1, __ATOMIC_SEQ_CST); return KERN_SUCCESS;
    }
    case 44: case 45: { /* task_name_for_pid / task_for_pid(target, pid, *t) */
        if ((u32)x[1] == dx.host_pid) { *(u32 *)x[2] = task_name; return KERN_SUCCESS; }
        /* 10.INIX-705: DXRUN_TASKPORTS: the task port of a process started under the debug stub (dbg.c) */
        if (n == 45 && dx.taskports) { extern int dx_dbg_task_for_pid(int pid, u32 *name); u32 nm; if (!dx_dbg_task_for_pid((int)x[1], &nm)) { *(u32 *)x[2] = nm; return KERN_SUCCESS; } }
        /* 12.INIX-697: the name port of another live process. securityd's setupWithBootstrap asks for its client's (the audit token's
         * pid) and refused every client before (rcode, then SecAssessmentTicketRegister -1). One name per pid, as xnu gives one port
         * per task; it is an identity only: MIG on it fails, pid_for_task answers the pid. task_for_pid of another process still fails. */
        if (n == 44 && (int)x[1] > 0 && lsys2(L_kill, (int)x[1], 0) == 0) {
            dx_lock(&ipc);
            u32 nm = 0;
            for (int i = 1; i < nports; i++) if (ports[i].kind == P_TASK && ports[i].tpid == (u32)x[1]) { nm = mkname(i); ports[i].srefs++; break; }
            if (!nm) { nm = alloc_port(P_TASK); struct dx_port *tp = lookup(nm); tp->srefs = 1; tp->tpid = (u32)x[1]; }
            dx_unlock(&ipc);
            *(u32 *)x[2] = nm; return KERN_SUCCESS;
        }
        return KERN_FAILURE;
    }
    case 46: { /* pid_for_task */
        if (dx.tasktokens && xtask_remote((u32)x[0])) { /* 10.INIX-708: asked of the dxrun that owns that task */
            u32 o[2]; int kr = xtask_call((u32)x[0], DXK_PID, NULL, 0, o, 2);
            if (!kr && !o[0]) { if (x[1]) *(int *)x[1] = (int)o[1]; return KERN_SUCCESS; }
            return KERN_FAILURE;
        }
        if (dx.taskports) { extern int dx_dbg_pid(u32 task); int dp = dx_dbg_pid((u32)x[0]); if (dp) { if (x[1]) *(int *)x[1] = dp; return KERN_SUCCESS; } }
        dx_lock(&ipc); struct dx_port *tp = lookup((u32)x[0]); u32 tpid = tp && tp->kind == P_TASK ? tp->tpid : 0; dx_unlock(&ipc);
        if (x[1]) *(int *)x[1] = tpid ? (int)tpid : (int)dx.host_pid; return KERN_SUCCESS;
    }
    case 50: { /* thread_get_special_reply_port */
        struct dx_thread *t = dx_self();
        u32 nm; port_allocate(1, &nm);
        t->reply_port = nm;
        return nm;
    }
    case 59: case 60: lsys0(L_sched_yield); return 0;
    case 61: { /* thread_switch(thread, option, time ms) */
        if (x[1] == 2 || x[1] == 3 || x[1] == 4) { /* depress/wait: sleep the time */
            struct l_timespec ts = { (i64)(x[2] / 1000), (i64)(x[2] % 1000) * 1000000 };
            if (x[2]) lsys2(L_nanosleep, &ts, 0); else lsys0(L_sched_yield);
        } else lsys0(L_sched_yield);
        return KERN_SUCCESS;
    }
    case 62: return KERN_NOT_SUPPORTED;
    case 70: if (x[3]) *(u32 *)x[3] = 0; return KERN_SUCCESS; /* host_create_mach_voucher_trap(host, recipes, size, *voucher): no vouchers here, MACH_VOUCHER_NULL (libdispatch crashes on an error) */
    case 72: return KERN_NOT_SUPPORTED;   /* mach_voucher_extract_attr_recipe_trap */
    case 76: { if ((u32)x[1] == 0xffffffffu) { *(u32 *)x[2] = 0x100000; return KERN_SUCCESS; } /* 10.INIX-844: MACH_PORT_DEAD is a dead name */
        dx_lock(&ipc); struct dx_port *p = lookup((u32)x[1]); u32 t = p ? port_type(p) : 0; dx_unlock(&ipc); if (!p) return KERN_INVALID_NAME; *(u32 *)x[2] = t; return KERN_SUCCESS; }
    case 77: { /* _kernelrpc_mach_port_request_notification_trap(task, name, msgid, sync, notify, notifyPoly, *previous) */
        u32 prev = 0;
        int kr = req_notify((u32)x[1], (u32)x[2], (u32)x[3], (u32)x[4], (u32)x[5], &prev);
        if (!kr && x[6]) *(u32 *)x[6] = prev;
        return kr;
    }
    case 89: { u32 *tb = (u32 *)x[0]; tb[0] = dx.tb_numer; tb[1] = dx.tb_denom; return KERN_SUCCESS; }
    case 90: { /* mach_wait_until(deadline) */
        for (;;) {
            u64 now = dx_mach_absolute_time();
            if (now >= x[0]) return KERN_SUCCESS;
            u64 ns = (x[0] - now) * 1000000000ul / dx.cntfrq;
            struct l_timespec ts = { (i64)(ns / 1000000000ul), (i64)(ns % 1000000000ul) };
            lsys2(L_nanosleep, &ts, 0);
        }
    }
    case 91: case 92: case 93: case 94: case 95: return dx_mk_timer(n, x);
    case 100: return KERN_NOT_SUPPORTED;  /* iokit_user_client_trap */
    default:
        DX_TRACE(1, "dxrun: Mach trap -%d not implemented\n", n);
        if (dx.strict) dx_fatal("Mach trap -%d not implemented", n);
        return KERN_NOT_SUPPORTED;
    }
}

/* ---- mk_timer: a port that receives a message when the timer fires (10.INIX-949: single worker in mktimer.c) ---- */
extern long dx_clone(long flags, void *stack, void *ptid, void *tls, void *ctid, int (*fn)(void *), void *arg);
long dx_mk_timer(int nr, u64 *x)
{
    if (nr == 91) {
        u32 nm; port_allocate(1, &nm);
        dx_lock(&ipc); lookup(nm)->kind = P_NORMAL; lookup(nm)->flags = 1; dx_unlock(&ipc);
        return nm;
    }
    u32 name = (u32)x[0];
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    if (!p) { dx_unlock(&ipc); return KERN_INVALID_ARGUMENT; }
    if (nr == 92) {
        p->timer_armed = 0; p->timer_deadline = 0;
        dx_mktimer_cancel(name);
        dx_unlock(&ipc);
        return port_mod_refs(name, 1, -1);
    }
    if (nr == 94) { /* cancel(name, *result_time) */
        if (x[1]) *(u64 *)x[1] = p->timer_deadline;
        if (++p->timer_armed == 0) p->timer_armed = 1;
        p->timer_deadline = 0;
        dx_mktimer_cancel(name);
        dx_unlock(&ipc);
        return KERN_SUCCESS;
    }
    /* arm(name, expire) or arm_leeway(name, flags, expire, leeway) */
    u64 dl = nr == 93 ? x[1] : x[2];
    int gen = ++p->timer_armed;
    if (gen == 0) gen = ++p->timer_armed;
    p->timer_deadline = dl;
    int wake = dx_mktimer_arm_locked(name, dl, gen);
    dx_unlock(&ipc);
    dx_mktimer_kick(wake);
    return KERN_SUCCESS;
}

void dx_mktimer_fire(u32 port, u64 deadline, int gen)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(port);
    if (p && p->timer_armed == gen && p->recv) {
        u32 size = 24 + 24;
        struct qmsg *q = qalloc(size);
        u32 *m = (u32 *)q->data;
        q->next = NULL; q->size = size; memset(m, 0, size);
        m[0] = 0; m[1] = size; m[2] = 0; m[3] = port; m[5] = 0;
        *(u64 *)(m + 6) = deadline;
        p->timer_deadline = 0;
        enqueue(p, q);
    }
    dx_unlock(&ipc);
}

/* exported for kevent EVFILT_MACHPORT */
/* receive now, without waiting (an EVFILT_MACHPORT knote with MACH_RCV_MSG); *size is the message plus trailer, or the size needed */
int dx_port_recv_now(u32 name, u8 *buf, u32 cap, u64 opt, u32 *size)
{
    if (cap < 24) { *size = 0; return MACH_RCV_TOO_LARGE; }
    int kr = msg_recv(name, buf, cap, opt | 0x2 | 0x4 | 0x100, 0, NULL, 0);
    *size = ((u32 *)buf)[1] + (kr ? 0 : trailer_size(opt));
    return kr;
}
int dx_port_has_msg(u32 name, u32 *size)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    int r = 0;
    if (p && p->kind == P_SET) { for (int i = 0; i < p->nmembers; i++) { struct dx_port *m = lookup(p->members[i]); if (m && m->head) { r = 1; if (size) *size = m->head->size; break; } } }
    else if (p && p->head) { r = 1; if (size) *size = p->head->size; }
    dx_unlock(&ipc);
    return r;
}
int dx_port_set_hook(u32 name, void (*hook)(u32))
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    if (p) { p->kq_hook = hook; if (p->kind == P_SET) for (int i = 0; i < p->nmembers; i++) { struct dx_port *m = lookup(p->members[i]); if (m) m->kq_hook = hook; } }
    dx_unlock(&ipc);
    return p ? 0 : -1;
}
int dx_mach_msg_recv(u32 name, u8 *buf, u32 cap, u64 opt) { return msg_recv(name, buf, cap, opt | 0x100, 0, NULL, 0); }

/* ---- cross-process ports (10.INIX-622) ----
 * With DXRUN_BROKER set, every dxrun of one simulator connects to scripts/darwinuser/machbroker. A port stays local until one of its rights
 * leaves the process in a message; it then gets a broker id (gid). The process that holds the receive right keeps the message queue, so port
 * sets, kevent and timeouts work as before: a reader thread takes DELIVER frames from the broker and queues them. An entry with `remote` set
 * holds send or send-once rights to a port whose receive right is in another process; a message to it is encoded and sent to the broker.
 * Wire format of a message (the payload of SEND and DELIVER): u64 dest gid, u32 nports, u32 0, nports x {u64 gid, u32 disposition, u32 0},
 * u32 msg size, u32 ool size, the message, the out-of-line bytes. In the message, port names are indices into the port table plus 1, the
 * header is already in the receiver's form (h[2] the reply port, h[3] 0, dispositions as received), and an out-of-line address is an offset. */
#define BK_HELLO_FORWARDS 1 /* this task forwards (BK_FORWARD) what reaches it for a receive right it moved, and answers MOVED */
#define BK_PAD_RAW 0x100    /* BK_FORWARD of a DELIVER payload passed on unread */
static int bk_req = -1, bk_ev = -1;
static u32 ksrv_name; /* 10.INIX-708: the queue of the server thread for this task's travelled port and tokens (0: not started) */
DX_LOCK(bk_rpc);

static int bk_io(int fd, void *b, u64 n, int wr)
{
    u8 *p = b;
    while (n) {
        long r = wr ? lsys3(L_write, fd, p, n) : lsys3(L_read, fd, p, n);
        if (r == -4) continue;
        if (r <= 0) return -1;
        p += r; n -= (u64)r;
    }
    return 0;
}

static int bk_dial(const char *path)
{
    int fd = (int)lsys3(L_socket, 1 /* AF_UNIX */, 1 | 0x80000 /* SOCK_STREAM | SOCK_CLOEXEC */, 0);
    if (fd < 0) return -1;
    struct { u16 fam; char path[108]; } sa;
    memset(&sa, 0, sizeof sa); sa.fam = 1; dx_strlcpy(sa.path, path, sizeof sa.path);
    if (lsys3(L_connect, fd, &sa, sizeof sa) < 0) { lsys1(L_close, fd); return -1; }
    return fd;
}

/* one request and its answer; returns the answer's status word, or -1 when the broker is gone. Callers may hold `ipc`: the broker never waits
 * for this process to read events before it answers. */
static long bk_call(u32 op, const void *p1, u32 n1, const void *p2, u32 n2, void *resp, u32 rcap)
{
    if (bk_req < 0) return -1;
    dx_lock(&bk_rpc);
    u32 h[2] = { 4 + n1 + n2, op };
    long st = -1;
    int wr_ok;
    if ((u64)n1 + (u64)n2 <= 2048 - 8) {
        u8 wbuf[2048];
        memcpy(wbuf, h, 8);
        if (n1) memcpy(wbuf + 8, p1, n1);
        if (n2) memcpy(wbuf + 8 + n1, p2, n2);
        wr_ok = !bk_io(bk_req, wbuf, 8 + (u64)n1 + (u64)n2, 1);
    } else {
        struct { const void *base; size_t len; } iov[3];
        int niov = 0;
        iov[niov].base = h; iov[niov].len = 8; niov++;
        if (n1) { iov[niov].base = p1; iov[niov].len = n1; niov++; }
        if (n2) { iov[niov].base = p2; iov[niov].len = n2; niov++; }
        int idx = 0;
        wr_ok = 1;
        while (idx < niov) {
            long r = lsys3(L_writev, bk_req, &iov[idx], niov - idx);
            if (r == -4) continue;
            if (r <= 0) { wr_ok = 0; break; }
            size_t adv = (size_t)r;
            while (idx < niov && adv >= iov[idx].len) { adv -= iov[idx].len; idx++; }
            if (idx < niov && adv) { iov[idx].base = (const u8 *)iov[idx].base + adv; iov[idx].len -= adv; }
        }
    }
    if (wr_ok) {
        u8 rbuf[256] __attribute__((aligned(8)));
        size_t got = 0;
        while (got < 8) {
            long r = lsys3(L_read, bk_req, rbuf + got, sizeof rbuf - got);
            if (r == -4) continue;
            if (r <= 0) break;
            got += (size_t)r;
        }
        if (got >= 8) {
            memcpy(h, rbuf, 8);
            if (h[0] >= 4) {
                u32 n = h[0] - 4;
                size_t have = got - 8;
                if (have > n) have = n;
                if (n <= sizeof rbuf - 8) {
                    if (have == n || !bk_io(bk_req, rbuf + 8 + have, n - have, 0)) {
                        if (resp) memcpy(resp, rbuf + 8, n < rcap ? n : rcap);
                        st = n >= 4 ? (long)*(u32 *)(rbuf + 8) : -1;
                    }
                } else {
                    u8 *b = dx_alloc(n + 4);
                    if (have) memcpy(b, rbuf + 8, have);
                    if (have == n || !bk_io(bk_req, b + have, n - have, 0)) {
                        if (resp) memcpy(resp, b, n < rcap ? n : rcap);
                        st = n >= 4 ? (long)*(u32 *)b : -1;
                    }
                    dx_free(b);
                }
            }
        }
    }
    dx_unlock(&bk_rpc);
    if (st < 0) DX_TRACE(1, "dxrun: machbroker request %u failed\n", op);
    return st;
}

/* bk_call for an answer of any size: *out (dx_alloc'd, the caller frees it) gets what follows the status word and a u32 pad, as a u64
 * length and the bytes (BK_MEMGET) */
static long bk_fetch(u32 op, const void *p1, u32 n1, u8 **out, u64 *outn)
{
    *out = NULL; *outn = 0;
    if (bk_req < 0) return -1;
    dx_lock(&bk_rpc);
    u32 h[2] = { 4 + n1, op };
    long st = -1;
    if (!bk_io(bk_req, h, 8, 1) && (!n1 || !bk_io(bk_req, (void *)p1, n1, 1)) && !bk_io(bk_req, h, 8, 0) && h[0] >= 4) {
        u32 n = h[0] - 4;
        u8 *b = dx_alloc(n + 4);
        if (!bk_io(bk_req, b, n, 0) && n >= 4) {
            st = *(u32 *)b;
            if (st == 0 && n >= 16) {
                u64 len; memcpy(&len, b + 8, 8);
                if (len <= n - 16) { *out = dx_alloc(len ? len : 1); memcpy(*out, b + 16, len); *outn = len; }
                else st = -1;
            }
        }
        dx_free(b);
    }
    dx_unlock(&bk_rpc);
    if (st < 0) DX_TRACE(1, "dxrun: machbroker request %u failed\n", op);
    return st;
}

static int find_gid(u64 gid)
{
    if (!gid || !gid_cap) return 0;
    u32 mask = gid_cap - 1;
    u32 s = gid_hash(gid) & mask;
    for (u32 n = 0; n < gid_cap; n++) {
        u32 slot = (s + n) & mask;
        if (!gid_tab[slot].gid && gid_tab[slot].idx == 0) return 0;
        if (gid_tab[slot].gid == gid && gid_tab[slot].idx > 0) {
            int idx = gid_tab[slot].idx;
            if (idx < nports && ports[idx].kind != P_FREE && ports[idx].gid == gid) return idx;
            return 0;
        }
    }
    return 0;
}

/* ---- deferred broker work (10.INIX-659) ----
 * Releases, no-senders arming and send-once notifications found while a message is being built or a right is being dropped run after the
 * operation, in order: a send right that leaves in a message is counted in transit by the SEND before its RELEASE reaches the broker. */
enum { D_REL, D_NS, D_SO, D_PD };
struct dfr { int kind; u32 name; u64 gid; u32 a, b; };
static struct dfr *dq; static int ndq, capdq, flushing;
static int bk_register_pd(struct dx_port *p);
static void defer_push(int kind, u32 name, u64 gid, u32 a, u32 b)
{
    if (ndq == capdq) { capdq = capdq ? capdq * 2 : 16; dq = dx_realloc(dq, capdq * sizeof *dq); }
    dq[ndq++] = (struct dfr){ kind, name, gid, a, b };
}
static void defer_rel(struct dx_port *p, u32 ns, u32 nso) { if (p->gid && bk_req >= 0) defer_push(D_REL, 0, p->gid, ns, nso); }
static void defer_ns(u32 name, int firezero) { struct dx_port *p = lookup(name); defer_push(D_NS, name, p ? p->gid : 0, (u32)firezero, 0); }
static void defer_so(u32 name) { defer_push(D_SO, name, 0, 0, 0); }
static void defer_pd(u32 name) { struct dx_port *p = lookup(name); defer_push(D_PD, name, p ? p->gid : 0, 0, 0); }
static void bk_flush(void)
{
    if (flushing) return;
    flushing = 1;
    for (int i = 0; i < ndq; i++) {
        struct dfr d = dq[i];
        if (d.kind == D_REL) { u8 r[16]; memcpy(r, &d.gid, 8); memcpy(r + 8, &d.a, 4); memcpy(r + 12, &d.b, 4); bk_call(BK_RELEASE, r, 16, NULL, 0, NULL, 0); }
        else if (d.kind == D_SO) { struct dx_port *p = lookup(d.name); if (p) note_sendonce(d.name); }
        else if (d.kind == D_PD) { struct dx_port *p = lookup(d.name); if (p && p->recv && p->pdreq && !p->pd_bk && p->gid && p->gid == d.gid) bk_register_pd(p); }
        else {
            struct dx_port *p = lookup(d.name);
            if (p && (p->kind == P_MEMENTRY || p->kind == P_FILEPORT)) { /* 10.INIX-860: mementry_dropped, fileport_dropped */
                u32 r[2] = { 1, 1 };
                if (!p->srefs && p->gid && p->gid == d.gid && bk_call(BK_ARM, &d.gid, 8, NULL, 0, r, sizeof r) == 0 && !r[0] && !r[1]) mementry_gone(d.name);
                continue;
            }
            if (!p || !p->recv || !p->nsreq || p->srefs || p->exc_refs) continue;
            if (!p->gid || p->gid != d.gid || bk_req < 0) { if (d.a) ns_fire(d.name, p); continue; }
            u32 r[2] = { 0, 1 };
            /* ARM: the count of send rights outside this process; 0 fires now, otherwise the broker sends NOSENDERS when it reaches 0 */
            if (bk_call(BK_ARM, &d.gid, 8, NULL, 0, r, sizeof r) == 0 && r[1] == 0 && d.a) { p = lookup(d.name); if (p) ns_fire(d.name, p); }
        }
    }
    ndq = 0;
    flushing = 0;
}

/* a right named in an arriving message: the local name for it, adding the right (ipc held). A send right in a process that does not hold
 * the receive right is one the broker counts for this process (grants). */
static u32 bk_import(u64 gid, u32 disp, u32 fl)
{
    if (!gid) return 0;
    if (fl && disp == MT_MOVE_SEND) {
        /* 14.INIX-809 (R3 run 51): another task's name port (bk_export: fl is that task's pid). It arrives as this process's name port
         * for that pid, as on the Mac the receiver gets the task's one name port: pid_for_task, the audit token (task_info flavour 15)
         * and the rest of the name-port MIG are answered here (12.INIX-697, 10.INIX-730). One name per pid, as task_name_for_pid gives. */
        int i = find_gid(gid);
        if (!i) for (int j = 1; j < nports; j++) if (ports[j].kind == P_TASK && ports[j].tpid == fl) { i = j; break; }
        u32 n;
        struct dx_port *p;
        if (i) { p = &ports[i]; n = mkname(i); }
        else { n = alloc_port(P_TASK); p = lookup(n); p->tpid = fl; }
        if (!p->gid) port_set_gid(p, gid);
        p->srefs++;
        DX_TRACE(1, "dxrun: the name port of pid %u arrived as 0x%x (gid %lu)\n", fl, n, gid);
        return n;
    }
    int i = find_gid(gid);
    struct dx_port *p;
    u32 n;
    if (i) { p = &ports[i]; n = mkname(i); }
    else { n = alloc_port(P_NORMAL); p = lookup(n); port_set_gid(p, gid); p->remote = 1; }
    if (disp == MT_MOVE_RECEIVE) {
        /* the broker stops counting this process's send rights once it holds the receive right; a moved receive right starts with a
         * make-send count of 0 (ipc_right_copyin MOVE_RECEIVE: ip_mscount = 0) */
        p->recv = 1; p->remote = 0; p->grants = 0; p->mscount = 0;
        DX_TRACE(1, "dxrun: receive right arrived: 0x%x (gid %lu)\n", n, gid);
        if (p->kind == P_DEAD) p->kind = P_NORMAL;
    } else if (disp == MT_MOVE_SEND_ONCE) p->sorefs++;
    else { p->srefs++; if (!p->recv) p->grants++; }
    return n;
}

/* a right leaving in a message: its gid (exported now if it has none), with the disposition's effect on this name space (ipc held).
 * flags, for MOVE_RECEIVE: bit 0, this process keeps a send right; bits 1..: the send-once rights it keeps. */
/* 10.INIX-753: the darwin-run session (scripts/darwinuser/session.sh). lshost sets its own bootstrap port for the programs it starts; with
 * DXRUN_BOOTSTRAP_PUBLISH=FILE that port also gets a broker gid, written to FILE (decimal, then a newline, by a rename so a reader never sees
 * half of it). A dxrun started later, not by lshost, adopts it with DXRUN_BROKER and DXRUN_BOOTSTRAP=gid (bk ADOPT needs no gift), so every
 * program of a CI job shares one bootstrap and the daemons lshost serves, as the processes of a Mac login session share launchd's. */
static void publish_bootstrap(u32 name)
{
    u64 g = 0; u32 fl = 0;
    dx_lock(&ipc);
    int kr = bk_export(name, MT_COPY_SEND, &g, &fl);
    dx_unlock(&ipc);
    if (kr || !g) { DX_TRACE(1, "dxrun: bootstrap 0x%x not published: %d\n", name, kr); return; }
    char tmp[4096], line[32];
    int n = dx_snprintf(tmp, sizeof tmp, "%s.tmp", dx.boot_publish), l = dx_snprintf(line, sizeof line, "%lu\n", g);
    if (n <= 0 || n >= (int)sizeof tmp) return;
    long fd = lsys4(L_openat, L_AT_FDCWD, tmp, L_O_WRONLY | L_O_CREAT | L_O_TRUNC | L_O_CLOEXEC, 0644);
    if (fd < 0) { DX_TRACE(1, "dxrun: bootstrap publish %s: %ld\n", tmp, fd); return; }
    lsys3(L_write, fd, line, l); lsys1(L_close, fd);
    lsys4(L_renameat, L_AT_FDCWD, tmp, L_AT_FDCWD, dx.boot_publish);
    DX_TRACE(1, "dxrun: bootstrap 0x%x published as gid %lu in %s\n", name, g, dx.boot_publish);
}

struct bkbuf { u8 *p; u32 n, cap; };
static void bk_put(struct bkbuf *b, const void *d, u32 n)
{
    if (b->n + n > b->cap) { b->cap = (b->n + n) * 2 + 256; b->p = dx_realloc(b->p, b->cap); }
    if (d) memcpy(b->p + b->n, d, n); else memset(b->p + b->n, 0, n);
    b->n += n;
}
#define BK_MAXN 64
enum { BK_U_SREF = 1, BK_U_SOREF = 2, BK_U_MSCOUNT = 3, BK_U_DEAD = 4, BK_U_MEM = 5 };
struct bk_undo { u32 name; u32 kind; };
struct bk_dealloc { u64 addr; u64 len; };
struct bkctx { struct bkbuf t, undo, deallocs; int err; u32 names[BK_MAXN]; int nn; u32 moved[BK_MAXN], moved_flags[BK_MAXN]; int nmoved; };

static void bk_record_undo(struct bkctx *c, u32 name, u32 kind)
{
    struct bk_undo u = { name, kind };
    bk_put(&c->undo, &u, sizeof u);
}

static void bk_record_dealloc(struct bkctx *c, u64 addr, u64 len)
{
    struct bk_dealloc d = { addr, len };
    bk_put(&c->deallocs, &d, sizeof d);
}

static int bk_ensure_gid(u32 name, u64 *gid)
{
    struct dx_port *p = lookup(name);
    if (!p || p->kind != P_NORMAL) return MACH_SEND_INVALID_RIGHT;
    if (!p->gid) {
        if (!p->recv) return MACH_SEND_INVALID_RIGHT;
        u8 r[16];
        if (bk_call(BK_EXPORT, NULL, 0, NULL, 0, r, sizeof r) != 0) return MACH_SEND_INVALID_DEST;
        p = lookup(name);
        if (!p) return MACH_SEND_INVALID_RIGHT;
        port_set_gid(p, *(u64 *)(r + 8));
    }
    *gid = p->gid;
    return KERN_SUCCESS;
}

static void bk_clear_pd(struct dx_port *p)
{
    if (!p || !p->pd_bk || !p->gid || bk_req < 0) return;
    u64 req[2] = { p->gid, 0 };
    bk_call(BK_PORT_DESTROYED, req, 16, NULL, 0, NULL, 0);
    p->pd_bk = 0;
}

static int bk_register_pd(struct dx_port *p)
{
    if (!p || !p->gid || !p->pdreq || p->pd_bk || bk_req < 0) return 0;
    u64 ng = 0;
    if (bk_ensure_gid(p->pdreq, &ng) != 0 || !ng) return -1;
    u64 req[2] = { p->gid, ng };
    long st = bk_call(BK_PORT_DESTROYED, req, 16, NULL, 0, NULL, 0);
    if (st == 0) { p->pd_bk = 1; return 0; }
    DX_TRACE(1, "dxrun: BK_PORT_DESTROYED gid %lu -> %lu failed: %ld\n", p->gid, ng, st);
    return -1;
}

static void bk_detach_recv(u32 name, struct dx_port *p, u32 flags)
{
    p->recv = 0; p->remote = 1; p->grants = flags & 1;
    /* the no-senders request does not travel with it here: it is destroyed, its send-once right notified.
     * mo-76p7c2: a port-destroyed request is registered with machbroker (BK_PORT_DESTROYED) before the receive right leaves,
     * so the receive right returns to the backup port when the new owner destroys it or exits. */
    if (p->nsreq) { defer_so(p->nsreq); p->nsreq = 0; }
    if (p->pdreq && !p->pd_bk) defer_so(p->pdreq);
    p->pdreq = 0; p->pd_bk = 0;
    while (p->npsets) leave_set(p, name, p->psets[0]);
}

static int bk_export_ctx(u32 name, u32 disp, u64 *gid, u32 *flags, struct bkctx *c)
{
    *gid = 0; *flags = 0;
    struct dx_port *p = lookup(name);
    if (!name || !p) return KERN_SUCCESS;
    if (p->kind == P_MEMENTRY) { /* 10.INIX-670: the entry's gid names it, and its bytes go to the broker once */
        if (!p->gid) {
            u8 r[16];
            if (bk_call(BK_EXPORT, NULL, 0, NULL, 0, r, sizeof r) != 0) return MACH_SEND_INVALID_DEST;
            u64 g = *(u64 *)(r + 8);
            if (bk_call(BK_MEMPUT, &g, 8, p->mem, (u32)p->memsize, NULL, 0) != 0) DX_TRACE(1, "dxrun: machbroker refused the bytes of entry 0x%x\n", name);
            p = lookup(name); port_set_gid(p, g);
            DX_TRACE(1, "dxrun: memory entry 0x%x leaves as gid %lu with 0x%lx bytes\n", name, g, p->memsize);
            if (dx.tasktokens) { ksrv_start(); p = lookup(name); } /* 10.INIX-708: DXK_ENTRY requests on it */
        }
        *gid = p->gid;
        if (disp == MT_MOVE_SEND && p->srefs) {
            p->srefs--;
            if (c) bk_record_undo(c, name, BK_U_MEM);
            else if (!p->srefs) mementry_dropped(name, p);
        }
        return KERN_SUCCESS;
    }
    if (dx.tasktokens && ((p->kind == P_TASK && !p->tpid) || p->kind == P_IDTOKEN || p->kind == P_FILEPORT || p->kind == P_SEMA || p->kind == P_EVENTLINK)) {
        /* 10.INIX-708, 10.INIX-951: this task's port, identity token, fileport, semaphore or eventlink leaves: the broker routes requests on it back here,
         * where the server thread answers them (ksrv). The entry stays (a kernel object is not freed with its last right) */
        if (p->kind == P_SEMA && sema_make_shared(p) != 0) return KERN_RESOURCE_SHORTAGE;
        if (!p->gid) {
            u8 r[16];
            if (bk_call(BK_EXPORT, NULL, 0, NULL, 0, r, sizeof r) != 0) return MACH_SEND_INVALID_DEST;
            p = lookup(name); port_set_gid(p, *(u64 *)(r + 8));
            DX_TRACE(1, "dxrun: %s 0x%x leaves as gid %lu\n", p->kind == P_TASK ? "task port" : p->kind == P_FILEPORT ? "fileport" : p->kind == P_SEMA ? "semaphore" : p->kind == P_EVENTLINK ? "eventlink" : "identity token", name, p->gid);
            ksrv_start();
            p = lookup(name);
        }
        *gid = p->gid;
        if (disp == MT_MOVE_SEND && p->srefs > (p->kind != P_FILEPORT)) { /* the last right of a fileport goes too */
            p->srefs--;
            if (c) bk_record_undo(c, name, BK_U_SREF);
            else if (!p->srefs) fileport_dropped(name, p);
        }
        return KERN_SUCCESS;
    }
    if (p->kind == P_TASK && p->tpid && (disp == MT_MOVE_SEND || disp == MT_COPY_SEND || disp == MT_MAKE_SEND)) {
        /* 14.INIX-809 (R3 run 51): another task's name port (task_name_for_pid, also the ones runningboardd hands out) leaves as a broker
         * gid with that task's pid in the flags word, which the broker passes on unread for a send right; the receiver rebuilds a name
         * port for the pid (bk_import). On the Mac a client gets a working name port in a BSProcessHandle (SpringBoard's open reply to the
         * bridge); with MACH_PORT_NULL there the bridge reported Code=3 "The process did launch, but has since exited or crashed.".
         * Task control and inspect ports still do not leave (below). */
        if (!p->gid) {
            u8 r[16];
            if (bk_call(BK_EXPORT, NULL, 0, NULL, 0, r, sizeof r) != 0) return MACH_SEND_INVALID_DEST;
            p = lookup(name); port_set_gid(p, *(u64 *)(r + 8));
        }
        *gid = p->gid; *flags = p->tpid;
        DX_TRACE(1, "dxrun: the name port 0x%x of pid %u leaves as gid %lu\n", name, p->tpid, p->gid);
        if (disp == MT_MOVE_SEND && p->srefs > 1) { p->srefs--; if (c) bk_record_undo(c, name, BK_U_SREF); }
        return KERN_SUCCESS;
    }
    if (p->kind != P_NORMAL) { DX_TRACE(1, "dxrun: right 0x%x (kind %d) cannot leave the process; sent as MACH_PORT_NULL\n", name, p->kind); return KERN_SUCCESS; }
    if (!p->gid) {
        if (!p->recv) return MACH_SEND_INVALID_RIGHT;
        u8 r[16];
        if (bk_call(BK_EXPORT, NULL, 0, NULL, 0, r, sizeof r) != 0) return MACH_SEND_INVALID_DEST;
        port_set_gid(p, *(u64 *)(r + 8));
    }
    *gid = p->gid;
    switch (disp) {
    case MT_MOVE_SEND:
        if (p->srefs) {
            p->srefs--;
            if (c) bk_record_undo(c, name, BK_U_SREF);
            else send_dropped(name, p);
        }
        break;
    case MT_MOVE_SEND_ONCE:
        if (own_so(p)) { p->sorefs--; if (c) bk_record_undo(c, name, BK_U_SOREF); }
        break;
    case MT_MAKE_SEND:
        p->mscount++;
        if (c) bk_record_undo(c, name, BK_U_MSCOUNT);
        break;
    case MT_MOVE_RECEIVE:
        if (!p->recv) return MACH_SEND_INVALID_RIGHT;
        if (p->pdreq && !p->pd_bk && bk_req >= 0) bk_register_pd(p);
        *flags = ((p->srefs || p->exc_refs) ? 1 : 0) | p->sorefs << 1;
        if (!c) bk_detach_recv(name, p, *flags);
        break;
    default: break;
    }
    return KERN_SUCCESS;
}

static int bk_export(u32 name, u32 disp, u64 *gid, u32 *flags)
{
    return bk_export_ctx(name, disp, gid, flags, NULL);
}

static u32 bk_port(struct bkctx *c, u32 name, u32 disp)
{
    /* 10.INIX-917, 10.INIX-955: a dead name (or MACH_PORT_DEAD) leaves as MACH_PORT_DEAD for COPY_SEND, MOVE_SEND and MOVE_SEND_ONCE,
     * and fails with MACH_SEND_INVALID_RIGHT for other dispositions. uref consumption is staged in c->undo so a failed bk_send restores it. */
    if (name == ~0u) return ~0u;
    struct dx_port *p = lookup(name);
    if (p && p->kind == P_DEAD) {
        if (disp != MT_COPY_SEND && disp != MT_MOVE_SEND && disp != MT_MOVE_SEND_ONCE) { c->err = MACH_SEND_INVALID_RIGHT; return 0; }
        if (disp != MT_COPY_SEND) {
            if (!p->srefs) { c->err = MACH_SEND_INVALID_RIGHT; return 0; }
            p->srefs--;
            bk_record_undo(c, name, BK_U_DEAD);
        }
        return ~0u;
    }
    u64 g; u32 fl; int kr = bk_export_ctx(name, disp, &g, &fl, c);
    if (kr) { c->err = kr; return 0; }
    if (!g) return 0;
    if (c->nn < BK_MAXN) c->names[c->nn++] = name;
    if (disp == MT_MOVE_RECEIVE && c->nmoved < BK_MAXN) { c->moved[c->nmoved] = name; c->moved_flags[c->nmoved] = fl; c->nmoved++; }
    u32 e[4] = { (u32)g, (u32)(g >> 32), recv_disp(disp), fl };
    bk_put(&c->t, e, 16);
    return c->t.n / 16;
}

static void bk_check_free(u32 name)
{
    struct dx_port *p = lookup(name);
    if (p && p->kind == P_NORMAL && !p->recv && !p->srefs && !p->sorefs && !p->head) entry_free(name, p);
}

static int bk_send(u32 op, u32 *hdr, u8 *buf, u32 size, u32 dd, u32 rd);
static u32 bk_fwd_from[2]; /* ipc held: the original sender (pid, pidversion) of the BK_FORWARD bk_send is making; 0: this task */

/* a receive right left: what is queued on it goes, in order, to where the right went (BK_FORWARD, ahead of anything sent later) */
static void bk_forward_queue(u32 name)
{
    struct dx_port *p = lookup(name);
    while (p && p->remote && p->head) {
        struct qmsg *q = p->head; p->head = q->next; if (!p->head) p->tail = NULL; p->qlen--;
        u32 *qh = (u32 *)q->data, h2[6] = { qh[0] & MSGH_COMPLEX, q->size, name, qh[2], 0, qh[5] };
        if (qh[0] & MSGH_COMPLEX) { /* out-of-line memory of a queued message is this process's: it goes with the message */
            u32 cnt = *(u32 *)(q->data + 24); u8 *d = q->data + 28, *end = q->data + q->size;
            for (u32 i = 0; i < cnt && d + 12 <= end; i++) { u8 ty = d[11]; if (ty == 1 || ty == 2 || ty == 3) { d[8] = 1; d += 16; } else d += ty == 0 ? 12 : 16; }
        }
        /* 12.INIX-697: a message another process sent keeps its sender's identity (BK_FORWARD_FROM). Before, a request queued at
         * lshost before a service checked in reached the service as launchd's (audit pid 1): trustdFileHelper's listener read the
         * code signature of pid 1, rejected trustd's connection, and trustd later crashed in libxpc. */
        if (q->spid != dx.host_pid) { bk_fwd_from[0] = q->spid; bk_fwd_from[1] = q->sver; }
        bk_send(BK_FORWARD, h2, q->data, q->size, MT_MOVE_SEND, qh[0] & 0x1f);
        bk_fwd_from[0] = bk_fwd_from[1] = 0;
        dx_free(q);
        p = lookup(name);
    }
}

/* send to a remote port (ipc held). op: BK_SEND, or BK_FORWARD for a queued message of a receive right that left. hdr: bits, size, dest,
 * reply, voucher, id; buf: the whole message as the sender wrote it. */
static int bk_send(u32 op, u32 *hdr, u8 *buf, u32 size, u32 dd, u32 rd)
{
    struct dx_port *dp = lookup(hdr[2]);
    u64 dest = dp->gid;
    if (bk_req < 0 || size < 24) return MACH_SEND_INVALID_DEST;
    struct bkctx c; memset(&c, 0, sizeof c);
    struct bkbuf o = { 0 };
    u8 sm[1024] __attribute__((aligned(8)));
    u8 *m = size <= sizeof sm ? sm : dx_alloc(size);
    memcpy(m, hdr, 24); memcpy(m + 24, buf + 24, size - 24);
    u32 *h = (u32 *)m, bits = hdr[0];
    u32 ri = hdr[3] ? bk_port(&c, hdr[3], rd) : 0;
    h[0] = (bits & MSGH_COMPLEX) | (recv_disp(dd) << 8) | (ri ? recv_disp(rd) : 0);
    h[1] = size; h[2] = ri; h[3] = 0; h[4] = 0;
    if (bits & MSGH_COMPLEX) {
        u32 n = *(u32 *)(m + 24);
        u8 *d = m + 28;
        for (u32 i = 0; i < n && d < m + size && !c.err; i++) {
            u8 type = d[11];
            if (type == 0 || type == 4) { /* port, guarded port */
                u32 *np = type == 0 ? (u32 *)d : (u32 *)(d + 12); u8 disp = d[10];
                *np = bk_port(&c, *np, disp); d[10] = (u8)recv_disp(disp);
                d += type == 0 ? 12 : 16;
            } else if (type == 1 || type == 3) { /* OOL memory: copied into the frame (what the receiver gets is a copy either way) */
                u64 addr = *(u64 *)d; u32 sz = *(u32 *)(d + 12);
                *(u64 *)d = o.n; bk_put(&o, (void *)addr, sz); while (o.n & 7) bk_put(&o, NULL, 1);
                if (d[8] && sz) bk_record_dealloc(&c, addr & ~0xffful, ((addr & 0xfff) + sz + 0xfff) & ~0xffful);
                d[8] = 0; d[9] = 1;
                d += 16;
            } else if (type == 2) { /* OOL ports */
                u64 addr = *(u64 *)d; u32 cnt = *(u32 *)(d + 12); u8 disp = d[10];
                *(u64 *)d = o.n;
                for (u32 k = 0; k < cnt && !c.err; k++) { u32 x = bk_port(&c, ((u32 *)addr)[k], disp); bk_put(&o, &x, 4); }
                while (o.n & 7) bk_put(&o, NULL, 1);
                if (d[8] && cnt) bk_record_dealloc(&c, addr & ~0xffful, ((addr & 0xfff) + cnt * 4 + 0xfff) & ~0xffful);
                d[8] = 0; d[10] = (u8)recv_disp(disp);
                d += 16;
            } else break;
        }
    }
    int kr = c.err;
    if (!kr) {
        u32 hd[4] = { (u32)dest, (u32)(dest >> 32), c.t.n / 16, recv_disp(dd) & 0xff };
        u32 sz2[2] = { size, o.n };
        u64 wlen = (u64)16 + c.t.n + 8 + size + o.n;
        u8 sw[2048] __attribute__((aligned(8)));
        long st;
        if (!(op == BK_FORWARD && bk_fwd_from[0]) && wlen <= sizeof sw) {
            u8 *p = sw;
            memcpy(p, hd, 16); p += 16;
            if (c.t.n) { memcpy(p, c.t.p, c.t.n); p += c.t.n; }
            memcpy(p, sz2, 8); p += 8;
            memcpy(p, m, size); p += size;
            if (o.n) memcpy(p, o.p, o.n);
            st = bk_call(op, sw, (u32)wlen, NULL, 0, NULL, 0);
        } else {
            struct bkbuf w = { 0 };
            bk_put(&w, hd, 16); bk_put(&w, c.t.p, c.t.n);
            bk_put(&w, sz2, 8); bk_put(&w, m, size); bk_put(&w, o.p, o.n);
            if (op == BK_FORWARD && bk_fwd_from[0]) { /* the same FORWARD payload behind the original sender's pid and pidversion */
                u8 *f = dx_alloc(w.n + 8); ((u32 *)f)[0] = bk_fwd_from[0]; ((u32 *)f)[1] = bk_fwd_from[1]; memcpy(f + 8, w.p, w.n);
                st = bk_call(BK_FORWARD_FROM, f, w.n + 8, NULL, 0, NULL, 0);
                dx_free(f);
            } else st = bk_call(op, w.p, w.n, NULL, 0, NULL, 0);
            dx_free(w.p);
        }
        kr = st < 0 ? MACH_SEND_INVALID_DEST : (int)st;
    }
    u32 nundo = c.undo.n / (u32)sizeof(struct bk_undo);
    struct bk_undo *ul = (struct bk_undo *)c.undo.p;
    if (kr) { /* 10.INIX-955: restore staged urefs when copyin or broker send fails */
        for (u32 i = 0; i < nundo; i++) {
            struct dx_port *up = lookup_entry(ul[i].name);
            if (!up) continue;
            if (ul[i].kind == BK_U_SREF || ul[i].kind == BK_U_MEM || ul[i].kind == BK_U_DEAD) up->srefs++;
            else if (ul[i].kind == BK_U_SOREF) up->sorefs++;
            else if (ul[i].kind == BK_U_MSCOUNT) up->mscount--;
        }
    } else {
        u32 ndeal = c.deallocs.n / (u32)sizeof(struct bk_dealloc);
        struct bk_dealloc *dl = (struct bk_dealloc *)c.deallocs.p;
        for (u32 i = 0; i < ndeal; i++) lsys2(L_munmap, dl[i].addr, dl[i].len);
        if (op == BK_SEND) { /* the send used up the destination right */
            dp = lookup(hdr[2]);
            if (dp && dd == MT_MOVE_SEND_ONCE && own_so(dp)) dp->sorefs--;
            else if (dp && dd == MT_MOVE_SEND && dp->srefs) { dp->srefs--; send_dropped(hdr[2], dp); }
            bk_check_free(hdr[2]);
        }
        for (int i = 0; i < c.nmoved; i++) {
            struct dx_port *mp = lookup(c.moved[i]);
            if (mp && mp->recv) { bk_detach_recv(c.moved[i], mp, c.moved_flags[i]); bk_forward_queue(c.moved[i]); }
        }
        for (u32 i = 0; i < nundo; i++) {
            struct dx_port *up = lookup_entry(ul[i].name);
            if (!up) continue;
            if (ul[i].kind == BK_U_DEAD && up->kind == P_DEAD && !up->srefs) dead_free(up);
            else if (ul[i].kind == BK_U_MEM && up->kind == P_MEMENTRY && !up->srefs) mementry_dropped(ul[i].name, up);
            else if (ul[i].kind == BK_U_SREF && up->kind == P_NORMAL) send_dropped(ul[i].name, up);
            else if (ul[i].kind == BK_U_SREF && up->kind == P_FILEPORT && !up->srefs) fileport_dropped(ul[i].name, up);
        }
        for (int i = 0; i < c.nn; i++) bk_check_free(c.names[i]);
    }
    DX_TRACE(2, "dxrun: mach_msg %s id %d size %u to gid %lu: 0x%x\n", op == BK_FORWARD ? "forward" : "send", hdr[5], size, dest, kr);
    if (m != sm) dx_free(m); dx_free(c.t.p); dx_free(c.undo.p); dx_free(c.deallocs.p); dx_free(o.p);
    return kr;
}

/* the receive right of an exported port is gone (ipc held).
 * Returns 1 if the broker kept the port alive via a registered MACH_NOTIFY_PORT_DESTROYED backup port (mo-76p7c2). */
static int bk_destroy(struct dx_port *p)
{
    if (!p->gid || p->remote || !p->recv) return 0;
    u64 g = p->gid;
    DX_TRACE(1, "dxrun: receive right 0x%x (gid %lu) destroyed: %s\n", mkname((int)(p - ports)), g, bk_why ? bk_why : "other");
    u32 reply[2] = { 0, 0 };
    if (bk_call(BK_DESTROY, &g, 8, NULL, 0, reply, sizeof reply) == 0 && (reply[1] & 1)) {
        return 1;
    }
    return 0;
}

static void bk_deliver(u8 *pl, u32 n, u32 spid, u32 sver)
{
    if (n < 16) return;
    u64 dest = *(u64 *)pl; u32 np = *(u32 *)(pl + 8);
    if (np > 4096 || n < 16 + np * 16 + 8) return;
    u8 *tab = pl + 16, *rest = tab + np * 16;
    u32 size = *(u32 *)rest, osz = *(u32 *)(rest + 4);
    u8 *msg = rest + 8, *ool = msg + size;
    if (size < 24 || (u64)(ool + osz - pl) > n) return;
    dx_lock(&ipc);
    int di = find_gid(dest);
    struct dx_port *p = di ? &ports[di] : NULL;
    int kobj = p && (p->kind == P_TASK || p->kind == P_IDTOKEN || (dx.tasktokens && (p->kind == P_MEMENTRY || p->kind == P_FILEPORT || p->kind == P_SEMA || p->kind == P_EVENTLINK))); /* 10.INIX-708: a request on this task's port or token, from elsewhere */
    if (!kobj && (!p || !p->recv || p->remote)) {
        /* 10.INIX-659: the receive right left this process after the broker routed this here: pass it on unread, ahead of newer messages */
        u8 *c = dx_alloc(n + 8); ((u32 *)c)[0] = spid; ((u32 *)c)[1] = sver; memcpy(c + 8, pl, n); *(u32 *)(c + 8 + 12) |= BK_PAD_RAW;
        long st = bk_call(BK_FORWARD_FROM, c, n + 8, NULL, 0, NULL, 0); /* the original sender's identity goes with it */
        dx_free(c);
        if (st == 0) { dx_unlock(&ipc); DX_TRACE(2, "dxrun: forwarded a message for gid %lu\n", dest); return; }
    }
    u32 names[np + 1];
    names[0] = 0;
    for (u32 i = 0; i < np; i++) names[i + 1] = bk_import(*(u64 *)(tab + 16 * i), *(u32 *)(tab + 16 * i + 8), *(u32 *)(tab + 16 * i + 12));
#define BKN(x) ((x) == ~0u ? ~0u : (x) <= np ? names[x] : 0) /* 10.INIX-917: MACH_PORT_DEAD is no table index */
    di = find_gid(dest);
    p = di ? &ports[di] : NULL;
    struct qmsg *q = qalloc(size);
    q->spid = spid; q->sver = sver;
    memcpy(q->data, msg, size);
    u32 *h = (u32 *)q->data;
    h[2] = BKN(h[2]); h[3] = di ? mkname(di) : 0;
    if (h[0] & MSGH_COMPLEX) {
        u32 cnt = *(u32 *)(q->data + 24);
        u8 *d = q->data + 28, *end = q->data + size;
        for (u32 i = 0; i < cnt && d < end; i++) {
            u8 type = d[11];
            if (type == 0) { *(u32 *)d = BKN(*(u32 *)d); d += 12; }
            else if (type == 4) { *(u32 *)(d + 12) = BKN(*(u32 *)(d + 12)); d += 16; }
            else if (type == 1 || type == 3 || type == 2) {
                u64 off = *(u64 *)d; u32 c = *(u32 *)(d + 12), bytes = type == 2 ? c * 4 : c;
                u64 na = 0;
                if (bytes && off + bytes <= osz) {
                    na = (u64)lsys6(L_mmap, 0, (bytes + 0x3fff) & ~0x3ffful, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
                    memcpy((void *)na, ool + off, bytes);
                    if (type == 2) for (u32 k = 0; k < c; k++) ((u32 *)na)[k] = BKN(((u32 *)na)[k]);
                }
                *(u64 *)d = na;
                d += 16;
            } else break;
        }
    }
#undef BKN
    if (kobj && ksrv_name && lookup(ksrv_name)) enqueue(lookup(ksrv_name), q); /* for the server thread: h[3] names the object */
    else if (p && p->recv && !p->remote) {
        /* mo-76p7c2: a kernel-generated MACH_NOTIFY_PORT_DESTROYED consumes the kso send-once right held for it */
        if (h[5] == N_PORT_DESTROYED && spid == 0 && sver == 0 &&
            (h[0] & MSGH_COMPLEX) && ((h[0] >> 8) & 0x1f) == MT_MOVE_SEND_ONCE && p->kso > 0) {
            p->kso--;
            if (p->sorefs) p->sorefs--;
        }
        enqueue(p, q);
    }
    else { /* no receive right here and none to forward to: destroyed with its rights (ipc_kmsg_destroy) */
        DX_TRACE(1, "dxrun: message for gid %lu, which has no receive right here; destroyed\n", dest);
        qmsg_release(q); dx_free(q);
    }
    bk_flush();
    dx_unlock(&ipc);
}

static void bk_dead(u64 gid)
{
    dx_lock(&ipc);
    int i = find_gid(gid);
    if (i && ports[i].remote && ports[i].kind == P_NORMAL) {
        struct dx_port *p = &ports[i];
        u32 n = mkname(i);
        if (p->shsema) {
            shsema_kill(p->shsema);
            shsema_put(p->shsema); p->shsema = NULL;
        }
        if (p->evlink) {
            evlink_kill(p->evlink);
            evlink_put(p->evlink); p->evlink = NULL;
        }
        p->kind = P_DEAD; p->srefs += p->sorefs; p->sorefs = p->kso = 0; p->grants = 0;
        if (!p->srefs && !p->exc_refs) p->srefs = 1;
        dead_fire(n, p);
        bk_flush();
    }
    dx_unlock(&ipc);
    DX_TRACE(2, "dxrun: gid %lu is a dead name\n", gid);
}

static void bk_event(u32 op, u8 *b, u32 n)
{
    if (op == BK_DELIVER) { bk_deliver(b, n, 0, 0); return; }
    if (op == BK_DELIVER_FROM) { if (n >= 8) bk_deliver(b + 8, n - 8, ((u32 *)b)[0], ((u32 *)b)[1]); return; }
    if (n < 8) return;
    u64 gid = *(u64 *)b;
    if (op == BK_DEAD) bk_dead(gid);
    else if (op == BK_MOVED) {
        /* everything this process had for the moved receive right is forwarded (queued messages went with the move, later DELIVERs
         * were forwarded as they came, and this event comes after them) */
        dx_lock(&ipc); bk_call(BK_FLUSHED, &gid, 8, NULL, 0, NULL, 0); dx_unlock(&ipc);
        DX_TRACE(2, "dxrun: gid %lu flushed\n", gid);
    } else if (op == BK_NOSENDERS) {
        dx_lock(&ipc);
        int i = find_gid(gid);
        if (i) { struct dx_port *p = &ports[i]; if (p->recv && !p->remote && p->nsreq && !p->srefs) ns_fire(mkname(i), p); else if ((p->kind == P_MEMENTRY || p->kind == P_FILEPORT) && !p->srefs) mementry_gone(mkname(i)); }
        bk_flush();
        dx_unlock(&ipc);
    }
}

static u8 evbuf[8192] __attribute__((aligned(8)));
static size_t evpos, evlen;

static int ev_fill(size_t need)
{
    while (evlen - evpos < need) {
        if (evpos) {
            size_t rem = evlen - evpos;
            if (rem) memmove(evbuf, evbuf + evpos, rem);
            evlen = rem;
            evpos = 0;
        }
        long r = lsys3(L_read, bk_ev, evbuf + evlen, sizeof evbuf - evlen);
        if (r == -4) continue;
        if (r <= 0) return -1;
        evlen += (size_t)r;
    }
    return 0;
}

static int bk_reader(void *arg)
{
    (void)arg;
    u64 all = ~0ul; lsys4(L_rt_sigprocmask, 0 /* SIG_BLOCK */, &all, 0, 8);
    for (;;) {
        if (ev_fill(8)) break;
        u32 h[2];
        memcpy(h, evbuf + evpos, 8);
        evpos += 8;
        if (h[0] < 4) break;
        u32 n = h[0] - 4;
        if (n <= sizeof evbuf - 8) {
            if (ev_fill(n)) break;
            if (evpos & 7) {
                memmove(evbuf, evbuf + evpos, evlen - evpos);
                evlen -= evpos;
                evpos = 0;
            }
            u8 *p = evbuf + evpos;
            evpos += n;
            bk_event(h[1], p, n);
        } else {
            u8 *b = dx_alloc(n + 8);
            size_t have = evlen - evpos;
            if (have > n) have = n;
            if (have) { memcpy(b, evbuf + evpos, have); evpos += have; }
            if (have < n && bk_io(bk_ev, b + have, n - have, 0)) { dx_free(b); break; }
            bk_event(h[1], b, n);
            dx_free(b);
        }
    }
    DX_TRACE(1, "dxrun: machbroker event connection closed\n");
    return 0;
}

/* Inline events (10.INIX-659): a fork child under qemu-user reads its event connection from msg_recv instead of a reader thread.
 * qemu-user 11.0.3 aborts in qemu_plugin_vcpu_init__async when a fork child of a multi-threaded process creates a thread (its fork
 * handling drops the other vCPUs but not their plugin entries, so the new vCPU index collides); a Darwin fork child hits that only
 * when it calls pthread_create itself. bk_pump handles at most one event: 1 handled, 0 none within `ns` (<0: no limit), -1 closed. */
DX_LOCK(bk_evl);
struct l_pollfd { int fd; short events, revents; };
static int bk_pump(i64 ns)
{
    int fd = bk_ev;
    if (fd < 0) return -1;
    struct l_pollfd pf = { fd, 1 /* POLLIN */, 0 };
    struct l_timespec ts = { ns / 1000000000l, ns % 1000000000l };
    long r = lsys5(L_ppoll, &pf, 1, ns < 0 ? NULL : &ts, 0, 8);
    if (r <= 0) return 0;
    dx_lock(&bk_evl);
    pf.revents = 0;
    struct l_timespec zero = { 0, 0 };
    if (bk_ev != fd || lsys5(L_ppoll, &pf, 1, &zero, 0, 8) <= 0) { dx_unlock(&bk_evl); return 0; }
    u32 h[2]; u8 *b = NULL;
    int bad = bk_io(fd, h, 8, 0) || h[0] < 4;
    if (!bad) { b = dx_alloc(h[0] - 4 + 8); bad = bk_io(fd, b, h[0] - 4, 0); }
    if (bad) { lsys1(L_close, fd); bk_ev = -1; dx_unlock(&bk_evl); if (b) dx_free(b); DX_TRACE(1, "dxrun: machbroker event connection closed\n"); return -1; }
    dx_unlock(&bk_evl);
    bk_event(h[1], b, h[0] - 4);
    dx_free(b);
    return 1;
}

/* ---- inherited ports (10.INIX-659) ----
 * A new task gets send rights to its parent's bootstrap, access and host special ports and registered ports (osfmk/kern/ipc_tt.c
 * ipc_task_init), changed by posix_spawn port actions (bsd/kern/kern_exec.c exec_handle_port_actions: PSPA_SPECIAL sets a special port,
 * PSPA_REGISTERED_PORTS the registered ports in the order given). The parent exports each and GIFTs one send right per child to the broker,
 * so the port never looks sender-less in between; the child ADOPTs each gift. The list reaches a spawned or exec'd dxrun in
 * DXRUN_BOOTSTRAP=gid (the 10.INIX-622 form) and DXRUN_PORTS="which:gid,..." (r0..r2 the registered ports); a fork child reads it from
 * memory. */
struct inh { int which; u64 gid; }; /* which: special port number, or 100 + registered slot */
static struct { int ready, n; struct inh e[16]; char boot[48], env[512]; } prep;

static void inherit_into(struct inh *e, int n)
{
    for (int i = 0; i < n; i++) {
        if (!e[i].gid || bk_call(BK_ADOPT, &e[i].gid, 8, NULL, 0, NULL, 0) != 0) continue;
        dx_lock(&ipc);
        u32 nm = bk_import(e[i].gid, MT_MOVE_SEND, 0);
        if (e[i].which >= 100 && e[i].which < 103) registered[e[i].which - 100] = nm;
        else if (e[i].which > 0 && e[i].which < 12) special[e[i].which] = nm;
        dx_unlock(&ipc);
    }
}

int dx_ports_ready(void) { return prep.ready; }
/* 14.INIX-830 (R3): for the SIGPWR dump, the port or port set a thread receives on: its queue, and for a set each member's queue.
 * Read without the ipc lock (the interrupted thread may hold it): a diagnosis, not a state change. */
int dx_port_dump(char *o, int n, u32 name)
{
    struct dx_port *p = lookup(name);
    if (!p) return dx_snprintf(o, n, " rcv 0x%x (no port)", name);
    if (p->kind != P_SET) return dx_snprintf(o, n, " rcv 0x%x qlen %d qlimit %u sets %d", name, p->qlen, p->qlimit, p->npsets);
    int k = dx_snprintf(o, n, " rcv set 0x%x members %d (name/qlen/qlimit):", name, p->nmembers);
    if (k > n - 1) return n - 1;
    for (int i = 0; i < p->nmembers && k < n - 32; i++) {
        struct dx_port *m = lookup(p->members[i]);
        k += dx_snprintf(o + k, n - k, " 0x%x/%d/%u", p->members[i], m ? m->qlen : -1, m ? m->qlimit : 0);
    }
    return k;
}


/* the ports a child inherits, after the posix_spawn port actions of `ad` (struct _posix_spawn_args_desc; NULL: none) */
void dx_ports_prepare(u64 *ad)
{
    memset(&prep, 0, sizeof prep);
    prep.ready = 1;
    if (bk_req < 0) { if (dx.boot_gid) dx_snprintf(prep.boot, sizeof prep.boot, "DXRUN_BOOTSTRAP=%lu", dx.boot_gid); return; }
    u32 nm[16]; int wh[16], n = 0;
    dx_lock(&ipc);
    struct dx_port *hp = lookup(special[2]);
    if (hp && hp->kind == P_NORMAL) { wh[n] = 2; nm[n++] = special[2]; }
    wh[n] = 4; nm[n++] = special[4];
    wh[n] = 9; nm[n++] = special[9];
    for (int i = 0; i < 3; i++) { wh[n] = 100 + i; nm[n++] = registered[i]; }
    if (ad && ad[4] && ad[5]) {
        int *pa = (int *)ad[5], cnt = pa[1], reg = 0;
        for (int i = 0; i < cnt && i < 64; i++) {
            int *x = pa + 2 + i * 6, type = x[0], which = x[5]; u32 np = (u32)x[2];
            if (type == 0 /* PSPA_SPECIAL */) {
                int k = 0; while (k < n && wh[k] != which) k++;
                if (k == n && n < 16) { wh[n] = which; nm[n++] = 0; }
                if (k < n) nm[k] = np;
            } else if (type == 4 /* PSPA_REGISTERED_PORTS */) {
                if (!reg) for (int k = 0; k < n; k++) if (wh[k] >= 100) nm[k] = 0;
                for (int k = 0; k < n; k++) if (wh[k] == 100 + reg) { nm[k] = np; break; }
                reg++;
            } else DX_TRACE(1, "dxrun: posix_spawn port action %d not supported (exception ports, audit session, watchports, ptrauth)\n", type);
        }
    }
    for (int i = 0; i < n; i++) {
        struct dx_port *p = lookup(nm[i]);
        if (!p || p->kind != P_NORMAL) continue;
        u64 g; u32 fl;
        if (bk_export(nm[i], MT_COPY_SEND, &g, &fl) || !g) continue;
        if (bk_call(BK_GIFT, &g, 8, NULL, 0, NULL, 0) != 0) continue;
        prep.e[prep.n++] = (struct inh){ wh[i], g };
    }
    dx_unlock(&ipc);
    char *o = prep.env; size_t left = sizeof prep.env;
    for (int i = 0; i < prep.n; i++) {
        if (prep.e[i].which == 4) { dx_snprintf(prep.boot, sizeof prep.boot, "DXRUN_BOOTSTRAP=%lu", prep.e[i].gid); continue; }
        int l = o == prep.env ? dx_snprintf(o, left, "DXRUN_PORTS=") : 0; o += l; left -= (size_t)l;
        if (prep.e[i].which >= 100) l = dx_snprintf(o, left, "%sr%d:%lu", o[-1] == '=' ? "" : ",", prep.e[i].which - 100, prep.e[i].gid);
        else l = dx_snprintf(o, left, "%s%d:%lu", o[-1] == '=' ? "" : ",", prep.e[i].which, prep.e[i].gid);
        o += l; left -= (size_t)l;
    }
}
const char *dx_ports_env(int k) { return !prep.ready ? NULL : k == 0 ? (prep.boot[0] ? prep.boot : NULL) : (prep.env[0] ? prep.env : NULL); }
dx_lock_t dx_spawn_lock;
/* the gifts of the spawn being made, out of prep (dx_spawn_lock held): prep is free for the next spawn */
void dx_ports_take(struct dx_gifts *g)
{
    g->n = 0;
    for (int i = 0; i < prep.n && i < 16; i++) g->gid[g->n++] = prep.e[i].gid;
    prep.ready = 0; prep.n = 0;
}
/* the child never started: take back each gift (adopt it, then release it) */
void dx_ports_give_back(const struct dx_gifts *g)
{
    for (int i = 0; i < g->n && bk_req >= 0; i++) {
        u8 r[16]; u32 one[2] = { 1, 0 };
        memcpy(r, &g->gid[i], 8); memcpy(r + 8, one, 8);
        if (bk_call(BK_ADOPT, &g->gid[i], 8, NULL, 0, NULL, 0) == 0) bk_call(BK_RELEASE, r, 16, NULL, 0, NULL, 0);
    }
}
void dx_ports_reclaim(void) { struct dx_gifts g; dx_ports_take(&g); dx_ports_give_back(&g); }
void dx_ports_done(void) { prep.ready = 0; prep.n = 0; }

static void bk_connect(int inline_events)
{
    int rq = bk_dial(dx.broker), ev = rq >= 0 ? bk_dial(dx.broker) : -1;
    if (ev < 0) { if (rq >= 0) lsys1(L_close, rq); dx_fprintf(2, "dxrun: cannot reach machbroker at %s\n", dx.broker); return; }
    bk_req = rq;
    u32 hello[2] = { dx.host_pid, BK_HELLO_FORWARDS };
    u8 r[16];
    if (bk_call(BK_HELLO, hello, 8, NULL, 0, r, sizeof r) != 0) { lsys1(L_close, ev); lsys1(L_close, rq); bk_req = -1; return; }
    /* 10.INIX-670: name this task's audit identity, and ask for each message's sender (the receiver's audit trailer) */
    u32 idf[3] = { dx_audit_pid(), dx_sendver(), 1 };
    if (bk_call(BK_IDENTIFY, idf, 12, NULL, 0, NULL, 0) != 0) dx_fprintf(2, "dxrun: machbroker has no IDENTIFY; audit trailers name no sender\n");
    u32 ah[2] = { 4 + 12, BK_ATTACH }, rh[3];
    u8 at[12]; memcpy(at, r + 4, 12);
    if (bk_io(ev, ah, 8, 1) || bk_io(ev, at, 12, 1) || bk_io(ev, rh, 12, 0) || rh[2] != 0) { dx_fprintf(2, "dxrun: machbroker refused the event connection\n"); return; }
    bk_ev = ev;
    bk_inline = inline_events;
    if (!inline_events) {
    void *stk = (void *)lsys6(L_mmap, 0, 262144, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    dx_clone(L_CLONE_VM | L_CLONE_FS | L_CLONE_FILES | L_CLONE_SIGHAND | L_CLONE_THREAD | L_CLONE_SYSVSEM, (char *)stk + 262144, 0, 0, 0, bk_reader, NULL);
    }
    DX_TRACE(1, "dxrun: machbroker task %u\n", *(u32 *)(r + 4));
}

static void bk_init(void)
{
    bk_connect(0);
    if (bk_req < 0) return;
    struct inh e[16]; int n = 0;
    if (dx.boot_gid) e[n++] = (struct inh){ 4, dx.boot_gid };
    for (const char *s = dx.ports_env; s && *s && n < 16;) {
        int w = 0;
        if (*s == 'r') { s++; w = 100; }
        int k = 0; while (*s >= '0' && *s <= '9') k = k * 10 + (*s++ - '0');
        if (*s++ != ':') break;
        u64 g = 0; while (*s >= '0' && *s <= '9') g = g * 10 + (u64)(*s++ - '0');
        e[n++] = (struct inh){ w + k, g };
        if (*s == ',') s++;
    }
    inherit_into(e, n);
    DX_TRACE(1, "dxrun: bootstrap gid %lu -> 0x%x, %d inherited ports\n", dx.boot_gid, boot_name, n);
}

/* fork child: a new task with a new name space (osfmk/kern/task.c task_create_internal -> ipc_task_init). In broker mode the parent's
 * connections and port rights stay with the parent; the child connects as its own task and adopts the ports the parent gifted for it
 * (dx_ports_prepare before the fork). Without a broker the child keeps a copy of the table, as before (a refusal: no name space split). */
void dx_broker_forked(void)
{
    if (bk_req < 0) return;
    lsys1(L_close, bk_req); lsys1(L_close, bk_ev); bk_req = bk_ev = -1;
    bk_rpc.v = 0; ipc.v = 0; ndq = 0; flushing = 0;
    /* The child's broker space does not retain the old exception destinations. */
    exc_clear(&task_exceptions);
    for (int i = 1; i < nports; i++) exc_thread_clear(&ports[i]);
    ndq = 0;
    for (int i = 1; i < nports; i++) {
        struct dx_port *p = &ports[i];
        if (p->kind != P_NORMAL && p->kind != P_SET && p->kind != P_DEAD && p->kind != P_SEMA && p->kind != P_TIMER && p->kind != P_EVENTLINK && p->kind != P_FILEPORT) continue;
        while (p->head) { struct qmsg *m = p->head; p->head = m->next; dx_free(m); }
        if (p->members) dx_free(p->members);
        if (p->shsema) { shsema_put(p->shsema); p->shsema = NULL; }
        if (p->evlink) { evlink_put(p->evlink); p->evlink = NULL; }
        if (p->memfd > 0) { lsys1(L_close, p->memfd); p->memfd = 0; }
        if (p->kind == P_FILEPORT && p->fpfd > 0) lsys1(L_close, p->fpfd);
        memset(p, 0, sizeof *p);
    }
    gid_tab_clear();
    memset(free_bm, 0, sizeof free_bm);
    memset(free_hi, 0, sizeof free_hi);
    for (int i = 1; i < nports; i++) {
        if (ports[i].kind == P_FREE) {
            u32 w = (u32)i >> 6;
            free_bm[w] |= 1ul << (i & 63);
            free_hi[w >> 6] |= 1ul << (w & 63);
        } else if (ports[i].gid) {
            gid_tab_insert(ports[i].gid, i);
        }
    }
    evpos = evlen = 0;
    memset(special, 0, sizeof special); memset(registered, 0, sizeof registered);
    struct inh e[16]; int n = prep.ready ? prep.n : 0;
    memcpy(e, prep.e, sizeof e);
    prep.ready = 0; prep.n = 0;
    bk_evl.v = 0;
    bk_connect(dx.qemu != NULL);
    if (bk_req >= 0) inherit_into(e, n);
    DX_TRACE(1, "dxrun: fork child: new broker task, %d inherited ports\n", n);
}

/* ---- 10.INIX-708: this task's port and identity tokens in other processes (DXRUN_TASKTOKENS) ----
 * A Darwin task under dxrun is one Linux process. When its task port or a token leaves in a message (bk_export), the broker id names an
 * entry here, and bk_deliver queues the requests other processes send on it on ksrv_name. A server thread answers them with the same MIG
 * server a local request gets, so vm calls act on this address space; replies go back through the broker (kreply). In the other process
 * the right is an ordinary remote send right: its vm and port traps fail with MACH_SEND_INVALID_DEST, so libsyscall sends the MIG
 * request instead (as xnu's traps do for a task that is not current_task's map: osfmk/kern/ipc_mig.c and libsyscall/mach/mach_vm.c).
 *
 * Shared memory between the two (mach_vm_remap from a task port of another process, with copy FALSE, as coreservicesd maps its shared
 * segments into a client): the target asks the source's dxrun (DXK_SHARE) to back the range with a memfd, mapped MAP_SHARED at the same
 * address with the bytes it had, and maps that memfd itself through /proc/PID/fd. Both then see one set of pages, as with xnu's shared
 * VM object. Built from xnu's public interfaces only (mach/task.defs, mach_vm.defs, osfmk/vm/vm_map.c vm_map_remap semantics). */
static int ksrv_thread(void *arg)
{
    (void)arg;
    u64 all = ~0ul; lsys4(L_rt_sigprocmask, 0 /* SIG_BLOCK */, &all, 0, 8);
    u32 cap = 0x20000; u8 *buf = (u8 *)lsys6(L_mmap, 0, cap, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    for (;;) {
        int kr = msg_recv(ksrv_name, buf, cap - 128, 0, 0, NULL, 0);
        if (kr) { DX_TRACE(1, "dxrun: task port server: receive 0x%x\n", kr); if (kr == MACH_RCV_INVALID_NAME) break; continue; }
        u32 *h = (u32 *)buf, size = h[1], dest = h[3], reply = h[2];
        dx_lock(&ipc); struct dx_port *dp = lookup(dest); int ok = dp && (dp->kind == P_TASK || dp->kind == P_IDTOKEN || dp->kind == P_MEMENTRY || dp->kind == P_FILEPORT || dp->kind == P_SEMA || dp->kind == P_EVENTLINK); dx_unlock(&ipc);
        DX_TRACE(1, "dxrun: task port server: MIG %u on 0x%x from another process\n", h[5], dest);
        if (!ok) { if (reply) reply_rc(reply, h[5], MACH_SEND_INVALID_DEST); continue; }
        mig_server(dest, dp, h, size, reply);
    }
    return 0;
}
/* ipc held */
static void ksrv_start(void)
{
    if (ksrv_name) return;
    ksrv_name = alloc_port(P_NORMAL);
    struct dx_port *p = lookup(ksrv_name); p->recv = 1; p->qlimit = 1024;
    void *stk = (void *)lsys6(L_mmap, 0, 524288, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    dx_clone(L_CLONE_VM | L_CLONE_FS | L_CLONE_FILES | L_CLONE_SIGHAND | L_CLONE_THREAD | L_CLONE_SYSVSEM, (char *)stk + 524288, 0, 0, 0, ksrv_thread, NULL);
}

/* a send right to a port whose receive right is in another process: there, it may be a task port */
static int xtask_remote(u32 name)
{
    dx_lock(&ipc); struct dx_port *p = lookup(name); int r = p && p->kind == P_NORMAL && p->remote && p->gid; dx_unlock(&ipc);
    return r;
}

/* one request of dxrun's own (DXK_*) to the dxrun behind the task port `task`, and its reply: out gets the words after the NDR record
 * (the return code first). Returns a mach_msg error, or 0 */
static int xtask_call(u32 task, u32 id, const u32 *args, u32 words, u32 *out, u32 outwords)
{
    u32 rp = 0;
    if (port_allocate(1 /* MACH_PORT_RIGHT_RECEIVE */, &rp)) return KERN_RESOURCE_SHORTAGE;
    u32 msg[32], size = 32 + words * 4;
    msg[0] = MT_COPY_SEND | (MT_MAKE_SEND_ONCE << 8); msg[1] = size; msg[2] = task; msg[3] = rp; msg[4] = 0; msg[5] = id; msg[6] = 0; msg[7] = 1;
    for (u32 i = 0; i < words && i < 24; i++) msg[8 + i] = args[i];
    int kr = msg_send(msg, (u8 *)msg, size, 0, 0);
    u32 rb[96];
    if (!kr) kr = msg_recv(rp, (u8 *)rb, sizeof rb, 0x100 /* MACH_RCV_TIMEOUT */, 20000, NULL, 0);
    if (!kr) { if (rb[5] != id + 100 || rb[1] < 32 + outwords * 4) kr = MIG_BAD_ARGUMENTS; else for (u32 i = 0; i < outwords; i++) out[i] = rb[8 + i]; }
    port_mod_refs(rp, 1, -1);
    if (kr) DX_TRACE(1, "dxrun: request 0x%x to the task behind 0x%x failed 0x%x\n", id, task, kr);
    return kr;
}

/* The ranges of this task that are MAP_SHARED mappings of a memfd: made for another task (xtask_share), or by a remap inside this one (remap_own), whose second address is
 * an entry too. off: the place of lo in the memfd. Each entry has its own descriptor. shlock guards the table */
static struct share { u64 lo, hi, off; int fd; } *shares; /* grows: wakeboardd shares six ranges for each client that connects (mo-4zvmmv) */
static int nshares, capshares, share_owner; /* the thread that is in share_make */
static volatile u32 share_gen; /* counts the calls of share_make */
DX_LOCK(shlock);
static int share_dup(int fd) /* out of the program's way when there is room there */
{
    int n = (int)lsys3(L_fcntl, fd, 1030 /* F_DUPFD_CLOEXEC */, 900);
    return n >= 0 ? n : (int)lsys3(L_fcntl, fd, 1030, 3);
}
static void share_add(u64 lo, u64 hi, u64 off, int fd)
{
    if (nshares == capshares) { capshares = capshares ? capshares * 2 : 64; shares = dx_realloc(shares, (size_t)capshares * sizeof *shares); }
    shares[nshares++] = (struct share){ lo, hi, off, fd };
}
/* [a, end) has other pages now. The rest of an entry that held some of it stays */
static void share_drop(u64 a, u64 end)
{
    for (int i = 0; i < nshares; ) {
        struct share s = shares[i];
        if (s.hi <= a || end <= s.lo) { i++; continue; }
        if (s.lo < a && end < s.hi) { int fd = share_dup(s.fd); if (fd >= 0) share_add(end, s.hi, s.off + (end - s.lo), fd); }
        if (s.lo < a) shares[i++].hi = a;
        else if (end < s.hi) { shares[i].lo = end; shares[i++].off += end - s.lo; }
        else { lsys1(L_close, s.fd); shares[i] = shares[--nshares]; }
    }
}
/* The pages of [lo, hi), one mapping with protection prot, move into a memfd that takes their place, as the last entry of the table. Another thread may write there
 * meanwhile: the range is read-only until the new mapping stands, and dx_share_fault lets that write start again. Zero pages stay holes of the memfd */
static int share_make(u64 lo, u64 hi, int prot)
{
    int low = (int)lsys2(L_memfd_create, "dxrun-shared", 1 /* MFD_CLOEXEC */), fd = low < 0 ? low : share_dup(low);
    if (low >= 0) lsys1(L_close, low);
    if (fd < 0) return KERN_RESOURCE_SHORTAGE;
    long r = lsys2(L_ftruncate, fd, hi - lo);
    __atomic_store_n(&share_owner, (int)lsys0(L_gettid), __ATOMIC_SEQ_CST); __atomic_add_fetch(&share_gen, 1, __ATOMIC_SEQ_CST);
    if (r >= 0 && (prot & PROT_WRITE)) r = lsys3(L_mprotect, lo, hi - lo, prot & ~PROT_WRITE);
    for (u64 p = lo, run = lo; r >= 0 && p <= hi; p += 4096) { /* [run, p): pages that hold something */
        if (p < hi) { const u64 *w = (const u64 *)p; int i = 0; while (i < 512 && !w[i]) i++; if (i < 512) continue; }
        while (run < p) { r = lsys4(L_pwrite64, fd, run, p - run, run - lo); if (r <= 0) { r = -14; break; } run += (u64)r; }
        run = p + 4096;
    }
    if (r >= 0) r = lsys6(L_mmap, lo, hi - lo, prot, L_MAP_SHARED | L_MAP_FIXED, fd, 0);
    if (r != (long)lo) lsys3(L_mprotect, lo, hi - lo, prot);
    __atomic_store_n(&share_owner, 0, __ATOMIC_SEQ_CST);
    if (r != (long)lo) { lsys1(L_close, fd); DX_TRACE(1, "dxrun: cannot share 0x%lx-0x%lx: %ld\n", lo, hi, r); return KERN_INVALID_ADDRESS; }
    share_drop(lo, hi); share_add(lo, hi, 0, fd);
    DX_TRACE(1, "dxrun: 0x%lx-0x%lx is shared (memfd %d)\n", lo, hi, fd);
    return KERN_SUCCESS;
}
/* a thread met a page it may not write (signal.c). When a range was made shared since the last time, that can be the reason: wait for the end of it and answer 1, the
 * instruction starts again. A page that the program itself made read-only faults again at once and gets 0 */
int dx_share_fault(void)
{
    struct dx_thread *t = dx_self();
    if (!t || t->share_seen == share_gen || share_owner == t->tid) return 0;
    dx_lock(&shlock); t->share_seen = share_gen; dx_unlock(&shlock);
    return 1;
}

/* mach_vm_remap inside this task without copy (mo-4zvmmv): the target shows the source's own pages, as xnu's does. *addrp: the target's address, in and out. *protp: the
 * protection (VM_PROT_*) that all of it has. The part of the source that the program cannot write is copied, since it stays as it is: libffi maps a page of its code so.
 * A writable mapping that is shared already but not in the table (a file the program mapped MAP_SHARED) is copied too */
static int remap_own(u64 src, u64 size, u64 *addrp, u64 mask, int fl, u32 *protp)
{
    u64 doff = src & 0x3fff, lo = src - doff, len = ((fl & VM_FLAGS_RETURN_DATA_ADDR ? doff : 0) + size + 0x3fff) & ~0x3ffful, hi = lo + len, dst = *addrp;
    if (!size || len < size || hi <= lo) return KERN_INVALID_ARGUMENT;
    if (lsys3(L_msync, src & ~0xffful, ((src & 0xfff) + size + 0xfff) & ~0xffful, 0)) return KERN_INVALID_ADDRESS; /* not all of the source is mapped */
    int kr = vm_map_anon(&dst, len, mask, fl, PROT_READ | PROT_WRITE), all = PROT_READ | PROT_WRITE | PROT_EXEC;
    if (kr) return kr;
    dx_lock(&shlock);
    for (u64 p = lo, e; p < hi; p = e) {
        u64 at = dst + (p - lo); int prot, shared, i;
        if (!dx_va_region(p, &e, &prot, &shared)) { if (p < src + size) kr = KERN_INVALID_ADDRESS; break; } /* a file can end inside Darwin's last page */
        if (e > hi) e = hi;
        for (i = 0; i < nshares && !(shared && p >= shares[i].lo && p < shares[i].hi); i++) ;
        if ((prot & 3) == 3 && !shared && !share_make(p, e, prot)) i = nshares - 1;
        if (i < nshares) {
            if (e > shares[i].hi) e = shares[i].hi;
            u64 off = shares[i].off + (p - shares[i].lo);
            if (lsys6(L_mmap, at, e - p, prot, L_MAP_SHARED | L_MAP_FIXED, shares[i].fd, off) != (long)at) { kr = KERN_NO_SPACE; break; }
            int fd = share_dup(shares[i].fd); if (fd >= 0) share_add(at, at + (e - p), off, fd);
        } else {
            if (prot & PROT_READ) memcpy((void *)at, (void *)p, e - p);
            lsys3(L_mprotect, at, e - p, prot);
            if (prot & PROT_EXEC) __clear_cache((void *)at, (void *)(at + (e - p)));
        }
        all &= prot;
    }
    dx_unlock(&shlock);
    if (kr) { if (lsys2(L_munmap, dst, len) == 0) dx_va_unmapped(dst, len); return kr; }
    *addrp = dst + ((fl & VM_FLAGS_RETURN_DATA_ADDR) ? doff : 0);
    *protp = (all & PROT_READ ? 1 : 0) | (all & PROT_WRITE ? 2 : 0) | (all & PROT_EXEC ? 4 : 0);
    return KERN_SUCCESS;
}

/* fork (spawn.c). shlock is held across the clone, so no range is half made in the child. The child then takes a copy of each shared range, as xnu's fork gives it, while
 * the thread that called fork waits. dx_share_atfork answers whether there is one */
int dx_share_atfork(int take) { if (take) dx_lock(&shlock); else dx_unlock(&shlock); return nshares; }
void dx_share_forked(void)
{
    for (int i = 0; i < nshares; i++) {
        struct share *s = &shares[i];
        for (u64 p = s->lo, e; p < s->hi; p = e) {
            int prot, shared;
            if (!dx_va_region(p, &e, &prot, &shared)) break;
            if (e > s->hi) e = s->hi;
            if (lsys6(L_mmap, p, e - p, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_NORESERVE | L_MAP_FIXED, -1, 0) != (long)p) dx_fatal("fork: no memory for a shared range");
            for (u64 o = s->off + (p - s->lo), end = o + (e - p), at; o < end; ) { /* the memfd's data, not its holes */
                long r = lsys3(L_lseek, s->fd, o, 3 /* SEEK_DATA */); if (r < 0 || (u64)r >= end) break;
                at = p + ((u64)r - (s->off + (p - s->lo)));
                r = lsys4(L_pread64, s->fd, at, e - at, r); if (r <= 0) break;
                o = s->off + (at - s->lo) + (u64)r;
            }
            lsys3(L_mprotect, p, e - p, prot);
        }
        lsys1(L_close, s->fd);
    }
    nshares = 0;
}

/* DXK_SHARE, in the source task: the pages of [addr, addr+size) become a MAP_SHARED mapping of a memfd that holds what they held.
 * out: pid, fd, the offset of addr in the fd (u64), the protection (VM_PROT_*) */
static int xtask_share(u64 addr, u64 size, u32 *out)
{
    u64 lo = addr & ~0x3ffful, hi = (addr + size + 0x3fff) & ~0x3ffful, off = 0;
    if (!size || hi <= lo) return KERN_INVALID_ARGUMENT;
    int kr = KERN_SUCCESS, fd = -1, i, prot = 0;
    dx_lock(&shlock);
    for (u64 p = lo, e; p < hi && !kr; p = e) { /* all of it is there and readable */
        int one = 0, shared;
        if (!dx_va_region(p, &e, &one, &shared) || !(one & PROT_READ)) kr = KERN_INVALID_ADDRESS;
        if (p == lo) prot = one;
    }
    for (i = 0; i < nshares && !(lo >= shares[i].lo && hi <= shares[i].hi); i++) ;
    if (!kr && i == nshares) { kr = share_make(lo, hi, prot); i = nshares - 1; }
    if (!kr) { fd = shares[i].fd; off = shares[i].off + (addr - shares[i].lo); }
    dx_unlock(&shlock);
    if (kr) return kr;
    out[0] = dx.host_pid; out[1] = (u32)fd; out[2] = (u32)off; out[3] = (u32)(off >> 32);
    out[4] = (prot & PROT_READ ? 1 : 0) | (prot & PROT_WRITE ? 2 : 0) | (prot & PROT_EXEC ? 4 : 0);
    return KERN_SUCCESS;
}

/* 10.INIX-860: give entry NAME (P), just made from [base, base + p->memsize) of this task, a memfd of its own pages. copy (MAP_MEM_VM_COPY): a
 * new memfd with the snapshot p->mem holds; else the maker's range itself becomes shared (xtask_share), so the entry and the maker see the
 * same pages, and the entry's duplicate of the descriptor keeps them when the maker frees the range. On failure the entry stays as before
 * (srcaddr, or the broker's copy) */
static int mementry_memfd(struct dx_port *p, u32 name, u64 base, int copy)
{
    u32 o[5]; int fd; u64 off = 0; u32 prot = 3;
    dx_lock(&ipc); p = lookup(name); u8 *mem = p ? p->mem : NULL; u64 len = p ? p->memsize : 0; int need_copy = p ? p->memcopy : 0; dx_unlock(&ipc);
    if (!mem || !len) return KERN_INVALID_ARGUMENT;
    if (copy) {
        int m = (int)lsys2(L_memfd_create, "dxrun-entry", 1 /* MFD_CLOEXEC */);
        if (m < 0) return KERN_RESOURCE_SHORTAGE;
        u64 done = 0;
        if (lsys2(L_ftruncate, m, len) == 0) {
            if (need_copy) while (done < len) { long w = lsys4(L_pwrite64, m, (u64)mem + done, len - done, done); if (w <= 0) break; done += (u64)w; }
            else done = len; /* MAP_MEM_NAMED_CREATE: ftruncate already gives sparse zero pages without faulting mem */
        }
        fd = done == len ? (int)lsys3(L_fcntl, m, 1030 /* F_DUPFD_CLOEXEC */, 900) : -1;
        lsys1(L_close, m);
    } else {
        if (xtask_share(base, len, o)) return KERN_INVALID_ADDRESS;
        fd = (int)lsys3(L_fcntl, o[1], 1030, 900); off = (u64)o[2] | (u64)o[3] << 32; prot = o[4];
    }
    if (fd < 0) return KERN_RESOURCE_SHORTAGE;
    dx_lock(&ipc); p = lookup(name);
    if (!p || p->kind != P_MEMENTRY) { dx_unlock(&ipc); lsys1(L_close, fd); return KERN_INVALID_ARGUMENT; }
    p->memfd = fd; p->memfdoff = off; p->memfdprot = prot;
    dx_unlock(&ipc);
    DX_TRACE(1, "dxrun: memory entry 0x%x: memfd %d offset 0x%lx (%s)\n", name, fd, off, copy ? "copy" : "shared");
    return KERN_SUCCESS;
}

/* 10.INIX-860: [a, a + size) was unmapped: a share over it names pages the task no longer has; a later share at the same address must not
 * find it (an entry made, the range freed, a new range at that address, a new entry). Entries keep their own duplicates of the descriptor */
void dx_share_unmapped(u64 a, u64 size)
{
    if (!nshares) return;
    dx_lock(&shlock); share_drop(a, a + size); dx_unlock(&shlock);
}

/* mach_vm_remap into this task from the task port src_task of another process: the source's pages, shared (copy FALSE) or copy-on-write
 * (copy TRUE, a private mapping of the same memfd) */
static int xtask_map_reply(u32 *o, u64 *addrp, u64 size, u64 mask, int fl, int copy, u32 *protp, u32 want);
static int xtask_map_shared(u32 src_task, u64 *addrp, u64 size, u64 mask, int fl, u64 src, int copy, u32 *protp)
{
    u32 args[4] = { (u32)src, (u32)(src >> 32), (u32)size, (u32)(size >> 32) }, o[6];
    int kr = xtask_call(src_task, DXK_SHARE, args, 4, o, 6);
    if (kr) return kr;
    return xtask_map_reply(o, addrp, size, mask, fl, copy, protp, 0);
}
/* mach_vm_map into this task of a memory entry another task made: the pages it names, shared (copy FALSE) as xnu's VM object is */
static int xtask_map_entry(u32 entry, u64 *addrp, u64 size, u64 mask, int fl, u64 off, int copy, u32 *protp, u32 want)
{
    u32 args[4] = { (u32)off, (u32)(off >> 32), (u32)size, (u32)(size >> 32) }, o[6];
    int kr = xtask_call(entry, DXK_ENTRY, args, 4, o, 6);
    if (kr) return kr;
    if (!size) return KERN_INVALID_ARGUMENT;
    return xtask_map_reply(o, addrp, size, mask, fl, copy, protp, want);
}
/* map what a DXK_SHARE or DXK_ENTRY reply names; want: the protection asked for (0: the source's) */
static int xtask_map_reply(u32 *o, u64 *addrp, u64 size, u64 mask, int fl, int copy, u32 *protp, u32 want)
{
    if (o[0]) return (int)o[0];
    char path[64]; dx_snprintf(path, sizeof path, "/proc/%u/fd/%u", o[1], o[2]);
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, path, 2 /* O_RDWR */ | L_O_CLOEXEC, 0);
    if (fd < 0) { DX_TRACE(1, "dxrun: cannot open %s: %d\n", path, fd); return KERN_INVALID_ADDRESS; }
    u64 off = (u64)o[3] | (u64)o[4] << 32, doff = off & 0x3fff, foff = off - doff, len = (doff + size + 0x3fff) & ~0x3ffful;
    int prot = vmprot((want ? want : o[5]) & 7), lfl = copy ? L_MAP_PRIVATE : L_MAP_SHARED;
    long r;
    if (fl & 1) r = dx_va_map(*addrp, len, mask + 1, prot, lfl, fd, foff); /* VM_FLAGS_ANYWHERE */
    else r = lsys6(L_mmap, *addrp, len, prot, lfl | ((fl & 0x4000) ? L_MAP_FIXED : L_MAP_FIXED_NOREPLACE), fd, foff);
    lsys1(L_close, fd);
    if (r < 0 && r > -4096) return KERN_NO_SPACE;
    if (!(fl & 1) && (fl & 0x4000)) dx_dyld_altname_unmapped((u64)r, len);
    *addrp = (u64)r + ((fl & VM_FLAGS_RETURN_DATA_ADDR) ? doff : 0);
    *protp = (want ? want : o[5]) & 7;
    DX_TRACE(1, "dxrun: mapped 0x%lx bytes of pid %u's memfd %u at 0x%lx (%s, prot %u)\n", len, o[1], o[2], (u64)r, copy ? "copy" : "shared", *protp);
    return KERN_SUCCESS;
}

/* 10.INIX-731 (DXRUN_TASKTOKENS): fileports, xnu's send rights that name an open file (bsd/kern/kern_descrip.c sys_fileport_makeport,
 * sys_fileport_makefd; libxpc's xpc_fd_create and xpc_fd_dup carry descriptors in XPC messages with them). logd hands `log show` its
 * store (/var/db/diagnostics, timesync, /var/db/uuidtext) this way. The port keeps dxrun's own duplicate of the descriptor. It leaves
 * the process as 708's task ports do: the broker routes requests on it back here (ksrv), and fileport_makefd in another process asks
 * for the open file (DXK_FILE). mo-4zvmmv: it arrives over a socket (net.c dx_fdbox_*), so both processes share one open file, and a
 * socket can go too: visionOS's render server hands each app one end of a socketpair. The duplicate here closes with the port's last
 * send right in any process (fileport_dropped), as fileport_no_senders does, so the other end of a socketpair sees its end. */
long dx_fileport_makeport(int fd, u32 *out)
{
    int f = (int)lsys3(L_fcntl, fd, 1030 /* F_DUPFD_CLOEXEC */, 900);
    if (f < 0) return -9; /* EBADF */
    dx_lock(&ipc);
    dx_fdbox_ready();
    u32 n = alloc_port(P_FILEPORT); struct dx_port *p = lookup(n); p->srefs = 1; p->fpfd = f;
    dx_unlock(&ipc);
    *out = n;
    DX_TRACE(1, "dxrun: fileport 0x%x for fd %d\n", n, fd);
    return 0;
}

long dx_fileport_makefd(u32 name)
{
    dx_lock(&ipc);
    struct dx_port *p = lookup(name);
    if (p && p->kind == P_FILEPORT) { long f = lsys3(L_fcntl, p->fpfd, 1030, 0); dx_unlock(&ipc); return f < 0 ? -24 : f; }
    dx_unlock(&ipc);
    if (!xtask_remote(name)) return -22; /* EINVAL */
    u32 key[8], rc;
    int box = dx_fdbox_open(key);
    if (box < 0) return -24; /* EMFILE */
    xtask_call(name, DXK_FILE, key, 8, &rc, 1); /* a refusal leaves the socket empty */
    long f = dx_fdbox_take(box, key);
    DX_TRACE(1, "dxrun: fileport 0x%x of another process -> fd %ld\n", name, f);
    return f;
}
