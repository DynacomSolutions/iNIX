/* Commpage, clocks and sysctl. */
#include "dx.h"

u64 dx_hwcap, dx_hwcap2;
const char *dx_osversion = "25G83";    /* kern.osversion: ProductBuildVersion of the image's SystemVersion.plist (macOS 26.6.2) */
const char *dx_osrelease = "25.6.0";   /* kern.osrelease: the Darwin release of macOS 26.6 */
const char *dx_osproductversion = "26.6.2";

#define COMM_RW 0x0000000FFFFFC000ul
#define COMM_RO 0x0000000FFFFF4000ul

static u8 *comm_rw_alias;
static int comm_tod_enabled;
DX_LOCK(tod_lock);

u64 dx_mach_absolute_time(void)
{
    if (!dx.host_cntfrq) {
        struct l_timespec ts;
        if (lsys2(L_clock_gettime, 1 /* CLOCK_MONOTONIC */, &ts) < 0) dx_fatal("no monotonic clock");
        return (u64)ts.tv_sec * DX_MACH_HZ + dx_time_scale(ts.tv_nsec, DX_NSEC_PER_SEC, DX_MACH_HZ);
    }
    u64 v;
    __asm__ volatile("isb; mrs %0, cntvct_el0" : "=r"(v));
    return dx_time_scale(v, dx.host_cntfrq, DX_MACH_HZ);
}

void dx_commpage_refresh_tod(const struct l_timespec *rt, u64 tick)
{
    if (!comm_tod_enabled || !comm_rw_alias || !rt) return;
    u64 sec = (u64)rt->tv_sec;
    u64 nsec = (u64)rt->tv_nsec;
    if (nsec >= 1000000000ul) { sec += nsec / 1000000000ul; nsec %= 1000000000ul; }
    /* floor(nsec * 2^64 / 10^9) using pure 64-bit math (no __udivti3):
     * 2^64 = 18446744073 * 10^9 + 709551616; nsec < 10^9 so nsec * 709551616 < 7.1e17 < 2^64. */
    u64 frac = nsec * 18446744073ul + (nsec * 709551616ul) / 1000000000ul;
    u64 frq = DX_MACH_HZ;
    u64 scale = 0;
    if (frq > 1) {
        u64 half_q = (1ul << 63) / frq;
        u64 half_r = (1ul << 63) % frq;
        scale = half_q * 2ul + (half_r * 2ul) / frq;
    }
    u64 *tod = (u64 *)(comm_rw_alias + 0x120);
    dx_lock(&tod_lock);
    __atomic_store_n(&tod[0], 0ul, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_RELEASE);
    __atomic_store_n(&tod[1], sec, __ATOMIC_RELAXED);
    __atomic_store_n(&tod[2], frac, __ATOMIC_RELAXED);
    __atomic_store_n(&tod[3], scale, __ATOMIC_RELAXED);
    __atomic_store_n(&tod[4], frq, __ATOMIC_RELAXED);
    __atomic_store_n(&tod[0], tick ? tick : 1ul, __ATOMIC_RELEASE);
    dx_unlock(&tod_lock);
}

void dx_commpage_forked(void)
{
    if (!comm_rw_alias) return;
    u8 *old_alias = comm_rw_alias;
    long mfd = lsys2(L_memfd_create, "dxrun-comm", 1 /* MFD_CLOEXEC */);
    if (mfd >= 0 && lsys2(L_ftruncate, (u64)mfd, 0x4000) == 0) {
        long alias = lsys6(L_mmap, 0, 0x4000, PROT_READ | PROT_WRITE, L_MAP_SHARED, (u64)mfd, 0);
        if (alias > 0) {
            memcpy((void *)alias, old_alias, 0x4000);
            long w = lsys6(L_mmap, COMM_RW, 0x4000, PROT_READ, L_MAP_SHARED | L_MAP_FIXED, (u64)mfd, 0);
            lsys1(L_close, (u64)mfd);
            if (w == (long)COMM_RW) {
                lsys2(L_munmap, (u64)old_alias, 0x4000);
                comm_rw_alias = (u8 *)alias;
                return;
            }
            lsys2(L_munmap, (u64)alias, 0x4000);
        } else {
            lsys1(L_close, (u64)mfd);
        }
    } else if (mfd >= 0) {
        lsys1(L_close, (u64)mfd);
    }
    /* Fallback: detach from parent's shared mapping so child never races parent's tod updates */
    comm_tod_enabled = 0;
    comm_rw_alias = NULL;
    lsys2(L_munmap, (u64)old_alias, 0x4000);
}

void dx_commpage_init(void)
{
    long r = lsys6(L_mmap, COMM_RO, 0x4000, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_FIXED, -1, 0);
    if (r != (long)COMM_RO) dx_fatal("cannot map the commpage RO (%lx)", r);
    u8 *ro = (u8 *)COMM_RO, *rw = NULL;
    long mfd = lsys2(L_memfd_create, "dxrun-comm", 1 /* MFD_CLOEXEC */);
    if (mfd >= 0 && lsys2(L_ftruncate, (u64)mfd, 0x4000) == 0) {
        long alias = lsys6(L_mmap, 0, 0x4000, PROT_READ | PROT_WRITE, L_MAP_SHARED, (u64)mfd, 0);
        long w = lsys6(L_mmap, COMM_RW, 0x4000, PROT_READ, L_MAP_SHARED | L_MAP_FIXED, (u64)mfd, 0);
        lsys1(L_close, (u64)mfd);
        if (alias > 0 && w == (long)COMM_RW) {
            comm_rw_alias = (u8 *)alias;
            rw = comm_rw_alias;
        } else {
            if (alias > 0) lsys2(L_munmap, (u64)alias, 0x4000);
        }
    } else if (mfd >= 0) {
        lsys1(L_close, (u64)mfd);
    }
    if (!rw) {
        long w = lsys6(L_mmap, COMM_RW, 0x4000, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_FIXED, -1, 0);
        if (w != (long)COMM_RW) dx_fatal("cannot map the commpage RW (%lx)", w);
        rw = (u8 *)COMM_RW;
    }
    memcpy(rw, "commpage 64-bit", 16);
    u64 caps = 0x40 /* kCache128 */ | 0x80 /* kFastThreadLocalStorage */ | 0x400 /* kHasVfp */ | 0x1000 /* kHasEvent */ | 0x2000 /* kHasFMA */;
    u64 h = dx_hwcap, h2 = dx_hwcap2;
    if (h & (1 << 1)) caps |= 0x100;                        /* ASIMD */
    if (h & (1 << 10)) caps |= 0x200 | 0x8;                 /* ASIMDHP, FP16 */
    if (h & (1 << 23)) caps |= 0x4000;                      /* FHM */
    if (h & (1 << 3)) caps |= 0x01000000;                   /* AES/crypto */
    if (h & (1 << 8)) caps |= 0x02000000;                   /* LSE */
    if (h & (1 << 7)) caps |= 0x04000000;                   /* CRC32 */
    if (h & (1 << 21)) caps |= 0x80000000ul;                /* SHA512 */
    if (h & (1 << 17)) caps |= 0x0000000100000000ul;        /* SHA3 */
    if (h & (1 << 14)) caps |= 0x0000000200000000ul;        /* FCMA */
    if (h & (1 << 27)) caps |= 0x0000010000000000ul;        /* FlagM */
    if (h2 & (1 << 7)) caps |= 0x0000020000000000ul;        /* FlagM2 */
    if (h & (1 << 20)) caps |= 0x0000040000000000ul;        /* DotProd */
    if (h & (1 << 12)) caps |= 0x0000080000000000ul;        /* RDM */
    if (h & (1 << 29)) caps |= 0x0000200000000000ul;        /* SB */
    if (h2 & (1 << 8)) caps |= 0x0000400000000000ul;        /* FRINTTS */
    if (h & (1 << 15)) caps |= 0x0001000000000000ul;        /* LRCPC */
    if (h & (1 << 26)) caps |= 0x0002000000000000ul;        /* LRCPC2 */
    if (h & (1 << 13)) caps |= 0x0004000000000000ul;        /* JSCVT */
    if (h & (1ul << 30)) caps |= 0x0008000000000000ul;      /* PAuth */
    if (h & (1 << 16)) caps |= 0x0010000000000000ul;        /* DPB */
    if (h2 & 1) caps |= 0x0020000000000000ul;               /* DPB2 */
    if (h & (1 << 25)) caps |= 0x0040000000000000ul;        /* LSE2 (USCAT) */
    if (h & (1 << 24)) caps |= 0x0200000000000000ul;        /* DIT */
    caps |= (u64)(dx.ncpu & 0xff) << 16;
    if (dx.ncpu == 1) caps |= 0x8000;
    *(u64 *)(rw + 0x10) = caps;
    *(u16 *)(rw + 0x1e) = 3;
    *(u32 *)(rw + 0x20) = (u32)caps;
    rw[0x22] = (u8)dx.ncpu;
    rw[0x24] = rw[0x25] = 14; ro[0x24] = ro[0x25] = 14;
    *(u16 *)(rw + 0x26) = 128;
    rw[0x2f] = 1;
    /* 14.INIX-814 G10: SPRR (byte 2) only for a macOS root whose cache has the jitperm rewrite (mkroot.py jitperm) and with the code patched.
     * 10.INIX-830: a simulator program runs the simulator cache's code, so the byte follows that cache's marker (mkroot.py simjitperm), not the macOS root's:
     * with SPRR announced and the rewrite missing, WKWebView creation hit the real `mrs S3_6_C15_C1_5` (SIGILL under qemu, pc in the shared cache). */
    if (!dx.nopatch && (dx.simroot ? 1 : dx.root != NULL)) {
        char mk[4200];
        if (dx.simroot) dx_snprintf(mk, sizeof mk, "%s/System/Library/Caches/com.apple.dyld/.inix-jitperm", dx.simroot);
        else dx_snprintf(mk, sizeof mk, "%s/System/Library/dyld/.inix-jitperm", dx.root);
        if (lsys3(L_faccessat, (u64)-100, mk, 0) == 0) rw[0x10c] = 2; /* JSC then writes JIT code in place; 0x110 and 0x118 stay 0, see patch_word */
    }
    rw[0x34] = rw[0x35] = rw[0x36] = (u8)dx.ncpu;
    rw[0x37] = 14; ro[0x37] = 14;
    *(u64 *)(rw + 0x38) = dx.memsize;
    *(u32 *)(rw + 0x80) = 0x1b588bb3; /* CPUFAMILY_ARM_FIRESTORM_ICESTORM */
    *(u64 *)(rw + 0x88) = 0;
    /* A commpage offset cannot change a frequency. For a different rate
     * libsyscall must use MACH_ARM_TRAP_ABSTIME / CONTTIME (traps -3/-4). */
    rw[0x90] = dx.host_cntfrq == DX_MACH_HZ;  /* USER_TIMEBASE_SPEC */
    rw[0x91] = rw[0x90];                    /* continuous time */
    /* The boot time in microseconds. mo-4zvmmv: Darwin's CLOCK_MONOTONIC is the time of day minus this value, and each process works it out for
     * itself, so an error here is a difference between the clocks of two processes. The time of day is read between two reads of the boot clock,
     * and the try with the shortest distance between those two counts. */
    struct l_timespec rt, up, up2;
    i64 best = 0;
    for (int i = 0; i < 8; i++) {
        lsys2(L_clock_gettime, 7 /* BOOTTIME */, &up); lsys2(L_clock_gettime, 0, &rt); lsys2(L_clock_gettime, 7, &up2);
        i64 width = (up2.tv_sec - up.tv_sec) * 1000000000l + up2.tv_nsec - up.tv_nsec;
        if (i && width >= best) continue;
        best = width;
        *(u64 *)(rw + 0xa0) = (u64)((rt.tv_sec - up.tv_sec) * 1000000000l + rt.tv_nsec - up.tv_nsec - width / 2) / 1000;
    }
    lsys2(L_clock_gettime, 0, &rt);
    u64 tick = dx_mach_absolute_time();
    *(u64 *)(rw + 0xa8) = 0;
    if (comm_rw_alias) {
        comm_tod_enabled = 1;
        dx_commpage_refresh_tod(&rt, tick);
    }
    lsys3(L_mprotect, COMM_RO, 0x4000, PROT_READ);
    if (!comm_rw_alias) lsys3(L_mprotect, COMM_RW, 0x4000, PROT_READ);
}

/* ---- sysctl ---- */
enum { T_INT, T_QUAD, T_STR, T_STRUCT };
struct sctl { const char *name; int mib[4]; int nmib; int type; i64 ival; const char *sval; };

static struct sctl *table(int *n)
{
    static struct sctl t[160];
    static int cnt;
    if (cnt) { *n = cnt; return t; }
#define I(nm, a, b, v) t[cnt++] = (struct sctl){ nm, { a, b }, (a) ? 2 : 0, T_INT, v, 0 }
#define Q(nm, a, b, v) t[cnt++] = (struct sctl){ nm, { a, b }, (a) ? 2 : 0, T_QUAD, v, 0 }
#define S(nm, a, b, v) t[cnt++] = (struct sctl){ nm, { a, b }, (a) ? 2 : 0, T_STR, 0, v }
    S("kern.ostype", 1, 1, "Darwin");
    S("kern.osrelease", 1, 2, dx_osrelease);
    I("kern.osrevision", 1, 3, 199506);
    S("kern.version", 1, 4, "Darwin Kernel Version 25.6.0: dxrun (iNIX); root:xnu/RELEASE_ARM64_T8103");
    I("kern.maxproc", 1, 6, 8000);
    I("kern.maxfiles", 1, 7, 245760);
    I("kern.argmax", 1, 8, 1048576);
    I("kern.securelevel", 1, 9, 0);
    S("kern.hostname", 1, 10, "dxrun");
    I("kern.ngroups", 1, 18, 16);
    I("kern.maxfilesperproc", 1, 29, 122880);
    I("kern.maxprocperuid", 1, 30, 5333);
    S("kern.osversion", 1, 65, dx_osversion);
    I("kern.safeboot", 1, 66, 0);
    S("kern.osproductversion", 0, 0, dx_osproductversion);
    I("kern.pthread_mutex_default_policy", 0, 0, 0); /* 10.INIX-750: as dx_bsdthread_register hands libpthread (first-fit psynch) */
    S("kern.osproductversioncompat", 0, 0, dx_osproductversion);
    I("kern.osvariant_status", 0, 0, 0);
    I("kern.secure_kernel", 0, 0, 0);
    I("kern.hv_vmm_present", 0, 0, 0);
    I("kern.wq_max_threads", 0, 0, 512);
    I("kern.wq_max_constrained_threads", 0, 0, 64);
    I("kern.num_tasks", 0, 0, 4096);
    I("kern.num_threads", 0, 0, 40960);
    I("kern.willshutdown", 0, 0, 0);
    I("kern.memorystatus_level", 0, 0, 80); /* 15.813: percentage of free memory, read by the .NET GC at start-up */
    S("kern.bootargs", 0, 0, "");
    S("kern.iossupportversion", 0, 0, "26.6");
    I("hw.ephemeral_storage", 0, 0, 0);
    I("kern.development", 0, 0, 0);
    S("kern.bootsessionuuid", 0, 0, "00000000-0000-0000-0000-000000000000");
    /* 10.INIX-731: the running kernel's UUID (xnu bsd/kern/kern_sysctl.c kern.uuid, the LC_UUID of the kernel image). logd asks for it
     * at start-up to name the kernel in its store; dxrun is the kernel here, so it is a fixed UUID of dxrun's own (version 4 form) */
    S("kern.uuid", 0, 0, "D7A00731-0000-4000-8000-445852554E00");
    I("hw.ncpu", 6, 3, dx.ncpu);
    S("hw.machine", 6, 1, "arm64");
    S("hw.model", 6, 2, "MacBookPro17,1");
    I("hw.byteorder", 6, 4, 1234);
    I("hw.pagesize", 6, 7, 16384);
    Q("hw.pagesize", 0, 0, 16384);
    I("hw.cachelinesize", 0, 0, 128);
    I("hw.l1icachesize", 0, 0, 131072);
    I("hw.l1dcachesize", 0, 0, 65536);
    I("hw.l2cachesize", 0, 0, 4194304);
    I("hw.tbfrequency", 0, 0, DX_MACH_HZ);
    Q("hw.memsize", 6, 24, (i64)dx.memsize);
    I("hw.activecpu", 6, 25, dx.ncpu);
    I("hw.physicalcpu", 0, 0, dx.ncpu);
    I("hw.physicalcpu_max", 0, 0, dx.ncpu);
    I("hw.logicalcpu", 0, 0, dx.ncpu);
    I("hw.logicalcpu_max", 0, 0, dx.ncpu);
    I("hw.nperflevels", 0, 0, 1);
    I("hw.perflevel0.physicalcpu", 0, 0, dx.ncpu);
    I("hw.perflevel0.logicalcpu", 0, 0, dx.ncpu);
    I("hw.cputype", 0, 0, 0x0100000c);
    I("hw.cpusubtype", 0, 0, 2);
    I("hw.cpufamily", 0, 0, 0x1b588bb3);
    S("machdep.cpu.brand_string", 0, 0, "Apple M1"); /* 15.814: UE FMacPlatformMisc::GetCPUBrand asserts Status == 0 */
    I("hw.cpu64bit_capable", 0, 0, 1);
    I("hw.optional.arm64", 0, 0, 1);
    I("hw.optional.neon", 0, 0, 1);
    I("hw.optional.floatingpoint", 0, 0, 1);
    I("hw.optional.arm.FEAT_PAuth", 0, 0, 1);
    I("hw.optional.arm.FEAT_LSE", 0, 0, 1);
    I("sysctl.proc_translated", 0, 0, 0);
    I("security.mac.amfi.developer_mode_status", 0, 0, 1);
    S("security.mac.sandbox.sentinel", 0, 0, ".sb-dxrun753");
    I("vm.footprint_suspend", 0, 0, 0);
    I("debug.bsdthread_flags", 0, 0, 0);
    *n = cnt;
    return t;
}

static long out_val(struct sctl *s, u64 oldp, u64 oldlenp)
{
    size_t *ol = (size_t *)oldlenp;
    if (s->type == T_STR) {
        size_t l = strlen(s->sval) + 1;
        if (!oldp) { if (ol) *ol = l; return 0; }
        if (!ol || *ol < l) { if (ol) *ol = l; return -12; }
        memcpy((void *)oldp, s->sval, l); *ol = l; return 0;
    }
    size_t l = s->type == T_QUAD ? 8 : 4;
    if (!oldp) { if (ol) *ol = l; return 0; }
    if (!ol) return -22;
    if (*ol >= 8 && s->type == T_QUAD) { *(i64 *)oldp = s->ival; *ol = 8; return 0; }
    if (*ol >= 4 && s->type == T_INT) { *(i32 *)oldp = (i32)s->ival; *ol = 4; return 0; }
    if (*ol >= 8) { *(i64 *)oldp = s->ival; *ol = 8; return 0; }
    if (*ol >= 4) { *(i32 *)oldp = (i32)s->ival; *ol = 4; return 0; }
    return -12;
}

static long kern_proc(int *mib, u32 n, u64 oldp, u64 oldlenp);

long dx_sysctl(u64 *a)
{
    int *mib = (int *)a[0]; u32 n = (u32)a[1];
    u64 oldp = a[2], oldlenp = a[3];
    if (n >= 2 && mib[0] == 0 && mib[1] == 3) { /* sysctl.name2oid */
        int cnt; struct sctl *t = table(&cnt);
        const char *nm = (const char *)a[4];
        DX_TRACE(2, "dxrun: sysctl name2oid %s\n", nm);
        for (int k = 0; k < cnt; k++) if (!strcmp(t[k].name, nm)) {
            int sm[2] = { t[k].mib[0], t[k].mib[1] };
            if (!t[k].nmib) { sm[0] = 100; sm[1] = 1000 + k; }
            size_t *ol = (size_t *)oldlenp;
            if (ol && *ol >= 8 && oldp) { memcpy((void *)oldp, sm, 8); *ol = 8; }
            return 0;
        }
        if (!strncmp(nm, "hw.optional.", 12)) { /* an unlisted CPU feature: present as 0 */
            int sm[2] = { 100, 999 }; size_t *ol = (size_t *)oldlenp;
            if (ol && *ol >= 8 && oldp) { memcpy((void *)oldp, sm, 8); *ol = 8; }
            return 0;
        }
        if (dx.taskports && !strcmp(nm, "sysctl.proc_cputype")) { /* 10.INIX-705: debugserver's cpu type of a pid (the mib then takes the pid) */
            int sm[2] = { 100, 998 }; size_t *ol = (size_t *)oldlenp;
            if (ol && *ol >= 8 && oldp) { memcpy((void *)oldp, sm, 8); *ol = 8; }
            return 0;
        }
        DX_TRACE(1, "dxrun: sysctl name2oid %s: unknown\n", nm);
        return -2;
    }
    if (n >= 2 && mib[0] == 0 && mib[1] == 4) { /* sysctl.oidfmt */
        return -2;
    }
    if (n >= 3 && mib[0] == 4 && mib[1] == 17) { /* 10.INIX-943: CTL_NET, PF_ROUTE */
        extern long dx_net_iflist(const int *mib, u32 n, u64 oldp, u64 *oldlenp);
        long r = dx_net_iflist(mib, n, oldp, (u64 *)oldlenp);
        if (r != -2000) return r;
    }
    if (n >= 3 && mib[0] == 1 && mib[1] == 14) return kern_proc(mib, n, oldp, oldlenp);
    if (n >= 3 && mib[0] == 1 && mib[1] == 49) return dx_procargs2(mib[2], oldp, oldlenp);
    if (n == 2 && mib[0] == 1 && mib[1] == 59) { /* kern.usrstack64 */
        size_t *ol = (size_t *)oldlenp; if (oldp && ol && *ol >= 8) { *(u64 *)oldp = 0x16f000000ul; *ol = 8; } return 0;
    }
    if (n == 2 && mib[0] == 1 && mib[1] == 21) { /* kern.boottime */
        size_t *ol = (size_t *)oldlenp;
        if (oldp && ol && *ol >= 16) { u64 us = *(u64 *)(COMM_RW + 0xa0); ((i64 *)oldp)[0] = (i64)(us / 1000000); ((i64 *)oldp)[1] = (i64)(us % 1000000); *ol = 16; }
        else if (ol) *ol = 16;
        return 0;
    }
    if (n == 3 && mib[0] == 100 && mib[1] == 998) { struct sctl c = { "", { 0 }, 0, T_INT, 0x0100000c, 0 }; return out_val(&c, oldp, oldlenp); } /* sysctl.proc_cputype.<pid>: CPU_TYPE_ARM64 */
    if (n == 2 && mib[0] == 100 && mib[1] == 999) { struct sctl z = { "", { 0 }, 0, T_INT, 0, 0 }; return out_val(&z, oldp, oldlenp); }
    int cnt; struct sctl *t = table(&cnt);
    for (int k = 0; k < cnt; k++) {
        if (n == 2 && ((t[k].nmib && t[k].mib[0] == mib[0] && t[k].mib[1] == mib[1]) || (mib[0] == 100 && mib[1] == 1000 + k)))
            return out_val(&t[k], oldp, oldlenp);
    }
    DX_TRACE(1, "dxrun: sysctl mib %d.%d (n=%u): unknown\n", n > 0 ? mib[0] : -1, n > 1 ? mib[1] : -1, n);
    return -2;
}

long dx_sysctlbyname(u64 *a)
{
    const char *nm = (const char *)a[0];
    u64 oldp = a[2], oldlenp = a[3];
    int cnt; struct sctl *t = table(&cnt);
    for (int k = 0; k < cnt; k++) if (!strcmp(t[k].name, nm)) return out_val(&t[k], oldp, oldlenp);
    if (!strcmp(nm, "kern.boottime")) { int m[2] = { 1, 21 }; u64 b[6] = { (u64)m, 2, oldp, oldlenp, 0, 0 }; return dx_sysctl(b); }
    if (!strncmp(nm, "hw.optional.", 12)) { struct sctl z = { "", { 0 }, 0, T_INT, 0, 0 }; return out_val(&z, oldp, oldlenp); }
    DX_TRACE(1, "dxrun: sysctlbyname %s: unknown\n", nm);
    return -2;
}

/* 10.INIX-724: the Darwin processes of this host for kern.proc.all: every process whose Linux command line runs dxrun (as
 * bsd.c's cs_path_of reads it), and this one. debugserver lists them (DNBGetAllInfos) after a refused task_for_pid to tell lldb why
 * it could not attach; with no entry it answered "no such process" where the Mac answers that the session is non-interactive. */
/* 10.INIX-851: whether process PID is another dxrun: bsd.c's test (the same file as this dxrun, or an ELF file with its .note.dxrun; also a
 * zombie leader through a live thread), not an argv word ending in "dxrun", which a renamed dxrun (ci.py's lane, DXRUN_SELF) does not have */
static int is_dxrun_pid(int pid) { return dx_peer_program(pid) != 0; }
static void fill_kinfo(u8 *k, int pid)
{
    memset(k, 0, 648);
    *(i32 *)(k + 0x28) = pid;            /* kp_proc.p_pid */
    *(i32 *)(k + 0x20) = 0x4004;         /* p_flag P_LP64|... */
    k[0x24] = 2;                          /* p_stat SRUN */
    *(u32 *)(k + 0x184 + 0x4) = (u32)lsys0(L_getuid);
    *(u32 *)(k + 0x1a4) = (u32)lsys0(L_geteuid); /* 10.INIX-724: kp_eproc.e_ucred.cr_uid (debugserver compares it with its own) */
}
static long kern_proc_all(u64 oldp, u64 oldlenp)
{
    size_t *ol = (size_t *)oldlenp;
    int pids[1024]; int np = 0; pids[np++] = (int)lsys0(L_getpid);
    long dfd = lsys4(L_openat, L_AT_FDCWD, "/proc", L_O_DIRECTORY, 0);
    if (dfd >= 0) {
        u8 lb[4096]; long r;
        while (np < 1024 && (r = lsys3(L_getdents64, dfd, lb, sizeof lb)) > 0)
            for (long q = 0; q < r && np < 1024; q += *(u16 *)(lb + q + 16)) {
                const char *nm = (const char *)lb + q + 19;
                if (nm[0] < '0' || nm[0] > '9') continue;
                int pid = (int)dx_atol(nm);
                if (pid != pids[0] && is_dxrun_pid(pid)) pids[np++] = pid;
            }
        lsys1(L_close, dfd);
    }
    if (!oldp) { if (ol) *ol = (size_t)(np + 16) * 648; return 0; }
    if (!ol) return -14;
    size_t room = *ol / 648; if ((size_t)np > room) np = (int)room;
    for (int i = 0; i < np; i++) fill_kinfo((u8 *)oldp + (size_t)i * 648, pids[i]);
    *ol = (size_t)np * 648;
    return 0;
}

/* kern.proc.pid: struct kinfo_proc (648 bytes on arm64); only the fields tools read are filled */
static long kern_proc(int *mib, u32 n, u64 oldp, u64 oldlenp)
{
    size_t *ol = (size_t *)oldlenp;
    if (n >= 3 && mib[2] == 0 /* KERN_PROC_ALL */) return kern_proc_all(oldp, oldlenp);
    if (n < 4 || mib[2] != 1 /* KERN_PROC_PID */) { if (ol) *ol = 0; return 0; }
    int pid = mib[3];
    int self = (long)pid == lsys0(L_getpid);
    if (!oldp) { if (ol) *ol = 648; return 0; }
    if (!ol || *ol < 648) return -12;
    u8 *k = (u8 *)oldp; memset(k, 0, 648);
    /* 10.INIX-777: the named process's own parent, ids, state and start time (dx_procstat), not this one's */
    struct dx_pstat ps;
    if (dx_procstat(pid, &ps)) {
        if (!self) { *ol = 0; return 0; }
        ps.ppid = (int)lsys0(L_getppid); ps.ruid = (u32)lsys0(L_getuid); ps.euid = (u32)lsys0(L_geteuid);
    }
    *(u64 *)(k + 0x0) = ps.start_sec; *(i32 *)(k + 0x8) = (i32)ps.start_usec; /* kp_proc.p_starttime */
    *(i32 *)(k + 0x28) = pid;            /* kp_proc.p_pid */
    *(i32 *)(k + 0x20) = 0x4004;         /* p_flag P_LP64|... */
    k[0x24] = ps.zombie ? 5 : (ps.state == 'T' || ps.state == 't') ? 4 : 2; /* p_stat SZOMB, SSTOP, SRUN */
    *(i32 *)(k + 0x230) = ps.ppid;       /* kp_eproc.e_ppid */
    *(u32 *)(k + 0x184 + 0x4) = ps.ruid;
    *(u32 *)(k + 0x1a4) = ps.euid;       /* 10.INIX-724: kp_eproc.e_ucred.cr_uid (debugserver compares it with its own) */
    const char *ex = self ? dx_exec_path : dx_peer_program(pid);
    if (ex) { const char *b = strrchr(ex, '/'); dx_strlcpy((char *)k + 0xf3, b ? b + 1 : ex, 17); }
    else dx_strlcpy((char *)k + 0xf3, ps.comm, 17);
    *ol = 648;
    return 0;
}

