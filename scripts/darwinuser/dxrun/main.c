/* dxrun main: the exec half of the Darwin kernel for one process. */
#include "dx.h"
#include "cgroup.h"
#include "mktimer.h"

struct dx_config dx;
char **dx_environ;
/* 10.INIX-758: the program's argv and environment strings as placed on its stack (kern.procargs2 of this process reads them, as xnu reads the
 * string area of the process) */
int dx_stack_argc, dx_stack_envc, dx_stack_applec;
char **dx_stack_argv, **dx_stack_envp, **dx_stack_apple;
const char *dx_exec_path;

extern void dx_jump(u64 pc, u64 sp, u64 x0, u64 x1, u64 x2, u64 x3, u64 x4, u64 x5) __attribute__((noreturn));

static const char *getenv_l(char **envp, const char *k)
{
    size_t l = strlen(k);
    for (; *envp; envp++) if (!strncmp(*envp, k, l) && (*envp)[l] == '=') return *envp + l + 1;
    return NULL;
}
const char *dx_getenv_host(char **envp, const char *k) { return getenv_l(envp, k); } /* 10.INIX-873: cache.c */

/* 4.INIX-642: DXRUN_SEED=N replaces the host's random bytes with a splitmix64 stream, so that a run's malloc entropy, pointer munge and
   getentropy draws can be repeated. The stream restarts from the seed in each process. */
static u64 seq;
void dx_random(void *p, size_t n)
{
    if (!dx.seeded) { while (n) { long r = lsys3(L_getrandom, p, n, 0); if (r <= 0) return; p = (u8 *)p + r; n -= (size_t)r; } return; }
    for (u8 *b = p; n; ) {
        u64 z = dx.seed + 0x9e3779b97f4a7c15ul * (__atomic_fetch_add(&seq, 1, __ATOMIC_RELAXED) + 1);
        z = (z ^ (z >> 30)) * 0xbf58476d1ce4e5b9ul; z = (z ^ (z >> 27)) * 0x94d049bb133111ebul; z ^= z >> 31;
        for (int i = 0; i < 8 && n; i++, n--) *b++ = (u8)(z >> (8 * i));
    }
}

static u64 rnd64(void)
{
    u64 v = 0;
    dx_random(&v, sizeof v);
    return v;
}

static void usage(void)
{
    dx_fprintf(2, "usage: dxrun [-r DARWIN_ROOT] [-t] [-0 ARGV0] PROGRAM [ARG...]\n"
                  "  runs an arm64 Darwin (macOS) command-line program on Linux; env DXRUN_ROOT, DXRUN_TRACE=1|2|3, DXRUN_SEED=N\n");
    lsys1(L_exit_group, 2);
}

/* 10.INIX-686: DXRUN_NOPATCH=1. Tell the dxtrap plugin where dxrun's own code is (its svc and mrs are left alone), where the guest vDSO
 * is, and where to send a Darwin svc. Stock qemu, or a native run, answers ENOSYS: then nothing would catch Darwin's system calls. */
static void nopatch_register(u64 vdso)
{
    extern char __ehdr_start[], _end[];
    u64 vlo = 0, vhi = 0;
    if (vdso) {
        u8 *eh = (u8 *)vdso; u64 phoff = *(u64 *)(eh + 32); u16 phnum = *(u16 *)(eh + 56), phentsize = *(u16 *)(eh + 54);
        /* the load bias is the header's address less the first PT_LOAD's p_vaddr (qemu's guest vDSO may be linked at its address) */
        u64 bias = vdso; int first = 1;
        vlo = vdso; vhi = vdso + 0x1000;
        for (u16 k = 0; k < phnum; k++) {
            u8 *ph = eh + phoff + (u64)k * phentsize;
            if (*(u32 *)ph != 1 /* PT_LOAD */) continue;
            if (first) { bias = vdso - *(u64 *)(ph + 16); first = 0; }
            u64 end = bias + *(u64 *)(ph + 16) + *(u64 *)(ph + 40);
            if (end > vhi) vhi = end;
        }
    }
    long r = lsys6(DXTRAP_NR, DXTRAP_MAGIC, (u64)dx_svc_tramp, (u64)__ehdr_start, (u64)_end, vlo, vhi);
    if ((u64)r != DXTRAP_ACK)
        dx_fatal("DXRUN_NOPATCH=1 needs the dxtrap qemu plugin (qemu-aarch64 -plugin dxtrap.so; scripts/darwinuser/dxtrap/build.sh): it answered %ld", r);
}

__attribute__((noreturn)) void dx_main(u64 *sp)
{
    int argc = (int)sp[0];
    char **argv = (char **)(sp + 1);
    char **envp = argv + argc + 1;
    char **e = envp; while (*e) e++;
    u64 *auxv = (u64 *)(e + 1);
    u64 vdso = 0, pagesize = 0;
    for (u64 *a = auxv; a[0]; a += 2) {
        if (a[0] == 6 /* AT_PAGESZ */) pagesize = a[1];
        else if (a[0] == 31 /* AT_EXECFN */) dx.self_exe = (const char *)a[1];
        else if (a[0] == 16 /* AT_HWCAP */) dx_hwcap = a[1];
        else if (a[0] == 26 /* AT_HWCAP2 */) dx_hwcap2 = a[1];
        else if (a[0] == 33 /* AT_SYSINFO_EHDR */) vdso = a[1];
    }

    const char *v;
    for (char **k = envp; *k && dx.nkeepenv < (int)(sizeof dx.keepenv / sizeof dx.keepenv[0]); k++) if (!strncmp(*k, "DXRUN_", 6)) dx.keepenv[dx.nkeepenv++] = *k;
    if ((v = getenv_l(envp, "DXRUN_ROOT"))) dx.root = v;
    if ((v = getenv_l(envp, "DXRUN_TRACE"))) dx.trace = (int)dx_atol(v);
    if ((v = getenv_l(envp, "DXRUN_TRACE_TS"))) dx.trace_ts = (int)dx_atol(v);
    if ((v = getenv_l(envp, "DXRUN_STRICT"))) dx.strict = (int)dx_atol(v);
    dx.bt_nr = -1; dx.logfd = 2;
    if ((v = getenv_l(envp, "DXRUN_LOG"))) {
        /* 10.INIX-670: a "%p" in the path is this dxrun's pid, so each process of a tree can log to its own file */
        char lp[512]; const char *pp = v, *q = v;
        while (*q && !(q[0] == '%' && q[1] == 'p')) q++;
        if (*q && (size_t)(q - v) < 400) { memcpy(lp, v, (size_t)(q - v)); dx_snprintf(lp + (q - v), sizeof lp - (size_t)(q - v), "%ld%s", lsys0(L_getpid), q + 2); pp = lp; }
        long fd = lsys4(L_openat, L_AT_FDCWD, pp, L_O_WRONLY | L_O_CREAT | L_O_APPEND | L_O_CLOEXEC, 0644); if (fd >= 0) dx.logfd = (int)fd;
    }
    if ((v = getenv_l(envp, "DXRUN_BT"))) dx.bt_nr = (int)dx_atol(v);
    /* 10.INIX-831 test knob (probe tests/wsysrace.rs): raise this Darwin signal on a thread once, inside dx_wsys's window */
    if ((v = getenv_l(envp, "DXRUN_TEST_WSYS_RAISE"))) dx.wsys_raise = (int)dx_atol(v);
    if ((v = getenv_l(envp, "DXRUN_QEMU"))) dx.qemu = v;
    if ((v = getenv_l(envp, "DXRUN_NOGUI")) && *v && *v != '0') dx.nogui = 1; /* 10.INIX-724 */
    dx.qemu_cpu = (v = getenv_l(envp, "DXRUN_QEMU_CPU")) ? v : DX_QEMU_CPU;
    if ((v = getenv_l(envp, "DXRUN_QEMU_TB_SIZE")) && *v) dx.qemu_tb_size = v;
    else if ((v = getenv_l(envp, "QEMU_TB_SIZE")) && *v) dx.qemu_tb_size = v;
    dx.host_pid = (u32)lsys0(L_getpid);
    dx.host_uid = (u32)lsys0(L_getuid);
    dx.host_gid = (u32)lsys0(L_getgid);
    dx.host_euid = (u32)lsys0(L_geteuid);
    dx.host_egid = (u32)lsys0(L_getegid);
    if ((v = getenv_l(envp, "DXRUN_SELF"))) dx.self_exe = v;
    if ((v = getenv_l(envp, "DXRUN_BROKER")) && *v) dx.broker = v;
    if ((v = getenv_l(envp, "DXRUN_BOOTSTRAP"))) dx.boot_gid = dx_strtoul(v, 10);
    if ((v = getenv_l(envp, "DXRUN_BOOTSTRAP_PUBLISH")) && *v) dx.boot_publish = v; /* 10.INIX-753 */
    if ((v = getenv_l(envp, "DXRUN_BOOTSTRAP_SELF")) && *v && *v != '0') dx.boot_self = 1; /* 10.INIX-688 */
    if ((v = getenv_l(envp, "DXRUN_PORTS"))) dx.ports_env = v;
    if ((v = getenv_l(envp, "DXRUN_NET"))) dx.net = (int)dx_atol(v);
    if ((v = getenv_l(envp, "DXRUN_SEED"))) { dx.seeded = 1; dx.seed = dx_strtoul(v, 10); }
    dx.simroot = getenv_l(envp, "DYLD_ROOT_PATH"); /* 10.INIX-830 */
    if (dx.simroot && dx.simroot[0] == '/') {
        dx.simrootlen = strlen(dx.simroot);
        while (dx.simrootlen > 1 && dx.simroot[dx.simrootlen - 1] == '/') dx.simrootlen--;
    } else {
        dx.simroot = NULL;
    }
    if (dx.simroot && (v = getenv_l(envp, "SIMULATOR_SHARED_RESOURCES_DIRECTORY")) && v[0] == '/') { /* 14.INIX-789 */
        dx.simdata = v;
        dx.simdatalen = strlen(v);
        while (dx.simdatalen > 1 && dx.simdata[dx.simdatalen - 1] == '/') dx.simdatalen--;
    }
    if ((v = getenv_l(envp, "DXRUN_PAC"))) dx.pac = (int)dx_atol(v);
    if ((v = getenv_l(envp, "DXRUN_PATCH_CHECK"))) dx.patch_check = (int)dx_atol(v);
    {
        /* 14.806: lower Linux scheduler priority for non-critical daemons before spawning guest threads */
        int nice_val = dx_parse_nice_env(getenv_l(envp, "DXRUN_NICE"));
        if (nice_val > 0) lsys3(L_setpriority, 0 /* PRIO_PROCESS */, 0, nice_val);
    }
    { extern void dx_pcache_env(char **); dx_pcache_env(envp); } /* 10.INIX-873 */
    dx_tmp_init(envp); /* 10.INIX-902: after the DXRUN_* settings are collected above (the owner adds DXRUN_TMP to them) */
    if ((v = getenv_l(envp, "DXRUN_NOPATCH"))) dx.nopatch = !strcmp(v, "sud") ? 2 : (int)dx_atol(v);
    if ((v = getenv_l(envp, "DXRUN_QEMU_PLUGIN")) && *v) dx.qemu_plugin = v;
    if ((v = getenv_l(envp, "DXRUN_TASKPORTS"))) dx.taskports = (int)dx_atol(v);
    if ((v = getenv_l(envp, "DXRUN_TASKTOKENS"))) dx.tasktokens = (int)dx_atol(v); /* 10.INIX-708 */
    if ((v = getenv_l(envp, "DXRUN_MEMSHARE"))) dx.memshare = (int)dx_atol(v); /* 14.INIX-936: shared memfd for memory entries (simulator input lane only) */
    if ((v = getenv_l(envp, "DXRUN_RPC_MIN_MS"))) dx.rpc_min_ms = (u32)dx_strtoul(v, 10); /* mo-4zvmmv */
    if ((v = getenv_l(envp, "DXRUN_PIDSUSPEND"))) dx.nopidsuspend = v[0] == '0' && !v[1]; /* 14.INIX-914: off only for exactly "0" */
    if ((v = getenv_l(envp, "DXRUN_FAST_BRK"))) dx.no_fast_brk = v[0] == '0' && !v[1]; /* 14.806: off only for exactly "0" */
    if ((v = getenv_l(envp, "DXRUN_NO_DYLD_FAST")) && *v && *v != '0') dx.no_dyld_fast = 1; /* 14.806: wave 6b dyld_sim altInstallName opt-out */
    if ((v = getenv_l(envp, "DXRUN_TRACE_PIDSUSPEND"))) dx.trace_pidsuspend = (int)dx_atol(v); /* 14.INIX-914 */
    if ((v = getenv_l(envp, "DXRUN_GDBSTOP"))) dx.gdbstop = (int)dx_atol(v);
    if ((v = getenv_l(envp, "DXRUN_SUSPEND"))) {
        dx.suspend = 1; dx.suspend_fd = v[0] == 'f' ? (int)dx_atol(v + 1) : -1;
        u64 set = 1ul << (18 - 1); lsys4(L_rt_sigprocmask, 0 /* SIG_BLOCK */, &set, 0, 8); /* 10.INIX-850: SIGCONT ends the hold: none lost */
    }
    if (dx.nopatch) dx.pac = 1; /* 10.INIX-686: nothing is rewritten, so the PAC instructions run on the CPU's keys: check that they sign */
    /* 7.INIX-563: DXRUN_CHILD_ENV=NAME=VALUE;NAME=VALUE... reaches Darwin children that rebuild their child's environment from scratch
     * (ibtoold for its render agent), e.g. RenderBox's RB_PRINT_TREE for the agent that renders an .icon bundle */
    if ((v = getenv_l(envp, "DXRUN_CHILD_ENV"))) {
        static char cbuf[4096]; dx_strlcpy(cbuf, v, sizeof cbuf);
        for (char *s = cbuf; *s && dx.nchildenv < 32; ) {
            char *q = s; while (*q && *q != ';') q++;
            int last = !*q; *q = 0;
            if (*s) dx.childenv[dx.nchildenv++] = s;
            if (last) break;
            s = q + 1;
        }
    }
    int i = 1;
    const char *argv0 = NULL;
    for (; i < argc && argv[i][0] == '-'; i++) {
        if (!strcmp(argv[i], "-r") && i + 1 < argc) dx.root = argv[++i];
        else if (!strcmp(argv[i], "-t")) dx.trace++;
        /* 10.INIX-777: the program's argv[0] when it is not its path (an exec keeps the caller's: bash runs as sh for "sh") */
        else if (!strcmp(argv[i], "-0") && i + 1 < argc) argv0 = argv[++i];
        else if (!strcmp(argv[i], "--")) { i++; break; }
        else usage();
    }
    if (i >= argc) usage();
    if (pagesize != 4096 && pagesize != 16384)
        dx_fatal("Linux page size %lu is incompatible with 16 KiB Darwin segments (need 4 KiB or 16 KiB)", pagesize);
    {   /* Apple's bzero/memset zero 64 bytes per `dc zva` without reading DCZID_EL0 */
        u64 dczid; __asm__ volatile("mrs %0, dczid_el0" : "=r"(dczid));
        if (dczid & 0x10) dx_fatal("dc zva is disabled on this CPU; Darwin code needs a 64-byte block");
        if ((dczid & 0xf) != 4)
            dx_fatal("dc zva zeroes %d bytes on this CPU; Darwin code assumes 64 (under qemu use -cpu %s)", 4 << (dczid & 0xf), DX_QEMU_CPU);
    }
    if (dx.pac) {   /* 10.INIX-676: PACIA1716 is in the hint space, a NOP without FEAT_PAuth: a pointer it leaves unchanged means no keys sign.
                     * 10.INIX-703: with 48-bit user addresses and TBI the code is only 7 bits, so one signature is all zero for about 1 key in
                     * 128 (qemu draws the keys at random per process): the check refused such runs. Eight modifiers must all leave it unchanged. */
        int signs = 0;
        for (u64 m = 0x676; m < 0x676 + 8 && !signs; m++) {
            register u64 x17 __asm__("x17") = 0x100004000ul, x16 __asm__("x16") = m;
            __asm__ volatile(".inst 0xd503211f" : "+r"(x17) : "r"(x16)); /* pacia1716 */
            signs = x17 != 0x100004000ul;
        }
        if (!signs)
            dx_fatal("DXRUN_PAC=1 needs FEAT_PAuth with the keys enabled (this CPU signs nothing; under qemu use -cpu %s)", DX_QEMU_CPU);
    }
    if (dx.nopatch == 2) {
        /* 10.INIX-701: no plugin. The kernel (or qemu-user, which emulates the prctl) sends every svc made outside dxrun's image to
         * dxrun's SIGSYS handler. Nothing reads or rewrites the svc. mrs TPIDRRO_EL0 / TPIDR_EL0 are not handled in this mode: AArch64
         * Linux holds TPIDRRO_EL0 at 0 for user tasks and gives user code no way to set it (docs/research/inix-701-dxrun-pac-native.md). */
        long sr = dx_sud_on();
        if (sr < 0)
            dx_fatal("DXRUN_NOPATCH=sud needs syscall user dispatch (prctl PR_SET_SYSCALL_USER_DISPATCH): this kernel answered %ld "
                     "(Linux has it for x86 only; qemu-user emulates it for every target)", sr);
    } else if (dx.nopatch) nopatch_register(vdso);
    if (dx.self_exe && dx.self_exe[0] != '/') { /* a spawned dxrun may start in another directory */
        char *ae = dx_alloc(4096);
        long n = lsys4(L_readlinkat, L_AT_FDCWD, "/proc/self/exe", ae, 4095);
        if (n > 0 && ae[0] == '/') { ae[n] = 0; dx.self_exe = ae; } /* qemu-user answers with the guest program, dxrun */
        else if (lsys2(L_getcwd, ae, 4096) >= 0) { size_t cl = strlen(ae); dx_snprintf(ae + cl, 4096 - cl, "/%s", dx.self_exe); dx.self_exe = ae; }
    }
    if (dx.root && dx.root[0] != '/') { /* the root must be absolute: paths read back from the kernel are compared with it */
        char *ar = dx_alloc(4096);
        if (lsys2(L_getcwd, ar, 4096) < 0) dx_fatal("getcwd failed");
        size_t cl = strlen(ar);
        dx_snprintf(ar + cl, 4096 - cl, "/%s", dx.root);
        dx.root = ar;
    }
    if (dx.root) { dx.rootlen = strlen(dx.root); while (dx.rootlen > 1 && dx.root[dx.rootlen - 1] == '/') dx.rootlen--; }
    /* 10.INIX-900: DXRUN_NOPATCH runs Apple's code as shipped. A root whose cache mkroot.py patched (patch, unpac, prebind, jitperm; the jitperm
     * marker is the one mark they leave) holds svc, mrs and PAC rewrites that the plugin does not expect: dyld then dies at its first TSD read
     * (SIGSEGV, fault address 0x8) or at a PAC check of /bin/echo (FPAC). Refuse it with the reason, as for a missing plugin. */
    if (dx.nopatch && dx.root) {
        char mk[4200];
        dx_snprintf(mk, sizeof mk, "%s/System/Library/dyld/.inix-jitperm", dx.root);
        if (lsys3(L_faccessat, (u64)-100, mk, 0) == 0)
            dx_fatal("DXRUN_NOPATCH needs a root whose shared cache is as Apple shipped it (mkroot.py extract only), but %s/System/Library/dyld "
                     "was patched (mkroot.py patch, unpac, prebind, jitperm): its programs would crash in dyld. Use an extract-only root "
                     "(docs/research/inix-900-nopatch-lldb705.md)", dx.root);
    }
    dx_userfolders(); /* 14.INIX-814: confstr's /var/folders/XX/NAME/{0,T,C} */

    u64 freq;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(freq));
    dx.host_cntfrq = (u32)freq;
    DX_TRACE(1, "dxrun: host counter %lu Hz, Mach %lu Hz (%u/%u ns), page size %lu\n",
             freq, DX_MACH_HZ, DX_TIMEBASE_NUMER, DX_TIMEBASE_DENOM, pagesize);
    u64 cpus[16] = { 0 };
    long cl = lsys3(L_sched_getaffinity, 0, sizeof cpus, cpus);
    int aff_ncpu = 0;
    for (long k = 0; k < cl / 8; k++) aff_ncpu += __builtin_popcountl(cpus[k]);
    if (cl > 0) {
        /* 14.806 Pass 11: pin background LaunchAngels to one shared core before spawning threads
         * so their combined cgroup quota draw cannot exceed 1 core. */
        int pin_cpu = dx_pick_cpu_pin(cpus, (size_t)(cl / 8), getenv_l(envp, "DXRUN_CPU_PIN"));
        if (pin_cpu >= 0 && pin_cpu < (int)(sizeof cpus * 8)) {
            u64 pin_mask[16] = { 0 };
            pin_mask[pin_cpu / 64] = 1ull << (pin_cpu % 64);
            lsys3(L_sched_setaffinity, 0, sizeof pin_mask, pin_mask);
        }
    }
    int cg_ncpu = 0;
    {
        char cbuf[64];
        long cfd = lsys4(L_openat, (u64)-100, "/sys/fs/cgroup/cpu.max", 0, 0);
        if (cfd >= 0) {
            long cn = lsys3(L_read, (u64)cfd, cbuf, sizeof cbuf);
            lsys1(L_close, (u64)cfd);
            if (cn > 0) cg_ncpu = dx_parse_cpu_max(cbuf, (size_t)cn);
        }
    }
    dx.ncpu = dx_effective_ncpu(aff_ncpu, cg_ncpu, dx_parse_ncpu_env(getenv_l(envp, "DXRUN_NCPU")));
    u64 host_mem = 0;
    u64 si[16]; if (lsys1(L_sysinfo, si) == 0) host_mem = si[4] * (u32)si[13]; /* totalram * mem_unit */
    u64 cg_mem = 0;
    {
        char mbuf[64];
        long mfd = lsys4(L_openat, (u64)-100, "/sys/fs/cgroup/memory.max", 0, 0);
        if (mfd >= 0) {
            long mn = lsys3(L_read, (u64)mfd, mbuf, sizeof mbuf);
            lsys1(L_close, (u64)mfd);
            if (mn > 0) cg_mem = dx_parse_mem_max(mbuf, (size_t)mn);
        }
    }
    dx.memsize = dx_effective_memsize(host_mem, cg_mem);

    { u64 zero[2] = { 0, 0 }; lsys4(L_prlimit64, 0, 4 /* RLIMIT_CORE */, zero, 0); } /* qemu-user would dump the whole reserved address space */
    dx_commpage_init();
    dx_threads_init();
    /* 10.INIX-670: the bootstrap server's messages carry launchd's audit pid (1), as libxpc expects of pipe replies */
    /* 14.INIX-892: DXRUN_LAUNCHD names one program, or several with commas (wshost serves its client's look-ups and forwards the rest to lshost: both are launchd to a client) */
    if ((v = getenv_l(envp, "DXRUN_LAUNCHD")) && i < argc) {
        size_t n = strlen(argv[i]);
        for (const char *q = v; *q; ) {
            const char *e = q; while (*e && *e != ',') e++;
            if ((size_t)(e - q) == n && !memcmp(q, argv[i], n)) dx.audit_pid = 1;
            q = *e ? e + 1 : e;
        }
    }
    /* 12.INIX-677: DXRUN_ROOT_PROGS=PROG,PROG...: these programs see uid 0, as the daemons launchd starts as root */
    if ((v = getenv_l(envp, "DXRUN_ROOT_PROGS")) && i < argc) {
        size_t n = strlen(argv[i]); dx.root_progs = v;
        for (const char *q = v; *q; ) {
            const char *e = q; while (*e && *e != ',') e++;
            if ((size_t)(e - q) == n && !memcmp(q, argv[i], n)) dx.as_root = 1;
            q = *e ? e + 1 : e;
        }
    }
    dx_mach_init();
    dx_install_trap_handler();

    /* main executable */
    const char *prog = argv[i];
    const char *basename = strrchr(prog, '/');
    if (!strcmp(basename ? basename + 1 : prog, "backboardd"))
        dx_mktimer_cadence(getenv_l(envp, "INIX_SB_CADENCE_DIR"), getenv_l(envp, "INIX_SB_CADENCE_START"));
    char hp[4096];
    char *dpath = dx_alloc(4096);
    if (prog[0] != '/') {
        char cwd[4096];
        long r = lsys2(L_getcwd, cwd, sizeof cwd);
        if (r < 0) dx_fatal("getcwd failed");
        dx_snprintf(dpath, 4096, "%s/%s", cwd, prog);
        dx_darwinpath(dpath);
    } else dx_strlcpy(dpath, prog, 4096);
    dx_hostpath(dpath, hp, sizeof hp);
    struct dx_image exe, dyld;
    /* 10.INIX-835: the first program needs the execute permission, as a Mac shell's exec (EACCES: "Permission denied", exit 126); posix_spawn and
     * execve test it already (10.INIX-832). A missing program still fails below (127). dyld is not tested (its file is 0444 in a root, as on a Mac). */
    if (lsys4(L_faccessat, L_AT_FDCWD, hp, 0, 0) == 0 && lsys4(L_faccessat, L_AT_FDCWD, hp, 1 /* X_OK */, 0) < 0) {
        char m[4200]; int n = dx_snprintf(m, sizeof m, "dxrun: %s: Permission denied\n", prog);
        lsys3(L_write, 2, m, n < (int)sizeof m ? n : (int)sizeof m - 1);
        dx_tmp_cleanup(); /* 10.INIX-902 */
        lsys1(L_exit_group, 126);
    }
    int r = dx_load_macho(hp, 0, 0, &exe);
    if (r < 0) dx_fatal("cannot load %s (%s): error %d", prog, hp, r);
    dx_exec_path = dpath;
    /* 10.INIX-701: XNU runs a program whose cpusubtype does not use pointer authentication (arm64, not arm64e) with user JOP disabled
     * (bsd/kern/kern_exec.c: IMGPF_NOJOP, ml_task_set_disable_user_jop): the arm64e shared cache's PAC instructions then neither sign
     * nor fail, so an arm64 program's unsigned pointers pass the cache's authentication. Linux gives the same with
     * PR_PAC_SET_ENABLED_KEYS (all four address keys off). Here for DXRUN_NOPATCH and an arm64 program (nothing is unpac'd); the default mode follows below. Stock qemu-user lacks the prctl;
     * 10.INIX-703's pinned qemu (scripts/darwinuser/qemu, local patch 0001) has it. */
    if (dx.nopatch && (((u32 *)exe.base)[2] & 0x00ffffffu) != 2 /* CPU_SUBTYPE_ARM64E */) {
        long kr = lsys6(L_prctl, 60 /* PR_PAC_SET_ENABLED_KEYS */, 0xf /* APIA APIB APDA APDB */, 0, 0, 0, 0);
        if (kr < 0)
            dx_fatal("DXRUN_NOPATCH: %s is arm64, not arm64e; XNU runs it with its PAC keys disabled, and this kernel cannot disable them "
                     "(PR_PAC_SET_ENABLED_KEYS answered %ld; stock qemu-user does not implement it: QEMU=the pinned build of "
                     "scripts/darwinuser/qemu/build.sh, 10.INIX-703)", prog, kr);
    }
    /* 14.INIX-814 G12: the same in the default mode, for every Darwin process (arm64e too). The root's images are unpac'd (mkroot.py unpac, and
     * dx_patch_text for the rest), so nothing signs a pointer, but code written at run time is not: JavaScriptCore's JIT authenticates with
     * blrab and autia*. With the keys on, qemu's FPAC faults on the unsigned pointers (SIGILL). XNU runs such code with the keys off. Linux keeps the
     * enabled keys across fork and resets them on exec, so every dxrun start calls this. Without the prctl (stock qemu-user, an old kernel) the
     * run goes on as before. DXRUN_PAC=1 keeps the keys on: its code signs and authenticates. */
    if (!dx.nopatch && !dx.pac) {
        long kr = lsys6(L_prctl, 60 /* PR_PAC_SET_ENABLED_KEYS */, 0xf, 0, 0, 0, 0);
        if (kr < 0) DX_TRACE(1, "dxrun: PR_PAC_SET_ENABLED_KEYS answered %ld: the PAC keys stay on (stock qemu-user lacks the prctl)\n", kr);
    }
    /* 10.INIX-676: a static executable (no LC_LOAD_DYLINKER, an LC_UNIXTHREAD entry) starts at its own entry point, as XNU starts one:
     * no dyld and no shared cache. Only the PAC probe of scripts/darwinuser/pac676.py is one. */
    int is_static = !exe.dylinker[0];
    if (is_static && (exe.has_main || !exe.entry)) dx_fatal("%s has no LC_LOAD_DYLINKER and no LC_UNIXTHREAD entry", prog);
    memset(&dyld, 0, sizeof dyld);
    if (!is_static) {
        char dyp[4096];
        dx_hostpath(exe.dylinker, dyp, sizeof dyp);
        r = dx_load_macho(dyp, 0, 1, &dyld);
        if (r < 0) dx_fatal("cannot load dyld %s (%s): error %d", exe.dylinker, dyp, r);
    }
    dx.exe_base = exe.base; dx.dyld_base = is_static ? 0 : dyld.base;

    /* Darwin main thread stack: 8 MiB + guard, like the kernel's default */
    u64 ssize = 8ul << 20, guard = 0x4000;
    long st = lsys6(L_mmap, 0, ssize + guard, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_NORESERVE, -1, 0);
    if (st < 0 && st > -4096) dx_fatal("stack mmap failed");
    lsys3(L_mprotect, st, guard, PROT_NONE);
    u64 top = (u64)st + ssize + guard;

    /* environment: the host's, plus private shared region mode (dyld maps the cache itself) */
    int nenv = 0; for (e = envp; *e; e++) nenv++;
    char **denv = dx_alloc((nenv + 10) * sizeof(char *));
    int ne = 0;
    /* 10.INIX-663: DXRUN_GUEST_ENV=NAME:NAME:... keeps this dxrun's own settings (DXRUN_*) and the named host variables out of the
     * Darwin program's environment, so that a simulator process sees the environment CoreSimulator gives it and nothing of the host
     * that runs it (scripts/darwinuser/simctl.py). The DXRUN_* settings still reach Darwin children through dx.keepenv. */
    const char *hide = getenv_l(envp, "DXRUN_GUEST_ENV");
    /* 10.INIX-922: the first Darwin process of a run gets what a Mac process has. TMPDIR is the per-user temp directory (Mac run 45620912480:
     * confstr's string, with its slash) when the host has none. PATH keeps the host's entries, as a CI job on the Mac keeps the runner's (the Mac
     * record docs/research/artifacts/inix-751/mac-oracle.txt: the runner's entries, then launchd's default tail), so a Darwin program that runs
     * a host tool by name (a stand-in codesign, cargo) still finds it, and a plist PATH of launchctl.py stays. dxrun adds /bin and /sbin when the
     * host PATH lacks them (a Linux host lists /usr/bin only): `cat` by name is then the root's /bin/cat (path.c root_has_it_elsewhere gives
     * the Linux /usr/bin/cat of the host ENOENT). With no PATH at all it is launchd's default, /usr/bin:/bin:/usr/sbin:/sbin. A child dxrun
     * finds DXRUN_DARWIN_ENV (handed on through dx.keepenv) and keeps its parent's environment as the program made it. Left alone: a run with no
     * root (Darwin paths are host paths) and a simulator program (CoreSimulator gives its environment). */
    int first = !getenv_l(envp, "DXRUN_DARWIN_ENV") && dx.root && !getenv_l(envp, "DYLD_ROOT_PATH");
    int saw_path = 0;
    if (dx.nkeepenv < (int)(sizeof dx.keepenv / sizeof dx.keepenv[0])) dx.keepenv[dx.nkeepenv++] = "DXRUN_DARWIN_ENV=1";
    for (e = envp; *e; e++) {
        if (!strcmp(*e, DX_QEMU_NOPATH)) continue; /* 10.INIX-931: the setting run.sh gives qemu, not the program's */
        if (hide) {
            if (!strncmp(*e, "DXRUN_", 6)) continue;
            size_t l = 0; while ((*e)[l] && (*e)[l] != '=') l++;
            int hit = 0;
            for (const char *h = hide; *h && !hit; ) {
                const char *q = h; while (*q && *q != ':') q++;
                if ((size_t)(q - h) == l && !strncmp(h, *e, l)) hit = 1;
                h = *q ? q + 1 : q;
            }
            if (hit) continue;
        }
        /* 10.INIX-705: the host shell's PWD names the working directory by its host path; under the root that is a Darwin path less
         * the root (LLVM's current_path takes PWD when it names "."; lldb printed "Current executable set to '<root>/...'") */
        if (!strncmp(*e, "PWD=", 4) && dx.root) {
            char *c = dx_strdup(*e + 4); dx_darwinpath(c);
            if (strcmp(c, *e + 4)) { size_t cl = strlen(c); char *w = dx_alloc(cl + 5); memcpy(w, "PWD=", 4); memcpy(w + 4, c, cl + 1); denv[ne++] = w; dx_free(c); continue; }
            dx_free(c);
        }
        if (first && !strncmp(*e, "PATH=", 5)) {
            saw_path = 1;
            const char *p = *e + 5; size_t pl = strlen(p);
            int has_bin = 0, has_sbin = 0;
            for (const char *s = p; ; ) {
                const char *q = s; while (*q && *q != ':') q++;
                if (q - s == 4 && !strncmp(s, "/bin", 4)) has_bin = 1;
                if (q - s == 5 && !strncmp(s, "/sbin", 5)) has_sbin = 1;
                if (!*q) break;
                s = q + 1;
            }
            if (!has_bin || !has_sbin) {
                char *w = dx_alloc(pl + 5 + 12);
                memcpy(w, "PATH=", 5); memcpy(w + 5, p, pl); size_t o = 5 + pl;
                if (!has_bin) { if (pl) w[o++] = ':'; memcpy(w + o, "/bin", 4); o += 4; }
                if (!has_sbin) { w[o++] = ':'; memcpy(w + o, "/sbin", 5); o += 5; }
                w[o] = 0; denv[ne++] = w; continue;
            }
        }
        denv[ne++] = *e;
    }
    if (first) {
        const char *td;
        if (!saw_path) denv[ne++] = "PATH=/usr/bin:/bin:/usr/sbin:/sbin";
        if (!getenv_l(envp, "TMPDIR") && (td = dx_user_tmpdir())) { /* the string is "/var/folders/XX/NAME/T/": under the root, as confstr's */
            char *kv = dx_alloc(strlen(td) + 8); dx_snprintf(kv, strlen(td) + 8, "TMPDIR=%s", td); denv[ne++] = kv;
        }
    }
    /* a simulator program (DYLD_ROOT_PATH) has no host cache: dyld_sim maps the simulator cache itself, and the macOS dyld halts on `private` for it */
    if (!getenv_l(envp, "DYLD_SHARED_REGION") && !getenv_l(envp, "DYLD_ROOT_PATH")) denv[ne++] = "DYLD_SHARED_REGION=private";
    dx.sim = getenv_l(envp, "DYLD_ROOT_PATH") != NULL;
    denv[ne] = NULL;
    dx_environ = denv;

    /* 10.INIX-770: executable_path holds a whole path (XNU: up to MAXPATHLEN). In a 256-byte slot an app deep in a device's
     * Containers/Bundle/Application tree lost its tail, so CFBundle took the container directory as the main bundle (bundle ID nil). */
    char apple[9][256], apple_exe[4096 + 32];
    int na = 0;
    dx_snprintf(apple_exe, sizeof apple_exe, "executable_path=%s", dpath); na++;
    dx_snprintf(apple[na++], 256, "ptr_munge=0x%lx", rnd64() & 0x0000fffffffffff0ul);
    dx_snprintf(apple[na++], 256, "main_stack=0x%lx,0x%lx,0x%lx,0x%lx", top, ssize, (u64)st, ssize + guard);
    dx_snprintf(apple[na++], 256, "th_port=0x%x", dx_self()->port);
    dx_snprintf(apple[na++], 256, "stack_guard=0x%lx", rnd64() & ~0xfful);
    dx_snprintf(apple[na++], 256, "malloc_entropy=0x%lx,0x%lx", rnd64(), rnd64());
    dx_snprintf(apple[na++], 256, "arm64e_abi=os");
    /* 10.INIX-660: libmalloc of the iOS 27 simulator halts without it (launchd_sim): two 16-digit hex words, neither zero */
    dx_snprintf(apple[na++], 256, "executable_boothash=%016lx%016lx", rnd64() | 1, rnd64() | 1);

    /* copy strings to the top of the stack, then the pointer block: mh, argc, argv, 0, envp, 0, apple, 0 */
    int dargc = argc - i;
    char *sp_s = (char *)top;
    char **sargv = dx_alloc((dargc + 1) * sizeof(char *));
    char **senv = dx_alloc((ne + 1) * sizeof(char *));
    char **sapple = dx_alloc(10 * sizeof(char *));   /* not on this stack: dx_stack_apple points into it for good */
#define PUSHSTR(dst, s) do { size_t _l = strlen(s) + 1; sp_s -= _l; memcpy(sp_s, s, _l); dst = sp_s; } while (0)
    char *execstr; PUSHSTR(execstr, dpath);
    for (int k = 0; k < dargc; k++) PUSHSTR(sargv[k], k == 0 ? (argv0 ? argv0 : argv[i]) : argv[i + k]);
    for (int k = 0; k < ne; k++) PUSHSTR(senv[k], denv[k]);
    for (int k = 0; k < na; k++) PUSHSTR(sapple[k], k == 0 ? apple_exe : apple[k]);
    (void)execstr;
    dx_stack_argc = dargc; dx_stack_argv = sargv; dx_stack_envc = ne; dx_stack_envp = senv;
    dx_stack_applec = na - 1; dx_stack_apple = sapple + 1; /* not executable_path= */
    u64 *p = (u64 *)((u64)sp_s & ~15ul);
    int nptr = (is_static ? 1 : 2) + dargc + 1 + ne + 1 + na + 1;  /* a static program finds argc at sp: no mach header for dyld */
    p -= nptr; p = (u64 *)((u64)p & ~15ul);
    u64 *q = p;
    if (!is_static) *q++ = exe.base;
    *q++ = (u64)dargc;
    for (int k = 0; k < dargc; k++) *q++ = (u64)sargv[k];
    *q++ = 0;
    for (int k = 0; k < ne; k++) *q++ = (u64)senv[k];
    *q++ = 0;
    for (int k = 0; k < na; k++) *q++ = (u64)sapple[k];
    *q++ = 0;

    dx_thread_altstack();
    DX_TRACE(1, "dxrun: entering dyld at 0x%lx, sp 0x%lx\n", dyld.entry, (u64)p);
    wr_tpidr(0);
    /* 10.INIX-750, 10.INIX-850: POSIX_SPAWN_START_SUSPENDED (xnu: the task is created with a suspend count of 1). The program and dyld are
     * mapped and nothing Darwin has run: the parent's proc_pidinfo sees the images. On the Mac the hold is a task suspend count, not a
     * signal: the parent's waitpid sees no stop and the program no SIGCONT. On the Mac SIGCONT ends the hold and pid_resume does not (EPERM;
     * Mac record, as root too): the process waits for SIGCONT, blocked from dxrun's start, so none is lost. The suspend count and
     * pid_suspend/pid_resume from other processes: ctl.c. */
    { extern void dx_ctl_start(int hold); dx_ctl_start(dx.suspend); }
    if (dx.suspend) {
        DX_TRACE(1, "dxrun: suspended before the first instruction (POSIX_SPAWN_START_SUSPENDED)\n");
        if (dx.suspend_fd >= 0) { u8 b = 1; lsys3(L_write, dx.suspend_fd, &b, 1); lsys1(L_close, dx.suspend_fd); }
        u64 set = 1ul << (18 - 1) /* SIGCONT */; u8 si[128];
        while (lsys4(L_rt_sigtimedwait, &set, si, 0, 8) == -4)
            continue;
        lsys4(L_rt_sigprocmask, 1 /* SIG_UNBLOCK */, &set, 0, 8);
        extern void dx_ctl_unhold(void); dx_ctl_unhold();
        DX_TRACE(1, "dxrun: SIGCONT: running\n");
    }
    if (is_static) { DX_TRACE(1, "dxrun: entering static executable at 0x%lx\n", exe.entry); dx_jump(exe.entry, (u64)p, 0, 0, 0, 0, 0, 0); }
    if ((v = getenv_l(envp, "DXRUN_PROBE"))) { extern void dx_probe_arm(u64); dx_probe_arm(dyld.base + dx_strtoul(v, 16)); }
    /* 10.INIX-705: started for a debugger (POSIX_SPAWN_START_SUSPENDED under DXRUN_TASKPORTS): dyld and the program are mapped, nothing
     * Darwin has run; the debugger sees this stop as the suspended task at dyld's entry (dbg.c) */
    if (dx.gdbstop) { extern void dx_dbg_entry_stop(u64 pc, u64 sp); dx_dbg_entry_stop(dyld.entry, (u64)p); }
    dx_jump(dyld.entry, (u64)p, 0, 0, 0, 0, 0, 0);
}
