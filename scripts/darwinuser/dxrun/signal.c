/* Darwin signals on Linux: numbering, sigaction with the user trampoline (_sigtramp), sigreturn, and a crash
 * report for faults no Darwin handler takes. */
#include "dx.h"
#include "ldra.h"

extern void dx_sigrestorer(void);

static const u8 d2l[32] = { 0, 1, 2, 3, 4, 5, 6, 0 /* EMT */, 8, 9, 7, 11, 31, 13, 14, 15, 23, 19, 20, 18, 17, 21, 22, 29, 24, 25, 26, 27, 28, 0 /* INFO */, 10, 12 };
int dx_sig_to_linux(int s) { return s > 0 && s < 32 ? d2l[s] : 0; }
int dx_sig_from_linux(int s) { for (int i = 1; i < 32; i++) if (d2l[i] == s) return i; return 0; }

static u64 mask_to_linux(u32 m)
{
    u64 r = 0;
    for (int i = 1; i < 32; i++) if (m & (1u << (i - 1))) { int l = d2l[i]; if (l) r |= 1ul << (l - 1); }
    r &= ~((1ul << (L_SIGTRAP - 1)) | (1ul << 10) | (1ul << 6) | (1ul << 3) | (1ul << 7)); /* never block TRAP SEGV BUS ILL FPE */
    if (dx.nopatch == 2) r &= ~(1ul << (L_SIGSYS - 1)); /* 10.INIX-701: nor SIGSYS, the Darwin system call entry under syscall user dispatch */
    return r;
}
static u32 mask_from_linux(u64 m)
{
    u32 r = 0;
    for (int i = 1; i < 32; i++) { int l = d2l[i]; if (l && (m & (1ul << (l - 1)))) r |= 1u << (i - 1); }
    return r;
}

struct dsig { u64 handler, tramp; u32 mask; int flags; };
static struct dsig dsigs[32];
static void sig_entry(int sig, struct l_siginfo *si, void *ucv);

#define D_SA_ONSTACK 1
#define D_SA_RESTART 2
#define D_SA_RESETHAND 4
#define D_SA_NOCLDSTOP 8
#define D_SA_NODEFER 0x10
#define D_SA_SIGINFO 0x40

long dx_sigaction(u64 *a)
{
    int sig = (int)a[0];
    u64 nsa = a[1], osa = a[2];
    if (sig <= 0 || sig >= 32) return -22;
    if (osa) {
        u64 *o = (u64 *)osa;
        o[0] = dsigs[sig].handler;
        ((u32 *)o)[2] = dsigs[sig].mask;
        ((i32 *)o)[3] = dsigs[sig].flags;
    }
    if (!nsa) return 0;
    if (sig == 9 || sig == 17) return -22;
    u64 *n = (u64 *)nsa;
    dsigs[sig].handler = n[0];
    dsigs[sig].tramp = n[1];
    dsigs[sig].mask = ((u32 *)n)[4];
    dsigs[sig].flags = ((i32 *)n)[5];
    int l = dx_sig_to_linux(sig);
    if (!l) return 0;
    if (l == L_SIGTRAP || l == 11 || l == 7 || l == 4 || l == 8) return 0; /* dxrun keeps these; dx_genuine_trap forwards */
    if (l == L_SIGSYS && dx.nopatch == 2) return 0; /* 10.INIX-701: dxrun's system call entry under syscall user dispatch */
    struct l_sigaction ls = { 0 };
    if (n[0] == 0) ls.handler = (void *)0;
    else if (n[0] == 1) ls.handler = (void *)1;
    else {
        ls.handler = (void *)sig_entry;
        ls.flags = L_SA_SIGINFO | L_SA_ONSTACK | L_SA_RESTORER;
        /* 10.INIX-831: never L_SA_RESTART. A host wait in a Darwin call must end so the call can stop; dxrun restarts the Darwin call
         * itself (sys_call) when the handler asked for SA_RESTART and the call is one XNU restarts. */
        if (dsigs[sig].flags & D_SA_NODEFER) ls.flags |= L_SA_NODEFER;
        if (dsigs[sig].flags & D_SA_RESETHAND) ls.flags |= L_SA_RESETHAND;
        ls.mask = mask_to_linux(dsigs[sig].mask);
    }
    if (l == 17 && (dsigs[sig].flags & D_SA_NOCLDSTOP)) ls.flags |= 1;
    ls.restorer = (void *)dx_sigrestorer;
    long r = lsys4(L_rt_sigaction, l, &ls, 0, 8);
    return r < 0 ? -dx_errno(r) : 0;
}

/* 10.INIX-831: a Darwin call runs in dxrun's trap handler, and its rt_sigreturn restores the mask saved in the frame. So a mask change
 * (sigprocmask, pthread_sigmask) is made in that frame (FM) too, or it would end with the call: pthread_sigmask never blocked anything.
 * Linux signals that Darwin cannot name keep their bit. */
long dx_sigprocmask_frame(u64 *fm, int how, u64 set, u64 oset)
{
    u64 old = *fm;
    long r = dx_sigprocmask(how, set, 0);
    if (r) return r;
    if (set) {
        u64 l = mask_to_linux(*(u32 *)set), all = mask_to_linux(0xffffffffu);
        *fm = how == 1 ? old | l : how == 2 ? old & ~l : (old & ~all) | l;
    }
    if (oset) *(u32 *)oset = mask_from_linux(old);
    return 0;
}

/* 10.INIX-831: sigpending(2), the signals blocked and pending for this thread or the process (XNU: both) */
long dx_sigpending(u64 out)
{
    u64 l = 0;
    long r = lsys2(L_rt_sigpending, &l, 8);
    if (r < 0) return -dx_errno(r);
    *(u32 *)out = mask_from_linux(l);
    return 0;
}

long dx_sigwait(u64 set, u64 out)
{
    if (!set || !out) return -14;
    u64 mask = mask_to_linux(*(u32 *)set);
    if (!mask) return -22;
    long sig = wsys4(L_rt_sigtimedwait, &mask, 0, 0, 8);
    if (sig < 0) return -dx_errno(sig);
    *(i32 *)out = dx_sig_from_linux((int)sig);
    return 0;
}

int dx_sig_caught(int d) { return d > 0 && d < 32 && dsigs[d].handler > 1; }

long dx_sigprocmask(int how, u64 set, u64 oset)
{
    u64 lset = 0, lold = 0;
    int lhow = how == 1 ? 0 : how == 2 ? 1 : how == 3 ? 2 : -1;
    if (set && lhow < 0) return -22;
    if (set) lset = mask_to_linux(*(u32 *)set);
    long r = lsys4(L_rt_sigprocmask, lhow < 0 ? 0 : lhow, set ? &lset : NULL, &lold, 8);
    if (r < 0) return -dx_errno(r);
    if (oset) *(u32 *)oset = mask_from_linux(lold);
    return 0;
}

/* Darwin arm64 user context layouts */
struct d_mctx {
    u64 far; u32 esr, exception;
    u64 x[29], fp, lr, sp, pc; u32 cpsr, flags;
    u8 q[32][16]; u32 fpsr, fpcr; u64 pad;
};
struct d_uctx { i32 onstack; u32 sigmask; u64 ss_sp, ss_size; i32 ss_flags, pad; u64 link, mcsize, mctx; };
struct d_siginfo { i32 signo, err, code, pid; u32 uid; i32 status; u64 addr, value; i64 band; u64 pad[7]; };

/* A record of the Linux signal frame (uc_mcontext.__reserved): FPSIMD_MAGIC, ESR_MAGIC, ... */
struct l_fpsimd { u32 magic, size; u32 fpsr, fpcr; u8 vregs[32][16]; };
static void *find_rec(struct l_ucontext *uc, u32 want)
{
    u8 *p = uc->uc_mcontext.reserved;
    for (int k = 0; k < 64; k++) {
        u32 magic = ((u32 *)p)[0], size = ((u32 *)p)[1];
        if (magic == want) return p;
        if (!magic || !size) break;
        p += size;
    }
    return NULL;
}
static struct l_fpsimd *find_fp(struct l_ucontext *uc) { return find_rec(uc, 0x46508001); }
/* 10.INIX-843: the FPSIMD record for thread_get_state (mach.c): fpsr, fpcr, then 32 16-byte registers */
void *dx_uc_fpsimd(struct l_ucontext *uc) { return find_fp(uc); }

/* 10.INIX-701: the exception syndrome of a fault. Linux (arm64_notify_die: thread.fault_code = ESR) and qemu-user (signal_for_exception)
 * both put an esr_context record (ESR_MAGIC) in the frame of a synchronous fault; 0 when there is none. */
static u64 frame_esr(struct l_ucontext *uc)
{
    u32 *e = find_rec(uc, 0x45535201);
    return e ? *(u64 *)(e + 2) : 0;
}
#define ESR_EC_PAC_FAIL 0x1c /* FEAT_FPAC: a failed authentication (AUT*, and with FEAT_FPACCOMBINE also BRA*, RETA*, LDRA*) */
#define ESR_EC_DATA_ABORT 0x24 /* Data abort from EL0 */
#define ESR_DFSC_TRANSLATION 0x04 /* Translation fault at any level when the low two bits are masked */

static void deliver(int dsig, struct l_siginfo *si, struct l_ucontext *uc)
{
    struct dsig *h = &dsigs[dsig];
    u64 sp = uc->uc_mcontext.sp;
    /* 10.INIX-831: an SA_ONSTACK handler runs on the thread's own alternate stack, unless the thread is already on it (XNU sendsig).
     * Go's signal handler checks that it runs on the gsignal stack it registered for this thread (adjustSignalStack); on any other
     * stack it takes the "signal on a non-Go stack" path and never returns, so its async preemption (SIGURG) hung every Go program. */
    struct dx_thread *t = dx_self();
    if ((h->flags & D_SA_ONSTACK) && t && !(t->dss_flags & 4) && !(sp - t->dss_sp < t->dss_size)) sp = t->dss_sp + t->dss_size;
    sp = (sp - 128 - sizeof(struct d_mctx) - sizeof(struct d_uctx) - sizeof(struct d_siginfo) - 64) & ~15ul;
    struct d_siginfo *dsi = (struct d_siginfo *)sp;
    struct d_uctx *du = (struct d_uctx *)(sp + sizeof *dsi);
    struct d_mctx *dm = (struct d_mctx *)(((u64)(du + 1) + 15) & ~15ul);
    memset(dsi, 0, sizeof *dsi); memset(du, 0, sizeof *du);
    dsi->signo = dsig; dsi->code = si ? si->si_code : 0; dsi->addr = si ? si->addr : 0;
    dsi->pid = si ? ((i32 *)si)[4] : 0;
    du->sigmask = mask_from_linux(uc->uc_sigmask);
    du->mcsize = sizeof *dm; du->mctx = (u64)dm;
    dm->far = si ? si->addr : 0; dm->esr = 0; dm->exception = 0;
    for (int i = 0; i < 29; i++) dm->x[i] = uc->uc_mcontext.regs[i];
    dm->fp = uc->uc_mcontext.regs[29]; dm->lr = uc->uc_mcontext.regs[30];
    dm->sp = uc->uc_mcontext.sp; dm->pc = uc->uc_mcontext.pc; dm->cpsr = (u32)uc->uc_mcontext.pstate;
    dm->flags = 1; /* __DARWIN_ARM_THREAD_STATE64_FLAGS_NO_PTRAUTH */
    struct l_fpsimd *fp = find_fp(uc);
    if (fp) { memcpy(dm->q, fp->vregs, sizeof dm->q); dm->fpsr = fp->fpsr; dm->fpcr = fp->fpcr; }
    /* "call" the trampoline: tramp(catcher, infostyle UC_FLAVOR, sig, siginfo, uctx, token) */
    u64 *x = uc->uc_mcontext.regs;
    x[0] = h->handler; x[1] = 30; x[2] = (u64)dsig; x[3] = (u64)dsi; x[4] = (u64)du; x[5] = 0;
    uc->uc_mcontext.sp = sp;
    uc->uc_mcontext.pc = h->tramp;
    u64 m = uc->uc_sigmask | mask_to_linux(h->mask);
    if (!(h->flags & D_SA_NODEFER)) m |= mask_to_linux(1u << (dsig - 1));
    uc->uc_sigmask = m;
    if (h->flags & D_SA_RESETHAND) h->handler = 0;
}

static u64 cur_sp(void) { u64 sp; __asm__ volatile("mov %0, sp" : "=r"(sp)); return sp; }

static void sig_entry(int sig, struct l_siginfo *si, void *ucv)
{
    int d = dx_sig_from_linux(sig);
    if (!d || dsigs[d].handler <= 1) return;
    /* 10.INIX-831: XNU delivers a signal on the way back to user mode, never inside a system call. A signal that interrupts dxrun's own
     * code on this thread's altstack (a Darwin call, or the trap code around it) is blocked in the interrupted context and raised again
     * to this thread. It stays pending until the rt_sigreturn back to Darwin code restores the Darwin mask, and arrives there.
     * Delivering it in the middle (as before) put the Darwin handler on the interrupted altstack; with the handler on its own sigaltstack,
     * its first system call would reuse the altstack from the top, over the interrupted call. */
    struct l_ucontext *uc = ucv;
    extern char __ehdr_start[], _end[];
    struct dx_thread *t;
    if (uc->uc_mcontext.pc - (u64)__ehdr_start < (u64)(_end - __ehdr_start) && (t = dx_cur_thread())
        && uc->uc_mcontext.sp - ((u64)t->altstack + 64) < (u64)(256 * 1024 - 64)) {
        uc->uc_sigmask |= 1ul << (sig - 1);
        long pid = lsys0(L_getpid), tid = lsys0(L_gettid);
        /* Held for this thread, also when it was sent to the process: XNU gives a process signal to the waiting thread (Mac run 43607486258:
         * 20 of 20 on a main thread in os_unfair_lock_lock, pthread_cond_wait or read, none on a spinning thread). The waits of this call
         * stop for it (dx_sig_held); sys_call restarts the call (SA_RESTART) or fails it. */
        t->held |= 1u << (d - 1);
        t->held_lmask |= 1ul << (sig - 1);
        if (lsys4(L_rt_tgsigqueueinfo, pid, tid, sig, si) < 0) lsys3(L_tgkill, pid, tid, sig);
        extern char dx_wsys_check[], dx_wsys_svc[], dx_wsys_intr[];
        if (uc->uc_mcontext.pc >= (u64)dx_wsys_check && uc->uc_mcontext.pc <= (u64)dx_wsys_svc) uc->uc_mcontext.pc = (u64)dx_wsys_intr;
        DX_TRACE(1, "[%d] dxrun: signal %d inside dxrun code (pc 0x%lx): raised again for the return to Darwin code\n", (int)tid, d, uc->uc_mcontext.pc);
        return;
    }
    /* 14.INIX-914: here the signal found Darwin code, so no dxrun lock is held: a pid_suspend that no thread could hold for yet (ctl.c) holds
     * before the Darwin handler runs, as xnu's task suspend stops the thread before any handler of it */
    dx_ctl_hold_pending();
    deliver(d, si, ucv);
}

/* 10.INIX-831: XNU restarts an interrupted call (ERESTART) when the signal's action has SA_RESTART; with several, all must have it */
int dx_sig_restart(u32 held)
{
    for (int d = 1; d < 33; d++) if ((held & (1u << (d - 1))) && !(dsigs[d].flags & D_SA_RESTART)) return 0;
    return held != 0;
}

long dx_sigreturn(u64 *a, struct dx_regs *r)
{
    struct d_uctx *du = (struct d_uctx *)a[0];
    if (!du) return 0;
    struct d_mctx *dm = (struct d_mctx *)du->mctx;
    struct l_ucontext *uc = r->uc;
    for (int i = 0; i < 29; i++) uc->uc_mcontext.regs[i] = dm->x[i];
    uc->uc_mcontext.regs[29] = dm->fp; uc->uc_mcontext.regs[30] = dm->lr;
    uc->uc_mcontext.sp = dm->sp; uc->uc_mcontext.pc = dm->pc;
    uc->uc_mcontext.pstate = (uc->uc_mcontext.pstate & ~0xf0000000ul) | (dm->cpsr & 0xf0000000u);
    struct l_fpsimd *fp = find_fp(uc);
    if (fp) { memcpy(fp->vregs, dm->q, sizeof dm->q); fp->fpsr = dm->fpsr; fp->fpcr = dm->fpcr; }
    uc->uc_sigmask = mask_to_linux(du->sigmask);
    return 0;
}

long dx_sigaltstack(u64 *a, struct dx_regs *r)
{
    /* The thread's Darwin alternate stack (10.INIX-831: per thread, as in XNU; deliver() switches to it for SA_ONSTACK handlers).
     * dxrun keeps its own Linux altstack for system call entry. XNU sigaltstack: SS_ONSTACK (1) in the old flags while the thread runs
     * on it; changing it then is EPERM; flags other than SS_DISABLE (4) are EINVAL; a stack under MINSIGSTKSZ (32 KiB) is ENOMEM. */
    struct dx_thread *t = dx_self();
    if (!t) return -22;
    u64 sp = r && r->sp ? *r->sp : 0;
    int on = !(t->dss_flags & 4) && sp - t->dss_sp < t->dss_size;
    if (a[1]) { u64 *o = (u64 *)a[1]; o[0] = t->dss_sp; o[1] = t->dss_size; ((i32 *)o)[4] = t->dss_flags | on; }
    if (a[0]) {
        u64 *n = (u64 *)a[0]; int f = ((i32 *)n)[4];
        if (on) return -1;                /* EPERM */
        if (f & ~4) return -22;           /* EINVAL */
        if (!(f & 4) && n[1] < 32768) return -12; /* ENOMEM */
        t->dss_sp = n[0]; t->dss_size = n[1]; t->dss_flags = f;
    }
    return 0;
}

static void backtrace(u64 fp, u64 pc, u64 lr)
{
    dx_fprintf(dx.logfd, "  #0 pc 0x%lx\n  #1 lr 0x%lx\n", pc, lr & 0x0000fffffffffffful);
    for (int i = 2; i < 40 && fp && !(fp & 7); i++) {
        u64 *f = (u64 *)fp;
        if (lsys3(L_msync, fp & ~0xffful, 4096, 0) != 0 && lsys3(L_madvise, fp & ~0xffful, 4096, 0) != 0) break;
        u64 ret = f[1] & 0x0000fffffffffffful;
        if (!ret) break;
        dx_fprintf(dx.logfd, "  #%d    0x%lx\n", i, ret);
        fp = f[0];
    }
}

static int mapped(u64 a) { return lsys3(L_msync, a & ~0xffful, 4096, 0) == 0 || lsys3(L_madvise, a & ~0xffful, 4096, 0) == 0; }

/* 10.INIX-690: thread-local variables in a code image that dxrun has not rewritten (the simulator's shared cache as Apple ships it).
 * Darwin's thread pointer is TPIDRRO_EL0, which user mode cannot set on Linux: the kernel holds it at 0 for an AArch64 task and qemu-user
 * has no call for it. dxrun keeps the TSD base in TPIDR_EL0 and normally rewrites each `mrs TPIDRRO_EL0`; in an image left as shipped the
 * read gives 0. libdyld's `_tlv_get_addr` (dyld's open source, libdyld/threadLocalHelpers.s) is called with x0 = the TLV descriptor
 * (TLV_Thunkv2: thunk, u32 key at +8, u32 offset at +12), puts the key in x16 and the thread pointer in x17, and loads the key's slot at
 * x17 + x16 * 8. With x17 = 0 that load faults at key * 8. The fault is recognised from the state alone: the pc lies in the first 32
 * bytes of the thunk that dyld wrote into the descriptor in x0, x17 is 0, x16 is that descriptor's key and the fault address is key * 8.
 * dxrun then supplies the thread pointer the CPU could not hold (x17 = this thread's TSD base) and resumes at the same pc, so the load,
 * the lazy allocation of a first access and the return all run as shipped. No instruction is read or changed. */
static int tlv_fixup(struct l_siginfo *si, struct l_ucontext *uc)
{
    static long hits;
    u64 *x = uc->uc_mcontext.regs, pc = uc->uc_mcontext.pc, d = x[0], tsd = rd_tpidr();
    if (si->si_signo != 11 || x[17] || !tsd || si->addr != x[16] << 3 || x[16] >= 4096 / 8 || (d & 7) || d < 0x1000) return 0;
    if (!mapped(d) || !mapped(d + 15)) return 0;
    u64 thunk = *(u64 *)d & 0x0000fffffffffffful;
    if (*(u32 *)(d + 8) != x[16] || pc < thunk || pc >= thunk + 32) return 0;
    x[17] = tsd;
    if (++hits == 1 || (dx.trace >= 2)) DX_TRACE(1, "dxrun: TLV lookup at pc 0x%lx, key %lu: thread pointer supplied (%ld)\n", pc, x[16], hits);
    return 1;
}

/* 15.814: read a guest instruction or operand through a pipe so an unreadable address returns 0. */
static int ldra_read(u64 addr, void *out, long size)
{
    int pfd[2];
    if (lsys2(L_pipe2, pfd, L_O_CLOEXEC) < 0) return 0;
    long n = lsys3(L_write, pfd[1], addr, size);
    int ok = n == size && lsys3(L_read, pfd[0], out, size) == size;
    lsys1(L_close, pfd[0]);
    lsys1(L_close, pfd[1]);
    return ok;
}

static int ldra_load64(u64 addr, u64 *out, void *ctx)
{
    (void)ctx;
    return ldra_read(addr, out, sizeof *out);
}

void dx_genuine_trap(struct l_siginfo *si, struct l_ucontext *uc)
{
    int l = si->si_signo, d = dx_sig_from_linux(l);
    u64 *x = uc->uc_mcontext.regs, esr = frame_esr(uc);
    if (tlv_fixup(si, uc)) return;
    if (l == 11 && si->si_code == 2 /* SEGV_ACCERR */ && dx_share_fault()) return; /* mo-4zvmmv */
    struct l_siginfo ldra_si;
    /* 15.814: a CPU without PAuth raises SIGILL. On stock QEMU with older PAuth, authentication
     * can corrupt the load address and cause a translation fault. QEMU can report that address as 0.
     * Emulation resumes only if the read at the address computed from the saved registers succeeds. */
    int translation = l == 11 && si->si_code == 1 && (esr >> 26) == ESR_EC_DATA_ABORT
                      && (esr & 0x3c) == ESR_DFSC_TRANSLATION;
    u64 pc = uc->uc_mcontext.pc;
    u32 w;
    if (!dx.pac && (l == 4 || translation) && pc >= 0x1000 && !(pc & 3) && ldra_read(pc, &w, sizeof w)) {
        u64 fault_addr = 0;
        int rc = dx_emulate_ldra(w, uc->uc_mcontext.regs, &uc->uc_mcontext.sp, &uc->uc_mcontext.pc, ldra_load64, NULL, &fault_addr);
        if (rc == 1) {
            DX_TRACE(2, "dxrun: emulated LDRA 0x%x at pc 0x%lx\n", w, pc);
            return;
        }
        if (rc == -1 && l == 4) {
            ldra_si = *si; ldra_si.si_signo = 11; ldra_si.si_code = 1 /* SEGV_MAPERR */; ldra_si.addr = fault_addr;
            si = &ldra_si; l = 11; d = 11;
        }
    }
    /* 10.INIX-701: a pointer authentication failure the CPU trapped (FEAT_FPAC). Linux and qemu-user give SIGILL, ILL_ILLOPN; XNU
     * (osfmk/arm64/sleh.c, handle_pac_fail) raises EXC_BAD_ACCESS with code EXC_ARM_PAC_FAIL, which bsd/uxkern/ux_exception.c turns
     * into SIGBUS (any EXC_BAD_ACCESS code but KERN_INVALID_ADDRESS), and the Mac's crash reports show exactly that (rc 138). The
     * syndrome's exception class says so; no instruction is read. Darwin's SIGBUS siginfo: BUS_ADRALN, si_addr = the fault address. */
    struct l_siginfo pac;
    int pacfail = l == 4 && (esr >> 26) == ESR_EC_PAC_FAIL;
    if (pacfail) {
        pac = *si; pac.si_signo = 7; pac.si_code = 1; pac.addr = uc->uc_mcontext.pc;
        si = &pac; d = 10;
    }
    /* Only raise exceptions from guest instructions. A fault inside dxrun
     * can interrupt code that holds the IPC lock. */
    extern char __ehdr_start[], _end[];
    if (si->si_code > 0 && (pc < (u64)__ehdr_start || pc >= (u64)_end)) {
        u32 exc = 0, count = 1;
        u64 code[2] = { 1, 0 };
        if (pacfail || l == 11 || l == 7) {
            exc = 1; /* EXC_BAD_ACCESS */
            code[0] = pacfail ? 0x105 : l == 7 && si->si_code == 1 ? 0x101 :
                      l == 11 && si->si_code == 1 ? 1 : 2;
            code[1] = si->addr;
            count = 2;
        } else if (l == 4) {
            exc = 2; /* EXC_BAD_INSTRUCTION, EXC_ARM_UNDEFINED */
        } else if (l == 8) {
            exc = 3; /* EXC_ARITHMETIC */
            code[0] = (u64)si->si_code;
        } else if (l == L_SIGTRAP) {
            exc = 6; /* EXC_BREAKPOINT, EXC_ARM_BREAKPOINT */
            code[1] = pc;
            count = 2;
        }
        if (exc && dx_raise_exception(uc, exc, code, count)) return;
    }
    if (d && dsigs[d].handler > 1) {
        if (dx.logfd != 2) { /* the program's own crash handler runs: keep the place for the log */
            dx_fprintf(dx.logfd, "dxrun: signal %d to the program's handler, pc 0x%lx fault 0x%lx\n", l, uc->uc_mcontext.pc, si->addr);
            if (dx.trace) for (int i = 0; i < 31; i += 4) /* 10.INIX-705: the state too, as for an unhandled signal */
                dx_fprintf(dx.logfd, "  x%d=0x%lx x%d=0x%lx x%d=0x%lx x%d=0x%lx\n", i, x[i], i + 1, i + 1 < 31 ? x[i + 1] : 0, i + 2, i + 2 < 31 ? x[i + 2] : 0, i + 3, i + 3 < 31 ? x[i + 3] : uc->uc_mcontext.sp);
            backtrace(x[29], uc->uc_mcontext.pc, x[30]);
        }
        deliver(d, si, uc); return;
    }
    dx_fprintf(dx.logfd, "dxrun: Darwin process got signal %d (Darwin %d) code %d at pc 0x%lx, fault address 0x%lx, insn 0x%x\n",
               l, d, si->si_code, uc->uc_mcontext.pc, si->addr, l == L_SIGTRAP || l == 4 ? *(u32 *)uc->uc_mcontext.pc : 0);
    if (pacfail) dx_fprintf(dx.logfd, "dxrun: pointer authentication failure (ESR 0x%lx, FPAC): Darwin EXC_BAD_ACCESS EXC_ARM_PAC_FAIL, SIGBUS\n", esr);
    /* 10.INIX-724: the crash record a crash report is made from (scripts/darwinuser/reportcrash.py, ReportCrash's part): the syndrome and
     * fault address as the kernel saw them, the program's executable path, and where the program and dyld are mapped. */
    dx_fprintf(dx.logfd, "dxrun: crash record: signal %d esr 0x%lx far 0x%lx pc 0x%lx lr 0x%lx fp 0x%lx insn 0x%x exe 0x%lx dyld 0x%lx path %s\n",
               d ? d : l, esr, pacfail ? 0 : si->addr, uc->uc_mcontext.pc, x[30], x[29], pacfail ? *(u32 *)uc->uc_mcontext.pc : 0,
               dx.exe_base, dx.dyld_base, dx_exec_path ? dx_exec_path : "?");
    for (int i = 0; i < 31; i += 4)
        dx_fprintf(dx.logfd, "  x%d=0x%lx x%d=0x%lx x%d=0x%lx x%d=0x%lx\n", i, x[i], i + 1, i + 1 < 31 ? x[i + 1] : 0, i + 2, i + 2 < 31 ? x[i + 2] : 0, i + 3, i + 3 < 31 ? x[i + 3] : uc->uc_mcontext.sp);
    /* 10.INIX-699: a crash message the program formatted (x0 pointing at printable text, as an abort or assertion passes it): the
     * data a crash report's "Application Specific Information" shows; only data is read, never an instruction.
     * 10.INIX-688: x0 to x2, and from the start of the string when the register points into it (Swift's fatalError passes the
     * message in x1, after a prefix). Bytes are copied through a pipe, so an address that is not mapped gives EFAULT instead of a
     * fault here (under qemu-user mapped() can pass for a page the guest has not mapped). */
    static int reported;
    int first = !reported++, pfd[2];
    if (first && lsys2(L_pipe2, pfd, 0) == 0) {
        for (int i = 0; i < 3; i++) {
            u64 a = x[i]; char t[720]; long n, b;
            if (a < 0x1000 || a >= 0x800000000000ul) continue;
            b = (long)(a & 0xfff) < 300 ? (long)(a & 0xfff) : 300;  /* back to the start of the string, in the same page */
            long left = 0x1000 - (long)(a & 0xfff);  /* to the end of the page, then the next page if it reads */
            n = lsys3(L_write, pfd[1], a - b, b + 400);
            if (n != b + 400) { if (n > 0) lsys3(L_read, pfd[0], t, n); n = lsys3(L_write, pfd[1], a - b, b + (left < 400 ? left : 400)); }
            if (n <= b) { if (n > 0) lsys3(L_read, pfd[0], t, n); continue; }
            lsys3(L_read, pfd[0], t, n);
            long s0 = b, e = b;
            while (s0 > 0 && (u8)t[s0 - 1] >= 0x20 && t[s0 - 1] != 0x7f) s0--;
            while (e < n && (u8)t[e] >= 0x20 && t[e] != 0x7f) e++;
            if (e - s0 >= 8 && (e == n || !t[e])) { t[e < (long)sizeof t ? e : (long)sizeof t - 1] = 0; dx_fprintf(dx.logfd, "  x%d text \"%s\"\n", i, t + s0); break; }
        }
        lsys1(L_close, pfd[0]); lsys1(L_close, pfd[1]);
    }
    backtrace(x[29], uc->uc_mcontext.pc, x[30]);
    struct l_sigaction sa = { 0, 0, 0, 0 };
    /* 10.INIX-701: die of the Darwin signal's number. wait4 hands statuses to Darwin parents unchanged, so a status must carry Darwin's
     * numbering, and the shell's rc is then the Mac's: SIGBUS is 10 on Darwin (rc 138) and 7 on Linux. TRAP ILL FPE SEGV are the same
     * number on both. On Linux 10 is SIGUSR1, whose default action also ends the process. */
    if (d) l = d;
    lsys4(L_rt_sigaction, l, &sa, 0, 8);
    u64 none = 0; lsys4(L_rt_sigprocmask, 2, &none, 0, 8);
    /* no core file: qemu-user would write the whole reserved address space (the shared cache alone is 5 GB) */
    u64 zero[2] = { 0, 0 }; lsys4(L_prlimit64, 0, 4 /* RLIMIT_CORE */, zero, 0);
    dx_tmp_cleanup(); /* 10.INIX-902: the signal below ends this process */
    lsys3(L_tgkill, lsys0(L_getpid), lsys0(L_gettid), l);
    lsys1(L_exit_group, 128 + l);
}
