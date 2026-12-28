/* 10.INIX-873: an on-disk cache of patched instruction segments (docs/research/inix-805-dxrun-cold-start.md, step 2).
 *
 * dx_load_macho maps each segment of the main executable and of dyld, then patches the instruction sections in it (dx_patch_text). For a
 * large program that scan is most of dxrun's own start time (Bun 0.26 s, Node 0.12 s after 10.INIX-805), and it gives the same bytes on
 * every run. Here the pages that patching changed are kept in a file; on a later run dxrun copies them into the segment's mapping
 * instead of scanning (pread runs on the host, not in qemu). The mapping stays the program's file, so /proc/PID/maps and region info do
 * not change, and pages that patching does not change stay shared in the page cache.
 *
 * Entry: [header, 4 KiB][first and last 16 KiB of the segment as the file holds it][runs of changed 4 KiB pages, padded to 4 KiB]
 * [those pages, patched]. Only pages that patching changed are kept: 1 of 20468 for Node 22, 4584 of 21052 for Bun 1.4.4. Its name is the
 * sha256 of the key, and the header holds the key again; a hit needs every key field equal and the 32 KiB copy equal to the file's bytes.
 * Key: dxrun's build id (a sha256 of its sources, from build.sh), the PAC and counter patch modes and format version, the segment's file offset
 * and mapped size, and the file's identity: dev, inode, size, and mtime and ctime in ns. Writing a file changes its ctime, which only
 * the kernel sets, and a file replaced by rename has a new inode, so a changed file is a miss. A file whose mtime and ctime have no
 * nanosecond part (a file system without ns timestamps) is not cached.
 *
 * DXRUN_CACHE=0 turns it off. DXRUN_CACHE_DIR names the directory (default $XDG_CACHE_HOME/dxrun/patched, else $HOME/.cache/dxrun/patched;
 * none when neither is set); a directory under /tmp or /var/tmp is refused. DXRUN_CACHE_MAX (bytes, default 2 GiB) bounds it: after a
 * write, the least recently used entries go (a hit sets its entry's mtime). DXRUN_CACHE_MIN (default 256 KiB): smaller segments are
 * scanned, not cached. Not used under DXRUN_NOPATCH. Under DXRUN_PATCH_CHECK=1 a hit is checked against a fresh every-word scan. */
#include "dx.h"

#ifndef DX_BUILD_ID
#define DX_BUILD_ID "unknown"
#endif

#define PC_MAGIC "DXPC873"
#define PC_VERSION 3u
#define PC_KEEP 16384ul               /* bytes of the original segment kept from each end */
#define PC_DATA (4096ul + 2 * PC_KEEP) /* offset of the run table in an entry */
#define PC_PG 4096ul

struct pc_key {
    char build[72];
    u32 version, pac, patch_clock;
    u64 dev, ino, size, mtime_s, mtime_ns, ctime_s, ctime_ns;
    u64 foff, len;
};
struct pc_hdr { char magic[8]; struct pc_key key; u64 keep, nruns, npages; };
struct pc_run { u32 first, n; }; /* pages [first, first+n) of the segment, in order */
static u64 pc_tab(u64 nruns) { return (nruns * sizeof(struct pc_run) + PC_PG - 1) & ~(PC_PG - 1); }

static int pc_state;          /* 0 not set up, 1 on, -1 off */
static char pc_dir[1024];
static u64 pc_max = 2ul << 30, pc_min = 256ul << 10;
u64 dx_pcache_hits, dx_pcache_bytes;

void dx_pcache_env(char **envp)
{
    extern const char *dx_getenv_host(char **envp, const char *k);
    const char *v;
    pc_state = -1;
    if ((v = dx_getenv_host(envp, "DXRUN_CACHE")) && !strcmp(v, "0")) return;
    if ((v = dx_getenv_host(envp, "DXRUN_CACHE_MAX")) && *v) pc_max = dx_strtoul(v, 10);
    if ((v = dx_getenv_host(envp, "DXRUN_CACHE_MIN")) && *v) pc_min = dx_strtoul(v, 10);
    if ((v = dx_getenv_host(envp, "DXRUN_CACHE_DIR")) && *v) dx_strlcpy(pc_dir, v, sizeof pc_dir);
    else if ((v = dx_getenv_host(envp, "XDG_CACHE_HOME")) && *v == '/') dx_snprintf(pc_dir, sizeof pc_dir, "%s/dxrun/patched", v);
    else if ((v = dx_getenv_host(envp, "HOME")) && *v == '/') dx_snprintf(pc_dir, sizeof pc_dir, "%s/.cache/dxrun/patched", v);
    else return;
    for (const char *s = pc_dir; *s; s++) if (s[0] == '/' && s[1] == '.' && s[2] == '.' && (s[3] == '/' || !s[3])) return; /* no .. */
    if (pc_dir[0] != '/' || !strncmp(pc_dir, "/tmp/", 5) || !strcmp(pc_dir, "/tmp") || !strncmp(pc_dir, "/var/tmp/", 9) ||
        !strcmp(pc_dir, "/var/tmp")) return;
    pc_state = 1;
}

/* mkdir -p, the last level mode 0700 */
static int pc_mkdirs(void)
{
    char p[1024]; dx_strlcpy(p, pc_dir, sizeof p);
    for (char *s = p + 1; *s; s++) if (*s == '/') { *s = 0; lsys3(L_mkdirat, L_AT_FDCWD, p, 0755); *s = '/'; }
    long r = lsys3(L_mkdirat, L_AT_FDCWD, p, 0700);
    return r == 0 || r == -17 ? 0 : -1;
}

static int pc_key_of(int fd, u64 foff, u64 len, struct pc_key *k)
{
    if (fd < 0 || !len || (foff & (PC_PG - 1))) return -1;
    struct l_stat st;
    if (lsys2(L_fstat, fd, &st) < 0) return -1;
    if ((st.st_mode & 0170000) != 0100000) return -1;
    if (foff >= (u64)st.st_size) return -1;
    u64 avail = (u64)st.st_size - foff;
    u64 clen = avail < len ? avail : len;
    if (!clen) return -1;
    if (!st.st_mtim.tv_nsec && !st.st_ctim.tv_nsec) return -1; /* no ns timestamps here */
    memset(k, 0, sizeof *k);
    dx_strlcpy(k->build, DX_BUILD_ID, sizeof k->build);
    k->version = PC_VERSION; k->pac = (u32)dx.pac;
    k->patch_clock = dx.host_cntfrq != DX_MACH_HZ;
    k->dev = st.st_dev; k->ino = st.st_ino; k->size = (u64)st.st_size;
    k->mtime_s = (u64)st.st_mtim.tv_sec; k->mtime_ns = (u64)st.st_mtim.tv_nsec;
    k->ctime_s = (u64)st.st_ctim.tv_sec; k->ctime_ns = (u64)st.st_ctim.tv_nsec;
    k->foff = foff; k->len = clen;
    return 0;
}

static void pc_name(const struct pc_key *k, char *out, u64 n)
{
    u8 h[32]; static const char hx[] = "0123456789abcdef";
    dx_sha256(k, sizeof *k, h);
    char name[65]; for (int i = 0; i < 32; i++) { name[2 * i] = hx[h[i] >> 4]; name[2 * i + 1] = hx[h[i] & 15]; } name[64] = 0;
    dx_snprintf(out, n, "%s/%s.pc", pc_dir, name);
}

/* the first and last PC_KEEP bytes of [foff, foff+len) of the file (fewer when len is small) */
static u64 pc_keep_of(int fd, u64 foff, u64 len, u8 *buf)
{
    u64 keep = len < 2 * PC_KEEP ? len / 2 : PC_KEEP;
    if (lsys4(L_pread64, fd, buf, keep, foff) != (long)keep) return ~0ul;
    if (lsys4(L_pread64, fd, buf + PC_KEEP, keep, foff + len - keep) != (long)keep) return ~0ul;
    return keep;
}

static int pc_usable(u64 len) { return pc_state > 0 && !dx.nopatch && len >= pc_min; }

/* Copy a cached patched copy of the segment [foff, foff+len) of fd into its mapping at a (read and write, as dx_load_macho maps it).
 * 1: copied, the caller does not patch. 0: no entry (or a stale one); a mapping at a is unchanged. */
int dx_pcache_map(int fd, u64 foff, u64 len, u64 a)
{
    if (!pc_usable(len)) return 0;
    struct pc_key k; if (pc_key_of(fd, foff, len, &k) < 0) return 0;
    u64 clen = k.len;
    if (!pc_usable(clen)) return 0;
    char path[1200]; pc_name(&k, path, sizeof path);
    int cfd = (int)lsys4(L_openat, L_AT_FDCWD, path, L_O_CLOEXEC, 0);
    if (cfd < 0) return 0;
    int ok = 0;
    struct pc_hdr *h = dx_alloc(PC_DATA);
    u8 *mine = dx_alloc(2 * PC_KEEP);
    struct l_stat cst;
    u64 pages = (clen + PC_PG - 1) / PC_PG;
    if (lsys4(L_pread64, cfd, h, PC_DATA, 0) == (long)PC_DATA && !memcmp(h->magic, PC_MAGIC, 8) && !memcmp(&h->key, &k, sizeof k) &&
        h->npages <= pages && h->nruns <= h->npages && lsys2(L_fstat, cfd, &cst) == 0 &&
        (u64)cst.st_size == PC_DATA + pc_tab(h->nruns) + h->npages * PC_PG) {
        u64 keep = pc_keep_of(fd, foff, clen, mine);
        u8 *theirs = (u8 *)h + 4096;
        if (keep == h->keep && !memcmp(mine, theirs, keep) && !memcmp(mine + PC_KEEP, theirs + PC_KEEP, keep)) {
            /* copied into the file's own private mapping, not mapped from the entry: /proc/PID/maps keeps naming the program's file,
             * which region info (proc_pidinfo, bsd.c), vm.c and the debugger read */
            u64 tab = pc_tab(h->nruns), got = 0, data = PC_DATA + tab, prev = 0; int bad = 0;
            struct pc_run *r = h->nruns ? dx_alloc(tab) : 0;
            if (r && lsys4(L_pread64, cfd, r, tab, PC_DATA) != (long)tab) bad = 1;
            for (u64 i = 0; !bad && i < h->nruns; i++) {
                u64 f = r[i].first, n = r[i].n;
                if (!n || f < prev || f + n > pages) { bad = 1; break; }
                prev = f + n;
                for (u64 o = 0; o < n * PC_PG;) {
                    long c = lsys4(L_pread64, cfd, (void *)(a + f * PC_PG + o), n * PC_PG - o, data + o);
                    if (c <= 0) { bad = 1; break; }
                    o += (u64)c;
                }
                /* The new page contents are instructions. Flush only this
                 * run, even when the subcache spans several GiB. */
                if (!bad) __builtin___clear_cache((char *)(a + f * PC_PG), (char *)(a + (f + n) * PC_PG));
                data += n * PC_PG; got += n;
            }
            if (r) dx_free(r);
            if (!bad && got == h->npages) {
                ok = 1; dx_pcache_hits++; dx_pcache_bytes += clen;
                lsys4(L_utimensat, cfd, NULL, NULL, 0); /* now: least recently used order */
            } else {
                /* part of the entry was copied: map the file's segment again so the caller can scan it */
                lsys6(L_mmap, a, pages * PC_PG, PROT_READ | PROT_WRITE, L_MAP_PRIVATE | L_MAP_FIXED, fd, foff);
            }
        }
    }
    dx_free(mine); dx_free(h);
    lsys1(L_close, cfd);
    return ok;
}

struct l_dirent64 { u64 ino; i64 off; u16 reclen; u8 type; char name[]; };

/* remove least recently used entries (and temporary files over an hour old) until the directory is at most pc_max bytes; keep `self` */
static void pc_trim(const char *self)
{
    int dfd = (int)lsys4(L_openat, L_AT_FDCWD, pc_dir, L_O_DIRECTORY | L_O_CLOEXEC, 0);
    if (dfd < 0) return;
    for (int round = 0; round < 64; round++) {
        u64 total = 0, oldest_t = ~0ul; char oldest[256] = ""; char buf[8192];
        struct l_timespec now; lsys2(L_clock_gettime, 0, &now);
        lsys3(L_lseek, dfd, 0, 0);
        long n;
        while ((n = lsys3(L_getdents64, dfd, buf, sizeof buf)) > 0) {
            for (long o = 0; o < n;) {
                struct l_dirent64 *d = (struct l_dirent64 *)(buf + o); o += d->reclen;
                u64 nl = strlen(d->name);
                int entry = nl > 3 && !strcmp(d->name + nl - 3, ".pc"), tmp = nl > 4 && !strcmp(d->name + nl - 4, ".tmp");
                if (!entry && !tmp) continue;
                struct l_stat st; if (lsys4(L_newfstatat, dfd, d->name, &st, 0) < 0) continue;
                if (tmp) { if (now.tv_sec - st.st_mtim.tv_sec > 3600) lsys3(L_unlinkat, dfd, d->name, 0); continue; }
                total += (u64)st.st_size;
                u64 t = (u64)st.st_mtim.tv_sec * 1000000000ul + (u64)st.st_mtim.tv_nsec;
                if (strcmp(d->name, self) && t < oldest_t && nl < sizeof oldest) { oldest_t = t; dx_strlcpy(oldest, d->name, sizeof oldest); }
            }
        }
        if (total <= pc_max || !oldest[0]) break;
        lsys3(L_unlinkat, dfd, oldest, 0);
    }
    lsys1(L_close, dfd);
}

/* After the caller patched the segment mapped at a: keep a copy for later runs. Errors are silent (the cache is an optimisation). */
void dx_pcache_store_dirty(int fd, u64 foff, u64 len, u64 a, const u8 *dirty)
{
    if (!pc_usable(len) || dx.patch_check) return;
    struct pc_key k; if (pc_key_of(fd, foff, len, &k) < 0) return;
    u64 clen = k.len;
    if (!pc_usable(clen)) return;
    if (pc_mkdirs() < 0) return;
    char path[1200], tmp[1300]; pc_name(&k, path, sizeof path);
    dx_snprintf(tmp, sizeof tmp, "%s.%d.tmp", path, (int)lsys0(L_getpid));
    /* A multi-GB dyld mapping supplies one bit per changed page. Avoid a
     * second full read of the cache. For plain Mach-O compare 1 MiB at a time. */
    u64 nruns = 0, npages = 0, cap = 64;
    struct pc_run *r = dx_alloc(cap * sizeof *r);
    u8 *orig = dirty ? NULL : dx_alloc(1ul << 20);
    for (u64 base = 0; base < clen; base += 1ul << 20) {
        u64 n = clen - base < (1ul << 20) ? clen - base : (1ul << 20);
        u64 npg = (n + PC_PG - 1) & ~(PC_PG - 1);
        if (!dirty) {
            if (npg > n) memset(orig + n, 0, npg - n);
            if (lsys4(L_pread64, fd, orig, n, foff + base) != (long)n) { dx_free(orig); dx_free(r); return; }
        }
        for (u64 o = 0; o < npg; o += PC_PG) {
            u32 pg = (u32)((base + o) / PC_PG);
            if (dirty ? !(dirty[pg / 8] & (1u << (pg % 8))) : !memcmp(orig + o, (u8 *)a + base + o, PC_PG)) continue;
            npages++;
            if (nruns && r[nruns - 1].first + r[nruns - 1].n == pg) { r[nruns - 1].n++; continue; }
            if (nruns == cap) { struct pc_run *g = dx_alloc(2 * cap * sizeof *r); memcpy(g, r, cap * sizeof *r); dx_free(r); r = g; cap *= 2; }
            r[nruns].first = pg; r[nruns].n = 1; nruns++;
        }
    }
    if (orig) dx_free(orig);
    struct pc_hdr *h = dx_alloc(PC_DATA);
    memset(h, 0, PC_DATA);
    memcpy(h->magic, PC_MAGIC, 8); h->key = k; h->nruns = nruns; h->npages = npages;
    h->keep = pc_keep_of(fd, foff, clen, (u8 *)h + 4096);
    u64 tab = pc_tab(nruns);
    int cfd = -1;
    if (h->keep != ~0ul && (cfd = (int)lsys4(L_openat, L_AT_FDCWD, tmp, L_O_WRONLY | L_O_CREAT | L_O_EXCL | L_O_CLOEXEC, 0600)) >= 0) {
        int good = lsys4(L_pwrite64, cfd, h, PC_DATA, 0) == (long)PC_DATA;
        if (good && nruns) {
            u8 *t = dx_alloc(tab); memset(t, 0, tab); memcpy(t, r, nruns * sizeof *r);
            good = lsys4(L_pwrite64, cfd, t, tab, PC_DATA) == (long)tab;
            dx_free(t);
        }
        u64 data = PC_DATA + tab;
        for (u64 i = 0; good && i < nruns; i++) {
            u64 n = (u64)r[i].n * PC_PG;
            for (u64 o = 0; good && o < n;) {
                long w = lsys4(L_pwrite64, cfd, (void *)(a + (u64)r[i].first * PC_PG + o), n - o, data + o);
                if (w <= 0) good = 0; else o += (u64)w;
            }
            data += n;
        }
        lsys1(L_close, cfd);
        if (good && lsys4(L_renameat, L_AT_FDCWD, tmp, L_AT_FDCWD, path) == 0) {
            const char *base = strrchr(path, '/'); pc_trim(base ? base + 1 : path);
        } else lsys3(L_unlinkat, L_AT_FDCWD, tmp, 0);
    }
    dx_free(r);
    dx_free(h);
}

void dx_pcache_store(int fd, u64 foff, u64 len, u64 a)
{
    dx_pcache_store_dirty(fd, foff, len, a, NULL);
}
