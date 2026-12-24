/* mo-4zvmmv: POSIX named semaphores (sem_open, sem_close, sem_unlink, sem_wait, sem_trywait, sem_post), after xnu's bsd/kern/posix_sem.c.
 * visionOS's display daemon, wakeboardd, looks for one to learn whether this is its first start since the boot, makes it, and stops when it cannot.
 *
 * A semaphore is a file of one page, mapped shared: RUN/sem/NAME in the run folder (tmpdir.c), so the dxrun processes of one session see one namespace
 * and it ends with the session, as a host's ends with its boot; without a run folder /dev/shm/dxrun.UID.sem.NAME, beside the shm_open names of bsd.c.
 * The descriptor that sem_open returns is that file's, so fork and posix_spawn pass it on as they do on Darwin (libsyscall casts the sem_t * to int;
 * xnu does not set close-on-exec on it). Unlinking the name leaves the open ones usable. Waits sleep on the count with a shared futex. As in xnu:
 * the whole string is the name ("/x" and "x" differ, no '/' is needed), it has at most 31 bytes with its 0, and the mode is not cut by the umask. */
#include "dx.h"

#define SEM_MAGIC 0x6d657344u   /* "Dsem" */
#define D_O_CREAT 0x200
#define D_O_EXCL 0x800
struct psem { u32 magic; i32 count; u32 waiters, mode; };

/* the host path of NAME, or a Darwin errno */
static int sem_path(const char *name, char *out, size_t n)
{
    if (!name) return 14; /* EFAULT */
    size_t l = 0;
    while (l < 31 && name[l]) l++;
    if (l + 1 > 31) return 63; /* ENAMETOOLONG: the length counts the final 0 */
    const char *run = dx_tmp_dir();
    int k = run ? dx_snprintf(out, n, "%s/sem", run) : dx_snprintf(out, n, "/dev/shm/dxrun.%d.sem.", (int)lsys0(L_getuid));
    if (k < 0 || (size_t)k + 1 + 3 * l + 1 > n) return 63;
    if (run) { lsys3(L_mkdirat, L_AT_FDCWD, out, 0700); out[k++] = '/'; }
    for (size_t i = 0; i < l; i++) { /* one file name for each semaphore name: '/', '%' and a '.' in front are escaped */
        if (name[i] == '/' || name[i] == '%' || (name[i] == '.' && !i)) k += dx_snprintf(out + k, n - (size_t)k, "%%%02x", (unsigned)(u8)name[i]);
        else out[k++] = name[i];
    }
    if (!l) out[k++] = '%'; /* the empty name is a name too */
    out[k] = 0;
    return 0;
}

/* the page of semaphore FD in this process, or NULL when FD is no semaphore (EBADF). It is mapped for the call only: no table to keep in step
 * with close, dup2 and fork */
static struct psem *sem_map(int fd)
{
    struct l_stat st;
    if (lsys2(L_fstat, fd, &st) < 0 || st.st_size != 4096) return NULL;
    long r = lsys6(L_mmap, 0, 4096, PROT_READ | PROT_WRITE, 1 /* MAP_SHARED */, fd, 0);
    if (r < 0 && r > -4096) return NULL;
    struct psem *s = (struct psem *)r;
    if (__atomic_load_n(&s->magic, __ATOMIC_ACQUIRE) == SEM_MAGIC) return s;
    lsys2(L_munmap, r, 4096);
    return NULL;
}
static void sem_unmap(struct psem *s) { lsys2(L_munmap, s, 4096); }

/* an existing semaphore: the owner's bits of its mode must allow what oflag asks (psem_access; the superuser may always) */
static long sem_open_old(const char *p, int oflag)
{
    long fd = lsys4(L_openat, L_AT_FDCWD, p, 2 /* O_RDWR */ | L_O_NOFOLLOW, 0);
    if (fd < 0) return fd == -2 /* ENOENT */ || fd == -23 || fd == -24 /* no descriptor left */ ? fd : -13; /* EACCES: another user's */
    struct psem *s = sem_map((int)fd);
    u32 acc = (u32)(oflag & 3) + 1, need = (acc & 1 ? 0400 : 0) | (acc & 2 ? 0200 : 0), mode = s ? s->mode : 0;
    if (s) sem_unmap(s);
    if (!s || (lsys0(L_geteuid) != 0 && (mode & need) != need)) { lsys1(L_close, fd); return s ? -13 : -22; }
    return fd;
}

/* sem_open: the new descriptor, or a negative Darwin errno */
long dx_sem_open(const char *name, int oflag, u32 mode, i32 value)
{
    char p[600], t[640];
    int e = sem_path(name, p, sizeof p);
    if (e) return -e;
    if ((oflag & D_O_CREAT) && value < 0) return -22; /* EINVAL */
    for (;;) {
        if (!(oflag & D_O_CREAT) || !(oflag & D_O_EXCL)) {
            long fd = sem_open_old(p, oflag);
            if (fd != -2 || !(oflag & D_O_CREAT)) return fd;
        }
        /* a new one is complete before it has its name, so no other process sees a half-made semaphore */
        dx_snprintf(t, sizeof t, "%s%%new.%ld", p, lsys0(L_gettid));
        lsys3(L_unlinkat, L_AT_FDCWD, t, 0);
        long fd = lsys4(L_openat, L_AT_FDCWD, t, 2 | L_O_CREAT | L_O_EXCL, 0600);
        if (fd < 0) return fd == -23 || fd == -24 ? fd : -12; /* ENOMEM: no room for another semaphore */
        struct psem s = { SEM_MAGIC, value, 0, mode & 07777 };
        long r = lsys2(L_ftruncate, fd, 4096) < 0 || lsys4(L_pwrite64, fd, &s, sizeof s, 0) != (long)sizeof s ? -12 : lsys5(L_linkat, L_AT_FDCWD, t, L_AT_FDCWD, p, 0);
        lsys3(L_unlinkat, L_AT_FDCWD, t, 0);
        if (r == 0) return fd;
        lsys1(L_close, fd);
        if (r != -17 /* EEXIST */) return -12;
        if (oflag & D_O_EXCL) return -17;
        /* another process made it first: open that one */
    }
}

long dx_sem_unlink(const char *name)
{
    char p[600];
    int e = sem_path(name, p, sizeof p);
    if (e) return -e;
    long r = lsys3(L_unlinkat, L_AT_FDCWD, p, 0);
    return r == 0 ? 0 : r == -2 ? -2 /* ENOENT */ : -13 /* EACCES */;
}

long dx_sem_close(int fd)
{
    struct psem *s = sem_map(fd);
    if (!s) return -9; /* EBADF */
    sem_unmap(s);
    return lsys1(L_close, fd);
}

static int take(struct psem *s)
{
    i32 c = __atomic_load_n(&s->count, __ATOMIC_ACQUIRE);
    while (c > 0) if (__atomic_compare_exchange_n(&s->count, &c, c - 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) return 1;
    return 0;
}

long dx_sem_wait(int fd, int try)
{
    struct psem *s = sem_map(fd);
    if (!s) return -9; /* EBADF */
    long r = 0;
    while (!take(s)) {
        if (try) { r = -35; break; } /* EAGAIN */
        __atomic_add_fetch(&s->waiters, 1, __ATOMIC_SEQ_CST);
        long w = wsys6(L_futex, &s->count, L_FUTEX_WAIT, 0, 0, 0, 0);
        __atomic_sub_fetch(&s->waiters, 1, __ATOMIC_SEQ_CST);
        if (w == -4 && dx_sig_held()) { r = -4; break; } /* EINTR */
    }
    sem_unmap(s);
    return r;
}

long dx_sem_post(int fd)
{
    struct psem *s = sem_map(fd);
    if (!s) return -9; /* EBADF */
    __atomic_add_fetch(&s->count, 1, __ATOMIC_SEQ_CST);
    if (__atomic_load_n(&s->waiters, __ATOMIC_SEQ_CST)) lsys6(L_futex, &s->count, L_FUTEX_WAKE, 1, 0, 0, 0);
    sem_unmap(s);
    return 0;
}
