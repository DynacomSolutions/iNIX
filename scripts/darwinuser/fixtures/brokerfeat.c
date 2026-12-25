/* 10.INIX-659: broker completeness under dxrun and machbroker. Build for arm64-apple-macos with the macOS SDK.
 *   brokerfeat          parent: notification requests in one process, then a spawned child and a fork child
 *   brokerfeat spawnee  posix_spawn child: special and registered ports, no-senders, send-once, port-deleted, move ordering, fileports
 * Run it with DXRUN_TASKTOKENS=1 (fileports need it).
 * The expected behaviour is XNU's (osfmk/ipc/mach_port.c mach_port_request_notification, ipc_right.c, ipc_port.c ipc_port_destroy,
 * ipc_notify.c, kern/ipc_tt.c ipc_task_init and task_get/set_special_port, bsd/kern/kern_exec.c exec_handle_port_actions,
 * bsd/kern/kern_descrip.c sys_fileport_makefd and fileport_releasefg); see
 * docs/research/inix-659-broker-completeness.md. Prints "brokerfeat: ok" and exits 0 when everything holds. */
#include <errno.h>
#include <fcntl.h>
#include <mach/mach.h>
#include <mach/notify.h>
#include <poll.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
extern int fileport_makeport(int fd, mach_port_t *port), fileport_makefd(mach_port_t port); /* xnu bsd/sys/fileport.h */
#define CHECK(c, ...) do { if (!(c)) { fprintf(stderr, "brokerfeat %s: FAIL ", who); fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); exit(1); } } while (0)
static const char *who = "parent";
#define ME mach_task_self()

typedef struct { mach_msg_header_t h; char text[64]; } simple_t;
typedef struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t p[2]; char text[64]; } ports_t;
typedef struct { mach_msg_header_t h; NDR_record_t ndr; uint32_t v; } word_t; /* dead-name, port-deleted, no-senders */
typedef union { simple_t s; ports_t p; word_t w; mach_port_destroyed_notification_t pd; char raw[1024]; } rbuf_t;

static mach_port_t newport(int send)
{
    mach_port_t p;
    CHECK(mach_port_allocate(ME, MACH_PORT_RIGHT_RECEIVE, &p) == KERN_SUCCESS, "allocate");
    if (send) CHECK(mach_port_insert_right(ME, p, p, MACH_MSG_TYPE_MAKE_SEND) == KERN_SUCCESS, "insert_right");
    return p;
}

static kern_return_t recv_t(mach_port_t p, rbuf_t *b, int ms)
{
    return mach_msg(&b->s.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof *b, p, ms, MACH_PORT_NULL);
}
static void recv_on(mach_port_t p, rbuf_t *b, int id)
{
    kern_return_t kr = recv_t(p, b, 60000);
    CHECK(kr == KERN_SUCCESS, "receive id %d on 0x%x: 0x%x", id, p, kr);
    CHECK(b->s.h.msgh_id == id, "on 0x%x expected id %d, got %d", p, id, b->s.h.msgh_id);
}
static void nothing_on(mach_port_t p)
{
    rbuf_t b;
    kern_return_t kr = recv_t(p, &b, 200);
    CHECK(kr == MACH_RCV_TIMED_OUT, "unexpected message %d on 0x%x", kr ? -1 : b.s.h.msgh_id, p);
}

static void send_simple(mach_port_t to, mach_msg_type_name_t disp, mach_port_t reply, mach_msg_type_name_t rdisp, int id, const char *text)
{
    simple_t m = { 0 };
    m.h.msgh_bits = MACH_MSGH_BITS(disp, reply ? rdisp : 0); m.h.msgh_size = sizeof m; m.h.msgh_remote_port = to; m.h.msgh_local_port = reply;
    m.h.msgh_id = id;
    strncpy(m.text, text, sizeof m.text - 1);
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    CHECK(kr == KERN_SUCCESS, "send id %d: 0x%x", id, kr);
}
static void send_ports(mach_port_t to, int id, mach_port_t a, mach_msg_type_name_t da, mach_port_t b, mach_msg_type_name_t db)
{
    ports_t m = { 0 };
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0) | MACH_MSGH_BITS_COMPLEX; m.h.msgh_size = sizeof m;
    m.h.msgh_remote_port = to; m.h.msgh_id = id; m.b.msgh_descriptor_count = 2;
    m.p[0].name = a; m.p[0].disposition = da; m.p[0].type = MACH_MSG_PORT_DESCRIPTOR;
    m.p[1].name = b; m.p[1].disposition = db; m.p[1].type = MACH_MSG_PORT_DESCRIPTOR;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    CHECK(kr == KERN_SUCCESS, "send id %d: 0x%x", id, kr);
}

static kern_return_t request(mach_port_t name, int id, int sync, mach_port_t notify, mach_msg_type_name_t poly, mach_port_t *prev)
{
    *prev = MACH_PORT_NULL;
    return mach_port_request_notification(ME, name, id, sync, notify, poly, prev);
}

static void reap(pid_t pid)
{
    int st;
    CHECK(waitpid(pid, &st, 0) == pid && WIFEXITED(st) && WEXITSTATUS(st) == 0, "child %d status 0x%x", pid, st);
}

/* one process: argument checks, immediate no-senders, port-destroyed, dead-name, a replaced request */
static void local(void)
{
    mach_port_t q = newport(0), p = newport(0), prev;
    rbuf_t b;
    CHECK(request(p, 999, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_INVALID_VALUE, "unknown msgid");
    CHECK(request(p, MACH_NOTIFY_PORT_DESTROYED, 1, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_INVALID_VALUE, "port-destroyed with sync");
    CHECK(request(MACH_PORT_NULL, MACH_NOTIFY_DEAD_NAME, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_INVALID_ARGUMENT, "null name");
    CHECK(request(p, MACH_NOTIFY_NO_SENDERS, 0, MACH_PORT_DEAD, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_INVALID_CAPABILITY, "dead notify");
    mach_port_t s;
    CHECK(mach_port_allocate(ME, MACH_PORT_RIGHT_DEAD_NAME, &s) == KERN_SUCCESS, "dead name");
    CHECK(request(s, MACH_NOTIFY_NO_SENDERS, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_INVALID_RIGHT, "no-senders without receive");
    CHECK(request(s, MACH_NOTIFY_DEAD_NAME, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_INVALID_ARGUMENT, "dead-name on a dead name");
    nothing_on(q);
    printf("brokerfeat parent: request argument checks as XNU (INVALID_VALUE, INVALID_ARGUMENT, INVALID_CAPABILITY, INVALID_RIGHT)\n");

    /* no send right and sync 0 <= mscount 0: fires at once with mscount 0 */
    CHECK(request(p, MACH_NOTIFY_NO_SENDERS, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS && !prev, "no-senders");
    recv_on(q, &b, MACH_NOTIFY_NO_SENDERS);
    CHECK(b.w.v == 0 && b.s.h.msgh_local_port == q && MACH_MSGH_BITS_LOCAL(b.s.h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND_ONCE, "no-senders message");
    /* a make-send, then the request (sync 1 <= mscount 1), then the last send right goes: fires with mscount 1 */
    CHECK(mach_port_insert_right(ME, p, p, MACH_MSG_TYPE_MAKE_SEND) == KERN_SUCCESS, "make send");
    CHECK(request(p, MACH_NOTIFY_NO_SENDERS, 1, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS && !prev, "no-senders 2");
    nothing_on(q);
    /* replacing it hands back the old request's send-once right; destroying that right sends MACH_NOTIFY_SEND_ONCE to its port */
    CHECK(request(p, MACH_NOTIFY_NO_SENDERS, 1, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS && prev == q, "previous 0x%x", prev);
    CHECK(mach_port_deallocate(ME, prev) == KERN_SUCCESS, "deallocate previous");
    recv_on(q, &b, MACH_NOTIFY_SEND_ONCE);
    CHECK(mach_port_deallocate(ME, p) == KERN_SUCCESS, "deallocate send");
    recv_on(q, &b, MACH_NOTIFY_NO_SENDERS);
    CHECK(b.w.v == 1, "mscount %u", b.w.v);
    printf("brokerfeat parent: no-senders at once and on the last send right (mscount 0, 1); a replaced request's right sends send-once\n");

    /* port-destroyed: the receive right comes back in the notification instead of dying */
    mach_port_t d = newport(0);
    CHECK(request(d, MACH_NOTIFY_PORT_DESTROYED, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS, "port-destroyed");
    CHECK(request(d, MACH_NOTIFY_PORT_DESTROYED, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_FAILURE, "second port-destroyed");
    CHECK(mach_port_mod_refs(ME, d, MACH_PORT_RIGHT_RECEIVE, -1) == KERN_SUCCESS, "destroy receive");
    recv_on(q, &b, MACH_NOTIFY_PORT_DESTROYED);
    CHECK((b.s.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) && b.pd.not_body.msgh_descriptor_count == 1 &&
          b.pd.not_port.disposition == MACH_MSG_TYPE_MOVE_RECEIVE && b.pd.not_port.name, "port-destroyed message");
    mach_port_type_t t = 0;
    CHECK(mach_port_type(ME, b.pd.not_port.name, &t) == KERN_SUCCESS && (t & MACH_PORT_TYPE_RECEIVE), "returned right 0x%x", t);
    CHECK(mach_port_mod_refs(ME, b.pd.not_port.name, MACH_PORT_RIGHT_RECEIVE, -1) == KERN_SUCCESS, "destroy returned");

    /* dead-name: the receive right dies under a send right; the notification adds a user reference to the dead name */
    mach_port_t x = newport(1);
    CHECK(request(x, MACH_NOTIFY_DEAD_NAME, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS, "dead-name");
    CHECK(mach_port_mod_refs(ME, x, MACH_PORT_RIGHT_RECEIVE, -1) == KERN_SUCCESS, "destroy receive x");
    recv_on(q, &b, MACH_NOTIFY_DEAD_NAME);
    CHECK(b.w.v == x, "dead-name for 0x%x, not 0x%x", b.w.v, x);
    CHECK(mach_port_type(ME, x, &t) == KERN_SUCCESS && (t & MACH_PORT_TYPE_DEAD_NAME), "x type 0x%x", t);
    mach_port_urefs_t r = 0;
    CHECK(mach_port_get_refs(ME, x, MACH_PORT_RIGHT_DEAD_NAME, &r) == KERN_SUCCESS && r == 2, "dead name urefs %u", r);
    /* mo-4zvmmv: two ports watch each other, then the program gives back its send rights. The rights of the two requests are the kernel's: the calls
     * drop the send rights, no MACH_NOTIFY_SEND_ONCE comes, and no send-once right shows under either name (ipc_right_dealloc, ipc_right_info) */
    mach_port_t m = newport(1), n = newport(1);
    CHECK(request(m, MACH_NOTIFY_DEAD_NAME, 1, n, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS && !prev, "m watched on n");
    CHECK(request(n, MACH_NOTIFY_DEAD_NAME, 1, m, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS && !prev, "n watched on m");
    CHECK(mach_port_type(ME, m, &t) == KERN_SUCCESS && (t & 0x1f0000) == MACH_PORT_TYPE_SEND_RECEIVE, "watched type 0x%x", t);
    CHECK(mach_port_deallocate(ME, m) == KERN_SUCCESS && mach_port_deallocate(ME, n) == KERN_SUCCESS, "give back the send rights");
    nothing_on(m); nothing_on(n);
    CHECK(mach_port_type(ME, m, &t) == KERN_SUCCESS && (t & 0x1f0000) == MACH_PORT_TYPE_RECEIVE, "type 0x%x after the send right went", t);
    /* a cancelled request hands its right back, and dropping that right is what sends MACH_NOTIFY_SEND_ONCE */
    CHECK(request(m, MACH_NOTIFY_DEAD_NAME, 0, MACH_PORT_NULL, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS && prev, "cancel");
    CHECK(mach_port_deallocate(ME, prev) == KERN_SUCCESS, "deallocate the cancelled request's right");
    recv_on(n, &b, MACH_NOTIFY_SEND_ONCE);
    nothing_on(m);
    printf("brokerfeat parent: a pending request keeps its send-once right when the program gives back the port's send right\n");

    /* send-possible with sync on a dead name is immediate: a dead-name notification and one more reference */
    CHECK(request(x, MACH_NOTIFY_SEND_POSSIBLE, 1, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS && !prev, "send-possible");
    recv_on(q, &b, MACH_NOTIFY_DEAD_NAME);
    CHECK(mach_port_get_refs(ME, x, MACH_PORT_RIGHT_DEAD_NAME, &r) == KERN_SUCCESS && r == 3, "dead name urefs %u", r);
    printf("brokerfeat parent: port-destroyed returns the receive right; dead-name and immediate send-possible add user references\n");
}

static int spawnee(void)
{
    who = "spawnee";
    mach_port_t boot = MACH_PORT_NULL, dbg = MACH_PORT_NULL, *reg = NULL, prev;
    mach_msg_type_number_t nreg = 0;
    CHECK(task_get_special_port(ME, TASK_BOOTSTRAP_PORT, &boot) == KERN_SUCCESS && boot, "bootstrap");
    CHECK(task_get_special_port(ME, TASK_RESOURCE_NOTIFY_PORT, &dbg) == KERN_SUCCESS && dbg, "resource notify port from the spawn port action");
    CHECK(mach_ports_lookup(ME, &reg, &nreg) == KERN_SUCCESS && nreg == 3 && reg[0] && !reg[1] && !reg[2], "registered ports %u", nreg);
    send_simple(dbg, MACH_MSG_TYPE_COPY_SEND, 0, 0, 10, "via the special port");
    send_simple(reg[0], MACH_MSG_TYPE_COPY_SEND, 0, 0, 11, "via the registered port");
    mach_port_t c = newport(0), q = newport(0);
    send_simple(boot, MACH_MSG_TYPE_COPY_SEND, c, MACH_MSG_TYPE_MAKE_SEND, 100, "hello");
    rbuf_t b;
    recv_on(c, &b, 200);
    mach_port_t n = b.p.p[0].name, so = b.p.p[1].name;
    CHECK(b.p.p[0].disposition == MACH_MSG_TYPE_MOVE_SEND && b.p.p[1].disposition == MACH_MSG_TYPE_MOVE_SEND_ONCE, "200 rights");
    /* port-deleted: a dead-name request on a send right whose entry goes away (the same drop is the parent's no-senders) */
    CHECK(request(n, MACH_NOTIFY_DEAD_NAME, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS, "dead-name on n");
    CHECK(mach_port_deallocate(ME, n) == KERN_SUCCESS, "drop the send right");
    recv_on(q, &b, MACH_NOTIFY_PORT_DELETED);
    CHECK(b.w.v == n, "port-deleted for 0x%x", b.w.v);
    CHECK(mach_port_deallocate(ME, so) == KERN_SUCCESS, "drop the send-once right"); /* the parent's send-once notification */
    /* move ordering: two messages queued before the receive right moved and one sent after arrive in order */
    recv_on(c, &b, 300);
    mach_port_t m = b.p.p[0].name;
    CHECK(b.p.p[0].disposition == MACH_MSG_TYPE_MOVE_RECEIVE, "300 right");
    recv_on(m, &b, 301); recv_on(m, &b, 302); recv_on(m, &b, 303);
    /* mo-4zvmmv: a socket and a file of the parent. The open file itself comes over: a socket works, and the offset is the parent's */
    recv_on(c, &b, 350);
    mach_port_t fs = b.p.p[0].name, ff = b.p.p[1].name;
    int sk = fileport_makefd(fs), fd = fileport_makefd(ff);
    CHECK(sk >= 0 && fd >= 0, "fileport_makefd: socket %d, file %d, errno %d", sk, fd, errno);
    CHECK(fcntl(sk, F_GETFD) == FD_CLOEXEC && fcntl(fd, F_GETFD) == FD_CLOEXEC, "a descriptor of a fileport without close-on-exec");
    char d[8] = { 0 };
    CHECK(read(fd, d, 2) == 2 && !memcmp(d, "cd", 2), "read '%s' at the shared offset", d);
    CHECK(read(sk, d, 4) == 4 && !memcmp(d, "ping", 4), "read '%s' from the parent's socket", d);
    CHECK(write(sk, "pong", 4) == 4, "write to the parent's socket");
    close(sk); close(fd);
    CHECK(mach_port_deallocate(ME, fs) == KERN_SUCCESS && mach_port_deallocate(ME, ff) == KERN_SUCCESS, "drop the fileports");
    recv_on(c, &b, 360); /* the parent saw the end of the stream while this process lives */
    printf("brokerfeat spawnee: special and registered ports inherited; port-deleted; 301 302 303 in order on the moved right; fileports\n");
    send_simple(boot, MACH_MSG_TYPE_COPY_SEND, 0, 0, 400, "done");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "spawnee")) return spawnee();
    setvbuf(stdout, NULL, _IONBF, 0);
    local();

    mach_port_t boot = newport(1), dbg = newport(1), reg = newport(1), q = newport(0), s = newport(0), prev;
    CHECK(task_set_special_port(ME, TASK_BOOTSTRAP_PORT, boot) == KERN_SUCCESS, "task_set_special_port");
    CHECK(task_set_special_port(ME, TASK_KERNEL_PORT, boot) == KERN_NO_ACCESS, "kernel port is not settable");
    CHECK(mach_ports_register(ME, &reg, 1) == KERN_SUCCESS, "mach_ports_register");
    mach_port_t *rl = NULL; mach_msg_type_number_t nrl = 0;
    CHECK(mach_ports_lookup(ME, &rl, &nrl) == KERN_SUCCESS && nrl == 3 && rl[0] == reg && !rl[1], "lookup %u", nrl);
    posix_spawnattr_t at;
    posix_spawnattr_init(&at);
    CHECK(posix_spawnattr_setspecialport_np(&at, dbg, TASK_RESOURCE_NOTIFY_PORT) == 0, "setspecialport");
    char *av[] = { argv[0], "spawnee", NULL };
    pid_t pid;
    CHECK(posix_spawn(&pid, argv[0], NULL, &at, av, environ) == 0, "posix_spawn");
    rbuf_t b;
    recv_on(dbg, &b, 10);
    recv_on(reg, &b, 11);
    recv_on(boot, &b, 100);
    mach_port_t c = b.s.h.msgh_remote_port;
    CHECK(MACH_MSGH_BITS_REMOTE(b.s.h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND && c, "reply right");
    printf("brokerfeat parent: the spawnee reached its special (posix_spawnattr_setspecialport_np) and registered ports\n");
    CHECK(request(c, MACH_NOTIFY_DEAD_NAME, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS, "dead-name on c");

    mach_port_t n = newport(0);
    send_ports(c, 200, n, MACH_MSG_TYPE_MAKE_SEND, s, MACH_MSG_TYPE_MAKE_SEND_ONCE);
    CHECK(request(n, MACH_NOTIFY_NO_SENDERS, 0, q, MACH_MSG_TYPE_MAKE_SEND_ONCE, &prev) == KERN_SUCCESS, "no-senders on n");
    recv_on(q, &b, MACH_NOTIFY_NO_SENDERS);
    CHECK(b.w.v == 1, "mscount %u", b.w.v);
    recv_on(s, &b, MACH_NOTIFY_SEND_ONCE);
    printf("brokerfeat parent: no-senders after the other process dropped its send right; send-once notification from it\n");

    mach_port_t m = newport(1);
    send_simple(m, MACH_MSG_TYPE_COPY_SEND, 0, 0, 301, "one");
    send_simple(m, MACH_MSG_TYPE_COPY_SEND, 0, 0, 302, "two");
    send_ports(c, 300, m, MACH_MSG_TYPE_MOVE_RECEIVE, MACH_PORT_NULL, 0);
    send_simple(m, MACH_MSG_TYPE_COPY_SEND, 0, 0, 303, "three");

    int sv[2]; char tn[1024], d[8] = { 0 }; mach_port_t fs, ff;
    snprintf(tn, sizeof tn, "%s/brokerfeat.XXXXXX", getenv("TMPDIR") ? getenv("TMPDIR") : "/tmp");
    int tf = mkstemp(tn);
    CHECK(tf >= 0 && !unlink(tn) && write(tf, "abcdef", 6) == 6 && lseek(tf, 2, SEEK_SET) == 2, "temporary file %s: errno %d", tn, errno);
    CHECK(!socketpair(AF_UNIX, SOCK_STREAM, 0, sv) && write(sv[0], "ping", 4) == 4, "socketpair");
    CHECK(!fileport_makeport(sv[1], &fs) && !fileport_makeport(tf, &ff), "fileport_makeport: errno %d", errno);
    close(sv[1]);
    send_ports(c, 350, fs, MACH_MSG_TYPE_MOVE_SEND, ff, MACH_MSG_TYPE_COPY_SEND);
    CHECK(mach_port_deallocate(ME, ff) == KERN_SUCCESS, "drop the file's port");
    CHECK(read(sv[0], d, 4) == 4 && !memcmp(d, "pong", 4), "read '%s' from the spawnee", d);
    CHECK(read(tf, d, 2) == 2 && !memcmp(d, "ef", 2), "read '%s' behind the spawnee's two bytes", d);
    struct pollfd pf = { sv[0], POLLIN, 0 };
    CHECK(poll(&pf, 1, 20000) == 1 && read(sv[0], d, 1) == 0, "no end of the stream after the last right to its other end went");
    close(sv[0]); close(tf);
    send_simple(c, MACH_MSG_TYPE_COPY_SEND, 0, 0, 360, "end seen");
    printf("brokerfeat parent: the spawnee used a socket and a file of this process through fileports; the socket closed with the last right\n");
    recv_on(boot, &b, 400);
    reap(pid);
    recv_on(q, &b, MACH_NOTIFY_DEAD_NAME);
    CHECK(b.w.v == c, "dead-name for 0x%x, not 0x%x", b.w.v, c);
    printf("brokerfeat parent: dead-name notification after the spawnee exited\n");

    /* fork: a new task with a new name space that inherits the bootstrap port. libSystem's fork() itself calls
     * mach_ports_register(mach_task_self(), NULL, 0) in the parent first (seen in the dxrun trace as _kernelrpc_mach_ports_register3
     * with three null ports right before fork(2)), so neither task has registered ports afterwards. */
    pid_t f = fork();
    CHECK(f >= 0, "fork");
    if (f == 0) {
        who = "fork child";
        mach_port_t fb = MACH_PORT_NULL, *fr = NULL; mach_msg_type_number_t nfr = 0;
        mach_port_type_t t = 0;
        if (mach_port_type(ME, n, &t) != KERN_INVALID_NAME) { fprintf(stderr, "brokerfeat fork child: FAIL parent name 0x%x present\n", n); _exit(1); }
        if (task_get_special_port(ME, TASK_BOOTSTRAP_PORT, &fb) || !fb) { fprintf(stderr, "brokerfeat fork child: FAIL bootstrap\n"); _exit(1); }
        if (mach_ports_lookup(ME, &fr, &nfr) || nfr != 3 || fr[0]) { fprintf(stderr, "brokerfeat fork child: FAIL registered ports after fork\n"); _exit(1); }
        send_simple(fb, MACH_MSG_TYPE_COPY_SEND, 0, 0, 500, "from the fork child");
        _exit(0);
    }
    recv_on(boot, &b, 500);
    reap(f);
    CHECK(mach_ports_lookup(ME, &rl, &nrl) == KERN_SUCCESS && nrl == 3 && !rl[0], "registered ports after fork");
    printf("brokerfeat parent: the fork child has a new name space with the bootstrap port; fork() cleared the registered ports\nbrokerfeat: ok\n");
    return 0;
}
