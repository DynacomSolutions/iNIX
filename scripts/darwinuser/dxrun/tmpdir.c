/* 10.INIX-902: dxrun writes nothing to the host's /tmp or /var/tmp when TMPDIR is set.
 *
 * One run folder, DXRUN_TMP, holds everything that a Darwin /tmp, /var/tmp, /private/tmp or /private/var/tmp path and dxrun's own
 * short-lived sockets would put in the host's /tmp:
 *   DXRUN_TMP/tmp        Darwin /tmp and /private/tmp
 *   DXRUN_TMP/var-tmp    Darwin /var/tmp and /private/var/tmp
 *   DXRUN_TMP/gdb.PID    the gdb stub socket of a suspended child (10.INIX-705)
 *   DXRUN_TMP/s/         the short links of long local socket paths, when $XDG_RUNTIME_DIR is not set (net.c)
 * A dxrun that finds DXRUN_TMP in its host environment uses that folder as given and does not own it. The first dxrun of a process tree
 * (none set) makes $TMPDIR/dxrun.<its pid> (mode 0700) and hands DXRUN_TMP on to every child through dx.keepenv, so all dxrun processes of
 * the tree, and those they start, share one Darwin /tmp. The owner removes the folder when it exits (dx_tmp_cleanup, before exit_group).
 * The owner is found by name, not by memory: a Darwin exec keeps the pid and loses the process image, and the new image still owns
 * "dxrun.<its pid>". A caller that starts several dxrun trees for one session (scripts/darwinuser/simlaunch.py, session.sh, simctl.py,
 * simrun.sh) makes the folder itself, under another name, so that no tree owns it, and removes it when the session ends.
 *
 * Limits: a folder is not removed when its owner dies of a signal it cannot catch (SIGKILL, a qemu that timeout kills): the wrapper that
 * bounds the run (a trap, or a session's stop) removes it then. A child that outlives its owner (a daemon) finds the folder gone; a wrapper that
 * runs a long-lived daemon sets DXRUN_TMP itself and owns the folder.
 *
 * TMPDIR unset (or relative, or with ".."): nothing changes, the host's /tmp is used as before. A CI pod has a private /tmp for each pod. */
#include "dx.h"

extern const char *dx_getenv_host(char **envp, const char *k);
long dx_sun_short(const char *hp, char *out, size_t n, size_t extra);   /* net.c */

static char tdir[400];        /* the run folder; empty when off */
static size_t tlen;
static char kv[420];          /* "DXRUN_TMP=" + tdir, for dx.keepenv */
static char xdg[200];         /* $XDG_RUNTIME_DIR when it is a plain absolute path */
static int made_tmp, made_vtmp;

/* an absolute path without ".." and without a trailing slash (but "/"), copied to OUT */
static int plain_abs(const char *s, char *out, size_t n)
{
    if (!s || s[0] != '/') return 0;
    for (const char *p = s; *p; p++) if (p[0] == '/' && p[1] == '.' && p[2] == '.' && (p[3] == '/' || !p[3])) return 0;
    size_t l = strlen(s);
    while (l > 1 && s[l - 1] == '/') l--;
    if (l + 1 > n) return 0;
    memcpy(out, s, l); out[l] = 0;
    return 1;
}

void dx_tmp_init(char **envp)
{
    const char *v = dx_getenv_host(envp, "DXRUN_TMP");
    char x[200];
    if (plain_abs(dx_getenv_host(envp, "XDG_RUNTIME_DIR"), x, sizeof x) && strlen(x) > 1) dx_strlcpy(xdg, x, sizeof xdg);
    if (v && *v) {
        /* given by a caller: used as it is, not owned. A value that is not a plain absolute path turns the mapping off. */
        if (!plain_abs(v, tdir, sizeof tdir - 40)) { tdir[0] = 0; return; }
        tlen = strlen(tdir);
        lsys3(L_mkdirat, L_AT_FDCWD, tdir, 0700);
        return;
    }
    char t[300];
    if (!plain_abs(dx_getenv_host(envp, "TMPDIR"), t, sizeof t)) return;
    /* 10.INIX-922: a TMPDIR of the Darwin per-user folder (a parent dxrun gave it to its program, and the program to this child) names a
     * Darwin path under the root, not a host folder to make a run folder in */
    if (!strncmp(t, "/var/folders/", 13)) return;
    if (dx_snprintf(tdir, sizeof tdir - 40, "%s/dxrun.%ld", !strcmp(t, "/") ? "" : t, lsys0(L_getpid)) >= (int)sizeof tdir - 40) { tdir[0] = 0; return; }
    long r = lsys3(L_mkdirat, L_AT_FDCWD, tdir, 0700);
    if (r < 0 && r != -17 /* EEXIST: a leftover of a dead process with this pid; it is ours by name */) { tdir[0] = 0; return; }
    tlen = strlen(tdir);
    dx_snprintf(kv, sizeof kv, "DXRUN_TMP=%s", tdir);
    if (dx.nkeepenv < (int)(sizeof dx.keepenv / sizeof dx.keepenv[0])) dx.keepenv[dx.nkeepenv++] = kv;
}

const char *dx_tmp_dir(void) { return tdir[0] ? tdir : NULL; }
const char *dx_tmp_xdg(void) { return tdir[0] && xdg[0] ? xdg : NULL; }   /* only in the mode of this file: TMPDIR or DXRUN_TMP was set */

/* the folder is ours when its name is dxrun.<our pid> */
static int owner(void)
{
    char want[32]; int w = dx_snprintf(want, sizeof want, "/dxrun.%ld", lsys0(L_getpid));
    return tdir[0] && tlen >= (size_t)w && !strcmp(tdir + tlen - w, want);
}

/* remove the entries of directory DFD (closed here) and what is below them; links are removed, never followed */
static void rmdir_contents(int dfd, int depth)
{
    u8 lb[1024];
    long r;
    /* removing entries while the stream is read can skip some: read again from the start, at most three times (an entry that cannot be removed stays) */
    for (int pass = 0; pass < 3; pass++) {
        int any = 0;
        lsys3(L_lseek, dfd, 0, 0);
        while ((r = lsys3(L_getdents64, dfd, lb, sizeof lb)) > 0) {
            for (long q = 0; q < r; q += *(u16 *)(lb + q + 16)) {
                const char *nm = (const char *)lb + q + 19;
                if (nm[0] == '.' && (!nm[1] || (nm[1] == '.' && !nm[2]))) continue;
                any = 1;
                if (lb[q + 18] != 4 /* DT_DIR */ && lb[q + 18] != 0 /* unknown */) { lsys3(L_unlinkat, dfd, nm, 0); continue; }
                long sub = depth < 12 ? lsys4(L_openat, dfd, nm, L_O_DIRECTORY | L_O_NOFOLLOW | L_O_CLOEXEC, 0) : -1;
                if (sub >= 0) { rmdir_contents((int)sub, depth + 1); lsys3(L_unlinkat, dfd, nm, L_AT_REMOVEDIR); }
                else lsys3(L_unlinkat, dfd, nm, 0);
            }
        }
        if (!any) break;
    }
    lsys1(L_close, dfd);
}

/* the short links that point into the run folder (net.c, $XDG_RUNTIME_DIR/dxrun-sun) go with it */
static void rm_xdg_links(void)
{
    if (!xdg[0]) return;
    char d[300]; dx_snprintf(d, sizeof d, "%s/dxrun-sun", xdg);
    long fd = lsys4(L_openat, L_AT_FDCWD, d, L_O_DIRECTORY | L_O_NOFOLLOW | L_O_CLOEXEC, 0);
    if (fd < 0) return;
    u8 lb[1024]; long r;
    while ((r = lsys3(L_getdents64, fd, lb, sizeof lb)) > 0)
        for (long q = 0; q < r; q += *(u16 *)(lb + q + 16)) {
            const char *nm = (const char *)lb + q + 19;
            if (lb[q + 18] != 10 /* DT_LNK */) continue;
            char t[460]; long k = lsys4(L_readlinkat, fd, nm, t, sizeof t - 1);
            if (k >= (long)tlen) { t[k] = 0; if (!strncmp(t, tdir, tlen) && (t[tlen] == '/' || !t[tlen])) lsys3(L_unlinkat, fd, nm, 0); } /* the folder itself (gdb) or below it */
        }
    lsys1(L_close, fd);
}

void dx_tmp_cleanup(void)
{
    if (!owner()) return;
    rm_xdg_links();
    long fd = lsys4(L_openat, L_AT_FDCWD, tdir, L_O_DIRECTORY | L_O_NOFOLLOW | L_O_CLOEXEC, 0);
    if (fd >= 0) rmdir_contents((int)fd, 0);
    lsys3(L_unlinkat, L_AT_FDCWD, tdir, L_AT_REMOVEDIR);
    tdir[0] = 0;
}

/* the part of Darwin path D that follows prefix P (a whole path component), or NULL */
static const char *after(const char *d, const char *p)
{
    size_t l = strlen(p);
    if (strncmp(d, p, l) || (d[l] && d[l] != '/')) return NULL;
    return d + l;
}

/* Darwin /tmp, /var/tmp and their /private spellings -> the run folder; 1 when mapped (OUT holds the host path), 0 otherwise, -36 when OUT is too small */
int dx_tmp_map(const char *d, char *out, size_t n)
{
    if (!tdir[0] || !d) return 0;
    const char *rest, *sub;
    if (!strncmp(d, "/private/", 9)) d += 8;
    if ((rest = after(d, "/tmp"))) sub = "tmp";
    else if ((rest = after(d, "/var/tmp"))) sub = "var-tmp";
    else return 0;
    int *made = sub[0] == 't' ? &made_tmp : &made_vtmp;
    if (dx_snprintf(out, n, "%s/%s%s", tdir, sub, rest) >= (int)n) return -36;
    if (!*made) {
        char dir[420]; dx_snprintf(dir, sizeof dir, "%s/%s", tdir, sub);
        lsys3(L_mkdirat, L_AT_FDCWD, dir, 01777);   /* the run folder is 0700: the sticky mode only keeps Darwin's own expectation */
        *made = 1;
    }
    return 1;
}

/* A session can expose a host work directory under /tmp by linking its mapped
 * path back to the identical host path. realpath uses getattrlist with
 * FSOPT_NOFOLLOW on each component. Reporting this bridge as a link sends
 * realpath back to the same Darwin path until it fails with ELOOP. */
void dx_tmp_bridge_attrs(const char *dpath, const char *hpath, struct l_stat *st)
{
    if (!tdir[0] || (st->st_mode & 0170000) != 0120000) return;
    const char *mapped = after(hpath, tdir);
    if (!mapped) return;
    if (!strncmp(dpath, "/private/", 9)) dpath += 8;
    const char *rest = after(dpath, "/tmp");
    const char *host_rest = after(mapped, "/tmp");
    if (!rest) {
        rest = after(dpath, "/var/tmp");
        host_rest = after(mapped, "/var-tmp");
    }
    if (!rest || !*rest || !host_rest || strcmp(rest, host_rest)) return;

    char target[4096];
    size_t len = strlen(dpath);
    long n = lsys4(L_readlinkat, L_AT_FDCWD, hpath, target, sizeof target);
    if (n >= (long)sizeof target) return;
    while (n > 1 && target[n - 1] == '/') --n;
    if (n != (long)len || memcmp(target, dpath, len)) return;

    struct l_stat dir;
    if (lsys4(L_newfstatat, L_AT_FDCWD, hpath, &dir, 0) == 0 && (dir.st_mode & 0170000) == 0040000)
        *st = dir;
}

/* a host path below the run folder -> the Darwin path, in place */
void dx_tmp_unmap(char *p)
{
    if (!tdir[0] || strncmp(p, tdir, tlen) || p[tlen] != '/') return;
    const char *rest;
    if ((rest = after(p + tlen + 1, "tmp"))) { size_t l = strlen(rest); memmove(p + 4, rest, l + 1); memcpy(p, "/tmp", 4); }
    else if ((rest = after(p + tlen + 1, "var-tmp"))) { size_t l = strlen(rest); memmove(p + 8, rest, l + 1); memcpy(p, "/var/tmp", 8); }
}

/* the gdb stub's socket (10.INIX-705). dx_gdb_sock_fmt gives the argument for qemu's -g, with the literal "%d" that qemu replaces by its pid;
 * dx_gdb_sock_pid gives the same path for a known pid (what the debugger connects to). With a run folder the socket is DXRUN_TMP/gdb.PID. A
 * sun_path holds 107 bytes: when the folder's path is too long for it (a pid has up to 7 digits), the socket is named through a short link to the
 * folder (net.c), and when no short link can be made, in /tmp as before. */
int dx_gdb_sock_fmt(char *out, size_t n)
{
    if (tdir[0]) {
        char full[460];
        dx_snprintf(full, sizeof full, "%s/gdb.%s", tdir, "%d");
        if (strlen(full) + 6 < 108) { dx_strlcpy(out, full, n); return 0; }
        if (dx_sun_short(full, out, n, 6) == 0) return 0;
    }
    dx_strlcpy(out, DX_GDB_SOCK, n);
    return 0;
}

int dx_gdb_sock_pid(int pid, char *out, size_t n)
{
    char f[460]; dx_gdb_sock_fmt(f, sizeof f);
    char *pc = strchr(f, '%');
    if (!pc) return -1;
    *pc = 0;
    return dx_snprintf(out, n, "%s%d%s", f, pid, pc + 2) < (int)n ? 0 : -1;
}
