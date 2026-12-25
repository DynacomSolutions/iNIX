/* Process creation: fork, execve and posix_spawn. A Darwin program that runs another Darwin program gets a new
 * dxrun (under qemu-aarch64 when this one runs emulated); anything else is run as a host program. */
#include "dx.h"

#define SIGCHLD_L 17

static int is_macho(const char *hp)
{
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, hp, L_O_CLOEXEC, 0);
    if (fd < 0) return 0;
    u32 m = 0;
    lsys4(L_pread64, fd, &m, 4, 0);
    lsys1(L_close, fd);
    return m == 0xfeedfacf || m == 0xbebafeca || m == 0xbfbafeca;
}

static int is_script(const char *hp, char *interp, size_t n)
{
    int fd = (int)lsys4(L_openat, L_AT_FDCWD, hp, L_O_CLOEXEC, 0);
    if (fd < 0) return 0;
    char b[256]; long r = lsys4(L_pread64, fd, b, sizeof b - 1, 0);
    lsys1(L_close, fd);
    if (r < 3 || b[0] != '#' || b[1] != '!') return 0;
    b[r] = 0;
    char *s = b + 2; while (*s == ' ') s++;
    char *e = s; while (*e && *e != '\n' && *e != ' ') e++;
    *e = 0;
    dx_strlcpy(interp, s, n);
    return 1;
}

/* the environment for a Darwin child: ENVP plus any DXRUN_* setting of this dxrun that ENVP lacks (a program that builds
 * its child's environment from scratch, as ibtoold does for its agents, would otherwise lose the trace log or the qemu path) */
static char **child_env(char **ev, char **buf, int cap)
{
    int n = 0, m = 0;
    for (; ev && ev[n]; n++) if (n >= cap - 50) return ev;
    /* 10.INIX-622, 10.INIX-659: DXRUN_BOOTSTRAP and DXRUN_PORTS name the ports this process hands on now (dx_ports_prepare), not the ones
     * it started with */
#define INHERITED(e) (!strncmp((e), "DXRUN_BOOTSTRAP=", 16) || !strncmp((e), "DXRUN_PORTS=", 12) || !strncmp((e), "DXRUN_GDBSTOP=", 14) || !strncmp((e), "DXRUN_SUSPEND=", 14))
    for (int i = 0; i < n; i++) if (!INHERITED(ev[i])) buf[m++] = ev[i];
    int n0 = m;
    for (int j = 0; j < dx.nkeepenv; j++) {
        const char *k = dx.keepenv[j]; size_t l = 0; while (k[l] && k[l] != '=') l++;
        if (INHERITED(k)) continue;
        int have = 0;
        for (int i = 0; i < n0 && !have; i++) if (!strncmp(buf[i], k, l + 1)) have = 1;
        if (!have) buf[m++] = (char *)k;
    }
    for (int j = 0; j < dx.nchildenv && m < cap - 4; j++) {
        const char *k = dx.childenv[j]; size_t l = 0; while (k[l] && k[l] != '=') l++;
        int have = 0;
        for (int i = 0; i < m && !have; i++) if (!strncmp(buf[i], k, l + 1)) have = 1;
        if (!have) buf[m++] = (char *)k;
    }
#undef INHERITED
    if (dx.qemu && m < cap - 4) { /* 10.INIX-931: the child's qemu, as run.sh gives the first one; the child's dxrun hides it from its program */
        int have = 0;
        for (int i = 0; i < m && !have; i++) if (!strncmp(buf[i], "QEMU_LD_PREFIX=", 15)) have = 1;
        if (!have) buf[m++] = (char *)DX_QEMU_NOPATH;
    }
    if (!dx_ports_ready()) dx_ports_prepare(NULL); /* exec in this process; posix_spawn prepared before the child existed */
    for (int k = 0; k < 2; k++) { const char *e = dx_ports_env(k); if (e) buf[m++] = (char *)e; }
    buf[m] = NULL;
    return buf;
}

static char susp_env[40] = "DXRUN_SUSPEND=-1"; /* 10.INIX-850: f<N> names the descriptor the parent waits on */
/* 10.INIX-907: this process is a posix_spawn child between the clone and the exec: its dx_execve uses the gifts the parent prepared (prep, a
 * copy made under the parent's dx_spawn_lock) and never calls the broker, whose connection is still the parent's */
static int in_spawn_child;
static int spawn_susp; /* 10.INIX-750: the posix_spawn being made asked for POSIX_SPAWN_START_SUSPENDED without DXRUN_TASKPORTS */
/* ENVP plus KV, in BUF (ENVP may already be BUF) */
static char **env_plus(char **ev, char **buf, int cap, const char *kv)
{
    int ne = 0; while (ev && ev[ne]) ne++;
    if (ne + 2 > cap) return ev;
    if (ev != buf) { for (int j = 0; j <= ne; j++) buf[j] = ev ? ev[j] : NULL; ev = buf; }
    ev[ne] = (char *)kv; ev[ne + 1] = NULL;
    return ev;
}
static int spawn_gdb; /* 10.INIX-705: the posix_spawn being made asked for POSIX_SPAWN_START_SUSPENDED (DXRUN_TASKPORTS only) */
/* 10.INIX-777: a shell a Darwin program runs by name (Rust's Command::new("sh") searches PATH; a Linux PATH has /usr/bin, where the host's sh
 * is, before /bin) is the root's Darwin shell when the root has one: macOS keeps its shells in /bin only, and a host shell cannot run the
 * Mach-O programs the script names ("cannot execute binary file: Exec format error"). PATH is the Darwin path to run instead. */
static const char *darwin_shell(const char *path, char *buf, size_t n)
{
    static const char *const sh[] = { "sh", "bash", "dash", "zsh", "ksh", "csh", "tcsh" };
    const char *b;
    if (!strncmp(path, "/usr/bin/", 9)) b = path + 9;
    else if (!strncmp(path, "/bin/", 5)) b = path + 5;
    else return 0;
    int known = 0;
    for (size_t i = 0; i < sizeof sh / sizeof sh[0]; i++) if (!strcmp(b, sh[i])) known = 1;
    if (!known || !dx.root || dx.rootlen + 6 + strlen(b) >= n) return 0;
    memcpy(buf, dx.root, dx.rootlen); dx_snprintf(buf + dx.rootlen, n - dx.rootlen, "/bin/%s", b);
    if (!is_macho(buf)) return 0;
    dx_snprintf(buf, n, "/bin/%s", b);
    return buf;
}

static const char *env_val(char **ev, const char *key, size_t klen)
{
    for (int i = 0; ev && ev[i]; i++)
        if (!strncmp(ev[i], key, klen) && ev[i][klen] == '=') return ev[i] + klen + 1;
    return NULL;
}

static const char *child_qemu_tb_size(char **ev)
{
    const char *v = env_val(ev, "DXRUN_QEMU_TB_SIZE", 18);
    if (v) return *v ? v : NULL;
    v = env_val(ev, "QEMU_TB_SIZE", 12);
    if (v) return *v ? v : NULL;
    return dx.qemu_tb_size;
}

/* exec the Darwin path with the Darwin argv/envp; returns only on failure */
long dx_execve(const char *path, u64 argv, u64 envp)
{
    char hp[4096], dsh[4096];
    long e = dx_hostpath_follow(path, hp, sizeof hp);
    if (e) return e;
    /* 10.INIX-832: execve of a file without the execute permission fails EACCES (13), as on a Mac; it ran */
    { long x = lsys4(L_faccessat, L_AT_FDCWD, hp, 1 /* X_OK */, 0); if (x < 0) return -dx_errno(x); }
    if (!is_macho(hp) && darwin_shell(path, dsh, sizeof dsh)) {
        DX_TRACE(1, "dxrun: exec %s as the root's %s\n", path, dsh);
        path = dsh;
        dx_hostpath_follow(path, hp, sizeof hp);
    }
    char **av = (char **)argv, **ev0 = (char **)envp;
    static char *envbuf[4096];
    char **ev = ev0;
    int ac = 0; while (av && av[ac]) ac++;
    char *nav[ac + 16];
    int k = 0;
    char interp[256];
    /* exec in this process: the gifts are this call's to take back if exec fails. 10.INIX-907: under dx_spawn_lock, as a posix_spawn in
     * another thread uses the same prep; a posix_spawn child (in_spawn_child) has the gifts its parent prepared */
    int own = 0;
    if (is_macho(hp) || is_script(hp, interp, sizeof interp)) {
        if (!in_spawn_child) { own = 1; dx_lock(&dx_spawn_lock); }
        ev = child_env(ev0, envbuf, 4096);
    }
    const char *tb_size = child_qemu_tb_size(ev);
#define OWN_RECLAIM() do { if (own) { dx_ports_reclaim(); dx_unlock(&dx_spawn_lock); } } while (0)
    if (is_script(hp, interp, sizeof interp)) {
        char ih[4096];
        if (!dx_hostpath(interp, ih, sizeof ih) && is_macho(ih)) { /* a Darwin interpreter: dxrun INTERP SCRIPT ARGS */
            if (dx.qemu) { nav[k++] = (char *)dx.qemu; nav[k++] = "-cpu"; nav[k++] = (char *)dx.qemu_cpu; if (tb_size) { nav[k++] = "-tb-size"; nav[k++] = (char *)tb_size; } if (dx.qemu_plugin) { nav[k++] = "-plugin"; nav[k++] = (char *)dx.qemu_plugin; } }
            nav[k++] = (char *)dx.self_exe;
            if (dx.root) { nav[k++] = "-r"; nav[k++] = (char *)dx.root; }
            if (spawn_susp) ev = env_plus(ev, envbuf, 4096, susp_env);
            nav[k++] = "--"; nav[k++] = interp; nav[k++] = (char *)path;
            for (int i = 1; i < ac; i++) nav[k++] = av[i];
            nav[k] = NULL;
            long r = lsys3(L_execve, nav[0], nav, ev);
            OWN_RECLAIM();
            return -dx_errno(r);
        }
        /* a host interpreter: let Linux run the script */
    }
    if (is_macho(hp)) {
        if (dx.qemu) { nav[k++] = (char *)dx.qemu; nav[k++] = "-cpu"; nav[k++] = (char *)dx.qemu_cpu; if (tb_size) { nav[k++] = "-tb-size"; nav[k++] = (char *)tb_size; } if (dx.qemu_plugin) { nav[k++] = "-plugin"; nav[k++] = (char *)dx.qemu_plugin; } }
        /* 10.INIX-705: a POSIX_SPAWN_START_SUSPENDED child under DXRUN_TASKPORTS: qemu's gdb stub on DX_GDB_SOCK (pid for %d), waiting for the
         * debugger before the first instruction; the child's dxrun stops again before dyld (DXRUN_GDBSTOP), where the task counts as suspended */
        if (dx.qemu && spawn_gdb) {
            static char gdbsock[160]; /* 10.INIX-902: in the run folder when TMPDIR is set */
            dx_gdb_sock_fmt(gdbsock, sizeof gdbsock);
            nav[k++] = "-g"; nav[k++] = gdbsock;
            int ne = 0; while (ev[ne]) ne++;
            if (ev != envbuf) { for (int j = 0; j <= ne && j < 4094; j++) envbuf[j] = ev[j]; ev = envbuf; }
            if (ne < 4094) { ev[ne] = "DXRUN_GDBSTOP=1"; ev[ne + 1] = NULL; }
        }
        if (spawn_susp) ev = env_plus(ev, envbuf, 4096, susp_env);
        nav[k++] = (char *)dx.self_exe;
        if (dx.root) { nav[k++] = "-r"; nav[k++] = (char *)dx.root; }
        if (ac && av[0] && strcmp(av[0], path)) { nav[k++] = "-0"; nav[k++] = av[0]; } /* 10.INIX-777: argv[0] as the caller gave it */
        nav[k++] = "--";
        nav[k++] = (char *)path;
        for (int i = 1; i < ac; i++) nav[k++] = av[i];
        nav[k] = NULL;
        DX_TRACE(1, "dxrun: exec Darwin %s via %s\n", path, nav[0]);
        for (int i = 1; i < ac; i++) DX_TRACE(1, "    argv[%d] %s\n", i, av[i]);
        long r = lsys3(L_execve, nav[0], nav, ev);
        OWN_RECLAIM();
        return -dx_errno(r);
    }
    OWN_RECLAIM();
#undef OWN_RECLAIM
    DX_TRACE(1, "dxrun: exec host %s\n", hp);
    long r = lsys3(L_execve, hp, av, ev0);
    return -dx_errno(r);
}

/* 10.INIX-827: clone copies only the calling thread. A dxrun lock another thread holds at that moment stays held in the child for ever,
 * and the child takes some before it reaches exec: libSystem's fork-child set-up makes Mach traps (the IPC table lock), maps memory
 * (the address-space cursor) and uses kevent (the kevent tables), the posix_spawn file actions open files (the inode table, the allocator). The child then waits on the lock and keeps every inherited descriptor open
 * (other threads' pipe ends, close-on-exec only at exec), so their readers never see EOF either (consumer secure-fs: parallel tests whose
 * pre_exec makes Rust fork). As pthread_atfork does for a C library: take these locks before the clone, in the order the code nests them
 * (kevent tables, IPC table, shared ranges, inode table, allocator, address-space cursor; dx.h), and release them in the parent and in the child. */
static void fork_locks(int take)
{
    if (take) { dx_kq_atfork(1); dx_ipc_atfork(1); dx_share_atfork(1); dx_ino_atfork(1); dx_alloc_atfork(1); dx_va_atfork(1); dx_path_atfork(1); dx_fs_atfork(1); }
    else { dx_fs_atfork(0); dx_path_atfork(0); dx_va_atfork(0); dx_alloc_atfork(0); dx_ino_atfork(0); dx_share_atfork(0); dx_ipc_atfork(0); dx_kq_atfork(0); }
}
/* after the clone: both sides release the set; the child then resets any other lock a vanished thread held (dx_fork_reset_locks) */
static void fork_unlocks(long pid)
{
    fork_locks(0);
    if (pid == 0) dx_fork_reset_locks();
}

long dx_fork(u64 *ret1)
{
    dx_lock(&dx_spawn_lock); /* 10.INIX-907: prep is this fork's until the clone */
    if (dx.broker) dx_ports_prepare(NULL); /* 10.INIX-659: the child is a new task that inherits the special and registered ports */
    int copied[2], wait = dx_share_atfork(1) && lsys2(L_pipe2, copied, L_O_CLOEXEC) == 0; /* mo-4zvmmv: closes when the child has its copy of the shared ranges */
    dx_share_atfork(0);
    fork_locks(1);
    long pid = lsys5(L_clone, SIGCHLD_L, 0, 0, 0, 0);
    fork_unlocks(pid);
    if (pid == 0) dx_share_forked();
    if (wait) {
        char c; long n = -4;
        lsys1(L_close, copied[1]);
        while (pid > 0 && n == -4 /* EINTR */) n = lsys3(L_read, copied[0], &c, 1);
        lsys1(L_close, copied[0]);
    }
    if (pid < 0) { if (dx.broker) dx_ports_reclaim(); dx_unlock(&dx_spawn_lock); return -dx_errno(pid); }
    if (pid == 0) { /* the child has a copy of the lock, held: release it */
        dx.host_pid = (u32)lsys0(L_getpid);
        dx_thread_forked((int)dx.host_pid);
        dx_spawn_lock.v = 0;
        dx_commpage_forked();
        dx_broker_forked(); extern void dx_mktimer_forked(void); dx_mktimer_forked(); extern void dx_ctl_forked(void); dx_ctl_forked(); *ret1 = 1; return 0; } /* 10.INIX-850: its own control socket */
    if (dx.broker) dx_ports_done();
    dx_unlock(&dx_spawn_lock);
    *ret1 = 0;
    return pid;
}

/* the child half of posix_spawn: file actions, attributes, then exec */
static long spawn_child(const char *path, u64 adesc, u64 argv, u64 envp)
{
    u64 *ad = (u64 *)adesc;
    static u8 named[128]; /* descriptors the file actions gave the child, for POSIX_SPAWN_CLOEXEC_DEFAULT */
#define NAME_FD(f) do { if ((f) >= 0 && (f) < 1024) named[(f) >> 3] |= (u8)(1 << ((f) & 7)); } while (0)
    if (ad && ad[2] && ad[3]) {
        u8 *fa = (u8 *)ad[3];
        int count = *(int *)(fa + 4);
        for (int i = 0; i < count; i++) {
            u8 *x = fa + 8 + (size_t)i * 1040;
            int type = *(int *)x, fd = *(int *)(x + 4);
            if (type == 0) {         /* PSFA_OPEN */
                int of = *(int *)(x + 8), mode = *(u16 *)(x + 12);
                u64 a[4] = { (u64)(x + 14), (u64)of, (u64)mode, 0 };
                long nfd = dx_bsd(5 /* open */, a, &a[3], NULL);
                if (nfd < 0) lsys1(L_exit_group, 127);
                if (nfd != fd) { lsys3(L_dup3, nfd, fd, 0); lsys1(L_close, nfd); }
                NAME_FD(fd);
            } else if (type == 1) {  /* PSFA_CLOSE */
                lsys1(L_close, fd);
            } else if (type == 2) {  /* PSFA_DUP2 */
                int nfd = *(int *)(x + 8);
                if (nfd == fd) lsys3(L_fcntl, fd, 2, 0);
                else lsys3(L_dup3, fd, nfd, 0);
                NAME_FD(nfd);
            } else if (type == 3) {  /* PSFA_INHERIT: clear close-on-exec */
                lsys3(L_fcntl, fd, 2, 0);
                NAME_FD(fd);
            } else if (type == 5) {  /* PSFA_CHDIR */
                char hp[4096]; if (!dx_hostpath((char *)x + 8, hp, sizeof hp)) lsys1(L_chdir, hp);
            } else if (type == 6) {  /* PSFA_FCHDIR */
                lsys1(L_fchdir, fd);
            }
        }
    }
    if (ad && ad[0] && ad[1]) {
        u8 *at = (u8 *)ad[1];
        short fl = *(short *)at;
        if (fl & 0x0002) lsys2(L_setpgid, 0, *(int *)(at + 12));
        if ((fl & 0x0080) && dx.taskports && dx.qemu) spawn_gdb = 1; /* POSIX_SPAWN_START_SUSPENDED */
        else if (fl & 0x0080) spawn_susp = 1; /* 10.INIX-750 */
        if (fl & 0x0400) lsys0(L_setsid);
        if (fl & 0x0004) { /* SETSIGDEF */
            u32 set = *(u32 *)(at + 4);
            for (int s = 1; s < 32; s++) if (set & (1u << (s - 1))) {
                struct l_sigaction sa = { 0, 0, 0, 0 };
                int ls = dx_sig_to_linux(s);
                if (ls) lsys4(L_rt_sigaction, ls, &sa, 0, 8);
            }
        }
        if (fl & 0x0008) dx_sigprocmask(3 /* SIG_SETMASK */, (u64)(at + 8), 0);
        if (fl & 0x4000) /* CLOEXEC_DEFAULT: only what the actions named survives (a leaked pipe end means no EOF) */
            for (int f = 0; f < 1024; f++) if (!(named[f >> 3] & (1 << (f & 7)))) lsys3(L_fcntl, f, 2 /* F_SETFD */, 1);
    }
    return dx_execve(path, argv, envp);
}

/* 10.INIX-750: 1 when dx_execve(PATH) runs a Darwin program (a Mach-O, a script whose interpreter is one, or the root's shell for a shell
 * script): only that child's dxrun stops for POSIX_SPAWN_START_SUSPENDED */
static int runs_darwin(const char *path)
{
    char hp[4096], dsh[4096], interp[256], ih[4096];
    if (dx_hostpath_follow(path, hp, sizeof hp)) return 0;
    if (!is_macho(hp) && darwin_shell(path, dsh, sizeof dsh) && dx_hostpath_follow(dsh, hp, sizeof hp)) return 0;
    if (is_macho(hp)) return 1;
    return is_script(hp, interp, sizeof interp) && !dx_hostpath(interp, ih, sizeof ih) && is_macho(ih);
}

/* mo-jd0wzg: wait until Linux shows the command line of PID, a child whose exec has begun. execve closes the close-on-exec pipe before it sets
 * the new process's argument area, so for up to some milliseconds on a busy host /proc/PID/cmdline is empty although posix_spawn's pipe is at
 * its end. On a Mac the process is complete when posix_spawn returns. Here a caller that asked about it at once got "no such process"
 * (cs_path_of in bsd.c reads that file): task_info(TASK_AUDIT_TOKEN) failed for runningboardd, which then removed the job of the app it had
 * just started, and SpringBoard started the app a second time.
 * An empty command line has one other cause: the main thread has ended (state Z), with the process or before its other threads
 * (dispatch_main, 10.INIX-711). The exec is then long done and the file stays empty, so that ends the wait too. */
static void wait_cmdline(int pid)
{
    char p[64], b[1];
    dx_snprintf(p, sizeof p, "/proc/%d/cmdline", pid);
    for (;;) {
        long fd = lsys4(L_openat, L_AT_FDCWD, p, L_O_CLOEXEC, 0);
        if (fd < 0) return;
        long n = lsys3(L_read, fd, b, 1);
        lsys1(L_close, fd);
        if (n && n != -4) return; /* a first byte, or an error that another look would not change */
        struct dx_pstat st;
        if (dx_procstat(pid, &st) || st.state == 'Z' || st.state == 'X') return;
        struct l_timespec ts = { 0, 50000 };
        lsys2(L_nanosleep, &ts, 0);
    }
}

long dx_posix_spawn(u64 *a, u64 *ret)
{
    /* posix_spawn(pid_t *pid, const char *path, struct _posix_spawn_args_desc *ad, char **argv, char **envp) */
    u64 pidp = a[0], ad = a[2];
    const char *path = (const char *)a[1];
    char hp[4096];
    long e = dx_hostpath_follow(path, hp, sizeof hp);
    if (e) return e;
    /* 10.INIX-832: a file that exists but may not be run is EACCES (13), as on a Mac; it was ENOENT for every failure */
    { long x = lsys4(L_faccessat, L_AT_FDCWD, hp, 1 /* X_OK */, 0); if (x < 0) return -dx_errno(x); }
    /* a pipe with close-on-exec tells the parent whether exec failed */
    int pp[2];
    if (lsys2(L_pipe2, pp, L_O_CLOEXEC) < 0) return -24;
    /* 10.INIX-659: the inherited ports and the port actions (ad[4], ad[5]) are gifted before the child exists: it cannot use the broker */
    char interp[256];
    /* 10.INIX-907: also the root's Darwin shell that dx_execve runs for a host shell path: its child must get prepared gifts, not prepare them
     * itself on the parent's broker connection */
    int darwin = is_macho(hp) || is_script(hp, interp, sizeof interp) || runs_darwin(path);
    /* 12.INIX-693: the binary preferences (posix_spawnattr_setbinpref_np, psa_binprefs[4] at offset 16 of struct _posix_spawnattr,
     * bsd/sys/spawn_internal.h). `arch -x86_64` names x86_64 (0x01000007) alone. There is no translator here, so as on an Apple
     * silicon Mac without Rosetta, a list that names neither arm64 (0x0100000c) nor CPU_TYPE_ANY (-1) fails with EBADARCH (86),
     * "Bad CPU type in executable". */
    if (darwin && is_macho(hp) && ad && ((u64 *)ad)[0] && ((u64 *)ad)[1]) {
        const int *bp = (const int *)((u8 *)((u64 *)ad)[1] + 16); int named = 0, ok = 0;
        for (int i = 0; i < 4 && bp[i]; i++) { named = 1; if (bp[i] == 0x0100000c || bp[i] == -1) ok = 1; }
        if (named && !ok) { DX_TRACE(1, "dxrun: posix_spawn %s: binary preference %x, no arm64: EBADARCH\n", path, bp[0]); return -86; }
        /* 10.INIX-724: the cpu subtype preferences beside them (posix_spawnattr_setarchpref_np: psa_subcpuprefs[4], offset 112 of the
         * same struct; posix_spawnattr_init sets them to CPU_SUBTYPE_ANY). `arch -arm64e` names (arm64, CPU_SUBTYPE_ARM64E) alone and
         * `arch -arm64` names (arm64, CPU_SUBTYPE_ARM64_ALL) then (arm64, CPU_SUBTYPE_ARM64E). The program's slice must match one of them
         * by subtype or by ANY: on the Mac `arch -arm64e plain.arm64` fails with "Bad CPU type in executable" (EBADARCH) and `arch -arm64`
         * runs an arm64e executable. */
        if (named) {
            const int *sp = (const int *)((u8 *)((u64 *)ad)[1] + 112); int st = dx_macho_subtype(hp), hit = 0;
            for (int i = 0; i < 4 && bp[i]; i++) if ((bp[i] == 0x0100000c || bp[i] == -1) && (sp[i] == -1 || st < 0 || sp[i] == (st & 0x00ffffff))) hit = 1;
            DX_TRACE(1, "dxrun: posix_spawn %s: preferences %x/%x %x/%x, slice subtype %x: %s\n", path, bp[0], sp[0], bp[1], sp[1], st, hit ? "match" : "EBADARCH");
            if (!hit) return -86;
        }
    }
    if (darwin && is_macho(hp) && !dx_macho_arm64(hp)) return -86; /* x86_64 code only */
    /* POSIX_SPAWN_SETEXEC (0x40): the caller becomes the program, as execve, after the file actions and attributes (`arch` does this) */
    if (ad && ((u64 *)ad)[0] && ((u64 *)ad)[1] && (*(short *)((u64 *)ad)[1] & 0x0040)) {
        dx_snprintf(susp_env, sizeof susp_env, "DXRUN_SUSPEND=-1"); /* POSIX_SPAWN_SETEXEC: no parent waits */
        return spawn_child(path, ad, a[3], a[4]);
    }
    /* 10.INIX-907: prep is one per process. Four threads spawning at once each reset and refilled it between another's prepare and clone: a child
     * then had no gifts (prep.ready 0) and prepared its own on the parent's broker connection, crossing the parent's broker replies, so a
     * posix_spawn waited for ever. The lock holds from prepare to the clone; then the gifts are this call's (take), prep is free */
    struct dx_gifts gifts = { 0 };
    if (darwin) { dx_lock(&dx_spawn_lock); dx_ports_prepare((u64 *)ad); }
    /* 10.INIX-850: POSIX_SPAWN_START_SUSPENDED: posix_spawn returns once the child's dxrun holds the program mapped and stopped (main.c,
     * DXRUN_SUSPEND); it says so with one byte on this pipe (end of file: the child ended first). Not a stop signal, as on the Mac */
    int susp = ad && ((u64 *)ad)[0] && ((u64 *)ad)[1] && (*(short *)((u64 *)ad)[1] & 0x0080) && !(dx.taskports && dx.qemu) && runs_darwin(path);
    int sp[2] = { -1, -1 };
    if (susp) lsys2(L_pipe2, sp, L_O_CLOEXEC);
    fork_locks(1);
    long pid = lsys5(L_clone, SIGCHLD_L, 0, 0, 0, 0);
    fork_unlocks(pid);
    if (pid != 0 && darwin) { dx_ports_take(&gifts); dx_unlock(&dx_spawn_lock); }
    if (pid < 0) { if (darwin) dx_ports_give_back(&gifts); lsys1(L_close, pp[0]); lsys1(L_close, pp[1]); if (sp[0] >= 0) { lsys1(L_close, sp[0]); lsys1(L_close, sp[1]); } return -dx_errno(pid); }
    if (pid == 0) {
        dx.host_pid = (u32)lsys0(L_getpid);
        dx_thread_forked((int)dx.host_pid);
        in_spawn_child = 1; dx_spawn_lock.v = 0;
        lsys1(L_close, pp[0]);
        if (sp[0] >= 0) { lsys1(L_close, sp[0]); lsys3(L_fcntl, sp[1], 2 /* F_SETFD */, 0); }
        /* in the child, after the clone: written in the parent, a thread spawning beside this one could replace it before the clone, and
         * this child would name the other spawn's pipe (closed at exec): neither posix_spawn would ever see the byte */
        if (sp[1] >= 0) dx_snprintf(susp_env, sizeof susp_env, "DXRUN_SUSPEND=f%d", sp[1]);
        else dx_snprintf(susp_env, sizeof susp_env, "DXRUN_SUSPEND=-1");
        int err = (int)-spawn_child(path, ad, a[3], a[4]);
        lsys3(L_write, pp[1], &err, 4);
        lsys1(L_exit_group, 127);
    }
    lsys1(L_close, pp[1]);
    if (sp[1] >= 0) lsys1(L_close, sp[1]);
    int err = 0;
    long n;
    while ((n = lsys3(L_read, pp[0], &err, 4)) == -4) /* mo-jd0wzg: a signal (SIGCHLD of an earlier child) is not the end of the exec */
        continue;
    lsys1(L_close, pp[0]);
    if (n == 4) { int st; lsys4(L_wait4, pid, &st, 0, 0); if (darwin) dx_ports_give_back(&gifts); if (sp[0] >= 0) lsys1(L_close, sp[0]); return -err; }
    if (sp[0] >= 0) { u8 b; while (lsys3(L_read, sp[0], &b, 1) == -4)
            continue; lsys1(L_close, sp[0]); }
    if (darwin) wait_cmdline((int)pid);
    if (pidp) *(int *)pidp = (int)pid;
    *ret = 0;
    DX_TRACE(1, "dxrun: posix_spawn %s -> pid %ld\n", path, pid);
    return 0;
}
