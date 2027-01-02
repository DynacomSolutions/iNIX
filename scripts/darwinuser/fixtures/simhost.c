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

#define MAX_SIM_RENDEZVOUS 32
static struct { unsigned pid; mach_port_t port; } rdv[MAX_SIM_RENDEZVOUS];

static void rdv_drop(pid_t pid)
{
    if (pid <= 0) return;
    unsigned upid = (unsigned)pid;
    for (int i = 0; i < MAX_SIM_RENDEZVOUS; i++) {
        if (rdv[i].pid == upid) {
            if (rdv[i].port != MACH_PORT_NULL)
                mach_port_mod_refs(mach_task_self(), rdv[i].port, MACH_PORT_RIGHT_RECEIVE, -1);
            rdv[i].pid = 0;
            rdv[i].port = MACH_PORT_NULL;
        }
    }
}

static kern_return_t rdv_store(unsigned pid, mach_port_t port)
{
    if (!pid || port == MACH_PORT_NULL) return KERN_INVALID_ARGUMENT;
    int free_slot = -1;
    for (int i = 0; i < MAX_SIM_RENDEZVOUS; i++) {
        if (rdv[i].pid == pid) {
            if (rdv[i].port != MACH_PORT_NULL && rdv[i].port != port)
                mach_port_mod_refs(mach_task_self(), rdv[i].port, MACH_PORT_RIGHT_RECEIVE, -1);
            rdv[i].port = port;
            return KERN_SUCCESS;
        }
        if (!rdv[i].pid && free_slot < 0) free_slot = i;
    }
    if (free_slot < 0) return KERN_RESOURCE_SHORTAGE;
    rdv[free_slot].pid = pid;
    rdv[free_slot].port = port;
    return KERN_SUCCESS;
}

static mach_port_t rdv_take(unsigned pid)
{
    if (!pid) return MACH_PORT_NULL;
    for (int i = 0; i < MAX_SIM_RENDEZVOUS; i++) {
        if (rdv[i].pid == pid) {
            mach_port_t p = rdv[i].port;
            rdv[i].pid = 0;
            rdv[i].port = MACH_PORT_NULL;
            return p;
        }
    }
    return MACH_PORT_NULL;
}

static unsigned audit_pid_from_msg(const mach_msg_header_t *h, size_t cap)
{
    if (!h || h->msgh_size < sizeof *h || h->msgh_size > cap) return 0;
    size_t aligned = ((size_t)h->msgh_size + 3u) & ~(size_t)3u;
    if (aligned > cap || sizeof(mach_msg_audit_trailer_t) > cap - aligned) return 0;
    const mach_msg_audit_trailer_t *at = (const mach_msg_audit_trailer_t *)((const unsigned char *)h + aligned);
    if (at->msgh_trailer_type != MACH_MSG_TRAILER_FORMAT_0) return 0;
    if (at->msgh_trailer_size < sizeof(mach_msg_audit_trailer_t)) return 0;
    return at->msgh_audit.val[5];
}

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
static kern_return_t reply_rc(mach_port_t reply, mach_msg_bits_t rd, int reply_id, kern_return_t rc)
{
    struct { mach_msg_header_t h; NDR_record_t ndr; kern_return_t rc; } m;
    memset(&m, 0, sizeof m);
    m.h.msgh_bits = MACH_MSGH_BITS(rd, 0);
    m.h.msgh_size = sizeof m; m.h.msgh_remote_port = reply; m.h.msgh_id = reply_id;
    m.ndr = NDR_record; m.rc = rc;
    return mach_msg(&m.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
}

/* bootstrap subsystem ids (base 400): check_in2 = 0x1f4+? discovered empirically; see the trace. */
static void serve_one(void)
{
    big_t b; memset(&b, 0, sizeof b);
    kern_return_t kr = mach_msg(&b.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT |
                                MACH_RCV_TRAILER_TYPE(MACH_MSG_TRAILER_FORMAT_0) |
                                MACH_RCV_TRAILER_ELEMENTS(MACH_RCV_TRAILER_AUDIT),
                                0, sizeof b, g_boot, 20000, MACH_PORT_NULL);
    if (kr) { if (kr != MACH_RCV_TIMED_OUT) fprintf(stderr, "simhost: recv 0x%x\n", kr); return; }
    int id = b.h.msgh_id, cx = (b.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) != 0;
    unsigned rpid = audit_pid_from_msg(&b.h, sizeof b);
    mach_port_t reply = b.h.msgh_remote_port;
    mach_msg_bits_t rd = MACH_MSGH_BITS_REMOTE(b.h.msgh_bits);
    mach_msg_type_name_t rdisp = (rd == MACH_MSG_TYPE_MOVE_SEND_ONCE || rd == 18) ? MACH_MSG_TYPE_MOVE_SEND_ONCE : MACH_MSG_TYPE_MOVE_SEND;
    int valid_reply = (reply != MACH_PORT_NULL) && (rd == MACH_MSG_TYPE_MOVE_SEND_ONCE || rd == MACH_MSG_TYPE_MOVE_SEND);
    /* our register/look-up fixtures (simsvc) put the name at the start of the message body: after the port descriptor
     * for a complex register, or right after the header for a simple look-up */
    char nm[128]; memset(nm, 0, sizeof nm);
    if (cx) strncpy(nm, b.data, 127); else strncpy(nm, (char *)&b.b, 127);
    fprintf(stderr, "simhost: MIG id 0x%x size %u complex %d pid %u name \"%.60s\"\n", id, b.h.msgh_size, cx, rpid, nm);

    switch (id) {
    case 0x7201: /* simsvc register: store the send right carried in the message under NAME */
        if (cx && b.b.msgh_descriptor_count >= 1) { reg_add(nm, b.d.name); fprintf(stderr, "simhost: registered \"%s\" -> 0x%x\n", nm, b.d.name); }
        break; /* register has no reply port */
    case 0x7202: { /* simsvc look-up: reply with a send right to the registered port, or none */
        mach_port_t sp = reg_find(nm);
        fprintf(stderr, "simhost: look up \"%s\" -> 0x%x\n", nm, sp);
        if (sp) { /* a bare header+body+port descriptor reply (40 bytes), no trailing NDR/return code */
            struct { mach_msg_header_t h; mach_msg_body_t bd; mach_msg_port_descriptor_t d; } m;
            _Static_assert(sizeof m == 40, "lookup reply must be 40 bytes");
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
    case 707: { /* mo-9mom7r: launchd_sim_trampoline host rendezvous deposit (id 0x2c3 -> reply 0x327) */
        size_t need = sizeof(mach_msg_header_t) + sizeof(mach_msg_body_t) + sizeof(mach_msg_port_descriptor_t);
        if (!cx || b.h.msgh_size < need || b.b.msgh_descriptor_count != 1 ||
            b.d.type != MACH_MSG_PORT_DESCRIPTOR || b.d.disposition != MACH_MSG_TYPE_PORT_RECEIVE ||
            b.d.name == MACH_PORT_NULL || !rpid) {
            if (valid_reply && reply_rc(reply, rdisp, id + 100, MIG_BAD_ARGUMENTS) == KERN_SUCCESS)
                b.h.msgh_remote_port = MACH_PORT_NULL;
            mach_msg_destroy(&b.h);
            break;
        }
        mach_port_t port = b.d.name;
        kern_return_t rc = rdv_store(rpid, port);
        if (rc == KERN_SUCCESS) b.d.name = MACH_PORT_NULL;
        if (valid_reply && reply_rc(reply, rdisp, id + 100, rc) == KERN_SUCCESS)
            b.h.msgh_remote_port = MACH_PORT_NULL;
        mach_msg_destroy(&b.h);
        fprintf(stderr, "simhost: trampoline rendezvous 0x2c3 pid %u -> rc %d port 0x%x\n", rpid, rc, port);
        break;
    }
    case 708: { /* launchd_sim's own service-port check-in (CoreSimulator sim-launchd subsystem, id 0x2c4 -> reply 0x328) */
        if (cx || b.h.msgh_size != sizeof(mach_msg_header_t)) {
            if (valid_reply && reply_rc(reply, rdisp, id + 100, MIG_BAD_ARGUMENTS) == KERN_SUCCESS)
                b.h.msgh_remote_port = MACH_PORT_NULL;
            mach_msg_destroy(&b.h);
            break;
        }
        if (!valid_reply) { mach_msg_destroy(&b.h); break; }
        mach_port_t sp = rdv_take(rpid);
        if (sp == MACH_PORT_NULL) {
            kern_return_t akr = mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &sp);
            if (akr != KERN_SUCCESS || sp == MACH_PORT_NULL) {
                if (reply_rc(reply, rdisp, id + 100, akr ? akr : KERN_RESOURCE_SHORTAGE) == KERN_SUCCESS)
                    b.h.msgh_remote_port = MACH_PORT_NULL;
                mach_msg_destroy(&b.h);
                break;
            }
        }
        struct { mach_msg_header_t h; mach_msg_body_t bd; mach_msg_port_descriptor_t d; } m;
        _Static_assert(sizeof m == 40, "0x2c4 reply must be 40 bytes");
        memset(&m, 0, sizeof m); /* header(24)+body(4)+port descriptor(12) = 40 (0x28), id 0x328, one MOVE_RECEIVE */
        m.h.msgh_bits = MACH_MSGH_BITS(rdisp, 0) | MACH_MSGH_BITS_COMPLEX;
        m.h.msgh_size = sizeof m; m.h.msgh_remote_port = reply; m.h.msgh_id = id + 100;
        m.bd.msgh_descriptor_count = 1;
        m.d.name = sp; m.d.disposition = MACH_MSG_TYPE_MOVE_RECEIVE; m.d.type = MACH_MSG_PORT_DESCRIPTOR;
        kr = mach_msg(&m.h, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
        if (kr == KERN_SUCCESS) b.h.msgh_remote_port = MACH_PORT_NULL;
        else mach_port_mod_refs(mach_task_self(), sp, MACH_PORT_RIGHT_RECEIVE, -1);
        mach_msg_destroy(&b.h);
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
            fprintf(stderr, "simhost: pid %d exited status 0x%x\n", pids[i], st); rdv_drop(pids[i]); pids[i] = -1; alive--; } }
    }
    printf("simhost: done (%d children)\n", np);
    return 0;
}
