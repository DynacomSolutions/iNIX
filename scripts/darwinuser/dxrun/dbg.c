/* 10.INIX-705: another process's task port, for debugserver (DXRUN_TASKPORTS=1).
 *
 * Each Darwin process is its own Linux process (its own qemu), so one dxrun cannot reach another's threads or memory itself. A child
 * spawned with POSIX_SPAWN_START_SUSPENDED (lldb launches its inferior so) runs under qemu's gdb stub (spawn.c: -g DX_GDB_SOCK) and, once
 * dyld and the program are mapped, stops before entering dyld (dx_dbg_entry_stop): that is the suspended task of XNU's posix_spawn
 * (bsd/kern/kern_exec.c, START_SUSPENDED: p_stat = SSTOP, task_suspend_internal).
 *
 * task_for_pid of that pid in another dxrun connects to the stub and gives a task port whose Mach calls are served here, in the caller's
 * dxrun, through the gdb remote protocol: the thread list, thread_get_state/thread_set_state (ARM_THREAD_STATE64, the exception, debug and
 * NEON states), thread_info, mach_vm_read/read_overwrite/write/protect/region_recurse/region, task_info, task_suspend/task_resume and the
 * task's exception ports. When the inferior stops (a brk, a single step, a signal) the stop becomes a Mach exception message on the task's
 * exception port, as osfmk/kern/exception.c sends it (exception_raise, mach_exception_raise for MACH_EXCEPTION_CODES), and the inferior
 * stays stopped until the reply has come and the task's suspend count is 0. ptrace(PT_ATTACHEXC) posts the SIGSTOP that XNU's ptrace posts
 * (bsd/kern/mach_process.c: SIGSTOP, then task_resume of a stopped task), as an EXC_SOFTWARE / EXC_SOFT_SIGNAL exception; PT_THUPDATE
 * names the signal a thread gets when it runs again; wait4 of the pid answers the stub's exit status.
 *
 * Written from XNU's open-source osfmk and bsd sources and the public Mach headers (mach/task.defs, thread_act.defs, mach_vm.defs,
 * exc.defs, mach_exc.defs, mach/arm/thread_status.h) and qemu's gdbstub (gdbstub/, gdb-xml/aarch64-core.xml); debugserver itself is used
 * as shipped. The module is meant to carry other cross-process task-port users too (task ports that travel through machbroker). */
#include "dx.h"
#include "iokit.h"

/* ---- the inferior's side ---- */
struct dx_dbginfo { u64 magic; u64 pc, sp, aii, aiis; u32 at_entry, pad; };
#define DBG_MAGIC 0x3530372d58494e49ul /* "INIX-705" */
struct dx_dbginfo dx_dbginfo;
u64 dx_dqoff;
extern struct dx_thread **dx_threads_head;
extern u32 dx_tsd_offset;
extern void dx_all_image_infos(u64 *a, u64 *s);

void dx_dbg_entry_stop(u64 pc, u64 sp)
{
    dx_dbginfo.pc = pc; dx_dbginfo.sp = sp; dx_all_image_infos(&dx_dbginfo.aii, &dx_dbginfo.aiis);
    dx_dbginfo.magic = DBG_MAGIC; dx_dbginfo.at_entry = 1;
    __atomic_thread_fence(__ATOMIC_SEQ_CST);
    /* the stub reports the signal to the debugger, which goes on without it */
    lsys3(L_tgkill, lsys0(L_getpid), lsys0(L_gettid), L_SIGTRAP);
    dx_dbginfo.at_entry = 0;
}

/* ---- the debugger's side ---- */
#define KERN_SUCCESS 0
#define KERN_INVALID_ADDRESS 1
#define KERN_PROTECTION_FAILURE 2
#define KERN_INVALID_ARGUMENT 4
#define KERN_FAILURE 5
#define KERN_NOT_SUPPORTED 46
#define MIG_BAD_ID (-303)
#define MACH_SEND_INVALID_DEST 0x10000003
#define MT_MOVE_SEND 17

u32 dx_kport_new(int k, int obj);
int dx_kport_obj(u32 name, int k);
void dx_port_addref(u32 name);
void dx_port_take(u32 name, u32 disp);
void dx_port_release(u32 name);
void dx_reply_ool_ports(u32 reply, u32 id, u32 *names, u32 cnt);
void dx_reply_raw(u32 reply, u32 id, u32 *msg, u32 size);
int dx_kmsg_send(u32 to, u32 *msg, u32 size);
extern long dx_clone(long flags, void *stack, void *ptid, void *tls, void *ctid, int (*fn)(void *), void *arg);

#define MAXTH 64
struct rth {
    int tid; u32 port; int susp;
    int live;                  /* on the inferior's thread list at the last look (ended threads keep their slot and port name) */
    u64 dbg[65]; int dbgset;   /* ARM_DEBUG_STATE64 as last set (bvr[16] bcr[16] wvr[16] wcr[16] mdscr_el1) */
    int sig;                   /* PT_THUPDATE: the signal it gets when it runs again */
    u64 pthread;
};
struct region { u64 lo, hi; u32 prot; };
struct rtask {
    int pid, fd; u32 port, xreply;
    volatile int state;        /* 0 stopped, 1 running, 2 exited */
    volatile int seq;          /* bumped on each state change (futex) */
    int susp;                  /* the task's suspend count */
    int exc_out;               /* an exception message is out, not yet answered */
    int intr;                  /* SIGINTs sent to stop it, not yet seen */
    int attached, status, entry;
    int tpidr_reg;             /* the stub's number of TPIDR_EL0 (org.gnu.gdb.aarch64.tls), where dxrun keeps the Darwin TSD base */
    u32 excport, excmask, excbeh, excflavor;
    struct rth th[MAXTH]; int nth;
    int stop_tid, stop_sig, stepping;
    u64 esr, far;
    int rc_tid; u64 rc[34]; int rc_ok, rc_dirty; /* the register cache of one thread for this stop */
    struct region *rg; int nrg;
    dx_lock_t gl;
    char rbuf[8192]; int rlen, rpos;
};
#define MAXT 4
static struct rtask rts[MAXT];
static int nrts;
_Static_assert(MAXT == 4, "10.INIX-827: one DX_LOCKREF for each rts[].gl below"); /* a raised MAXT must register its locks */
DX_LOCKREF(rts[0].gl, "rts[0].gl"); DX_LOCKREF(rts[1].gl, "rts[1].gl"); DX_LOCKREF(rts[2].gl, "rts[2].gl"); DX_LOCKREF(rts[3].gl, "rts[3].gl");
DX_LOCK(rtl);

static void hex8(char *o, u64 v, int n) { static const char h[] = "0123456789abcdef"; for (int i = 0; i < n; i++) { u8 b = (u8)(v >> (8 * i)); o[2 * i] = h[b >> 4]; o[2 * i + 1] = h[b & 15]; } }
static int hv(char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1; }
static u64 unhex_le(const char *s, int n) { u64 v = 0; for (int i = 0; i < n; i++) v |= (u64)(hv(s[2 * i]) << 4 | hv(s[2 * i + 1])) << (8 * i); return v; }
static char *find(char *s, const char *w) { size_t n = strlen(w); for (; *s; s++) if (!strncmp(s, w, n)) return s; return NULL; }
static u64 unhex_be(const char *s, const char **end) { u64 v = 0; int d; while ((d = hv(*s)) >= 0) { v = v << 4 | (u64)d; s++; } if (end) *end = s; return v; }

/* ---- the gdb remote protocol (qemu's stub acknowledges each packet with '+', which the reader skips) ---- */
static int g_write(int fd, const void *b, size_t n)
{
    const u8 *p = b;
    while (n) { long r = lsys3(L_write, fd, p, n); if (r == -4) continue; if (r <= 0) return -1; p += r; n -= (size_t)r; }
    return 0;
}
static int g_getc(struct rtask *t)
{
    if (t->rpos >= t->rlen) {
        long r;
        do r = lsys3(L_read, t->fd, t->rbuf, sizeof t->rbuf); while (r == -4);
        if (r <= 0) return -1;
        t->rlen = (int)r; t->rpos = 0;
    }
    return (u8)t->rbuf[t->rpos++];
}
static int g_send(struct rtask *t, const char *pkt, size_t n)
{
    char hd[1] = { '$' }, tl[3]; u8 cs = 0;
    for (size_t i = 0; i < n; i++) cs = (u8)(cs + (u8)pkt[i]);
    tl[0] = '#'; hex8(tl + 1, cs, 1);
    DX_TRACE(2, "dxrun: gdb %d <- %.*s\n", t->pid, (int)(n > 200 ? 200 : n), pkt);
    if (g_write(t->fd, hd, 1) || g_write(t->fd, pkt, n) || g_write(t->fd, tl, 3)) return -1;
    return 0;
}
/* one packet into buf (binary escapes undone); returns its length, or -1 when the stub is gone */
static int g_recv(struct rtask *t, char *buf, int cap)
{
    int c;
    for (;;) {
        do c = g_getc(t); while (c >= 0 && c != '$' && c != '%');
        if (c < 0) return -1;
        int n = 0, esc = 0;
        for (;;) {
            c = g_getc(t); if (c < 0) return -1;
            if (c == '#') break;
            if (esc) { c ^= 0x20; esc = 0; } else if (c == '}') { esc = 1; continue; }
            if (n < cap - 1) buf[n++] = (char)c;
        }
        g_getc(t); g_getc(t);
        g_write(t->fd, "+", 1); /* qemu's stub has no QStartNoAckMode: every packet is acknowledged */
        buf[n] = 0;
        if (n && buf[0] == 'O' && n > 1 && hv(buf[1]) >= 0) continue; /* console output */
        DX_TRACE(2, "dxrun: gdb %d -> %.*s\n", t->pid, n > 200 ? 200 : n, buf);
        return n;
    }
}
static int g_cmd(struct rtask *t, const char *pkt, char *resp, int cap)
{
    if (g_send(t, pkt, strlen(pkt))) return -1;
    return g_recv(t, resp, cap);
}

/* ---- memory and registers of the stopped inferior (t->gl held) ---- */
static int mem_read(struct rtask *t, u64 a, void *out, u64 n)
{
    u8 *o = out; char pkt[64], *resp = dx_alloc(4200);
    while (n) {
        u64 k = n > 1024 ? 1024 : n;
        dx_snprintf(pkt, sizeof pkt, "m%lx,%lx", a, k);
        int r = g_cmd(t, pkt, resp, 4200);
        if (r < (int)(2 * k) || (resp[0] == 'E' && r == 3)) { dx_free(resp); return -1; }
        for (u64 i = 0; i < k; i++) o[i] = (u8)(hv(resp[2 * i]) << 4 | hv(resp[2 * i + 1]));
        a += k; o += k; n -= k;
    }
    dx_free(resp);
    return 0;
}
static int mem_write(struct rtask *t, u64 a, const void *in, u64 n)
{
    const u8 *s = in; char *pkt = dx_alloc(2200), resp[64];
    while (n) {
        u64 k = n > 1024 ? 1024 : n;
        int l = dx_snprintf(pkt, 2200, "M%lx,%lx:", a, k);
        for (u64 i = 0; i < k; i++) { static const char h[] = "0123456789abcdef"; pkt[l++] = h[s[i] >> 4]; pkt[l++] = h[s[i] & 15]; }
        pkt[l] = 0;
        int r = g_cmd(t, pkt, resp, sizeof resp);
        if (r < 2 || resp[0] != 'O') { dx_free(pkt); return -1; }
        a += k; s += k; n -= k;
    }
    dx_free(pkt);
    return 0;
}
static int sel_thread(struct rtask *t, int tid)
{
    char pkt[32], resp[64];
    dx_snprintf(pkt, sizeof pkt, "Hg%x", tid);
    return g_cmd(t, pkt, resp, sizeof resp) >= 2 && resp[0] == 'O' ? 0 : -1;
}
/* x0..x30, sp, pc, cpsr of tid (gdb-xml/aarch64-core.xml order) */
static int regs_load(struct rtask *t, int tid)
{
    if (t->rc_ok && t->rc_tid == tid) return 0;
    char *resp = dx_alloc(1200);
    int ok = !sel_thread(t, tid) && g_cmd(t, "g", resp, 1200) >= 33 * 16 + 8;
    if (ok) { for (int i = 0; i < 33; i++) t->rc[i] = unhex_le(resp + 16 * i, 8); t->rc[33] = unhex_le(resp + 33 * 16, 4); t->rc_tid = tid; t->rc_ok = 1; }
    dx_free(resp);
    return ok ? 0 : -1;
}
static int reg_write(struct rtask *t, int tid, int n, u64 v, int bytes)
{
    char pkt[64], resp[32];
    if (sel_thread(t, tid)) return -1;
    int l = dx_snprintf(pkt, sizeof pkt, "P%x=", n);
    hex8(pkt + l, v, bytes); pkt[l + 2 * bytes] = 0;
    if (g_cmd(t, pkt, resp, sizeof resp) < 2 || resp[0] != 'O') return -1;
    if (t->rc_ok && t->rc_tid == tid && n < 34) t->rc[n] = v;
    return 0;
}

/* the Darwin threads of the inferior: its dxrun's thread list, read through the stub (dxrun is one fixed-address image in every process) */
static void threads_load(struct rtask *t)
{
    u64 head = 0;
    if (mem_read(t, (u64)dx_threads_head, &head, 8)) return;
    for (int i = 0; i < t->nth; i++) t->th[i].live = 0;
    for (int k = 0; head && k < MAXTH; k++) {
        struct dx_thread th;
        if (mem_read(t, head, &th, sizeof th)) break;
        int i;
        for (i = 0; i < t->nth; i++) if (t->th[i].tid == th.tid) break;
        if (i == t->nth && t->nth < MAXTH) { memset(&t->th[i], 0, sizeof t->th[i]); t->th[i].tid = th.tid; t->nth++; }
        if (i < MAXTH) { t->th[i].live = 1; t->th[i].pthread = th.pthread; }
        head = (u64)th.next;
    }
}
static struct rth *th_by_port(struct rtask *t, u32 port)
{
    for (int i = 0; i < t->nth; i++) if (t->th[i].port == port) return &t->th[i];
    return NULL;
}
static u32 th_port(struct rtask *t, struct rth *h)
{
    int idx = ((int)(t - rts) + 1) * 256 + (int)(h - t->th); /* a thread's object: (task + 1) * 256 + slot; a task's: its index */
    if (!h->port || dx_kport_obj(h->port, 1) != idx) h->port = dx_kport_new(1, idx);
    return h->port;
}
static struct rth *th_by_tid(struct rtask *t, int tid)
{
    for (int i = 0; i < t->nth; i++) if (t->th[i].tid == tid) return &t->th[i];
    for (int i = 0; i < t->nth; i++) if (t->th[i].live) return &t->th[i];
    return NULL;
}

/* ---- regions: qemu's /proc/self/maps of the guest, through vFile ---- */
static void regions_load(struct rtask *t)
{
    if (t->rg) return;
    char pkt[160], *resp = dx_alloc(8192);
    const char *path = "/proc/self/maps";
    int l = dx_snprintf(pkt, sizeof pkt, "vFile:open:");
    for (const char *p = path; *p; p++) { hex8(pkt + l, (u8)*p, 1); l += 2; }
    dx_snprintf(pkt + l, sizeof pkt - l, ",0,0");
    int r = g_cmd(t, pkt, resp, 8192);
    if (r < 2 || resp[0] != 'F' || resp[1] == '-') { dx_free(resp); return; }
    int fd = (int)unhex_be(resp + 1, NULL);
    char *txt = dx_alloc(1 << 20); u64 tl = 0;
    for (;;) {
        dx_snprintf(pkt, sizeof pkt, "vFile:pread:%x,1000,%lx", fd, tl);
        r = g_cmd(t, pkt, resp, 8192);
        if (r < 2 || resp[0] != 'F') break;
        const char *e; u64 n = unhex_be(resp + 1, &e);
        if (resp[1] == '-' || !n || *e != ';') break;
        if (tl + n >= (1 << 20) - 1) break;
        memcpy(txt + tl, e + 1, n); tl += n;
    }
    txt[tl] = 0;
    dx_snprintf(pkt, sizeof pkt, "vFile:close:%x", fd); g_cmd(t, pkt, resp, 8192);
    int cap = 64; t->rg = dx_alloc(cap * sizeof *t->rg); t->nrg = 0;
    for (char *s = txt; *s; ) {
        const char *e; u64 lo = unhex_be(s, &e); u64 hi = *e == '-' ? unhex_be(e + 1, &e) : 0;
        u32 prot = 0; if (*e == ' ') { e++; prot = (e[0] == 'r' ? 1 : 0) | (e[1] == 'w' ? 2 : 0) | (e[2] == 'x' ? 4 : 0); }
        if (hi > lo) {
            if (t->nrg == cap) { cap *= 2; t->rg = dx_realloc(t->rg, cap * sizeof *t->rg); }
            /* the inferior's dxrun is not the Darwin program's: leave its image out */
            if (!(lo >= 0x500000000000ul && lo < 0x500100000000ul)) { t->rg[t->nrg].lo = lo; t->rg[t->nrg].hi = hi; t->rg[t->nrg].prot = prot; t->nrg++; }
        }
        while (*s && *s != '\n') s++;
        if (*s) s++;
    }
    dx_free(txt); dx_free(resp);
}

/* ---- running and stopping ---- */
static void bump(struct rtask *t) { __atomic_add_fetch(&t->seq, 1, __ATOMIC_SEQ_CST); dx_futex_wake(&t->seq, 0x7fffffff); }
static void stop_reset(struct rtask *t) { t->rc_ok = 0; if (t->rg) { dx_free(t->rg); t->rg = NULL; t->nrg = 0; } }

/* resume when nothing holds it: suspend count 0, no exception unanswered (t->gl held) */
static void maybe_run(struct rtask *t)
{
    if (t->state != 0 || t->susp > 0 || t->exc_out || !t->attached) return;
    char pkt[256]; int l = dx_snprintf(pkt, sizeof pkt, "vCont");
    int step = 0;
    for (int i = 0; i < t->nth; i++) {
        struct rth *h = &t->th[i];
        if (!h->live) continue;
        int ss = h->dbgset && (h->dbg[64] & 1); /* MDSCR_EL1.SS: debugserver's single step */
        if (ss && !step) {
            step = h->tid;
            if (h->sig) l += dx_snprintf(pkt + l, sizeof pkt - l, ";S%02x:%x", h->sig, h->tid);
            else l += dx_snprintf(pkt + l, sizeof pkt - l, ";s:%x", h->tid);
        } else if (h->sig) l += dx_snprintf(pkt + l, sizeof pkt - l, ";C%02x:%x", h->sig, h->tid);
        h->sig = 0;
    }
    l += dx_snprintf(pkt + l, sizeof pkt - l, ";c");
    t->stepping = step; t->entry = 0;
    stop_reset(t);
    t->state = 1; bump(t);
    g_send(t, pkt, (size_t)l);
}

static int darwin_sig(int s) { return s; } /* gdb's signal numbers are BSD's, as Darwin's (GDB_SIGNAL_*) */

/* a stop of the inferior (t->gl held): as XNU, an exception for its thread, unless it is the debugger's own interrupt */
static void on_stop(struct rtask *t, const char *p)
{
    int sig = (int)unhex_be(p + 1, NULL), tid = 0;
    const char *q = strchr(p, ';');
    for (const char *s = p + 3; s && *s; ) {
        if (!strncmp(s, "thread:", 7)) { const char *e = s + 7; if (*e == 'p') { while (*e && *e != '.') e++; if (*e) e++; } tid = (int)unhex_be(e, NULL); }
        s = strchr(s, ';'); if (s) s++;
    }
    (void)q;
    t->state = 0; stop_reset(t);
    /* the inferior's dxrun takes its own signals: a Darwin svc reaches it as a SIGTRAP at its trampoline (DXRUN_NOPATCH, the dxtrap
     * plugin), syscall user dispatch as SIGSYS, a thread dump as SIGPWR. qemu's stub reports every signal and has no QPassSignals, so
     * they go straight back to the thread */
    if ((sig == 5 || sig == 31 || sig == 32) && tid) {
        extern u32 dx_svc_tramp[2];
        u64 pc = 0;
        if (sig != 5 || (!regs_load(t, tid) && ((pc = t->rc[32]) == (u64)&dx_svc_tramp[0] || pc == (u64)&dx_svc_tramp[1]))) {
            char pkt[48]; int l = dx_snprintf(pkt, sizeof pkt, "vCont;C%02x:%x;c", sig, tid);
            t->rc_ok = 0; t->state = 1; t->stepping = 0; /* a step over a Darwin svc is lost: the thread runs on */
            g_send(t, pkt, (size_t)l);
            return;
        }
    }
    threads_load(t);
    if (!tid && t->nth) tid = t->th[0].tid;
    t->stop_tid = tid; t->stop_sig = sig;
    int stepped = t->stepping; t->stepping = 0;
    DX_TRACE(1, "dxrun: dbg pid %d stopped: signal %d thread %d%s\n", t->pid, sig, tid, stepped ? " (step)" : "");
    if (sig == 2 && t->intr > 0) { t->intr--; bump(t); if (t->susp == 0 && !t->exc_out) maybe_run(t); return; }
    int exc; u64 code[2]; int nc = 2;
    u64 pc = 0; u32 insn = 0;
    if (!regs_load(t, tid)) pc = t->rc[32];
    if (sig == 5) mem_read(t, pc, &insn, 4);
    if (sig == 5 && stepped && (insn & 0xffe0001fu) != 0xd4200000u) { exc = 6; code[0] = 1; code[1] = 0; t->esr = 0xcc000000ul | 0x22; t->far = 0; } /* EXC_BREAKPOINT, EXC_ARM_BREAKPOINT, 0: a software step */
    else if (sig == 5 && (insn & 0xffe0001fu) == 0xd4200000u) { exc = 6; code[0] = 1; code[1] = pc; t->esr = 0xf2000000ul | ((insn >> 5) & 0xffff); t->far = 0; } /* brk: EXC_BREAKPOINT, EXC_ARM_BREAKPOINT, pc */
    else { exc = 5; code[0] = 0x10003; code[1] = (u64)darwin_sig(sig); t->esr = 0; t->far = 0; } /* EXC_SOFTWARE, EXC_SOFT_SIGNAL */
    extern int dx_dbg_raise(struct rtask *t, int tid, int exc, u64 *code, int nc);
    if (dx_dbg_raise(t, tid, exc, code, nc)) maybe_run(t);
    bump(t);
}

/* send the exception (t->gl held); 0 when it is out, else it could not be sent (no exception port) */
int dx_dbg_raise(struct rtask *t, int tid, int exc, u64 *code, int nc)
{
    if (!t->excport || !(t->excmask & (1u << exc))) return -1;
    struct rth *h = th_by_tid(t, tid);
    if (!h) return -1;
    u32 thp = th_port(t, h);
    if (!t->xreply || dx_kport_obj(t->xreply, 2) != (int)(t - rts)) t->xreply = dx_kport_new(2, (int)(t - rts));
    u32 m[32]; int codes64 = (t->excbeh & 0x80000000u) != 0;
    m[0] = 0x80000000u | (17u << 8) | 18u; /* complex; local MOVE_SEND, remote MOVE_SEND_ONCE (the receiver's view) */
    m[2] = t->xreply; m[3] = t->excport; m[4] = 0; m[5] = codes64 ? 2405 : 2401;
    m[6] = 2;
    m[7] = thp; m[8] = 0; m[9] = (u32)MT_MOVE_SEND << 16;       /* port descriptor: name, pad, pad2 u16, disposition u8, type u8 (0) */
    m[10] = t->port; m[11] = 0; m[12] = (u32)MT_MOVE_SEND << 16;
    m[13] = 0; m[14] = 1;                                         /* NDR */
    m[15] = (u32)exc; m[16] = (u32)nc;
    int w = 17;
    for (int i = 0; i < nc; i++) { if (codes64) { m[w++] = (u32)code[i]; m[w++] = (u32)(code[i] >> 32); } else m[w++] = (u32)code[i]; }
    m[1] = (u32)w * 4;
    t->exc_out = 1;
    DX_TRACE(1, "dxrun: dbg pid %d exception %d codes 0x%lx 0x%lx thread 0x%x -> port 0x%x\n", t->pid, exc, code[0], nc > 1 ? code[1] : 0, thp, t->excport);
    if (dx_kmsg_send(t->excport, m, m[1])) { t->exc_out = 0; return -1; }
    return 0;
}

static int monitor(void *arg)
{
    struct rtask *t = arg;
    char *buf = dx_alloc(4096);
    for (;;) {
        int s = t->seq;
        if (t->state == 2) break;
        if (t->state != 1) { dx_futex_wait(&t->seq, s, NULL); continue; }
        int n = g_recv(t, buf, 4096); /* only this thread reads while the inferior runs */
        dx_lock(&t->gl);
        if (n < 0) { t->state = 2; if (!t->status) t->status = 0x7f00; bump(t); dx_unlock(&t->gl); break; }
        if (buf[0] == 'W') { t->state = 2; t->status = (int)(unhex_be(buf + 1, NULL) & 0xff) << 8; DX_TRACE(1, "dxrun: dbg pid %d exited %d\n", t->pid, t->status >> 8); bump(t); dx_unlock(&t->gl); break; }
        if (buf[0] == 'X') { t->state = 2; t->status = (int)(unhex_be(buf + 1, NULL) & 0x7f); bump(t); dx_unlock(&t->gl); break; }
        if (buf[0] == 'T' || buf[0] == 'S') on_stop(t, buf);
        dx_unlock(&t->gl);
    }
    dx_free(buf);
    lsys1(L_close, t->fd); t->fd = -1;
    lsys1(L_exit, 0);
    return 0;
}

static struct rtask *rt_of(int obj) { int i = obj >= 256 ? obj / 256 - 1 : obj; return i >= 0 && i < nrts ? &rts[i] : NULL; }

int dx_dbg_task_for_pid(int pid, u32 *name)
{
    extern int dx_cs_get_task_allow(int pid);
    if (!dx_cs_get_task_allow(pid)) return -1; /* 10.INIX-724: no get-task-allow: KERN_FAILURE, as the Mac's non-interactive session */
    dx_lock(&rtl);
    for (int i = 0; i < nrts; i++) if (rts[i].pid == pid && rts[i].state != 2) {
        struct rtask *t = &rts[i];
        if (dx_kport_obj(t->port, 0) == i) dx_port_addref(t->port); else t->port = dx_kport_new(0, i);
        *name = t->port; dx_unlock(&rtl); return 0;
    }
    if (nrts == MAXT) { dx_unlock(&rtl); return -1; }
    struct { u16 fam; char path[108]; } sa; memset(&sa, 0, sizeof sa); sa.fam = 1;
    if (dx_gdb_sock_pid(pid, sa.path, sizeof sa.path) < 0) { dx_unlock(&rtl); return -1; } /* 10.INIX-902 */
    int fd = (int)lsys3(L_socket, 1, 1 | L_O_CLOEXEC, 0);
    if (fd < 0) { dx_unlock(&rtl); return -1; }
    if (lsys3(L_connect, fd, &sa, sizeof sa) < 0) { lsys1(L_close, fd); dx_unlock(&rtl); return -1; }
    lsys3(L_unlinkat, L_AT_FDCWD, sa.path, 0); /* the stub takes one connection: its name has served */
    struct rtask *t = &rts[nrts]; memset(t, 0, sizeof *t);
    t->pid = pid; t->fd = fd;
    char *resp = dx_alloc(4096);
    /* the stub waits before the first instruction; run to the entry stop (DXRUN_GDBSTOP) */
    g_write(fd, "+", 1);
    int ok = 1;
    ok = ok && g_cmd(t, "?", resp, 4096) > 0;
    ok = ok && g_cmd(t, "vCont;c", resp, 4096) > 0 && (resp[0] == 'T' || resp[0] == 'S');
    struct dx_dbginfo di; memset(&di, 0, sizeof di);
    ok = ok && !mem_read(t, (u64)&dx_dbginfo, &di, sizeof di) && di.magic == DBG_MAGIC && di.at_entry;
    dx_free(resp);
    if (!ok) { DX_TRACE(1, "dxrun: dbg pid %d: no entry stop\n", pid); lsys1(L_close, fd); dx_unlock(&rtl); return -1; }
    t->entry = 1; t->susp = 1; /* START_SUSPENDED */
    t->tpidr_reg = -1;
    {   /* the stub's register numbering depends on the CPU's features: look the thread pointer up */
        char *x = dx_alloc(8192);
        int r = g_cmd(t, "qXfer:features:read:tls-registers.xml:0,1fff", x, 8192);
        char *p = r > 0 ? find(x, "name=\"tpidr\"") : NULL;
        if (p && (p = find(p, "regnum=\""))) t->tpidr_reg = (int)dx_atol(p + 8);
        dx_free(x);
    }
    threads_load(t);
    t->port = dx_kport_new(0, nrts);
    nrts++;
    u64 stk = (u64)lsys6(L_mmap, 0, 0x10000, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
    dx_clone(L_CLONE_VM | L_CLONE_FS | L_CLONE_FILES | L_CLONE_SIGHAND | L_CLONE_THREAD | L_CLONE_SYSVSEM, (void *)(stk + 0x10000), 0, 0, 0, monitor, t);
    DX_TRACE(1, "dxrun: dbg task port 0x%x for pid %d (entry pc 0x%lx sp 0x%lx, %d threads, tpidr register %d)\n", t->port, pid, di.pc, di.sp, t->nth, t->tpidr_reg);
    *name = t->port;
    dx_unlock(&rtl);
    return 0;
}

static struct rtask *rt_pid(int pid) { for (int i = 0; i < nrts; i++) if (rts[i].pid == pid) return &rts[i]; return NULL; }

/* stop a running inferior and wait for it (t->gl held; released while waiting) */
static void stop_now(struct rtask *t)
{
    while (t->state == 1) {
        int s = t->seq;
        t->intr++;
        lsys2(L_kill, t->pid, 2 /* SIGINT: the stub reports it and the inferior does not see it */);
        dx_unlock(&t->gl);
        while (t->seq == s) dx_futex_wait(&t->seq, s, NULL);
        dx_lock(&t->gl);
    }
}

/* ptrace (bsd/kern/mach_process.c) for a process this dxrun holds the task port of; -ESRCH (returned as is) when it is not one */
long dx_dbg_ptrace(int req, int pid, u64 addr, int data)
{
    struct rtask *t = rt_pid(pid);
    if (!t) return req == 31 /* PT_DENY_ATTACH */ ? 0 : -3;
    dx_lock(&t->gl);
    long r = 0;
    switch (req) {
    case 14: /* PT_ATTACHEXC: SIGSTOP; a stopped task is resumed to take it (it is at the entry stop: no instruction runs) */
        t->attached = 1;
        if (t->susp > 0) t->susp--;
        if (t->state == 1) stop_now(t);
        if (t->state == 0) { u64 code[2] = { 0x10003, 17 }; if (dx_dbg_raise(t, t->nth ? t->th[0].tid : 0, 5, code, 2)) maybe_run(t); }
        break;
    case 13: { /* PT_THUPDATE: thread port, signal */
        struct rth *h = th_by_port(t, (u32)addr);
        if (!h) { r = -3; break; }
        if ((unsigned)data >= 32) { r = -22; break; }
        h->sig = data;
        break;
    }
    case 8: /* PT_KILL */
        lsys2(L_kill, pid, 9); break;
    case 11: /* PT_DETACH: the stub lets it run on its own */
        if (t->state == 1) stop_now(t);
        if (t->state == 0) { char resp[32]; g_cmd(t, "D", resp, sizeof resp); }
        t->attached = 0; break;
    case 7: /* PT_CONTINUE */
        break;
    default: r = -22;
    }
    dx_unlock(&t->gl);
    return r;
}

/* wait4 of a pid held here: its exit status from the stub; 1 = handled (*st, *ret set), 0 = not one of ours */
int dx_dbg_wait(int pid, int opts, int *st, long *ret)
{
    struct rtask *t = rt_pid(pid);
    if (!t) return 0;
    for (;;) {
        int s = t->seq;
        if (t->state == 2) { *st = t->status; *ret = pid; return 1; }
        if (opts & 1 /* WNOHANG */) { *ret = 0; return 1; }
        dx_futex_wait(&t->seq, s, NULL);
    }
}
int dx_dbg_exit_status(int pid, int *st) { struct rtask *t = rt_pid(pid); if (!t || t->state != 2) return 0; *st = t->status; return 1; }

/* ---- the MIG server ---- */
static void reply_rc(u32 reply, u32 id, int rc) { u32 b[3] = { 0, 1, (u32)rc }; dx_reply_simple(reply, id, b, 3); }

static void put_region(struct rtask *t, u64 addr, u32 *o, int recurse, u32 cnt, u32 reply, u32 id)
{
    regions_load(t);
    struct region *best = NULL;
    for (int i = 0; i < t->nrg; i++) if (t->rg[i].hi > addr && (!best || t->rg[i].lo < best->lo)) best = &t->rg[i];
    if (!best) { reply_rc(reply, id, KERN_INVALID_ADDRESS); return; }
    /* adjacent mappings of the same protection are one region */
    u64 lo = best->lo, hi = best->hi; u32 prot = best->prot;
    for (int again = 1; again; ) { again = 0; for (int i = 0; i < t->nrg; i++) if (t->rg[i].lo == hi && t->rg[i].prot == prot) { hi = t->rg[i].hi; again = 1; } }
    if (recurse) { /* NDR rc address size nesting_depth infoCnt info[] */
        u32 n = cnt < 19 ? cnt : 19;
        o[0] = 0; o[1] = 1; o[2] = 0; *(u64 *)(o + 3) = lo; *(u64 *)(o + 5) = hi - lo; o[7] = 0; o[8] = n;
        u32 *in = o + 9; memset(in, 0, 19 * 4);
        in[0] = prot; in[1] = 7; in[2] = 1; in[10] = 1; in[12] = 1 << 8; /* share_mode SM_COW */
        dx_reply_simple(reply, id, o, 9 + n);
    } else { /* complex: object_name; NDR address size infoCnt info[] (VM_REGION_BASIC_INFO_64) */
        u32 m[64]; memset(m, 0, sizeof m);
        u32 n = cnt < 9 ? cnt : 9;
        m[0] = 0x80000000u; m[6] = 1; m[7] = 0; m[8] = 0; m[9] = (u32)MT_MOVE_SEND << 16;
        m[10] = 0; m[11] = 1; *(u64 *)(m + 12) = lo; *(u64 *)(m + 14) = hi - lo; m[16] = n;
        m[17] = prot; m[18] = 7; m[19] = 1;
        dx_reply_raw(reply, id, m, (17 + n) * 4);
    }
}

static int task_server(struct rtask *t, u32 *req, u32 size, u32 reply)
{
    u32 id = req[5], *a = req + 8, out[600];
    out[0] = 0; out[1] = 1; out[2] = 0;
    if (t->state == 2 && id != 3401) return MACH_SEND_INVALID_DEST; /* the task is gone: its port is dead */
    switch (id) {
    case 3402: { /* task_threads */
        if (t->state == 1) stop_now(t), t->susp++, t->susp--; /* a list of a running task: take it at a stop */
        threads_load(t);
        u32 names[MAXTH]; u32 n = 0;
        for (int i = 0; i < t->nth; i++) if (t->th[i].live) names[n++] = th_port(t, &t->th[i]);
        if (t->state == 0) maybe_run(t);
        dx_reply_ool_ports(reply, id, names, n);
        return 0;
    }
    case 3405: { /* task_info(flavor, count) */
        u32 fl = a[0], cnt = a[1], *o = out + 4, n = 0;
        memset(o, 0, 200 * 4);
        if (fl == 5 || fl == 18) { dx_task_basic64(t->pid, o); o[0] = (u32)t->susp; n = 10; } /* TASK_BASIC_INFO_64 (10.INIX-850: /proc) */
        else if (fl == 4) { o[0] = (u32)t->susp; o[1] = 0x40000000; o[2] = 16 << 20; n = 8; }                      /* TASK_BASIC_INFO_32 */
        else if (fl == 20) { *(u64 *)o = 0x400000000ul; *(u64 *)(o + 2) = 16ul << 20; *(u64 *)(o + 4) = 16ul << 20; o[11] = (u32)t->susp; n = 12; } /* MACH_TASK_BASIC_INFO */
        else if (fl == 17) { /* TASK_DYLD_INFO */
            struct dx_dbginfo di; memset(&di, 0, sizeof di);
            if (t->state == 0) mem_read(t, (u64)&dx_dbginfo, &di, sizeof di);
            *(u64 *)o = di.aii; *(u64 *)(o + 2) = di.aiis; o[4] = 1; n = 5;
        } else if (fl == 22) { o[3] = 16384; n = cnt < 200 ? cnt : 200; }                                             /* TASK_VM_INFO: page_size */
        else if (fl == 3) n = 4; else if (fl == 2) n = 8;
        else if (fl == 15) { o[5] = (u32)t->pid; n = 8; } /* TASK_AUDIT_TOKEN: val[5] is the pid */
        else { DX_TRACE(1, "dxrun: dbg task_info flavor %u not served\n", fl); reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        if (n > cnt) n = cnt;
        out[3] = n; dx_reply_simple(reply, id, out, 4 + n);
        return 0;
    }
    case 3407: case 3436: /* task_suspend, task_suspend2 */
        t->susp++;
        if (t->state == 1) stop_now(t);
        if (id == 3436) { /* a suspension token: a send right; resume2 takes it back */
            u32 tok = dx_kport_new(0, (int)(t - rts));
            u32 m[16]; memset(m, 0, sizeof m); m[0] = 0x80000000u; m[6] = 1; m[7] = tok; m[9] = (u32)MT_MOVE_SEND << 16;
            dx_reply_raw(reply, id, m, 40); return 0;
        }
        reply_rc(reply, id, KERN_SUCCESS); return 0;
    case 3408: case 3437: /* task_resume, task_resume2 */
        if (t->susp <= 0) { reply_rc(reply, id, KERN_FAILURE); return 0; }
        t->susp--;
        reply_rc(reply, id, KERN_SUCCESS);
        maybe_run(t);
        return 0;
    case 3409: { u32 m[16]; memset(m, 0, sizeof m); m[0] = 0x80000000u; m[6] = 1; m[9] = (u32)MT_MOVE_SEND << 16; dx_reply_raw(reply, id, m, 40); return 0; } /* task_get_special_port: none */
    case 3413: case 3415: { /* task_set_exception_ports / task_swap_exception_ports(new_port desc; NDR, mask, behavior, flavor) */
        if (!(req[0] & 0x80000000u) || req[6] < 1) { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        u32 nm = req[7], disp = (req[9] >> 16) & 0xff, *m = req + 7 + 3 * req[6] + 2;
        u32 mask = m[0], beh = m[1], flv = m[2];
        if (nm && nm != ~0u) dx_port_take(nm, disp);
        u32 old = t->excport, oldmask = t->excmask, oldbeh = t->excbeh, oldflv = t->excflavor;
        if (mask) { t->excport = nm; t->excmask = mask; t->excbeh = beh; t->excflavor = flv; }
        if (id == 3413) { if (old && old != nm) dx_port_release(old); reply_rc(reply, id, KERN_SUCCESS); return 0; }
        /* swap: the old handler (one entry) */
        u32 r[160]; memset(r, 0, sizeof r);
        r[0] = 0x80000000u; r[6] = 32;
        for (int i = 0; i < 32; i++) r[7 + 3 * i + 2] = (u32)MT_MOVE_SEND << 16;
        int k = 7 + 96;
        r[k] = 0; r[k + 1] = 1; r[k + 2] = old ? 1 : 0;
        if (old) { r[7] = old; r[k + 3] = oldmask; r[k + 4] = oldbeh; r[k + 5] = oldflv; }
        dx_reply_raw(reply, id, r, (u32)(k + 3 + (old ? 3 : 0)) * 4);
        return 0;
    }
    case 3414: { /* task_get_exception_ports(mask): masks[], handlers[] (32 port descriptors), behaviors[], flavors[]; MIG packs them by masksCnt */
        u32 mask = a[0];
        u32 r[160]; memset(r, 0, sizeof r);
        r[0] = 0x80000000u; r[6] = 32;
        for (int i = 0; i < 32; i++) r[7 + 3 * i + 2] = (u32)MT_MOVE_SEND << 16;
        int k = 7 + 96, have = t->excport && (t->excmask & mask);
        r[k] = 0; r[k + 1] = 1; r[k + 2] = have ? 1 : 0;
        if (have) { r[7] = t->excport; dx_port_addref(t->excport); r[k + 3] = t->excmask & mask; r[k + 4] = t->excbeh; r[k + 5] = t->excflavor; }
        dx_reply_raw(reply, id, r, (u32)(k + 3 + (have ? 3 : 0)) * 4);
        return 0;
    }
    case 3421: { u32 cnt = a[1] > 16 ? 16 : a[1]; out[3] = cnt; memset(out + 4, 0, cnt * 4); out[4 + cnt] = 0; dx_reply_simple(reply, id, out, 5 + cnt); return 0; } /* task_policy_get */
    case 3452: out[3] = 0; dx_reply_simple(reply, id, out, 4); return 0; /* task_get_exc_guard_behavior */
    case 4804: { /* mach_vm_read(address, size) -> OOL data */
        u64 ad = *(u64 *)a, sz = *(u64 *)(a + 2);
        if (t->state == 1) { reply_rc(reply, id, KERN_FAILURE); return 0; }
        u64 buf = sz ? (u64)lsys6(L_mmap, 0, (sz + 0xfff) & ~0xffful, /* the reader vm_deallocates it (4 KiB host pages) */ PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0) : 0;
        if (sz && mem_read(t, ad, (void *)buf, sz)) { lsys2(L_munmap, buf, (sz + 0xfff) & ~0xffful); reply_rc(reply, id, KERN_INVALID_ADDRESS); return 0; }
        u32 m[16]; memset(m, 0, sizeof m);
        m[0] = 0x80000000u; m[6] = 1; *(u64 *)(m + 7) = buf; m[9] = (1u << 8) | (1u << 24); m[10] = (u32)sz; /* OOL: copy VIRTUAL, type 1 */
        m[11] = 0; m[12] = 1; m[13] = (u32)sz;
        dx_reply_raw(reply, id, m, 56);
        return 0;
    }
    case 4808: { /* mach_vm_read_overwrite(address, size, data) -> outsize */
        u64 ad = *(u64 *)a, sz = *(u64 *)(a + 2), dst = *(u64 *)(a + 4);
        if (t->state == 1 || mem_read(t, ad, (void *)dst, sz)) { reply_rc(reply, id, KERN_INVALID_ADDRESS); return 0; }
        *(u64 *)(out + 3) = sz; dx_reply_simple(reply, id, out, 5); return 0;
    }
    case 4806: { /* mach_vm_write(data desc; NDR, address, dataCnt) */
        if (!(req[0] & 0x80000000u) || req[6] != 1) { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        u64 src = *(u64 *)(req + 7); u32 n = req[10]; u32 *m = req + 11 + 2; u64 ad = *(u64 *)m;
        int kr = t->state == 1 || mem_write(t, ad, (void *)src, n) ? KERN_INVALID_ADDRESS : KERN_SUCCESS;
        DX_TRACE(2, "dxrun: dbg mach_vm_write 0x%lx n %u data 0x%lx [%08x] -> %d\n", ad, n, src, n >= 4 ? *(u32 *)src : 0, kr);
        if (!kr) stop_reset(t);
        reply_rc(reply, id, kr); return 0;
    }
    case 4802: case 4803: case 4801: case 4810: case 4809: reply_rc(reply, id, KERN_SUCCESS); return 0; /* protect (the stub writes through it), inherit, deallocate, behavior, msync */
    case 4815: put_region(t, *(u64 *)a, out, 1, a[3], reply, id); return 0; /* mach_vm_region_recurse(address, depth, infoCnt) */
    case 4816: put_region(t, *(u64 *)a, out, 0, a[3], reply, id); return 0; /* mach_vm_region(address, flavor, infoCnt) */
    case 4800: case 4811: case 4813: reply_rc(reply, id, 3 /* KERN_NO_SPACE */); return 0;
    case 4820: reply_rc(reply, id, KERN_FAILURE); return 0; /* mach_vm_page_range_query: no dirty-page information */
    case 4812: out[3] = a[5]; dx_reply_simple(reply, id, out, 4); return 0; /* mach_vm_machine_attribute(address, size, attribute, value): MATTR_CACHE flushes; qemu drops stale code with the write */
    }
    DX_TRACE(1, "dxrun: dbg MIG %u on task port of pid %d not served\n", id, t->pid);
    reply_rc(reply, id, MIG_BAD_ID);
    return 0;
}

#define FL_THREAD64 6
#define FL_EXC64 7
#define FL_DEBUG64 15
#define FL_NEON64 17
#define FL_UNIFIED 1

static int thread_state(struct rtask *t, struct rth *h, u32 fl, u32 *o, u32 *cnt)
{
    if (fl == FL_UNIFIED) { o[0] = FL_THREAD64; o[1] = 68; u32 c = 68; int r = thread_state(t, h, FL_THREAD64, o + 2, &c); *cnt = 70; return r; }
    if (fl == FL_THREAD64) {
        if (*cnt < 68) return KERN_INVALID_ARGUMENT;
        u64 *x = (u64 *)o;
        memset(o, 0, 68 * 4);
        if (t->entry) { x[31] = 0; }
        if (t->entry && h == &t->th[0]) { /* the suspended task at dyld's entry: what XNU's thread_setentrypoint left */
            struct dx_dbginfo di; mem_read(t, (u64)&dx_dbginfo, &di, sizeof di);
            x[31] = di.sp; x[32] = di.pc; o[66] = 0; o[67] = 1;
        } else {
            if (regs_load(t, h->tid)) return KERN_FAILURE;
            for (int i = 0; i < 31; i++) x[i] = t->rc[i];
            x[31] = t->rc[31]; x[32] = t->rc[32]; o[66] = (u32)t->rc[33];
            o[67] = 1; /* __DARWIN_ARM_THREAD_STATE64_FLAGS_NO_PTRAUTH */
        }
        *cnt = 68; return 0;
    }
    if (fl == FL_EXC64) { if (*cnt < 4) return KERN_INVALID_ARGUMENT; memset(o, 0, 16); if (h->tid == t->stop_tid) { *(u64 *)o = t->far; o[2] = (u32)t->esr; } *cnt = 4; return 0; }
    if (fl == FL_DEBUG64) { if (*cnt < 130) return KERN_INVALID_ARGUMENT; memcpy(o, h->dbg, 130 * 4); *cnt = 130; return 0; }
    if (fl == FL_NEON64) {
        if (*cnt < 130) return KERN_INVALID_ARGUMENT;
        memset(o, 0, 130 * 4);
        if (!t->entry || h != &t->th[0]) {
            if (sel_thread(t, h->tid)) return KERN_FAILURE;
            char pkt[16], *resp = dx_alloc(600);
            for (int i = 0; i < 34; i++) {
                dx_snprintf(pkt, sizeof pkt, "p%x", 34 + i);
                int r = g_cmd(t, pkt, resp, 600);
                if (i < 32) { if (r >= 32) { *(u64 *)(o + 4 * i) = unhex_le(resp, 8); *(u64 *)(o + 4 * i + 2) = unhex_le(resp + 16, 8); } }
                else if (r >= 8) o[128 + i - 32] = (u32)unhex_le(resp, 4);
            }
            dx_free(resp);
        }
        *cnt = 130; return 0;
    }
    return KERN_INVALID_ARGUMENT;
}

static int thread_set(struct rtask *t, struct rth *h, u32 fl, u32 *s, u32 cnt)
{
    if (fl == FL_UNIFIED) { if (cnt < 2) return KERN_INVALID_ARGUMENT; return thread_set(t, h, s[0], s + 2, s[1]); }
    if (fl == FL_THREAD64) {
        if (cnt < 68) return KERN_INVALID_ARGUMENT;
        if (t->entry && h == &t->th[0]) return 0; /* nothing of it runs before dyld: the entry state stays */
        u64 *x = (u64 *)s;
        if (regs_load(t, h->tid)) return KERN_FAILURE;
        for (int i = 0; i < 33; i++) if (x[i] != t->rc[i] && reg_write(t, h->tid, i, x[i], 8)) return KERN_FAILURE;
        if (s[66] != (u32)t->rc[33] && reg_write(t, h->tid, 33, s[66], 4)) return KERN_FAILURE;
        return 0;
    }
    if (fl == FL_DEBUG64) { if (cnt < 130) return KERN_INVALID_ARGUMENT; memcpy(h->dbg, s, 130 * 4); h->dbgset = 1; return 0; }
    if (fl == FL_EXC64) return 0;
    if (fl == FL_NEON64) {
        if (cnt < 130) return KERN_INVALID_ARGUMENT;
        if (t->entry && h == &t->th[0]) return 0;
        if (sel_thread(t, h->tid)) return KERN_FAILURE;
        char pkt[80], resp[32];
        for (int i = 0; i < 34; i++) {
            int l = dx_snprintf(pkt, sizeof pkt, "P%x=", 34 + i);
            if (i < 32) { hex8(pkt + l, *(u64 *)(s + 4 * i), 8); hex8(pkt + l + 16, *(u64 *)(s + 4 * i + 2), 8); pkt[l + 32] = 0; }
            else { hex8(pkt + l, s[128 + i - 32], 4); pkt[l + 8] = 0; }
            g_cmd(t, pkt, resp, sizeof resp);
        }
        return 0;
    }
    return KERN_INVALID_ARGUMENT;
}

static int thread_server(struct rtask *t, struct rth *h, u32 *req, u32 size, u32 reply)
{
    u32 id = req[5], *a = req + 8, out[600];
    out[0] = 0; out[1] = 1; out[2] = 0;
    if (t->state == 2) return MACH_SEND_INVALID_DEST;
    switch (id) {
    case 3603: { /* thread_get_state(flavor, count) */
        if (t->state == 1) { reply_rc(reply, id, KERN_FAILURE); return 0; }
        u32 cnt = a[1] > 520 ? 520 : a[1];
        int kr = thread_state(t, h, a[0], out + 4, &cnt);
        if (kr) { reply_rc(reply, id, kr); return 0; }
        out[3] = cnt; dx_reply_simple(reply, id, out, 4 + cnt); return 0;
    }
    case 3604: { /* thread_set_state(flavor, count, state) */
        if (t->state == 1) { reply_rc(reply, id, KERN_FAILURE); return 0; }
        reply_rc(reply, id, thread_set(t, h, a[0], a + 2, a[1])); return 0;
    }
    case 3605: h->susp++; reply_rc(reply, id, KERN_SUCCESS); return 0;               /* thread_suspend */
    case 3606: if (h->susp > 0) h->susp--; reply_rc(reply, id, KERN_SUCCESS); return 0; /* thread_resume */
    case 3607: case 3608: case 3613: case 3616: case 3617: reply_rc(reply, id, KERN_SUCCESS); return 0; /* abort, abort_safely, exception ports, policy */
    case 3612: { /* thread_info(flavor, count) */
        u32 fl = a[0], cnt = a[1], *o = out + 4, n;
        memset(o, 0, 40 * 4);
        if (fl == 3) { o[5] = 1; o[6] = t->state == 1 ? 1 : 2; o[8] = (u32)(h->susp + t->susp); n = 10; } /* THREAD_BASIC_INFO: policy TS, run state, suspend_count */
        else if (fl == 4) { /* THREAD_IDENTIFIER_INFO: thread_id, thread_handle (TSD base), dispatch_qaddr (osfmk/kern/thread.c thread_dispatchqaddr) */
            u64 dq = 0, hd = 0;
            if (t->state == 0 && !t->entry && t->tpidr_reg >= 0 && !sel_thread(t, h->tid)) {
                char pkt[16], resp[64]; dx_snprintf(pkt, sizeof pkt, "p%x", t->tpidr_reg);
                if (g_cmd(t, pkt, resp, sizeof resp) >= 16) hd = unhex_le(resp, 8);
                mem_read(t, (u64)&dx_dqoff, &dq, 8);
            }
        *(u64 *)o = (u64)h->tid; *(u64 *)(o + 2) = hd; *(u64 *)(o + 4) = hd && dq ? hd + dq : 0; n = 6;
        } else if (fl == 5) { o[4] = 1; o[5] = t->state == 1 ? 1 : 2; o[8] = 31; o[9] = 31; o[10] = 63; n = 28; } /* THREAD_EXTENDED_INFO */
        else { reply_rc(reply, id, KERN_INVALID_ARGUMENT); return 0; }
        if (n > cnt) n = cnt;
        out[3] = n; dx_reply_simple(reply, id, out, 4 + n); return 0;
    }
    case 3614: { u32 r[160]; memset(r, 0, sizeof r); r[0] = 0x80000000u; r[6] = 32; for (int i = 0; i < 32; i++) r[7 + 3 * i + 2] = (u32)MT_MOVE_SEND << 16; r[103] = 0; r[104] = 1; r[105] = 0; dx_reply_raw(reply, id, r, 106 * 4); return 0; }
    case 3618: { u32 cnt = a[1] > 16 ? 16 : a[1]; out[3] = cnt; memset(out + 4, 0, cnt * 4); out[4 + cnt] = 0; dx_reply_simple(reply, id, out, 5 + cnt); return 0; }
    }
    DX_TRACE(1, "dxrun: dbg MIG %u on a thread port of pid %d not served\n", id, t->pid);
    reply_rc(reply, id, MIG_BAD_ID);
    return 0;
}

int dx_dbg_server(int kind, int obj, u32 dest, u32 *req, u32 size, u32 reply)
{
    (void)dest;
    struct rtask *t = rt_of(obj);
    if (!t) return MACH_SEND_INVALID_DEST;
    DX_TRACE(1, "dxrun: dbg MIG %u on %s port 0x%x (pid %d)\n", req[5], kind == 0 ? "task" : kind == 1 ? "thread" : "exception reply", dest, t->pid);
    if (kind == 2) { /* the answer to an exception (exc_server's reply, id + 100): the thread may run once the task is not suspended */
        dx_lock(&t->gl);
        t->exc_out = 0;
        maybe_run(t);
        dx_unlock(&t->gl);
        return 0;
    }
    dx_lock(&t->gl);
    int r;
    if (kind == 0) r = task_server(t, req, size, reply);
    else { struct rth *h = obj % 256 < t->nth ? &t->th[obj % 256] : NULL; r = h ? thread_server(t, h, req, size, reply) : (reply_rc(reply, req[5], KERN_INVALID_ARGUMENT), 0); }
    dx_unlock(&t->gl);
    return r;
}

/* ---- for the rest of dxrun: a task port of another process as a memory source (mach_vm_remap from it) and its pid ---- */
int dx_dbg_pid(u32 task)
{
    int o = dx_kport_obj(task, 0);
    struct rtask *t = o >= 0 ? rt_of(o) : NULL;
    return t ? t->pid : 0;
}
/* copy n bytes at addr of the task behind the port into buf: 0, or -1 (not such a port, or the memory is not there) */
int dx_dbg_read(u32 task, u64 addr, void *buf, u64 n)
{
    int o = dx_kport_obj(task, 0);
    struct rtask *t = o >= 0 ? rt_of(o) : NULL;
    if (!t) return -1;
    dx_lock(&t->gl);
    int r = -1;
    if (t->state != 2) {
        int was = t->state == 1;
        if (was) { t->susp++; stop_now(t); t->susp--; }
        if (t->state == 0) r = mem_read(t, addr, buf, n);
        if (was) maybe_run(t);
    }
    dx_unlock(&t->gl);
    return r;
}
