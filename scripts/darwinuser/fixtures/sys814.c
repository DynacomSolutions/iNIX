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
#include <sys/socket.h>
#include <sys/sysctl.h>
#include <dispatch/dispatch.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <mach/mach_vm.h>
#include <libproc.h>
#include <mach-o/dyld.h>
#include <spawn.h>
#include <time.h>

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

/* mo-4zvmmv: vm_allocate(VM_FLAGS_ANYWHERE) finds room whatever the program freed before. The kernel places received out-of-line data. The program frees every second
 * page of it and receives more, so the freed ranges are in use again. dxrun still took them for free ranges, spent its tries on them and answered KERN_NO_SPACE once the
 * next address in line was taken too. dyld stops a process for that: watchOS's backboardd ended so. */
struct ool_msg { mach_msg_header_t h; mach_msg_body_t b; mach_msg_ool_descriptor_t d; };
static vm_address_t ool_page(mach_port_t p)
{
    static char page[0x4000] __attribute__((aligned(0x4000)));
    struct { struct ool_msg m; mach_msg_trailer_t t; } r;
    memset(&r, 0, sizeof r);
    r.m.h.msgh_bits = MACH_MSGH_BITS_COMPLEX | MACH_MSGH_BITS(MACH_MSG_TYPE_MAKE_SEND, 0);
    r.m.h.msgh_size = sizeof r.m; r.m.h.msgh_remote_port = p; r.m.b.msgh_descriptor_count = 1;
    r.m.d.address = page; r.m.d.size = sizeof page; r.m.d.copy = MACH_MSG_PHYSICAL_COPY; r.m.d.type = MACH_MSG_OOL_DESCRIPTOR;
    kern_return_t kr = mach_msg(&r.m.h, MACH_SEND_MSG | MACH_RCV_MSG, sizeof r.m, sizeof r, p, 0, MACH_PORT_NULL);
    return kr ? 0 : (vm_address_t)r.m.d.address;
}
static int vm_anywhere(void)
{
    enum { N = 160, SZ = 0x4000 };
    static vm_address_t held[N];
    mach_port_t p;
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p)) { printf("sys814: vm-anywhere FAIL no port\n"); return 1; }
    for (int i = 0; i < N; i++) if (!(held[i] = ool_page(p))) { printf("sys814: vm-anywhere FAIL message %d\n", i); return 1; }
    for (int i = 0; i < N; i += 2) vm_deallocate(mach_task_self(), held[i], SZ);
    for (int i = 0; i < N; i += 2) if (!(held[i] = ool_page(p))) { printf("sys814: vm-anywhere FAIL message %d again\n", i); return 1; }
    for (int i = 0; i < 400; i++) {
        vm_address_t a = 0, next;
        kern_return_t kr = vm_allocate(mach_task_self(), &a, SZ, VM_FLAGS_ANYWHERE);
        if (kr) { printf("sys814: vm-anywhere FAIL allocation %d gave %d\n", i, kr); return 1; }
        *(volatile char *)a = 1;
        next = a + SZ;   /* taken as well, or in use already */
        vm_allocate(mach_task_self(), &next, SZ, VM_FLAGS_FIXED);
    }
    return 0;
}

/* mo-4zvmmv: mach_vm_read gives a copy of the program's memory out of line, and an error for a range that is not mapped. dxrun had no such request (MIG_BAD_ID). The HID client
 * library answers the event server's property requests with it: a virtual touchscreen had no usage page, and the watchOS and visionOS devices dropped each touch. */
static int vm_read_copy(void)
{
    enum { N = 0x4000 * 3 };
    vm_address_t src = 0;
    if (vm_allocate(mach_task_self(), &src, N + 0x4000, VM_FLAGS_ANYWHERE)) { printf("sys814: vm-read FAIL no memory\n"); return 1; }
    for (int i = 0; i < N; i++) ((unsigned char *)src)[i] = (unsigned char)(i * 7 + (i >> 8));
    static const struct { int off; mach_msg_type_number_t n; } want[] = { { 0, 1 }, { 0, 0x4000 }, { 5, 5000 }, { 0x3ffe, 4 }, { 1, N - 1 } };
    for (unsigned i = 0; i < sizeof want / sizeof *want; i++) {
        vm_offset_t d = 0; mach_msg_type_number_t n = 0;
        kern_return_t kr = mach_vm_read(mach_task_self(), src + (vm_address_t)want[i].off, want[i].n, &d, &n);
        if (kr || n != want[i].n || !d || memcmp((void *)d, (void *)(src + (vm_address_t)want[i].off), n)) { printf("sys814: vm-read FAIL case %u gave %d, %u bytes\n", i, kr, n); return 1; }
        ((unsigned char *)d)[0] ^= 0xff;   /* a copy: the source keeps its byte */
        if (((unsigned char *)d)[0] == ((unsigned char *)src)[want[i].off]) { printf("sys814: vm-read FAIL case %u is no copy\n", i); return 1; }
        if (vm_deallocate(mach_task_self(), d, n)) { printf("sys814: vm-read FAIL case %u deallocate\n", i); return 1; }
    }
    vm_offset_t d = 1; mach_msg_type_number_t n = 1;
    kern_return_t kr = mach_vm_read(mach_task_self(), src, 0, &d, &n);
    if (kr || d || n) { printf("sys814: vm-read FAIL size 0 gave %d, %u bytes\n", kr, n); return 1; }
    vm_deallocate(mach_task_self(), src + N, 0x4000);
    kr = mach_vm_read(mach_task_self(), src + N - 16, 32, &d, &n);
    if (kr != KERN_INVALID_ADDRESS) { printf("sys814: vm-read FAIL a range without memory gave %d\n", kr); return 1; }
    kr = mach_vm_read(mach_task_self(), src, 1ull << 32, &d, &n);
    if (kr != KERN_INVALID_ARGUMENT) { printf("sys814: vm-read FAIL 4 GiB gave %d\n", kr); return 1; }
    return 0;
}

/* mo-4zvmmv: a remap without copy shows the source's own pages at the second address, as on xnu: a write through one address is there at the other. dxrun made a copy inside
 * one task. AttributeGraph grows the table with all of SwiftUI's nodes this way and goes on with pointers into the old place, so a value it had just set was missing: "attribute
 * failed to set an initial value", and visionOS's home app aborted. An audio ring buffer maps its memory twice in a row with it. */
static struct { volatile unsigned *w; int stop, lost; } rmw;
static void *remap_writer(void *arg)
{
    for (unsigned v = 1; !__atomic_load_n(&rmw.stop, __ATOMIC_ACQUIRE); v++)
        for (int k = 0; k < 8; k++) { volatile unsigned *q = rmw.w + k * 0x1000; *q = v; if (*q != v) rmw.lost++; }
    return arg;
}
static int vm_remap_case(void)
{
    enum { PG = 0x4000, A = 4 * PG, B = 4 * A, C = 4 * B };
    mach_port_t me = mach_task_self(); vm_prot_t cur, max; vm_address_t r[3] = { 0, 0, 0 }; static const vm_size_t size[3] = { A, B, C };
    /* two growths in a row, each into a larger region that exists already */
    for (int g = 0; g < 3; g++) {
        if (vm_allocate(me, &r[g], size[g], VM_FLAGS_ANYWHERE)) { printf("sys814: vm-remap FAIL no memory\n"); return 1; }
        if (g) {
            vm_address_t at = r[g]; cur = max = 0;
            kern_return_t kr = vm_remap(me, &at, size[g - 1], 0, VM_FLAGS_FIXED | VM_FLAGS_OVERWRITE, me, r[g - 1], FALSE, &cur, &max, VM_INHERIT_NONE);
            if (kr || at != r[g] || (cur & 3) != 3) { printf("sys814: vm-remap FAIL growth %d gave %d, protection %d\n", g, kr, cur); return 1; }
        }
        for (vm_size_t i = g ? size[g - 1] : 0; i < size[g]; i += 512) if (*(unsigned *)(r[g] + i)) { printf("sys814: vm-remap FAIL growth %d: new memory is not zero\n", g); return 1; }
        for (vm_size_t i = 0; i < size[g]; i += 512) *(unsigned *)(r[g] + i) = (unsigned)(i + (vm_size_t)g + 1);
        for (int o = 0; o < g; o++) for (vm_size_t i = 0; i < size[o]; i += 512) {
            unsigned *was = (unsigned *)(r[o] + i), *is = (unsigned *)(r[g] + i);
            if (*was != *is) { printf("sys814: vm-remap FAIL growth %d: a write at the new address is not at address %d (offset %lu)\n", g, o, (unsigned long)i); return 1; }
            *was = ~*was;
            if (*was != *is) { printf("sys814: vm-remap FAIL growth %d: a write at address %d is not at the new one (offset %lu)\n", g, o, (unsigned long)i); return 1; }
        }
    }
    /* the old places can go: the pages stay at the last one, and new memory at a freed address is new */
    unsigned keep = *(unsigned *)r[2]; vm_address_t again = r[0];
    vm_deallocate(me, r[0], A); vm_deallocate(me, r[1], B);
    if (*(unsigned *)r[2] != keep) { printf("sys814: vm-remap FAIL the pages went with their first address\n"); return 1; }
    if (vm_allocate(me, &again, A, VM_FLAGS_FIXED)) { printf("sys814: vm-remap FAIL the freed address is not free\n"); return 1; }
    *(unsigned *)again = 7; r[1] = 0;
    kern_return_t kr = vm_remap(me, &r[1], A, 0, VM_FLAGS_ANYWHERE, me, again, FALSE, &cur, &max, VM_INHERIT_DEFAULT);
    if (kr || *(unsigned *)r[1] != 7) { printf("sys814: vm-remap FAIL a freed and new range gave %d, %u\n", kr, kr ? 0 : *(unsigned *)r[1]); return 1; }
    /* a ring buffer: the second half is the first half again */
    vm_address_t ring = 0, half;
    vm_allocate(me, &ring, 2 * A, VM_FLAGS_ANYWHERE); half = ring + A; vm_deallocate(me, half, A);
    kr = vm_remap(me, &half, A, 0, VM_FLAGS_FIXED, me, ring, FALSE, &cur, &max, VM_INHERIT_DEFAULT);
    if (kr || half != ring + A) { printf("sys814: vm-remap FAIL ring buffer gave %d\n", kr); return 1; }
    memcpy((void *)(half - 6), "across the end", 15);
    if (strcmp((char *)(half - 6), "across the end") || strcmp((char *)ring, " the end")) { printf("sys814: vm-remap FAIL ring buffer: \"%.10s\" at its start\n", (char *)ring); return 1; }
    /* a copy stays one, also of pages that are shared by now */
    vm_address_t snap = 0;
    kr = vm_remap(me, &snap, A, 0, VM_FLAGS_ANYWHERE, me, ring, TRUE, &cur, &max, VM_INHERIT_DEFAULT);
    if (kr || memcmp((void *)snap, (void *)ring, A)) { printf("sys814: vm-remap FAIL copy gave %d\n", kr); return 1; }
    *(char *)ring = 'x'; ((char *)snap)[1] = 'y';
    if (*(char *)snap != ' ' || ((char *)ring)[1] != 't') { printf("sys814: vm-remap FAIL the copy is shared\n"); return 1; }
    /* a child has its own copy of both addresses */
    pid_t pid = fork(); int st = 0;
    if (!pid) { int same = *(char *)ring == 'x' && !strcmp((char *)(half - 6), "acrossxthe end"); *(char *)ring = 'c'; ((char *)half)[1] = 'c'; _exit(same ? 0 : 9); }
    if (pid < 0 || waitpid(pid, &st, 0) != pid || st || *(char *)ring != 'x' || ((char *)ring)[1] != 't') { printf("sys814: vm-remap FAIL fork: child status 0x%x, the parent has \"%.8s\"\n", st, (char *)ring); return 1; }
    /* a page of code, as libffi maps its trampolines: the same bytes and the same protection */
    vm_address_t text = 0, from = (vm_address_t)(void *)vm_remap_case & ~(vm_address_t)(PG - 1);
    kr = vm_remap(me, &text, PG, 0, VM_FLAGS_ANYWHERE, me, from, FALSE, &cur, &max, VM_INHERIT_SHARE);
    if (kr || (cur & 7) != 5 || memcmp((void *)text, (void *)from, PG)) { printf("sys814: vm-remap FAIL a page of code gave %d, protection %d\n", kr, cur); return 1; }
    /* another thread writes to the source all the time: each value it stores stays */
    for (int round = 0; round < 60; round++) {
        vm_address_t src = 0, dst = 0; pthread_t t;
        vm_allocate(me, &src, A * 2, VM_FLAGS_ANYWHERE); rmw.w = (volatile unsigned *)src; rmw.stop = 0;
        pthread_create(&t, NULL, remap_writer, NULL);
        while (!rmw.w[7 * 0x1000]) sched_yield();
        kr = vm_remap(me, &dst, A * 2, 0, VM_FLAGS_ANYWHERE, me, src, FALSE, &cur, &max, VM_INHERIT_DEFAULT);
        for (unsigned v = rmw.w[0]; rmw.w[0] == v; ) sched_yield();
        __atomic_store_n(&rmw.stop, 1, __ATOMIC_RELEASE); pthread_join(t, NULL);
        if (kr || rmw.lost || memcmp((void *)src, (void *)dst, A * 2)) { printf("sys814: vm-remap FAIL round %d with a second thread: %d, %d writes lost\n", round, kr, rmw.lost); return 1; }
        vm_deallocate(me, src, A * 2); vm_deallocate(me, dst, A * 2);
    }
    return 0;
}

/* mo-4zvmmv: __ulock_wait and __ulock_wake with the shared operations (os_sync_wait_on_address with its SHARED flag) reach another process that maps the
 * same page, as on xnu. dxrun woke only the waiters of the caller's own process, so a Metal shared event had no way to end a wait elsewhere. */
extern int __ulock_wait2(uint32_t operation, void *addr, uint64_t value, uint64_t timeout, uint64_t value2);
extern int __ulock_wake(uint32_t operation, void *addr, uint64_t wake_value);
static int ulock_shared(void)
{
    enum { SHARED32 = 3, SHARED64 = 6, WAKE_ALL = 0x100 };
    static const uint32_t ops[] = { SHARED32, SHARED64 };
    volatile uint64_t *w = mmap(NULL, 16384, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANON, -1, 0);
    if (w == MAP_FAILED) { printf("sys814: ulock-shared FAIL mmap %d\n", errno); return 1; }
    for (int i = 0; i < 2; i++) {
        uint32_t op = ops[i]; volatile uint64_t *v = w + 16 * i, *in = v + 1;
        errno = 0;
        if (__ulock_wake(op | WAKE_ALL, (void *)v, 0) != -1 || errno != ENOENT) { printf("sys814: ulock-shared FAIL op %u: a wake without a waiter gave errno %d\n", op, errno); return 1; }
        errno = 0;
        if (__ulock_wait2(op, (void *)v, 0, 20000000, 0) != -1 || errno != ETIMEDOUT) { printf("sys814: ulock-shared FAIL op %u: a wait of 20 ms gave errno %d\n", op, errno); return 1; }
        fflush(stdout);
        pid_t c = fork();
        if (!c) { *in = 1; int r = __ulock_wait2(op, (void *)v, 0, 5000000000ull, 0); _exit(r >= 0 && *v == 7 ? 0 : errno == ETIMEDOUT ? 8 : 9); }
        while (!*in) usleep(1000);
        usleep(300000);
        *v = 7;
        int woke = __ulock_wake(op | WAKE_ALL, (void *)v, 0), st = -1;
        if (waitpid(c, &st, 0) != c || st || woke) { printf("sys814: ulock-shared FAIL op %u: the wake gave %d, the waiter in the other process status 0x%x\n", op, woke, st); return 1; }
    }
    munmap((void *)w, 16384);
    return 0;
}

/* mo-4zvmmv: the cooperative pool (Swift concurrency's threads). libdispatch asks the kernel for one more thread per job and XNU admits only as many as
 * there are CPUs, and one for a QoS that has none (workq_cooperative_allowance). dxrun started a thread for each job. */
#define COOPERATIVE 0x4ul /* DISPATCH_QUEUE_COOPERATIVE of libdispatch's queue_private.h, as Swift's runtime passes it */
static _Atomic int co_now, co_max, co_done;
static dispatch_semaphore_t co_sem;
static void co_job(void *us)
{
    int n = ++co_now, m = co_max;
    while (n > m && !atomic_compare_exchange_weak(&co_max, &m, n)) ;
    if (us) usleep((useconds_t)(uintptr_t)us);
    co_now--; co_done++;
}
static void co_wait(void *ok) { if (!dispatch_semaphore_wait(co_sem, dispatch_time(DISPATCH_TIME_NOW, 20 * NSEC_PER_SEC))) ++*(_Atomic int *)ok; }
static void co_signal(void *n) { for (int i = 0; i < (int)(uintptr_t)n; i++) dispatch_semaphore_signal(co_sem); }
static int coop_pool(void)
{
    int cpus = 0, bad = 0; size_t l = sizeof cpus; sysctlbyname("hw.ncpu", &cpus, &l, NULL, 0);
    int room = cpus > 2 ? cpus : 2;
    dispatch_queue_t hi = dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, COOPERATIVE), lo = dispatch_get_global_queue(QOS_CLASS_UTILITY, COOPERATIVE);
    if (!hi || !lo) { printf("sys814: coop-pool FAIL no cooperative queue\n"); return 1; }
    dispatch_group_t g = dispatch_group_create();
    /* many jobs that sleep: no more threads than CPUs, and every job runs */
    for (int i = 0; i < 48; i++) dispatch_group_async_f(g, hi, (void *)20000ul, co_job);
    if (dispatch_group_wait(g, dispatch_time(DISPATCH_TIME_NOW, 20 * NSEC_PER_SEC))) { printf("sys814: coop-pool FAIL %d of 48 jobs ended\n", co_done); return 1; }
    printf("sys814: coop-pool %d CPUs, at most %d jobs at once\n", cpus, co_max);
    if (co_max > room) { printf("sys814: coop-pool FAIL %d jobs at once\n", co_max); bad = 1; }
    if (co_max < room) { printf("sys814: coop-pool FAIL the pool never had %d threads\n", room); bad = 1; }
    /* a full pool still serves a lower QoS that has no thread: these jobs wait for that one */
    static _Atomic int woke; co_sem = dispatch_semaphore_create(0);
    for (int i = 0; i < room; i++) dispatch_group_async_f(g, hi, &woke, co_wait);
    usleep(200000);
    dispatch_group_async_f(g, lo, (void *)(uintptr_t)room, co_signal);
    if (dispatch_group_wait(g, dispatch_time(DISPATCH_TIME_NOW, 25 * NSEC_PER_SEC)) || woke != room) { printf("sys814: coop-pool FAIL the lower QoS got no thread (%d of %d)\n", woke, room); return 1; }
    /* no wake is lost when jobs come and go at once */
    for (int k = 0; k < 300; k++) {
        co_done = 0;
        for (int i = 0; i < 8; i++) dispatch_group_async_f(g, i & 1 ? hi : lo, NULL, co_job);
        if (dispatch_group_wait(g, dispatch_time(DISPATCH_TIME_NOW, 4 * NSEC_PER_SEC)) || co_done != 8) { printf("sys814: coop-pool FAIL round %d: %d of 8 jobs in 4 s\n", k, co_done); return 1; }
    }
    return bad;
}

/* mo-4zvmmv: Apple's arm64 machines count at 24 MHz, and Swift's runtime has that number built in (platform_time in its published
 * DispatchGlobalExecutor.cpp: nanoseconds * 3 / 125). With a counter of another speed a Task.sleep() ends at the wrong time. */
static double tb_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (double)t.tv_sec * 1e3 + (double)t.tv_nsec / 1e6; }
static void tb_fired(void *at) { *(double *)at = tb_ms(); dispatch_semaphore_signal(co_sem); }
static int timebase(void)
{
    mach_timebase_info_data_t tb; int bad = 0; static double at;
    mach_timebase_info(&tb);
    if (tb.numer != 125 || tb.denom != 3) { printf("sys814: timebase FAIL %u/%u, not 125/3\n", tb.numer, tb.denom); bad = 1; }
    double a = tb_ms(); uint64_t t0 = mach_absolute_time(), c0 = mach_continuous_time();
    usleep(500000);
    double hz = (double)(mach_absolute_time() - t0) / (tb_ms() - a) / 1e3, chz = (double)(mach_continuous_time() - c0) / (tb_ms() - a) / 1e3;
    if (hz < 23.5 || hz > 24.5 || chz < 23.5 || chz > 24.5) { printf("sys814: timebase FAIL the counters run at %.2f and %.2f MHz\n", hz, chz); bad = 1; }
    /* the deadline of a sleep of 300 ms, made as Swift makes it: on the continuous and on the suspending clock */
    co_sem = dispatch_semaphore_create(0);
    for (int cont = 1; cont >= 0; cont--) {
        uint64_t ns = clock_gettime_nsec_np(cont ? CLOCK_MONOTONIC_RAW : CLOCK_UPTIME_RAW) + 300000000ull;
        dispatch_time_t when = ns / 125 * 3 | (cont ? 1ull << 63 : 0);
        a = tb_ms(); dispatch_after_f(when, dispatch_get_global_queue(0, 0), &at, tb_fired);
        if (dispatch_semaphore_wait(co_sem, dispatch_time(DISPATCH_TIME_NOW, 10 * NSEC_PER_SEC))) { printf("sys814: timebase FAIL a sleep of 300 ms did not end in 10 s\n"); return 1; }
        if (at - a < 295) { printf("sys814: timebase FAIL a sleep of 300 ms ended after %.1f ms\n", at - a); bad = 1; }
    }
    return bad;
}

/* mo-4zvmmv: a kernel has one boot time. CLOCK_MONOTONIC is the time of day minus it, so processes that start at different moments must agree on the distance between
 * that clock and the hardware counter. PARENT is the distance the starting process measured, in ms. */
static double clock_distance(void)
{
    double best = 1e9, d = 0;
    for (int i = 0; i < 50; i++) {
        double a = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1e6, m = tb_ms(), b = clock_gettime_nsec_np(CLOCK_MONOTONIC_RAW) / 1e6;
        if (b - a < best) { best = b - a; d = m - (a + b) / 2; }
    }
    return d;
}
extern char **environ;
static int boot_time(const char *parent)
{
    double d = clock_distance();
    if (parent) {
        double e = d - strtod(parent, NULL);
        if (e > -20 && e < 20) return 0;
        printf("sys814: boot-time FAIL a process that started later is %.1f ms apart\n", e); return 1;
    }
    char self[4096], text[64]; uint32_t n = sizeof self; int bad = 0;
    if (_NSGetExecutablePath(self, &n)) { printf("sys814: boot-time FAIL no path of the program\n"); return 1; }
    snprintf(text, sizeof text, "%.3f", d);
    for (int k = 0; k < 3; k++) {
        char *v[] = { self, "boot-time", text, NULL }; pid_t p; int st = -1;
        usleep(270000);
        int e = posix_spawn(&p, self, NULL, NULL, v, environ);
        if (e || waitpid(p, &st, 0) != p || st) { printf("sys814: boot-time FAIL process %d: spawn %d, status 0x%x\n", k, e, st); bad = 1; }
    }
    return bad;
}

/* mo-4zvmmv: proc_pidpath_audittoken (proc_info_extended_id): the program of the process a token names, and nothing for a token of another version or an ended process */
static int token_path(void)
{
    char self[PROC_PIDPATHINFO_MAXSIZE], got[PROC_PIDPATHINFO_MAXSIZE]; int bad = 0, st, n = proc_pidpath(getpid(), self, sizeof self);
    audit_token_t t; mach_msg_type_number_t c = TASK_AUDIT_TOKEN_COUNT;
    if (n <= 0 || task_info(mach_task_self(), TASK_AUDIT_TOKEN, (task_info_t)&t, &c)) { printf("sys814: token-path FAIL no path or token of this process\n"); return 1; }
    memset(got, 0, sizeof got); errno = 0;
    if (proc_pidpath_audittoken(&t, got, sizeof got) != n || strcmp(got, self)) { printf("sys814: token-path FAIL own token: \"%s\" errno %d\n", got, errno); bad = 1; }
    int up[2]; char x;
    if (pipe(up)) return 1;
    pid_t p = fork();
    if (!p) { close(up[1]); read(up[0], &x, 1); _exit(0); }
    close(up[0]);
    /* a process's version is its pid under dxrun and a number of its own on a Mac: the kernel says it in struct proc_uniqidentifierinfo (56 bytes) */
    uint32_t u[14] = { 0 };
    if (proc_pidinfo(p, 17 /* PROC_PIDUNIQIDENTIFIERINFO */, 0, u, sizeof u) != (int)sizeof u) { printf("sys814: token-path FAIL no version of the child, errno %d\n", errno); bad = 1; }
    audit_token_t k = t; k.val[5] = (unsigned)p; k.val[7] = u[8] ? u[8] : (unsigned)p;
    memset(got, 0, sizeof got); errno = 0;
    if (proc_pidpath_audittoken(&k, got, sizeof got) != n || strcmp(got, self)) { printf("sys814: token-path FAIL token of a child: \"%s\" errno %d\n", got, errno); bad = 1; }
    k.val[7]++; errno = 0;
    if (proc_pidpath_audittoken(&k, got, sizeof got) || errno != ESRCH) { printf("sys814: token-path FAIL another version of the child: errno %d\n", errno); bad = 1; }
    k.val[7]--; close(up[1]); waitpid(p, &st, 0); errno = 0;
    if (proc_pidpath_audittoken(&k, got, sizeof got) || errno != ESRCH) { printf("sys814: token-path FAIL an ended child: errno %d\n", errno); bad = 1; }
    return bad;
}

/* mo-4zvmmv: both names of both ends of a socketpair are xnu's sun_noname: 16 bytes, AF_UNIX, no path. A short buffer gets its part, and the length stays the whole one */
static int pair_names(void)
{
    static const int type[] = { SOCK_STREAM, SOCK_DGRAM }; int bad = 0;
    for (int i = 0; i < 2; i++) {
        int sv[2];
        if (socketpair(AF_UNIX, type[i], 0, sv)) { printf("sys814: pair-names FAIL socketpair errno %d\n", errno); return 1; }
        for (int k = 0; k < 8; k++) {
            unsigned char b[128], want[128]; socklen_t cap = k & 4 ? 2 : sizeof b, n = cap;
            memset(b, 0xaa, sizeof b); memset(want, 0xaa, sizeof want); memset(want, 0, cap < 16 ? cap : 16); want[0] = 16; want[1] = AF_UNIX; errno = 0;
            int r = (k & 2 ? getpeername : getsockname)(sv[k & 1], (struct sockaddr *)b, &n);
            if (r || n != 16 || memcmp(b, want, sizeof b)) {
                printf("sys814: pair-names FAIL type %d end %d %s, room for %d: %d errno %d length %d family %d\n", type[i], k & 1, k & 2 ? "peer" : "own", (int)cap, r, errno, (int)n, b[1]); bad = 1;
            }
        }
        close(sv[0]); close(sv[1]);
    }
    return bad;
}

/* mo-4zvmmv: the receive limit of a call that sends a request and waits for its answer. It is exact without a setting. With DXRUN_RPC_MIN_MS=3000 (the run "long")
 * a shorter limit becomes 3 s: backboardd allows a virtual touchscreen 32 ms for each question, and one that answers later is no touchscreen, so a UI test loses
 * its tap. A limit of 0 (is it there?), a longer limit and a receive without a request stay exact. mach_msg uses the new trap, mach_msg_trap is the old one. */
typedef mach_msg_return_t rpc_call(mach_msg_header_t *, mach_msg_option_t, mach_msg_size_t, mach_msg_size_t, mach_port_name_t, mach_msg_timeout_t, mach_port_name_t);
extern rpc_call mach_msg_trap;
struct rpc_msg { mach_msg_header_t h; int n; char trailer[64]; };
enum { RPC_AFTER_CALLER = 1000, RPC_SIZE = sizeof(mach_msg_header_t) + sizeof(int) };   /* message ID: the time to the answer in ms, or RPC_AFTER_CALLER: after the caller stopped */
static struct { mach_port_t port; dispatch_semaphore_t over; } rpc;
static void *rpc_server(void *arg)
{
    for (;;) {
        struct rpc_msg m; memset(&m, 0, sizeof m);
        if (mach_msg(&m.h, MACH_RCV_MSG, 0, sizeof m, rpc.port, 0, 0)) return arg;
        if (m.h.msgh_id == RPC_AFTER_CALLER) dispatch_semaphore_wait(rpc.over, DISPATCH_TIME_FOREVER);
        else usleep((useconds_t)m.h.msgh_id * 1000);
        m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSGH_BITS_REMOTE(m.h.msgh_bits), 0); m.h.msgh_local_port = 0; m.n++;
        mach_msg(&m.h, MACH_SEND_MSG, RPC_SIZE, 0, 0, 0, 0);   /* fails when the caller's port is gone */
    }
}
static kern_return_t rpc_ask(rpc_call *call, int answer, mach_msg_timeout_t limit, double *took)
{
    struct rpc_msg m; memset(&m, 0, sizeof m); mach_port_t r = 0;
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &r);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE); m.h.msgh_size = RPC_SIZE;
    m.h.msgh_remote_port = rpc.port; m.h.msgh_local_port = r; m.h.msgh_id = answer; m.n = 41;
    uint64_t t = clock_gettime_nsec_np(CLOCK_MONOTONIC);
    kern_return_t kr = answer < 0 ? call(&m.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof m, r, limit, 0)   /* no request */
                                  : call(&m.h, MACH_SEND_MSG | MACH_RCV_MSG | MACH_RCV_TIMEOUT, RPC_SIZE, sizeof m, r, limit, 0);
    *took = (double)(clock_gettime_nsec_np(CLOCK_MONOTONIC) - t) / 1e9;
    if (answer == RPC_AFTER_CALLER) dispatch_semaphore_signal(rpc.over);
    if (!kr && m.n != 42) kr = -1;
    mach_port_mod_refs(mach_task_self(), r, MACH_PORT_RIGHT_RECEIVE, -1);
    return kr;
}
static int rpc_limit_case(int longer)
{
    static const struct { const char *what; int answer, limit, plain, with; } t[] = {
        { "a limit of 32 ms and an answer after the caller stopped", RPC_AFTER_CALLER, 32, MACH_RCV_TIMED_OUT, -1 },
        { "a limit of 32 ms and an answer after 300 ms", 300, 32, -1, KERN_SUCCESS },
        { "a limit of 0", RPC_AFTER_CALLER, 0, MACH_RCV_TIMED_OUT, MACH_RCV_TIMED_OUT },
        { "a receive without a request", -1, 32, MACH_RCV_TIMED_OUT, MACH_RCV_TIMED_OUT },
        { "a longer limit than the setting", 3500, 30000, -1, KERN_SUCCESS },
    };
    pthread_t th; int bad = 0;
    rpc.over = dispatch_semaphore_create(0);
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &rpc.port);
    mach_port_insert_right(mach_task_self(), rpc.port, rpc.port, MACH_MSG_TYPE_MAKE_SEND);
    pthread_create(&th, NULL, rpc_server, NULL);
    for (int old = 0; old < 2; old++) for (unsigned i = 0; i < sizeof t / sizeof t[0]; i++) {
        int want = longer ? t[i].with : t[i].plain; double took = 0;
        if (want == -1) continue;   /* not a case of this run */
        kern_return_t kr = rpc_ask(old ? mach_msg_trap : mach_msg, t[i].answer, (mach_msg_timeout_t)t[i].limit, &took);
        if (kr != want || (want && took > (longer ? 2.9 : 1.5))) { printf("sys814: rpc-limit FAIL %s%s: 0x%x after %.1f s, expected 0x%x\n", t[i].what, old ? " (old trap)" : "", kr, took, want); bad = 1; }
    }
    return bad;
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
    else if (!strcmp(m, "vm-anywhere")) bad = vm_anywhere();
    else if (!strcmp(m, "vm-read")) bad = vm_read_copy();
    else if (!strcmp(m, "vm-remap")) bad = vm_remap_case();
    else if (!strcmp(m, "rpc-limit")) bad = rpc_limit_case(argc > 2);
    else if (!strcmp(m, "ulock-shared")) bad = ulock_shared();
    else if (!strcmp(m, "coop-pool")) bad = coop_pool();
    else if (!strcmp(m, "timebase")) bad = timebase();
    else if (!strcmp(m, "token-path")) bad = token_path();
    else if (!strcmp(m, "pair-names")) bad = pair_names();
    else if (!strcmp(m, "boot-time")) { bad = boot_time(argc > 2 ? argv[2] : NULL); if (argc > 2) return bad; }
    else { printf("sys814: FAIL unknown mode '%s'\n", m); return 2; }
    if (!bad) printf("sys814: %s ok\n", m);
    return bad;
}
