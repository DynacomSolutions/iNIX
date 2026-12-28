/* dxrun: a Darwin user-space layer for arm64 Mach-O programs on Linux (4.INIX-596).
 *
 * dxrun is a freestanding static aarch64 Linux ELF. It plays the part of the XNU kernel for one Darwin process:
 * it maps the main executable and Apple's dyld, builds the Darwin initial stack and commpage, and serves the
 * Darwin BSD system calls and Mach traps that the program makes. On an x86_64 host it runs under stock
 * qemu-aarch64 (user mode); on an arm64 host with pointer authentication it runs natively.
 *
 * Darwin code enters the kernel with `svc #0x80` (x16 = call number). Linux would treat that as a Linux system
 * call, so every `svc #0x80` in mapped Darwin code is rewritten to `brk #DX_BRK_IMM`, which raises SIGTRAP; the
 * handler (trap.c) reads the Darwin registers from the signal frame, serves the call and returns. `mrs Xt,
 * TPIDRRO_EL0` (the Darwin thread pointer, read-only for user mode) is rewritten to `mrs Xt, TPIDR_EL0`, which
 * dxrun sets for each Darwin thread; Darwin's own `mrs Xt, TPIDR_EL0` (the CPU number) becomes `mov Xt, #0`.
 *
 * Written for iNIX from the public XNU, dyld and libpthread sources (APSL 2.0) as interface documentation; no
 * code of Darling (GPL 3) is copied. Constants and structure layouts are interface facts of the Darwin ABI.
 */
#ifndef DX_H
#define DX_H

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long u64;
typedef signed char i8;
typedef short i16;
typedef int i32;
typedef long i64;
typedef unsigned long size_t;
typedef long ssize_t;
typedef unsigned long uintptr_t;
#define NULL ((void *)0)
#define bool _Bool
#define true 1
#define false 0

#define DX_BRK_IMM 0x7dd
/* qemu's -cpu max zeroes 512 bytes per `dc zva`; Apple's bzero and memset assume Apple's 64 (and do not read
 * DCZID_EL0), so they overrun. Neoverse N2 has a 64-byte block, pointer authentication, and with
 * pauth-impdef=on its PAC is about 7 times quicker under emulation than -cpu max. */
#define DX_QEMU_CPU "neoverse-n2,pauth-impdef=on"
#define DX_BRK_INSN (0xd4200000u | (DX_BRK_IMM << 5))
/* BRK #0x7e00..0x7e3f encodes a counter read. Bit 5 selects CNTFRQ,
 * bits 0..4 select the destination register. */
#define DX_CLOCK_BRK (0xd4200000u | (0x7e00u << 5))
#define SVC80_INSN 0xd4001001u
/* 10.INIX-686: with DXRUN_NOPATCH=1 the dxtrap plugin sends each Darwin `svc` here, with the return address in x18 */
#define DX_GDB_SOCK "/tmp/dxrun-gdb.%d" /* 10.INIX-902: only without TMPDIR (tmpdir.c, dx_gdb_sock_fmt) */ /* 10.INIX-705: qemu's gdb stub for a suspended child (qemu puts the pid for %d) */
#define DXTRAP_NR 0x7dd0
#define DXTRAP_MAGIC 0x3638365041525444ul /* "DTRAP686" */
#define DXTRAP_ACK 0x6b63615041525444ul   /* "DTRAPack" */
extern u32 dx_svc_tramp[2];

/* ---- raw Linux system calls (aarch64) ---- */
static inline long lsys(long n, long a, long b, long c, long d, long e, long f)
{
    register long x8 __asm__("x8") = n;
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x3 __asm__("x3") = d;
    register long x4 __asm__("x4") = e;
    register long x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory", "cc");
    return x0;
}
#define lsys0(n) lsys(n, 0, 0, 0, 0, 0, 0)
#define lsys1(n, a) lsys(n, (long)(a), 0, 0, 0, 0, 0)
#define lsys2(n, a, b) lsys(n, (long)(a), (long)(b), 0, 0, 0, 0)
#define lsys3(n, a, b, c) lsys(n, (long)(a), (long)(b), (long)(c), 0, 0, 0)
#define lsys4(n, a, b, c, d) lsys(n, (long)(a), (long)(b), (long)(c), (long)(d), 0, 0)
#define lsys5(n, a, b, c, d, e) lsys(n, (long)(a), (long)(b), (long)(c), (long)(d), (long)(e), 0)
#define lsys6(n, a, b, c, d, e, f) lsys(n, (long)(a), (long)(b), (long)(c), (long)(d), (long)(e), (long)(f))

enum {
    L_setxattr = 5, L_lsetxattr = 6, L_fsetxattr = 7, L_getxattr = 8, L_lgetxattr = 9, L_fgetxattr = 10, L_listxattr = 11, L_llistxattr = 12, L_flistxattr = 13, L_removexattr = 14, L_lremovexattr = 15, L_fremovexattr = 16, L_getcwd = 17, L_eventfd2 = 19, L_epoll_create1 = 20, L_epoll_ctl = 21, L_epoll_pwait = 22, L_dup = 23, L_dup3 = 24,
    L_fcntl = 25, L_inotify_init1 = 26, L_ioctl = 29, L_flock = 32, L_mknodat = 33, L_mkdirat = 34, L_unlinkat = 35,
    L_symlinkat = 36, L_linkat = 37, L_renameat = 38, L_statfs = 43, L_fstatfs = 44, L_truncate = 45, L_ftruncate = 46,
    L_fallocate = 47, L_faccessat = 48, L_chdir = 49, L_fchdir = 50, L_chroot = 51, L_fchmod = 52, L_fchmodat = 53,
    L_fchownat = 54, L_fchown = 55, L_openat = 56, L_close = 57, L_pipe2 = 59, L_getdents64 = 61, L_lseek = 62,
    L_read = 63, L_write = 64, L_readv = 65, L_writev = 66, L_pread64 = 67, L_pwrite64 = 68, L_preadv = 69,
    L_pwritev = 70, L_sendfile = 71, L_pselect6 = 72, L_ppoll = 73, L_readlinkat = 78, L_newfstatat = 79, L_fstat = 80,
    L_sync = 81, L_fsync = 82, L_fdatasync = 83, L_timerfd_create = 85, L_timerfd_settime = 86, L_utimensat = 88,
    L_exit = 93, L_exit_group = 94, L_waitid = 95, L_set_tid_address = 96, L_futex = 98, L_nanosleep = 101,
    L_getitimer = 102, L_setitimer = 103, L_clock_gettime = 113, L_clock_getres = 114, L_clock_nanosleep = 115,
    L_sched_setaffinity = 122, L_sched_getaffinity = 123, L_sched_yield = 124, L_kill = 129, L_tkill = 130,
    L_tgkill = 131, L_sigaltstack = 132, L_rt_sigsuspend = 133, L_rt_sigaction = 134, L_rt_sigprocmask = 135,
    L_rt_sigpending = 136, L_rt_sigtimedwait = 137, L_rt_sigreturn = 139, L_rt_tgsigqueueinfo = 240, L_rt_sigqueueinfo = 138, L_setpriority = 140, L_getpriority = 141,
    L_setregid = 143, L_setgid = 144, L_setreuid = 145, L_setuid = 146, L_setresuid = 147, L_setresgid = 149,
    L_times = 153, L_setpgid = 154, L_getpgid = 155, L_getsid = 156, L_setsid = 157, L_getgroups = 158,
    L_setgroups = 159, L_uname = 160, L_sethostname = 161, L_getrlimit = 163, L_setrlimit = 164, L_getrusage = 165,
    L_umask = 166, L_prctl = 167, L_gettimeofday = 169, L_getpid = 172, L_getppid = 173, L_getuid = 174,
    L_geteuid = 175, L_getgid = 176, L_getegid = 177, L_gettid = 178, L_sysinfo = 179,
    L_semget = 190, L_semctl = 191, L_semtimedop = 192, L_semop = 193, L_socket = 198,
    L_socketpair = 199, L_bind = 200, L_listen = 201, L_accept = 202, L_connect = 203, L_getsockname = 204,
    L_getpeername = 205, L_sendto = 206, L_recvfrom = 207, L_setsockopt = 208, L_getsockopt = 209, L_shutdown = 210,
    L_sendmsg = 211, L_recvmsg = 212, L_munmap = 215, L_mremap = 216, L_clone = 220, L_execve = 221, L_mmap = 222,
    L_mprotect = 226, L_msync = 227, L_mlock = 228, L_munlock = 229, L_madvise = 233, L_mincore = 232, L_accept4 = 242, L_wait4 = 260,
    L_prlimit64 = 261, L_renameat2 = 276, L_getrandom = 278, L_memfd_create = 279, L_statx = 291, L_clone3 = 435,
    L_faccessat2 = 439,
};

#define L_AT_FDCWD (-100)
#define L_AT_SYMLINK_NOFOLLOW 0x100
#define L_AT_REMOVEDIR 0x200
#define L_AT_SYMLINK_FOLLOW 0x400
#define L_AT_EACCESS 0x200
#define L_AT_EMPTY_PATH 0x1000

#define L_O_WRONLY 01
#define L_O_CREAT 0100
#define L_O_EXCL 0200
#define L_O_NOCTTY 0400
#define L_O_TRUNC 01000
#define L_O_APPEND 02000
#define L_O_NONBLOCK 04000
#define L_O_DSYNC 010000
#define L_O_DIRECTORY 040000
#define L_O_NOFOLLOW 0100000
#define L_O_CLOEXEC 02000000
#define L_O_SYNC 04010000
#define L_O_PATH 010000000

#define PROT_NONE 0
#define PROT_READ 1
#define PROT_WRITE 2
#define PROT_EXEC 4
#define L_MAP_SHARED 1
#define L_MAP_PRIVATE 2
#define L_MAP_FIXED 0x10
#define L_MAP_ANON 0x20
#define L_MAP_NORESERVE 0x4000
#define L_MAP_FIXED_NOREPLACE 0x100000
#define L_MAP_FAILED ((void *)-1)

#define L_FUTEX_WAIT 0
#define L_FUTEX_WAKE 1
#define L_FUTEX_WAIT_BITSET 9
#define L_FUTEX_PRIVATE 128
#define L_FUTEX_BITSET_MATCH_ANY 0xffffffffu

#define L_SIGTRAP 5
#define L_SA_SIGINFO 4
#define L_SA_ONSTACK 0x08000000
#define L_SA_RESTART 0x10000000
#define L_SA_NODEFER 0x40000000
#define L_SA_RESETHAND 0x80000000
#define L_SA_RESTORER 0x04000000

#define L_CLONE_VM 0x100
#define L_CLONE_FS 0x200
#define L_CLONE_FILES 0x400
#define L_CLONE_SIGHAND 0x800
#define L_CLONE_THREAD 0x10000
#define L_CLONE_SYSVSEM 0x40000
#define L_CLONE_SETTLS 0x80000
#define L_CLONE_PARENT_SETTID 0x100000
#define L_CLONE_CHILD_CLEARTID 0x200000
#define L_CLONE_VFORK 0x4000

/* Linux aarch64 signal frame */
struct l_sigcontext {
    u64 fault_address;
    u64 regs[31];
    u64 sp;
    u64 pc;
    u64 pstate;
    u8 reserved[4096] __attribute__((aligned(16)));
};
struct l_stack { void *ss_sp; int ss_flags; size_t ss_size; };
struct l_ucontext {
    u64 uc_flags;
    struct l_ucontext *uc_link;
    struct l_stack uc_stack;
    u64 uc_sigmask;
    u8 unused[120];
    struct l_sigcontext uc_mcontext;
};
struct l_siginfo { int si_signo, si_errno, si_code, pad; u64 addr; u64 rest[14]; };
struct l_sigaction { void *handler; u64 flags; void *restorer; u64 mask; };
struct l_timespec { i64 tv_sec, tv_nsec; };
#include "timebase.h"
struct l_stat {
    u64 st_dev, st_ino; u32 st_mode, st_nlink, st_uid, st_gid; u64 st_rdev, pad1; i64 st_size; i32 st_blksize, pad2;
    i64 st_blocks; struct l_timespec st_atim, st_mtim, st_ctim; u32 unused[2];
};

/* ---- runtime (rt.c) ---- */
void *memset(void *d, int c, size_t n);
void *memcpy(void *d, const void *s, size_t n);
void *memmove(void *d, const void *s, size_t n);
int memcmp(const void *a, const void *b, size_t n);
size_t strlen(const char *s);
int strcmp(const char *a, const char *b);
int strncmp(const char *a, const char *b, size_t n);
char *strcpy(char *d, const char *s);
char *strchr(const char *s, int c);
char *strrchr(const char *s, int c);
size_t dx_strlcpy(char *d, const char *s, size_t n);
char *dx_strdup(const char *s);
long dx_atol(const char *s);
/* 10.INIX-777: another process (or this one) as Linux's /proc describes it, for proc_info and kern.proc.pid. 0, or -3 (ESRCH): no such process */
struct dx_pstat {
    char state;                      /* Linux's: R S D T t Z X I; zombie only when no thread of the group still runs */
    int zombie, ppid, pgid, sid, tty, tpgid, nice, xstatus, nthreads;
    u32 ruid, euid, svuid, rgid, egid, svgid;
    u64 start_sec, start_usec;       /* wall-clock start (boot time plus the start in clock ticks) */
    char comm[17];
    u64 utime, stime, vsize, rss;    /* 10.INIX-850: clock ticks (USER_HZ 100), bytes, pages (4 KB) */
};
void dx_task_basic64(int pid, u32 *o); /* 10.INIX-850: TASK_BASIC_INFO_64 (flavour 18), 10 words, from the host's /proc */
int dx_procstat(int pid, struct dx_pstat *o);
const char *dx_peer_program(int pid);
/* 10.INIX-777: a file's birth time (statx STATX_BTIME) when its file system records one; 0 when not (callers keep ctime then) */
int dx_btime(int dfd, const char *path, int lflags, struct l_timespec *ts);
u64 dx_strtoul(const char *s, int base);
void dx_printf(const char *fmt, ...);
void dx_fprintf(int fd, const char *fmt, ...);
int dx_snprintf(char *buf, size_t n, const char *fmt, ...);
__attribute__((noreturn)) void dx_fatal(const char *fmt, ...);
void *dx_alloc(size_t n);
void dx_sha1(const void *m, u64 n, u8 o[20]);    /* sha.c (10.INIX-688) */
void dx_sha256(const void *m, u64 n, u8 o[32]);
void *dx_calloc(size_t n);
void dx_free(void *p);
void *dx_realloc(void *p, size_t n);

/* 10.INIX-931: qemu-user's library prefix "/" (run.sh): qemu then takes no process-wide lock in a call that names a path, which a fork would copy held */
#define DX_QEMU_NOPATH "QEMU_LD_PREFIX=/"
typedef struct { volatile int v; } dx_lock_t;
/* 10.INIX-827: every dx_lock_t is named in the dx_locks section (DX_LOCK, DX_LOCKREF), so a fork child can find the ones still held */
struct dx_lockref { dx_lock_t *l; const char *name; };
#define DX_LOCKREF_(lk, nm, n) static const struct dx_lockref dx_lockref_##n __attribute__((used, section("dx_locks"), aligned(8))) = { &(lk), nm }
#define DX_LOCKREF2(lk, nm, n) DX_LOCKREF_(lk, nm, n)
#define DX_LOCKREF(lk, nm) DX_LOCKREF2(lk, nm, __COUNTER__)
#define DX_LOCK(x) static dx_lock_t x; DX_LOCKREF(x, #x)
void dx_fork_reset_locks(void);
void dx_lock(dx_lock_t *l);
void dx_unlock(dx_lock_t *l);
/* 10.INIX-827: lock order. A path that holds more than one of these takes them in this order: kql (the kevent tables), then ipc (the Mach
 * IPC table), then inolock (the inode-to-path table), then alock (the allocator), then valock (the address-space cursor, vm.c). Today kql
 * nests ipc and alock, ipc and inolock each nest alock, ipc and inolock are never held together, no path takes kql under any of the
 * others. valock nests none of them; ipc nests it (the Mach IPC table maps memory under its lock), which agrees with the order.
 * fork and posix_spawn take all seven in this order around the clone (spawn.c fork_locks); a path that takes them in another order would
 * deadlock with a concurrent fork. A dx_lock_t in heap memory cannot be registered (DX_LOCK, DX_LOCKREF name static objects), so a lock
 * that a fork child may find held must be static, or be taken in fork_locks. */
void dx_kq_atfork(int take); void dx_ipc_atfork(int take); void dx_ino_atfork(int take); void dx_alloc_atfork(int take); void dx_va_atfork(int take); void dx_path_atfork(int take); void dx_fs_atfork(int take);
int dx_futex_wait(volatile int *addr, int val, const struct l_timespec *ts);
int dx_futex_wake(volatile int *addr, int n);

/* ---- global configuration ---- */
struct dx_config {
    const char *root;      /* Darwin root (dyld, shared cache, Xcode); absolute Darwin paths are looked up here first */
    size_t rootlen;
    int as_root;           /* 12.INIX-677: DXRUN_ROOT_PROGS names this program: getuid/geteuid answer 0 (securityd refuses other users) */
    const char *root_progs; /* 10.INIX-730: the DXRUN_ROOT_PROGS list itself, to tell whether another process is a root program */
    u32 audit_pid;         /* 10.INIX-670: non-zero when this process speaks as launchd (DXRUN_LAUNCHD names its program) */
    int trace;             /* DXRUN_TRACE: 1 = syscalls, 2 = + Mach messages, 3 = + message bodies */
    int trace_ts;          /* 10.INIX-952: DXRUN_TRACE_TS=1 puts the host's CLOCK_MONOTONIC time (seconds.microseconds) in front of each trace line */
    int strict;            /* DXRUN_STRICT: abort on an unimplemented call */
    u32 host_cntfrq;       /* CNTFRQ_EL0, or 0 for the Linux monotonic clock */
    const char *self_exe;  /* host path of dxrun, for posix_spawn/exec */
    const char *qemu;      /* host qemu-aarch64 when running emulated (DXRUN_QEMU) */
    int bt_nr;
    int wsys_raise; /* 10.INIX-831: DXRUN_TEST_WSYS_RAISE, a Darwin signal; 0: off */
    int logfd;             /* trace output: 2, or DXRUN_LOG (a file shared by every dxrun of the process tree) */             /* DXRUN_BT: BSD call to print a backtrace at */
    const char *keepenv[32];  /* 10.INIX-873: 32 (was 16; the cache adds four). This dxrun's DXRUN_* settings, handed on to Darwin children whose environment drops them */
    int nkeepenv;
    char *childenv[32];    /* 7.INIX-563: DXRUN_CHILD_ENV entries (NAME=VALUE), added to every Darwin child's environment that lacks NAME */
    int nchildenv;
    const char *qemu_cpu;  /* its -cpu (DXRUN_QEMU_CPU, default DX_QEMU_CPU) */
    const char *qemu_tb_size; /* 14.806: QEMU TCG translation buffer size in MiB (DXRUN_QEMU_TB_SIZE / QEMU_TB_SIZE) */
    u32 host_pid;             /* 14.806: cached host pid read at startup and refreshed on fork/posix_spawn child */
    u32 host_uid, host_gid, host_euid, host_egid; /* 14.806: cached host credentials read at startup */
    int nogui;             /* 10.INIX-724: DXRUN_NOGUI=1: a session without graphic or console access (a CI runner's), see getaudit_addr */
    u64 exe_base, dyld_base; /* 10.INIX-724: mach headers of the program and of dyld, for the crash record of a fatal signal */
    int ncpu;
    u64 memsize;
    const char *boot_publish; /* 10.INIX-753: DXRUN_BOOTSTRAP_PUBLISH=FILE: the broker gid of the bootstrap port this process sets is written
                              * there, so a dxrun that is not its child can adopt it (DXRUN_BOOTSTRAP=gid): the darwin-run session */
    const char *broker;    /* DXRUN_BROKER: the machbroker socket that joins this simulator's dxrun processes (10.INIX-622) */
    const char *simroot;   /* 10.INIX-830: DYLD_ROOT_PATH of a simulator program (the commpage SPRR byte follows the simulator cache's jitperm marker) */
    size_t simrootlen;
    const char *simdata;   /* 14.INIX-789: SIMULATOR_SHARED_RESOURCES_DIRECTORY of a simulator program (/var/mobile -> simdata) */
    size_t simdatalen;
    int sim;               /* 10.INIX-783: an iOS simulator program (DYLD_ROOT_PATH in its environment) */
    u64 boot_gid;          /* DXRUN_BOOTSTRAP: broker id of the bootstrap port the parent handed on */
    const char *ports_env; /* DXRUN_PORTS: the other inherited special and registered ports, "which:gid,r0:gid" (10.INIX-659) */
    int seeded;            /* DXRUN_SEED: every random byte (apple[] entropy, getentropy) comes from this seed, not the host */
    u64 seed;
    int boot_self;         /* 10.INIX-688: DXRUN_BOOTSTRAP_SELF: dxrun owns this process's bootstrap port and answers libxpc
                            * look-ups itself (a launchd stand-in on the host side), for a standalone macOS process with no broker */
    int patch_check;       /* 10.INIX-805: DXRUN_PATCH_CHECK=1 compares the pre-filtered patch scan with the every-word scan */
    u64 patch_checked;     /* bytes compared */
    u64 patch_cached;      /* 10.INIX-873: bytes of cached segments compared with a fresh scan */
    int pac;               /* 10.INIX-676: DXRUN_PAC=1 keeps pointer authentication: loaded images are not unpac'd, the CPU's keys sign */
    int nopatch;           /* 10.INIX-686: DXRUN_NOPATCH=1 rewrites no Darwin instruction; the dxtrap qemu plugin traps svc and mrs TPIDR*.
                            * 10.INIX-701: DXRUN_NOPATCH=sud (2) traps svc with Linux syscall user dispatch instead, and leaves mrs TPIDR* alone */
    const char *qemu_plugin; /* 10.INIX-686: DXRUN_QEMU_PLUGIN, the dxtrap plugin handed on to Darwin children (qemu -plugin) */
    int net;               /* 12.INIX-698: DXRUN_NET=1: sockets reach the host's network, NECP answers a satisfied path (net.c) */
    int taskports;         /* 10.INIX-705: DXRUN_TASKPORTS=1: another process's task port (task_for_pid, dbg.c): a POSIX_SPAWN_START_SUSPENDED child runs
                            * under qemu's gdb stub, and its task, thread and vm calls, ptrace and exceptions are served through it */
    int memshare;          /* 14.INIX-936: DXRUN_MEMSHARE=1: memory entries share the maker's memfd (MAP_SHARED), MAP_MEM_NAMED_CREATE entries get a sparse memfd; off elsewhere */
    u32 rpc_min_ms;        /* mo-4zvmmv: DXRUN_RPC_MIN_MS=N: a call that sends a request and waits for its answer waits at least N ms (mach.c rpc_limit); off (0) elsewhere */
    int tasktokens;        /* 10.INIX-708: DXRUN_TASKTOKENS=1: task identity tokens (task_create_identity_token, task_identity_token_get_task_port),
                            * and this task's own task port and tokens travel through machbroker: another process's requests on them are served
                            * here (a server thread), including mach_vm_map/remap into this task of memory shared from the sender's task */
    int nopidsuspend;      /* 14.INIX-914: DXRUN_PIDSUSPEND=0 exactly (any other value, or none, leaves it on): pid_suspend answers ENOSYS (a device with no SpringBoard, see bsd.c); else it works */
    int trace_pidsuspend;  /* 14.INIX-914: DXRUN_TRACE_PIDSUSPEND=1: log each pid_suspend and pid_resume (DXRUN_TRACE=1 does too, with every system call) */
    int suspend;           /* 10.INIX-750: DXRUN_SUSPEND (POSIX_SPAWN_START_SUSPENDED without DXRUN_TASKPORTS): held before dyld until pid_resume */
    int suspend_fd;        /* 10.INIX-850: DXRUN_SUSPEND=f<N>: the parent's posix_spawn waits for one byte on descriptor N (held), else -1 */
    int gdbstop;           /* 10.INIX-705: DXRUN_GDBSTOP=1 (set by the parent for such a child): stop for the debugger before entering dyld */
    int no_fast_brk;       /* 14.806: DXRUN_FAST_BRK=0 disables the QEMU PR_INIX_SET_FAST_BRK trampoline */
    int no_dyld_fast;      /* 14.806: DXRUN_NO_DYLD_FAST=1 disables the dyld_sim matchesPath altInstallName fast path */
};
void dx_random(void *p, size_t n); /* host random bytes, or the DXRUN_SEED stream */
extern struct dx_config dx;

/* ---- paths (path.c) ---- */
int dx_hostpath(const char *dpath, char *out, size_t n);
int dx_hostpath_follow(const char *dpath, char *out, size_t n); /* 10.INIX-756: also maps the last component's absolute link */
void dx_remember_path(u64 ino, const char *dpath); /* 10.INIX-856: an ID fsgetpath can answer (bsd.c) */
int dx_qtn_mount(const char *hp, char *mnt, size_t n);   /* 10.INIX-730: fs.c */      /* Darwin path -> host path */
int dx_hostpath_create(const char *dpath, char *out, size_t n); /* for creation: prefer root if the parent exists there */
const char *dx_user_tmpdir(void);                              /* 10.INIX-922: "/var/folders/XX/NAME/T/" of the uid, or NULL (path.c) */
void dx_userfolders(void);                                      /* 14.INIX-814: /var/folders/XX/NAME/{0,T,C} of the uid and of root (path.c) */
const char *dx_strip_root(const char *p);                       /* tail after dx.root (or symlinked base root), else NULL */
void dx_darwinpath(char *path);                                 /* host path -> Darwin path, in place */

/* ---- the run folder of 10.INIX-902 (tmpdir.c) ---- */
void dx_tmp_init(char **envp);
void dx_tmp_cleanup(void);                                      /* the owner removes DXRUN_TMP; call before exit_group */
const char *dx_tmp_dir(void);                                   /* NULL when TMPDIR and DXRUN_TMP are unset */
const char *dx_tmp_xdg(void);                                   /* $XDG_RUNTIME_DIR, only when the run folder is on */
int dx_tmp_map(const char *dpath, char *out, size_t n);         /* Darwin /tmp, /var/tmp (and /private/...) -> the run folder */
void dx_tmp_bridge_attrs(const char *dpath, const char *hpath, struct l_stat *st);
void dx_tmp_unmap(char *path);

/* ---- POSIX named semaphores (posixsem.c): a descriptor or 0, or a negative Darwin errno ---- */
long dx_sem_open(const char *name, int oflag, u32 mode, i32 value);
long dx_sem_close(int fd);
long dx_sem_unlink(const char *name);
long dx_sem_wait(int fd, int try);
long dx_sem_post(int fd);
int dx_gdb_sock_fmt(char *out, size_t n);                       /* qemu's -g argument, with %d for its pid */
int dx_gdb_sock_pid(int pid, char *out, size_t n);
long dx_sun_short(const char *hp, char *out, size_t n, size_t extra); /* net.c: a short link to the directory of host path HP */

/* ---- Mach-O loading (macho.c) ---- */
struct dx_image {
    u64 base;      /* address of the mach header */
    u64 slide;
    u64 entry;     /* LC_UNIXTHREAD pc (slid) or LC_MAIN offset + base */
    int has_main;
    char dylinker[256];
    u64 vmlow, vmhigh;
};
int dx_load_macho(const char *hostpath, u64 want_slide, int anywhere, struct dx_image *img);
int dx_pcache_map(int fd, u64 foff, u64 len, u64 a);    /* 10.INIX-873 (cache.c) */
void dx_pcache_store(int fd, u64 foff, u64 len, u64 a);
void dx_pcache_store_dirty(int fd, u64 foff, u64 len, u64 a, const u8 *dirty);
void dx_patch_mapping(void *addr, size_t len);
void dx_patch_mapping_fd(int fd, u64 off, void *addr, size_t len);
void dx_dyld_altname_unmapped(u64 a, u64 size);

/* ---- system call entry (trap.c) ---- */
struct dx_regs { u64 *x; u64 *sp; u64 *pc; u64 *pstate; struct l_ucontext *uc; };
void dx_install_trap_handler(void);
void dx_thread_altstack(void);
long dx_bsd(int n, u64 *a, u64 *ret1, struct dx_regs *r);
long dx_mach(int n, u64 *a, struct dx_regs *r);
long dx_fileport_makeport(int fd, u32 *out); /* 10.INIX-731 */
long dx_fileport_makefd(u32 name);
void dx_fdbox_ready(void); /* mo-4zvmmv: net.c, a file for another dxrun process */
int dx_fdbox_open(u32 *key);
int dx_fdbox_send(const u32 *key, int fd);
long dx_fdbox_take(int box, const u32 *key);

/* a BSD result returned in x0 as is (negative, carry clear): __ulock_* with ULF_NO_ERRNO */
#define DX_RAW_NEG(e) ((long)(0x4000000000000000ul | (u32)(int)(e)))
void dx_set_all_image_infos(u64 a, u64 s);
long dx_va_map(u64 hint, u64 size, u64 align, int prot, int lflags, int fd, u64 off);
void dx_va_mapped(u64 a, u64 size);
void dx_va_unmapped(u64 a, u64 size);
void dx_share_unmapped(u64 a, u64 size); /* 10.INIX-860: mach.c */
int dx_share_fault(void); int dx_share_atfork(int take); void dx_share_forked(void); /* mo-4zvmmv: mach.c */
int dx_va_file(u64 a);
int dx_cs_entitled(const char *key);
long dx_work_interval_ctl(u64 *a);
u32 dx_wi_port_new(int slot);
int dx_wi_port_slot(u32 name);
/* a directory read whole, in APFS listing order (bsd.c) */
struct dx_dirent { u64 key, ino; char *name; u8 type; };
struct dx_dir { struct dx_dirent *ent; u32 n; u64 size; };
long dx_dir_load(int fd, struct dx_dir *d);
void dx_dir_free(struct dx_dir *d);
long dx_dir_get(int fd, long *pos, struct dx_dir *d); /* 10.INIX-753: cached while a listing reads on; dx_dir_put after */
void dx_dir_put(struct dx_dir *d, int eof);
int dx_va_prot(u64 a);
int dx_va_region(u64 a, u64 *end, int *prot, int *shared);
extern volatile int dx_leader_gone; /* 10.INIX-708: the process's main thread has left */
extern u64 dx_hwcap, dx_hwcap2;
long dx_mac_syscall(u64 *a);
int dx_port_tid(u32 port);
void dx_kq_close(int fd);

#define DX_FSID 0x1000004u    /* st_dev and f_fsid of the one volume a Darwin process sees */
/* errno mapping */
int dx_errno(long linux_err); /* Linux -errno -> Darwin errno */
int dx_macho_arm64(const char *hp); /* 0: no arm64 code (x86_64 only) */
int dx_macho_subtype(const char *hp); /* 10.INIX-724: cpusubtype of the arm64 slice, -1 if none */
void dx_sealed_owner(struct l_stat *s, int dfd, const char *hp); /* 10.INIX-750: root:wheel in the sealed system volume */
int dx_under_readonly_root(const char *hp);
int dx_macho_segprot(const char *hp, u64 ino, u64 off, u32 *initprot, u32 *maxprot); /* 10.INIX-750 */

/* ---- threads (thread.c) ---- */
struct dx_thread {
    int tid;
    u32 port;          /* thread port name */
    u32 reply_port;    /* thread_get_special_reply_port */
    u64 pthread;       /* Darwin pthread_t */
    void *altstack;
    struct dx_thread *next;
    volatile int wq_wait;
    int is_wq;
    u64 wq_stack;      /* stack region base for wq threads */
    int wq_prio;
    int wq_coop;       /* the thread_qos of the cooperative pool's request this wq thread serves, or 0 (thread.c, wqlock) */
    int kevent_flags;
    u64 wl_kqid;       /* the workloop this wq thread serves */
    u64 sigmask;
    u64 dss_sp, dss_size; int dss_flags; /* 10.INIX-831: this thread's Darwin sigaltstack (SS_DISABLE until set) */
    volatile u32 held;                   /* 10.INIX-831: Darwin signals (bit sig-1) that arrived during the current call (sig_entry) */
    volatile u32 wsys_raise;             /* 10.INIX-831 test knob: a Linux signal dx_wsys raises after its held check (must follow held) */
    volatile u64 held_lmask;             /* 14.806: Linux signal bitmask (bit sig-1) held by sig_entry during fast-brk call */
    int wsys_fired;                      /* the knob has fired on this thread */
    volatile int cur_nr;            /* the call this thread is in (DXRUN_TRACE: for the SIGPWR dump), or 0 */
    u64 *cur_x;
    volatile u64 cur_lr, cur_fp;
    volatile int iopol[32];   /* 10.INIX-926: this thread's iopolicysys policies by type (thread scope); a fork child's main thread inherits them */
    volatile int cancel;   /* 10.INIX-751: XNU's UT_CANCEL (1), UT_CANCELED (2), UT_CANCELDISABLE (4) of this thread */
    /* 10.INIX-843: thread_suspend / thread_get_state. trap_uc: the guest context of the Darwin system call this thread is in (set by
     * trap.c for every call), or NULL. suspend: the Mach suspend count. stopped: 1 while the thread is held (parked, or inside a call that
     * has published its entry context), stop_uc that context; stop_kind 1 parked, 2 in a call, 3 never run (no context); retry: the stop signal found it in
     * dxrun's own code outside a call, the suspender sends it again */
    struct l_ucontext *volatile trap_uc, *volatile stop_uc;
    volatile int suspend, stopped, stop_kind, retry, gone;
    volatile int ctl_round;          /* 14.INIX-914: the pid_suspend round (ctl.c) in which this thread was found in a call or not started */
    volatile int noctx;              /* a workqueue thread that has not yet run Darwin code, waiting for work (no user context) */
    volatile int last_call;          /* x16 at the entry of its last Darwin system call (the suspend diagnostic) */
    volatile u64 retry_pc;           /* where the stop signal last found it in dxrun's own code */
    u64 wi_id;             /* 10.INIX-842: the work interval this thread is in (work_interval_ctl), 0 for none */
    u32 share_seen;        /* mo-4zvmmv: mach.c's share_gen at this thread's last dx_share_fault */
};
struct dx_thread *dx_thread_for_port(u32 port);
int dx_thread_suspend(struct dx_thread *t);
int dx_thread_resume(struct dx_thread *t);
void dx_thread_trap_exit(struct dx_thread *t, struct l_ucontext *uc);
void dx_thread_before_run(struct dx_thread *t);
/* 14.INIX-914: ctl.c's pid_suspend hold runs at a safe point. The threads other than SELF, copied under the list's lock (free the array with
 * dx_free); whether a hold waits; make it */
struct dx_thread **dx_threads_snapshot(int self, int *n);
int dx_ctl_pending(void);
void dx_ctl_hold_pending(void);
/* 14.INIX-914: a thread about to run Darwin code for the first time or again waits here while a pid_suspend holds the process (it holds it
 * itself when no thread does yet); a thread made or gone updates the page's thread count and its in-call count (ctl.c); the count of live threads;
 * after a Darwin fork the child has one thread */
void dx_ctl_gate(struct dx_thread *t);
int dx_thread_park_gated(struct dx_thread *t);  /* 1 if it parked (a thread hold was in force), 0 if none */
void dx_ctl_thread_event(struct dx_thread *t, int gone);
int dx_thread_count(void);
void dx_threads_forked(void);
void dx_thread_forked(int new_pid);
struct dx_thread *dx_uc_thread(struct l_ucontext *uc);
#define DX_SIG_SUSP 40  /* 10.INIX-843: a Linux real-time signal, never in a guest's mask (signal.c maps Darwin signals 1-31 only) */
struct dx_thread *dx_self(void);
struct dx_thread *dx_alt_thread(u64 sp, u64 other);
struct dx_thread *dx_cur_thread(void);
u32 dx_sig_held(void);
int dx_sig_restart(u32 held);
int dx_tid_is_wq(int tid);
struct dx_thread *dx_thread_new(int tid);
void dx_threads_init(void);
long dx_bsdthread_register(u64 *a, u64 *ret);
long dx_bsdthread_create(u64 *a, u64 *ret, u64 lmask);
long dx_bsdthread_terminate(u64 *a);
long dx_bsdthread_ctl(u64 *a, u64 *ret);
long dx_workq_open(void);
long dx_workq_kernreturn(u64 *a, u64 *ret, struct dx_regs *r);
long dx_ulock_wait(u64 *a, u64 *ret, int v2);
long dx_ulock_wake(u64 *a, u64 *ret);
long dx_kevent(int nr, u64 *a, u64 *ret, struct dx_regs *r);
long dx_kqueue(u64 *ret);
long dx_kevent_id(u64 *a);
long dx_kqueue_workloop_ctl(u64 *a);
extern u64 dx_threadstart, dx_wqthread;
extern u32 dx_pthsize, dx_tsd_offset;

/* ---- signals (signal.c) ---- */
long dx_sigaction(u64 *a);
long dx_sigprocmask(int how, u64 set, u64 oset);
long dx_lsys_sig(long n, long a, long b, long c, long d, long e, long f); /* 10.INIX-831 */
int dx_futex_wait_sig(volatile int *addr, int val, const struct l_timespec *ts);
#define wsys1(n, a) dx_lsys_sig(n, (long)(a), 0, 0, 0, 0, 0)
#define wsys2(n, a, b) dx_lsys_sig(n, (long)(a), (long)(b), 0, 0, 0, 0)
#define wsys3(n, a, b, c) dx_lsys_sig(n, (long)(a), (long)(b), (long)(c), 0, 0, 0)
#define wsys4(n, a, b, c, d) dx_lsys_sig(n, (long)(a), (long)(b), (long)(c), (long)(d), 0, 0)
#define wsys5(n, a, b, c, d, e) dx_lsys_sig(n, (long)(a), (long)(b), (long)(c), (long)(d), (long)(e), 0)
#define wsys6(n, a, b, c, d, e, f) dx_lsys_sig(n, (long)(a), (long)(b), (long)(c), (long)(d), (long)(e), (long)(f))
long dx_sigprocmask_frame(u64 *fm, int how, u64 set, u64 oset);
long dx_sigpending(u64 out);
long dx_sigwait(u64 set, u64 out);
long dx_sigreturn(u64 *a, struct dx_regs *r);
long dx_sigaltstack(u64 *a, struct dx_regs *r);
int dx_sig_to_linux(int s);
int dx_sig_from_linux(int s);
int dx_raise_exception(struct l_ucontext *uc, u32 exc, const u64 *code, u32 count);
void dx_genuine_trap(struct l_siginfo *si, struct l_ucontext *uc);
/* 10.INIX-701: syscall user dispatch (PR_SET_SYSCALL_USER_DISPATCH) for DXRUN_NOPATCH=sud: every system call made outside dxrun's own
 * image raises SIGSYS (si_code SYS_USER_DISPATCH); dxrun serves it as a Darwin call. Per thread: each new thread calls it again. */
long dx_sud_on(void);
#define L_SIGSYS 31
#define L_SYS_USER_DISPATCH 2

/* ---- Mach IPC (mach.c) ---- */
u32 dx_task_port(void);
void dx_broker_forked(void);  /* fork child: the broker connections belong to the parent */
/* ports a Darwin child inherits (10.INIX-659): prepare (posix_spawn args desc or NULL) gifts them to the broker before the child exists;
 * env(0) is its DXRUN_BOOTSTRAP=, env(1) its DXRUN_PORTS= (NULL: none); reclaim takes the gifts back when the child never started */
void dx_ports_prepare(u64 *ad);
int dx_ports_ready(void);
const char *dx_ports_env(int k);
void dx_ports_reclaim(void);
void dx_ports_done(void);
/* 10.INIX-907: prep is one per process. A posix_spawn or fork holds dx_spawn_lock from prepare through the clone, then takes its own gifts
 * out (take), so a second thread cannot reset or replace them in between; give_back is reclaim for gifts taken out */
extern dx_lock_t dx_spawn_lock;
struct dx_gifts { int n; u64 gid[16]; };
void dx_ports_take(struct dx_gifts *g);
void dx_ports_give_back(const struct dx_gifts *g);
u32 dx_host_port(void);
u32 dx_new_thread_port(void);
void dx_thread_port_gone(u32 name);
void dx_mach_init(void);
u64 dx_mach_eventlink_signal(u32 port, u64 signal_count);
u64 dx_mach_eventlink_wait_until(u32 port, u64 wait_count, u64 deadline, u32 clock_id, u32 option);
u64 dx_mach_eventlink_signal_wait_until(u32 port, u64 wait_count, u64 signal_count, u64 deadline, u32 clock_id, u32 option);

/* ---- spawn / exec (spawn.c) ---- */
long dx_posix_spawn(u64 *a, u64 *ret);
long dx_execve(const char *path, u64 argv, u64 envp);
long dx_fork(u64 *ret1);

/* ---- misc ---- */
long dx_sysctl(u64 *a);
long dx_sysctlbyname(u64 *a);
long dx_getattrlist(int nr, u64 *a);
long dx_getattrlistbulk(u64 *a);
u64 dx_mach_absolute_time(void);
void dx_commpage_init(void);
void dx_commpage_refresh_tod(const struct l_timespec *rt, u64 tick);
void dx_commpage_forked(void);
extern char **dx_environ;
extern int dx_stack_argc, dx_stack_envc, dx_stack_applec; /* 10.INIX-758: main.c, the program's argv, environment and apple strings on its stack */
extern char **dx_stack_argv, **dx_stack_envp, **dx_stack_apple;
long dx_procargs2(int pid, u64 oldp, u64 oldlenp); /* 10.INIX-758: bsd.c, sysctl kern.procargs2 */
extern const char *dx_exec_path;

static inline u64 rd_tpidr(void) { u64 v; __asm__ volatile("mrs %0, tpidr_el0" : "=r"(v)); return v; }
static inline void wr_tpidr(u64 v) { __asm__ volatile("msr tpidr_el0, %0" : : "r"(v)); }

/* 10.INIX-670: the pid and pidversion audit tokens name for this process (its trailers, TASK_AUDIT_TOKEN, proc_info).
 * The pidversion is the Linux pid: unique among live processes, as p_idversion is.
 * 12.INIX-697: a DXRUN_ROOT_PROGS program's messages say "this sender is root", and the receiver's trailer names euid 0, as xnu's
 * does for a daemon launchd runs as root.
 * 10.INIX-728: that flag is dxrun's own: DX_SVER_ROOT rides in bit 31 of the sender word dxrun and the broker carry (dx_sendver;
 * Linux pids stay below 2^22) and is cleared before any Darwin code sees a pidversion. Before, the bit reached the audit token's
 * pidversion, and a peer stopped on a brk with that impossible value in x0 (spctl --global-enable, syspolicyd, securityd). The
 * public audit_token_t carries root in its uid words (auid euid egid ruid rgid pid asid pidversion), so only those say it. */
#define DX_SVER_ROOT 0x80000000u
#define dx_audit_pid() (dx.audit_pid ? dx.audit_pid : dx.host_pid)
#define dx_pidversion() (dx.host_pid)
#define dx_sendver() (dx_pidversion() | (dx.as_root ? DX_SVER_ROOT : 0))
#define DX_TRACE(lvl, ...) do { if (dx.trace >= (lvl)) dx_fprintf(dx.logfd, __VA_ARGS__); } while (0)

#endif
