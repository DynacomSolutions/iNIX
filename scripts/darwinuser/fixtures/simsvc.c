/* 10.INIX-660: a simulator (iOS) service and client that check a name in and look it up through their bootstrap port
 * under dxrun + machbroker. Apple's libxpc bootstrap_check_in is gated on a launchd_sim XPC domain (it returns 141
 * for a process not started by launchd_sim), so this uses the bootstrap port directly with a tiny register/look-up
 * protocol served by simhost: the mechanism the row gates - a service registering a name, a client finding it by
 * name, and a message delivered to the service by that name. Build for arm64-apple-ios-simulator.
 *   simsvc server NAME   register NAME with a receive port, answer one request, print "simsvc server: ok"
 *   simsvc client NAME   look NAME up, send one request, await the reply, print "simsvc client: ok" */
#include <mach/mach.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>

enum { MSG_REGISTER = 0x7201, MSG_LOOKUP = 0x7202, MSG_PING = 0x7100 };
typedef struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t d; char name[128]; } reg_t;
typedef struct { mach_msg_header_t h; char name[128]; } look_t;
typedef struct { mach_msg_header_t h; mach_msg_body_t b; mach_msg_port_descriptor_t d; char slack[64]; } portreply_t;
typedef struct { mach_msg_header_t h; char text[64]; } msg_t;
typedef struct { mach_msg_header_t h; char text[64]; mach_msg_trailer_t tr; } rbuf_t;

static mach_port_t bootstrap(const char *who)
{
    mach_port_t bp = MACH_PORT_NULL;
    kern_return_t kr = task_get_special_port(mach_task_self(), TASK_BOOTSTRAP_PORT, &bp);
    if (kr || !bp) { fprintf(stderr, "simsvc %s: no bootstrap port 0x%x\n", who, kr); exit(1); }
    return bp;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc < 3) { fprintf(stderr, "usage: simsvc server|client NAME\n"); return 2; }
    const char *role = argv[1], *name = argv[2];
    mach_port_t bp = bootstrap(role);

    if (!strcmp(role, "server")) {
        mach_port_t svc = MACH_PORT_NULL;
        mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &svc);
        mach_port_insert_right(mach_task_self(), svc, svc, MACH_MSG_TYPE_MAKE_SEND);
        reg_t r; memset(&r, 0, sizeof r);
        r.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0) | MACH_MSGH_BITS_COMPLEX;
        r.h.msgh_size = sizeof r; r.h.msgh_remote_port = bp; r.h.msgh_id = MSG_REGISTER;
        r.b.msgh_descriptor_count = 1;
        r.d.name = svc; r.d.disposition = MACH_MSG_TYPE_MAKE_SEND; r.d.type = MACH_MSG_PORT_DESCRIPTOR;
        strncpy(r.name, name, sizeof r.name - 1);
        kern_return_t kr = mach_msg(&r.h, MACH_SEND_MSG, sizeof r, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
        if (kr) { fprintf(stderr, "simsvc server: register 0x%x\n", kr); return 1; }
        printf("simsvc server: registered %s, waiting\n", name);
        rbuf_t b; memset(&b, 0, sizeof b);
        kr = mach_msg(&b.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof b, svc, 60000, MACH_PORT_NULL);
        if (kr) { fprintf(stderr, "simsvc server: receive 0x%x\n", kr); return 1; }
        printf("simsvc server: got id %d \"%s\" from the client\n", b.h.msgh_id, ((msg_t *)&b)->text);
        if (b.h.msgh_remote_port) {
            msg_t rep; memset(&rep, 0, sizeof rep);
            rep.h.msgh_bits = MACH_MSGH_BITS(MACH_MSGH_BITS_REMOTE(b.h.msgh_bits), 0);
            rep.h.msgh_size = sizeof rep; rep.h.msgh_remote_port = b.h.msgh_remote_port; rep.h.msgh_id = b.h.msgh_id + 1;
            strcpy(rep.text, "pong");
            mach_msg(&rep.h, MACH_SEND_MSG, sizeof rep, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
        }
        printf("simsvc server: ok\n");
        return 0;
    }
    if (!strcmp(role, "client")) {
        look_t l; memset(&l, 0, sizeof l);
        mach_port_t reply = MACH_PORT_NULL;
        mach_port_allocate(mach_task_self(), MACH_PORT_RIGHT_RECEIVE, &reply);
        l.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
        l.h.msgh_size = sizeof l; l.h.msgh_remote_port = bp; l.h.msgh_local_port = reply; l.h.msgh_id = MSG_LOOKUP;
        strncpy(l.name, name, sizeof l.name - 1);
        kern_return_t kr = mach_msg(&l.h, MACH_SEND_MSG, sizeof l, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
        if (kr) { fprintf(stderr, "simsvc client: lookup send 0x%x\n", kr); return 1; }
        portreply_t pr; memset(&pr, 0, sizeof pr);
        kr = mach_msg(&pr.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof pr, reply, 60000, MACH_PORT_NULL);
        if (kr) { fprintf(stderr, "simsvc client: lookup reply 0x%x\n", kr); return 1; }
        mach_port_t svc = (pr.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) ? pr.d.name : MACH_PORT_NULL;
        for (int tries = 0; !svc && tries < 50; tries++) { /* the service may register just after us: ask again */
            usleep(100000);
            l.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
            l.h.msgh_size = sizeof l; l.h.msgh_remote_port = bp; l.h.msgh_local_port = reply; l.h.msgh_id = MSG_LOOKUP;
            strncpy(l.name, name, sizeof l.name - 1);
            if (mach_msg(&l.h, MACH_SEND_MSG, sizeof l, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL)) break;
            memset(&pr, 0, sizeof pr);
            if (mach_msg(&pr.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof pr, reply, 60000, MACH_PORT_NULL)) break;
            svc = (pr.h.msgh_bits & MACH_MSGH_BITS_COMPLEX) ? pr.d.name : MACH_PORT_NULL;
        }
        if (!svc) { fprintf(stderr, "simsvc client: name %s not found\n", name); return 1; }
        printf("simsvc client: looked up %s -> port 0x%x\n", name, svc);
        msg_t m; memset(&m, 0, sizeof m);
        m.h.msgh_bits = MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, MACH_MSG_TYPE_MAKE_SEND_ONCE);
        m.h.msgh_size = sizeof m; m.h.msgh_remote_port = svc; m.h.msgh_local_port = reply; m.h.msgh_id = MSG_PING;
        strcpy(m.text, "ping");
        kr = mach_msg(&m.h, MACH_SEND_MSG, sizeof m, 0, MACH_PORT_NULL, 0, MACH_PORT_NULL);
        if (kr) { fprintf(stderr, "simsvc client: ping 0x%x\n", kr); return 1; }
        rbuf_t b; memset(&b, 0, sizeof b);
        kr = mach_msg(&b.h, MACH_RCV_MSG | MACH_RCV_TIMEOUT, 0, sizeof b, reply, 60000, MACH_PORT_NULL);
        if (kr) { fprintf(stderr, "simsvc client: ping reply 0x%x\n", kr); return 1; }
        printf("simsvc client: reply id %d \"%s\"\nsimsvc client: ok\n", b.h.msgh_id, ((msg_t *)&b)->text);
        return 0;
    }
    fprintf(stderr, "simsvc: unknown role %s\n", role);
    return 2;
}
