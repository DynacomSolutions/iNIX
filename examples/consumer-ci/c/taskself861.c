/* 10.INIX-861: a task's own port crosses to another process of the simulator device. This process (the receiver) sets a receive right of
 * its own as the bootstrap port and spawns itself as the sender (`taskself861 --sender`), which inherits it and sends mach_task_self()
 * (COPY_SEND) with its pid. The receiver must get a send right whose pid_for_task is the sender's pid (the spawn's pid), and the sender
 * waits for its answer so that it is still alive then. On the Mac it is (xctest-oracle run in docs/research/artifacts/inix-861). Under
 * dxrun without task tokens the right left the sender as MACH_PORT_NULL ("cannot leave the process"): R3 58m/run 63, every client
 * CAContext create reached backboardd with no task port. sim-launch and simctl boot start a device with DXRUN_TASKTOKENS=1 for that.
 * Prints "taskself861 ok: ..." and exits 0, or "taskself861 FAILED: ..." and exits 1. */
#include <mach/mach.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
#include <sys/wait.h>

extern char **environ;
typedef struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t port; int pid; } selfmsg_t;
typedef union { selfmsg_t s; mach_msg_header_t h; char raw[512]; } selfbuf_t;

static int sender(void)
{
    mach_port_t boot = MACH_PORT_NULL, reply = MACH_PORT_NULL;
    if (task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &boot) || !boot
        || mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &reply)) return 2;
    selfmsg_t m; memset(&m, 0, sizeof m);
    m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE) | MACH_MSGH_BITS_COMPLEX;
    m.h.msgh_size = sizeof m; m.h.msgh_remote_port = boot; m.h.msgh_local_port = reply; m.h.msgh_id = 8610;
    m.b.msgh_descriptor_count = 1;
    m.port.name = mach_task_self(); m.port.disposition = MACH_MSG_TYPE_COPY_SEND; m.port.type = MACH_MSG_PORT_DESCRIPTOR;
    m.pid = getpid();
    selfbuf_t r;
    if (mach_msg(&m.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof m, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL)) return 3;
    if (mach_msg(&r.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof r, reply, 120000, MACH_PORT_NULL) || r.h.msgh_id != 8611) return 4;
    return 0;
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "--sender")) return sender();
    setvbuf(stdout, NULL, _IONBF, 0);
    mach_port_t saved = MACH_PORT_NULL, boot = MACH_PORT_NULL;
    task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &saved);
    if (mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &boot)
        || mach_port_insert_right(mach_task_self(), boot, boot, MACH_MSG_TYPE_MAKE_SEND)) { puts("taskself861 FAILED: no port"); return 1; }
    task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, boot);
    char *av[] = { argv[0], "--sender", NULL };
    pid_t a = -1;
    int sp = posix_spawn(&a, argv[0], NULL, NULL, av, environ);
    task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, saved);
    if (sp) { printf("taskself861 FAILED: posix_spawn %d\n", sp); return 1; }
    selfbuf_t r; int p = -1, spid = -1, ok = 0; mach_port_t nm = MACH_PORT_NULL; mach_port_type_t t = 0;
    kern_return_t kr = mach_msg(&r.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof r, boot, 120000, MACH_PORT_NULL), kt = -1, kp = -1;
    if (kr == KERN_SUCCESS && r.h.msgh_id == 8610 && (r.h.msgh_bits & MACH_MSGH_BITS_COMPLEX)) {
        nm = r.s.port.name; spid = r.s.pid;
        if (MACH_PORT_VALID(nm)) { kt = mach_port_type(mach_task_self(), nm, &t); kp = pid_for_task(nm, &p); }
        ok = MACH_PORT_VALID(nm) && kt == KERN_SUCCESS && (t & MACH_PORT_TYPE_SEND) && kp == KERN_SUCCESS && p == a && spid == a;
        if (MACH_PORT_VALID(nm)) mach_port_deallocate(mach_task_self(), nm);
        mach_msg_header_t ack = { 0 };
        ack.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_MOVE_SEND_ONCE, 0); ack.msgh_size = sizeof ack;
        ack.msgh_remote_port = r.h.msgh_remote_port; ack.msgh_id = 8611;
        mach_msg(&ack, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof ack, 0, MACH_PORT_NULL, 10000, MACH_PORT_NULL);
    } else kill(a, SIGTERM);
    int st = 0; pid_t w = waitpid(a, &st, 0);
    ok = ok && w == a && WIFEXITED(st) && WEXITSTATUS(st) == 0;
    printf("taskself861 %s: receive kr 0x%x, name %s, type kr 0x%x send %d, pid_for_task kr 0x%x pid %s, sender exit %d\n",
           ok ? "ok" : "FAILED", kr, MACH_PORT_VALID(nm) ? "valid" : nm ? "dead" : "null", kt, (t & MACH_PORT_TYPE_SEND) != 0, kp,
           p == a ? "is the sender's" : "is not the sender's", WIFEXITED(st) ? WEXITSTATUS(st) : -1);
    return ok ? 0 : 1;
}
