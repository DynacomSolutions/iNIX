/* 10.INIX-666: a macOS bootstrap stand-in for LaunchServices under dxrun + machbroker. It owns a bootstrap port and
 * sets it as TASK_BOOTSTRAP_PORT, so the programs it spawns inherit it, logs every message that arrives on it, and
 * answers the two libxpc requests that LaunchServices needs: a service's listener check-in and a client's look-up
 * of a service name. Everything else is refused by destroying the request, so the client sees its reply right die.
 *   lshost SERVICE ARG... [-- CLIENT ARG...]...
 * The service starts at once; each client starts in turn, after LSHOST_AFTER check-ins (default 1) and after the
 * client before it exited. It ends when the last client exits (and stops the service), or with the service when
 * there are no clients.
 *   LSHOST_NAMES   comma-separated name prefixes it serves (default the lsd services); NAME$ serves that name only
 *   LSHOST_QUIET   1: log one line per message instead of a hex dump; 2+: also suppress msg id, look-up and repeat unknown lines
 *   LSHOST_SERVICES  the first N command groups are services, all started at once (default 1; 12.INIX-677: syspolicyd
 *                  with trustd); the run ends when the last client exits, or when a service exits with no client running
 *   LSHOST_ALIAS   "A=B,...": a look-up of A is answered with the service checked in as B
 *   LSHOST_DELAY   seconds to wait after those check-ins before the first client (a service that checks in early but
 *                  serves later, as lsd does while it loads its store under a slow trace)
 * 10.INIX-670: libxpc only accepts a check-in or look-up reply that comes from launchd, as root, and that names the
 * requester back ("rec_execcnt" = its audit pidversion, "req_pid" = its pid); without them every connection reports
 * "Connection invalid". Run lshost with DXRUN_LAUNCHD set to its own program path, so dxrun gives its messages
 * launchd's audit identity, and it adds the two keys from the request's audit trailer.
 * 10.INIX-699, for a simulator device (scripts/darwinuser/simctl.py launch, tvOS backboardd):
 *   a command group may start with NAME=VALUE words: they are set in that program's environment only (launchd's per-job
 *   EnvironmentVariables); LSHOST_* never reaches a program started here
 *   LSHOST_AFTER_NAME  clients wait for the check-in of this name instead of LSHOST_AFTER check-ins
 *   LSHOST_XPC_FLAGS   the XPC_FLAGS each program starts with (below)
 *   LSHOST_LOG     a file for lshost's own lines and the services' output; clients keep lshost's stdout and stderr (10.INIX-770:
 *                  `simctl launch --console-pty` shows only the app's output, not backboardd's)
 *   LSHOST_CLIENT_APP  a bundle identifier: the job of that app that runningboardd submits (0x3e8) also keeps lshost's stdout and stderr, as
 *                  `simctl launch --console` shows the output of an app that the shell opened (mo-4zvmmv: watchOS's UI test runner)
 * 10.INIX-730, for a shell's steps run one after the other (scripts/gatekeeper/live730.py; the Darwin root has no shell):
 *   LSHOST_GAP     seconds between a client's exit and the next client's start (`sleep 5` between two steps)
 *   LSHOST_CLIENT_TIMEOUT  a client still running after this many seconds gets SIGTERM, then SIGKILL 5 s later; its status is logged
 *   LSHOST_FINAL_AFTER_NAME  start the last client only after the previous client succeeds and this service checks in
 * mo-jd0wzg, for a service that empties a folder at its start, which other services use (simlaunch.py staging_gate):
 *   LSHOST_UNTIL_GONE  "LABEL=PATH": once the service LABEL has started, no further program starts until PATH is gone or LABEL has ended
 * Built for a tvOS or watchOS simulator with -D__TVOS_PROHIBITED= -D__TVOS_UNAVAILABLE= (or the WATCHOS pair): the SDK marks
 * mach_msg, task_set_special_port and posix_spawn unavailable there, though the simulator's libSystem has them. */
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <signal.h>
#include <TargetConditionals.h>
#if TARGET_OS_TV || TARGET_OS_WATCH
#define posix_spawn lshost_posix_spawn_unavailable_
#define posix_spawnattr_init lshost_posix_spawnattr_init_unavailable_
#define posix_spawnattr_setflags lshost_posix_spawnattr_setflags_unavailable_
#define posix_spawnattr_destroy lshost_posix_spawnattr_destroy_unavailable_
#endif
#include <spawn.h>
#if TARGET_OS_TV || TARGET_OS_WATCH
#undef posix_spawn
#undef posix_spawnattr_init
#undef posix_spawnattr_setflags
#undef posix_spawnattr_destroy
int posix_spawn(pid_t *, const char *, const posix_spawn_file_actions_t *, const posix_spawnattr_t *, char *const[], char *const[]) __asm("_posix_spawn");
/* 10.INIX-926: the watchOS SDK marks the attribute calls unavailable too (the simulator's libSystem has them) */
int posix_spawnattr_init(posix_spawnattr_t *) __asm("_posix_spawnattr_init");
int posix_spawnattr_setflags(posix_spawnattr_t *, short) __asm("_posix_spawnattr_setflags");
int posix_spawnattr_destroy(posix_spawnattr_t *) __asm("_posix_spawnattr_destroy");
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#include <TargetConditionals.h>
#include <dirent.h>
#include <fcntl.h>
#include <errno.h>
#include <limits.h>

/* 10.INIX-694: built for the watchOS simulator, as the launchd stand-in of a booted device (simctl.py). The watchOS SDK marks these
 * calls unavailable, but the watchOS simulator's libSystem exports them (libSystem.B.tbd); they are reached under their own symbol
 * names. */
#if TARGET_OS_WATCH || TARGET_OS_TV
extern mach_msg_return_t lshost_mach_msg(mach_msg_header_t *, mach_msg_option_t, mach_msg_size_t, mach_msg_size_t, mach_port_name_t,
                                         mach_msg_timeout_t, mach_port_name_t) __asm("_mach_msg");
extern void lshost_mach_msg_destroy(mach_msg_header_t *) __asm("_mach_msg_destroy");
extern kern_return_t lshost_task_set_special_port(task_t, int, mach_port_t) __asm("_task_set_special_port");
extern int lshost_posix_spawn(pid_t *, const char *, const posix_spawn_file_actions_t *, const posix_spawnattr_t *, char *const[],
                              char *const[]) __asm("_posix_spawn");
#define mach_msg lshost_mach_msg
#define mach_msg_destroy lshost_mach_msg_destroy
#define task_set_special_port lshost_task_set_special_port
extern int lshost_fa_init(posix_spawn_file_actions_t *) __asm("_posix_spawn_file_actions_init");
extern int lshost_fa_addopen(posix_spawn_file_actions_t *, int, const char *, int, mode_t) __asm("_posix_spawn_file_actions_addopen");
extern int lshost_fa_adddup2(posix_spawn_file_actions_t *, int, int) __asm("_posix_spawn_file_actions_adddup2");
extern int lshost_fa_destroy(posix_spawn_file_actions_t *) __asm("_posix_spawn_file_actions_destroy");
#define posix_spawn lshost_posix_spawn
#define posix_spawn_file_actions_init lshost_fa_init
#define posix_spawn_file_actions_addopen lshost_fa_addopen
#define posix_spawn_file_actions_adddup2 lshost_fa_adddup2
#define posix_spawn_file_actions_destroy lshost_fa_destroy
#endif

extern char **environ;
static mach_port_t g_boot, g_set, g_pd_port; /* g_set: the bootstrap port, g_pd_port and the sink ports (LSHOST_SINK), 10.INIX-694, mo-76p7c2 */

/* the request and reply ids, as the requests show them: 0x40000000 marks an xpc_pipe routine, the low bits name it */
#define ROUTINE_LOOKUP  0x40000324  /* {handle, flags, name, type 1, lookup-handle}: a client wants a send right */
#define ROUTINE_LOOKUP_EXT 0x4000032c /* {handle, flags, name, ...}: PlugInKit / XPC service look-up */
#define ROUTINE_LOOKUP_DOMAIN 0x400000cf  /* the look-up that pairs with ROUTINE_CHECKIN_DOMAIN (12.INIX-677: trustd and syspolicyd find com.apple.SecurityServer so) */
#define ROUTINE_CHECKIN 0x40000325  /* {handle, flags, name, type 6}: a listener wants the receive right (flags & 0x20: launch_activate_socket, 14.INIX-813) */
#define BOOTSTRAP_FLAG_PER_PID 0x1ULL
#define CHECKIN_FLAG_EVENT 0x10ULL  /* 14.INIX-838: flags bit on ROUTINE_CHECKIN for xpc_set_event_stream_handler */
#define ROUTINE_CHECKIN_DOMAIN 0x400000ce  /* {handle, flags, name, type 7, domain-port}: a MachServices check-in that names its
                                             * domain by a port (12.INIX-677: syspolicyd's com.apple.security.AppleSystemPolicy.mig) */
#define ROUTINE_REGISTER 0x400000cc /* {handle, flags, name, type, port}: bootstrap_register2 dynamic Mach send-right registration (14.INIX-813) */
#define REPLY_ID        0x20000000  /* the id libxpc gives replies on its connections */

static int lshost_quiet(void)
{
    const char *v = getenv("LSHOST_QUIET");
    if (!v || !*v) return 0;
    int n = atoi(v);
    return n > 0 ? n : 1;
}

static void hexdump(const unsigned char *p, unsigned n)
{
    for (unsigned i = 0; i < n; i += 16) {
        fprintf(stderr, "  %04x:", i);
        for (unsigned j = 0; j < 16 && i + j < n; j++) fprintf(stderr, " %02x", p[i + j]);
        fprintf(stderr, "  ");
        for (unsigned j = 0; j < 16 && i + j < n; j++) fputc(p[i + j] >= 32 && p[i + j] < 127 ? p[i + j] : '.', stderr);
        fputc('\n', stderr);
    }
}

/* the names served: a port is made on the first check-in or look-up, so a client that looks a name up before the
 * service has checked in gets a send right whose messages wait until the receive right moves to the service */
#define MAXSVC 1024  /* 14.INIX-830: the loaded jobs' MachServices too (an entry is made on a look-up or check-in only) */
static struct {
    char name[192];
    mach_port_t port;
    int moved;
    unsigned cpid;  /* who checked it in (14.INIX-830) */
    unsigned scope_pid;  /* zero for services in the global namespace */
    int loaded_job;  /* index in lj, or -1 */
    unsigned char nonlaunching;  /* cached _ExperimentalNonLaunching match */
    unsigned char pd_armed;      /* mo-76p7c2: MACH_NOTIFY_PORT_DESTROYED registered on g_pd_port */
} reg[MAXSVC];
static int nreg, ncheckin, after_name_seen;
static int g_ind_e = -1;  /* 14.INIX-812: the entry of IndigoHIDRegistrationPort (LSHOST_INDIGO) */
static int g_rendezvous_e = -1;  /* mo-9mom7r: com.apple.xpc.sim.launchd.rendezvous port in g_set */

/* 10.INIX-694: LSHOST_SINK "NAME,...": names lshost answers a look-up of with a port it keeps and whose messages it discards. A simulator
 * process's logging looks com.apple.diagnosticd up again for every message while the name is unknown (lsd: over 500000 look-ups while it
 * builds its database); diagnosticd itself is not part of this stand-in. */
static int is_indigo(const char *n) { return getenv("LSHOST_INDIGO") && !strcmp(n, "IndigoHIDRegistrationPort"); }  /* 14.INIX-812 */
/* 14.INIX-936: the Mac-like host HID service (a dead receive right is reset, a second check-in is refused with 1103, nothing is faked) needs the Indigo
 * spool of a simulator input lane (simlaunch.py sets LSHOST_INDIGO). Every other lane keeps the earlier sink behaviour, so that ws821 and the LaunchServices
 * lanes see no change */
static int hid_live(void) { return getenv("LSHOST_INDIGO") != NULL; }
/* mo-4zvmmv: LSHOST_NOROUTINE "NAME,...": MIG services whose name exists and that know no routine: each request gets MIG_BAD_ID (refuse_routine). In a simulator IOKit only
 * looks com.apple.PowerManagement.control up for a power assertion (published IOPMAssertions.c), but the list of batteries is a request, and visionOS's shell waits for the
 * answer on its main thread: a sink held it for ever. */
static int in_list(const char *list, const char *n);
static int is_noroutine(const char *n) { return in_list(getenv("LSHOST_NOROUTINE"), n); }
static int is_sink(const char *n)
{
    if (is_indigo(n)) return 1;  /* kept like a sink: its port is in the port set, serve_one gives its messages to indigo_register */
    if (is_noroutine(n)) return 1;  /* and here to refuse_routine */
    /* 14.INIX-936: without the Indigo spool (every lane but the simulator input lanes) the host HID service stays a sink, as before */
    if (!hid_live() && !strcmp(n, "com.apple.iohideventsystem")) return 1;
    if (!strcmp(n, "com.apple.xpc.sim.launchd.rendezvous")) return 1;
    const char *p = getenv("LSHOST_SINK");
    while (p && *p) {
        const char *c = strchr(p, ','); size_t l = c ? (size_t)(c - p) : strlen(p);
        if (l && strlen(n) == l && !strncmp(n, p, l)) return 1;
        if (!c) break;
        p = c + 1;
    }
    return 0;
}

static int ljob_of_name(const char *n);
static int ljob_is_nonlaunching(int i, const char *n);
static int is_xsvc(const char *n);
static int is_app_service(const char *n);
/* the jobs that are a platform's system shell: iOS, tvOS, watchOS and visionOS (mo-4zvmmv) */
static int is_system_shell(const char *label)
{
    static const char *const shells[] = { "com.apple.SpringBoard", "com.apple.PineBoard", "com.apple.Carousel", "com.apple.SurfBoard" };
    for (unsigned i = 0; i < sizeof shells / sizeof *shells; i++) if (!strcmp(label, shells[i])) return 1;
    return 0;
}

static int served(const char *n)
{
    if (is_sink(n)) return 1;
    if (ljob_of_name(n) >= 0) return 1;  /* 14.INIX-830: a MachServices name of a loaded job (its plist; launchd registers it at load) */
    if (is_app_service(n)) return 1;
    const char *pre = getenv("LSHOST_NAMES");
    if (!pre) pre = "com.apple.lsd.,com.apple.security.translocation";
    while (*pre) {
        const char *c = strchr(pre, ','); size_t l = c ? (size_t)(c - pre) : strlen(pre);
        if (l > 1 && pre[l - 1] == '$') { if (strlen(n) == l - 1 && !strncmp(n, pre, l - 1)) return 1; } /* NAME$: that name only */
        else if (l && !strncmp(n, pre, l)) return 1;
        if (!c) break;
        pre = c + 1;
    }
    return 0;
}

/* LSHOST_ALIAS "A=B,...": a look-up of A gets the service checked in as B (12.INIX-677: a client that is not root looks up
 * com.apple.trustd.agent, the per-user trustd, but here only the system trustd runs, as launchd's user domain would not exist) */
static const char *alias(const char *n)
{
    static char out[128];
    const char *p = getenv("LSHOST_ALIAS");
    while (p && *p) {
        const char *eq = strchr(p, '='), *c = strchr(p, ',');
        if (!eq || (c && c < eq)) break;
        size_t l = (size_t)(eq - p), rl = c ? (size_t)(c - eq - 1) : strlen(eq + 1);
        if (strlen(n) == l && !strncmp(n, p, l) && rl < sizeof out) { memcpy(out, eq + 1, rl); out[rl] = 0; return out; }
        if (!c) break;
        p = c + 1;
    }
    return n;
}

/* 10.INIX-859: the device's diagnosticd writes its filter, <device data>/Library/Preferences/Logging/com.apple.diagnosticd.filter.plist, when it
 * starts at boot, before any app, and again at each start (it replaces the file: a new inode). The bytes are always these 62 (binary plist
 * {global = 0x900070000}, sha256 d99102bf...; xctest-oracle runs 44117997385 and 44193046982, docs/research/artifacts/inix-859). libtrace reads
 * the file and turns debug messages off; without it lsd sent every debug message (R3 run 61: half of lsd's CPU). Every Mac device has it, whatever
 * else runs. diagnosticd is not part of this stand-in (at most a sink, in the launchservices job set), so lshost, which starts the device's jobs
 * as its launchd, writes the file at its own start into the device data, SIMULATOR_SHARED_RESOURCES_DIRECTORY (set only for a simulated device). */
static const unsigned char diag_filter[62] = {
    0x62, 0x70, 0x6c, 0x69, 0x73, 0x74, 0x30, 0x30, 0xd1, 0x01, 0x02, 0x56, 0x67, 0x6c, 0x6f, 0x62, 0x61, 0x6c, 0x13, 0x00, 0x00,
    0x00, 0x09, 0x00, 0x07, 0x00, 0x00, 0x08, 0x0b, 0x12, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00,
    0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1b };
static void diag_filter_write(void)
{
    const char *d = getenv("SIMULATOR_SHARED_RESOURCES_DIRECTORY");
    if (!d || !*d) return;
    char dir[1024], f[1100], t[1100];
    snprintf(dir, sizeof dir, "%s/Library/Preferences", d); mkdir(dir, 0755);
    snprintf(dir, sizeof dir, "%s/Library/Preferences/Logging", d); mkdir(dir, 0755);
    snprintf(f, sizeof f, "%s/com.apple.diagnosticd.filter.plist", dir); snprintf(t, sizeof t, "%s.%d", f, (int)getpid());
    int fd = open(t, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0644), ok = fd >= 0;
    if (ok) { ok = write(fd, diag_filter, sizeof diag_filter) == (ssize_t)sizeof diag_filter; ok = !close(fd) && ok && !rename(t, f); }
    if (!ok) { fprintf(stderr, "lshost: cannot write %s: %d\n", f, errno); unlink(t); }
}

static int find_scoped_reg(const char *n, unsigned scope_pid)
{
    for (int i = 0; i < nreg; i++)
        if (reg[i].scope_pid == scope_pid && !strcmp(reg[i].name, n)) return i;
    return -1;
}

static int find_reg(const char *n)
{
    return find_scoped_reg(n, 0);
}

/* The loaded job list is fixed before the first request. Cache the match
 * here so the receive loop can check demand without searching that list. */
static int new_reg(const char *n)
{
    if (nreg == MAXSVC) return -1;
    int e = nreg++;
    snprintf(reg[e].name, sizeof reg[e].name, "%s", n);
    reg[e].loaded_job = ljob_of_name(reg[e].name);
    reg[e].nonlaunching = (unsigned char)ljob_is_nonlaunching(reg[e].loaded_job, reg[e].name);
    return e;
}

/* Add a service port after the caller has ruled out an existing entry. */
static int add_service_port(const char *n)
{
    int e = new_reg(n);
    if (e < 0) return -1;
    mach_port_t p = MACH_PORT_NULL;
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p);
    mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND);
    reg[e].port = p;
    if (is_sink(n)) { reg[e].moved = 1; mach_port_insert_member(mach_task_self(), p, g_set); }
    if (is_indigo(n)) g_ind_e = e;
    if (!strcmp(n, "com.apple.xpc.sim.launchd.rendezvous")) g_rendezvous_e = e;
    return e;
}

static int service_entry(const char *name, const char *key)
{
    if (!name) return -1;
    int e = find_reg(key);
    if (e >= 0) return e;
    return served(name) || is_xsvc(name) ? add_service_port(key) : -1;
}

/* 14.INIX-936: launchd ResetAtClose for a checked-in MachService whose receive right died.
 * IOHIDEventSystemCreate probes com.apple.iohideventsystem via bootstrap_check_in and destroys
 * the receive right immediately; IOHIDEventServerScheduleWithDispatchQueue then checks in again
 * to serve clients. Resetting a dead service entry to a fresh port lets the second check-in
 * succeed and gives all clients a live send right to backboardd's server port. */
static int port_is_dead(mach_port_t p)
{
    if (p == MACH_PORT_NULL) return 1;
    mach_port_type_t pt = 0;
    kern_return_t kr = mach_port_type(mach_task_self(), p, &pt);
    return kr != KERN_SUCCESS || (pt & MACH_PORT_TYPE_DEAD_NAME) || !(pt & MACH_PORT_TYPE_SEND);
}

/* An on-demand service has a port before it has a receiver. Its running
 * preference may also precede check-in. Recheck ownership after a restart. */
static int final_client_ready(const char *name)
{
    if (!name) return 1;
    int e = find_reg(name);
    return e >= 0 && reg[e].moved && !port_is_dead(reg[e].port);
}

static int lookup_ax_service(const char *name, const char *global_name, const char *key,
                             int scoped, unsigned long long pid)
{
    int e = pid && pid <= INT_MAX ? find_scoped_reg(name, (unsigned)pid) : -1;
    if (e >= 0 && !port_is_dead(reg[e].port)) return e;
    if (scoped) return -1;
    e = service_entry(global_name, key);
    return e >= 0 && !port_is_dead(reg[e].port) ? e : -1;
}

static int ax_lookup_scoped(unsigned id, unsigned long long flags, unsigned long long tpid)
{
    if (id == ROUTINE_LOOKUP_DOMAIN) return tpid != 0;
    return (flags & BOOTSTRAP_FLAG_PER_PID) != 0;
}

static int resolve_ax_lookup(const char *name, const char *global_name, const char *key,
                             unsigned id, unsigned long long flags, unsigned long long tpid,
                             unsigned long long lookup_handle, unsigned shell_pid)
{
    int scoped = ax_lookup_scoped(id, flags, tpid);
    unsigned long long pid = scoped ? (id == ROUTINE_LOOKUP_DOMAIN ? tpid : lookup_handle) : shell_pid;
    return lookup_ax_service(name, global_name, key, scoped, pid);
}

/* Reuse a slot when the app's receive right has gone away. */
static int register_scoped_service(const char *name, unsigned pid)
{
    if (!pid) return -1;
    int e = find_scoped_reg(name, pid);
    if (e >= 0) return e;
    for (int i = 0; i < nreg; i++) {
        if (reg[i].scope_pid && !strcmp(reg[i].name, name) && port_is_dead(reg[i].port)) {
            reg[i].scope_pid = pid;
            return i;
        }
    }
    e = new_reg(name);
    if (e >= 0) {
        reg[e].scope_pid = pid;
        reg[e].loaded_job = -1;
        reg[e].nonlaunching = 0;
    }
    return e;
}

/* only the host HID service has the ResetAtClose behaviour: every other service keeps the launchd stand-in's earlier rules, so that
 * the LaunchServices and WindowServer lanes (ws821) see no change from 14.INIX-936 */
static int is_hid_service(const char *n) { return n && !strcmp(n, "com.apple.iohideventsystem"); }
static int register_pd(int e)
{
    if (e < 0 || reg[e].port == MACH_PORT_NULL || g_pd_port == MACH_PORT_NULL) return 0;
    if (is_sink(reg[e].name)) return 0;
    mach_port_t prev = MACH_PORT_NULL;
    kern_return_t kr = mach_port_request_notification(
        mach_task_self(), reg[e].port, MACH_NOTIFY_PORT_DESTROYED, 0,
        g_pd_port, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev);
    if (prev != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), prev);
    if (kr != KERN_SUCCESS) {
        fprintf(stderr, "lshost: port-destroyed request for \"%s\" (0x%x) failed: 0x%x\n", reg[e].name, reg[e].port, kr);
        return 0;
    }
    reg[e].pd_armed = 1;
    return 1;
}

static void handle_port_destroyed(mach_msg_header_t *h)
{
    if (h->msgh_id != MACH_NOTIFY_PORT_DESTROYED || !(h->msgh_bits & MACH_MSGH_BITS_COMPLEX) ||
        h->msgh_size < sizeof(mach_msg_header_t) + sizeof(mach_msg_body_t) + sizeof(mach_msg_port_descriptor_t)) {
        mach_msg_destroy(h);
        return;
    }
    mach_msg_body_t *bd = (mach_msg_body_t *)(h + 1);
    if (bd->msgh_descriptor_count < 1) {
        mach_msg_destroy(h);
        return;
    }
    mach_msg_port_descriptor_t *pd = (mach_msg_port_descriptor_t *)(bd + 1);
    if (pd->type != MACH_MSG_PORT_DESCRIPTOR || pd->disposition != MACH_MSG_TYPE_PORT_RECEIVE) {
        mach_msg_destroy(h);
        return;
    }
    mach_port_t p = pd->name;
    if (p == MACH_PORT_NULL) {
        mach_msg_destroy(h);
        return;
    }
    for (int e = 0; e < nreg; e++) {
        if (reg[e].port == p) {
            mach_port_type_t pt = 0;
            if (mach_port_type(mach_task_self(), p, &pt) == KERN_SUCCESS && (pt & MACH_PORT_TYPE_RECEIVE)) {
                reg[e].moved = 0;
                reg[e].cpid = 0;
                reg[e].pd_armed = 0;
                fprintf(stderr, "lshost: reclaimed receive right for \"%s\" (port 0x%x)\n", reg[e].name, p);
            } else {
                fprintf(stderr, "lshost: ignoring stale port-destroyed for \"%s\" (port 0x%x, type 0x%x)\n", reg[e].name, p, pt);
            }
            return;
        }
    }
    fprintf(stderr, "lshost: reclaimed untracked receive right 0x%x, destroying\n", p);
    mach_port_mod_refs(mach_task_self(), p, MACH_PORT_RIGHT_RECEIVE, -1);
}

static void drain_port_destroyed(void)
{
    if (g_pd_port == MACH_PORT_NULL) return;
    union { mach_msg_header_t h; char b[4096]; } m;
    for (;;) {
        memset(&m, 0, sizeof m.h);
        kern_return_t kr = mach_msg(&m.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT | MACH_RCV_LARGE, 0, sizeof m, g_pd_port, 0, MACH_PORT_NULL);
        if (kr != KERN_SUCCESS) break;
        handle_port_destroyed(&m.h);
    }
}

static void reset_dead_service(int e)
{
    if (!hid_live() || e < 0 || !reg[e].moved || is_sink(reg[e].name) || !is_hid_service(reg[e].name)) return;
    if (!served(reg[e].name) && !is_xsvc(reg[e].name)) return;
    if (!port_is_dead(reg[e].port)) return;
    mach_port_t oldp = reg[e].port;
    if (oldp != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), oldp);
    mach_port_t p = MACH_PORT_NULL;
    kern_return_t kr = mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p);
    if (kr != KERN_SUCCESS) {
        fprintf(stderr, "lshost: cannot reallocate dead service \"%s\": 0x%x\n", reg[e].name, kr);
        reg[e].port = MACH_PORT_NULL;
        return;
    }
    mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND);
    reg[e].port = p;
    reg[e].moved = 0;
    reg[e].cpid = 0;
    reg[e].pd_armed = 0;
    fprintf(stderr, "lshost: reset dead service \"%s\" (old 0x%x -> new 0x%x)\n", reg[e].name, oldp, p);
}

/* the XPC wire dictionary as the requests show it: "CPX@" (or "?cpx"), version 5, type 0xf000, byte length from the count on,
 * count, then per entry the key (NUL, padded to 4), a type word and the value; a port value has no inline bytes and
 * takes the next port descriptor */
static char g_magic[4] = { 'C', 'P', 'X', '@' };  /* 10.INIX-699: the simulator's libxpc writes "?cpx"; a reply uses what the request used */
static const char *dict_string(const unsigned char *d, unsigned n, const char *key)
{
    if (n < 20 || (memcmp(d, "CPX@", 4) && memcmp(d, "?cpx", 4)) || *(const unsigned *)(d + 8) != 0xf000) return NULL;
    memcpy(g_magic, d, 4);
    unsigned cnt = *(const unsigned *)(d + 16), o = 20;
    for (unsigned i = 0; i < cnt && o < n; i++) {
        const char *k = (const char *)d + o; size_t kl = strnlen(k, n - o); o += (kl + 4) & ~3u;
        if (o + 4 > n) return NULL;
        unsigned t = *(const unsigned *)(d + o); o += 4;
        if (t == 0x9000) { unsigned sl = *(const unsigned *)(d + o); if (!strcmp(k, key)) return (const char *)d + o + 4; o += 4 + ((sl + 3) & ~3u); }
        else if (t == 0x2000) o += 4;
        else if (t == 0x3000 || t == 0x4000 || t == 0x5000 || t == 0x7000) o += 8;
        else if (t == 0xa000) o += 16;
        else if (t == 0xd000 || t == 0x15000) ;
        else return NULL;
    }
    return NULL;
}

/* the uuid value of KEY (type 0xa000) in the XPC wire dictionary, else NULL (14.INIX-814: the "instance" of a look-up) */
static const unsigned char *dict_uuid(const unsigned char *d, unsigned n, const char *key)
{
    if (n < 20 || (memcmp(d, "CPX@", 4) && memcmp(d, "?cpx", 4)) || *(const unsigned *)(d + 8) != 0xf000) return NULL;
    unsigned cnt = *(const unsigned *)(d + 16), o = 20;
    for (unsigned i = 0; i < cnt && o < n; i++) {
        const char *k = (const char *)d + o; size_t kl = strnlen(k, n - o); o += (kl + 4) & ~3u;
        if (o + 4 > n) return NULL;
        unsigned t = *(const unsigned *)(d + o); o += 4;
        if (t == 0xa000) { if (o + 16 <= n && !strcmp(k, key)) return d + o; o += 16; }
        else if (t == 0x9000) { unsigned sl = *(const unsigned *)(d + o); o += 4 + ((sl + 3) & ~3u); }
        else if (t == 0x2000) o += 4;
        else if (t == 0x3000 || t == 0x4000 || t == 0x5000 || t == 0x7000) o += 8;
        else if (t == 0xd000 || t == 0x15000) ;
        else return NULL;
    }
    return NULL;
}

/* 14.INIX-830: a reply's serialised body. SpringBoard's attrs (39 MachServices, about 250 bytes each in XPCServiceEndpoints) overflowed the
 * old 8 KB buffer, and the writes had no bounds checks (R3 run 4: SIGSEGV). Every write goes through wput: a write that does not fit sets
 * over and writes nothing, and the senders answer an error instead (wover). */
#define WBUF_MAX 65536
struct wbuf { unsigned char b[WBUF_MAX]; unsigned n; int over; };
static void wput(struct wbuf *w, const void *p, size_t l)
{
    if (w->over || l > sizeof w->b - w->n) { w->over = 1; return; }
    memcpy(w->b + w->n, p, l); w->n += (unsigned)l;
}
static void wpad(struct wbuf *w) { static const unsigned char z[4]; wput(w, z, (4 - (w->n & 3)) & 3); }
/* a nested object: the bytes of SRC, and its overflow */
static void wbuf_put(struct wbuf *w, const struct wbuf *src) { if (src->over) w->over = 1; else wput(w, src->b, src->n); }
static void w32(struct wbuf *w, unsigned v) { wput(w, &v, 4); }
static void wkey(struct wbuf *w, const char *k) { wput(w, k, strlen(k) + 1); wpad(w); }

static void w64(struct wbuf *w, unsigned long long v) { wput(w, &v, 8); }

/* 14.INIX-813: the uint64/int64 value of KEY in an XPC wire dictionary, else 0 */
static unsigned long long dict_u64(const unsigned char *d, unsigned n, const char *key)
{
    if (n < 20 || (memcmp(d, "CPX@", 4) && memcmp(d, "?cpx", 4)) || *(const unsigned *)(d + 8) != 0xf000) return 0;
    unsigned cnt = *(const unsigned *)(d + 16), o = 20;
    for (unsigned i = 0; i < cnt && o < n; i++) {
        const char *k = (const char *)d + o; size_t kl = strnlen(k, n - o); o += (kl + 4) & ~3u;
        if (o + 4 > n) return 0;
        unsigned t = *(const unsigned *)(d + o); o += 4;
        if (t == 0x4000 || t == 0x3000) { unsigned long long v = 0; if (o + 8 <= n) memcpy(&v, d + o, 8); if (!strcmp(k, key)) return v; o += 8; }
        else if (t == 0x9000) { unsigned sl = *(const unsigned *)(d + o); o += 4 + ((sl + 3) & ~3u); }
        else if (t == 0x2000) o += 4;
        else if (t == 0x5000 || t == 0x7000) o += 8;
        else if (t == 0xa000) o += 16;
        else if (t == 0xd000 || t == 0x15000) ;
        else return 0;
    }
    return 0;
}

/* 14.INIX-813: launch_activate_socket reply (ROUTINE_CHECKIN with flags & 0x20): libxpc expects
 * {"rec_execcnt", "req_pid", "port": [<XPC_TYPE_FD (0xb000)>]} with one fileport descriptor.
 * A pipe read-end whose write-end stays open here is readable via dxrun's fileport_makefd and never triggers EOF. */
extern int lshost_fileport_makeport(int fd, mach_port_t *port) __asm("_fileport_makeport");
static void reply_unknown_id(mach_port_t reply, unsigned rid, unsigned rpid, unsigned rver, unsigned err, unsigned rid_req);
static int g_sock_wfd[64], g_nsock_wfd;
static void reply_socket_fd(mach_port_t reply, unsigned rid, int rfd, int wfd, unsigned rpid, unsigned rver)
{
    if (g_nsock_wfd >= 64) {
        fprintf(stderr, "lshost: socket table full (%d)\n", g_nsock_wfd);
        close(rfd); close(wfd);
        reply_unknown_id(reply, rid, rpid, rver, ENOMEM, ROUTINE_CHECKIN);
        return;
    }
    mach_port_t fp = MACH_PORT_NULL;
    if (lshost_fileport_makeport(rfd, &fp) != 0) {
        fprintf(stderr, "lshost: fileport_makeport failed for socket fd %d\n", rfd);
        close(rfd); close(wfd);
        reply_unknown_id(reply, rid, rpid, rver, EIO, ROUTINE_CHECKIN);
        return;
    }
    struct { mach_msg_header_t h; mach_msg_body_t bd; mach_msg_port_descriptor_t d; unsigned char x[512]; } m;
    memset(&m, 0, sizeof m);
    struct wbuf w; w.n = 0; w.over = 0;
    memcpy(w.b, g_magic, 4); w.n = 4; w32(&w, 5); w32(&w, 0xf000);
    unsigned lenat = w.n; w32(&w, 0); w32(&w, 3);
    wkey(&w, "rec_execcnt"); w32(&w, 0x4000); w64(&w, rver);
    wkey(&w, "req_pid"); w32(&w, 0x4000); w64(&w, rpid);
    wkey(&w, "port"); w32(&w, 0xe000); w32(&w, 8); w32(&w, 1); w32(&w, 0xb000);
    unsigned len = w.n - lenat - 4; memcpy(w.b + lenat, &len, 4);
    memcpy(m.x, w.b, w.n);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0) | MACH_MSGH_BITS_COMPLEX;
    m.h.msgh_size = (mach_msg_size_t)(sizeof m.h + sizeof m.bd + sizeof m.d + w.n);
    m.h.msgh_remote_port = reply; m.h.msgh_id = rid;
    m.bd.msgh_descriptor_count = 1;
    m.d.name = fp; m.d.disposition = MACH_MSG_TYPE_MOVE_SEND; m.d.type = MACH_MSG_PORT_DESCRIPTOR;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, m.h.msgh_size, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    close(rfd);
    if (kr) {
        fprintf(stderr, "lshost: reply_socket_fd failed 0x%x\n", kr);
        mach_msg_destroy(&m.h);
        close(wfd);
        return;
    }
    g_sock_wfd[g_nsock_wfd++] = wfd;
}

/* a reply carrying one port right: a complex message with one port descriptor, then
 * {"rec_execcnt": requester pidversion, "req_pid": requester pid, "port": that right} as launchd sends it
 * (10.INIX-670: libxpc asserts and invalidates the connection when the two uint64 keys are missing) */
static kern_return_t reply_port(mach_port_t reply, unsigned rid, mach_port_t port, mach_msg_type_name_t disp, unsigned vtype,
                                unsigned rpid, unsigned rver)
{
    struct { mach_msg_header_t h; mach_msg_body_t bd; mach_msg_port_descriptor_t d; unsigned char x[512]; } m;
    memset(&m, 0, sizeof m);
    struct wbuf w; w.n = 0; w.over = 0;
    memcpy(w.b, g_magic, 4); w.n = 4; w32(&w, 5); w32(&w, 0xf000);
    unsigned lenat = w.n; w32(&w, 0); w32(&w, getenv("LSHOST_NOIDENT") ? 1 : 3);
    if (!getenv("LSHOST_NOIDENT")) {
        wkey(&w, "rec_execcnt"); w32(&w, 0x4000); w64(&w, rver);
        wkey(&w, "req_pid"); w32(&w, 0x4000); w64(&w, rpid);
    }
    const char *k = getenv("LSHOST_KEY");
    wkey(&w, k ? k : "port"); w32(&w, vtype);
    if (getenv("LSHOST_ERR")) { w.b[lenat + 4]++; wkey(&w, "error"); w32(&w, (unsigned)strtoul(getenv("LSHOST_ERR"), NULL, 0)); w32(&w, 0); w32(&w, 0); }
    unsigned len = w.n - lenat - 4; memcpy(w.b + lenat, &len, 4);
    if (w.over || w.n > sizeof m.x) { fprintf(stderr, "lshost: reply to a look-up too large (%u bytes, over %d): not sent\n", w.n, w.over); return KERN_FAILURE; }
    memcpy(m.x, w.b, w.n);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0) | MACH_MSGH_BITS_COMPLEX;
    m.h.msgh_size = (mach_msg_size_t)(sizeof m.h + sizeof m.bd + sizeof m.d + w.n);
    m.h.msgh_remote_port = reply; m.h.msgh_id = rid;
    m.bd.msgh_descriptor_count = 1;
    m.d.name = port; m.d.disposition = disp; m.d.type = MACH_MSG_PORT_DESCRIPTOR;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, m.h.msgh_size, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "lshost: reply failed 0x%x\n", kr);
    return kr;
}

/* launchd's answer to a look-up of a name it does not know (macOS 26.5): a simple message with
 * {"rec_execcnt", "req_pid", "error": int64 3} (10.INIX-670; before it the request was destroyed, and lsd crashed) */
/* 10.INIX-738: LSHOST_ROUTINE_KEYS "0xID:KEY=TYPE:VALUE|KEY=TYPE:VALUE,...": a diagnosis run adds these keys to the reply to routine ID
 * (TYPE u64, i64, str, bool, dict (empty) or uuid), to find the reply a routine needs. Applies to the replies of LSHOST_ROUTINE_ERR. */
static void extra_keys(struct wbuf *w, unsigned lenat, unsigned id)
{
    const char *p = getenv("LSHOST_ROUTINE_KEYS");
    while (p && *p) {
        char *e; unsigned long r = strtoul(p, &e, 0);
        const char *c = strchr(p, ','), *end = c ? c : p + strlen(p);
        if (*e == ':' && (r == id || (r | 0x40000000) == id)) {
            const char *q = e + 1;
            while (q < end) {
                const char *bar = memchr(q, '|', (size_t)(end - q)), *ie = bar ? bar : end;
                char item[256]; size_t l = (size_t)(ie - q); if (l > 255) l = 255;
                memcpy(item, q, l); item[l] = 0;
                char *eq = strchr(item, '='), *col = eq ? strchr(eq + 1, ':') : NULL;
                if (eq && col) {
                    *eq = 0; *col = 0;
                    const char *t = eq + 1, *v = col + 1;
                    w->b[lenat + 4]++; wkey(w, item);
                    if (!strcmp(t, "u64")) { w32(w, 0x4000); w64(w, strtoull(v, NULL, 0)); }
                    else if (!strcmp(t, "i64")) { w32(w, 0x3000); w64(w, (unsigned long long)strtoll(v, NULL, 0)); }
                    else if (!strcmp(t, "bool")) { w32(w, 0x2000); w32(w, atoi(v) != 0); }
                    else if (!strcmp(t, "dict")) { w32(w, 0xf000); w32(w, 4); w32(w, 0); }   /* an empty dictionary */
                    else if (!strcmp(t, "uuid")) { w32(w, 0xa000); for (int k = 0; k < 16; k++) { unsigned char c = (unsigned char)(strtoul(v, NULL, 0) + k); wput(w, &c, 1); } }
                    else { size_t sl = strlen(v) + 1; w32(w, 0x9000); w32(w, (unsigned)sl); wput(w, v, sl); wpad(w); }
                }
                q = ie + (bar ? 1 : 0);
            }
        }
        p = c ? c + 1 : NULL;
    }
}

static void reply_unknown_id(mach_port_t reply, unsigned rid, unsigned rpid, unsigned rver, unsigned err, unsigned rid_req);
static void reply_unknown(mach_port_t reply, unsigned rid, unsigned rpid, unsigned rver, unsigned err)
{
    reply_unknown_id(reply, rid, rpid, rver, err, 0);
}
static void reply_unknown_id(mach_port_t reply, unsigned rid, unsigned rpid, unsigned rver, unsigned err, unsigned rid_req)
{
    struct { mach_msg_header_t h; unsigned char x[512]; } m;
    memset(&m, 0, sizeof m);
    struct wbuf w; w.n = 0; w.over = 0;
    memcpy(w.b, g_magic, 4); w.n = 4; w32(&w, 5); w32(&w, 0xf000);
    unsigned lenat = w.n; w32(&w, 0); w32(&w, err ? 3 : 2);
    wkey(&w, "rec_execcnt"); w32(&w, 0x4000); w64(&w, rver);
    wkey(&w, "req_pid"); w32(&w, 0x4000); w64(&w, rpid);
    if (err) { wkey(&w, "error"); w32(&w, 0x3000); w64(&w, err); }
    extra_keys(&w, lenat, rid_req);
    unsigned len = w.n - lenat - 4; memcpy(w.b + lenat, &len, 4);
    if (rid_req && !getenv("LSHOST_QUIET")) { fprintf(stderr, "lshost: reply to 0x%x:\n", rid_req); hexdump(w.b, w.n); }
    if (w.over || w.n > sizeof m.x) { fprintf(stderr, "lshost: error reply too large (%u bytes, over %d): not sent\n", w.n, w.over); return; }
    memcpy(m.x, w.b, w.n);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0);
    m.h.msgh_size = (mach_msg_size_t)(sizeof m.h + w.n);
    m.h.msgh_remote_port = reply; m.h.msgh_id = rid;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, m.h.msgh_size, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "lshost: error reply failed 0x%x\n", kr);
}

/* 10.INIX-688: LSHOST_CHECKIN "N=NAME|NAME,..." gives each name to one job, as launchd's MachServices of a job plist do: a check-in of a
 * listed name is granted only to service N (0-based, in command order) and answered "no such service" for anyone else. A macOS
 * containermanagerd agent checks in com.apple.containermanagerd.system too, which only the privileged daemon's plist names; a name
 * not listed keeps the old rule (the first to check in gets it). */
static pid_t g_svc[32];
static int checkin_allowed(const char *n, unsigned pid)
{
    const char *p = getenv("LSHOST_CHECKIN");
    while (p && *p) {
        int idx = atoi(p); const char *eq = strchr(p, '='), *c = strchr(p, ',');
        if (!eq || (c && c < eq)) break;
        const char *q = eq + 1, *end = c ? c : q + strlen(q);
        while (q < end) {
            const char *b = memchr(q, '|', (size_t)(end - q)); size_t l = b ? (size_t)(b - q) : (size_t)(end - q);
            if (strlen(n) == l && !strncmp(n, q, l)) return idx >= 0 && idx < 32 && g_svc[idx] == (pid_t)pid;
            q += l + (b ? 1 : 0);
        }
        p = c ? c + 1 : NULL;
    }
    return 1;
}

/* 10.INIX-694: LSHOST_ROUTINE_ERR "0xID=ERR,...": answer that xpc_pipe routine with {"error": ERR} instead of dropping it */
static int routine_err(unsigned id)
{
    const char *p = getenv("LSHOST_ROUTINE_ERR");
    while (p && *p) {
        char *e; unsigned long r = strtoul(p, &e, 0);
        if (*e != '=') break;
        long v = strtol(e + 1, &e, 0);
        if (r == id || (r | 0x40000000) == id) return (int)v;
        if (*e != ',') break;
        p = e + 1;
    }
    return -1;
}

/* 10.INIX-738 (render plan R2): the job routines of libxpc's AppServerSupport (OSLaunchdJob, LASSProperties4RB), which runningboardd
 * uses to have launchd start an app (RBSLaunchRequest) and to name a process by the job that started it. Fitted to what runningboardd
 * sends and checks here, and to what the Mac shows (docs/research/artifacts/inix-738: launchctl print of the app's job, LASSProperties4RB
 * for the app's pid, the job handle an NSUUID). The job is started at once, as submit-and-start does; its stdout and stderr are lshost's.
 *   0x3e8 submit-and-start {plist, type, handle, monitor}  -> {job-handle: uuid, job-state: 1 (running), pid}
 *   0x2c8 {pid} of a submitted job                       -> {attrs: {label, program, bundle-id, process-type, service-type, XPCExtensionPID, ...}}
 *   0x3f1 {job-handle}                                  -> {attrs: ...} of the job, as 0x2c8 (oracle 43599358090)
 *   0x3eb {job-handle}                                  -> {} (the Mac's launchd answers it empty: oracles 43599358090, 43675478332)
 * A pid that is not a submitted job keeps the old answer (the request is dropped). */
#define ROUTINE_JOB_SUBMIT 0x400003e8
#define ROUTINE_PID_ATTRS  0x400002c8
#define ROUTINE_JOB_INFO   0x400003f1
#define ROUTINE_JOB_INFO2  0x400003eb
#define ROUTINE_JOBS_MANAGED 0x400003ec  /* copyJobsManagedBy {manager} */
#define ROUTINE_PID_JOB      0x400003f0  /* {pid} */
#define ROUTINE_LABEL        0x400002cf  /* {handle 0, name, type 7}: a job by its label */
#define ROUTINE_JOB_STATE    0x400003ee  /* {job-handle}: the job's info */
#define ROUTINE_JOB_MONITOR  0x400003e9  /* {job-handle}: the job's info and a monitor port */
#define ROUTINE_ENDPOINT_JOB 0x400003f4  /* {endpoint: a send right to a service}: the job that serves it */
#define ROUTINE_HANDLE_JOB   0x400003f5  /* {job-handle}: the same handle back */
#define ROUTINE_COPY_LABEL   0x400003ed  /* copyJobWithLabel {handle 0, type 7, label}: a loaded job's handle */
#define ROUTINE_SUBMIT_EXTENSION 0x400003ef  /* {handle, type, path, overlay}: submit an ExtensionKit/BrowserEngineKit extension template */
#define ROUTINE_CREATE_INSTANCE  0x400003f2  /* {job-handle, instance-uuid, envvars, ...}: create an instance of a submitted extension */
#define MAXSJ 128
static struct sjob { pid_t pid; int st, done; unsigned char uuid[16]; char label[256], program[1024], bundle[256];
                     unsigned char *addl; unsigned addl_n; long long ptype; mach_port_t mon[16]; int nmon;
                     int xpcsvc; unsigned char xsd[2048]; unsigned xsd_n;  /* 10.INIX-694: xsd is the serialised xpcservice-dict */
                     int multi, inst; unsigned char iid[16];  /* 14.INIX-814: multi: XPCService _MultipleInstances; inst: a job of one instance UUID (iid) */
                     int ext, ext_inst, runs; char *argv, *envw, *svcs; } sj[MAXSJ];  /* 10.INIX-830: 0x3ef/0x3f2 ExtensionKit/BrowserEngineKit jobs */
static int nsj;
/* 14.INIX-830: a launchd job lshost started itself (a launchDaemons service or a named client: the command group's LSHOST_JOB word, which
 * sim-launch writes from the job's plist; the program does not get it): what launchd's 0x2c8 answer for its pid reports */
/* 14.INIX-830: also a loaded job lshost has not started (LSHOST_LOADED: a LaunchAngels or LaunchDaemons plist sim-launch does not start):
 * loaded 1, pid 0 and done 1 until 0x3ee starts it; argv and envw its command and environment (0x1f between words) */
struct evact { char name[192]; mach_port_t port; };  /* 14.INIX-838: an event stream a running job has checked in */
static struct ljob { pid_t pid; int done, st; mach_port_t mon[16]; int nmon; unsigned char uuid[16]; char label[256], program[1024], path[1024], bundle[256];
                     char *eps, *evs, *nl, *argv, *envw, *manager; unsigned char *addl; unsigned addl_n; int ral, ka, tx, stype, loaded, runs, serves, prewarm; long long ptype;
                     struct evact *evact; int nevact, cap_evact; } lj[512];
static int nlj;
static time_t g_ljob_started[512];  /* 14.INIX-830: the last start of each loaded job (demand_check's throttle) */
/* every pid lshost spawned (job groups, submitted jobs, spool): a pid not here is not a job of this launchd (0x3f0 answers it {error: 113}) */
static pid_t g_spawned[1024]; static int nspawned;
static void jm_cache_drop(pid_t pid);
static void sim_rendezvous_drop(pid_t pid);
static void spawned_add(pid_t p)
{
    if (p <= 0) return;
    jm_cache_drop(p);
    sim_rendezvous_drop(p);
    if (nspawned < (int)(sizeof g_spawned / sizeof *g_spawned)) g_spawned[nspawned++] = p;
}
static int spawned_has(long long p) { for (int i = 0; i < nspawned; i++) if (g_spawned[i] == p) return 1; return 0; }
/* an endpoint: Active once its service has checked in; NeedsActivation true before and after (oracles 43595112374, 43595689122) */
#define ENDPOINT_ACTIVE(in) (in)
#define ENDPOINT_NEEDS(in) ((void)(in), 1)
/* LSHOST_JOB=PLIST|RUNATLOAD|KEEPALIVE|TRANSACTIONS|PROCESS_TYPE|ENDPOINT,ENDPOINT...[|EVENT,EVENT...] (EVENT: a LaunchEvents stream) */
static char *sdup(const char *v) { char *r = strdup(v ? v : ""); if (!r) { fprintf(stderr, "lshost: out of memory\n"); exit(2); } return r; }
static int hexval(int c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : c >= 'A' && c <= 'F' ? c - 'A' + 10 : -1; }
/* LSHOST_JOB=PLIST|RUNATLOAD|KEEPALIVE|TRANSACTIONS|PROCESS_TYPE|ENDPOINTS[|EVENTS[|SERVICE_TYPE|NONLAUNCHING|ADDL[|BUNDLE_ID[|MANAGER]]]] (simlaunch.py
 * lshost_job_word: EVENTS the LaunchEvents streams, SERVICE_TYPE 1 a daemon, 3 a LaunchAngel, 4 an App, NONLAUNCHING the endpoints with
 * _ExperimentalNonLaunching, ADDL the plist's _AdditionalProperties as XPC bytes in hex, BUNDLE_ID the app's CFBundleIdentifier, MANAGER the plist's _ManagedBy); the job record, or NULL */
static struct ljob *ljob_add(pid_t pid, const char *label, const char *program, const char *meta)
{
    if (!label || !meta) return NULL;
    if (nlj == (int)(sizeof lj / sizeof *lj)) { fprintf(stderr, "lshost: job %s not recorded: %d jobs already\n", label, nlj); return NULL; }
    struct ljob *j = &lj[nlj];
    memset(j, 0, sizeof *j);
    char *buf = sdup(meta);
    char *f[12] = {0}; int nf = 0;
    for (char *q = buf, *t; nf < 12 && (t = strsep(&q, "|")); ) f[nf++] = t;
    if (nf < 6) { fprintf(stderr, "lshost: LSHOST_JOB of %s has %d fields, not 6\n", label, nf); free(buf); return NULL; }
    if (strlen(f[0]) >= sizeof j->path || strlen(label) >= sizeof j->label || strlen(program) >= sizeof j->program) {
        fprintf(stderr, "lshost: LSHOST_JOB of %s does not fit the job record: not recorded\n", label); free(buf); return NULL;
    }
    j->pid = pid;
    strncpy(j->label, label, sizeof j->label - 1); strncpy(j->program, program, sizeof j->program - 1);
    strncpy(j->path, f[0], sizeof j->path - 1);
    if (f[10] && *f[10]) strncpy(j->bundle, f[10], sizeof j->bundle - 1);
    j->manager = f[11] && *f[11] ? sdup(f[11]) : NULL;
    j->eps = sdup(f[5]); j->evs = sdup(f[6]); j->nl = sdup(f[8]); j->argv = sdup(""); j->envw = sdup("");
    j->ral = atoi(f[1]); j->ka = atoi(f[2]); j->tx = atoi(f[3]); j->ptype = atoll(f[4]); j->stype = f[7] && *f[7] ? atoi(f[7]) : 1;
    if (f[9] && *f[9] && strlen(f[9]) % 2 == 0) {
        size_t n = strlen(f[9]) / 2; j->addl = malloc(n); j->addl_n = (unsigned)n;
        for (size_t k = 0; k < n && j->addl; k++) j->addl[k] = (unsigned char)(hexval(f[9][2 * k]) << 4 | hexval(f[9][2 * k + 1]));
        if (!j->addl) j->addl_n = 0;
    }
    /* its job handle (an NSUUID on the Mac): byte 0 0x5c (a submitted job's never is), bytes 14 and 15 the record's index */
    for (int k = 0; k < 16; k++) j->uuid[k] = (unsigned char)(0x5c + k);
    j->uuid[14] = (unsigned char)(nlj & 0xff); j->uuid[15] = (unsigned char)(nlj >> 8);
    j->runs = pid > 0;
    nlj++;
    free(buf);
    if (pid > 0) fprintf(stderr, "lshost: job %s pid %d recorded (process-type %lld)%s%s\n", j->label, pid, j->ptype, j->bundle[0] ? " bundle " : "", j->bundle);
    return j;
}

/* 14.INIX-830: LSHOST_LOADED, a file of loaded jobs (simlaunch.py loaded_jobs): LABEL TAB PROGRAM TAB ARGV TAB ENV TAB LSHOST_JOB value
 * [TAB SERVES: 1, lshost registers its MachServices and starts it on demand; 2, also prewarms it once LSHOST_AFTER_NAME is ready] */
static void ljob_load(const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f) { fprintf(stderr, "lshost: LSHOST_LOADED %s: %d\n", path, errno); return; }
    static char line[1 << 17]; int n = 0;
    while (fgets(line, sizeof line, f)) {
        line[strcspn(line, "\n")] = 0;
        char *c[6] = {0}; int nc = 0;
        for (char *q = line, *t; nc < 6 && (t = strsep(&q, "\t")); ) c[nc++] = t;
        if (nc < 5) continue;
        struct ljob *j = ljob_add(0, c[0], c[1], c[4]);
        if (!j) continue;
        free(j->argv); free(j->envw); j->argv = sdup(c[2]); j->envw = sdup(c[3]);
        j->loaded = 1; j->done = 1;
        j->serves = nc > 5 && (c[5][0] == '1' || c[5][0] == '2');
        j->prewarm = nc > 5 && c[5][0] == '2';
        n++;
    }
    fclose(f);
    fprintf(stderr, "lshost: %d loaded jobs from %s\n", n, path);
}

/* 14.INIX-830 with R3: LSHOST_SUBMIT_INSERT, dylibs (':' between) that lshost puts first in DYLD_INSERT_LIBRARIES of the jobs it starts on
 * request (on-demand jobs here, 0x3e8 submissions on R3's side): its own environment's DYLD_INSERT_LIBRARIES reaches its command groups
 * only (R3 run 34: a WidgetRenderer job from runningboardd's first 0x3e8 ran without R1's IOSurface stand-in). env has room for one more. */
static void submit_insert(char **env, int *ne, char *buf, size_t bl)
{
    const char *ins = getenv("LSHOST_SUBMIT_INSERT");
    if (!ins || !*ins) return;
    for (int k = 0; k < *ne; k++)
        if (!strncmp(env[k], "DYLD_INSERT_LIBRARIES=", 22)) {
            const char *old = env[k] + 22;
            if (strstr(old, ins)) return;
            snprintf(buf, bl, "DYLD_INSERT_LIBRARIES=%s%s%s", ins, *old ? ":" : "", old);
            env[k] = buf;
            return;
        }
    snprintf(buf, bl, "DYLD_INSERT_LIBRARIES=%s", ins);
    env[(*ne)++] = buf;
}

/* 1 when LABEL starts with one of the comma-separated prefixes in LIST */
static int label_listed(const char *label, const char *list)
{
    if (!label || !*label || !list) return 0;
    for (const char *p = list; *p; ) {
        size_t l = strcspn(p, ",");
        if (l && !strncmp(label, p, l)) return 1;
        p += l; if (*p) p++;
    }
    return 0;
}

/* put the N words of PAIRS into ENV, but not over a name it has already */
static void env_defaults(const char *const *pairs, int n, char **env, int *ne, int max_ne)
{
    for (int i = 0; i < n; i++) {
        size_t kl = strcspn(pairs[i], "=");
        int dup = 0;
        for (int k = 0; k < *ne && !dup; k++) dup = !strncmp(env[k], pairs[i], kl + 1);
        if (!dup && *ne < max_ne) env[(*ne)++] = (char *)pairs[i];
    }
}

/* 14.806: comma-separated label prefixes deprioritised on spawn (inject DXRUN_NICE=19, DXRUN_NCPU=1, DXRUN_CPU_PIN=last if not already set). */
static int job_lowprio(const char *label)
{
    return label_listed(label, getenv("LSHOST_LOWPRIO_JOBS"));
}

static void apply_lowprio_env(const char *label, char **env, int *ne, int max_ne)
{
    static const char *const pairs[] = { "DXRUN_NICE=19", "DXRUN_NCPU=1", "DXRUN_CPU_PIN=last" };
    if (job_lowprio(label)) env_defaults(pairs, 3, env, ne, max_ne);
}

/* mo-4zvmmv: LSHOST_NOLOG_JOBS, label prefixes of jobs whose os_log lines nobody reads. The answered com.apple.diagnosticd (LSHOST_SINK) makes
 * libtrace stream each line, and for each it looks up the caller's image, one by one: 1 to 6 ms a line in a process with 860 images. watchOS's
 * clock face logs from some 100 threads while it loads its bundles, and the shell's main thread waits for it (45 to 70 s before an app opened). */
static void apply_nolog_env(const char *label, char **env, int *ne, int max_ne)
{
    static const char *const pairs[] = { "OS_ACTIVITY_MODE=disable" };
    if (label_listed(label, getenv("LSHOST_NOLOG_JOBS"))) env_defaults(pairs, 1, env, ne, max_ne);
}

/* 14.INIX-830: start a loaded job (0x3ee, as launchd_sim starts an on-demand job: Mac oracle 43675922611); its pid, or a negative errno */
static pid_t ljob_start(struct ljob *j)
{
    char *av[128], *env[1024]; int na = 0, ne = 0;
    char *ab = sdup(j->argv), *eb = sdup(j->envw);
    for (char *q = ab, *t; na < 127 && (t = strsep(&q, "\x1f")); ) if (*t) av[na++] = t;
    if (!na) av[na++] = j->program;
    av[na] = NULL;
    for (char *q = eb, *t; ne < 255 && (t = strsep(&q, "\x1f")); ) if (*t) env[ne++] = t;
    apply_lowprio_env(j->label, env, &ne, 1022);
    apply_nolog_env(j->label, env, &ne, 1022);
    for (char **q = environ; *q && ne < 1023; q++) {
        if (!strncmp(*q, "LSHOST_", 7)) continue;
        size_t kl = strcspn(*q, "="); int dup = 0;
        for (int k = 0; k < ne && !dup; k++) dup = !strncmp(env[k], *q, kl + 1);
        if (!dup) env[ne++] = *q;
    }
    static char ib[8192];
    if (ne < 1023) submit_insert(env, &ne, ib, sizeof ib);
    env[ne] = NULL;
    posix_spawnattr_t sa; posix_spawnattr_init(&sa); posix_spawnattr_setflags(&sa, POSIX_SPAWN_SETSID);
    pid_t p = 0;
    int r = posix_spawn(&p, j->program, NULL, &sa, av, env);
    posix_spawnattr_destroy(&sa);
    free(ab); free(eb);
    if (r) { fprintf(stderr, "lshost: loaded job %s: spawn %s: %d\n", j->label, j->program, r); return -r; }
    spawned_add(p);
    j->pid = p; j->done = 0; j->st = 0; j->runs++;
    if (j >= lj && j < lj + 512) g_ljob_started[j - lj] = time(NULL);
    fprintf(stderr, "lshost: loaded job %s started: pid %d (run %d)\n", j->label, p, j->runs);
    return p;
}

/* 14.INIX-830: a job's monitor port, as launchd hands one out in its 0x3e9 answer. OBSERVED (Mac oracle 43609574933, launchd_sim and
 * runningboardd of the iOS 27.0 simulator): each 0x3e9 answer carries a new port's receive right ("monitor", descriptor disposition 16);
 * launchd keeps a send right to it (the receiver's port status: srights 1 before and after the message), and when the job's process dies it
 * sends one message there: msgh_id 0x20000000, not complex,
 * {job-state: u64 3, wait4-status: int64, os-reason-ns: u64, os-reason-code: u64, os-reason-flags: u64 0, program, removing: false,
 * additional-properties (a submitted job's)}; after kill -9 of the app: wait4-status 9, os-reason-ns 2 (OS_REASON_SIGNAL), code 9, 61 ms
 * after the kill. The receiver then destroys the port. An exit with code 0 (43610575975): the same message with wait4-status 0, os-reason-ns 0,
 * os-reason-code 0. An exit with another code is not on record: nothing is sent for it yet. */
static mach_msg_type_name_t g_ddisp;  /* defined with reply_body */
static void wsk(struct wbuf *w, unsigned *cnt, const char *k, const char *v);
static void wik(struct wbuf *w, unsigned *cnt, const char *k, unsigned type, long long v);
static void wbk(struct wbuf *w, unsigned *cnt, const char *k, int v);
static unsigned reply_body(mach_port_t reply, unsigned rpid, unsigned rver, const struct wbuf *body, unsigned nb, unsigned rid_req);
static mach_port_t mon_new(mach_port_t *so, int *n)
{
    int live = 0;
    for (int i = 0; i < *n; i++) {
        mach_port_type_t type;
        kern_return_t kr = mach_port_type(mach_task_self(), so[i], &type);
        if (kr == KERN_INVALID_NAME) continue;
        if (kr == KERN_SUCCESS && (type & MACH_PORT_TYPE_DEAD_NAME)) {
            mach_port_deallocate(mach_task_self(), so[i]);
            continue;
        }
        so[live++] = so[i];
    }
    *n = live;
    mach_port_t r = MACH_PORT_NULL;
    if (*n >= 16 || mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &r) != KERN_SUCCESS) return MACH_PORT_NULL;
    /* a send right under the same name (mach_port_insert_right: a trap dxrun has; mach_port_extract_right is a MIG call it has not) */
    if (mach_port_insert_right(mach_task_self(), r, r, MACH_MSG_TYPE_MAKE_SEND) != KERN_SUCCESS) {
        mach_port_mod_refs(mach_task_self(), r, MACH_PORT_RIGHT_RECEIVE, -1); return MACH_PORT_NULL;
    }
    return r;  /* its receive right goes to the caller (MOVE_RECEIVE) */
}
static void mon_end(mach_port_t *so, int *n, const char *label, const char *program, const unsigned char *addl, unsigned addl_n, int st)
{
    if (!*n) return;
    if (!WIFSIGNALED(st) && st != 0) {
        fprintf(stderr, "lshost: job %s exited status 0x%x: launchd's monitor message for an exit with a nonzero code is not on record; %d monitor ports left silent\n", label, st, *n);
        for (int i = 0; i < *n; i++) mach_port_deallocate(mach_task_self(), so[i]);
        *n = 0; return;
    }
    static struct wbuf b; b.n = 0; b.over = 0; unsigned nb = 0;
    wik(&b, &nb, "job-state", 0x4000, 3);
    wik(&b, &nb, "wait4-status", 0x3000, st);
    wik(&b, &nb, "os-reason-ns", 0x4000, WIFSIGNALED(st) ? 2 : 0);  /* OS_REASON_SIGNAL, the signal; exit 0: 0, 0 */
    wik(&b, &nb, "os-reason-code", 0x4000, WIFSIGNALED(st) ? WTERMSIG(st) : 0);
    wik(&b, &nb, "os-reason-flags", 0x4000, 0);
    wsk(&b, &nb, "program", program);
    wbk(&b, &nb, "removing", 0);
    if (addl_n) { nb++; wkey(&b, "additional-properties"); wput(&b, addl, addl_n); }
    for (int i = 0; i < *n; i++) {
        g_ddisp = MACH_MSG_TYPE_COPY_SEND;
        reply_body(so[i], 0, 0, &b, nb, 0x3e9);
        mach_port_deallocate(mach_task_self(), so[i]);
        fprintf(stderr, "lshost: job %s ended (status 0x%x): monitor message sent on 0x%x\n", label, st, so[i]);
    }
    *n = 0;
}
/* 14.INIX-838: clear a job's checked-in event streams when its process exits */
static void ljob_evact_clear(struct ljob *j)
{
    for (int k = 0; k < j->nevact; k++)
        if (j->evact[k].port != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), j->evact[k].port);
    j->nevact = 0;
}
static int ljob_has_evact(const struct ljob *j, const char *name)
{
    for (int k = 0; k < j->nevact; k++) if (!strcmp(j->evact[k].name, name)) return 1;
    return 0;
}
/* the exit of a process lshost spawned: a recorded job stays loaded, not running (the Mac keeps an exited daemon's job loaded) */
static void ljob_exited(pid_t pid, int st)
{
    jm_cache_drop(pid);
    sim_rendezvous_drop(pid);
    /* the exit message carries the job's additional-properties as its info answers do (INFERRED for a LaunchAngel: its exit not recorded) */
    for (int i = 0; i < nlj; i++) if (lj[i].pid > 0 && lj[i].pid == pid && !lj[i].done) { lj[i].done = 1; lj[i].st = st; ljob_evact_clear(&lj[i]); mon_end(lj[i].mon, &lj[i].nmon, lj[i].label, lj[i].program, lj[i].addl, lj[i].addl_n, st); }
}

/* a started loaded job that has exited (lshost's own wait loop waits for its command groups only) */
static void ljob_names_reset(pid_t pid);
static void ljob_reap(void)
{
    for (int i = 0; i < nlj; i++) {
        int st;
        if (lj[i].loaded && lj[i].pid > 0 && !lj[i].done && waitpid(lj[i].pid, &st, WNOHANG) == lj[i].pid) {
            fprintf(stderr, "lshost: loaded job %s pid %d exited status 0x%x\n", lj[i].label, lj[i].pid, st);
            pid_t gone = lj[i].pid;
            ljob_exited(lj[i].pid, st);
            ljob_names_reset(gone);
        }
    }
}

/* 14.INIX-830: a name in a comma list */
static int in_list(const char *list, const char *n)
{
    size_t l = strlen(n);
    for (const char *p = list; p && *p; ) {
        const char *c = strchr(p, ','); size_t k = c ? (size_t)(c - p) : strlen(p);
        if (k == l && !strncmp(p, n, l)) return 1;
        if (!c) break;
        p = c + 1;
    }
    return 0;
}

/* 14.INIX-830: the loaded job (LSHOST_LOADED) whose plist's MachServices has this name, or -1. launchd registers a job's MachServices when
 * it loads the job: a look-up before the job runs gets a send right, the job's check-in gets the receive right (R3 run 36: InputUI's
 * check-in of com.apple.UIKit.KeyboardManagement.hosted got "unknown" and InputUI exited 0x85). */
static int ljob_of_name(const char *n)
{
    for (int i = 0; i < nlj; i++) if (lj[i].loaded && lj[i].serves && lj[i].eps && in_list(lj[i].eps, n)) return i;
    return -1;
}

static int ljob_is_nonlaunching(int i, const char *n)
{
    return i >= 0 && i < nlj && lj[i].nl && in_list(lj[i].nl, n);
}

/* 14.INIX-830: demand launch. A loaded job that is not running is started when a message waits on one of its MachServices ports that lshost
 * still holds (not _ExperimentalNonLaunching: InputUI's six are, Mac oracle 43675922611, and runningboardd starts it with 0x3ee).
 * INFERRED, NOT OBSERVED: launchd watches the port and starts the job at the first message (not at the look-up); lshost reads the port's
 * queue count each pass of its loop (1 s or less), and starts a job again no sooner than 10 s after its last start (launchd's default
 * ThrottleInterval, also inferred). */
static pid_t ljob_start(struct ljob *j);

static int demand_watch_active(void)
{
    for (int e = 0; e < nreg; e++) {
        if (reg[e].moved || reg[e].nonlaunching) continue;
        int i = reg[e].loaded_job;
        if (i >= 0 && !(lj[i].pid > 0 && !lj[i].done)) return 1;
    }
    return 0;
}

static void demand_check(void)
{
    for (int e = 0; e < nreg; e++) {
        if (reg[e].moved || reg[e].nonlaunching) continue;
        int i = reg[e].loaded_job;
        if (i < 0 || (lj[i].pid > 0 && !lj[i].done)) continue;
        mach_port_status_t ps; mach_msg_type_number_t cnt = MACH_PORT_RECEIVE_STATUS_COUNT;
        if (mach_port_get_attributes(mach_task_self(), reg[e].port, MACH_PORT_RECEIVE_STATUS, (mach_port_info_t)&ps, &cnt) || !ps.mps_msgcount) continue;
        if (g_ljob_started[i] && time(NULL) < g_ljob_started[i] + 10) continue;
        fprintf(stderr, "lshost: demand launch of %s: %u message(s) on %s\n", lj[i].label, ps.mps_msgcount, reg[e].name);
        g_ljob_started[i] = time(NULL);
        ljob_start(&lj[i]);
    }
}

static void prewarm_check(void)
{
    for (int i = 0; i < nlj; i++) {
        if (!lj[i].loaded || !lj[i].prewarm) continue;
        lj[i].prewarm = 0;
        if (lj[i].pid > 0 && !lj[i].done) continue;
        fprintf(stderr, "lshost: prewarm launch of %s\n", lj[i].label);
        g_ljob_started[i] = time(NULL);
        ljob_start(&lj[i]);
        return;
    }
}

#define HOUSEKEEPING_INTERVAL_NS (200LL * 1000LL * 1000LL)
static int housekeeping_due(int received, long long *last_ns, long long now_ns)
{
    if (!received || *last_ns == 0 || now_ns - *last_ns >= HOUSEKEEPING_INTERVAL_NS) {
        *last_ns = now_ns;
        return 1;
    }
    return 0;
}

/* mo-jd0wzg: LSHOST_UNTIL_GONE "LABEL=PATH": the start of the service LABEL is over when it has removed PATH. Until then lshost serves its messages and
 * starts the loaded jobs it asks for, but no further program of the command line. It needs no time limit: a service that ends lifts the wait, and
 * the caller limits the whole run. */
static const char *g_until_gone;  /* the path lshost waits for now, or NULL */
static long long g_until_gone_ns;
static int until_gone_begin(const char *label, long long now_ns)
{
    const char *v = getenv("LSHOST_UNTIL_GONE"), *eq = v ? strchr(v, '=') : NULL;
    if (!label || !eq || strlen(label) != (size_t)(eq - v) || strncmp(v, label, (size_t)(eq - v))) return 0;
    g_until_gone = eq + 1; g_until_gone_ns = now_ns;
    fprintf(stderr, "lshost: no further program starts until %s has removed %s\n", label, g_until_gone);
    return 1;
}
static int until_gone_waits(int service_runs, long long now_ns)
{
    if (!g_until_gone) return 0;
    if (service_runs && !access(g_until_gone, F_OK)) return 1;
    fprintf(stderr, "lshost: %s after %lld ms: %s\n", service_runs ? "removed" : "the service ended", (now_ns - g_until_gone_ns) / 1000000, g_until_gone);
    g_until_gone = NULL;
    return 0;
}

/* 14.INIX-830: a loaded job's MachServices after it has exited: its receive rights died with it, so lshost makes new ports for the next
 * look-up and check-in. The Mac keeps the port (launchd gets the receive right back, a client's send right stays good): here a client's
 * old send right is a dead name (a gap, logged). */
static void ljob_names_reset(pid_t pid)
{
    for (int e = 0; e < nreg; e++) {
        if (!reg[e].moved || reg[e].cpid != (unsigned)pid || reg[e].loaded_job < 0) continue;
        /* mo-76p7c2: if the receive right returned via MACH_NOTIFY_PORT_DESTROYED, keep the existing port so client send rights stay valid. */
        mach_port_type_t pt = 0;
        if (reg[e].port != MACH_PORT_NULL &&
            mach_port_type(mach_task_self(), reg[e].port, &pt) == KERN_SUCCESS &&
            (pt & MACH_PORT_TYPE_RECEIVE)) {
            reg[e].moved = 0; reg[e].cpid = 0; reg[e].pd_armed = 0;
            fprintf(stderr, "lshost: %s: its job (pid %d) has exited, receive right preserved (port 0x%x)\n", reg[e].name, pid, reg[e].port);
            continue;
        }
        /* Wait for the in-flight port-destroyed notification instead of replacing a live service port. */
        if (reg[e].pd_armed && reg[e].port != MACH_PORT_NULL && !port_is_dead(reg[e].port)) {
            fprintf(stderr, "lshost: %s: its job (pid %d) has exited, awaiting receive right return (port 0x%x)\n", reg[e].name, pid, reg[e].port);
            continue;
        }
        mach_port_t oldp = reg[e].port;
        mach_port_t p = MACH_PORT_NULL;
        mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p);
        mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND);
        if (oldp != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), oldp);
        fprintf(stderr, "lshost: %s: its job (pid %d) has exited, a new port (old send rights are dead names)\n", reg[e].name, pid);
        reg[e].port = p; reg[e].moved = 0; reg[e].cpid = 0; reg[e].pd_armed = 0;
    }
}

/* the size of one wire object (its type word and payload) */
static unsigned xsize(const unsigned char *p, const unsigned char *e)
{
    if (p + 4 > e) return 0;
    unsigned t = *(const unsigned *)p;
    if (t == 0xf000 || t == 0xe000 || t == 0x9000 || t == 0x8000) {
        if (p + 8 > e) return 0;
        unsigned l = *(const unsigned *)(p + 4);
        return (t == 0xf000 || t == 0xe000) ? 8 + l : 8 + ((l + 3) & ~3u);
    }
    if (t == 0x3000 || t == 0x4000 || t == 0x5000 || t == 0x7000) return 12;
    if (t == 0x2000) return 8;
    if (t == 0xa000) return 20;
    return 4;  /* null, and the port and descriptor types (their right is a descriptor) */
}

/* the value of KEY in the dictionary at P (its type word), or NULL */
static const unsigned char *xfind(const unsigned char *p, const unsigned char *e, const char *key)
{
    if (!p || p + 12 > e || *(const unsigned *)p != 0xf000) return NULL;
    unsigned cnt = *(const unsigned *)(p + 8);
    const unsigned char *q = p + 12;
    for (unsigned i = 0; i < cnt && q < e; i++) {
        size_t kl = strnlen((const char *)q, (size_t)(e - q));
        const unsigned char *v = q + ((kl + 4) & ~3u);
        unsigned n = xsize(v, e);
        if (!n || v + n > e) return NULL;
        if (!strcmp((const char *)q, key)) return v;
        q = v + n;
    }
    return NULL;
}
static const char *xstr(const unsigned char *v) { return v && *(const unsigned *)v == 0x9000 ? (const char *)v + 8 : NULL; }
static const char *xstr_checked(const unsigned char *v, const unsigned char *e)
{
    if (!v || e - v < 8) return NULL;
    const char *s = xstr(v);
    if (!s) return NULL;
    unsigned len = *(const unsigned *)(v + 4);
    if (!len || len > (size_t)(e - (v + 8))) return NULL;
    return memchr(s, 0, len) == s + len - 1 ? s : NULL;
}

/* the message's dictionary: after the magic and the version word */
static const unsigned char *msg_dict(const unsigned char *b, unsigned n)
{
    for (unsigned o = 0; o + 12 <= n; o += 4)
        if (!memcmp(b + o, "CPX@", 4) || !memcmp(b + o, "?cpx", 4)) { memcpy(g_magic, b + o, 4); return b + o + 8; }
    return NULL;
}

/* 14.INIX-838: the top-level keys of a message's dictionary with their type words ("name:0x9000,..."), for the log of a routine lshost does
 * not know (the registration of an event stream shows here, from a lane run, before it is served) */
static void xkeys(char *out, size_t cap, const unsigned char *p, const unsigned char *e)
{
    size_t o = 0; out[0] = 0;
    if (!p || p + 12 > e || *(const unsigned *)p != 0xf000) return;
    unsigned cnt = *(const unsigned *)(p + 8);
    const unsigned char *q = p + 12;
    for (unsigned i = 0; i < cnt && q < e; i++) {
        size_t kl = strnlen((const char *)q, (size_t)(e - q));
        const unsigned char *v = q + ((kl + 4) & ~3u);
        unsigned n = xsize(v, e);
        if (!n || v + n > e) break;
        int w = snprintf(out + o, cap - o, "%s%s:0x%x", o ? "," : "", (const char *)q, *(const unsigned *)v);
        if (w < 0 || (size_t)w >= cap - o) break;
        o += (size_t)w; q = v + n;
    }
    for (size_t i = 0; i < o; i++) if (out[i] < 32 || out[i] > 126) out[i] = '?';  /* a key is guest data: no control character in the log */
}

static void wsk(struct wbuf *w, unsigned *cnt, const char *k, const char *v)
{ (*cnt)++; wkey(w, k); size_t l = strlen(v) + 1; w32(w, 0x9000); w32(w, (unsigned)l); wput(w, v, l); wpad(w); }
static void wik(struct wbuf *w, unsigned *cnt, const char *k, unsigned type, long long v) { (*cnt)++; wkey(w, k); w32(w, type); w64(w, (unsigned long long)v); }
static void wbk(struct wbuf *w, unsigned *cnt, const char *k, int v) { (*cnt)++; wkey(w, k); w32(w, 0x2000); w32(w, v != 0); }

/* ports the next reply_body carries (0x15000 mach_recv for monitor, 0xd000 mach_send for XPCServiceEndpointPort) */
#define MAXRPORTS 16
static mach_port_t g_rports[MAXRPORTS]; static mach_msg_type_name_t g_rdisps[MAXRPORTS]; static unsigned g_nrports;
static int rport_add(mach_port_t port, mach_msg_type_name_t disp)
{
    if (port == MACH_PORT_NULL || g_nrports >= MAXRPORTS) return 0;
    g_rports[g_nrports] = port; g_rdisps[g_nrports] = disp; g_nrports++;
    return 1;
}
/* the destination's disposition for the next reply_body: a reply's send-once right, or a monitor port's send right (COPY_SEND) */
static mach_msg_type_name_t g_ddisp = MACH_MSG_TYPE_MOVE_SEND_ONCE;
/* Send NB serialised entries and return the number of port descriptors sent. */
static unsigned reply_body(mach_port_t reply, unsigned rpid, unsigned rver, const struct wbuf *body, unsigned nb, unsigned rid_req)
{
    static union { mach_msg_header_t align; unsigned char b[sizeof(mach_msg_header_t) + sizeof(mach_msg_body_t) + MAXRPORTS * sizeof(mach_msg_port_descriptor_t) + WBUF_MAX + 128]; } mp;
    static struct { mach_msg_header_t h; unsigned char x[WBUF_MAX + 128]; } m;
    unsigned nrp = g_nrports; g_nrports = 0;
    mach_port_t ports[MAXRPORTS]; mach_msg_type_name_t disps[MAXRPORTS];
    for (unsigned i = 0; i < nrp; i++) { ports[i] = g_rports[i]; disps[i] = g_rdisps[i]; }
    mach_msg_type_name_t ddisp = g_ddisp; g_ddisp = MACH_MSG_TYPE_MOVE_SEND_ONCE;
    static struct wbuf w;
    memset(&m.h, 0, sizeof m.h); w.n = 0; w.over = 0;
    memcpy(w.b, g_magic, 4); w.n = 4; w32(&w, 5); w32(&w, 0xf000);
    /* the Mac's launchd answers these routines with the body alone (oracle 43577666804: count 1 for 0x2c8), no rec_execcnt or req_pid */
    unsigned lenat = w.n; w32(&w, 0); w32(&w, nb);
    (void)rpid; (void)rver;
    if (body->over || body->n > sizeof w.b - w.n) {
        /* never a partial answer: the routine's error, ENOMEM (no space for the answer) */
        fprintf(stderr, "lshost: reply to 0x%x does not fit in %u bytes: answered error 12\n", rid_req, (unsigned)WBUF_MAX);
        w.n = lenat; w.over = 0; w32(&w, 0); w32(&w, 1);
        wkey(&w, "error"); w32(&w, 0x3000); w64(&w, 12);
        nrp = 0;
    } else wput(&w, body->b, body->n);
    unsigned len = w.n - lenat - 4; memcpy(w.b + lenat, &len, 4);
    if (!getenv("LSHOST_QUIET")) { fprintf(stderr, "lshost: reply to 0x%x:\n", rid_req); hexdump(w.b, w.n); }
    mach_msg_header_t *hp = &m.h;
    if (nrp > 0) {
        size_t hdr_n = sizeof(mach_msg_header_t) + sizeof(mach_msg_body_t) + nrp * sizeof(mach_msg_port_descriptor_t);
        memset(mp.b, 0, hdr_n);
        mach_msg_header_t *mh = (mach_msg_header_t *)mp.b;
        mach_msg_body_t *bd = (mach_msg_body_t *)(mp.b + sizeof(mach_msg_header_t));
        mach_msg_port_descriptor_t *ds = (mach_msg_port_descriptor_t *)(mp.b + sizeof(mach_msg_header_t) + sizeof(mach_msg_body_t));
        mh->msgh_bits = MACH_MSGH_BITS(ddisp, 0) | MACH_MSGH_BITS_COMPLEX;
        mh->msgh_size = (mach_msg_size_t)(hdr_n + w.n);
        bd->msgh_descriptor_count = nrp;
        for (unsigned i = 0; i < nrp; i++) {
            ds[i].name = ports[i]; ds[i].disposition = disps[i]; ds[i].type = MACH_MSG_PORT_DESCRIPTOR;
        }
        memcpy(mp.b + hdr_n, w.b, w.n);
        hp = mh;
    } else {
        memcpy(m.x, w.b, w.n);
        m.h.msgh_bits = MACH_MSGH_BITS(ddisp, 0);
        m.h.msgh_size = (mach_msg_size_t)(sizeof m.h + w.n);
    }
    hp->msgh_remote_port = reply; hp->msgh_id = REPLY_ID;
    kern_return_t kr = mach_msg(hp, MACH_SEND_MSG, hp->msgh_size, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "lshost: job reply failed 0x%x\n", kr);
    return kr == KERN_SUCCESS ? nrp : 0;
}

static void sjob_names_reset(pid_t pid)
{
    for (int e = 0; e < nreg; e++) {
        if (!reg[e].moved || reg[e].cpid != (unsigned)pid || reg[e].loaded_job >= 0) continue;
        mach_port_t p = MACH_PORT_NULL;
        mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p);
        mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND);
        fprintf(stderr, "lshost: %s: its job (pid %d) has exited, a new port (old send rights are dead names)\n", reg[e].name, pid);
        reg[e].port = p; reg[e].moved = 0; reg[e].cpid = 0;
    }
}

static void sjob_reap(void)
{
    for (int i = 0; i < nsj; i++) {
        int st;
        if (!sj[i].done && sj[i].pid > 0 && waitpid(sj[i].pid, &st, WNOHANG) == sj[i].pid) {
            pid_t gone = sj[i].pid;
            jm_cache_drop(gone);
            sim_rendezvous_drop(gone);
            sj[i].done = 1; sj[i].st = st; mon_end(sj[i].mon, &sj[i].nmon, sj[i].label, sj[i].program, sj[i].addl, sj[i].addl_n, st);
            if ((sj[i].ext && !sj[i].multi) || (!sj[i].xpcsvc && sj[i].svcs && *sj[i].svcs)) sjob_names_reset(gone);
            fprintf(stderr, "lshost: job %s pid %d exited status 0x%x\n", sj[i].label, gone, st);
        }
    }
}

static void job_state(struct wbuf *w, unsigned *nb, struct sjob *j)
{
    sjob_reap();
    if (!j->done) { wik(w, nb, "job-state", 0x4000, 1); wik(w, nb, "pid", 0x3000, j->pid); }
    else { wik(w, nb, "job-state", 0x4000, 3); wik(w, nb, "wait4-status", 0x3000, j->st); }  /* exited: 3 (observed, 43609574933) */
}

static void sjob_set_addl(struct sjob *j, const unsigned char *ap, const unsigned char *e)
{
    free(j->addl); j->addl = NULL; j->addl_n = 0;
    if (!ap) return;
    unsigned n = xsize(ap, e);
    if (!n || ap + n > e) return;
    j->addl = malloc(n);
    if (j->addl) { memcpy(j->addl, ap, n); j->addl_n = n; }
}

static void sjob_clone(struct sjob *dst, const struct sjob *src)
{
    memcpy(dst, src, sizeof *dst);
    dst->pid = 0; dst->done = 1; dst->st = 0; dst->nmon = 0; dst->runs = 0;
    dst->addl = NULL; dst->addl_n = 0;
    if (src->addl && src->addl_n) {
        dst->addl = malloc(src->addl_n);
        if (dst->addl) { memcpy(dst->addl, src->addl, src->addl_n); dst->addl_n = src->addl_n; }
    }
    dst->argv = src->argv ? sdup(src->argv) : NULL;
    dst->envw = src->envw ? sdup(src->envw) : NULL;
    dst->svcs = src->svcs ? sdup(src->svcs) : NULL;
}

static char *xarr_join(const unsigned char *arr, const unsigned char *e, char sep)
{
    if (!arr || arr + 12 > e || *(const unsigned *)arr != 0xe000) return sdup("");
    unsigned cnt = *(const unsigned *)(arr + 8);
    const unsigned char *q = arr + 12;
    size_t cap = 256, len = 0;
    char *out = malloc(cap);
    if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); }
    out[0] = 0;
    for (unsigned i = 0; i < cnt && q < e; i++) {
        const char *s = xstr(q);
        unsigned n = xsize(q, e);
        if (!n || q + n > e) break;
        if (s && *s) {
            size_t sl = strlen(s);
            while (len + sl + 2 > cap) { cap *= 2; out = realloc(out, cap); if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); } }
            if (len) out[len++] = sep;
            memcpy(out + len, s, sl); len += sl; out[len] = 0;
        }
        q += n;
    }
    return out;
}

static char *xdict_envw(const unsigned char *ev, const unsigned char *e, const char *base)
{
    size_t cap = (base ? strlen(base) : 0) + 256, len = 0;
    char *out = malloc(cap);
    if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); }
    out[0] = 0;
    if (ev && ev + 12 <= e && *(const unsigned *)ev == 0xf000) {
        unsigned cnt = *(const unsigned *)(ev + 8);
        const unsigned char *q = ev + 12;
        for (unsigned i = 0; i < cnt && q < e; i++) {
            size_t kl = strnlen((const char *)q, (size_t)(e - q));
            const unsigned char *v = q + ((kl + 4) & ~3u);
            unsigned n = xsize(v, e);
            if (!n || v + n > e) break;
            const char *sv = xstr(v);
            if (sv) {
                size_t sl = strlen(sv), need = kl + 1 + sl + 2;
                while (len + need > cap) { cap *= 2; out = realloc(out, cap); if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); } }
                if (len) out[len++] = '\x1f';
                memcpy(out + len, q, kl); len += kl;
                out[len++] = '=';
                memcpy(out + len, sv, sl); len += sl;
                out[len] = 0;
            }
            q = v + n;
        }
    }
    if (base && *base) {
        size_t bl = strlen(base);
        while (len + bl + 2 > cap) { cap *= 2; out = realloc(out, cap); if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); } }
        if (len) out[len++] = '\x1f';
        memcpy(out + len, base, bl); len += bl; out[len] = 0;
    }
    return out;
}

/* the names in a job plist's MachServices dictionary, ',' between; a name whose value is false is left out */
static char *xdict_names(const unsigned char *d, const unsigned char *e)
{
    size_t cap = 256, len = 0;
    char *out = malloc(cap);
    if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); }
    out[0] = 0;
    if (!d || d + 12 > e || *(const unsigned *)d != 0xf000) return out;
    unsigned cnt = *(const unsigned *)(d + 8);
    const unsigned char *q = d + 12;
    for (unsigned i = 0; i < cnt && q < e; i++) {
        size_t kl = strnlen((const char *)q, (size_t)(e - q));
        if (q + kl >= e) break;
        const unsigned char *v = q + ((kl + 4) & ~3u);
        unsigned n = xsize(v, e);
        if (!n || v + n > e) break;
        if (kl && (*(const unsigned *)v != 0x2000 || *(const unsigned *)(v + 4) != 0)) {
            while (len + kl + 2 > cap) { cap *= 2; out = realloc(out, cap); if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); } }
            if (len) out[len++] = ',';
            memcpy(out + len, q, kl); len += kl; out[len] = 0;
        }
        q = v + n;
    }
    return out;
}

static char *xdict_subsvcs(const unsigned char *sub, const unsigned char *e, const char *label)
{
    if (!sub || sub + 12 > e || *(const unsigned *)sub != 0xf000 || !label || !*label) return sdup("");
    unsigned cnt = *(const unsigned *)(sub + 8);
    const unsigned char *q = sub + 12;
    size_t ll = strlen(label), cap = 256, len = 0;
    char *out = malloc(cap);
    if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); }
    out[0] = 0;
    for (unsigned i = 0; i < cnt && q < e; i++) {
        size_t kl = strnlen((const char *)q, (size_t)(e - q));
        if (q + kl >= e) break;
        const unsigned char *v = q + ((kl + 4) & ~3u);
        unsigned n = xsize(v, e);
        if (!n || v + n > e) break;
        int on = *(const unsigned *)v != 0x2000 || (v + 8 <= e && *(const unsigned *)(v + 4) != 0);
        if (kl && on) {
            size_t need = ll + 1 + kl + 2;
            while (len + need > cap) { cap *= 2; out = realloc(out, cap); if (!out) { fprintf(stderr, "lshost: out of memory\n"); exit(2); } }
            if (len) out[len++] = ',';
            memcpy(out + len, label, ll); len += ll;
            out[len++] = '.';
            memcpy(out + len, q, kl); len += kl;
            out[len] = 0;
        }
        q = v + n;
    }
    return out;
}

static const char *xext_label(const unsigned char *ov, const unsigned char *xs, const unsigned char *mbs, const unsigned char *e, const char *prog)
{
    const char *label = (mbs && mbs + 12 <= e && *(const unsigned *)mbs == 0xe000 && *(const unsigned *)(mbs + 8) > 0) ? xstr(mbs + 12) : NULL;
    if (!label || !*label) label = ov ? xstr(xfind(ov, e, "CFBundleIdentifier")) : NULL;
    if (!label || !*label) {
        const unsigned char *ap = xs ? xfind(xs, e, "_AdditionalProperties") : NULL;
        const unsigned char *rb = ap ? xfind(ap, e, "RunningBoard") : NULL;
        const unsigned char *id = rb ? xfind(rb, e, "RunningBoardLaunchedIdentity") : NULL;
        label = id ? xstr(xfind(id, e, "i")) : NULL;
    }
    if (!label || !*label) { const char *sl = strrchr(prog, '/'); label = sl ? sl + 1 : prog; }
    return label;
}

static int xext_is_multi(const unsigned char *xs, const unsigned char *mbs, const unsigned char *e)
{
    const unsigned char *mi = xs ? xfind(xs, e, "_MultipleInstances") : NULL;
    if (mi && mi + 8 <= e && *(const unsigned *)mi == 0x2000 && *(const unsigned *)(mi + 4) != 0) return 1;
    if (mbs && mbs + 12 <= e && *(const unsigned *)mbs == 0xe000 && *(const unsigned *)(mbs + 8) > 0) return 1;
    return 0;
}

static int sjob_has_svc(const struct sjob *j, const char *n)
{
    if (!j || !n || !*n) return 0;
    return !strcmp(j->label, n) || (j->svcs && *j->svcs && in_list(j->svcs, n));
}

static int g_cout = -1, g_cerr = -1;  /* lshost's original stdout and stderr when LSHOST_LOG took their place, or -1 */

/* mo-4zvmmv: is LABEL the job of the app APP? runningboardd's label is UIKitApplication:APP[xxxx][rb-legacy] */
static int is_client_app(const char *label, const char *app)
{
    static const char pre[] = "UIKitApplication:";
    size_t n = app ? strlen(app) : 0;
    return n && label && !strncmp(label, pre, sizeof pre - 1) && !strncmp(label + sizeof pre - 1, app, n) && label[sizeof pre - 1 + n] == '[';
}

static pid_t sjob_spawn(struct sjob *j, const unsigned char *pl, const unsigned char *e)
{
    char *av[128], *env[1024]; int na = 0, ne = 0;
    static char envbuf[64][1100];
    char *ab = NULL, *eb = NULL;
    const unsigned char *pa = pl ? xfind(pl, e, "ProgramArguments") : NULL;
    if (pa && *(const unsigned *)pa == 0xe000) {
        unsigned cnt = *(const unsigned *)(pa + 8); const unsigned char *q = pa + 12;
        for (unsigned i = 0; i < cnt && na < 127; i++) { const char *a = xstr(q); if (a) av[na++] = (char *)a; q += xsize(q, e); }
    } else if (!pl && j->argv && *j->argv) {
        ab = sdup(j->argv);
        for (char *q = ab, *t; na < 127 && (t = strsep(&q, "\x1f")); ) if (*t) av[na++] = t;
    }
    if (!na) av[na++] = j->program;
    av[na] = NULL;
    /* launchd's environment for the job: lshost's own (as the services get it), XPC_SERVICE_NAME, then the plist's EnvironmentVariables */
    int nb = 0;
    snprintf(envbuf[nb], sizeof envbuf[nb], "XPC_SERVICE_NAME=%s", j->label); env[ne++] = envbuf[nb++];
    /* 10.INIX-694: launchd starts an XPC service with XPC_FLAGS=8009 in its exec environment (Mac oracle 43581973670, `ps eww` of the helper
     * and of fixtures/xpc694.c); the services and clients of the command line keep LSHOST_XPC_FLAGS / 0x0 */
    if (j->xpcsvc) { snprintf(envbuf[nb], sizeof envbuf[nb], "XPC_FLAGS=8009"); env[ne++] = envbuf[nb++]; }
    /* diagnosis switch: LSHOST_XPC_ENV "KEY=VALUE,..." goes to the XPC service jobs only (for example DXRUN_TRACE=1 on the helper alone) */
    const char *xe = j->xpcsvc ? getenv("LSHOST_XPC_ENV") : NULL;
    for (const char *q = xe; q && *q && nb < 64; ) {
        size_t l = strcspn(q, ",");
        if (l && l < sizeof envbuf[nb]) { memcpy(envbuf[nb], q, l); envbuf[nb][l] = 0; env[ne++] = envbuf[nb++]; }
        q += l; if (*q) q++;
    }
    const unsigned char *ev = pl ? xfind(pl, e, "EnvironmentVariables") : NULL;
    if (ev && *(const unsigned *)ev == 0xf000) {
        unsigned cnt = *(const unsigned *)(ev + 8); const unsigned char *q = ev + 12;
        for (unsigned i = 0; i < cnt && q < e && nb < 64; i++) {
            const char *k = (const char *)q; size_t kl = strlen(k); const unsigned char *v = q + ((kl + 4) & ~3u);
            if (xstr(v)) { snprintf(envbuf[nb], sizeof envbuf[nb], "%s=%s", k, xstr(v)); env[ne++] = envbuf[nb++]; }
            q = v + xsize(v, e);
        }
    } else if (!pl && j->envw && *j->envw) {
        eb = sdup(j->envw);
        for (char *q = eb, *t; ne < 512 && (t = strsep(&q, "\x1f")); ) {
            if (!*t) continue;
            size_t kl = strcspn(t, "="); int dup = 0;
            for (int k = 0; k < ne && !dup; k++) dup = !strncmp(env[k], t, kl + 1);
            if (!dup) env[ne++] = t;
        }
    }
    /* and with the device's home, as the daemons get it: HOME=DATA, CFFIXED_USER_HOME=DATA, TMPDIR=DATA/tmp/ (the same oracle, xpc694-env).
     * LSHOST_XPC_HOME is that DATA path (sim-launch); applied after j->envw so 0x3ef/0x3f2 container envvars win when set. */
    const char *xh = j->xpcsvc ? getenv("LSHOST_XPC_HOME") : NULL;
    if (xh && *xh) {
        static const char *const hks[] = {"HOME=", "CFFIXED_USER_HOME=", "TMPDIR="};
        for (int hi = 0; hi < 3 && nb < 64; hi++) {
            size_t kl = strlen(hks[hi]); int dup = 0;
            for (int k = 0; k < ne && !dup; k++) dup = !strncmp(env[k], hks[hi], kl);
            if (!dup) { snprintf(envbuf[nb], sizeof envbuf[nb], hi == 2 ? "%s%s/tmp/" : "%s%s", hks[hi], xh); env[ne++] = envbuf[nb++]; }
        }
    }
    apply_lowprio_env(j->label, env, &ne, 1022);
    apply_nolog_env(j->label, env, &ne, 1022);
    for (char **q = environ; *q && ne < 1023; q++) {
        if (!strncmp(*q, "LSHOST_", 7)) continue;
        size_t kl = strcspn(*q, "="); int dup = 0;
        for (int k = 0; k < ne && !dup; k++) dup = !strncmp(env[k], *q, kl + 1);
        if (!dup) env[ne++] = *q;
    }
    static char ib[8192];
    if (ne < 1023) submit_insert(env, &ne, ib, sizeof ib);
    env[ne] = NULL;
    posix_spawnattr_t sa; posix_spawnattr_init(&sa); posix_spawnattr_setflags(&sa, POSIX_SPAWN_SETSID);
    posix_spawn_file_actions_t fa, *fap = NULL;
    if (g_cout >= 0 && !j->xpcsvc && is_client_app(j->label, getenv("LSHOST_CLIENT_APP"))) {
        posix_spawn_file_actions_init(&fa); fap = &fa;
        posix_spawn_file_actions_adddup2(&fa, g_cout, 1); posix_spawn_file_actions_adddup2(&fa, g_cerr, 2);
    }
    pid_t p = 0;
    int r = posix_spawn(&p, j->program, fap, &sa, av, env);
    if (fap) posix_spawn_file_actions_destroy(fap);
    posix_spawnattr_destroy(&sa);
    free(ab); free(eb);
    if (r) { fprintf(stderr, "lshost: job %s: spawn %s: %d\n", j->label, j->program, r); return -r; }
    fprintf(stderr, "lshost: job %s: spawned %s pid %d\n", j->label, j->program, p); spawned_add(p);
    return p;
}

/* 14.INIX-826: launchd refuses copyJobsManagedBy and 0x3f0 to a caller without the entitlement (the Mac, oracle 43577666804: an app gets
 * {error: 144}, "Requestor lacks required entitlement"; runningboardd, which holds com.apple.private.xpc.launchd.job-manager, is answered).
 * Fail closed: the caller is allowed only when its entitlements are read (its signature's blob, or the __entitlements plist a simulator
 * binary carries) and hold the key. 1: refuse (key absent, no entitlements, or nothing could be read: that is logged with the pid and path). */
int csops(pid_t pid, unsigned int ops, void *useraddr, size_t usersize);
int proc_pidpath(int pid, void *buffer, uint32_t buffersize);  /* libproc (no libproc.h in the simulator SDK) */
#define JOB_MANAGER_KEY "com.apple.private.xpc.launchd.job-manager"
#define MAX_JM_CACHE 1024
static struct {
    unsigned pid;
    unsigned ver;
    unsigned char valid;
    unsigned char lacks;
} g_jm_cache[MAX_JM_CACHE];
static int g_jm_next;

static void jm_cache_drop(pid_t pid)
{
    if (pid <= 0) return;
    unsigned upid = (unsigned)pid;
    for (int i = 0; i < MAX_JM_CACHE; i++)
        if (g_jm_cache[i].valid && g_jm_cache[i].pid == upid) g_jm_cache[i].valid = 0;
}

static void jm_cache_put(unsigned pid, unsigned ver, int lacks)
{
    if (!pid || !ver) return;
    int slot = -1;
    for (int i = 0; i < MAX_JM_CACHE; i++) {
        if (g_jm_cache[i].valid && g_jm_cache[i].pid == pid && g_jm_cache[i].ver == ver) {
            g_jm_cache[i].lacks = (unsigned char)(lacks != 0);
            return;
        }
        if (slot < 0 && !g_jm_cache[i].valid) slot = i;
    }
    if (slot < 0) {
        slot = g_jm_next;
        g_jm_next = (g_jm_next + 1) % MAX_JM_CACHE;
    }
    g_jm_cache[slot].pid = pid;
    g_jm_cache[slot].ver = ver;
    g_jm_cache[slot].lacks = (unsigned char)(lacks != 0);
    g_jm_cache[slot].valid = 1;
}

static int lacks_job_manager(unsigned pid, unsigned ver)
{
    if (pid && ver) {
        for (int i = 0; i < MAX_JM_CACHE; i++)
            if (g_jm_cache[i].valid && g_jm_cache[i].pid == pid && g_jm_cache[i].ver == ver)
                return g_jm_cache[i].lacks;
    }
    static char blob[65536];
    const char *k = "<key>" JOB_MANAGER_KEY "</key>";
    size_t kl = strlen(k);
    int read_any = 0, scan_err = 0;
    memset(blob, 0, sizeof blob);
    /* csops success with nothing copied: the signature carries no entitlements (read, none); an error: not read */
    if (csops((pid_t)pid, 7 /* CS_OPS_ENTITLEMENTS_BLOB */, blob, sizeof blob - 1) == 0) {
        read_any = 1;
        if (blob[8] && memmem(blob + 8, sizeof blob - 9, k, kl)) {
            jm_cache_put(pid, ver, 0);
            return 0;
        }
    }
    char path[4096] = "";  /* PROC_PIDPATHINFO_MAXSIZE */
    if (proc_pidpath((int)pid, path, sizeof path) > 0) {
        int fd = open(path, O_RDONLY | O_CLOEXEC);
        if (fd >= 0) {
            static char buf[1 << 16];
            size_t keep = 0;
            ssize_t n;
            while ((n = read(fd, buf + keep, sizeof buf - keep)) > 0) {
                size_t len = keep + (size_t)n;
                if (memmem(buf, len, "<!DOCTYPE plist", 15)) read_any = 1;
                if (memmem(buf, len, k, kl)) {
                    close(fd);
                    jm_cache_put(pid, ver, 0);
                    return 0;
                }
                keep = len < kl + 16 ? len : kl + 16;
                memmove(buf, buf + len - keep, keep);
            }
            if (n < 0) scan_err = 1;
            close(fd);
        } else if (!blob[8]) {
            scan_err = 1;
        }
    } else if (!blob[8]) {
        scan_err = 1;
    }
    if (!read_any) fprintf(stderr, "lshost: entitlements of pid %u (%s) could not be read: refused\n", pid, path[0] ? path : "no path");
    else if (!scan_err) jm_cache_put(pid, ver, 1);
    return 1;
}

/* 10.INIX-694: XPC service jobs, as launchd_sim holds them for the XPCServices bundles of the runtime (com.apple.MobileInstallationHelperService:
 * installd connects to it by name; started on demand, `immediate reason = ipc (mach)`, Mac oracle 43581973670).
 *   LSHOST_XPC_SERVICES  "LABEL|PROGRAM|KEY=s:VALUE,KEY=b:0|1...;..." one entry per bundle, written by sim-launch from the bundle's Info.plist:
 *                        LABEL its CFBundleIdentifier, PROGRAM the bundle path and CFBundleExecutable, then its XPCService dictionary
 *   LSHOST_XPC_HOME      the device's data path: the services' HOME, CFFIXED_USER_HOME and TMPDIR (DATA/tmp/), as launchd_sim gives them
 * The label is the job's endpoint name (sim-launch serves it). A look-up of it starts the job if it is not running; the job then checks the
 * endpoint in as any service does. Its request 0x2ce {self: true, type: 6} (the caller's own job) is answered from this entry. */
#define ROUTINE_SELF_JOB 0x400002ce
/* the job's xpcservice-dict, as launchd answers it. ITEMS..END is the bundle's XPCService dictionary from sim-launch ("KEY=s:VALUE" or
 * "KEY=b:0|1", comma-separated). The Mac (iOS 27.0 simulator):
 *   oracle 43581973670  bundle {ServiceType: System}                                      -> {EnableTransactions: true, EnablePressuredExit: true, ServiceType}
 *   oracle 43599862276  bundle {EnableTransactions: false, RunLoopType: NSRunLoop, ServiceType} -> {EnableTransactions: false, RunLoopType,
 *                       EnablePressuredExit: false, ServiceType}
 * So the bundle's keys pass unchanged, EnableTransactions is true when the bundle does not set it, and EnablePressuredExit, when not set,
 * takes EnableTransactions' value. The added keys come first, then the bundle's keys in their order. */
static void xsvc_dict_ext(struct sjob *j, const char *items, const char *end, const unsigned char *sub, const unsigned char *sub_e)
{
    static struct wbuf d; d.n = 0; unsigned nd = 0;
    char buf[2048]; size_t l = (size_t)(end - items) < sizeof buf - 1 ? (size_t)(end - items) : sizeof buf - 1;
    memcpy(buf, items, l); buf[l] = 0;
    /* the bundle's value of KEY: 1 or 0 for a bool, -1 when the bundle does not set it */
    #define XSV_BOOL(KEY) ({ int v_ = -1; const char *q_ = buf; size_t l_ = strlen(KEY "=b:"); \
        for (;;) { if (!strncmp(q_, KEY "=b:", l_)) { v_ = q_[l_] == '1'; break; } q_ = strchr(q_, ','); if (!q_) break; q_++; } v_; })
    int et = XSV_BOOL("EnableTransactions"), pe = XSV_BOOL("EnablePressuredExit");
    if (et < 0) wbk(&d, &nd, "EnableTransactions", 1);
    if (pe < 0) wbk(&d, &nd, "EnablePressuredExit", et < 0 ? 1 : et);
    #undef XSV_BOOL
    for (char *it = buf, *nx; it && *it; it = nx) {
        nx = strchr(it, ','); if (nx) *nx++ = 0;
        char *eq = strchr(it, '=');
        if (!eq || strlen(eq) < 3 || eq[2] != ':') { fprintf(stderr, "lshost: %s: bad XPCService item %s\n", j->label, it); continue; }
        *eq = 0;
        if (eq[1] == 'b') wbk(&d, &nd, it, eq[3] == '1');
        else if (eq[1] == 's') wsk(&d, &nd, it, eq + 3);
    }
    if (sub && sub_e && sub + 12 <= sub_e && *(const unsigned *)sub == 0xf000) {
        unsigned sn = xsize(sub, sub_e);
        if (sn && sub + sn <= sub_e) { nd++; wkey(&d, "_AdditionalSubServices"); wput(&d, sub, sn); }
    }
    struct wbuf *w = &d;
    unsigned char *o = j->xsd; unsigned n = 0;
    unsigned t = 0xf000, len = 4 + w->n;
    if (12 + w->n > sizeof j->xsd) { fprintf(stderr, "lshost: %s: XPCService too large\n", j->label); return; }
    memcpy(o + n, &t, 4); n += 4; memcpy(o + n, &len, 4); n += 4; memcpy(o + n, &nd, 4); n += 4;
    memcpy(o + n, w->b, w->n); n += w->n;
    j->xsd_n = n;
}
static void xsvc_dict(struct sjob *j, const char *items, const char *end)
{
    xsvc_dict_ext(j, items, end, NULL, NULL);
}

static void xsvc_load(void)
{
    const char *p = getenv("LSHOST_XPC_SERVICES");
    while (p && *p && nsj < MAXSJ) {
        const char *end = strchr(p, ';'); if (!end) end = p + strlen(p);
        const char *b1 = memchr(p, '|', (size_t)(end - p)), *b2 = b1 ? memchr(b1 + 1, '|', (size_t)(end - b1 - 1)) : NULL;
        if (!b1 || !b2 || (size_t)(b1 - p) >= 256 || (size_t)(b2 - b1 - 1) >= 1024) { fprintf(stderr, "lshost: bad LSHOST_XPC_SERVICES entry\n"); break; }
        struct sjob *j = &sj[nsj++];
        memset(j, 0, sizeof *j);
        memcpy(j->label, p, (size_t)(b1 - p)); memcpy(j->program, b1 + 1, (size_t)(b2 - b1 - 1));
        strncpy(j->bundle, j->label, sizeof j->bundle - 1);
        j->xpcsvc = 1; j->done = 1;  /* not running until a look-up */
        for (int k = 0; k < 16; k++) j->uuid[k] = (unsigned char)(0xa0 + nsj * 16 + k);
        xsvc_dict(j, b2 + 1, end);
        fprintf(stderr, "lshost: XPC service %s (%s)\n", j->label, j->program);
        p = *end ? end + 1 : end;
    }
}

/* the XPC service job named N, started if it is not running (launchd starts it on demand when a client looks its endpoint up) */
static void xsvc_start(struct sjob *j)
{
    sjob_reap();
    if (!j->done) return;
    pid_t p = sjob_spawn(j, NULL, NULL);
    if (p > 0) { j->pid = p; j->done = 0; j->st = 0; }
}
static void xsvc_demand(const char *n, const unsigned char *inst)
{
    for (int i = 0; i < nsj; i++) {
        struct sjob *j = &sj[i];
        if (!j->xpcsvc || j->ext_inst || (j->ext && j->multi) || !sjob_has_svc(j, n) || j->inst != (inst != NULL) || (inst && memcmp(j->iid, inst, 16))) continue;
        xsvc_start(j);
        return;
    }
}

/* 14.INIX-814 (G3): bundled XPC services in the requester's pid domain. The XPC services of an app, and of a framework it loads (WebKit's
 * WebContent, Networking and GPU), are launchd jobs of the pid domain of the process that connects to them. libxpc's calls (E3 run of wkprobe,
 * Mac libxpc 26.5, 25G83):
 *   xpc_connection_create(NAME) + resume: look-up 0x324 {type, handle (the requester's pid), name, flags, lookup-handle}. launchd starts the
 *                       service on that look-up and answers {port}. Answered "no such service", the connection is invalid at once.
 *   xpc_connection_set_bootstrap(conn, dict): routine 0x2c6 {handle: u64 (the pid), name, type: u64 5, bootstrap: {_NSBundleEntry:
 *                       {MainBundleLanguages: [string]}}}, sent from a queue of the connection (libxpc.dylib + 0x102f8 of the cache). libxpc
 *                       releases the reply and checks only that it has no "error" (the request builder), so the answer is the plain
 *                       {rec_execcnt, req_pid} of launchd's success.
 * So a name that is not served is looked for as NAME.xpc: in the requester's bundle (<app>/Contents/XPCServices; its path from proc_pidpath),
 * and the frameworks in <app>/Contents/Frameworks, in the framework directories of LSHOST_XPC_PATHS "DIR:DIR...", then in the system
 * frameworks (X.framework/Versions/A/XPCServices; WebKit's are there). A bundle found makes an XPC service job, and the look-up starts it as launchd does (XPC_SERVICE_NAME, XPC_FLAGS=8009); the job
 * checks the endpoint in as any service does. A name that has no bundle keeps "no such service". */
#define ROUTINE_BUNDLE_SVC 0x400002c6
static int is_xsvc(const char *n)
{
    for (int i = 0; i < nsj; i++) if (sj[i].xpcsvc && sjob_has_svc(&sj[i], n)) return 1;
    return 0;
}

/* mo-4zvmmv: a name in the MachServices of a running submitted job (0x3e8): launchd registers them when it takes the job. FrontBoard passes an app's
 * Info.plist SBMachServices there; visionOS's RealityHUD stops when it cannot check in its own service. Not done yet: XPCServiceEndpoints of such a job
 * in put_attrs (no oracle of an app job with MachServices) */
static int is_app_service(const char *n)
{
    for (int i = 0; i < nsj; i++) if (!sj[i].xpcsvc && !sj[i].done && sj[i].svcs && *sj[i].svcs && in_list(sj[i].svcs, n)) return 1;
    return 0;
}

/* 14.INIX-814: _MultipleInstances. launchd runs one job for each instance UUID that a client sends with its look-up 0x324 ("instance", set by
 * xpc_connection_set_instance; WebKit gives each page's WebContent process its own). The service job of the bundle is the template: its
 * instance jobs are copies of it, each with its own process and its own endpoint, keyed by (name, UUID). A look-up of an instance that runs
 * reuses its job. A look-up with no UUID, or a service without the key, keeps one job for the name. A service's check-in names the service only:
 * the instance is the job whose pid made the check-in. */
static struct sjob *xsvc_template(const char *n)
{
    for (int i = 0; i < nsj; i++) if (sj[i].xpcsvc && !sj[i].inst && sj[i].multi && sjob_has_svc(&sj[i], n)) return &sj[i];
    return NULL;
}
static void xsvc_instkey(char *out, size_t cap, const char *n, const unsigned char *iid)
{
    int l = snprintf(out, cap, "%s#", n);
    for (int k = 0; k < 16 && (size_t)l + 3 < cap; k++) l += snprintf(out + l, cap - (size_t)l, "%02x", iid[k]);
}
/* the endpoint key of NAME for a look-up with INST, or for the check-in of pid RPID (INST NULL, CHECKIN 1); NAME itself when it has no instances.
 * A look-up makes the instance job on its first request. */
static const char *xsvc_regkey(char *out, size_t cap, const char *n, const unsigned char *inst, int checkin, unsigned rpid)
{
    struct sjob *t = xsvc_template(n);
    if (!t) return n;
    if (checkin) {
        for (int i = 0; i < nsj; i++)
            if (sj[i].xpcsvc && sj[i].inst && !sj[i].done && sj[i].pid == (pid_t)rpid && sjob_has_svc(&sj[i], n)) { xsvc_instkey(out, cap, n, sj[i].iid); return out; }
        return n;
    }
    if (!inst) return n;
    for (int i = 0; i < nsj; i++)
        if (sj[i].xpcsvc && sj[i].inst && !memcmp(sj[i].iid, inst, 16) && sjob_has_svc(&sj[i], n)) { xsvc_instkey(out, cap, n, inst); return out; }
    if (t->ext) { xsvc_instkey(out, cap, n, inst); return out; }
    if (nsj == MAXSJ) { fprintf(stderr, "lshost: no room for an instance job of %s\n", n); return n; }
    struct sjob *j = &sj[nsj++];
    sjob_clone(j, t);
    j->inst = 1; memcpy(j->iid, inst, 16);
    for (int k = 0; k < 16; k++) j->uuid[k] = (unsigned char)(0xa0 + nsj * 16 + k);
    j->uuid[8] = (unsigned char)nsj; j->uuid[9] = 0xee;
    xsvc_instkey(out, cap, n, inst);
    fprintf(stderr, "lshost: XPC service %s: instance job %s\n", n, out + strlen(n) + 1);
    return out;
}

/* the executable of the bundle DIR/NAME.xpc: macOS deep layout (Contents/MacOS/NAME, or the only regular file there),
 * then iOS shallow layout (NAME.xpc/NAME, or an executable regular file beside NAME.xpc/Info.plist); 1 when found (14.INIX-815) */
static int xsvc_bundle_exe(const char *dir, const char *name, char *out, size_t cap)
{
    char b[2048], p[2200]; struct stat st; int n;
    if (!cap) return 0;
    /* Fast reject when DIR/NAME.xpc does not exist as a directory (one stat instead of three syscalls on misses) */
    n = snprintf(b, sizeof b, "%s/%s.xpc", dir, name);
    if (n < 0 || (size_t)n >= sizeof b || stat(b, &st) || !S_ISDIR(st.st_mode)) return 0;
    n = snprintf(p, sizeof p, "%s/Contents/MacOS", b);
    if (n >= 0 && (size_t)n < sizeof p) {
        n = snprintf(out, cap, "%s/%s", p, name);
        if (n >= 0 && (size_t)n < cap && !stat(out, &st) && S_ISREG(st.st_mode)) return 1;
        DIR *d = opendir(p);
        if (d) {
            struct dirent *e; int found = 0;
            while (!found && (e = readdir(d))) {
                if (e->d_name[0] == '.') continue;
                n = snprintf(out, cap, "%s/%s", p, e->d_name);
                if (n < 0 || (size_t)n >= cap) continue;
                found = !stat(out, &st) && S_ISREG(st.st_mode);
            }
            closedir(d);
            if (found) return 1;
        }
    }
    /* iOS Simulator shallow .xpc bundle: DIR/NAME.xpc/Info.plist + executable directly inside DIR/NAME.xpc */
    n = snprintf(p, sizeof p, "%s/Info.plist", b);
    if (n < 0 || (size_t)n >= sizeof p) return 0;
    if (stat(p, &st) || !S_ISREG(st.st_mode)) return 0;
    n = snprintf(out, cap, "%s/%s", b, name);
    if (n >= 0 && (size_t)n < cap && !stat(out, &st) && S_ISREG(st.st_mode)) return 1;
    DIR *d = opendir(b); if (!d) return 0;
    struct dirent *e; int found = 0;
    while (!found && (e = readdir(d))) {
        if (e->d_name[0] == '.' || !strcmp(e->d_name, "Info.plist") || !strcmp(e->d_name, "PkgInfo") || !strcmp(e->d_name, "version.plist")) continue;
        n = snprintf(out, cap, "%s/%s", b, e->d_name);
        if (n < 0 || (size_t)n >= cap) continue;
        found = !stat(out, &st) && S_ISREG(st.st_mode) && (st.st_mode & 0111);
    }
    closedir(d);
    return found;
}

/* the frameworks of ROOT: macOS deep (ROOT/X.framework/Versions/A/XPCServices) and iOS shallow (ROOT/X.framework/XPCServices) */
static int xsvc_in_frameworks(const char *root, const char *name, char *out, size_t cap)
{
    DIR *d = opendir(root); if (!d) return 0;
    struct dirent *e; char dir[4200]; int n;
    while ((e = readdir(d))) {
        size_t l = strlen(e->d_name);
        if (l < 10 || strcmp(e->d_name + l - 10, ".framework")) continue;
        n = snprintf(dir, sizeof dir, "%s/%s/Versions/A/XPCServices", root, e->d_name);
        if (n >= 0 && (size_t)n < sizeof dir && xsvc_bundle_exe(dir, name, out, cap)) { closedir(d); return 1; }
        n = snprintf(dir, sizeof dir, "%s/%s/XPCServices", root, e->d_name);
        if (n >= 0 && (size_t)n < sizeof dir && xsvc_bundle_exe(dir, name, out, cap)) { closedir(d); return 1; }
    }
    closedir(d);
    return 0;
}

/* 10.INIX-952: LSHOST_XPC_INDEX names a file with one line per bundle of the system frameworks, "NAME<TAB>DIR" (DIR is the XPCServices directory,
 * as a Darwin path). The host makes it (scripts/darwinuser/simctl.py xpc_index). The search above stats every framework of the runtime, about 10000
 * calls that cost 170 ms under dxrun, and the requester waits for each name that has no bundle. With the index a name costs one file read at most.
 * Returns 1 when the bundle is found, 0 when the index holds no usable bundle of that name, and -1 when the index file cannot be read (or is
 * over 16 MiB): the caller then does the full search. A name listed twice is tried in file order, as the search tries each framework. */
#define XPC_INDEX_MAX (16u << 20)
static int xsvc_in_index(const char *name, char *out, size_t cap)
{
    static char *buf; static size_t len; static int loaded;
    if (!loaded) {
        loaded = 1;
        FILE *f = fopen(getenv("LSHOST_XPC_INDEX"), "r");
        if (f) {
            size_t n = 0, c = 1 << 16; char *b = malloc(c); int ok = b != NULL;
            while (ok && (n = fread(b + len, 1, c - len - 1, f)) > 0) {
                len += n;
                if (len + 1 >= c) { char *g = c < XPC_INDEX_MAX ? realloc(b, c * 2) : NULL; if (g) { b = g; c *= 2; } else ok = 0; }
            }
            if (ok && !ferror(f)) { b[len] = 0; buf = b; } else free(b);
            fclose(f);
        }
        if (!buf) { fprintf(stderr, "lshost: LSHOST_XPC_INDEX %s: not usable, searching the frameworks\n", getenv("LSHOST_XPC_INDEX")); len = 0; }
    }
    if (!buf) return -1;
    size_t nl = strlen(name);
    for (char *l = buf; *l; ) {
        char *e = strchr(l, '\n'); if (!e) e = l + strlen(l);
        char *tab = memchr(l, '\t', (size_t)(e - l));
        if (tab && (size_t)(tab - l) == nl && !memcmp(l, name, nl)) {
            char dir[4200]; size_t dl = (size_t)(e - tab - 1);
            if (dl < sizeof dir) {
                memcpy(dir, tab + 1, dl); dir[dl] = 0;
                if (xsvc_bundle_exe(dir, name, out, cap)) return 1;
            }
        }
        l = *e ? e + 1 : e;
    }
    return 0;
}

static int xsvc_find(const char *name, unsigned rpid, char *out, size_t cap)
{
    char path[4096] = "", dir[4200];
    if (strchr(name, '/')) return 0;
    if (proc_pidpath((int)rpid, path, sizeof path) > 0) {  /* the requester's own bundle: macOS Contents/MacOS/PROG or iOS App.app/PROG */
        char *m = strstr(path, "/MacOS/");
        if (m) {
            *m = 0; snprintf(dir, sizeof dir, "%s/XPCServices", path);
            if (xsvc_bundle_exe(dir, name, out, cap)) return 1;
            snprintf(dir, sizeof dir, "%s/Frameworks", path);   /* a framework of the app */
            if (xsvc_in_frameworks(dir, name, out, cap)) return 1;
        } else {
            char *a = strstr(path, ".app/");
            if (a) {
                a[4] = 0; snprintf(dir, sizeof dir, "%s/XPCServices", path);
                if (xsvc_bundle_exe(dir, name, out, cap)) return 1;
                snprintf(dir, sizeof dir, "%s/Frameworks", path);
                if (xsvc_in_frameworks(dir, name, out, cap)) return 1;
            }
        }
    }
    for (const char *p = getenv("LSHOST_XPC_PATHS"); p && *p; ) {   /* explicit XPCServices dirs or directories of frameworks */
        size_t l = strcspn(p, ":");
        if (l && l < sizeof dir) {
            memcpy(dir, p, l); dir[l] = 0;
            if (xsvc_bundle_exe(dir, name, out, cap) || xsvc_in_frameworks(dir, name, out, cap)) return 1;
        }
        p += l; if (*p) p++;
    }
    if (getenv("LSHOST_XPC_INDEX")) { int r = xsvc_in_index(name, out, cap); if (r >= 0) return r; }   /* -1: no index, search the frameworks */
    /* In an iOS Simulator session (SIMULATOR_ROOT set), runtime XPC services are curated via LSHOST_XPC_SERVICES or LSHOST_XPC_PATHS;
     * never auto-scan ~800 system frameworks on every unserved lookup (stalls single-threaded lshost and spawns uncurated services). */
    const char *sr = getenv("SIMULATOR_ROOT");
    if (sr && *sr) return 0;
    return xsvc_in_frameworks("/System/Library/Frameworks", name, out, cap) || xsvc_in_frameworks("/System/Library/PrivateFrameworks", name, out, cap);
}

/* 14.INIX-814: the XPCService dictionary of a bundled service's Contents/Info.plist, as xsvc_dict's items ("KEY=s:VALUE,KEY=b:0|1"). launchd
 * takes the job's xpcservice-dict from it; WebKit's services need RunLoopType=NSRunLoop, or libxpc runs dispatch_main and the main-thread
 * check traps. Only string and bool values; other types and values with a comma are skipped. The plist is binary (bplist00, as the
 * Apple frameworks ship it) or XML. Returns the count of items; 0 when the file or the dictionary is missing (the caller's default). */
static void xsvc_item(char *out, size_t cap, int *n, const char *k, char ty, const char *v)
{
    size_t l = strlen(out);
    if (strchr(k, ',') || strchr(k, '=') || strchr(v, ',') || l + strlen(k) + strlen(v) + 5 > cap) return;
    snprintf(out + l, cap - l, "%s%s=%c:%s", l ? "," : "", k, ty, v); (*n)++;
}

static unsigned long long bp_uint(const unsigned char *p, int n) { unsigned long long v = 0; while (n-- > 0) v = v << 8 | *p++; return v; }

struct bpl { const unsigned char *b; size_t len, offtab, nobj; int osz, rsz; };

/* the offset of object I, or 0 */
static size_t bp_off(const struct bpl *q, unsigned long long i)
{
    if (i >= q->nobj || q->offtab + (i + 1) * (unsigned)q->osz > q->len) return 0;
    unsigned long long o = bp_uint(q->b + q->offtab + i * (unsigned)q->osz, q->osz);
    return o < q->len ? (size_t)o : 0;
}

/* the marker's type nibble and its count (in a following int object when the low nibble is 0xf); *DATA is where the content starts */
static int bp_head(const struct bpl *q, size_t o, unsigned long long *cnt, size_t *data)
{
    int ty = q->b[o] >> 4, lo = q->b[o] & 15; *data = o + 1; *cnt = (unsigned)lo;
    if (ty >= 4 && ty != 8 && lo == 15) {
        if (o + 1 >= q->len || q->b[o + 1] >> 4 != 1) return -1;
        int w = 1 << (q->b[o + 1] & 15);
        if (w > 8 || o + 2 + (unsigned)w > q->len) return -1;
        *cnt = bp_uint(q->b + o + 2, w); *data = o + 2 + (unsigned)w;
    }
    return ty;
}

/* the string at offset O (ASCII, or UTF-16 whose characters are all ASCII) in S; 1 when it is one */
static int bp_string(const struct bpl *q, size_t o, char *s, size_t cap)
{
    unsigned long long n; size_t d; int ty = bp_head(q, o, &n, &d);
    if ((ty != 5 && ty != 6) || n >= cap || d + n * (ty == 6 ? 2 : 1) > q->len) return 0;
    for (unsigned long long i = 0; i < n; i++) {
        if (ty == 5) s[i] = (char)q->b[d + i];
        else { if (q->b[d + 2 * i]) return 0; s[i] = (char)q->b[d + 2 * i + 1]; }
    }
    s[n] = 0;
    return 1;
}

static int bp_xpcservice(const unsigned char *b, size_t len, char *out, size_t cap)
{
    struct bpl q = {b, len, 0, 0, 0, 0}; int n = 0;
    if (len < 8 + 32) return 0;
    const unsigned char *t = b + len - 32;
    q.osz = t[6]; q.rsz = t[7]; q.nobj = (size_t)bp_uint(t + 8, 8);
    unsigned long long top = bp_uint(t + 16, 8), ot = bp_uint(t + 24, 8);
    if (q.osz < 1 || q.osz > 8 || q.rsz < 1 || q.rsz > 8 || ot >= len || q.nobj > len) return 0;
    q.offtab = (size_t)ot;
    size_t o = bp_off(&q, top); unsigned long long cnt; size_t d; char k[128], v[512];
    if (!o || bp_head(&q, o, &cnt, &d) != 13 || d + 2 * cnt * (unsigned)q.rsz > len) return 0;
    for (unsigned long long i = 0; i < cnt; i++) {   /* the top dictionary: the key XPCService */
        if (!bp_string(&q, bp_off(&q, bp_uint(b + d + i * (unsigned)q.rsz, q.rsz)), k, sizeof k) || strcmp(k, "XPCService")) continue;
        size_t x = bp_off(&q, bp_uint(b + d + (cnt + i) * (unsigned)q.rsz, q.rsz)); unsigned long long xc; size_t xd;
        if (!x || bp_head(&q, x, &xc, &xd) != 13 || xd + 2 * xc * (unsigned)q.rsz > len) return 0;
        for (unsigned long long j = 0; j < xc; j++) {
            if (!bp_string(&q, bp_off(&q, bp_uint(b + xd + j * (unsigned)q.rsz, q.rsz)), k, sizeof k)) continue;
            size_t vo = bp_off(&q, bp_uint(b + xd + (xc + j) * (unsigned)q.rsz, q.rsz));
            if (!vo) continue;
            if (b[vo] == 0x08 || b[vo] == 0x09) xsvc_item(out, cap, &n, k, 'b', b[vo] == 0x09 ? "1" : "0");
            else if (bp_string(&q, vo, v, sizeof v)) xsvc_item(out, cap, &n, k, 's', v);
        }
        return n;
    }
    return 0;
}

/* an XML plist: a small tag reader, enough for the XPCService dictionary */
struct xt { const char *p, *end, *text; size_t tl; char name[16]; int close, self; };

static int xt_next(struct xt *x)
{
    for (;;) {
        const char *lt = memchr(x->p, '<', (size_t)(x->end - x->p)), *gt;
        if (!lt) return 0;
        x->text = x->p; x->tl = (size_t)(lt - x->p);
        if (lt + 4 <= x->end && !strncmp(lt, "<!--", 4)) { gt = memmem(lt, (size_t)(x->end - lt), "-->", 3); if (!gt) return 0; x->p = gt + 3; continue; }
        gt = memchr(lt, '>', (size_t)(x->end - lt));
        if (!gt) return 0;
        if (lt[1] == '?' || lt[1] == '!') { x->p = gt + 1; continue; }
        const char *c = lt + 1; x->close = *c == '/'; if (x->close) c++;
        size_t l = 0; while (c + l < gt && c[l] != ' ' && c[l] != '/' && c[l] != '\t' && c[l] != '\n' && c[l] != '\r' && l < sizeof x->name - 1) l++;
        memcpy(x->name, c, l); x->name[l] = 0; x->self = gt[-1] == '/'; x->p = gt + 1;
        return 1;
    }
}

/* the text of tag T's element, with the five XML entities decoded; 0 when it does not fit */
static int xt_text(const struct xt *t, char *s, size_t cap)
{
    size_t n = 0;
    for (size_t i = 0; i < t->tl; i++) {
        char c = t->text[i];
        if (c == '&') {
            static const struct { const char *e; char c; } ent[] = {{"&amp;", '&'}, {"&lt;", '<'}, {"&gt;", '>'}, {"&quot;", '"'}, {"&apos;", '\''}};
            for (int k = 0; k < 5; k++) { size_t l = strlen(ent[k].e); if (i + l <= t->tl && !strncmp(t->text + i, ent[k].e, l)) { c = ent[k].c; i += l - 1; break; } }
        }
        if (n + 1 >= cap) return 0;
        s[n++] = c;
    }
    s[n] = 0;
    return 1;
}

/* the element that has just opened (a dict, an array, or a scalar): skip to its end */
static void xt_skip(struct xt *x)
{
    if (x->self) return;
    char open[16]; strcpy(open, x->name);
    for (int depth = 1; depth > 0 && xt_next(x); ) if (!x->self && !strcmp(x->name, open)) depth += x->close ? -1 : 1;
}

static int xml_xpcservice(const char *b, size_t len, char *out, size_t cap)
{
    struct xt x = {b, b + len, b, 0, "", 0, 0}; char k[128], v[512]; int n = 0;
    while (xt_next(&x)) {
        if (x.close || strcmp(x.name, "key") || !xt_next(&x) || !x.close) continue;
        if (!xt_text(&x, k, sizeof k) || strcmp(k, "XPCService")) continue;
        if (!xt_next(&x) || x.close || strcmp(x.name, "dict")) return 0;
        while (xt_next(&x) && !(x.close && !strcmp(x.name, "dict"))) {
            if (x.close || strcmp(x.name, "key") || !xt_next(&x) || !x.close || !xt_text(&x, k, sizeof k)) continue;
            if (!xt_next(&x)) return n;
            if (!strcmp(x.name, "true") || !strcmp(x.name, "false")) xsvc_item(out, cap, &n, k, 'b', x.name[0] == 't' ? "1" : "0");
            else if (!strcmp(x.name, "string")) {
                if (x.self) xsvc_item(out, cap, &n, k, 's', "");
                else { if (xt_next(&x) && x.close && xt_text(&x, v, sizeof v)) xsvc_item(out, cap, &n, k, 's', v); }
            } else xt_skip(&x);
        }
        return n;
    }
    return 0;
}

/* the items of the Info.plist of the bundle whose executable is EXE (macOS BUNDLE.xpc/Contents/MacOS/NAME or iOS shallow BUNDLE.xpc/NAME); 0 when there are none */
static int xsvc_plist_items(const char *exe, char *out, size_t cap)
{
    char path[1100]; int pn;
    if (!cap) return 0;
    out[0] = 0;
    const char *m = strstr(exe, ".xpc/Contents/MacOS/");
    if (m) {
        pn = snprintf(path, sizeof path, "%.*s/Info.plist", (int)(m - exe + 13), exe);
    } else {
        const char *s = strrchr(exe, '/');
        if (!s) return 0;
        pn = snprintf(path, sizeof path, "%.*s/Info.plist", (int)(s - exe), exe);
    }
    if (pn < 0 || (size_t)pn >= sizeof path) return 0;
    FILE *f = fopen(path, "rb"); if (!f) return 0;
    size_t cap_in = 1 << 20, len = 0; unsigned char *b = malloc(cap_in);
    if (b) len = fread(b, 1, cap_in, f);
    fclose(f);
    int n = 0;
    if (b && len > 8) n = !memcmp(b, "bplist00", 8) ? bp_xpcservice(b, len, out, cap) : xml_xpcservice((const char *)b, len, out, cap);
    free(b);
    return n;
}

/* NAME as an XPC service job of the bundle it names, made on the first request; 1 when NAME is one. A name with no bundle is remembered (a
 * process asks for the same unknown name over and over; lsd looks one up 500000 times). */
static int xsvc_register(const char *name, unsigned rpid)
{
    static char none[1024][128]; static int nnone;
    char exe[1100];
    if (is_xsvc(name)) return 1;
    if (!name || !*name || strlen(name) > 120) return 0;
    for (int i = 0; i < nnone; i++) if (!strcmp(none[i], name)) return 0;
    if (nsj == MAXSJ) return 0;
    struct timespec t0, t1; clock_gettime(CLOCK_MONOTONIC, &t0);
    int found = xsvc_find(name, rpid, exe, sizeof exe);
    clock_gettime(CLOCK_MONOTONIC, &t1);   /* 10.INIX-952: the look-up blocks the requester until it ends, so its time is logged */
    fprintf(stderr, "lshost: bundle search for \"%s\" took %ld us (%s)\n", name, (long)((t1.tv_sec - t0.tv_sec) * 1000000L + (t1.tv_nsec - t0.tv_nsec) / 1000L), found ? "found" : "none");
    if (!found) { if (nnone < 1024) strcpy(none[nnone++], name); return 0; }
    struct sjob *j = &sj[nsj++];
    memset(j, 0, sizeof *j);
    strncpy(j->label, name, sizeof j->label - 1); strncpy(j->program, exe, sizeof j->program - 1); strncpy(j->bundle, name, sizeof j->bundle - 1);
    j->xpcsvc = 1; j->done = 1;
    for (int k = 0; k < 16; k++) j->uuid[k] = (unsigned char)(0xa0 + nsj * 16 + k);
    char items[1024];   /* 14.INIX-814: from the bundle's Info.plist; with none, an Application service */
    if (!xsvc_plist_items(exe, items, sizeof items)) strcpy(items, "ServiceType=s:Application");
    xsvc_dict(j, items, items + strlen(items));
    j->multi = strstr(items, "_MultipleInstances=b:1") != NULL;
    fprintf(stderr, "lshost: XPC service %s (%s) for pid %u, XPCService %s\n", name, exe, rpid, items);
    return 1;
}

static int xsvc_has_key(const char *items, const char *k)
{
    size_t kl = strlen(k);
    for (const char *p = items; p && *p; ) {
        if (!strncmp(p, k, kl) && p[kl] == '=') return 1;
        p = strchr(p, ','); if (p) p++;
    }
    return 0;
}

/* 10.INIX-830: merge string and bool keys from 0x3ef overlay.XPCService (e.g. RunLoopType=NSRunLoop) into ITEMS, skipping keys already set */
static void xsvc_overlay_items(const unsigned char *xs, const unsigned char *e, char *out, size_t cap, int *n)
{
    if (!xs || xs + 12 > e || *(const unsigned *)xs != 0xf000) return;
    unsigned cnt = *(const unsigned *)(xs + 8);
    const unsigned char *q = xs + 12;
    for (unsigned i = 0; i < cnt && q < e; i++) {
        const char *k = (const char *)q;
        size_t kl = strnlen(k, (size_t)(e - q));
        if (q + kl >= e) break;
        const unsigned char *v = q + ((kl + 4) & ~3u);
        unsigned sz = xsize(v, e);
        if (!sz || v + sz > e) break;
        if (!xsvc_has_key(out, k)) {
            unsigned ty = *(const unsigned *)v;
            if (ty == 0x2000 && v + 8 <= e) xsvc_item(out, cap, n, k, 'b', *(const unsigned *)(v + 4) ? "1" : "0");
            else if (ty == 0x9000) { const char *sv = xstr(v); if (sv) xsvc_item(out, cap, n, k, 's', sv); }
        }
        q = v + sz;
    }
}

/* 14.806: comma-separated label prefixes refused on 0x3e8 job submit (e.g. background WidgetRenderer). */
static int job_denied(const char *label)
{
    if (!label || !*label) return 0;
    const char *deny = getenv("LSHOST_DENY_JOBS");
    if (!deny || !*deny) return 0;
    for (const char *p = deny; *p; ) {
        size_t l = strcspn(p, ",");
        if (l && !strncmp(label, p, l)) return 1;
        p += l; if (*p) p++;
    }
    return 0;
}

#define MAX_REFUSED_LOG 64
static char g_refused_log[MAX_REFUSED_LOG][192];
static int g_nrefused_log;
static int refused_logged(const char *label)
{
    if (!label || !*label) return 0;
    size_t n = strcspn(label, "[");
    if (!n) n = strlen(label);
    if (n >= sizeof g_refused_log[0]) n = sizeof g_refused_log[0] - 1;
    for (int i = 0; i < g_nrefused_log; i++)
        if (strlen(g_refused_log[i]) == n && !strncmp(g_refused_log[i], label, n)) return 1;
    if (g_nrefused_log < MAX_REFUSED_LOG) {
        memcpy(g_refused_log[g_nrefused_log], label, n);
        g_refused_log[g_nrefused_log][n] = 0;
        g_nrefused_log++;
    }
    return 0;
}

/* 10.INIX-830: gate 0x3ef submitExtension on LSHOST_EXTENSIONS ("1"/"*" for all, or comma-separated label prefixes like "com.apple.WebKit.").
 * Unset or empty keeps pre-10.830 refusal so SpringBoard's PosterBoard does not spawn 15+ Poster extensions and starve RAM/CPU. */
static int ext_allowed(const char *label)
{
    const char *allow = getenv("LSHOST_EXTENSIONS");
    if (!allow || !*allow) return 0;
    if (!strcmp(allow, "1") || !strcmp(allow, "*")) return 1;
    for (const char *p = allow; *p; ) {
        size_t l = strcspn(p, ",");
        if (l && !strncmp(label, p, l)) return 1;
        p += l; if (*p) p++;
    }
    return 0;
}

static void unserved_drop(const char *name);

/* routine 0x2c6: 1 when the request was answered (the name is a bundled service) */
static int bundled_service(mach_msg_header_t *h, unsigned id, unsigned off, unsigned rpid, unsigned rver)
{
    if (id != ROUTINE_BUNDLE_SVC || MACH_MSGH_BITS_REMOTE(h->msgh_bits) != MACH_MSG_TYPE_MOVE_SEND_ONCE || off >= h->msgh_size) return 0;
    const char *name = dict_string((unsigned char *)h + off, h->msgh_size - off, "name");
    if (!name || !xsvc_register(name, rpid)) return 0;
    unserved_drop(name);
    fprintf(stderr, "lshost: 0x2c6 \"%s\": bootstrap of the bundled service accepted\n", name);
    reply_unknown_id(h->msgh_remote_port, REPLY_ID, rpid, rver, 0, 0);
    return 1;
}

/* 0x2ce {self: true, type: 6}: the caller's own job. For an XPC service job, the Mac's answer {identifier, xpcservice-dict} (oracle
 * 43581973670); for an app job submitted here, {error: 113}, as the Mac answers an app (oracle 43577666804). Anything else: not answered here. */
static int self_job(const unsigned char *d, const unsigned char *e, unsigned rpid, struct wbuf *w, unsigned *nb)
{
    const unsigned char *sv = xfind(d, e, "self"), *tv = xfind(d, e, "type");
    if (!sv || *(const unsigned *)sv != 0x2000 || !*(const unsigned *)(sv + 4)) return 0;
    if (!tv || *(const unsigned *)tv != 0x4000 || *(const unsigned long long *)(tv + 4) != 6) return 0;
    sjob_reap();
    struct sjob *j = NULL;
    for (int i = 0; i < nsj && !j; i++) if (!sj[i].done && sj[i].pid == (pid_t)rpid) j = &sj[i];
    if (!j) return 0;
    if (!j->xpcsvc) { if (j->ptype != 256) return 0; wik(w, nb, "error", 0x3000, 113); return 1; }
    wsk(w, nb, "identifier", j->label);
    (*nb)++; wkey(w, "xpcservice-dict"); wput(w, j->xsd, j->xsd_n);
    return 1;
}

/* {attrs: ...} of a job, as the Mac's launchd answers 0x2c8 {pid} and 0x3f1 {job-handle}: a submitted app job J (oracle 43577666804) or a
 * launchd daemon LT (43595112374: process-type the spawn type << 8, service-type 1, XPCServiceEndpoints its MachServices); the number of
 * endpoints */
static unsigned put_attrs(struct wbuf *w, unsigned *nb, struct sjob *j, struct ljob *lt)
{
    static struct wbuf a; a.n = 0; a.over = 0; unsigned na = 0, nep = 0;
    if (lt && lt->stype == 4 && lt->bundle[0]) {
        /* 10.INIX-830: direct app job beside runningboardd (matches submitted app job attrs, oracle 43577666804) */
        wbk(&a, &na, "run-at-load", 0);
        if (lt->addl_n) { na++; wkey(&a, "additional-properties"); wput(&a, lt->addl, lt->addl_n); }
        wbk(&a, &na, "keep-alive", 0);
        wbk(&a, &na, "enable-transactions", 0);
        wsk(&a, &na, "program", lt->program);
        wik(&a, &na, "service-type", 0x4000, 4);
        wbk(&a, &na, "extension", 0);
        wik(&a, &na, "XPCExtensionPID", 0x3000, lt->done ? 0 : lt->pid);
        wsk(&a, &na, "label", lt->label);
        wbk(&a, &na, "XPCExtensionXPCBundle", 0);
        wsk(&a, &na, "bundle-id", lt->bundle);
        wik(&a, &na, "process-type", 0x4000, lt->ptype);
    } else if (lt) {
        wbk(&a, &na, "run-at-load", lt->ral);
        /* the plist's _AdditionalProperties (Mac oracle 43675922611: InputUI's {RunningBoard: {Managed, Reported}}, after run-at-load) */
        if (lt->addl_n) { na++; wkey(&a, "additional-properties"); wput(&a, lt->addl, lt->addl_n); }
        static struct wbuf ep; ep.n = 0; ep.over = 0;
        char *eb = sdup(lt->eps);
        for (char *q = eb, *t; (t = strsep(&q, ",")); ) {
            if (!*t) continue;
            int r = find_reg(t);
            int active = r >= 0 && reg[r].moved;
            static struct wbuf one; one.n = 0; one.over = 0; unsigned n1 = 0;
            wbk(&one, &n1, "XPCServiceEndpointActive", ENDPOINT_ACTIVE(active));
            wbk(&one, &n1, "XPCServiceEndpointNeedsActivation", ENDPOINT_NEEDS(active));
            /* _ExperimentalNonLaunching (43675922611: InputUI's six endpoints NonLaunching true) */
            int nonl = 0;
            for (const char *q2 = lt->nl; q2 && *q2 && !nonl; q2 = strchr(q2, ',') ? strchr(q2, ',') + 1 : NULL)
                nonl = !strncmp(q2, t, strlen(t)) && (q2[strlen(t)] == ',' || !q2[strlen(t)]);
            wbk(&one, &n1, "XPCServiceEndpointNonLaunching", nonl);
            wsk(&one, &n1, "XPCServiceEndpointName", t);
            wbk(&one, &n1, "XPCServiceEndpointEvent", 0);
            nep++; w32(&ep, 0xf000); w32(&ep, 4 + one.n); w32(&ep, n1); wbuf_put(&ep, &one);
        }
        free(eb);
        /* 14.INIX-838: the LaunchEvents streams (Mac oracle 43642805594): an endpoint each, XPCServiceEndpointEvent true, after the MachServices.
         * NeedsActivation is true for plist streams (Active once the daemon has checked the stream in); run-time streams checked in without a
         * plist entry follow with Active true and NeedsActivation false. */
        char *vb = sdup(lt->evs);
        for (char *q = vb, *t; (t = strsep(&q, ",")); ) {
            if (!*t) continue;
            static struct wbuf one; one.n = 0; one.over = 0; unsigned n1 = 0;
            wbk(&one, &n1, "XPCServiceEndpointActive", ljob_has_evact(lt, t));
            wbk(&one, &n1, "XPCServiceEndpointNeedsActivation", 1);
            wbk(&one, &n1, "XPCServiceEndpointNonLaunching", 0);
            wsk(&one, &n1, "XPCServiceEndpointName", t);
            wbk(&one, &n1, "XPCServiceEndpointEvent", 1);
            nep++; w32(&ep, 0xf000); w32(&ep, 4 + one.n); w32(&ep, n1); wbuf_put(&ep, &one);
        }
        free(vb);
        for (int k = 0; k < lt->nevact; k++) {
            if (in_list(lt->evs, lt->evact[k].name)) continue;
            static struct wbuf one; one.n = 0; one.over = 0; unsigned n1 = 0;
            wbk(&one, &n1, "XPCServiceEndpointActive", 1);
            wbk(&one, &n1, "XPCServiceEndpointNeedsActivation", 0);
            wbk(&one, &n1, "XPCServiceEndpointNonLaunching", 0);
            wsk(&one, &n1, "XPCServiceEndpointName", lt->evact[k].name);
            wbk(&one, &n1, "XPCServiceEndpointEvent", 1);
            nep++; w32(&ep, 0xf000); w32(&ep, 4 + one.n); w32(&ep, n1); wbuf_put(&ep, &one);
        }
        na++; wkey(&a, "XPCServiceEndpoints"); w32(&a, 0xe000); w32(&a, 4 + ep.n); w32(&a, nep); wbuf_put(&a, &ep);
        wbk(&a, &na, "keep-alive", lt->ka);
        wbk(&a, &na, "enable-transactions", lt->tx);
        wsk(&a, &na, "program", lt->program);
        wik(&a, &na, "service-type", 0x4000, lt->stype);  /* 1 a daemon, 3 a LaunchAngel (43675922611) */
        wbk(&a, &na, "extension", 0);
        wsk(&a, &na, "path", lt->path);
        wik(&a, &na, "XPCExtensionPID", 0x3000, lt->done ? 0 : lt->pid);  /* 0 while not running (InputUI before 0x3ee, 43675922611) */
        wsk(&a, &na, "label", lt->label);
        wbk(&a, &na, "XPCExtensionXPCBundle", 0);
        wik(&a, &na, "process-type", 0x4000, lt->ptype);
    } else {
        wbk(&a, &na, "run-at-load", 0);
        if (j->addl_n) { na++; wkey(&a, "additional-properties"); wput(&a, j->addl, j->addl_n); }
        if (j->ext) {
            /* 10.INIX-830: ExtensionKit/BrowserEngineKit (Mac oracles 43642805594, 43675922611): runningboardd reads XPCServiceEndpoints and
             * XPCServiceEndpointPort (0xd000 COPY_SEND) from 0x2c8 to populate RBSLaunchResponse.managedEndpointByLaunchIdentifier. */
            static struct wbuf ep; ep.n = 0; ep.over = 0;
            int live_ext = j->inst || !j->multi;
            char *eb = sdup(j->svcs && *j->svcs ? j->svcs : j->label);
            for (char *q = eb, *t; (t = strsep(&q, ",")); ) {
                if (!*t) continue;
                char rkb[320]; const char *rkey = t;
                if (j->inst) { xsvc_instkey(rkb, sizeof rkb, t, j->iid); rkey = rkb; }
                int r = find_reg(rkey);
                if (r < 0 && live_ext) r = add_service_port(rkey);
                int active = r >= 0 && reg[r].moved;
                static struct wbuf one; one.n = 0; one.over = 0; unsigned n1 = 0;
                wbk(&one, &n1, "XPCServiceEndpointActive", ENDPOINT_ACTIVE(active));
                wbk(&one, &n1, "XPCServiceEndpointNeedsActivation", ENDPOINT_NEEDS(active));
                wbk(&one, &n1, "XPCServiceEndpointNonLaunching", 0);
                wsk(&one, &n1, "XPCServiceEndpointName", t);
                wbk(&one, &n1, "XPCServiceEndpointEvent", 0);
                if (live_ext && r >= 0 && reg[r].port != MACH_PORT_NULL && rport_add(reg[r].port, MACH_MSG_TYPE_COPY_SEND)) {
                    n1++; wkey(&one, "XPCServiceEndpointPort"); w32(&one, 0xd000);
                }
                nep++; w32(&ep, 0xf000); w32(&ep, 4 + one.n); w32(&ep, n1); wbuf_put(&ep, &one);
            }
            free(eb);
            na++; wkey(&a, "XPCServiceEndpoints"); w32(&a, 0xe000); w32(&a, 4 + ep.n); w32(&a, nep); wbuf_put(&a, &ep);
        }
        wbk(&a, &na, "keep-alive", 0);
        wbk(&a, &na, "enable-transactions", 0);
        wsk(&a, &na, "program", j->program);
        wik(&a, &na, "service-type", 0x4000, j->ext ? 6 : 4);
        wbk(&a, &na, "extension", j->ext ? 1 : 0);
        wik(&a, &na, "XPCExtensionPID", 0x3000, j->done ? 0 : j->pid);
        wsk(&a, &na, "label", j->label);
        wbk(&a, &na, "XPCExtensionXPCBundle", j->ext ? 1 : 0);
        if (j->bundle[0]) wsk(&a, &na, "bundle-id", j->bundle);
        wik(&a, &na, "process-type", 0x4000, j->ptype);
    }
    (*nb)++; wkey(w, "attrs"); w32(w, 0xf000); w32(w, 4 + a.n); w32(w, na);
    wbuf_put(w, &a);
    return nep;
}

/* job info, as the Mac's launchd answers 0x3ee {job-handle} (oracle 43599358090): running {job-state 1, pid, program, removing false}; not
 * running {job-state 0, program, removing false}; a submitted job adds its additional-properties */
/* 14.INIX-830: a loaded job's additional-properties lead its 0x3ee and 0x3e9 answers, and a running loaded job's 0x3ee answer carries its
 * job-handle (Mac oracle 43675922611: InputUI and AccessibilityUIServer; 18 of 19 running jobs' 0x3ee answers in the 830 records) */
static void put_info(struct wbuf *w, unsigned *nb, struct sjob *j, struct ljob *lt, int with_handle)
{
    if (j) sjob_reap(); else ljob_reap();
    int run = j ? !j->done : !lt->done;
    if (j && j->inst) { (*nb)++; wkey(w, "instance"); w32(w, 0xa000); wput(w, j->iid, 16); }
    if (j && j->addl_n) { (*nb)++; wkey(w, "additional-properties"); wput(w, j->addl, j->addl_n); }
    if (lt && lt->addl_n) { (*nb)++; wkey(w, "additional-properties"); wput(w, lt->addl, lt->addl_n); }
    if (lt && lt->loaded && run && with_handle) { (*nb)++; wkey(w, "job-handle"); w32(w, 0xa000); wput(w, lt->uuid, 16); }
    if (j && (j->ext_inst || (j->ext && !j->multi)) && run && with_handle) { (*nb)++; wkey(w, "job-handle"); w32(w, 0xa000); wput(w, j->uuid, 16); }
    wik(w, nb, "job-state", 0x4000, run ? 1 : (j && j->runs ? 3 : 0));
    if (run) wik(w, nb, "pid", 0x3000, j ? j->pid : lt->pid);
    wsk(w, nb, "program", j ? j->program : lt->program);
    wbk(w, nb, "removing", 0);
}

/* 1 when the message was a job routine and has been answered */
static int job_routine(mach_msg_header_t *h, unsigned id, unsigned off, unsigned rpid, unsigned rver)
{
    if (MACH_MSGH_BITS_REMOTE(h->msgh_bits) != MACH_MSG_TYPE_MOVE_SEND_ONCE || off >= h->msgh_size) return 0;
    if (id == ROUTINE_JOBS_MANAGED || id == ROUTINE_PID_JOB) {
        if (!lacks_job_manager(rpid, rver)) {
            /* the Mac answers an entitled caller's 0x3f0 {pid} with the job's handle (oracle 43599358090); a pid lshost did not start as a job,
             * and copyJobsManagedBy, keep the old answer */
            const unsigned char *b2 = (const unsigned char *)h + off, *e2 = (const unsigned char *)h + h->msgh_size;
            const unsigned char *d2 = id == ROUTINE_PID_JOB ? msg_dict(b2, (unsigned)(e2 - b2)) : NULL;
            const unsigned char *pv = d2 ? xfind(d2, e2, "pid") : NULL;
            long long pid = pv && *(const unsigned *)pv == 0x3000 ? *(const long long *)(pv + 4) : -1;
            const unsigned char *u = NULL;
            for (int i = 0; i < nsj && !u; i++) if (sj[i].pid == pid) u = sj[i].uuid;
            for (int i = 0; i < nlj && !u; i++) if (lj[i].pid > 0 && lj[i].pid == pid && !lj[i].done) u = lj[i].uuid;
            if (id == ROUTINE_JOBS_MANAGED) {
                /* Mac oracle 43642805594 lists all seven loaded LaunchAngels whose _ManagedBy names RunningBoard.
                 * The list includes jobs that have not started. */
                const char *mg = xstr_checked(xfind(msg_dict(b2, (unsigned)(e2 - b2)), e2, "manager"), e2);
                if (!mg) { fprintf(stderr, "lshost: routine 0x%x from pid %u: entitled, missing or invalid manager string\n", id, rpid); return 0; }
                static struct wbuf r4; r4.n = 0; r4.over = 0;
                wkey(&r4, "handles"); w32(&r4, 0xe000);
                unsigned size_offset = r4.n;
                w32(&r4, 0); w32(&r4, 0);
                unsigned count = 0;
                for (int i = 0; i < nlj; i++) {
                    if (!lj[i].manager || strcmp(lj[i].manager, mg)) continue;
                    w32(&r4, 0xa000); wput(&r4, lj[i].uuid, sizeof lj[i].uuid);
                    count++;
                }
                unsigned size = r4.n - size_offset - 4;
                memcpy(r4.b + size_offset, &size, sizeof size);
                memcpy(r4.b + size_offset + 4, &count, sizeof count);
                fprintf(stderr, "lshost: routine 0x%x from pid %u: entitled, answered for manager %s: %u jobs\n", id, rpid, mg, count);
                reply_body(h->msgh_remote_port, rpid, rver, &r4, 1, id);
                return 1;
            }
            if (!u && pid > 0 && !spawned_has(pid) && pid != (long long)getpid()) {
                /* the Mac (oracle 43640213052): 0x3f0 for a pid that is no job of launchd_sim (a host process) answers {error: 113} */
                static struct wbuf r5; r5.n = 0; r5.over = 0; unsigned n5 = 0;
                wik(&r5, &n5, "error", 0x3000, 113);
                fprintf(stderr, "lshost: routine 0x%x from pid %u: entitled, pid %lld is not a process lshost started: error 113\n", id, rpid, pid);
                reply_body(h->msgh_remote_port, rpid, rver, &r5, n5, id);
                return 1;
            }
            if (!u) { fprintf(stderr, "lshost: routine 0x%x from pid %u: entitled, pid %lld was started by lshost with no job record (no LSHOST_JOB word), the old answer\n", id, rpid, pid); return 0; }
            static struct wbuf r2; r2.n = 0; r2.over = 0; unsigned n2 = 0;
            n2++; wkey(&r2, "job-handle"); w32(&r2, 0xa000); wput(&r2, u, 16);
            fprintf(stderr, "lshost: routine 0x%x from pid %u: entitled, answered for pid %lld\n", id, rpid, pid);
            reply_body(h->msgh_remote_port, rpid, rver, &r2, n2, id);
            return 1;
        }
        static struct wbuf r; r.n = 0; r.over = 0; unsigned nr = 0;
        wik(&r, &nr, "error", 0x3000, 144);
        const unsigned char *b0 = (const unsigned char *)h + off;
        if (!msg_dict(b0, h->msgh_size - off)) return 0;  /* sets the reply's magic from the request */
        fprintf(stderr, "lshost: routine 0x%x refused to pid %u: no %s (error 144)\n", id, rpid, JOB_MANAGER_KEY);
        reply_body(h->msgh_remote_port, rpid, rver, &r, nr, id);
        return 1;
    }
    if (id == ROUTINE_ENDPOINT_JOB || id == ROUTINE_HANDLE_JOB) {
        /* 14.INIX-830: the Mac (56 of each in oracles 43599358090 .. 43642805594, all from runningboardd): 0x3f4 {endpoint: a send right to a
         * job's MachServices port} answers {job-handle} of the job that serves it (InputUI's handle for its endpoint, 43642805594); 0x3f5
         * {job-handle} answers {job-handle}, the same. No error answer is on record: a port or handle lshost cannot place, or a caller
         * without the job-manager key (not on record either), keeps the old answer, logged. dxrun gives a returned send right the name
         * the receiver already has for that port, so the descriptor's name is lshost's own name of the service port. */
        if (lacks_job_manager(rpid, rver)) { fprintf(stderr, "lshost: routine 0x%x from pid %u: no %s, the old answer (no Mac record)\n", id, rpid, JOB_MANAGER_KEY); return 0; }
        const unsigned char *b4 = (const unsigned char *)h + off, *e4 = (const unsigned char *)h + h->msgh_size;
        const unsigned char *d4 = msg_dict(b4, (unsigned)(e4 - b4));  /* also sets the reply's magic from the request */
        if (!d4) return 0;
        const unsigned char *u = NULL; const char *what = "";
        if (id == ROUTINE_ENDPOINT_JOB) {
            const mach_msg_body_t *bd = (const mach_msg_body_t *)(h + 1);
            const mach_msg_port_descriptor_t *pd = (const mach_msg_port_descriptor_t *)(bd + 1);
            if (!(h->msgh_bits & MACH_MSGH_BITS_COMPLEX) || bd->msgh_descriptor_count < 1 || pd->type != MACH_MSG_PORT_DESCRIPTOR) {
                fprintf(stderr, "lshost: routine 0x%x from pid %u: no port descriptor, the old answer\n", id, rpid); return 0;
            }
            int r = -1;
            for (int k = 0; k < nreg && r < 0; k++) if (pd->name != MACH_PORT_NULL && reg[k].port == pd->name) r = k;
            if (r < 0) { fprintf(stderr, "lshost: routine 0x%x from pid %u: endpoint port 0x%x is no service of lshost, the old answer\n", id, rpid, pd->name); return 0; }
            what = reg[r].name;
            /* the job that serves the name: its MachServices (the LSHOST_JOB word), else the recorded job whose process checked it in */
            /* a started or running job first, then a loaded one (LSHOST_LOADED jobs are recorded before the command groups start) */
            for (int pass = 0; pass < 2 && !u; pass++)
                for (int i = 0; i < nlj && !u; i++) {
                    if ((lj[i].loaded && lj[i].done) != pass) continue;
                    size_t nl = strlen(what);
                    for (const char *q = lj[i].eps; q && *q && !u; q = strchr(q, ',') ? strchr(q, ',') + 1 : NULL)
                        if (!strncmp(q, what, nl) && (q[nl] == ',' || !q[nl])) u = lj[i].uuid;
                }
            for (int i = 0; i < nlj && !u; i++) if (reg[r].cpid && lj[i].pid > 0 && (unsigned)lj[i].pid == reg[r].cpid) u = lj[i].uuid;
            for (int i = 0; i < nsj && !u; i++) if (reg[r].cpid && (unsigned)sj[i].pid == reg[r].cpid) u = sj[i].uuid;
            const char *hash = strchr(what, '#');
            if (!u && hash && strlen(hash + 1) == 32) {
                for (int i = 0; i < nsj && !u; i++) {
                    if (!sj[i].ext || !sj[i].inst) continue;
                    char ih[33]; for (int k = 0; k < 16; k++) snprintf(ih + 2 * k, 3, "%02x", sj[i].iid[k]);
                    if (!strcmp(hash + 1, ih)) u = sj[i].uuid;
                }
            }
            if (!u && !hash) {
                for (int i = 0; i < nsj && !u; i++)
                    if (sj[i].ext && !sj[i].multi && sjob_has_svc(&sj[i], what)) u = sj[i].uuid;
            }
        } else {
            const unsigned char *hv = xfind(d4, e4, "job-handle");
            for (int i = 0; hv && *(const unsigned *)hv == 0xa000 && i < nlj && !u; i++) if (!memcmp(lj[i].uuid, hv + 4, 16)) u = lj[i].uuid;
            for (int i = 0; hv && *(const unsigned *)hv == 0xa000 && i < nsj && !u; i++) if (!memcmp(sj[i].uuid, hv + 4, 16)) u = sj[i].uuid;
            what = "job-handle";
        }
        if (!u) { fprintf(stderr, "lshost: routine 0x%x from pid %u: %s is served by no job lshost recorded, the old answer\n", id, rpid, what); return 0; }
        static struct wbuf r6; r6.n = 0; r6.over = 0; unsigned n6 = 0;
        n6++; wkey(&r6, "job-handle"); w32(&r6, 0xa000); wput(&r6, u, 16);
        fprintf(stderr, "lshost: routine 0x%x from pid %u: entitled, answered for %s\n", id, rpid, what);
        reply_body(h->msgh_remote_port, rpid, rver, &r6, n6, id);
        return 1;
    }
    if (id == ROUTINE_COPY_LABEL) {
        /* copyJobWithLabel {handle 0, type 7, label} -> {job-handle} of the loaded job (Mac oracles 43675478332, 43675922611: InputUI,
         * AccessibilityUIServer, PosterBoard; running or not). An unknown label, and an unentitled caller, are not on record: the old answer */
        const unsigned char *b1 = (const unsigned char *)h + off, *e1 = (const unsigned char *)h + h->msgh_size;
        const unsigned char *d1 = msg_dict(b1, (unsigned)(e1 - b1));
        const char *nm = d1 ? xstr(xfind(d1, e1, "label")) : NULL;
        if (!nm) return 0;
        struct ljob *lt = NULL;
        for (int i = 0; i < nlj && !lt; i++) if (!strcmp(lj[i].label, nm)) lt = &lj[i];
        if (!lt || lacks_job_manager(rpid, rver)) {
            fprintf(stderr, "lshost: routine 0x%x for label %s from pid %u: %s, the old answer\n", id, nm, rpid, lt ? "no " JOB_MANAGER_KEY : "no such job");
            return 0;
        }
        static struct wbuf r5; r5.n = 0; r5.over = 0; unsigned n5 = 1;
        wkey(&r5, "job-handle"); w32(&r5, 0xa000); wput(&r5, lt->uuid, 16);
        fprintf(stderr, "lshost: routine 0x%x from pid %u: entitled, answered for label %s (%s)\n", id, rpid, nm, lt->done ? "not running" : "running");
        reply_body(h->msgh_remote_port, rpid, rver, &r5, n5, id);
        return 1;
    }
    if (id == ROUTINE_LABEL) {
        /* 14.INIX-830: the Mac (oracle 43597292787, an unentitled caller): a label not loaded {error: 113}; a loaded job {error: 144}, running
         * or exited (launchd keeps a job loaded after its process exits, state "not running"), and also for the daemon's own label. The
         * answer to an entitled caller (runningboardd) for a loaded job is not on record: that keeps the old answer (error 3). */
        const unsigned char *b1 = (const unsigned char *)h + off, *e1 = (const unsigned char *)h + h->msgh_size;
        const unsigned char *d1 = msg_dict(b1, (unsigned)(e1 - b1));
        const char *nm = d1 ? xstr(xfind(d1, e1, "name")) : NULL;
        if (!nm) return 0;
        int known = 0, running = 0;
        sjob_reap();
        for (int i = 0; i < nlj && !known; i++) if (!strcmp(lj[i].label, nm)) { known = 1; running = !lj[i].done; }
        for (int i = 0; i < nsj && !known; i++) if (!strcmp(sj[i].label, nm)) { known = 1; running = !sj[i].done; }
        int ent = !lacks_job_manager(rpid, rver);
        /* an exited job's answer to an entitled caller is not on record yet: the old answer (error 3), no invented termination-state */
        if (known && ent && !running) return 0;
        if (known && ent) {
            /* the Mac answers an entitled caller's look-up of a running loaded job with {termination-state: 0} (oracle 43599358090: com.apple.homeeventsd;
             * 128 with os-code and os-namespace only for runningboardd's own job, whose last instance launchctl kickstart -k had killed) */
            static struct wbuf r3; r3.n = 0; r3.over = 0; unsigned n3 = 0;
            wik(&r3, &n3, "termination-state", 0x4000, 0);
            fprintf(stderr, "lshost: job routine 0x%x answered for label %s\n", id, nm);
            reply_body(h->msgh_remote_port, rpid, rver, &r3, n3, id);
            return 1;
        }
        static struct wbuf r; r.n = 0; r.over = 0; unsigned nr = 0;
        wik(&r, &nr, "error", 0x3000, known ? 144 : 113);
        fprintf(stderr, "lshost: routine 0x%x for label %s from pid %u: %s (error %d)\n", id, nm, rpid, known ? "a loaded job, no " JOB_MANAGER_KEY : "not loaded", known ? 144 : 113);
        reply_body(h->msgh_remote_port, rpid, rver, &r, nr, id);
        return 1;
    }
    if (id != ROUTINE_JOB_SUBMIT && id != ROUTINE_SUBMIT_EXTENSION && id != ROUTINE_CREATE_INSTANCE && id != ROUTINE_PID_ATTRS && id != ROUTINE_JOB_INFO && id != ROUTINE_JOB_INFO2 && id != ROUTINE_SELF_JOB && id != ROUTINE_JOB_STATE && id != ROUTINE_JOB_MONITOR) return 0;
    g_nrports = 0;
    const unsigned char *b = (const unsigned char *)h + off, *e = (const unsigned char *)h + h->msgh_size;
    const unsigned char *d = msg_dict(b, (unsigned)(e - b));
    if (!d) return 0;
    static struct wbuf w; w.n = 0; w.over = 0; unsigned nb = 0;
    /* sb865 diagnosis: what the log line below says about the answer (log only; no reply, branch or timing depends on these) */
    struct sjob *dsj = NULL; struct ljob *dlj = NULL; int dres = 0; unsigned dnep = 0;
    mach_port_t mon = MACH_PORT_NULL;
    mach_port_t *monitors = NULL;
    int *nmon = NULL;
    int monitor_added = 0;
    if (id == ROUTINE_SELF_JOB) {
        if (!self_job(d, e, rpid, &w, &nb)) return 0;
    } else if (id == ROUTINE_SUBMIT_EXTENSION) {
        /* 10.INIX-830: ExtensionKit/BrowserEngineKit submitExtension (Mac oracles 43642805594, 43675922611):
         * {handle, type, path, overlay: {XPCService: {ProgramArguments, EnvironmentVariables, _AdditionalProperties, _ManagedBy_Services, ...}}}
         * -> {job-handle: uuid}. Does not spawn yet: runningboardd follows with 0x3f2 (createInstance) and 0x3ee (start). */
        if (lacks_job_manager(rpid, rver)) {
            wik(&w, &nb, "error", 0x3000, 144);
            fprintf(stderr, "lshost: routine 0x%x refused to pid %u: no %s (error 144)\n", id, rpid, JOB_MANAGER_KEY);
            reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);
            return 1;
        }
        const char *path = xstr(xfind(d, e, "path"));
        const unsigned char *ov = xfind(d, e, "overlay");
        const unsigned char *xs = ov ? xfind(ov, e, "XPCService") : NULL;
        const unsigned char *pa = xs ? xfind(xs, e, "ProgramArguments") : NULL;
        const char *prog = (pa && pa + 12 <= e && *(const unsigned *)pa == 0xe000 && *(const unsigned *)(pa + 8) > 0) ? xstr(pa + 12) : NULL;
        if (!prog || !*prog) prog = path;
        if (!prog || !*prog) return 0;
        const unsigned char *mbs = xs ? xfind(xs, e, "_ManagedBy_Services") : NULL;
        const char *label = xext_label(ov, xs, mbs, e, prog);
        if (!ext_allowed(label)) {
            if (lshost_quiet() < 2 || !refused_logged(label))
                fprintf(stderr, "lshost: 0x3ef submitExtension %s refused (not in LSHOST_EXTENSIONS)\n", label);
            return 0;
        }
        int multi = xext_is_multi(xs, mbs, e);
        struct sjob *j = NULL;
        for (int i = 0; i < nsj && !j; i++) if (sj[i].ext && !sj[i].inst && !strcmp(sj[i].program, prog)) j = &sj[i];
        if (!j) {
            if (nsj == MAXSJ) { fprintf(stderr, "lshost: 0x3ef %s: MAXSJ (%d) reached\n", label, MAXSJ); return 0; }
            j = &sj[nsj++];
            memset(j, 0, sizeof *j);
            for (int k = 0; k < 16; k++) j->uuid[k] = (unsigned char)(0xb0 + nsj * 7 + k);
            j->uuid[8] = (unsigned char)nsj; j->uuid[9] = 0xef;
            j->done = 1; j->pid = 0;
        } else {
            sjob_reap();
        }
        j->ext = 1; j->xpcsvc = 1; j->multi = multi;
        if (multi) { j->done = 1; j->pid = 0; }
        else if (j->done) { j->pid = 0; j->runs = 0; }
        strncpy(j->label, label, sizeof j->label - 1); j->label[sizeof j->label - 1] = 0;
        strncpy(j->program, prog, sizeof j->program - 1); j->program[sizeof j->program - 1] = 0;
        strncpy(j->bundle, label, sizeof j->bundle - 1); j->bundle[sizeof j->bundle - 1] = 0;
        const char *pt = xs ? xstr(xfind(xs, e, "_ProcessType")) : NULL;
        j->ptype = pt && !strcmp(pt, "App") ? 256 : 512;
        sjob_set_addl(j, xs ? xfind(xs, e, "_AdditionalProperties") : NULL, e);
        free(j->argv); j->argv = xarr_join(pa, e, '\x1f');
        free(j->envw); j->envw = xdict_envw(xs ? xfind(xs, e, "EnvironmentVariables") : NULL, e, NULL);
        free(j->svcs); j->svcs = xarr_join(mbs, e, ',');
        const unsigned char *sub_raw = xs ? xfind(xs, e, "_AdditionalSubServices") : NULL;
        if (!*j->svcs) {
            char *sub = xdict_subsvcs(sub_raw, e, j->label);
            if (*sub) {
                size_t ll = strlen(j->label), sl = strlen(sub);
                char *both = malloc(ll + 1 + sl + 1);
                if (!both) { fprintf(stderr, "lshost: out of memory\n"); exit(2); }
                memcpy(both, j->label, ll); both[ll] = ','; memcpy(both + ll + 1, sub, sl + 1);
                free(j->svcs); j->svcs = both;
            }
            free(sub);
        }
        unserved_drop(j->label);
        if (j->svcs && *j->svcs) {
            char *sb = sdup(j->svcs);
            for (char *q = sb, *t; (t = strsep(&q, ",")); )
                if (*t) unserved_drop(t);
            free(sb);
        }
        char items[2048], pitems[1024]; items[0] = 0; int ni = 0;
        xsvc_overlay_items(xs, e, items, sizeof items, &ni);
        if (xsvc_plist_items(j->program, pitems, sizeof pitems)) {
            for (char *q = pitems, *it; (it = strsep(&q, ",")); ) {
                char *eq = strchr(it, '=');
                if (!eq || strlen(eq) < 3 || eq[2] != ':') continue;
                *eq = 0;
                if (!xsvc_has_key(items, it)) xsvc_item(items, sizeof items, &ni, it, eq[1], eq + 3);
            }
        }
        if (!xsvc_has_key(items, "ServiceType")) xsvc_item(items, sizeof items, &ni, "ServiceType", 's', "Application");
        xsvc_dict_ext(j, items, items + strlen(items), sub_raw, e);
        wkey(&w, "job-handle"); w32(&w, 0xa000); wput(&w, j->uuid, 16); nb++;
        fprintf(stderr, "lshost: 0x3ef submitExtension %s (%s) svcs=%s xsd=%s\n", j->label, j->program, j->svcs && *j->svcs ? j->svcs : j->label, items);
        reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);
        return 1;
    } else if (id == ROUTINE_CREATE_INSTANCE) {
        /* 10.INIX-830: createInstance (Mac oracles 43642805594, 43675922611):
         * {job-handle, instance-uuid, envvars?, sandbox-profile?, sandbox-container?} -> {job-handle: instance-job-uuid}. */
        if (lacks_job_manager(rpid, rver)) {
            wik(&w, &nb, "error", 0x3000, 144);
            fprintf(stderr, "lshost: routine 0x%x refused to pid %u: no %s (error 144)\n", id, rpid, JOB_MANAGER_KEY);
            reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);
            return 1;
        }
        const unsigned char *hv = xfind(d, e, "job-handle"), *iv = xfind(d, e, "instance-uuid");
        if (!hv || *(const unsigned *)hv != 0xa000 || !iv || *(const unsigned *)iv != 0xa000) return 0;
        struct sjob *t = NULL;
        for (int i = 0; i < nsj && !t; i++) if (sj[i].ext && !sj[i].inst && !memcmp(sj[i].uuid, hv + 4, 16)) t = &sj[i];
        if (!t) { fprintf(stderr, "lshost: 0x3f2 createInstance: unknown template handle\n"); return 0; }
        sjob_reap();
        struct sjob *j = NULL;
        for (int i = 0; i < nsj && !j; i++)
            if (sj[i].ext_inst && !sj[i].done && !strcmp(sj[i].label, t->label) && !memcmp(sj[i].iid, iv + 4, 16)) j = &sj[i];
        if (!j) {
            if (nsj == MAXSJ) { fprintf(stderr, "lshost: 0x3f2 %s: MAXSJ (%d) reached\n", t->label, MAXSJ); return 0; }
            j = &sj[nsj++];
            sjob_clone(j, t);
            j->inst = 1; j->ext = 1; j->ext_inst = 1;
            memcpy(j->iid, iv + 4, 16);
            for (int k = 0; k < 16; k++) j->uuid[k] = (unsigned char)(0xc0 + nsj * 7 + k);
            j->uuid[8] = (unsigned char)nsj; j->uuid[9] = 0xf2;
            const unsigned char *ev = xfind(d, e, "envvars");
            if (ev) { char *merged = xdict_envw(ev, e, j->envw); free(j->envw); j->envw = merged; }
        }
        wkey(&w, "job-handle"); w32(&w, 0xa000); wput(&w, j->uuid, 16); nb++;
        char ih[40]; ih[0] = 0;
        for (int k = 0; k < 16; k++) snprintf(ih + 2 * k, 3, "%02x", j->iid[k]);
        fprintf(stderr, "lshost: 0x3f2 createInstance %s inst=%s\n", j->label, ih);
        reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);
        return 1;
    } else if (id == ROUTINE_JOB_SUBMIT) {
        const unsigned char *pl = xfind(d, e, "plist");
        const char *label = xstr(xfind(pl, e, "Label")), *prog = xstr(xfind(pl, e, "Program"));
        if (!pl || !label) return 0;
        if (job_denied(label)) {
            unsigned char duuid[16];
            for (int k = 0; k < 16; k++) duuid[k] = (unsigned char)(0xd0 + k);
            wkey(&w, "job-handle"); w32(&w, 0xa000); wput(&w, duuid, 16); nb++;
            wik(&w, &nb, "job-state", 0x4000, 3);
            wik(&w, &nb, "spawn-error", 0x3000, EPERM);
            if (lshost_quiet() < 2 || !refused_logged(label))
                fprintf(stderr, "lshost: 0x3e8 submit %s refused (LSHOST_DENY_JOBS, spawn-error %d)\n", label, EPERM);
            reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);
            return 1;
        }
        if (nsj == MAXSJ) return 0;
        if (!prog) { const unsigned char *pa = xfind(pl, e, "ProgramArguments"); if (pa && *(const unsigned *)pa == 0xe000) prog = xstr(pa + 12); }
        if (!prog) return 0;
        struct sjob *j = &sj[nsj++];
        memset(j, 0, sizeof *j);
        strncpy(j->label, label, sizeof j->label - 1); strncpy(j->program, prog, sizeof j->program - 1);
        for (int k = 0; k < 16; k++) j->uuid[k] = (unsigned char)(0xa0 + nsj * 16 + k);
        sjob_set_addl(j, xfind(pl, e, "_AdditionalProperties"), e);
        const char *bid = xstr(xfind(pl, e, "CFBundleIdentifier"));
        if (bid) strncpy(j->bundle, bid, sizeof j->bundle - 1);
        const char *pt = xstr(xfind(pl, e, "ProcessType"));
        j->ptype = pt && !strcmp(pt, "App") ? 256 : 0;  /* the Mac: an App job's process type is 256 */
        if (!strncmp(label, "UIKitApplication:", sizeof "UIKitApplication:" - 1))
            fprintf(stderr, "lshost: submit %s\n", j->label);
        j->svcs = xdict_names(xfind(pl, e, "MachServices"), e);
        if (*j->svcs) {
            fprintf(stderr, "lshost: job %s serves %s\n", j->label, j->svcs);
            char *sb = sdup(j->svcs);
            for (char *q = sb, *t; (t = strsep(&q, ",")); ) if (*t) unserved_drop(t);
            free(sb);
        }
        pid_t p = sjob_spawn(j, pl, e);
        wkey(&w, "job-handle"); w32(&w, 0xa000); wput(&w, j->uuid, 16); nb++;
        if (p > 0) { j->pid = p; job_state(&w, &nb, j); }
        else { j->done = 1; wik(&w, &nb, "job-state", 0x4000, 3); wik(&w, &nb, "spawn-error", 0x3000, -p); }
        dsj = j; dres = p > 0 ? 0 : (int)-p;
    } else if (id == ROUTINE_PID_ATTRS) {
        const unsigned char *pv = xfind(d, e, "pid");
        long long pid = pv && *(const unsigned *)pv == 0x3000 ? *(const long long *)(pv + 4) : -1;
        struct sjob *j = NULL;
        struct ljob *lt = NULL;
        for (int i = 0; i < nsj && !j; i++) if (sj[i].pid == pid) j = &sj[i];
        for (int i = 0; i < nlj && !j && !lt; i++) if (lj[i].pid > 0 && lj[i].pid == pid && (!lj[i].loaded || !lj[i].done)) lt = &lj[i];
        if (!j && !lt) return 0;
        /* the Mac answers {error: 144} when the caller asks about another process without the entitlement (oracle 43594297202:
         * SpringBoard, the bridge, backboardd, runningboardd, lsd); its own pid is answered (43577666804, 43595112374) */
        if (pid != (long long)rpid && lacks_job_manager(rpid, rver)) {
            w.n = 0; w.over = 0; nb = 0; wik(&w, &nb, "error", 0x3000, 144);
            fprintf(stderr, "lshost: routine 0x%x for pid %lld refused to pid %u: no %s (error 144)\n", id, pid, rpid, JOB_MANAGER_KEY);
            reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);
            return 1;
        }
        if (lt) {
            unsigned nep = put_attrs(&w, &nb, NULL, lt);
            fprintf(stderr, "lshost: job routine 0x%x answered for %s pid %lld (%u endpoints, %s %u bytes)\n", id, lt->label, pid, nep,
                    w.over ? "over" : "", w.over ? (unsigned)WBUF_MAX : w.n);
            reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);
            return 1;
        }
        dsj = j; dnep = put_attrs(&w, &nb, j, NULL);
    } else {
        const unsigned char *hv = xfind(d, e, "job-handle");
        struct sjob *j = NULL;
        struct ljob *lt = NULL;
        for (int i = 0; hv && *(const unsigned *)hv == 0xa000 && i < nsj && !j; i++) if (!memcmp(sj[i].uuid, hv + 4, 16)) j = &sj[i];
        for (int i = 0; hv && *(const unsigned *)hv == 0xa000 && i < nlj && !j && !lt; i++) if (!memcmp(lj[i].uuid, hv + 4, 16)) lt = &lj[i];
        if (!j && !lt) {
            if (hv && *(const unsigned *)hv == 0xa000 && id == ROUTINE_JOB_INFO2) {
                unsigned char duuid[16];
                for (int k = 0; k < 16; k++) duuid[k] = (unsigned char)(0xd0 + k);
                if (!memcmp(hv + 4, duuid, 16)) { reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id); return 1; }
            }
            return 0;
        }
        /* the Mac (oracle 43599358090): 0x3f1 the job's attrs, 0x3eb {}, 0x3ee its info */
        dsj = j; dlj = lt;
        if (id == ROUTINE_JOB_INFO) dnep = put_attrs(&w, &nb, j, lt);
        else if (id == ROUTINE_JOB_STATE) {
            /* 0x3ee starts a loaded job that is not running (Mac oracle 43675922611: InputUI's 0x3f1 XPCExtensionPID 0, then its 0x3ee
             * answer job-state 1 and pid 2590, 0.3 ms later, with no other message to launchd between; "runs = 1, immediate reason = launch job
             * demand"); and starts an ExtensionKit/BrowserEngineKit instance created by 0x3f2 (Mac oracles 43642805594, 43675922611). */
            if (lt && lt->loaded) { ljob_reap(); if (lt->done) ljob_start(lt); }
            if (j && (j->ext_inst || (j->ext && !j->multi))) {
                sjob_reap();
                if (j->done && j->runs == 0) {
                    pid_t p = sjob_spawn(j, NULL, NULL);
                    if (p > 0) { j->pid = p; j->done = 0; j->st = 0; j->runs++; }
                    else { j->done = 1; j->st = (int)-p; j->runs++; }
                }
            }
            put_info(&w, &nb, j, lt, 1);
        }
        else if (id == ROUTINE_JOB_MONITOR) {
            /* Mac oracle 43642805594 also returns a monitor for loaded jobs before their first start. */
            put_info(&w, &nb, j, lt, 0);
            int run = j ? !j->done : !lt->done;
            if (run || (lt && lt->loaded)) {
                monitors = j ? j->mon : lt->mon;
                nmon = j ? &j->nmon : &lt->nmon;
                mon = mon_new(monitors, nmon);
                monitor_added = rport_add(mon, MACH_MSG_TYPE_MOVE_RECEIVE);
                if (monitor_added) { nb++; wkey(&w, "monitor"); w32(&w, 0x15000); }
            }
        }
    }
    fprintf(stderr, "lshost: job routine 0x%x answered\n", id);
    if (id == ROUTINE_JOB_SUBMIT || id == ROUTINE_PID_ATTRS || id == ROUTINE_JOB_INFO || id == ROUTINE_JOB_INFO2 || id == ROUTINE_JOB_MONITOR) {
        /* one line per answer: "lshost: jobreply t=<CLOCK_MONOTONIC s.mmm> routine 0x<id> job <label> result <code> pid <n> done <0|1> wait4 0x<st> keys <n>
         * bytes <n> endpoints <n>"; result is the spawn error of a 0x3e8 (0 when the job started), the reply has no other result code */
        struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
        fprintf(stderr, "lshost: jobreply t=%lld.%03ld routine 0x%x job %.120s result %d pid %d done %d wait4 0x%x keys %u bytes %u endpoints %u\n",
                (long long)ts.tv_sec, ts.tv_nsec / 1000000, id & 0xffff, dsj ? dsj->label : dlj ? dlj->label : "-", dres,
                dsj ? (int)dsj->pid : dlj ? (int)dlj->pid : -1, dsj ? dsj->done : dlj ? dlj->done : -1, (unsigned)(dsj ? dsj->st : dlj ? dlj->st : 0),
                nb, w.over ? (unsigned)WBUF_MAX : w.n, dnep);
    }
    unsigned sent_ports = reply_body(h->msgh_remote_port, rpid, rver, &w, nb, id);
    if (mon != MACH_PORT_NULL) {
        if (monitor_added && sent_ports) monitors[(*nmon)++] = mon;
        else {
            mach_port_mod_refs(mach_task_self(), mon, MACH_PORT_RIGHT_RECEIVE, -1);
            mach_port_deallocate(mach_task_self(), mon);
        }
    }
    return 1;
}

/* a sink's message is kept unanswered, but the memory it brought out of line is given back (os_log sends its buffers that way; kept,
 * they grew lshost by gigabytes during lsd's first database build). Port rights stay, as above. */
static void sink_free(mach_msg_header_t *h)
{
    if (!(h->msgh_bits & MACH_MSGH_BITS_COMPLEX)) return;
    unsigned char *p = (unsigned char *)(h + 1), *end = (unsigned char *)h + h->msgh_size;
    unsigned n = ((mach_msg_body_t *)p)->msgh_descriptor_count; p += sizeof(mach_msg_body_t);
    for (unsigned i = 0; i < n && p + 12 <= end; i++) {
        mach_msg_type_descriptor_t *t = (mach_msg_type_descriptor_t *)p;
        if (t->type == MACH_MSG_OOL_DESCRIPTOR || t->type == MACH_MSG_OOL_VOLATILE_DESCRIPTOR) {
            mach_msg_ool_descriptor_t *o = (mach_msg_ool_descriptor_t *)p;
            if (o->address && o->size) vm_deallocate(mach_task_self(), (vm_address_t)o->address, o->size);
            p += sizeof *o;
        } else if (t->type == MACH_MSG_OOL_PORTS_DESCRIPTOR) {
            mach_msg_ool_ports_descriptor_t *o = (mach_msg_ool_ports_descriptor_t *)p;
            if (o->address && o->count) vm_deallocate(mach_task_self(), (vm_address_t)o->address, o->count * sizeof(mach_port_t));
            p += sizeof *o;
        } else p += sizeof(mach_msg_port_descriptor_t);
    }
}

/* mo-4zvmmv: the answer of a MIG server to a request for a routine that it does not have */
static void refuse_routine(mach_msg_header_t *h)
{
    mig_reply_error_t r;
    memset(&r, 0, sizeof r);
    r.Head.msgh_bits = MACH_MSGH_BITS(MACH_MSGH_BITS_REMOTE(h->msgh_bits), 0);
    r.Head.msgh_size = sizeof r;
    r.Head.msgh_remote_port = h->msgh_remote_port;
    r.Head.msgh_id = h->msgh_id + 100;
    r.NDR = NDR_record;
    r.RetCode = MIG_BAD_ID;
    if (h->msgh_remote_port != MACH_PORT_NULL && mach_msg(&r.Head, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof r, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL) == KERN_SUCCESS)
        h->msgh_remote_port = MACH_PORT_NULL;  /* the reply took the right */
    mach_msg_destroy(h);
}

/* mo-9mom7r: host trampoline rendezvous (0x2c3) and launchd_sim service-port check-in (0x2c4).
 * launchd_sim_trampoline checks in its simulator device port, looks up com.apple.xpc.sim.launchd.rendezvous,
 * and deposits that receive right with MIG 0x2c3 (40-byte complex message: header + body(1) + port descriptor)
 * before execve(launchd_sim). Because execve preserves PID while resetting Mach port spaces, lshost keys the
 * receive right by the audit-trailer PID and replies with a 36-byte MIG reply (id 0x327, NDR + KERN_SUCCESS).
 * After exec, launchd_sim sends MIG 0x2c4 (24-byte simple header) and receives a 40-byte complex reply
 * (id 0x328, header + body(1) + MOVE_RECEIVE) carrying its deposited port or a freshly allocated receive right. */
#define SIM_RENDEZVOUS_SERVICE "com.apple.xpc.sim.launchd.rendezvous"
#define ROUTINE_SIM_RENDEZVOUS 0x2c3u
#define ROUTINE_SIM_CHECKIN    0x2c4u
#define MAX_SIM_RENDEZVOUS     32

static struct {
    unsigned pid;
    mach_port_t port;
} g_rdv[MAX_SIM_RENDEZVOUS];

static int sim_rendezvous_pid_dead(unsigned pid)
{
    return pid > 0 && kill((pid_t)pid, 0) < 0 && errno == ESRCH;
}

static void sim_rendezvous_release_port(mach_port_t port)
{
    if (port == MACH_PORT_NULL) return;
    for (int e = 0; e < nreg; e++) {
        if (reg[e].port == port) {
            reg[e].moved = 0;
            reg[e].cpid = 0;
            reg[e].pd_armed = 0;
            return;
        }
    }
    mach_port_mod_refs(mach_task_self(), port, MACH_PORT_RIGHT_RECEIVE, -1);
}

static void sim_rendezvous_drop(pid_t pid)
{
    if (pid <= 0) return;
    unsigned upid = (unsigned)pid;
    for (int i = 0; i < MAX_SIM_RENDEZVOUS; i++) {
        if (g_rdv[i].pid == upid) {
            mach_port_t p = g_rdv[i].port;
            g_rdv[i].pid = 0;
            g_rdv[i].port = MACH_PORT_NULL;
            sim_rendezvous_release_port(p);
        }
    }
}

static kern_return_t sim_rendezvous_store(unsigned pid, mach_port_t port)
{
    if (!pid || port == MACH_PORT_NULL) return KERN_INVALID_ARGUMENT;
    int free_slot = -1;
    for (int i = 0; i < MAX_SIM_RENDEZVOUS; i++) {
        if (g_rdv[i].pid == pid) {
            mach_port_t old = g_rdv[i].port;
            g_rdv[i].port = port;
            if (old != port) sim_rendezvous_release_port(old);
            return KERN_SUCCESS;
        }
        if (!g_rdv[i].pid && free_slot < 0) free_slot = i;
    }
    if (free_slot < 0) {
        for (int i = 0; i < MAX_SIM_RENDEZVOUS; i++) {
            if (g_rdv[i].pid && sim_rendezvous_pid_dead(g_rdv[i].pid)) {
                mach_port_t old = g_rdv[i].port;
                g_rdv[i].pid = 0;
                g_rdv[i].port = MACH_PORT_NULL;
                sim_rendezvous_release_port(old);
                if (free_slot < 0) free_slot = i;
            }
        }
    }
    if (free_slot < 0) return KERN_RESOURCE_SHORTAGE;
    g_rdv[free_slot].pid = pid;
    g_rdv[free_slot].port = port;
    return KERN_SUCCESS;
}

static mach_port_t sim_rendezvous_take(unsigned pid)
{
    if (!pid) return MACH_PORT_NULL;
    for (int i = 0; i < MAX_SIM_RENDEZVOUS; i++) {
        if (g_rdv[i].pid == pid) {
            mach_port_t p = g_rdv[i].port;
            g_rdv[i].pid = 0;
            g_rdv[i].port = MACH_PORT_NULL;
            return p;
        }
    }
    return MACH_PORT_NULL;
}

static unsigned sim_rendezvous_audit_pid(const mach_msg_header_t *h, size_t buf_cap)
{
    if (!h || h->msgh_size < sizeof *h || h->msgh_size > buf_cap) return 0;
    size_t aligned = ((size_t)h->msgh_size + 3u) & ~(size_t)3u;
    if (aligned > buf_cap || sizeof(mach_msg_audit_trailer_t) > buf_cap - aligned) return 0;
    const mach_msg_audit_trailer_t *at = (const mach_msg_audit_trailer_t *)((const unsigned char *)h + aligned);
    if (at->msgh_trailer_type != MACH_MSG_TRAILER_FORMAT_0) return 0;
    if (at->msgh_trailer_size < sizeof(mach_msg_audit_trailer_t)) return 0;
    return at->msgh_audit.val[5];
}

static void sim_rendezvous_reply_rc(mach_msg_header_t *h, kern_return_t rc)
{
    mach_msg_type_name_t rdisp = MACH_MSGH_BITS_REMOTE(h->msgh_bits);
    if (h->msgh_remote_port == MACH_PORT_NULL ||
        (rdisp != MACH_MSG_TYPE_MOVE_SEND_ONCE && rdisp != MACH_MSG_TYPE_MOVE_SEND))
        return;
    mig_reply_error_t r;
    memset(&r, 0, sizeof r);
    r.Head.msgh_bits = MACH_MSGH_BITS(rdisp, 0);
    r.Head.msgh_size = sizeof r;
    r.Head.msgh_remote_port = h->msgh_remote_port;
    r.Head.msgh_id = h->msgh_id + 100;
    r.NDR = NDR_record;
    r.RetCode = rc;
    if (mach_msg(&r.Head, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof r, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL) == KERN_SUCCESS)
        h->msgh_remote_port = MACH_PORT_NULL;
}

static int sim_rendezvous_handle(mach_msg_header_t *h, size_t buf_cap, unsigned rpid)
{
    if (!h || h->msgh_size < sizeof *h || h->msgh_size > buf_cap) return 0;
    unsigned id = (unsigned)h->msgh_id;
    if (id == ROUTINE_SIM_RENDEZVOUS) {
        size_t need = sizeof(mach_msg_header_t) + sizeof(mach_msg_body_t) + sizeof(mach_msg_port_descriptor_t);
        if (!(h->msgh_bits & MACH_MSGH_BITS_COMPLEX) || h->msgh_size < need || !rpid) {
            sim_rendezvous_reply_rc(h, MIG_BAD_ARGUMENTS);
            mach_msg_destroy(h);
            return 1;
        }
        mach_msg_body_t *bd = (mach_msg_body_t *)(h + 1);
        mach_msg_port_descriptor_t *pd = (mach_msg_port_descriptor_t *)(bd + 1);
        if (bd->msgh_descriptor_count != 1 ||
            pd->type != MACH_MSG_PORT_DESCRIPTOR ||
            pd->disposition != MACH_MSG_TYPE_PORT_RECEIVE ||
            pd->name == MACH_PORT_NULL) {
            sim_rendezvous_reply_rc(h, MIG_BAD_ARGUMENTS);
            mach_msg_destroy(h);
            return 1;
        }
        mach_port_t port = pd->name;
        kern_return_t rc = sim_rendezvous_store(rpid, port);
        if (rc == KERN_SUCCESS) {
            pd->name = MACH_PORT_NULL;  /* ownership moved into g_rdv */
            fprintf(stderr, "lshost: trampoline rendezvous 0x2c3 pid %u -> stored port 0x%x\n", rpid, port);
        } else {
            fprintf(stderr, "lshost: trampoline rendezvous 0x2c3 pid %u failed: %d\n", rpid, rc);
        }
        sim_rendezvous_reply_rc(h, rc);
        mach_msg_destroy(h);
        return 1;
    }
    if (id == ROUTINE_SIM_CHECKIN) {
        mach_msg_type_name_t rdisp = MACH_MSGH_BITS_REMOTE(h->msgh_bits);
        if ((h->msgh_bits & MACH_MSGH_BITS_COMPLEX) != 0 || h->msgh_size != sizeof *h) {
            sim_rendezvous_reply_rc(h, MIG_BAD_ARGUMENTS);
            mach_msg_destroy(h);
            return 1;
        }
        if (h->msgh_remote_port == MACH_PORT_NULL ||
            (rdisp != MACH_MSG_TYPE_MOVE_SEND_ONCE && rdisp != MACH_MSG_TYPE_MOVE_SEND)) {
            mach_msg_destroy(h);
            return 1;
        }
        mach_port_t sp = sim_rendezvous_take(rpid);
        int from_trampoline = (sp != MACH_PORT_NULL);
        if (sp == MACH_PORT_NULL) {
            kern_return_t akr = mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &sp);
            if (akr != KERN_SUCCESS || sp == MACH_PORT_NULL) {
                sim_rendezvous_reply_rc(h, akr ? akr : KERN_RESOURCE_SHORTAGE);
                mach_msg_destroy(h);
                return 1;
            }
        }
        struct {
            mach_msg_header_t h;
            mach_msg_body_t bd;
            mach_msg_port_descriptor_t d;
        } rep;
        _Static_assert(sizeof rep == 40, "0x2c4 reply must be 40 bytes");
        memset(&rep, 0, sizeof rep);
        rep.h.msgh_bits = MACH_MSGH_BITS(rdisp, 0) | MACH_MSGH_BITS_COMPLEX;
        rep.h.msgh_size = (mach_msg_size_t)sizeof rep;
        rep.h.msgh_remote_port = h->msgh_remote_port;
        rep.h.msgh_id = (mach_msg_id_t)(ROUTINE_SIM_CHECKIN + 100u);
        rep.bd.msgh_descriptor_count = 1;
        rep.d.name = sp;
        rep.d.disposition = MACH_MSG_TYPE_MOVE_RECEIVE;
        rep.d.type = MACH_MSG_PORT_DESCRIPTOR;
        kern_return_t kr = mach_msg(&rep.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof rep, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
        if (kr == KERN_SUCCESS) {
            h->msgh_remote_port = MACH_PORT_NULL;
            fprintf(stderr, "lshost: launchd_sim check-in 0x2c4 pid %u -> %s port 0x%x (size %zu)\n",
                    rpid, from_trampoline ? "rendezvous" : "fresh", sp, sizeof rep);
        } else {
            fprintf(stderr, "lshost: launchd_sim check-in 0x2c4 pid %u reply failed: 0x%x\n", rpid, kr);
            sim_rendezvous_release_port(sp);
        }
        mach_msg_destroy(h);
        return 1;
    }
    return 0;
}

/* 14.INIX-936: the active host HID service accepts backboardd's initial MIG handshake (request 70000); only without the Indigo spool (see hid_live). */
static void hid_system_reply(mach_port_t reply, unsigned id)
{
    struct { mach_msg_header_t h; unsigned char ndr[8]; kern_return_t result; } m;
    memset(&m, 0, sizeof m);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0);
    m.h.msgh_size = sizeof m;
    m.h.msgh_remote_port = reply;
    m.h.msgh_id = id + 100;
    m.ndr[4] = 1; /* NDR_INT_REP: little endian */
    m.result = KERN_SUCCESS;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, m.h.msgh_size, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "lshost: HID system reply to 0x%x failed 0x%x\n", id, kr);
}

/* 14.INIX-812 (R6, input): the host side of the simulator's HID input, as CoreSimulatorService has it on the Mac (docs/research/inix-812-input.md; Mac oracle
 * runs 45618879857 to 45623673333). backboardd looks IndigoHIDRegistrationPort up and sends it an empty message (id 0, 24 bytes) with a send right to its own
 * port as the reply port. The host answers on that port with two service messages (136 bytes: id 0, an Indigo header of innerSize 0x68 and event type 1, a kind
 * word 0x40000001 or 0x40000004, a flag byte and a UUID string), and later sends each input as an Indigo message to the same port (id 0, no descriptors).
 * LSHOST_INDIGO is the spool file the input commands (sim-ui) append to: records of a 32-bit length and the Indigo message from its innerSize word on (the
 * mach header is lshost's). The relay stamps input with guest time. Service registration uses a 32-bit tick count. */
static mach_port_t g_ind_client;
static int g_ind_fd = -1;
static unsigned char g_ind_buf[16384];
static unsigned g_ind_len;
static kern_return_t indigo_send(const unsigned char *b, unsigned n)
{
    if (!g_ind_client || n > 2000) return 0;
    union { mach_msg_header_t h; unsigned char b[2048]; } m;
    memset(&m, 0, sizeof m.h);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0); m.h.msgh_size = sizeof m.h + n; m.h.msgh_remote_port = g_ind_client; m.h.msgh_id = 0;
    memcpy(m.b + sizeof m.h, b, n);
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, m.h.msgh_size, 0, MACH_PORT_NULL, 10, MACH_PORT_NULL);
    if (kr) { fprintf(stderr, "lshost: indigo send %u bytes: 0x%x\n", n, kr); if (kr == MACH_SEND_INVALID_DEST) { mach_port_deallocate(mach_task_self(), g_ind_client); g_ind_client = MACH_PORT_NULL; } }
    return kr;
}
static void indigo_register(mach_msg_header_t *h)
{
    mach_port_t c = h->msgh_remote_port;
    if (!c || h->msgh_size != sizeof *h) { fprintf(stderr, "lshost: indigo registration size %u remote 0x%x: ignored\n", h->msgh_size, c); mach_msg_destroy(h); return; }
    if (g_ind_client) mach_port_deallocate(mach_task_self(), g_ind_client);
    g_ind_client = c; h->msgh_remote_port = MACH_PORT_NULL;  /* kept */
    fprintf(stderr, "lshost: indigo registration (reply port 0x%x)\n", c);
    static const unsigned kinds[2] = { 0x40000004, 0x40000001 };  /* the Mac sends the kind 4 service (flag 0) first, then the kind 1 (flag 1) */
    for (int k = 0; k < 2; k++) {
        unsigned char b[112]; memset(b, 0, sizeof b);
        unsigned w[3] = { 0x68, 1, 0x7fff0001 }; memcpy(b, w, 12);
        unsigned ts = (unsigned)mach_absolute_time(); memcpy(b + 12, &ts, 4);
        unsigned one = 1; memcpy(b + 16, &one, 4); memcpy(b + 24, &one, 4);
        memcpy(b + 40, &kinds[k], 4); b[44] = k == 1;
        unsigned x = (unsigned)mach_absolute_time() * 2654435761u + 40503u * (k + 1);
        snprintf((char *)b + 45, 60, "%08X-%04X-4%03X-8%03X-%08X%04X", x, (x >> 7) & 0xffff, (x >> 3) & 0xfff, (x >> 11) & 0xfff, x ^ 0x9e3779b9u, (x >> 5) & 0xffff);
        /* 14.INIX-936: the kind 1 service is the display's: on the Mac backboardd asks for the display with this UUID (id 70011, {displayUUID}) when a touch comes, and
         * its UUID is the display's own. SimFramebuffer's display UID (simfb/simfb.m SFBDisplayGetDisplayUID) is a fixed one, so the service carries it; with a random
         * UUID no display matches and the touch goes nowhere. */
        if (k == 1) snprintf((char *)b + 45, 60, "%s", getenv("LSHOST_INDIGO_DISPLAY") ? getenv("LSHOST_INDIGO_DISPLAY") : "1E1A0807-0000-4000-8000-494E49580001");
        indigo_send(b, sizeof b);
    }
}
static unsigned long long indigo_now_ns(void)
{
    static mach_timebase_info_data_t tb;
    if (!tb.denom) mach_timebase_info(&tb);
    return (unsigned long long)((__uint128_t)mach_absolute_time() * tb.numer / (tb.denom ? tb.denom : 1));
}
static void indigo_pump(void)
{
    const char *sp = getenv("LSHOST_INDIGO");
    if (!sp || !g_ind_client) return;
    if (g_ind_fd < 0) { g_ind_fd = open(sp, O_RDONLY | O_CREAT | O_CLOEXEC, 0644); if (g_ind_fd < 0) return; }
    ssize_t r = read(g_ind_fd, g_ind_buf + g_ind_len, sizeof g_ind_buf - g_ind_len);
    if (r > 0) { g_ind_len += (unsigned)r; fprintf(stderr, "lshost: indigo spool read %zd bytes\n", r); }
    unsigned o = 0;
    while (g_ind_len - o >= 4) {
        unsigned n; memcpy(&n, g_ind_buf + o, 4);
        if (n < 8 || n > 2000) { fprintf(stderr, "lshost: indigo spool record of %u bytes: spool dropped\n", n); o = g_ind_len; lseek(g_ind_fd, 0, SEEK_END); break; }
        if (g_ind_len - o < 4 + n) break;
        unsigned char *b = g_ind_buf + o + 4; unsigned ty; memcpy(&ty, b + 4, 4);
        unsigned inner; memcpy(&inner, b, 4);
        unsigned kind = 0;
        if (n >= 12) memcpy(&kind, b + 8, 4);
        if (ty == 1 && inner == 0x68 && n == 8 + inner && kind == 0x7fff0001) {
            /* Match the registration timestamp in indigo_register and preserve the word at byte 16. */
            unsigned ts = (unsigned)mach_absolute_time();
            memcpy(b + 12, &ts, 4);
        } else if (ty == 1 || ty == 2 || ty == 3) {
            /* Input payloads use a 64-bit timestamp in nanoseconds at payload + 4. */
            unsigned long long ts = indigo_now_ns();
            for (unsigned p = 8; inner >= 0x20 && p <= n && inner <= n - p && 12 <= n - p; p += inner) memcpy(b + p + 4, &ts, 8);
        }
        if (indigo_send(b, n) == MACH_SEND_TIMED_OUT) break;  /* the queue is full: keep the record, try at the next turn */
        static unsigned sent_n; if (++sent_n <= 20 || sent_n % 20 == 0) fprintf(stderr, "lshost: indigo input #%u: %u bytes, event type %u\n", sent_n, n, ty);
        o += 4 + n;
    }
    if (o) { memmove(g_ind_buf, g_ind_buf + o, g_ind_len - o); g_ind_len -= o; }
}

/* 14.INIX-838: xpc_set_event_stream_handler sends ROUTINE_CHECKIN (0x40000325) with flags 0x10 and name = stream.
 * Allocate a receive port for the caller, record the stream on its running ljob (keeping a send right until exit), and reply with the port. */
static int event_checkin(mach_msg_header_t *h, unsigned id, const char *name, unsigned rpid, unsigned rver)
{
    if (!name || !*name || strlen(name) >= 192 || MACH_MSGH_BITS_REMOTE(h->msgh_bits) != MACH_MSG_TYPE_MOVE_SEND_ONCE) return 0;
    mach_port_t p = MACH_PORT_NULL;
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p) != KERN_SUCCESS) return 0;
    struct ljob *lt = NULL;
    for (int i = 0; i < nlj && !lt; i++)
        if (lj[i].pid > 0 && !lj[i].done && (unsigned)lj[i].pid == rpid) lt = &lj[i];
    if (lt) {
        if (mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND) != KERN_SUCCESS) {
            mach_port_mod_refs(mach_task_self(), p, MACH_PORT_RIGHT_RECEIVE, -1);
            return 0;
        }
        int idx = -1;
        for (int k = 0; k < lt->nevact && idx < 0; k++) if (!strcmp(lt->evact[k].name, name)) idx = k;
        if (idx >= 0) {
            if (lt->evact[idx].port != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), lt->evact[idx].port);
            lt->evact[idx].port = p;
        } else if (lt->nevact < 64) {
            if (lt->nevact == lt->cap_evact) {
                int nc = lt->cap_evact ? lt->cap_evact * 2 : 8;
                struct evact *na = realloc(lt->evact, (size_t)nc * sizeof *na);
                if (na) { lt->evact = na; lt->cap_evact = nc; }
            }
            if (lt->nevact < lt->cap_evact) {
                snprintf(lt->evact[lt->nevact].name, sizeof lt->evact[lt->nevact].name, "%s", name);
                lt->evact[lt->nevact].port = p;
                lt->nevact++;
            } else {
                mach_port_deallocate(mach_task_self(), p);
            }
        } else {
            mach_port_deallocate(mach_task_self(), p);
        }
        fprintf(stderr, "lshost: event-stream check-in \"%s\" from %s pid %u\n", name, lt->label, rpid);
    } else {
        fprintf(stderr, "lshost: event-stream check-in \"%s\" from pid %u (no job)\n", name, rpid);
    }
    reply_port(h->msgh_remote_port, getenv("LSHOST_ECHO") ? REPLY_ID | (id & 0xffffff) : REPLY_ID, p, MACH_MSG_TYPE_MOVE_RECEIVE, 0x15000, rpid, rver);
    return 1;
}

#define MAX_UNSERVED 1024
static char g_unserved[MAX_UNSERVED][128];
static int g_nunserved;

static int unserved_known(const char *name)
{
    if (!name || !*name || strlen(name) >= sizeof g_unserved[0]) return 0;
    for (int i = 0; i < g_nunserved; i++) if (!strcmp(g_unserved[i], name)) return 1;
    return 0;
}

static void unserved_add(const char *name)
{
    if (!name || !*name || strlen(name) >= sizeof g_unserved[0] || g_nunserved >= MAX_UNSERVED) return;
    if (unserved_known(name)) return;
    strcpy(g_unserved[g_nunserved++], name);
}

static void unserved_drop(const char *name)
{
    if (!name || !*name) return;
    for (int i = 0; i < g_nunserved; i++) {
        if (!strcmp(g_unserved[i], name)) {
            if (i + 1 < g_nunserved)
                memcpy(g_unserved[i], g_unserved[g_nunserved - 1], sizeof g_unserved[0]);
            g_nunserved--;
            return;
        }
    }
}

static long long mono_ns(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (long long)ts.tv_sec * 1000000000LL + (long long)ts.tv_nsec;
}

static const char *ext_lookup_name(char *out, size_t cap, const char *name, const char *subsvc)
{
    if (!name || !*name || !subsvc || !*subsvc) return name;
    int n = snprintf(out, cap, "%s.%s", name, subsvc);
    if (n > 0 && (size_t)n < cap && (find_reg(out) >= 0 || is_xsvc(out) || served(out))) return out;
    return name;
}

static int serve_one(void)
{
    indigo_pump();
    union { mach_msg_header_t h; char b[65536]; } m;
    memset(&m, 0, sizeof m.h);
    mach_msg_timeout_t rcv_ms = g_ind_client || g_until_gone ? 20 : getenv("LSHOST_SPOOL") ? 250 : demand_watch_active() ? 200 : 1000;
    kern_return_t kr = mach_msg(&m.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT | MACH_RCV_LARGE |
                                MACH_RCV_TRAILER_TYPE(MACH_MSG_TRAILER_FORMAT_0) | MACH_RCV_TRAILER_ELEMENTS(MACH_RCV_TRAILER_AUDIT), 0, sizeof m, g_set, rcv_ms, MACH_PORT_NULL);
    if (kr) { if (kr != MACH_RCV_TIMED_OUT) fprintf(stderr, "lshost: recv 0x%x\n", kr); return 0; }
    /* a sink's message: kept unanswered. Destroying it would answer its reply right with a send-once notification, the sender's connection
     * would fail, and its next log message would look the name up again. */
    if (m.h.msgh_local_port != g_boot) {
        if (g_pd_port != MACH_PORT_NULL && m.h.msgh_local_port == g_pd_port) { handle_port_destroyed(&m.h); return 1; } /* mo-76p7c2 */
        if (g_ind_e >= 0 && m.h.msgh_local_port == reg[g_ind_e].port) { indigo_register(&m.h); return 1; }  /* 14.INIX-812 */
        if (g_rendezvous_e >= 0 && m.h.msgh_local_port == reg[g_rendezvous_e].port) {  /* mo-9mom7r */
            unsigned rpid = sim_rendezvous_audit_pid(&m.h, sizeof m);
            if (!sim_rendezvous_handle(&m.h, sizeof m, rpid)) refuse_routine(&m.h);
            return 1;
        }
        for (int e = 0; !hid_live() && e < nreg; e++) if (reg[e].port == m.h.msgh_local_port &&
            !strcmp(reg[e].name, "com.apple.iohideventsystem") && m.h.msgh_id == 70000) {
            hid_system_reply(m.h.msgh_remote_port, m.h.msgh_id);
            sink_free(&m.h);
            return 1;
        }
        if (getenv("LSHOST_SINK_DUMP")) { /* debugging: the printable runs of a sink's message, one line each */
            const unsigned char *p = (const unsigned char *)&m, *e = p + m.h.msgh_size; int run = 0;
            fprintf(stderr, "lshost: sink msg id 0x%x size %u:", m.h.msgh_id, m.h.msgh_size);
            for (; p < e; p++) {
                if (*p >= 32 && *p < 127) { if (!run) fputc(' ', stderr); fputc(*p, stderr); run = 1; } else run = 0;
            }
            fputc('\n', stderr);
            /* and the printable runs of its out-of-line memory (an ASL message carries its text there) */
            if (m.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) {
                unsigned char *q = (unsigned char *)(&m.h + 1), *qe = (unsigned char *)&m + m.h.msgh_size;
                unsigned nd = ((mach_msg_body_t *)q)->msgh_descriptor_count; q += sizeof(mach_msg_body_t);
                for (unsigned i = 0; i < nd && q + 12 <= qe; i++) {
                    mach_msg_type_descriptor_t *t = (mach_msg_type_descriptor_t *)q;
                    if (t->type == MACH_MSG_OOL_DESCRIPTOR || t->type == MACH_MSG_OOL_VOLATILE_DESCRIPTOR) {
                        mach_msg_ool_descriptor_t *o = (mach_msg_ool_descriptor_t *)q;
                        const unsigned char *a = o->address, *ae = a + (o->size > 65536 ? 65536 : o->size); int r = 0;
                        fprintf(stderr, "lshost: sink ool %u bytes:", o->size);
                        for (; a && a < ae; a++) {
                            if (*a >= 32 && *a < 127) { if (!r) fputc(' ', stderr); fputc(*a, stderr); r = 1; } else r = 0;
                        }
                        fputc('\n', stderr);
                        q += sizeof *o;
                    } else if (t->type == MACH_MSG_OOL_PORTS_DESCRIPTOR) q += sizeof(mach_msg_ool_ports_descriptor_t);
                    else q += sizeof(mach_msg_port_descriptor_t);
                }
            }
        }
        for (int e = 0; e < nreg; e++) if (reg[e].port == m.h.msgh_local_port && is_noroutine(reg[e].name)) { refuse_routine(&m.h); return 1; }
        sink_free(&m.h); return 1;
    }
    unsigned id = m.h.msgh_id, off = sizeof m.h;
    if (id == ROUTINE_SIM_RENDEZVOUS || id == ROUTINE_SIM_CHECKIN) {
        sim_rendezvous_handle(&m.h, sizeof m, sim_rendezvous_audit_pid(&m.h, sizeof m));
        return 1;
    }
    const mach_msg_audit_trailer_t *at = (const mach_msg_audit_trailer_t *)(m.b + ((m.h.msgh_size + 3) & ~3u));
    unsigned rpid = at->msgh_audit.val[5], rver = at->msgh_audit.val[7];
    if (m.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) off += 4 + 12 * ((mach_msg_body_t *)(&m.h + 1))->msgh_descriptor_count;
    const char *name = off < m.h.msgh_size ? dict_string((unsigned char *)&m + off, m.h.msgh_size - off, "name") : NULL;
    int quiet = lshost_quiet();
    if (quiet < 2) fprintf(stderr, "lshost: msg id 0x%x size %u name \"%s\" from pid %u ver %u\n", id, m.h.msgh_size, name ? name : "", rpid, rver);
    if (!quiet) hexdump((unsigned char *)&m, m.h.msgh_size > 4096 ? 4096 : m.h.msgh_size);
    if (name && *name && (id == ROUTINE_CHECKIN || id == ROUTINE_CHECKIN_DOMAIN) && off < m.h.msgh_size) {
        const unsigned char *d0 = msg_dict((const unsigned char *)&m + off, m.h.msgh_size - off);
        const unsigned char *fv = d0 ? xfind(d0, (const unsigned char *)&m + m.h.msgh_size, "flags") : NULL;
        if (fv && *(const unsigned *)fv == 0x4000 && (*(const unsigned long long *)(fv + 4) & CHECKIN_FLAG_EVENT) &&
            event_checkin(&m.h, id, name, rpid, rver)) return 1;
    }
    int lookup = id == ROUTINE_LOOKUP || id == ROUTINE_LOOKUP_DOMAIN || id == ROUTINE_LOOKUP_EXT;
    int checkin = id == ROUTINE_CHECKIN || id == ROUTINE_CHECKIN_DOMAIN;
    const unsigned char *body = (const unsigned char *)&m + off;
    unsigned body_size = off < m.h.msgh_size ? m.h.msgh_size - off : 0;
    char ext_name[320];
    if (id == ROUTINE_LOOKUP_EXT && name && *name && body_size) {
        const char *orig_name = name;
        const char *subsvc = dict_string(body, body_size, "subservice");
        name = ext_lookup_name(ext_name, sizeof ext_name, orig_name, subsvc);
        static char ext_seen[32][192]; static unsigned ext_nseen;
        unsigned k = 0;
        while (k < ext_nseen && strncmp(ext_seen[k], orig_name, sizeof ext_seen[k] - 1)) k++;
        if (k == ext_nseen && ext_nseen < 32) {
            snprintf(ext_seen[ext_nseen++], sizeof ext_seen[0], "%s", orig_name);
            char ks[512];
            const unsigned char *d0 = msg_dict(body, body_size);
            xkeys(ks, sizeof ks, d0, body + body_size);
            fprintf(stderr, "lshost: 0x32c lookup \"%s\" sub=\"%s\" -> \"%s\" from pid %u keys %s\n",
                    orig_name, subsvc ? subsvc : "", name, rpid, ks);
        }
    }
    /* AXRuntime registers one service of this name per app. The audit PID
     * owns the registration. An unqualified lookup still uses the shell. */
    int ax_service = name && !strcmp(name, "com.apple.iphone.axserver");
    int name_known_unserved = 0, repeat_unserved = 0;
    if (name && lookup && !ax_service && find_reg(name) < 0) {
        if (unserved_known(name)) {
            name_known_unserved = 1;
            repeat_unserved = 1;
        } else if (!served(name) && !is_xsvc(name) && (id != ROUTINE_LOOKUP || !xsvc_register(name, rpid))) {
            unserved_add(name);
            name_known_unserved = 1;
        }
    }
    const char *lname = name && lookup ? alias(name) : name;
    char ikey[400];   /* 14.INIX-814: the endpoint of one instance of a _MultipleInstances service */
    const unsigned char *inst = lookup && body_size ? dict_uuid(body, body_size, "instance") : NULL;
    int xsvc = lname && is_xsvc(lname);
    const char *rkey = xsvc ? xsvc_regkey(ikey, sizeof ikey, lname, inst, checkin, rpid) : lname;

    unsigned long long ax_flags = ax_service ? dict_u64(body, body_size, "flags") : 0;
    unsigned long long ax_tpid = (ax_service && id == ROUTINE_LOOKUP_DOMAIN) ? dict_u64(body, body_size, "targetpid") : 0;
    int scoped_ax = ax_service && ax_lookup_scoped(id, ax_flags, ax_tpid);
    unsigned shell_pid = 0;
    if (ax_service && !scoped_ax && (lookup || id == ROUTINE_REGISTER)) {
        for (int k = 0; k < nlj; k++) {
            if (lj[k].pid > 0 && !lj[k].done &&
                is_system_shell(lj[k].label)) {
                shell_pid = (unsigned)lj[k].pid;
                break;
            }
        }
    }
    /* 14.INIX-813: bootstrap_register2 (0x400000cc): record a dynamic Mach send right (e.g. com.apple.iphone.axserver) */
    if (id == ROUTINE_REGISTER && name && (m.h.msgh_bits & MACH_MSGH_BITS_COMPLEX)) {
        mach_msg_body_t *bd = (mach_msg_body_t *)(&m.h + 1);
        if (bd->msgh_descriptor_count >= 1) {
            mach_msg_port_descriptor_t *pd = (mach_msg_port_descriptor_t *)(bd + 1);
            if (pd->type == MACH_MSG_PORT_DESCRIPTOR && pd->disposition == MACH_MSG_TYPE_PORT_SEND && pd->name != MACH_PORT_NULL) {
                int re = scoped_ax ? register_scoped_service(name, rpid) : find_reg(name);
                if (re < 0 && !scoped_ax) re = new_reg(name);
                if (re >= 0) {
                    unserved_drop(name);
                    if (shell_pid && reg[re].port != MACH_PORT_NULL && reg[re].cpid == shell_pid && rpid != shell_pid) {
                        fprintf(stderr, "lshost: register \"%s\" from pid %u ignored (owned by system shell pid %u)\n", name, rpid, shell_pid);
                    } else {
                        if (reg[re].port != MACH_PORT_NULL) mach_port_deallocate(mach_task_self(), reg[re].port);
                        reg[re].port = pd->name; reg[re].moved = 1; reg[re].cpid = rpid;
                        pd->name = MACH_PORT_NULL;
                        fprintf(stderr, "lshost: register \"%s\" port 0x%x from pid %u%s\n", name, reg[re].port, rpid, scoped_ax ? " (per PID)" : "");
                    }
                    if (MACH_MSGH_BITS_REMOTE(m.h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND_ONCE) {
                        reply_unknown_id(m.h.msgh_remote_port, REPLY_ID, rpid, rver, 0, id);
                        m.h.msgh_remote_port = MACH_PORT_NULL;
                    }
                    mach_msg_destroy(&m.h);
                    return 1;
                }
            }
        }
        if (MACH_MSGH_BITS_REMOTE(m.h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND_ONCE) {
            reply_unknown_id(m.h.msgh_remote_port, REPLY_ID, rpid, rver, EINVAL, id);
            m.h.msgh_remote_port = MACH_PORT_NULL;
        }
        mach_msg_destroy(&m.h);
        return 1;
    }
    int e;
    if (ax_service && lookup) {
        unsigned long long lookup_handle = id == ROUTINE_LOOKUP_DOMAIN ? 0 : dict_u64(body, body_size, "lookup-handle");
        e = resolve_ax_lookup(name, lname, rkey, id, ax_flags, ax_tpid, lookup_handle, shell_pid);
    } else if (scoped_ax) {
        e = rpid && rpid <= INT_MAX ? find_scoped_reg(name, rpid) : -1;
    } else if (name_known_unserved && lname == name && !xsvc) {
        e = -1;
    } else {
        e = service_entry(lname, rkey);
    }
    if (e >= 0) reset_dead_service(e);
    if (e >= 0 && (id == ROUTINE_CHECKIN || id == ROUTINE_CHECKIN_DOMAIN)) {  /* 14.INIX-830: a loaded job's name: that job's process only */
        int li = !strcmp(reg[e].name, name) ? reg[e].loaded_job : ljob_of_name(name);
        if (li >= 0 && !(lj[li].pid > 0 && !lj[li].done && (unsigned)lj[li].pid == rpid)) {
            fprintf(stderr, "lshost: check-in \"%s\" from pid %u: the name is job %s's (pid %d), refused\n", name, rpid, lj[li].label, lj[li].done ? 0 : lj[li].pid);
            e = -2;
        }
    }
    if (e >= 0 && id == ROUTINE_CHECKIN && (dict_u64((unsigned char *)&m + off, m.h.msgh_size - off, "flags") & 0x20)) {
        if (MACH_MSGH_BITS_REMOTE(m.h.msgh_bits) != MACH_MSG_TYPE_MOVE_SEND_ONCE) {
            mach_msg_destroy(&m.h);
            return 1;
        }
        int pfd[2];
        if (pipe(pfd) != 0) {
            int pe = errno ? errno : EIO;
            fprintf(stderr, "lshost: pipe failed for socket \"%s\": errno %d\n", name, pe);
            reply_unknown_id(m.h.msgh_remote_port, REPLY_ID, rpid, rver, (unsigned)pe, id);
            m.h.msgh_remote_port = MACH_PORT_NULL;
            mach_msg_destroy(&m.h);
            return 1;
        }
        fcntl(pfd[0], F_SETFD, FD_CLOEXEC);
        fcntl(pfd[1], F_SETFD, FD_CLOEXEC);
        fprintf(stderr, "lshost: check-in socket \"%s\" (pipe fd %d)\n", name, pfd[0]);
        reply_socket_fd(m.h.msgh_remote_port, REPLY_ID, pfd[0], pfd[1], rpid, rver);
        m.h.msgh_remote_port = MACH_PORT_NULL;
        mach_msg_destroy(&m.h);
        return 1;
    }
    if (e >= 0 && (id == ROUTINE_CHECKIN || id == ROUTINE_CHECKIN_DOMAIN)) drain_port_destroyed();
    if (e >= 0 && (id == ROUTINE_CHECKIN || id == ROUTINE_CHECKIN_DOMAIN) && !reg[e].moved && checkin_allowed(name, rpid)) { /* the service gets the receive right; we keep a send right */
        fprintf(stderr, "lshost: check-in \"%s\"\n", name);
        if (!reg[e].pd_armed) register_pd(e); /* mo-76p7c2 */
        kern_return_t rkr = reply_port(m.h.msgh_remote_port, getenv("LSHOST_ECHO") ? REPLY_ID | (id & 0xffffff) : REPLY_ID, reg[e].port, MACH_MSG_TYPE_MOVE_RECEIVE, 0x15000, rpid, rver);
        if (rkr == KERN_SUCCESS) {
            reg[e].moved = 1; reg[e].cpid = rpid; ncheckin++;
            if (getenv("LSHOST_AFTER_NAME") && !strcmp(name, getenv("LSHOST_AFTER_NAME"))) after_name_seen = 1;
        }
        if (strstr(name, "iohideventsystem")) {  /* 14.INIX-936 diagnosis: the right lshost keeps right after the receive right left */
            mach_port_type_t pt = 0; kern_return_t tk = mach_port_type(mach_task_self(), reg[e].port, &pt);
            fprintf(stderr, "lshost: 936 check-in of \"%s\" by pid %u: port 0x%x type kr 0x%x 0x%x\n", name, rpid, reg[e].port, tk, pt);
        }
        return 1;
    }
    if (e >= 0 && lookup) {
        xsvc_demand(lname, rkey != lname ? inst : NULL);
        if (reg[e].scope_pid) fprintf(stderr, "lshost: AX endpoint for pid %u requested by pid %u\n", reg[e].scope_pid, rpid);
        if (quiet < 2) fprintf(stderr, "lshost: look-up \"%s\"%s%s\n", name, lname != name ? " as " : "", lname != name ? lname : "");
        if (name && strstr(name, "iohideventsystem")) {  /* 14.INIX-936 diagnosis: does lshost still hold a send right to the port a client gets? */
            mach_port_type_t pt = 0; kern_return_t tk = mach_port_type(mach_task_self(), reg[e].port, &pt);
            mach_port_urefs_t su = 0; mach_port_get_refs(mach_task_self(), reg[e].port, MACH_PORT_RIGHT_SEND, &su);
            fprintf(stderr, "lshost: 936 look-up of \"%s\" by pid %u: port 0x%x moved %d cpid %u type kr 0x%x 0x%x send urefs %u\n", name, rpid, reg[e].port, reg[e].moved, reg[e].cpid, tk, pt, su);
        }
        reply_port(m.h.msgh_remote_port, getenv("LSHOST_ECHO") ? REPLY_ID | (id & 0xffffff) : REPLY_ID, reg[e].port, MACH_MSG_TYPE_COPY_SEND, 0xd000, rpid, rver);
        return 1;
    }
    if (!lookup && !checkin) {
        sjob_reap();
        if (!getenv("LSHOST_NOJOBS") && (bundled_service(&m.h, id, off, rpid, rver) || job_routine(&m.h, id, off, rpid, rver))) { m.h.msgh_remote_port = MACH_PORT_NULL; mach_msg_destroy(&m.h); return 1; }
    }
    if ((id >> 24) == 0x40 && !lookup && id != ROUTINE_CHECKIN && id != ROUTINE_CHECKIN_DOMAIN && routine_err(id) < 0) {
        /* 14.INIX-838: a routine lshost does not serve (a daemon's event-stream registration is one): its id and keys, so a lane record names it.
         * Once per id (at most 32 ids): a daemon that sends it for every stream must not flood the log */
        static unsigned unh[32], nunh;
        unsigned u = 0; while (u < nunh && unh[u] != id) u++;
        if (u == nunh && nunh < 32) {
            unh[nunh++] = id;
            char ks[512]; const unsigned char *d0 = off < m.h.msgh_size ? msg_dict((const unsigned char *)&m + off, m.h.msgh_size - off) : NULL;
            xkeys(ks, sizeof ks, d0, (const unsigned char *)&m + m.h.msgh_size);
            fprintf(stderr, "lshost: unhandled routine 0x%x from pid %u keys %s (first of this id)\n", id, rpid, ks);
        }
    }
    int rerr = routine_err(id);
    if (rerr >= 0 && MACH_MSGH_BITS_REMOTE(m.h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND_ONCE) {
        fprintf(stderr, "lshost: routine 0x%x answered with error %d\n", id, rerr);
        reply_unknown_id(m.h.msgh_remote_port, REPLY_ID, rpid, rver, (unsigned)rerr, id);
        m.h.msgh_remote_port = MACH_PORT_NULL;
    } else if (e >= 0 && name && !hid_live() && is_hid_service(name) &&
               (id == ROUTINE_CHECKIN || id == ROUTINE_CHECKIN_DOMAIN) && reg[e].moved) {
        /* backboardd destroys its check-in right; keep the looked-up host right separate and live. */
        mach_port_t p = MACH_PORT_NULL;
        kern_return_t kr = mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p);
        if (!kr) {
            fprintf(stderr, "lshost: check-in of active service \"%s\" gets a separate receive right\n", name);
            reply_port(m.h.msgh_remote_port, REPLY_ID, p, MACH_MSG_TYPE_MOVE_RECEIVE, 0x15000, rpid, rver);
        } else {
            fprintf(stderr, "lshost: cannot allocate the check-in right for \"%s\": 0x%x\n", name, kr);
            reply_unknown(m.h.msgh_remote_port, REPLY_ID, rpid, rver, 3);
        }
        m.h.msgh_remote_port = MACH_PORT_NULL;
    } else if (e >= 0 && name && hid_live() && is_hid_service(name) && (id == ROUTINE_CHECKIN || id == ROUTINE_CHECKIN_DOMAIN) && reg[e].moved &&
               MACH_MSGH_BITS_REMOTE(m.h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND_ONCE && !getenv("LSHOST_DESTROY")) {
        mach_port_type_t upt = 0; kern_return_t utk = mach_port_type(mach_task_self(), reg[e].port, &upt);
        fprintf(stderr, "lshost: check-in \"%s\" (0x%x) from pid %u refused (already checked in by pid %u), port type kr 0x%x 0x%x\n", name, id, rpid, reg[e].cpid, utk, upt);
        reply_unknown(m.h.msgh_remote_port, REPLY_ID, rpid, rver, 1103); /* BOOTSTRAP_SERVICE_ACTIVE */
        m.h.msgh_remote_port = MACH_PORT_NULL;
    } else
    if (name && (id >> 24) == 0x40 && MACH_MSGH_BITS_REMOTE(m.h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND_ONCE && !getenv("LSHOST_DESTROY")) {
        if (quiet < 2 || !repeat_unserved) {
            mach_port_type_t upt = 0; kern_return_t utk = e >= 0 ? mach_port_type(mach_task_self(), reg[e].port, &upt) : -1;
            if (ax_service && lookup && e < 0) {
                fprintf(stderr, "lshost: unknown \"%s\" (0x%x) from pid %u flags=0x%llx targetpid=%llu, port type kr 0x%x 0x%x\n",
                        name, id, rpid, ax_flags, ax_tpid, utk, upt);
            } else {
                fprintf(stderr, "lshost: unknown \"%s\" (0x%x) from pid %u%s, port type kr 0x%x 0x%x\n", name, id, rpid, e >= 0 ? (reg[e].moved ? " (already checked in)" : " (not checked in)") : "", utk, upt);
            }
        }
        reply_unknown(m.h.msgh_remote_port, REPLY_ID, rpid, rver, 3);
        m.h.msgh_remote_port = MACH_PORT_NULL;
    }
    mach_msg_destroy(&m.h);
    return 1;
}

/* 10.INIX-694: LSHOST_SPOOL=DIR keeps lshost up as a booted simulator device's launchd stand-in (scripts/darwinuser/simctl.py): each
 * DIR/N.req is a program to start with this bootstrap port, as launchd_sim starts a job: its argv, an empty string, its whole environment,
 * an empty string, then the file for its stdout and stderr ("" keeps lshost's), each NUL-terminated. lshost writes DIR/N.pid ("PID\n")
 * when it has started it and DIR/N.exit ("STATUS\n", the wait status) when it has ended. The request is renamed N.taken first. */
#define MAXJOB 64
static struct { pid_t pid; char name[64]; } job[MAXJOB];

static void spool_write(const char *dir, const char *name, const char *ext, long v)
{
    char p[1024], t[1024], b[32];
    snprintf(p, sizeof p, "%s/%s.%s", dir, name, ext); snprintf(t, sizeof t, "%s.tmp", p);
    int fd = open(t, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return;
    int n = snprintf(b, sizeof b, "%ld\n", v); write(fd, b, (size_t)n); close(fd);
    rename(t, p);
}

static void spool_scan(const char *dir)
{
    DIR *d = opendir(dir);
    if (!d) return;
    struct dirent *e;
    while ((e = readdir(d))) {
        size_t l = strlen(e->d_name);
        if (l < 5 || l > 60 || strcmp(e->d_name + l - 4, ".req")) continue;
        char name[64], rp[1024], tp[1024];
        memcpy(name, e->d_name, l - 4); name[l - 4] = 0;
        snprintf(rp, sizeof rp, "%s/%s", dir, e->d_name); snprintf(tp, sizeof tp, "%s/%s.taken", dir, name);
        if (rename(rp, tp)) continue;
        static char buf[1 << 20];
        int fd = open(tp, O_RDONLY); if (fd < 0) continue;
        ssize_t n = read(fd, buf, sizeof buf - 2); close(fd);
        if (n <= 0) continue;
        buf[n] = 0; buf[n + 1] = 0;
        static char *av[256], *ev[1024]; int na = 0, ne = 0; char *q = buf, *end = buf + n, *out = NULL;
        while (q < end && *q && na < 255) { av[na++] = q; q += strlen(q) + 1; }
        av[na] = NULL; q++;
        while (q < end && *q && ne < 1023) { ev[ne++] = q; q += strlen(q) + 1; }
        ev[ne] = NULL; q++;
        if (q < end) out = q;
        if (!na) continue;
        posix_spawn_file_actions_t fa; posix_spawn_file_actions_init(&fa);
        if (out && *out) {
            posix_spawn_file_actions_addopen(&fa, 1, out, O_WRONLY | O_CREAT | O_APPEND, 0644);
            posix_spawn_file_actions_adddup2(&fa, 1, 2);
        }
        posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0);
        pid_t p = 0;
        int r = posix_spawn(&p, av[0], &fa, NULL, av, ev);
        posix_spawn_file_actions_destroy(&fa);
        if (r) { fprintf(stderr, "lshost: spool %s: spawn %s: %d\n", name, av[0], r); spool_write(dir, name, "exit", 0x7f00 | (r & 0xff)); continue; }
        fprintf(stderr, "lshost: spool %s: spawned %s pid %d\n", name, av[0], p); spawned_add(p);
        for (int i = 0; i < MAXJOB; i++) if (!job[i].pid) { job[i].pid = p; strcpy(job[i].name, name); break; }
        spool_write(dir, name, "pid", p);
    }
    closedir(d);
}

static void spool_reap(const char *dir)
{
    for (int i = 0; i < MAXJOB; i++) {
        int st;
        if (job[i].pid && waitpid(job[i].pid, &st, WNOHANG) == job[i].pid) {
            fprintf(stderr, "lshost: spool %s: pid %d exited status 0x%x\n", job[i].name, job[i].pid, st);
            jm_cache_drop(job[i].pid);
            sim_rendezvous_drop(job[i].pid);
            spool_write(dir, job[i].name, "exit", st);
            job[i].pid = 0;
        }
    }
}

/* 14.INIX-830: lshost ends every process it spawned when it ends, as launchd ends its jobs (R3: 20 jobs from 0x3e8 and on-demand starts,
 * spawned with setsid, outlived their runs and kept the runs' systemd scopes up). SIGTERM to each and its process group, then SIGKILL
 * after 5 s (2 s when lshost itself is stopped by a signal). */
static void end_spawned(int tenths)
{
    int live = 0;
    for (int i = 0; i < nspawned; i++) {
        pid_t p = g_spawned[i];
        if (p <= 0) continue;
        if (waitpid(p, NULL, WNOHANG) == p || (kill(p, 0) && errno == ESRCH)) { g_spawned[i] = 0; continue; }
        kill(-p, SIGTERM); kill(p, SIGTERM); live++;
    }
    if (!live) return;
    fprintf(stderr, "lshost: ending %d spawned process(es)\n", live);
    for (int k = 0; k < tenths && live; k++) {
        usleep(100000); live = 0;
        for (int i = 0; i < nspawned; i++)
            if (g_spawned[i] > 0) { if (waitpid(g_spawned[i], NULL, WNOHANG) == g_spawned[i] || (kill(g_spawned[i], 0) && errno == ESRCH)) g_spawned[i] = 0; else live++; }
    }
    for (int i = 0; i < nspawned; i++)
        if (g_spawned[i] > 0) { fprintf(stderr, "lshost: pid %d still up after SIGTERM: SIGKILL\n", g_spawned[i]); kill(-g_spawned[i], SIGKILL); kill(g_spawned[i], SIGKILL); waitpid(g_spawned[i], NULL, 0); }
}
/* stopped by a signal: 2 s, as sim-launch SIGKILLs lshost's process group 5 s after its SIGTERM (a job made with setsid is not in it) */
static void end_on_signal(int sig) { signal(sig, SIG_DFL); end_spawned(20); raise(sig); }

int main(int argc, char **argv)
{
    signal(SIGTERM, end_on_signal); signal(SIGINT, end_on_signal); signal(SIGHUP, end_on_signal);
    setvbuf(stdout, NULL, _IONBF, 0); setvbuf(stderr, NULL, _IOLBF, 0);
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &g_boot);
    mach_port_insert_right(mach_task_self(), g_boot, g_boot, MACH_MSG_TYPE_MAKE_SEND);
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_PORT_SET, &g_set);
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &g_pd_port);
    mach_port_insert_member(mach_task_self(), g_pd_port, g_set);
    mach_port_insert_member(mach_task_self(), g_boot, g_set);
    kern_return_t kr = task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, g_boot);
    if (kr) { fprintf(stderr, "lshost: task_set_special_port 0x%x\n", kr); return 1; }
    xsvc_load();
    diag_filter_write();
    enum { MAXG = 32 };  /* 12.INIX-677: three services and ten clients in one run */
    static char *groups[MAXG][32]; int ng = 0, ac = 0;
    for (int i = 1; i <= argc; i++) {
        if (i == argc || !strcmp(argv[i], "--")) { if (ac) { groups[ng][ac] = NULL; ng++; ac = 0; } }
        else if (ng == MAXG) { fprintf(stderr, "lshost: more than %d programs\n", MAXG); return 2; }
        else if (ac < 31) groups[ng][ac++] = argv[i];
    }
    const char *spool = getenv("LSHOST_SPOOL");
    if (spool) { /* 10.INIX-694: the device's launchd stand-in; up until it is stopped */
        fprintf(stderr, "lshost: spool %s\n", spool);
        long long last_poll_ns = 0;
        for (;;) {
            spool_scan(spool);
            int got = serve_one();
            if (housekeeping_due(got, &last_poll_ns, mono_ns())) {
                spool_reap(spool);
                demand_check();
                ljob_reap();
            }
        }
    }
    if (!ng) { fprintf(stderr, "usage: lshost SERVICE ARG... [-- CLIENT ARG...]...\n"); return 2; }
    if (getenv("LSHOST_LOG")) { /* 10.INIX-770: services and lshost write to the log; clients get the original descriptors back */
        int lf = open(getenv("LSHOST_LOG"), O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0644);
        if (lf < 0) { fprintf(stderr, "lshost: open %s: %d\n", getenv("LSHOST_LOG"), errno); return 2; }
        g_cout = fcntl(1, F_DUPFD_CLOEXEC, 10); g_cerr = fcntl(2, F_DUPFD_CLOEXEC, 10);
        dup2(lf, 1); dup2(lf, 2); close(lf);
    }
    int after = getenv("LSHOST_AFTER") ? atoi(getenv("LSHOST_AFTER")) : 1, rc = 0;
    int nsvc = getenv("LSHOST_SERVICES") ? atoi(getenv("LSHOST_SERVICES")) : 1;
    if (getenv("LSHOST_LOADED")) ljob_load(getenv("LSHOST_LOADED"));  /* 14.INIX-830: the loaded jobs lshost starts on request */
    if (nsvc < 1) nsvc = 1;
    if (nsvc > ng) nsvc = ng;
    pid_t svc[MAXG], cur = -1; int next = 0, live = 0;
    const char *svc_name[MAXG];
    for (int i = 0; i < MAXG; i++) { svc[i] = -1; svc_name[i] = NULL; }
    /* 10.INIX-699: libxpc rewrites XPC_FLAGS in this process's environment while it starts (seen: 0x0 became 0x2), and a child that
     * inherits the rewritten value never reads its bootstrap port (its bootstrap_port stays 0). launchd gives each job the value it
     * should start with; LSHOST_XPC_FLAGS is that value for the programs started here (CoreSimulator gives 0x0). */
    if (getenv("LSHOST_XPC_FLAGS")) setenv("XPC_FLAGS", getenv("LSHOST_XPC_FLAGS"), 1);
    int delay = getenv("LSHOST_DELAY") ? atoi(getenv("LSHOST_DELAY")) : 0; time_t ready = 0;
    int gap = getenv("LSHOST_GAP") ? atoi(getenv("LSHOST_GAP")) : 0, ctmo = getenv("LSHOST_CLIENT_TIMEOUT") ? atoi(getenv("LSHOST_CLIENT_TIMEOUT")) : 0;
    time_t cstart = 0, cend = 0; int termed = 0;
    pid_t early_svc_pid = -1; int early_svc_st = 0; const char *early_svc_name = NULL;
    int gate = 0;  /* mo-jd0wzg: the service that LSHOST_UNTIL_GONE names */
    const char *final_after = getenv("LSHOST_FINAL_AFTER_NAME");
    long long last_poll_ns = 0;
    for (;;) {
        if (!ready && (getenv("LSHOST_AFTER_NAME") ? after_name_seen : ncheckin >= after)) ready = time(NULL);
        /* Spawn at most one service per serve_one() pass so early daemons (cfprefsd, notifyhost, containermanagerd)
         * can check in and be served before later daemons start, avoiding cold-boot thundering-herd exits. */
        if (cur < 0 && next < ng && (next < nsvc || (ready && time(NULL) >= ready + delay && (!cend || time(NULL) >= cend + gap)))
            && (next != ng - 1 || final_client_ready(final_after))
            && !until_gone_waits(svc[gate] > 0, mono_ns())) {
#if TARGET_OS_SIMULATOR
            /* 10.INIX-694: launchd gives its jobs XPC_FLAGS=0x0 (Mac oracle); without LSHOST_XPC_FLAGS that is the value here too */
            if (!getenv("LSHOST_XPC_FLAGS")) setenv("XPC_FLAGS", "0x0", 1);
#endif
            pid_t p; char **av = groups[next], *env[512]; int ne = 0;
            const char *jmeta = NULL, *jlabel = NULL;
            for (; *av && strchr(*av, '=') && **av != '/'; av++) {
                if (!strncmp(*av, "LSHOST_JOB=", 11)) { jmeta = *av + 11; continue; }  /* lshost's record of the job (14.INIX-830) */
                if (!strncmp(*av, "XPC_SERVICE_NAME=", 17)) jlabel = *av + 17;
                if (ne < 255) env[ne++] = *av;  /* NAME=VALUE words: this program only */
            }
            if (!*av) { fprintf(stderr, "lshost: a group with no program\n"); rc = 2; break; }
            for (char **q = environ; *q && ne < 511; q++) {
                if (!strncmp(*q, "LSHOST_", 7)) continue;
                int dup = 0; size_t kl = strcspn(*q, "=");
                for (int k = 0; k < ne && !dup; k++) dup = !strncmp(env[k], *q, kl + 1);
                if (!dup) env[ne++] = *q;
            }
            env[ne] = NULL;
            posix_spawn_file_actions_t fa, *fap = NULL;
            if (g_cout >= 0 && next >= nsvc) {
                posix_spawn_file_actions_init(&fa); fap = &fa;
                posix_spawn_file_actions_adddup2(&fa, g_cout, 1); posix_spawn_file_actions_adddup2(&fa, g_cerr, 2);
            }
            /* Sample before the child can submit its first frame. */
            struct timespec started;
            int timed = jlabel && !strcmp(jlabel, "com.apple.backboardd")
                        && clock_gettime(CLOCK_MONOTONIC, &started) == 0;
            char cadence_start[64];
            if (timed && ne < 511) {
                for (int i = 0; i < ne; i++) {
                    if (strncmp(env[i], "INIX_SB_CADENCE_DIR=", sizeof("INIX_SB_CADENCE_DIR=") - 1)) continue;
                    snprintf(cadence_start, sizeof cadence_start, "INIX_SB_CADENCE_START=%llu",
                             (unsigned long long)started.tv_sec * 1000000000 + started.tv_nsec);
                    env[ne++] = cadence_start;
                    env[ne] = NULL;
                    break;
                }
            }
            int e = posix_spawn(&p, av[0], fap, NULL, av, env);
            if (fap) posix_spawn_file_actions_destroy(fap);
            if (e) { fprintf(stderr, "lshost: spawn %s: %d\n", av[0], e); rc = 1; break; }
            if (timed)
                fprintf(stderr, "lshost: backboardd job start pid=%d t=%lld.%09ld\n", p, (long long)started.tv_sec, started.tv_nsec);
            fprintf(stderr, "lshost: spawned %s pid %d\n", av[0], p); spawned_add(p);
            if (jmeta) ljob_add(p, jlabel, av[0], jmeta);
            if (next < nsvc) { svc[next] = p; svc_name[next] = jlabel ? jlabel : av[0]; live++; if (next < 32) g_svc[next] = p; } else { cur = p; cstart = time(NULL); termed = 0; }
            if (next < nsvc && until_gone_begin(jlabel, mono_ns())) gate = next;
            next++;
        }
        int got = serve_one();
        if (!housekeeping_due(got, &last_poll_ns, mono_ns())) continue;
        sjob_reap();
        ljob_reap();
        demand_check();
        if (ready) prewarm_check();
        int st;
        if (cur > 0 && ctmo && time(NULL) >= cstart + ctmo + (termed ? 5 : 0) && termed < 2) {
            fprintf(stderr, "lshost: pid %d still running after %d s: %s\n", cur, (int)(time(NULL) - cstart), termed ? "SIGKILL" : "SIGTERM");
            kill(cur, termed ? SIGKILL : SIGTERM); termed++;
        }
        if (cur > 0 && waitpid(cur, &st, WNOHANG) == cur) {
            fprintf(stderr, "lshost: pid %d exited status 0x%x\n", cur, st); ljob_exited(cur, st); cur = -1; cend = time(NULL);
            if (st) rc = 1;
            if (final_after && next == ng - 1) {
                if (st) { fprintf(stderr, "lshost: prerequisite failed, skipping the last client\n"); break; }
                fprintf(stderr, "lshost: last client requires %s\n", final_after);
            }
            /* 10.INIX-926: LSHOST_CLIENT_EXIT: the exit code of the last client is lshost's own (simctl spawn's program ends with its code) */
            if (getenv("LSHOST_CLIENT_EXIT") && next == ng) rc = WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st);
            if (next == ng) break;
        }
        for (int i = 0; i < nsvc; i++)
            if (svc[i] > 0 && waitpid(svc[i], &st, WNOHANG) == svc[i]) {
                fprintf(stderr, "lshost: service pid %d exited status 0x%x\n", svc[i], st);
                if (early_svc_pid <= 0) { early_svc_name = svc_name[i]; early_svc_pid = svc[i]; early_svc_st = st; }
                ljob_exited(svc[i], st); svc[i] = -1; live--;
            }
        if (live < nsvc && next >= nsvc && (ng == nsvc || cur < 0)) break;
    }
    /* 10.INIX-926: with LSHOST_CLIENT_EXIT a run that ends before the last client has run and exited (a service ended first) is a failure, not exit 0 */
    if (getenv("LSHOST_CLIENT_EXIT") && (next < ng || cur > 0) && !rc) { fprintf(stderr, "lshost: ended before the client ran\n"); rc = 1; }
    /* LSHOST_SINK_DUMP: the messages still queued for the sinks when the last program ended (its last log lines) */
    if (getenv("LSHOST_SINK_DUMP")) for (int k = 0; k < 4; k++) serve_one();
    /* A daemon such as syspolicyd ignores SIGTERM (launchd would SIGKILL it after its exit timeout): wait 5 s, then kill. */
    for (int i = 0; i < nsvc; i++) {
        if (svc[i] <= 0) continue;
        kill(svc[i], SIGTERM);
        int gone = 0;
        for (int k = 0; k < 50 && !gone; k++) { if (waitpid(svc[i], NULL, WNOHANG) == svc[i]) gone = 1; else usleep(100000); }
        if (!gone) { kill(svc[i], SIGKILL); waitpid(svc[i], NULL, 0); }
    }
    /* 14.INIX-814: the XPC services started for a client end with it (launchd ends a pid domain's jobs with the process) */
    for (int i = 0; i < nsj; i++) {
        sjob_reap();
        if (sj[i].xpcsvc && !sj[i].done && sj[i].pid > 0) kill(sj[i].pid, SIGTERM);
    }
    for (int k = 0; k < 20; k++) {
        int up = 0; sjob_reap();
        for (int i = 0; i < nsj; i++) up += sj[i].xpcsvc && !sj[i].done && sj[i].pid > 0;
        if (!up) break;
        usleep(100000);
    }
    for (int i = 0; i < nsj; i++) if (sj[i].xpcsvc && !sj[i].done && sj[i].pid > 0) { kill(sj[i].pid, SIGKILL); waitpid(sj[i].pid, NULL, 0); }
    end_spawned(50);
    if (early_svc_pid > 0 && ng > nsvc && next <= nsvc && cur < 0)
        fprintf(stderr, "lshost: ended before client ran: service %s pid %d exited status 0x%x\n",
                early_svc_name ? early_svc_name : "?", early_svc_pid, early_svc_st);
    return rc;
}
