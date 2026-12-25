/* 10.INIX-660: a minimal host bootstrap server for simulator processes under dxrun + machbroker.
 * It owns the bootstrap port, registers it as TASK_BOOTSTRAP_PORT so the simulator children it spawns inherit it,
 * and serves the bootstrap check-in / look-up / register MIG so a simulator service can check in a name and a
 * client can look it up. Built for arm64-apple-ios-simulator and run under scripts/darwinuser/simrun.sh so it
 * already has DYLD_ROOT_PATH and the SIMULATOR_* environment; children inherit that environment.
 *   simhost PROG ARG... [-- PROG ARG...]   spawn each "--"-separated program, serve until all exit */
#include <mach/mach.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

static mach_port_t g_boot;

#define MAXSVC 32
static struct { char name[128]; mach_port_t port; } reg[MAXSVC];
static int nreg;
static mach_port_t reg_find(const char *n){ for(int i=0;i<nreg;i++) if(!strcmp(reg[i].name,n)) return reg[i].port; return 0; }
static void reg_add(const char *n, mach_port_t p){ for(int i=0;i<nreg;i++) if(!strcmp(reg[i].name,n)){reg[i].port=p;return;} if(nreg<MAXSVC){strncpy(reg[nreg].name,n,127);reg[nreg].port=p;nreg++;} }

static pid_t spawn_child(char **av)
{
    pid_t pid;
    int e = posix_spawn(&pid, av[0], NULL, NULL, av, environ);
    if (e) { fprintf(stderr, "simhost: posix_spawn %s: %d\n", av[0], e); return -1; }
    fprintf(stderr, "simhost: spawned %s pid %d\n", av[0], pid);
    return pid;
}

typedef struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t d; char data[2048]; } big_t;

static void reply_port(mach_port_t reply, mach_msg_bits_t rd, int reply_id, mach_port_t name, mach_msg_type_name_t disp)
{
    struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t d; NDR_record_t ndr; kern_return_t rc; } m;
    memset(&m, 0, sizeof m);
    m.h.msgh_bits = MACH_MSGH_BITS(rd, 0) | MACH_MSGH_BITS_COMPLEX;
    m.h.msgh_size = sizeof m; m.h.msgh_remote_port = reply; m.h.msgh_id = reply_id;
    m.b.msgh_descriptor_count = 1;
    m.d.name = name; m.d.disposition = disp; m.d.type = MACH_MSG_PORT_DESCRIPTOR;
    m.ndr = NDR_record; m.rc = KERN_SUCCESS;
    kern_return_t kr = mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
    if (kr) fprintf(stderr, "simhost: reply_port id %d: 0x%x\n", reply_id, kr);
}
static void reply_rc(mach_port_t reply, mach_msg_bits_t rd, int reply_id, kern_return_t rc)
{
    struct { mach_msg_header_t h; NDR_record_t ndr; kern_return_t rc; } m;
    memset(&m, 0, sizeof m);
    m.h.msgh_bits = MACH_MSGH_BITS(rd, 0);
    m.h.msgh_size = sizeof m; m.h.msgh_remote_port = reply; m.h.msgh_id = reply_id;
    m.ndr = NDR_record; m.rc = rc;
    mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
}

/* bootstrap subsystem ids (base 400): check_in2 = 0x1f4+? discovered empirically; see the trace. */
static void serve_one(void)
{
    big_t b; memset(&b, 0, sizeof b);
    kern_return_t kr = mach_msg(&b.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof b, g_boot, 20000, MACH_PORT_NULL);
    if (kr) { if (kr != MACH_RCV_TIMED_OUT) fprintf(stderr, "simhost: recv 0x%x\n", kr); return; }
    int id = b.h.msgh_id, cx = (b.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) != 0;
    mach_port_t reply = b.h.msgh_remote_port;
    mach_msg_bits_t rd = MACH_MSGH_BITS_REMOTE(b.h.msgh_bits);
    mach_msg_type_name_t rdisp = (rd == MACH_MSG_TYPE_MOVE_SEND_ONCE || rd == 18) ? MACH_MSG_TYPE_MOVE_SEND_ONCE : MACH_MSG_TYPE_MOVE_SEND;
    /* our register/look-up fixtures (simsvc) put the name at the start of the message body: after the port descriptor
     * for a complex register, or right after the header for a simple look-up */
    char nm[128]; memset(nm, 0, sizeof nm);
    if (cx) strncpy(nm, b.data, 127); else strncpy(nm, (char *)&b.b, 127);
    fprintf(stderr, "simhost: MIG id 0x%x size %u complex %d name \"%.60s\"\n", id, b.h.msgh_size, cx, nm);

    switch (id) {
    case 0x7201: /* simsvc register: store the send right carried in the message under NAME */
        if (cx && b.b.msgh_descriptor_count >= 1) { reg_add(nm, b.d.name); fprintf(stderr, "simhost: registered \"%s\" -> 0x%x\n", nm, b.d.name); }
        break; /* register has no reply port */
    case 0x7202: { /* simsvc look-up: reply with a send right to the registered port, or none */
        mach_port_t sp = reg_find(nm);
        fprintf(stderr, "simhost: look up \"%s\" -> 0x%x\n", nm, sp);
        if (sp) { /* a bare header+body+port descriptor reply (40 bytes), no trailing NDR/return code */
            struct __attribute__((packed)) { mach_msg_header_t h; mach_msg_body_t bd; mach_msg_port_descriptor_t d; } m;
            memset(&m, 0, sizeof m);
            m.h.msgh_bits = MACH_MSGH_BITS(rdisp, 0) | MACH_MSGH_BITS_COMPLEX;
            m.h.msgh_size = sizeof m; m.h.msgh_remote_port = reply; m.h.msgh_id = id + 1;
            m.bd.msgh_descriptor_count = 1;
            m.d.name = sp; m.d.disposition = MACH_MSG_TYPE_COPY_SEND; m.d.type = MACH_MSG_PORT_DESCRIPTOR;
            kr = mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
            if (kr) fprintf(stderr, "simhost: lookup reply 0x%x\n", kr);
        } else reply_rc(reply, rdisp, id + 1, 1102 /* not found */);
        break;
    }
    case 708: { /* launchd_sim's own service-port check-in (CoreSimulator sim-launchd subsystem, id 0x2c4) */
        mach_port_t sp = MACH_PORT_NULL;
        mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &sp);
        struct __attribute__((packed)) { mach_msg_header_t h; mach_msg_body_t bd; mach_msg_port_descriptor_t d; } m;
        memset(&m, 0, sizeof m); /* header(24)+body(4)+port descriptor(12) = 40 (0x28), id 0x328, one MOVE_RECEIVE */
        m.h.msgh_bits = MACH_MSGH_BITS(rdisp, 0) | MACH_MSGH_BITS_COMPLEX;
        m.h.msgh_size = sizeof m; m.h.msgh_remote_port = reply; m.h.msgh_id = id + 100;
        m.bd.msgh_descriptor_count = 1;
        m.d.name = sp; m.d.disposition = MACH_MSG_TYPE_MOVE_RECEIVE; m.d.type = MACH_MSG_PORT_DESCRIPTOR;
        kr = mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
        fprintf(stderr, "simhost: launchd_sim check-in -> service port, reply 0x%x size %zu\n", kr, sizeof m);
        break;
    }
    case 402: case 502: { /* bootstrap_check_in: give the service a fresh receive right for NAME */
        mach_port_t sp = reg_find(nm);
        if (!sp) { mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &sp);
                   mach_port_insert_right(mach_task_self(), sp, sp, MACH_MSG_TYPE_MAKE_SEND); reg_add(nm, sp); }
        reply_port(reply, rdisp, id + 100, sp, MACH_MSG_TYPE_MAKE_SEND); /* a send right the service listens on; it holds the receive in us */
        break;
    }
    case 404: case 504: { /* bootstrap_look_up: a send right to the registered port */
        mach_port_t sp = reg_find(nm);
        if (sp) reply_port(reply, rdisp, id + 100, sp, MACH_MSG_TYPE_MAKE_SEND);
        else reply_rc(reply, rdisp, id + 100, 1102 /* BOOTSTRAP_UNKNOWN_SERVICE */);
        break;
    }
    case 403: case 503: { /* bootstrap_register: store the send right carried in the message */
        if (cx && b.b.msgh_descriptor_count >= 1) reg_add(nm, b.d.name);
        reply_rc(reply, rdisp, id + 100, KERN_SUCCESS);
        break;
    }
    default:
        reply_rc(reply, rdisp, id + 100, KERN_SUCCESS);
        break;
    }
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0); setvbuf(stderr, NULL, _IONBF, 0);
    g_boot = MACH_PORT_NULL;
    mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &g_boot);
    mach_port_insert_right(mach_task_self(), g_boot, g_boot, MACH_MSG_TYPE_MAKE_SEND);
    kern_return_t kr = task_set_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, g_boot);
    if (kr) { fprintf(stderr, "simhost: task_set_special_port 0x%x\n", kr); return 1; }
    printf("simhost: bootstrap port 0x%x\n", g_boot);

    pid_t pids[8]; int np = 0; char *av[32]; int ac = 0;
    for (int i = 1; i <= argc; i++) {
        if (i == argc || !strcmp(argv[i], "--")) { if (ac) { av[ac]=NULL; pid_t p=spawn_child(av); if(p>0)pids[np++]=p; ac=0; } }
        else if (ac < 31) av[ac++] = argv[i];
    }
    int alive = np, spins = 0;
    while (alive > 0 && spins < 600) {
        serve_one(); spins++;
        for (int i = 0; i < np; i++) if (pids[i] > 0) { int st; if (waitpid(pids[i], &st, WNOHANG) == pids[i]) {
            fprintf(stderr, "simhost: pid %d exited status 0x%x\n", pids[i], st); pids[i] = -1; alive--; } }
    }
    printf("simhost: done (%d children)\n", np);
    return 0;
}
