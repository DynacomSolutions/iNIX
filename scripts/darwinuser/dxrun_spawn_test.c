/* mo-jd0wzg: host unit test for dxrun/spawn.c: a process that posix_spawn has returned can be looked up at once. And for that look-up in
 * dxrun/bsd.c: threads that ask for different processes at the same time each get their own answer.
 *
 * The real dx_posix_spawn starts this program again as a stand-in dxrun, and the real cs_path_of of bsd.c then asks for it, as runningboardd
 * does for an app it has just started. The look-up reads /proc/PID/cmdline. In the middle of an execve Linux has already closed the
 * close-on-exec pipe that posix_spawn waits on, but still shows an empty command line, so the look-up answered "no such process".
 * The shims below open that window on purpose; the last test uses the kernel's own.
 *
 * REAL_INC holds functions cut out of bsd.c and dx.h, unchanged (dxrun_spawn_test.sh).
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

/* ---- what dx.h gives spawn.c and bsd.c, for the host ---- */
#define DX_H
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef int32_t i32;
typedef int64_t i64;
enum {
    L_openat = SYS_openat, L_close = SYS_close, L_read = SYS_read, L_write = SYS_write, L_pread64 = SYS_pread64, L_fstat = SYS_fstat,
    L_newfstatat = SYS_newfstatat, L_getdents64 = SYS_getdents64, L_faccessat = SYS_faccessat, L_fcntl = SYS_fcntl, L_dup3 = SYS_dup3,
    L_pipe2 = SYS_pipe2, L_clone = SYS_clone, L_execve = SYS_execve, L_exit_group = SYS_exit_group, L_wait4 = SYS_wait4, L_getpid = SYS_getpid,
    L_setsid = SYS_setsid, L_setpgid = SYS_setpgid, L_chdir = SYS_chdir, L_fchdir = SYS_fchdir, L_rt_sigaction = SYS_rt_sigaction,
    L_nanosleep = SYS_nanosleep,
};
#define L_AT_FDCWD AT_FDCWD
#define L_O_CLOEXEC O_CLOEXEC
#define L_O_DIRECTORY O_DIRECTORY
#define L_O_NONBLOCK O_NONBLOCK
#define L_O_NOCTTY O_NOCTTY
#define l_stat stat
#define l_timespec timespec
struct l_sigaction { void *handler; u64 flags; void *restorer; u64 mask; };
struct dx_gifts { int n; u64 gid[16]; };
typedef struct { volatile int v; } dx_lock_t;
static dx_lock_t dx_spawn_lock;
static struct {
    const char *root, *self_exe, *qemu, *qemu_cpu, *qemu_plugin, *qemu_tb_size, *keepenv[1], *childenv[1];
    size_t rootlen;
    int nkeepenv, nchildenv, taskports, broker;
    u32 host_pid;
} dx;
#define DX_QEMU_NOPATH "QEMU_LD_PREFIX=/"
#define DX_TRACE(level, ...) do { } while (0)
#define dx_snprintf snprintf
static u64 dx_strtoul(const char *s, int base) { return strtoull(s, NULL, base); }
static size_t dx_strlcpy(char *d, const char *s, size_t n) { size_t l = strlen(s), c = l < n ? l : n - 1; memcpy(d, s, c); d[c] = 0; return l; }
static void dx_lock(dx_lock_t *l) { l->v++; }
static void dx_unlock(dx_lock_t *l) { l->v--; }
static void *dx_alloc(size_t n) { return malloc(n); }
static void dx_free(void *p) { free(p); }
static int dx_errno(long e) { return (int)-e; }
static int dx_hostpath(const char *p, char *out, size_t n) { dx_strlcpy(out, p, n); return 0; }
static int dx_hostpath_follow(const char *p, char *out, size_t n) { return dx_hostpath(p, out, n); }
static int dx_macho_arm64(const char *p) { (void)p; return 1; }
static int dx_macho_subtype(const char *p) { (void)p; return 0; }
static int dx_gdb_sock_fmt(char *out, size_t n) { (void)out; (void)n; return 0; }
static int dx_sig_to_linux(int s) { return s; }
static long dx_sigprocmask(int how, u64 set, u64 old) { (void)how; (void)set; (void)old; return 0; }
static long dx_bsd(int n, u64 *a, u64 *r1, void *regs) { (void)n; (void)a; (void)r1; (void)regs; return -78; }
static void dx_ports_prepare(u64 *ad) { (void)ad; }
static int dx_ports_ready(void) { return 1; }
static const char *dx_ports_env(int k) { (void)k; return NULL; }
static void dx_ports_reclaim(void) { }
static void dx_ports_done(void) { }
static void dx_ports_take(struct dx_gifts *g) { g->n = 0; }
static void dx_ports_give_back(const struct dx_gifts *g) { (void)g; }
static void dx_kq_atfork(int t) { (void)t; }
static void dx_ipc_atfork(int t) { (void)t; }
static int dx_share_atfork(int t) { (void)t; return 0; }
static void dx_ino_atfork(int t) { (void)t; }
static void dx_alloc_atfork(int t) { (void)t; }
static void dx_va_atfork(int t) { (void)t; }
static void dx_path_atfork(int t) { (void)t; }
static void dx_fs_atfork(int t) { (void)t; }
static void dx_fork_reset_locks(void) { }
static void dx_thread_forked(int pid) { (void)pid; }
static void dx_share_forked(void) { }
static void dx_commpage_forked(void) { }
static void dx_broker_forked(void) { }
static void dx_mktimer_forked(void) { }
static void dx_ctl_forked(void) { }

/* ---- system calls, with the moments the tests need ---- */
static pid_t parent;
static int hide;               /* so many reads of a child's command line are empty; -1: all of them */
static int interrupt;          /* so many reads of the exec pipe end with EINTR; the child then waits before its exec */
static int go[2] = { -1, -1 }; /* the byte that child waits for: sent when posix_spawn reads the pipe again */
static long close_delay;       /* the parent closes its end of the exec pipe so many microseconds late */
static int exec_pipe[2] = { -1, -1 }, cmdline_fd = -1;
static int meanwhile;          /* this process is looked up in the middle of the next look-up, as by another thread */
static const char *cs_path_of(int pid);

static double now_us(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e6 + t.tv_nsec / 1e3;
}

static long lsys(long n, long a, long b, long c, long d, long e)
{
    int in_parent = getpid() == parent;
    if (in_parent && n == L_read && hide && (int)a == cmdline_fd) { if (hide > 0) hide--; return 0; }
    if (in_parent && n == L_read && (int)a == exec_pipe[0] && go[1] >= 0) {
        if (interrupt) { interrupt--; return -EINTR; }
        if (write(go[1], "g", 1) != 1) return -EIO;
        close(go[1]);
        go[1] = -1;
    }
    if (in_parent && n == L_close && (int)a == exec_pipe[1])
        for (double t = now_us(); now_us() - t < close_delay; )
            ;
    if (!in_parent && n == L_execve && go[0] >= 0) { char g; if (read(go[0], &g, 1) != 1) _exit(126); }
    long r = syscall(n, a, b, c, d, e);
    if (r < 0) return -errno;
    if (in_parent && n == L_pipe2 && exec_pipe[0] < 0) memcpy(exec_pipe, (int *)a, sizeof exec_pipe);
    if (in_parent && n == L_close && (int)a == cmdline_fd) {
        cmdline_fd = -1;
        if (meanwhile) { int other = meanwhile; meanwhile = 0; cs_path_of(other); }
    }
    if (in_parent && n == L_openat) {
        const char *p = (const char *)b, *t = strrchr(p, '/');
        if (!strncmp(p, "/proc/", 6) && t && !strcmp(t, "/cmdline")) cmdline_fd = (int)r;
    }
    return r;
}
#define lsys0(n) lsys(n, 0, 0, 0, 0, 0)
#define lsys1(n, a) lsys(n, (long)(a), 0, 0, 0, 0)
#define lsys2(n, a, b) lsys(n, (long)(a), (long)(b), 0, 0, 0)
#define lsys3(n, a, b, c) lsys(n, (long)(a), (long)(b), (long)(c), 0, 0)
#define lsys4(n, a, b, c, d) lsys(n, (long)(a), (long)(b), (long)(c), (long)(d), 0)
#define lsys5(n, a, b, c, d, e) lsys(n, (long)(a), (long)(b), (long)(c), (long)(d), (long)(e))

#include REAL_INC
#include SPAWN_C

/* ---- the stand-in dxrun: argv is  SELF -r ROOT -- PROGRAM MODE ---- */
static void *stay(void *arg)
{
    for (;;) pause();
    return arg;
}
static int stand_in(const char *mode)
{
    prctl(PR_SET_PDEATHSIG, SIGKILL);
    if (!strcmp(mode, "end")) return 0;
    if (!strcmp(mode, "leader")) { /* the main thread leaves, another one stays (dispatch_main) */
        pthread_t t;
        if (pthread_create(&t, NULL, stay, NULL)) return 1;
        pthread_exit(NULL);
    }
    stay(NULL);
    return 0;
}

/* ---- the tests ---- */
static char programs[2][4096], *program = programs[0];
static int failures;
static const char *running = "";

static void check(int ok, const char *what)
{
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    fflush(stdout);
    if (!ok) failures++;
}
static void too_long(int sig)
{
    (void)sig;
    dprintf(1, "FAIL %s: posix_spawn did not return\n", running);
    _exit(1);
}
static long spawn(const char *what, const char *mode, int *pid)
{
    char *argv[] = { program, (char *)mode, NULL }, *envp[] = { NULL };
    u64 a[5] = { (u64)pid, (u64)program, 0, (u64)argv, (u64)envp }, ret = 1;
    running = what;
    exec_pipe[0] = exec_pipe[1] = -1;
    *pid = 0;
    alarm(20);
    long r = dx_posix_spawn(a, &ret);
    alarm(0);
    exec_pipe[0] = exec_pipe[1] = -1;
    return r;
}
static int found(int pid)
{
    const char *p = cs_path_of(pid);
    return p && !strcmp(p, program);
}
static void end(int pid)
{
    if (pid <= 0) return;
    kill(pid, SIGKILL);
    waitpid(pid, NULL, 0);
}

static void test_late_command_line(void)
{
    int pid;
    hide = 6;
    long r = spawn("a late command line", "stay", &pid);
    check(r == 0 && found(pid), "the process is found although its command line appeared late");
    hide = 0;
    end(pid);
}
static void test_interrupted(void)
{
    int pid;
    if (pipe2(go, O_CLOEXEC)) { perror("pipe2"); exit(2); }
    interrupt = 1;
    long r = spawn("a signal during the exec", "stay", &pid);
    check(r == 0 && found(pid), "a signal does not make posix_spawn return before the exec");
    interrupt = 0;
    end(pid);
    close(go[0]);
    if (go[1] >= 0) close(go[1]);
    go[0] = go[1] = -1;
}
static void test_ended(void)
{
    int pid, st = -1;
    hide = -1;
    long r = spawn("a process that ends at once", "end", &pid);
    hide = 0;
    check(r == 0 && waitpid(pid, &st, 0) == pid && WIFEXITED(st) && !WEXITSTATUS(st), "posix_spawn returns for a process that ends at once");
}
static void test_leader_left(void)
{
    int pid;
    hide = -1;
    long r = spawn("a process whose main thread leaves", "leader", &pid);
    hide = 0;
    check(r == 0 && found(pid), "posix_spawn returns, and the process is found, after its main thread left");
    end(pid);
}
static void test_exec_failure(void)
{
    int pid;
    const char *self = dx.self_exe;
    dx.self_exe = "/nonexistent/dxrun";
    long r = spawn("an exec that fails", "stay", &pid);
    dx.self_exe = self;
    check(r == -ENOENT && waitpid(-1, NULL, WNOHANG) == -1 && errno == ECHILD, "an exec that fails is still reported, and no child stays");
}
static void test_kernel_window(void)
{
    int lost = 0, all = 0;
    for (int round = 0; round < 12; round++)
        for (close_delay = 0; close_delay < 2000; close_delay += 100) {
            int pid;
            all++;
            if (spawn("the kernel's own window", "stay", &pid) || !found(pid)) lost++;
            end(pid);
        }
    close_delay = 0;
    char what[120];
    snprintf(what, sizeof what, "the kernel's own window: %d of %d new processes not found", lost, all);
    check(lost == 0, what);
}

/* backboardd does this while SpringBoard and other clients connect: each of its threads asks for the entitlements of another client */
struct asker { int pid; const char *path; long wrong; };
static void *ask(void *arg)
{
    struct asker *k = arg;
    for (int i = 0; i < 3000; i++) {
        const char *p = cs_path_of(k->pid);
        if (!p || strcmp(p, k->path)) k->wrong++;
    }
    return NULL;
}
static void test_two_processes(void)
{
    int pid[2];
    for (int i = 1; i >= 0; i--) {
        program = programs[i];
        if (spawn("two processes", "stay", &pid[i])) pid[i] = 0;
    }
    pthread_t t[4];
    struct asker k[4];
    long wrong = 0;
    for (int i = 0; i < 4; i++) {
        k[i] = (struct asker){ pid[i & 1], programs[i & 1], 0 };
        if (pthread_create(&t[i], NULL, ask, &k[i])) { perror("pthread_create"); exit(2); }
    }
    for (int i = 0; i < 4; i++) { pthread_join(t[i], NULL); wrong += k[i].wrong; }
    char what[120];
    snprintf(what, sizeof what, "four threads ask for two processes: %ld of 12000 answers wrong", wrong);
    check(wrong == 0, what);
    const char *first = cs_path_of(pid[0]), *second = cs_path_of(pid[1]);
    check(first && second && !strcmp(first, programs[0]) && !strcmp(second, programs[1]), "a later look-up does not change an earlier answer");
    meanwhile = pid[1];
    first = cs_path_of(pid[0]);
    check(!meanwhile && first && !strcmp(first, programs[0]), "a look-up in the middle of another one does not change its answer");
    end(pid[0]);
    end(pid[1]);
}

int main(int argc, char **argv)
{
    if (argc == 6 && !strcmp(argv[1], "-r") && !strcmp(argv[3], "--")) return stand_in(argv[5]);
    if (argc != 2) { fprintf(stderr, "usage: dxrun_spawn_test DIR\n"); return 2; }
    static char self[4096];
    ssize_t n = readlink("/proc/self/exe", self, sizeof self - 1);
    if (n <= 0) { perror("/proc/self/exe"); return 2; }
    parent = getpid();
    dx.self_exe = self;
    dx.root = argv[1];
    dx.rootlen = strlen(argv[1]);
    dx.host_pid = (u32)parent;
    signal(SIGALRM, too_long);
    /* two files that spawn.c takes for Darwin programs */
    for (int i = 0; i < 2; i++) {
        snprintf(programs[i], sizeof programs[i], "%s/%s", argv[1], i ? "SpringBoard" : "UIProbe");
        u32 magic = 0xfeedfacf;
        int fd = open(programs[i], O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0755);
        if (fd < 0 || write(fd, &magic, 4) != 4 || close(fd)) { perror(programs[i]); return 2; }
    }

    test_late_command_line();
    test_interrupted();
    test_ended();
    test_leader_left();
    test_exec_failure();
    test_kernel_window();
    test_two_processes();
    check(dx_spawn_lock.v == 0, "the spawn lock is released");
    if (failures) { fprintf(stderr, "dxrun_spawn_test: %d check(s) FAILED\n", failures); return 1; }
    printf("dxrun_spawn_test: all checks passed\n");
    return 0;
}
