/* 14.INIX-814: small system-call answers that macOS WebKit's helpers depend on, one mode per call (scripts/darwinuser/sys814_linux.sh).
 * Each mode prints "sys814: MODE ok" or "sys814: MODE FAIL ...". */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/mount.h>
#include <sys/attr.h>
#include <sys/fsgetpath.h>
#include <sys/resource.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdlib.h>
#include <sys/wait.h>

/* G9: IconServices opens a NIL path. xnu answers EFAULT; dxrun crashed in strcmp. The path is hidden from the compiler's nonnull check. */
static int open_null(void)
{
    const char *volatile p = NULL; int bad = 0;
    errno = 0; int a = open(p, O_RDONLY);
    if (a != -1 || errno != EFAULT) { printf("sys814: open-null FAIL open: %d errno %d\n", a, errno); bad = 1; }
    errno = 0; int b = openat(AT_FDCWD, p, 0);
    if (b != -1 || errno != EFAULT) { printf("sys814: open-null FAIL openat: %d errno %d\n", b, errno); bad = 1; }
    struct stat st; errno = 0; int c = stat(p, &st);
    if (c != -1 || errno != EFAULT) { printf("sys814: open-null FAIL stat: %d errno %d\n", c, errno); bad = 1; }
    return bad;
}

/* G5a: WebKit's enableSandboxStyleFileQuarantine. libquarantine's process calls (Quarantine policy call 84 init with self, 87 apply to self).
 * Init with self may fail (WebKit then calls init); applying must answer 0: dxrun enforces no quarantine. */
typedef struct _qtn_proc *qtn_proc_t;
qtn_proc_t _qtn_proc_alloc(void);
int _qtn_proc_init(qtn_proc_t);
int _qtn_proc_init_with_self(qtn_proc_t);
int _qtn_proc_set_flags(qtn_proc_t, int);
int _qtn_proc_apply_to_self(qtn_proc_t);
static int qtn_apply(void)
{
    qtn_proc_t q = _qtn_proc_alloc();
    if (!q) { printf("sys814: qtn-apply FAIL alloc\n"); return 1; }
    int s = _qtn_proc_init_with_self(q);
    int i = s ? _qtn_proc_init(q) : 0, f = _qtn_proc_set_flags(q, 0x80 /* QTN_FLAG_SANDBOX */), r = _qtn_proc_apply_to_self(q);
    printf("sys814: qtn init_with_self %d init %d flags %d apply %d\n", s, i, f, r);
    if (r) { printf("sys814: qtn-apply FAIL apply %d errno %d\n", r, errno); return 1; }
    return 0;
}

/* G7: confstr(_CS_DARWIN_USER_TEMP_DIR) is /var/folders/zz/<per-user name>/T/. Foundation's NSTemporaryDirectory and WebKit's helpers read it
 * (WebKit exits 77 "Could not retrieve user temporary directory path"). The folder must exist in the root, for the uid the program sees. */
static int tempdir(void)
{
    char t[1024] = "", u[1024] = "", c[1024] = "";
    size_t n = confstr(_CS_DARWIN_USER_TEMP_DIR, t, sizeof t); confstr(_CS_DARWIN_USER_DIR, u, sizeof u); confstr(_CS_DARWIN_USER_CACHE_DIR, c, sizeof c);
    printf("sys814: uid %u temp [%s] user [%s] cache [%s]\n", getuid(), t, u, c);
    size_t l = strlen(t);
    if (!n || l < 3 || strcmp(t + l - 3, "/T/")) { printf("sys814: tempdir FAIL no temporary directory path (confstr %zu)\n", n); return 1; }
    struct stat st; int bad = 0;
    const char *p[3] = {t, u, c};
    for (int i = 0; i < 3; i++) if (stat(p[i], &st) || !S_ISDIR(st.st_mode)) { printf("sys814: tempdir FAIL %s is not a directory\n", p[i]); bad = 1; }
    return bad;
}

/* 14.INIX-814: the probe of the userfolders check in a read-only root (sys814_linux.sh): it only has to run, and tells what confstr answers.
 * With no per-user folder in the root, confstr fails (n 0) and that is not an error here. */
static int ro_probe(void)
{
    char t[1024] = "";
    size_t n = confstr(_CS_DARWIN_USER_TEMP_DIR, t, sizeof t);
    printf("sys814: ro-probe confstr %zu [%s]\n", n, t);
    return 0;
}

/* G8: madvise(MADV_ZERO = 11) zeroes the range; macOS 26 libmalloc relies on it for calloc. Aligned and unaligned ranges, anonymous memory. */
static int madv_zero(void)
{
    enum { N = 0x40000 };
    static const size_t r[][2] = {{0, N}, {0, 0x4000}, {0x4000, 0x8000}, {0x123, 0x5001}, {0x4001, 0x20000}, {0x10, 7}, {0x3ff0, 0x4020}};
    int bad = 0;
    for (unsigned i = 0; i < sizeof r / sizeof *r; i++) {
        unsigned char *p = mmap(0, N, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        if (p == MAP_FAILED) { printf("sys814: madv-zero FAIL mmap\n"); return 1; }
        memset(p, 0xa5, N);
        if (madvise(p + r[i][0], r[i][1], 11)) { printf("sys814: madv-zero FAIL range %zx+%zx errno %d\n", r[i][0], r[i][1], errno); bad = 1; }
        size_t z = 0, k = 0;
        for (size_t j = 0; j < N; j++) {
            int in = j >= r[i][0] && j < r[i][0] + r[i][1];
            if (in && p[j]) z++;
            if (!in && p[j] != 0xa5) k++;
        }
        if (z || k) { printf("sys814: madv-zero FAIL range %zx+%zx: %zu bytes left, %zu outside changed\n", r[i][0], r[i][1], z, k); bad = 1; }
        munmap(p, N);
    }
    return bad;
}

/* 10.INIX-926: setiopolicy_np stores the policy and getiopolicy_np reads it back (xnu). NSFileCoordinator sets the thread's
 * IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES to OFF and asserts that it reads OFF; dxrun answered 0 to both and the assertion aborted
 * the probe (pn-filemanager under simctl spawn). A thread-scope policy belongs to its thread; a process-scope one to the process. */
static int other_thread_policy = -2;
static void *iopol_thread(void *a) { (void)a; other_thread_policy = getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD); return NULL; }
static void *iopol_set_thread(void *a)
{
    (void)a;
    setiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD, IOPOL_MATERIALIZE_DATALESS_FILES_OFF);
    other_thread_policy = getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD);
    return NULL;
}
static int iopolicy(void)
{
    int bad = 0;
    int d = getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD);
    if (d != IOPOL_MATERIALIZE_DATALESS_FILES_DEFAULT) { printf("sys814: iopolicy FAIL default read %d\n", d); bad = 1; }
    if (setiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD, IOPOL_MATERIALIZE_DATALESS_FILES_OFF)) { printf("sys814: iopolicy FAIL set errno %d\n", errno); bad = 1; }
    int g = getiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_THREAD);
    if (g != IOPOL_MATERIALIZE_DATALESS_FILES_OFF) { printf("sys814: iopolicy FAIL thread read back %d, not OFF\n", g); bad = 1; }
    pthread_t t; pthread_create(&t, NULL, iopol_thread, NULL); pthread_join(t, NULL);
    if (other_thread_policy != IOPOL_MATERIALIZE_DATALESS_FILES_DEFAULT) { printf("sys814: iopolicy FAIL another thread read %d\n", other_thread_policy); bad = 1; }
    /* many threads that each set the policy and exit: a later thread still sets and reads it back, and starts at the default */
    for (int i = 0; i < 200; i++) { pthread_create(&t, NULL, iopol_set_thread, NULL); pthread_join(t, NULL); }
    other_thread_policy = -2; pthread_create(&t, NULL, iopol_thread, NULL); pthread_join(t, NULL);
    if (other_thread_policy != IOPOL_MATERIALIZE_DATALESS_FILES_DEFAULT) { printf("sys814: iopolicy FAIL a new thread read %d after 200 threads set it\n", other_thread_policy); bad = 1; }
    pthread_create(&t, NULL, iopol_set_thread, NULL); pthread_join(t, NULL);
    if (other_thread_policy != IOPOL_MATERIALIZE_DATALESS_FILES_OFF) { printf("sys814: iopolicy FAIL the 201st thread read back %d\n", other_thread_policy); bad = 1; }
    if (setiopolicy_np(IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS, IOPOL_THROTTLE)) { printf("sys814: iopolicy FAIL process set errno %d\n", errno); bad = 1; }
    g = getiopolicy_np(IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS);
    if (g != IOPOL_THROTTLE) { printf("sys814: iopolicy FAIL process read back %d, not THROTTLE\n", g); bad = 1; }
    return bad;
}

/* 10.INIX-954: fsgetpath(buf, size, &fsid, 2) resolves the volume root ID (kFSRootDirectoryID = 2) to "/", as on APFS/HFS+.
 * Without it CarbonCore fails to resolve CoreTypes.bundle and lsd builds a store with zero Type units. */
static int fsgetpath_root(void)
{
    struct statfs sf;
    if (statfs("/", &sf)) { printf("sys814: fsgetpath-root FAIL statfs errno %d\n", errno); return 1; }
    char buf[64]; memset(buf, 0x55, sizeof buf);
    ssize_t n = fsgetpath(buf, sizeof buf, &sf.f_fsid, 2);
    if (n != 2 || strcmp(buf, "/")) {
        printf("sys814: fsgetpath-root FAIL got n=%zd errno=%d path=[%.*s]\n", n, errno, n > 0 && n < 64 ? (int)n : 0, buf);
        return 1;
    }
    errno = 0;
    ssize_t s = fsgetpath(buf, 1, &sf.f_fsid, 2);
    if (s != -1 || errno != ENAMETOOLONG) {
        printf("sys814: fsgetpath-root FAIL short buf got %zd errno %d\n", s, errno);
        return 1;
    }
    /* Negative: 1 is the root's parent ID and no object has it, so the lookup fails (a failed parent lookup in dxrun reports 1). */
    errno = 0; n = fsgetpath(buf, sizeof buf, &sf.f_fsid, 1);
    if (n != -1 || errno != ENOENT) { printf("sys814: fsgetpath-root FAIL ID 1 got n=%zd errno %d, want ENOENT\n", n, errno); return 1; }
    /* Collision: a Linux mount root (ext4) has inode 2 too. Once getattrlist has reported its ID, ID 2 must still give "/", not that path. */
    static const char *const cand[] = { "/tmp", "/home", "/boot", "/mnt", "/var", "/opt", "/Volumes", "/dev/shm", "/run", "/usr" };
    for (size_t i = 0; i < sizeof cand / sizeof *cand; i++) {
        struct stat st; struct attrlist al; struct { u_int32_t len; u_int64_t id; } __attribute__((packed)) r;
        if (stat(cand[i], &st) || st.st_ino != 2) continue;
        memset(&al, 0, sizeof al); al.bitmapcount = ATTR_BIT_MAP_COUNT; al.commonattr = ATTR_CMN_FILEID;
        if (getattrlist(cand[i], &al, &r, sizeof r, 0)) continue;
        n = fsgetpath(buf, sizeof buf, &sf.f_fsid, 2);
        if (n != 2 || strcmp(buf, "/")) { printf("sys814: fsgetpath-root FAIL after getattrlist(%s) ID 2 gave n=%zd [%s], want /\n", cand[i], n, n > 0 ? buf : ""); return 1; }
        printf("sys814: fsgetpath-root collision checked with %s\n", cand[i]);
    }
    return 0;
}

/* mo-4zvmmv: POSIX named semaphores as xnu's bsd/kern/posix_sem.c answers; visionOS's wakeboardd stops when sem_open fails. dxrun had none (ENOSYS). */
static void on_signal(int s) { (void)s; }
static int posix_sem(void)
{
#define WANT(c, ...) do { if (!(c)) { printf("sys814: posix-sem FAIL " __VA_ARGS__); printf(" (errno %d)\n", errno); return 1; } } while (0)
    char n[32], other[32], longest[40], toolong[40];
    snprintf(n, sizeof n, "/sys814.%d", (int)getpid()); snprintf(other, sizeof other, "sys814.%d", (int)getpid());
    memset(longest, 'x', 30); longest[30] = 0; memset(toolong, 'x', 31); toolong[31] = 0;
    sem_unlink(n); sem_unlink(other); sem_unlink(longest);
    errno = 0; WANT(sem_open(n, 0) == SEM_FAILED && errno == ENOENT, "open of a missing name");
    errno = 0; WANT(sem_unlink(n) == -1 && errno == ENOENT, "unlink of a missing name");
    errno = 0; WANT(sem_open(toolong, O_CREAT, 0600, 0) == SEM_FAILED && errno == ENAMETOOLONG, "a name of 31 characters");
    sem_t *l = sem_open(longest, O_CREAT, 0600, 0); WANT(l != SEM_FAILED, "a name of 30 characters");
    WANT(!sem_close(l) && !sem_unlink(longest), "close and unlink it");
    sem_t *a = sem_open(n, O_CREAT | O_EXCL, 0600, 1); WANT(a != SEM_FAILED, "create");
    errno = 0; WANT(sem_open(other, 0) == SEM_FAILED && errno == ENOENT, "the name without its slash is another name");
    errno = 0; WANT(sem_open(n, O_CREAT | O_EXCL, 0600, 1) == SEM_FAILED && errno == EEXIST, "exclusive create of an existing name");
    sem_t *b = sem_open(n, O_CREAT, 0600, 9); WANT(b != SEM_FAILED, "open the existing one with O_CREAT");
    WANT(!sem_trywait(a), "take the one count");
    errno = 0; WANT(sem_trywait(b) == -1 && errno == EAGAIN, "the count is shared and the second O_CREAT did not set it");
    /* another process waits until this one posts */
    fflush(stdout);
    pid_t c = fork();
    if (!c) { sem_t *s = sem_open(n, 0); _exit(s == SEM_FAILED ? 3 : sem_wait(s) ? 4 : 0); }
    usleep(300000); int st = -1;
    WANT(waitpid(c, &st, WNOHANG) == 0, "the child did not wait: status 0x%x", st);
    WANT(!sem_post(a) && waitpid(c, &st, 0) == c && st == 0, "the child was not woken: status 0x%x", st);
    /* a caught signal ends a wait with EINTR, with SA_RESTART too */
    struct sigaction sa = { .sa_handler = on_signal, .sa_flags = SA_RESTART }; sigaction(SIGUSR1, &sa, NULL); fflush(stdout);
    c = fork();
    if (!c) { usleep(500000); _exit(kill(getppid(), SIGUSR1) ? 5 : 0); }
    errno = 0; WANT(sem_wait(a) == -1 && errno == EINTR, "a wait that a signal ends");
    while (waitpid(c, &st, 0) == -1 && errno == EINTR) ;
    WANT(st == 0, "the child that sends the signal: status 0x%x", st);
    WANT(!sem_unlink(n), "unlink");
    errno = 0; WANT(sem_open(n, 0) == SEM_FAILED && errno == ENOENT, "open after unlink");
    WANT(!sem_post(a) && !sem_wait(b), "the open semaphore works after unlink");
    WANT(!sem_close(b) && !sem_close(a), "close");
    errno = 0; WANT(sem_post(a) == -1 && errno == EBADF, "post on a closed semaphore");
    return 0;
#undef WANT
}

int main(int argc, char **argv)
{
    const char *m = argc > 1 ? argv[1] : "";
    int bad;
    if (!strcmp(m, "open-null")) bad = open_null();
    else if (!strcmp(m, "tempdir")) bad = tempdir();
    else if (!strcmp(m, "qtn-apply")) bad = qtn_apply();
    else if (!strcmp(m, "ro-probe")) bad = ro_probe();
    else if (!strcmp(m, "madv-zero")) bad = madv_zero();
    else if (!strcmp(m, "iopolicy")) bad = iopolicy();
    else if (!strcmp(m, "fsgetpath-root")) bad = fsgetpath_root();
    else if (!strcmp(m, "posix-sem")) bad = posix_sem();
    else { printf("sys814: FAIL unknown mode '%s'\n", m); return 2; }
    if (!bad) printf("sys814: %s ok\n", m);
    return bad;
}
