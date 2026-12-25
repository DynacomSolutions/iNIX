/* 10.INIX-622: Mach IPC between Darwin processes under dxrun and machbroker. Build for arm64-apple-macos with the macOS SDK.
 *   ipcpair            parent: owns the bootstrap port, spawns `ipcpair child`
 *   ipcpair child      gets the bootstrap port, spawns `ipcpair grandchild`, then talks to the parent
 *   ipcpair grandchild inherits the bootstrap port through the child and sends one message
 * Checked: bootstrap inheritance over two spawns, a port right and 100000 bytes of out-of-line memory in one message, a send-once reply,
 * a receive right moved to another process (and a message to it routed there), and a dead name once the child exits.
 * Prints "ipcpair: ok" and exits 0 when everything holds. */
#include <mach/mach.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
#define OOLSZ 100000
#define CHECK(c, ...) do { if (!(c)) { fprintf(stderr, "ipcpair %s: FAIL ", who); fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); exit(1); } } while (0)
static const char *who = "parent";

typedef struct { mach_msg_header_t h; char text[64]; } simple_t;
typedef struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t port; mach_msg_ool_descriptor_t ool; char text[64]; } complex_t;
typedef struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t port; char text[64]; } portmsg_t;
typedef union { simple_t s; complex_t c; portmsg_t p; char raw[1024]; } rbuf_t;

static mach_port_t newport(void)
{
    mach_port_t p;
    CHECK(mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &p) == KERN_SUCCESS, "allocate");
    CHECK(mach_port_insert_right(mach_task_self(), p, p, MACH_MSG_TYPE_MAKE_SEND) == KERN_SUCCESS, "insert_right");
    return p;
}

static void recv_on(mach_port_t p, rbuf_t *b, int id)
{
    kern_return_t kr = mach_msg(&b->s.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof *b, p, 60000, MACH_PORT_NULL);
    CHECK(kr == KERN_SUCCESS, "receive id %d on 0x%x: 0x%x", id, p, kr);
    CHECK(b->s.h.msgh_id == id, "expected id %d, got %d", id, b->s.h.msgh_id);
}

static void send_simple(mach_port_t to, mach_msg_type_name_t disp, int id, const char *text)
{
    simple_t m = { 0 };
    m.h.msgh_bits = MACH_MSGH_BITS(disp, 0); m.h.msgh_size = sizeof m; m.h.msgh_remote_port = to; m.h.msgh_id = id;
    strncpy(m.text, text, sizeof m.text - 1);
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    CHECK(kr == KERN_SUCCESS, "send id %d: 0x%x", id, kr);
}

static pid_t spawn(const char *self, const char *role)
{
    char *av[] = { (char *)self, (char *)role, NULL };
    pid_t pid;
    int e = posix_spawn(&pid, self, NULL, NULL, av, environ);
    CHECK(e == 0, "posix_spawn %s: %d", role, e);
    return pid;
}

static void reap(pid_t pid)
{
    int st;
    CHECK(waitpid(pid, &st, 0) == pid && WIFEXITED(st) && WEXITSTATUS(st) == 0, "child %d status 0x%x", pid, st);
}

static mach_port_t bootstrap(void)
{
    mach_port_t b = MACH_PORT_NULL;
    CHECK(task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &b) == KERN_SUCCESS && b, "no bootstrap port");
    return b;
}

static int grandchild(void)
{
    who = "grandchild";
    send_simple(bootstrap(), MACH_MSG_TYPE_COPY_SEND, 4000, "from the grandchild");
    return 0;
}

static int child(const char *self)
{
    who = "child";
    mach_port_t boot = bootstrap();
    reap(spawn(self, "grandchild"));
    mach_port_t mine = newport(), reply = newport();
    char *ool = malloc(OOLSZ);
    for (int i = 0; i < OOLSZ; i++) ool[i] = (char)(i * 7 + 3);
    complex_t m = { 0 };
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE) | MACH_MSGH_BITS_COMPLEX;
    m.h.msgh_size = sizeof m; m.h.msgh_remote_port = boot; m.h.msgh_local_port = reply; m.h.msgh_id = 1000;
    m.b.msgh_descriptor_count = 2;
    m.port.name = mine; m.port.disposition = MACH_MSG_TYPE_MAKE_SEND; m.port.type = MACH_MSG_PORT_DESCRIPTOR;
    m.ool.address = ool; m.ool.size = OOLSZ; m.ool.deallocate = 0; m.ool.copy = MACH_MSG_VIRTUAL_COPY; m.ool.type = MACH_MSG_OOL_DESCRIPTOR;
    strcpy(m.text, "ping");
    CHECK(mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL) == KERN_SUCCESS, "send 1000");
    rbuf_t b;
    recv_on(reply, &b, 1100);
    CHECK(!strcmp(b.s.text, "pong"), "reply text %s", b.s.text);
    recv_on(mine, &b, 2000);
    CHECK((b.p.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) && b.p.port.disposition == MACH_MSG_TYPE_MOVE_RECEIVE, "no receive right in 2000");
    mach_port_t moved = b.p.port.name;
    mach_port_type_t t;
    CHECK(mach_port_type(mach_task_self(), moved, &t) == KERN_SUCCESS && (t & MACH_PORT_TYPE_RECEIVE), "moved right type 0x%x", t);
    recv_on(moved, &b, 3000);
    printf("ipcpair child: got 1100 \"%s\" and 3000 \"%s\" on the moved receive right\n", "pong", b.s.text);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "child")) return child(argv[0]);
    if (argc > 1 && !strcmp(argv[1], "grandchild")) return grandchild();
    setvbuf(stdout, NULL, _IONBF, 0);
    mach_port_t boot = newport();
    CHECK(task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, boot) == KERN_SUCCESS, "task_set_special_port");
    pid_t pid = spawn(argv[0], "child");
    rbuf_t b;
    recv_on(boot, &b, 4000);
    printf("ipcpair parent: 4000 \"%s\"\n", b.s.text);
    recv_on(boot, &b, 1000);
    complex_t *c = &b.c;
    CHECK(c->h.msgh_bits & MACH_MSGH_BITS_COMPLEX, "1000 not complex");
    CHECK(c->b.msgh_descriptor_count == 2 && c->port.disposition == MACH_MSG_TYPE_MOVE_SEND && c->port.name, "port descriptor");
    CHECK(c->ool.size == OOLSZ && c->ool.address, "ool descriptor size %u", c->ool.size);
    const char *o = c->ool.address;
    for (int i = 0; i < OOLSZ; i++) CHECK(o[i] == (char)(i * 7 + 3), "ool byte %d", i);
    CHECK(MACH_MSGH_BITS_REMOTE(c->h.msgh_bits) == MACH_MSG_TYPE_MOVE_SEND_ONCE && c->h.msgh_remote_port, "reply right");
    mach_port_t theirs = c->port.name, reply = c->h.msgh_remote_port;
    printf("ipcpair parent: 1000 \"%s\" with a send right and %d out-of-line bytes intact\n", c->text, OOLSZ);
    send_simple(reply, MACH_MSG_TYPE_MOVE_SEND_ONCE, 1100, "pong");
    mach_port_type_t t = 0;
    CHECK(mach_port_type(mach_task_self(), reply, &t) != KERN_SUCCESS || !(t & MACH_PORT_TYPE_SEND_ONCE), "send-once right not used up");
    mach_port_t q = newport();
    portmsg_t pm = { 0 };
    pm.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0) | MACH_MSGH_BITS_COMPLEX; pm.h.msgh_size = sizeof pm;
    pm.h.msgh_remote_port = theirs; pm.h.msgh_id = 2000; pm.b.msgh_descriptor_count = 1;
    pm.port.name = q; pm.port.disposition = MACH_MSG_TYPE_MOVE_RECEIVE; pm.port.type = MACH_MSG_PORT_DESCRIPTOR;
    CHECK(mach_msg(&pm.h, MACH_SEND_MSG, sizeof pm, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL) == KERN_SUCCESS, "send 2000");
    CHECK(mach_port_type(mach_task_self(), q, &t) == KERN_SUCCESS && !(t & MACH_PORT_TYPE_RECEIVE) && (t & MACH_PORT_TYPE_SEND), "after the move 0x%x", t);
    send_simple(q, MACH_MSG_TYPE_COPY_SEND, 3000, "via the moved receive right");
    reap(pid);
    kern_return_t kr = KERN_SUCCESS;
    for (int i = 0; i < 100 && kr == KERN_SUCCESS; i++) {
        simple_t m = { 0 };
        m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0); m.h.msgh_size = sizeof m; m.h.msgh_remote_port = theirs; m.h.msgh_id = 5000;
        kr = mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
        if (kr == KERN_SUCCESS) usleep(50000);
    }
    CHECK(kr == MACH_SEND_INVALID_DEST, "send to the exited child's port: 0x%x", kr);
    for (int i = 0; i < 100; i++) { /* the broker's dead-name note arrives on its own connection */
        if (mach_port_type(mach_task_self(), theirs, &t) == KERN_SUCCESS && (t & MACH_PORT_TYPE_DEAD_NAME)) break;
        usleep(50000);
    }
    CHECK(t & MACH_PORT_TYPE_DEAD_NAME, "not a dead name: 0x%x", t);
    printf("ipcpair parent: the exited child's port is a dead name (MACH_SEND_INVALID_DEST)\nipcpair: ok\n");
    return 0;
}
