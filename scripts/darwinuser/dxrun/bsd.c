/* Darwin BSD system calls translated to Linux. Layouts follow the Darwin arm64 ABI. A call returns a value, or
 * -errno with a Darwin errno; dx_errno() converts Linux errors. */
#include "dx.h"
#include "volcap.h"
#include "sysvsem.h"
#include "setattrlist.h"
#include "lseek.h"
#include "madvise.h"
#include "rusage.h"
#include "sysnums.h"

#define R(x) ({ long _r = (long)(x); _r < 0 && _r >= -4095 ? -dx_errno(_r) : _r; })

extern u64 dx_syscall_stats[];
void dx_kq_close(int fd);
void dx_kq_dup(int oldfd, int newfd);
void dx_net_close(int fd);
int dx_net_nosig(int fd);
int dx_pair_fd(long fd);
long dx_pair_msg(int n, u64 *a);
long dx_pair_name(int n, u64 *a);
long dx_necp_open(u64 *a);
long dx_necp_client_action(u64 *a);

/* ---- flags ---- */
static int oflags(int f)
{
    int r = f & 3;
    if (f & 0x4) r |= L_O_NONBLOCK;
    if (f & 0x8) r |= L_O_APPEND;
    if (f & 0x80) r |= L_O_SYNC;
    if (f & 0x100) r |= L_O_NOFOLLOW;
    if (f & 0x200) r |= L_O_CREAT;
    if (f & 0x400) r |= L_O_TRUNC;
    if (f & 0x800) r |= L_O_EXCL;
    if (f & 0x20000) r |= L_O_NOCTTY;
    if (f & 0x100000) r |= L_O_DIRECTORY;
    if (f & 0x200000) r |= L_O_PATH | L_O_NOFOLLOW;  /* O_SYMLINK */
    if (f & 0x400000) r |= L_O_DSYNC;
    if (f & 0x1000000) r |= L_O_CLOEXEC;
    return r;
}
static int oflags_back(int f)
{
    int r = f & 3;
    if (f & L_O_NONBLOCK) r |= 0x4;
    if (f & L_O_APPEND) r |= 0x8;
    return r;
}
static int atfd(long fd) { return (int)fd == -2 ? L_AT_FDCWD : (int)fd; }
static int atflags(int f)
{
    int r = 0;
    if (f & 0x20) r |= L_AT_SYMLINK_NOFOLLOW;
    if (f & 0x40) r |= L_AT_SYMLINK_FOLLOW;
    if (f & 0x80) r |= L_AT_REMOVEDIR;
    return r;
}

static void put_stat(struct l_stat *s, u8 *o)
{
    memset(o, 0, 144);
    *(u32 *)o = DX_FSID;   /* one volume, the one getfsstat reports */
    *(u16 *)(o + 4) = (u16)s->st_mode;
    *(u16 *)(o + 6) = (u16)s->st_nlink;
    *(u64 *)(o + 8) = s->st_ino;
    /* 10.INIX-688: a DXRUN_ROOT_PROGS program runs as root, so the files of the host user that runs dxrun are its own (uid and gid
     * 0), as a Mac's root daemon owns what it made: coreservicesd checks /var/folders/zz/.../ is root's before it uses it */
    u32 hu = dx.host_euid, hg = dx.host_egid;
    *(u32 *)(o + 16) = dx.as_root && s->st_uid == hu ? 0 : s->st_uid;
    *(u32 *)(o + 20) = dx.as_root && s->st_gid == hg ? 0 : s->st_gid;
    *(u32 *)(o + 24) = (u32)s->st_rdev;
    *(i64 *)(o + 32) = s->st_atim.tv_sec; *(i64 *)(o + 40) = s->st_atim.tv_nsec;
    *(i64 *)(o + 48) = s->st_mtim.tv_sec; *(i64 *)(o + 56) = s->st_mtim.tv_nsec;
    *(i64 *)(o + 64) = s->st_ctim.tv_sec; *(i64 *)(o + 72) = s->st_ctim.tv_nsec;
    *(i64 *)(o + 80) = s->st_ctim.tv_sec; *(i64 *)(o + 88) = s->st_ctim.tv_nsec; /* birthtime */
    *(i64 *)(o + 96) = s->st_size;
    *(i64 *)(o + 104) = s->st_blocks;
    *(i32 *)(o + 112) = s->st_blksize;
}

/* 10.INIX-666: BSD file flags (chflags, st_flags). Linux has none, so they are kept in a user extended attribute of the host file, which
 * every later Darwin process sees: lsd sets UF_DATAVAULT (0x80) on its database directory, opens it again and checks st_flags before it
 * saves anything there. Where the host file system has no user xattrs the flags read as 0, as before. */
#define BSDFLAGS_XATTR "user.dxrun.bsdflags"
static int has_dotdot_or_slashslash(const char *p)
{
    for (const char *q = p; *q; q++) {
        if (q[0] == '/' && q[1] == '/') return 1;
        if (q[0] == '/' && q[1] == '.' && (!q[2] || q[2] == '/' || (q[2] == '.' && (!q[3] || q[3] == '/')))) return 1;
    }
    return 0;
}
int dx_under_readonly_root(const char *hp)
{
    if (!hp || has_dotdot_or_slashslash(hp)) return 0;
    if (dx.simroot && !strncmp(hp, dx.simroot, dx.simrootlen) && (hp[dx.simrootlen] == '/' || !hp[dx.simrootlen])) return 1;
    if (dx.root && !strncmp(hp, dx.root, dx.rootlen) && hp[dx.rootlen] == '/') {
        const char *t = hp + dx.rootlen;
        static const char *const ro[] = { "/System", "/usr", "/Library", "/bin", "/sbin" };
        for (unsigned i = 0; i < sizeof ro / sizeof *ro; i++) {
            size_t l = strlen(ro[i]);
            if (!strncmp(t, ro[i], l) && (t[l] == '/' || !t[l])) return 1;
        }
    }
    return 0;
}
static void stat_flags(const char *hp, int fd, int nofollow, u8 *o)
{
    if (dx_under_readonly_root(hp)) return;
    u32 f = 0;
    long r = fd >= 0 ? lsys4(L_fgetxattr, fd, BSDFLAGS_XATTR, &f, 4) : lsys4(nofollow ? L_lgetxattr : L_getxattr, hp, BSDFLAGS_XATTR, &f, 4);
    if (r == 4) *(u32 *)(o + 116) = f;
}

/* 14.INIX-806: lock-free per-fd cache of readonly-root and sealed-system bits so do_fstat skips
 * /proc/thread-self/fd/<fd> readlinkat and L_fgetxattr on every fstat of an open file. */
#define FD_META_N 1024
#define FD_META_KNOWN  1u
#define FD_META_RO     2u
#define FD_META_SEALED 4u
static u8 fd_meta[FD_META_N];

static inline void fd_meta_clear(int fd)
{
    if ((unsigned)fd < FD_META_N) __atomic_store_n(&fd_meta[fd], 0, __ATOMIC_RELAXED);
}

static inline void fd_meta_set(int fd, int ro, int sealed)
{
    if ((unsigned)fd >= FD_META_N) return;
    u8 v = (u8)(FD_META_KNOWN | (ro ? FD_META_RO : 0u) | (sealed ? FD_META_SEALED : 0u));
    __atomic_store_n(&fd_meta[fd], v, __ATOMIC_RELAXED);
}

static inline void fd_meta_dup(int oldfd, int newfd)
{
    if ((unsigned)newfd >= FD_META_N) return;
    u8 v = (unsigned)oldfd < FD_META_N ? __atomic_load_n(&fd_meta[oldfd], __ATOMIC_RELAXED) : 0;
    __atomic_store_n(&fd_meta[newfd], v, __ATOMIC_RELAXED);
}
static long set_flags(const char *hp, int fd, int nofollow, u32 f)
{
    if (!hp && fd < 0) return -9;
    long r = fd >= 0 ? lsys5(L_fsetxattr, fd, BSDFLAGS_XATTR, &f, 4, 0) : lsys5(nofollow ? L_lsetxattr : L_setxattr, hp, BSDFLAGS_XATTR, &f, 4, 0);
    if (r == -2 || r == -9 || r == -20) return R(r);   /* ENOENT, EBADF, ENOTDIR: the file is not there */
    return 0;                                            /* EOPNOTSUPP, EPERM, ...: accepted and dropped */
}

/* 10.INIX-777: st_birthtime is the file's birth time, which no later write changes (it was ctime, which every write and chmod moves:
 * a consumer's database quarantine names a file by device, inode and birth time and saw another file after SQLite's close wrote it).
 * Linux gives it through statx where the file system keeps it (ext4, xfs, btrfs, tmpfs); elsewhere ctime stays, as before. */
int dx_btime(int dfd, const char *path, int lflags, struct l_timespec *ts)
{
    u8 x[256];
    long r = lsys5(L_statx, dfd, path, lflags | (path[0] ? 0 : 0x1000 /* AT_EMPTY_PATH */), 0x800 /* STATX_BTIME */, x);
    if (r < 0 || !(*(u32 *)x & 0x800)) return 0;
    ts->tv_sec = *(i64 *)(x + 80); ts->tv_nsec = *(u32 *)(x + 88);
    return 1;
}

/* 10.INIX-777: a wait status with Darwin's signal numbers (SIGUSR1 is Linux's 10, Darwin's SIGBUS); the layout is the same */
static int wstatus_l2d(int st)
{
    int lo = st & 0x7f;
    if (lo == 0x7f) return (st & ~0xff00) | (dx_sig_from_linux((st >> 8) & 0xff) << 8); /* stopped */
    if (lo) return (st & ~0x7f) | dx_sig_from_linux(lo);                                /* ended by a signal */
    return st;
}

/* 10.INIX-750: 1 when host path HP is in the Darwin root's sealed system volume (/System, /bin, /sbin, /usr but /usr/local). On a Mac
 * every file there is root:wheel; the root's copy on Linux belongs to the user that unpacked it. a consumer's component launcher runs a script
 * only through an interpreter that root owns (stat("/bin/sh").st_uid == 0). */
static int sealed_system(const char *hp)
{
    const char *d = dx_strip_root(hp);
    if (!d || *d != '/') return 0;
    static const char *const top[] = { "/System", "/bin", "/sbin", "/usr" };
    for (unsigned i = 0; i < sizeof top / sizeof *top; i++) {
        size_t l = strlen(top[i]);
        if (!strncmp(d, top[i], l) && (d[l] == '/' || !d[l])) return strncmp(d, "/usr/local", 10) || (d[10] != '/' && d[10]);
    }
    return 0;
}

/* the owner of a file of the host user that is in the sealed system volume: root:wheel, the same in stat, lstat, fstatat, fstat and
 * getattrlist (a program may compare them). HP is the host path, absolute, or relative to DFD (L_AT_FDCWD: the working directory); with
 * no HP, the file open on DFD. */
static int sealed_owner_ex(struct l_stat *s, int dfd, const char *hp, char *out_path, size_t out_n)
{
    if (out_path && out_n) out_path[0] = 0;
    if (!dx.root || s->st_uid != dx.host_euid) return 0;
    if (hp && hp[0] == '/' && !out_path) {
        if (sealed_system(hp)) { s->st_uid = s->st_gid = 0; return 1; }
        return 0;
    }
    char full[4096];
    if (hp && hp[0] == '/') dx_strlcpy(full, hp, sizeof full);
    else {
        long n;
        if (dfd >= 0) { char p[64]; dx_snprintf(p, sizeof p, "/proc/thread-self/fd/%d", dfd); n = lsys4(L_readlinkat, L_AT_FDCWD, p, full, sizeof full - 1); }
        else n = lsys2(L_getcwd, full, sizeof full) > 0 ? (long)strlen(full) : -1;
        if (n <= 0) return 0;
        full[n] = 0;
        if (hp && hp[0]) { dx_strlcpy(full + n, "/", sizeof full - n); dx_strlcpy(full + n + 1, hp, sizeof full - n - 1); }
    }
    if (out_path && out_n) dx_strlcpy(out_path, full, out_n);
    if (sealed_system(full)) { s->st_uid = s->st_gid = 0; return 1; }
    return 0;
}

void dx_sealed_owner(struct l_stat *s, int dfd, const char *hp)
{
    sealed_owner_ex(s, dfd, hp, NULL, 0);
}

static inline u64 mkdev_linux(u32 maj, u32 min)
{
    return ((u64)(maj & 0xfffff000u) << 32) | ((u64)(maj & 0x00000fffu) << 8)
        | ((u64)(min & 0xffffff00u) << 12) | (u64)(min & 0x000000ffu);
}

static void statx_to_lstat(const u8 *x, struct l_stat *s)
{
    memset(s, 0, sizeof *s);
    s->st_dev = mkdev_linux(*(const u32 *)(x + 136), *(const u32 *)(x + 140));
    s->st_ino = *(const u64 *)(x + 32);
    s->st_mode = *(const u16 *)(x + 28);
    s->st_nlink = *(const u32 *)(x + 16);
    s->st_uid = *(const u32 *)(x + 20);
    s->st_gid = *(const u32 *)(x + 24);
    s->st_rdev = mkdev_linux(*(const u32 *)(x + 128), *(const u32 *)(x + 132));
    s->st_size = *(const i64 *)(x + 40);
    s->st_blksize = (i32)*(const u32 *)(x + 4);
    s->st_blocks = *(const i64 *)(x + 48);
    s->st_atim.tv_sec = *(const i64 *)(x + 64); s->st_atim.tv_nsec = *(const u32 *)(x + 72);
    s->st_mtim.tv_sec = *(const i64 *)(x + 112); s->st_mtim.tv_nsec = *(const u32 *)(x + 120);
    s->st_ctim.tv_sec = *(const i64 *)(x + 96); s->st_ctim.tv_nsec = *(const u32 *)(x + 104);
}

static long do_fstat(int fd, u64 out, int with_flags)
{
    u8 x[256];
    long r = lsys5(L_statx, fd, "", L_AT_EMPTY_PATH, 0xfff /* STATX_BASIC_STATS | STATX_BTIME */, x);
    if (r < 0) return -dx_errno(r);
    struct l_stat s;
    statx_to_lstat(x, &s);
    u8 fm = (unsigned)fd < FD_META_N ? __atomic_load_n(&fd_meta[fd], __ATOMIC_RELAXED) : 0;
    if (fm & FD_META_KNOWN) {
        if ((fm & FD_META_SEALED) && dx.root && s.st_uid == dx.host_euid) s.st_uid = s.st_gid = 0;
        put_stat(&s, (u8 *)out);
        if (*(u32 *)x & 0x800 /* STATX_BTIME */) {
            *(i64 *)((u8 *)out + 80) = *(i64 *)(x + 80);
            *(i64 *)((u8 *)out + 88) = *(u32 *)(x + 88);
        }
        if (with_flags && !(fm & FD_META_RO)) stat_flags(NULL, fd, 0, (u8 *)out);
        return 0;
    }
    char fpath[4096];
    sealed_owner_ex(&s, fd, NULL, fpath, sizeof fpath);
    put_stat(&s, (u8 *)out);
    if (*(u32 *)x & 0x800 /* STATX_BTIME */) {
        *(i64 *)((u8 *)out + 80) = *(i64 *)(x + 80);
        *(i64 *)((u8 *)out + 88) = *(u32 *)(x + 88);
    }
    if (with_flags) stat_flags(fpath[0] ? fpath : NULL, fd, 0, (u8 *)out);
    return 0;
}

static long do_stat(int dfd, const char *path, u64 out, int lflags)
{
    char hp[4096];
    if (!path) return -14; /* 14.INIX-814: EFAULT, as xnu */
    DX_TRACE(1, "    path %s\n", path);
    if (dfd == L_AT_FDCWD || path[0] == '/') { long e = (lflags & L_AT_SYMLINK_NOFOLLOW ? dx_hostpath : dx_hostpath_follow)(path, hp, sizeof hp); if (e) return e; }
    else dx_strlcpy(hp, path, sizeof hp);
    u8 x[256];
    long r = lsys5(L_statx, dfd, hp, lflags, 0xfff /* STATX_BASIC_STATS | STATX_BTIME */, x);
    if (r < 0) return -dx_errno(r);
    struct l_stat s;
    statx_to_lstat(x, &s);
    dx_sealed_owner(&s, dfd, hp); /* root:wheel (10.INIX-750) */
    put_stat(&s, (u8 *)out);
    if (*(u32 *)x & 0x800 /* STATX_BTIME */) {
        *(i64 *)((u8 *)out + 80) = *(i64 *)(x + 80);
        *(i64 *)((u8 *)out + 88) = *(u32 *)(x + 88);
    }
    if (dfd == L_AT_FDCWD || hp[0] == '/') stat_flags(hp, -1, lflags & L_AT_SYMLINK_NOFOLLOW, (u8 *)out);
    return 0;
}

/* fsgetpath(buf, size, fsid, objid) needs a path for an inode: remember the files that were opened.
 * 10.INIX-863: a chain per slot. One entry per slot lost the older inode when a new file hashed to its slot: then the host dyld's
 * fsgetpath of the simulator's shared cache gave ENOENT and dyld crashed in strlen(NULL) (main consumer setup run 44160162862). */
#define INOTAB_SZ 16384
struct inopath { u64 ino; char *path; struct inopath *next; };
static struct inopath *inotab[INOTAB_SZ];
DX_LOCK(inolock);
void dx_ino_atfork(int take) { if (take) dx_lock(&inolock); else dx_unlock(&inolock); } /* 10.INIX-827 */
static u64 syslog_fds; /* 10.INIX-670: fds connected to /var/run/syslog, whose datagrams go to the trace */
/* 10.INIX-856: also the IDs getattrlist reports (fs.c pack: the object's own ID and its parent directory's), so fsgetpath finds them */
void dx_remember_path(u64 ino, const char *dpath)
{
    dx_lock(&inolock);
    struct inopath **h = &inotab[(ino * 2654435761u) & (INOTAB_SZ - 1)], *e = *h;
    while (e && e->ino != ino) e = e->next;
    if (!e && (e = dx_calloc(sizeof *e))) { e->ino = ino; e->next = *h; *h = e; }
    if (e && (!e->path || strcmp(e->path, dpath))) { if (e->path) dx_free(e->path); e->path = dx_strdup(dpath); }
    dx_unlock(&inolock);
}
static void remember_ino(int fd, const char *known_hp)
{
    struct l_stat st;
    if (lsys2(L_fstat, fd, &st) < 0 || (st.st_mode & 0170000) != 0100000) return;
    char full[4096];
    if (known_hp && known_hp[0] == '/' && dx_under_readonly_root(known_hp)) {
        dx_strlcpy(full, known_hp, sizeof full);
        dx_darwinpath(full);
        dx_remember_path(st.st_ino, full);
        return;
    }
    char p[64]; dx_snprintf(p, sizeof p, "/proc/thread-self/fd/%d", fd);
    long n = lsys4(L_readlinkat, L_AT_FDCWD, p, full, sizeof full - 1);
    if (n <= 0) return;
    full[n] = 0;
    fd_meta_set(fd, dx_under_readonly_root(full), sealed_system(full));
    dx_darwinpath(full);
    dx_remember_path(st.st_ino, full);
}
static long do_fsgetpath(u64 *a)
{
    u64 ino = a[3]; long r = -2;
    dx_lock(&inolock);
    struct inopath *e = inotab[(ino * 2654435761u) & (INOTAB_SZ - 1)];
    while (e && e->ino != ino) e = e->next;
    /* 10.INIX-954: APFS and HFS+ always assign file ID 2 (kFSRootDirectoryID) to the volume root "/". CarbonCore asks
     * fsgetpath for object 2 while resolving bundles; without "/" here lsd fails to scan CoreTypes.bundle (-10813) and
     * builds a store with zero Type units, so .html resolves to application/octet-stream instead of text/html. */
    const char *path = ino == 2 ? "/" : (e && e->path) ? e->path : NULL; /* ID 2 first: a Linux mount root (ext4) has inode 2 too */
    if (path) {
        size_t l = strlen(path) + 1;
        if (l > a[1]) r = -63; else { memcpy((void *)a[0], path, l); r = (long)l; }
    }
    dx_unlock(&inolock);
    return r;
}

static long do_open(int dfd, const char *path, int flags, int mode)
{
    char hp[4096];
    if (!path) return -14; /* 14.INIX-814: EFAULT, as xnu (IconServices opens a nil URL path) */
    DX_TRACE(1, "    path %s\n", path);
    /* 10.INIX-688: /dev/fsevents (xnu bsd/vfs/vfs_fsevents.c), which coreservicesd opens for its file-ID tree and aborts
     * without. The stand-in is a blocking eventfd that never reports an event; do_ioctl answers the FSEVENTS_ requests. */
    if (!strcmp(path, "/dev/fsevents")) { long r = lsys2(L_eventfd2, 0, (flags & 0x1000000) ? 0x80000 : 0); if (r >= 0) fd_meta_clear((int)r); return R(r); }
    /* Darwin O_NOFOLLOW 0x100, O_SYMLINK 0x200000: the call is on the link itself */
    if (dfd == L_AT_FDCWD || path[0] == '/') { long e = (flags & 0x200100 ? dx_hostpath : dx_hostpath_follow)(path, hp, sizeof hp); if (e) return e; }
    else dx_strlcpy(hp, path, sizeof hp);
    long r;
    /* 10.INIX-730: O_SYMLINK opens a symbolic link itself, and any other file as a plain open would (ditto opens each source file of a
     * copy so and reads it). Only a link gets the Linux O_PATH descriptor, which cannot be read. */
    if (flags & 0x200000) {
        r = lsys4(L_openat, dfd, hp, oflags(flags & ~0x200000) | L_O_NOFOLLOW, mode);
        if (r == -40 /* ELOOP: a symbolic link */) r = lsys4(L_openat, dfd, hp, oflags(flags), mode);
    } else r = lsys4(L_openat, dfd, hp, oflags(flags), mode);
    if (r >= 0) {
        int abs_hp = (dfd == L_AT_FDCWD || path[0] == '/') && hp[0] == '/';
        /* Only eagerly cache fd_meta for canonical paths inside simroot or the sealed system volume;
         * other paths (relative, symlinks, /Library, writable) fall through to remember_ino's
         * /proc/thread-self/fd readlinkat or do_fstat's slow path. */
        if (abs_hp && dx_under_readonly_root(hp) &&
            ((dx.simroot && !strncmp(hp, dx.simroot, dx.simrootlen) && (hp[dx.simrootlen] == '/' || !hp[dx.simrootlen])) || sealed_system(hp)))
            fd_meta_set((int)r, 1, sealed_system(hp));
        else
            fd_meta_clear((int)r);
        if (!(flags & 0x100000)) remember_ino((int)r, abs_hp ? hp : NULL);
    }
    return R(r);
}

#define PATHARG(i) char hp##i[4096]; { DX_TRACE(2, "    path %s\n", (const char *)a[i]); long e_ = dx_hostpath((const char *)a[i], hp##i, sizeof hp##i); if (e_) return e_; }
#define PATHARGF(i) char hp##i[4096]; { DX_TRACE(2, "    path %s\n", (const char *)a[i]); long e_ = dx_hostpath_follow((const char *)a[i], hp##i, sizeof hp##i); if (e_) return e_; }  /* follows a last link (10.INIX-756) */

/* mmap: Darwin flags MAP_SHARED 1, MAP_PRIVATE 2, MAP_FIXED 0x10, MAP_ANON 0x1000, MAP_JIT 0x800, MAP_NORESERVE 0x40,
 * MAP_NOCACHE 0x400, MAP_RESILIENT_* etc; results are aligned to 16 KiB, the Darwin page size */
/* 10.INIX-680: Darwin's arm64 pages are 16 KiB, the host's 4 KiB. Past the end of a mapped file Darwin reads zeros up to the end of the 16 KiB
 * page that holds the last byte; Linux raises SIGBUS from the next 4 KiB page on. swift-frontend's module reader reads a word past the end of a
 * .swiftmodule (the SIGBUS at a 4 KiB boundary while reading Combine and RealityKit), so that tail is backed with anonymous zero pages here. */
static void zero_tail(u64 base, u64 len, int fd, u64 off, int prot)
{
    struct l_stat st;
    if (fd < 0 || lsys2(L_fstat, fd, &st) < 0 || (st.st_mode & 0170000) != 0100000 || (u64)st.st_size <= off) return;
    u64 eof = base + ((u64)st.st_size - off), a4 = (eof + 0xfff) & ~0xffful, a16 = (eof + 0x3fff) & ~0x3ffful, lim = base + ((len + 0xfff) & ~0xffful);
    if (a16 > lim) a16 = lim;
    if (a4 < a16) lsys6(L_mmap, a4, a16 - a4, prot, L_MAP_PRIVATE | L_MAP_ANON | L_MAP_FIXED, -1, 0);
}

static long do_mmap(u64 *a)
{
    u64 addr = a[0], len = a[1]; int prot = (int)a[2] & 7, fl = (int)a[3], fd = (int)a[4]; u64 off = a[5];
    int lf = (fl & 1 ? L_MAP_SHARED : 0) | (fl & 2 ? L_MAP_PRIVATE : 0);
    if (!(fl & 3)) lf |= L_MAP_PRIVATE;
    if (fl & 0x1000) { lf |= L_MAP_ANON; fd = -1; off = 0; lf |= L_MAP_NORESERVE; }
    if (fl & 0x10) lf |= L_MAP_FIXED;
    if (fl & 0x40) lf |= L_MAP_NORESERVE;
    if (!len) return -22;
    int cache_fd = (lf & L_MAP_PRIVATE) ? fd : -1;
    if (fl & 0x10) {
        long r = lsys6(L_mmap, addr, len, prot | (fd >= 0 && (prot & PROT_EXEC) ? PROT_WRITE : 0), lf, fd, off);
        if (r < 0 && r >= -4095) return -dx_errno(r);
        u64 plen = (len + 0xfff) & ~0xffful;
        dx_va_mapped((u64)r, plen);
        dx_dyld_altname_unmapped((u64)r, plen);
        if (fd >= 0 && (prot & PROT_EXEC)) { dx_patch_mapping_fd(cache_fd, off, (void *)r, len); lsys3(L_mprotect, r, len, prot); }
        zero_tail((u64)r, len, fd, off, prot);
        return r;
    }
    /* no fixed address: Darwin placement (first free range at or above the hint, 16 KiB aligned) */
    u64 rlen = (len + 0x3fff) & ~0x3ffful;
    long r = dx_va_map(addr & ~0x3ffful, rlen, 0x4000, prot | (fd >= 0 && (prot & PROT_EXEC) ? PROT_WRITE : 0), lf, fd, off);
    if (r < 0 && r >= -4095) return -dx_errno(r);
    if (fd >= 0 && (prot & PROT_EXEC)) { dx_patch_mapping_fd(cache_fd, off, (void *)r, rlen); lsys3(L_mprotect, r, rlen, prot); }
    zero_tail((u64)r, rlen, fd, off, prot);
    return r;
}

/* the directory offset of the getdents64 entry at byte q of lb (d_off of the entry before it, or pos for the first) */
/* A directory in the order APFS lists it. Tools see the order (momc's VersionInfo.plist depends on it), so it must not be the host file system's: the entries
 * are sorted by the key of a case-insensitive APFS volume, the 22 bit CRC-32C of the case-folded UTF-32 name and the name length, highest first
 * (scripts/appletools/coredata.py apfs_listing_order, fitted to 99 momc runs). shortcut: only ASCII is case-folded and names are not normalised to NFD, so a
 * directory with non-ASCII names may list in another order. The fd's Linux position holds the index of the next entry (rewinddir and seekdir keep working). */
static const u32 crc32c_tab[256] = {
    0x00000000u, 0xf26b8303u, 0xe13b70f7u, 0x1350f3f4u, 0xc79a971fu, 0x35f1141cu, 0x26a1e7e8u, 0xd4ca64ebu,
    0x8ad958cfu, 0x78b2dbccu, 0x6be22838u, 0x9989ab3bu, 0x4d43cfd0u, 0xbf284cd3u, 0xac78bf27u, 0x5e133c24u,
    0x105ec76fu, 0xe235446cu, 0xf165b798u, 0x030e349bu, 0xd7c45070u, 0x25afd373u, 0x36ff2087u, 0xc494a384u,
    0x9a879fa0u, 0x68ec1ca3u, 0x7bbcef57u, 0x89d76c54u, 0x5d1d08bfu, 0xaf768bbcu, 0xbc267848u, 0x4e4dfb4bu,
    0x20bd8edeu, 0xd2d60dddu, 0xc186fe29u, 0x33ed7d2au, 0xe72719c1u, 0x154c9ac2u, 0x061c6936u, 0xf477ea35u,
    0xaa64d611u, 0x580f5512u, 0x4b5fa6e6u, 0xb93425e5u, 0x6dfe410eu, 0x9f95c20du, 0x8cc531f9u, 0x7eaeb2fau,
    0x30e349b1u, 0xc288cab2u, 0xd1d83946u, 0x23b3ba45u, 0xf779deaeu, 0x05125dadu, 0x1642ae59u, 0xe4292d5au,
    0xba3a117eu, 0x4851927du, 0x5b016189u, 0xa96ae28au, 0x7da08661u, 0x8fcb0562u, 0x9c9bf696u, 0x6ef07595u,
    0x417b1dbcu, 0xb3109ebfu, 0xa0406d4bu, 0x522bee48u, 0x86e18aa3u, 0x748a09a0u, 0x67dafa54u, 0x95b17957u,
    0xcba24573u, 0x39c9c670u, 0x2a993584u, 0xd8f2b687u, 0x0c38d26cu, 0xfe53516fu, 0xed03a29bu, 0x1f682198u,
    0x5125dad3u, 0xa34e59d0u, 0xb01eaa24u, 0x42752927u, 0x96bf4dccu, 0x64d4cecfu, 0x77843d3bu, 0x85efbe38u,
    0xdbfc821cu, 0x2997011fu, 0x3ac7f2ebu, 0xc8ac71e8u, 0x1c661503u, 0xee0d9600u, 0xfd5d65f4u, 0x0f36e6f7u,
    0x61c69362u, 0x93ad1061u, 0x80fde395u, 0x72966096u, 0xa65c047du, 0x5437877eu, 0x4767748au, 0xb50cf789u,
    0xeb1fcbadu, 0x197448aeu, 0x0a24bb5au, 0xf84f3859u, 0x2c855cb2u, 0xdeeedfb1u, 0xcdbe2c45u, 0x3fd5af46u,
    0x7198540du, 0x83f3d70eu, 0x90a324fau, 0x62c8a7f9u, 0xb602c312u, 0x44694011u, 0x5739b3e5u, 0xa55230e6u,
    0xfb410cc2u, 0x092a8fc1u, 0x1a7a7c35u, 0xe811ff36u, 0x3cdb9bddu, 0xceb018deu, 0xdde0eb2au, 0x2f8b6829u,
    0x82f63b78u, 0x709db87bu, 0x63cd4b8fu, 0x91a6c88cu, 0x456cac67u, 0xb7072f64u, 0xa457dc90u, 0x563c5f93u,
    0x082f63b7u, 0xfa44e0b4u, 0xe9141340u, 0x1b7f9043u, 0xcfb5f4a8u, 0x3dde77abu, 0x2e8e845fu, 0xdce5075cu,
    0x92a8fc17u, 0x60c37f14u, 0x73938ce0u, 0x81f80fe3u, 0x55326b08u, 0xa759e80bu, 0xb4091bffu, 0x466298fcu,
    0x1871a4d8u, 0xea1a27dbu, 0xf94ad42fu, 0x0b21572cu, 0xdfeb33c7u, 0x2d80b0c4u, 0x3ed04330u, 0xccbbc033u,
    0xa24bb5a6u, 0x502036a5u, 0x4370c551u, 0xb11b4652u, 0x65d122b9u, 0x97baa1bau, 0x84ea524eu, 0x7681d14du,
    0x2892ed69u, 0xdaf96e6au, 0xc9a99d9eu, 0x3bc21e9du, 0xef087a76u, 0x1d63f975u, 0x0e330a81u, 0xfc588982u,
    0xb21572c9u, 0x407ef1cau, 0x532e023eu, 0xa145813du, 0x758fe5d6u, 0x87e466d5u, 0x94b49521u, 0x66df1622u,
    0x38cc2a06u, 0xcaa7a905u, 0xd9f75af1u, 0x2b9cd9f2u, 0xff56bd19u, 0x0d3d3e1au, 0x1e6dcdeeu, 0xec064eedu,
    0xc38d26c4u, 0x31e6a5c7u, 0x22b65633u, 0xd0ddd530u, 0x0417b1dbu, 0xf67c32d8u, 0xe52cc12cu, 0x1747422fu,
    0x49547e0bu, 0xbb3ffd08u, 0xa86f0efcu, 0x5a048dffu, 0x8ecee914u, 0x7ca56a17u, 0x6ff599e3u, 0x9d9e1ae0u,
    0xd3d3e1abu, 0x21b862a8u, 0x32e8915cu, 0xc083125fu, 0x144976b4u, 0xe622f5b7u, 0xf5720643u, 0x07198540u,
    0x590ab964u, 0xab613a67u, 0xb831c993u, 0x4a5a4a90u, 0x9e902e7bu, 0x6cfbad78u, 0x7fab5e8cu, 0x8dc0dd8fu,
    0xe330a81au, 0x115b2b19u, 0x020bd8edu, 0xf0605beeu, 0x24aa3f05u, 0xd6c1bc06u, 0xc5914ff2u, 0x37faccf1u,
    0x69e9f0d5u, 0x9b8273d6u, 0x88d28022u, 0x7ab90321u, 0xae7367cau, 0x5c18e4c9u, 0x4f48173du, 0xbd23943eu,
    0xf36e6f75u, 0x0105ec76u, 0x12551f82u, 0xe03e9c81u, 0x34f4f86au, 0xc69f7b69u, 0xd5cf889du, 0x27a40b9eu,
    0x79b737bau, 0x8bdcb4b9u, 0x988c474du, 0x6ae7c44eu, 0xbe2da0a5u, 0x4c4623a6u, 0x5f16d052u, 0xad7d5351u,
};
static inline u32 crc32c_add(u32 crc, u8 b)
{
    return (crc >> 8) ^ crc32c_tab[(crc ^ b) & 0xffu];
}

static u64 apfs_key(const char *name)
{
    if (name[0] == '.' && (!name[1] || (name[1] == '.' && !name[2]))) return ~0ul - (u64)name[1]; /* . and .. come first */
    u32 crc = 0xFFFFFFFF; size_t len = strlen(name);
    for (const u8 *p = (const u8 *)name; *p; ) {
        u32 c = *p;
        int more = c < 0x80 ? 0 : c < 0xe0 ? 1 : c < 0xf0 ? 2 : 3;
        c = more == 0 ? c : more == 1 ? c & 0x1f : more == 2 ? c & 0x0f : c & 0x07;
        p++;
        for (int i = 0; i < more && *p; i++) c = c << 6 | (*p++ & 0x3f);
        if (c >= 'A' && c <= 'Z') c += 32;
        for (int i = 0; i < 4; i++) crc = crc32c_add(crc, (u8)(c >> (8 * i)));
    }
    return (u64)(~crc & 0x3FFFFF) << 10 | ((len + 1) & 0x3ff);
}

/* the listing order: highest key first, then by name (10.INIX-864: a total order, so a reader can go on after the entry it saw last) */
static int dir_after(u64 ka, const char *na, u64 kb, const char *nb) { return ka < kb || (ka == kb && strcmp(na, nb) > 0); }
static int dir_before(const struct dx_dirent *a, const struct dx_dirent *b) { return dir_after(b->key, b->name, a->key, a->name); }

long dx_dir_load(int fd, struct dx_dir *d)
{
    u8 sb[32768] __attribute__((aligned(8)));
    u64 total = 0; u32 n = 0;
    int small = 1;
    lsys3(L_lseek, fd, 0, 0);
    for (;;) {
        u8 *dst = small ? sb + total : sb;
        size_t cap = small ? sizeof sb - (size_t)total : 8192;
        if (small && cap < 1024) { small = 0; dst = sb; cap = 8192; }
        long r = lsys3(L_getdents64, fd, dst, cap);
        if (r < 0) return r;
        if (r == 0) break;
        for (long q = 0; q < r; q += *(u16 *)(dst + q + 16)) n++;
        total += (u64)r;
    }
    if (small) {
        d->size = total + (u64)n * sizeof(struct dx_dirent);
        if (!d->size) d->size = 4096;
        long m = lsys6(L_mmap, 0, d->size, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
        if (m < 0 && m > -4096) return m;
        d->ent = (struct dx_dirent *)m;
        u8 *o = (u8 *)m + (u64)n * sizeof(struct dx_dirent);
        if (total) memcpy(o, sb, (size_t)total);
        u32 k = 0;
        for (u64 q = 0; q < total && k < n; q += *(u16 *)(o + q + 16)) {
            d->ent[k].name = (char *)o + q + 19; d->ent[k].type = o[q + 18];
            d->ent[k].ino = *(u64 *)(o + q); d->ent[k].key = apfs_key(d->ent[k].name); k++;
        }
        d->n = n = k;
    } else {
        d->size = total + (u64)n * sizeof(struct dx_dirent) + 8192;
        long m = lsys6(L_mmap, 0, d->size, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_ANON, -1, 0);
        if (m < 0 && m > -4096) return m;
        d->ent = (struct dx_dirent *)m;
        u8 *o = (u8 *)m + (u64)n * sizeof(struct dx_dirent), *end = (u8 *)m + d->size;
        u32 k = 0;
        lsys3(L_lseek, fd, 0, 0);
        while (end - o >= 8192) { /* the directory may have changed since the count */
            long r = lsys3(L_getdents64, fd, o, 8192);
            if (r <= 0) break;
            for (long q = 0; q < r && k < n; q += *(u16 *)(o + q + 16)) {
                d->ent[k].name = (char *)o + q + 19; d->ent[k].type = o[q + 18];
                d->ent[k].ino = *(u64 *)(o + q); d->ent[k].key = apfs_key(d->ent[k].name); k++;
            }
            o += r;
        }
        d->n = n = k;
    }
    u32 gap = 1;
    while (gap < n / 3) gap = gap * 3 + 1;
    for (; gap; gap /= 3) /* Knuth shell sort, highest key first */
        for (u32 i = gap; i < n; i++) {
            struct dx_dirent t = d->ent[i]; u32 j = i;
            for (; j >= gap && dir_before(&t, &d->ent[j - gap]); j -= gap) d->ent[j] = d->ent[j - gap];
            d->ent[j] = t;
        }
    return 0;
}

void dx_dir_free(struct dx_dir *d) { lsys2(L_munmap, d->ent, d->size); }

/* 10.INIX-753: the sorted listing of the directory a getdirentries64 or getattrlistbulk loop is reading. Each call used to load and sort the
 * whole directory again, so a listing of N entries in 8 KB calls cost O(N^2): Security's code identity of a test binary lists its folder
 * (Cargo's deps/, 22k entries) several times, seconds each under qemu. One listing is kept and reused while the same descriptor reads on from
 * where it stopped (position > 0) and the folder is the same one, unchanged (device, inode, change and modification times); position 0
 * (rewinddir, a new opendir) always loads afresh, so what a reader sees is what it saw before. */
/* DC_SLOTS listings at once: test threads list the same folder side by side, each on its own descriptor; one slot would make them evict
 * each other on every call. A slot is taken by the reader at position 0 and given back at EOF or when the oldest slot is reused. */
#define DC_SLOTS 16
struct dc_slot { int fd, valid, busy; u64 dev, ino, used; i64 ct[2], mt[2]; struct dx_dir d; };
static struct { dx_lock_t lk; u64 tick; struct dc_slot s[DC_SLOTS]; } dcache;
DX_LOCKREF(dcache.lk, "dcache.lk"); /* 10.INIX-827 */

static int dc_same(struct dc_slot *c, int fd, const struct l_stat *ds)
{
    return c->valid && c->fd == fd && c->dev == ds->st_dev && c->ino == ds->st_ino && c->ct[0] == ds->st_ctim.tv_sec &&
           c->ct[1] == ds->st_ctim.tv_nsec && c->mt[0] == ds->st_mtim.tv_sec && c->mt[1] == ds->st_mtim.tv_nsec;
}

/* 10.INIX-864: *pos is the index of the next entry in the listing. When the folder changed under a reader that is part-way (remove_dir_all
 * unlinks each entry before its next getdirentries64 call), the listing is loaded again and *pos moves to the first entry after the one the
 * reader saw last, as on APFS, whose position is a hash cookie; going on at the old index skipped one surviving entry per entry gone. */
long dx_dir_get(int fd, long *pos, struct dx_dir *d)
{
    struct l_stat ds;
    long fe = lsys2(L_fstat, fd, &ds);
    u64 lastkey = 0; char last[1024]; int have = 0;
    dx_lock(&dcache.lk);
    struct dc_slot *c = NULL;
    for (int i = 0; i < DC_SLOTS; i++) {
        struct dc_slot *x = &dcache.s[i];
        if (x->valid && x->fd == fd && (fe || *pos <= 0 || !dc_same(x, fd, &ds))) {
            if (!fe && *pos > 0 && (u64)*pos <= x->d.n && x->dev == ds.st_dev && x->ino == ds.st_ino) {
                lastkey = x->d.ent[*pos - 1].key; dx_strlcpy(last, x->d.ent[*pos - 1].name, sizeof last); have = 1;
            }
            if (!x->busy) { dx_dir_free(&x->d); x->valid = 0; }
            continue;
        }
        if (!fe && *pos > 0 && !x->busy && dc_same(x, fd, &ds)) c = x;
    }
    if (c) { c->busy = 1; c->used = ++dcache.tick; *d = c->d; dx_unlock(&dcache.lk); return 0; }
    dx_unlock(&dcache.lk);
    long e = dx_dir_load(fd, d);
    if (e < 0) return e;
    if (have) {
        u32 j = 0;
        while (j < d->n && !dir_after(d->ent[j].key, d->ent[j].name, lastkey, last)) j++;
        *pos = j;
    }
    if (fe) return 0;
    dx_lock(&dcache.lk);
    struct dc_slot *v = NULL;
    for (int i = 0; i < DC_SLOTS; i++) {
        struct dc_slot *x = &dcache.s[i];
        if (x->busy) continue;
        if (!x->valid) { v = x; break; }
        if (!v || x->used < v->used) v = x;
    }
    if (v) {
        if (v->valid) dx_dir_free(&v->d);
        v->d = *d; v->fd = fd; v->dev = ds.st_dev; v->ino = ds.st_ino; v->valid = 1; v->busy = 1; v->used = ++dcache.tick;
        v->ct[0] = ds.st_ctim.tv_sec; v->ct[1] = ds.st_ctim.tv_nsec; v->mt[0] = ds.st_mtim.tv_sec; v->mt[1] = ds.st_mtim.tv_nsec;
    }
    dx_unlock(&dcache.lk);
    return 0;
}

/* this call is done with the listing of dx_dir_get; EOF: the reader is done with it */
void dx_dir_put(struct dx_dir *d, int eof)
{
    dx_lock(&dcache.lk);
    for (int i = 0; i < DC_SLOTS; i++) {
        struct dc_slot *x = &dcache.s[i];
        if (x->valid && x->d.ent == d->ent) {
            x->busy = 0;
            if (eof) { dx_dir_free(&x->d); x->valid = 0; }
            dx_unlock(&dcache.lk);
            return;
        }
    }
    dx_unlock(&dcache.lk);
    dx_dir_free(d); /* not kept */
}

static long do_getdirentries(u64 *a)
{
    int fd = (int)a[0]; u8 *buf = (u8 *)a[1]; u64 size = a[2]; i64 *posp = (i64 *)a[3];
    u64 cap = size >= 1024 ? size - 4 : size;
    long pos = lsys3(L_lseek, fd, 0, 1);
    if (pos < 0) return -dx_errno(pos);
    struct dx_dir d;
    long e = dx_dir_get(fd, &pos, &d);
    if (e < 0) return -dx_errno(e);
    u64 used = 0; u32 i = (u64)pos < d.n ? (u32)pos : d.n;
    for (; i < d.n; i++) {
        u32 nl = (u32)strlen(d.ent[i].name), dl = (nl + 32) & ~7u;
        if (used + dl > cap) break;
        u8 *o = buf + used;
        *(u64 *)o = d.ent[i].ino;
        *(i64 *)(o + 8) = (i64)i + 1;
        *(u16 *)(o + 16) = (u16)dl;
        *(u16 *)(o + 18) = (u16)nl;
        o[20] = d.ent[i].type;
        memcpy(o + 21, d.ent[i].name, nl + 1);
        used += dl;
    }
    int eof = i >= d.n;
    lsys3(L_lseek, fd, (long)i, 0);
    if (posp) *posp = (i64)i;
    if (size >= 1024) *(u32 *)(buf + cap) = eof ? 1 : 0;
    dx_dir_put(&d, eof);
    return (long)used;
}

static void put_statfs(int r, u8 *o, const char *path)
{
    (void)r;
    memset(o, 0, 2168);
    *(u32 *)o = 4096; *(i32 *)(o + 4) = 1048576;
    *(u64 *)(o + 8) = 1ul << 30; *(u64 *)(o + 16) = 1ul << 29; *(u64 *)(o + 24) = 1ul << 29;
    *(u64 *)(o + 32) = 1ul << 30; *(u64 *)(o + 40) = 1ul << 29;
    *(u32 *)(o + 48) = 0x1000004; *(u32 *)(o + 52) = 26;
    *(u32 *)(o + 56) = (u32)lsys0(L_getuid);
    *(u32 *)(o + 60) = 26;           /* f_type: APFS */
    *(u32 *)(o + 64) = 0x809000;       /* MNT_LOCAL | MNT_DOVOLFS | MNT_JOURNALED; not MNT_RDONLY, which makes SQLite open read-only */
    memcpy(o + 72, "apfs", 5);
    dx_strlcpy((char *)o + 88, path ? path : "/", 1024);
    memcpy(o + 88 + 1024, "/dev/disk3s1", 13);
}

/* 10.INIX-730: a file on a volume attached from a quarantined image (attach726.py marks the mount folder; fs.c dx_qtn_mount) is on a
 * read-only HFS+ mount with MNT_QUARANTINE, as `hdiutil attach -readonly` gives on the Mac (oracle730.sh: "type hfs, read-only 1,
 * quarantine-mount 1"); anything else is on the root volume. f_type 17 is HFS; flags MNT_RDONLY 0x1, MNT_QUARANTINE 0x400,
 * MNT_LOCAL 0x1000, MNT_DOVOLFS 0x8000 (sys/mount.h); the device is the one of the Mac record's attach (/dev/disk4s1 shape). */
static void put_statfs_of(u8 *o, const char *hp)
{
    char mnt[4096];
    if (!hp || dx_qtn_mount(hp, mnt, sizeof mnt)) { put_statfs(0, o, "/"); return; }
    put_statfs(0, o, mnt);
    *(u32 *)(o + 60) = 17;
    *(u32 *)(o + 64) = 0x1000 | 0x8000 | 0x1 | 0x400;
    memset(o + 72, 0, 16); memcpy(o + 72, "hfs", 4);
    memset(o + 88 + 1024, 0, 1024); memcpy(o + 88 + 1024, "/dev/disk4s1", 13);
}

static const char *fd_hostpath(long fd, char *fp, size_t n)
{
    char lp[64]; dx_snprintf(lp, sizeof lp, "/proc/thread-self/fd/%d", (int)fd);
    long k = lsys4(L_readlinkat, L_AT_FDCWD, lp, fp, n - 1);
    if (k <= 0) return NULL;
    fp[k] = 0; return fp;
}

static long do_fcntl(u64 *a)
{
    int fd = (int)a[0], cmd = (int)a[1]; u64 arg = a[2];
    switch (cmd) {
    case 0: case 67: { long r = lsys3(L_fcntl, fd, cmd ? 1030 : 0, arg); if (r >= 0) { dx_kq_dup(fd, (int)r); fd_meta_dup(fd, (int)r); } return R(r); } /* F_DUPFD(_CLOEXEC): 10.INIX-757 */
    case 1: case 2: return R(lsys3(L_fcntl, fd, cmd, arg));
    case 3: { long r = lsys3(L_fcntl, fd, 3, 0); return r < 0 ? -dx_errno(r) : oflags_back((int)r); }
    case 4: return R(lsys3(L_fcntl, fd, 4, oflags((int)arg) & (L_O_NONBLOCK | L_O_APPEND)));
    case 5: return R(lsys3(L_fcntl, fd, 9, 0));
    case 6: return R(lsys3(L_fcntl, fd, 8, arg));
    case 7: case 8: case 9: case 90: case 91: case 92: case 93: { /* F_GETLK, F_SETLK, F_SETLKW, then the F_OFD_ forms, which SQLite uses */
        i64 *d = (i64 *)arg; struct { i16 type, whence; i32 pad; i64 start, len; i32 pid; i32 pad2; } l;
        i16 dt = *(i16 *)((u8 *)arg + 20), dw = *(i16 *)((u8 *)arg + 22);
        l.type = dt == 1 ? 0 : dt == 3 ? 1 : 2; l.whence = dw; l.start = d[0]; l.len = d[1]; l.pid = 0;
        long r = lsys3(L_fcntl, fd, cmd == 7 ? 5 : cmd == 8 ? 6 : cmd == 9 ? 7 : cmd == 90 ? 37 : cmd == 92 ? 36 : 38, &l);
        if (r < 0) return -dx_errno(r);
        if (cmd == 7 || cmd == 92) { d[0] = l.start; d[1] = l.len; *(i32 *)((u8 *)arg + 16) = l.pid; *(i16 *)((u8 *)arg + 20) = l.type == 0 ? 1 : l.type == 1 ? 3 : 2; *(i16 *)((u8 *)arg + 22) = l.whence; }
        return 0;
    }
    case 50: case 102: { /* F_GETPATH */
        char p[64], tmp[4096];
        dx_snprintf(p, sizeof p, "/proc/thread-self/fd/%d", fd);
        long r = lsys4(L_readlinkat, L_AT_FDCWD, p, tmp, sizeof tmp - 1);
        if (r < 0) return -dx_errno(r);
        tmp[r] = 0;
        dx_darwinpath(tmp);
        dx_strlcpy((char *)arg, tmp, 1024);
        return 0;
    }
    case 51: case 85: return R(lsys1(L_fsync, fd));
    case 42: { /* F_PREALLOCATE: fstore {flags, posmode, offset, length, bytesalloc} */
        ((i64 *)arg)[3] = ((i64 *)arg)[2 + 0 + 1]; return 0;
    }
    case 97: case 103: case 83: { /* F_ADDFILESIGS_RETURN, and F_ADDFILESIGS_FOR_DYLD_SIM (the host dyld checks dyld_sim's coverage): covers everything */
        ((i64 *)arg)[0] = 0x7fffffffffffl; return 0;
    }
    case 61: case 59: case 98: case 104: return 0;  /* signature registration, library validation */
    case 95: case 96: case 44: case 45: case 48: case 55: case 73: case 62: case 70: case 76: case 99: case 101: return 0;
    case 74: return 0; /* F_GETNOSIGPIPE answers in the return value (XNU sets *retval), arg is not a pointer: 7.INIX-563, ibtoold's dispatch workers faulted on it */
    case 63: return 0;
    case 64: return 0;
    default:
        DX_TRACE(1, "dxrun: fcntl cmd %d unsupported\n", cmd);
        return -22;
    }
}

/* 10.INIX-775: struct termios. Darwin: four 8-byte tcflag_t, cc_t c_cc[20], two 8-byte speed_t (72 bytes, offsets 0 8 16 24, cc 32, speeds 56 64).
 * Linux (TCGETS): four 4-byte flags, c_line, c_cc[19] (36 bytes; the baud rate is in c_cflag's CBAUD bits). Bits with no counterpart are dropped. */
static const u32 tio_i[][2] = { {0x200, 0x400}, {0x400, 0x1000}, {0x800, 0x800}, {0x2000, 0x2000}, {0x4000, 0x4000} }; /* IXON IXOFF IXANY IMAXBEL IUTF8 */
static const u32 tio_o[][2] = { {0x1, 0x1}, {0x2, 0x4}, {0x4, 0x1800}, {0x10, 0x8}, {0x20, 0x10}, {0x40, 0x20}, {0x80, 0x40}, {0x20000, 0x80} };
static const u32 tio_l[][2] = { {0x1, 0x800}, {0x2, 0x10}, {0x4, 0x20}, {0x8, 0x8}, {0x10, 0x40}, {0x20, 0x400}, {0x40, 0x200}, {0x80, 0x1},
    {0x100, 0x2}, {0x400, 0x8000}, {0x800, 0x10000}, {0x400000, 0x100}, {0x800000, 0x1000}, {0x20000000, 0x4000}, {0x80000000u, 0x80} };
/* c_cc: Darwin index -> Linux index (VEOF VEOL VEOL2 VERASE VWERASE VKILL VREPRINT - VINTR VQUIT VSUSP VDSUSP VSTART VSTOP VLNEXT VDISCARD VMIN VTIME VSTATUS) */
static const signed char tio_cc[20] = { 4, 11, 16, 2, 14, 3, 12, -1, 0, 1, 10, -1, 8, 9, 15, 13, 6, 5, -1, -1 };
static const u32 tio_baud[][2] = { {0, 0}, {50, 1}, {75, 2}, {110, 3}, {134, 4}, {150, 5}, {200, 6}, {300, 7}, {600, 8}, {1200, 9}, {1800, 10},
    {2400, 11}, {4800, 12}, {9600, 13}, {19200, 14}, {38400, 15}, {57600, 0x1001}, {115200, 0x1002}, {230400, 0x1003} };
static u64 tio_map(u64 v, const u32 (*t)[2], int n, int to_l)
{
    u64 o = 0;
    for (int i = 0; i < n; i++) if (v & t[i][to_l ? 0 : 1]) o |= t[i][to_l ? 1 : 0];
    return o;
}
#define TIO_N(t) ((int)(sizeof t / sizeof t[0]))
static void term_l2d(const u8 *l, u8 *d)
{
    const u32 *lf = (const u32 *)l; u64 *df = (u64 *)d;
    memset(d, 0, 72);
    df[0] = (lf[0] & 0x1ff) | tio_map(lf[0], tio_i, TIO_N(tio_i), 0);
    df[1] = tio_map(lf[1], tio_o, TIO_N(tio_o), 0);
    df[2] = (u64)(lf[2] & 0xff0) << 4 | (lf[2] & 0x80000000u ? 0x30000 : 0);
    df[3] = tio_map(lf[3], tio_l, TIO_N(tio_l), 0);
    const u8 *lcc = l + 17;
    for (int i = 0; i < 20; i++) {
        if (tio_cc[i] < 0) { d[32 + i] = i == 11 || i == 18 ? 0xff : 0; continue; }
        u8 c = lcc[(int)tio_cc[i]];
        d[32 + i] = (i == 16 || i == 17) ? c : c ? c : 0xff; /* VMIN and VTIME are counts; elsewhere Linux's disabled 0 is Darwin's 0xff */
    }
    u32 b = lf[2] & 0x100f, sp = 0;
    for (int i = 0; i < TIO_N(tio_baud); i++) if (tio_baud[i][1] == b) sp = tio_baud[i][0];
    df[7] = df[8] = sp;
}
static void term_d2l(const u8 *d, u8 *l)
{
    u32 *lf = (u32 *)l; const u64 *df = (const u64 *)d;
    lf[0] = (u32)(df[0] & 0x1ff) | (u32)tio_map(df[0], tio_i, TIO_N(tio_i), 1);
    lf[1] = (u32)tio_map(df[1], tio_o, TIO_N(tio_o), 1);
    u32 baud = lf[2] & 0x100f;
    for (int i = 0; i < TIO_N(tio_baud); i++) if (tio_baud[i][0] == df[8]) baud = tio_baud[i][1];
    lf[2] = (u32)((df[2] >> 4) & 0xff0) | (df[2] & 0x30000 ? 0x80000000u : 0) | baud;
    lf[3] = (u32)tio_map(df[3], tio_l, TIO_N(tio_l), 1);
    u8 *lcc = l + 17;
    for (int i = 0; i < 20; i++) {
        if (tio_cc[i] < 0) continue;
        u8 c = d[32 + i];
        lcc[(int)tio_cc[i]] = (i == 16 || i == 17) ? c : c == 0xff ? 0 : c;
    }
}

static long do_ioctl(u64 *a)
{
    int fd = (int)a[0]; u64 req = a[1];
    switch (req) {
    case 0x40087468: { /* TIOCGWINSZ */
        long r = lsys3(L_ioctl, fd, 0x5413, a[2]); return R(r);
    }
    case 0x4004667f: { int n = 0; long r = lsys3(L_ioctl, fd, 0x541b, &n); if (r < 0) return -dx_errno(r); *(int *)a[2] = n; return 0; } /* FIONREAD */
    case 0x4004667a: { /* FIODTYPE (10.INIX-775): Darwin's isatty asks it. D_TTY 3 for a terminal, 0 for another device; ENOTTY for a file,
                        * a pipe or a socket, as xnu's vn_ioctl answers (it was taken for FIONREAD, so no descriptor was a terminal) */
        char t[64]; if (lsys3(L_ioctl, fd, 0x5401 /* TCGETS */, t) >= 0) { *(int *)a[2] = 3; return 0; }
        u8 st[128]; long r = lsys2(L_fstat, fd, st); if (r < 0) return -dx_errno(r);
        u32 m = *(u32 *)(st + 16) & 0170000;
        if (m == 0020000 || m == 0060000) { *(int *)a[2] = m == 0060000 ? 2 /* D_DISK */ : 0; return 0; }
        return -25;
    }
    case 0x8004667e: return R(lsys3(L_ioctl, fd, 0x5421, a[2])); /* FIONBIO */
    case 0x20006601: return R(lsys3(L_fcntl, fd, 2, 1));         /* FIOCLEX */
    case 0x20006602: return R(lsys3(L_fcntl, fd, 2, 0));         /* FIONCLEX */
    case 0x402c7413: return -25;                                 /* TIOCGETA: not a tty unless isatty */
    /* 10.INIX-775: terminals. posix_openpt's grantpt/unlockpt/ptsname on /dev/ptmx (openpty, forkpty: a consumer's pty-host, lldb's
     * inferior terminal 10.INIX-705), the controlling terminal of a new session, the window size, and the termios of tcgetattr and
     * tcsetattr in Darwin's layout and flag bits (term_d2l, term_l2d) */
    case 0x20007454: /* TIOCPTYGRANT: Linux needs no grant */
        { int n; long r = lsys3(L_ioctl, fd, 0x80045430 /* TIOCGPTN */, &n); return r < 0 ? -25 : 0; }
    case 0x20007452: /* TIOCPTYUNLK */
        { int z = 0; return R(lsys3(L_ioctl, fd, 0x40045431 /* TIOCSPTLCK */, &z)); }
    case 0x40807453: /* TIOCPTYGNAME: the slave's name, 128 bytes */
        { int n; long r = lsys3(L_ioctl, fd, 0x80045430, &n); if (r < 0) return -25; dx_snprintf((char *)a[2], 128, "/dev/pts/%d", n); return 0; }
    case 0x20007461: return R(lsys3(L_ioctl, fd, 0x540e, 0));  /* TIOCSCTTY (Darwin's takes no argument; Linux's 0 does not steal) */
    case 0x20007471: return R(lsys3(L_ioctl, fd, 0x5422, 0));  /* TIOCNOTTY */
    case 0x80087467: return R(lsys3(L_ioctl, fd, 0x5414, a[2])); /* TIOCSWINSZ */
    case 0x40047477: return R(lsys3(L_ioctl, fd, 0x540f, a[2])); /* TIOCGPGRP */
    case 0x80047476: return R(lsys3(L_ioctl, fd, 0x5410, a[2])); /* TIOCSPGRP */
    case 0x40047463: return R(lsys3(L_ioctl, fd, 0x5429, a[2])); /* TIOCGSID */
    case 0x2000740d: return R(lsys3(L_ioctl, fd, 0x540c, 0));  /* TIOCEXCL */
    case 0x2000740e: return R(lsys3(L_ioctl, fd, 0x540d, 0));  /* TIOCNXCL */
    case 0x40047473: return R(lsys3(L_ioctl, fd, 0x5411, a[2])); /* TIOCOUTQ */
    case 0x4004741a: return R(lsys3(L_ioctl, fd, 0x5424, a[2])); /* TIOCGETD: stty asks it (TTYDISC 0 is N_TTY 0) */
    case 0x8004741b: return R(lsys3(L_ioctl, fd, 0x5423, a[2])); /* TIOCSETD */
    case 0x2000745e: return R(lsys3(L_ioctl, fd, 0x5409, 1));  /* TIOCDRAIN: tcdrain */
    case 0x80047410: { /* TIOCFLUSH: FREAD 1, FWRITE 2, 0 both -> TCIFLUSH 0, TCOFLUSH 1, TCIOFLUSH 2 */
        int w = *(int *)a[2] & 3; return R(lsys3(L_ioctl, fd, 0x540b, w == 1 ? 0 : w == 2 ? 1 : 2));
    }
    case 0x40487413: { /* TIOCGETA */
        u8 lt[60]; long r = lsys3(L_ioctl, fd, 0x5401 /* TCGETS */, lt); if (r < 0) return -25;
        term_l2d(lt, (u8 *)a[2]); return 0;
    }
    case 0x80487414: case 0x80487415: case 0x80487416: { /* TIOCSETA, TIOCSETAW, TIOCSETAF: TCSETS, TCSETSW, TCSETSF */
        u8 lt[60]; long r = lsys3(L_ioctl, fd, 0x5401, lt); if (r < 0) return -25;
        term_d2l((const u8 *)a[2], lt);
        return R(lsys3(L_ioctl, fd, 0x5402 + (req & 0xff) - 0x14, lt));
    }
    /* /dev/fsevents (xnu bsd/sys/fsevents.h, 10.INIX-688): FSEVENTS_CLONE hands back another never-ready eventfd in
     * fsevent_clone_args.fd; the filter, compact, extended-info and unmount-ack requests are accepted; the current event id is 0 */
    case 0x80187301: { int f = (int)lsys2(L_eventfd2, 0, 0x80000); if (f < 0) return -dx_errno(f); *(int *)((u64 *)a[2])[2] = f; return 0; }
    case 0x800c7364: case 0x80107364: case 0x20007365: case 0x20007366: case 0x80047368: return 0;
    case 0x40087367: *(u64 *)a[2] = 0; return 0;
    default:
        if ((req & 0xffff) == 0x7413 || (req & 0xff00) == 0x7400) {
            char buf[64]; long r = lsys3(L_ioctl, fd, 0x5401, buf); /* TCGETS */
            if (r < 0) return -25;
            return -25;
        }
        DX_TRACE(1, "dxrun: ioctl 0x%lx unsupported\n", req);
        return -25;
    }
}

static const char *cs_path_of(int pid);

/* 10.INIX-823: every dxrun build carries this ELF note (a PT_NOTE segment), so that another dxrun knows it by its file, not its name */
__asm__(".section .note.dxrun,\"a\",%note\n.p2align 2\n.long 6\n.long 4\n.long 0x44585255\n.asciz \"dxrun\"\n.p2align 2\n"
        ".long 0x494e4958\n.previous\n");

/* 1 when PATH (relative to DIRFD) is a dxrun: the same file as this one, or an ELF file with the note above. Cached by device and inode */
static int dx_file_is_dxrun(int dirfd, const char *path)
{
    static struct { u64 dev, ino; int is; } cache[16]; static u32 next; static u64 sdev, sino; static int self_done; static dx_lock_t clock_;
    struct l_stat st;
    if (!self_done) { self_done = 1; if (dx.self_exe && lsys4(L_newfstatat, L_AT_FDCWD, dx.self_exe, &st, 0) == 0) { sdev = st.st_dev; sino = st.st_ino; } }
    /* 10.INIX-758: PATH is any word of another process's command line (KERN_PROCARGS2): open regular files only, so that a FIFO or a device
     * (a word like /dev/watchdog) is never opened, and never wait for one */
    if (lsys4(L_newfstatat, dirfd, path, &st, 0) < 0 || (st.st_mode & 0170000) != 0100000) return 0;
    long fd = lsys4(L_openat, dirfd, path, L_O_NONBLOCK | L_O_NOCTTY, 0);
    if (fd < 0) return 0;
    int is = 0;
    if (lsys2(L_fstat, fd, &st) < 0 || (st.st_mode & 0170000) != 0100000) goto out;
    if (st.st_dev == sdev && st.st_ino == sino) { is = 1; goto out; }
    int hit = 0;
    dx_lock(&clock_);   /* procargs2 calls this from any thread */
    for (u32 k = 0; k < 16 && !hit; k++) if (cache[k].ino == st.st_ino && cache[k].dev == st.st_dev) { is = cache[k].is; hit = 1; }
    dx_unlock(&clock_);
    if (hit) goto out;
    u8 eh[64];
    if (lsys4(L_pread64, fd, eh, 64, 0) == 64 && !memcmp(eh, "\x7f" "ELF", 4) && eh[4] == 2) {
        u64 phoff = *(u64 *)(eh + 32); u16 phes = *(u16 *)(eh + 54), phn = *(u16 *)(eh + 56);
        for (u32 k = 0; k < phn && k < 32 && !is; k++) {
            u8 ph[56];
            if (phes < 56 || lsys4(L_pread64, fd, ph, 56, phoff + (u64)k * phes) != 56 || *(u32 *)ph != 4 /* PT_NOTE */) continue;
            u8 nb[256]; u64 sz = *(u64 *)(ph + 32); if (sz > sizeof nb) sz = sizeof nb;
            long r = lsys4(L_pread64, fd, nb, sz, *(u64 *)(ph + 8));
            for (long o = 0; o + 12 <= r && !is; ) {
                u32 ns = *(u32 *)(nb + o), ds = *(u32 *)(nb + o + 4), ty = *(u32 *)(nb + o + 8);
                if (ns == 6 && ty == 0x44585255 && o + 18 <= r && !memcmp(nb + o + 12, "dxrun", 6)) is = 1;
                o += 12 + ((ns + 3) & ~3u) + ((ds + 3) & ~3u);
            }
        }
    }
    dx_lock(&clock_);
    cache[next].dev = st.st_dev; cache[next].ino = st.st_ino; cache[next].is = is; next = (next + 1) % 16;
    dx_unlock(&clock_);
out:
    lsys1(L_close, fd);
    return is;
}
static u32 macho_platform(const char *exe);
static int macho_uuid(const char *exe, u8 out[16]);
static u64 macho_slice_offset(const char *exe);

/* 10.INIX-694: the Darwin program of PID, this process or another dxrun process (an XPC service names its peer by audit token) */
static const char *proc_path_of(int pid)
{
    if (!pid || pid == (int)dx.host_pid) return dx_exec_path;
    return cs_path_of(pid);
}

/* 10.INIX-777: dx_procstat. /proc/PID/task/PID/{stat,status}, not /proc/PID/stat: qemu-user answers its own made-up stat for its own pid (no
 * start time), so this process and its parent would see different start times for it. */
static long read_small(const char *p, char *b, long n)
{
    long fd = lsys4(L_openat, L_AT_FDCWD, p, L_O_CLOEXEC, 0);
    if (fd < 0) return fd;
    long r = lsys3(L_read, fd, b, n - 1); lsys1(L_close, fd);
    if (r < 0) return r;
    b[r] = 0;
    return r;
}
static const char *find(const char *h, const char *n)
{
    size_t l = strlen(n);
    for (; *h; h++) if (!strncmp(h, n, l)) return h;
    return 0;
}
static u64 boot_time(void)
{
    static u64 bt;
    if (bt) return bt;
    char b[4096];
    if (read_small("/proc/stat", b, sizeof b) <= 0) return 0;
    const char *q = find(b, "\nbtime ");
    if (q) bt = dx_strtoul(q + 7, 10);
    return bt;
}
static void status_ids(const char *b, const char *key, u32 out[3])
{
    const char *q = find(b, key);
    if (!q) return;
    q += strlen(key);
    for (int k = 0; k < 3; k++) {
        while (*q == ' ' || *q == '\t') q++;
        out[k] = (u32)dx_strtoul(q, 10);
        while (*q >= '0' && *q <= '9') q++;
    }
}
int dx_procstat(int pid, struct dx_pstat *o)
{
    char p[96], b[2048];
    memset(o, 0, sizeof *o);
    if (pid <= 0) return -3;
    dx_snprintf(p, sizeof p, "/proc/%d/task/%d/stat", pid, pid);
    if (read_small(p, b, sizeof b) <= 0) return -3;
    char *lp = strchr(b, '('), *rp = strrchr(b, ')');
    if (!lp || !rp || rp[1] != ' ') return -3;
    size_t cl = (size_t)(rp - lp - 1); if (cl > 16) cl = 16;
    memcpy(o->comm, lp + 1, cl); o->comm[cl] = 0;
    /* fields from 3 (state) on, 1-based as proc(5) numbers them */
    i64 f[53] = { 0 }; char *q = rp + 2;
    o->state = *q;
    for (int i = 3; i <= 52 && *q; i++) {
        if (i > 3) { int neg = *q == '-'; if (neg) q++; f[i] = (i64)dx_strtoul(q, 10); if (neg) f[i] = -f[i]; }
        while (*q && *q != ' ') q++;
        while (*q == ' ') q++;
    }
    o->ppid = (int)f[4]; o->pgid = (int)f[5]; o->sid = (int)f[6]; o->tty = (int)f[7]; o->tpgid = (int)f[8]; o->nice = (int)f[19];
    o->nthreads = (int)f[20]; o->xstatus = (int)f[52];
    o->utime = (u64)f[14]; o->stime = (u64)f[15]; o->vsize = (u64)f[23]; o->rss = (u64)f[24];
    /* a group leader that left through pthread_exit (dispatch_main) is Z while its other threads run (10.INIX-711): not ended */
    o->zombie = (o->state == 'Z' || o->state == 'X') && o->nthreads <= 1;
    u64 t = (u64)f[22], bt = boot_time();
    o->start_sec = bt + t / 100; o->start_usec = (t % 100) * 10000; /* USER_HZ is 100 */
    dx_snprintf(p, sizeof p, "/proc/%d/task/%d/status", pid, pid);
    if (read_small(p, b, sizeof b) > 0) {
        u32 u[3] = { 0 }, g[3] = { 0 };
        status_ids(b, "\nUid:", u); status_ids(b, "\nGid:", g);
        o->ruid = u[0]; o->euid = u[1]; o->svuid = u[2]; o->rgid = g[0]; o->egid = g[1]; o->svgid = g[2];
    }
    return 0;
}

/* 10.INIX-850: struct task_basic_info_64 (TASK_BASIC_INFO_64, flavour 18 on arm64; #pragma pack(4), 40 bytes): suspend_count 0,
 * virtual_size 4, resident_size 12, user_time 20 and system_time 28 (time_value_t: seconds, microseconds), policy 36. From the process's
 * /proc stat: the suspend count is the process's dxrun's (ctl.c); the sizes are qemu's (the host
 * process holds the guest); the times are the host's CPU times, in 10 ms steps. Policy: POLICY_TIMESHARE (1), the Mac's (Mac oracle). */
void dx_task_basic64(int pid, u32 *o)
{
    struct dx_pstat st;
    memset(o, 0, 40);
    if (dx_procstat(pid, &st)) return;
    extern int dx_ctl_ask(int pid, u8 req, int *count);
    int c = 0;
    o[0] = dx_ctl_ask(pid, 'C', &c) == 0 ? (u32)c : (st.state == 'T' || st.state == 't'); /* dxrun's count (ctl.c), else a host stop */
    *(u64 *)(o + 1) = st.vsize; *(u64 *)(o + 3) = st.rss * 4096;
    o[5] = (u32)(st.utime / 100); o[6] = (u32)(st.utime % 100) * 10000;
    o[7] = (u32)(st.stime / 100); o[8] = (u32)(st.stime % 100) * 10000;
    o[9] = 1;
}

/* 10.INIX-750: proc_pidinfo PROC_PIDREGIONINFO (7) and PROC_PIDREGIONPATHINFO (8) of process PID at address ADDR: the region that holds
 * ADDR, else the next one above it (xnu fill_procregioninfo), from that process's /proc/PID/maps. qemu-user maps the guest at its own
 * addresses (guest base 0), so the host map is the guest's. The host shows no exec bit for guest code; it comes from the Mach-O segment
 * of a file-backed region (dx_macho_segprot). A file region names its file as Darwin sees it, with the one volume (DX_FSID) and the inode
 * that stat gives. a consumer's component launcher checks so that the image a suspended child mapped is the descriptor it verified.
 * Layout (Xcode 27.1 SDK): struct proc_regioninfo is 96 bytes (protection 0, max_protection 4, inheritance 8, offset 16, share_mode 60,
 * address 80, size 88); struct vnode_info_path follows at 96 (vi_stat 0: vst_dev 0, vst_mode 4, vst_ino 8, vst_size 88; vi_type 136,
 * vi_fsid 144, vip_path 152, 1024 bytes); 1272 in all. */
static long proc_region(int pid, u64 addr, u8 *out, u32 bsz, int withpath)
{
    u32 need = withpath ? 1272 : 96;
    if (bsz < need) return -12;
    char mp[48]; dx_snprintf(mp, sizeof mp, "/proc/%d/maps", pid ? pid : (int)dx.host_pid);
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, mp, L_O_CLOEXEC, 0);
    if (fd < 0) return -3;
    enum { BUFSZ = 1 << 16 }; char *buf = dx_alloc(BUFSZ); size_t have = 0; long found = -22;
    for (;;) {
        long n = lsys3(L_read, fd, buf + have, BUFSZ - 1 - have);
        if (n <= 0) break;
        have += (size_t)n; buf[have] = 0;
        char *line = buf, *nl;
        while ((nl = strchr(line, '\n'))) {
            *nl = 0;
            /* start-end perms offset major:minor inode path */
            char *p = line; u64 lo = dx_strtoul(p, 16); while (*p && *p != '-') p++;
            u64 hi = *p ? dx_strtoul(p + 1, 16) : 0; while (*p && *p != ' ') p++;
            if (hi > addr && hi > lo) {
                char perm[5] = { 0 }; for (int i = 0; i < 4 && p[1 + i]; i++) perm[i] = p[1 + i];
                p += 5; u64 off = dx_strtoul(p + 1, 16); while (*++p && *p != ' ') ;
                while (*++p && *p != ' ') ; /* dev */
                u64 ino = dx_strtoul(p + 1, 10); while (*++p && *p != ' ') ;
                while (*p == ' ') p++;
                memset(out, 0, need);
                u32 prot = (perm[0] == 'r' ? 1 : 0) | (perm[1] == 'w' ? 2 : 0) | (perm[2] == 'x' ? 4 : 0), maxp = 7, ip, mx;
                if (ino && *p == '/' && dx_macho_segprot(p, ino, off, &ip, &mx) == 0) { prot |= ip & 4; maxp = mx; }
                *(u32 *)(out + 0) = prot; *(u32 *)(out + 4) = maxp;
                *(u32 *)(out + 8) = 1;                                    /* VM_INHERIT_COPY */
                *(u64 *)(out + 16) = off;
                *(u32 *)(out + 60) = perm[3] == 's' ? 4 : ino ? 1 : 2;   /* SM_SHARED, SM_COW, SM_PRIVATE */
                *(u64 *)(out + 80) = lo; *(u64 *)(out + 88) = hi - lo;
                if (withpath && ino && *p == '/') {
                    u8 *v = out + 96; struct l_stat st;
                    *(u32 *)(v + 0) = DX_FSID; *(u64 *)(v + 8) = ino;
                    if (lsys4(L_newfstatat, L_AT_FDCWD, p, &st, 0) == 0 && st.st_ino == ino) { *(u16 *)(v + 4) = (u16)st.st_mode; *(i64 *)(v + 88) = st.st_size; }
                    *(int *)(v + 136) = 1;                                /* VREG */
                    *(u32 *)(v + 144) = DX_FSID; *(u32 *)(v + 148) = 26;
                    char gp[4096]; dx_strlcpy(gp, p, sizeof gp); dx_darwinpath(gp);
                    dx_strlcpy((char *)v + 152, gp, 1024);
                }
                found = need; break;
            }
            line = nl + 1;
        }
        if (found >= 0) break;
        have = strlen(line); memmove(buf, line, have);
        if (have >= BUFSZ - 1) have = 0; /* a line longer than the buffer: skip it */
    }
    lsys1(L_close, fd);
    dx_free(buf);
    return found;
}

/* 10.INIX-772: mach_vm_region_recurse on this task (mach.c): the first mapping of this process that ends above ADDR, from /proc/self/maps
 * (qemu-user shows the guest's own mappings, at the guest's addresses). *LO and *HI bound it; *PROT is its r/w/x bits, *SHARED whether it is
 * a shared mapping. 0 when there is one, -1 when there is none above ADDR or the maps are unreadable. The sanitizer runtime of a simulator
 * (compiler-rt FindAvailableMemoryRange) walks the address space with it to find a hole for its shadow: with no answer it saw an empty
 * address space and put the shadow on top of the shared cache. */
int dx_vm_region_next(u64 addr, u64 *lo, u64 *hi, u32 *prot, u32 *shared)
{
    enum { MAPSZ = 1 << 24 }; /* 16 MiB: a few hundred thousand mappings; untouched pages cost nothing */
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, "/proc/self/maps", L_O_CLOEXEC, 0);
    if (fd < 0) return -1;
    char *buf = dx_alloc(MAPSZ); size_t have = 0; int rc = -1, full = 0;
    for (;;) {
        long n = lsys3(L_read, fd, buf + have, MAPSZ - 1 - have);
        if (n == -4 /* EINTR */) continue;
        if (n <= 0) break;
        have += (size_t)n;
        if (have >= MAPSZ - 1) { full = 1; break; }
    }
    lsys1(L_close, fd);
    buf[have] = 0;
    if (full) { char *e = strrchr(buf, '\n'); if (e) e[1] = 0; } /* the buffer ended inside a line: drop that line */
    for (char *line = buf; *line && rc < 0; ) { /* start-end perms offset ...; the lines ascend by address */
        char *nl = strchr(line, '\n'), *p = line;
        u64 l = dx_strtoul(p, 16); while (*p && *p != '-') p++;
        u64 h = *p ? dx_strtoul(p + 1, 16) : 0; while (*p && *p != ' ') p++;
        if (h > l && h > addr && *p == ' ') {
            *lo = l; *hi = h;
            *prot = (p[1] == 'r' ? 1 : 0) | (p[2] == 'w' ? 2 : 0) | (p[3] == 'x' ? 4 : 0); *shared = p[4] == 's';
            rc = 0;
        }
        if (!nl) break;
        line = nl + 1;
    }
    dx_free(buf);
    return rc;
}

static long do_proc_info(u64 *a, u64 *ret)
{
    int callnum = (int)a[0], pid = (int)a[1]; u32 flavor = (u32)a[2]; u64 arg = a[3], buf = a[4]; u32 bsz = (u32)a[5];
    (void)ret; (void)arg;
    if (callnum == 2 && flavor == 11 /* PROC_PIDPATHINFO */) { /* proc_pidpath */
        const char *ep = proc_path_of(pid); /* 10.INIX-694: another dxrun process too (lsd and containermanagerd name their clients so) */
        if (!ep) return -3;
        size_t l = strlen(ep);
        if (l + 1 > bsz) return -12;
        memcpy((void *)buf, ep, l + 1);
        return (long)l;
    }
    if (callnum == 2 && flavor == 30 /* PROC_PIDPLATFORMINFO */ && bsz >= 4) {
        /* 10.INIX-688: the platform the process runs as (xnu proc_pidplatforminfo: proc_platform(p), a uint32), from its
         * executable's LC_BUILD_VERSION: secinitd asks it of the app it sets up (6, Mac Catalyst, for an iOS app on a Mac) */
        const char *exe = dx_exec_path;
        if (pid != (int)dx.host_pid && pid && !(exe = cs_path_of(pid))) return -3;
        *(u32 *)buf = macho_platform(exe);
        return 4;
    }
    /* 10.INIX-777: struct proc_bsdinfo and proc_bsdshortinfo of the process PID names, from /proc (dx_procstat): its own ids, state and start
     * time. a consumer's process-ident names a process by its start time (pbi_start_tvsec/usec) and waits for it to go after a signal;
     * every pid answered with this process's ids and a zero start time, and a pid with no process, or an ended one, answered too (xnu: ESRCH) */
    if (callnum == 2 && (flavor == 3 /* PROC_PIDTBSDINFO */ || flavor == 13 /* PROC_PIDT_SHORTBSDINFO */)) {
        u32 need = flavor == 3 ? 136 : 64;
        if (bsz < need) return -12;
        int self = !pid || pid == (int)dx.host_pid, p = self ? (int)dx.host_pid : pid;
        struct dx_pstat ps;
        if (dx_procstat(p, &ps) || (!self && ps.zombie)) { /* xnu's proc_find skips a zombie: ended, not yet collected, is ESRCH too */
            if (!self) return -3;
            ps.ppid = (int)lsys0(L_getppid); ps.pgid = (int)lsys0(L_getpgid); ps.ruid = ps.euid = ps.svuid = (u32)lsys0(L_getuid);
            ps.rgid = ps.egid = ps.svgid = (u32)lsys0(L_getgid);
        }
        /* SIDL 1, SRUN 2, SSLEEP 3, SSTOP 4, SZOMB 5: xnu leaves a live process at SRUN whether it runs or waits */
        u32 st = ps.zombie ? 5 : (ps.state == 'T' || ps.state == 't') ? 4 : 2;
        const char *ep = proc_path_of(pid); if (!ep && self) ep = dx_exec_path;
        const char *nm = ep ? strrchr(ep, '/') : 0; nm = nm ? nm + 1 : ep ? ep : ps.comm;
        memset((void *)buf, 0, bsz);
        u32 *o = (u32 *)buf;
        if (flavor == 3) {
            o[0] = 0x10 /* PROC_FLAG_LP64 */ | (ps.sid == p ? 0x20 /* PROC_FLAG_SLEADER */ : 0) | (ps.tty > 0 ? 0x2 /* PROC_FLAG_CONTROLT */ : 0);
            o[1] = st; o[2] = ps.zombie ? (u32)ps.xstatus : 0; o[3] = (u32)p; o[4] = (u32)ps.ppid;
            o[5] = ps.euid; o[6] = ps.egid; o[7] = ps.ruid; o[8] = ps.rgid; o[9] = ps.svuid; o[10] = ps.svgid;
            dx_strlcpy((char *)buf + 48, nm, 16);                  /* pbi_comm[MAXCOMLEN] */
            dx_strlcpy((char *)buf + 64, nm, 32);                  /* pbi_name[2 * MAXCOMLEN] */
            o[25] = (u32)ps.pgid; o[27] = ps.tty > 0 ? (u32)ps.tty : 0xffffffffu /* NODEV */; o[28] = (u32)ps.tpgid; ((i32 *)o)[29] = ps.nice;
            *(u64 *)(buf + 120) = ps.start_sec; *(u64 *)(buf + 128) = ps.start_usec;
            return 136;
        }
        o[0] = (u32)p; o[1] = (u32)ps.ppid; o[2] = (u32)ps.pgid; o[3] = st;
        dx_strlcpy((char *)buf + 16, nm, 16);
        o[8] = (ps.sid == p ? 0x20 : 0) | 0x10;
        o[9] = ps.euid; o[10] = ps.egid; o[11] = ps.ruid; o[12] = ps.rgid; o[13] = ps.svuid; o[14] = ps.svgid;
        return 64;
    }
    if (callnum == 2 && flavor == 17 /* PROC_PIDUNIQIDENTIFIERINFO */ && bsz >= 56) {
        memset((void *)buf, 0, bsz);
        *(u64 *)(buf + 16) = (u64)(pid ? (u32)pid : dx.host_pid); *(u64 *)(buf + 24) = (u64)lsys0(L_getppid);
        if (!pid || pid == (int)dx.host_pid) *(u32 *)(buf + 32) = dx_pidversion(); /* p_idversion: libxpc checks launchd's rec_execcnt against it */
        /* 10.INIX-731: p_uuid, the main executable's LC_UUID (xnu proc_piduniqidentifierinfo: proc_getexecutableuuid) */
        if (dx.tasktokens) macho_uuid(proc_path_of(pid), (u8 *)buf);
        return 56;
    }
    /* 10.INIX-731: PROC_PIDT_BSDINFOWITHUNIQID (struct proc_bsdinfowithuniqid: proc_bsdinfo, then proc_uniqidentifierinfo), with
     * DXRUN_TASKTOKENS. logd asks it of every process that registers its firehose buffer, to name the sender in the store (its
     * executable's UUID and path); without the UUID, `log show` prints every line of the process as <compose failure>. The pid and
     * pidversion of another process are its Linux pid (12.INIX-728's dx_pidversion) */
    if (callnum == 2 && flavor == 18 /* PROC_PIDT_BSDINFOWITHUNIQID */ && bsz >= 192 && dx.tasktokens) {
        u64 a3[6] = { 2, (u64)(i64)pid, 3, 0, buf, 136 }, a17[6] = { 2, (u64)(i64)pid, 17, 0, buf + 136, 56 };
        const char *ep = proc_path_of(pid);
        if (pid && pid != (int)dx.host_pid && !ep) return -3;
        do_proc_info(a3, ret); do_proc_info(a17, ret);
        if (pid && pid != (int)dx.host_pid) { *(u32 *)(buf + 136 + 32) = (u32)pid; *(u64 *)(buf + 136 + 24) = 0; }
        /* pbi_flags PROC_FLAG_LP64 (0x10), as for every arm64 process: logd records it, and `log show` sizes a %ld argument by it
         * (without it: "<decode: mismatch for [%ld] got [SCALAR sz:8]>") */
        *(u32 *)buf |= 0x10;
        return 192;
    }
    if (callnum == 2 && (flavor == 7 || flavor == 8)) return proc_region(pid, arg, (u8 *)buf, bsz, flavor == 8); /* PROC_PIDREGION(PATH)INFO */
    if (callnum == 2 && flavor == 2 && bsz >= 232) { /* 15.813: PROC_PIDTASKALLINFO = proc_bsdinfo (flavor 3, 136 bytes) + proc_taskinfo (96 bytes), for .NET Process.StartTime */
        u64 a3[6] = { 2, (u64)(i64)pid, 3, 0, buf, 136 };
        long r = do_proc_info(a3, ret);
        if (r < 0) return r;
        memset((void *)(buf + 136), 0, 96);
        *(u64 *)(buf + 136) = 1ul << 32; *(u64 *)(buf + 144) = 1ul << 28; *(u32 *)(buf + 136 + 84) = 4; /* pti_virtual_size, pti_resident_size, pti_threadnum */
        return 232;
    }
    if (callnum == 2 && (flavor == 1 || flavor == 2)) return 0;
    if (callnum == 5 /* PROC_INFO_CALL_SETCONTROL */) return 0;
    if (callnum == 6 /* PROC_INFO_CALL_PIDFDINFO */) return -2;
    DX_TRACE(1, "dxrun: proc_info call %d flavor %u unsupported\n", callnum, flavor);
    return -22;
}

/* 10.INIX-730, 10.INIX-694, 15.815: setattrlist(path, attrlist, buf, size, options), fsetattrlist(fd, ...), and
 * setattrlistat(dirfd, path, ...). Darwin's libsystem_c implements utimensat(2) via setattrlistat (syscall 524) and
 * futimens(2) via fsetattrlist (syscall 229). The attribute list and buffer parser lives in setattrlist.h. */
static long do_setattrlist(int byfd, int dfd, const char *path, const u32 *al, const u8 *b, u64 size, u64 opt)
{
    struct dx_setattrlist_req req;
    long e = dx_setattrlist_parse(al, b, size, opt, &req);
    if (e) return e;
    char hp[4096];
    if (!byfd) {
        if (!path) return -14;
        if (dfd == L_AT_FDCWD || path[0] == '/') {
            e = (req.nofollow ? dx_hostpath : dx_hostpath_follow)(path, hp, sizeof hp);
            if (e) return e;
        } else {
            dx_strlcpy(hp, path, sizeof hp);
        }
    }
    int did = 0;
    long r;
    if (req.uid != ~0u || req.gid != ~0u) {
        r = byfd ? lsys3(L_fchown, dfd, req.uid, req.gid)
                 : lsys5(L_fchownat, dfd, hp, req.uid, req.gid, req.nofollow ? L_AT_SYMLINK_NOFOLLOW : 0);
        if (r < 0) return R(r);
        did = 1;
    }
    if (req.mode != ~0u) {
        r = byfd ? lsys2(L_fchmod, dfd, req.mode & 07777)
                 : lsys3(L_fchmodat, dfd, hp, req.mode & 07777);
        if (r < 0) return R(r);
        did = 1;
    }
    if (req.has_times) {
        r = byfd ? lsys4(L_utimensat, dfd, 0, req.ts, 0)
                 : lsys4(L_utimensat, dfd, hp, req.ts, req.nofollow ? L_AT_SYMLINK_NOFOLLOW : 0);
        if (r < 0) return R(r);
        did = 1;
    }
    if (req.has_flags) {
        if (byfd) {
            if (dfd < 0) return -9;
            r = set_flags("", dfd, 0, req.flags);
        } else if (dfd == L_AT_FDCWD || hp[0] == '/') {
            r = set_flags(hp, -1, req.nofollow, req.flags);
        } else {
            if (dfd < 0) return -9;
            char p[64], full[4096];
            dx_snprintf(p, sizeof p, "/proc/thread-self/fd/%d", dfd);
            long n = lsys4(L_readlinkat, L_AT_FDCWD, p, full, sizeof full - 2);
            if (n < 0) return n == -2 ? -9 : R(n);
            size_t hlen = strlen(hp);
            if ((size_t)n >= sizeof full - 1 || hlen >= sizeof full - 1 - (size_t)n) return -63;
            full[n] = '/';
            dx_strlcpy(full + n + 1, hp, sizeof full - (size_t)n - 1);
            r = set_flags(full, -1, req.nofollow, req.flags);
        }
        if (r < 0) return r;
        did = 1;
    }
    if (!did) {
        struct l_stat st;
        r = byfd ? lsys2(L_fstat, dfd, &st)
                 : lsys4(L_newfstatat, dfd, hp, &st, req.nofollow ? L_AT_SYMLINK_NOFOLLOW : 0);
        if (r < 0) return R(r);
    }
    return 0;
}

static u32 be32(const u8 *p) { return (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3]; }

/* 10.INIX-663: the blob of code-signature slot SLOT (magic MAGIC) of the main executable, read from its embedded signature
 * (LC_CODE_SIGNATURE, a CS_SuperBlob of big-endian CS_BlobIndex entries; cs_blobs.h). Returns its length and an allocated copy, 0 if none. */
/* 12.INIX-677: the Darwin program another dxrun process runs, from its Linux command line ([qemu-aarch64 -cpu C] DXRUN [-r ROOT]
 * [--] PROGRAM ...), so that csops_audittoken answers for the peer an XPC listener checks (trustdFileHelper checks trustd's
 * entitlements) instead of for itself. Returns 0 when PID is not a dxrun process. */
/* 10.INIX-758: the Linux command line of PID into cl (NUL-separated words, NUL-terminated); its length, or <= 0 */
static long proc_cmdline(int pid, char *cl, long cap)
{
    char p[64]; dx_snprintf(p, sizeof p, "/proc/%d/cmdline", pid);
    long fd = lsys4(L_openat, L_AT_FDCWD, p, 0, 0);
    if (fd < 0) return fd;
    long n = 0, r;
    while (n < cap - 1 && (r = lsys3(L_read, fd, cl + n, cap - 1 - n)) > 0) n += r;
    lsys1(L_close, fd);
    if (n <= 0) {
        /* 10.INIX-711: a daemon whose main thread left through dispatch_main is a zombie thread-group leader, and Linux gives an
         * empty /proc/PID/cmdline for it (secinitd: containermanagerd's csops_audittoken of its client then answered ESRCH, and the
         * container query failed INVALID_CODE_SIGNATURE). Any live thread of the group still shows the command line. */
        dx_snprintf(p, sizeof p, "/proc/%d/task", pid);
        long dfd = lsys4(L_openat, L_AT_FDCWD, p, L_O_DIRECTORY, 0);
        if (dfd < 0) return 0;
        u8 lb[4096];
        while (n <= 0 && (r = lsys3(L_getdents64, dfd, lb, sizeof lb)) > 0)
            for (long q = 0; q < r && n <= 0; q += *(u16 *)(lb + q + 16)) {
                const char *nm = (const char *)lb + q + 19;
                if (nm[0] < '0' || nm[0] > '9') continue;
                char tp[96]; dx_snprintf(tp, sizeof tp, "/proc/%d/task/%s/cmdline", pid, nm);
                long tf = lsys4(L_openat, L_AT_FDCWD, tp, 0, 0);
                if (tf >= 0) { n = lsys3(L_read, tf, cl, cap - 1); lsys1(L_close, tf); }
            }
        lsys1(L_close, dfd);
    }
    if (n > 0) cl[n] = 0;
    return n;
}

/* the index of the Darwin program's path in the dxrun command line AV of process PID (after qemu's words and dxrun's options), and in *argv0
 * the program's argv[0] (dxrun -0, 10.INIX-777) or NULL; -1 when the command line does not run dxrun.
 * 10.INIX-823: the dxrun word is the file that is a dxrun, whatever its name (a build called dxrun-diag, a copy, a wrapper's target). Under
 * qemu-user the peer's /proc/PID/exe is qemu, so each word of the command line is looked at as a file, relative to the peer's directory */
static int dx_cmdline_prog(int pid, const char **av, int ac, const char **argv0)
{
    char cwd[32]; dx_snprintf(cwd, sizeof cwd, "/proc/%d/cwd", pid);
    long dfd = lsys4(L_openat, L_AT_FDCWD, cwd, L_O_DIRECTORY, 0);
    int i = 0;
    *argv0 = 0;
    for (; i < ac && i < 32; i++) if (av[i][0] != '-' && dx_file_is_dxrun(dfd < 0 ? L_AT_FDCWD : (int)dfd, av[i])) break;   /* qemu's words, then dxrun */
    if (dfd >= 0) lsys1(L_close, dfd);
    if (i == ac || i == 32) return -1;
    for (i++; i < ac && av[i][0] == '-'; i++) {
        if (!strcmp(av[i], "-r") && i + 1 < ac) i++;
        else if (!strcmp(av[i], "-0") && i + 1 < ac) *argv0 = av[++i];
        else if (!strcmp(av[i], "--")) { i++; break; }
    }
    return i < ac ? i : -1;
}

/* mo-jd0wzg: the threads of a daemon look up different peers at the same time, and they use the answer for a while. So each program's path is
 * kept once and never changes. With one buffer for all of them, a thread could get the program, and the entitlements, of another peer. */
static const char *cs_path_of(int pid)
{
    static struct prog { struct prog *next; size_t size; char path[]; } *progs;
    const long cap = 8192;
    char *cl = dx_alloc((size_t)cap); /* not on the stack: a Darwin thread's stack may be small */
    const char *av[64], *a0, *path = 0; int ac = 0;
    long n = proc_cmdline(pid, cl, cap);
    for (long i = 0; i < n && ac < 64; ) { av[ac++] = cl + i; i += (long)strlen(cl + i) + 1; }
    int i = ac ? dx_cmdline_prog(pid, av, ac, &a0) : -1;
    if (i >= 0) {
        size_t size = strlen(av[i]) + 1;
        struct prog *first = __atomic_load_n(&progs, __ATOMIC_ACQUIRE), *p = first;
        while (p && (p->size != size || memcmp(p->path, av[i], size))) p = p->next;
        if (!p) {
            p = dx_alloc(sizeof *p + size);
            p->size = size;
            memcpy(p->path, av[i], size);
            do p->next = first; while (!__atomic_compare_exchange_n(&progs, &first, p, 0, __ATOMIC_RELEASE, __ATOMIC_ACQUIRE));
        }
        path = p->path;
    }
    dx_free(cl);
    return path;
}

/* 10.INIX-730: the same for mach.c (a name port's audit token, root or not) */
const char *dx_peer_program(int pid) { return cs_path_of(pid); }

/* 10.INIX-758: sysctl kern.procargs2 (CTL_KERN, KERN_PROCARGS2, pid), as xnu's sysctl_procargsx answers it: argc (int), the executable path, NUL
 * padding to a multiple of 8 bytes of the path itself (the argc word not counted), then NUL-terminated strings. Mac runs 43564273866 and
 * 43564515078: for this process the argv, environment and apple strings (executable_path= left out: the path is first already), from its own
 * stack; for another process of this user (xnu: same uid, or root) its argv and environment, but only the argv of a platform binary (Mac:
 * /bin/sleep shows no environment, a test's own child does), here from /proc: a dxrun process shows its Darwin program and arguments (the
 * words after dxrun's own options), and its environment when the program is not in the root; any other process its Linux command line and
 * executable only (a host program stands in for a system tool). No such process, an ended one or another user's: EINVAL, as xnu. a consumer's
 * process_argv reads a spawned child's argv this way. */
#define PA_CAP (1l << 20)  /* kern.argmax */
long dx_procargs2(int pid, u64 oldp, u64 oldlenp)
{
    size_t *ol = (size_t *)oldlenp;
    int self = pid == (int)dx.host_pid;
    if (!self) {
        struct dx_pstat st;
        /* pid 1 is launchd, root's, on Darwin; here it is the host's or the pod's init, which may run as this user */
        if (pid <= 1 || dx_procstat(pid, &st) || st.zombie) return -22;
        u32 me = (u32)lsys0(L_geteuid);
        if (me && st.ruid != me) return -22;
    }
    char *o = dx_alloc(2 * PA_CAP + 8192 + 4096 * sizeof(char *)), *src = o + PA_CAP + 8192;
    const char **av = (const char **)(src + PA_CAP); /* not on the stack: a Darwin thread's stack may be small */
    long p = 4; int argc = 0;
#define PUT(str) do { size_t _l = strlen(str) + 1; if (p + (long)_l > PA_CAP + 8192) goto full; memcpy(o + p, (str), _l); p += (long)_l; } while (0)
    if (self) {
        PUT(dx_exec_path);
        while ((p - 4) & 7) o[p++] = 0;
        for (int k = 0; k < dx_stack_argc; k++) { PUT(dx_stack_argv[k]); argc++; }
        for (int k = 0; k < dx_stack_envc; k++) PUT(dx_stack_envp[k]);
        for (int k = 0; k < dx_stack_applec; k++) PUT(dx_stack_apple[k]);
    } else {
        long n = proc_cmdline(pid, src, PA_CAP);
        if (n <= 0) { dx_free(o); return -22; }
        int ac = 0;
        for (long i = 0; i < n && ac < 4096; ) { av[ac++] = src + i; i += (long)strlen(src + i) + 1; }
        const char *a0; int i = dx_cmdline_prog(pid, av, ac, &a0);
        if (i >= 0) {
            PUT(av[i]);
            while ((p - 4) & 7) o[p++] = 0;
            PUT(a0 ? a0 : av[i]); argc++;
            for (int k = i + 1; k < ac; k++) { PUT(av[k]); argc++; }
            /* the environment too, unless the program is Apple's (in the root): the Mac hides a platform binary's environment */
            char hp[4096];
            if (!dx_hostpath(av[i], hp, sizeof hp) && !(dx.root && !strncmp(hp, dx.root, dx.rootlen) && hp[dx.rootlen] == '/')) {
                char ep[64]; dx_snprintf(ep, sizeof ep, "/proc/%d/environ", pid);
                long fd = lsys4(L_openat, L_AT_FDCWD, ep, L_O_CLOEXEC, 0), en = 0, r;
                if (fd >= 0) { while (en < PA_CAP - 1 && (r = lsys3(L_read, fd, src + en, PA_CAP - 1 - en)) > 0) en += r; lsys1(L_close, fd); }
                if (en > 0) {   /* src's command line is used up: av points into it, and PUT copied what it needs */
                    src[en] = 0;
                    /* what the program sees (main.c), less what dxrun adds for a first process (/bin:/sbin in PATH, TMPDIR): no DXRUN_* setting, none of the variables DXRUN_GUEST_ENV names, PWD as a Darwin path */
                    const char *hide = 0;
                    for (long q = 0; q < en; ) { const char *e = src + q; q += (long)strlen(e) + 1; if (!strncmp(e, "DXRUN_GUEST_ENV=", 16)) hide = e + 16; }
                    for (long q = 0; q < en; ) {
                        const char *e = src + q; q += (long)strlen(e) + 1;
                        if (!*e || !strncmp(e, "DXRUN_", 6) || !strcmp(e, DX_QEMU_NOPATH)) continue; /* 10.INIX-931 */
                        size_t nl = 0; while (e[nl] && e[nl] != '=') nl++;
                        int hidden = 0;
                        for (const char *h = hide; h && *h && !hidden; ) {
                            const char *z = h; while (*z && *z != ':') z++;
                            if ((size_t)(z - h) == nl && !strncmp(h, e, nl)) hidden = 1;
                            h = *z ? z + 1 : z;
                        }
                        if (hidden) continue;
                        if (!strncmp(e, "PWD=", 4) && dx.root) {
                            char pw[4096]; dx_strlcpy(pw, e + 4, sizeof pw); dx_darwinpath(pw);
                            char ent[4104]; dx_snprintf(ent, sizeof ent, "PWD=%s", pw); PUT(ent);
                            continue;
                        }
                        PUT(e);
                    }
                }
            }
        } else {
            char x[64], hp[4096]; dx_snprintf(x, sizeof x, "/proc/%d/exe", pid);
            long l = lsys4(L_readlinkat, L_AT_FDCWD, x, hp, sizeof hp - 1);
            if (l > 0) { hp[l] = 0; dx_darwinpath(hp); } else dx_strlcpy(hp, av[0], sizeof hp);
            PUT(hp);
            while ((p - 4) & 7) o[p++] = 0;
            for (int k = 0; k < ac; k++) { PUT(av[k]); argc++; }
        }
    }
full:
#undef PUT
    *(i32 *)o = argc;
    long r = 0;
    if (!oldp) { if (ol) *ol = (size_t)p; }
    else if (!ol || *ol < (size_t)p) r = -12;
    else { memcpy((void *)oldp, o, (size_t)p); *ol = (size_t)p; }
    dx_free(o);
    return r;
}

static u32 cs_slot_blob_of(const char *exe, u32 slot, u32 magic, u8 **out)
{
    char hp[4096]; *out = NULL;
    if (!exe || dx_hostpath(exe, hp, sizeof hp)) return 0;
    long fd = lsys4(L_openat, L_AT_FDCWD, hp, 0, 0);
    if (fd < 0) return 0;
    u8 h[32]; u64 base = 0; u32 len = 0;
    if (lsys4(L_pread64, fd, h, 32, 0) != 32) goto done;
    if (be32(h) == 0xcafebabe) { /* fat: the arm64 slice */
        u32 n = be32(h + 4); u8 fa[20];
        for (u32 i = 0; i < n && i < 16; i++) {
            if (lsys4(L_pread64, fd, fa, 20, 8 + i * 20) != 20) goto done;
            if (be32(fa) == 0x0100000c) { base = be32(fa + 8); break; }
        }
        if (lsys4(L_pread64, fd, h, 32, base) != 32) goto done;
    }
    if (*(u32 *)h != 0xfeedfacf) goto done;
    u32 ncmds = *(u32 *)(h + 16), cmdsz = *(u32 *)(h + 20);
    if (cmdsz > (1u << 20)) goto done;
    u8 *lc = dx_alloc(cmdsz);
    if (lsys4(L_pread64, fd, lc, cmdsz, base + 32) != (long)cmdsz) { dx_free(lc); goto done; }
    u32 off = 0, csoff = 0, cssz = 0;
    for (u32 i = 0; i < ncmds && off + 8 <= cmdsz; i++) {
        u32 c = *(u32 *)(lc + off), cs = *(u32 *)(lc + off + 4);
        if (c == 0x1d && off + 16 <= cmdsz) { csoff = *(u32 *)(lc + off + 8); cssz = *(u32 *)(lc + off + 12); }
        if (cs < 8) break;
        off += cs;
    }
    dx_free(lc);
    if (!cssz || cssz > (16u << 20)) goto done;
    u8 *sb = dx_alloc(cssz);
    if (lsys4(L_pread64, fd, sb, cssz, base + csoff) != (long)cssz || be32(sb) != 0xfade0cc0) { dx_free(sb); goto done; }
    u32 count = be32(sb + 8);
    for (u32 i = 0; i < count && 12 + i * 8 + 8 <= cssz; i++) {
        u32 type = be32(sb + 12 + i * 8), bo = be32(sb + 16 + i * 8);
        if (type != slot || bo + 8 > cssz || be32(sb + bo) != magic) continue;
        u32 bl = be32(sb + bo + 4);
        if (bl < 8 || bo + bl > cssz) break;
        *out = dx_alloc(bl); memcpy(*out, sb + bo, bl); len = bl;
        break;
    }
    dx_free(sb);
done:
    lsys1(L_close, fd);
    return len;
}
static u32 cs_slot_blob(u32 slot, u32 magic, u8 **out) { return cs_slot_blob_of(dx_exec_path, slot, magic, out); }

/* 14.INIX-789: iOS/tvOS/watchOS/visionOS simulator executables carry entitlements in
 * __TEXT,__entitlements (XML) and __TEXT,__ents_der (DER) rather than LC_CODE_SIGNATURE
 * slots 5/7 (CoreSimulator refuses code-signature entitlements). Wrap the raw section
 * bytes in an 8-byte CS_GenericBlob header (magic, total big-endian length) for csops. */
static u32 sim_sect_entitlement_blob_of(const char *exe, const char *sectname, u32 magic, u8 **out)
{
    char hp[4096]; *out = NULL;
    if (!exe || dx_hostpath(exe, hp, sizeof hp)) return 0;
    long fd = lsys4(L_openat, L_AT_FDCWD, hp, 0, 0);
    if (fd < 0) return 0;
    u8 h[32]; u64 base = 0; u32 len = 0;
    if (lsys4(L_pread64, fd, h, 32, 0) != 32) goto done;
    if (be32(h) == 0xcafebabe) { /* fat: the arm64 slice */
        u32 n = be32(h + 4); u8 fa[20];
        for (u32 i = 0; i < n && i < 16; i++) {
            if (lsys4(L_pread64, fd, fa, 20, 8 + i * 20) != 20) goto done;
            if (be32(fa) == 0x0100000c) { base = be32(fa + 8); break; }
        }
        if (lsys4(L_pread64, fd, h, 32, base) != 32) goto done;
    }
    if (*(u32 *)h != 0xfeedfacf) goto done;
    u32 ncmds = *(u32 *)(h + 16), cmdsz = *(u32 *)(h + 20);
    if (cmdsz > (1u << 20)) goto done;
    u8 *lc = dx_alloc(cmdsz);
    if (lsys4(L_pread64, fd, lc, cmdsz, base + 32) != (long)cmdsz) { dx_free(lc); goto done; }
    int is_sim = 0;
    u32 sfileoff = 0; u64 ssize = 0;
    for (u32 i = 0, off = 0; i < ncmds && off + 8 <= cmdsz; i++) {
        u32 c = *(u32 *)(lc + off), cs = *(u32 *)(lc + off + 4);
        if (cs < 8 || cs > cmdsz - off) break;
        if (c == 0x32 /* LC_BUILD_VERSION */ && cs >= 12) {
            u32 plat = *(u32 *)(lc + off + 8);
            if (plat == 7 || plat == 8 || plat == 9 || plat == 12) is_sim = 1;
        } else if (c == 0x19 /* LC_SEGMENT_64 */ && cs >= 72 && !memcmp(lc + off + 8, "__TEXT\0", 7)) {
            u32 nsects = *(u32 *)(lc + off + 64);
            for (u32 s = 0, soff = off + 72; s < nsects && soff + 80 <= off + cs; s++, soff += 80) {
                if (!strncmp((const char *)(lc + soff), sectname, 16)) {
                    ssize = *(u64 *)(lc + soff + 40);
                    sfileoff = *(u32 *)(lc + soff + 48);
                    break;
                }
            }
        }
        off += cs;
    }
    dx_free(lc);
    if (!is_sim || !ssize || ssize > (4u << 20)) goto done;
    u32 tot = 8 + (u32)ssize;
    u8 *blob = dx_alloc(tot);
    blob[0] = (u8)(magic >> 24); blob[1] = (u8)(magic >> 16); blob[2] = (u8)(magic >> 8); blob[3] = (u8)magic;
    blob[4] = (u8)(tot >> 24);   blob[5] = (u8)(tot >> 16);   blob[6] = (u8)(tot >> 8);   blob[7] = (u8)tot;
    if (lsys4(L_pread64, fd, blob + 8, (long)ssize, base + sfileoff) == (long)ssize) {
        *out = blob;
        len = tot;
    } else dx_free(blob);
done:
    lsys1(L_close, fd);
    return len;
}

/* 10.INIX-842: whether the entitlements blob B[N] (slot 5) sets KEY to <true/> */
static int ent_true(const u8 *b, u32 n, const char *key)
{
    char k[160]; dx_snprintf(k, sizeof k, "<key>%s</key>", key);
    size_t kl = strlen(k);
    for (u32 i = 8; n > 8 && i + kl <= n; i++)
        if (!memcmp(b + i, k, kl)) {
            u32 j = i + (u32)kl;
            while (j < n && (b[j] == ' ' || b[j] == '\n' || b[j] == '\t' || b[j] == '\r')) j++;
            return j + 7 <= n && !memcmp(b + j, "<true/>", 7);
        }
    return 0;
}
/* 10.INIX-842: whether this process's program is signed with entitlement KEY set to true */
int dx_cs_entitled(const char *key)
{
    u8 *b = NULL; u32 n = cs_slot_blob(5, 0xfade7171, &b);
    if (!b) n = sim_sect_entitlement_blob_of(dx_exec_path, "__entitlements", 0xfade7171, &b);
    int ok = b && ent_true(b, n, key);
    if (b) dx_free(b);
    return ok;
}

/* 10.INIX-724: whether the program process PID runs is signed with com.apple.security.get-task-allow (its entitlements blob, slot 5,
 * CSMAGIC_EMBEDDED_ENTITLEMENTS). On the Mac a debugger in a non-interactive session gets the task port of such a program only
 * (lldb705's dbg705 is signed with it and is debugged); an ad hoc signature without it is refused: lldb's `run` of the job's swb
 * images ends "process exited with status -1 (this is a non-interactive debug session, cannot get permission to debug processes.)".
 * 1 when the program is not known (not a dxrun process): nothing is refused that was not refused before. */
int dx_cs_get_task_allow(int pid)
{
    const char *path = cs_path_of(pid);
    if (!path) return 1;
    char exe[4096]; dx_strlcpy(exe, path, sizeof exe);
    u8 *b = NULL; u32 n = cs_slot_blob_of(exe, 5, 0xfade7171, &b);
    int ok = 0;
    if (n > 8) {
        const char *k = "<key>com.apple.security.get-task-allow</key>";
        size_t kl = strlen(k);
        for (u32 i = 8; i + kl <= n && !ok; i++)
            if (!memcmp(b + i, k, kl)) {
                u32 j = i + (u32)kl;
                while (j < n && (b[j] == ' ' || b[j] == '\n' || b[j] == '\t' || b[j] == '\r')) j++;
                ok = j + 7 <= n && !memcmp(b + j, "<true/>", 7);
            }
    }
    if (b) dx_free(b);
    DX_TRACE(1, "dxrun: task_for_pid %d (%s): get-task-allow %s\n", pid, exe, ok ? "yes" : "no: refused");
    return ok;
}

/* 10.INIX-688: the file offset of EXE's arm64 slice in a universal file (fat_arch.offset), 0 for a thin file */
static u64 macho_slice_offset(const char *exe)
{
    char hp[4096]; u64 base = 0; u8 h[8];
    if (!exe || dx_hostpath(exe, hp, sizeof hp)) return 0;
    long fd = lsys4(L_openat, L_AT_FDCWD, hp, 0, 0);
    if (fd < 0) return 0;
    if (lsys4(L_pread64, fd, h, 8, 0) == 8 && be32(h) == 0xcafebabe) {
        u32 n = be32(h + 4); u8 fa[20];
        for (u32 i = 0; i < n && i < 16; i++) {
            if (lsys4(L_pread64, fd, fa, 20, 8 + i * 20) != 20) break;
            if (be32(fa) == 0x0100000c) { base = be32(fa + 8); break; }
        }
    }
    lsys1(L_close, fd);
    return base;
}

/* 10.INIX-688: the platform of EXE's arm64 slice: LC_BUILD_VERSION's platform (mach-o/loader.h; 1 macOS, 6 Mac Catalyst), or 1
 * for an older LC_VERSION_MIN_MACOSX; 0 when it cannot be read */
static u32 macho_scan(const char *exe, u8 *uuid);
static u32 macho_platform(const char *exe) { return macho_scan(exe, NULL); }
/* 10.INIX-731: the LC_UUID of EXE's arm64 slice; 0 when it has one */
static int macho_uuid(const char *exe, u8 out[16]) { memset(out, 0, 16); macho_scan(exe, out); for (int i = 0; i < 16; i++) if (out[i]) return 0; return -1; }
/* the platform of EXE (LC_BUILD_VERSION); with UUID set, its LC_UUID instead */
static u32 macho_scan(const char *exe, u8 *uuid)
{
    char hp[4096]; u32 plat = 0;
    if (!exe || dx_hostpath(exe, hp, sizeof hp)) return 0;
    long fd = lsys4(L_openat, L_AT_FDCWD, hp, 0, 0);
    if (fd < 0) return 0;
    u8 h[32]; u64 base = 0;
    if (lsys4(L_pread64, fd, h, 32, 0) != 32) goto done;
    if (be32(h) == 0xcafebabe) {
        u32 n = be32(h + 4); u8 fa[20];
        for (u32 i = 0; i < n && i < 16; i++) {
            if (lsys4(L_pread64, fd, fa, 20, 8 + i * 20) != 20) goto done;
            if (be32(fa) == 0x0100000c) { base = be32(fa + 8); break; }
        }
        if (lsys4(L_pread64, fd, h, 32, base) != 32) goto done;
    }
    if (*(u32 *)h != 0xfeedfacf) goto done;
    u32 ncmds = *(u32 *)(h + 16), cmdsz = *(u32 *)(h + 20);
    if (cmdsz > (1u << 20)) goto done;
    u8 *lc = dx_alloc(cmdsz);
    if (lsys4(L_pread64, fd, lc, cmdsz, base + 32) == (long)cmdsz)
        for (u32 i = 0, off = 0; i < ncmds && off + 12 <= cmdsz; i++) {
            u32 c = *(u32 *)(lc + off), cs = *(u32 *)(lc + off + 4);
            if (uuid) { if (c == 0x1b && cs >= 24) { memcpy(uuid, lc + off + 8, 16); break; } } /* LC_UUID */
            else if (c == 0x32) { plat = *(u32 *)(lc + off + 8); break; }  /* LC_BUILD_VERSION */
            else if (c == 0x24) { plat = 1; break; }                        /* LC_VERSION_MIN_MACOSX */
            if (cs < 8) break;
            off += cs;
        }
    dx_free(lc);
done:
    lsys1(L_close, fd);
    return plat;
}

/* 10.INIX-694: SHA-256 (FIPS 180-4), for a code directory hash */
static void sha256(const u8 *m, u64 n, u8 out[32])
{
    static const u32 K[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be,
        0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa,
        0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967, 0x27b70a85,
        0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3,
        0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f,
        0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2 };
    u32 h[8] = { 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19 };
#define ROR(x, k) (((x) >> (k)) | ((x) << (32 - (k))))
    u64 total = ((n + 9 + 63) / 64) * 64;
    for (u64 off = 0; off < total; off += 64) {
        u8 blk[64];
        for (int i = 0; i < 64; i++) {
            u64 j = off + (u64)i;
            blk[i] = j < n ? m[j] : j == n ? 0x80 : 0;
        }
        if (off + 64 == total) for (int i = 0; i < 8; i++) blk[63 - i] = (u8)((n * 8) >> (8 * i));
        u32 w[64];
        for (int i = 0; i < 16; i++) w[i] = be32(blk + 4 * i);
        for (int i = 16; i < 64; i++) {
            u32 s0 = ROR(w[i - 15], 7) ^ ROR(w[i - 15], 18) ^ (w[i - 15] >> 3), s1 = ROR(w[i - 2], 17) ^ ROR(w[i - 2], 19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16] + s0 + w[i - 7] + s1;
        }
        u32 a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], hh = h[7];
        for (int i = 0; i < 64; i++) {
            u32 t1 = hh + (ROR(e, 6) ^ ROR(e, 11) ^ ROR(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i];
            u32 t2 = (ROR(a, 2) ^ ROR(a, 13) ^ ROR(a, 22)) + ((a & b) ^ (a & c) ^ (b & c));
            hh = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
        }
        h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
#undef ROR
    for (int i = 0; i < 8; i++) { out[4 * i] = (u8)(h[i] >> 24); out[4 * i + 1] = (u8)(h[i] >> 16); out[4 * i + 2] = (u8)(h[i] >> 8); out[4 * i + 3] = (u8)h[i]; }
}

/* 10.INIX-694: the cdhash of a Mach-O, as the kernel keeps it for CS_OPS_CDHASH: the first 20 bytes of the hash of its code directory, of
 * the best type among slot 0 and the alternates 0x1000.. (cs_blobs.h); only SHA-256 directories (hashType 2) are handled. Returns 0 or -1. */
static int cs_cdhash_of(const char *exe, u8 out[20])
{
    static const u32 slots[] = { 0, 0x1000, 0x1001, 0x1002, 0x1003, 0x1004 };
    for (unsigned i = 0; i < sizeof slots / sizeof slots[0]; i++) {
        u8 *b = NULL; u32 l = cs_slot_blob_of(exe, slots[i], 0xfade0c02, &b);
        if (!b) continue;
        if (l >= 40 && b[37] == 2) { u8 d[32]; sha256(b, l, d); memcpy(out, d, 20); dx_free(b); return 0; }
        dx_free(b);
    }
    return -1;
}

/* 10.INIX-694: the signing identifier (TEAM 0) or team identifier (TEAM 1) of a Mach-O, from its CodeDirectory (slot 0, magic 0xfade0c02;
 * identOffset at +20, teamOffset at +48 from version 0x20200 on, cs_blobs.h). Copies it to OUT (N bytes); returns its length, or -1. */
static long cs_ident_of(const char *exe, int team, char *out, u32 n)
{
    u8 *b = NULL; u32 l = cs_slot_blob_of(exe, 0, 0xfade0c02, &b);
    long r = -1;
    if (!b) return -1;
    if (l >= 52) {
        u32 ver = be32(b + 8), off = team ? (ver >= 0x20200 ? be32(b + 48) : 0) : be32(b + 20);
        if (off && off < l) {
            u32 k = 0; while (off + k < l && b[off + k] && k + 1 < n) { out[k] = (char)b[off + k]; k++; }
            if (off + k < l && !b[off + k]) { out[k] = 0; r = k; }
        }
    }
    dx_free(b);
    return r;
}

static long do_csops(u64 *a)
{
    u32 ops = (u32)a[1]; u64 addr = a[2], sz = a[3];
    DX_TRACE(1, "dxrun: csops pid %d ops %u size %lu\n", (int)a[0], ops, sz);
    if (ops == 0) { if (addr && sz >= 4) *(u32 *)addr = 0x4000001 | 0x20000000 /* CS_VALID | CS_PLATFORM..: treated as valid, signed */; return 0; }
    if (ops == 6 && sz >= 8) {
        /* 10.INIX-688: CS_OPS_PIDOFFSET, the file offset of the slice the process runs (xnu: p_textoff, an off_t). Security's
         * kernel guest (SecCodeCopyGuestWithAttributes by pid, as secinitd makes the app's code identity) opens proc_pidpath at
         * it; without it secinitd fails "Failed to create a code identity ... OSStatus error 100002" (errSecErrnoBase + ENOENT) */
        int pid = (int)a[0]; const char *exe = dx_exec_path;
        if (pid && pid != (int)dx.host_pid) { exe = cs_path_of(pid); if (!exe) return -3; }
        *(u64 *)addr = macho_slice_offset(exe);
        return 0;
    }
    if (ops == 5) {
        /* 10.INIX-688: CS_OPS_CDHASH, the 20-byte hash of the code directory the kernel validated (xnu: vn_getcdhash; EINVAL for any
         * other size): of the primary code directory (slot 0) and the alternates (0x1000..0x1004), the one of the strongest hash type
         * (cs_blobs.h CS_HASHTYPE_*; xnu ranks SHA-384, SHA-256, truncated SHA-256, SHA-1), hashed whole with that type and cut to
         * 20 bytes. Security's kernel guest checks it against the file: secinitd failed "Failed to create a code identity" without it */
        if (sz < 20) return -22; /* 10.INIX-694 asked with a larger buffer */
        int pid = (int)a[0]; const char *exe = dx_exec_path;
        if (pid && pid != (int)dx.host_pid) { exe = cs_path_of(pid); if (!exe) return -3; }
        static const u32 rank[5] = { 0, 1, 3, 2, 4 };  /* by CS_HASHTYPE: 1 SHA-1, 2 SHA-256, 3 SHA-256 truncated, 4 SHA-384 */
        u8 *best = NULL; u32 bl = 0, br = 0;
        for (u32 slot = 0; slot <= 0x1004; slot = slot ? slot + 1 : 0x1000) {
            u8 *cd = NULL; u32 l = cs_slot_blob_of(exe, slot, 0xfade0c02, &cd);
            if (!cd) { if (slot) break; continue; }
            u32 t = l > 37 ? cd[37] : 0, r = t <= 4 ? rank[t] : 0;
            if (r > br && t != 4) { if (best) dx_free(best); best = cd; bl = l; br = r; } else dx_free(cd);
        }
        if (!best) return -2;
        u8 h[32];
        if (best[37] == 1) dx_sha1(best, bl, h); else dx_sha256(best, bl, h);
        dx_free(best);
        memcpy((void *)addr, h, 20);
        return 0;
    }
    if (ops == 5 || ops == 6) { if (addr) memset((void *)addr, 0, sz); return -2; }
    if (ops == 7 || ops == 16) {
        /* CS_OPS_ENTITLEMENTS_BLOB (XML, slot 5) and CS_OPS_DER_ENTITLEMENTS_BLOB (slot 7), as csops_internal and csops_copy_token in
         * xnu bsd/kern/kern_proc.c (10.INIX-663): ERANGE for a buffer under 8 bytes; no blob: success, nothing copied (the
         * OSEntitlements path that finds none); a short buffer: an 8-byte header holding the length, ERANGE; else the blob. */
        if (sz < 8) return -34;
        int pid = (int)a[0]; const char *exe = dx_exec_path;
        if (pid && pid != (int)dx.host_pid) { exe = cs_path_of(pid); if (!exe) return -3; /* ESRCH */ }
        u32 magic = ops == 7 ? 0xfade7171 : 0xfade7172;
        u8 *b = NULL; u32 l = cs_slot_blob_of(exe, ops == 7 ? 5 : 7, magic, &b);
        if (!b) l = sim_sect_entitlement_blob_of(exe, ops == 7 ? "__entitlements" : "__ents_der", magic, &b);
        if (!b) return 0;
        long r = 0;
        if (sz < l) { u8 fh[8] = { 0, 0, 0, 0, (u8)(l >> 24), (u8)(l >> 16), (u8)(l >> 8), (u8)l }; memcpy((void *)addr, fh, 8); r = -34; }
        else memcpy((void *)addr, b, l);
        dx_free(b);
        return r;
    }
    if (ops == 17 && sz >= 4) {
        /* 10.INIX-688: CS_OPS_VALIDATION_CATEGORY (xnu csops_internal: a uint32 from csproc_get_validation_category; cs_blobs.h
         * CS_VALIDATION_CATEGORY_*). An executable of the root's /System or /usr is a platform binary (1); any other one here is
         * ad hoc or unverified, which has none (10). secinitd asks it of the app it sets up. */
        int pid = (int)a[0]; const char *exe = dx_exec_path;
        if (pid && pid != (int)dx.host_pid) { exe = cs_path_of(pid); if (!exe) return -3; }
        const char *dexe = dx_strip_root(exe);
        if (!dexe) dexe = exe;
        int plat = !strncmp(dexe, "/System/", 8) || !strncmp(dexe, "/usr/", 5) ||
                   find(dexe, "/RuntimeRoot/System/") != NULL || find(dexe, "/RuntimeRoot/usr/") != NULL;
        *(u32 *)addr = plat ? 1 : 10;
        return 0;
    }
    if (ops == 11 || ops == 14) {
        /* 10.INIX-688: CS_OPS_IDENTITY and CS_OPS_TEAMID, as csops_internal in xnu bsd/kern/kern_proc.c: an 8-byte blob header whose
         * second word is the big-endian length (header and NUL included), then the signing identifier or team id, NUL-terminated;
         * ERANGE for a buffer under 8 bytes or too short for the string, ENOENT when there is none. Read from the CodeDirectory
         * (slot 0, CSMAGIC_CODEDIRECTORY; cs_blobs.h: identOffset at 20, teamOffset at 48 from version 0x20200). secinitd asks
         * both of the app it sets up, with csops_audittoken. */
        if (sz < 8) return -34;
        int pid = (int)a[0]; const char *exe = dx_exec_path;
        if (pid && pid != (int)dx.host_pid) { exe = cs_path_of(pid); if (!exe) return -3; }
        u8 *cd = NULL; u32 l = cs_slot_blob_of(exe, 0, 0xfade0c02, &cd);
        if (!cd) return -2;
        u32 o = 0;
        if (ops == 11 && l >= 24) o = be32(cd + 20);
        if (ops == 14 && l >= 52 && be32(cd + 8) >= 0x20200) o = be32(cd + 48);
        long r = -2;
        if (o && o < l) {
            u32 n = 0; while (o + n < l && cd[o + n]) n++;
            if (o + n < l) {
                u32 tot = n + 1 + 8; u8 fh[8] = { 0, 0, 0, 0, (u8)(tot >> 24), (u8)(tot >> 16), (u8)(tot >> 8), (u8)tot };
                memcpy((void *)addr, fh, 8);
                if (sz < tot) r = -34; else { memcpy((u8 *)addr + 8, cd + o, n + 1); r = 0; }
            }
        }
        dx_free(cd);
        return r;
    }
    return -2;
}

/* mo-4zvmmv: proc_info_extended_id(callnum, pid, flavor, flags, ext_id, arg, buffer, size): proc_info of a process that must still be the one the caller means
 * (xnu bsd/kern/proc_info.c, proc_pidinfo: ESRCH when its version or unique ID differs; both flags together are EINVAL; only PROC_INFO_CALL_PIDINFO compares).
 * libproc's proc_pidpath_audittoken is this call. BaseBoard finds the bundle of a client with it: without it visionOS's SurfBoard made every scene for a
 * process without a name, and the renderer refused them all. A process's version and unique ID are its pid here (dx_pidversion, flavor 17). */
static long do_proc_info_extended_id(u64 *a, u64 *ret)
{
    u32 flags = (u32)a[3] & 3 /* PIF_COMPARE_IDVERSION 1, PIF_COMPARE_UNIQUEID 2 */;
    if (flags == 3) return -22;
    if ((int)a[0] == 2 && flags) {
        int pid = (int)a[1] ? (int)a[1] : (int)dx.host_pid;
        if (!proc_path_of(pid) || a[4] != (u64)(u32)pid) return -3;
    }
    u64 p[6] = { a[0], a[1], a[2], a[5], a[6], a[7] };
    return do_proc_info(p, ret);
}

static long do_rlimit(u64 *a, int set)
{
    static const int map[] = { 0, 1, 2, 3, 4, 5, 6 /* RSS->... */ };
    int res = (int)a[0] & 0xfff;
    /* Darwin: CPU0 FSIZE1 DATA2 STACK3 CORE4 AS5 RSS5 MEMLOCK6 NPROC7 NOFILE8; Linux: RSS5 NPROC6 NOFILE7 MEMLOCK8 AS9 */
    int l = res == 5 ? 9 : res == 6 ? 8 : res == 7 ? 6 : res == 8 ? 7 : res;
    (void)map;
    u64 v[2];
    if (set) {
        memcpy(v, (void *)a[1], 16);
        for (int i = 0; i < 2; i++) if (v[i] == 0x7fffffffffffffffUL) v[i] = ~0ul;
        long r = lsys4(L_prlimit64, 0, l, v, 0);
        return r == -1 ? 0 : R(r);
    }
    long r = lsys4(L_prlimit64, 0, l, 0, v);
    if (r < 0) return -dx_errno(r);
    for (int i = 0; i < 2; i++) if (v[i] == ~0ul) v[i] = 0x7fffffffffffffffUL;
    /* Linux hosts often allow 524288 descriptors; programs that close or probe every descriptor before a spawn
     * (fcntl(fd, F_GETFD) up to the limit) then take minutes under emulation. Report at most macOS's per-process maximum. */
    if (l == 7) for (int i = 0; i < 2; i++) if (v[i] > 10240) v[i] = 10240;
    memcpy((void *)a[1], v, 16);
    return 0;
}

extern long dx_getxattr_path(u64 *a, int kind);

static long do_rename(int ofd, const char *o, int nfd, const char *n, u32 fl)
{
    /* 10.INIX-786: renameatx_np flags as xnu's renameat_internal. RENAME_SWAP 0x2 is Linux RENAME_EXCHANGE (a missing target is ENOENT),
     * RENAME_EXCL 0x4 is RENAME_NOREPLACE (an existing target is EEXIST); both together, or a bit xnu does not know, is EINVAL.
     * RENAME_SECLUDE 0x1, RENAME_NOFOLLOW_ANY 0x10 and RENAME_RESOLVE_BENEATH 0x20 are accepted and not applied, as before this row.
     * They were all dropped: a swap replaced the target (consumer secure-fs clone publication, ENOTEMPTY) and an exclusive rename replaced it. */
    if (fl & ~0x37u) return -22;
    if ((fl & 0x6) == 0x6) return -22;
    char a[4096], b[4096];
    long e = dx_hostpath(o, a, sizeof a); if (e) return e;
    e = dx_hostpath(n, b, sizeof b); if (e) return e;
    u32 lf = (fl & 0x2 ? 2u /* RENAME_EXCHANGE */ : 0) | (fl & 0x4 ? 1u /* RENAME_NOREPLACE */ : 0);
    if (!lf) return R(lsys4(L_renameat, ofd, a, nfd, b));
    return R(lsys5(L_renameat2, ofd, a, nfd, b, lf));
}

extern long dx_mac_syscall(u64 *a);

/* 12.INIX-693: extended attributes (getxattr(2) and friends, bsd/vfs/vfs_syscalls.c). A Darwin attribute NAME is kept in the host
 * file's user attribute "user.darwin.NAME", so every later Darwin process reads it back: `xattr -w com.apple.quarantine ...` then
 * spctl or syspolicyd. Arguments as xnu: getxattr(path|fd, name, value, size, position, options), setxattr(path|fd, name, value,
 * size, position, options), removexattr(path|fd, name, options), listxattr(path|fd, namebuf, size, options). XATTR_NOFOLLOW 1,
 * XATTR_CREATE 2, XATTR_REPLACE 4 (Linux XATTR_CREATE 1, XATTR_REPLACE 2). Linux ENODATA reads as ENOATTR (93). Where the host file
 * system takes no user attributes (EOPNOTSUPP), a get answers ENOATTR and a set is accepted and dropped, as before this row. */
#define DXATTR_PFX "user.darwin."
static long do_xattr(int n, u64 *a)
{
    int byfd = n == DS_fgetxattr || n == DS_fsetxattr || n == DS_fremovexattr || n == DS_flistxattr;
    int list = n == DS_listxattr || n == DS_flistxattr;
    int opt = (int)(list ? a[3] : n == DS_removexattr || n == DS_fremovexattr ? a[2] : a[5]);
    int nof = (opt & 1) != 0; char hp[4096]; long r;
    if (!byfd) { long e = dx_hostpath((const char *)a[0], hp, sizeof hp); if (e) return e; }
    if (list) {
        char raw[8192]; long len = byfd ? lsys3(L_flistxattr, a[0], raw, sizeof raw) : lsys3(nof ? L_llistxattr : L_listxattr, hp, raw, sizeof raw);
        if (len == -95) return 0;
        if (len < 0) return R(len);
        char *out = (char *)a[1]; u64 size = a[2], used = 0; size_t pl = sizeof DXATTR_PFX - 1;
        for (long i = 0; i < len; ) {
            size_t l = strlen(raw + i);
            if (l > pl && !memcmp(raw + i, DXATTR_PFX, pl)) {
                size_t nl = l - pl + 1;
                if (out && size) { if (used + nl > size) return -34; memcpy(out + used, raw + i + pl, nl); }
                used += nl;
            }
            i += (long)l + 1;
        }
        return (long)used;
    }
    const char *name = (const char *)a[1];
    if (!name || !*name) return -22;
    char ln[512]; if (strlen(name) > 127) return -63;
    dx_snprintf(ln, sizeof ln, DXATTR_PFX "%s", name);
    DX_TRACE(2, "dxrun: %s %s %s\n", n == DS_getxattr || n == DS_fgetxattr ? "getxattr" : n == DS_setxattr || n == DS_fsetxattr ? "setxattr" : "removexattr",
             byfd ? "(fd)" : hp, name);
    if (n == DS_getxattr || n == DS_fgetxattr) {
        r = byfd ? lsys4(L_fgetxattr, a[0], ln, a[2], a[3]) : lsys4(nof ? L_lgetxattr : L_getxattr, hp, ln, a[2], a[3]);
        if (r == -95) return -93;
        return R(r);
    }
    if (n == DS_setxattr || n == DS_fsetxattr) {
        int lf = (opt & 2 ? 1 : 0) | (opt & 4 ? 2 : 0);
        r = byfd ? lsys5(L_fsetxattr, a[0], ln, a[2], a[3], lf) : lsys5(nof ? L_lsetxattr : L_setxattr, hp, ln, a[2], a[3], lf);
        if (r == -95 || r == -1) return 0;
        return R(r);
    }
    r = byfd ? lsys2(L_fremovexattr, a[0], ln) : lsys2(nof ? L_lremovexattr : L_removexattr, hp, ln);
    if (r == -95) return -93;
    return R(r);
}

int dx_syslog_fd(int fd) { return fd >= 0 && fd < 64 && (syslog_fds >> fd & 1); }

/* ---- 10.INIX-705: AF_UNIX sockets made by socketpair ----
 * lldb talks to debugserver over a socketpair (Socket::CreatePair; debugserver --fd=N) with send/recv, SO_NOSIGPIPE and getpeername.
 * Only local (AF_UNIX) sockets are served, and only under DXRUN_TASKPORTS=1; any other socket (and every socket without the setting) keeps
 * the ENOSYS of "no network in the user-space layer". Flag and option
 * numbers follow XNU's bsd/sys/socket.h and Linux's include/uapi/asm-generic/socket.h, bits/socket.h. */
static int ux_sock(long fd)
{
    int dom = 0; u32 len = 4;
    return lsys5(L_getsockopt, fd, 1 /* SOL_SOCKET */, 39 /* SO_DOMAIN */, &dom, &len) == 0 && dom == 1;
}
static long msgflags_l(u64 f)
{
    long o = f & 7; /* OOB PEEK DONTROUTE */
    if (f & 0x8) o |= 0x80;      /* EOR */
    if (f & 0x10) o |= 0x20;     /* TRUNC */
    if (f & 0x20) o |= 0x8;      /* CTRUNC */
    if (f & 0x40) o |= 0x100;    /* WAITALL */
    if (f & 0x80) o |= 0x40;     /* DONTWAIT */
    return o | 0x4000;           /* NOSIGNAL: a Darwin peer that went away is EPIPE (SO_NOSIGPIPE or MSG_NOSIGNAL (0x80000) asked for it) */
}
static u64 nosigpipe_fds;   /* fds with SO_NOSIGPIPE set (fd < 64) */
/* Darwin SOL_SOCKET option -> Linux; 0: unknown */
static int sockopt_l(u64 o)
{
    switch (o) {
    case 0x1: return 1; case 0x4: return 2; case 0x8: return 9; case 0x10: return 5; case 0x20: return 6; case 0x100: return 10;
    case 0x200: return 15; case 0x1001: return 7; case 0x1002: return 8; case 0x1003: return 19; case 0x1004: return 18;
    case 0x1005: return 21; case 0x1006: return 20; case 0x1007: return 4; case 0x1008: return 3;
    }
    return 0;
}
/* a Linux sockaddr (u16 family) to Darwin's (u8 len, u8 family) in place; *lenp is the length */
static void sockaddr_d(u8 *sa, u32 len)
{
    if (!sa || len < 2) return;
    u16 fam = *(u16 *)sa;
    sa[0] = (u8)(len > 255 ? 255 : len); sa[1] = (u8)(fam == 10 ? 30 : fam);
}
static long ux_call(int n, u64 *a)
{
    switch (n) {
    case DS_sendto: case DS_sendto_nocancel:
        if (a[4]) return -22; /* an address on a connected local socket */
        return R(lsys6(L_sendto, a[0], a[1], a[2], msgflags_l(a[3]), 0, 0));
    case DS_recvfrom: case DS_recvfrom_nocancel: {
        long r = lsys6(L_recvfrom, a[0], a[1], a[2], msgflags_l(a[3]) & ~0x4000, 0, 0);
        if (r >= 0 && a[5]) *(u32 *)a[5] = 0; /* no address from a socketpair peer */
        return R(r);
    }
    case DS_getsockopt: case DS_setsockopt: {
        int set = n == DS_setsockopt, lev = (int)a[1]; u64 opt = a[2];
        if (lev == 0xffff) {
            if (opt == 0x1022) { /* SO_NOSIGPIPE: every send here is MSG_NOSIGNAL already */
                if (set) { if (a[0] < 64) { if (a[3] && *(int *)a[3]) nosigpipe_fds |= 1ull << a[0]; else nosigpipe_fds &= ~(1ull << a[0]); } return 0; }
                if (a[3] && a[4] && *(u32 *)a[4] >= 4) { *(int *)a[3] = a[0] < 64 && (nosigpipe_fds >> a[0] & 1); *(u32 *)a[4] = 4; }
                return 0;
            }
            int lo = sockopt_l(opt); if (!lo) return -42; /* ENOPROTOOPT */
            if (lo == 20 || lo == 21) { /* struct timeval: Darwin {long; int; pad} */
                i64 tv[2] = { 0, 0 };
                if (set) { if (!a[3] || a[4] < 12) return -22; tv[0] = *(i64 *)a[3]; tv[1] = *(i32 *)(a[3] + 8); return R(lsys5(L_setsockopt, a[0], 1, lo, tv, 16)); }
                u32 l = 16; long r = lsys5(L_getsockopt, a[0], 1, lo, tv, &l); if (r < 0) return R(r);
                if (a[3] && a[4] && *(u32 *)a[4] >= 16) { *(i64 *)a[3] = tv[0]; *(i64 *)(a[3] + 8) = (u32)tv[1]; *(u32 *)a[4] = 16; }
                return 0;
            }
            if (set) return R(lsys5(L_setsockopt, a[0], 1, lo, a[3], a[4]));
            return R(lsys5(L_getsockopt, a[0], 1, lo, a[3], a[4]));
        }
        return -42;
    }
    case DS_getsockname: case DS_getpeername: {
        u8 buf[128]; u32 l = sizeof buf;
        long r = lsys3(n == DS_getsockname ? L_getsockname : L_getpeername, a[0], buf, &l);
        if (r < 0) return R(r);
        u32 cap = a[2] ? *(u32 *)a[2] : 0, k = l < cap ? l : cap;
        sockaddr_d(buf, l);
        if (a[1]) memcpy((void *)a[1], buf, k);
        if (a[2]) *(u32 *)a[2] = l;
        return 0;
    }
    }
    return -78;
}

/* 10.INIX-926: iopolicysys(cmd, {scope, iotype, policy}). setiopolicy_np stores a policy and getiopolicy_np reads it back, as xnu does (cmd
 * IOPOL_CMD_GET 1, IOPOL_CMD_SET 2 of xnu sys/resource.h; scope 0 process, 1 thread, 2 Darwin background). NSFileCoordinator sets
 * IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES off for its thread and asserts that it reads OFF; with an answer of 0 that never wrote the policy
 * back it aborted (exit 133). A policy never set reads as IOPOL_DEFAULT (0). Thread scope is kept in the calling thread's struct (it goes with the
 * thread, so a recycled tid starts at the default and nothing fills up); process and background scope are one table per process. Types 0 to 31. */
static volatile int iopol_proc[3][32];
static long iopolicy(int cmd, int *p)
{
    if (!p) return -14; /* EFAULT */
    if (cmd != 1 && cmd != 2) return -22; /* EINVAL */
    int scope = p[0], type = p[1];
    if (scope < 0 || scope > 2 || type < 0 || type > 31) return -22;
    volatile int *slot = &iopol_proc[scope][type];
    if (scope == 1) {
        struct dx_thread *t = dx_cur_thread();
        if (t) slot = &t->iopol[type];
    }
    if (cmd == 2) *slot = p[2]; else p[2] = *slot;
    return 0;
}

static inline int bsd_is_net_syscall(int n, const u64 *a)
{
    extern int dx_net_has_route;
    switch (n) {
    case DS_socket: case DS_connect: case DS_connect_nocancel: case DS_connectx: case DS_disconnectx:
    case DS_bind: case DS_listen: case DS_accept: case DS_accept_nocancel:
    case DS_getsockname: case DS_getpeername:
    case DS_sendto: case DS_sendto_nocancel: case DS_recvfrom: case DS_recvfrom_nocancel:
    case DS_sendmsg: case DS_sendmsg_nocancel: case DS_recvmsg: case DS_recvmsg_nocancel:
    case DS_shutdown: case DS_setsockopt: case DS_getsockopt:
        return 1;
    case DS_ioctl:
        return (a[1] >> 16) == 0xc020 && ((a[1] >> 8) & 0xff) == 0x69 && a[2] != 0;
    case DS_write: case DS_write_nocancel:
        return __atomic_load_n(&dx_net_has_route, __ATOMIC_ACQUIRE) != 0;
    default:
        return 0;
    }
}

long dx_bsd(int n, u64 *a, u64 *ret1, struct dx_regs *r)
{
    if (bsd_is_net_syscall(n, a)) { /* 12.INIX-698: DXRUN_NET=1, sockets on the host's network (net.c); 10.INIX-757: without it, Internet sockets on loopback only */
        extern int dx_net(int n, u64 *a, u64 *ret1, long *rv);
        long rv; if (dx_net(n, a, ret1, &rv)) return rv;
    }
    switch (n) {
    case DS_exit:
        if (dx.patch_check) dx_fprintf(2, "dxrun: DXRUN_PATCH_CHECK: %lu bytes patched identically, %lu from the cache\n", dx.patch_checked, dx.patch_cached); /* 10.INIX-805, 873 */
        dx_tmp_cleanup(); /* 10.INIX-902 */
        lsys1(L_exit_group, a[0]); for (;;) ;
    case DS_read: case DS_read_nocancel: return R(wsys3(L_read, a[0], a[1], a[2]));
    case DS_write: case DS_write_nocancel:
        if (dx_net_nosig((int)a[0])) return R(wsys6(L_sendto, a[0], a[1], a[2], 0x4000 /* MSG_NOSIGNAL */, 0, 0));
        if (dx.trace && a[0] == 2 && dx.logfd != 2) lsys3(L_write, dx.logfd, a[1], a[2]); /* a helper's stderr may go nowhere a caller sees: keep it in the trace */
        return R(wsys3(L_write, a[0], a[1], a[2]));
    case DS_open: case DS_open_nocancel: return do_open(L_AT_FDCWD, (char *)a[0], (int)a[1], (int)a[2]);
    case DS_openat: case DS_openat_nocancel: return do_open(atfd((long)a[0]), (char *)a[1], (int)a[2], (int)a[3]);
    /* 10.INIX-694: open with a data-protection class (containermanagerd writes its container metadata so); Linux has no protection
     * classes, so the class and its flags are dropped: open_dprotected_np(path, flags, class, dpflags, mode), openat_dprotected_np(fd,
     * path, flags, class, dpflags, mode) */
    case DS_open_dprotected_np: return do_open(L_AT_FDCWD, (char *)a[0], (int)a[1], (int)a[4]);
    case DS_openat_dprotected_np: return do_open(atfd((long)a[0]), (char *)a[1], (int)a[2], (int)a[5]);
    case DS_close: case DS_close_nocancel: { fd_meta_clear((int)a[0]); dx_kq_close((int)a[0]); dx_net_close((int)a[0]); if (a[0] < 64) syslog_fds &= ~(1ull << a[0]); return R(lsys1(L_close, a[0])); }
    case DS_getpid: *ret1 = (u64)lsys0(L_getppid); return dx.host_pid;
    case DS_getppid: return lsys0(L_getppid);
    case DS_getuid: if (dx.as_root) { *ret1 = 0; return 0; } *ret1 = dx.host_euid; return dx.host_uid;
    case DS_geteuid: return dx.as_root ? 0 : dx.host_euid;
    case DS_getgid: *ret1 = dx.host_egid; return dx.host_gid;
    case DS_getegid: return dx.host_egid;
    case DS_getlogin: return -2;
    /* 10.INIX-666: BSD file flags (UF_HIDDEN, UF_DATAVAULT, ...), kept in an xattr (stat_flags above) */
    case DS_chflags: { char hp[4096]; int e = dx_hostpath((const char *)a[0], hp, sizeof hp); if (e) return R(e); return set_flags(hp, -1, 0, (u32)a[1]); }
    case DS_fchflags: return set_flags(0, (int)a[0], 0, (u32)a[1]);
    case DS_stat: case DS_stat64: return do_stat(L_AT_FDCWD, (char *)a[0], a[1], 0);
    case DS_lstat: case DS_lstat64: return do_stat(L_AT_FDCWD, (char *)a[0], a[1], L_AT_SYMLINK_NOFOLLOW);
    /* the *_extended forms also return the file's ACL (kauth_filesec); Linux files have none: size 0 */
    case DS_stat64_extended: case DS_lstat64_extended: {
        long rr = do_stat(L_AT_FDCWD, (char *)a[0], a[1], n == DS_lstat64_extended ? L_AT_SYMLINK_NOFOLLOW : 0);
        if (rr == 0 && a[3]) *(u64 *)a[3] = 0;
        return rr;
    }
    case DS_fstat64_extended: {
        long rr = do_fstat((int)a[0], a[1], 0);
        if (rr == 0 && a[3]) *(u64 *)a[3] = 0;
        return rr;
    }
    case DS_chmod_extended: case DS_fchmod_extended: { /* (path or fd, uid, gid, mode, xsecurity): only the mode; -1 means unchanged */
        int mode = (int)a[3];
        if (mode == -1) return 0;
        if (n == DS_fchmod_extended) return R(lsys2(L_fchmod, a[0], mode & 07777));
        char hp[4096]; long e = dx_hostpath((char *)a[0], hp, sizeof hp); if (e) return e;
        return R(lsys4(L_fchmodat, L_AT_FDCWD, hp, mode & 07777, 0));
    }
    case DS_fstat: case DS_fstat64: return do_fstat((int)a[0], a[1], 1);
    case DS_fstatat: case DS_fstatat64: return do_stat(atfd((long)a[0]), (char *)a[1], a[2], atflags((int)a[3]) & L_AT_SYMLINK_NOFOLLOW);
    case DS_access: { PATHARGF(0); return R(lsys4(L_faccessat, L_AT_FDCWD, hp0, a[1], 0)); }
    case DS_faccessat: {
        char hp[4096]; int d = atfd((long)a[0]);
        if (d == L_AT_FDCWD || ((char *)a[1])[0] == '/') { long e = dx_hostpath_follow((char *)a[1], hp, sizeof hp); if (e) return e; } else dx_strlcpy(hp, (char *)a[1], sizeof hp);
        return R(lsys4(L_faccessat, d, hp, a[2], 0));
    }
    case DS_mmap: return do_mmap(a);
    case DS_munmap: { u64 addr = a[0], sz = (a[1] + 0xfff) & ~0xffful; long rr = lsys2(L_munmap, addr, sz); if (!rr) dx_va_unmapped(addr, sz); return R(rr); }
    case DS_mprotect: { u64 addr = a[0], sz = ((addr & 0xfff) + a[1] + 0xfff) & ~0xffful; return R(lsys3(L_mprotect, addr & ~0xffful, sz, a[2] & 7)); }
    case DS_madvise: { int adv = (int)a[2]; /* MADV_DONTNEED 4, FREE 5, FREE_REUSABLE 7, ZERO 11 */
        int ladv = dx_madvise_linux_advice(adv);
        if (ladv) {
            long rr = lsys3(L_madvise, a[0], (a[1] + 0xfff) & ~0xffful, ladv);
            /* Darwin MADV_DONTNEED keeps page contents; fall back to no-op if MADV_COLD returns EINVAL. */
            if (ladv == DX_LINUX_MADV_COLD && rr == -22) return 0;
            return R(rr);
        }
        /* 14.INIX-814: MADV_ZERO zeroes the range (macOS 26 libmalloc zeroes reused memory with it and trusts it for calloc; CFBasicHash read stale
           words). xnu (vm_map_zero via madvise): ENOMEM for a range not mapped, EINVAL for one not writable (not checked against the xnu
           source here). Anonymous memory: MADV_DONTNEED on the whole host pages inside, memset on the edges; a file mapping: memset only. */
        if (adv == 11) {
            u64 s = a[0], n = a[1], e = s + n; unsigned char v;
            if (!n) return 0;
            if (e < s || lsys3(L_mincore, s & ~0xffful, 1, &v)) return -12;
            if (!(dx_va_prot(s) & PROT_WRITE)) return -22;
            u64 is = (s + 0xfff) & ~0xffful, ie = e & ~0xffful;
            if (dx_va_file(s) != 0 || is >= ie) { __builtin_memset((void *)s, 0, n); return 0; }
            __builtin_memset((void *)s, 0, is - s); __builtin_memset((void *)ie, 0, e - ie);
            return R(lsys3(L_madvise, is, ie - is, 4 /* DONTNEED */)); }
        return 0; }
    case DS_msync: case DS_msync_nocancel: return 0;
    /* 14.INIX-841: XNU's mincore: ADDR rounded down and ADDR+LEN up to the 16 KB Darwin page, one byte per page, no error for a page
       not mapped (Mac record). MINCORE_INCORE 1 from the host's mincore; MINCORE_ANONYMOUS 0x80 when no file is mapped there (a page not
       mapped included, as on the Mac). MINCORE_REFERENCED 2 and MODIFIED 4 stay clear: Linux keeps no such state that a process reads
       without root (pagemap's soft-dirty is set for every page of a new mapping). Apple's libsqlite3 checks every pointer of a tokenizer module that fts3_tokenizer() registers with it
       and traps (brk) on a failure: SpringBoard, in InternationalTextSearch's ITSRegisterSQLiteICUTokenizer. Linux pages are 4 KB: a
       Darwin page is resident when one of its host pages is. */
    case DS_mincore: {
        u64 s = a[0] & ~0x3ffful, e = a[0] + a[1];
        if (e < a[0]) return -22;
        e = (e + 0x3fff) & ~0x3ffful;
        for (u64 p = s; p < e; p += 0x4000) {
            unsigned char hv[4]; int in = 0;
            if (lsys3(L_mincore, p, 0x4000, hv) == 0) in = (hv[0] | hv[1] | hv[2] | hv[3]) & 1;
            else for (int i = 0; i < 4; i++) if (lsys3(L_mincore, p + i * 0x1000ul, 0x1000, hv) == 0) in |= hv[0] & 1;
            if (dx_va_file(p) == 0) in |= 0x80;
            ((unsigned char *)a[2])[(p - s) >> 14] = (unsigned char)in;
        }
        return 0; }
    case DS_lseek: {
        int whence = dx_lseek_whence((int)a[2]);
        if (whence < 0) return -22; /* EINVAL */
        return R(lsys3(L_lseek, a[0], a[1], whence));
    }
    case DS_pread: case DS_pread_nocancel: return R(lsys4(L_pread64, a[0], a[1], a[2], a[3]));
    case DS_pwrite: case DS_pwrite_nocancel: return R(lsys4(L_pwrite64, a[0], a[1], a[2], a[3]));
    case DS_readv: case DS_readv_nocancel: return R(wsys3(L_readv, a[0], a[1], a[2]));
    case DS_writev: case DS_writev_nocancel:
        if (dx_net_nosig((int)a[0])) { struct { void *n; long nl; void *iov; u64 iovlen; void *c; u64 cl; int f; } m = { 0, 0, (void *)a[1], a[2], 0, 0, 0 }; return R(wsys3(L_sendmsg, a[0], &m, 0x4000)); }
        if (dx.trace && a[0] == 2 && dx.logfd != 2) lsys3(L_writev, dx.logfd, a[1], a[2]);
        return R(wsys3(L_writev, a[0], a[1], a[2]));
    case DS_fcntl: case DS_fcntl_nocancel: return do_fcntl(a);
    case DS_ioctl: return do_ioctl(a);
    /* 10.INIX-757: a copy of a kqueue descriptor names the same kqueue (dx_kq_dup); a descriptor replaced by dup2 is closed first */
    case DS_dup: { long rr = lsys1(L_dup, a[0]); if (rr >= 0) { dx_kq_dup((int)a[0], (int)rr); fd_meta_dup((int)a[0], (int)rr); } return R(rr); }
    case DS_dup2: {
        if (a[0] == a[1]) { long rr = lsys3(L_fcntl, a[0], 1, 0); return rr < 0 ? -9 : (long)a[1]; }
        if (lsys3(L_fcntl, a[0], 1, 0) < 0) return -9;
        fd_meta_clear((int)a[1]); dx_kq_close((int)a[1]); dx_net_close((int)a[1]);
        long rr = lsys3(L_dup3, a[0], a[1], 0); if (rr >= 0) { dx_kq_dup((int)a[0], (int)rr); fd_meta_dup((int)a[0], (int)rr); } return R(rr);
    }
    case DS_pipe: { int p[2]; long rr = lsys2(L_pipe2, p, 0); if (rr < 0) return -dx_errno(rr); fd_meta_clear(p[0]); fd_meta_clear(p[1]); *ret1 = (u64)p[1]; return p[0]; }
    case DS_getdirentries64: return do_getdirentries(a);
    case DS_ftruncate: return R(lsys2(L_ftruncate, a[0], a[1]));
    case DS_truncate: { PATHARG(0); return R(lsys2(L_truncate, hp0, a[1])); }
    case DS_fsync: case DS_fsync_nocancel: return R(lsys1(L_fsync, a[0]));
    case DS_fdatasync: return R(lsys1(L_fdatasync, a[0]));
    case DS_unlink: { PATHARG(0); return R(lsys3(L_unlinkat, L_AT_FDCWD, hp0, 0)); }
    case DS_unlinkat: {
        char hp[4096]; int d = atfd((long)a[0]);
        if (d == L_AT_FDCWD || ((char *)a[1])[0] == '/') { long e = dx_hostpath((char *)a[1], hp, sizeof hp); if (e) return e; } else dx_strlcpy(hp, (char *)a[1], sizeof hp);
        return R(lsys3(L_unlinkat, d, hp, atflags((int)a[2]) & L_AT_REMOVEDIR));
    }
    case DS_rmdir: { PATHARG(0); return R(lsys3(L_unlinkat, L_AT_FDCWD, hp0, L_AT_REMOVEDIR)); }
    case DS_mkdir: { PATHARG(0); return R(lsys3(L_mkdirat, L_AT_FDCWD, hp0, a[1])); }
    case DS_mkdirat: {
        char hp[4096]; int d = atfd((long)a[0]);
        if (d == L_AT_FDCWD || ((char *)a[1])[0] == '/') { long e = dx_hostpath((char *)a[1], hp, sizeof hp); if (e) return e; } else dx_strlcpy(hp, (char *)a[1], sizeof hp);
        return R(lsys3(L_mkdirat, d, hp, a[2]));
    }
    case DS_rename: return do_rename(L_AT_FDCWD, (char *)a[0], L_AT_FDCWD, (char *)a[1], 0);
    case DS_renameat: return do_rename(atfd((long)a[0]), (char *)a[1], atfd((long)a[2]), (char *)a[3], 0);
    case DS_renameatx_np: return do_rename(atfd((long)a[0]), (char *)a[1], atfd((long)a[2]), (char *)a[3], (u32)a[4]);
    case DS_link: { PATHARG(0); PATHARG(1); return R(lsys5(L_linkat, L_AT_FDCWD, hp0, L_AT_FDCWD, hp1, 0)); }
    case DS_linkat: { /* 10.INIX-776: Rust's fs::hard_link calls linkat(AT_FDCWD, ..., 0); AT_SYMLINK_FOLLOW (0x40) is the one flag */
        char h1[4096], h2[4096]; int d1 = atfd((long)a[0]), d2 = atfd((long)a[2]);
        if (d1 == L_AT_FDCWD || ((char *)a[1])[0] == '/') { long e = dx_hostpath((char *)a[1], h1, sizeof h1); if (e) return e; } else dx_strlcpy(h1, (char *)a[1], sizeof h1);
        if (d2 == L_AT_FDCWD || ((char *)a[3])[0] == '/') { long e = dx_hostpath((char *)a[3], h2, sizeof h2); if (e) return e; } else dx_strlcpy(h2, (char *)a[3], sizeof h2);
        if ((int)a[4] & ~0x40) return -22;
        return R(lsys5(L_linkat, d1, h1, d2, h2, atflags((int)a[4]) & L_AT_SYMLINK_FOLLOW));
    }
    case DS_symlink: { PATHARG(1); return R(lsys3(L_symlinkat, a[0], L_AT_FDCWD, hp1)); }
    case DS_symlinkat: { /* 10.INIX-786: symlinkat(target, fd, path), as symlink: the target is stored as given (consumer secure-fs copies a link so) */
        char hp[4096]; int d = atfd((long)a[1]);
        if (d == L_AT_FDCWD || ((char *)a[2])[0] == '/') { long e = dx_hostpath((char *)a[2], hp, sizeof hp); if (e) return e; } else dx_strlcpy(hp, (char *)a[2], sizeof hp);
        return R(lsys3(L_symlinkat, a[0], d, hp));
    }
    case DS_readlink: { PATHARG(0); return R(lsys4(L_readlinkat, L_AT_FDCWD, hp0, a[1], a[2])); }
    case DS_readlinkat: {
        char hp[4096]; int d = atfd((long)a[0]);
        if (d == L_AT_FDCWD || ((char *)a[1])[0] == '/') { long e = dx_hostpath((char *)a[1], hp, sizeof hp); if (e) return e; } else dx_strlcpy(hp, (char *)a[1], sizeof hp);
        return R(lsys4(L_readlinkat, d, hp, a[2], a[3]));
    }
    case DS_chdir: { PATHARGF(0); return R(lsys1(L_chdir, hp0)); }
    case DS_fchdir: return R(lsys1(L_fchdir, a[0]));
    case DS___pthread_chdir: { PATHARGF(0); return R(lsys1(L_chdir, hp0)); }
    case DS___pthread_fchdir: return R(lsys1(L_fchdir, a[0]));
    case DS_chmod: { PATHARG(0); return R(lsys3(L_fchmodat, L_AT_FDCWD, hp0, a[1])); }
    case DS_fchmod: return R(lsys2(L_fchmod, a[0], a[1]));
    case DS_chown: { PATHARG(0); return R(lsys5(L_fchownat, L_AT_FDCWD, hp0, a[1], a[2], 0)); }
    case DS_fchown: return R(lsys3(L_fchown, a[0], a[1], a[2]));
    /* 10.INIX-730: ditto (copying an app off an attached volume, as oracle730.sh does) sets each copy's owner with lchown and its dates
     * with setattrlist, and gives up on the file when either answers ENOSYS */
    case DS_lchown: { PATHARG(0); return R(lsys5(L_fchownat, L_AT_FDCWD, hp0, a[1], a[2], 0x100 /* AT_SYMLINK_NOFOLLOW */)); }
    case DS_setattrlist: return do_setattrlist(0, L_AT_FDCWD, (const char *)a[0], (const u32 *)a[1], (const u8 *)a[2], a[3], a[4]);
    case DS_fsetattrlist: return do_setattrlist(1, (int)a[0], NULL, (const u32 *)a[1], (const u8 *)a[2], a[3], a[4]);
    case DS_setattrlistat: return do_setattrlist(0, atfd((long)a[0]), (const char *)a[1], (const u32 *)a[2], (const u8 *)a[3], a[4], a[5]);
    case DS_umask: return lsys1(L_umask, a[0]);
    case DS_utimes: case DS_futimes: {
        struct l_timespec ts[2]; u64 *tv = (u64 *)a[1];
        if (tv) { ts[0].tv_sec = (i64)tv[0]; ts[0].tv_nsec = (i64)(*(i32 *)&tv[1]) * 1000; ts[1].tv_sec = (i64)tv[2]; ts[1].tv_nsec = (i64)(*(i32 *)&tv[3]) * 1000; }
        if (n == DS_futimes) return R(lsys4(L_utimensat, a[0], 0, tv ? ts : NULL, 0));
        PATHARGF(0); return R(lsys4(L_utimensat, L_AT_FDCWD, hp0, tv ? ts : NULL, 0));
    }
    case DS_gettimeofday: {
        struct l_timespec ts;
        u64 tick = dx_mach_absolute_time();
        lsys2(L_clock_gettime, 0, &ts);
        dx_commpage_refresh_tod(&ts, tick);
        if (a[0]) { ((i64 *)a[0])[0] = ts.tv_sec; ((i32 *)a[0])[2] = (i32)(ts.tv_nsec / 1000); }
        if (a[1]) memset((void *)a[1], 0, 8);
        if (a[2]) *(u64 *)a[2] = tick;
        return 0;
    }
    case DS_getrusage: { u8 lb[144]; long rr = lsys2(L_getrusage, a[0], lb); if (rr < 0) return -dx_errno(rr); dx_rusage_linux_to_darwin(lb); memcpy((void *)a[1], lb, 144); return 0; }
    case DS_getrlimit: return do_rlimit(a, 0);
    case DS_setrlimit: return do_rlimit(a, 1);
    case DS_sysctl: return dx_sysctl(a);
    case DS_sysctlbyname: return dx_sysctlbyname(a);
    case DS_issetugid: return 0;
    case DS_getentropy: dx_random((void *)a[0], a[1]); return 0;
    case DS_thread_selfid: { struct dx_thread *t = dx_self(); if (t && t->tid) return t->tid; return lsys0(L_gettid); }
    case DS_gethostuuid: { /* 10.INIX-758: the platform UUID, the bytes of IOPlatformUUID as on the Mac (Mac run 43564273866) */
        extern const char *dx_platform_uuid(void);
        const char *u = dx_platform_uuid(); u8 *o = (u8 *)a[0];
        for (int k = 0; k < 16; k++) {
            while (*u == '-') u++;
            int h = 0;
            for (int j = 0; j < 2; j++, u++) h = h * 16 + (*u >= 'A' ? *u - 'A' + 10 : *u - '0');
            o[k] = (u8)h;
        }
        return 0;
    }
    case DS_sigaction: return dx_sigaction(a);
    case DS_sigpending: return dx_sigpending(a[0]);
    case DS___sigwait: case DS___sigwait_nocancel: return dx_sigwait(a[0], a[1]);
    case DS_sigprocmask: case DS___pthread_sigmask:
        return r && r->uc ? dx_sigprocmask_frame(&r->uc->uc_sigmask, (int)a[0], a[1], a[2]) : dx_sigprocmask((int)a[0], a[1], a[2]);
    case DS_sigsuspend: case DS_sigsuspend_nocancel: { /* 10.INIX-670: dispatch_main's signal thread waits here for good */
        u32 m = (u32)a[0], old = 0; dx_sigprocmask(3 /* SIG_SETMASK */, (u64)&m, (u64)&old);
        lsys5(L_ppoll, 0, 0, 0, 0, 8);
        dx_sigprocmask(3, (u64)&old, 0);
        return -4; /* EINTR, as sigsuspend always returns */ }
    case DS_sigreturn: return dx_sigreturn(a, r);
    case DS_sigaltstack: return dx_sigaltstack(a, r);
    case DS_mlock: case DS_munlock: return 0; /* 10.INIX-831: memory is never paged out under dxrun; Go's runtime mlocks each signal stack page (Mac: 0) */
    case DS_kill: {
        int s = dx_sig_to_linux((int)a[1]);
        if (a[1] && !s) return 0;
        return R(lsys2(L_kill, a[0], s));
    }
    case DS___pthread_kill: {
        extern int dx_port_tid(u32 port);
        int tid = dx_port_tid((u32)a[0]), s = dx_sig_to_linux((int)a[1]);
        if (!tid) return -3;
        if (dx_tid_is_wq(tid)) return -45; /* 10.INIX-831: ENOTSUP, XNU refuses a workqueue thread (Mac run 43605150819) */
        if (a[1] && !s) return 0;
        return R(lsys3(L_tgkill, dx.host_pid, tid, s));
    }
    /* 10.INIX-751: thread cancellation as XNU answers it (bsd/kern/kern_sig.c, __pthread_markcancel and __pthread_canceled). libsystem_kernel's
     * cancellable wrappers (pause, read, nanosleep, ...) ask __pthread_canceled(0) after an EINTR and call pthread_exit when it returns 0, so
     * it must say 0 only for a thread that pthread_cancel marked (UT_CANCEL) and that has cancellation enabled, and EINVAL otherwise. It used
     * to return 0 always: a signal handler that interrupted pause() ended the thread (a launchd job's SIGTERM handler never finished). */
    case DS___pthread_markcancel: {
        extern int dx_port_tid(u32 port);
        int tid = dx_port_tid((u32)a[0]);
        if (!tid) return -3;
        extern struct dx_thread *dx_thread_of_tid(int tid);
        struct dx_thread *t = dx_thread_of_tid(tid);
        if (t && !(t->cancel & 4)) t->cancel |= 1;
        return 0;
    }
    case DS___pthread_canceled: {
        struct dx_thread *t = dx_self();
        if (!t) return -22;
        if (a[0] == 1) { t->cancel &= ~4; return 0; }
        if (a[0] == 2) { t->cancel |= 4; return 0; }
        if ((t->cancel & 7) == 1) { t->cancel = (t->cancel & ~1) | 2; return 0; }
        return -22;
    }
    case DS___disable_threadsignal: return 0;
    /* 10.INIX-850: pid_suspend and pid_resume (xnu task_pidsuspend, task_pidresume): the target's suspend state, through its dxrun
     * (ctl.c); no host signal. Errors as on the Mac (tests/pid_resume.rs, scripts/darwinuser/pidresume850_mac.sh): pid 0 and a process
     * that is not dxrun's (pid 1) EPERM, no such process ESRCH. */
    case DS_pid_suspend: case DS_pid_resume: {
        /* 14.INIX-914: pid_suspend works (ctl.c), except under DXRUN_PIDSUSPEND=0, where it answers ENOSYS as before 10.INIX-850. runningboardd
         * pid_suspends an app that holds no FrontBoard assertion. Where SpringBoard runs, the app holds one (14.INIX-809, the sb865 lane:
         * visibility endowment). A device with no SpringBoard (sim-launch without --springboard, the rbs738 lane) has none, so a working
         * pid_suspend held RBSProbe and the lane lost all 26 of its probe lines (PR #938's sample consumer run 44130424045): sim-launch
         * gives such a device DXRUN_PIDSUSPEND=0. pid_resume is unchanged: with no pid_suspend it answers EPERM, as the Mac does for a
         * spawn hold or a process that is not suspended. */
        /* the lines `dxrun: pid_suspend(PID) -> ...` and `dxrun: pid_resume(PID) -> ...` go to the log at DXRUN_TRACE=1 or DXRUN_TRACE_PIDSUSPEND=1 (the
         * sb865 lane reads them: scripts/darwinuser/sb865_linux.sh) */
        int pstrace = dx.trace >= 1 || dx.trace_pidsuspend;
        if (n == DS_pid_suspend && dx.nopidsuspend) { if (pstrace) dx_fprintf(dx.logfd, "dxrun: pid_suspend(%d) -> ENOSYS (DXRUN_PIDSUSPEND=0)\n", (int)a[0]); return -78; }
        int pid = (int)a[0];
        struct dx_pstat st;
        if (pid == 0) return -1;
        if (pid < 0 || dx_procstat(pid, &st) || st.zombie) return -3; /* ESRCH */
        extern int dx_ctl_ask(int pid, u8 req, int *count);
        int c = 0, e = dx_ctl_ask(pid, n == DS_pid_suspend ? 'S' : 'R', &c);
        if (pstrace) dx_fprintf(dx.logfd, "dxrun: %s(%d) -> errno %d, count %d\n", n == DS_pid_suspend ? "pid_suspend" : "pid_resume", pid, e, c);
        return e < 0 ? -1 : -e;
    }
    case DS___semwait_signal: case DS___semwait_signal_nocancel: {
        /* __semwait_signal(cond, mutex, timeout, relative, tv_sec, tv_nsec): used by nanosleep */
        extern long dx_mach(int n, u64 *a, struct dx_regs *r);
        if (a[1]) { u64 x[8] = { a[1] }; dx_mach(33, x, NULL); }
        if ((u32)a[0]) {
            u64 x[8] = { a[0], a[4], a[5] };
            long kr = a[2] ? dx_mach(38, x, NULL) : dx_mach(36, x, NULL);
            return kr == 49 ? -60 : 0;
        }
        struct l_timespec ts = { (i64)a[4], (i64)(u32)a[5] };
        long rr = lsys2(L_nanosleep, &ts, 0);
        return rr == -4 ? -4 : -60; /* ETIMEDOUT: slept the full time */
    }
    case DS_csops: case DS_csops_audittoken: return do_csops(a);
    case DS_proc_info: return do_proc_info(a, ret1);
    case DS_proc_info_extended_id: return do_proc_info_extended_id(a, ret1);
    case DS___mac_syscall: return dx_mac_syscall(a);
    case DS_shared_region_check_np: return -22;
    case DS_shared_region_map_and_slide_2_np: return -22;
    case DS_kdebug_trace: case DS_kdebug_trace64: case DS_kdebug_trace_string: case DS_kdebug_typefilter: return n == DS_kdebug_typefilter ? -2 : 0;
    case DS_bsdthread_register: return dx_bsdthread_register(a, ret1);
    case DS_bsdthread_create: return dx_bsdthread_create(a, ret1, r && r->uc ? r->uc->uc_sigmask : 0);
    case DS_bsdthread_terminate: return dx_bsdthread_terminate(a);
    case DS_bsdthread_ctl: return dx_bsdthread_ctl(a, ret1);
    case DS_workq_open: return dx_workq_open();
    case DS_workq_kernreturn: return dx_workq_kernreturn(a, ret1, r);
    case DS_kqueue: return dx_kqueue(ret1);
    case DS_kevent_id: return dx_kevent_id(a);
    case DS_kqueue_workloop_ctl: return dx_kqueue_workloop_ctl(a); /* 10.INIX-790 */
    case DS_kevent: case DS_kevent64: case DS_kevent_qos: return dx_kevent(n, a, ret1, r);
    case DS_psynch_mutexwait: case DS_psynch_mutexdrop: case DS_psynch_cvbroad: case DS_psynch_cvsignal: case DS_psynch_cvwait: case DS_psynch_cvclrprepost: {
        extern long dx_psynch(int nr, u64 *a);
        return dx_psynch(n, a);
    }
    case DS_psynch_rw_rdlock: case DS_psynch_rw_wrlock: case DS_psynch_rw_unlock: {
        extern long dx_psynch_rw(int nr, u64 *a);
        return dx_psynch_rw(n, a);
    }
    case DS_ulock_wait: return dx_ulock_wait(a, ret1, 0);
    case DS_ulock_wait2: return dx_ulock_wait(a, ret1, 1);
    case DS_ulock_wake: return dx_ulock_wake(a, ret1);
    case DS_getattrlist: case DS_fgetattrlist: case DS_getattrlistat: return dx_getattrlist(n, a);
    case DS_getattrlistbulk: return dx_getattrlistbulk(a);
    case DS_statfs: case DS_statfs64: { PATHARGF(0); struct l_stat s; long rr = lsys4(L_newfstatat, L_AT_FDCWD, hp0, &s, 0); if (rr < 0) return -dx_errno(rr); put_statfs_of((u8 *)a[1], hp0); return 0; }
    case DS_fstatfs: case DS_fstatfs64: { char fp[4096]; put_statfs_of((u8 *)a[1], fd_hostpath(a[0], fp, sizeof fp)); return 0; }
    case DS_getfsstat: case DS_getfsstat64: { if (a[0]) put_statfs(0, (u8 *)a[0], "/"); return 1; }
    case DS_pathconf: case DS_fpathconf: return dx_pathconf_val((int)a[1]);
    case DS_getxattr: case DS_fgetxattr: case DS_listxattr: case DS_flistxattr:
    case DS_setxattr: case DS_fsetxattr: case DS_removexattr: case DS_fremovexattr: return do_xattr(n, a);
    case DS_fsgetpath: return do_fsgetpath(a);
    case DS_select: case DS_select_nocancel: {
        struct l_timespec ts, *tsp = NULL; u64 *tv = (u64 *)a[4];
        if (tv) { ts.tv_sec = (i64)tv[0]; ts.tv_nsec = (i64)(*(i32 *)&tv[1]) * 1000; tsp = &ts; }
        return R(wsys6(L_pselect6, a[0], a[1], a[2], a[3], tsp, 0));
    }
    case DS_poll: case DS_poll_nocancel: {
        struct l_timespec ts, *tsp = NULL; int ms = (int)a[2];
        if (ms >= 0) { ts.tv_sec = ms / 1000; ts.tv_nsec = (ms % 1000) * 1000000l; tsp = &ts; }
        return R(wsys5(L_ppoll, a[0], a[1], tsp, 0, 8));
    }
    case DS_ptrace: { /* 10.INIX-705: the processes this dxrun holds a task port of (DXRUN_TASKPORTS) */
        extern long dx_dbg_ptrace(int req, int pid, u64 addr, int data);
        if (!dx.taskports) goto unimplemented; /* the default stays */
        long rr = dx_dbg_ptrace((int)a[0], (int)a[1], a[2], (int)a[3]);
        return rr < 0 ? rr : 0;
    }
    case DS_wait4: case DS_wait4_nocancel: {
        if (dx.taskports && (i32)a[0] > 0) {
            extern int dx_dbg_wait(int pid, int opts, int *st, long *ret);
            int st = 0; long rr = 0;
            if (dx_dbg_wait((i32)a[0], (int)a[2], &st, &rr)) { if (rr > 0 && a[1]) *(int *)a[1] = st; return rr; }
        }
        int st = 0; long rr = wsys4(L_wait4, (i32)a[0], &st, a[2] & 3 ? (a[2] & 1 ? 1 : 0) | (a[2] & 2 ? 2 : 0) : 0, 0);
        if (rr < 0) return -dx_errno(rr);
        if (a[1]) *(int *)a[1] = rr > 0 ? wstatus_l2d(st) : st;
        return rr;
    }
    case DS_waitid: case DS_waitid_nocancel: { /* 10.INIX-777: waitid(idtype, id, siginfo_t *, options); a consumer's hil polls a step with
                                                * WEXITED|WNOHANG|WNOWAIT and took ENOSYS for "it has ended" */
        int o = (int)a[3], lo = 0;
        if (o & 0x01) lo |= 1;                    /* WNOHANG */
        if (o & 0x0a) lo |= 2;                    /* WUNTRACED, WSTOPPED */
        if (o & 0x04) lo |= 4;                    /* WEXITED */
        if (o & 0x10) lo |= 8;                    /* WCONTINUED */
        if (o & 0x20) lo |= 0x01000000;           /* WNOWAIT */
        u8 li[128]; memset(li, 0, sizeof li);
        long rr = lsys5(L_waitid, a[0], a[1], li, lo, 0); /* P_ALL 0, P_PID 1, P_PGID 2 on both */
        if (rr < 0) return -dx_errno(rr);
        i32 *l = (i32 *)li;
        if (a[2] && (l[0] || l[4])) {           /* nothing waitable under WNOHANG: xnu leaves the caller's siginfo as it was */
            u8 *d = (u8 *)a[2]; memset(d, 0, 104);
            i32 code = l[2], status = l[6];
            if (code == 2 || code == 3 || code == 5 || code == 4) status = dx_sig_from_linux(status); /* CLD_KILLED, DUMPED, STOPPED, TRAPPED */
            ((i32 *)d)[0] = dx_sig_from_linux(l[0]); ((i32 *)d)[1] = l[1]; ((i32 *)d)[2] = code;
            ((i32 *)d)[3] = l[4]; ((u32 *)d)[4] = (u32)l[5]; ((i32 *)d)[5] = status;
        }
        return 0;
    }
    case DS_fork: { long rr = dx_fork(ret1); return rr; }
    case DS_vfork: { long rr = dx_fork(ret1); return rr; }
    case DS_execve: case DS___mac_execve: return dx_execve((const char *)a[0], a[1], a[2]);
    case DS_posix_spawn: return dx_posix_spawn(a, ret1);
    case DS_socket: {
        int dom = (int)a[0], ty = (int)a[1];
        if (dom == 30) dom = 10;
        return R(lsys3(L_socket, dom, ty, a[2]));
    }
    case DS_socketpair: { return R(lsys4(L_socketpair, a[0], a[1], a[2], a[3])); }
    case DS_shutdown: return R(lsys2(L_shutdown, a[0], a[1]));
    case DS_connect: case DS_connect_nocancel:
        if (a[1] && a[2] > 2 && ((const unsigned char *)a[1])[1] == 1)   /* AF_UNIX: name the peer in the trace */
            { char nm[106] = {0}; long n = (long)a[2] - 2; if (n > 104) n = 104;
              for (long i = 0; i < n; i++) nm[i] = ((const char *)a[1])[2 + i];
              DX_TRACE(1, "    connect unix %s\n", nm);
              /* 10.INIX-670: libc's syslog(3) path, taken when logd is absent: accept it so the line reaches the trace */
              if (dx.trace && !strcmp(nm, "/var/run/syslog") && a[0] < 64) { syslog_fds |= 1ull << a[0]; return 0; } }
        return -38 - 40; /* ENOSYS: no network in the user-space layer yet */
    case DS_sendto: case DS_sendto_nocancel:
        if (a[0] < 64 && (syslog_fds >> a[0] & 1)) {
            char t[4097]; u32 n = a[2] > 4000 ? 4000 : (u32)a[2]; const char *m = (const char *)a[1];
            for (u32 i = 0; i < n; i++) t[i] = m[i] >= 32 && m[i] < 127 ? m[i] : '.';
            t[n] = 0; dx_fprintf(dx.logfd, "dxrun: syslog (%lu bytes): %s\n", a[2], t); return (long)a[2]; }
        if (dx.taskports && ux_sock((long)a[0])) return ux_call(n, a); /* 10.INIX-705: AF_UNIX only, under DXRUN_TASKPORTS */
        /* 10.INIX-750: a connected socketpair sends as on a Mac. A child's stdio from libuv (node's spawn) is one: Bun writes
         * process.stdout and process.stderr with sendto, and that output was lost. Only send and receive: the other socket calls keep their answers */
        if (dx_pair_fd((long)a[0])) { DX_TRACE(1, "    socketpair send served (10.INIX-750)\n"); return ux_call(n, a); }
        return -38 - 40;
    case DS_recvfrom: case DS_recvfrom_nocancel:
        if (dx.taskports && ux_sock((long)a[0])) return ux_call(n, a); /* 10.INIX-705: AF_UNIX only, under DXRUN_TASKPORTS */
        if (dx_pair_fd((long)a[0])) { DX_TRACE(1, "    socketpair recv served (10.INIX-750)\n"); return ux_call(n, a); } /* as sendto above */
        return -38 - 40;
    case DS_sendmsg: case DS_sendmsg_nocancel: case DS_recvmsg: case DS_recvmsg_nocancel:
        if (dx.taskports && ux_sock((long)a[0])) return -78; /* 10.INIX-705's path: unchanged */
        if (dx_pair_fd((long)a[0])) { DX_TRACE(1, "    socketpair msg served (10.INIX-833)\n"); return dx_pair_msg(n, a); }
        return -38 - 40; /* ENOSYS: no network in the user-space layer yet */
    case DS_getsockopt: case DS_setsockopt: case DS_getsockname: case DS_getpeername:
        if (dx.taskports && ux_sock((long)a[0])) return ux_call(n, a); /* 10.INIX-705: AF_UNIX only, under DXRUN_TASKPORTS */
        /* 10.INIX-750: libuv's uv__stream_open sets SO_OOBINLINE on a spawned child's stdio socketpair and fails the spawn (node's
         * spawnSync: ENOSYS) on any error but ENOTSOCK and EINVAL; XNU accepts the option. The two names of a pair: net.c dx_pair_name (mo-4zvmmv) */
        if (dx_pair_fd((long)a[0])) return n == DS_getsockopt || n == DS_setsockopt ? ux_call(n, a) : dx_pair_name(n, a);
        { /* 10.INIX-750: a descriptor that is not a socket (pipe, file, tty): EBADF or ENOTSOCK, as on the Mac (tests/sockopt_not_socket.rs).
           * libuv sets SO_OOBINLINE on node's piped stdout and accepts ENOTSOCK */
            struct l_stat st;
            long r = lsys2(L_fstat, (long)a[0], &st);
            if (r < 0) return -9; /* EBADF */
            if ((st.st_mode & 0170000) != 0140000) return -38; /* ENOTSOCK */
        }
        return -38 - 40; /* ENOSYS: no network in the user-space layer yet */
    case DS_bind: case DS_listen: case DS_accept: case DS_accept_nocancel:
        return -38 - 40; /* ENOSYS: no network in the user-space layer yet */
    case DS_getpriority: return 0;
    case DS_setpriority: return 0;
    case DS_iopolicysys: return iopolicy((int)a[0], (int *)a[1]);
    case DS_process_policy: return 0;
    case DS_proc_rlimit_control: return 0;
    case DS_memorystatus_control: return 0;
    case DS_ledger: return -78;
    /* 10.INIX-708: gettid (pthread_getugid_np) is ESRCH for a thread that never called settid (xnu bsd/kern/kern_prot.c gettid: no
     * UT_SETUID). Answering 0 without writing the ids gave the caller uid 0: CarbonCore then asked coreservicesd for uid 0's session
     * universe (requestedUID=0 in 10054; the Mac's client sends its own uid, 501) and coreservicesd refused it. The default from
     * 10.INIX-711 (it was DXRUN_TASKTOKENS only); the regression lanes keep their committed counts with it. */
    case DS_gettid: return -3;
    case DS_getgroups: { if (!a[0]) return 1; *(u32 *)a[1] = (u32)lsys0(L_getgid); return 1; }
    case DS_setgroups: case DS_initgroups: return 0;
    case DS_getpgid: return R(lsys1(L_getpgid, a[0]));
    case DS_getpgrp: return R(lsys1(L_getpgid, 0));
    case DS_setpgid: return R(lsys2(L_setpgid, a[0], a[1]));
    case DS_getsid: return R(lsys1(L_getsid, a[0]));
    case DS_setsid: return R(lsys0(L_setsid));
    case DS_getdtablesize: return 10240;
    case DS_flock: { int op = (int)a[1]; return R(wsys2(L_flock, a[0], op)); }
    case DS_sync: return 0;
    case DS_necp_open: return dx_necp_open(a);
    case DS_necp_client_action: return dx_necp_client_action(a);
    case DS_necp_session_open: return -78;
    case DS_mach_eventlink_signal: return (long)dx_mach_eventlink_signal((u32)a[0], a[1]);
    case DS_mach_eventlink_wait_until: return (long)dx_mach_eventlink_wait_until((u32)a[0], a[1], a[2], (u32)a[3], (u32)a[4]);
    case DS_mach_eventlink_signal_wait_until: return (long)dx_mach_eventlink_signal_wait_until((u32)a[0], a[1], a[2], a[3], (u32)a[4], (u32)a[5]);
    case DS_guarded_open_np: DX_TRACE(1, "    guarded_open flags 0x%lx mode 0%lo\n", a[3], a[4]); return do_open(L_AT_FDCWD, (char *)a[0], (int)a[3], (int)a[4]);
    case DS_guarded_close_np: fd_meta_clear((int)a[0]); dx_kq_close((int)a[0]); dx_net_close((int)a[0]); return R(lsys1(L_close, a[0])); /* 10.INIX-932: also the network marks of the fd */
    case DS_guarded_kqueue_np: return dx_kqueue(ret1);
    case DS_change_fdguard_np: return 0;
    case DS_guarded_write_np: return R(lsys3(L_write, a[0], a[2], a[3]));
    case DS_guarded_pwrite_np: return R(lsys4(L_pwrite64, a[0], a[2], a[3], a[4]));
    case DS_guarded_writev_np: return R(lsys3(L_writev, a[0], a[2], a[3]));
    case DS_preadv: case DS_preadv_nocancel: return R(lsys4(L_preadv, a[0], a[1], a[2], a[3]));
    case DS_pwritev: case DS_pwritev_nocancel: return R(lsys4(L_pwritev, a[0], a[1], a[2], a[3]));
    case DS_getaudit_addr: {
        /* struct auditinfo_addr: the console session of the user (LaunchServices aborts in GetOurLSSessionID on session 0). The session id is the
         * one the Mach audit tokens carry (mach.c). */
        u8 *o = (u8 *)a[0]; memset(o, 0, a[1]);
        if (a[1] >= 48) {
            *(u32 *)o = (u32)lsys0(L_getuid);    /* ai_auid */
            *(i32 *)(o + 36) = 100000;           /* ai_asid */
            *(u64 *)(o + 40) = 0x0001 | 0x0010 | 0x0020 | 0x2000 | 0x4000; /* IS_INITIAL HAS_GRAPHIC_ACCESS HAS_TTY HAS_CONSOLE_ACCESS HAS_AUTHENTICATED */
            /* 10.INIX-724: DXRUN_NOGUI=1, the session of a job on the Mac CI runner: no graphic and no console access. debugserver reads
             * the flag after a refused task_for_pid and tells lldb "this is a non-interactive debug session, cannot get permission to
             * debug processes.", the Mac job's answer for its ad hoc signed images. */
            if (dx.nogui) *(u64 *)(o + 40) &= ~(u64)(0x0010 | 0x2000);
        }
        return 0;
    }
    case DS_audit_session_self: return 0;
    case DS_terminate_with_payload: return R(lsys2(L_kill, a[0], 9));
    case DS_abort_with_payload: {
        dx_fprintf(2, "dxrun: abort_with_payload ns=%lu code=0x%lx reason=%s\n", a[0], a[1], a[4] ? (char *)a[4] : "(none)");
        dx_tmp_cleanup(); /* 10.INIX-902 */
        lsys3(L_tgkill, dx.host_pid, lsys0(L_gettid), 6);
        lsys1(L_exit_group, 134);
        for (;;) ;
    }
    case DS_os_fault_with_payload: return 0;
    case DS_work_interval_ctl: return dx_work_interval_ctl(a); /* 10.INIX-842: workint.c */
    case DS_telemetry: case DS_coalition: case DS_coalition_info: case DS_persona: return -78;
    case DS_memorystatus_available_memory: return (long)(dx.memsize / 2);
    case DS_vm_pressure_monitor: return 0;
    case DS_objc_bp_assist_cfg_np: return -78;
    case DS_task_inspect_for_pid: case DS_task_read_for_pid: { *(u32 *)a[2] = dx_task_port(); return 0; }
    /* 10.INIX-731: fileports with DXRUN_TASKTOKENS (mach.c); ENOSYS without it, as before */
    case DS_fileport_makeport: return dx.tasktokens ? dx_fileport_makeport((int)a[0], (u32 *)a[1]) : -78;
    case DS_fileport_makefd: return dx.tasktokens ? dx_fileport_makefd((u32)a[0]) : -78;
    case DS_stack_snapshot_with_config: case DS_microstackshot: return -78;
    case DS_mkfifo: { PATHARG(0); return R(lsys4(L_mknodat, L_AT_FDCWD, hp0, 0010000 | (a[1] & 0777), 0)); }
    case DS_sendfile: return -78;
    case DS_setuid: case DS_seteuid: case DS_setgid: case DS_setegid: case DS_setreuid: case DS_setregid: return 0;
    case DS_settid: case DS_settid_with_pid: case DS_setlogin: return 0;
    /* clonefile(2) is APFS-only; the Darwin root lives on a host file system, so it fails ENOTSUP as on an HFS+ or SMB volume, and
     * callers (Rust's fs::copy, copyfile(3) COPYFILE_CLONE) fall back to copying. 10.INIX-774: fclonefileat answered ENOSYS, which they
     * do not fall back from. */
    case DS_clonefileat: case DS_fclonefileat: return -45;
    case DS_semget:
        return R(lsys3(L_semget, (i32)a[0], (i32)a[1], (i32)a[2]));
    case DS_semop:
        return R(lsys3(L_semop, (i32)a[0], a[1], a[2]));
    case DS_semctl: {
        int semid = (i32)a[0], semnum = (i32)a[1], dcmd = (i32)a[2];
        u64 arg = a[3];
        int lcmd = dx_semctl_cmd(dcmd);
        if (lcmd < 0) return -22;
        if (dcmd == DX_D_IPC_STAT) {
            if (!arg) return -14;
            struct dx_linux_semid64_ds lds;
            long r = lsys4(L_semctl, semid, semnum, lcmd, &lds);
            if (r < 0) return R(r);
            dx_semid_ds_to_darwin(&lds, (struct dx_darwin_semid_ds *)arg);
            return 0;
        }
        if (dcmd == DX_D_IPC_SET) {
            if (!arg) return -14;
            struct dx_linux_semid64_ds lds;
            dx_semid_ds_from_darwin((const struct dx_darwin_semid_ds *)arg, &lds);
            return R(lsys4(L_semctl, semid, semnum, lcmd, &lds));
        }
        if (dcmd == DX_D_SETVAL)
            return R(lsys4(L_semctl, semid, semnum, lcmd, (long)(i32)arg));
        if (dcmd == DX_D_GETALL || dcmd == DX_D_SETALL)
            return R(lsys4(L_semctl, semid, semnum, lcmd, arg));
        return R(lsys4(L_semctl, semid, semnum, lcmd, 0));
    }
    case DS_semsys: {
        u64 sub[6] = { a[1], a[2], a[3], a[4], a[5], 0 };
        if (a[0] == 0) return dx_bsd(DS_semctl, sub, ret1, r);
        if (a[0] == 1) return dx_bsd(DS_semget, sub, ret1, r);
        if (a[0] == 2) return dx_bsd(DS_semop, sub, ret1, r);
        return -22;
    }
    case DS_shm_open: case DS_shm_unlink: {
        /* POSIX shared memory names live in /dev/shm, prefixed so that Darwin names cannot clash with the host's */
        char p[512]; const char *nm = (const char *)a[0]; if (*nm == '/') nm++;
        int k = dx_snprintf(p, sizeof p, "/dev/shm/dxrun.%d.", (int)lsys0(L_getuid));
        for (; *nm && k < (int)sizeof p - 1; nm++) p[k++] = *nm == '/' ? '_' : *nm;
        p[k] = 0;
        if (n == DS_shm_unlink) return R(lsys3(L_unlinkat, L_AT_FDCWD, p, 0));
        return R(lsys4(L_openat, L_AT_FDCWD, p, oflags((int)a[1]) | L_O_CLOEXEC, a[2]));
    }
    case DS_sem_open: return dx_sem_open((const char *)a[0], (int)a[1], (u32)a[2], (i32)a[3]); /* mo-4zvmmv: posixsem.c */
    case DS_sem_close: return dx_sem_close((int)a[0]);
    case DS_sem_unlink: return dx_sem_unlink((const char *)a[0]);
    case DS_sem_wait: case DS_sem_wait_nocancel: return dx_sem_wait((int)a[0], 0);
    case DS_sem_trywait: return dx_sem_wait((int)a[0], 1);
    case DS_sem_post: return dx_sem_post((int)a[0]);
    case DS_csrctl: /* System Integrity Protection as on a stock Mac: every check refused, active configuration 0 */
        if (a[0] == 1 && a[1] && a[2] >= 4) { *(u32 *)a[1] = 0; return 0; }
        return -1; /* EPERM */
    default:
    unimplemented:
        DX_TRACE(1, "dxrun: BSD syscall %d not implemented\n", n);
        if (dx.strict) dx_fatal("BSD syscall %d not implemented", n);
        return -78; /* ENOSYS */
    }
}
