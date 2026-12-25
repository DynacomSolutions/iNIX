/* 10.INIX-760: a Linux-built aarch64-apple-darwin test binary, run under dxrun by check.sh (the shape of a cargo or C test runner's binary:
 * named cases, one line each, the exit code is the number of failures).
 *   selftest DIR          run the cases; DIR is a host folder it may write in
 *   selftest DIR --fail   also run one case that fails, so the caller sees a non-zero exit code pass through */
#include <CoreFoundation/CoreFoundation.h>
#include <mach/mach.h>
#include <servers/bootstrap.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>
#include <stdlib.h>
#include <pthread.h>
#include <stdio.h>
#include <dirent.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/sysctl.h>
#include <unistd.h>

extern char **environ;

static int failures;
static void check(const char *name, int ok) { printf("test %s ... %s\n", name, ok ? "ok" : "FAILED"); if (!ok) failures++; }

static void *worker(void *arg) { *(int *)arg = 42; return arg; }

static int running_under_dxrun(void)
{
    char version[512] = "";
    size_t size = sizeof version;
    return sysctlbyname("kern.version", version, &size, NULL, 0) == 0
        && strstr(version, "dxrun (iNIX)") != NULL;
}

static int same_directory(const char *path, const char *target)
{
    struct stat actual, expected;
    return stat(path, &actual) == 0 && S_ISDIR(actual.st_mode)
        && stat(target, &expected) == 0 && S_ISDIR(expected.st_mode)
        && actual.st_dev == expected.st_dev && actual.st_ino == expected.st_ino;
}

/* 10.INIX-853: a freed port name must not come back unchanged. On the Mac (oracle runs 43978718551, 43979221428) a freed entry is reused
 * with the same index and the next generation (SDK mach/port.h 189-191: index = name >> 8, generation in the low byte, low two bits 3), and
 * the old name is then invalid. dxrun gave the same name back, so a stale right reached the newer port (14.INIX-809 R3 run 49: SpringBoard
 * "BUG IN CLIENT OF LIBDISPATCH: Reply received on unexpected port"). */
static int port_name_generation(void)
{
    mach_port_t a = MACH_PORT_NULL, b = MACH_PORT_NULL; mach_port_type_t ty = 0;
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &a)) return 0;
    if (mach_port_mod_refs(mach_task_self(), a, MACH_PORT_RIGHT_RECEIVE, -1)) return 0;
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &b)) return 0;
    kern_return_t old = mach_port_type(mach_task_self(), a, &ty);
    printf("port_name_generation: freed 0x%x, new 0x%x, type of the old name kr 0x%x\n", a, b, old);
    int ok = b != a && (b & 3) == 3 && (a & 3) == 3 && (b >> 8) == (a >> 8) && old == KERN_INVALID_NAME;
    mach_port_mod_refs(mach_task_self(), b, MACH_PORT_RIGHT_RECEIVE, -1);
    return ok;
}

/* 10.INIX-854: a task name port crosses processes. A (`selftest DIR --name-sender`) gets B's (`--name-sleeper`) name port with
 * task_name_for_pid and sends it, with B's pid, to C (this process, through the bootstrap port A inherits); C must get a send right that
 * names B: pid_for_task answers B's pid and task_info(TASK_AUDIT_TOKEN) B's audit token. On the Mac it does (14.INIX-809 oracle runs
 * 43996672711, 43999803954: fixtures/tname809.c). dxrun sent it as MACH_PORT_NULL, so SpringBoard's open reply reached CoreSimulator's
 * bridge with no task name right in ScreenProbe's process handle, and the bridge reported Code=3 "The process did launch, but has since
 * exited or crashed." (R3 run 50e; run 51 with this change opened ScreenProbe). */
typedef struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t port; int pid; } namemsg_t;
typedef union { namemsg_t n; mach_msg_header_t h; char raw[512]; } namebuf_t;

static pid_t spawn_role(const char *self, const char *dir, const char *role)
{
    char *av[] = { (char *)self, (char *)dir, (char *)role, NULL };
    pid_t pid = -1;
    return posix_spawn(&pid, self, NULL, NULL, av, environ) ? -1 : pid;
}

static int name_sender(const char *self, const char *dir)
{
    pid_t b = spawn_role(self, dir, "--name-sleeper");
    mach_port_t nm = MACH_PORT_NULL, boot = MACH_PORT_NULL, reply = MACH_PORT_NULL;
    int rc = 1;
    if (b > 0 && task_name_for_pid(mach_task_self(), b, &nm) == KERN_SUCCESS && nm
        && task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &boot) == KERN_SUCCESS
        && mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &reply) == KERN_SUCCESS) {
        namemsg_t m; memset(&m, 0, sizeof m);
        m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE) | MACH_MSGH_BITS_COMPLEX;
        m.h.msgh_size = sizeof m; m.h.msgh_remote_port = boot; m.h.msgh_local_port = reply; m.h.msgh_id = 5100;
        m.b.msgh_descriptor_count = 1;
        m.port.name = nm; m.port.disposition = MACH_MSG_TYPE_COPY_SEND; m.port.type = MACH_MSG_PORT_DESCRIPTOR;
        m.pid = b;
        namebuf_t r;
        if (mach_msg(&m.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof m, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL) == KERN_SUCCESS
            && mach_msg(&r.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof r, reply, 60000, MACH_PORT_NULL) == KERN_SUCCESS
            && r.h.msgh_id == 5101) rc = 0;
    }
    if (b > 0) { int st; kill(b, SIGTERM); waitpid(b, &st, 0); }
    return rc;
}

static int name_port_crosses(const char *self, const char *dir)
{
    mach_port_t saved = MACH_PORT_NULL, boot = MACH_PORT_NULL;
    task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &saved);
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &boot)
        || mach_port_insert_right(mach_task_self(), boot, boot, MACH_MSG_TYPE_MAKE_SEND)) return 0;
    task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, boot);
    pid_t a = spawn_role(self, dir, "--name-sender");
    task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, saved);  /* the later cases look up services through launchd again */
    if (a <= 0) return 0;
    namebuf_t r; int ok = 0, p = -1, bpid = -1; mach_port_type_t t = 0; mach_port_t nm = MACH_PORT_NULL;
    kern_return_t kr = mach_msg(&r.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof r, boot, 60000, MACH_PORT_NULL), kt = -1, kp = -1, ka = -1;
    if (kr == KERN_SUCCESS && r.h.msgh_id == 5100 && (r.h.msgh_bits & MACH_MSGH_BITS_COMPLEX)) {
        nm = r.n.port.name; bpid = r.n.pid;
        audit_token_t tok; mach_msg_type_number_t n = TASK_AUDIT_TOKEN_COUNT; memset(&tok, 0, sizeof tok);
        if (nm) { kt = mach_port_type(mach_task_self(), nm, &t); kp = pid_for_task(nm, &p); ka = task_info(nm, TASK_AUDIT_TOKEN, (task_info_t)&tok, &n); }
        ok = nm && kt == KERN_SUCCESS && (t & MACH_PORT_TYPE_SEND) && kp == KERN_SUCCESS && p == bpid && ka == KERN_SUCCESS && (int)tok.val[5] == bpid;
        if (nm) mach_port_deallocate(mach_task_self(), nm);
        mach_msg_header_t a5101 = { 0 };
        a5101.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0); a5101.msgh_size = sizeof a5101;
        a5101.msgh_remote_port = r.h.msgh_remote_port; a5101.msgh_id = 5101;
        mach_msg(&a5101, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof a5101, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL);
    }
    int st = 0; ok = ok && waitpid(a, &st, 0) == a && WIFEXITED(st) && WEXITSTATUS(st) == 0;
    printf("name_port_crosses: receive kr 0x%x, name 0x%x, type kr 0x%x type 0x%x, pid_for_task kr 0x%x pid %d (B is %d), audit token kr 0x%x\n",
           kr, nm, kt, t, kp, p, bpid, ka);
    mach_port_mod_refs(mach_task_self(), boot, MACH_PORT_RIGHT_RECEIVE, -1);
    return ok;
}

/* 10.INIX-852: receive a launchd reply with the default 8-byte trailer and check the bytes past the exact receive size.
 * dxrun used to write uid and gid past that limit, which overwrote SpringBoard's stack canary (14.INIX-809 R3 run 48b).
 * A missing reply is a failure on macOS and in a dxrun session. A standalone dxrun can lack launchd. */
enum probe_result { PROBE_FAILED, PROBE_OK, PROBE_SKIPPED };

static enum probe_result no_launchd(int dxrun, const char *why)
{
    const char *sess = getenv("DXRUN_SESSION");
    if (dxrun && (!sess || !*sess)) {
        printf("launchd_reply_guard: no dxrun session and %s; skipped\n", why);
        return PROBE_SKIPPED;
    }
    printf("launchd_reply_guard: %s\n", why);
    return PROBE_FAILED;
}

static enum probe_result launchd_reply_guard(int dxrun)
{
    mach_port_t reply = MACH_PORT_NULL;
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &reply)) return PROBE_FAILED;
    struct { mach_msg_header_t h; unsigned char b[128]; } q;
    memset(&q, 0, sizeof q);
    unsigned char *d = q.b; unsigned o = 0;
    #define P32(v) do { unsigned x_ = (v); memcpy(d + o, &x_, 4); o += 4; } while (0)
    memcpy(d, "CPX@", 4); o = 4; P32(5); P32(0xf000);
    unsigned lenat = o; P32(0); P32(1);                                   /* length (below), one key */
    memcpy(d + o, "name\0\0\0\0", 8); o += 8; P32(0x9000);
    const char *nm = "dev.inix.selftest.nobody"; unsigned sl = (unsigned)strlen(nm) + 1; P32(sl);
    memcpy(d + o, nm, sl); o += (sl + 3) & ~3u;
    unsigned len = o - lenat - 4; memcpy(d + lenat, &len, 4);
    #undef P32
    q.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
    q.h.msgh_size = (mach_msg_size_t)(sizeof q.h + o); q.h.msgh_remote_port = bootstrap_port; q.h.msgh_local_port = reply;
    q.h.msgh_id = 0x400000cf;
    enum probe_result result = PROBE_FAILED;
    if (bootstrap_port == MACH_PORT_NULL) { result = no_launchd(dxrun, "no bootstrap port"); goto out; }
    kern_return_t skr = mach_msg(&q.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, q.h.msgh_size, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL);
    if (skr) { char w[64]; snprintf(w, sizeof w, "the send to launchd failed (0x%x)", skr); result = no_launchd(dxrun, w); goto out; }
    mach_msg_header_t peek; memset(&peek, 0, sizeof peek);
    kern_return_t kr = mach_msg(&peek, MACH_RCV_MSG | MACH_RCV_LARGE | MACH_RCV_TIMEOUT, 0, sizeof peek, reply, 10000, MACH_PORT_NULL);
    if (kr == MACH_RCV_TIMED_OUT) { result = no_launchd(dxrun, "no reply from launchd in 10 s"); goto out; }
    /* XNU reports the message size. dxrun includes the requested trailer in its size report. */
    const unsigned trailer_size = sizeof(mach_msg_trailer_t);
    const unsigned reported_trailer_size = dxrun ? trailer_size : 0;
    if (kr != MACH_RCV_TOO_LARGE || peek.msgh_size < sizeof peek + reported_trailer_size
        || peek.msgh_size > 4096) goto out;
    unsigned message_size = peek.msgh_size - reported_trailer_size;
    unsigned need = message_size + trailer_size;
    unsigned char *r = malloc(need + 64); if (!r) goto out;
    memset(r, 0, need); memset(r + need, 0xaa, 64);
    mach_msg_header_t *header = (mach_msg_header_t *)r;
    kr = mach_msg(header, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, need, reply, 10000, MACH_PORT_NULL);
    mach_msg_trailer_t trailer;
    memcpy(&trailer, r + message_size, sizeof trailer);
    unsigned changed = 0; for (unsigned i = 0; i < 64; i++) changed += r[need + i] != 0xaa;
    printf("launchd_reply_guard: receive kr 0x%x, reply id 0x%x size %u, receive size %u, bytes changed after it: %u\n",
           kr, header->msgh_id, header->msgh_size, need, changed);
    result = kr == KERN_SUCCESS && header->msgh_size == message_size
        && trailer.msgh_trailer_type == MACH_MSG_TRAILER_FORMAT_0
        && trailer.msgh_trailer_size == trailer_size && changed == 0 ? PROBE_OK : PROBE_FAILED;
    free(r);
out:
    mach_port_mod_refs(mach_task_self(), reply, MACH_PORT_RIGHT_RECEIVE, -1);
    return result;
}

int main(int argc, char **argv) {
    if (argc < 2) { fprintf(stderr, "usage: selftest DIR [--fail]\n"); return 2; }
    if (argc > 2 && !strcmp(argv[2], "--name-sleeper")) { sleep(60); return 0; }
    if (argc > 2 && !strcmp(argv[2], "--name-sender")) return name_sender(argv[0], argv[1]);

    char os[64] = ""; size_t n = sizeof os;
    check("sysctl_kern_ostype_is_darwin", sysctlbyname("kern.ostype", os, &n, NULL, 0) == 0 && !strcmp(os, "Darwin"));

    CFStringRef a = CFStringCreateWithCString(NULL, "consumer-ci", kCFStringEncodingUTF8);
    CFStringRef b = CFStringCreateWithFormat(NULL, NULL, CFSTR("%s-%s"), "consumer", "ci");
    check("corefoundation_string_compare", CFStringCompare(a, b, 0) == kCFCompareEqualTo && CFStringGetLength(a) == 11);
    CFRelease(a); CFRelease(b);

    int v = 0; pthread_t t; void *r = NULL;
    check("pthread_create_join", pthread_create(&t, NULL, worker, &v) == 0 && pthread_join(t, &r) == 0 && r == &v && v == 42);

    char path[1024], buf[32] = "";
    snprintf(path, sizeof path, "%s/selftest-%d.txt", argv[1], (int)getpid());
    FILE *f = fopen(path, "w"); int wrote = f && fputs("written by darwin\n", f) >= 0 && fclose(f) == 0;
    f = wrote ? fopen(path, "r") : NULL; int read = f && fgets(buf, sizeof buf, f) && !strcmp(buf, "written by darwin\n");
    if (f) fclose(f);
    check("file_write_read_host_dir", wrote && read && unlink(path) == 0);

    /* 10.INIX-756: an absolute symlink in a host folder reaches the Darwin root.
     * Check an existing child of /System/Library on each system. The dxrun root stores its dyld caches there. */
    int dxrun = running_under_dxrun();
    const char *root = "/System/Library";
    const char *child = dxrun ? "dyld" : "Frameworks";
    char ln[1024], sub[1100], direct[64], tgt[64] = ""; struct stat ls; DIR *d = NULL;
    snprintf(ln, sizeof ln, "%s/selftest-link-%d", argv[1], (int)getpid());
    snprintf(sub, sizeof sub, "%s/%s", ln, child);
    snprintf(direct, sizeof direct, "%s/%s", root, child);
    int made = symlink(root, ln) == 0;
    ssize_t k = made ? readlink(ln, tgt, sizeof tgt - 1) : -1; if (k > 0) tgt[k] = 0;
    int ok = made && k == (ssize_t)strlen(root) && !strcmp(tgt, root)
        && lstat(ln, &ls) == 0 && S_ISLNK(ls.st_mode)
        && same_directory(ln, root) && same_directory(sub, direct) && (d = opendir(ln)) != NULL;
    if (d) closedir(d);
    int removed = made && unlink(ln) == 0;
    check("absolute_symlink_into_darwin_root", ok && removed);

    const char *guard_name = "launchd_reply_writes_only_the_trailer_asked_for";
    enum probe_result guard = launchd_reply_guard(dxrun);
    if (guard == PROBE_SKIPPED)
        printf("test %s ... skipped\n", guard_name);
    else
        check(guard_name, guard == PROBE_OK);
    check("freed_port_name_comes_back_with_a_new_generation", port_name_generation());
    check("task_name_port_crosses_processes", name_port_crosses(argv[0], argv[1]));

    if (argc > 2 && !strcmp(argv[2], "--fail")) check("deliberate_failure", 0);
    printf("test result: %s. %d failed\n", failures ? "FAILED" : "ok", failures);
    return failures;
}
