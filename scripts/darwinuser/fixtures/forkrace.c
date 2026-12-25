// 10.INIX-827: fork from a process whose other threads keep taking and releasing dxrun's locks.
// Rust's Command takes the fork+exec path instead of posix_spawn when pre_exec is set (a consumer's secure-fs flock tests).
// If a dxrun lock is held by another thread at the moment of the fork, the child inherits it locked and waits on it for ever
// before it reaches exec; it also keeps every inherited pipe end open, which stalls the other test threads.
//   forkrace [FORKS] [THREADS]   (THREADS default 10: one per lock family below)   prints "forkrace: ok N forks" (exit 0) or "forkrace: HANG at fork I" (exit 1)
//   forkrace child               (the exec target: exits 0 at once)
// 10.INIX-931: with FORKRACE_QEMU set (the host runs dxrun under qemu-user) the parent and every exec target also check that qemu was started with
// QEMU_LD_PREFIX=/ (visible in the process's own /proc/self/environ): qemu-user then takes no lock in a call that names a path. With its default
// prefix qemu takes one (util/path.c) in each openat, and a fork that copies it held leaves the child waiting before exec for ever (about once in 25000 forks).
#include <dispatch/dispatch.h>
#include <errno.h>
#include <os/lock.h>
#include <sys/attr.h>
#include <sys/event.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <mach/mach.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int qemu_nopath(void)
{
    static char b[1 << 16];
    int f = open("/proc/self/environ", O_RDONLY | O_CLOEXEC);
    long n = f >= 0 ? read(f, b, sizeof b) : -1, ok = 0;
    if (f >= 0) close(f);
    for (long i = 0; i + 16 < n; i++) if (!memcmp(b + i, "QEMU_LD_PREFIX=/", 16) && (i == 0 || !b[i - 1]) && !b[i + 16]) ok = 1;
    return (int)ok;
}

static volatile int stop;
static char dir[1024];

// The busy threads cover every lock family dxrun has (10.INIX-827 review): each runs one kind of call in a loop, by its index:
//   0 open/stat/close (inode table, allocator)   1 Mach port allocate/free (IPC table)   2 kqueue/kevent (kevent lock)
//   3 contended pthread mutex + condition variable (psynch table)   4 os_unfair_lock (ulock table)   5 pthread rwlock (rwlock table)
//   6 thread create/join (thread list)   7 mmap/mprotect/munmap (VM tables)   8 dispatch_async (workqueue)   9 getattrlist (attribute buffer)
static pthread_mutex_t mx = PTHREAD_MUTEX_INITIALIZER; static pthread_cond_t cv = PTHREAD_COND_INITIALIZER;
static os_unfair_lock ul = OS_UNFAIR_LOCK_INIT; static pthread_rwlock_t rw = PTHREAD_RWLOCK_INITIALIZER;
static volatile long sink;
static void *nothing(void *a) { return a; }
static volatile int queued; // dispatch work not yet run: the busy thread adds work only below a small limit, so memory stays flat
static void work(void *a) { (void)a; sink++; __atomic_sub_fetch(&queued, 1, __ATOMIC_RELAXED); }
static void *busy(void *arg)
{
    long me = (long)arg;
    char path[1100];
    snprintf(path, sizeof path, "%s/f%ld", dir, me);
    int kq = me % 10 == 2 ? kqueue() : -1;
    dispatch_queue_t q = me % 10 == 8 ? dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0) : NULL;
    while (!stop) {
        switch (me % 10) {
        case 0: { int fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0600); struct stat st; if (fd >= 0) { fstat(fd, &st); close(fd); } stat(path, &st); break; }
        case 1: { mach_port_t p = MACH_PORT_NULL;
                  if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p) == KERN_SUCCESS)
                      mach_port_mod_refs(mach_task_self(), p, MACH_PORT_RIGHT_RECEIVE, -1);
                  break; }
        case 2: { struct kevent ev; EV_SET(&ev, 1, EVFILT_USER, EV_ADD | EV_CLEAR, NOTE_TRIGGER, 0, NULL);
                  struct timespec z = { 0, 0 }; kevent(kq, &ev, 1, &ev, 1, &z); break; }
        case 3: { pthread_mutex_lock(&mx); sink++; pthread_cond_signal(&cv); pthread_mutex_unlock(&mx); break; }
        case 4: { os_unfair_lock_lock(&ul); sink++; os_unfair_lock_unlock(&ul); break; }
        case 5: { pthread_rwlock_wrlock(&rw); sink++; pthread_rwlock_unlock(&rw); pthread_rwlock_rdlock(&rw); pthread_rwlock_unlock(&rw); break; }
        case 6: { pthread_t t; if (!pthread_create(&t, NULL, nothing, NULL)) pthread_join(t, NULL); break; }
        case 7: { void *m = mmap(NULL, 65536, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
                  if (m != MAP_FAILED) { mprotect(m, 4096, PROT_READ); munmap(m, 65536); } break; }
        case 8: { if (__atomic_load_n(&queued, __ATOMIC_RELAXED) < 64) { __atomic_add_fetch(&queued, 1, __ATOMIC_RELAXED); dispatch_async_f(q, NULL, work); } else usleep(100); break; }
        case 9: { struct attrlist al = { ATTR_BIT_MAP_COUNT, 0, ATTR_CMN_NAME | ATTR_CMN_OBJTYPE, 0, 0, 0, 0 }; char buf[512];
                  getattrlist(dir, &al, buf, sizeof buf, 0); break; }
        }
    }
    if (kq >= 0) close(kq);
    return NULL;
}

static double now(void)
{
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "child")) return getenv("FORKRACE_QEMU") && !qemu_nopath() ? 4 : 0;
    if (getenv("FORKRACE_QEMU") && !qemu_nopath()) { printf("forkrace: qemu runs with its default library prefix (no QEMU_LD_PREFIX=/ in /proc/self/environ)\n"); return 4; }
    int forks = argc > 1 ? atoi(argv[1]) : 500, threads = argc > 2 ? atoi(argv[2]) : 10;
    const char *tmp = getenv("TMPDIR");
    snprintf(dir, sizeof dir, "%s/forkrace.XXXXXX", tmp && *tmp ? tmp : "/tmp");
    if (!mkdtemp(dir)) { perror("forkrace: mkdtemp"); return 2; }
    pthread_t th[64];
    if (threads > 64) threads = 64;
    for (long i = 0; i < threads; i++) pthread_create(&th[i], NULL, busy, (void *)i);
    int lockfd = open(dir, O_RDONLY | O_CLOEXEC);
    char *cargv[] = { argv[0], "child", NULL };
    extern char **environ;
    int rc = 0;
    double t0 = now();
    for (int i = 0; i < forks && !rc; i++) {
        pid_t pid = fork();
        if (pid == 0) {
            // what Rust's std does in the child of its fork path: reset the signal mask and SIGPIPE, run pre_exec
            // (secure-fs: clear close-on-exec on descriptor 3 or dup2 onto it), then exec
            sigset_t none;
            sigemptyset(&none);
            sigprocmask(SIG_SETMASK, &none, NULL);
            signal(SIGPIPE, SIG_DFL);
            if (lockfd == 3) fcntl(3, F_SETFD, 0); else dup2(lockfd, 3);
            execve(argv[0], cargv, environ);
            _exit(127);
        }
        if (pid < 0) { printf("forkrace: fork %d failed: %s\n", i, strerror(errno)); rc = 2; break; }
        double t = now();
        int st = 0;
        for (;;) {
            pid_t r = waitpid(pid, &st, WNOHANG);
            if (r == pid) break;
            if (now() - t > 20) {
                printf("forkrace: HANG at fork %d: child %d did not exec and exit in 20 s\n", i, pid);
                fflush(stdout);
                if (getenv("FORKRACE_KEEP")) pause(); // keep the stuck child for inspection
                kill(pid, SIGKILL);
                waitpid(pid, &st, 0);
                rc = 1;
                break;
            }
            usleep(1000);
        }
        if (!rc && !(WIFEXITED(st) && WEXITSTATUS(st) == 0)) { printf("forkrace: child %d status 0x%x\n", i, st); rc = 2; }
    }
    stop = 1;
    for (int i = 0; i < threads; i++) pthread_join(th[i], NULL);
    if (!rc) printf("forkrace: ok %d forks, %d busy threads, %.1f s\n", forks, threads, now() - t0);
    return rc;
}
