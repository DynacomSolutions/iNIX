/* Darwin <-> host path mapping. The Darwin root (DXRUN_ROOT) is an overlay: an absolute Darwin path that exists
 * below the root is served from there (dyld, the shared cache, Xcode.app, /usr/share/...), anything else is the
 * host path itself (the work tree, /tmp, /dev). */
#include "dx.h"
#include "nfc.h"

static int exists(const char *p)
{
    long r = lsys4(L_faccessat2, L_AT_FDCWD, p, 0, L_AT_SYMLINK_NOFOLLOW);
    if (r == 0) return 1;
    if (r == -38 /* ENOSYS */) {
        struct l_stat st;
        return lsys4(L_newfstatat, L_AT_FDCWD, p, &st, L_AT_SYMLINK_NOFOLLOW) == 0;
    }
    return 0;
}

static int under_root(const char *p)
{
    return dx.root && !strncmp(p, dx.root, dx.rootlen) && (p[dx.rootlen] == '/' || !p[dx.rootlen]);
}

static int under_simroot(const char *p)
{
    return dx.simroot && !strncmp(p, dx.simroot, dx.simrootlen) && (p[dx.simrootlen] == '/' || !p[dx.simrootlen]);
}

static int under_simdata(const char *p)
{
    return dx.simdata && !strncmp(p, dx.simdata, dx.simdatalen) && (p[dx.simdatalen] == '/' || !p[dx.simdatalen]);
}

/* 14.806: fixed-size direct-mapped cache of verified non-symlink directories under read-only
 * dx.simroot and dx.root/{System,usr,Library}, so repeated missing-file probes in framework/bundle
 * trees skip component newfstatat syscalls in relink(). */
#define RODIR_SLOTS 2048
#define RODIR_MAXLEN 384
struct rodir_ent { u64 hash; u16 len; char path[RODIR_MAXLEN]; };
static struct rodir_ent rodir_cache[RODIR_SLOTS];
DX_LOCK(rodir_lk);
void dx_path_atfork(int take) { if (take) dx_lock(&rodir_lk); else dx_unlock(&rodir_lk); }

static u64 rodir_hash(const char *p, size_t len)
{
    u64 h = 14695981039346656037ul;
    for (size_t i = 0; i < len; i++) { h ^= (u8)p[i]; h *= 1099511628211ul; }
    return h ? h : 1;
}

static int ro_cacheable(const char *out)
{
    if (under_simroot(out)) return 1;
    if (under_root(out)) {
        const char *t = out + dx.rootlen;
        if (!strncmp(t, "/System/", 8) || !strncmp(t, "/usr/", 5) || !strncmp(t, "/Library/", 9))
            return 1;
    }
    return 0;
}

static size_t rodir_skip(const char *out, size_t start, size_t l)
{
    size_t pos = l;
    while (pos > start && out[pos - 1] == '/') pos--;
    dx_lock(&rodir_lk);
    while (pos > start) {
        size_t s = pos - 1;
        while (s > start && out[s] != '/') s--;
        if (s <= start || out[s] != '/') break;
        if (s < RODIR_MAXLEN) {
            u64 h = rodir_hash(out, s);
            struct rodir_ent *e = &rodir_cache[h & (RODIR_SLOTS - 1)];
            if (__atomic_load_n(&e->hash, __ATOMIC_ACQUIRE) == h && e->len == (u16)s && !memcmp(e->path, out, s)) {
                dx_unlock(&rodir_lk);
                size_t next = s + 1;
                while (next < l && out[next] == '/') next++;
                return next;
            }
        }
        pos = s;
        while (pos > start && out[pos - 1] == '/') pos--;
    }
    dx_unlock(&rodir_lk);
    return start;
}

static void rodir_put(const char *out, size_t len)
{
    if (!len || len >= RODIR_MAXLEN) return;
    u64 h = rodir_hash(out, len);
    dx_lock(&rodir_lk);
    struct rodir_ent *e = &rodir_cache[h & (RODIR_SLOTS - 1)];
    __atomic_store_n(&e->hash, 0, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_RELEASE);
    e->len = (u16)len;
    memcpy(e->path, out, len);
    __atomic_store_n(&e->hash, h, __ATOMIC_RELEASE);
    dx_unlock(&rodir_lk);
}

/* NFC of a UTF-8 path, for the pairs in nfc.h; returns 1 when anything was composed */
static int compose(const char *s, char *o, size_t n)
{
    const u8 *p = (const u8 *)s; size_t k = 0; int changed = 0;
    u32 prev = 0; size_t prevat = 0; int have = 0;
    while (*p) {
        u32 c; int len;
        if (*p < 0x80) { c = *p; len = 1; }
        else if ((*p & 0xe0) == 0xc0 && p[1]) { c = ((u32)(*p & 0x1f) << 6) | (p[1] & 0x3f); len = 2; }
        else if ((*p & 0xf0) == 0xe0 && p[1] && p[2]) { c = ((u32)(*p & 0x0f) << 12) | ((u32)(p[1] & 0x3f) << 6) | (p[2] & 0x3f); len = 3; }
        else { /* four-byte or broken: copy as is */
            if (k + 1 >= n) return 0;
            o[k++] = (char)*p++; have = 0; continue;
        }
        if (have && c >= 0x300 && c <= 0x36f) {
            u32 r = 0;
            for (size_t i = 0; i < sizeof dx_nfc / sizeof dx_nfc[0]; i++) if (dx_nfc[i][0] == prev && dx_nfc[i][1] == c) { r = dx_nfc[i][2]; break; }
            if (r) { c = r; k = prevat; changed = 1; }
        }
        if (k + 4 >= n) return 0;
        prevat = k;
        if (c < 0x80) o[k++] = (char)c;
        else if (c < 0x800) { o[k++] = (char)(0xc0 | (c >> 6)); o[k++] = (char)(0x80 | (c & 0x3f)); }
        else { o[k++] = (char)(0xe0 | (c >> 12)); o[k++] = (char)(0x80 | ((c >> 6) & 0x3f)); o[k++] = (char)(0x80 | (c & 0x3f)); }
        prev = c; have = 1; p += len;
    }
    o[k] = 0;
    return changed;
}

static int resolve(const char *d, char *out, size_t n, int *known_exists);

/* APFS looks names up normalisation-insensitively and Foundation hands the kernel NFD names; Linux names are bytes,
 * and files written on Linux are usually NFC. A path that does not exist as given is tried once in NFC. */
static int hostpath0(const char *d, char *out, size_t n, int *known_exists)
{
    int ke = 0;
    int r = resolve(d, out, n, &ke);
    if (known_exists) *known_exists = ke;
    if (r || !d || ke) return r;
    int high = 0;
    for (const char *q = d; *q; q++) if ((u8)*q >= 0xcc) { high = 1; break; }
    if (!high || exists(out)) { if (high && known_exists) *known_exists = 1; return r; }
    char c[4096], o2[4096];
    int ke2 = 0;
    if (!compose(d, c, sizeof c) || resolve(c, o2, sizeof o2, &ke2)) return r;
    if (!ke2 && !exists(o2)) {
        /* a file about to be created: NFC when only the NFC form of its directory exists */
        char *s1 = strrchr(out, '/'), *s2 = strrchr(o2, '/');
        if (!s1 || !s2 || s1 == out || s2 == o2) return r;
        *s1 = 0; *s2 = 0;
        int use = !exists(out) && exists(o2);
        *s1 = '/'; *s2 = '/';
        if (!use) return r;
    } else {
        ke2 = 1;
    }
    size_t l = strlen(o2);
    if (l + 1 > n) return r;
    memcpy(out, o2, l + 1);
    if (known_exists) *known_exists = ke2;
    return 0;
}

static int host_private(void)
{
    static int v = -1;
    if (v < 0) v = exists("/private");
    return v;
}

/* 10.INIX-922: macOS keeps cat, ls, sleep, cp and the other system tools in one of /bin, /sbin, /usr/bin, /usr/sbin; a Linux host keeps its own copies
 * in /usr/bin and /usr/sbin. A Darwin path of those folders that the root lacks, while the root has the same name in another of them, is not
 * a file on a Mac, but the host fallback below served the host's Linux tool: a search of PATH found /usr/bin/cat, a Linux program that cannot
 * open Darwin paths (Mac run 45620912480: `cat` by name exits 0; dxrun 1). The path then names the missing root file (ENOENT for stat, access and exec
 * alike, so a shell goes on to /bin/cat). The shells stay: dx_execve maps a host shell path to the root's (10.INIX-777). Any other name, and any
 * path outside the four folders (a host tool the root lacks altogether, a stand-in on PATH), is the host's as before. */
static int root_has_it_elsewhere(const char *d)
{
    static const char *const dirs[] = { "/usr/bin/", "/bin/", "/usr/sbin/", "/sbin/" };
    static const char *const sh[] = { "sh", "bash", "dash", "zsh", "ksh", "csh", "tcsh" };
    if (!dx.root) return 0;
    int k = -1; size_t dl = 0;
    for (int i = 0; i < 4; i++) { dl = strlen(dirs[i]); if (!strncmp(d, dirs[i], dl)) { k = i; break; } }
    if (k < 0) return 0;
    const char *name = d + dl;
    size_t nl = strlen(name);
    if (!nl || nl > 64) return 0;
    for (const char *q = name; *q; q++) if (*q == '/') return 0;
    for (size_t i = 0; i < sizeof sh / sizeof sh[0]; i++) if (!strcmp(name, sh[i])) return 0;
    for (int i = 0; i < 4; i++) {
        char p[4200];
        if (i == k || dx.rootlen + strlen(dirs[i]) + nl + 1 > sizeof p) continue;
        memcpy(p, dx.root, dx.rootlen); memcpy(p + dx.rootlen, dirs[i], strlen(dirs[i])); memcpy(p + dx.rootlen + strlen(dirs[i]), name, nl + 1);
        if (exists(p)) return 1;
    }
    return 0;
}

static int resolve(const char *d, char *out, size_t n, int *known_exists)
{
    if (known_exists) *known_exists = 0;
    if (!d) return -14;
    /* 10.INIX-670: "/.nofollow/PATH" is Darwin's spelling of PATH looked up without following symbolic links (the
     * O_NOFOLLOW_ANY prefix; Foundation's file wrappers use it). The prefix is dropped: the root's package trees hold
     * no links a lookup could be redirected through */
    if (!strncmp(d, "/.nofollow/", 11)) d += 10;
    /* 10.INIX-660: Darwin's /var and /tmp are symbolic links into /private, so /private/var/x is /var/x (launchd_sim makes
     * /private/var/tmp/<name>); a Linux host has no /private, so the /private spelling is served as the short one */
    if (!strncmp(d, "/private/", 9) && (!strncmp(d + 8, "/var/", 5) || !strncmp(d + 8, "/tmp/", 5) || !strcmp(d + 8, "/var") || !strcmp(d + 8, "/tmp"))
        && !host_private()) d += 8;
    /* 10.INIX-902: with TMPDIR (or DXRUN_TMP) set, Darwin's /tmp and /var/tmp live in dxrun's run folder, not in the host's /tmp */
    { int m = dx_tmp_map(d, out, n); if (m) return m < 0 ? m : 0; }
    /* 14.INIX-789: iOS simulator frameworks (TextToSpeech / axassetsd) hardcode /var/mobile (and /private/var/mobile,
     * stripped above) for shared device storage (e.g. /var/mobile/Library/Accessibility). On Linux /var is root-owned
     * and /var/mobile does not exist, so map /var/mobile to SIMULATOR_SHARED_RESOURCES_DIRECTORY for simulator processes. */
    if (dx.simdata && !strncmp(d, "/var/mobile", 11) && (!d[11] || d[11] == '/')) {
        const char *rest = d + 11;
        size_t rl = strlen(rest);
        if (dx.simdatalen + rl + 1 > n) return -36;
        memcpy(out, dx.simdata, dx.simdatalen);
        memcpy(out + dx.simdatalen, rest, rl + 1);
        return 0;
    }
    size_t l = strlen(d);
    if (l + 1 > n) return -36;
    if (d[0] != '/' || !dx.root || under_root(d) || under_simroot(d) || !d[1]) { memcpy(out, d, l + 1); return 0; }
    /* 14.INIX-789: iOS simulator frameworks (TextToSpeech OnDiskVoiceLoader, UIAccessibility, SiriTTSService,
     * AccessibilityAudit) open simulator framework/bundle paths such as
     * /System/Library/PrivateFrameworks/TextToSpeechMauiSupport.framework without prepending SIMULATOR_ROOT.
     * Those framework directories also exist in the macOS dx.root (without simulator TTSResources or iOS bundle
     * layouts), so prefer dx.simroot before dx.root for simulator framework/bundle subtrees. Host dyld,
     * /usr/lib/system/libsystem_*.dylib and /System/Library/CoreServices/SystemVersion.plist stay on dx.root. */
    int tried_sim = 0;
    if (dx.simroot && (!strncmp(d, "/System/Library/PrivateFrameworks/", 34)
        || !strncmp(d, "/System/Library/Frameworks/", 27)
        || !strncmp(d, "/System/Library/AccessibilityBundles/", 37)
        || !strncmp(d, "/System/Library/ExtensionKit/", 29)
        || !strncmp(d, "/System/Library/Speech/", 23)
        || !strncmp(d, "/System/Library/VoiceServices/", 30))
        && dx.simrootlen + l + 1 <= n) {
        char sp[4096];
        if (dx.simrootlen + l + 1 <= sizeof sp) {
            tried_sim = 1;
            memcpy(sp, dx.simroot, dx.simrootlen);
            memcpy(sp + dx.simrootlen, d, l + 1);
            if (exists(sp)) { memcpy(out, sp, dx.simrootlen + l + 1); if (known_exists) *known_exists = 1; return 0; }
        }
    }
    if (dx.rootlen + l + 1 > n) return -36;
    memcpy(out, dx.root, dx.rootlen); memcpy(out + dx.rootlen, d, l + 1);
    /* the longest existing prefix below the root decides: /System/... stays in the root even for a missing leaf */
    if (exists(out)) { if (known_exists) *known_exists = 1; return 0; }
    /* 14.INIX-789: fall back to dx.simroot for other simulator-only system paths absent in dx.root. */
    if (!tried_sim && dx.simroot && (!strncmp(d, "/System/", 8) || !strncmp(d, "/Library/", 9) || !strncmp(d, "/usr/", 5))
        && dx.simrootlen + l + 1 <= n) {
        char sp[4096];
        if (dx.simrootlen + l + 1 <= sizeof sp) {
            memcpy(sp, dx.simroot, dx.simrootlen);
            memcpy(sp + dx.simrootlen, d, l + 1);
            if (exists(sp)) { memcpy(out, sp, dx.simrootlen + l + 1); if (known_exists) *known_exists = 1; return 0; }
        }
    }
    /* 10.INIX-730: trailing slashes name the same entry ("mkdir(\".../C/com.apple.runningboard/\")" from runningboardd's
     * per-user cache folder), so the parent is found before them */
    size_t e0 = strlen(out);
    while (e0 > dx.rootlen + 1 && out[e0 - 1] == '/') e0--;
    char keep = out[e0]; out[e0] = 0;
    char *slash = strrchr(out + dx.rootlen, '/');
    out[e0] = keep;
    if (slash && slash != out + dx.rootlen) {
        *slash = 0;
        int e = exists(out) && strncmp(d, "/tmp/", 5) && strncmp(d, "/var/tmp/", 9) && strncmp(d, "/private/", 9);
        *slash = '/';
        /* a missing file in a directory that only the root has (a cache probe, a framework resource) */
        if (e) {
            char host[4096]; size_t hl = slash - (out + dx.rootlen);
            if (hl < sizeof host) { memcpy(host, d, hl); host[hl] = 0; if (!exists(host)) return 0; }
        }
    }
    if (root_has_it_elsewhere(d)) { memcpy(out, dx.root, dx.rootlen); memcpy(out + dx.rootlen, d, l + 1); return 0; } /* 10.INIX-922: the root's missing file */
    memcpy(out, d, l + 1);
    return 0;
}

/* 10.INIX-756: a symbolic link with an absolute target names a Darwin path, which the host kernel would follow on the host. The
 * /Applications -> /Applications link of a drag-install dmg (attach726's volume is a host directory) must reach the root's
 * /Applications, as xnu's namei does on a Mac. Only when the host path does not resolve as given, each component is looked at:
 * a link with an absolute target is replaced by its target, mapped again (at most 16 links). The last component counts only
 * when the call follows it (dx_hostpath_follow); lstat, readlink, unlink and the other calls on the link itself keep it. */
static int relink(const char *d, char *out, size_t n, int last, int depth)
{
    int known_exists = 0;
    int r = hostpath0(d, out, n, &known_exists);
    if (r || depth >= 16 || !out[0] || (!last && known_exists) || lsys4(L_faccessat, L_AT_FDCWD, out, 0, 0) == 0) return r;
    char pre[4096]; size_t l = strlen(out);
    if (l >= sizeof pre) return r;
    size_t start = 1;
    if (under_simroot(out) && dx.simrootlen > 1) start = dx.simrootlen + 1;
    else if (under_root(out) && dx.rootlen > 1) start = dx.rootlen + 1;
    else if (under_simdata(out) && dx.simdatalen > 1) start = dx.simdatalen + 1;
    while (start < l && out[start] == '/') start++;
    int cacheable = ro_cacheable(out);
    if (cacheable && start < l) start = rodir_skip(out, start, l);
    size_t last_dir_end = 0;
    for (size_t i = start; i <= l; i++) {
        if (out[i] != '/' && out[i]) continue;
        while (i < l && out[i + 1] == '/') i++;   /* "a//b" */
        int final = i == l;   /* "link/" follows the link */
        if (final && !last) { if (cacheable && last_dir_end) rodir_put(out, last_dir_end); return r; }
        memcpy(pre, out, i); pre[i] = 0;
        struct l_stat st;
        if (lsys4(L_newfstatat, L_AT_FDCWD, pre, &st, L_AT_SYMLINK_NOFOLLOW) < 0) {
            if (cacheable && last_dir_end) rodir_put(out, last_dir_end);
            return r;   /* missing: the call reports it */
        }
        if ((st.st_mode & 0170000) != 0120000) {
            if (cacheable && !final && (st.st_mode & 0170000) == 0040000) {
                size_t dir_end = i;
                while (dir_end > start && out[dir_end - 1] == '/') dir_end--;
                last_dir_end = dir_end;
            }
            if (final) { if (cacheable && last_dir_end) rodir_put(out, last_dir_end); return r; }
            continue;
        }
        if (cacheable && last_dir_end) rodir_put(out, last_dir_end);
        char t[4096]; long k = lsys4(L_readlinkat, L_AT_FDCWD, pre, t, sizeof t - 1);
        if (k <= 0 || t[0] != '/') { if (final) return r; continue; }   /* relative targets: the host kernel follows them */
        size_t rest = l - i;
        if ((size_t)k + rest + 1 > sizeof t) return -36;
        memcpy(t + k, out + i, rest + 1);
        return relink(t, out, n, last, depth + 1);
    }
    if (cacheable && last_dir_end) rodir_put(out, last_dir_end);
    return r;
}

/* If dx.root/System is a symlink to <base>/System (a private root over a shared read-only root, e.g. spctl929.py or ci.py),
 * Linux /proc/self/fd/N resolves through the symlink to <base>/System/... and lstat("/System") sees a symlink instead of a
 * directory. Record <base> so dx_darwinpath/sealed_system strip it and dx_hostpath unwraps private-root delegation symlinks. */
static const char *base_root(size_t *outlen)
{
    static int done;
    static char base[4096];
    static size_t blen;
    if (!done) {
        done = 1;
        if (dx.root && dx.rootlen + 8 < sizeof base) {
            char sp[4096], tgt[4096];
            dx_snprintf(sp, sizeof sp, "%s/System", dx.root);
            long n = lsys4(L_readlinkat, L_AT_FDCWD, sp, tgt, sizeof tgt - 1);
            if (n > 7) {
                tgt[n] = 0;
                while (n > 1 && tgt[n - 1] == '/') tgt[--n] = 0;
                if (n > 7 && !strcmp(tgt + n - 7, "/System")) {
                    blen = (size_t)(n - 7);
                    memcpy(base, tgt, blen);
                    base[blen] = 0;
                }
            }
        }
    }
    if (outlen) *outlen = blen;
    return blen ? base : NULL;
}

static void unwrap_base_link(char *out, size_t n)
{
    size_t bl = 0;
    const char *b = base_root(&bl);
    if (!b || !under_root(out)) return;
    char tgt[4096];
    long k = lsys4(L_readlinkat, L_AT_FDCWD, out, tgt, sizeof tgt - 1);
    if (k <= 0) return;
    tgt[k] = 0;
    if (!strncmp(tgt, b, bl) && (tgt[bl] == '/' || !tgt[bl]) && (size_t)k + 1 <= n)
        memcpy(out, tgt, (size_t)k + 1);
}

/* 14.806: fixed-size direct-mapped cache of resolved immutable readonly-root paths
 * (dx.simroot and /System, /bin, /sbin, /usr excluding /usr/local) so repeated dx_hostpath /
 * dx_hostpath_follow calls skip 2-6 faccessat/newfstatat/readlinkat syscalls per lookup. */
#define ROPATH_SLOTS 2048
#define ROPATH_INMAX 320
#define ROPATH_OUTMAX 384
struct ropath_ent { u64 hash; u16 inlen, outlen; u8 last; char in[ROPATH_INMAX]; char out[ROPATH_OUTMAX]; };
static struct ropath_ent ropath_cache[ROPATH_SLOTS];

static int ropath_has_bad(const char *p)
{
    for (const u8 *q = (const u8 *)p; *q; q++) {
        if (*q >= 0xcc) return 1; /* NFD/NFC UTF-8: let hostpath0 handle normalisation */
        if (q[0] == '/' && q[1] == '.' && (!q[2] || q[2] == '/' || (q[2] == '.' && (!q[3] || q[3] == '/')))) return 1;
    }
    return 0;
}

static int ropath_sealed_prefix(const char *d)
{
    if (!strncmp(d, "/System", 7) && (d[7] == '/' || !d[7])) return 1;
    if (!strncmp(d, "/bin", 4) && (d[4] == '/' || !d[4])) return 1;
    if (!strncmp(d, "/sbin", 5) && (d[5] == '/' || !d[5])) return 1;
    if (!strncmp(d, "/usr", 4) && (d[4] == '/' || !d[4])) {
        const char *r = d + 4;
        while (*r == '/') r++;
        return strncmp(r, "local", 5) || (r[5] != '/' && r[5]);
    }
    return 0;
}

static int ropath_in_immutable(const char *d)
{
    if (!d || d[0] != '/' || ropath_has_bad(d)) return 0;
    if (under_simroot(d)) return 1;
    return ropath_sealed_prefix(d);
}

static int ropath_out_immutable(const char *out)
{
    if (!out || out[0] != '/' || ropath_has_bad(out)) return 0;
    if (under_simroot(out)) return 1;
    const char *d = dx_strip_root(out);
    if (d && ropath_sealed_prefix(d)) return 1;
    /* Missing Darwin /System/... path that fell back to /System/... (never exists on Linux host). */
    if (!strncmp(out, "/System/", 8)) return 1;
    return 0;
}

static int hostpath_cached(const char *d, char *out, size_t n, int last)
{
    size_t dl = 0;
    u64 h = 0;
    int can_cache = 0;
    if (ropath_in_immutable(d)) {
        dl = strlen(d);
        if (dl < ROPATH_INMAX) {
            can_cache = 1;
            h = rodir_hash(d, dl) ^ ((u64)last * 0x9e3779b97f4a7c15ull);
            if (!h) h = 1;
            dx_lock(&rodir_lk);
            struct ropath_ent *e = &ropath_cache[h & (ROPATH_SLOTS - 1)];
            if (__atomic_load_n(&e->hash, __ATOMIC_ACQUIRE) == h && e->last == (u8)last && e->inlen == (u16)dl && !memcmp(e->in, d, dl)) {
                size_t ol = e->outlen;
                if (ol + 1 <= n) {
                    memcpy(out, e->out, ol + 1);
                    dx_unlock(&rodir_lk);
                    return 0;
                }
                dx_unlock(&rodir_lk);
                return -36;
            }
            dx_unlock(&rodir_lk);
        }
    }
    int r = relink(d, out, n, last, 0);
    if (!r) {
        unwrap_base_link(out, n);
        if (can_cache && n >= ROPATH_OUTMAX && ropath_out_immutable(out)) {
            size_t ol = strlen(out);
            if (ol < ROPATH_OUTMAX) {
                dx_lock(&rodir_lk);
                struct ropath_ent *e = &ropath_cache[h & (ROPATH_SLOTS - 1)];
                __atomic_store_n(&e->hash, 0, __ATOMIC_RELAXED);
                __atomic_thread_fence(__ATOMIC_RELEASE);
                e->inlen = (u16)dl;
                e->outlen = (u16)ol;
                e->last = (u8)last;
                memcpy(e->in, d, dl);
                memcpy(e->out, out, ol + 1);
                __atomic_store_n(&e->hash, h, __ATOMIC_RELEASE);
                dx_unlock(&rodir_lk);
            }
        }
    }
    return r;
}

int dx_hostpath(const char *d, char *out, size_t n) { return hostpath_cached(d, out, n, 0); }
int dx_hostpath_follow(const char *d, char *out, size_t n) { return hostpath_cached(d, out, n, 1); }

int dx_hostpath_create(const char *d, char *out, size_t n) { return dx_hostpath(d, out, n); }

const char *dx_strip_root(const char *p)
{
    if (under_root(p)) return p + dx.rootlen;
    size_t bl = 0;
    const char *b = base_root(&bl);
    if (b && !strncmp(p, b, bl) && (p[bl] == '/' || !p[bl])) return p + bl;
    return NULL;
}

void dx_darwinpath(char *p)
{
    dx_tmp_unmap(p); /* 10.INIX-902 */
    const char *d = dx_strip_root(p);
    if (d) {
        if (!*d) { p[0] = '/'; p[1] = 0; }
        else memmove(p, d, strlen(d) + 1);
    }
}

/* makes the directory P (mode MODE) only when it is missing and its parent can be written; 0 when P exists or was made, -1 when it is missing
 * and was not made (a read-only root: EROFS, EACCES, a parent that access(W_OK) refuses). P is restored. */
static int mkmissing(char *p, unsigned mode)
{
    if (lsys4(L_faccessat, L_AT_FDCWD, p, 0, 0) == 0) return 0;
    size_t k = strlen(p);
    while (k > 0 && p[k - 1] != '/') k--;
    if (k < 2) return -1;
    p[k - 1] = 0;
    int w = lsys4(L_faccessat, L_AT_FDCWD, p, 2 /* W_OK */, 0);
    p[k - 1] = '/';
    if (w) return -1;
    return lsys3(L_mkdirat, L_AT_FDCWD, p, mode) ? -1 : 0;
}

/* 14.INIX-814: the per-user folders of Darwin's confstr (_CS_DARWIN_USER_TEMP_DIR /var/folders/XX/NAME/T/, _CS_DARWIN_USER_DIR .../0/,
 * _CS_DARWIN_USER_CACHE_DIR .../C/). The name is libsystem's dirhelper encoding, whose daemon is not here: the 20 bytes UUID + uid (the
 * uid's compatibility UUID FFFFEEEE-DDDD-CCCC-BBBB-AAAA + 8 hex digits of the uid, then the uid again, big-endian), 5 bits at a time from
 * the top in "0123456789_bcdfghjklmnpqrstvwxyz"; its first two characters are the directory XX. Uid 0 gives zz/zyxvpxvq6csfxvn_n0000000000000
 * and uid 1000 zz/zyxvpxvq6csfxvn_n00003x00000z8, as on a Mac. Without the folder confstr fails (WebKit exits 77, NSTemporaryDirectory
 * falls back to TMPDIR). A pulled CI root has files read-only but directories writable, so dxrun makes the folders of the uid it runs as
 * and of root, in a root that has a /var (mode 0700, the user's own, as on a Mac). It makes only the parts that are missing (stat first), and only
 * where the parent is writable (access W_OK): in a read-only root (EROFS, EACCES) it creates nothing and goes on, silently, and confstr then answers
 * for the folders that exist, or fails for those that do not. A failure is not an error. */
/* the 32-character name of uid's per-user folder (libsystem's dirhelper encoding, see above) */
static void user_folder_name(u32 uid, char nm[33])
{
    static const char enc[] = "0123456789_bcdfghjklmnpqrstvwxyz";
    u8 b[20] = {0xff, 0xff, 0xee, 0xee, 0xdd, 0xdd, 0xcc, 0xcc, 0xbb, 0xbb, 0xaa, 0xaa};
    for (int i = 0; i < 4; i++) b[12 + i] = b[16 + i] = (u8)(uid >> (24 - 8 * i));
    for (int i = 0; i < 32; i++) {
        int v = 0;
        for (int k = 0, bit = i * 5; k < 5; k++, bit++) v = v << 1 | (b[bit >> 3] >> (7 - (bit & 7)) & 1);
        nm[i] = enc[v];
    }
    nm[32] = 0;
}

/* 10.INIX-922: the per-user temp directory as the Mac's TMPDIR holds it ("/var/folders/XX/NAME/T/", the string confstr answers), for the first
 * Darwin process of a run whose host has no TMPDIR. NULL when the folder is not there or not writable (no root, no /var, a read-only root). */
const char *dx_user_tmpdir(void)
{
    static char d[96];
    char nm[33], p[4200];
    if (!dx.root || dx.rootlen + 80 > sizeof p) return NULL;
    user_folder_name((u32)lsys0(L_geteuid), nm);
    dx_snprintf(d, sizeof d, "/var/folders/%c%c/%s/T/", nm[0], nm[1], nm + 2);
    dx_snprintf(p, sizeof p, "%s%s", dx.root, d);
    return lsys4(L_faccessat, L_AT_FDCWD, p, 2 /* W_OK: a read-only root keeps the job's private /tmp */, 0) == 0 ? d : NULL;
}

static void userfolders(u32 uid)
{
    char nm[33], p[4096];
    user_folder_name(uid, nm);
    char xx[3] = {nm[0], nm[1], 0};   /* dx_snprintf has no precision */
    dx_snprintf(p, sizeof p, "%s/var/folders/%s/%s/T", dx.root, xx, nm + 2);
    size_t l = strlen(p) - 2;   /* ".../NAME" */
    for (size_t i = dx.rootlen + 1; i <= l; i++) {   /* var/folders, XX, NAME (var exists: dx_userfolders checked it) */
        if (p[i] != '/' && i != l) continue;
        char c = p[i]; p[i] = 0;
        int r = mkmissing(p, 0755);
        p[i] = c;
        if (r) return;
    }
    static const char sub[3] = {'T', '0', 'C'};
    for (int i = 0; i < 3; i++) { p[l + 1] = sub[i]; if (mkmissing(p, 0700)) return; }   /* ".../NAME/T", 0, C */
}

void dx_userfolders(void)
{
    char v[4096];
    if (!dx.root || dx.rootlen + 8 > sizeof v) return;
    dx_snprintf(v, sizeof v, "%s/var", dx.root);
    if (lsys4(L_faccessat, L_AT_FDCWD, v, 0, 0)) return;
    u32 uid = (u32)lsys0(L_geteuid);
    userfolders(uid);
    if (uid) userfolders(0);
}
