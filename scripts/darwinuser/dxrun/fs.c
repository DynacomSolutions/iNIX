/* getattrlist, fgetattrlist, getattrlistat, getattrlistbulk, and __mac_syscall. Attribute order, sizes and the
 * 4-byte packing follow sys/attr.h of the macOS SDK. */
#include "dx.h"
#include "volcap.h"
#include "sysnums.h"

struct attrlist { u16 bitmapcount, reserved; u32 common, vol, dir, file, fork; };

/* common attributes */
#define A_NAME 0x1u
#define A_DEVID 0x2u
#define A_FSID 0x4u
#define A_OBJTYPE 0x8u
#define A_OBJTAG 0x10u
#define A_OBJID 0x20u
#define A_OBJPERMANENTID 0x40u
#define A_PAROBJID 0x80u
#define A_SCRIPT 0x100u
#define A_CRTIME 0x200u
#define A_MODTIME 0x400u
#define A_CHGTIME 0x800u
#define A_ACCTIME 0x1000u
#define A_BKUPTIME 0x2000u
#define A_FNDRINFO 0x4000u
#define A_OWNERID 0x8000u
#define A_GRPID 0x10000u
#define A_ACCESSMASK 0x20000u
#define A_FLAGS 0x40000u
#define A_GEN_COUNT 0x80000u
#define A_DOCUMENT_ID 0x100000u
#define A_USERACCESS 0x200000u
#define A_EXTENDED_SECURITY 0x400000u
#define A_UUID 0x800000u
#define A_GRPUUID 0x1000000u
#define A_FILEID 0x2000000u
#define A_PARENTID 0x4000000u
#define A_FULLPATH 0x8000000u
#define A_ADDEDTIME 0x10000000u
#define A_ERROR 0x20000000u
#define A_DATA_PROTECT_FLAGS 0x40000000u
#define A_RETURNED_ATTRS 0x80000000u

struct out {
    u8 *buf; u64 cap;
    u64 fixed;    /* write position of fixed-size data */
    u8 var[8192]; u64 nvar;
};

static void put(struct out *o, const void *p, u32 n)
{
    if (o->fixed + n <= o->cap) memcpy(o->buf + o->fixed, p, n);
    o->fixed += (n + 3) & ~3u;
}
static void put32(struct out *o, u32 v) { put(o, &v, 4); }
static void put64(struct out *o, u64 v) { put(o, &v, 8); }
static void putts(struct out *o, struct l_timespec t) { i64 v[2] = { t.tv_sec, t.tv_nsec }; put(o, v, 16); }
/* variable data: an attrreference_t {offset from itself, length} now, the bytes after the fixed part later */
struct vref { u64 at; u32 len; u32 voff; };
static void putref(struct out *o, struct vref *r, const void *p, u32 n)
{
    r->at = o->fixed; r->len = n; r->voff = (u32)o->nvar;
    if (o->nvar + ((n + 3) & ~3u) <= sizeof o->var) { memcpy(o->var + o->nvar, p, n); memset(o->var + o->nvar + n, 0, ((n + 3) & ~3u) - n); }
    o->nvar += (n + 3) & ~3u;
    u32 z[2] = { 0, n }; put(o, z, 8);
}

static u32 objtype(u32 mode)
{
    switch (mode & 0170000) {
    case 0100000: return 1; case 0040000: return 2; case 0060000: return 3; case 0020000: return 4;
    case 0120000: return 5; case 0140000: return 6; case 0010000: return 7; default: return 0;
    }
}

/* 10.INIX-694: ATTR_DIR_ENTRYCOUNT is the number of objects in the directory without "." and ".." (getattrlist(2)). Linux's st_nlink of a
 * directory counts its subdirectories only, so nlink - 2 said 0 for a bundle of files (RBSProbe.app: Info.plist and the executable), and
 * MobileInstallationHelperService's staging copy (fgetattrlist dir 0x6, then a child only when the count says so) made an empty bundle:
 * installd "Info.plist missing at .../extracted/RBSProbe.app". The count comes from the host directory (getdents64 on a new open file
 * description, so the caller's directory offset stays); when the directory cannot be read, nlink - 2 stays as before. pack() takes it in
 * nent is computed by callers and passed to pack(). */
static long dir_nent(int dfd, const char *path)
{
    long fd = lsys4(L_openat, dfd, path, L_O_DIRECTORY | L_O_CLOEXEC, 0);
    if (fd < 0) return -1;
    u8 lb[4096]; long n = 0, r;
    while ((r = lsys3(L_getdents64, fd, lb, sizeof lb)) > 0)
        for (long q = 0; q < r; q += *(u16 *)(lb + q + 16)) {
            const char *nm = (const char *)lb + q + 19;
            if (!(nm[0] == '.' && (!nm[1] || (nm[1] == '.' && !nm[2])))) n++;
        }
    lsys1(L_close, fd);
    return r < 0 ? -1 : n;
}

/* 10.INIX-856: ATTR_CMN_PARENTID and ATTR_CMN_PAROBJID are the file ID of the directory that holds the object, as on APFS (the root's
 * parent is 1). dxrun reported 2 for every object; with VOL_CAP_FMT_PATH_FROM_ID (10.INIX-855) lsd then asked fsgetpath for object 2
 * thousands of times and got ENOENT (14.INIX-809 run 58). The directory's real path is remembered for fsgetpath (dx_remember_path); when
 * it cannot be opened the result is 1, an ID fsgetpath cannot find (2 is the volume root there). fullpath is the Darwin path pack() gets. */
/* 14.INIX-806: cache parent directory inodes for immutable readonly-root directories (strict leaf lock parino_lk)
 * so repeated getattrlist(ATTR_CMN_PARENTID) calls in the same directory do 0 syscalls instead of 6. */
#define PARINO_SLOTS 2048
static struct { u64 hash, ino; char dp[256]; } parino_tab[PARINO_SLOTS];
DX_LOCK(parino_lk);
void dx_fs_atfork(int take) { if (take) dx_lock(&parino_lk); else dx_unlock(&parino_lk); }

static u64 parino_hash(const char *s, size_t l)
{
    u64 h = 14695981039346656037ull;
    for (size_t i = 0; i < l; i++) { h ^= (u8)s[i]; h *= 1099511628211ull; }
    return h ? h : 1;
}

static u64 parent_ino(const char *fullpath)
{
    if (!fullpath || !fullpath[0] || !strcmp(fullpath, "/")) return 1;
    char dp[4096], hp[4096]; dx_strlcpy(dp, fullpath, sizeof dp);
    size_t l = strlen(dp);
    while (l > 1 && dp[l - 1] == '/') dp[--l] = 0;
    char *sl = strrchr(dp, '/');
    if (!sl) return 1;
    if (sl == dp) { dp[1] = 0; l = 1; } else { *sl = 0; l = (size_t)(sl - dp); }
    u64 h = 0; unsigned idx = 0;
    if (l < sizeof parino_tab[0].dp) {
        h = parino_hash(dp, l);
        idx = (unsigned)(h & (PARINO_SLOTS - 1));
        dx_lock(&parino_lk);
        if (parino_tab[idx].hash == h && !strcmp(parino_tab[idx].dp, dp)) {
            u64 cached = parino_tab[idx].ino;
            dx_unlock(&parino_lk);
            return cached;
        }
        dx_unlock(&parino_lk);
    }
    if (dx_hostpath_follow(dp, hp, sizeof hp)) return 1;
    long fd = lsys4(L_openat, L_AT_FDCWD, hp, L_O_PATH | L_O_DIRECTORY | L_O_CLOEXEC, 0);
    if (fd < 0) return 1;
    struct l_stat st; u64 ino = 1;
    if (lsys2(L_fstat, (int)fd, &st) == 0) {
        ino = st.st_ino;
        char p[64], real[4096]; dx_snprintf(p, sizeof p, "/proc/thread-self/fd/%d", (int)fd);
        long n = lsys4(L_readlinkat, L_AT_FDCWD, p, real, sizeof real - 1);
        if (n > 0) {
            real[n] = 0;
            int ro = dx_under_readonly_root(real);
            dx_darwinpath(real);
            dx_remember_path(ino, real);
            if (ro && h && !strcmp(dp, real)) {
                dx_lock(&parino_lk);
                parino_tab[idx].hash = h;
                parino_tab[idx].ino = ino;
                memcpy(parino_tab[idx].dp, dp, l + 1);
                dx_unlock(&parino_lk);
            }
        }
    }
    lsys1(L_close, (int)fd);
    return ino;
}

static inline u64 fs_mkdev_linux(u32 maj, u32 min)
{
    return ((u64)(maj & 0xfffff000u) << 32) | ((u64)(maj & 0x00000fffu) << 8)
        | ((u64)(min & 0xffffff00u) << 12) | (u64)(min & 0x000000ffu);
}

static void statx_fill(const u8 *x, struct l_stat *s, struct l_timespec *bt)
{
    memset(s, 0, sizeof *s);
    s->st_dev = fs_mkdev_linux(*(const u32 *)(x + 136), *(const u32 *)(x + 140));
    s->st_ino = *(const u64 *)(x + 32);
    s->st_mode = *(const u16 *)(x + 28);
    s->st_nlink = *(const u32 *)(x + 16);
    s->st_uid = *(const u32 *)(x + 20);
    s->st_gid = *(const u32 *)(x + 24);
    s->st_rdev = fs_mkdev_linux(*(const u32 *)(x + 128), *(const u32 *)(x + 132));
    s->st_size = *(const i64 *)(x + 40);
    s->st_blksize = (i32)*(const u32 *)(x + 4);
    s->st_blocks = *(const i64 *)(x + 48);
    s->st_atim.tv_sec = *(const i64 *)(x + 64); s->st_atim.tv_nsec = *(const u32 *)(x + 72);
    s->st_mtim.tv_sec = *(const i64 *)(x + 112); s->st_mtim.tv_nsec = *(const u32 *)(x + 120);
    s->st_ctim.tv_sec = *(const i64 *)(x + 96); s->st_ctim.tv_nsec = *(const u32 *)(x + 104);
    if (bt) {
        if (*(const u32 *)x & 0x800 /* STATX_BTIME */) {
            bt->tv_sec = *(const i64 *)(x + 80);
            bt->tv_nsec = *(const u32 *)(x + 88);
        } else {
            *bt = s->st_ctim;
        }
    }
}

#define VOL_PACKED 0xf0ffffffu /* ATTR_VOL_VALIDMASK: every volume attribute below */

/* pack one object's attributes; returns the total length (fixed + variable), writing what fits */
static u64 pack(const struct attrlist *al, struct l_stat *st, const struct l_timespec *btime, u64 known_parid, long nent, const char *name, const char *fullpath, u8 *buf, u64 cap, u64 opts)
{
    struct out o;   /* stack-local (8224 B on 256 KiB altstack) for lock-free concurrent pack() */
    o.fixed = 0; o.nvar = 0;
    o.buf = buf; o.cap = cap; o.fixed = 4;
    struct vref refs[16]; int nref = 0;
    u32 c = al->common, f = al->file, d = al->dir, v = al->vol;
    int isdir = (st->st_mode & 0170000) == 0040000;
    /* XNU packs ATTR_CMN_ERROR only without ATTR_CMN_RETURNED_ATTRS or with FSOPT_PACK_INVAL_ATTRS (attr_pack_common) */
    if ((c & A_RETURNED_ATTRS) && !(opts & 0x8)) c &= ~A_ERROR;
    if (c & A_RETURNED_ATTRS) {
        u32 rc = c & (A_NAME | A_DEVID | A_FSID | A_OBJTYPE | A_OBJTAG | A_OBJID | A_OBJPERMANENTID | A_PAROBJID | A_SCRIPT |
                      A_CRTIME | A_MODTIME | A_CHGTIME | A_ACCTIME | A_BKUPTIME | A_FNDRINFO | A_OWNERID | A_GRPID |
                      A_ACCESSMASK | A_FLAGS | A_GEN_COUNT | A_DOCUMENT_ID | A_USERACCESS | A_UUID | A_GRPUUID | A_FILEID |
                      A_PARENTID | A_FULLPATH | A_ADDEDTIME | A_ERROR | A_DATA_PROTECT_FLAGS | A_RETURNED_ATTRS | A_EXTENDED_SECURITY);
        /* only what pack() writes: libsystem_kernel's statfs reads each returned volume attribute at its offset, and a bit set for
         * an attribute not packed made it read an attrreference out of uninitialised heap (a rare crash in CFPreferences) */
        u32 rs[5] = { rc, v & VOL_PACKED, isdir ? d & 0x3f : 0, isdir ? 0 : f & 0x3fff, (opts & 0x20) ? al->fork & 0x1ffc : 0 };
        put(&o, rs, 20);
    }
    if (c & A_ERROR) put32(&o, 0);
    if (c & A_NAME) putref(&o, &refs[nref++], name, (u32)strlen(name) + 1);
    if (c & A_DEVID) put32(&o, DX_FSID);
    if (c & A_FSID) { u32 fs[2] = { DX_FSID, 26 }; put(&o, fs, 8); }
    if (c & A_OBJTYPE) put32(&o, objtype(st->st_mode));
    if (c & A_OBJTAG) put32(&o, 0);
    u64 parid = (c & (A_PAROBJID | A_PARENTID)) ? (known_parid ? known_parid : parent_ino(fullpath)) : 2;
    if ((c & (A_OBJID | A_FILEID)) && fullpath && fullpath[0] == '/') dx_remember_path(st->st_ino, fullpath);
    if (c & A_OBJID) { u32 id[2] = { (u32)st->st_ino, 0 }; put(&o, id, 8); }
    if (c & A_OBJPERMANENTID) { u32 id[2] = { (u32)st->st_ino, 0 }; put(&o, id, 8); }
    if (c & A_PAROBJID) { u32 id[2] = { (u32)parid, 0 }; put(&o, id, 8); }
    if (c & A_SCRIPT) put32(&o, 0);
    if (c & A_CRTIME) { struct l_timespec bt = btime ? *btime : st->st_ctim; if (!btime && fullpath) dx_btime(L_AT_FDCWD, fullpath, L_AT_SYMLINK_NOFOLLOW, &bt); putts(&o, bt); } /* 10.INIX-777: as st_birthtime */
    if (c & A_MODTIME) putts(&o, st->st_mtim);
    if (c & A_CHGTIME) putts(&o, st->st_ctim);
    if (c & A_ACCTIME) putts(&o, st->st_atim);
    if (c & A_BKUPTIME) { struct l_timespec z = { 0, 0 }; putts(&o, z); }
    if (c & A_FNDRINFO) { u8 z[32]; memset(z, 0, 32); put(&o, z, 32); }
    if (c & A_OWNERID) put32(&o, dx.as_root && st->st_uid == dx.host_euid ? 0 : st->st_uid);  /* 10.INIX-688: as put_stat */
    if (c & A_GRPID) put32(&o, st->st_gid);
    if (c & A_ACCESSMASK) put32(&o, st->st_mode);                  /* the type bits too, as macOS reports (0x41ed for a directory) */
    if (c & A_FLAGS) put32(&o, 0);
    if (c & A_GEN_COUNT) put32(&o, 1);                             /* 0 would mean "not supported"; macOS reports 1 for an unchanged object */
    if (c & A_DOCUMENT_ID) put32(&o, 0);
    if (c & A_USERACCESS) {
        u32 acc = 0, uid = dx.host_euid;
        u32 m = st->st_mode;
        if (uid == 0) acc = 7; else if (uid == st->st_uid) acc = (m >> 6) & 7; else acc = m & 7;
        put32(&o, acc);
    }
    if (c & A_EXTENDED_SECURITY) putref(&o, &refs[nref++], "", 0);
    if (c & A_UUID) { u8 z[16]; memset(z, 0, 16); put(&o, z, 16); }
    if (c & A_GRPUUID) { u8 z[16]; memset(z, 0, 16); put(&o, z, 16); }
    if (c & A_FILEID) put64(&o, st->st_ino);
    if (c & A_PARENTID) put64(&o, parid);
    if (c & A_FULLPATH) putref(&o, &refs[nref++], fullpath, (u32)strlen(fullpath) + 1);
    if (c & A_ADDEDTIME) putts(&o, st->st_ctim);
    if (c & A_DATA_PROTECT_FLAGS) put32(&o, 0);
    if (v) {
        if (v & 0x1) put32(&o, 26);                                 /* FSTYPE */
        if (v & 0x2) put32(&o, 0x4244);                             /* SIGNATURE */
        if (v & 0x4) put64(&o, 1ul << 40);                          /* SIZE */
        if (v & 0x8) put64(&o, 1ul << 39);                          /* SPACEFREE */
        if (v & 0x10) put64(&o, 1ul << 39);                         /* SPACEAVAIL */
        if (v & 0x800000) put64(&o, 1ul << 39);                     /* SPACEUSED */
        if (v & 0x20) put64(&o, 4096);                              /* MINALLOCATION */
        if (v & 0x40) put64(&o, 4096);                              /* ALLOCATIONCLUMP */
        if (v & 0x80) put32(&o, 4096);                              /* IOBLOCKSIZE */
        if (v & 0x100) put32(&o, 100000);                           /* OBJCOUNT */
        if (v & 0x200) put32(&o, 100000);                           /* FILECOUNT */
        if (v & 0x400) put32(&o, 10000);                            /* DIRCOUNT */
        if (v & 0x800) put32(&o, 0x7fffffff);                       /* MAXOBJCOUNT */
        if (v & 0x1000) putref(&o, &refs[nref++], "/", 2);          /* MOUNTPOINT */
        if (v & 0x2000) putref(&o, &refs[nref++], "Macintosh HD", 13); /* NAME */
        if (v & 0x4000) put32(&o, 0x00001000 | 0x00004000);         /* MOUNTFLAGS: LOCAL | ROOTFS */
        if (v & 0x8000) putref(&o, &refs[nref++], "/dev/disk3s1", 13);
        if (v & 0x10000) put64(&o, 0);                              /* ENCODINGSUSED */
        if (v & 0x20000) {                                          /* CAPABILITIES: case-insensitive (macOS default APFS), symlinks, hard links, path from ID */
            /* 10.INIX-855 (14.INIX-809 run 58): VOL_CAP_FMT_PATH_FROM_ID (0x4000), as the Mac reports. Without it CoreFoundation
             * gives no _NSURLFileIDKey, -[FSNode initWithURL:flags:1] fails with -10813, lsd adds no LSExecutableSDKVersion for any
             * app, and SpringBoard runs the app in classic mode (375x667). fsgetpath answers the inodes this process has opened
             * or got from getattrlist, with their parent directories (do_fsgetpath, parent_ino: 10.INIX-856).
             * 15.814: dx_vol_cap_fmt() clears VOL_CAP_FMT_CASE_SENSITIVE (0x100) to match standard macOS APFS. */
            u32 cap[8] = { dx_vol_cap_fmt(), 0, 0, 0, 0xffffffff, 0xffffffff, 0, 0 };
            put(&o, cap, 32);
        }
        if (v & 0x40000) { u8 z[16]; memset(z, 0x11, 16); put(&o, z, 16); }
        if (v & 0x10000000) put64(&o, 0);
        if (v & 0x20000000) put64(&o, 0);
        if (v & 0x40000000) { u32 z[10] = { 0xffffffff, 0xffffffff, 0x3f, 0x3fff, 0, 0xffffffff, 0xffffffff, 0x3f, 0x3fff, 0 }; put(&o, z, 40); }
        if (v & 0x80000) put32(&o, 0);                              /* MOUNTEXTFLAGS */
        if (v & 0x100000) putref(&o, &refs[nref++], "apfs", 5);     /* FSTYPENAME */
        if (v & 0x200000) put32(&o, 0);                             /* FSSUBTYPE */
        if (v & 0x400000) put32(&o, 0);                             /* OWNER */
    }
    if (isdir && d) {
        if (d & 0x1) put32(&o, (u32)st->st_nlink);                  /* LINKCOUNT */
        if (d & 0x2) put32(&o, nent >= 0 ? (u32)nent : st->st_nlink > 2 ? (u32)st->st_nlink - 2 : 0); /* ENTRYCOUNT (dir_nent) */
        if (d & 0x4) put32(&o, !strcmp(fullpath, "/"));             /* MOUNTSTATUS: DIR_MNTSTATUS_MNTPOINT for the root */
        if (d & 0x8) put64(&o, (u64)st->st_blocks * 512);           /* ALLOCSIZE */
        if (d & 0x10) put32(&o, 4096);                              /* IOBLOCKSIZE */
        if (d & 0x20) put64(&o, (u64)st->st_size);                  /* DATALENGTH */
    } else if (!isdir && f) {
        if (f & 0x1) put32(&o, (u32)st->st_nlink);
        if (f & 0x2) put64(&o, (u64)st->st_size);                   /* TOTALSIZE */
        if (f & 0x4) put64(&o, (u64)st->st_blocks * 512);           /* ALLOCSIZE */
        if (f & 0x8) put32(&o, 4096);                               /* IOBLOCKSIZE */
        if (f & 0x10) put32(&o, 4096);                              /* CLUMPSIZE */
        if (f & 0x20) put32(&o, (u32)st->st_rdev);                  /* DEVTYPE */
        if (f & 0x40) put32(&o, 0);                                 /* FILETYPE */
        if (f & 0x80) put32(&o, 1);                                 /* FORKCOUNT */
        if (f & 0x100) putref(&o, &refs[nref++], "", 0);            /* FORKLIST */
        if (f & 0x200) put64(&o, (u64)st->st_size);                 /* DATALENGTH */
        if (f & 0x400) put64(&o, (u64)st->st_blocks * 512);         /* DATAALLOCSIZE */
        if (f & 0x800) { u8 z[64]; memset(z, 0, 64); put(&o, z, 64); }
        if (f & 0x1000) put64(&o, 0);                               /* RSRCLENGTH */
        if (f & 0x2000) put64(&o, 0);                               /* RSRCALLOCSIZE */
    }
    if (opts & 0x20) {                                              /* FSOPT_ATTR_CMN_EXTENDED: forkattr holds ATTR_CMNEXT_* */
        u32 x = al->fork;
        if (x & 0x4) putref(&o, &refs[nref++], name, (u32)strlen(name) + 1); /* RELPATH */
        if (x & 0x8) put64(&o, (u64)st->st_blocks * 512);           /* PRIVATESIZE */
        if (x & 0x10) put64(&o, st->st_ino);                        /* LINKID */
        if (x & 0x20) putref(&o, &refs[nref++], fullpath, (u32)strlen(fullpath) + 1); /* NOFIRMLINKPATH */
        if (x & 0x40) put32(&o, DX_FSID);                   /* REALDEVID */
        if (x & 0x80) { u32 fs[2] = { DX_FSID, 26 }; put(&o, fs, 8); } /* REALFSID */
        if (x & 0x100) put64(&o, 0);                                /* CLONEID */
        if (x & 0x200) put64(&o, 0);                                /* EXT_FLAGS */
        if (x & 0x400) put64(&o, 0);                                /* RECURSIVE_GENCOUNT */
        if (x & 0x800) put64(&o, 0);                                /* ATTRIBUTION_TAG */
        if (x & 0x1000) put32(&o, 0);                               /* CLONE_REFCNT */
    }
    /* variable part after the fixed part; fix the references */
    u64 vbase = o.fixed;
    for (int i = 0; i < nref; i++) {
        i32 off = (i32)(vbase + refs[i].voff - refs[i].at);
        if (refs[i].at + 8 <= cap) { memcpy(buf + refs[i].at, &off, 4); memcpy(buf + refs[i].at + 4, &refs[i].len, 4); }
    }
    if (o.nvar && vbase < cap) {
        u64 vn = o.nvar;
        if (vbase + vn > cap) vn = cap - vbase;
        memcpy(buf + vbase, o.var, (size_t)vn);
    }
    u64 total = vbase + o.nvar;
    return total;
}

static long do_getattrlist(int dfd, const char *path, const struct attrlist *al, u8 *buf, u64 size, u64 opts)
{
    char hp[4096];
    if (dfd == L_AT_FDCWD || !path || path[0] == '/') { long e = ((opts & 1) ? dx_hostpath : dx_hostpath_follow)(path ? path : ".", hp, sizeof hp); if (e) return e; }
    else dx_strlcpy(hp, path, sizeof hp);
    u8 sx[256];
    u32 sx_mask = (al->common & A_CRTIME) ? 0xfffu /* STATX_BASIC_STATS | STATX_BTIME */ : 0x7ffu /* STATX_BASIC_STATS */;
    long r = lsys5(L_statx, dfd, hp, (opts & 1) ? L_AT_SYMLINK_NOFOLLOW : 0, sx_mask, sx);
    if (r < 0) return -dx_errno(r);
    struct l_stat st;
    struct l_timespec bt;
    statx_fill(sx, &st, &bt);
    if ((opts & 1) && path && path[0] == '/') dx_tmp_bridge_attrs(path, hp, &st);
    char full[4096];
    if (dfd == L_AT_FDCWD || hp[0] == '/') {
        if (hp[0] == '/') dx_strlcpy(full, hp, sizeof full);
        else { long n = lsys2(L_getcwd, full, sizeof full); if (n < 0) full[0] = 0; dx_strlcpy(full + strlen(full), "/", sizeof full - strlen(full)); dx_strlcpy(full + strlen(full), hp, sizeof full - strlen(full)); }
    } else {
        char p[64]; dx_snprintf(p, sizeof p, "/proc/thread-self/fd/%d", dfd);
        long n = lsys4(L_readlinkat, L_AT_FDCWD, p, full, sizeof full - 2);
        full[n > 0 ? n : 0] = 0;
        dx_strlcpy(full + strlen(full), "/", sizeof full - strlen(full)); dx_strlcpy(full + strlen(full), hp, sizeof full - strlen(full));
    }
    dx_sealed_owner(&st, L_AT_FDCWD, full); /* 10.INIX-750 */
    dx_darwinpath(full);
    const char *name = strrchr(full, '/'); name = name && name[1] ? name + 1 : full;
    if (!strcmp(full, "/")) name = "Macintosh HD"; /* the root's ATTR_CMN_NAME is the volume name on macOS */
    if (size < 4) return -22;
    long nent = (st.st_mode & 0170000) == 0040000 && (al->dir & 0x2) ? dir_nent(dfd, hp) : -1;
    u64 total = pack(al, &st, &bt, 0, nent, name, full, buf, size, opts);
    u32 len = (u32)(total < size ? total : size);
    if (opts & 4) len = (u32)total; /* FSOPT_REPORT_FULLSIZE */
    memcpy(buf, &len, 4);
    return 0;
}

static long do_fgetattrlist(int fd, const struct attrlist *al, u8 *buf, u64 size, u64 opts)
{
    u8 sx[256];
    u32 sx_mask = (al->common & A_CRTIME) ? 0xfffu /* STATX_BASIC_STATS | STATX_BTIME */ : 0x7ffu /* STATX_BASIC_STATS */;
    long r = lsys5(L_statx, fd, "", L_AT_EMPTY_PATH, sx_mask, sx);
    if (r < 0) return -dx_errno(r);
    struct l_stat st;
    struct l_timespec bt;
    statx_fill(sx, &st, &bt);
    char p[64], full[4096]; dx_snprintf(p, sizeof p, "/proc/thread-self/fd/%d", fd);
    long n = lsys4(L_readlinkat, L_AT_FDCWD, p, full, sizeof full - 1);
    full[n > 0 ? n : 0] = 0;
    dx_sealed_owner(&st, L_AT_FDCWD, full); /* 10.INIX-750 */
    dx_darwinpath(full);
    const char *name = strrchr(full, '/'); name = name && name[1] ? name + 1 : full;
    if (!strcmp(full, "/")) name = "Macintosh HD"; /* the root's ATTR_CMN_NAME is the volume name on macOS */
    if (size < 4) return -22;
    long nent = (st.st_mode & 0170000) == 0040000 && (al->dir & 0x2) ? dir_nent(L_AT_FDCWD, p) : -1;
    u64 total = pack(al, &st, &bt, 0, nent, name, full, buf, size, opts);
    u32 len = (u32)(total < size ? total : size);
    if (opts & 4) len = (u32)total;
    memcpy(buf, &len, 4);
    return 0;
}

long dx_getattrlist(int nr, u64 *a)
{
    { const struct attrlist *al = (const struct attrlist *)(nr == DS_getattrlistat ? a[2] : a[1]);
      DX_TRACE(1, "    attrlist common 0x%x vol 0x%x dir 0x%x file 0x%x fork 0x%x opts 0x%lx path %s\n", al->common, al->vol, al->dir, al->file, al->fork,
               nr == DS_getattrlistat ? a[5] : a[4], nr == DS_fgetattrlist ? "(fd)" : (const char *)(nr == DS_getattrlistat ? a[1] : a[0])); }
    if (nr == DS_getattrlist) return do_getattrlist(L_AT_FDCWD, (const char *)a[0], (const struct attrlist *)a[1], (u8 *)a[2], a[3], a[4]);
    if (nr == DS_fgetattrlist) return do_fgetattrlist((int)a[0], (const struct attrlist *)a[1], (u8 *)a[2], a[3], a[4]);
    /* getattrlistat(fd, path, alist, buf, size, options) */
    int d = (int)a[0] == -2 ? L_AT_FDCWD : (int)a[0];
    return do_getattrlist(d, (const char *)a[1], (const struct attrlist *)a[2], (u8 *)a[3], a[4], a[5]);
}

/* the directory offset of the getdents64 entry at byte q of lb (d_off of the entry before it, or pos for the first) */
/* getattrlistbulk(dirfd, alist, buf, size, options): entries of a directory, each {u32 length, attributes} */
long dx_getattrlistbulk(u64 *a)
{
    int fd = (int)a[0]; const struct attrlist *al = (const struct attrlist *)a[1];
    u8 *buf = (u8 *)a[2]; u64 size = a[3];
    char dpath[4096], p[64];
    dx_snprintf(p, sizeof p, "/proc/thread-self/fd/%d", fd);
    long n = lsys4(L_readlinkat, L_AT_FDCWD, p, dpath, sizeof dpath - 1);
    dpath[n > 0 ? n : 0] = 0;
    if (n > 0) dx_darwinpath(dpath);
    size_t dplen = strlen(dpath);
    if (dplen == 1 && dpath[0] == '/') dplen = 0;
    long pos = lsys3(L_lseek, fd, 0, 1);
    if (pos < 0) return -dx_errno(pos);
    struct dx_dir d;
    long e = dx_dir_get(fd, &pos, &d); /* 10.INIX-753: one listing for the whole loop */
    if (e < 0) return -dx_errno(e);
    u64 dir_parid = 0;
    if (al->common & (A_PAROBJID | A_PARENTID)) {
        struct l_stat dst;
        if (lsys2(L_fstat, fd, &dst) == 0) {
            dir_parid = dst.st_ino;
            if (dpath[0] == '/') dx_remember_path(dir_parid, dpath);
        }
    }
    u32 sx_mask = (al->common & A_CRTIME) ? 0xfffu /* STATX_BASIC_STATS | STATX_BTIME */ : 0x7ffu /* STATX_BASIC_STATS */;
    u64 used = 0; int count = 0;
    u32 i = (u64)pos < d.n ? (u32)pos : d.n;
    for (; i < d.n; i++) {
        char *name = d.ent[i].name;
        if (name[0] == '.' && (!name[1] || (name[1] == '.' && !name[2]))) continue;
        u8 sx[256];
        if (lsys5(L_statx, fd, name, L_AT_SYMLINK_NOFOLLOW, sx_mask, sx) < 0) continue;
        struct l_stat st;
        struct l_timespec bt;
        statx_fill(sx, &st, &bt);
        char fullp[4096];
        size_t nlen = strlen(name);
        if (dplen + 1 + nlen < sizeof fullp) {
            if (dplen) memcpy(fullp, dpath, dplen);
            fullp[dplen] = '/';
            memcpy(fullp + dplen + 1, name, nlen + 1);
        } else {
            dx_snprintf(fullp, sizeof fullp, "%s/%s", dplen ? dpath : "", name);
        }
        long nent = (st.st_mode & 0170000) == 0040000 && (al->dir & 0x2) ? dir_nent(fd, name) : -1;
        u64 len = pack(al, &st, &bt, dir_parid, nent, name, fullp, buf + used, size - used, a[4]);
        len = (len + 7) & ~7ul;
        if (used + len > size) break; /* does not fit: the next call starts at this entry */
        u32 l32 = (u32)len; memcpy(buf + used, &l32, 4);
        used += len; count++;
    }
    lsys3(L_lseek, fd, (long)i, 0);
    dx_dir_put(&d, i >= d.n);
    return count;
}

/* 12.INIX-693: the Quarantine policy's calls, as libquarantine (the _qtn_file_* entry points of libSystem) makes them. Read from the
 * arguments and the answers the callers accept, nothing else:
 *   80 {const char *path, size_t *len, char *buf}  read: buf gets the serialised form "q/" + the xattr value, *len its length (in: room)
 *   82 {int fd, size_t *len, char *buf}            the same for a descriptor
 *   81 {const char *path, size_t len, char *buf}   write: buf holds "q/FLAGS;TIME;AGENT;UUID"; stored as the xattr value without "q/"
 *   83 {int fd, size_t len, char *buf}             the same for a descriptor
 *   84 qtn_proc_init_with_self: ENOATTR, as for a process that carries no quarantine (callers fall back to qtn_proc_init)
 *   87 qtn_proc_apply_to_self {serialised qtn_proc}: 0. dxrun enforces no quarantine, as for its Sandbox calls (14.INIX-814: WebKit's
 *      enableSandboxStyleFileQuarantine exits 77 on a failure)
 * The value lives where `xattr -w com.apple.quarantine` puts it (user.darwin.com.apple.quarantine, see do_xattr in bsd.c), so the
 * two ways of setting the flag agree, as on a Mac. No value: ENOATTR. Other calls: ENOATTR, as for a file without the flag. */
#define QTN_XATTR "user.darwin.com.apple.quarantine"
/* 10.INIX-730: a volume attached from a quarantined image (scripts/gatekeeper/attach726.py) is a quarantined mount: on the Mac its files
 * carry no attribute (`xattr -l` lists none), yet the Quarantine policy reports the image's quarantine for each of them, and ditto copies
 * it to the copy (oracle730.sh: 0x0083 on the volume and on its ditto copy). attach726 records the image's value on the mount point under
 * a host attribute Darwin cannot list (do_xattr lists user.darwin.* only); a file without its own value reads the nearest one above it. */
#define QTN_MOUNT_XATTR "user.dxrun.mount.quarantine"
static long qtn_mount_value(const char *hp, char *v, size_t n)
{
    if (dx_under_readonly_root(hp)) return -61;
    char p[4096]; size_t l = strlen(hp);
    if (l >= sizeof p || hp[0] != '/') return -61;
    memcpy(p, hp, l + 1);
    for (;;) {
        long r = lsys4(L_getxattr, p, QTN_MOUNT_XATTR, v, n);
        if (r >= 0) return r;
        char *s = strrchr(p, '/');
        if (!s || s == p) return -61;
        *s = 0;
    }
}

/* 10.INIX-730: the folder of the quarantined mount above host path HP (0 and *mnt set), or -1 when it is on no such mount */
int dx_qtn_mount(const char *hp, char *mnt, size_t n)
{
    if (dx_under_readonly_root(hp)) return -1;
    char v[1024]; size_t l = strlen(hp);
    if (l >= n || hp[0] != '/') return -1;
    memcpy(mnt, hp, l + 1);
    for (;;) {
        if (lsys4(L_getxattr, mnt, QTN_MOUNT_XATTR, v, sizeof v) >= 0) return 0;
        char *s = strrchr(mnt, '/');
        if (!s || s == mnt) return -1;
        *s = 0;
    }
}

static long dx_quarantine(int call, const u64 *q)
{
    DX_TRACE(1, "dxrun: Quarantine %d\n", call);
    if (call == 87) return 0; /* 14.INIX-814 */
    if (!q || call < 80 || call > 83) return -93;
    int byfd = call == 82 || call == 83; char hp[4096];
    if (!byfd) { if (!q[0]) return -14; long e = dx_hostpath((const char *)q[0], hp, sizeof hp); if (e) return e; }
    if (call == 80 || call == 82) {
        size_t *len = (size_t *)q[1]; char *buf = (char *)q[2];
        if (!len || !buf || *len < 3) return -22;
        char v[1024];
        long r = byfd ? lsys4(L_fgetxattr, q[0], QTN_XATTR, v, sizeof v - 1) : lsys4(L_getxattr, hp, QTN_XATTR, v, sizeof v - 1);
        if (r == -61) { /* no value of its own: a quarantined mount's (10.INIX-730) */
            char fp[4096];
            if (byfd) { char lp[64]; dx_snprintf(lp, sizeof lp, "/proc/thread-self/fd/%d", (int)q[0]); long k = lsys4(L_readlinkat, L_AT_FDCWD, lp, fp, sizeof fp - 1); fp[k > 0 ? k : 0] = 0; }
            long m = qtn_mount_value(byfd ? fp : hp, v, sizeof v - 1);
            if (m >= 0) r = m;
        }
        DX_TRACE(2, "dxrun: Quarantine %d %s -> %ld\n", call, byfd ? "(fd)" : hp, r);
        if (r < 0) return r == -95 || r == -61 ? -93 : -dx_errno(r);
        while (r > 0 && v[r - 1] == 0) r--;
        if ((size_t)r + 3 > *len) return -34;
        buf[0] = 'q'; buf[1] = '/'; memcpy(buf + 2, v, (size_t)r); buf[r + 2] = 0; *len = (size_t)r + 2;
        return 0;
    }
    size_t len = (size_t)q[1]; const char *buf = (const char *)q[2];
    if (!buf || len < 2 || buf[0] != 'q' || buf[1] != '/') return -22;
    buf += 2; len -= 2; while (len && buf[len - 1] == 0) len--;
    long r = byfd ? lsys5(L_fsetxattr, q[0], QTN_XATTR, buf, len, 0) : lsys5(L_setxattr, hp, QTN_XATTR, buf, len, 0);
    DX_TRACE(2, "dxrun: Quarantine %d %s set %.*s -> %ld\n", call, byfd ? "(fd)" : hp, (int)len, buf, r);
    return r < 0 ? -dx_errno(r) : 0;
}

/* 10.INIX-713: read guest memory without faulting: write(2) through a pipe answers EFAULT for an unreadable range. */
static int dx_peek(u64 addr, void *out, size_t n)
{
    static int pfd[2] = { -1, -1 };
    if (pfd[0] < 0 && lsys2(L_pipe2, pfd, L_O_CLOEXEC) < 0) return -1;
    if (!addr || n > 4096) return -1;
    if (lsys3(L_write, pfd[1], addr, n) != (long)n) return -1;
    return lsys3(L_read, pfd[0], out, n) == (long)n ? 0 : -1;
}

static void sbx_trace(int call, u64 arg)
{
    u64 w[8];
    if (dx_peek(arg, w, sizeof w)) { DX_TRACE(2, "dxrun: Sandbox %d arg 0x%lx (unreadable)\n", call, arg); return; }
    DX_TRACE(2, "dxrun: Sandbox %d arg 0x%lx: %lx %lx %lx %lx %lx %lx %lx %lx\n", call, arg, w[0], w[1], w[2], w[3], w[4], w[5], w[6], w[7]);
    for (int i = 0; i < 8; i++) {
        char s[257]; int k = 0;
        for (; k < 256; k++) { if (dx_peek(w[i] + (u64)k, s + k, 1)) { k = -1; break; } if (!s[k]) break; if (s[k] < 0x20 || s[k] > 0x7e) { k = -1; break; } }
        if (k > 1 && k < 256 && !s[k]) { DX_TRACE(2, "dxrun: Sandbox %d word %d -> \"%s\"\n", call, i, s); continue; }
        u64 m[4];
        if (call == 5 && !dx_peek(w[i], m, sizeof m)) DX_TRACE(2, "dxrun: Sandbox %d word %d @: %lx %lx %lx %lx\n", call, i, m[0], m[1], m[2], m[3]);
    }
}

/* 10.INIX-713: a stand-in for the Sandbox policy's extension issue and consume calls, under DXRUN_TASKTOKENS. Observed only:
 * the argument blocks below are what secinitd and the app pass at __mac_syscall("Sandbox", N) (DXRUN_TRACE=2 prints them), and
 * the token's outline follows what the Mac's libsandbox hands out (oracle713.sh: a digest first, ';' between fields, the target's
 * pid and pid version, the class, the path last). dxrun issues and consumes, so the token only has to be self-consistent:
 * "<sha1 hex>;<flags>;<class>;<pid>;<pidversion>;<path>", where the digest covers the rest under a fixed dxrun key (not Apple's
 * kernel secret). It is shorter than the Mac's token for the same class and path, so a buffer that holds the Mac's holds it.
 * A missing or relative path gives ENOENT and a token that fails the check EINVAL, as on the Mac. dxrun enforces no sandbox, so a
 * consumed token is bookkeeping: a handle, as the Mac returns one.
 *   issue   (5):  { char *class; u64 0; char *path; u64 flags; char *out; u64 pid; u64 pidversion }   token written to out
 *   consume (6):  { char *token; u64 length with the NUL; i64 *handle; ... }                  handle written to *handle */
enum { SBX_ISSUE = 5, SBX_CONSUME = 6, SBX_TOKEN_MAX = 2048 };
static const char sbx_key[] = "dxrun 10.INIX-713 sandbox extension stand-in";

static void sbx_digest(const char *body, size_t n, char hex[41])
{
    u8 buf[sizeof sbx_key + SBX_TOKEN_MAX], d[20]; /* on the caller's stack: two threads may issue at once */
    memcpy(buf, sbx_key, sizeof sbx_key); memcpy(buf + sizeof sbx_key, body, n);
    dx_sha1(buf, sizeof sbx_key + n, d);
    for (int i = 0; i < 20; i++) { hex[2 * i] = "0123456789abcdef"[d[i] >> 4]; hex[2 * i + 1] = "0123456789abcdef"[d[i] & 15]; }
    hex[40] = 0;
}

static long sbx_extension(int call, u64 arg)
{
    u64 *q = (u64 *)arg;
    if (!q) return -14;
    if (call == SBX_ISSUE) {
        const char *cls = (const char *)q[0], *path = (const char *)q[2]; char *out = (char *)q[4];
        if (!cls || !out) return -22;
        if (path) { char hp[4096]; struct l_stat st;
            if (path[0] != '/') return -2; /* the Mac answers a relative path with ENOENT (oracle713.sh) */
            long e = dx_hostpath(path, hp, sizeof hp); if (e) return e;
            long r = lsys4(L_newfstatat, L_AT_FDCWD, hp, &st, 0); if (r < 0) return -dx_errno(r); }
        char body[SBX_TOKEN_MAX], hex[41];
        int n = dx_snprintf(body, sizeof body, "%08x;%s;%u;%u;%s", (unsigned)q[3], cls, (unsigned)q[5], (unsigned)q[6], path ? path : "");
        if (n < 0 || n >= (int)sizeof body - 42) return -63;
        sbx_digest(body, (size_t)n, hex);
        memcpy(out, hex, 40); out[40] = ';'; memcpy(out + 41, body, (size_t)n + 1);
        DX_TRACE(2, "dxrun: Sandbox extension issued: %s\n", out);
        return 0;
    }
    static i64 next_handle = 1;
    const char *t = (const char *)q[0]; i64 *h = (i64 *)q[2]; char hex[41];
    size_t n = t ? strlen(t) : 0;
    if (!t || n < 42 || n >= SBX_TOKEN_MAX || t[40] != ';') { DX_TRACE(2, "dxrun: Sandbox extension refused (shape)\n"); return -22; }
    sbx_digest(t + 41, n - 41, hex);
    if (memcmp(hex, t, 40)) { DX_TRACE(2, "dxrun: Sandbox extension refused (digest): %s\n", t); return -22; }
    if (h) *h = next_handle;
    DX_TRACE(2, "dxrun: Sandbox extension consumed, handle %ld: %s\n", (long)next_handle, t);
    next_handle++;
    return 0;
}

/* __mac_syscall(policy, call, arg). dyld asks AMFI what it may do (amfi_check_dyld_policy_self: "AMFI", 90,
 * {u64 input flags, u64 *output flags}); the answer allows everything, as for a process without restrictions. */
long dx_mac_syscall(u64 *a)
{
    const char *pol = (const char *)a[0]; int call = (int)a[1]; u64 arg = a[2];
    DX_TRACE(1, "dxrun: __mac_syscall(%s, %d)\n", pol ? pol : "?", call);
    if (pol && !strcmp(pol, "AMFI")) {
        if (call == 90 && arg) { u64 *out = (u64 *)((u64 *)arg)[1]; if (out) *out = 0x7f; return 0; }
        return 0;
    }
    if (pol && !strcmp(pol, "Sandbox")) {
        if (dx.trace >= 2) sbx_trace(call, arg);
        if (dx.tasktokens && (call == SBX_ISSUE || call == SBX_CONSUME)) return sbx_extension(call, arg);
        /* 10.466: Sandbox call 4 is libsystem_sandbox's sandbox_container_path_for_pid /
         * sandbox_container_path_for_audit_token ({pid, pad, buf, bufsize, flags}).
         * Returning 0 without writing buf misleads callers (such as SafariCore's
         * _safari_getMobileSafariContainerDirectoryURL:isContainerized:) into treating
         * an unsandboxed process as containerized with an empty/garbage path, causing
         * _SFSafariIconImageCacheDirectoryPath() to return nil and MobileSafari to throw
         * NSInvalidArgumentException in didFinishLaunchingWithOptions:.
         * Match XNU for an unsandboxed process: return -ENOENT (-2) so callers fall back
         * to LSApplicationRecord.dataContainerURL. */
        if (call == 4) return -2;
        /* 10.INIX-730: Sandbox call 2 with flag 0x10000000 in word 5 is libsandbox's sandbox_query_approval_policy_for_path (word 2 the
         * operation, word 4 the path, word 0 the output: a pointer and a length, length 0x80 on entry). SecTranslocate asks it for
         * "file-read-data" before it translocates ("sandcastle", Apple's published libsecurity_translocate) and refuses with EPERM when the
         * path is protected. Returning 0 without writing left the length at 0x80, read as an approval, so every quarantined app was
         * "protected" (SecTranslocateURLShouldRunTranslocated EPERM, 10.INIX-726). The Mac answers rv 0 and no approval for an unsandboxed
         * caller on every path asked (oracle730.sh, sbx730): no policy is length 0. */
        if (call == 2 && arg && (((u64 *)arg)[5] & 0x10000000u)) {
            u64 out = ((u64 *)arg)[0];
            if (out) ((u64 *)out)[1] = 0;
            return 0;
        }
        return 0;
    }
    if (pol && !strcmp(pol, "Quarantine")) return dx_quarantine(call, (const u64 *)arg);
    return -78;
}
