/* System call entry: the patched `svc #0x80` (now `brk #DX_BRK_IMM`) raises SIGTRAP; this handler is the kernel
 * entry of the Darwin process. Register convention (XNU arm64): x16 = number (BSD > 0, Mach trap < 0,
 * 0x80000000 = platform call), x0..x7 arguments; BSD calls return x0 (and x1) with the carry flag clear, or an
 * errno in x0 with carry set; Mach traps return a kern_return_t or a port name in x0. */
#include "dx.h"
#include "sysnames.h"

extern void dx_sigrestorer(void);
extern void dx_fast_ret(void);
#define PSTATE_C (1ul << 29)

/* 14.806: layout checks for QEMU PR_INIX_SET_FAST_BRK compact ucontext frame (512 bytes) */
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_stack) == 16, "uc_stack offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_stack.ss_sp) == 16, "uc_stack.ss_sp offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_stack.ss_flags) == 24, "uc_stack.ss_flags offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_stack.ss_size) == 32, "uc_stack.ss_size offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_mcontext.regs) == 184, "uc_mcontext.regs offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_mcontext.sp) == 432, "uc_mcontext.sp offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_mcontext.pc) == 440, "uc_mcontext.pc offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_mcontext.pstate) == 448, "uc_mcontext.pstate offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_mcontext.reserved) == 464, "uc_mcontext.reserved offset");
_Static_assert(__builtin_offsetof(struct l_ucontext, uc_mcontext.reserved) + 8 <= 512, "fast-brk frame fits in 512 bytes");

/* DXRUN_PROBE=OFFSET (hex, from dyld's mach header): a debugging probe. The instruction there becomes `brk
 * #0x7de`; each hit prints the registers and the words around x19 and sp, puts the instruction back, steps it with
 * a second break on the next instruction, and re-arms. The probed instruction must not be a branch. */
#define PROBE_INSN (0xd4200000u | (0x7deu << 5))
static u32 *probe_at, probe_orig, *probe_next, probe_next_orig;
static int probe_hits;

static void probe_put(u32 *p, u32 v)
{
    u64 pg = (u64)p & ~0xffful;
    lsys3(L_mprotect, pg, 0x2000, 7);
    *p = v;
    __clear_cache(p, p + 1);
}

void dx_probe_arm(u64 addr)
{
    probe_at = (u32 *)addr; probe_orig = *probe_at;
    probe_put(probe_at, PROBE_INSN);
}

static int probe_hit(struct l_ucontext *uc)
{
    u32 *pc = (u32 *)uc->uc_mcontext.pc;
    u64 *x = uc->uc_mcontext.regs;
    if (pc == probe_at) {
        probe_hits++;
        dx_fprintf(dx.logfd, "dxrun: probe %d at %p\n", probe_hits, pc);
        for (int i = 0; i < 31; i += 4)
            dx_fprintf(dx.logfd, "  x%d=0x%lx x%d=0x%lx x%d=0x%lx x%d=0x%lx\n", i, x[i], i + 1, i < 30 ? x[i + 1] : 0, i + 2, i < 29 ? x[i + 2] : 0, i + 3, i < 28 ? x[i + 3] : 0);
        u64 *w = (u64 *)x[19];
        dx_fprintf(dx.logfd, "  sp=0x%lx [x19]: 0x%lx 0x%lx 0x%lx 0x%lx 0x%lx 0x%lx 0x%lx 0x%lx\n", uc->uc_mcontext.sp, w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7]);
        probe_put(probe_at, probe_orig);
        probe_next = pc + 1; probe_next_orig = *probe_next;
        probe_put(probe_next, PROBE_INSN);
        return 1;
    }
    if (pc == probe_next) {
        probe_put(probe_next, probe_next_orig);
        probe_put(probe_at, PROBE_INSN);
        probe_next = 0;
        return 1;
    }
    return 0;
}

/* 10.INIX-686: the dxtrap plugin moves a Darwin `svc` here (pc = the second word, or the first when qemu restarts the call) and
 * puts the address after the svc in x18. The handler then treats the call as if a rewritten svc had trapped at that address. */
__asm__(".text\n.balign 8\n.globl dx_svc_tramp\ndx_svc_tramp:\n.inst 0xd420fba0\n.inst 0xd420fba0\n");

static void sys_call(struct l_ucontext *uc, u64 pc);
static u64 cur_sp_trap(void) { u64 sp; __asm__ volatile("mov %0, sp" : "=r"(sp)); return sp; }

/* 10.INIX-831: calls XNU does not restart under SA_RESTART (they return EINTR, and their callers retry when they want): kevent*, select,
 * pselect, poll, __semwait_signal (nanosleep, usleep), sigsuspend, sem_wait, the psynch and ulock waits, workq_kernreturn */
static int restartable(int nr)
{
    switch (nr) {
    case 93: case 407: case 394: case 395: case 230: case 417: case 334: case 423: case 111: case 410:
    case 363: case 369: case 374: case 375: case 301: case 305: case 306: case 307: case 308: case 309: case 310:
    case 515: case 544: case 368: case 271: case 420:
        return 0;
    }
    return 1;
}

/* 10.INIX-692: the frame-pointer chain of a trapping thread as one write, with the thread and the first two arguments, so that the
 * lines of concurrent threads stay whole */
static void bt_line(int nr, u64 *x, u64 a0, u64 a1)
{
    u64 fp = x[29]; char line[1024]; int n = dx_snprintf(line, sizeof line, "dxrun: bt of %d [%d] 0x%lx 0x%lx: lr 0x%lx", nr, (int)lsys0(L_gettid), a0, a1, x[30]);
    for (int k = 0; k < 24 && fp > 0x1000 && !(fp & 7) && n < (int)sizeof line - 24; k++) { u64 *f = (u64 *)fp; n += dx_snprintf(line + n, sizeof line - n, " 0x%lx", f[1] & 0x0000ffffffffffffUL); fp = f[0]; }
    dx_fprintf(dx.logfd, "%s\n", line);
}

static void sys_entry(int sig, struct l_siginfo *si, void *ucv)
{
    struct l_ucontext *uc = ucv;
    u64 pc = uc->uc_mcontext.pc;
    if (sig == L_SIGTRAP && (pc == (u64)&dx_svc_tramp[0] || pc == (u64)&dx_svc_tramp[1])) {
        u64 *x = uc->uc_mcontext.regs;
        u64 svc = x[18] - 4;
        x[18] = 0;
        uc->uc_mcontext.pc = svc;
        sys_call(uc, svc);
        return;
    }
    if (sig == L_SIGSYS && si->si_code == L_SYS_USER_DISPATCH && dx.nopatch == 2) {
        /* 10.INIX-701: a system call made outside dxrun's image. The kernel (or qemu-user) skipped it and left pc after the svc. */
        static int first = 1;
        if (first) { first = 0; DX_TRACE(1, "dxrun: syscall user dispatch: first Darwin svc, return address 0x%lx\n", pc); }
        sys_call(uc, pc - 4);
        return;
    }
    if (sig == L_SIGTRAP && probe_at && *(u32 *)pc == PROBE_INSN && probe_hit(uc)) return;
    if (sig == L_SIGTRAP) {
        u32 insn = *(u32 *)pc;
        if (insn == DX_BRK_INSN) { sys_call(uc, pc); return; }
        if ((insn & ~(63u << 5)) == DX_CLOCK_BRK && !dx.nopatch && dx.host_cntfrq != DX_MACH_HZ) {
            u32 rt = (insn >> 5) & 31u;
            if (rt != 31) /* XZR discards the result */
                uc->uc_mcontext.regs[rt] = (insn & (32u << 5)) ? DX_MACH_HZ : dx_mach_absolute_time();
            uc->uc_mcontext.pc = pc + 4;
            return;
        }
    }
    dx_genuine_trap(si, uc);
}

/* 14.806: fast-brk Darwin syscall entry (PR_INIX_SET_FAST_BRK). QEMU writes the 512-byte ucontext prefix on the
 * thread's altstack and enters here directly; returning jumps to dx_fast_ret (brk #0x7dc) with x0 = pointer to
 * ct->held_lmask (0 if no thread) so QEMU reads the latest held Linux signal mask atomically at fast-return time. */
u64 dx_fast_entry(struct l_ucontext *uc)
{
    u64 pc = uc->uc_mcontext.pc;
    if (pc == (u64)&dx_svc_tramp[0] || pc == (u64)&dx_svc_tramp[1]) {
        u64 *x = uc->uc_mcontext.regs;
        u64 svc = x[18] - 4;
        x[18] = 0;
        uc->uc_mcontext.pc = svc;
        pc = svc;
    }
    sys_call(uc, pc);
    struct dx_thread *ct = dx_alt_thread(cur_sp_trap(), cur_sp_trap());
    return ct ? (u64)(uintptr_t)&ct->held_lmask : 0;
}

/* One Darwin kernel entry: the trap at pc (a rewritten svc, or under dxtrap the svc itself) returns to pc + 4. */
static void sys_call1(struct l_ucontext *uc, u64 pc);
/* 10.INIX-843: each Darwin system call publishes its guest context (thread_get_state of a thread inside one), and a suspended thread is held
 * at the call's exit (thread.c) */
static void sys_call(struct l_ucontext *uc, u64 pc)
{
    struct dx_thread *t = dx_uc_thread(uc);
    if (!t) { sys_call1(uc, pc); return; }
    struct l_ucontext *prev = t->trap_uc;
    t->trap_uc = uc; t->last_call = (int)uc->uc_mcontext.regs[16];
    sys_call1(uc, pc);
    t->trap_uc = prev;
    if (!prev && (__atomic_load_n(&t->suspend, __ATOMIC_ACQUIRE) > 0 || t->stop_kind == 2 || dx_ctl_pending())) dx_thread_trap_exit(t, uc);
}

static void sys_call1(struct l_ucontext *uc, u64 pc)
{
    u64 *x = uc->uc_mcontext.regs;
    struct dx_regs r = { x, &uc->uc_mcontext.sp, &uc->uc_mcontext.pc, &uc->uc_mcontext.pstate, uc };
    uc->uc_mcontext.pc = pc + 4;
    /* `mov w16, #-3` zero-extends: the call number is the low 32 bits, signed */
    long n = (long)(int)(u32)x[16];
    if ((u32)x[16] == 0x80000000u) {
        /* platform call: x3 = 2 set cthread (TSD base), 3 get */
        if (x[3] == 2) wr_tpidr(x[0]);
        else if (x[3] == 3) x[0] = rd_tpidr();
        return;
    }
    /* 10.INIX-831: the signals held during this call (sig_entry) decide its end; a signal held in an earlier call has been delivered */
    struct dx_thread *ct = dx_alt_thread(cur_sp_trap(), cur_sp_trap());
    if (ct) { ct->held = 0; ct->held_lmask = 0; }
    if ((int)n < 0 && n > -256) {
        struct dx_thread *mt = dx.trace ? dx_self() : NULL;
        if (mt) { mt->cur_lr = x[30]; mt->cur_fp = x[29]; mt->cur_x = x; mt->cur_nr = (int)n; }
        if (dx.bt_nr == (int)n) bt_line((int)n, x, x[0], x[1]); /* DXRUN_BT=-N: the same at each Mach trap -N */
        long kr = dx_mach((int)-n, x, &r);
        if (mt) mt->cur_nr = 0;
        if (uc->uc_mcontext.pc == pc + 4 || 1) x[0] = (u64)kr;
        return;
    }
    u64 args[8];
    int nr = (int)n;
    if (nr == 0 || nr == 198) { /* syscall(2), __syscall(2): number in x0 */
        nr = (int)x[0];
        for (int k = 0; k < 7; k++) args[k] = x[k + 1];
        args[7] = 0;
    } else for (int k = 0; k < 8; k++) args[k] = x[k];
    u64 ret1 = x[1];
    if (dx.trace) {
        DX_TRACE(1, "[%d] %s(%d) 0x%lx 0x%lx 0x%lx 0x%lx lr 0x%lx\n", (int)lsys0(L_gettid), nr >= 0 && nr < DX_BSD_MAX ? dx_bsd_names[nr] : "?", nr, args[0], args[1], args[2], args[3], x[30]);
        /* 10.INIX-770: DXRUN_TRACE=2 also prints the path of the calls that take one (open, access, stat, getattrlist and their *at forms) */
        if (dx.trace >= 2) {
            int pa = -1;
            switch (nr) { case 5: case 33: case 188: case 190: case 220: case 338: case 340: case 398: pa = 0; break; case 463: case 464: case 466: case 469: case 470: case 476: pa = 1; break; }
            if (pa >= 0 && args[pa]) DX_TRACE(2, "[%d]   path %.1024s\n", (int)lsys0(L_gettid), (const char *)args[pa]);
        }
    }
    if (dx.bt_nr == nr) bt_line(nr, x, args[0], args[1]); /* DXRUN_BT=N: the frame-pointer chain at each call of BSD system call N */
    struct dx_thread *me = dx.trace ? dx_self() : NULL;
    if (me) { me->cur_lr = x[30]; me->cur_fp = x[29]; me->cur_x = x; me->cur_nr = nr ? nr : -1; }
    long rv = dx_bsd(nr, args, &ret1, &r);
    if (me) me->cur_nr = 0;
    if (r.uc && uc->uc_mcontext.pc != pc + 4) return; /* sigreturn / thread entry replaced the context */
    if (rv == -4 && ct && ct->held && restartable(nr) && dx_sig_restart(ct->held)) {
        /* 10.INIX-831: interrupted by a signal whose handler has SA_RESTART: XNU restarts the call (ERESTART). The context goes back to
         * the trap with the arguments as they were; the held signal arrives first, at the return to Darwin code, then the call runs again. */
        uc->uc_mcontext.pc = pc;
        DX_TRACE(1, "[%d]   -> interrupted, restarted after the handler\n", (int)lsys0(L_gettid));
        return;
    }
    if (((u64)rv >> 32) == 0x40000000u) {
        /* DX_RAW_NEG: a negative result without the error convention (ULF_NO_ERRNO) */
        x[0] = (u64)(long)(int)(u32)rv;
        uc->uc_mcontext.pstate &= ~PSTATE_C;
    } else if (rv < 0 && rv >= -4095) {
        x[0] = (u64)-rv;
        uc->uc_mcontext.pstate |= PSTATE_C;
        DX_TRACE(1, "[%d]   -> errno %ld\n", (int)lsys0(L_gettid), -rv);
    } else {
        x[0] = (u64)rv;
        x[1] = ret1;
        uc->uc_mcontext.pstate &= ~PSTATE_C;
        DX_TRACE(2, "[%d]   -> 0x%lx\n", (int)lsys0(L_gettid), rv);
    }
}

/* 10.INIX-701: PR_SET_SYSCALL_USER_DISPATCH (59), PR_SYS_DISPATCH_ON (1), allowed range = dxrun's own image, no selector byte: every
 * other system call of this thread is dispatched. Linux answers EINVAL where the architecture lacks it (arm64 up to 7.4-rc1). */
long dx_sud_on(void)
{
    extern char __ehdr_start[], _end[];
    return lsys6(L_prctl, 59, 1, (u64)__ehdr_start, (u64)(_end - __ehdr_start), 0, 0);
}

static void install(int sig, void *h)
{
    struct l_sigaction sa = { h, L_SA_SIGINFO | L_SA_ONSTACK | L_SA_NODEFER | L_SA_RESTART | L_SA_RESTORER, (void *)dx_sigrestorer, 0 };
    lsys4(L_rt_sigaction, sig, &sa, 0, 8);
}

/* SIGPWR (kill -PWR PID): print where every thread is, for hangs (to DXRUN_LOG, else stderr). The thread that gets the process signal passes it on. */
static void dump_entry(int sig, struct l_siginfo *si, void *ucv)
{
    struct l_ucontext *uc = ucv;
    struct dx_thread *t = dx_self();
    u64 pc = uc->uc_mcontext.pc, lr = uc->uc_mcontext.regs[30], fp = uc->uc_mcontext.regs[29];
    if (t && t->cur_nr) { lr = t->cur_lr; fp = t->cur_fp; pc = 0; }
    if (si->si_code == 0) { extern void dx_signal_threads(int sig); dx_signal_threads(sig); }
    u64 *x = t && t->cur_nr ? t->cur_x : uc->uc_mcontext.regs;
    /* 14.INIX-830 (R3): the whole line in one write (threads dump at the same time), with the thread's port; a thread in a Mach receive
     * adds the port or set and each member's queue; a thread in ulock_wait adds the address and value */
    extern int dx_port_dump(char *o, int n, u32 name);
    char o[3072]; int n = sizeof o, k;
#define DCLAMP() do { if (k > n - 2) k = n - 2; } while (0)
    k = dx_snprintf(o, n, "dxrun: dump tid %d port 0x%x call %d pc 0x%lx lr 0x%lx x19 0x%lx x20 0x%lx x21 0x%lx x22 0x%lx", (int)lsys0(L_gettid), t ? t->port : 0, t ? t->cur_nr : 0, pc, lr, x[19], x[20], x[21], x[22]);
    if (t && t->cur_nr == -47 && (x[1] & 0x2)) { k += dx_port_dump(o + k, n - k, (u32)(x[5] >> 32)); DCLAMP(); }
    else if (t && (t->cur_nr == -31 || t->cur_nr == -32) && (x[1] & 0x2)) { k += dx_port_dump(o + k, n - k, (u32)x[4]); DCLAMP(); }
    if (t && (t->cur_nr == 515 || t->cur_nr == 544)) { k += dx_snprintf(o + k, n - k, " ulock 0x%lx value 0x%lx", x[1], x[2]); DCLAMP(); }
    DCLAMP(); k += dx_snprintf(o + k, n - k, " bt:"); DCLAMP();
    for (int j = 0; j < 20 && fp > 0x1000 && !(fp & 7) && k < n - 24; j++) { u64 *f = (u64 *)fp; k += dx_snprintf(o + k, n - k, " 0x%lx", f[1] & 0x0000ffffffffffffUL); DCLAMP(); fp = f[0]; }
    o[k++] = '\n';
    lsys3(L_write, dx.logfd, o, k);
#undef DCLAMP
}

void dx_install_trap_handler(void)
{
    install(30 /* SIGPWR */, dump_entry);
    install(L_SIGTRAP, sys_entry);
    install(11, sys_entry);  /* SIGSEGV */
    install(7, sys_entry);   /* SIGBUS */
    install(4, sys_entry);   /* SIGILL */
    install(8, sys_entry);   /* SIGFPE */
    if (dx.nopatch == 2) install(L_SIGSYS, sys_entry); /* 10.INIX-701: syscall user dispatch */
    if (!dx.no_fast_brk) {
        u64 brk_arg = DX_BRK_IMM | ((!dx.trace && dx.bt_nr == -1 && !dx.nopatch && !dx.as_root && !dx.seeded) ? 0x10000u : 0u);
        if (brk_arg & 0x10000u) brk_arg |= ((u64)dx_task_port() << 32);
        lsys5(L_prctl, 0x494e4958, (u64)dx_fast_entry, (u64)dx_fast_ret, brk_arg, 0x7dc);
    }
}

int dx_errno(long e)
{
    long le = -e;
    if (le == 11) return 35; /* EAGAIN: Linux 11, Darwin 35 (Darwin 11 is EDEADLK) */
    if (le <= 34) return (int)le;
    switch (le) {
    case 35: return 11;   /* EDEADLK */
    case 36: return 63;   /* ENAMETOOLONG */
    case 37: return 77;   /* ENOLCK */
    case 38: return 78;   /* ENOSYS */
    case 39: return 66;   /* ENOTEMPTY */
    case 40: return 62;   /* ELOOP */
    case 42: return 91;   /* ENOMSG */
    case 43: return 90;   /* EIDRM */
    case 60: return 99;   /* ENOSTR */
    case 61: return 93;   /* ENODATA -> ENOATTR */
    case 62: return 101;  /* ETIME */
    case 63: return 98;   /* ENOSR */
    case 67: return 97;   /* ENOLINK */
    case 71: return 100;  /* EPROTO */
    case 72: return 95;   /* EMULTIHOP */
    case 74: return 94;   /* EBADMSG */
    case 75: return 84;   /* EOVERFLOW */
    case 84: return 92;   /* EILSEQ */
    case 87: return 68;   /* EUSERS */
    case 88: return 38;   /* ENOTSOCK */
    case 89: return 39;   /* EDESTADDRREQ */
    case 90: return 40;   /* EMSGSIZE */
    case 91: return 41;   /* EPROTOTYPE */
    case 92: return 42;   /* ENOPROTOOPT */
    case 93: return 43;   /* EPROTONOSUPPORT */
    case 94: return 44;   /* ESOCKTNOSUPPORT */
    case 95: return 45;   /* EOPNOTSUPP -> ENOTSUP */
    case 96: return 46;   /* EPFNOSUPPORT */
    case 97: return 47;   /* EAFNOSUPPORT */
    case 98: return 48;   /* EADDRINUSE */
    case 99: return 49;   /* EADDRNOTAVAIL */
    case 100: return 50;  /* ENETDOWN */
    case 101: return 51;  /* ENETUNREACH */
    case 102: return 52;  /* ENETRESET */
    case 103: return 53;  /* ECONNABORTED */
    case 104: return 54;  /* ECONNRESET */
    case 105: return 55;  /* ENOBUFS */
    case 106: return 56;  /* EISCONN */
    case 107: return 57;  /* ENOTCONN */
    case 108: return 58;  /* ESHUTDOWN */
    case 109: return 59;  /* ETOOMANYREFS */
    case 110: return 60;  /* ETIMEDOUT */
    case 111: return 61;  /* ECONNREFUSED */
    case 112: return 64;  /* EHOSTDOWN */
    case 113: return 65;  /* EHOSTUNREACH */
    case 114: return 37;  /* EALREADY */
    case 115: return 36;  /* EINPROGRESS */
    case 116: return 70;  /* ESTALE */
    case 122: return 69;  /* EDQUOT */
    case 125: return 89;  /* ECANCELED */
    case 130: return 105; /* EOWNERDEAD */
    case 131: return 104; /* ENOTRECOVERABLE */
    default: return 5;
    }
}
